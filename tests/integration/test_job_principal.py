"""The job principal at work (T047): the scope's role switch, the wrapper session, the
end-of-attempt check, enqueue as the job role, and a job that reads its own business.

THE SHARED-CLUSTER RULE. The real `aibos_job` does not exist before the merge window,
and nothing here creates it or grants anything to the real `aibos_api`. This is harness
H3 of the brief: the seam's throwaway queue schema (made from the migrations' own text),
the throwaway login `t019l_<hex>` that plays `aibos_api` (imported from
`test_job_queue.py`, whose helpers this file only imports), and a throwaway job role
`t047j_<hex>` granted to that login with SET only. The role gets the same two grants the
principal migration gives `aibos_job` (USAGE on the queue schema and EXECUTE on its
`aibos_enqueue_v1`), made here because the migration cannot make them in a seam schema.
The worker loop is the real one (`run_worker`). Criterion 14 pairs this queue with the
scope on a throwaway database (harness H2: mode B, or mode A where the real role
exists).

Everything this module makes is dropped when it ends, even on failure, and an autouse
fixture checks that no `t047` role of its own is left.
"""

import logging
import re
import secrets
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from aibos_api.core.db import create_engine, create_session_factory, session_scope
from aibos_api.core.jobs.business import (
    HandlerSessionMisuse,
    JobPrincipalChanged,
    JobTransactionAborted,
    UnsafeJobConnection,
    business_scope,
)
from aibos_api.core.jobs.port import (
    Binding,
    BusinessScope,
    JobContext,
    JobId,
    JobRejected,
    JobStatus,
    PermanentJobError,
)
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.identity.service import UserContext, user_session_scope
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.conftest import engine_without_connect_check
from tests.integration.test_businesses import worker_settings
from tests.integration.test_job_queue import (
    BUSINESS,
    EXTRA_JOB,
    NEXT_TRANSACTION,
    NOTE_JOB,
    PREFIX,
    SCOPE_PROBE,
    Calls,
    Note,
    QueueRoles,
    QueueSchema,
    assert_no_secret,
    create_job_role,
    create_queue_roles,
    drop_job_role,
    drop_queue_roles,
    enqueue,
    job_grants_sql,
    job_rows,
    login_may_be_a_user,  # noqa: F401
    login_settings,
    queue_schema_name,
    queue_schema_sql,
    watching,
)
from tests.support.throwaway_db import (
    JobPrincipal,
    psql,
    throwaway_database_with_principal,
)

pytestmark = pytest.mark.anyio

AdminSql = Callable[[str], list[str]]
OTHER_BUSINESS = uuid.UUID("66666666-6666-4666-8666-666666666666")


# --- the module's roles and schemas ---------------------------------------------------


@pytest.fixture(scope="module")
def queue_roles(admin_sql: AdminSql) -> Iterator[QueueRoles]:
    roles = create_queue_roles(admin_sql)
    try:
        yield roles
    finally:
        drop_queue_roles(admin_sql, roles)


@pytest.fixture(scope="module")
def job_role(admin_sql: AdminSql, queue_roles: QueueRoles) -> Iterator[str]:
    """A throwaway job role, granted to the throwaway login with SET only (the shape the
    role migration gives `aibos_job` and `aibos_api`). Dropped after the schemas."""
    name = create_job_role(admin_sql, queue_roles.login)
    try:
        yield name
    finally:
        drop_job_role(admin_sql, name)


class JobSchemaPool:
    """`SchemaPool` of the seam, with the principal migration's Q5 pair added to every
    schema: USAGE on it and EXECUTE on its `aibos_enqueue_v1`, for the job role."""

    BATCH = 6

    def __init__(
        self, admin_sql: AdminSql, roles: QueueRoles, job_role: str, run_tag: str
    ) -> None:
        self._admin_sql, self._roles, self._job_role = admin_sql, roles, job_role
        self._run_tag = run_tag  # T049: every queue test schema carries the run's tag
        self._made: list[str] = []
        self._free: list[QueueSchema] = []

    def take(self) -> QueueSchema:
        if not self._free:
            names = [queue_schema_name(self._run_tag) for _ in range(self.BATCH)]
            self._made += names
            self._admin_sql(
                "\n".join(
                    queue_schema_sql(name, self._roles)
                    + job_grants_sql(name, self._job_role)
                    for name in names
                )
            )
            self._free = [QueueSchema(n, self._roles.queue_role) for n in names]
        return self._free.pop()

    def close(self) -> None:
        if self._made:
            assert all(name.startswith(PREFIX) for name in self._made)
            self._admin_sql(
                "\n".join(f'drop schema if exists "{n}" cascade;' for n in self._made)
            )
            self._made = []


@pytest.fixture(scope="module")
def schema_pool(
    admin_sql: AdminSql, queue_roles: QueueRoles, job_role: str, queue_run_tag: str
) -> Iterator[JobSchemaPool]:
    pool = JobSchemaPool(admin_sql, queue_roles, job_role, queue_run_tag)
    try:
        yield pool
    finally:
        pool.close()


@pytest.fixture
def settings(queue_roles: QueueRoles) -> Settings:
    """Overrides conftest's: every test here logs in as the throwaway login."""
    return login_settings(load_settings(), queue_roles)


@pytest.fixture
async def engine(scope_engine: AsyncEngine) -> AsyncEngine:
    """Overrides conftest's: the throwaway login is worker-shaped (T043, it holds the
    queue and job roles), so the engine every test here uses carries the worker guard;
    the API's guard refuses a login that is a member of those roles."""
    return scope_engine


@pytest.fixture
async def queue_schema(schema_pool: JobSchemaPool) -> QueueSchema:
    return schema_pool.take()


@pytest.fixture
async def queue(
    settings: Settings, queue_schema: QueueSchema
) -> AsyncIterator[ProcrastinateJobQueue]:
    definitions = [NOTE_JOB, EXTRA_JOB]
    made = ProcrastinateJobQueue(
        settings,
        definitions,
        schema=queue_schema,
        queue_role=queue_schema.queue_role,
    )
    await made.open()
    try:
        yield made
    finally:
        await made.close()


@pytest.fixture
def principal_scope(scope_engine: AsyncEngine, job_role: str) -> BusinessScope:
    """The real scope in principal mode: handlers run as the throwaway job role."""
    return business_scope(scope_engine, job_role=job_role)


@pytest.fixture
def other_role(queue_roles: QueueRoles, admin_sql: AdminSql) -> Iterator[str]:
    """Another throwaway role the login may SET ROLE to (a tamperer's target)."""
    name = f"t047r_{secrets.token_hex(5)}"
    admin_sql(
        f"create role {name} nologin;\n"
        f"grant {name} to {queue_roles.login} with inherit false, set true;"
    )
    try:
        yield name
    finally:
        admin_sql(f"drop role if exists {name};")
        assert (
            psql("postgres", f"select 1 from pg_roles where rolname = '{name}'") == []
        )


@pytest.fixture
def writes(queue_schema: QueueSchema, job_role: str, admin_sql: AdminSql) -> str:
    """A table in the test's own queue schema (dropped with it), writable by the job
    role only: every handler runs as it (T076)."""
    table = f'"{queue_schema}".t047_writes'
    admin_sql(
        f"create table {table} (id bigint generated always as identity primary key,"
        " business_id uuid not null, attempt int not null);\n"
        f"grant select, insert on {table} to {job_role};"
    )
    return table


def written(admin_sql: AdminSql, table: str) -> list[str]:
    return admin_sql(f"select business_id || '|' || attempt from {table} order by id")


def insert_row(table: str) -> Callable[[JobContext], Any]:
    async def insert(context: JobContext) -> None:
        await context.session.execute(
            text(f"insert into {table} (business_id, attempt) values (:b, :a)"),
            {"b": context.business_id, "a": context.attempt},
        )

    return insert


def handler_of(
    body: Callable[[JobContext], Any],
) -> Callable[[JobContext, Note], Any]:
    async def handler(context: JobContext, payload: Note) -> None:
        await body(context)

    return handler


# --- criterion 13: the role switch is per transaction ---------------------------------

ROLE_PROBE = text(
    "select current_user::text, session_user::text, pg_backend_pid(),"
    " (select rolbypassrls from pg_roles where rolname = current_user),"
    " (select rolcanlogin from pg_roles where rolname = current_user)"
)


async def test_a_handler_runs_as_the_job_role_and_the_next_transaction_as_the_login(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    queue_roles: QueueRoles,
    job_role: str,
    principal_scope: BusinessScope,
    scope_engine: AsyncEngine,
) -> None:
    seen: dict[str, Any] = {}

    async def body(context: JobContext) -> None:
        session = context.session
        seen["probe"] = tuple((await session.execute(ROLE_PROBE)).one())
        seen["business"] = tuple((await session.execute(SCOPE_PROBE)).one())
        try:
            async with session.begin_nested():
                await session.execute(
                    text(f'select count(*) from "{queue_schema}".procrastinate_jobs')
                )
        except DBAPIError as error:
            seen["queue_table"] = getattr(error.orig, "sqlstate", None)

    await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker(
        [Binding(NOTE_JOB, handler_of(body))], principal_scope, wait=False
    )

    current, session_user, pid, bypass, login = seen["probe"]
    assert (current, session_user) == (job_role, queue_roles.login)
    assert bypass is False and login is False  # NOLOGIN, and it cannot bypass RLS
    assert seen["queue_table"] == "42501"  # the job role holds nothing on the queue
    assert seen["business"][0] == str(BUSINESS) and seen["business"][1] is True
    # The next transaction on the same backend runs as the login, with no business and
    # no marker: the switch and the settings ended with the transaction.
    # The scope's own pool (the worker guard's engine): the same backend comes back.
    async with session_scope(create_session_factory(scope_engine)) as session:
        next_pid, business, marker = (await session.execute(NEXT_TRANSACTION)).one()
        who = (await session.execute(text("select current_user::text"))).scalar_one()
    assert next_pid == pid
    assert who == queue_roles.login
    assert business in ("", None) and marker in ("", None)


# --- criterion 15: enqueue from a job session runs as the job role (Q5) ---------------


async def test_a_handler_enqueues_a_follow_up_for_its_own_business_as_the_job_role(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    job_role: str,
    principal_scope: BusinessScope,
) -> None:
    follow_ups: list[JobId] = []
    who: list[str] = []

    async def body(context: JobContext) -> None:
        who.append(
            (
                await context.session.execute(text("select current_user::text"))
            ).scalar_one()
        )
        follow_ups.append(
            await queue.enqueue(
                context.session,
                NOTE_JOB,
                business_id=context.business_id,
                payload=Note(note="follow-up"),
            )
        )

    await enqueue(engine, queue, EXTRA_JOB)
    both = [Binding(EXTRA_JOB, handler_of(body)), Binding(NOTE_JOB, Calls())]
    await queue.run_worker(both, principal_scope, wait=False)

    assert who == [job_role]  # the enqueue ran as the job role
    assert len(follow_ups) == 1 and isinstance(follow_ups[0], int)
    assert await job_rows(engine, queue_schema, "test.note") == [str(BUSINESS)]


async def test_a_follow_up_for_another_business_is_refused_and_adds_no_row(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    principal_scope: BusinessScope,
) -> None:
    refused: list[Exception] = []

    async def body(context: JobContext) -> None:
        try:
            async with context.session.begin_nested():
                await queue.enqueue(
                    context.session,
                    NOTE_JOB,
                    business_id=OTHER_BUSINESS,
                    payload=Note(note="secret-b"),
                )
        except JobRejected as error:
            refused.append(error)

    await enqueue(engine, queue, EXTRA_JOB)
    await queue.run_worker(
        [Binding(EXTRA_JOB, handler_of(body))], principal_scope, wait=False
    )

    assert len(refused) == 1
    assert "secret-b" not in str(refused[0]) and str(OTHER_BUSINESS) not in str(
        refused[0]
    )
    assert await job_rows(engine, queue_schema, "test.note") == []


async def test_an_enqueue_inside_a_user_session_is_still_refused(
    settings: Settings,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    login_may_be_a_user: None,  # noqa: F811 - last: the queue opens before the grant
) -> None:
    """`authenticated` holds no EXECUTE, so a user transaction fails closed (ADR-018
    Decision 8 stays undecided), whatever settings it sets. The throwaway login is lent
    the user role for this test, so its engine has no connect check."""
    engine = engine_without_connect_check(settings)
    try:
        await refused_in_a_user_session(engine, queue, queue_schema)
    finally:
        await engine.dispose()


async def refused_in_a_user_session(
    engine: AsyncEngine, queue: ProcrastinateJobQueue, queue_schema: QueueSchema
) -> None:
    from aibos_api.core.jobs.business import apply_job_business

    async with user_session_scope(
        create_session_factory(engine), UserContext(user_id=uuid.uuid4())
    ) as session:
        await apply_job_business(session, BUSINESS)
        with pytest.raises(JobRejected):
            await queue.enqueue(
                session, NOTE_JOB, business_id=BUSINESS, payload=Note(note="secret-c")
            )
    assert await job_rows(engine, queue_schema, "test.note") == []


async def test_a_follow_up_from_a_handler_that_then_fails_is_discarded(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    principal_scope: BusinessScope,
) -> None:
    async def body(context: JobContext) -> None:
        await queue.enqueue(
            context.session,
            NOTE_JOB,
            business_id=context.business_id,
            payload=Note(note="follow-up"),
        )
        raise PermanentJobError("never")

    job_id = await enqueue(engine, queue, EXTRA_JOB)
    both = [Binding(EXTRA_JOB, handler_of(body)), Binding(NOTE_JOB, Calls())]
    await queue.run_worker(both, principal_scope, wait=False)

    assert (await queue.job_status(job_id)).status == JobStatus.FAILED
    assert await job_rows(engine, queue_schema, "test.note") == []


# --- criterion 16: the wrapper session (T076: the principal is the only mode) -------


@pytest.mark.parametrize("name", ["commit", "rollback", "close"])
async def test_a_handler_cannot_commit_roll_back_or_close_its_session(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    principal_scope: BusinessScope,
    name: str,
) -> None:
    refused: list[Exception] = []

    async def body(context: JobContext) -> None:
        try:
            await getattr(context.session, name)()
        except HandlerSessionMisuse as error:
            refused.append(error)
        # No SQL was sent: the transaction is intact and still usable.
        assert (await context.session.execute(text("select 1"))).scalar_one() == 1

    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker(
        [Binding(NOTE_JOB, handler_of(body))], principal_scope, wait=False
    )
    assert len(refused) == 1
    assert (await queue.job_status(job_id)).status == JobStatus.SUCCEEDED


async def test_a_handler_that_commits_midway_leaves_no_row_and_fails_once(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    principal_scope: BusinessScope,
    writes: str,
    admin_sql: AdminSql,
) -> None:
    """The T033 verifier's probe 1: insert, commit, then raise. The row used to stay."""
    insert = insert_row(writes)

    async def body(context: JobContext) -> None:
        await insert(context)
        await context.session.commit()
        raise RuntimeError("never reached")

    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker(
        [Binding(NOTE_JOB, handler_of(body))], principal_scope, wait=False
    )

    assert written(admin_sql, writes) == []
    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.FAILED, 1)


async def test_a_handler_that_uses_a_savepoint_around_a_failing_statement_succeeds(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    principal_scope: BusinessScope,
    writes: str,
    admin_sql: AdminSql,
) -> None:
    insert = insert_row(writes)

    async def body(context: JobContext) -> None:
        await insert(context)
        try:
            async with context.session.begin_nested():
                await context.session.execute(text("select 1/0"))
        except DBAPIError:
            pass

    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker(
        [Binding(NOTE_JOB, handler_of(body))], principal_scope, wait=False
    )

    assert written(admin_sql, writes) == [f"{BUSINESS}|1"]
    assert (await queue.job_status(job_id)).status == JobStatus.SUCCEEDED


# --- S2: every route that ends the transaction is refused --------------------------

ROUTES: dict[str, Callable[[Any], Any]] = {
    "execute commit": lambda session: session.execute(text("commit")),
    "execute end": lambda session: session.execute(text("end")),
    "execute abort": lambda session: session.execute(text("abort")),
    "execute rollback": lambda session: session.execute(text("rollback")),
    "a commit after another statement": lambda session: session.execute(
        text("select 1; commit")
    ),
    "prepare transaction": lambda session: session.execute(
        text("prepare transaction 't047'")
    ),
    "session.reset()": lambda session: session.reset(),
    "the transaction's commit": lambda session: session.get_transaction().commit(),
    "the connection's commit": lambda session: _connection_commit(session),
    "the connection's rollback": lambda session: _connection_rollback(session),
}


async def _connection_commit(session: Any) -> None:
    await (await session.connection()).commit()


async def _connection_rollback(session: Any) -> None:
    await (await session.connection()).rollback()


@pytest.mark.parametrize("route", sorted(ROUTES))
async def test_a_handler_cannot_end_its_transaction_by_any_route(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    principal_scope: BusinessScope,
    writes: str,
    admin_sql: AdminSql,
    route: str,
) -> None:
    """The T033 verifier's probe 1 by every route the session API offers, not only
    `session.commit()`: the row the handler wrote before it is gone, the job failed
    once, and the error is the misuse error."""
    insert = insert_row(writes)
    errors: list[Exception] = []

    async def body(context: JobContext) -> None:
        await insert(context)
        await ROUTES[route](context.session)

    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker(
        [Binding(NOTE_JOB, handler_of(body))],
        watching(principal_scope, errors),
        wait=False,
    )

    assert written(admin_sql, writes) == []
    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.FAILED, 1)
    assert len(errors) == 1 and isinstance(errors[0], HandlerSessionMisuse), errors


async def test_a_savepoint_still_works_and_rolls_back_to_itself(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    principal_scope: BusinessScope,
    writes: str,
    admin_sql: AdminSql,
) -> None:
    """The guard reads `ROLLBACK TO SAVEPOINT` as a savepoint, not as the end."""
    insert = insert_row(writes)

    async def body(context: JobContext) -> None:
        await insert(context)
        savepoint = await context.session.begin_nested()
        await insert(context)
        await savepoint.rollback()  # `ROLLBACK TO SAVEPOINT`: allowed
        await context.session.execute(text("savepoint s"))
        await context.session.execute(text("rollback to savepoint s"))
        await context.session.execute(text("rollback work to s"))

    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker(
        [Binding(NOTE_JOB, handler_of(body))], principal_scope, wait=False
    )
    assert written(admin_sql, writes) == [f"{BUSINESS}|1"]
    assert (await queue.job_status(job_id)).status == JobStatus.SUCCEEDED


# --- S1: tamper-and-restore commits (the recorded residual, ADR-020 Decision 6) ---


async def test_tamper_and_restore_commits_the_recorded_residual(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    principal_scope: BusinessScope,
) -> None:
    """THIS TEST PINS A KNOWN WEAKNESS, on purpose. The end-of-attempt check reads the
    final state only: a handler that sets another business with a fresh marker, enqueues
    for it, and then restores its own business passes the check and commits, so a job
    for another business exists. Owner decision 2026-12-01 ("accept narrower Q6"), and
    from T043 the owner's acceptance of 2026-12-18 (ADR-044 D6): code that runs on the
    WORKER's login can do this, and that is the worker login's trust boundary (a job
    handler is trusted code, ADR-020 Decision 6 says when to revisit). What T043 ended
    is the same reach from the API's login: it cannot become the job role at all (see
    `test_worker_login.py`, criteria 2 and 12). If this test starts failing, the
    behaviour changed: update ADR-044 D6, ADR-020 Decision 6, the ADR-018 status note,
    the runbook and the docstrings of `business.py` and `port.py` in the same
    change."""

    async def body(context: JobContext) -> None:
        session = context.session
        await session.execute(
            text(
                "select set_config('aibos.job_business_id', :other, true), "
                "set_config('aibos.job_xact', pg_current_xact_id()::text, true)"
            ),
            {"other": str(OTHER_BUSINESS)},
        )
        await queue.enqueue(
            session, NOTE_JOB, business_id=OTHER_BUSINESS, payload=Note(note="x")
        )
        await session.execute(
            text(
                "select set_config('aibos.job_business_id', :own, true), "
                "set_config('aibos.job_xact', pg_current_xact_id()::text, true)"
            ),
            {"own": str(context.business_id)},
        )

    job_id = await enqueue(engine, queue, EXTRA_JOB)
    both = [Binding(EXTRA_JOB, handler_of(body)), Binding(NOTE_JOB, Calls())]
    await queue.run_worker(both, principal_scope, wait=False)

    assert (await queue.job_status(job_id)).status == JobStatus.SUCCEEDED
    assert await job_rows(engine, queue_schema, "test.note") == [str(OTHER_BUSINESS)]


# --- Q4: principal mode, a swallowed database error and a scope that cannot open ---


async def test_a_swallowed_database_error_does_not_succeed_in_principal_mode(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    principal_scope: BusinessScope,
    writes: str,
    admin_sql: AdminSql,
) -> None:
    """The aborted-transaction check must run before the end check (which sends a
    statement and would itself fail with 25P02): the error is `JobTransactionAborted`,
    not a database error and not `JobPrincipalChanged`."""
    insert = insert_row(writes)
    errors: list[Exception] = []

    async def body(context: JobContext) -> None:
        await insert(context)
        try:
            await context.session.execute(text("select 1/0"))
        except DBAPIError:
            pass  # swallowed: the transaction is now aborted

    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker(
        [Binding(NOTE_JOB, handler_of(body))],
        watching(principal_scope, errors),
        wait=False,
    )
    snapshot = await queue.job_status(job_id)
    assert snapshot.status == JobStatus.FAILED
    assert snapshot.attempts == NOTE_JOB.max_attempts
    assert written(admin_sql, writes) == []
    assert len(errors) == NOTE_JOB.max_attempts
    assert all(isinstance(error, JobTransactionAborted) for error in errors)


@pytest.mark.parametrize("why", ["login cannot set the role", "role does not exist"])
async def test_a_principal_scope_that_cannot_open_retries_the_job_and_leaks_no_secret(
    engine: AsyncEngine,
    scope_engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_roles: QueueRoles,
    admin_sql: AdminSql,
    caplog: pytest.LogCaptureFixture,
    why: str,
) -> None:
    """The state a half-done window leaves: the login is not a member of the job role,
    or the role is absent. The attempt fails before the handler runs, is retried by its
    policy, leaks no password or URL, and the connection stays usable."""
    unreachable = f"t047x_{secrets.token_hex(5)}"
    made = why == "login cannot set the role"
    if made:
        admin_sql(f"create role {unreachable} nologin;")
    errors: list[Exception] = []
    ran: list[str] = []

    async def body(context: JobContext) -> None:
        ran.append("handler")

    try:
        bad_scope = business_scope(scope_engine, job_role=unreachable)
        job_id = await enqueue(engine, queue, NOTE_JOB)
        with caplog.at_level(logging.DEBUG):
            await queue.run_worker(
                [Binding(NOTE_JOB, handler_of(body))],
                watching(bad_scope, errors),
                wait=False,
            )
    finally:
        if made:
            admin_sql(f"drop role if exists {unreachable};")
    snapshot = await queue.job_status(job_id)
    assert snapshot.status == JobStatus.FAILED
    assert snapshot.attempts == NOTE_JOB.max_attempts  # retried, then failed
    assert ran == [] and len(errors) == NOTE_JOB.max_attempts
    assert all(isinstance(error, DBAPIError) for error in errors)
    for error in errors:
        assert_no_secret(queue_roles.password, error, caplog)
    # The connection (the login) is still usable afterwards.
    async with session_scope(create_session_factory(engine)) as session:
        assert (await session.execute(text("select 1"))).scalar_one() == 1


# --- criterion 17: the end-of-attempt check (principal mode) --------------------------

TAMPERS = {
    "sets another business with a fresh marker": (
        "select set_config('aibos.job_business_id', '{other}', true), "
        "set_config('aibos.job_xact', pg_current_xact_id()::text, true)"
    ),
    "runs set local role none": "set local role none",
    "switches to another role": "set local role {role}",
    "clears the marker": "select set_config('aibos.job_xact', '', true)",
}


@pytest.mark.parametrize("label", sorted(TAMPERS))
async def test_a_handler_that_changes_its_principal_is_rolled_back_and_failed_once(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    principal_scope: BusinessScope,
    queue_roles: QueueRoles,
    other_role: str,
    writes: str,
    admin_sql: AdminSql,
    caplog: pytest.LogCaptureFixture,
    label: str,
) -> None:
    insert = insert_row(writes)
    tamper = TAMPERS[label].format(other=OTHER_BUSINESS, role=other_role)
    errors: list[Exception] = []

    async def body(context: JobContext) -> None:
        await insert(context)  # as the job role, so it needs the role still
        await context.session.execute(text(tamper))

    job_id = await enqueue(engine, queue, NOTE_JOB)
    with caplog.at_level(logging.DEBUG):
        await queue.run_worker(
            [Binding(NOTE_JOB, handler_of(body))],
            watching(principal_scope, errors),
            wait=False,
        )

    assert written(admin_sql, writes) == []  # the writes never committed
    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.FAILED, 1)
    assert len(errors) == 1 and isinstance(errors[0], JobPrincipalChanged)
    message = str(errors[0])
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", message)  # no UUID
    assert str(OTHER_BUSINESS) not in message and other_role not in message
    assert queue_roles.password not in message


async def test_a_handler_that_changes_nothing_commits(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    principal_scope: BusinessScope,
    writes: str,
    admin_sql: AdminSql,
) -> None:
    insert = insert_row(writes)

    async def body(context: JobContext) -> None:
        await insert(context)

    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker(
        [Binding(NOTE_JOB, handler_of(body))], principal_scope, wait=False
    )
    assert written(admin_sql, writes) == [f"{BUSINESS}|1"]
    assert (await queue.job_status(job_id)).status == JobStatus.SUCCEEDED


async def test_a_session_level_role_switch_is_still_refused_for_the_next_job(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    principal_scope: BusinessScope,
    queue_roles: QueueRoles,
    job_role: str,
    other_role: str,
) -> None:
    """T033's next-job refusal still holds. The first handler sets a session-level role,
    then `set local role <job role>`, so it passes the end check and commits with the
    session-level role left behind. The next job on that backend is refused before its
    handler runs, and succeeds on a new connection."""
    pids: dict[str, int] = {}
    later: list[tuple[str, str]] = []
    errors: list[Exception] = []

    async def switches(context: JobContext) -> None:
        await context.session.execute(text(f"set role {other_role}"))
        await context.session.execute(text(f"set local role {job_role}"))
        pids["a"] = (
            await context.session.execute(text("select pg_backend_pid()"))
        ).scalar_one()

    async def next_job(context: JobContext) -> None:
        row = (
            await context.session.execute(
                text("select current_user::text, session_user::text, pg_backend_pid()")
            )
        ).one()
        later.append((row[0], row[1]))
        pids["b"] = row[2]

    first = await enqueue(engine, queue, NOTE_JOB)
    second = await enqueue(engine, queue, EXTRA_JOB)
    handlers = [
        Binding(NOTE_JOB, handler_of(switches)),
        Binding(EXTRA_JOB, handler_of(next_job)),
    ]
    await queue.run_worker(handlers, watching(principal_scope, errors), wait=False)

    assert (await queue.job_status(first)).status == JobStatus.SUCCEEDED
    snapshot = await queue.job_status(second)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.SUCCEEDED, 2)
    assert len(errors) == 1 and isinstance(errors[0], UnsafeJobConnection)
    assert later == [(job_role, queue_roles.login)]  # the new connection, as the job
    assert pids["a"] != pids["b"]  # the switched connection was discarded


# --- criterion 14: a job reads its own business only (queue: H3, scope: H2) -----------


@pytest.fixture(scope="module")
def two_users() -> tuple[uuid.UUID, uuid.UUID]:
    return uuid.uuid4(), uuid.uuid4()


@pytest.fixture(scope="module")
def business_database(
    two_users: tuple[uuid.UUID, uuid.UUID],
) -> Iterator[tuple[str, JobPrincipal]]:
    """A throwaway database with every migration (H2): mode B where the real role is
    absent, mode A where it exists. Two businesses in it, one per user."""
    with throwaway_database_with_principal("t047_", auth_user_ids=two_users) as (
        name,
        principal,
    ):
        assert principal is not None
        psql(
            name,
            "insert into public.businesses (id, name, time_zone, category, created_by) "
            f"values ('{BUSINESS}', 'A', 'UTC', 'other', '{two_users[0]}'), "
            f"('{OTHER_BUSINESS}', 'B', 'UTC', 'other', '{two_users[1]}')",
        )
        yield name, principal


async def test_a_job_reads_its_own_business_only_through_the_real_worker_loop(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    business_database: tuple[str, JobPrincipal],
) -> None:
    database, principal = business_database
    scope_settings = worker_settings(load_settings(), database, principal)
    worker_scope_engine = create_engine(scope_settings, login="worker")
    seen: dict[uuid.UUID, list[uuid.UUID]] = {}

    async def body(context: JobContext) -> None:
        rows = await context.session.execute(text("select id from public.businesses"))
        seen[context.business_id] = [row[0] for row in rows]

    try:
        await enqueue(engine, queue, NOTE_JOB, business_id=BUSINESS)
        await enqueue(engine, queue, NOTE_JOB, business_id=OTHER_BUSINESS)
        scope = business_scope(worker_scope_engine, job_role=principal.role)
        await queue.run_worker([Binding(NOTE_JOB, handler_of(body))], scope, wait=False)
    finally:
        await worker_scope_engine.dispose()

    assert seen == {BUSINESS: [BUSINESS], OTHER_BUSINESS: [OTHER_BUSINESS]}


# --- criterion 13: the worker threads the job role to the scope ----------------------


def test_run_process_passes_its_job_role_down_and_defaults_to_aibos_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from aibos_workers import worker

    seen: list[dict[str, Any]] = []

    async def serve(settings: Settings, options: Any, **kwargs: Any) -> None:
        seen.append(kwargs)

    monkeypatch.setattr(worker, "_serve", serve)
    # T043: the process refuses to start without the worker's login. A placeholder
    # value is enough: `_serve` is replaced, so nothing connects.
    monkeypatch.setenv(
        "WORKER_DATABASE_URL", "postgresql://w:pw-placeholder@127.0.0.1:1/postgres"
    )
    monkeypatch.setenv("APP_ENV", "local")  # the platform cap has a local default
    # No process-wide side effects from the call under test.
    monkeypatch.setattr(worker, "configure_logging", lambda level: None)
    monkeypatch.setattr(worker, "install_library_record_policy", lambda: None)
    monkeypatch.setattr(logging, "captureWarnings", lambda capture: None)
    assert worker.run_process(worker.Options(), job_role="t047j_abcd1234") == 0
    assert worker.run_process(worker.Options()) == 0
    assert [kwargs["job_role"] for kwargs in seen] == ["t047j_abcd1234", "aibos_job"]


async def test_the_worker_opens_its_scope_with_the_job_role_it_was_given(
    monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> None:
    from aibos_api.core.jobs.procrastinate_adapter import StalledSweep
    from aibos_workers import worker

    opened: list[str] = []

    class FakeQueue:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def preflight(self) -> None:
            return None

        async def open(self) -> None:
            return None

        async def close(self) -> None:
            return None

        async def recover_stalled_jobs(self) -> Any:
            return StalledSweep()

        async def run_worker(self, *args: Any, **kwargs: Any) -> None:
            return None

    @asynccontextmanager
    async def open_scope(
        settings: Settings,
        *,
        job_role: str = "aibos_job",
        connections: int | None = None,
    ) -> AsyncIterator[BusinessScope]:
        opened.append(job_role)
        yield business_scope  # type: ignore[misc]  # never called: run_worker is fake

    monkeypatch.setattr(worker, "ProcrastinateJobQueue", FakeQueue)
    monkeypatch.setattr(worker, "open_business_scope", open_scope)
    await worker._run(
        settings,
        worker.Options(),
        schema="x",
        queue_role="q",
        job_role="t047j_abcd1234",
        shutdown_timeout=1.0,
        handlers=worker.HANDLERS,
        sweep_interval=60.0,
    )
    assert opened == ["t047j_abcd1234"]

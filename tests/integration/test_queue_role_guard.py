"""The worker's queue pool: the bypass-role check and the narrowing role (T019).

Every new connection of the worker's pool, and Procrastinate's LISTEN connection, runs
the API's role query and decision (`db._ROLE_QUERY`, `db.bypass_refusal`) and then
`SET ROLE` to the queue role. `open()` turns a refusal into `UnsafeDatabaseRole` at
once, instead of a quiet retry that ends in a timeout.

Everything here runs on throwaway objects (ACs 16-18; none is a window test): a queue
role and an API login made from the migrations' own text with the names switched, a
queue schema, and more throwaway logins for the refusals, all with random passwords and
dropped in a `finally`. Nothing touches the real `aibos_queue`, `aibos_api` or
`procrastinate` on the shared database. The login helper is a copy of the one in
`test_identity.py`, which cannot be imported.
"""

import asyncio
import contextlib
import logging
import secrets
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import psycopg
import pytest
from aibos_api.core import db
from aibos_api.core.db import (
    POOL_TIMEOUT_SECONDS,
    create_session_factory,
    session_scope,
)
from aibos_api.core.jobs import procrastinate_adapter
from aibos_api.core.jobs.business import apply_job_business
from aibos_api.core.jobs.port import Binding, JobContext, JobId, JobStatus
from aibos_api.core.jobs.procrastinate_adapter import (
    JobQueueUnavailable,
    ProcrastinateJobQueue,
)
from aibos_api.core.settings import Settings, load_settings
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from tests.integration.test_job_queue import (
    ALL_JOBS,
    NOTE_JOB,
    Note,
    QueueRoles,
    QueueSchema,
    create_queue_roles,
    drop_queue_roles,
    drop_queue_schema,
    enqueue,
    install_queue_schema,
    login_settings,
)

pytestmark = pytest.mark.anyio

AdminSql = Callable[[str], list[str]]
OPEN_SECONDS = POOL_TIMEOUT_SECONDS + 2


class Logins:
    """Throwaway login roles made through `admin_sql`, dropped by the fixture."""

    def __init__(self, admin_sql: AdminSql, settings: Settings) -> None:
        self.admin_sql, self.settings = admin_sql, settings
        self.made: list[str] = []
        self.passwords: dict[str, str] = {}

    def create(self, options: str = "") -> str:
        name = f"t019_{secrets.token_hex(4)}"
        self.passwords[name] = secrets.token_hex(16)
        self.admin_sql(
            f"create role {name} login {options} password '{self.passwords[name]}'"
        )
        self.made.append(name)
        return name

    def settings_for(self, role: str) -> Settings:
        """The real settings, but logging in as `role`."""
        url = self.settings.engine_url.set(username=role, password=self.passwords[role])
        value = SecretStr(url.render_as_string(hide_password=False))
        return self.settings.model_copy(update={"database_url": value})


@pytest.fixture
def logins(admin_sql: AdminSql, settings: Settings) -> Iterator[Logins]:
    made = Logins(admin_sql, settings)
    try:
        yield made
    finally:
        for name in reversed(made.made):
            admin_sql(f"drop role if exists {name}")


@pytest.fixture(scope="module")
def queue_roles(admin_sql: AdminSql) -> Iterator[QueueRoles]:
    """The module's throwaway queue role and API login, dropped when it ends."""
    roles = create_queue_roles(admin_sql)
    try:
        yield roles
    finally:
        drop_queue_roles(admin_sql, roles)


@pytest.fixture
def settings(queue_roles: QueueRoles) -> Settings:
    """Every case logs in as the throwaway API login, as the worker does."""
    return login_settings(load_settings(), queue_roles)


@pytest.fixture(scope="module")
def queue_schema(admin_sql: AdminSql, queue_roles: QueueRoles) -> Iterator[QueueSchema]:
    """One throwaway queue schema for the module. Each case enqueues its own job and
    reads it by id, so they can share it."""
    name = install_queue_schema(admin_sql, queue_roles)
    try:
        yield name
    finally:
        drop_queue_schema(admin_sql, name)


def make_queue(settings: Settings, schema: QueueSchema) -> ProcrastinateJobQueue:
    return ProcrastinateJobQueue(
        settings, ALL_JOBS, schema=schema, queue_role=schema.queue_role
    )


def pool_tasks() -> list[str]:
    """Running tasks that belong to a psycopg pool (named after it)."""
    return [
        t.get_name()
        for t in asyncio.all_tasks()
        if not t.done() and "pool" in t.get_name().lower()
    ]


def assert_no_secret(
    secret: str, error: BaseException, caplog: pytest.LogCaptureFixture
) -> None:
    """The password is in no message of the error, its chain, or the captured logs."""
    texts = list(caplog.messages) + [r.exc_text or "" for r in caplog.records]
    link: BaseException | None = error
    seen: list[BaseException] = []
    while link is not None and link not in seen:
        seen.append(link)
        texts += [str(link), repr(link)]
        link = link.__cause__ or link.__context__
    assert all(secret not in text for text in texts)
    assert all("postgresql://" not in text for text in texts)


# AC 16: every new connection is checked, then narrowed ----------------------------


async def test_every_new_pool_and_listen_connection_is_checked_then_narrowed(
    engine: AsyncEngine,
    settings: Settings,
    queue_roles: QueueRoles,
    queue_schema: QueueSchema,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    decisions: list[str | None] = []
    real_decision = db.bypass_refusal

    def counting(facts: db.RoleFacts) -> str | None:
        decisions.append(facts.name)
        return real_decision(facts)

    monkeypatch.setattr(db, "bypass_refusal", counting)
    # A pool that cannot grow, so its connection count is fixed (the default pool adds
    # connections under load, which would make the count below a race).
    monkeypatch.setattr(procrastinate_adapter, "POOL_MIN_SIZE", 1)
    monkeypatch.setattr(procrastinate_adapter, "POOL_MAX_SIZE", 1)

    seen: list[tuple[bool, tuple[str, str]]] = []
    listening = asyncio.Event()
    guard = procrastinate_adapter._QueueConnectionGuard
    real_call = guard.__call__

    async def observing(self: Any, connection: psycopg.AsyncConnection[Any]) -> None:
        await real_call(self, connection)
        row = await (
            await connection.execute("select current_user, session_user")
        ).fetchone()
        assert row is not None
        if not connection.autocommit:
            await connection.commit()  # leave the connection idle, as `configure` does
        seen.append((connection.autocommit, (row[0], row[1])))
        if connection.autocommit:  # Procrastinate's LISTEN connection
            listening.set()

    monkeypatch.setattr(guard, "__call__", observing)

    queue = make_queue(settings, queue_schema)
    handled = asyncio.Event()

    async def handler(context: JobContext, payload: Note) -> None:
        await asyncio.wait_for(listening.wait(), timeout=10)
        handled.set()

    await enqueue(engine, queue, NOTE_JOB)
    # The engine above was checked too (the API's own guard): count the pool's alone.
    from_engine = len(decisions)
    await queue.open()  # opened here, so the pool outlives the worker for the count
    worker = asyncio.create_task(
        queue.run_worker([Binding(NOTE_JOB, handler)], wait=True)
    )
    try:
        await asyncio.wait_for(handled.wait(), timeout=20)
    finally:
        worker.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await worker
    try:
        connections = queue._open_connector().pool.get_stats()["connections_num"]
    finally:
        await queue.close()

    listen_connections = [autocommit for autocommit, _ in seen if autocommit]
    assert len(listen_connections) == 1
    # One decision per physical connection: the pool's, plus the LISTEN connection.
    pool_decisions = decisions[from_engine:]
    assert len(pool_decisions) == connections + len(listen_connections) == len(seen)
    assert set(pool_decisions) == {
        queue_roles.login
    }  # the check ran before the role switch
    expected_roles = (queue_roles.queue_role, queue_roles.login)
    assert {roles for _, roles in seen} == {expected_roles}


# AC 17: a login that can bypass RLS is refused at open -----------------------------


async def refused_open(
    logins: Logins,
    queue_schema: QueueSchema,
    role: str,
    caplog: pytest.LogCaptureFixture,
) -> db.UnsafeDatabaseRole:
    refusing = make_queue(logins.settings_for(role), queue_schema)
    started = time.monotonic()
    with caplog.at_level(logging.DEBUG), pytest.raises(db.UnsafeDatabaseRole) as raised:
        await refusing.open()
    assert time.monotonic() - started < OPEN_SECONDS
    assert not refusing.is_open
    await asyncio.sleep(0)  # let a cancelled pool task finish
    assert pool_tasks() == []
    assert_no_secret(logins.passwords[role], raised.value, caplog)
    return raised.value


async def test_a_bypassrls_login_is_refused_at_open_and_fetches_no_job(
    engine: AsyncEngine,
    settings: Settings,
    logins: Logins,
    queue_schema: QueueSchema,
    caplog: pytest.LogCaptureFixture,
) -> None:
    normal = make_queue(settings, queue_schema)
    job_id = await enqueue(engine, normal, NOTE_JOB)
    role = logins.create("bypassrls")

    error = await refused_open(logins, queue_schema, role, caplog)

    assert db.bypass_refusal(db.RoleFacts(role, False, True, False)) == str(error)
    assert f"'{role}'" in str(error) and "Row-Level Security" in str(error)
    await normal.open()
    try:
        assert (await normal.job_status(job_id)).status == JobStatus.TODO
    finally:
        await normal.close()


async def test_a_login_that_may_set_role_to_a_bypass_role_is_refused_at_open(
    logins: Logins,
    admin_sql: AdminSql,
    queue_schema: QueueSchema,
    caplog: pytest.LogCaptureFixture,
) -> None:
    target = f"t019_{secrets.token_hex(4)}"
    admin_sql(f"create role {target} nologin bypassrls")
    try:
        role = logins.create()
        admin_sql(f"grant {target} to {role} with set true")
        error = await refused_open(logins, queue_schema, role, caplog)
    finally:
        admin_sql(f"drop role if exists {target}")
    assert "switch to a role" in str(error)


async def test_the_pool_uses_the_shared_decision(
    settings: Settings,
    queue_schema: QueueSchema,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The normal `aibos_api` login is refused once the shared decision refuses it."""
    monkeypatch.setattr(db, "bypass_refusal", lambda facts: "refused by the test")
    queue = make_queue(settings, queue_schema)
    started = time.monotonic()
    with pytest.raises(db.UnsafeDatabaseRole, match="refused by the test"):
        await queue.open()
    assert time.monotonic() - started < OPEN_SECONDS
    assert not queue.is_open


async def test_a_login_the_check_cannot_read_is_refused_not_guessed(
    settings: Settings,
    queue_schema: QueueSchema,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No row for the current role means the check cannot tell: refuse, as the API's
    engine does."""
    monkeypatch.setattr(
        db, "_ROLE_QUERY", "select current_user, false, false, false where false"
    )
    queue = make_queue(settings, queue_schema)
    with pytest.raises(db.UnsafeDatabaseRole, match="could not be checked"):
        await queue.open()
    assert not queue.is_open


# AC 18: a login that cannot become aibos_queue ---------------------------------------


async def test_a_login_that_cannot_become_the_queue_role_fails_open_with_no_secret(
    logins: Logins,
    queue_schema: QueueSchema,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The pool retries the refused SET ROLE quietly until open() gives up. Shorten that
    # wait for this case (the adapter's constant, read at call time) instead of paying
    # the full 3 s; the bound below follows the value in force.
    shortened = 1
    monkeypatch.setattr(procrastinate_adapter, "POOL_TIMEOUT_SECONDS", shortened)
    role = logins.create()  # no membership in aibos_queue
    queue = make_queue(logins.settings_for(role), queue_schema)
    started = time.monotonic()
    with caplog.at_level(logging.DEBUG), pytest.raises(JobQueueUnavailable) as raised:
        await queue.open()
    assert time.monotonic() - started < shortened + 2
    assert not queue.is_open
    assert "TimeoutError" in str(raised.value)
    await asyncio.sleep(0)
    assert pool_tasks() == []
    assert_no_secret(logins.passwords[role], raised.value, caplog)


# S4: a login that already runs as another role ---------------------------------


async def test_a_login_running_as_another_role_is_refused_at_open(
    settings: Settings,
    logins: Logins,
    queue_roles: QueueRoles,
    queue_schema: QueueSchema,
    admin_sql: AdminSql,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The role query tests `current_user`, so `options=-c role=<a harmless role>` would
    hide what the login really is (a superuser could `SET ROLE NONE` afterwards)."""
    role = logins.create()
    admin_sql(f"grant {queue_roles.login} to {role} with set true")
    base = logins.settings_for(role)
    url = base.engine_url.update_query_dict({"options": f"-c role={queue_roles.login}"})
    disguised = base.model_copy(
        update={"database_url": SecretStr(url.render_as_string(hide_password=False))}
    )
    queue = make_queue(disguised, queue_schema)
    started = time.monotonic()
    with caplog.at_level(logging.DEBUG), pytest.raises(db.UnsafeDatabaseRole) as raised:
        await queue.open()
    assert time.monotonic() - started < OPEN_SECONDS
    assert not queue.is_open
    assert f"'{role}'" in str(raised.value) and "running as the role" in str(
        raised.value
    )
    await asyncio.sleep(0)
    assert pool_tasks() == []
    assert_no_secret(logins.passwords[role], raised.value, caplog)


# Q8: the worker path itself, not only open() ------------------------------------


async def test_a_worker_run_on_a_bypassrls_login_fetches_no_job(
    engine: AsyncEngine,
    settings: Settings,
    logins: Logins,
    queue_schema: QueueSchema,
) -> None:
    normal = make_queue(settings, queue_schema)
    job_id = await enqueue(engine, normal, NOTE_JOB)
    refusing = make_queue(logins.settings_for(logins.create("bypassrls")), queue_schema)
    handled: list[JobContext] = []

    async def handler(context: JobContext, payload: Note) -> None:
        handled.append(context)

    with pytest.raises(db.UnsafeDatabaseRole):
        await refusing.run_worker([Binding(NOTE_JOB, handler)], wait=False)

    assert handled == []
    assert not refusing.is_open
    await asyncio.sleep(0)
    assert pool_tasks() == []
    await normal.open()
    try:
        assert (await normal.job_status(job_id)).status == JobStatus.TODO
    finally:
        await normal.close()


# Q10: two businesses at once, and a replaced connection --------------------------


async def test_two_connections_enqueue_for_two_businesses_at_once(
    settings: Settings, queue_schema: QueueSchema
) -> None:
    """Both transactions hold their own business at the same moment, on two
    connections; each job gets its own and nothing crosses."""
    engine = create_async_engine(
        settings.engine_url, hide_parameters=True, pool_size=2, max_overflow=0
    )
    db.guard_against_bypass_role(engine)
    queue = make_queue(settings, queue_schema)
    first, second = uuid.uuid4(), uuid.uuid4()
    both_set = asyncio.Barrier(2)

    async def enqueue_for(business: uuid.UUID) -> JobId:
        async with session_scope(create_session_factory(engine)) as session:
            await apply_job_business(session, business)
            await both_set.wait()  # neither goes on until both have set theirs
            return await queue.enqueue(
                session, NOTE_JOB, business_id=business, payload=Note(note="x")
            )

    try:
        ids = await asyncio.gather(enqueue_for(first), enqueue_for(second))
        async with session_scope(create_session_factory(engine)) as session:
            await session.execute(
                text("select set_config('role', :r, true)"),
                {"r": queue_schema.queue_role},
            )
            found: dict[int, str] = dict(
                (
                    await session.execute(
                        text(
                            f"select id, args ->> 'business_id' from \"{queue_schema}\""
                            ".procrastinate_jobs where id = any(:ids)"
                        ),
                        {"ids": [int(i) for i in ids]},
                    )
                ).all()
            )
    finally:
        await engine.dispose()
    assert found == {int(ids[0]): str(first), int(ids[1]): str(second)}


async def test_a_replacement_pool_connection_is_checked_and_narrowed_again(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    queue_roles: QueueRoles,
    queue_schema: QueueSchema,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    decisions: list[str] = []
    real_decision = db.bypass_refusal

    def counting(facts: db.RoleFacts) -> str | None:
        decisions.append(facts.name)
        return real_decision(facts)

    monkeypatch.setattr(db, "bypass_refusal", counting)
    queue = make_queue(settings_via(proxy.start()), queue_schema)
    await queue.open()
    try:
        who = "select current_user::text as u, session_user::text as s"
        connector = queue._open_connector()
        first = await connector.execute_query_one_async(who)
        checked_before = len(decisions)
        proxy.kill_connections()  # the server "restarts": every connection is gone
        second = await connector.execute_query_one_async(who)
    finally:
        await queue.close()
    expected = {"u": queue_roles.queue_role, "s": queue_roles.login}
    assert first == expected and second == expected
    assert len(decisions) > checked_before  # the replacement was checked again

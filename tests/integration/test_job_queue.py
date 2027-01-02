"""The Procrastinate adapter against the local Postgres, in a throwaway schema.

Every test gets its own schema, `aibos_jobs_test_<run tag><24 hex>`, with the queue
installed in it and dropped afterwards, even when the test fails. The run tag is one per
pytest run (`queue_run_tag` in conftest.py): the session's teardown looks for this run's
names, and only this run's, and fails if one is left (T049). Nothing persistent is
created, nothing is touched in `public`, and parallel runs cannot see each other's
jobs. The tests connect as `DATABASE_URL`, the unprivileged `aibos_api` role (T006),
the way the API and the worker do, so they prove the queue mechanics and the real
grants (T019, ADR-018), not Row-Level Security.

THE MAINTENANCE SEAM: `maintenance_queue_schema` below is the only place that creates,
installs and drops a queue schema. `aibos_api` cannot create a schema, so the seam goes
through the admin path (`admin_sql` in conftest.py, `psql -U postgres` in the db
container). It installs the migration's own text, the verbatim Procrastinate schema and
the marked setup block (pins, grants, the enqueue function), with the one word
`procrastinate` replaced by the generated name. There is no second copy of the grants:
the seam's schema has exactly the real schema's ACLs, and `aibos_api` has no table right
in it. Raw rows go in on a connection that has done `SET ROLE aibos_queue`, or through
`admin_sql`.

Parity with `apps/api/tests/test_jobs.py`: every run case there (success, fail-once,
max_attempts, permanent error, no handler, scope around the handler, handler inside the
scope, scope that cannot be entered) has a same-named case here. Fake-only: the
enqueue rejection cases (missing or string `business_id`, wrong model, oversize or
unwritable payload, unknown definition), the retry-wait-ignored case and the
port-conformity check. They run the shared `validate_enqueue`, which the real adapter
calls before it touches the session. Real-only: transaction and rollback, `search_path`,
schema isolation and grants, raw rows with a bad envelope, the builtin-task row, the
retry wait, the adapter's lifecycle, the enqueue refusals and the seam's cleanup. An
autouse fixture checks that no `procrastinate` relation or type exists in `public`
before and after each test.

T033 adds the real business scope: the handler's session carries the job's business in
its own transaction, commits and rolls back with the job, and a scope that cannot open
is a retried failure that leaks no secret (the S2 to S5 sections at the end of this
file). Since T076 that scope always has its job principal (ADR-020): every handler here
runs as a throwaway job role `t047j_<hex>`, NOLOGIN, granted to the throwaway login with
SET only (`create_job_role`), with the two grants the principal migration gives
`aibos_job` on the queue schema (`job_grants_sql`). No handler runs as the login.

This file imports `procrastinate` once, to put a job in the queue without the port
(AC 10). `test_queue_schema.py` and `test_queue_role_guard.py` import the seam from
here.
"""

import logging
import os
import re
import secrets
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Self

import anyio
import procrastinate
import psycopg
import pytest
from aibos_api.core.db import (
    CONNECT_TIMEOUT_SECONDS,
    create_engine,
    create_session_factory,
    is_database_unavailable,
    session_scope,
)
from aibos_api.core.jobs.business import (
    JobPrincipalChanged,
    apply_job_business,
    business_scope,
)
from aibos_api.core.jobs.port import (
    Binding,
    BusinessScope,
    JobContext,
    JobDefinition,
    JobError,
    JobId,
    JobNotFound,
    JobQueueUnavailable,
    JobRejected,
    JobStatus,
    PermanentJobError,
)
from aibos_api.core.jobs.procrastinate_adapter import (
    ProcrastinateJobQueue,
    build_connect_kwargs,
)
from aibos_api.core.settings import Settings, load_settings
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_workers.sample import PING, PingPayload
from aibos_workers.worker import HANDLERS, run
from pydantic import BaseModel, SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.conftest import engine_without_connect_check

pytestmark = pytest.mark.anyio

PREFIX = "aibos_jobs_test_"
REPO_ROOT = Path(__file__).resolve().parents[2]
QUEUE_MIGRATION_GLOB = "*_procrastinate_schema.sql"
ROLE_MIGRATION_GLOB = "*_queue_role.sql"
VERBATIM_BEGIN = (
    "-- >>> BEGIN procrastinate 3.12.0 schema.sql (verbatim; do not edit) >>>\n"
)
VERBATIM_END = "-- <<< END procrastinate 3.12.0 schema.sql <<<\n"
SETUP_BEGIN = "-- >>> BEGIN T019 setup block >>>\n"
SETUP_END = "-- <<< END T019 setup block <<<\n"
BUSINESS = uuid.UUID("33333333-3333-4333-8333-333333333333")


class Note(BaseModel):
    note: str


NOTE_JOB = JobDefinition(name="test.note", payload_model=Note, max_attempts=3)
TWICE_JOB = JobDefinition(name="test.twice", payload_model=Note, max_attempts=2)
EXTRA_JOB = JobDefinition(name="test.extra", payload_model=Note)
SLOW_JOB = JobDefinition(
    name="test.slow", payload_model=Note, max_attempts=3, retry_wait_seconds=3600
)
ALL_JOBS = [NOTE_JOB, TWICE_JOB, EXTRA_JOB, SLOW_JOB, PING]


class Calls:
    def __init__(
        self,
        fail_times: int = 0,
        error: Exception | None = None,
        events: list[str] | None = None,
    ) -> None:
        self.calls: list[tuple[JobContext, Note]] = []
        self.fail_times = fail_times
        self.error = error or RuntimeError("boom")
        self.events = events if events is not None else []  # shared with the scope

    async def __call__(self, context: JobContext, payload: Note) -> None:
        self.events.append("handler")
        self.calls.append((context, payload))
        if len(self.calls) <= self.fail_times:
            raise self.error


class ScopeLog:
    """A business scope that logs enter and exit into a list the handler shares.

    It yields an unbound `AsyncSession` (the handler under test never uses it) and
    keeps each in `sessions`."""

    def __init__(
        self, events: list[str] | None = None, fail_on_enter: bool = False
    ) -> None:
        self.events = events if events is not None else []
        self.business_ids: list[uuid.UUID] = []
        self.sessions: list[AsyncSession] = []
        self.fail_on_enter = fail_on_enter

    @asynccontextmanager
    async def __call__(self, business_id: uuid.UUID) -> AsyncIterator[AsyncSession]:
        if self.fail_on_enter:
            raise RuntimeError("cannot enter")
        session = AsyncSession()
        self.business_ids.append(business_id)
        self.sessions.append(session)
        self.events.append("enter")
        try:
            yield session
        finally:
            self.events.append("exit")
            await session.close()


def connect_args(settings: Settings, schema: str | None = None) -> dict[str, Any]:
    """The adapter's connection keywords: the tests connect as the worker does."""
    return build_connect_kwargs(settings.engine_url, schema=schema)


def queue_migration_text() -> str:
    """The text of the queue schema migration (there is exactly one)."""
    (path,) = (REPO_ROOT / "supabase/migrations").glob(QUEUE_MIGRATION_GLOB)
    return path.read_text(encoding="utf-8")


def later_queue_migrations() -> list[str]:
    """The texts of every queue migration after the first, oldest first (none today).

    A Procrastinate upgrade is a new migration named `*_procrastinate_<something>.sql`
    (docs/runbooks/job-queue.md). The seam installs them all, in order, so the throwaway
    schemas are what the code runs against and not the 3.12.0 install alone."""
    first = next((REPO_ROOT / "supabase/migrations").glob(QUEUE_MIGRATION_GLOB))
    later = sorted(
        path
        for path in (REPO_ROOT / "supabase/migrations").glob("*_procrastinate_*.sql")
        if path.name > first.name
    )
    return [path.read_text(encoding="utf-8") for path in later]


def role_migration_text() -> str:
    """The text of the queue role migration (there is exactly one)."""
    (path,) = (REPO_ROOT / "supabase/migrations").glob(ROLE_MIGRATION_GLOB)
    return path.read_text(encoding="utf-8")


def between(text_: str, begin: str, end: str) -> str:
    """The text between two marker lines, exactly as written."""
    assert text_.count(begin) == 1 and text_.count(end) == 1, "marker lines changed"
    return text_.split(begin, 1)[1].split(end, 1)[0]


def switch_names(
    sql: str, *, queue_role: str, api_role: str, schema: str | None = None
) -> str:
    """The migration's SQL aimed at throwaway objects: the one place that renames.

    The tests never touch the real `aibos_queue`, `aibos_api` or `procrastinate` on the
    shared database (other branches' tests run there). They install the migration's own
    text with these three words switched to generated names. There is no second copy of
    the SQL.
    """
    for name in (queue_role, api_role, schema or "x"):
        assert re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", name)
    sql = re.sub(r"\baibos_queue\b", queue_role, sql)
    sql = re.sub(r"\baibos_api\b", api_role, sql)
    if schema is not None:
        sql = re.sub(r"\bprocrastinate\b", schema, sql)
    return sql


@dataclass(frozen=True)
class QueueRoles:
    """A throwaway queue role and a throwaway login that plays `aibos_api`."""

    queue_role: str
    login: str
    password: str


def create_queue_roles(admin_sql: Callable[[str], list[str]]) -> QueueRoles:
    """Make the throwaway login (T043: it plays the WORKER's login, so it may not SET
    ROLE `authenticated`: the worker side refuses a login that can), then run the role
    migration's own text for the throwaway names. That creates the queue role and grants
    it to the login with SET only."""
    tag = secrets.token_hex(5)
    roles = QueueRoles(f"t019q_{tag}", f"t019l_{tag}", secrets.token_hex(16))
    try:
        admin_sql(
            f"create role {roles.login} login nosuperuser nobypassrls nocreatedb"
            f" nocreaterole noreplication noinherit password '{roles.password}';\n"
            + switch_names(
                role_migration_text(),
                queue_role=roles.queue_role,
                api_role=roles.login,
            )
        )
    except BaseException:
        drop_queue_roles(admin_sql, roles)
        raise
    return roles


def drop_queue_roles(admin_sql: Callable[[str], list[str]], roles: QueueRoles) -> None:
    """Drop the throwaway roles. Every schema that granted them something is dropped
    first (its fixture is torn down earlier), or Postgres refuses to drop the role."""
    for name in (roles.queue_role, roles.login):
        assert name.startswith(("t019q_", "t019l_"))
    admin_sql(
        f"drop role if exists {roles.login};\ndrop role if exists {roles.queue_role};\n"
    )


def create_job_role(admin_sql: Callable[[str], list[str]], login: str) -> str:
    """A throwaway job role `t047j_<hex>`, in the shape the role migration gives
    `aibos_job`: NOLOGIN, no attribute, granted to the throwaway `login` with SET only
    (INHERIT and ADMIN false). Drop it with `drop_job_role`, after every schema that
    granted it something."""
    assert login.startswith("t019l_")
    name = f"t047j_{secrets.token_hex(5)}"
    try:
        admin_sql(
            f"create role {name} nologin nosuperuser nobypassrls nocreatedb "
            "nocreaterole noreplication noinherit;\n"
            f"grant {name} to {login} with inherit false;\n"
            f"grant {name} to {login} with set true;\n"
            f"grant {name} to {login} with admin false;"
        )
    except BaseException:
        drop_job_role(admin_sql, name)
        raise
    return name


def drop_job_role(admin_sql: Callable[[str], list[str]], name: str) -> None:
    """Drop the throwaway job role `name`, and only a `t047j_` name; then check it is
    gone."""
    assert re.fullmatch(r"t047j_[0-9a-f]{10}", name)
    admin_sql(f"drop role if exists {name};")
    assert admin_sql(f"select count(*) from pg_roles where rolname = '{name}'") == ["0"]


def job_grants_sql(schema: str, job_role: str) -> str:
    """The principal migration's two grants to `aibos_job` on the queue schema (USAGE,
    and EXECUTE on `aibos_enqueue_v1`), the WhatsApp migration's one (EXECUTE on
    `aibos_enqueue_v2`) and T379's file as it is (the two lane-aware functions), for a
    throwaway schema and job role."""
    (lanes,) = (REPO_ROOT / "supabase/migrations").glob(
        "*_enqueue_lanes_job_grants.sql"
    )
    lanes_sql = re.sub(r"\baibos_job\b", job_role, lanes.read_text(encoding="utf-8"))
    assert re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", schema)
    lanes_sql = re.sub(r"\bprocrastinate\b", schema, lanes_sql)
    return (
        f'grant usage on schema "{schema}" to {job_role};\n'
        f'grant execute on function "{schema}".aibos_enqueue_v1(text, jsonb)'
        f" to {job_role};\n"
        # T315: the WhatsApp migration's grant of the delayed, deduplicated enqueue
        f'grant execute on function "{schema}".aibos_enqueue_v2'
        f"(text, jsonb, text, double precision) to {job_role};\n" + lanes_sql
    )


def login_settings(settings: Settings, roles: QueueRoles) -> Settings:
    """The real settings, but logging in as the throwaway login. The login is
    worker-shaped (T043: it holds the job and queue roles, not `authenticated`), so it
    is the worker's login here too: `worker_database_url` carries the same value."""
    url = settings.engine_url.set(username=roles.login, password=roles.password)
    value = SecretStr(url.render_as_string(hide_password=False))
    return settings.model_copy(
        update={"database_url": value, "worker_database_url": value}
    )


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
    assert all(secret not in part for part in texts)
    assert all("postgresql://" not in part for part in texts)


class QueueSchema(str):
    """The name of a throwaway queue schema, which knows its queue role."""

    queue_role: str

    def __new__(cls, name: str, queue_role: str) -> Self:
        made = super().__new__(cls, name)
        made.queue_role = queue_role
        return made


def queue_schema_sql(name: str, roles: QueueRoles) -> str:
    """The SQL that creates and installs the throwaway schema `name`: the migration's
    verbatim library schema, then the setup block (and any later queue migration), with
    the schema, queue role and API login names switched (`switch_names`)."""
    verbatim = between(queue_migration_text(), VERBATIM_BEGIN, VERBATIM_END)
    setup = between(queue_migration_text(), SETUP_BEGIN, SETUP_END)
    return (
        "begin;\n"
        f'create schema "{name}";\n'
        f'set local search_path to "{name}";\n'
        f"{verbatim}\n"
        + "\n".join(
            switch_names(
                text_, queue_role=roles.queue_role, api_role=roles.login, schema=name
            )
            for text_ in [setup, *later_queue_migrations()]
        )
        + "\ncommit;\n"
    )


def queue_schema_name(run_tag: str) -> str:
    """THE NAME of a throwaway queue schema: no other code formats one. The prefix, the
    run's tag (8 hex), 24 random hex digits: exactly `^aibos_jobs_test_[0-9a-f]{32}$`,
    the shape the tenant-isolation self-check tolerates (T047, do not change it)."""
    assert re.fullmatch(r"[0-9a-f]{8}", run_tag)
    return f"{PREFIX}{run_tag}{uuid.uuid4().hex[:24]}"


def install_queue_schema(
    admin_sql: Callable[[str], list[str]], roles: QueueRoles, run_tag: str
) -> QueueSchema:
    """Create and install one throwaway queue schema, as `postgres`; return its name."""
    name = queue_schema_name(run_tag)
    try:
        admin_sql(queue_schema_sql(name, roles))
    except BaseException:
        drop_queue_schema(admin_sql, name)  # the transaction rolled back: a no-op
        raise
    return QueueSchema(name, roles.queue_role)


class SchemaPool:
    """Throwaway queue schemas made a few at a time, handed out one per test, and all
    dropped together when the module ends.

    Each admin call costs a `docker exec`, which dominates a test's setup; installing
    a batch in one call and dropping the batch in one call keeps the integration stage
    inside its time budget. Every test still gets its own fresh schema, which nothing
    else has touched (workers fetch every job in a schema, so schemas are not shared).

    The call that installs the next batch first drops every schema already handed out:
    tests run one after another and a test's fixtures are torn down before the next
    test's `take()`, so those schemas have no user left (a test must not hold two). At
    most one batch is alive at a time, so a killed run leaves at most one batch per
    module instead of all of the module's (T049).
    """

    BATCH = 8

    def __init__(
        self,
        admin_sql: Callable[[str], list[str]],
        roles: QueueRoles,
        run_tag: str,
        job_role: str | None = None,
    ) -> None:
        self._admin_sql, self._roles, self._run_tag = admin_sql, roles, run_tag
        self._job_role = job_role  # when given, every schema grants it `job_grants_sql`
        # alive, or maybe: dropped at the next batch or on close
        self._made: list[str] = []
        self._free: list[QueueSchema] = []
        self._taken_by: dict[str, str] = {}  # schema -> the test that took it
        self.one_per_test = True  # a test that takes two would lose the first (below)

    def _drops(self) -> str:
        assert all(
            re.fullmatch(rf"{PREFIX}{self._run_tag}[0-9a-f]{{24}}", n)
            for n in self._made
        )
        return "\n".join(f'drop schema if exists "{n}" cascade;' for n in self._made)

    @staticmethod
    def _current_test() -> str:
        """The running test's id, without the setup/call/teardown suffix."""
        return os.environ.get("PYTEST_CURRENT_TEST", "").rsplit(" (", 1)[0]

    def take(self) -> QueueSchema:
        current = self._current_test()
        if not self._free:
            held = [n for n in self._made if self._taken_by.get(n) == current]
            assert not (self.one_per_test and current and held), (
                "this test already holds a schema from the pool, and the next batch "
                "would drop it: a test takes one pool schema (use install_queue_schema)"
            )
            names = [queue_schema_name(self._run_tag) for _ in range(self.BATCH)]
            stale = self._drops()
            self._made += names  # known before the call, so a failed call is cleaned up
            self._admin_sql(
                stale
                + "\n"
                + "\n".join(
                    queue_schema_sql(name, self._roles)
                    + (job_grants_sql(name, self._job_role) if self._job_role else "")
                    for name in names
                )
            )
            self._made = names
            self._free = [QueueSchema(n, self._roles.queue_role) for n in names]
        taken = self._free.pop()
        self._taken_by[taken] = current
        return taken

    def close(self) -> None:
        if self._made:
            self._admin_sql(self._drops())
            self._made = []
            self._free = []
            self._taken_by = {}


def drop_queue_schema(admin_sql: Callable[[str], list[str]], name: str) -> None:
    """Drop the schema a test generated, and only a schema with the test prefix."""
    assert name.startswith(PREFIX)
    admin_sql(f'drop schema if exists "{name}" cascade;')


@asynccontextmanager
async def maintenance_queue_schema(
    admin_sql: Callable[[str], list[str]], roles: QueueRoles, run_tag: str
) -> AsyncIterator[QueueSchema]:
    """THE MAINTENANCE SEAM: create, install and drop one throwaway queue schema.

    Runs on the admin path, as `postgres`, through `install_queue_schema`. It drops the
    schema it generated, and nothing else, in a `finally`.
    """
    schema = install_queue_schema(admin_sql, roles, run_tag)
    try:
        yield schema
    finally:
        drop_queue_schema(admin_sql, schema)


@pytest.fixture(scope="module")
def queue_roles(admin_sql: Callable[[str], list[str]]) -> Iterator[QueueRoles]:
    """The module's throwaway queue role and API login, dropped when it ends."""
    roles = create_queue_roles(admin_sql)
    try:
        yield roles
    finally:
        drop_queue_roles(admin_sql, roles)


@pytest.fixture(scope="module")
def job_role(
    admin_sql: Callable[[str], list[str]], queue_roles: QueueRoles
) -> Iterator[str]:
    """The module's throwaway job role (T076). Requested by `schema_pool`, so it is
    dropped after the schemas that grant to it and before the login."""
    name = create_job_role(admin_sql, queue_roles.login)
    try:
        yield name
    finally:
        drop_job_role(admin_sql, name)


@pytest.fixture(scope="module")
def schema_pool(
    admin_sql: Callable[[str], list[str]],
    queue_roles: QueueRoles,
    queue_run_tag: str,
    job_role: str,
) -> Iterator[SchemaPool]:
    """The module's throwaway schemas, all dropped when it ends, even on failure. Each
    one grants the job role what `aibos_job` has on the real queue schema."""
    pool = SchemaPool(admin_sql, queue_roles, queue_run_tag, job_role=job_role)
    try:
        yield pool
    finally:
        pool.close()


@pytest.fixture
def settings(queue_roles: QueueRoles) -> Settings:
    """Overrides conftest's: every test in this module logs in as the throwaway login,
    which has exactly what `aibos_api` has after the migration."""
    return login_settings(load_settings(), queue_roles)


@pytest.fixture
async def engine(scope_engine: AsyncEngine) -> AsyncEngine:
    """Overrides conftest's: the throwaway login is worker-shaped (T043, it holds the
    queue and job roles), so the engine every test here uses carries the worker guard;
    the API's guard refuses a login that is a member of those roles."""
    return scope_engine


async def raw_defer(
    settings: Settings, schema: QueueSchema, task_name: str, **kwargs: Any
) -> int:
    """Put a job in the queue without the port, on the test's own connection.

    As the worker's role: the login has no right to the queue functions.
    """
    app = procrastinate.App(connector=procrastinate.PsycopgConnector())
    async with await psycopg.AsyncConnection.connect(
        **connect_args(settings, schema), autocommit=True
    ) as own_connection:
        await own_connection.execute(f'set role "{schema.queue_role}"')
        return await app.configure_task(
            task_name, allow_unknown=True, connection=own_connection
        ).defer_async(**kwargs)


@pytest.fixture(autouse=True)
async def nothing_of_the_queue_in_public(settings: Settings) -> AsyncIterator[None]:
    """Fails a test that left (or found) queue tables or types in `public`."""

    async with await psycopg.AsyncConnection.connect(
        **connect_args(settings), autocommit=True
    ) as connection:

        async def count() -> int:
            row = await (
                await connection.execute(
                    "select (select count(*) from pg_class c join pg_namespace n"
                    " on n.oid = c.relnamespace where n.nspname = 'public'"
                    " and c.relname like 'procrastinate%')"
                    " + (select count(*) from pg_type t join pg_namespace n"
                    " on n.oid = t.typnamespace where n.nspname = 'public'"
                    " and t.typname like 'procrastinate%')"
                )
            ).fetchone()
            assert row is not None
            return int(row[0])

        assert await count() == 0
        yield
        assert await count() == 0


@pytest.fixture
async def queue_schema(schema_pool: SchemaPool) -> QueueSchema:
    return schema_pool.take()


@pytest.fixture
async def make_queue(
    settings: Settings, queue_schema: QueueSchema
) -> AsyncIterator[Callable[..., ProcrastinateJobQueue]]:
    """Adapters on the test schema. Each one is closed (its pool) afterwards. Extra
    keyword arguments (`clock=`) go to the adapter."""
    made: list[ProcrastinateJobQueue] = []

    def build(
        definitions: list[JobDefinition[Any]], **extra: Any
    ) -> ProcrastinateJobQueue:
        queue = ProcrastinateJobQueue(
            settings,
            definitions,
            schema=queue_schema,
            queue_role=queue_schema.queue_role,
            **extra,
        )
        made.append(queue)
        return queue

    yield build
    for queue in made:
        await queue.close()


@pytest.fixture
async def queue(
    make_queue: Callable[..., ProcrastinateJobQueue],
) -> ProcrastinateJobQueue:
    """An adapter with its pool open: it can enqueue, run a worker and read status."""
    opened = make_queue(ALL_JOBS)
    await opened.open()
    return opened


@pytest.fixture
def job_scope(scope_engine: AsyncEngine, job_role: str) -> BusinessScope:
    """The real business scope, on the module's worker-guarded engine (the throwaway
    login): every handler runs as the module's throwaway job role (T076)."""
    return business_scope(scope_engine, job_role=job_role)


async def enqueue(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    job: JobDefinition[Any],
    payload: BaseModel | None = None,
    business_id: uuid.UUID = BUSINESS,
) -> JobId:
    """What a caller does: the job's business, then enqueue, in one transaction."""
    async with session_scope(create_session_factory(engine)) as session:
        await apply_job_business(session, business_id)
        return await queue.enqueue(
            session, job, business_id=business_id, payload=payload or Note(note="a")
        )


def as_queue_role(schema: QueueSchema) -> Any:
    return text("select set_config('role', :role, true)").bindparams(
        role=schema.queue_role
    )


async def count_jobs(engine: AsyncEngine, schema: QueueSchema) -> int:
    """Counted as the queue role: the login itself has no right to the table."""
    async with session_scope(create_session_factory(engine)) as session:
        await session.execute(as_queue_role(schema))
        result = await session.execute(
            text(f'select count(*) from "{schema}".procrastinate_jobs')
        )
        return int(result.scalar_one())


# AC 6: enqueue joins the caller's transaction (real-only) ----------------------


async def test_a_job_enqueued_in_a_scope_exists_after_the_scope_commits(
    engine: AsyncEngine,
    queue_schema: QueueSchema,
    make_queue: Callable[..., ProcrastinateJobQueue],
) -> None:
    enqueue_only = make_queue(ALL_JOBS)  # never opened: a pool-based defer would fail
    job_id = await enqueue(engine, enqueue_only, NOTE_JOB)

    async with session_scope(create_session_factory(engine)) as session:
        await session.execute(as_queue_role(queue_schema))
        row = (
            await session.execute(
                text(
                    f'select status::text, task_name, args from "{queue_schema}"'
                    ".procrastinate_jobs where id = :id"
                ),
                {"id": job_id},
            )
        ).one()
    assert row[0] == "todo"
    assert row[1] == "test.note"
    assert row[2] == {"business_id": str(BUSINESS), "payload": {"note": "a"}}


async def test_a_job_enqueued_in_a_scope_that_raises_leaves_no_row(
    engine: AsyncEngine,
    queue_schema: QueueSchema,
    make_queue: Callable[..., ProcrastinateJobQueue],
) -> None:
    enqueue_only = make_queue(ALL_JOBS)
    with pytest.raises(RuntimeError, match="boom"):
        async with session_scope(create_session_factory(engine)) as session:
            await apply_job_business(session, BUSINESS)
            await enqueue_only.enqueue(
                session, NOTE_JOB, business_id=BUSINESS, payload=Note(note="a")
            )
            raise RuntimeError("boom")
    assert await count_jobs(engine, queue_schema) == 0


async def test_enqueue_leaves_the_search_path_as_it_found_it(
    engine: AsyncEngine, make_queue: Callable[..., ProcrastinateJobQueue]
) -> None:
    enqueue_only = make_queue(ALL_JOBS)
    read = text("select current_setting('search_path')")
    async with session_scope(create_session_factory(engine)) as session:
        before = (await session.execute(read)).scalar_one()
        await apply_job_business(session, BUSINESS)
        await enqueue_only.enqueue(
            session, NOTE_JOB, business_id=BUSINESS, payload=Note(note="a")
        )
        after = (await session.execute(read)).scalar_one()
    assert before == after


async def test_an_enqueue_to_a_queue_that_is_not_there_is_the_queue_unavailable(
    engine: AsyncEngine, settings: Settings
) -> None:
    """A missing queue schema is the deployment's fault, not a refusal of the job: the
    caller sees `JobQueueUnavailable` (it may retry), and its transaction carries on."""
    missing = ProcrastinateJobQueue(
        settings, ALL_JOBS, schema=f"{PREFIX}missing_{uuid.uuid4().hex}"
    )
    read = text("select current_setting('search_path'), current_user")
    async with session_scope(create_session_factory(engine)) as session:
        before = (await session.execute(read)).one()
        await apply_job_business(session, BUSINESS)
        with pytest.raises(JobQueueUnavailable) as raised:
            await missing.enqueue(
                session, NOTE_JOB, business_id=BUSINESS, payload=Note(note="secret-d")
            )
        assert "secret-d" not in str(raised.value) and str(BUSINESS) not in str(
            raised.value
        )
        assert (await session.execute(read)).one() == before
        assert (await session.execute(text("select 1"))).scalar_one() == 1


async def test_an_enqueue_on_a_dropped_connection_is_the_queue_unavailable(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    queue_schema: QueueSchema,
    make_queue: Callable[..., Any],
) -> None:
    """The proxy kills the connection mid-transaction: that is not a refused job."""
    enqueue_only = make_queue(ALL_JOBS)
    engine = create_engine(settings_via(proxy.start()), login="worker")
    try:
        with pytest.raises(JobQueueUnavailable) as raised:
            async with session_scope(create_session_factory(engine)) as session:
                await apply_job_business(session, BUSINESS)
                proxy.kill_connections()
                await enqueue_only.enqueue(
                    session, NOTE_JOB, business_id=BUSINESS, payload=Note(note="a")
                )
        assert "secret" not in str(raised.value)
    finally:
        await engine.dispose()


# AC 14 and 15: enqueue goes through the function, and refuses what it must -----------


async def test_the_adapter_no_longer_defers_through_the_library() -> None:
    source = (
        REPO_ROOT / "apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py"
    ).read_text(encoding="utf-8")
    assert "configure_task" not in source
    assert "_SET_SEARCH_PATH" not in source
    assert "aibos_enqueue_v3" in source


READ_STATE = text("select current_user, current_setting('search_path')")


async def assert_refused_and_usable(
    session: AsyncSession,
    before: Any,
    refused: pytest.ExceptionInfo[JobRejected],
    *names: object,
) -> None:
    """The refusal names no secret and the caller's transaction carries on as before."""
    for name in names:
        assert str(name) not in str(refused.value)
    assert (await session.execute(text("select 1"))).scalar_one() == 1
    assert tuple((await session.execute(READ_STATE)).one()) == tuple(before)


async def test_an_enqueue_with_no_job_business_is_refused_and_queues_nothing(
    engine: AsyncEngine, queue_schema: QueueSchema, make_queue: Callable[..., Any]
) -> None:
    enqueue_only = make_queue(ALL_JOBS)
    async with session_scope(create_session_factory(engine)) as session:
        before = (await session.execute(READ_STATE)).one()
        with pytest.raises(JobRejected) as refused:
            await enqueue_only.enqueue(
                session, NOTE_JOB, business_id=BUSINESS, payload=Note(note="secret-a")
            )
        await assert_refused_and_usable(session, before, refused, "secret-a", BUSINESS)
    assert await count_jobs(engine, queue_schema) == 0


async def test_an_enqueue_for_another_business_than_the_one_set_is_refused(
    engine: AsyncEngine, queue_schema: QueueSchema, make_queue: Callable[..., Any]
) -> None:
    enqueue_only = make_queue(ALL_JOBS)
    other = uuid.uuid4()
    async with session_scope(create_session_factory(engine)) as session:
        before = (await session.execute(READ_STATE)).one()
        await apply_job_business(session, BUSINESS)
        before = (await session.execute(READ_STATE)).one()
        with pytest.raises(JobRejected) as refused:
            await enqueue_only.enqueue(
                session, NOTE_JOB, business_id=other, payload=Note(note="secret-b")
            )
        await assert_refused_and_usable(
            session, before, refused, "secret-b", BUSINESS, other
        )
    assert await count_jobs(engine, queue_schema) == 0


@pytest.fixture
def login_may_be_a_user(
    admin_sql: Callable[[str], list[str]], queue_roles: QueueRoles
) -> Iterator[None]:
    """The throwaway login plays the worker's (T043: no `authenticated`); a test that
    needs a user session on its engine lends it the right, and takes it back."""
    admin_sql(f"grant authenticated to {queue_roles.login} with set true")
    try:
        yield
    finally:
        admin_sql(f"revoke authenticated from {queue_roles.login}")


async def test_an_enqueue_inside_a_user_session_is_refused_even_with_the_setting_set(
    settings: Settings,
    queue_schema: QueueSchema,
    make_queue: Callable[..., Any],
    login_may_be_a_user: None,
) -> None:
    enqueue_only = make_queue(ALL_JOBS)
    context = UserContext(user_id=uuid.uuid4())
    engine = engine_without_connect_check(settings)
    try:
        await refused_in_a_user_session(engine, queue_schema, enqueue_only, context)
    finally:
        await engine.dispose()


async def refused_in_a_user_session(
    engine: AsyncEngine,
    queue_schema: QueueSchema,
    enqueue_only: Any,
    context: UserContext,
) -> None:
    async with user_session_scope(create_session_factory(engine), context) as session:
        # Any role can set a custom setting: even with the job's business set and its
        # marker right, `authenticated` cannot execute the function (owner decision
        # 2026-11-28, threat 1).
        await apply_job_business(session, BUSINESS)
        before = (await session.execute(READ_STATE)).one()
        assert before[0] == "authenticated"
        with pytest.raises(JobRejected) as refused:
            await enqueue_only.enqueue(
                session, NOTE_JOB, business_id=BUSINESS, payload=Note(note="secret-c")
            )
        await assert_refused_and_usable(
            session, before, refused, "secret-c", BUSINESS, context.user_id
        )
    assert await count_jobs(engine, queue_schema) == 0


async def test_the_database_refusing_the_job_is_a_job_rejected_and_nothing_more(
    engine: AsyncEngine, queue_schema: QueueSchema, make_queue: Callable[..., Any]
) -> None:
    """Claims that match, but the function refuses the payload (over 8 KB): the driver's
    text, with its statement, is not chained to what the caller sees."""
    enqueue_only = make_queue(ALL_JOBS)
    async with session_scope(create_session_factory(engine)) as session:
        await apply_job_business(session, BUSINESS)
        before = (await session.execute(READ_STATE)).one()
        with pytest.raises(JobRejected) as refused:
            await enqueue_only.enqueue(
                session, NOTE_JOB, business_id=BUSINESS, payload=Note(note="x" * 9000)
            )
        assert refused.value.__cause__ is None and refused.value.__context__ is None
        await assert_refused_and_usable(session, before, refused, "xxxxx")
    assert await count_jobs(engine, queue_schema) == 0


# AC 7: the worker runs the sample job end to end -------------------------------


async def test_the_worker_runs_the_sample_job_end_to_end(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    caplog: pytest.LogCaptureFixture,
) -> None:
    business = uuid.uuid4()
    job_id = await enqueue(
        engine, queue, PING, PingPayload(note="hello"), business_id=business
    )
    scope = ScopeLog()
    with caplog.at_level(logging.INFO, logger="aibos_workers"):
        await run(queue, scope=scope, wait=False)

    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.SUCCEEDED, 1)
    (entry,) = [r for r in caplog.records if r.getMessage() == "sample job ran"]
    assert entry.fields["business_id"] == str(business)  # type: ignore[attr-defined]
    assert entry.fields["job_id"] == job_id  # type: ignore[attr-defined]
    assert scope.business_ids == [business]
    assert scope.events == ["enter", "exit"]
    # T206 binds `sources.extract` beside the sample, T207 `sources.read_website`,
    # T315 `channels.whatsapp_turn`, T306 `simulation.scenario`, T455
    # `billing.close_period`, T457 `billing.collect`, T460 `billing.save_card`, T331
    # `calendar.reconcile`, T384 `retention.clean`.
    assert {b.definition.name for b in HANDLERS} == {
        PING.name,
        "billing.close_period",
        "billing.collect",
        "billing.save_card",
        "calendar.reconcile",
        "retention.clean",
        "sources.extract",
        "sources.read_website",
        "channels.whatsapp_turn",
        "simulation.scenario",
    }


# AC 9: the role that runs jobs has what it needs, explicitly ---------------------


async def test_the_worker_registers_and_the_triggers_write_events_as_the_queue_role(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    queue_roles: QueueRoles,
    admin_sql: Callable[[str], list[str]],
    job_scope: BusinessScope,
) -> None:
    seen: list[str] = []

    async def inside(context: JobContext, payload: Note) -> None:
        # Mid-run: this worker is registered, and the job is `doing`.
        seen.extend(
            admin_sql(f'select count(*) from "{queue_schema}".procrastinate_workers')
        )
        seen.extend(
            admin_sql(
                f'select status::text from "{queue_schema}".procrastinate_jobs'
                f" where id = {context.job_id}"
            )
        )

    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker([Binding(NOTE_JOB, inside)], job_scope, wait=False)

    assert seen == ["1", "doing"]
    events = admin_sql(
        f'select type::text from "{queue_schema}".procrastinate_events'
        f" where job_id = {job_id} order by id"
    )
    assert events == ["deferred", "started", "succeeded"]
    # The worker unregistered itself when it stopped.
    assert admin_sql(
        f'select count(*) from "{queue_schema}".procrastinate_workers'
    ) == ["0"]
    # Every one of those writes was made by the narrow role: no table right belongs to
    # the login, so the run could not have worked on anything else.
    login_rights = admin_sql(
        f"select has_table_privilege('{queue_roles.login}', "
        f"'\"{queue_schema}\".procrastinate_jobs', 'SELECT')"
    )
    assert login_rights == ["f"]


# Same-named cases as the fake's suite (AC 5, 8, 9) -----------------------------


async def test_a_success_runs_once_with_the_payload_and_the_business(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
) -> None:
    handler = Calls()
    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)

    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.SUCCEEDED, 1)
    ((context, payload),) = handler.calls
    assert payload == Note(note="a")
    assert (context.business_id, context.job_id, context.attempt, context.job_name) == (
        BUSINESS,
        job_id,
        1,
        "test.note",
    )
    assert isinstance(context.session, AsyncSession)


# `enqueue_once` (T315, ADR-032): one waiting job per lock, delayed on the db clock


async def enqueue_once(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    lock: str,
    *,
    job_role: str,
    delay: float = 0.0,
    business_id: uuid.UUID = BUSINESS,
) -> JobId | None:
    """As a job does: the business, then the job role, then the enqueue (the only
    callers of `aibos_enqueue_v4` are the webhook's and the turn's job sessions)."""
    async with session_scope(create_session_factory(engine)) as session:
        await apply_job_business(session, business_id)
        await session.execute(text(f"set local role {job_role}"))
        return await queue.enqueue_once(
            session,
            NOTE_JOB,
            business_id=business_id,
            payload=Note(note="a"),
            queueing_lock=lock,
            delay_seconds=delay,
        )


async def test_enqueue_once_keeps_one_waiting_job_per_business_and_lock(
    engine: AsyncEngine,
    job_role: str,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    admin_sql: Callable[[str], list[str]],
) -> None:
    other = uuid.UUID("44444444-4444-4444-8444-444444444444")
    first = await enqueue_once(engine, queue, "contact:1", job_role=job_role)
    again = await enqueue_once(engine, queue, "contact:1", job_role=job_role)
    assert first is not None and again is None  # no error, no second job
    assert await enqueue_once(engine, queue, "contact:2", job_role=job_role) is not None
    assert (
        await enqueue_once(
            engine, queue, "contact:1", business_id=other, job_role=job_role
        )
        is not None
    )
    assert await count_jobs(engine, queue_schema) == 3
    # the lock is stored in front of the business, so another business cannot block it
    locks = admin_sql(
        f'select queueing_lock from "{queue_schema}".procrastinate_jobs order by id'
    )
    assert locks == [
        f"{BUSINESS}:contact:1",
        f"{BUSINESS}:contact:2",
        f"{other}:contact:1",
    ]


async def test_enqueue_once_is_free_again_once_the_job_has_been_fetched(
    engine: AsyncEngine,
    job_role: str,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
) -> None:
    """The lock holds only while the job waits (`todo`): a job that is running or done
    does not block the next one, which is what lets a message that arrives while a turn
    runs wake a new turn instead of being lost."""
    handler = Calls()
    assert await enqueue_once(engine, queue, "contact:1", job_role=job_role) is not None
    assert await enqueue_once(engine, queue, "contact:1", job_role=job_role) is None
    await queue.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)
    assert len(handler.calls) == 1
    assert await enqueue_once(engine, queue, "contact:1", job_role=job_role) is not None


async def test_enqueue_once_delays_on_the_databases_clock_and_a_drained_run_skips_it(
    engine: AsyncEngine,
    job_role: str,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
    queue_schema: QueueSchema,
    admin_sql: Callable[[str], list[str]],
) -> None:
    handler = Calls()
    job_id = await enqueue_once(
        engine, queue, "contact:1", delay=600.0, job_role=job_role
    )
    assert job_id is not None
    (ahead,) = admin_sql(
        f'select extract(epoch from scheduled_at - now()) from "{queue_schema}"'
        f".procrastinate_jobs where id = {int(job_id)}"
    )
    assert 590 < float(ahead) <= 600
    await queue.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)
    assert handler.calls == []  # not due yet
    assert (await queue.job_status(job_id)).status is JobStatus.TODO


@pytest.mark.parametrize(
    ("lock", "delay"), [("", 0.0), ("x" * 129, 0.0), ("ok", -1.0), ("ok", 1e9)]
)
async def test_enqueue_once_refuses_a_bad_lock_or_delay_and_queues_nothing(
    engine: AsyncEngine,
    job_role: str,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    lock: str,
    delay: float,
) -> None:
    with pytest.raises(JobRejected):
        await enqueue_once(engine, queue, lock, delay=delay, job_role=job_role)
    assert await count_jobs(engine, queue_schema) == 0


async def test_enqueue_once_for_another_business_than_the_one_set_is_refused(
    engine: AsyncEngine,
    job_role: str,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
) -> None:
    other = uuid.UUID("44444444-4444-4444-8444-444444444444")
    with pytest.raises(JobRejected):
        async with session_scope(create_session_factory(engine)) as session:
            await apply_job_business(session, BUSINESS)
            await queue.enqueue_once(
                session,
                NOTE_JOB,
                business_id=other,
                payload=Note(note="a"),
                queueing_lock="contact:1",
            )
    assert await count_jobs(engine, queue_schema) == 0


async def test_a_job_scheduled_in_the_databases_future_is_not_fetched_in_a_drained_run(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    job_scope: BusinessScope,
    admin_sql: Callable[[str], list[str]],
) -> None:
    """Why a retry with no wait is stamped at a fixed past instant (T070). A job whose
    `scheduled_at` is in the database's future (what a stamp by the worker's clock
    becomes when the database clock is behind it) is not fetched again in a drained
    run: the run ends and the job is `todo`, never handled. Nothing of `aibos_api` is
    patched."""
    handler = Calls()
    job_id = await enqueue(engine, queue, NOTE_JOB)
    admin_sql(
        f'update "{queue_schema}".procrastinate_jobs'
        f" set scheduled_at = now() + interval '1 hour' where id = {int(job_id)}"
    )
    await queue.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)

    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.TODO, 0)
    assert handler.calls == []


def an_hour_ahead() -> datetime:
    """A worker clock one hour ahead of the real time: the direction that left a
    retried job `todo` (T062), and far past any real drift of the Docker VM's clock."""
    return datetime.now(UTC) + timedelta(hours=1)


async def test_a_retry_with_no_wait_runs_at_once_whatever_the_worker_clock_says(
    engine: AsyncEngine,
    make_queue: Callable[..., ProcrastinateJobQueue],
    job_scope: BusinessScope,
) -> None:
    """T070. The worker's clock is an hour ahead of the database's, and the retried job
    still runs again in the same drained run: its stamp is a fixed instant every
    database clock has passed, read back here as a literal (T049 Q3)."""
    skewed = make_queue(ALL_JOBS, clock=an_hour_ahead)
    await skewed.open()
    handler = Calls(fail_times=1)
    job_id = await enqueue(engine, skewed, NOTE_JOB)
    await skewed.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)

    snapshot = await skewed.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.SUCCEEDED, 2)
    assert [c.attempt for c, _ in handler.calls] == [1, 2]
    assert snapshot.scheduled_at == datetime(1970, 1, 1, tzinfo=UTC)


async def test_a_retry_with_a_wait_still_follows_the_worker_clock(
    engine: AsyncEngine,
    make_queue: Callable[..., ProcrastinateJobQueue],
    job_scope: BusinessScope,
) -> None:
    """T070's residual, pinned: a waited retry is stamped by the worker's clock, so a
    worker an hour ahead stamps an hour-long wait about two hours from the real now
    (a skew delays a waited retry; it never hangs one)."""
    skewed = make_queue(ALL_JOBS, clock=an_hour_ahead)
    await skewed.open()
    handler = Calls(fail_times=99)
    job_id = await enqueue(engine, skewed, SLOW_JOB)
    await skewed.run_worker([Binding(SLOW_JOB, handler)], job_scope, wait=False)

    snapshot = await skewed.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.TODO, 1)
    assert len(handler.calls) == 1
    assert snapshot.scheduled_at is not None
    assert snapshot.scheduled_at > datetime.now(UTC) + timedelta(minutes=110)


async def test_a_retry_stamped_at_the_epoch_does_not_jump_the_queue(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    job_scope: BusinessScope,
    admin_sql: Callable[[str], list[str]],
) -> None:
    """T070: the fetch orders by `priority, id`, not `scheduled_at`, so a job stamped
    1970-01-01 (what a retry with no wait gets) waits its turn behind an older job of
    the same priority. A Procrastinate upgrade that orders by `scheduled_at` fails
    this (runbook, upgrade step 7)."""
    handler = Calls()
    first = await enqueue(engine, queue, NOTE_JOB, Note(note="first"))
    second = await enqueue(engine, queue, NOTE_JOB, Note(note="second"))
    admin_sql(
        f'update "{queue_schema}".procrastinate_jobs'
        f" set scheduled_at = '1970-01-01T00:00:00Z' where id = {int(second)}"
    )
    await queue.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)

    assert [payload.note for _, payload in handler.calls] == ["first", "second"]
    assert [c.job_id for c, _ in handler.calls] == [first, second]


async def test_a_job_that_fails_once_then_succeeds_has_two_attempts(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
) -> None:
    handler = Calls(fail_times=1)
    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)

    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.SUCCEEDED, 2)
    assert [c.attempt for c, _ in handler.calls] == [1, 2]


async def test_max_attempts_is_the_total_number_of_handler_calls(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
) -> None:
    handler = Calls(fail_times=99)
    job_id = await enqueue(engine, queue, TWICE_JOB)
    await queue.run_worker([Binding(TWICE_JOB, handler)], job_scope, wait=False)

    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.FAILED, 2)
    assert len(handler.calls) == 2


async def test_a_retry_wait_defers_the_next_attempt_without_sleeping(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
) -> None:
    handler = Calls(fail_times=99)
    job_id = await enqueue(engine, queue, SLOW_JOB)
    await queue.run_worker([Binding(SLOW_JOB, handler)], job_scope, wait=False)

    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.TODO, 1)
    assert len(handler.calls) == 1  # the drained worker did not wait an hour
    assert snapshot.scheduled_at is not None
    assert snapshot.scheduled_at > datetime.now(UTC) + timedelta(minutes=50)


async def test_a_permanent_error_is_not_retried(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
) -> None:
    handler = Calls(fail_times=99, error=PermanentJobError("never"))
    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)

    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.FAILED, 1)
    assert len(handler.calls) == 1


async def test_a_job_with_no_handler_fails_once_and_does_not_stop_the_run(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
) -> None:
    handler = Calls()
    unhandled = await enqueue(engine, queue, EXTRA_JOB)  # the worker has no test.extra
    handled = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)

    first = await queue.job_status(unhandled)
    assert (first.status, first.attempts) == (JobStatus.FAILED, 1)
    assert (await queue.job_status(handled)).status == JobStatus.SUCCEEDED


async def test_the_scope_wraps_every_handler_call_and_exits_when_it_raises(
    engine: AsyncEngine, queue: ProcrastinateJobQueue
) -> None:
    events: list[str] = []
    handler = Calls(fail_times=99, events=events)
    await enqueue(engine, queue, TWICE_JOB)
    await queue.run_worker([Binding(TWICE_JOB, handler)], ScopeLog(events), wait=False)

    assert events == ["enter", "handler", "exit"] * 2


async def test_the_handler_runs_inside_the_scope(
    engine: AsyncEngine, queue: ProcrastinateJobQueue
) -> None:
    events: list[str] = []
    scope = ScopeLog(events)
    await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker([Binding(NOTE_JOB, Calls(events=events))], scope, wait=False)

    assert events == ["enter", "handler", "exit"]
    assert scope.business_ids == [BUSINESS]


async def test_the_handler_gets_the_scope_s_session_on_every_attempt(
    engine: AsyncEngine, queue: ProcrastinateJobQueue
) -> None:
    handler = Calls(fail_times=99)
    scope = ScopeLog()
    await enqueue(engine, queue, TWICE_JOB)
    await queue.run_worker([Binding(TWICE_JOB, handler)], scope, wait=False)

    assert len(scope.sessions) == len(handler.calls) == 2
    assert scope.sessions[0] is not scope.sessions[1]
    assert scope.events == ["enter", "exit", "enter", "exit"]  # once per attempt
    for (context, _), yielded in zip(handler.calls, scope.sessions, strict=True):
        assert context.session is yielded


async def test_a_scope_that_cannot_be_entered_means_the_handler_never_runs(
    engine: AsyncEngine, queue: ProcrastinateJobQueue
) -> None:
    handler = Calls()
    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker(
        [Binding(NOTE_JOB, handler)], ScopeLog(fail_on_enter=True), wait=False
    )

    assert handler.calls == []
    assert (await queue.job_status(job_id)).status == JobStatus.FAILED


async def test_the_status_of_a_job_that_does_not_exist_is_a_clear_error(
    queue: ProcrastinateJobQueue,
) -> None:
    with pytest.raises(JobNotFound):
        await queue.job_status(JobId(999_999_999))


# The adapter's lifecycle (real-only) ------------------------------------------


async def test_a_worker_can_run_twice_on_an_adapter_that_was_never_opened(
    engine: AsyncEngine,
    make_queue: Callable[..., ProcrastinateJobQueue],
    job_scope: BusinessScope,
) -> None:
    queue = make_queue(ALL_JOBS)
    first = await enqueue(engine, queue, PING, PingPayload(note="one"))
    await run(queue, scope=job_scope, wait=False)
    assert not queue.is_open  # run opened it, so run closed it

    second = await enqueue(engine, queue, PING, PingPayload(note="two"))
    await run(queue, scope=job_scope, wait=False)
    assert not queue.is_open

    await queue.open()
    assert (await queue.job_status(first)).status == JobStatus.SUCCEEDED
    assert (await queue.job_status(second)).status == JobStatus.SUCCEEDED


async def test_an_adapter_can_be_opened_again_after_it_was_closed(
    engine: AsyncEngine, make_queue: Callable[..., ProcrastinateJobQueue]
) -> None:
    queue = make_queue(ALL_JOBS)
    job_id = await enqueue(engine, queue, PING, PingPayload(note="one"))
    await queue.open()
    await queue.close()
    await queue.open()
    assert (await queue.job_status(job_id)).status == JobStatus.TODO
    await queue.close()
    assert not queue.is_open


# AC 10: a row that bypassed the port never reaches its handler (real-only) -------


@pytest.mark.parametrize(
    "stored",
    [
        {"payload": {"note": "a"}},
        {"business_id": "not-a-uuid", "payload": {"note": "a"}},
        {"business_id": None, "payload": {"note": "a"}},
        {"business_id": 5, "payload": {"note": "a"}},
        {"business_id": str(BUSINESS), "payload": {"unexpected": 1}},
        {"business_id": str(BUSINESS)},
    ],
    ids=[
        "missing business_id",
        "business_id not a uuid",
        "business_id null",
        "business_id a number",
        "payload of the wrong shape",
        "payload missing",
    ],
)
async def test_a_queued_job_without_a_valid_envelope_never_reaches_its_handler(
    settings: Settings,
    queue_schema: QueueSchema,
    queue: ProcrastinateJobQueue,
    stored: dict[str, Any],
) -> None:
    handler = Calls()
    scope = ScopeLog()
    raw_id = await raw_defer(settings, queue_schema, "test.note", **stored)
    await queue.run_worker([Binding(NOTE_JOB, handler)], scope, wait=False)

    snapshot = await queue.job_status(JobId(raw_id))
    assert (snapshot.status, snapshot.attempts) == (JobStatus.FAILED, 1)
    assert handler.calls == []
    assert scope.business_ids == [] and scope.events == []  # never entered


async def test_a_queued_builtin_task_name_does_not_run_and_deletes_nothing(
    engine: AsyncEngine,
    settings: Settings,
    queue_schema: QueueSchema,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
) -> None:
    handlers = [Binding(NOTE_JOB, Calls())]
    finished = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker(handlers, job_scope, wait=False)
    assert (await queue.job_status(finished)).status == JobStatus.SUCCEEDED

    # A plain INSERT: Procrastinate's own defer renames its shared builtin tasks.
    async with await psycopg.AsyncConnection.connect(
        **connect_args(settings, queue_schema), autocommit=True
    ) as own_connection:
        await own_connection.execute(f'set role "{queue_schema.queue_role}"')
        row = await (
            await own_connection.execute(
                "insert into procrastinate_jobs (queue_name, task_name, args) "
                "values ('default', 'procrastinate.builtin_tasks.remove_old_jobs', "
                """'{"max_hours": 0, "remove_failed": true}') returning id"""
            )
        ).fetchone()
    assert row is not None
    sweep = row[0]
    await queue.run_worker(handlers, job_scope, wait=False)

    swept = await queue.job_status(JobId(sweep))
    assert (swept.status, swept.attempts) == (JobStatus.FAILED, 1)
    # Procrastinate's own sweep would have deleted this finished job's row.
    assert (await queue.job_status(finished)).status == JobStatus.SUCCEEDED


# AC 11: the schema is isolated and nothing is left behind (real-only) ------------


async def test_the_queue_schema_is_closed_to_the_api_roles(
    engine: AsyncEngine, queue_schema: QueueSchema
) -> None:
    async with session_scope(create_session_factory(engine)) as session:
        grants = (
            await session.execute(
                text(
                    "select"
                    " has_schema_privilege('anon', :s, 'USAGE'),"
                    " has_schema_privilege('authenticated', :s, 'USAGE'),"
                    " has_table_privilege("
                    "'anon', :s || '.procrastinate_jobs', 'SELECT'),"
                    " has_table_privilege("
                    "'authenticated', :s || '.procrastinate_jobs', 'SELECT')"
                ),
                {"s": queue_schema},
            )
        ).one()
    assert tuple(grants) == (False, False, False, False)


async def test_the_seam_drops_its_schema_even_when_the_test_body_fails(
    engine: AsyncEngine,
    queue_roles: QueueRoles,
    admin_sql: Callable[[str], list[str]],
    queue_run_tag: str,
) -> None:
    with pytest.raises(RuntimeError, match="test body failed"):
        async with maintenance_queue_schema(
            admin_sql, queue_roles, queue_run_tag
        ) as name:
            raise RuntimeError("test body failed")
    async with session_scope(create_session_factory(engine)) as session:
        left = (
            await session.execute(
                text("select count(*) from pg_namespace where nspname = :n"),
                {"n": name},
            )
        ).scalar_one()
    assert left == 0


# T049: the run tag, the drop helper and the pool's bound ---------------------------

TENANT_ISOLATION_SHAPE = re.compile(r"aibos_jobs_test_[0-9a-f]{32}")


def present(admin_sql: Callable[[str], list[str]], names: Sequence[str]) -> list[str]:
    """Which of these schema names exist right now."""
    listed = ", ".join(f"'{n}'" for n in names)
    return admin_sql(
        f"select nspname from pg_namespace where nspname in ({listed}) order by 1"
    )


async def test_every_creator_names_its_schemas_with_the_run_tag_in_the_old_shape(
    admin_sql: Callable[[str], list[str]],
    queue_roles: QueueRoles,
    queue_run_tag: str,
    schema_pool: SchemaPool,
) -> None:
    """The names of the pool, the installer and the seam all start with this run's tag
    and match what the tenant-isolation self-check tolerates, exactly."""
    from_pool = schema_pool.take()
    from_installer = install_queue_schema(admin_sql, queue_roles, queue_run_tag)
    try:
        async with maintenance_queue_schema(
            admin_sql, queue_roles, queue_run_tag
        ) as from_seam:
            names = [str(from_pool), str(from_installer), str(from_seam)]
        for name in names:
            assert name.startswith(f"{PREFIX}{queue_run_tag}")
            assert TENANT_ISOLATION_SHAPE.fullmatch(name)
        assert len(set(names)) == 3
    finally:
        drop_queue_schema(admin_sql, from_installer)


async def test_the_drop_helper_drops_the_tagged_schemas_and_no_other_name(
    admin_sql: Callable[[str], list[str]],
    drop_run_queue_schemas: Callable[[str], list[str]],
) -> None:
    """Three schemas: one with the helper's tag, one with another session's tag (in
    flight) and a bare name from a checkout before T049. Only the first goes.

    The tag is a stand-in: the helper takes any tag, and this run's real tag is the
    one the pools' schemas in this module carry right now, which must stay."""
    tag, other_tag = secrets.token_hex(4), secrets.token_hex(4)
    assert tag != other_tag
    tagged = queue_schema_name(tag)
    another_session = queue_schema_name(other_tag)
    bare = f"{PREFIX}{secrets.token_hex(16)}"  # 32 bare hex, as an older checkout made
    assert not bare.startswith(f"{PREFIX}{tag}")
    everything = [tagged, another_session, bare]
    try:
        admin_sql("\n".join(f'create schema "{name}";' for name in everything))
        assert drop_run_queue_schemas(tag) == [tagged]
        assert present(admin_sql, everything) == sorted([another_session, bare])
    finally:
        admin_sql(  # by exact name, the two decoys and (if the helper failed) the first
            "\n".join(f'drop schema if exists "{name}" cascade;' for name in everything)
        )


async def test_a_schema_left_behind_fails_the_run_check_and_is_dropped(
    admin_sql: Callable[[str], list[str]],
    check_queue_leftovers: Callable[[str], None],
) -> None:
    """What the session teardown does: with a stand-in tag, a leftover is dropped and
    reported by count; with none left, it passes."""
    tag = secrets.token_hex(4)
    leftover = queue_schema_name(tag)
    try:
        check_queue_leftovers(tag)  # nothing there yet
        admin_sql(f'create schema "{leftover}";')
        with pytest.raises(AssertionError, match=r"1 queue test schema\(s\) of run"):
            check_queue_leftovers(tag)
        assert present(admin_sql, [leftover]) == []  # dropped by the check
    finally:
        admin_sql(f'drop schema if exists "{leftover}" cascade;')


async def test_a_test_that_takes_two_pool_schemas_is_refused_before_one_is_dropped(
    admin_sql: Callable[[str], list[str]],
    queue_roles: QueueRoles,
    queue_run_tag: str,
) -> None:
    pool = SchemaPool(admin_sql, queue_roles, queue_run_tag)
    pool.BATCH = 1
    first = pool.take()
    try:
        with pytest.raises(AssertionError, match="already holds a schema"):
            pool.take()  # the second take would install a batch and drop the first
        assert present(admin_sql, [first]) == [first]
    finally:
        pool.close()


async def test_the_sweep_waits_for_an_install_that_outlives_its_client(
    admin_sql: Callable[[str], list[str]],
    sweep_run_queue_schemas: Callable[[str], list[str]],
    drop_run_queue_schemas: Callable[[str], list[str]],
) -> None:
    """A Ctrl-C stops the host's `docker exec`, but the `psql` in the container goes on
    and commits later. Here that `psql` is still running (a slow install of one
    schema) when the sweep starts: a plain drop finds nothing, the sweep waits for the
    commit and drops it."""
    tag = secrets.token_hex(4)
    schema = queue_schema_name(tag)
    slow = threading.Thread(
        target=admin_sql,
        args=(f'begin; create schema "{schema}"; select pg_sleep(1.5); commit;',),
    )
    slow.start()
    try:
        await anyio.sleep(0.5)  # the install is running and has committed nothing
        assert drop_run_queue_schemas(tag) == []  # one listing misses it
        started = time.monotonic()
        assert sweep_run_queue_schemas(tag) == [schema]
        assert time.monotonic() - started >= 0.5  # it waited for the commit
    finally:
        slow.join()
        admin_sql(f'drop schema if exists "{schema}" cascade;')
    assert present(admin_sql, [schema]) == []


async def test_a_pool_drops_the_schemas_it_handed_out_when_it_installs_its_next_batch(
    admin_sql: Callable[[str], list[str]],
    queue_roles: QueueRoles,
    queue_run_tag: str,
) -> None:
    pool = SchemaPool(admin_sql, queue_roles, queue_run_tag)
    pool.BATCH = 2  # the bound is per batch; two schemas per batch keep this cheap
    pool.one_per_test = False  # this test plays the part of several tests
    handed_out: list[str] = []
    try:
        first_batch = [pool.take(), pool.take()]
        handed_out += first_batch
        assert present(admin_sql, first_batch) == sorted(first_batch)
        second_batch = [pool.take(), pool.take()]  # the first call installs batch two
        handed_out += second_batch
        assert present(admin_sql, first_batch) == []  # their tests are over: gone
        assert present(admin_sql, second_batch) == sorted(second_batch)
        third = pool.take()
        handed_out.append(third)
        assert present(admin_sql, second_batch) == []
        assert present(admin_sql, [third]) == [third]
    finally:
        pool.close()
    assert present(admin_sql, handed_out) == []


# T033 S2: the real scope puts the job's business in the handler's own transaction ----

SCOPE_PROBE = text(
    "select current_setting('aibos.job_business_id', true),"
    " current_setting('aibos.job_xact', true) = pg_current_xact_id()::text,"
    " current_user::text, session_user::text, pg_backend_pid()"
)
NEXT_TRANSACTION = text(
    "select pg_backend_pid(), current_setting('aibos.job_business_id', true),"
    " current_setting('aibos.job_xact', true)"
)


@dataclass
class Observed:
    """What a handler saw through `context.session`, read after the run."""

    probe: tuple[Any, ...] | None = None
    queue_table_sqlstate: str | None = None


async def observe_in_a_handler(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    job_scope: BusinessScope,
) -> Observed:
    """Run one job whose handler probes its session and reads the queue table."""
    seen = Observed()

    async def handler(context: JobContext, payload: Note) -> None:
        session = context.session
        seen.probe = tuple((await session.execute(SCOPE_PROBE)).one())
        try:
            async with session.begin_nested():
                await session.execute(
                    text(f'select count(*) from "{queue_schema}".procrastinate_jobs')
                )
        except DBAPIError as error:
            seen.queue_table_sqlstate = getattr(error.orig, "sqlstate", None)

    await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)
    assert seen.probe is not None
    return seen


async def test_the_handler_runs_in_a_transaction_that_carries_the_job_business(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    job_scope: BusinessScope,
) -> None:
    seen = await observe_in_a_handler(engine, queue, queue_schema, job_scope)
    assert seen.probe is not None
    business, marker_is_this_transaction = seen.probe[0], seen.probe[1]
    assert business == str(BUSINESS)
    assert marker_is_this_transaction is True


async def test_the_handler_runs_as_the_job_role_and_cannot_read_the_queue(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    queue_roles: QueueRoles,
    job_role: str,
    job_scope: BusinessScope,
) -> None:
    """T076: the handler runs as the job role on the login's session, never as the
    login; the job role has USAGE on the queue schema but no right to its tables."""
    seen = await observe_in_a_handler(engine, queue, queue_schema, job_scope)
    assert seen.probe is not None
    current, session_user = seen.probe[2], seen.probe[3]
    assert (current, session_user) == (job_role, queue_roles.login)
    assert job_role not in (queue_roles.login, queue_roles.queue_role)
    assert seen.queue_table_sqlstate == "42501"  # permission denied


async def test_the_job_business_does_not_reach_the_next_transaction(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    job_scope: BusinessScope,
    scope_engine: AsyncEngine,
) -> None:
    seen = await observe_in_a_handler(engine, queue, queue_schema, job_scope)
    assert seen.probe is not None
    # The scope's own pool (the worker guard's engine): the same backend comes back.
    async with session_scope(create_session_factory(scope_engine)) as session:
        pid, business, marker = (await session.execute(NEXT_TRANSACTION)).one()
    assert pid == seen.probe[4]  # the very backend the handler used
    assert business in ("", None)  # `''` once a local setting existed on the backend
    assert marker in ("", None)


# T033 S3: the handler's work commits with the job and rolls back with it -------------


@pytest.fixture
def writes(
    queue_schema: QueueSchema,
    job_role: str,
    admin_sql: Callable[[str], list[str]],
) -> str:
    """`t033_writes` in the test's own throwaway queue schema (dropped with it).

    Only the throwaway job role may write it (handlers run as that role, T076): never
    `aibos_api` or `aibos_job`, real roles on the shared stack."""
    assert job_role.startswith("t047j_")
    table = f'"{queue_schema}".t033_writes'
    admin_sql(
        f"create table {table} (id bigint generated always as identity primary key,"
        " business_id uuid not null, attempt int not null);\n"
        f"grant select, insert on {table} to {job_role};"
    )
    return table


def writer(
    table: str, *, then_raise: Callable[[JobContext], Exception | None]
) -> Callable[[JobContext, Note], Any]:
    """A handler that inserts one row (its business and attempt), then maybe raises."""

    async def handler(context: JobContext, payload: Note) -> None:
        await context.session.execute(
            text(f"insert into {table} (business_id, attempt) values (:b, :a)"),
            {"b": context.business_id, "a": context.attempt},
        )
        error = then_raise(context)
        if error is not None:
            raise error

    return handler


def written(admin_sql: Callable[[str], list[str]], table: str) -> list[str]:
    return admin_sql(f"select business_id || '|' || attempt from {table} order by id")


async def test_a_handler_that_returns_has_its_row_committed_with_the_job_business(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
    writes: str,
    admin_sql: Callable[[str], list[str]],
) -> None:
    job_id = await enqueue(engine, queue, NOTE_JOB)
    handler = writer(writes, then_raise=lambda context: None)
    await queue.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)

    assert written(admin_sql, writes) == [f"{BUSINESS}|1"]
    assert (await queue.job_status(job_id)).status == JobStatus.SUCCEEDED


async def test_a_retried_job_keeps_only_the_row_of_the_attempt_that_returned(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
    writes: str,
    admin_sql: Callable[[str], list[str]],
) -> None:
    job_id = await enqueue(engine, queue, TWICE_JOB)
    handler = writer(
        writes,
        then_raise=lambda c: RuntimeError("boom") if c.attempt == 1 else None,
    )
    await queue.run_worker([Binding(TWICE_JOB, handler)], job_scope, wait=False)

    assert written(admin_sql, writes) == [f"{BUSINESS}|2"]  # attempt 1 rolled back
    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.SUCCEEDED, 2)


async def test_a_permanent_error_rolls_the_handler_s_work_back(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
    writes: str,
    admin_sql: Callable[[str], list[str]],
) -> None:
    job_id = await enqueue(engine, queue, NOTE_JOB)
    handler = writer(writes, then_raise=lambda context: PermanentJobError("never"))
    await queue.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)

    assert written(admin_sql, writes) == []
    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.FAILED, 1)


# T033 S4: a scope that cannot open is an ordinary, retried, secret-free failure ------


def watching(
    inner: BusinessScope, errors: list[Exception]
) -> Callable[[uuid.UUID], AbstractAsyncContextManager[AsyncSession]]:
    """`inner`, recording every exception that leaves it (the worker swallows them)."""

    @asynccontextmanager
    async def watched(business_id: uuid.UUID) -> AsyncIterator[AsyncSession]:
        try:
            async with inner(business_id) as session:
                yield session
        except Exception as error:
            errors.append(error)
            raise

    return watched


async def test_a_scope_that_cannot_open_retries_the_job_and_leaks_no_secret(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_roles: QueueRoles,
    job_role: str,
    proxy: Any,
    settings_via: Callable[[int], Settings],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The scope's engine goes through a frozen proxy; the queue pool goes direct."""
    scope_settings = settings_via(proxy.start())
    # The secret is the throwaway login's own password (the module's settings).
    assert scope_settings.engine_url.username == queue_roles.login
    assert scope_settings.engine_url.password == queue_roles.password
    scope_engine = create_engine(
        scope_settings.model_copy(
            update={"worker_database_url": scope_settings.database_url}
        ),
        login="worker",
    )
    errors: list[Exception] = []
    watched = watching(business_scope(scope_engine, job_role=job_role), errors)

    handler = Calls()
    job_id = await enqueue(engine, queue, TWICE_JOB)
    proxy.freeze()
    started = time.monotonic()
    try:
        with caplog.at_level(logging.DEBUG):
            await queue.run_worker([Binding(TWICE_JOB, handler)], watched, wait=False)
    finally:
        await scope_engine.dispose()

    elapsed = time.monotonic() - started
    # Two attempts, each waiting out one connect timeout (about 6 s measured).
    assert CONNECT_TIMEOUT_SECONDS <= elapsed < 12
    assert handler.calls == []
    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.FAILED, 2)  # retried
    assert len(errors) == 2
    for error in errors:
        # Why it failed: the connect timed out, an outage and not a bug in the scope.
        assert isinstance(error, OperationalError)
        assert is_database_unavailable(error)
        assert_no_secret(queue_roles.password, error, caplog)


# T033: two businesses through one scope, on one backend ---------------------------

OTHER_BUSINESS = uuid.UUID("44444444-4444-4444-8444-444444444444")


@pytest.mark.parametrize(
    "order",
    [(BUSINESS, OTHER_BUSINESS), (OTHER_BUSINESS, BUSINESS)],
    ids=["A,B", "B,A"],
)
async def test_each_job_gets_its_own_business_when_the_backend_is_reused(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    job_scope: BusinessScope,
    order: tuple[uuid.UUID, uuid.UUID],
) -> None:
    seen: list[tuple[uuid.UUID, str | None, int]] = []

    async def handler(context: JobContext, payload: Note) -> None:
        row = (
            await context.session.execute(
                text(
                    "select current_setting('aibos.job_business_id', true), "
                    "pg_backend_pid()"
                )
            )
        ).one()
        seen.append((context.business_id, row[0], row[1]))

    for business in order:
        await enqueue(engine, queue, NOTE_JOB, business_id=business)
    await queue.run_worker([Binding(NOTE_JOB, handler)], job_scope, wait=False)

    # Each handler read its own business from the database, not the first job's.
    assert [(b, setting) for b, setting, _ in seen] == [(b, str(b)) for b in order]
    assert len({pid for _, _, pid in seen}) == 1  # both ran on one connection


# T033: a database error the handler swallowed is not a success ------------------------


async def test_a_handler_that_swallows_a_database_error_does_not_succeed(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_roles: QueueRoles,
    job_scope: BusinessScope,
    writes: str,
    admin_sql: Callable[[str], list[str]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Catching a failed statement without a savepoint leaves the transaction aborted;
    committing it would answer ROLLBACK and lose the writes while the job said done."""
    errors: list[Exception] = []

    async def handler(context: JobContext, payload: Note) -> None:
        await context.session.execute(
            text(f"insert into {writes} (business_id, attempt) values (:b, :a)"),
            {"b": context.business_id, "a": context.attempt},
        )
        try:
            await context.session.execute(text("select 1/0"))
        except DBAPIError:
            pass  # swallowed: the transaction is now aborted

    job_id = await enqueue(engine, queue, NOTE_JOB)
    with caplog.at_level(logging.DEBUG):
        await queue.run_worker(
            [Binding(NOTE_JOB, handler)], watching(job_scope, errors), wait=False
        )

    snapshot = await queue.job_status(job_id)
    assert snapshot.status == JobStatus.FAILED  # retried per its policy, then failed
    assert snapshot.attempts == NOTE_JOB.max_attempts
    assert written(admin_sql, writes) == []
    assert len(errors) == NOTE_JOB.max_attempts
    for error in errors:
        assert isinstance(error, JobError) and not isinstance(error, DBAPIError)
        assert "aborted" in str(error)
        assert_no_secret(queue_roles.password, error, caplog)


# T033: a role switch does not carry over to the next job (T076: caught at the end) ----


@pytest.fixture
def switch_role(
    queue_roles: QueueRoles, admin_sql: Callable[[str], list[str]]
) -> Iterator[str]:
    """A throwaway NOLOGIN role the throwaway login may SET ROLE to (as `aibos_api` may
    to `aibos_queue`). Granted to the throwaway login only, dropped afterwards."""
    assert queue_roles.login.startswith("t019l_")
    name = f"t033r_{secrets.token_hex(5)}"
    admin_sql(
        f"create role {name} nologin;\n"
        f"grant {name} to {queue_roles.login} with inherit false, set true;"
    )
    try:
        yield name
    finally:
        admin_sql(f"drop role if exists {name};")


async def test_a_role_switch_in_one_job_fails_it_and_never_reaches_the_next_one(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_roles: QueueRoles,
    job_role: str,
    switch_role: str,
    job_scope: BusinessScope,
    writes: str,
    admin_sql: Callable[[str], list[str]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A session-level `set role` leaves the job role: the end-of-attempt check fails
    the job without a retry (`JobPrincipalChanged`), and its rollback undoes the `SET`.
    The next job runs on the same backend, as the job role, and the first job's write
    is gone. (A handler that hides the
    switch behind `set local role <job role>` passes the end check; the next job's
    refusal of that connection is `test_job_principal.py`'s
    `test_a_session_level_role_switch_is_still_refused_for_the_next_job`.)"""
    pids: dict[str, int] = {}
    later: list[tuple[str, str]] = []
    errors: list[Exception] = []

    async def switches(context: JobContext, payload: Note) -> None:
        await context.session.execute(
            text(f"insert into {writes} (business_id, attempt) values (:b, :a)"),
            {"b": context.business_id, "a": context.attempt},
        )
        await context.session.execute(text(f"set role {switch_role}"))
        pids["a"] = (
            await context.session.execute(text("select pg_backend_pid()"))
        ).scalar_one()

    async def next_job(context: JobContext, payload: Note) -> None:
        row = (
            await context.session.execute(
                text("select current_user::text, session_user::text, pg_backend_pid()")
            )
        ).one()
        later.append((row[0], row[1]))
        pids["b"] = row[2]

    first = await enqueue(engine, queue, NOTE_JOB)  # switches the role, then returns
    second = await enqueue(engine, queue, EXTRA_JOB)  # runs next, on the same backend
    handlers = [Binding(NOTE_JOB, switches), Binding(EXTRA_JOB, next_job)]
    with caplog.at_level(logging.DEBUG):
        await queue.run_worker(handlers, watching(job_scope, errors), wait=False)

    snapshot = await queue.job_status(first)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.FAILED, 1)  # no retry
    assert len(errors) == 1 and isinstance(errors[0], JobPrincipalChanged)
    assert switch_role not in str(errors[0]) and job_role not in str(errors[0])
    assert written(admin_sql, writes) == []  # its write rolled back with the switch
    # The next job ran once, as the job role, on the very backend: nothing of the
    # switch survived the first job's rollback.
    snapshot = await queue.job_status(second)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.SUCCEEDED, 1)
    assert later == [(job_role, queue_roles.login)]
    assert pids["a"] == pids["b"]
    assert_no_secret(queue_roles.password, errors[0], caplog)


# T033 S5: a follow-up job goes through the handler's session ------------------------


async def job_rows(
    engine: AsyncEngine, schema: QueueSchema, task_name: str
) -> list[str | None]:
    """The `business_id` of every stored job of `task_name`, read as the queue role."""
    async with session_scope(create_session_factory(engine)) as session:
        await session.execute(as_queue_role(schema))
        rows = await session.execute(
            text(
                f"select args->>'business_id' from \"{schema}\".procrastinate_jobs"
                " where task_name = :name order by id"
            ),
            {"name": task_name},
        )
        return [row[0] for row in rows]


async def test_a_handler_enqueues_a_follow_up_for_its_own_business(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    job_scope: BusinessScope,
) -> None:
    follow_ups: list[JobId] = []

    async def handler(context: JobContext, payload: Note) -> None:
        follow_ups.append(
            await queue.enqueue(
                context.session,
                NOTE_JOB,
                business_id=context.business_id,
                payload=Note(note="follow-up"),
            )
        )

    await enqueue(engine, queue, EXTRA_JOB)
    both = [Binding(EXTRA_JOB, handler), Binding(NOTE_JOB, Calls())]
    await queue.run_worker(both, job_scope, wait=False)

    assert len(follow_ups) == 1 and isinstance(follow_ups[0], int)
    assert await job_rows(engine, queue_schema, "test.note") == [str(BUSINESS)]


async def test_a_handler_cannot_enqueue_a_follow_up_for_another_business(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    job_scope: BusinessScope,
) -> None:
    other = uuid.uuid4()
    outcome: list[str] = []

    async def handler(context: JobContext, payload: Note) -> None:
        try:
            await queue.enqueue(
                context.session, NOTE_JOB, business_id=other, payload=Note(note="x")
            )
        except JobRejected:
            outcome.append("rejected")
        # The refusal left the handler's transaction usable.
        result = await context.session.execute(text("select 1"))
        outcome.append(str(result.scalar_one()))

    job_id = await enqueue(engine, queue, EXTRA_JOB)
    both = [Binding(EXTRA_JOB, handler), Binding(NOTE_JOB, Calls())]
    await queue.run_worker(both, job_scope, wait=False)

    assert outcome == ["rejected", "1"]
    assert (await queue.job_status(job_id)).status == JobStatus.SUCCEEDED
    assert await job_rows(engine, queue_schema, "test.note") == []  # none at all


async def test_a_follow_up_is_discarded_when_the_handler_then_fails(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    queue_schema: QueueSchema,
    job_scope: BusinessScope,
) -> None:
    enqueued: list[JobId] = []

    async def handler(context: JobContext, payload: Note) -> None:
        enqueued.append(
            await queue.enqueue(
                context.session,
                NOTE_JOB,
                business_id=context.business_id,
                payload=Note(note="follow-up"),
            )
        )
        raise PermanentJobError("never")

    job_id = await enqueue(engine, queue, EXTRA_JOB)
    both = [Binding(EXTRA_JOB, handler), Binding(NOTE_JOB, Calls())]
    await queue.run_worker(both, job_scope, wait=False)

    assert len(enqueued) == 1  # the follow-up was accepted before the handler failed
    assert (await queue.job_status(job_id)).status == JobStatus.FAILED
    assert await job_rows(engine, queue_schema, "test.note") == []

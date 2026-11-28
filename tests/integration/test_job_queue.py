"""The Procrastinate adapter against the local Postgres, in a throwaway schema.

Every test gets its own schema, `aibos_jobs_test_<uuid hex>`, with Procrastinate's own
schema installed in it and dropped afterwards, even when the test fails. Nothing
persistent is created, nothing is touched in `public`, and parallel runs cannot see each
other's jobs. The tests connect as `DATABASE_URL`, the unprivileged `aibos_api` role
(T006), so they prove the queue mechanics and the schema grants, not Row-Level Security.

THE MAINTENANCE SEAM: `maintenance_queue_schema` below is the only place that creates,
installs and drops a queue schema. `aibos_api` cannot create a schema, so the seam goes
through the admin path (`admin_sql` in conftest.py, `psql -U postgres` in the db
container). It then grants the login role exactly what the queue needs in that one
schema (USAGE, table and sequence rights, EXECUTE on its functions): T006 revokes PUBLIC
EXECUTE on functions `postgres` creates, and the grant goes to the login role, never to
`authenticated` (no RLS on queue tables; T019 decides the real worker role).

Parity with `apps/api/tests/test_jobs.py`: every run case there (success, fail-once,
max_attempts, permanent error, no handler, scope around the handler, handler inside the
scope, scope that cannot be entered) has a same-named case here. Fake-only: the
enqueue rejection cases (missing or string `business_id`, wrong model, oversize or
unwritable payload, unknown definition), the retry-wait-ignored case and the
port-conformity check. They run the shared `validate_enqueue`, which the real adapter
calls before it touches the session. Real-only: transaction and rollback, `search_path`,
schema isolation and grants, raw rows with a bad envelope, the builtin-task row, the
retry wait, the adapter's lifecycle, and the seam's cleanup. An autouse fixture checks
that no `procrastinate` relation or type exists in `public` before and after each test.

This file imports `procrastinate` once, to put a job in the queue without the port
(AC 10).
"""

import logging
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import procrastinate
import psycopg
import pytest
from aibos_api.core.db import create_session_factory, session_scope
from aibos_api.core.jobs.port import (
    Binding,
    JobContext,
    JobDefinition,
    JobId,
    JobNotFound,
    JobStatus,
    PermanentJobError,
)
from aibos_api.core.jobs.procrastinate_adapter import (
    ProcrastinateJobQueue,
    build_connect_kwargs,
)
from aibos_api.core.settings import Settings
from aibos_workers.sample import PING, PingPayload
from aibos_workers.worker import HANDLERS, run
from procrastinate.schema import SchemaManager
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.anyio

PREFIX = "aibos_jobs_test_"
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
    """A business scope that logs enter and exit into a list the handler shares."""

    def __init__(
        self, events: list[str] | None = None, fail_on_enter: bool = False
    ) -> None:
        self.events = events if events is not None else []
        self.business_ids: list[uuid.UUID] = []
        self.fail_on_enter = fail_on_enter

    @asynccontextmanager
    async def __call__(self, business_id: uuid.UUID) -> AsyncIterator[None]:
        if self.fail_on_enter:
            raise RuntimeError("cannot enter")
        self.business_ids.append(business_id)
        self.events.append("enter")
        try:
            yield
        finally:
            self.events.append("exit")


def connect_args(settings: Settings, schema: str | None = None) -> dict[str, Any]:
    """The adapter's connection keywords: the tests connect as the worker does."""
    return build_connect_kwargs(settings.engine_url, schema=schema)


def _quoted_role(settings: Settings) -> str:
    role = settings.engine_url.username
    assert role is not None and role.isidentifier(), "unexpected login role name"
    return f'"{role}"'


@asynccontextmanager
async def maintenance_queue_schema(
    settings: Settings, admin_sql: Callable[[str], list[str]]
) -> AsyncIterator[str]:
    """THE MAINTENANCE SEAM: create, install and drop one throwaway queue schema.

    Runs on the admin path, as `postgres`: it creates the schema, installs the pinned
    Procrastinate schema SQL into it, and grants the login role of `DATABASE_URL` what
    the queue needs there. It drops the schema it generated, and nothing else, in a
    `finally`.
    """
    name = f"{PREFIX}{uuid.uuid4().hex}"
    role = _quoted_role(settings)
    created = False
    try:
        admin_sql(
            "begin;\n"
            f'create schema "{name}";\n'
            f'set local search_path to "{name}";\n'
            f"{SchemaManager.get_schema()}\n"
            f'grant usage on schema "{name}" to {role};\n'
            f'grant select, insert, update, delete on all tables in schema "{name}"'
            f" to {role};\n"
            f'grant usage, select on all sequences in schema "{name}" to {role};\n'
            f'grant execute on all functions in schema "{name}" to {role};\n'
            "commit;\n"
        )
        created = True
        yield name
    finally:
        assert name.startswith(PREFIX)
        if created:
            admin_sql(f'drop schema if exists "{name}" cascade;')


async def raw_defer(
    settings: Settings, schema: str, task_name: str, **kwargs: Any
) -> int:
    """Put a job in the queue without the port, on the test's own connection."""
    app = procrastinate.App(connector=procrastinate.PsycopgConnector())
    async with await psycopg.AsyncConnection.connect(
        **connect_args(settings, schema), autocommit=True
    ) as own_connection:
        return await app.configure_task(
            task_name, allow_unknown=True, connection=own_connection
        ).defer_async(**kwargs)


@pytest.fixture(autouse=True)
async def nothing_of_the_queue_in_public(settings: Settings) -> AsyncIterator[None]:
    """Fails a test that left (or found) queue tables or types in `public`."""

    async def count() -> int:
        async with await psycopg.AsyncConnection.connect(
            **connect_args(settings)
        ) as connection:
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
async def queue_schema(
    settings: Settings, admin_sql: Callable[[str], list[str]]
) -> AsyncIterator[str]:
    async with maintenance_queue_schema(settings, admin_sql) as name:
        yield name


@pytest.fixture
async def make_queue(
    settings: Settings, queue_schema: str
) -> AsyncIterator[Callable[..., ProcrastinateJobQueue]]:
    """Adapters on the test schema. Each one is closed (its pool) afterwards."""
    made: list[ProcrastinateJobQueue] = []

    def build(definitions: list[JobDefinition[Any]]) -> ProcrastinateJobQueue:
        queue = ProcrastinateJobQueue(settings, definitions, schema=queue_schema)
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


async def enqueue(
    engine: AsyncEngine,
    queue: ProcrastinateJobQueue,
    job: JobDefinition[Any],
    payload: BaseModel | None = None,
    business_id: uuid.UUID = BUSINESS,
) -> JobId:
    async with session_scope(create_session_factory(engine)) as session:
        return await queue.enqueue(
            session, job, business_id=business_id, payload=payload or Note(note="a")
        )


async def count_jobs(engine: AsyncEngine, schema: str) -> int:
    async with session_scope(create_session_factory(engine)) as session:
        result = await session.execute(
            text(f'select count(*) from "{schema}".procrastinate_jobs')
        )
        return int(result.scalar_one())


# AC 6: enqueue joins the caller's transaction (real-only) ----------------------


async def test_a_job_enqueued_in_a_scope_exists_after_the_scope_commits(
    engine: AsyncEngine,
    queue_schema: str,
    make_queue: Callable[..., ProcrastinateJobQueue],
) -> None:
    enqueue_only = make_queue(ALL_JOBS)  # never opened: a pool-based defer would fail
    job_id = await enqueue(engine, enqueue_only, NOTE_JOB)

    async with session_scope(create_session_factory(engine)) as session:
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
    queue_schema: str,
    make_queue: Callable[..., ProcrastinateJobQueue],
) -> None:
    enqueue_only = make_queue(ALL_JOBS)
    with pytest.raises(RuntimeError, match="boom"):
        async with session_scope(create_session_factory(engine)) as session:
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
        await enqueue_only.enqueue(
            session, NOTE_JOB, business_id=BUSINESS, payload=Note(note="a")
        )
        after = (await session.execute(read)).scalar_one()
    assert before == after


async def test_a_failed_enqueue_leaves_the_transaction_usable_and_the_path_intact(
    engine: AsyncEngine, settings: Settings
) -> None:
    missing = ProcrastinateJobQueue(
        settings, ALL_JOBS, schema=f"{PREFIX}missing_{uuid.uuid4().hex}"
    )
    read = text("select current_setting('search_path')")
    async with session_scope(create_session_factory(engine)) as session:
        before = (await session.execute(read)).scalar_one()
        with pytest.raises(Exception):  # noqa: B017 - any driver error will do
            await missing.enqueue(
                session, NOTE_JOB, business_id=BUSINESS, payload=Note(note="a")
            )
        assert (await session.execute(read)).scalar_one() == before
        assert (await session.execute(text("select 1"))).scalar_one() == 1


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
    assert {b.definition.name for b in HANDLERS} == {PING.name}


# Same-named cases as the fake's suite (AC 5, 8, 9) -----------------------------


async def test_a_success_runs_once_with_the_payload_and_the_business(
    engine: AsyncEngine, queue: ProcrastinateJobQueue
) -> None:
    handler = Calls()
    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker([Binding(NOTE_JOB, handler)], wait=False)

    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.SUCCEEDED, 1)
    ((context, payload),) = handler.calls
    assert payload == Note(note="a")
    assert context == JobContext(
        business_id=BUSINESS, job_id=job_id, attempt=1, job_name="test.note"
    )


async def test_a_job_that_fails_once_then_succeeds_has_two_attempts(
    engine: AsyncEngine, queue: ProcrastinateJobQueue
) -> None:
    handler = Calls(fail_times=1)
    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker([Binding(NOTE_JOB, handler)], wait=False)

    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.SUCCEEDED, 2)
    assert [c.attempt for c, _ in handler.calls] == [1, 2]


async def test_max_attempts_is_the_total_number_of_handler_calls(
    engine: AsyncEngine, queue: ProcrastinateJobQueue
) -> None:
    handler = Calls(fail_times=99)
    job_id = await enqueue(engine, queue, TWICE_JOB)
    await queue.run_worker([Binding(TWICE_JOB, handler)], wait=False)

    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.FAILED, 2)
    assert len(handler.calls) == 2


async def test_a_retry_wait_defers_the_next_attempt_without_sleeping(
    engine: AsyncEngine, queue: ProcrastinateJobQueue
) -> None:
    handler = Calls(fail_times=99)
    job_id = await enqueue(engine, queue, SLOW_JOB)
    await queue.run_worker([Binding(SLOW_JOB, handler)], wait=False)

    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.TODO, 1)
    assert len(handler.calls) == 1  # the drained worker did not wait an hour
    assert snapshot.scheduled_at is not None
    assert snapshot.scheduled_at > datetime.now(UTC) + timedelta(minutes=50)


async def test_a_permanent_error_is_not_retried(
    engine: AsyncEngine, queue: ProcrastinateJobQueue
) -> None:
    handler = Calls(fail_times=99, error=PermanentJobError("never"))
    job_id = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker([Binding(NOTE_JOB, handler)], wait=False)

    snapshot = await queue.job_status(job_id)
    assert (snapshot.status, snapshot.attempts) == (JobStatus.FAILED, 1)
    assert len(handler.calls) == 1


async def test_a_job_with_no_handler_fails_once_and_does_not_stop_the_run(
    engine: AsyncEngine, queue: ProcrastinateJobQueue
) -> None:
    handler = Calls()
    unhandled = await enqueue(engine, queue, EXTRA_JOB)  # the worker has no test.extra
    handled = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker([Binding(NOTE_JOB, handler)], wait=False)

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
    engine: AsyncEngine, make_queue: Callable[..., ProcrastinateJobQueue]
) -> None:
    queue = make_queue(ALL_JOBS)
    first = await enqueue(engine, queue, PING, PingPayload(note="one"))
    await run(queue, wait=False)
    assert not queue.is_open  # run opened it, so run closed it

    second = await enqueue(engine, queue, PING, PingPayload(note="two"))
    await run(queue, wait=False)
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
    queue_schema: str,
    queue: ProcrastinateJobQueue,
    stored: dict[str, Any],
) -> None:
    handler = Calls()
    raw_id = await raw_defer(settings, queue_schema, "test.note", **stored)
    await queue.run_worker([Binding(NOTE_JOB, handler)], wait=False)

    snapshot = await queue.job_status(JobId(raw_id))
    assert (snapshot.status, snapshot.attempts) == (JobStatus.FAILED, 1)
    assert handler.calls == []


async def test_a_queued_builtin_task_name_does_not_run_and_deletes_nothing(
    engine: AsyncEngine,
    settings: Settings,
    queue_schema: str,
    queue: ProcrastinateJobQueue,
) -> None:
    handlers = [Binding(NOTE_JOB, Calls())]
    finished = await enqueue(engine, queue, NOTE_JOB)
    await queue.run_worker(handlers, wait=False)
    assert (await queue.job_status(finished)).status == JobStatus.SUCCEEDED

    # A plain INSERT: Procrastinate's own defer renames its shared builtin tasks.
    async with await psycopg.AsyncConnection.connect(
        **connect_args(settings, queue_schema), autocommit=True
    ) as own_connection:
        row = await (
            await own_connection.execute(
                "insert into procrastinate_jobs (queue_name, task_name, args) "
                "values ('default', 'procrastinate.builtin_tasks.remove_old_jobs', "
                """'{"max_hours": 0, "remove_failed": true}') returning id"""
            )
        ).fetchone()
    assert row is not None
    sweep = row[0]
    await queue.run_worker(handlers, wait=False)

    swept = await queue.job_status(JobId(sweep))
    assert (swept.status, swept.attempts) == (JobStatus.FAILED, 1)
    # Procrastinate's own sweep would have deleted this finished job's row.
    assert (await queue.job_status(finished)).status == JobStatus.SUCCEEDED


# AC 11: the schema is isolated and nothing is left behind (real-only) ------------


async def test_the_queue_schema_is_closed_to_the_api_roles(
    engine: AsyncEngine, queue_schema: str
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
    engine: AsyncEngine, settings: Settings, admin_sql: Callable[[str], list[str]]
) -> None:
    with pytest.raises(RuntimeError, match="test body failed"):
        async with maintenance_queue_schema(settings, admin_sql) as name:
            raise RuntimeError("test body failed")
    async with session_scope(create_session_factory(engine)) as session:
        left = (
            await session.execute(
                text("select count(*) from pg_namespace where nspname = :n"),
                {"n": name},
            )
        ).scalar_one()
    assert left == 0

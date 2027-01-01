"""The job-queue port and its in-memory fake (unit; no database, no Docker).

The fake and the Procrastinate adapter share the validation and execution steps in
`port.py`, so the rejection and classification cases here cover both. The adapter's own
no-database cases (password never leaks, validation before the session) are at the end.
Rollback, `search_path` and isolation are integration-only: `tests/integration`.
"""

import ast
import asyncio
import inspect
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self, cast

import pytest
from aibos_api.core import db as db_module
from aibos_api.core.db import POOL_TIMEOUT_SECONDS, create_engine
from aibos_api.core.jobs import business as business_module
from aibos_api.core.jobs.business import (
    JOB_ROLE,
    HandlerSessionMisuse,
    JobPrincipalChanged,
    apply_job_business,
    business_scope,
    open_business_scope,
)
from aibos_api.core.jobs.fake import InMemoryJobQueue, unscoped
from aibos_api.core.jobs.port import (
    Binding,
    BusinessScope,
    JobContext,
    JobDefinition,
    JobError,
    JobId,
    JobQueuePort,
    JobQueueUnavailable,
    JobRejected,
    JobStatus,
    Lane,
    PermanentJobError,
    UnknownJob,
    execute_job,
    place_of,
    should_retry,
    side_scope_of,
)
from aibos_api.core.jobs.procrastinate_adapter import (
    SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS,
    ProcrastinateJobQueue,
    _RetryByDefinition,
    build_connect_kwargs,
    utc_now,
)
from aibos_api.core.settings import Settings, WorkerDatabaseUrlMissing
from pydantic import BaseModel, Field, SecretStr, ValidationError
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, UnboundExecutionError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

pytestmark = pytest.mark.anyio

BUSINESS = uuid.UUID("11111111-1111-4111-8111-111111111111")
# The fake ignores the session; any use of it would raise AttributeError.
SESSION = cast(AsyncSession, object())


class Note(BaseModel):
    note: str = Field(max_length=10)


class Other(BaseModel):
    note: str = "x"


NOTE_JOB = JobDefinition(name="test.note", payload_model=Note, max_attempts=3)
TWICE_JOB = JobDefinition(name="test.twice", payload_model=Note, max_attempts=2)
UNKNOWN_JOB = JobDefinition(name="test.unknown", payload_model=Note)
SLOW_JOB = JobDefinition(
    name="test.slow", payload_model=Note, max_attempts=3, retry_wait_seconds=3600
)


class Calls:
    """A handler that records what it was given and fails on demand."""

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


def test_both_queues_satisfy_the_port(
    make_settings: Callable[..., Settings],
) -> None:
    """Checked by mypy: each implementation is assignable to `JobQueuePort`."""
    fake: JobQueuePort = InMemoryJobQueue([NOTE_JOB])
    real: JobQueuePort = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    assert fake is not real


def make_queue() -> InMemoryJobQueue:
    return InMemoryJobQueue([NOTE_JOB, TWICE_JOB])


async def enqueue_note(
    queue: InMemoryJobQueue, job: JobDefinition[Note] = NOTE_JOB
) -> JobId:
    return await queue.enqueue(
        SESSION, job, business_id=BUSINESS, payload=Note(note="a")
    )


# `enqueue_once`: one waiting job per lock, after a delay (T315 ADR-032) ---------------


async def test_enqueue_once_queues_one_waiting_job_per_business_and_lock() -> None:
    queue = make_queue()
    other = uuid.UUID("22222222-2222-4222-8222-222222222222")

    async def once(business: uuid.UUID, lock: str, delay: float = 3.0) -> JobId | None:
        return await queue.enqueue_once(
            SESSION,
            NOTE_JOB,
            business_id=business,
            payload=Note(note="a"),
            queueing_lock=lock,
            delay_seconds=delay,
        )

    first = await once(BUSINESS, "contact:1")
    assert first is not None and await once(BUSINESS, "contact:1") is None
    assert await once(BUSINESS, "contact:2") is not None  # another lock
    assert await once(other, "contact:1") is not None  # another business, same lock
    assert len(queue.jobs) == 3
    assert queue.jobs[0].delay_seconds == 3.0
    # once the job ran, the lock is free again
    await queue.run_pending([Binding(NOTE_JOB, Calls())])
    assert await once(BUSINESS, "contact:1") is not None


@pytest.mark.parametrize(
    ("lock", "delay"),
    [("", 1.0), ("x" * 129, 1.0), ("ok", -1.0), ("ok", 86401.0), ("ok", True)],
)
async def test_enqueue_once_refuses_a_bad_lock_or_delay_and_queues_nothing(
    lock: str, delay: Any
) -> None:
    queue = make_queue()
    with pytest.raises(JobRejected):
        await queue.enqueue_once(
            SESSION,
            NOTE_JOB,
            business_id=BUSINESS,
            payload=Note(note="a"),
            queueing_lock=lock,
            delay_seconds=delay,
        )
    assert queue.jobs == []


# T379: a definition's lane, priority and place --------------------------------------


class Visit(BaseModel):
    contact_id: uuid.UUID
    other: str = ""


VISIT_JOB = JobDefinition(
    name="test.visit",
    payload_model=Visit,
    lane=Lane.CUSTOMERS,
    priority=40,
    spread_by="contact_id",
)


def test_a_definition_waits_in_the_background_with_a_reading_s_priority() -> None:
    assert (NOTE_JOB.lane, NOTE_JOB.priority) == (Lane.BACKGROUND, 20)
    assert place_of(NOTE_JOB, {"note": "a"}, 3) == 0


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"priority": 5}, "priority"),
        ({"priority": 40}, "priority"),
        ({"lane": Lane.CUSTOMERS, "priority": 20}, "priority"),
        ({"spread_by": "contact_id"}, "one place"),
        ({"lane": Lane.CUSTOMERS, "priority": 40, "spread_by": "nobody"}, "UUID field"),
        ({"lane": Lane.CUSTOMERS, "priority": 40, "spread_by": "other"}, "UUID field"),
    ],
)
def test_a_definition_off_the_lanes_lists_is_refused(
    over: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        JobDefinition(name="test.visit", payload_model=Visit, **over)


def test_one_id_has_one_place_and_ids_spread_over_all_of_them() -> None:
    contacts = [uuid.UUID(int=n) for n in range(7)]
    places = [
        place_of(VISIT_JOB, {"contact_id": str(c), "other": "x"}, 3) for c in contacts
    ]
    assert places == [0, 1, 2, 0, 1, 2, 0]
    assert place_of(VISIT_JOB, {"contact_id": str(contacts[5])}, 1) == 0
    with pytest.raises(ValidationError):
        place_of(VISIT_JOB, {"contact_id": "nobody"}, 3)


async def test_the_fake_keeps_the_lane_and_runs_the_higher_priority_first() -> None:
    queue = InMemoryJobQueue([NOTE_JOB, VISIT_JOB], turns_per_business=3)
    ran: list[str] = []

    async def note(context: JobContext, payload: Note) -> None:
        ran.append("note")

    async def visit(context: JobContext, payload: Visit) -> None:
        ran.append(f"visit {payload.contact_id.int}")

    await enqueue_note(queue)
    for number in (5, 4):
        await queue.enqueue_once(
            SESSION,
            VISIT_JOB,
            business_id=BUSINESS,
            payload=Visit(contact_id=uuid.UUID(int=number)),
            queueing_lock=f"visit:{number}",
        )
    assert [(r.lane, r.priority, r.place) for r in queue.jobs] == [
        (Lane.BACKGROUND, 20, 0),
        (Lane.CUSTOMERS, 40, 2),
        (Lane.CUSTOMERS, 40, 1),
    ]
    await queue.run_pending([Binding(NOTE_JOB, note), Binding(VISIT_JOB, visit)])
    assert ran == ["visit 5", "visit 4", "note"]


# AC 4: enqueue rejects bad input and queues nothing ------------------------------


async def test_a_missing_business_id_is_rejected_and_queues_nothing() -> None:
    queue = make_queue()
    with pytest.raises(JobRejected):
        await queue.enqueue(
            SESSION,
            NOTE_JOB,
            business_id=None,  # type: ignore[arg-type]
            payload=Note(note="a"),
        )
    assert queue.jobs == []


async def test_a_business_id_string_is_rejected_even_when_it_is_a_valid_uuid() -> None:
    queue = make_queue()
    with pytest.raises(JobRejected):
        await queue.enqueue(
            SESSION,
            NOTE_JOB,
            business_id=str(BUSINESS),  # type: ignore[arg-type]
            payload=Note(note="a"),
        )
    assert queue.jobs == []


async def test_leaving_business_id_out_is_a_type_error_and_queues_nothing() -> None:
    queue = make_queue()
    with pytest.raises(TypeError):
        await queue.enqueue(SESSION, NOTE_JOB, payload=Note(note="a"))  # type: ignore[call-arg]
    assert queue.jobs == []


async def test_a_payload_of_the_wrong_model_is_rejected() -> None:
    queue = make_queue()
    with pytest.raises(JobRejected):
        await queue.enqueue(
            SESSION,
            NOTE_JOB,
            business_id=BUSINESS,
            payload=Other(),
        )
    assert queue.jobs == []


async def test_a_payload_that_fails_validation_is_rejected_without_echoing_it() -> None:
    queue = make_queue()
    too_long = Note.model_construct(note="secret-content-" * 5)
    with pytest.raises(JobRejected) as raised:
        await queue.enqueue(SESSION, NOTE_JOB, business_id=BUSINESS, payload=too_long)
    assert "secret-content" not in str(raised.value)
    assert queue.jobs == []


async def test_a_payload_that_cannot_be_written_as_json_is_rejected() -> None:
    queue = make_queue()
    unwritable = Note.model_construct(note=object())  # type: ignore[arg-type]
    with pytest.raises(JobRejected):
        await queue.enqueue(SESSION, NOTE_JOB, business_id=BUSINESS, payload=unwritable)
    assert queue.jobs == []


async def test_a_known_name_with_a_different_definition_is_unknown() -> None:
    # A caller must not be able to override a job's retry policy or payload model.
    queue = make_queue()
    loosened = JobDefinition(name="test.note", payload_model=Note, max_attempts=99)
    other_model = JobDefinition(name="test.note", payload_model=Other, max_attempts=3)
    with pytest.raises(UnknownJob):
        await queue.enqueue(
            SESSION, loosened, business_id=BUSINESS, payload=Note(note="a")
        )
    with pytest.raises(UnknownJob):
        await queue.enqueue(SESSION, other_model, business_id=BUSINESS, payload=Other())
    assert queue.jobs == []


@pytest.mark.parametrize(
    ("max_attempts", "retry_wait_seconds"), [(0, 0), (-1, 0), (3, -1)]
)
def test_a_definition_with_a_nonsense_retry_policy_is_refused(
    max_attempts: int, retry_wait_seconds: int
) -> None:
    with pytest.raises(ValueError, match="must"):
        JobDefinition(
            name="test.bad",
            payload_model=Note,
            max_attempts=max_attempts,
            retry_wait_seconds=retry_wait_seconds,
        )


async def test_a_definition_the_queue_was_not_built_with_is_unknown() -> None:
    queue = make_queue()
    with pytest.raises(UnknownJob):
        await queue.enqueue(
            SESSION, UNKNOWN_JOB, business_id=BUSINESS, payload=Note(note="a")
        )
    assert queue.jobs == []


# AC 5: the fake runs jobs with the real semantics -------------------------------


async def test_a_success_runs_once_with_the_payload_and_the_business() -> None:
    queue = make_queue()
    handler = Calls()
    scope = ScopeLog()
    job_id = await enqueue_note(queue)
    await queue.run_pending([Binding(NOTE_JOB, handler)], scope)

    (record,) = queue.jobs
    assert (record.id, record.status, record.attempts) == (
        job_id,
        JobStatus.SUCCEEDED,
        1,
    )
    ((context, payload),) = handler.calls
    assert payload == Note(note="a")
    assert context == JobContext(
        business_id=BUSINESS,
        job_id=job_id,
        attempt=1,
        job_name="test.note",
        session=scope.sessions[0],
    )


async def test_a_job_that_fails_once_then_succeeds_has_two_attempts() -> None:
    queue = make_queue()
    handler = Calls(fail_times=1)
    await enqueue_note(queue)
    await queue.run_pending([Binding(NOTE_JOB, handler)])

    (record,) = queue.jobs
    assert (record.status, record.attempts) == (JobStatus.SUCCEEDED, 2)
    assert [c.attempt for c, _ in handler.calls] == [1, 2]


async def test_max_attempts_is_the_total_number_of_handler_calls() -> None:
    queue = make_queue()
    handler = Calls(fail_times=99)
    await enqueue_note(queue, TWICE_JOB)
    await queue.run_pending([Binding(TWICE_JOB, handler)])

    (record,) = queue.jobs
    assert (record.status, record.attempts) == (JobStatus.FAILED, 2)
    assert record.last_error == "RuntimeError"
    assert len(handler.calls) == 2


async def test_a_permanent_error_is_not_retried() -> None:
    queue = make_queue()
    handler = Calls(fail_times=99, error=PermanentJobError("never"))
    await enqueue_note(queue)
    await queue.run_pending([Binding(NOTE_JOB, handler)])

    (record,) = queue.jobs
    assert (record.status, record.attempts) == (JobStatus.FAILED, 1)
    assert record.last_error == "PermanentJobError"
    assert len(handler.calls) == 1


async def test_a_job_with_no_handler_fails_once_and_does_not_stop_the_run() -> None:
    queue = make_queue()
    handler = Calls()
    await enqueue_note(queue, TWICE_JOB)  # nothing handles test.twice
    await enqueue_note(queue)
    await queue.run_pending([Binding(NOTE_JOB, handler)])

    first, second = queue.jobs
    assert (first.status, first.attempts) == (JobStatus.FAILED, 1)
    assert first.last_error == "UnknownJob"
    assert second.status == JobStatus.SUCCEEDED


async def test_the_fake_ignores_the_retry_wait_but_keeps_the_attempt_count() -> None:
    # Waiting is the real queue's scheduling (integration: the backoff case). A unit
    # test must not sleep: the fake retries at once and still stops at max_attempts.
    queue = InMemoryJobQueue([SLOW_JOB])
    handler = Calls(fail_times=99)
    await enqueue_note(queue, SLOW_JOB)
    await queue.run_pending([Binding(SLOW_JOB, handler)])

    (record,) = queue.jobs
    assert (record.status, record.attempts) == (JobStatus.FAILED, 3)


async def test_two_handlers_for_one_job_name_are_refused_by_both_queues(
    make_settings: Callable[..., Settings],
) -> None:
    twice = [Binding(NOTE_JOB, Calls()), Binding(NOTE_JOB, Calls())]
    with pytest.raises(ValueError, match="two handlers"):
        await make_queue().run_pending(twice)
    adapter = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    with pytest.raises(ValueError, match="two handlers"):
        await adapter.run_worker(twice, ScopeLog(), wait=False)  # before any connection
    assert not adapter.is_open


class ScopeLog:
    """A business scope that logs enter and exit into a list the handler shares.

    It yields a fresh unbound `AsyncSession` per entry and keeps them in `sessions`, so
    a test can tell which entry a handler's `context.session` came from."""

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


async def test_the_handler_runs_inside_the_scope() -> None:
    queue = make_queue()
    events: list[str] = []
    scope = ScopeLog(events)
    await enqueue_note(queue)
    await queue.run_pending([Binding(NOTE_JOB, Calls(events=events))], scope)

    assert events == ["enter", "handler", "exit"]
    assert scope.business_ids == [BUSINESS]


async def test_the_scope_wraps_every_handler_call_and_exits_when_it_raises() -> None:
    queue = make_queue()
    events: list[str] = []
    handler = Calls(fail_times=99, events=events)
    await enqueue_note(queue, TWICE_JOB)
    await queue.run_pending([Binding(TWICE_JOB, handler)], ScopeLog(events))

    assert events == ["enter", "handler", "exit"] * 2


async def test_a_scope_that_cannot_be_entered_means_the_handler_never_runs() -> None:
    queue = make_queue()
    handler = Calls()
    await enqueue_note(queue)
    await queue.run_pending([Binding(NOTE_JOB, handler)], ScopeLog(fail_on_enter=True))

    (record,) = queue.jobs
    assert record.status == JobStatus.FAILED
    assert handler.calls == []


# S1 AC 2: the handler's session is the one the scope yielded -----------------------


async def test_the_handler_gets_the_scope_s_session_on_every_attempt() -> None:
    queue = make_queue()
    handler = Calls(fail_times=99)
    scope = ScopeLog()
    await enqueue_note(queue, TWICE_JOB)
    await queue.run_pending([Binding(TWICE_JOB, handler)], scope)

    assert len(scope.sessions) == len(handler.calls) == 2
    assert scope.sessions[0] is not scope.sessions[1]  # one entry, one session
    assert scope.events == ["enter", "exit", "enter", "exit"]  # once per attempt
    for (context, _), yielded in zip(handler.calls, scope.sessions, strict=True):
        assert context.session is yielded


# S1 AC 3: a bad envelope never enters the scope -----------------------------------


@pytest.mark.parametrize(
    "stored",
    [
        {"payload": {"note": "a"}},
        {"business_id": "not-a-uuid", "payload": {"note": "a"}},
        {"business_id": None, "payload": {"note": "a"}},
        {"business_id": str(BUSINESS), "payload": {"note": "x" * 11}},
        {"business_id": str(BUSINESS)},
    ],
)
async def test_a_stored_row_with_an_invalid_envelope_never_enters_the_scope(
    stored: dict[str, object],
) -> None:
    handler = Calls()
    scope = ScopeLog()
    with pytest.raises(JobRejected):
        await execute_job(
            Binding(NOTE_JOB, handler), scope, stored, job_id=JobId(1), attempt=1
        )
    assert handler.calls == []
    assert scope.business_ids == [] and scope.events == []


# S2 AC 4: the real scope refuses an engine without the bypass guard ----------------

UNGUARDED_URL = "postgresql+psycopg://u:pw-sentinel@127.0.0.1:1/postgres"
WORKER_URL = SecretStr("postgresql://w:pw@127.0.0.1:1/postgres")


def worker_engine(make_settings: Callable[..., Settings]) -> AsyncEngine:
    """A lazy engine on the worker's login, with the worker guard (T043): the one
    `business_scope` accepts."""
    return create_engine(make_settings(worker_database_url=WORKER_URL), login="worker")


def test_the_business_scope_refuses_an_engine_without_the_bypass_guard() -> None:
    unguarded = create_async_engine(UNGUARDED_URL)  # lazy: no connection is made
    with pytest.raises(ValueError, match="bypass") as raised:
        business_scope(unguarded, job_role="aibos_job")
    assert "pw-sentinel" not in str(raised.value)


def test_the_business_scope_accepts_the_engine_the_worker_builds(
    make_settings: Callable[..., Settings],
) -> None:
    assert callable(
        business_scope(
            create_engine(
                make_settings(worker_database_url=WORKER_URL), login="worker"
            ),
            job_role="aibos_job",
        )
    )


def test_the_business_scope_refuses_an_engine_on_the_api_login_before_any_sql(
    make_settings: Callable[..., Settings],
) -> None:
    """T043 step 5: an engine from `create_engine(settings)` carries the API's guard,
    not the worker's, so a scope on it fails at construction (no connection is made,
    the engine is lazy) with the fixed text and no URL."""
    api_engine = create_engine(make_settings())
    with pytest.raises(ValueError, match='login="worker"') as raised:
        business_scope(api_engine, job_role="aibos_job")
    assert "pw-sentinel" not in str(raised.value)


# T034 AC 2: `open_business_scope` builds the scope on its own engine, disposes it ---


class _EngineSpy:
    """Records the engine `db.create_engine` made, the engines `dispose` was awaited on,
    and the engine `business_scope` was built on."""

    def __init__(self) -> None:
        self.engine: AsyncEngine | None = None
        self.scoped_on: list[AsyncEngine] = []
        self.scoped_with: list[dict[str, object]] = []
        self.disposed: list[AsyncEngine] = []
        self.logins: list[str] = []


@pytest.fixture
def engine_spy(monkeypatch: pytest.MonkeyPatch) -> _EngineSpy:
    spy = _EngineSpy()
    real_create = db_module.create_engine
    real_scope = business_module.business_scope
    real_dispose = AsyncEngine.dispose

    def create(settings: Settings, *, login: str = "api") -> AsyncEngine:
        spy.logins.append(login)
        spy.engine = real_create(settings, login=login)  # type: ignore[arg-type]
        return spy.engine

    def scoped(engine: AsyncEngine, **kwargs: Any) -> BusinessScope:
        spy.scoped_on.append(engine)
        spy.scoped_with.append(kwargs)
        return real_scope(engine, **kwargs)

    async def dispose(self: AsyncEngine, close: bool = True) -> None:
        spy.disposed.append(self)
        await real_dispose(self, close)

    monkeypatch.setattr(db_module, "create_engine", create)
    monkeypatch.setattr(business_module, "business_scope", scoped)
    monkeypatch.setattr(AsyncEngine, "dispose", dispose)
    return spy


@pytest.fixture
def make_worker_settings(
    make_settings: Callable[..., Settings],
) -> Callable[..., Settings]:
    """Settings that hold the worker's own login too (T043)."""

    def build(**values: object) -> Settings:
        values.setdefault(
            "worker_database_url", SecretStr("postgresql://w:pw@127.0.0.1:1/postgres")
        )
        return make_settings(**values)

    return build


async def test_open_business_scope_logs_in_as_the_worker_never_the_api(
    make_settings: Callable[..., Settings],
    make_worker_settings: Callable[..., Settings],
    engine_spy: _EngineSpy,
) -> None:
    async with open_business_scope(make_worker_settings()):
        pass
    assert engine_spy.logins == ["worker"]
    # With only the API's login set, there is no scope: fixed text, no URL.
    with pytest.raises(WorkerDatabaseUrlMissing) as raised:
        async with open_business_scope(make_settings()):
            raise AssertionError("a scope was opened on the API's login")
    assert "postgresql" not in str(raised.value)


async def test_open_business_scope_builds_the_scope_on_the_base_engine(
    make_worker_settings: Callable[..., Settings], engine_spy: _EngineSpy
) -> None:
    async with open_business_scope(make_worker_settings()) as scope:
        assert callable(scope)
        assert engine_spy.engine is not None
        # The engine itself, never an `execution_options` copy (T033 O4).
        assert [e is engine_spy.engine for e in engine_spy.scoped_on] == [True]
        assert engine_spy.disposed == []  # still open while the scope is in use


async def test_open_business_scope_disposes_the_engine_on_a_normal_exit(
    make_worker_settings: Callable[..., Settings], engine_spy: _EngineSpy
) -> None:
    async with open_business_scope(make_worker_settings()):
        pass
    assert engine_spy.engine is not None
    assert [e is engine_spy.engine for e in engine_spy.disposed] == [True]


async def test_open_business_scope_disposes_the_engine_when_the_body_raises(
    make_worker_settings: Callable[..., Settings], engine_spy: _EngineSpy
) -> None:
    with pytest.raises(RuntimeError, match="inside"):
        async with open_business_scope(make_worker_settings()):
            raise RuntimeError("inside")
    assert engine_spy.engine is not None
    assert [e is engine_spy.engine for e in engine_spy.disposed] == [True]


async def test_open_business_scope_refuses_an_unguarded_engine_and_still_disposes_it(
    make_worker_settings: Callable[..., Settings],
    engine_spy: _EngineSpy,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made: list[AsyncEngine] = []

    def unguarded(settings: Settings, *, login: str = "api") -> AsyncEngine:
        engine = create_async_engine(UNGUARDED_URL)  # lazy: no connection is made
        made.append(engine)
        return engine

    monkeypatch.setattr(db_module, "create_engine", unguarded)
    entered = False
    with pytest.raises(ValueError, match="bypass") as raised:
        async with open_business_scope(make_worker_settings()):
            entered = True
    assert not entered  # it raised before yielding
    assert len(made) == 1
    assert [e is made[0] for e in engine_spy.disposed] == [True]
    assert "pw-sentinel" not in str(raised.value)


# T034 AC 6 (unit half): the shutdown bound is checked before any connection -------


@pytest.mark.parametrize("bad", [None, 0, 0.0, -1, float("nan"), float("inf")])
async def test_a_worker_needs_a_finite_positive_shutdown_timeout_before_any_connection(
    make_settings: Callable[..., Settings], bad: float | None
) -> None:
    queue = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    with pytest.raises(ValueError, match="shutdown_timeout"):
        await queue.run_worker(
            [Binding(NOTE_JOB, Calls())],
            ScopeLog(),
            wait=False,
            shutdown_timeout=bad,  # type: ignore[arg-type]
        )
    assert not queue.is_open  # nothing was opened, so nothing was tried


def test_the_default_shutdown_timeout_is_the_documented_bound() -> None:
    parameter = inspect.signature(ProcrastinateJobQueue.run_worker).parameters[
        "shutdown_timeout"
    ]
    assert parameter.default == SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS == 20.0
    handlers = inspect.signature(ProcrastinateJobQueue.run_worker).parameters[
        "install_signal_handlers"
    ]
    assert handlers.default is False  # in-process workers keep the old behaviour


# T034 AC 7 (unit half): `preflight` names the host and port, never the secret ------


async def test_preflight_on_an_unreachable_database_names_only_host_and_port(
    make_settings: Callable[..., Settings],
    caplog: pytest.LogCaptureFixture,
) -> None:
    queue = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    with caplog.at_level(logging.DEBUG), pytest.raises(JobQueueUnavailable) as raised:
        await queue.preflight()
    message = str(raised.value)
    assert "127.0.0.1:1" in message and "make up" in message
    texts = [message, repr(raised.value), *caplog.messages]
    for chained in (raised.value.__cause__, raised.value.__context__):
        texts += [str(chained), repr(chained)]
    assert all("pw-sentinel" not in t and "postgresql://" not in t for t in texts)
    assert raised.value.__cause__ is None and raised.value.__context__ is None
    assert not queue.is_open


# S6 AC 15 and 16: no scope default; `unscoped` belongs to the fake -----------------


def test_a_real_worker_has_no_default_scope(
    make_settings: Callable[..., Settings],
) -> None:
    parameter = inspect.signature(ProcrastinateJobQueue.run_worker).parameters["scope"]
    assert parameter.default is inspect.Parameter.empty


async def test_a_worker_asked_to_run_without_a_scope_fails_before_any_connection(
    make_settings: Callable[..., Settings],
) -> None:
    adapter = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    with pytest.raises(TypeError, match="scope"):
        await adapter.run_worker([Binding(NOTE_JOB, Calls())], wait=False)  # type: ignore[call-arg]
    assert not adapter.is_open


async def test_the_fake_s_unscoped_yields_a_session_that_cannot_run_a_statement() -> (
    None
):
    async with unscoped(BUSINESS) as session:
        with pytest.raises(UnboundExecutionError):
            await session.execute(text("select 1"))


def _names_in(node: ast.AST) -> list[str]:
    """The identifiers a node introduces or uses (imports, calls, definitions)."""
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Attribute):
        return [node.attr]
    if isinstance(node, ast.alias):
        return [node.name, node.asname or ""]
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return [node.name]
    return []


def test_only_the_fake_names_unscoped() -> None:
    root = Path(__file__).resolve().parents[3]
    fake = root / "apps/api/src/aibos_api/core/jobs/fake.py"
    sources = [
        *(root / "apps/api/src").rglob("*.py"),
        *(root / "apps/workers/src").rglob("*.py"),
    ]
    assert fake in sources
    named = [
        str(path.relative_to(root))
        for path in sources
        if path != fake
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if "unscoped" in _names_in(node)
    ]
    assert named == []
    assert re.search(r"\bunscoped\b", fake.read_text(encoding="utf-8"))


# AC 12 (no database): the adapter ----------------------------------------------


async def test_the_adapter_validates_before_it_touches_the_session(
    make_settings: Callable[..., Settings],
) -> None:
    queue = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    with pytest.raises(JobRejected):
        await queue.enqueue(
            SESSION,
            NOTE_JOB,
            business_id="not-a-uuid",  # type: ignore[arg-type]
            payload=Note(note="a"),
        )
    with pytest.raises(UnknownJob):
        await queue.enqueue(
            SESSION, UNKNOWN_JOB, business_id=BUSINESS, payload=Note(note="a")
        )


async def test_the_password_is_not_in_the_adapters_repr_or_str(
    make_settings: Callable[..., Settings],
) -> None:
    queue = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    assert "pw-sentinel" not in repr(queue)
    assert "pw-sentinel" not in str(queue)


async def test_a_worker_that_cannot_connect_fails_fast_and_never_prints_the_password(
    make_settings: Callable[..., Settings],
    caplog: pytest.LogCaptureFixture,
) -> None:
    queue = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    started = time.monotonic()
    with caplog.at_level(logging.DEBUG), pytest.raises(JobQueueUnavailable) as raised:
        await queue.run_worker([Binding(NOTE_JOB, Calls())], ScopeLog(), wait=False)
    assert time.monotonic() - started < POOL_TIMEOUT_SECONDS + 3
    error = raised.value
    texts = [str(error), repr(error), *caplog.messages]
    for chained in (error.__cause__, error.__context__):
        texts += [str(chained), repr(chained)]
    assert all("pw-sentinel" not in text for text in texts)
    assert not queue.is_open  # run_worker closed what it opened


async def test_a_failed_open_leaves_no_pool_running(
    make_settings: Callable[..., Settings],
) -> None:
    queue = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    with pytest.raises(JobQueueUnavailable):
        await queue.open()
    await asyncio.sleep(0)
    # psycopg_pool runs its connection attempts as tasks named after the pool.
    running = [t.get_name() for t in asyncio.all_tasks() if not t.done()]
    assert [name for name in running if "pool" in name.lower()] == []
    assert not queue.is_open


# The worker connects the way the engine does; the schema name is checked ----------

HOSTED = (
    "postgresql://u:pw-sentinel@db.example.com:5432/postgres"
    "?sslmode=verify-full&sslrootcert=/etc/ca.pem&options=-c%20statement_timeout%3D5s"
)


def test_tls_settings_in_the_database_url_reach_the_worker_connection() -> None:
    kwargs = build_connect_kwargs(make_url(HOSTED), schema="procrastinate")
    assert kwargs["sslmode"] == "verify-full"
    assert kwargs["sslrootcert"] == "/etc/ca.pem"
    assert (kwargs["host"], kwargs["port"], kwargs["dbname"]) == (
        "db.example.com",
        5432,
        "postgres",
    )


def test_our_search_path_is_added_to_the_options_the_url_carries() -> None:
    kwargs = build_connect_kwargs(make_url(HOSTED), schema="procrastinate")
    assert kwargs["options"] == "-c statement_timeout=5s -c search_path=procrastinate"
    assert "options" not in build_connect_kwargs(make_url(HOSTED.split("&options")[0]))


def test_a_socket_host_in_the_url_query_is_kept() -> None:
    kwargs = build_connect_kwargs(
        make_url("postgresql://u:pw-sentinel@/postgres?host=/var/run/postgresql")
    )
    assert kwargs["host"] == "/var/run/postgresql"


def test_the_adapter_connects_with_the_url_s_query_parameters(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(database_url=SecretStr(HOSTED))
    queue = ProcrastinateJobQueue(settings, [NOTE_JOB])
    assert queue._connect_args["sslmode"] == "verify-full"
    assert "pw-sentinel" not in repr(queue)


def test_the_workers_queue_connects_as_the_worker_and_the_apis_never_does(
    make_settings: Callable[..., Settings],
) -> None:
    """T043: the pool and LISTEN log in with `WORKER_DATABASE_URL` for the worker's
    queue; the API's queue (enqueue only) is built from `DATABASE_URL` alone, and a
    worker queue without the worker's login raises with fixed text."""
    settings = make_settings(
        database_url=SecretStr("postgresql://api-user:pw@db-api:5432/postgres"),
        worker_database_url=SecretStr(
            "postgresql://wk-user:pw@db-worker:5433/postgres"
        ),
    )
    worker = ProcrastinateJobQueue(settings, [NOTE_JOB], login="worker")
    assert worker._connect_args["user"] == "wk-user"
    assert worker._connect_args["host"] == "db-worker"
    api = ProcrastinateJobQueue(settings, [NOTE_JOB])
    assert api._connect_args["user"] == "api-user"
    with pytest.raises(WorkerDatabaseUrlMissing) as raised:
        ProcrastinateJobQueue(make_settings(), [NOTE_JOB], login="worker")
    assert "postgresql" not in str(raised.value)


@pytest.mark.parametrize(
    "schema",
    [
        "",
        "Upper",
        'a"b',
        "public; drop table x",
        "1starts_with_digit",
        "x" * 64,
        "public",
        "pg_catalog",
        "pg_toast",
        "pg_anything",
        "information_schema",
        "auth",
        "storage",
        "graphql",
        "graphql_public",
        "extensions",
        "realtime",
        "supabase_functions",
        "vault",
    ],
)
def test_a_schema_name_that_is_unsafe_or_reserved_is_refused(
    schema: str, make_settings: Callable[..., Settings]
) -> None:
    with pytest.raises(ValueError, match="schema"):
        ProcrastinateJobQueue(make_settings(), [NOTE_JOB], schema=schema)


@pytest.mark.parametrize(
    "schema", ["procrastinate", "aibos_jobs_test_0a1b2c", "x" * 63]
)
def test_an_ordinary_schema_name_is_accepted(
    schema: str, make_settings: Callable[..., Settings]
) -> None:
    ProcrastinateJobQueue(make_settings(), [NOTE_JOB], schema=schema)


# T019: the job's business and the adapter's refusals before the database -------


class RecordingSession:
    """A session double: records every statement and answers a scripted first value."""

    def __init__(self, business_value: str | None = None) -> None:
        self.business_value = business_value
        self.executed: list[tuple[str, dict[str, object]]] = []

    async def execute(self, statement: object, params: object = None) -> "_Result":
        self.executed.append((str(statement), dict(params or {})))  # type: ignore[call-overload]
        return _Result(self.business_value)

    def begin_nested(self) -> object:  # pragma: no cover - must not be reached
        raise AssertionError("the adapter went on to call the function")


class _Result:
    def __init__(self, value: str | None) -> None:
        self.value = value

    def scalar_one(self) -> str | None:
        return self.value


async def test_apply_job_business_refuses_a_non_uuid_before_any_sql() -> None:
    session = RecordingSession()
    for bad in ("11111111-1111-4111-8111-111111111111", None, 5, b"x"):
        with pytest.raises(TypeError) as raised:
            await apply_job_business(cast(AsyncSession, session), bad)  # type: ignore[arg-type]
        assert str(bad) not in str(raised.value)
    assert session.executed == []


async def test_apply_job_business_is_one_bound_transaction_local_statement() -> None:
    session = RecordingSession()
    await apply_job_business(cast(AsyncSession, session), BUSINESS)
    ((sql, params),) = session.executed
    assert params == {"business": str(BUSINESS)}
    assert str(BUSINESS) not in sql  # a bound parameter, never formatted into the SQL
    assert sql.count("set_config(") == 2
    assert sql.count(", true)") == 2 and "false" not in sql  # transaction-local
    assert "aibos.job_business_id" in sql
    # The marker: this transaction's own id, taken by the database in the statement.
    assert "set_config('aibos.job_xact', pg_current_xact_id()::text, true)" in sql
    assert "request.jwt" not in sql  # the owner's decision: not a JWT setting
    assert "'role'" not in sql  # the role is not changed


@pytest.mark.parametrize("value", [None, "", "not-a-uuid"])
async def test_the_adapter_refuses_an_enqueue_whose_business_is_missing(
    make_settings: Callable[..., Settings], value: str | None
) -> None:
    queue = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    session = RecordingSession(value)
    with pytest.raises(JobRejected) as raised:
        await queue.enqueue(
            cast(AsyncSession, session),
            NOTE_JOB,
            business_id=BUSINESS,
            payload=Note(note="a"),
        )
    assert str(BUSINESS) not in str(raised.value)
    assert len(session.executed) == 1  # only the read of the setting; no function call


async def test_the_adapter_refuses_a_job_business_that_is_another_business(
    make_settings: Callable[..., Settings],
) -> None:
    queue = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    other = uuid.UUID("22222222-2222-4222-8222-222222222222")
    session = RecordingSession(str(other))
    with pytest.raises(JobRejected, match="another business") as raised:
        await queue.enqueue(
            cast(AsyncSession, session),
            NOTE_JOB,
            business_id=BUSINESS,
            payload=Note(note="a"),
        )
    assert str(BUSINESS) not in str(raised.value) and str(other) not in str(
        raised.value
    )
    assert len(session.executed) == 1


@pytest.mark.parametrize("role", ["", "Aibos", 'a"b', "x" * 64, "queue role"])
def test_a_queue_role_name_that_is_not_a_plain_identifier_is_refused(
    role: str, make_settings: Callable[..., Settings]
) -> None:
    with pytest.raises(ValueError, match="queue role"):
        ProcrastinateJobQueue(make_settings(), [NOTE_JOB], queue_role=role)


class _Driver(Exception):
    """A stand-in for the driver's error: only its SQLSTATE matters here."""

    def __init__(self, sqlstate: str | None) -> None:
        super().__init__("driver text that must not reach the caller: " + str(BUSINESS))
        self.sqlstate = sqlstate


class _Nested:
    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False


class FailingSession(RecordingSession):
    """Reads the right business, then the function call fails with `sqlstate`."""

    def __init__(self, sqlstate: str | None) -> None:
        super().__init__(str(BUSINESS))
        self.sqlstate = sqlstate

    async def execute(self, statement: object, params: object = None) -> "_Result":
        if (
            params
        ):  # the function call carries parameters; the read of the setting does not
            raise DBAPIError("select ...", {}, _Driver(self.sqlstate))
        return await super().execute(statement, params)

    def begin_nested(self) -> _Nested:
        return _Nested()


@pytest.mark.parametrize("sqlstate", ["22023", "42501"])
async def test_only_the_function_s_refusals_are_a_job_rejected(
    make_settings: Callable[..., Settings], sqlstate: str
) -> None:
    queue = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    with pytest.raises(JobRejected) as raised:
        await queue.enqueue(
            cast(AsyncSession, FailingSession(sqlstate)),
            NOTE_JOB,
            business_id=BUSINESS,
            payload=Note(note="a"),
        )
    assert str(BUSINESS) not in str(raised.value)
    assert raised.value.__cause__ is None


@pytest.mark.parametrize(
    "sqlstate",
    [
        "08006",  # a connection failure
        "57014",  # query_canceled: a statement timeout
        "40001",  # serialization_failure
        "3F000",  # invalid_schema_name: the queue schema is not installed
        "42883",  # undefined_function: the migration is not applied
        "53300",  # too_many_connections
        None,  # a driver error with no SQLSTATE
    ],
)
async def test_any_other_database_error_is_the_queue_being_unavailable(
    make_settings: Callable[..., Settings], sqlstate: str | None
) -> None:
    queue = ProcrastinateJobQueue(make_settings(), [NOTE_JOB])
    with pytest.raises(JobQueueUnavailable) as raised:
        await queue.enqueue(
            cast(AsyncSession, FailingSession(sqlstate)),
            NOTE_JOB,
            business_id=BUSINESS,
            payload=Note(note="a"),
        )
    # The class of the driver's error, never its text.
    assert "_Driver" in str(raised.value)
    assert str(BUSINESS) not in str(raised.value)
    assert raised.value.__cause__ is None


# T047: the scope's statements, the identifier check and the wrapper session -----------


async def test_open_business_scope_passes_the_job_role(
    make_worker_settings: Callable[..., Settings], engine_spy: _EngineSpy
) -> None:
    async with open_business_scope(make_worker_settings()):
        pass
    async with open_business_scope(make_worker_settings(), job_role="t047j_abcd1234"):
        pass
    assert JOB_ROLE == "aibos_job"
    assert engine_spy.scoped_with == [
        {"job_role": "aibos_job"},
        {"job_role": "t047j_abcd1234"},
    ]


@pytest.mark.parametrize(
    "bad",
    ["x; drop", "", "Aibos_Job", "a b", "1x", "x-y", 'x"y', "x" * 64, "aibos_job;--"],
)
def test_a_job_role_that_is_not_a_plain_identifier_is_refused_before_any_connection(
    make_settings: Callable[..., Settings], bad: str
) -> None:
    engine = worker_engine(make_settings)
    with pytest.raises(ValueError, match="plain lower-case identifier") as raised:
        business_scope(engine, job_role=bad)
    assert bad not in str(raised.value) or bad == ""
    business_scope(engine, job_role="aibos_job")  # a plain identifier is accepted
    business_scope(engine, job_role="t047j_abcd1234")


# T076: no scope without a principal ---------------------------------------------------


def test_the_job_role_is_a_required_keyword_with_no_default() -> None:
    parameter = inspect.signature(business_scope).parameters["job_role"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is inspect.Parameter.empty
    assert parameter.annotation is str


def test_a_scope_without_a_job_role_is_refused_before_any_connection(
    make_settings: Callable[..., Settings],
) -> None:
    engine = worker_engine(make_settings)
    with pytest.raises(TypeError, match="job_role"):
        business_scope(engine)  # type: ignore[call-arg]
    with pytest.raises(ValueError, match="plain lower-case identifier"):
        business_scope(engine, job_role=None)  # type: ignore[arg-type]


class _Rows:
    def __init__(self, row: tuple[bool, ...]) -> None:
        self.row = row

    def scalar_one(self) -> bool:
        return self.row[0]

    def one(self) -> tuple[bool, ...]:
        return self.row


class _RecordingHandlerSession(business_module._HandlerSession):
    """The scope's own session class, with no database: it records every statement and
    answers the checks (`row` is the answer to the end-of-attempt check)."""

    row: tuple[bool, ...] = (True, True, True)

    def __init__(self) -> None:
        super().__init__()
        self.executed: list[tuple[str, dict[str, object]]] = []
        self.events: list[str] = []

    xids: list[str] | None = None  # the answers to `pg_current_xact_id()`, if scripted

    async def execute(self, statement: Any, params: Any = None, **kwargs: Any) -> Any:
        self.executed.append((str(statement), dict(params or {})))
        sql = str(statement)
        if sql == str(business_module._XACT) and self.xids:
            return _Rows((self.xids.pop(0),))  # type: ignore[arg-type]
        return _Rows(self.row if "is not distinct from" in sql else (True,))

    async def connection(self, **kwargs: Any) -> Any:  # type: ignore[override]
        class _Sync:
            def __init__(self) -> None:
                self.info: dict[str, Any] = {}

        class _Connection:
            sync_connection = _Sync()

        return _Connection()

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[Self]:  # type: ignore[override]
        yield self
        self.events.append("commit")

    async def __aexit__(self, *exc_info: object) -> None:
        self.events.append("closed")  # the scope lifted its own guard by now


@pytest.fixture
def recorded(
    monkeypatch: pytest.MonkeyPatch, make_settings: Callable[..., Settings]
) -> list[_RecordingHandlerSession]:
    made: list[_RecordingHandlerSession] = []

    def factory(*args: Any, **kwargs: Any) -> Callable[[], _RecordingHandlerSession]:
        def make() -> _RecordingHandlerSession:
            made.append(_RecordingHandlerSession())
            return made[-1]

        return make

    monkeypatch.setattr(business_module, "async_sessionmaker", factory)
    return made


def statement_kinds(session: _RecordingHandlerSession) -> list[str]:
    kinds = []
    for sql, _params in session.executed:
        if "current_user = session_user" in sql:
            kinds.append("same role")
        elif "aibos.job_business_id" in sql and "set_config" in sql:
            kinds.append("apply_job_business")
        elif "set_config('role'" in sql:
            kinds.append("switch role")
        elif sql == "select 1":
            kinds.append("probe")
        elif sql == str(business_module._XACT):
            kinds.append("xact")
        elif "is not distinct from" in sql:
            kinds.append("still the job")
        else:
            kinds.append(sql)
    return kinds


async def test_the_principal_scope_runs_its_statements_in_order(
    make_settings: Callable[..., Settings],
    recorded: list[_RecordingHandlerSession],
) -> None:
    scope = business_scope(worker_engine(make_settings), job_role="aibos_job")
    async with scope(BUSINESS) as session:
        assert isinstance(session, _RecordingHandlerSession)
        assert session.executed[2][0].count("set_config('role'") == 1
    (made,) = recorded
    assert statement_kinds(made) == [
        "same role",
        "apply_job_business",
        "switch role",
        "xact",
        "probe",
        "xact",
        "still the job",
    ]
    switch = made.executed[2]
    assert switch[1] == {"role": "aibos_job"}  # a bound parameter...
    assert "aibos_job" not in switch[0]  # ...never formatted into the SQL
    assert "true)" in switch[0] and "false" not in switch[0]  # transaction-local
    assert made.executed[-1][1] == {"role": "aibos_job", "business": str(BUSINESS)}
    assert made.events == ["commit", "closed"]


async def test_a_changed_role_business_or_marker_is_a_permanent_principal_error(
    make_settings: Callable[..., Settings],
    recorded: list[_RecordingHandlerSession],
) -> None:
    scope = business_scope(worker_engine(make_settings), job_role="aibos_job")
    for row in [(False, True, True), (True, False, True), (True, True, False)]:
        _RecordingHandlerSession.row = row
        try:
            with pytest.raises(JobPrincipalChanged) as raised:
                async with scope(BUSINESS):
                    pass
        finally:
            _RecordingHandlerSession.row = (True, True, True)
        assert str(BUSINESS) not in str(raised.value)
        assert "aibos_job" not in str(raised.value)
        assert recorded[-1].events == ["closed"]  # no commit: the attempt rolled back


def test_the_two_new_errors_are_permanent_and_never_retried() -> None:
    for error in (JobPrincipalChanged("x"), HandlerSessionMisuse("x")):
        assert isinstance(error, PermanentJobError)
        assert should_retry(error, attempt=1, max_attempts=5) is False


@pytest.mark.parametrize("name", ["commit", "rollback", "close"])
async def test_a_handler_cannot_commit_roll_back_or_close_its_session(
    make_settings: Callable[..., Settings],
    recorded: list[_RecordingHandlerSession],
    name: str,
) -> None:
    scope = business_scope(worker_engine(make_settings), job_role="aibos_job")
    async with scope(BUSINESS) as session:
        before = len(cast(_RecordingHandlerSession, session).executed)
        with pytest.raises(HandlerSessionMisuse):
            await getattr(session, name)()
        # No SQL was sent, and the session still works (the scope owns the transaction).
        assert len(cast(_RecordingHandlerSession, session).executed) == before
        await session.execute(text("select 1"))


async def test_a_transaction_that_moved_during_the_handler_fails_the_attempt(
    make_settings: Callable[..., Settings],
    recorded: list[_RecordingHandlerSession],
) -> None:
    """The backstop for a route the guards miss: the transaction id at the end is not
    the one at the start (something committed it)."""
    _RecordingHandlerSession.xids = ["100", "101"]
    try:
        with pytest.raises(HandlerSessionMisuse):
            async with business_scope(
                worker_engine(make_settings), job_role="aibos_job"
            )(BUSINESS):
                pass
    finally:
        _RecordingHandlerSession.xids = None
    assert recorded[-1].events == ["closed"]  # no commit


# T070: the retry stamp --------------------------------------------------------------
#
# The database fetches a job by its own `now()`; the worker cannot read that clock. A
# retry with no wait is stamped at a fixed instant every database clock has passed, so
# any clock difference leaves it due at once. The expected instants are literals, not
# the adapter's constant, so a changed constant fails here.

FIXED = datetime(2099, 6, 1, 12, 0, tzinfo=UTC)


def retry_at(
    definition: JobDefinition[Any],
    clock: Callable[[], datetime],
    *,
    attempts: int = 0,
    error: BaseException | None = None,
) -> datetime | None:
    """The adapter's decision for a failed run. `attempts` counts the runs before the
    one that failed, as Procrastinate's `job.attempts` does; the strategy reads only
    that field of the job."""
    decision = _RetryByDefinition(definition, clock).get_retry_decision(
        exception=error or RuntimeError("boom"),
        job=cast(Any, SimpleNamespace(attempts=attempts)),
    )
    return None if decision is None else decision.retry_at


@pytest.mark.parametrize(
    "clock",
    [
        lambda: datetime.now(UTC) + timedelta(days=1),
        lambda: datetime.now(UTC) - timedelta(days=1),
        lambda: FIXED,
    ],
    ids=["a-day-ahead", "a-day-behind", "fixed-2099"],
)
def test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock(
    clock: Callable[[], datetime],
) -> None:
    assert retry_at(NOTE_JOB, clock) == datetime(1970, 1, 1, tzinfo=UTC)


def test_a_retry_with_a_wait_is_stamped_by_the_injected_clock() -> None:
    """No real time is read and nothing sleeps: the clock is fixed."""
    assert retry_at(SLOW_JOB, lambda: FIXED) == FIXED + timedelta(seconds=3600)


def test_a_one_second_wait_is_stamped_by_the_clock_not_at_the_epoch() -> None:
    """The smallest real wait: only a wait of exactly zero gets the epoch."""
    one_second = JobDefinition(
        name="test.one_second", payload_model=Note, retry_wait_seconds=1
    )
    assert retry_at(one_second, lambda: FIXED) == FIXED + timedelta(seconds=1)


def test_a_permanent_error_gets_no_retry_decision() -> None:
    assert retry_at(NOTE_JOB, lambda: FIXED, error=PermanentJobError("no")) is None


def test_the_last_attempt_gets_no_retry() -> None:
    """`TWICE_JOB` allows two calls; the second (one run before it) is the last."""
    assert retry_at(TWICE_JOB, lambda: FIXED, attempts=1) is None


def test_a_shutdown_abort_with_attempts_left_is_retried_at_the_epoch() -> None:
    """A `CancelledError` (the worker stopping mid-job) is an ordinary failure."""
    stamp = retry_at(NOTE_JOB, lambda: FIXED, error=asyncio.CancelledError())
    assert stamp == datetime(1970, 1, 1, tzinfo=UTC)


def test_the_clock_is_keyword_only_and_defaults_to_the_real_utc_time(
    make_settings: Callable[..., Settings],
) -> None:
    """Every existing caller (the worker process, the integration fixtures) builds the
    adapter without a clock and gets the real one."""
    ProcrastinateJobQueue(make_settings(), [NOTE_JOB])  # builds with no clock
    parameter = inspect.signature(ProcrastinateJobQueue).parameters["clock"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is utc_now
    before = datetime.now(UTC)
    now = utc_now()
    assert now.tzinfo is UTC
    assert before <= now <= datetime.now(UTC)


# --- side transactions (T206, ADR-026 decision 2) -------------------------------------


def test_a_scope_with_a_side_hands_the_handler_a_transaction_for_its_business() -> None:
    business = uuid.uuid4()
    opened: list[uuid.UUID] = []

    @asynccontextmanager
    async def opening(business_id: uuid.UUID) -> AsyncIterator[Any]:
        opened.append(business_id)
        yield "a session"

    class WithSide:
        def __call__(self, business_id: uuid.UUID) -> Any:
            return opening(business_id)

        side = staticmethod(opening)

    side = side_scope_of(WithSide(), business)
    assert side is not None

    async def use() -> None:
        async with side() as session:
            assert cast(Any, session) == "a session"

    asyncio.run(use())
    assert opened == [business]


def test_a_scope_without_a_side_gives_none_and_the_context_refuses_to_use_one() -> None:
    assert side_scope_of(unscoped, uuid.uuid4()) is None
    context = JobContext(
        business_id=uuid.uuid4(),
        job_id=JobId(1),
        attempt=1,
        job_name="x",
        session=cast(Any, None),
    )
    with pytest.raises(JobError, match="no side transactions"):
        context.side_transaction()

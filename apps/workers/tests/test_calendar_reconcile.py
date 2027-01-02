"""The calendar reconciler's binding in the worker, without a database (T331 step 4):
the tick queues one run per due business under the one lock name, one failing business
or a failing lookup never stops the rest, a serving worker ticks and a draining one
never does, the job's one log line, and the settings' bounds against the policy.
The reconciler's decisions are `apps/api/tests/test_calendar_claims.py`; the lookup's
grant, the real queue and the run on real tables are
`tests/integration/test_google_reconcile.py`."""

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from typing import Any, ClassVar
from uuid import UUID, uuid4

import pytest
from aibos_api.core import db
from aibos_api.core.jobs.port import JobContext, JobId, PermanentJobError
from aibos_api.core.jobs.procrastinate_adapter import StalledSweep
from aibos_api.core.settings import Settings
from aibos_api.modules.integrations.calendars import (
    CalendarDirectory,
    same_calendar_for_all,
)
from aibos_api.modules.integrations.connections import Lookup
from aibos_api.modules.tools import ReconcileResult
from aibos_workers import calendar_reconcile, worker
from aibos_workers.calendar_reconcile import (
    CALENDAR_RECONCILE,
    CALENDAR_RECONCILE_LOCK,
    ReconcilePayload,
    enqueue_due,
    handle_calendar_reconcile,
)
from pydantic import SecretStr

pytestmark = pytest.mark.anyio


def _settings(**options: Any) -> Settings:
    return Settings(
        database_url=SecretStr("postgresql://u:p@127.0.0.1:1/none"),
        supabase_url="http://127.0.0.1:54321",
        **options,
    )


# --- the tick's logic -----------------------------------------------------------------


async def test_one_run_is_queued_per_due_business_and_a_waiting_one_stays() -> None:
    a, b, c = uuid4(), uuid4(), uuid4()
    waiting: set[UUID] = {b}
    queued: list[UUID] = []

    async def due() -> list[UUID]:
        return [a, b, c]

    async def enqueue_one(business_id: UUID) -> bool:
        if business_id in waiting:
            return False
        waiting.add(business_id)
        queued.append(business_id)
        return True

    first = await enqueue_due(due, enqueue_one)
    second = await enqueue_due(due, enqueue_one)
    assert (first.found, first.queued, first.failed) == (3, 2, 0)
    assert (second.found, second.queued, second.failed) == (3, 0, 0)
    assert queued == [a, c]


async def test_a_business_that_fails_never_stops_the_next_and_is_one_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    a, b, c = uuid4(), uuid4(), uuid4()
    done: list[UUID] = []

    async def due() -> list[UUID]:
        return [a, b, c]

    async def enqueue_one(business_id: UUID) -> bool:
        if business_id == b:
            raise RuntimeError("postgresql://user:secret@host/db")
        done.append(business_id)
        return True

    result = await enqueue_due(due, enqueue_one)
    assert done == [a, c] and (result.queued, result.failed) == (2, 1)
    failures = [r for r in caplog.records if "could not be queued" in r.getMessage()]
    assert [r.getMessage() for r in failures] == [
        "a calendar reconcile could not be queued (RuntimeError)"
    ]
    assert "secret" not in caplog.text and "postgresql" not in caplog.text


async def test_a_failing_lookup_is_one_line_and_queues_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)

    async def due() -> list[UUID]:
        raise ConnectionError("password=hunter2")

    async def enqueue_one(business_id: UUID) -> bool:
        raise AssertionError("nothing to queue")

    result = await enqueue_due(due, enqueue_one)
    assert (result.found, result.queued) == (0, 0)
    assert [r.getMessage() for r in caplog.records] == [
        "the calendar reconcile lookup failed (ConnectionError)"
    ]
    assert "hunter2" not in caplog.text


class WaitingQueue:
    """The queue's `enqueue_once` as the real one answers it: the lock is per business
    (the SQL puts the business id in front of the name), None while one waits."""

    def __init__(self) -> None:
        self.waiting: set[tuple[UUID, str]] = set()
        self.calls: list[tuple[str, UUID, str, ReconcilePayload]] = []

    async def enqueue_once(
        self, session: Any, job: Any, *, business_id: UUID, **kwargs: Any
    ) -> int | None:
        key = (business_id, kwargs["queueing_lock"])
        if key in self.waiting:
            return None
        self.waiting.add(key)
        self.calls.append(
            (job.name, business_id, kwargs["queueing_lock"], kwargs["payload"])
        )
        return len(self.calls)


@asynccontextmanager
async def _session(*args: Any) -> AsyncIterator[Any]:
    yield object()


async def test_the_worker_tick_queues_every_due_business_under_the_one_lock_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one lock name does not limit a tick to one business: the queue scopes the
    lock by business. The lookup gets the settings' bounded numbers as arguments."""
    ids = [uuid4(), uuid4(), uuid4()]
    asked: list[dict[str, Any]] = []

    async def lookup(session: Any, **arguments: Any) -> list[UUID]:
        asked.append(arguments)
        return ids

    monkeypatch.setattr(db, "session_scope", _session)
    monkeypatch.setattr(worker, "calendar_due_businesses", lookup)
    queue = WaitingQueue()
    scope = _session  # a business scope: `scope(business_id)` is a context manager
    options: dict[str, Any] = {
        "grace": timedelta(seconds=700),
        "keep_age": timedelta(days=20),
        "limit": 7,
    }
    first = await worker.calendar_reconcile_tick(
        object(),  # type: ignore[arg-type]
        queue,  # type: ignore[arg-type]
        scope,
        **options,
    )
    again = await worker.calendar_reconcile_tick(
        object(),  # type: ignore[arg-type]
        queue,  # type: ignore[arg-type]
        scope,
        **options,
    )
    assert (first.found, first.queued, first.failed) == (3, 3, 0)
    assert again.queued == 0  # each business's waiting job holds its own lock
    assert [(name, business) for name, business, _, _ in queue.calls] == [
        ("calendar.reconcile", business) for business in ids
    ]
    assert {lock for _, _, lock, _ in queue.calls} == {CALENDAR_RECONCILE_LOCK}
    assert all(payload == ReconcilePayload() for *_, payload in queue.calls)
    assert asked == [options, options]


def test_the_job_is_one_attempt_with_the_documented_names() -> None:
    assert CALENDAR_RECONCILE.name == "calendar.reconcile"
    assert CALENDAR_RECONCILE_LOCK == "calendar-reconcile"
    # The tick is the retry (a job whose worker died is not started over a delete).
    assert CALENDAR_RECONCILE.max_attempts == 1
    assert CALENDAR_RECONCILE in {b.definition for b in worker.HANDLERS}


# --- a serving worker ticks, a draining one never -------------------------------------


class _Engine:
    disposed = False

    async def dispose(self) -> None:
        self.disposed = True


class _Queue:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def preflight(self) -> None: ...

    async def open(self) -> None: ...

    async def close(self) -> None: ...

    async def recover_stalled_jobs(self) -> StalledSweep:
        return StalledSweep()

    async def move_old_jobs(self) -> int:
        return 0

    async def run_worker(self, handlers: Any, scope: Any, **kwargs: Any) -> None:
        if kwargs["wait"]:
            await asyncio.sleep(0.2)


@asynccontextmanager
async def _scope(
    settings: Any, *, job_role: str, connections: int
) -> AsyncIterator[Any]:
    yield object()


async def _ticks(
    monkeypatch: pytest.MonkeyPatch, *, drain: bool
) -> tuple[list[dict[str, Any]], _Engine]:
    ticks: list[dict[str, Any]] = []
    engine = _Engine()
    enough = asyncio.Event()

    async def count(*args: Any, **arguments: Any) -> None:
        ticks.append(arguments)
        if len(ticks) >= 3:
            enough.set()

    async def billing(*args: Any, **arguments: Any) -> None:
        return None

    class ServingQueue(_Queue):
        async def run_worker(self, handlers: Any, scope: Any, **kwargs: Any) -> None:
            if kwargs["wait"]:
                await asyncio.wait_for(enough.wait(), 10)
            else:
                # A draining worker spends real time here (its queue is being run), so
                # a tick that WAS started would land before it returns (T331 review Q2).
                await asyncio.sleep(0.05)

    def create(settings: Any, *, login: str = "api", connections: int) -> Any:
        assert login == "worker"
        return engine

    monkeypatch.setattr(worker, "ProcrastinateJobQueue", ServingQueue)
    monkeypatch.setattr(worker, "open_business_scope", _scope)
    monkeypatch.setattr(db, "create_engine", create)
    monkeypatch.setattr(db, "create_session_factory", lambda engine: object())
    monkeypatch.setattr(worker, "billing_tick", billing)
    monkeypatch.setattr(worker, "calendar_reconcile_tick", count)
    await worker._run(
        _settings(
            calendar_reconcile_grace_seconds=900,
            calendar_claims_keep_days=20,
            calendar_reconcile_businesses_per_tick=40,
        ),
        worker.Options(drain=drain),
        schema="s",
        queue_role="q",
        job_role="j",
        shutdown_timeout=1,
        handlers=worker.HANDLERS,
        sweep_interval=100,
        billing_interval=100,
        reconcile_interval=0.001,
    )
    return ticks, engine


async def test_a_serving_worker_ticks_with_the_settings_and_a_draining_one_never_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served, engine = await _ticks(monkeypatch, drain=False)
    assert len(served) >= 3 and engine.disposed
    assert served[0] == {
        "grace": timedelta(seconds=900),
        "keep_age": timedelta(days=20),
        "limit": 40,
    }
    drained, engine = await _ticks(monkeypatch, drain=True)
    assert drained == [] and engine.disposed


async def test_the_tick_interval_is_the_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no test override the loop runs every `CALENDAR_RECONCILE_TICK_SECONDS`
    (and billing's every `BILLING_TICK_SECONDS`): a wrong setting name would read the
    wrong one and no other test would notice (T331 review Q2)."""
    seen: dict[str, float] = {}

    async def record(tick: Any, interval: float, *args: Any, **kwargs: Any) -> None:
        seen[kwargs.get("what", "billing")] = interval

    def create(settings: Any, *, login: str = "api", connections: int) -> Any:
        return _Engine()

    monkeypatch.setattr(worker, "ProcrastinateJobQueue", _Queue)
    monkeypatch.setattr(worker, "open_business_scope", _scope)
    monkeypatch.setattr(db, "create_engine", create)
    monkeypatch.setattr(db, "create_session_factory", lambda engine: object())
    monkeypatch.setattr(worker, "tick_forever", record)
    await worker._run(
        _settings(calendar_reconcile_tick_seconds=47, billing_tick_seconds=91),
        worker.Options(drain=False),
        schema="s",
        queue_role="q",
        job_role="j",
        shutdown_timeout=1,
        handlers=worker.HANDLERS,
        sweep_interval=100,
    )
    assert seen["calendar reconcile"] == 47 and seen["billing"] == 91


def test_the_real_process_start_configures_the_reconciler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without `configure_reconcile` in `run_process` every `calendar.reconcile` job
    fails for good and the whole task is silently off in production (T331 review Q1):
    start the process (its serve step stubbed) and ask the job's own configuration."""
    settings = _settings(
        app_env="local",
        worker_database_url=SecretStr("postgresql://w:pw@127.0.0.1:1/db"),
        calendar_reconcile_grace_seconds=900,
        calendar_reconcile_touch_tolerance_seconds=7,
        calendar_reconcile_run_seconds=33,
    )
    directory = same_calendar_for_all(None)

    async def nothing(*args: object, **kwargs: object) -> None:
        return None

    def keep(_settings: Settings, *, messaging: object = None) -> Any:
        return SimpleNamespace(calendars=directory)

    monkeypatch.setattr(worker, "load_settings", lambda: settings)
    monkeypatch.setattr(worker, "_serve", nothing)
    monkeypatch.setattr(worker, "configure", keep)
    calendar_reconcile.forget()
    try:
        assert worker.run_process(worker.Options()) == worker.EXIT_OK
        (config,) = calendar_reconcile._config
        assert config.calendars is directory
        assert config.policy.grace == timedelta(seconds=900)
        assert config.policy.touch_tolerance == timedelta(seconds=7)
        assert config.policy.max_run == timedelta(seconds=33)
    finally:
        calendar_reconcile.forget()


async def test_a_failing_tick_is_named_and_never_ends_the_loop(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    calls = 0
    enough = asyncio.Event()

    async def tick() -> None:
        nonlocal calls
        calls += 1
        if calls >= 3:
            enough.set()
        if calls == 1:
            raise RuntimeError("password=hunter2")

    task = asyncio.ensure_future(
        worker.tick_forever(tick, 0.001, what="calendar reconcile")
    )
    await asyncio.wait_for(enough.wait(), 10)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert "the calendar reconcile tick failed (RuntimeError)" in caplog.text
    assert "hunter2" not in caplog.text


# --- the job ------------------------------------------------------------------------


class _Store:
    made: ClassVar[list[tuple[Any, UUID]]] = []

    def __init__(self, side: Any, business_id: UUID) -> None:
        self.made.append((side, business_id))


def _context(business_id: UUID) -> JobContext:
    return JobContext(
        business_id=business_id,
        job_id=JobId(1),
        attempt=1,
        job_name="calendar.reconcile",
        session=object(),  # type: ignore[arg-type]
        side=None,
    )


async def test_a_job_without_the_process_configuration_fails_for_good() -> None:
    calendar_reconcile.forget()
    with pytest.raises(PermanentJobError):
        await handle_calendar_reconcile(_context(uuid4()), ReconcilePayload())


async def test_a_run_logs_one_line_with_the_business_and_counts_only(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    business = uuid4()
    seen: dict[str, Any] = {}

    class Google:
        async def lookup(self, _scope: Any, business_id: UUID, *, writer: bool) -> Any:
            assert writer
            seen["calendar_for"] = business_id
            return Lookup("none")

    async def reconcile(
        business_id: UUID, calendar: Any, store: Any, *, policy: Any
    ) -> ReconcileResult:
        seen.update(business=business_id, calendar=calendar, policy=policy)
        return ReconcileResult(
            business_id, swept=3, removed=1, late=2, stopped="timeout"
        )

    monkeypatch.setattr(calendar_reconcile, "reconcile_business", reconcile)
    monkeypatch.setattr(calendar_reconcile, "SqlClaimStore", _Store)
    google: Any = Google()
    calendars = CalendarDirectory(lambda _business: None, google=google)
    calendar_reconcile.configure(_settings(), calendars)
    try:
        await handle_calendar_reconcile(_context(business), ReconcilePayload())
    finally:
        calendar_reconcile.forget()
    assert seen["calendar_for"] == business == seen["business"]
    assert seen["calendar"] is None
    assert _Store.made[-1][1] == business  # the store is the business's own
    (line,) = [r for r in caplog.records if r.getMessage() == "calendar reconcile ran"]
    fields = line.fields  # type: ignore[attr-defined]
    assert fields["business_id"] == str(business)
    assert (fields["swept"], fields["removed"], fields["late"]) == (3, 1, 2)
    assert fields["stopped"] == "timeout"
    # Only the business id, the counts and the code of the error that ended the run.
    assert set(fields) == {
        "business_id",
        "swept",
        "removed",
        "gone",
        "no_event",
        "changed",
        "skipped_booked",
        "skipped_young",
        "skipped_live",
        "skipped_past",
        "late",
        "deferred",
        "unreached",
        "stopped",
    }


# --- the settings against the policy --------------------------------------------------

_EDGES: Sequence[dict[str, int]] = (
    {
        "calendar_reconcile_grace_seconds": 120,
        "calendar_claims_keep_days": 16,
        "calendar_reconcile_claims_per_run": 1,
        "calendar_reconcile_delete_margin_seconds": 15,
        "calendar_reconcile_touch_tolerance_seconds": 1,
        "calendar_reconcile_run_seconds": 10,
    },
    {
        "calendar_reconcile_grace_seconds": 86400,
        "calendar_claims_keep_days": 365,
        "calendar_reconcile_claims_per_run": 200,
        "calendar_reconcile_delete_margin_seconds": 45,
        "calendar_reconcile_touch_tolerance_seconds": 60,
        "calendar_reconcile_run_seconds": 600,
    },
    {},  # the defaults
)


@pytest.mark.parametrize("options", _EDGES)
def test_no_legal_set_of_settings_makes_the_policy_refuse(
    options: dict[str, int],
) -> None:
    """The bounds in `core/settings.py` sit inside `ReconcilePolicy`'s, so a worker that
    started can never crash a job on its configuration."""
    config = calendar_reconcile.reconcile_config(
        _settings(**options), same_calendar_for_all(None)
    )
    policy = config.policy
    assert policy.grace == timedelta(
        seconds=options.get("calendar_reconcile_grace_seconds", 600)
    )
    assert policy.keep_age == timedelta(
        days=options.get("calendar_claims_keep_days", 30)
    )
    assert policy.max_claims == options.get("calendar_reconcile_claims_per_run", 20)
    assert policy.delete_margin == timedelta(
        seconds=options.get("calendar_reconcile_delete_margin_seconds", 30)
    )
    assert policy.touch_tolerance == timedelta(
        seconds=options.get("calendar_reconcile_touch_tolerance_seconds", 10)
    )
    assert policy.max_run == timedelta(
        seconds=options.get("calendar_reconcile_run_seconds", 60)
    )

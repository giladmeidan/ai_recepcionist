"""The billing tick's logic without a database (T455): one close queued per due
business, none for a business that already has one waiting, a failure of one never
stops the next, and a failing lookup is one line. The close itself and the lookup's
grant are `tests/integration/test_billing_close.py` and the tenant-isolation
suite's."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid4

import pytest
from aibos_api.core import db
from aibos_api.core.credentials import CredentialKeyring
from aibos_api.core.jobs.procrastinate_adapter import StalledSweep
from aibos_api.core.settings import Settings
from aibos_api.modules.billing.demo_payments import DemoPayments
from aibos_api.modules.billing.fake_payments import FakePayments
from aibos_workers import billing as billing_module
from aibos_workers import worker
from aibos_workers.billing import (
    BILLING_CLOSE,
    BILLING_CLOSE_LOCK,
    BILLING_COLLECT,
    CollectPayload,
    configure_payments,
    enqueue_due,
    payments_configured,
)
from pydantic import SecretStr

pytestmark = pytest.mark.anyio


async def test_one_close_is_queued_per_due_business_and_a_waiting_one_stays() -> None:
    a, b, c = uuid4(), uuid4(), uuid4()
    waiting: set[UUID] = {b}  # b's close is still on the queue from the last tick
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
        "a billing close could not be queued (RuntimeError)"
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
        "the billing lookup failed (ConnectionError)"
    ]
    assert "hunter2" not in caplog.text


async def test_the_loop_ticks_at_once_then_every_interval_past_a_failing_tick() -> None:
    calls = 0
    enough = asyncio.Event()

    async def tick() -> None:
        nonlocal calls
        calls += 1
        if calls >= 4:
            enough.set()
        if calls == 2:
            raise RuntimeError("one bad tick")

    task = asyncio.ensure_future(worker.tick_forever(tick, 0.001))
    # Waits for the fourth tick (no sleeping for a time): the failing second did not end
    # the loop. A loop that ended would leave this to time out.
    await asyncio.wait_for(enough.wait(), 10)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert calls >= 4


def test_the_close_job_has_a_lock_and_a_few_retries() -> None:
    assert BILLING_CLOSE.name == "billing.close_period"
    assert BILLING_CLOSE.max_attempts == 3
    assert BILLING_CLOSE_LOCK == "billing-close"


class _Engine:
    disposed = False

    async def dispose(self) -> None:
        self.disposed = True


class _Queue:
    """Just enough of the queue for `_run`: a serving `run_worker` stays up a moment."""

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


def _for_the_worker(engine: Any) -> Any:
    """`db.create_engine` as the worker calls it: the billing lookup is built on the
    worker's own login (T043), never the API's."""

    def create(settings: Any, *, login: str = "api", connections: int) -> Any:
        assert login == "worker"
        return engine

    return create


@asynccontextmanager
async def _scope(
    settings: Any, *, job_role: str, connections: int
) -> AsyncIterator[Any]:
    yield object()


async def _ticks(
    monkeypatch: pytest.MonkeyPatch, *, drain: bool
) -> tuple[int, _Engine]:
    ticks: list[int] = []
    engine = _Engine()
    enough = asyncio.Event()

    async def count(*args: Any) -> None:
        ticks.append(1)
        if len(ticks) >= 3:
            enough.set()

    class ServingQueue(_Queue):
        async def run_worker(self, handlers: Any, scope: Any, **kwargs: Any) -> None:
            if kwargs["wait"]:
                # A serving worker runs until the third tick has happened (a stop).
                await asyncio.wait_for(enough.wait(), 10)

    monkeypatch.setattr(worker, "ProcrastinateJobQueue", ServingQueue)
    monkeypatch.setattr(worker, "open_business_scope", _scope)
    monkeypatch.setattr(db, "create_engine", _for_the_worker(engine))
    monkeypatch.setattr(db, "create_session_factory", lambda engine: object())
    monkeypatch.setattr(worker, "billing_tick", count)
    await worker._run(
        Settings(
            database_url=SecretStr("postgresql://u:p@127.0.0.1:1/none"),
            supabase_url="http://127.0.0.1:54321",
        ),
        worker.Options(drain=drain),
        schema="s",
        queue_role="q",
        job_role="j",
        shutdown_timeout=1,
        handlers=worker.HANDLERS,
        sweep_interval=100,
        billing_interval=0.001,
    )
    return len(ticks), engine


async def test_a_serving_worker_ticks_and_a_draining_one_never_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    served, engine = await _ticks(monkeypatch, drain=False)
    assert served >= 3 and engine.disposed
    drained, engine = await _ticks(monkeypatch, drain=True)
    assert drained == 0 and engine.disposed


async def test_the_loop_stops_when_told_and_never_cuts_a_tick_in_flight() -> None:
    """The process stops it with an event, so a lookup in flight finishes: cancelling
    it made the driver log a warning after the worker's last line."""
    started, finished = asyncio.Event(), asyncio.Event()
    stop = asyncio.Event()

    release = asyncio.Event()

    async def tick() -> None:
        started.set()
        await release.wait()
        finished.set()

    task = asyncio.ensure_future(worker.tick_forever(tick, 60, stop))
    await started.wait()
    stop.set()
    release.set()
    await asyncio.wait_for(task, 10)
    assert finished.is_set()


async def test_a_stop_waits_for_the_tick_in_flight_so_the_last_line_is_worker_stopped(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A signal ends `run_worker` while a tick's lookup is still running; it finishes
    (and logs) BEFORE "worker stopped", and the engine is closed after it. Ordered by
    events, no sleeps."""
    in_flight, released = asyncio.Event(), asyncio.Event()
    engine = _Engine()
    order: list[str] = []

    class StoppedQueue(_Queue):
        async def run_worker(self, handlers: Any, scope: Any, **kwargs: Any) -> None:
            await in_flight.wait()  # the tick has started its lookup
            asyncio.get_running_loop().call_soon(
                released.set
            )  # and ends after the stop

    async def slow_tick(*args: Any) -> None:
        in_flight.set()
        await released.wait()
        worker.logger.warning("the billing lookup failed (ProgrammingError)")
        order.append("tick finished")

    async def dispose() -> None:
        order.append("engine closed")

    monkeypatch.setattr(engine, "dispose", dispose)
    monkeypatch.setattr(worker, "ProcrastinateJobQueue", StoppedQueue)
    monkeypatch.setattr(worker, "open_business_scope", _scope)
    monkeypatch.setattr(db, "create_engine", _for_the_worker(engine))
    monkeypatch.setattr(db, "create_session_factory", lambda engine: object())
    monkeypatch.setattr(worker, "billing_tick", slow_tick)
    with caplog.at_level(logging.INFO):
        await worker._run(
            Settings(
                database_url=SecretStr("postgresql://u:p@127.0.0.1:1/none"),
                supabase_url="http://127.0.0.1:54321",
            ),
            worker.Options(drain=False),
            schema="s",
            queue_role="q",
            job_role="j",
            shutdown_timeout=1,
            handlers=worker.HANDLERS,
            sweep_interval=100,
            billing_interval=60,
        )
    messages = [r.getMessage() for r in caplog.records]
    assert messages[-1] == "worker stopped"
    assert "the billing lookup failed (ProgrammingError)" in messages
    assert order == ["tick finished", "engine closed"]


async def test_a_tick_that_never_ends_is_cancelled_after_the_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The stop waits for a tick in flight only up to `TICK_STOP_SECONDS`."""
    monkeypatch.setattr(worker, "TICK_STOP_SECONDS", 0.001)
    cancelled = asyncio.Event()
    started = asyncio.Event()
    stop = asyncio.Event()

    async def tick() -> None:
        started.set()
        try:
            await asyncio.Event().wait()  # never ends
        except asyncio.CancelledError:
            cancelled.set()
            raise

    task = asyncio.ensure_future(worker.tick_forever(tick, 60, stop))
    await started.wait()
    await worker.stop_ticks(task, stop)
    assert cancelled.is_set() and task.done()


# --- T457: the collection's part of the loop ---------------------------------------


async def test_the_collection_tick_follows_the_close_only_with_a_gateway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order: list[str] = []

    async def close(*args: Any) -> None:
        order.append("close")

    async def collect(*args: Any) -> None:
        order.append("collect")

    monkeypatch.setattr(worker, "billing_tick", close)
    monkeypatch.setattr(worker, "collect_tick", collect)
    ours: Any = object()
    await worker.billing_ticks(ours, ours, ours, collect=False)
    assert order == ["close"]
    await worker.billing_ticks(ours, ours, ours, collect=True)
    assert order == ["close", "close", "collect"]


async def _collect_flag(
    monkeypatch: pytest.MonkeyPatch, gateway: bool, handlers: Any
) -> bool:
    """The `collect` the serving worker passes to its tick."""
    seen: list[bool] = []
    first = asyncio.Event()

    async def record(*args: Any, collect: bool) -> None:
        seen.append(collect)
        first.set()

    class ServingQueue(_Queue):
        async def run_worker(self, handlers: Any, scope: Any, **kwargs: Any) -> None:
            await asyncio.wait_for(first.wait(), 10)

    monkeypatch.setattr(worker, "ProcrastinateJobQueue", ServingQueue)
    monkeypatch.setattr(worker, "open_business_scope", _scope)
    monkeypatch.setattr(db, "create_engine", _for_the_worker(_Engine()))
    monkeypatch.setattr(db, "create_session_factory", lambda engine: object())
    monkeypatch.setattr(worker, "billing_ticks", record)
    configure_payments(FakePayments() if gateway else None, CredentialKeyring(()))
    try:
        await worker._run(
            Settings(
                database_url=SecretStr("postgresql://u:p@127.0.0.1:1/none"),
                supabase_url="http://127.0.0.1:54321",
            ),
            worker.Options(drain=False),
            schema="s",
            queue_role="q",
            job_role="j",
            shutdown_timeout=1,
            handlers=handlers,
            sweep_interval=100,
            billing_interval=60,
        )
    finally:
        configure_payments(None, CredentialKeyring(()))
    return seen[0]


async def test_the_serving_worker_collects_only_with_a_gateway_and_the_collect_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    every = worker.HANDLERS
    without = [b for b in every if b.definition != BILLING_COLLECT]
    assert len(without) == len(every) - 1
    assert await _collect_flag(monkeypatch, True, every) is True
    assert await _collect_flag(monkeypatch, False, every) is False
    assert await _collect_flag(monkeypatch, True, without) is False


async def test_a_stop_waits_for_a_collection_tick_in_flight() -> None:
    """The collection is the second half of the tick: a stop during it finishes it
    before the stop returns (ordered by events, no sleeps)."""
    started, release = asyncio.Event(), asyncio.Event()
    order: list[str] = []
    stop = asyncio.Event()

    async def tick() -> None:
        started.set()
        await release.wait()
        order.append("collection finished")

    task = asyncio.ensure_future(worker.tick_forever(tick, 60, stop))
    await started.wait()
    stopping = asyncio.ensure_future(worker.stop_ticks(task, stop))
    asyncio.get_running_loop().call_soon(release.set)
    await stopping
    order.append("stopped")
    assert order == ["collection finished", "stopped"] and task.done()


@pytest.mark.parametrize("demo", [True, False])
def test_the_process_builds_the_demo_gateway_only_when_the_settings_say_so(
    monkeypatch: pytest.MonkeyPatch, demo: bool
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/none")
    monkeypatch.setenv("WORKER_DATABASE_URL", "postgresql://w:p@127.0.0.1:1/none")
    monkeypatch.setenv("SUPABASE_URL", "http://127.0.0.1:54321")
    monkeypatch.setenv("APP_ENV", "local")
    monkeypatch.delenv("PAYMENTS_DEMO", raising=False)
    if demo:
        monkeypatch.setenv("PAYMENTS_DEMO", "1")

    async def serve(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(worker, "_serve", serve)
    try:
        assert worker.main([]) == 0
        assert payments_configured() is demo
        if demo:
            assert isinstance(_payments_port(), DemoPayments)
    finally:
        configure_payments(None, CredentialKeyring(()))
        logging.captureWarnings(False)


def _payments_port() -> object:
    return billing_module._payments[0][0]


async def test_a_collect_job_without_a_gateway_charges_nothing_and_says_so(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def never(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("no gateway: no collection")

    monkeypatch.setattr(billing_module, "collect", never)
    configure_payments(None, CredentialKeyring(()))
    context: Any = type("Context", (), {"business_id": uuid4()})()
    with caplog.at_level(logging.INFO):
        await billing_module.handle_billing_collect(context, CollectPayload())
    assert [r.getMessage() for r in caplog.records] == [
        "billing collection skipped: no payment gateway is configured"
    ]

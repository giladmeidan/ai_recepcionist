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
from aibos_api.core.jobs.procrastinate_adapter import StalledSweep
from aibos_api.core.settings import Settings
from aibos_workers import worker
from aibos_workers.billing import BILLING_CLOSE, BILLING_CLOSE_LOCK, enqueue_due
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

    async def tick() -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("one bad tick")

    task = asyncio.ensure_future(worker.tick_forever(tick, 0.01))
    await asyncio.sleep(0.15)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert calls >= 4  # the first at once, the failing second did not end the loop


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

    async def run_worker(self, handlers: Any, scope: Any, **kwargs: Any) -> None:
        if kwargs["wait"]:
            await asyncio.sleep(0.2)


@asynccontextmanager
async def _scope(settings: Any, *, job_role: str) -> AsyncIterator[Any]:
    yield object()


async def _ticks(
    monkeypatch: pytest.MonkeyPatch, *, drain: bool
) -> tuple[int, _Engine]:
    ticks: list[int] = []
    engine = _Engine()

    async def count(*args: Any) -> None:
        ticks.append(1)

    monkeypatch.setattr(worker, "ProcrastinateJobQueue", _Queue)
    monkeypatch.setattr(worker, "open_business_scope", _scope)
    monkeypatch.setattr(db, "create_engine", lambda settings: engine)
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
        billing_interval=0.02,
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

    async def tick() -> None:
        started.set()
        await asyncio.sleep(0.05)
        finished.set()

    task = asyncio.ensure_future(worker.tick_forever(tick, 60, stop))
    await started.wait()
    stop.set()
    await asyncio.wait_for(task, 1)
    assert finished.is_set()

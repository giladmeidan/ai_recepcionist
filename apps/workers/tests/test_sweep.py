"""The worker's stalled-job sweep and its move of old jobs around the queue's own (T066,
T379): a failing one is one log line with a class name and never the worker's end, and
the periodic one runs until it is cancelled. The sweep itself is
`tests/integration/test_worker_process.py`'s, the move `test_worker_lanes.py`'s."""

import asyncio
import logging
from typing import Any

import pytest
from aibos_api.core.jobs.procrastinate_adapter import StalledSweep
from aibos_workers import worker

pytestmark = pytest.mark.anyio


class FakeQueue:
    def __init__(self, *results: StalledSweep | Exception) -> None:
        self.results = list(results)
        self.sweeps = self.moves = 0
        self.moved: int | Exception = 0

    async def move_old_jobs(self) -> int:
        self.moves += 1
        if isinstance(self.moved, Exception):
            raise self.moved
        return self.moved

    async def recover_stalled_jobs(self) -> StalledSweep:
        self.sweeps += 1
        result = self.results.pop(0) if self.results else StalledSweep()
        if isinstance(result, Exception):
            raise result
        return result


async def test_a_failed_sweep_is_one_line_with_the_class_and_not_the_workers_end(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    queue: Any = FakeQueue(RuntimeError("postgresql://user:secret@host/db"))
    await worker.sweep_stalled(queue)  # does not raise
    assert [r.getMessage() for r in caplog.records] == [
        "the stalled-job sweep failed (RuntimeError)"
    ]
    assert "secret" not in caplog.text and "postgresql" not in caplog.text


async def test_a_sweep_that_recovered_something_says_the_ids_and_nothing_else(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    queue: Any = FakeQueue(StalledSweep(retried=(3, 4), failed=(5,)), StalledSweep())
    await worker.sweep_stalled(queue)
    await worker.sweep_stalled(queue)  # nothing stalled: no line
    (record,) = caplog.records
    assert record.getMessage() == "stalled jobs recovered"
    assert record.fields == {"retried": [3, 4], "failed": [5]}  # type: ignore[attr-defined]


async def test_a_move_says_how_many_and_a_failed_one_is_one_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    queue: Any = FakeQueue()
    await worker.tidy_queue(queue)  # nothing stalled, nothing old: no line
    queue.moved = 2
    await worker.tidy_queue(queue)
    queue.moved = RuntimeError("postgresql://user:secret@host/db")
    await worker.tidy_queue(queue)  # does not raise
    assert [(r.getMessage(), getattr(r, "fields", None)) for r in caplog.records] == [
        ("old jobs moved to their lane", {"moved": 2}),
        ("old jobs could not be moved (RuntimeError)", None),
    ]


async def test_the_periodic_sweep_runs_every_interval_until_it_is_cancelled() -> None:
    queue: Any = FakeQueue()
    task = asyncio.ensure_future(worker.sweep_forever(queue, 0.01))
    await asyncio.sleep(0.15)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert queue.sweeps >= 3 and queue.moves >= 3
    stopped = queue.sweeps
    await asyncio.sleep(0.05)
    assert queue.sweeps == stopped  # nothing runs after the cancel

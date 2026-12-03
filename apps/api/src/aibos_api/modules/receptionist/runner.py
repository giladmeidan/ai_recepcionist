"""Turns that outlive their request (T105 decision 4).

A turn runs in a task the app holds, not in the request that started it: a browser that
leaves, or a proxy that cuts the stream, cancels nothing. The reply and the cost row are
stored, and the page reads the chat again. The app keeps a strong reference to every
task (an unreferenced asyncio task can be collected while it runs). At shutdown the
runner waits a short while for turns that are running, then cancels them; a cancelled
turn ends `interrupted` (`turn.finish_turn`).

THE WHOLE STOP FITS IN `scripts/start.sh`'s KILL (review C4). uvicorn waits for open
connections (a browser listening to a stream is one) before it runs the lifespan
shutdown that calls `shutdown` here; `start.sh` gives it
`--timeout-graceful-shutdown 2`, this grace is 5 s, writing the `interrupted` endings
takes a moment, and `start.sh` sends `kill -9` after `STOP_SECONDS=10`. A test pins that
the three add up.
"""

import asyncio
from collections.abc import Coroutine
from typing import Any

SHUTDOWN_GRACE_SECONDS = 5.0


class TurnRunner:
    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()

    def start(self, work: Coroutine[Any, Any, Any]) -> asyncio.Task[Any]:
        task = asyncio.get_running_loop().create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    @property
    def running(self) -> int:
        return len(self._tasks)

    async def shutdown(self, grace_seconds: float | None = None) -> None:
        """Wait up to `grace_seconds` (`SHUTDOWN_GRACE_SECONDS`, read when called) for
        the running turns, then cancel the rest and wait for them to write their
        `interrupted` ending."""
        if not self._tasks:
            return
        grace = SHUTDOWN_GRACE_SECONDS if grace_seconds is None else grace_seconds
        _, pending = await asyncio.wait(set(self._tasks), timeout=grace)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

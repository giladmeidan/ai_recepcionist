"""Turns that outlive their request (T105 decision 4).

A turn runs in a task the app holds, not in the request that started it: a browser that
leaves, or a proxy that cuts the stream, cancels nothing. The reply and the cost row are
stored, and the page reads the chat again. The app keeps a strong reference to every
task (an unreferenced asyncio task can be collected while it runs). At shutdown the
runner waits a short while for turns that are running, then cancels them; a cancelled
turn ends `interrupted` (`turn.finish_turn`).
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

    async def shutdown(self, grace_seconds: float = SHUTDOWN_GRACE_SECONDS) -> None:
        """Wait up to `grace_seconds` for the running turns, then cancel the rest and
        wait for them to write their `interrupted` ending."""
        if not self._tasks:
            return
        _, pending = await asyncio.wait(set(self._tasks), timeout=grace_seconds)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

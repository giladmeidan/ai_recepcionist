"""Turns that outlive their request (T105 decision 4). Moved here from `receptionist`
unchanged by T203 (decision 8): the setup interview's turns run in the same runner, so
one process holds one pool of turns (the per-business and per-process caps count both,
and the 429 keeps its code `receptionist_busy`).

A turn runs in a task the app holds, not in the request that started it: a browser that
leaves, or a proxy that cuts the stream, cancels nothing. The reply and the cost row are
stored, and the page reads the chat again. The app keeps a strong reference to every
task (an unreferenced asyncio task can be collected while it runs). At shutdown the
runner waits a short while for turns that are running, then cancels them; a cancelled
turn ends `interrupted` (`receptionist.turn.finish_turn`, `onboarding.interview`).

THE WHOLE STOP FITS IN `scripts/start.sh`'s KILL (review C4). uvicorn waits for open
connections (a browser listening to a stream is one) before it runs the lifespan
shutdown that calls `shutdown` here; `start.sh` gives it
`--timeout-graceful-shutdown 2`, this grace is 5 s, writing the `interrupted` endings
takes a moment, and `start.sh` sends `kill -9` after `STOP_SECONDS=10`. A test pins that
the three add up.
"""

import asyncio
import uuid
from collections import Counter
from collections.abc import Coroutine
from typing import Any

from aibos_api.core.errors import AppError, ErrorCode

SHUTDOWN_GRACE_SECONDS = 5.0

# How many turns may run at once (review S1). A turn is a model call of up to 90 s, so
# the number of turns in flight bounds the open streams, the tasks and the money that is
# reserved at one time. Per business first, so one salon cannot use up the process.
MAX_RUNNING_TURNS = 20
MAX_RUNNING_PER_BUSINESS = 5
RETRY_AFTER_SECONDS = "5"


class Slot:
    """The right to run one turn, taken before the claim and given back when the turn's
    task ends, or at once when the claim fails. Giving it back twice does nothing."""

    def __init__(self, runner: "TurnRunner", business_id: uuid.UUID) -> None:
        self._runner = runner
        self.business_id = business_id
        self._released = False

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._runner._give_back(self.business_id)


class TurnRunner:
    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()
        self._held: Counter[uuid.UUID] = Counter()

    def reserve(self, business_id: uuid.UUID) -> Slot:
        """A slot for one more turn of `business_id`, or 429 `receptionist_busy`. Call
        it after the caller is known to be a member (so the answer tells a stranger
        nothing) and before anything is stored. Synchronous: no other request can take
        the room between the check and the reservation."""
        if (
            sum(self._held.values()) >= MAX_RUNNING_TURNS
            or self._held[business_id] >= MAX_RUNNING_PER_BUSINESS
        ):
            raise AppError(
                ErrorCode.RECEPTIONIST_BUSY,
                429,
                "The receptionist is busy right now. Try again in a moment.",
                headers={"Retry-After": RETRY_AFTER_SECONDS},
            )
        self._held[business_id] += 1
        return Slot(self, business_id)

    def _give_back(self, business_id: uuid.UUID) -> None:
        self._held[business_id] -= 1
        if self._held[business_id] <= 0:
            del self._held[business_id]

    def start(
        self, work: Coroutine[Any, Any, Any], slot: Slot | None = None
    ) -> asyncio.Task[Any]:
        """Run `work` in a task the app holds. The slot, if given, is given back when
        the task ends, however it ends."""
        task = asyncio.get_running_loop().create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        if slot is not None:
            task.add_done_callback(lambda _done: slot.release())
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

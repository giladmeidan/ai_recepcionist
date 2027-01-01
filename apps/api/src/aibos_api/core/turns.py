"""Turns that outlive their request (T105 decision 4). Moved here from `receptionist`
unchanged by T203 (decision 8): the setup interview's turns run in the same runner, so
one process holds one pool of turns (the per-business and per-process caps count both,
and the 429 keeps its code `receptionist_busy`).

The per-process cap is counted here, for this copy of the API. The per-business cap is a
salon's places in the database (`core.rate_limit`, T383), so every copy shares it: a
turn holds one until its task ends, and a copy that dies frees its own after
`PLACE_LEASE_SECONDS`.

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
takes a moment, each turn then waits `LEAVE_SECONDS` at most for its place to be given
back, and `start.sh` sends `kill -9` after `STOP_SECONDS=10`. A test pins that they add
up.
"""

import asyncio
import uuid
from collections.abc import Coroutine
from typing import Any

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.rate_limit import LimitStore, Place, Scope, hold_place

SHUTDOWN_GRACE_SECONDS = 5.0

# How many turns may run at once (review S1). A turn is a model call of up to 90 s, so
# the number of turns in flight bounds the open streams, the tasks and the money that is
# reserved at one time. Per business first, so one salon cannot use up the process.
MAX_RUNNING_TURNS = 20
MAX_RUNNING_PER_BUSINESS = 5
RETRY_AFTER_SECONDS = "5"


def _dropped(work: Coroutine[Any, Any, Any], slot: "Slot") -> None:
    work.close()  # never started when it was cancelled first; else already closed
    slot.give_back()


async def _holding(work: Coroutine[Any, Any, Any], slot: "Slot") -> Any:
    try:
        return await work
    finally:
        await slot.release()


def _busy() -> AppError:
    return AppError(
        ErrorCode.RECEPTIONIST_BUSY,
        429,
        "The receptionist is busy right now. Try again in a moment.",
        headers={"Retry-After": RETRY_AFTER_SECONDS},
    )


class Slot:
    """The right to run one turn: one of this copy's `MAX_RUNNING_TURNS` and one of the
    salon's places. Taken before the claim and given back when the turn's work ends, or
    at once when the claim fails. Giving it back twice does nothing."""

    def __init__(self, runner: "TurnRunner", place: Place) -> None:
        self._runner = runner
        self._place = place
        self._freed = False

    def give_back(self) -> None:
        """Both, without waiting for the salon's."""
        if not self._freed:
            self._freed = True
            self._runner._held -= 1
        self._place.give_back()

    async def release(self) -> None:
        """Both, waiting a moment for the salon's (`Place.release`)."""
        self.give_back()
        await self._place.release()


class TurnRunner:
    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()
        self._held = 0

    async def reserve(
        self, store: LimitStore, scope: Scope, business_id: uuid.UUID
    ) -> Slot:
        """A slot for one more turn of `business_id`, or 429 `receptionist_busy`. Call
        it after the caller is known to be a member (so the answer tells a stranger
        nothing) and before anything is stored, with no transaction open. The copy's
        own place is taken first and with no await, so no other request can take the
        room between the check and the count; it is given back when the salon's is
        refused (429) or cannot be read (503)."""
        if self._held >= MAX_RUNNING_TURNS:
            raise _busy()
        self._held += 1
        try:
            place = await hold_place(
                store, scope, "turn", business_id, limit=MAX_RUNNING_PER_BUSINESS
            )
            if place is None:
                raise _busy()
        except BaseException:
            self._held -= 1
            raise
        return Slot(self, place)

    def start(
        self, work: Coroutine[Any, Any, Any], slot: Slot | None = None
    ) -> asyncio.Task[Any]:
        """Run `work` in a task the app holds. The slot, if given, is given back when
        the work ends, however it ends, and before `running` goes down."""
        task = asyncio.get_running_loop().create_task(
            work if slot is None else _holding(work, slot)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        if slot is not None:
            # A task cancelled before its first step ran none of `_holding`.
            task.add_done_callback(lambda _done: _dropped(work, slot))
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

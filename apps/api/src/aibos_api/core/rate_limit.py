"""The limits that protect one user's or one salon's allowance (T051, T383).

A sliding window per key: at most `limit` hits in the last `window_seconds`. The key is
the VERIFIED USER ID (never a business, never anything the caller sends), so a stranger
cannot use up an owner's quota by naming the owner's business. A hit that is refused is
not counted, so a caller who keeps knocking is let in as soon as their oldest hit leaves
the window. A salon's places are a few things that may run at the same time, each held
for a lease and given back when the work ends.

The count is kept in the database (`DatabaseLimits`, ADR-050), so every copy of the API
shares it and a restart forgets none, and time is the database's. `LimitStore` is the
port; `rate_limit_fake.MemoryLimits` is its fake, and `SlidingWindow` is what the fake
counts with. The real app never falls back to the fake.

A PLACE IS NEVER LEFT BEHIND BY A CALLER WHO IS CANCELLED: the take and the give-back
run in tasks of their own (`hold_place`, `Place`), which the caller only waits for, and
a stop of the app waits a moment for them (`settle`). The lease frees what even that
cannot, as a copy that died.

IT FAILS CLOSED. A count that cannot be read is a 503 `database_unavailable`: the change
is refused, never let through.
"""

import asyncio
import contextlib
import logging
import math
import uuid
import weakref
from collections import deque
from collections.abc import Callable, Coroutine
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import TextClause, text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.db import UnsafeDatabaseRole
from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.settings import Settings

_log = logging.getLogger("aibos_api.rate_limit")

# How long a place lasts when nobody gives it back. A model may work 90 s (60 s for the
# preferences), with short reads and writes around it; after as long as this both chats
# call an answer dead (`STALE_TURN_SECONDS`). Never renewed.
PLACE_LEASE_SECONDS = 120.0
# How long a holder waits for its place to be given back. The work goes on by itself
# after that. Part of the stop that must fit in `scripts/start.sh`'s kill.
LEAVE_SECONDS = 1.0

# The takes and give-backs under way (an unreferenced task can be collected mid-way) and
# the places not yet given back, each with its store: what a stop waits for.
_under_way: dict[asyncio.Task[Any], "LimitStore"] = {}
_held: "weakref.WeakSet[Place]" = weakref.WeakSet()

# Opens one short transaction as the signed-in user (`identity.UserScope`): each count
# is a transaction of its own, over before the request's session opens.
Scope = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class SlidingWindow:
    def __init__(
        self, *, limit: int, window_seconds: float, clock: Callable[[], float]
    ) -> None:
        self.limit = limit
        self.window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._swept_at = clock()

    def take(self, key: str) -> int | None:
        """Count one hit for `key`. None: it is allowed (and counted). A number: it is
        refused, and that many whole seconds (at least 1) until a slot frees."""
        now = self._clock()
        self._sweep(now)
        hits = self._hits.get(key)
        if hits is not None:
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if not hits:
                del self._hits[key]
                hits = None
        if hits is not None and len(hits) >= self.limit:
            return max(1, math.ceil(hits[0] + self.window - now))
        self._hits.setdefault(key, deque()).append(now)
        return None

    def _sweep(self, now: float) -> None:
        """Drop the keys whose newest hit left the window (once per window)."""
        if now - self._swept_at < self.window:
            return
        self._swept_at = now
        for key in [k for k, h in self._hits.items() if h[-1] <= now - self.window]:
            del self._hits[key]

    def keys(self) -> int:
        """How many keys are held (a test of the memory the map takes)."""
        return len(self._hits)


class LimitStore(Protocol):
    async def take(
        self,
        scope: Scope,
        user_id: uuid.UUID,
        kind: str,
        *,
        limit: int,
        window_seconds: float,
    ) -> int:
        """Count one hit of the user. 0: allowed and counted. Above 0: refused,
        nothing counted, and that many whole seconds until a hit is free."""
        ...

    async def take_place(
        self,
        scope: Scope,
        kind: str,
        business_id: uuid.UUID,
        *,
        limit: int,
        lease_seconds: float,
    ) -> uuid.UUID | None:
        """One of the business's places, held until it is left or the lease ends; None
        when all are taken."""
        ...

    async def leave_place(self, scope: Scope, place: uuid.UUID) -> None:
        """Give a place back. Never raises: the lease frees it anyway."""
        ...


_TAKE = text("select private.take_allowance(:kind, :limit, :window)")
_TAKE_PLACE = text("select private.take_place(:kind, :business, :limit, :lease)")
_LEAVE_PLACE = text("select private.leave_place(:place)")


def _not_counted(error: str, *, unsafe_login: bool = False) -> AppError:
    # The class name only: the driver's text names the host and the user.
    if unsafe_login:
        # Invariant 3, as in `get_user_session`: the same 503, but not an outage.
        _log.error(
            "database login can bypass RLS; connection refused",
            extra={"fields": {"error": error}},
        )
    else:
        _log.warning("limit not counted", extra={"fields": {"error": error}})
    return AppError(ErrorCode.DATABASE_UNAVAILABLE, 503, "The database is unavailable.")


class DatabaseLimits:
    """`LimitStore` on the functions of `private` (T383). The user of an allowance is
    the one the scope runs as: the function reads it from the claims, so `user_id` is
    not sent."""

    async def take(
        self,
        scope: Scope,
        user_id: uuid.UUID,
        kind: str,
        *,
        limit: int,
        window_seconds: float,
    ) -> int:
        answer = await self._ask(
            scope, _TAKE, {"kind": kind, "limit": limit, "window": window_seconds}
        )
        # Only a number of 0 or more: anything else must not read as a yes.
        if type(answer) is not int or answer < 0:
            raise _not_counted("BadAnswer")
        return answer

    async def take_place(
        self,
        scope: Scope,
        kind: str,
        business_id: uuid.UUID,
        *,
        limit: int,
        lease_seconds: float,
    ) -> uuid.UUID | None:
        values = {
            "kind": kind,
            "business": business_id,
            "limit": limit,
            "lease": lease_seconds,
        }
        answer = await self._ask(scope, _TAKE_PLACE, values)
        if answer is not None and not isinstance(answer, uuid.UUID):
            raise _not_counted("BadAnswer")
        return answer

    async def leave_place(self, scope: Scope, place: uuid.UUID) -> None:
        try:
            async with scope() as session:
                await session.execute(_LEAVE_PLACE, {"place": place})
        except Exception as error:  # noqa: BLE001 - the lease frees it
            _log.warning(
                "place not given back",
                extra={"fields": {"error": type(error).__name__}},
            )

    async def _ask(
        self, scope: Scope, statement: TextClause, values: dict[str, Any]
    ) -> object:
        """The one value `statement` answers, committed; 503 for any failure."""
        try:
            async with scope() as session:
                answer = (await session.execute(statement, values)).scalar_one()
        except Exception as error:  # noqa: BLE001 - fails closed, whatever it is
            raise _not_counted(
                type(error).__name__,
                unsafe_login=isinstance(error, UnsafeDatabaseRole),
            ) from None
        return answer


@dataclass(frozen=True)
class Allowance:
    """One counter of each user: at most `limit` hits in `window_seconds`."""

    kind: str
    limit: int
    window_seconds: float


@dataclass(frozen=True)
class RequestLimits:
    """The per-user counters, with the settings' numbers, and where they are counted:
    Brain writes, diary writes (T347: the same numbers, counted apart), publish with
    rollback, and starts of a chat on the draft (T368)."""

    store: LimitStore
    brain_writes: Allowance
    diary_writes: Allowance
    publishes: Allowance
    draft_starts: Allowance

    async def take(self, scope: Scope, user_id: uuid.UUID, allowance: Allowance) -> int:
        """`LimitStore.take` for one of these counters."""
        return await self.store.take(
            scope,
            user_id,
            allowance.kind,
            limit=allowance.limit,
            window_seconds=allowance.window_seconds,
        )

    @classmethod
    def from_settings(cls, settings: Settings, store: LimitStore) -> "RequestLimits":
        return cls(
            store=store,
            brain_writes=Allowance(
                "brain_write",
                settings.brain_write_rate_limit,
                settings.brain_write_rate_window_seconds,
            ),
            diary_writes=Allowance(
                "diary_write",
                settings.brain_write_rate_limit,
                settings.brain_write_rate_window_seconds,
            ),
            publishes=Allowance(
                "publish",
                settings.publish_rate_limit,
                settings.publish_rate_window_seconds,
            ),
            draft_starts=Allowance(
                "draft_start",
                settings.draft_start_rate_limit,
                settings.draft_start_rate_window_seconds,
            ),
        )


def _by_itself[T](store: LimitStore, work: Coroutine[Any, Any, T]) -> asyncio.Task[T]:
    """`work` in a task of its own: a cancelled caller does not cancel it."""
    task = asyncio.get_running_loop().create_task(work)
    _under_way[task] = store
    task.add_done_callback(_under_way.pop)
    return task


class Place:
    """One of a salon's places, held until it is given back or its lease ends."""

    def __init__(self, store: LimitStore, scope: Scope, place: uuid.UUID) -> None:
        self.store, self._scope, self._place = store, scope, place
        self._leaving: asyncio.Task[None] | None = None
        _held.add(self)

    def give_back(self) -> "asyncio.Task[None]":
        """Start giving it back, without waiting. Twice is once."""
        if self._leaving is None:
            self._leaving = _by_itself(
                self.store, self.store.leave_place(self._scope, self._place)
            )
            _held.discard(self)
        return self._leaving

    async def release(self) -> None:
        """Give it back, waiting `LEAVE_SECONDS` at most."""
        await asyncio.wait({self.give_back()}, timeout=LEAVE_SECONDS)


async def hold_place(
    store: LimitStore, scope: Scope, kind: str, business_id: uuid.UUID, *, limit: int
) -> Place | None:
    """`LimitStore.take_place` for `PLACE_LEASE_SECONDS`; None when all are taken. A
    caller cancelled while the take is on its way leaks nothing: the place is given
    back when the take ends."""
    taking = _by_itself(
        store,
        store.take_place(
            scope, kind, business_id, limit=limit, lease_seconds=PLACE_LEASE_SECONDS
        ),
    )
    try:
        found = await asyncio.shield(taking)
    except asyncio.CancelledError:
        taking.add_done_callback(lambda done: _nobody_wants(store, scope, done))
        raise
    return None if found is None else Place(store, scope, found)


async def settle(store: LimitStore) -> None:
    """For a stop, before the engine goes: wait until every place of `store` is given
    back, `LEAVE_SECONDS` at most. A place still held is waited for too, because a
    request the server has just cancelled gives its own back a few steps later."""
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(LEAVE_SECONDS):
            while store in _under_way.values() or any(p.store is store for p in _held):
                await asyncio.sleep(0.01)


def _nobody_wants(
    store: LimitStore, scope: Scope, taken: "asyncio.Task[uuid.UUID | None]"
) -> None:
    # A take that failed took nothing (and `exception` marks it as seen).
    failed = taken.cancelled() or taken.exception() is not None
    if not failed and (place := taken.result()) is not None:
        Place(store, scope, place).give_back()

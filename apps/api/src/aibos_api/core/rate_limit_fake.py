"""`MemoryLimits`: the fake `LimitStore` (T383), for tests. The counts live in this
object and time is the clock it is given. It opens no session. The real app never uses
it (`create_app` with no `limits` counts in the database)."""

import uuid
from collections.abc import Callable

from aibos_api.core.rate_limit import Scope, SlidingWindow


class MemoryLimits:
    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._windows: dict[str, SlidingWindow] = {}
        # place -> (kind, business, when its lease ends)
        self._places: dict[uuid.UUID, tuple[str, uuid.UUID, float]] = {}

    async def take(
        self,
        scope: Scope,
        user_id: uuid.UUID,
        kind: str,
        *,
        limit: int,
        window_seconds: float,
    ) -> int:
        window = self._windows.setdefault(
            kind,
            SlidingWindow(
                limit=limit, window_seconds=window_seconds, clock=self._clock
            ),
        )
        window.limit, window.window = limit, window_seconds
        return window.take(str(user_id)) or 0

    async def take_place(
        self,
        scope: Scope,
        kind: str,
        business_id: uuid.UUID,
        *,
        limit: int,
        lease_seconds: float,
    ) -> uuid.UUID | None:
        now = self._clock()
        self._places = {p: h for p, h in self._places.items() if h[2] > now}
        held = [h for h in self._places.values() if h[:2] == (kind, business_id)]
        if len(held) >= limit:
            return None
        place = uuid.uuid4()
        self._places[place] = (kind, business_id, now + lease_seconds)
        return place

    async def leave_place(self, scope: Scope, place: uuid.UUID) -> None:
        self._places.pop(place, None)

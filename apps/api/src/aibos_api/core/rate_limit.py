"""Per-account rate limits, in this process (T051).

A sliding window per key: at most `limit` hits in the last `window_seconds`. The key is
the VERIFIED USER ID (never a business, never anything the caller sends), so a stranger
cannot use up an owner's quota by naming the owner's business. A hit that is refused is
not counted, so a caller who keeps knocking is let in as soon as their oldest hit leaves
the window. The clock is injected (`create_app(clock=...)`), so a test moves time.

RESIDUAL (owner, T051 Q2): the counters live in memory. Each API process counts alone (N
processes allow N times the limit) and a restart forgets. Phase 3 runs one process;
moving them to Postgres or the edge is a BEFORE_PILOT entry that must be done before a
second one. A window with no hit left is dropped from memory, so the map holds only the
accounts that were active in the last window.
"""

import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from aibos_api.core.settings import Settings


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


# T368: a draft chat's start keeps a snapshot row for good and calls no model, so no
# spending cap counts it. Room for a person trying changes; a script is stopped.
DRAFT_START_LIMIT = 30
DRAFT_START_WINDOW_SECONDS = 600.0


@dataclass(frozen=True)
class RequestLimits:
    """The counters of the process: Brain writes, diary writes (T347: the same numbers,
    counted apart), publish with rollback, and starts of a chat on the draft (T368)."""

    brain_writes: SlidingWindow
    diary_writes: SlidingWindow
    publishes: SlidingWindow
    draft_starts: SlidingWindow

    @classmethod
    def from_settings(
        cls, settings: Settings, clock: Callable[[], float]
    ) -> "RequestLimits":
        return cls(
            brain_writes=SlidingWindow(
                limit=settings.brain_write_rate_limit,
                window_seconds=settings.brain_write_rate_window_seconds,
                clock=clock,
            ),
            diary_writes=SlidingWindow(
                limit=settings.brain_write_rate_limit,
                window_seconds=settings.brain_write_rate_window_seconds,
                clock=clock,
            ),
            publishes=SlidingWindow(
                limit=settings.publish_rate_limit,
                window_seconds=settings.publish_rate_window_seconds,
                clock=clock,
            ),
            draft_starts=SlidingWindow(
                limit=DRAFT_START_LIMIT,
                window_seconds=DRAFT_START_WINDOW_SECONDS,
                clock=clock,
            ),
        )

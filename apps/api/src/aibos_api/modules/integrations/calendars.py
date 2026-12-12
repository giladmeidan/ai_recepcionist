"""Which calendar is behind which business (T301 review S1).

One calendar for the whole process let one business's bookings be busy time for another
and one business block another's. A business has its own: `calendar_for(business_id)`
answers the calendar of THAT business, or none. The demo calendar keeps separate events
for each business (it is in memory); a test, or the real adapter of T303 (one per
business, from its stored connection), hands over its own lookup.

The demo calendar's events are in memory and the `bookings` rows are not, so the first
time a business's calendar is used after a start it is SEEDED from that business's own
rows (`prepare`, under the caller's own scope: a member reads only their business):
without it the same time could be booked twice after a restart (review R3).
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime

from aibos_api.core.settings import Settings
from aibos_api.modules.integrations.calendar_port import (
    BusyInterval,
    CalendarCapabilities,
    CalendarCode,
    CalendarError,
    CalendarEvent,
    CalendarPort,
)
from aibos_api.modules.integrations.demo_calendar import (
    DemoCalendar,
    build_demo_calendar,
)

__all__ = [
    "CalendarDirectory",
    "FollowingCalendar",
    "Loader",
    "Maker",
    "demo_directory",
    "same_calendar_for_all",
]

type Maker = Callable[[uuid.UUID], CalendarPort | None]
# The events a business's booking rows say exist (the caller reads them in its scope).
type Loader = Callable[[], Awaitable[Iterable[CalendarEvent]]]


class FollowingCalendar:
    """A demo calendar that takes in its business's `bookings` rows before EVERY read
    and create (T315): the demo's events live in one process's memory, and a booking
    made by the other process (the API's playground, the worker's WhatsApp turn) is only
    in the rows. Without this, the same slot could be booked once in each. `load` is the
    caller's own, in its own scope, so nothing of a request outlives it.

    A read that cannot load the rows is `UNAVAILABLE`: a time that may already be taken
    is never offered or booked. Residual (demo only): two processes that create at the
    same instant, before either wrote its row, can both succeed; the real calendar
    (T303) refuses an overlap itself."""

    def __init__(self, calendar: DemoCalendar, load: Loader) -> None:
        self._calendar = calendar
        self._load = load

    @property
    def demo(self) -> DemoCalendar:
        """The demo calendar behind it (its events, for a test)."""
        return self._calendar

    @property
    def capabilities(self) -> CalendarCapabilities:
        return self._calendar.capabilities

    async def _take_in(self) -> None:
        try:
            self._calendar.seed(await self._load())
        except Exception:  # noqa: BLE001 - only the code is told
            raise CalendarError(CalendarCode.UNAVAILABLE) from None

    async def free_busy(self, start: datetime, end: datetime) -> list[BusyInterval]:
        await self._take_in()
        return await self._calendar.free_busy(start, end)

    async def create_event(
        self, *, event_id: str, start: datetime, end: datetime, summary: str
    ) -> CalendarEvent:
        await self._take_in()
        return await self._calendar.create_event(
            event_id=event_id, start=start, end=end, summary=summary
        )

    async def get_event(self, event_id: str) -> CalendarEvent | None:
        await self._take_in()
        return await self._calendar.get_event(event_id)


class CalendarDirectory:
    """`make(business_id)` builds a business's calendar the first time it is asked for;
    the directory keeps it, so a business gets the same calendar every time."""

    def __init__(self, make: Maker) -> None:
        self._make = make
        self._calendars: dict[uuid.UUID, CalendarPort | None] = {}
        self._locks: dict[uuid.UUID, asyncio.Lock] = {}

    def calendar_for(self, business_id: uuid.UUID) -> CalendarPort | None:
        if business_id not in self._calendars:
            self._calendars[business_id] = self._make(business_id)
        return self._calendars[business_id]

    async def prepare(
        self, business_id: uuid.UUID, load: Loader
    ) -> CalendarPort | None:
        """The business's calendar, seeded from its booking rows if it keeps its events
        in memory and has not been seeded yet since the start."""
        calendar = self.calendar_for(business_id)
        if isinstance(calendar, DemoCalendar):
            async with self._locks.setdefault(business_id, asyncio.Lock()):
                if not calendar.seeded:
                    calendar.seed(await load())
            # Other processes book in the same demo calendar: look at the rows again on
            # every read, not only once since the start.
            return FollowingCalendar(calendar, load)
        return calendar


def same_calendar_for_all(calendar: CalendarPort | None) -> CalendarDirectory:
    """A directory that gives every business the one calendar it was handed (a test)."""
    return CalendarDirectory(lambda _business: calendar)


def demo_directory(
    settings: Settings, clock: Callable[[], datetime]
) -> CalendarDirectory:
    """Each business gets a demo calendar of its own when `settings` turned the demo on
    (`build_demo_calendar` answers none otherwise)."""
    return CalendarDirectory(lambda _business: build_demo_calendar(settings, clock))

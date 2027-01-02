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

T303: A REAL CALENDAR, ASKED PER TURN. With `google` (the process's `GoogleCalendars`),
`prepare` first reads the business's Google connection under the caller's own scope (the
user's session or the job's side transaction), every turn, so a disconnect or a
`needs_reconnect` made by the other process is seen at its next turn (ADR-034 decision
11): a `connected` connection wins; a connection that needs reconnecting, or that this
machine cannot use (no key, no client), is NO calendar, never the demo one (she takes a
message: criterion 9); a caller who may not write to it (`writer=False`: an operator or
a viewer in the playground, ADR-030 S3) gets no calendar either. Only a business with no
connection falls back to the demo calendar (when `CALENDAR_DEMO` is on) or none.

T352: OUR OWN DIARY IS ASKED FIRST. With `diaries` (`Diaries`, handed in by the app and
the worker: this module may not import `diary`), `prepare` reads the business's mode
every turn. A business whose mode is `own` gets its diary, or, for a caller who may not
write to it, no calendar: never Google and never the demo one. A mode that cannot be
read raises, and the turn goes on with no calendar. Any other business is as above, and
the calendar it gets can be asked, at the moment it books, whether the business has
moved to our diary since (`calendar_choice.py`, T354). While a diary is copied back to
Google it takes no change, so a turn gets no calendar and she takes a message.
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Iterable
from datetime import datetime
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.settings import Settings
from aibos_api.modules.integrations.calendar_choice import (
    Choice,
    DiaryRecord,
    diary_beside,
)
from aibos_api.modules.integrations.calendar_port import (
    BusyInterval,
    CalendarCapabilities,
    CalendarCode,
    CalendarError,
    CalendarEvent,
    CalendarPort,
    EventState,
)
from aibos_api.modules.integrations.connections import GoogleCalendars, Scope
from aibos_api.modules.integrations.demo_calendar import (
    DemoCalendar,
    build_demo_calendar,
)

__all__ = [
    "CalendarDirectory",
    "Diaries",
    "FollowingCalendar",
    "Loader",
    "Maker",
    "demo_directory",
    "same_calendar_for_all",
]

type Maker = Callable[[uuid.UUID], CalendarPort | None]
# The events a business's booking rows say exist (the caller reads them in its scope).
type Loader = Callable[[], Awaitable[Iterable[CalendarEvent]]]


class Diaries(Protocol):
    """Our own diary, as the directory asks it (`diary.calendar_adapter.OwnDiaries`).
    Every call stays inside the caller's Row-Level Security."""

    async def in_use(self, session: AsyncSession, business_id: uuid.UUID) -> bool:
        """Is this business's mode `own`?"""
        ...

    async def paused(self, session: AsyncSession, business_id: uuid.UUID) -> bool:
        """Do its appointments stand still, while they are copied back to Google?"""
        ...

    def calendar(self, scope: Scope, business_id: uuid.UUID) -> CalendarPort:
        """Its diary, which opens a short transaction of `scope` for each call."""
        ...


class FollowingCalendar:
    """A demo calendar that takes in its business's `bookings` rows before EVERY read,
    create and delete (T315, T331): the demo's events live in one process's memory, and
    a booking made by the other process (the API's playground, the worker's WhatsApp
    turn) is only in the rows. Without this, the same slot could be booked once in
    each. `load` is the caller's own, in its own scope, so nothing of a request
    outlives it.

    A read that cannot load the rows is `UNAVAILABLE`: a time that may already be taken
    is never offered or booked. Residual (demo only): two processes that create at the
    same instant, before either wrote its row, can both succeed; the real calendar
    (T303) refuses an overlap itself."""

    def __init__(
        self,
        calendar: DemoCalendar,
        load: Loader,
        *,
        choice: Choice | None = None,
    ) -> None:
        self._calendar = calendar
        self._load = load
        self._choice = choice

    @property
    def choice(self) -> Choice | None:
        """Why the business books here (`calendar_choice.py`, T354)."""
        return self._choice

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
        self,
        *,
        event_id: str,
        start: datetime,
        end: datetime,
        summary: str,
        description: str | None = None,
    ) -> CalendarEvent:
        await self._take_in()
        return await self._calendar.create_event(
            event_id=event_id,
            start=start,
            end=end,
            summary=summary,
            description=description,
        )

    async def get_event(self, event_id: str) -> CalendarEvent | None:
        await self._take_in()
        return await self._calendar.get_event(event_id)

    async def read_event_state(self, event_id: str) -> EventState | None:
        await self._take_in()
        return await self._calendar.read_event_state(event_id)

    async def delete_event(self, event_id: str, *, version: str) -> bool:
        await self._take_in()
        return await self._calendar.delete_event(event_id, version=version)


class CalendarDirectory:
    """`make(business_id)` builds a business's calendar without a connection (the demo
    one, or a test's) the first time it is asked for; the directory keeps it, so a
    business gets the same one every time. `google`, when given, is asked first, per
    turn (see the module docstring)."""

    def __init__(
        self,
        make: Maker,
        *,
        google: GoogleCalendars | None = None,
        diaries: Diaries | None = None,
    ) -> None:
        self._make = make
        self._google = google
        self._diaries = diaries
        self._calendars: dict[uuid.UUID, CalendarPort | None] = {}
        self._locks: dict[uuid.UUID, asyncio.Lock] = {}

    @property
    def google(self) -> GoogleCalendars | None:
        return self._google

    def calendar_for(self, business_id: uuid.UUID) -> CalendarPort | None:
        """The calendar of a business with no connection: the demo one, a test's, or
        none."""
        if business_id not in self._calendars:
            self._calendars[business_id] = self._make(business_id)
        return self._calendars[business_id]

    async def prepare(
        self,
        business_id: uuid.UUID,
        load: Loader,
        *,
        scope: Scope | None = None,
        writer: bool = True,
        diary_writer: bool | None = None,
    ) -> CalendarPort | None:
        """The business's calendar for one turn. With a `scope`, our own diary is asked
        first (mode `own`: the diary, or none for a caller who may not write to it,
        `diary_writer`, by default `writer`), then, with `google`, its Google
        connection; else the calendar without a connection, seeded from its booking
        rows if it keeps its events in memory."""
        diaries = self._diaries
        choice: Choice | None = None
        if diaries is not None and scope is not None:
            async with scope() as session:
                own = await diaries.in_use(session, business_id)
                paused = own and await diaries.paused(session, business_id)
            if paused:
                return None
            if own:
                may = writer if diary_writer is None else diary_writer
                return diaries.calendar(scope, business_id) if may else None

            async def not_moved(session: AsyncSession) -> bool:
                return not await diaries.in_use(session, business_id)

            choice = Choice(not_moved, diaries.calendar(scope, business_id))

        if self._google is not None and scope is not None:
            found = await self._google.lookup(
                scope, business_id, writer=writer, choice=choice
            )
            if found.kind == "connected":
                return found.calendar  # None for a caller who may not write to it
            if found.kind != "none":
                return None  # needs reconnect, or not usable here: no booking
        calendar = self.calendar_for(business_id)
        if isinstance(calendar, DemoCalendar):
            async with self._locks.setdefault(business_id, asyncio.Lock()):
                if not calendar.seeded:
                    calendar.seed(await load())
            # Other processes book in the same demo calendar: look at the rows again on
            # every read, not only once since the start.
            return FollowingCalendar(calendar, load, choice=choice)
        return calendar

    def diary_record(self, scope: Scope, business_id: uuid.UUID) -> DiaryRecord | None:
        """Our diary of the business, only to read what it has: for a turn that gets no
        calendar too (T354)."""
        if self._diaries is None:
            return None
        return diary_beside(self._diaries.calendar(scope, business_id))

    async def provider_of(self, session: AsyncSession, business_id: uuid.UUID) -> str:
        """What the settings line shows (`GET /brain`'s `calendar`), read in the
        caller's session: `diary` for a business whose mode is `own`; `google` or
        `needs_reconnect` for a Google connection, else the provider of the calendar
        without one (`demo`), else `none`. A connected business on a machine that cannot
        use Google (no key or no client) is `none`: its turns get no calendar there,
        never the demo one (review R5)."""
        diaries = self._diaries
        if diaries is not None and await diaries.in_use(session, business_id):
            return "diary"
        if self._google is not None:
            status = await self._google.status(session, business_id)
            if status == "needs_reconnect":
                return "needs_reconnect"
            if status is not None:
                return "google" if self._google.configured else "none"
        calendar = self.calendar_for(business_id)
        return "none" if calendar is None else calendar.capabilities.provider


def same_calendar_for_all(calendar: CalendarPort | None) -> CalendarDirectory:
    """A directory that gives every business the one calendar it was handed (a test)."""
    return CalendarDirectory(lambda _business: calendar)


def demo_directory(
    settings: Settings,
    clock: Callable[[], datetime],
    *,
    google: GoogleCalendars | None = None,
    diaries: Diaries | None = None,
) -> CalendarDirectory:
    """Each business gets a demo calendar of its own when `settings` turned the demo on
    (`build_demo_calendar` answers none otherwise); with `google`, a business's Google
    connection comes first, and with `diaries` our own diary before both."""
    return CalendarDirectory(
        lambda _business: build_demo_calendar(settings, clock),
        google=google,
        diaries=diaries,
    )

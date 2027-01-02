"""Is the calendar a turn holds still the one its business books in? (T354.)

A turn picks its calendar before it books (`CalendarDirectory.prepare`), and the
business may move to our own diary in between. So a calendar that was picked because the
business does NOT book in our diary carries the question with it:
`still_chosen(session)` reads the business's choice again, in the caller's transaction.
`tools.booking` asks it under the lock the switch holds too
(`tools.booking.lock_claims`), before it takes a claim and again before it writes a
booking's row.

Here, beside the calendars, because `tools` may not import `diary`, which knows the
choice: the directory is handed the diary's answer (`calendars.Diaries`) and passes it
on. Our own diary carries no question: it reads its mode under its own lock at every
write. A calendar nobody chose between (a test's, a simulation's) always stands.

WHAT OUR DIARY HAS OF AN APPOINTMENT (`diary_beside`) comes with such a calendar too:
after a switch back to Google an event that is not there under a booking's own id may
have been cancelled while the business booked with us, or copied under another id, and
only our diary's record tells the two apart (`tools.contact_bookings`). A turn with no
calendar at all (a pause, an expired connection) is handed the record by itself
(`CalendarDirectory.diary_record`)."""

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.integrations.calendar_port import (
    CalendarPort,
    PersonBooking,
)

__all__ = [
    "Choice",
    "ChosenCalendar",
    "DiaryHas",
    "DiaryRecord",
    "diary_beside",
    "still_chosen",
]


@dataclass(frozen=True)
class DiaryHas:
    """What our diary has: whether the business books in it, a copy back to Google
    included, and its appointments of the events asked about, by event id, whatever
    their status. Nothing, for a business that never had a diary of ours."""

    in_use: bool = False
    bookings: Mapping[str, PersonBooking] = field(default_factory=dict)


@runtime_checkable
class DiaryRecord(Protocol):
    """Our diary of one business, to read what it has, whatever calendar is in use."""

    async def has(self, event_ids: Sequence[str]) -> DiaryHas:
        """In one short transaction. Raises `CalendarError`."""
        ...


@dataclass(frozen=True)
class Choice:
    """`still`: does the business still not book in our diary? `diary`: our diary of the
    business, to read what it has; it refuses every write now."""

    still: Callable[[AsyncSession], Awaitable[bool]]
    diary: CalendarPort


@runtime_checkable
class ChosenCalendar(Protocol):
    @property
    def choice(self) -> Choice | None: ...


async def still_chosen(calendar: CalendarPort, session: AsyncSession) -> bool:
    """Ask in `session`. What it answers holds until that transaction ends only if the
    caller holds the lock a switch takes."""
    if isinstance(calendar, ChosenCalendar) and calendar.choice is not None:
        return await calendar.choice.still(session)
    return True


def diary_beside(calendar: CalendarPort | None) -> DiaryRecord | None:
    """Our diary of this calendar's business: the calendar itself, or the one that came
    with the choice."""
    if isinstance(calendar, ChosenCalendar) and calendar.choice is not None:
        calendar = calendar.choice.diary
    return calendar if isinstance(calendar, DiaryRecord) else None

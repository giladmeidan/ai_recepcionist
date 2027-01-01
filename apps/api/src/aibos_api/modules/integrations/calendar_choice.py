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
write. A calendar nobody chose between (a test's, a simulation's) always stands."""

from collections.abc import Awaitable, Callable
from typing import Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.integrations.calendar_port import CalendarPort

__all__ = ["ChosenCalendar", "StillChosen", "still_chosen"]

type StillChosen = Callable[[AsyncSession], Awaitable[bool]]


@runtime_checkable
class ChosenCalendar(Protocol):
    async def still_chosen(self, session: AsyncSession) -> bool: ...


async def still_chosen(calendar: CalendarPort, session: AsyncSession) -> bool:
    """Ask in `session`. What it answers holds until that transaction ends only if the
    caller holds the lock a switch takes."""
    if isinstance(calendar, ChosenCalendar):
        return await calendar.still_chosen(session)
    return True

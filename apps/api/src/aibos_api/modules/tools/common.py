"""What both kinds of calendar share in the booking tools (T352 moved it here from
`booking.py`, unchanged, so that `diary_booking.py` imports it without a cycle)."""

import asyncio
import datetime
from collections.abc import Awaitable
from zoneinfo import ZoneInfo

from aibos_api.modules.integrations.calendar_port import CalendarCode, CalendarError

__all__ = [
    "MAX_ALTERNATIVES",
    "MAX_SLOTS",
    "as_data",
    "bounded",
    "local_iso",
    "weekdays_of",
    "whole_days",
]

# Starts a reply to `check_availability` holds before it stops at the end of a day,
# earliest first: a day is never cut inside, so a customer's named time on a day that
# was looked at is always in the reply (one open day is at most about 22 starts).
MAX_SLOTS = 12
# Other times a `slot_taken` refusal offers.
MAX_ALTERNATIVES = 4


async def bounded[T](awaited: Awaitable[T], seconds: float) -> T:
    """One calendar call, bounded: a call that does not answer in time is a timeout,
    whose result is unknown (`CalendarError`)."""
    try:
        async with asyncio.timeout(seconds):
            return await awaited
    except TimeoutError:
        raise CalendarError(CalendarCode.TIMEOUT) from None


def local_iso(moment: datetime.datetime, zone: ZoneInfo) -> str:
    return moment.astimezone(zone).isoformat()


def weekdays_of(slots: list[str]) -> dict[str, str]:
    """The English weekday of each date among ISO starts (given in the salon's own
    zone, so the date is the salon's): the model reads it and never counts days."""
    out: dict[str, str] = {}
    for iso in slots:
        day = datetime.datetime.fromisoformat(iso).date()
        out[day.isoformat()] = day.strftime("%A")
    return out


def as_data(value: str) -> str:
    """The owner's text on one line, escaped as the snapshot's data part is (the
    receptionist's `_flat`, which `tools` may not import; a test holds them equal)."""
    return " ".join(value.split()).replace("&", "&amp;").replace("<", "&lt;")


def whole_days(
    found: list[datetime.datetime], zone: ZoneInfo
) -> list[datetime.datetime]:
    """The earliest starts, `MAX_SLOTS` of them, and the rest of the day the last one is
    on: the first real run on receptionist-v6 showed that a cut inside a day (12 starts
    reach 14:30) makes a customer who asks for 16:00 hear that it is not free."""
    if len(found) <= MAX_SLOTS:
        return found
    last_day = found[MAX_SLOTS - 1].astimezone(zone).date()
    return [s for s in found if s.astimezone(zone).date() <= last_day]

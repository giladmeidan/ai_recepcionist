"""A returning customer's bookings (T324, ADR-037 decisions 2, 3 and 5).

THE READ (decision 2). `upcoming_bookings` reads, in the caller's session (the turn's
own scope), the bookings of the chat's contact that start after the turn's clock, were
made in OTHER chats of that contact (this chat's own are in its history), are not
simulated, nearest first, at most `MAX_LISTED`. It is named by the CONVERSATION and its
contact, and the statement holds the contact equal to the conversation row's own, so a
contact of another business, another contact of this one or another business's chat
finds nothing. No phone, no text and nothing the model wrote reaches it, and no tool
calls it: the receptionist's core calls it at the start of a turn.

THE READ-BACK (decision 3). `read_back` asks the calendar for each listed booking's
event, all at once, with no transaction open, the whole of it bounded by
`READ_BACK_SECONDS`. An event that is there is `held`, at the calendar's own times (an
event the owner moved is stated where it is now); one the calendar does not have
(deleted, Google `cancelled`, 404, 410) or that was moved to a start that is not after
the turn's clock is `gone` and is never stated; an error, a call still running at the
bound, no calendar, a calendar that cannot read events back or one of another provider
than the booking's leaves it `unconfirmed`: stated from the salon's records, "may have
changed". It never raises.

"YOU ALREADY HAVE ONE" (decision 5). `unnamed` is the listed bookings none of her
replies in this chat named, by T301's time test (`confirmation.times_named`, in the
salon's zone, text parts only): `create_booking` is refused `existing_booking` while one
is left. Its limit is ADR-037's: two bookings at the same time on different days are
named together.
"""

import asyncio
import datetime
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.integrations.calendar_port import CalendarEvent, CalendarPort
from aibos_api.modules.tools.confirmation import times_named

__all__ = [
    "MAX_LISTED",
    "READ_BACK_SECONDS",
    "UPCOMING_SQL",
    "BookingCheck",
    "BookingRow",
    "EarlierBooking",
    "Upcoming",
    "listed_bookings",
    "read_back",
    "unnamed",
    "upcoming_bookings",
]

# The most bookings the block lists (decision 2); one more is read to say "more".
MAX_LISTED = 5
# The whole read-back, all its calls together (decision 3): no greater than one calendar
# call's bound (`booking.CALENDAR_CALL_SECONDS`, pinned by a test).
READ_BACK_SECONDS = 5.0

type CheckState = Literal["held", "unconfirmed", "gone"]

# The contact is the conversation row's own (`c.contact_id = :contact`), in the same
# statement as the bookings: the caller names a chat and the contact it read from that
# chat's row, and a pair that does not match finds nothing.
UPCOMING_SQL = (
    "select b.id, b.event_id, b.calendar_provider, b.service_name, b.customer_name, "
    "b.starts_at, b.ends_at from public.conversations c "
    "join public.bookings b on b.business_id = c.business_id "
    "and b.contact_id = c.contact_id "
    "where c.business_id = :business and c.id = :conversation "
    "and c.contact_id = :contact and b.conversation_id <> c.id "
    "and not b.simulated and b.starts_at > :now "
    "order by b.starts_at, b.id limit :limit"
)


@dataclass(frozen=True)
class BookingRow:
    """One upcoming booking as its row has it."""

    booking_id: uuid.UUID
    event_id: str
    provider: str
    service_name: str
    customer_name: str
    starts_at: datetime.datetime
    ends_at: datetime.datetime


@dataclass(frozen=True)
class Upcoming:
    """The contact's upcoming bookings from other chats, nearest first, at most
    `MAX_LISTED`; `more` when there were more."""

    rows: tuple[BookingRow, ...] = ()
    more: bool = False


async def upcoming_bookings(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    contact_id: uuid.UUID,
    now: datetime.datetime,
) -> Upcoming:
    """The read of decision 2, in the caller's session and its Row-Level Security."""
    found = (
        await session.execute(
            text(UPCOMING_SQL),
            {
                "business": business_id,
                "conversation": conversation_id,
                "contact": contact_id,
                "now": now,
                "limit": MAX_LISTED + 1,
            },
        )
    ).all()
    rows = tuple(
        BookingRow(
            booking_id=r.id,
            event_id=r.event_id,
            provider=r.calendar_provider,
            service_name=r.service_name,
            customer_name=r.customer_name,
            starts_at=r.starts_at,
            ends_at=r.ends_at,
        )
        for r in found
    )
    return Upcoming(rows[:MAX_LISTED], more=len(rows) > MAX_LISTED)


@dataclass(frozen=True)
class BookingCheck:
    """What the calendar said of one booking: `start` and `end` are the event's when
    it is `held`, None otherwise. Kept with the chat (`as_json`): later turns reuse
    it."""

    booking_id: uuid.UUID
    state: CheckState
    start: datetime.datetime | None = None
    end: datetime.datetime | None = None

    def as_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": str(self.booking_id), "state": self.state}
        if self.start is not None and self.end is not None:
            out["start"] = self.start.isoformat()
            out["end"] = self.end.isoformat()
        return out

    @classmethod
    def from_json(cls, value: Mapping[str, Any]) -> "BookingCheck":
        start, end = value.get("start"), value.get("end")
        return cls(
            booking_id=uuid.UUID(str(value["id"])),
            state=value["state"],
            start=None if start is None else datetime.datetime.fromisoformat(start),
            end=None if end is None else datetime.datetime.fromisoformat(end),
        )


def _checked(
    row: BookingRow, event: CalendarEvent | None, now: datetime.datetime
) -> BookingCheck:
    if event is None or event.start <= now:
        return BookingCheck(row.booking_id, "gone")
    return BookingCheck(row.booking_id, "held", event.start, event.end)


async def read_back(
    calendar: CalendarPort | None,
    rows: Sequence[BookingRow],
    now: datetime.datetime,
) -> tuple[BookingCheck, ...]:
    """Decision 3: each row's event, all at once, bounded. Never raises."""
    unconfirmed = tuple(BookingCheck(r.booking_id, "unconfirmed") for r in rows)
    if calendar is None or not calendar.capabilities.reads_events_back:
        return unconfirmed
    provider = calendar.capabilities.provider
    asked = {
        r.booking_id: asyncio.ensure_future(calendar.get_event(r.event_id))
        for r in rows
        if r.provider == provider
    }
    if asked:
        await asyncio.wait(asked.values(), timeout=READ_BACK_SECONDS)
    out: list[BookingCheck] = []
    for row, fallback in zip(rows, unconfirmed, strict=True):
        task = asked.get(row.booking_id)
        if task is None or not task.done():
            out.append(fallback)  # another provider's event, or no answer in time
        elif task.cancelled() or task.exception() is not None:
            out.append(fallback)
        else:
            out.append(_checked(row, task.result(), now))
    for task in asked.values():
        if not task.done():
            task.cancel()
    return tuple(out)


@dataclass(frozen=True)
class EarlierBooking:
    """A booking the block lists and decision 5 counts: the service as booked, the
    name it was made for, the start to state (the calendar's when `held`, the row's
    otherwise) and the row's own start."""

    booking_id: uuid.UUID
    service_name: str
    customer_name: str
    start: datetime.datetime
    booked_start: datetime.datetime
    held: bool


def listed_bookings(
    rows: Iterable[BookingRow], checks: Mapping[uuid.UUID, BookingCheck]
) -> tuple[EarlierBooking, ...]:
    """The rows as the block states them, in their order: a `gone` one, or one with no
    check, is left out."""
    out: list[EarlierBooking] = []
    for row in rows:
        check = checks.get(row.booking_id)
        if check is None or check.state == "gone":
            continue
        held = check.state == "held" and check.start is not None
        out.append(
            EarlierBooking(
                booking_id=row.booking_id,
                service_name=row.service_name,
                customer_name=row.customer_name,
                start=check.start if held and check.start else row.starts_at,
                booked_start=row.starts_at,
                held=held,
            )
        )
    return tuple(out)


def _clock_of(moment: datetime.datetime, zone: ZoneInfo) -> tuple[int, int]:
    local = moment.astimezone(zone)
    return local.hour, local.minute


def unnamed(
    bookings: Iterable[EarlierBooking], replies: Iterable[str], zone: ZoneInfo
) -> list[EarlierBooking]:
    """The listed bookings that none of `replies` (her replies in this chat before this
    turn, text parts only) names by its time in the salon's zone: the stated start or
    the row's own."""
    named: set[tuple[int, int]] = set()
    for reply in replies:
        named |= times_named(reply)
    return [
        b
        for b in bookings
        if _clock_of(b.start, zone) not in named
        and _clock_of(b.booked_start, zone) not in named
    ]

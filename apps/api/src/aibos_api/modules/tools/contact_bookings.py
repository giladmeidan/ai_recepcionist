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

AFTER A SWITCH OF DIARIES (T354). Google and our own diary hold each other's bookings
under the same event id, so the calendar the business books in NOW is asked for both.
One it does not have is `gone` only where our diary says that it was cancelled, or has
no such appointment for a booking made in Google. Otherwise nobody here knows (it may be
in Google under another id, which a turn cannot read, or was never copied):
`unconfirmed`. What our diary said is never kept for a later turn (`by_diary`): the desk
changes it at any time, and so does a switch back.

`HERE_SQL` is the read for a turn in our own diary: also this chat's own bookings made
in Google before the switch, which T353's list of the diary's own ones does not hold.

"YOU ALREADY HAVE ONE" (decision 5). `unnamed` is the listed bookings none of her
replies in this chat named: ONE sentence of a reply (text parts only) must hold both the
booking's time (T301's test, `confirmation.times_named`, in the salon's zone) and its
day, as a weekday or a date (`days_named`); a date the sentence writes must be the
booking's own, so "the same hour next week" with its date does not name it, and a list
of free times on another day does not either. `create_booking` is refused
`existing_booking` while one is left. Its limits are ADR-037's.
"""

import asyncio
import datetime
import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.integrations.calendar_choice import diary_beside
from aibos_api.modules.integrations.calendar_port import (
    CalendarPort,
    PeopleCalendarPort,
    knows_people,
)
from aibos_api.modules.tools.confirmation import times_named

__all__ = [
    "HERE_SQL",
    "MAX_LISTED",
    "READ_BACK_SECONDS",
    "UPCOMING_SQL",
    "BookingCheck",
    "BookingRow",
    "ChatBooking",
    "DayNamed",
    "EarlierBooking",
    "Upcoming",
    "chat_bookings",
    "days_named",
    "listed_bookings",
    "names_start",
    "read_back",
    "sentences",
    "unnamed",
    "upcoming_bookings",
]

# The most bookings the block lists (decision 2); one more is read to say "more".
MAX_LISTED = 5
# The whole read-back, all its calls together (decision 3): no greater than one calendar
# call's bound (`booking.CALENDAR_CALL_SECONDS`, pinned by a test).
READ_BACK_SECONDS = 5.0

# The two calendars a switch moves bookings between, each holding the other's.
_SWITCHED = frozenset({"google", "diary"})

type CheckState = Literal["held", "unconfirmed", "gone"]

# The contact is the conversation row's own (`c.contact_id = :contact`), in the same
# statement as the bookings: the caller names a chat and the contact it read from that
# chat's row, and a pair that does not match finds nothing.
_UPCOMING = (
    "select b.id, b.event_id, b.calendar_provider, b.service_name, b.customer_name, "
    "b.starts_at, b.ends_at, b.conversation_id is not distinct from c.id as own "
    "from public.conversations c "
    "join public.bookings b on b.business_id = c.business_id "
    "and b.contact_id = c.contact_id "
    "where c.business_id = :business and c.id = :conversation "
    "and c.contact_id = :contact and {which} "
    "and not b.simulated and b.starts_at > :now "
    "order by b.starts_at, b.id limit :limit"
)
UPCOMING_SQL = _UPCOMING.format(which="b.conversation_id is distinct from c.id")
HERE_SQL = _UPCOMING.format(
    which="(b.conversation_id is distinct from c.id or b.calendar_provider <> 'diary')"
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
    own: bool = False  # made in this very chat (`HERE_SQL`)


@dataclass(frozen=True)
class Upcoming:
    """The contact's upcoming bookings from other chats (and, in our own diary, this
    chat's from before the switch), nearest first, at most `MAX_LISTED`; `more` when
    there were more."""

    rows: tuple[BookingRow, ...] = ()
    more: bool = False


async def upcoming_bookings(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    contact_id: uuid.UUID,
    now: datetime.datetime,
    *,
    in_diary: bool = False,
) -> Upcoming:
    """The read of decision 2, in the caller's session and its Row-Level Security.
    `in_diary`: for a turn in our own diary (the module docstring)."""
    found = (
        await session.execute(
            text(HERE_SQL if in_diary else UPCOMING_SQL),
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
            own=r.own,
        )
        for r in found
    )
    return Upcoming(rows[:MAX_LISTED], more=len(rows) > MAX_LISTED)


@dataclass(frozen=True)
class ChatBooking:
    """A booking made in this chat, as its row has it."""

    booking_id: uuid.UUID
    service_id: uuid.UUID
    service_name: str
    starts_at: datetime.datetime


async def chat_bookings(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> tuple[ChatBooking, ...]:
    """What this chat has booked, earliest start first (T344). The rows, not the chat's
    events: a booking whose turn was lost has a row and no event."""
    found = (
        await session.execute(
            text(
                "select id, service_id, service_name, starts_at from public.bookings "
                "where business_id = :business and conversation_id = :conversation "
                "order by starts_at, id"
            ),
            {"business": business_id, "conversation": conversation_id},
        )
    ).all()
    return tuple(
        ChatBooking(r.id, r.service_id, r.service_name, r.starts_at) for r in found
    )


@dataclass(frozen=True)
class BookingCheck:
    """What the calendar said of one booking: `start` and `end` are the event's when
    it is `held`, None otherwise. Kept with the chat (`as_json`): later turns reuse
    it, unless our own diary said it (`by_diary`)."""

    booking_id: uuid.UUID
    state: CheckState
    start: datetime.datetime | None = None
    end: datetime.datetime | None = None
    by_diary: bool = False

    def as_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": str(self.booking_id), "state": self.state}
        if self.by_diary:
            out["by_diary"] = True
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
            by_diary=value.get("by_diary", False),
        )


async def _check(
    calendar: CalendarPort,
    diary: PeopleCalendarPort | None,
    row: BookingRow,
    now: datetime.datetime,
) -> BookingCheck:
    """One booking, by the calendar in use and, where that one does not have it, by what
    our diary has of it. Raises what the calendars raise."""
    event = await calendar.get_event(row.event_id)
    if event is not None:
        if event.start <= now:
            return BookingCheck(row.booking_id, "gone")
        return BookingCheck(row.booking_id, "held", event.start, event.end)
    kept = None if diary is None else await diary.read_booking(row.event_id)
    if kept is not None:
        return BookingCheck(row.booking_id, "unconfirmed" if kept.booked else "gone")
    known = row.provider == calendar.capabilities.provider
    return BookingCheck(row.booking_id, "gone" if known else "unconfirmed")


async def read_back(
    calendar: CalendarPort | None,
    rows: Sequence[BookingRow],
    now: datetime.datetime,
) -> tuple[BookingCheck, ...]:
    """Decision 3: each row's event, all at once, bounded. Never raises."""
    unconfirmed = tuple(BookingCheck(r.booking_id, "unconfirmed") for r in rows)
    if calendar is None or not calendar.capabilities.reads_events_back:
        return unconfirmed
    provider, diary = calendar.capabilities.provider, diary_beside(calendar)
    asked = {
        r.booking_id: asyncio.ensure_future(_check(calendar, diary, r, now))
        for r in rows
        if r.provider == provider or {r.provider, provider} == _SWITCHED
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
            out.append(replace(task.result(), by_diary=knows_people(calendar)))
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


# A sentence ends at a line break, "!", "?", ";" or a full stop that is not inside a
# number ("8.12" is a date, "10.30" a time; "p.m." goes on).
_SENTENCE_END = re.compile(r"[\n!?;]+|\.(?=\s|$)")
# A date: "8.12", "8/12", "2026-12-08", "8 בדצמבר", "8 December".
_DAY_OF_MONTH = re.compile(r"(?<![\d:.])(\d{1,2})[./](\d{1,2})(?![\d:])")
_ISO_DAY = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_MONTHS = {
    "ינואר": 1,
    "פברואר": 2,
    "מרץ": 3,
    "מרס": 3,
    "אפריל": 4,
    "מאי": 5,
    "יוני": 6,
    "יולי": 7,
    "אוגוסט": 8,
    "ספטמבר": 9,
    "אוקטובר": 10,
    "נובמבר": 11,
    "דצמבר": 12,
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
_MONTH_DAY = re.compile(
    r"(?<![\d:.])(\d{1,2})\s+(?:[בל]|of\s+)?("
    + "|".join(_MONTHS)
    + r")(?![א-תA-Za-z])",
    re.IGNORECASE,
)
# A weekday: "ביום שלישי", "ברביעי", "שלישי 8.12", "שבת", "יום ג'", "Tuesday", "Tue".
# A Hebrew weekday but שבת is also a number or an ordinal ("שני תורים", "תור שלישי",
# "השני"), so it is a day only after "יום", with ב, ל or מ before it, or right before a
# date.
_WEEKDAYS = {
    "ראשון": 6,
    "שני": 0,
    "שלישי": 1,
    "רביעי": 2,
    "חמישי": 3,
    "שישי": 4,
    "שבת": 5,
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}
_WEEKDAY = re.compile(
    r"(?<![א-תA-Za-z])(?P<pre>[ובלמ]{0,2})"
    r"(?P<he>ראשון|שני|שלישי|רביעי|חמישי|שישי|שבת)(?![א-ת])"
    r"|(?<![A-Za-z])(?P<en>sun|mon|tue|wed|thu|fri|sat)"
    r"(?:day|sday|nesday|rsday|urday)?(?![A-Za-z])",
    re.IGNORECASE,
)
_AFTER_DAY_WORD = re.compile(r"(?<![א-ת])[ובלמ]{0,2}יום\s+$")
_BEFORE_DATE = re.compile(r"\s*,?\s*\d{1,2}[./]\d{1,2}(?![\d:])")


def _is_weekday(m: re.Match[str], text: str) -> bool:
    if m["en"] or m["he"] == "שבת" or set(m["pre"]) & set("בלמ"):
        return True
    return bool(
        _AFTER_DAY_WORD.search(text[: m.start()]) or _BEFORE_DATE.match(text, m.end())
    )


_LETTER_DAYS = {"א": 6, "ב": 0, "ג": 1, "ד": 2, "ה": 3, "ו": 4, "ש": 5}
_LETTER_DAY = re.compile(r"(?<![א-ת])[ובלמ]{0,2}יום\s+([א-ו]|ש)['׳](?![א-ת])")


@dataclass(frozen=True)
class DayNamed:
    """A day a sentence names: a `weekday` (Monday is 0), or a `day` and `month`, with
    the `year` when it was written."""

    weekday: int | None = None
    day: int | None = None
    month: int | None = None
    year: int | None = None

    @property
    def is_date(self) -> bool:
        return self.day is not None

    def matches(self, on: datetime.date) -> bool:
        if self.weekday is not None:
            return on.weekday() == self.weekday
        return (self.day, self.month) == (on.day, on.month) and self.year in (
            None,
            on.year,
        )


def sentences(text: str) -> list[str]:
    """A text's sentences and lines, a date or a time kept whole."""
    return [s for s in _SENTENCE_END.split(text) if s.strip()]


def days_named(sentence: str) -> list[DayNamed]:
    """Every day a sentence names, as a weekday or a date."""
    found: list[DayNamed] = []
    rest = sentence
    for m in _ISO_DAY.finditer(sentence):
        found.append(DayNamed(day=int(m[3]), month=int(m[2]), year=int(m[1])))
    rest = _ISO_DAY.sub(" ", rest)
    found += [
        DayNamed(day=int(m[1]), month=int(m[2])) for m in _DAY_OF_MONTH.finditer(rest)
    ]
    found += [
        DayNamed(day=int(m[1]), month=_MONTHS[m[2].lower()])
        for m in _MONTH_DAY.finditer(rest)
    ]
    found += [
        DayNamed(weekday=_WEEKDAYS[(m["he"] or m["en"]).lower()])
        for m in _WEEKDAY.finditer(rest)
        if _is_weekday(m, rest)
    ]
    found += [DayNamed(weekday=_LETTER_DAYS[m[1]]) for m in _LETTER_DAY.finditer(rest)]
    return found


def names_start(sentence: str, local: datetime.datetime) -> bool:
    """Whether ONE sentence names this local start: its time (T301's test) and its
    day. When the sentence writes a date, one of its dates must be the start's (a
    weekday alone could be next week's); otherwise its weekday."""
    if (local.hour, local.minute) not in times_named(sentence):
        return False
    days = days_named(sentence)
    dates = [d for d in days if d.is_date]
    return any(d.matches(local.date()) for d in (dates or days))


def unnamed(
    bookings: Iterable[EarlierBooking], replies: Iterable[str], zone: ZoneInfo
) -> list[EarlierBooking]:
    """The listed bookings that no sentence of `replies` (her replies in this chat
    before this turn, text parts only) names by its day and time in the salon's zone
    (`names_start`): the stated start or the row's own."""
    said = [s for reply in replies for s in sentences(reply)]
    return [
        b
        for b in bookings
        if not any(
            names_start(s, b.start.astimezone(zone))
            or names_start(s, b.booked_start.astimezone(zone))
            for s in said
        )
    ]

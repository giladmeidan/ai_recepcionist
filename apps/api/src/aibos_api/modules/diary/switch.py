"""A salon moves to our own diary with everything that is ahead (T354, ADR-046).

`switch_list` reads what is ahead in Google and writes nothing; `switch_to_own` is the
owner's press. Appointments, blocks and mode are written in ONE transaction or not at
all. Google is only read, and no customer hears of it.

WHAT MOVES. A booking the receptionist made, whose event still stands, becomes a diary
appointment at the EVENT's time now, with the customer, phone and treatment of her
`bookings` row and the person the owner chose. Its request key is made from the event id
(`calendar_adapter.request_key_of`), so the same customer's "when is my appointment?"
finds it. It is the desk's (`by_receptionist` stays false): a customer moves or cancels
it through a message. Every other event that takes time becomes time off, a series one
row for each time, clipped to the days read. Only its id is kept, never its title.

HOW FAR. From `seen_at`, `MAX_LIST_DAYS` ahead. Her booking that is not in that list is
asked for by its event id before it is called gone: the owner may have moved it further
ahead. More than `MAX_LIST_EVENTS` is refused, never cut. Reading Google is bounded by
`READ_SECONDS` in all.

NO TRANSACTION IS OPEN DURING A GOOGLE CALL (ADR-030 decision 6). So the press reads
Google again, over the same days, and compares `fingerprint`: anything different and the
new list is returned, nothing written. An event changed in Google between that read and
the commit is not seen.

THE RACE WITH A BOOKING (criterion 4). The transaction takes the diary's write lock,
then `OwnBookings.hold`, always in this order. That second lock is the one under which a
booking takes its claim and writes its row, and each time it asks there whether the
business still books in the calendar its turn holds
(`integrations.calendar_choice`). So either
  - the booking came first: its claim is seen here, the switch waits for it
    (`WAIT_SECONDS`) and then reads Google again or refuses; or
  - the switch came first: the booking sees the new mode, takes no claim and writes
    nothing to Google.
A booking that started and finished between our read of Google and the lock shows as a
row we did not see, and the press reads again.
Nobody waits for the diary's write lock while holding the other, so no deadlock.

THE SECOND TIME. An appointment that is here already, as Google has it, is left alone.
One that Google has at another time, or that was cancelled here, is listed like a new
one and brought back to Google's state. The blocks of the earlier move are replaced."""

import asyncio
import hashlib
import json
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.settings import Settings
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.diary.calendar_adapter import request_key_of
from aibos_api.modules.diary.draft_view import require_checked
from aibos_api.modules.diary.models import DiarySettings, Mode, StaffView
from aibos_api.modules.diary.staff import allowed_here, staff_rows
from aibos_api.modules.diary.store import (
    MANAGERS,
    booked_between,
    read_mode,
    read_services,
    read_settings,
    take_write_lock,
)
from aibos_api.modules.diary.switch_models import (
    BlockFor,
    EventChoice,
    SwitchAppointment,
    SwitchEvent,
    SwitchList,
    SwitchPress,
)
from aibos_api.modules.identity.businesses import require_role
from aibos_api.modules.integrations.calendar_list import (
    MAX_LIST_DAYS,
    MAX_LIST_EVENTS,
    ListedEvent,
    ListTooLarge,
)
from aibos_api.modules.integrations.calendar_port import CalendarError, EventState
from aibos_api.modules.integrations.connections import GoogleCalendars
from aibos_api.modules.integrations.google_calendar import (
    GOOGLE_CAPABILITIES,
    GoogleCalendar,
)
from aibos_api.modules.integrations.own_bookings import OwnBooking, OwnBookings

__all__ = [
    "SwitchReason",
    "SwitchRefused",
    "switch_list",
    "switch_to_own",
]

type Scope = Callable[[], AbstractAsyncContextManager[AsyncSession]]

READ_SECONDS = 20.0
# How long a press waits for a booking that is being made, and how often it looks.
WAIT_SECONDS = 10.0
LOOK_AGAIN_SECONDS = 0.5
# A list the owner looked at longer than this is read anew, from now.
MAX_LIST_AGE = timedelta(hours=1)
# Events asked for one by one, at the same time; and whole reads of one list.
_AT_ONCE = 5
_READS = 3
_LONGEST = timedelta(hours=24)  # of an appointment (`diary_appointments_range_check`)


class SwitchReason(StrEnum):
    NOT_ALLOWED = "not_allowed_here"  # our diary cannot be switched on here yet
    ALREADY = "already_ours"
    # Nobody active has hours and a treatment with a length: she could offer nothing.
    NO_TEAM = "no_team"
    GOOGLE = "google_unreadable"  # connected, and it did not answer whole
    TOO_MANY = "too_many_events"
    BOOKING = "booking_in_progress"  # try again in a moment
    # About the press. `SwitchRefused` names which.
    UNKNOWN_CHOICE = "unknown_choice"
    NO_PERSON = "person_missing"
    PERSON = "person_not_active"
    TOO_LONG = "event_too_long"
    SAME_HOUR = "same_hour"


class SwitchRefused(Exception):
    """Nothing was written. The message is the code. `bookings` and `appointments` name
    what it is about: bookings of the list, and appointments already in our diary."""

    def __init__(
        self,
        reason: SwitchReason,
        *,
        bookings: Sequence[uuid.UUID] = (),
        appointments: Sequence[uuid.UUID] = (),
    ) -> None:
        super().__init__(reason.value)
        self.reason = reason
        self.bookings = tuple(bookings)
        self.appointments = tuple(appointments)


class _LookAgain(Exception):
    """Under the locks: a booking is being made, or one was since Google was read."""


@dataclass(frozen=True)
class _Here:
    """An appointment of our diary that an earlier move made of the same event."""

    id: uuid.UUID
    staff_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime
    booked: bool


@dataclass(frozen=True)
class _Moving:
    """A booking of hers with its event as Google has it now."""

    booking: OwnBooking
    event: ListedEvent
    here: _Here | None

    @property
    def stays(self) -> bool:
        here, event = self.here, self.event
        return (
            here is not None
            and here.booked
            and (here.starts_at, here.ends_at) == (event.start, event.end)
        )

    @property
    def too_long(self) -> bool:
        return self.event.all_day or self.event.end - self.event.start > _LONGEST


@dataclass(frozen=True)
class _Found:
    shown: SwitchList
    # Every booking row the list was made with, and the event ids they were asked by.
    bookings: list[OwnBooking]
    event_ids: list[str]
    moving: list[_Moving]
    # The other events by the key the owner decides on: a series' id, or the event's.
    others: dict[str, list[ListedEvent]]


async def switch_list(
    scope: Scope,
    business_id: uuid.UUID,
    now: datetime,
    *,
    google: GoogleCalendars | None,
    bookings: OwnBookings,
    settings: Settings,
) -> SwitchList:
    """What is ahead in Google, for the owner to decide on. Writes nothing. Raises
    `SwitchRefused`, or the `AppError` of the role and of a draft with an item to
    check."""
    async with scope() as session:
        await _ready(session, business_id, now, settings)
    found = await _read(scope, business_id, now, now, google, bookings)
    return found.shown


async def switch_to_own(
    scope: Scope,
    business_id: uuid.UUID,
    press: SwitchPress,
    now: datetime,
    *,
    google: GoogleCalendars | None,
    bookings: OwnBookings,
    settings: Settings,
) -> DiarySettings | SwitchList:
    """Move the business to our diary as the owner decided: its settings then, or the
    new list when something changed since `press` was made, and then nothing was
    written. Pressed again after it moved: the settings, nothing written. Raises as
    `switch_list` does."""
    clock = asyncio.get_running_loop().time
    give_up = clock() + WAIT_SECONDS
    while True:
        async with scope() as session:
            await require_role(session, business_id, MANAGERS)
            if await read_mode(session, business_id) is Mode.OWN:
                return await read_settings(session, business_id)
            await _ready(session, business_id, now, settings)
            waiting = await bookings.in_progress(session, business_id)
        if not waiting:
            fresh = now - MAX_LIST_AGE <= press.seen_at <= now
            since = press.seen_at if fresh else now
            found = await _read(scope, business_id, since, now, google, bookings)
            if found.shown.fingerprint != press.fingerprint:
                return found.shown
            try:
                async with scope() as session:
                    return await _move(
                        session, business_id, press, found, now, bookings, settings
                    )
            except _LookAgain:
                pass
        if clock() >= give_up:
            raise SwitchRefused(SwitchReason.BOOKING)
        await asyncio.sleep(LOOK_AGAIN_SECONDS)


async def _ready(
    session: AsyncSession, business_id: uuid.UUID, now: datetime, settings: Settings
) -> list[StaffView]:
    """Whether the business can move at all; its active people."""
    await require_role(session, business_id, MANAGERS)
    if not allowed_here(settings):
        raise SwitchRefused(SwitchReason.NOT_ALLOWED)
    if await read_mode(session, business_id) is Mode.OWN:
        raise SwitchRefused(SwitchReason.ALREADY)
    await require_checked(session, business_id)
    treatments = await read_services(session, business_id)
    people = [p for p in await staff_rows(session, business_id, now) if p.is_active]
    if not any(
        p.hours
        and any(
            s in treatments and treatments[s].duration_minutes for s in p.service_ids
        )
        for p in people
    ):
        raise SwitchRefused(SwitchReason.NO_TEAM)
    return people


# --- reading Google, with no transaction open ---


async def _read(
    scope: Scope,
    business_id: uuid.UUID,
    since: datetime,
    now: datetime,
    google: GoogleCalendars | None,
    bookings: OwnBookings,
) -> _Found:
    """The list from `since`, and what it was made of. A booking that was made while
    Google was read was not asked for: then it is all read again."""
    for _ in range(_READS):
        found = await _read_once(scope, business_id, since, now, google, bookings)
        if found is not None:
            return found
    raise SwitchRefused(SwitchReason.BOOKING)


async def _read_once(
    scope: Scope,
    business_id: uuid.UUID,
    since: datetime,
    now: datetime,
    google: GoogleCalendars | None,
    bookings: OwnBookings,
) -> _Found | None:
    since = since.astimezone(UTC)
    until = since + timedelta(days=MAX_LIST_DAYS)
    async with scope() as session:
        rows = await _bookings(session, business_id, since, [], bookings)
    calendar = await _google(scope, business_id, google)
    listed: list[ListedEvent] = []
    further: dict[str, ListedEvent | None] = {}
    if calendar is not None:
        ours = [row for row in rows if _in_google(row)]
        try:
            async with asyncio.timeout(READ_SECONDS):
                listed = await calendar.list_events(
                    since, until, keep={row.event_id for row in ours}
                )
                seen = {name for event in listed for name in _names(event)}
                further = await _by_id(
                    calendar, [row for row in ours if row.event_id not in seen]
                )
        except ListTooLarge:
            raise SwitchRefused(SwitchReason.TOO_MANY) from None
        except (CalendarError, TimeoutError):
            raise SwitchRefused(SwitchReason.GOOGLE) from None
    event_ids = sorted({name for event in listed for name in _names(event)})
    asked = {*event_ids, *further}
    async with scope() as session:
        rows = await _bookings(session, business_id, since, event_ids, bookings)
        if calendar is not None and any(
            _in_google(row) and row.event_id not in asked for row in rows
        ):
            return None
        here = await _here(session, business_id, rows)
        people = [p for p in await staff_rows(session, business_id, now) if p.is_active]
    return _sort_out(
        since,
        until,
        rows,
        event_ids,
        listed,
        further,
        here,
        people,
        google_read=calendar is not None,
    )


def _in_google(row: OwnBooking) -> bool:
    return row.provider == GOOGLE_CAPABILITIES.provider


def _names(event: ListedEvent) -> list[str]:
    """The ids a booking may know this event by. A booking's event that the owner made
    a series is listed as its instances, and the series has the booking's id."""
    return [
        event.event_id,
        *([] if event.series_id is None else [event.series_id]),
    ]


async def _google(
    scope: Scope, business_id: uuid.UUID, google: GoogleCalendars | None
) -> GoogleCalendar | None:
    """The connected calendar; None without a connection. One that cannot be read is a
    refusal: its appointments would be lost."""
    if google is None:
        return None
    found = await google.lookup(scope, business_id, writer=True)
    if found.kind == "none":
        return None
    if found.calendar is None:
        raise SwitchRefused(SwitchReason.GOOGLE)
    return found.calendar


async def _by_id(
    calendar: GoogleCalendar, rows: list[OwnBooking]
) -> dict[str, ListedEvent | None]:
    """The events of bookings that the list does not hold, None for one that is gone.
    `read_event_state`, not `get_event`: it also answers for an all-day event."""
    found: dict[str, ListedEvent | None] = {}
    for first in range(0, len(rows), _AT_ONCE):
        some = rows[first : first + _AT_ONCE]
        answers = await asyncio.gather(
            *(calendar.read_event_state(row.event_id) for row in some),
            return_exceptions=True,
        )
        for row, state in zip(some, answers, strict=True):
            if isinstance(state, BaseException):
                raise state
            found[row.event_id] = None if state is None else _stands(row, state)
    return found


def _stands(row: OwnBooking, state: EventState) -> ListedEvent:
    if state.start is None or state.end is None:  # an all-day event: no hours to take
        return ListedEvent(
            row.event_id, row.starts_at, row.ends_at, True, version=state.version
        )
    return ListedEvent(
        row.event_id,
        state.start.astimezone(UTC),
        state.end.astimezone(UTC),
        version=state.version,
    )


async def _bookings(
    session: AsyncSession,
    business_id: uuid.UUID,
    since: datetime,
    event_ids: list[str],
    bookings: OwnBookings,
) -> list[OwnBooking]:
    rows = await bookings.ahead(
        session, business_id, since, event_ids=event_ids, limit=MAX_LIST_EVENTS + 1
    )
    if len(rows) > MAX_LIST_EVENTS:
        raise SwitchRefused(SwitchReason.TOO_MANY)
    return rows


async def _here(
    session: AsyncSession, business_id: uuid.UUID, rows: list[OwnBooking]
) -> dict[uuid.UUID, _Here]:
    """The diary's appointments these bookings made before, by request key."""
    found = await session.execute(
        text(
            "select request_key, id, staff_id, starts_at, ends_at, status = 'booked' "
            "as booked from public.diary_appointments "
            "where business_id = :b and request_key = any(:keys)"
        ),
        {"b": business_id, "keys": [request_key_of(row.event_id) for row in rows]},
    )
    return {
        row.request_key: _Here(
            row.id, row.staff_id, row.starts_at, row.ends_at, row.booked
        )
        for row in found
    }


def _sort_out(
    since: datetime,
    until: datetime,
    rows: list[OwnBooking],
    event_ids: list[str],
    listed: list[ListedEvent],
    further: Mapping[str, ListedEvent | None],
    here: Mapping[uuid.UUID, _Here],
    people: list[StaffView],
    *,
    google_read: bool,
) -> _Found:
    """Her bookings, and every other event by the key the owner decides on."""
    by_name: dict[str, ListedEvent] = {}
    for event in listed:  # earliest first: of a series, the next one
        for name in _names(event):
            by_name.setdefault(name, event)
    moving, gone, not_read = [], 0, 0
    for row in rows:
        its = by_name.get(row.event_id) or further.get(row.event_id)
        if its is not None:
            if its.end > since:  # not one the owner moved into the past
                key = request_key_of(row.event_id)
                moving.append(_Moving(row, its, here.get(key)))
        elif row.event_id in further:
            gone += 1
        else:
            not_read += 1
    if len(listed) + sum(event is not None for event in further.values()) > (
        MAX_LIST_EVENTS
    ):
        raise SwitchRefused(SwitchReason.TOO_MANY)
    taken = {m.event.event_id for m in moving}
    others: dict[str, list[ListedEvent]] = {}
    for event in listed:
        if event.event_id not in taken:
            others.setdefault(event.series_id or event.event_id, []).append(event)
    new = sorted(
        (m for m in moving if not m.stays),
        key=lambda m: (m.event.start, m.booking.id),
    )
    seen = [
        since.isoformat(),
        sorted((str(row.id), row.provider) for row in rows),
        google_read,
        [str(m.booking.id) for m in new],
        [_facts(event) for event in listed],
        sorted(_facts(event) for event in further.values() if event is not None),
    ]
    shown = SwitchList(
        seen_at=since,
        until=until,
        fingerprint=hashlib.sha256(json.dumps(seen).encode()).hexdigest(),
        google_read=google_read,
        appointments=[_appointment(m, people) for m in new],
        events=[
            SwitchEvent(
                key=key,
                title=events[0].title,
                starts_at=events[0].start,
                ends_at=events[0].end,
                all_day=events[0].all_day,
                times=len(events),
            )
            for key, events in others.items()
        ],
        already_here=len(moving) - len(new),
        gone=gone,
        not_read=not_read,
    )
    return _Found(shown, rows, event_ids, new, others)


def _facts(event: ListedEvent) -> tuple[str, str, str, bool, str]:
    """What makes an event the one the owner saw. Its version is Google's own, so a new
    title shows too, without the title being here."""
    return (
        event.event_id,
        event.start.isoformat(),
        event.end.isoformat(),
        event.all_day,
        event.version,
    )


def _appointment(moving: _Moving, people: list[StaffView]) -> SwitchAppointment:
    staff_id = people[0].id if len(people) == 1 else None
    if moving.here is not None and any(p.id == moving.here.staff_id for p in people):
        staff_id = moving.here.staff_id
    return SwitchAppointment(
        booking_id=moving.booking.id,
        service_name=moving.booking.service_name,
        customer_name=moving.booking.customer_name,
        phone=moving.booking.phone,
        starts_at=moving.event.start,
        ends_at=moving.event.end,
        staff_id=staff_id,
        too_long=moving.too_long,
    )


# --- the one transaction ---


async def _move(
    session: AsyncSession,
    business_id: uuid.UUID,
    press: SwitchPress,
    found: _Found,
    now: datetime,
    bookings: OwnBookings,
    settings: Settings,
) -> DiarySettings:
    """Everything, or an exception and nothing."""
    await require_role(session, business_id, MANAGERS)
    # This order, always (the module docstring).
    await take_write_lock(session, business_id)
    await bookings.hold(session, business_id)
    if await read_mode(session, business_id) is Mode.OWN:  # a second press, just before
        return await read_settings(session, business_id)
    people = await _ready(session, business_id, now, settings)
    if await bookings.in_progress(session, business_id) or found.bookings != (
        await _bookings(
            session, business_id, found.shown.seen_at, found.event_ids, bookings
        )
    ):
        raise _LookAgain
    chosen = _people_chosen(press, found, {p.id for p in people})
    await _refuse_same_hour(session, business_id, found.moving, chosen)
    blocks = _blocks(press, found)
    await _write_blocks(session, business_id, found.shown.seen_at, blocks)
    await _write_appointments(session, business_id, found.moving, chosen)
    await session.execute(
        text(
            "insert into public.diary_settings (business_id, mode) values (:b, 'own') "
            "on conflict (business_id) do update set mode = 'own', paused_at = null, "
            "updated_at = now()"
        ),
        {"b": business_id},
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.DIARY_MODE_CHANGED,
        target_type=AuditTarget.BUSINESS,
        target_id=business_id,
        payload={
            "mode": Mode.OWN.value,
            "google_read": found.shown.google_read,
            "appointments": len(found.moving),
            "already_here": found.shown.already_here,
            "blocks": len(blocks),
        },
    )
    return await read_settings(session, business_id)


def _people_chosen(
    press: SwitchPress, found: _Found, active: set[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """Who does each moving booking, by its id. Refuses what the owner has to fix."""
    chosen = {choice.booking_id: choice.staff_id for choice in press.appointments}
    moving = [m.booking.id for m in found.moving]
    if not chosen.keys() <= set(moving) or any(
        choice.key not in found.others for choice in press.events
    ):
        raise SwitchRefused(SwitchReason.UNKNOWN_CHOICE)
    if long := [m.booking.id for m in found.moving if m.too_long]:
        raise SwitchRefused(SwitchReason.TOO_LONG, bookings=long)
    if missing := [booking for booking in moving if booking not in chosen]:
        raise SwitchRefused(SwitchReason.NO_PERSON, bookings=missing)
    left = [booking for booking, staff_id in chosen.items() if staff_id not in active]
    if left or any(
        choice.staff_id is not None and choice.staff_id not in active
        for choice in press.events
    ):
        raise SwitchRefused(SwitchReason.PERSON, bookings=left)
    return chosen


async def _refuse_same_hour(
    session: AsyncSession,
    business_id: uuid.UUID,
    moving: list[_Moving],
    chosen: Mapping[uuid.UUID, uuid.UUID],
) -> None:
    """Refuse two appointments at one time for one person, by name: the exclusion
    constraint would refuse the whole move without saying which."""
    if not moving:
        return
    replaced = {m.here.id for m in moving if m.here is not None}
    there = await booked_between(
        session,
        business_id,
        min(m.event.start for m in moving),
        max(m.event.end for m in moving),
    )
    # Person, start, end, the booking or None, the appointment or None.
    held = [
        (chosen[m.booking.id], m.event.start, m.event.end, m.booking.id, None)
        for m in moving
    ] + [
        (a.staff_id, a.starts_at, a.ends_at, None, a.id)
        for a in there
        if a.id not in replaced
    ]
    held.sort(key=lambda h: h[:3])
    both: list[Any] = []
    last = held[0]
    for one in held[1:]:
        if one[0] == last[0] and one[1] < last[2]:
            both += [item for item in (last, one) if item not in both]
        if one[0] != last[0] or one[2] > last[2]:
            last = one
    if both:
        raise SwitchRefused(
            SwitchReason.SAME_HOUR,
            bookings=[item[3] for item in both if item[3] is not None],
            appointments=[item[4] for item in both if item[4] is not None],
        )


def _blocks(press: SwitchPress, found: _Found) -> list[dict[str, Any]]:
    """The time off: one row for each time of an event, inside the days read."""
    choices = {choice.key: choice for choice in press.events}
    rows = []
    for key, events in found.others.items():
        choice = choices.get(key) or EventChoice(key=key, block=BlockFor.EVERYONE)
        if choice.block is BlockFor.NOBODY:
            continue
        rows += [
            {
                "staff": choice.staff_id,
                "start": max(event.start, found.shown.seen_at),
                "end": min(event.end, found.shown.until),
                "event": event.event_id,
            }
            for event in events
        ]
    return rows


async def _write_blocks(
    session: AsyncSession,
    business_id: uuid.UUID,
    since: datetime,
    blocks: list[dict[str, Any]],
) -> None:
    """In place of the ones an earlier move made; those typed by hand stay."""
    await session.execute(
        text(
            "delete from public.diary_time_off where business_id = :b "
            "and event_id is not null and ends_at > :since"
        ),
        {"b": business_id, "since": since},
    )
    if blocks:
        await session.execute(
            text(
                "insert into public.diary_time_off "
                "(business_id, staff_id, starts_at, ends_at, event_id) "
                "values (:b, :staff, :start, :end, :event)"
            ),
            [{"b": business_id, **block} for block in blocks],
        )


async def _write_appointments(
    session: AsyncSession,
    business_id: uuid.UUID,
    moving: list[_Moving],
    chosen: Mapping[uuid.UUID, uuid.UUID],
) -> None:
    def times(m: _Moving) -> dict[str, Any]:
        return {
            "b": business_id,
            "staff": chosen[m.booking.id],
            "start": m.event.start,
            "end": m.event.end,
        }

    back = [{**times(m), "id": m.here.id} for m in moving if m.here is not None]
    if back:
        # All let go of their time first: two may have changed places in Google.
        await session.execute(
            text(
                "update public.diary_appointments set status = 'cancelled' "
                "where business_id = :b and id = any(:ids)"
            ),
            {"b": business_id, "ids": [row["id"] for row in back]},
        )
        await session.execute(
            text(
                "update public.diary_appointments set status = 'booked', "
                "staff_id = :staff, starts_at = :start, ends_at = :end, "
                "customer_change = null, updated_at = now() "
                "where business_id = :b and id = :id"
            ),
            back,
        )
    new = [
        {
            **times(m),
            "service": m.booking.service_id,
            "service_name": m.booking.service_name,
            "name": m.booking.customer_name,
            "phone": m.booking.phone,
            "key": request_key_of(m.booking.event_id),
        }
        for m in moving
        if m.here is None
    ]
    if new:
        await session.execute(
            text(
                "insert into public.diary_appointments (business_id, staff_id, "
                "service_id, service_name, starts_at, ends_at, customer_name, phone, "
                "request_key) values (:b, :staff, :service, :service_name, :start, "
                ":end, :name, :phone, :key)"
            ),
            new,
        )

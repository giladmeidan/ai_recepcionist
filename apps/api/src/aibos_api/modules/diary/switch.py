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

HOW FAR. From `seen_at`, `diary_switch_days` ahead. Her booking that is not in that list
is asked for by its event id before it is called gone: the owner may have moved it
further ahead. More than `diary_switch_events` is refused, never cut. Reading Google is
bounded by `diary_switch_read_seconds` in all. These and the waits are settings.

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
    (`diary_switch_wait_seconds`) and then reads Google again or refuses; or
  - the switch came first: the booking sees the new mode, takes no claim and writes
    nothing to Google.
A booking that started and finished between our read of Google and the lock shows as a
row we did not see, and the press reads again.
Nobody waits for the diary's write lock while holding the other, so no deadlock.

THE SECOND TIME (criterion 8). Google was the record meanwhile. Each appointment that is
here already is known by its link (`copies.py`), whether it came from Google or was
copied there (`switch_back.py`), so it is never a block or a second appointment.
  - Nobody touched its event since we last read it, or it has the appointment's times:
    silent, and our diary's word stands.
  - Its event was changed: listed like a new one, at Google's time, and brought to it.
  - It was cancelled here and its event still stands, changed there or not: listed in
    `cancelled_here`, at Google's time. It stays cancelled unless the press brings it
    back.
  - Its event was deleted in Google: listed in `removed`, and the press cancels it.
  - It never had an event there: it stays as it is.
  - Its event is in another Google account than the connected one, or none is
    connected: nothing is known of it. It is named in `not_read` and stays as it is.
The blocks of the earlier move are replaced, unless Google was not read."""

import asyncio
import hashlib
import json
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.settings import Settings
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.diary.calendar_adapter import request_key_of
from aibos_api.modules.diary.copies import (
    Linked,
    ahead,
    link_moved,
    linked,
    see,
    seen_version,
)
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
from aibos_api.modules.integrations.calendar_list import ListedEvent, ListTooLarge
from aibos_api.modules.integrations.calendar_port import CalendarError, EventState
from aibos_api.modules.integrations.connections import (
    GoogleCalendars,
    google_account,
)
from aibos_api.modules.integrations.google_calendar import (
    GOOGLE_CAPABILITIES,
    GoogleCalendar,
)
from aibos_api.modules.integrations.own_bookings import OwnBooking, OwnBookings

__all__ = [
    "Scope",
    "SwitchReason",
    "SwitchRefused",
    "connected_google",
    "events_by_id",
    "names_of",
    "switch_list",
    "switch_to_own",
]

type Scope = Callable[[], AbstractAsyncContextManager[AsyncSession]]

# How often a press that waits for a booking looks whether it ended.
LOOK_AGAIN_SECONDS = 0.5
# Events asked for one by one, at the same time; and whole reads of one list.
_AT_ONCE = 5
_READS = 3
# The blocks an earlier move made.
_EARLIER_BLOCKS = "where business_id = :b and event_id is not null and ends_at > :since"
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
    # About the way back to Google (`switch_back.py`).
    ALREADY_GOOGLE = "already_google"
    NO_GOOGLE = "no_google"  # none is connected, so nothing can be copied
    NOT_PAUSED = "not_paused"  # the copy was not started, or has ended since
    NOT_CONFIRMED = "not_confirmed"
    # A working connection is there: leaving would let her book in Google blind.
    GOOGLE_CONNECTED = "google_connected"


class SwitchRefused(Exception):
    """The mode stays as it is. The message is the code. `bookings` and `appointments`
    name what it is about: bookings of the list, and appointments already in our
    diary."""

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
class _Ours:
    """What Google may hold an event of: a booking of hers that is not here, or an
    appointment that is here already, by its own id and its link's event."""

    booking: OwnBooking
    here: Linked | None = None

    @property
    def ahead(self) -> bool:
        """Is it to be asked for by its id when the list does not hold it?"""
        return self.here is None or self.here.booked


@dataclass(frozen=True)
class _Mine:
    """Everything of ours around one read of Google, by this business's rows."""

    ours: list[_Ours]
    # Events that an appointment had before its last one: no time of somebody else's.
    old: set[str]
    # Booked here, and its events are all in an account that is not the connected one.
    elsewhere: list[Linked]


@dataclass(frozen=True)
class _Moving:
    """One of ours with its event as Google has it now."""

    booking: OwnBooking
    event: ListedEvent
    here: Linked | None

    @property
    def same_times(self) -> bool:
        here, event = self.here, self.event
        return (
            here is not None
            and here.booked
            and not event.all_day
            and (here.starts_at, here.ends_at) == (event.start, event.end)
        )

    @property
    def stays(self) -> bool:
        link = None if self.here is None else self.here.link
        return self.same_times or (
            link is not None
            and link.version is not None
            and link.version == self.event.version
        )

    @property
    def cancelled_here(self) -> bool:
        return self.here is not None and not self.here.booked

    @property
    def too_long(self) -> bool:
        return self.event.all_day or self.event.end - self.event.start > _LONGEST


@dataclass(frozen=True)
class _Found:
    shown: SwitchList
    # Everything of ours the list was made with, the event ids asked by, and the Google
    # account that was read (None: none is connected).
    mine: _Mine
    event_ids: list[str]
    account: str | None
    moving: list[_Moving]
    # Cancelled here, and their events stand, as they were or changed.
    cancelled: list[_Moving]
    # Here already at Google's times, its event at another version than we knew.
    newer: list[_Moving]
    # Booked here, and deleted in Google.
    removed: list[Linked]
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
    found = await _read(scope, business_id, now, now, google, bookings, settings)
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
    give_up = clock() + settings.diary_switch_wait_seconds
    oldest = now - timedelta(minutes=settings.diary_switch_list_minutes)
    while True:
        async with scope() as session:
            await require_role(session, business_id, MANAGERS)
            if await read_mode(session, business_id) is Mode.OWN:
                return await read_settings(session, business_id)
            await _ready(session, business_id, now, settings)
            waiting = await bookings.in_progress(session, business_id)
        if not waiting:
            since = press.seen_at if oldest <= press.seen_at <= now else now
            found = await _read(
                scope, business_id, since, now, google, bookings, settings
            )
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
    settings: Settings,
) -> _Found:
    """The list from `since`, and what it was made of. A booking that was made while
    Google was read was not asked for: then it is all read again."""
    for _ in range(_READS):
        found = await _read_once(
            scope, business_id, since, now, google, bookings, settings
        )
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
    settings: Settings,
) -> _Found | None:
    since = since.astimezone(UTC)
    until = since + timedelta(days=settings.diary_switch_days)
    most = settings.diary_switch_events
    async with scope() as session:
        account = await google_account(session, business_id)
        mine = await _all_ours(session, business_id, since, [], bookings, account, most)
    calendar = await connected_google(scope, business_id, google)
    listed: list[ListedEvent] = []
    further: dict[str, ListedEvent | None] = {}
    if calendar is not None:
        asked = {
            row.booking.event_id: (row.booking.starts_at, row.booking.ends_at)
            for row in mine.ours
            if _in_google(row.booking)
        }
        try:
            async with asyncio.timeout(settings.diary_switch_read_seconds):
                listed = await calendar.list_events(since, until, keep=asked.keys())
                seen = {name for event in listed for name in names_of(event)}
                further = await events_by_id(
                    calendar, {e: at for e, at in asked.items() if e not in seen}
                )
        except ListTooLarge:
            raise SwitchRefused(SwitchReason.TOO_MANY) from None
        except (CalendarError, TimeoutError):
            raise SwitchRefused(SwitchReason.GOOGLE) from None
    event_ids = sorted({name for event in listed for name in names_of(event)})
    known = {*event_ids, *further}
    async with scope() as session:
        if await google_account(session, business_id) != account:
            return None
        mine = await _all_ours(
            session, business_id, since, event_ids, bookings, account, most
        )
        if calendar is not None and any(
            row.ahead and _in_google(row.booking) and row.booking.event_id not in known
            for row in mine.ours
        ):
            return None
        people = [p for p in await staff_rows(session, business_id, now) if p.is_active]
        kept = 0
        if calendar is None:
            kept = await session.scalar(
                text(f"select count(*) from public.diary_time_off {_EARLIER_BLOCKS}"),
                {"b": business_id, "since": since},
            )
    return _sort_out(
        since,
        until,
        mine,
        event_ids,
        account,
        listed,
        further,
        people,
        most=most,
        google_read=calendar is not None,
        blocks_kept=kept,
    )


def _in_google(row: OwnBooking) -> bool:
    return row.provider == GOOGLE_CAPABILITIES.provider


def names_of(event: ListedEvent) -> list[str]:
    """The ids a booking may know this event by. A booking's event that the owner made
    a series is listed as its instances, and the series has the booking's id."""
    return [
        event.event_id,
        *([] if event.series_id is None else [event.series_id]),
    ]


async def connected_google(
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


type Times = tuple[datetime, datetime]


async def events_by_id(
    calendar: GoogleCalendar, asked: Mapping[str, Times]
) -> dict[str, ListedEvent | None]:
    """These events, one by one, None for one that is gone; `asked` gives the times to
    show for one that became an all-day event. `read_event_state`, not `get_event`: it
    also answers for such a one. A whole series is its own first event, with its own id
    as `series_id`."""
    found: dict[str, ListedEvent | None] = {}
    event_ids = list(asked)
    for first in range(0, len(event_ids), _AT_ONCE):
        some = event_ids[first : first + _AT_ONCE]
        answers = await asyncio.gather(
            *(calendar.read_event_state(event_id) for event_id in some),
            return_exceptions=True,
        )
        for event_id, state in zip(some, answers, strict=True):
            if isinstance(state, BaseException):
                raise state
            found[event_id] = (
                None if state is None else _as_listed(state, asked[event_id])
            )
    return found


def _as_listed(state: EventState, otherwise: Times) -> ListedEvent:
    all_day = state.start is None or state.end is None
    start, end = state.start or otherwise[0], state.end or otherwise[1]
    return ListedEvent(
        state.event_id,
        start.astimezone(UTC),
        end.astimezone(UTC),
        all_day=all_day,
        series_id=state.event_id if state.recurring else None,
        version=state.version,
        created=state.created,
        updated=state.updated,
    )


async def _bookings(
    session: AsyncSession,
    business_id: uuid.UUID,
    since: datetime,
    event_ids: list[str],
    bookings: OwnBookings,
    most: int,
) -> list[OwnBooking]:
    rows = await bookings.ahead(
        session, business_id, since, event_ids=event_ids, limit=most + 1
    )
    if len(rows) > most:
        raise SwitchRefused(SwitchReason.TOO_MANY)
    return rows


async def _all_ours(
    session: AsyncSession,
    business_id: uuid.UUID,
    since: datetime,
    event_ids: list[str],
    bookings: OwnBookings,
    account: str | None,
    most: int,
) -> _Mine:
    """Her bookings that are not here and the appointments that are, ahead or named by
    `event_ids`, the events that Google just listed: one of ours among them is known by
    its id alone, whatever address the account had then."""
    rows = await _bookings(session, business_id, since, event_ids, bookings, most)
    booked = await ahead(session, business_id, since, account)
    here = {one.link.event_id: one for one in booked if one.link is not None}
    found = {one.id for one in here.values()}
    named = {*event_ids, *(row.event_id for row in rows)}
    old: set[str] = set()
    for one in await linked(session, business_id, named):
        assert one.link is not None
        event_id = one.link.event_id
        listed = event_id in event_ids and one.id not in found
        if one.link.last and (one.link.account == account or listed):
            here[event_id] = one
            found.add(one.id)
        else:
            old.add(event_id)
    return _Mine(
        [
            *(
                _Ours(row)
                for row in rows
                if row.event_id not in here and row.event_id not in old
            ),
            *(_Ours(_as_booking(event_id, one), one) for event_id, one in here.items()),
        ],
        old,
        [one for one in booked if one.elsewhere and one.id not in found],
    )


def _as_booking(event_id: str, one: Linked) -> OwnBooking:
    return OwnBooking(
        one.id,
        event_id,
        GOOGLE_CAPABILITIES.provider,
        one.service_id,
        one.service_name,
        one.starts_at,
        one.ends_at,
        one.customer_name,
        one.phone,
    )


def _sort_out(
    since: datetime,
    until: datetime,
    mine: _Mine,
    event_ids: list[str],
    account: str | None,
    listed: list[ListedEvent],
    further: Mapping[str, ListedEvent | None],
    people: list[StaffView],
    *,
    most: int,
    google_read: bool,
    blocks_kept: int,
) -> _Found:
    """Her bookings, and every other event by the key the owner decides on."""
    by_name: dict[str, ListedEvent] = {}
    for event in listed:  # earliest first: of a series, the next one
        for name in names_of(event):
            by_name.setdefault(name, event)
    moving: list[_Moving] = []
    removed: list[Linked] = []
    gone: list[SwitchAppointment] = []
    not_read = [_standing(one) for one in mine.elsewhere]
    for one in mine.ours:
        row, here = one.booking, one.here
        stands = here is not None and here.booked and here.ends_at > since
        its = by_name.get(row.event_id) or further.get(row.event_id)
        if its is not None:
            # Not one the owner moved into the past, unless it is ahead here.
            if its.end > since or stands:
                moving.append(_Moving(row, its, here))
        elif here is not None:
            its_link = here.link
            # A copy we took back ourselves was not deleted by the owner.
            known = (
                its_link is not None
                and its_link.version is not None
                and not its_link.given_up
            )
            if row.event_id in further and stands and known:
                removed.append(here)
        elif row.event_id in further:
            gone.append(_standing(row))
        else:
            not_read.append(_standing(row))
    if len(listed) + sum(event is not None for event in further.values()) > most:
        raise SwitchRefused(SwitchReason.TOO_MANY)
    taken = {m.event.event_id for m in moving}
    listed = [e for e in listed if mine.old.isdisjoint(names_of(e))]
    others: dict[str, list[ListedEvent]] = {}
    for event in listed:
        if event.event_id not in taken:
            others.setdefault(event.series_id or event.event_id, []).append(event)
    new = sorted(
        (m for m in moving if not m.stays and not m.cancelled_here),
        key=lambda m: (m.event.start, m.booking.id),
    )
    cancelled = sorted(
        (m for m in moving if m.cancelled_here),
        key=lambda m: (m.event.start, m.booking.id),
    )
    seen = [
        since.isoformat(),
        sorted((str(one.booking.id), one.booking.provider) for one in mine.ours),
        sorted(str(one.id) for one in mine.elsewhere),
        google_read,
        account,
        [str(m.booking.id) for m in new],
        [str(one.id) for one in removed],
        [str(m.booking.id) for m in cancelled],
        [_facts(event) for event in listed],
        sorted(_facts(event) for event in further.values() if event is not None),
    ]
    shown = SwitchList(
        seen_at=since,
        until=until,
        fingerprint=hashlib.sha256(json.dumps(seen).encode()).hexdigest(),
        google_read=google_read,
        appointments=[_appointment(m, people) for m in new],
        removed=[_standing(one, one.staff_id) for one in removed],
        cancelled_here=[_appointment(m, people) for m in cancelled],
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
        already_here=sum(m.here.booked for m in moving if m.stays and m.here),
        gone=gone,
        not_read=not_read,
        blocks_kept=blocks_kept,
    )
    newer = [
        m
        for m in moving
        if m.same_times
        and m.here is not None
        and m.here.link is not None
        and m.here.link.version != _version(m)
    ]
    return _Found(
        shown, mine, event_ids, account, new, cancelled, newer, removed, others
    )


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
        id=moving.booking.id,
        service_name=moving.booking.service_name,
        customer_name=moving.booking.customer_name,
        phone=moving.booking.phone,
        starts_at=moving.event.start,
        ends_at=moving.event.end,
        staff_id=staff_id,
        too_long=moving.too_long,
    )


def _standing(
    one: Linked | OwnBooking, staff_id: uuid.UUID | None = None
) -> SwitchAppointment:
    """One at the times we have, with no event to show."""
    return SwitchAppointment(
        id=one.id,
        service_name=one.service_name,
        customer_name=one.customer_name,
        phone=one.phone,
        starts_at=one.starts_at,
        ends_at=one.ends_at,
        staff_id=staff_id,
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
    account = await google_account(session, business_id)
    mine = await _all_ours(
        session,
        business_id,
        found.shown.seen_at,
        found.event_ids,
        bookings,
        account,
        settings.diary_switch_events,
    )
    if await bookings.in_progress(session, business_id) or (
        (found.account, found.mine) != (account, mine)
    ):
        raise _LookAgain
    back = {choice.id for choice in press.come_back}
    coming = [m for m in found.cancelled if m.booking.id in back]
    if len(coming) != len(back):
        raise SwitchRefused(SwitchReason.UNKNOWN_CHOICE)
    found = replace(found, moving=[*found.moving, *coming])
    chosen = _people_chosen(press, found, {p.id for p in people})
    await _refuse_same_hour(session, business_id, found, chosen)
    blocks = _blocks(press, found)
    if found.shown.google_read:
        await _write_blocks(session, business_id, found.shown.seen_at, blocks)
    await _write_appointments(session, business_id, found, chosen)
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
            "removed": len(found.removed),
            "come_back": len(coming),
            "blocks": len(blocks),
            "blocks_kept": found.shown.blocks_kept,
        },
    )
    return await read_settings(session, business_id)


def _people_chosen(
    press: SwitchPress, found: _Found, active: set[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """Who does each moving booking, by its id. Refuses what the owner has to fix."""
    choices = (*press.appointments, *press.come_back)
    chosen = {choice.id: choice.staff_id for choice in choices}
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
    found: _Found,
    chosen: Mapping[uuid.UUID, uuid.UUID],
) -> None:
    """Refuse two appointments at one time for one person, by name: the exclusion
    constraint would refuse the whole move without saying which."""
    moving, removed = found.moving, found.removed
    if not moving:
        return
    replaced = {m.here.id for m in moving if m.here is not None}
    replaced |= {one.id for one in removed}
    there = await booked_between(
        session,
        business_id,
        min(m.event.start for m in moving),
        max(m.event.end for m in moving),
    )
    # Person, start, end, the booking or None, the appointment or None.
    held = [
        (
            chosen[m.booking.id],
            m.event.start,
            m.event.end,
            m.booking.id if m.here is None else None,
            None if m.here is None else m.here.id,
        )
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
        text(f"delete from public.diary_time_off {_EARLIER_BLOCKS}"),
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
    found: _Found,
    chosen: Mapping[uuid.UUID, uuid.UUID],
) -> None:
    moving = found.moving

    def times(m: _Moving) -> dict[str, Any]:
        return {
            "b": business_id,
            "staff": chosen[m.booking.id],
            "start": m.event.start,
            "end": m.event.end,
        }

    back = [{**times(m), "id": m.here.id} for m in moving if m.here is not None]
    if back or found.removed:
        # Deleted in Google; and the others let go of their time first: two may have
        # changed places there.
        freed = [*(row["id"] for row in back), *(one.id for one in found.removed)]
        await session.execute(
            text(
                "update public.diary_appointments set status = 'cancelled', "
                "customer_change = null, updated_at = now() "
                "where business_id = :b and id = any(:ids)"
            ),
            {"b": business_id, "ids": freed},
        )
    if back:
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
    await link_moved(
        session,
        business_id,
        [
            (m.booking.event_id, request_key_of(m.booking.event_id), _version(m))
            for m in moving
            if m.here is None
        ],
        found.account,
    )
    await see(
        session,
        business_id,
        [
            (m.booking.event_id, _version(m))
            for m in (*moving, *found.newer)
            if m.here is not None
        ],
    )


def _version(moving: _Moving) -> str:
    return seen_version(moving.event)

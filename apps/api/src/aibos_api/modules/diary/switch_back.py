"""A salon goes back from our own diary to Google (T354 step 3, ADR-046, ADR-030).

`back_view` says what will happen and where it stands, at any time, so a closed page can
go on. `start_back` pauses the diary. `copy_next` brings one small batch of what is
ahead to Google; the page calls it until nothing is left. `switch_to_google` changes the
mode, only when Google was just read and has every appointment as it stands here.
`stay_here` ends the attempt. `leave_without_google` goes back with nothing copied, and
only where no working connection is: with one she would book in Google without knowing
what is only here. Google that is slow is still a working connection.

THE PAUSE (`diary_settings.paused_at`) is taken under the diary's write lock, and every
path that books or changes an appointment asks it under that lock
(`store.refuse_paused`, `customer._booking_here`). So a booking in the same instant
either came first and is in the list that is copied, or is refused. Its time is also the
attempt's name: each write here happens only while the pause is still the one the call
began with. She has no calendar meanwhile (`calendars.CalendarDirectory`).

WHAT GOOGLE HOLDS ALREADY. Nothing was deleted there when the salon came here, so an
appointment may have its old event (`copies.py`):
  - at the appointment's time: nothing is written, it counts as copied;
  - at another time, and nobody changed it there: it is moved to the time here, naming
    the version just read, and keeps its id, by which the customer's booking names it;
  - gone: a new event under a new id (Google does not take a deleted one's again);
  - changed there since: a conflict. It is never written over nor removed until the
    owner says so, of that very version.
An event of ours that no booked appointment ahead stands behind would block its hour in
Google. It is removed at the very end, after every copy was found there, and only if the
page names it: the owner saw it. Only events of our own links are ever touched.

TWO QUESTIONS, for two acts. May we MOVE it (`_untouched`)? Its version is the one we
last saw, or its time is the appointment's or the one its booking was made at: the title
is the owner's and stays. May we REMOVE it (`_removable`)? Only what nobody wrote on:
its version is the one we last saw, or, never read back, it was not changed since it was
made. Anything else is a conflict. A series or an all-day event is never ours for
either, and its version is never stored: of a series we only know that it is there.

ANOTHER GOOGLE ACCOUNT holds none of our copies, so each appointment is copied there
anew; links of the connected account alone count (`copies.py`). Whose account it is, is
read before the calendar is handed out and again after it (`_must_reach`).

WHAT DOES NOT GO TO GOOGLE: time off. The view counts what the salon wrote here
(`time_off`), so that the owner blocks it there.

NO COPY TWICE. The id is written down before Google is called: a booking's own where the
receptionist made it here (that id was never in Google), else one made from the
appointment and the attempt. An answer that was lost is looked up by that id, and a
second create names the same one, which Google refuses. Two tabs meet at the same link.

A COPY THAT WAS TAKEN BACK IS NEVER TRUSTED AGAIN. `stay_here` first ends the pause and
marks this attempt's links as given up, in one transaction, and only then asks Google to
remove the events. So a page that still copies, or finishes, is refused; and a later
attempt removes such an event and makes a new one, because a removal whose answer was
lost may still land.

NO TRANSACTION IS OPEN DURING A GOOGLE CALL. Each call, each appointment and each batch
is bounded, by the settings `diary_switch_*`; the lock order is the
diary's write lock and nothing after it. A failure of Google is a refusal or a named
appointment, never a changed mode."""

import asyncio
import contextlib
import uuid
from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.settings import Settings
from aibos_api.modules.audit.service import (
    AuditAction,
    AuditTarget,
    AuditValue,
    record,
)
from aibos_api.modules.diary.calendar_adapter import request_key_of
from aibos_api.modules.diary.copies import (
    KEPT,
    Link,
    Linked,
    ahead,
    forget,
    give_up,
    given_up,
    last_link,
    link,
    linked,
    see,
    seen_version,
    unsee,
)
from aibos_api.modules.diary.models import DiarySettings, Mode
from aibos_api.modules.diary.store import (
    MANAGERS,
    paused_since,
    read_mode,
    read_settings,
    take_write_lock,
)
from aibos_api.modules.diary.switch import (
    Scope,
    SwitchReason,
    SwitchRefused,
    Times,
    connected_google,
    events_by_id,
    names_of,
)
from aibos_api.modules.diary.switch_models import (
    BackAppointment,
    BackChoice,
    BackStay,
    BackStep,
    BackView,
    GoogleRead,
    Keep,
)
from aibos_api.modules.identity.businesses import require_role
from aibos_api.modules.integrations.calendar_list import ListedEvent, ListTooLarge
from aibos_api.modules.integrations.calendar_port import (
    CalendarCode,
    CalendarError,
    event_id_from_key,
    untouched_since_made,
)
from aibos_api.modules.integrations.connections import (
    GoogleCalendars,
    connection_status,
    google_account,
)
from aibos_api.modules.integrations.google_calendar import GoogleCalendar
from aibos_api.modules.integrations.own_bookings import OwnBooking, OwnBookings

__all__ = [
    "back_view",
    "copy_next",
    "leave_without_google",
    "start_back",
    "stay_here",
    "switch_to_google",
]

_TRIES = 5  # a lost answer, an id that cannot be used again, a change in between
_AT_ONCE = 5
# What an answer that is not known may be: the event is read before anything else.
_UNKNOWN = (CalendarCode.TIMEOUT, CalendarCode.UNAVAILABLE)
_NEVER = datetime.max.replace(tzinfo=UTC)


class _Over(Exception):
    """The pause this call began with has ended."""


@dataclass(frozen=True)
class _Way:
    """One call's part of an attempt."""

    scope: Scope
    business_id: uuid.UUID
    calendar: GoogleCalendar
    bookings: OwnBookings
    settings: Settings
    paused_at: datetime
    account: str


@dataclass(frozen=True)
class _Seen:
    """The appointments ahead, the other links whose events Google lists, every event
    asked about, and the times at which bookings in Google were made."""

    rows: list[Linked]
    others: list[Linked]
    events: Mapping[str, ListedEvent | None]
    made_at: Mapping[str, Times]


@dataclass
class _Plan:
    there: list[tuple[Linked, ListedEvent]] = field(default_factory=list)
    add: list[Linked] = field(default_factory=list)
    move: list[tuple[Linked, ListedEvent]] = field(default_factory=list)
    remove: list[tuple[Linked, ListedEvent]] = field(default_factory=list)
    conflicts: list[tuple[Linked, ListedEvent]] = field(default_factory=list)
    # A conflict where the owner keeps Google's word.
    kept: list[tuple[Linked, ListedEvent]] = field(default_factory=list)


# --- what stands where ---


async def back_view(
    scope: Scope,
    business_id: uuid.UUID,
    now: datetime,
    *,
    google: GoogleCalendars | None,
    bookings: OwnBookings,
    settings: Settings,
) -> BackView:
    """What will happen, or how far it is. Writes nothing. Google that cannot be read is
    said in the view, not raised. Raises `SwitchRefused` (`already_google`) and the
    `AppError` of the role."""
    async with scope() as session:
        await _own(session, business_id)
        paused_at = await paused_since(session, business_id)
        account = await google_account(session, business_id)
        rows = await ahead(session, business_id, now, account)
    how, seen = GoogleRead.NONE, None
    try:
        calendar = await connected_google(scope, business_id, google)
        if calendar is not None:
            seen = await _look(
                scope, business_id, now, rows, calendar, bookings, settings
            )
            how = GoogleRead.READ
    except SwitchRefused:
        how = GoogleRead.UNREADABLE
    async with scope() as session:  # after Google: the look may find it has expired
        beside = await _beside(session, business_id, now)
    if seen is not None:
        return _view(paused_at, _plan(seen, (), settings), len(rows), beside)
    return BackView(
        paused_at=paused_at,
        google=how,
        total=len(rows),
        copied=sum(_copied(row, paused_at) for row in rows),
        to_add=0,
        to_move=0,
        removals=[],
        conflicts=[],
        time_off=beside.time_off,
        can_leave=beside.can_leave,
    )


@dataclass(frozen=True)
class _Beside:
    """What the view says that is not about the appointments."""

    time_off: int
    can_leave: bool


async def _beside(
    session: AsyncSession, business_id: uuid.UUID, now: datetime
) -> _Beside:
    time_off = await session.scalar(
        text(
            "select count(*) from public.diary_time_off "
            "where business_id = :b and event_id is null and ends_at > :now"
        ),
        {"b": business_id, "now": now},
    )
    return _Beside(time_off, await _may_leave(session, business_id))


async def _may_leave(session: AsyncSession, business_id: uuid.UUID) -> bool:
    return await connection_status(session, business_id) != "connected"


def _view(
    paused_at: datetime | None, plan: _Plan, total: int, beside: _Beside
) -> BackView:
    return BackView(
        paused_at=paused_at,
        google=GoogleRead.READ,
        total=total,
        copied=len(plan.there),
        to_add=len(plan.add),
        to_move=len(plan.move),
        removals=[_shown(one, event) for one, event in plan.remove],
        conflicts=[_shown(one, event) for one, event in plan.conflicts],
        time_off=beside.time_off,
        can_leave=beside.can_leave,
    )


def _shown(one: Linked, event: ListedEvent | None = None) -> BackAppointment:
    shown = BackAppointment(
        appointment_id=one.id,
        service_name=one.service_name,
        customer_name=one.customer_name,
        person=one.person,
        starts_at=one.starts_at,
        ends_at=one.ends_at,
        booked=one.booked,
    )
    if one.link is None or event is None:
        return shown
    return shown.model_copy(
        update={
            "event_id": one.link.event_id,
            "google_starts_at": event.start,
            "google_ends_at": event.end,
            "google_all_day": event.all_day,
            "google_series": event.series_id is not None,
            "version": event.version or None,
        }
    )


async def _own(session: AsyncSession, business_id: uuid.UUID) -> None:
    await require_role(session, business_id, MANAGERS)
    if await read_mode(session, business_id) is not Mode.OWN:
        raise SwitchRefused(SwitchReason.ALREADY_GOOGLE)


async def _paused(session: AsyncSession, business_id: uuid.UUID) -> datetime:
    await _own(session, business_id)
    paused_at = await paused_since(session, business_id)
    if paused_at is None:
        raise SwitchRefused(SwitchReason.NOT_PAUSED)
    return paused_at


async def _still_going(
    session: AsyncSession,
    business_id: uuid.UUID,
    paused_at: datetime,
    account: str | None,
) -> DiarySettings | None:
    """Take the write lock and ask whether the attempt that began at `paused_at` goes
    on, with the account it began with. The settings when another page finished it;
    raises when it ended otherwise."""
    await require_role(session, business_id, MANAGERS)
    await take_write_lock(session, business_id)
    if await read_mode(session, business_id) is Mode.GOOGLE:
        return await read_settings(session, business_id)
    if await paused_since(session, business_id) != paused_at:
        raise SwitchRefused(SwitchReason.NOT_PAUSED)
    if await google_account(session, business_id) != account:
        raise SwitchRefused(SwitchReason.GOOGLE)
    return None


async def _must_reach(
    scope: Scope,
    business_id: uuid.UUID,
    google: GoogleCalendars | None,
    account: str | None,
) -> GoogleCalendar:
    """The connected calendar, of `account`: its links are the ones the caller read."""
    calendar = await connected_google(scope, business_id, google)
    if calendar is None:
        raise SwitchRefused(SwitchReason.NO_GOOGLE)
    async with scope() as session:
        if await google_account(session, business_id) != account:
            raise SwitchRefused(SwitchReason.GOOGLE)  # connected in this moment
    return calendar


def _copied(row: Linked, paused_at: datetime | None) -> bool:
    """Was it read back from Google during this pause?"""
    return (
        paused_at is not None
        and row.link is not None
        and not row.link.given_up
        and row.link.version is not None
        and row.link.seen_at >= paused_at
    )


async def _look(
    scope: Scope,
    business_id: uuid.UUID,
    now: datetime,
    rows: list[Linked],
    calendar: GoogleCalendar,
    bookings: OwnBookings,
    settings: Settings,
) -> _Seen:
    """Google's state now of every event of ours that matters."""
    asked = {
        row.link.event_id: (row.starts_at, row.ends_at)
        for row in rows
        if row.link is not None
    }
    mine = set(asked)
    try:
        async with asyncio.timeout(settings.diary_switch_read_seconds):
            listed: dict[str, ListedEvent] = {}
            until = now + timedelta(days=settings.diary_switch_days)
            for event in await _all_events(calendar, now, until, asked):
                for name in names_of(event):
                    listed.setdefault(name, event)
            async with scope() as session:
                others = [
                    one
                    for one in await linked(session, business_id, listed.keys())
                    if one.link is not None and one.link.event_id not in mine
                ]
                made = await bookings.ahead(
                    session,
                    business_id,
                    _NEVER,  # only those named
                    event_ids=listed.keys(),
                    limit=len(listed) + 1,
                )
            asked |= {
                one.link.event_id: (one.starts_at, one.ends_at)
                for one in others
                if one.link is not None
            }
            # One time of a series says neither the series' version nor its start.
            events: dict[str, ListedEvent | None] = {
                name: event
                for name, event in listed.items()
                if name in asked and event.series_id is None
            }
            events |= await events_by_id(
                calendar, {e: at for e, at in asked.items() if e not in events}
            )
    except (CalendarError, ListTooLarge, TimeoutError):
        raise SwitchRefused(SwitchReason.GOOGLE) from None
    return _Seen(rows, others, events, _made_at(made))


async def _all_events(
    calendar: GoogleCalendar, start: datetime, end: datetime, keep: Collection[str]
) -> list[ListedEvent]:
    """`list_events` in halves while there are too many: a salon that grew here past
    what one list holds must still be able to go back."""
    try:
        return await calendar.list_events(start, end, keep=keep)
    except ListTooLarge:
        if end - start <= timedelta(days=1):
            raise
    middle = start + (end - start) / 2
    return [
        *await _all_events(calendar, start, middle, keep),
        *await _all_events(calendar, middle, end, keep),
    ]


def _made_at(made: Sequence[OwnBooking]) -> dict[str, Times]:
    return {row.event_id: (row.starts_at, row.ends_at) for row in made}


def _stands(one: Linked, event: ListedEvent) -> bool:
    return not event.all_day and (event.start, event.end) == (
        one.starts_at,
        one.ends_at,
    )


def _untouched(one: Linked, event: ListedEvent, made_at: Mapping[str, Times]) -> bool:
    """Is the event ours to move (the module docstring)? `one.link` is its."""
    assert one.link is not None
    if event.all_day or event.series_id is not None:
        return False
    if one.link.version is not None and one.link.version == event.version:
        return True
    return _stands(one, event) or (event.start, event.end) == made_at.get(
        one.link.event_id
    )


def _removable(one: Linked, event: ListedEvent, settings: Settings) -> bool:
    """Did nobody write on the event (the module docstring)? `one.link` is its."""
    assert one.link is not None
    if event.all_day or event.series_id is not None or not event.version:
        return False
    if one.link.version is not None:
        return one.link.version == event.version
    # So soon after it was made, its last change is still our own create.
    soon = timedelta(seconds=settings.calendar_reconcile_touch_tolerance_seconds)
    return _stands(one, event) and untouched_since_made(
        event.created, event.updated, soon
    )


def _may_vanish(one: Linked, event: ListedEvent, settings: Settings) -> bool:
    """Could a removal that was asked for before still reach this event? It names a
    version, so not once the owner changed the event."""
    assert one.link is not None
    return one.link.given_up and _removable(one, event, settings)


def _plan(seen: _Seen, choices: Sequence[BackChoice], settings: Settings) -> _Plan:
    plan = _Plan()
    for row in seen.rows:
        event = None if row.link is None else seen.events.get(row.link.event_id)
        if row.link is None or event is None:
            plan.add.append(row)
            continue
        untouched = _untouched(row, event, seen.made_at)
        if _may_vanish(row, event, settings):
            plan.add.append(row)
        elif _stands(row, event):
            plan.there.append((row, event))
        elif untouched:
            plan.move.append((row, event))
        elif _said(choices, event, row.link) is Keep.OURS:
            if event.series_id is None:
                plan.move.append((row, event))
            else:  # an event of its own, beside the series
                plan.add.append(row)
        elif _said(choices, event, row.link) is Keep.GOOGLE:
            plan.kept.append((row, event))
        else:
            plan.conflicts.append((row, event))
    for one in seen.others:
        assert one.link is not None
        event = seen.events.get(one.link.event_id)
        if event is None:
            continue
        said = _said(choices, event, one.link)
        series = event.series_id is not None
        if _removable(one, event, settings) or (said is Keep.OURS and not series):
            plan.remove.append((one, event))
        elif said is not None:
            plan.kept.append((one, event))
        else:
            plan.conflicts.append((one, event))
    return plan


def _said(choices: Sequence[BackChoice], event: ListedEvent, its: Link) -> Keep | None:
    """The owner's word on this event, if it is about the version that stands now."""
    for choice in choices:
        if (choice.event_id, choice.version) == (its.event_id, event.version):
            return choice.keep
    return None


# --- the pause ---


async def start_back(
    scope: Scope,
    business_id: uuid.UUID,
    now: datetime,
    *,
    google: GoogleCalendars | None,
    bookings: OwnBookings,
    settings: Settings,
) -> BackView:
    """Pause the diary. Refused where Google cannot be read: nothing could be copied.
    Pressed again: where it stands, nothing written."""

    async def view_now() -> BackView:
        return await back_view(
            scope, business_id, now, google=google, bookings=bookings, settings=settings
        )

    view = await view_now()
    if view.paused_at is not None:
        return view
    if view.google is GoogleRead.NONE:
        raise SwitchRefused(SwitchReason.NO_GOOGLE)
    if view.google is GoogleRead.UNREADABLE:
        raise SwitchRefused(SwitchReason.GOOGLE)
    async with scope() as session:
        await require_role(session, business_id, MANAGERS)
        await take_write_lock(session, business_id)
        await _own(session, business_id)
        if await paused_since(session, business_id) is None:
            await session.execute(
                text(
                    "update public.diary_settings set paused_at = clock_timestamp(), "
                    "updated_at = now() where business_id = :b"
                ),
                {"b": business_id},
            )
            account = await google_account(session, business_id)
            rows = await ahead(session, business_id, now, account)
            await _audit(
                session,
                business_id,
                AuditAction.DIARY_COPY_STARTED,
                {"appointments": len(rows)},
            )
    # Read again: a booking may have come first.
    return await view_now()


# --- the copy ---


async def copy_next(
    scope: Scope,
    business_id: uuid.UUID,
    now: datetime,
    *,
    google: GoogleCalendars | None,
    bookings: OwnBookings,
    settings: Settings,
    after: uuid.UUID | None = None,
    choices: Sequence[BackChoice] = (),
) -> BackStep:
    """Bring the next few appointments to Google that were not read back there in this
    pause, from `after` on (the last batch's). One that fails is named and the others go
    on. Safe to call twice and from two pages at once."""
    async with scope() as session:
        paused_at = await _paused(session, business_id)
        account = await google_account(session, business_id)
        rows = await ahead(session, business_id, now, account)
        without = [row for row in rows if row.link is None]
        hers: dict[uuid.UUID, str] = {}
        if without:
            since = min(row.created_at for row in without)
            made_here = await bookings.made_in_diary(session, business_id, since)
            hers = {request_key_of(event_id): event_id for event_id in made_here}
        event_ids = [row.link.event_id for row in rows if row.link is not None]
        made = await bookings.ahead(
            session, business_id, _NEVER, event_ids=event_ids, limit=len(rows) + 1
        )
    calendar = await _must_reach(scope, business_id, google, account)
    assert account is not None  # it is the calendar's
    way = _Way(scope, business_id, calendar, bookings, settings, paused_at, account)
    copied = sum(_copied(row, paused_at) for row in rows)
    ids = [row.id for row in rows]
    rest = rows[ids.index(after) + 1 :] if after in ids else rows
    todo = [row for row in rest if not _copied(row, paused_at)]
    clock = asyncio.get_running_loop().time
    stop = clock() + settings.diary_switch_copy_seconds
    failed: list[BackAppointment] = []
    conflicts: list[BackAppointment] = []
    done = 0
    for row in todo[: settings.diary_switch_batch]:
        if done and clock() >= stop:
            break
        done += 1
        try:
            async with asyncio.timeout(settings.diary_switch_item_seconds):
                left = await _copy(
                    way, row, hers.get(row.request_key), _made_at(made), choices
                )
        except _Over:
            raise SwitchRefused(SwitchReason.NOT_PAUSED) from None
        except (CalendarError, TimeoutError):
            failed.append(_shown(row))
        else:
            if left is None:
                copied += 1
            else:
                conflicts.append(_shown(*left))
    return BackStep(
        after=todo[done - 1].id if done < len(todo) else None,
        total=len(rows),
        copied=copied,
        failed=failed,
        conflicts=conflicts,
    )


async def _copy(
    way: _Way,
    row: Linked,
    hers: str | None,
    made_at: Mapping[str, Times],
    choices: Sequence[BackChoice],
) -> tuple[Linked, ListedEvent] | None:
    """Bring one appointment to Google and read it back there. Returns the conflict that
    stops it, None when it is there. Each round looks at the event first and then does
    one thing, so an answer that was lost is found by the next look."""
    if row.link is None and hers is None and row.just_booked:
        # Her own row, which names the event, is being written: a moment later.
        raise CalendarError(CalendarCode.UNAVAILABLE)
    its = await _link(way, row, hers)
    used = made = False  # the id was refused as used; an event was made under it
    for _ in range(_TRIES):
        one = replace(row, link=its)
        event = await _event(way, one)
        if event is None:
            if made:  # made, and not there to read: say nothing of it
                break
            if used or its.version is not None or its.given_up:
                its, used = await _link(way, row, hers, instead_of=its), False
                continue
            try:
                await _create(way, row, its)
                made = True
            except CalendarError as error:
                used = error.code is CalendarCode.DUPLICATE_ID
                if not used and error.code not in _UNKNOWN:
                    raise
            continue
        untouched = _untouched(one, event, made_at)
        if _may_vanish(one, event, way.settings):
            with contextlib.suppress(_Changed):
                await _remove(way.calendar, its.event_id, event.version, way.settings)
                its = await _link(way, row, hers, instead_of=its)
            continue
        if _stands(row, event):
            await _confirm(way, its, event)
            return None
        if not untouched and _said(choices, event, its) is not Keep.OURS:
            return one, event
        if event.series_id is not None:
            its = await _link(way, row, hers, instead_of=its)
            continue
        try:
            async with _call(way.settings):
                await way.calendar.move_event(
                    its.event_id,
                    start=row.starts_at,
                    end=row.ends_at,
                    version=event.version,
                )
        except CalendarError as error:
            again = (*_UNKNOWN, CalendarCode.CHANGED, CalendarCode.NOT_FOUND)
            if error.code not in again:
                raise
    raise CalendarError(CalendarCode.UNAVAILABLE)


@contextlib.asynccontextmanager
async def _call(settings: Settings) -> AsyncIterator[None]:
    """One call of Google, bounded; no answer in time is a result not known."""
    try:
        async with asyncio.timeout(settings.diary_switch_call_seconds):
            yield
    except TimeoutError:
        raise CalendarError(CalendarCode.TIMEOUT) from None


async def _event(way: _Way, one: Linked) -> ListedEvent | None:
    assert one.link is not None
    event_id = one.link.event_id
    async with _call(way.settings):
        found = await events_by_id(
            way.calendar, {event_id: (one.starts_at, one.ends_at)}
        )
    return found[event_id]


async def _create(way: _Way, row: Linked, its: Link) -> None:
    title, description = way.bookings.event_text(
        row.service_name, row.customer_name, row.phone, row.person
    )
    async with _call(way.settings):
        await way.calendar.create_event(
            event_id=its.event_id,
            start=row.starts_at,
            end=row.ends_at,
            summary=title,
            description=description,
        )


class _Changed(Exception):
    """The event is no longer at the version named: nothing was removed."""


async def _remove(
    calendar: GoogleCalendar, event_id: str, version: str, settings: Settings
) -> None:
    """Gone after this, whoever removed it."""
    try:
        async with _call(settings):
            await calendar.delete_event(event_id, version=version)
    except CalendarError as error:
        if error.code is CalendarCode.CHANGED:
            raise _Changed from None
        raise


async def _link(
    way: _Way, row: Linked, hers: str | None, *, instead_of: Link | None = None
) -> Link:
    """The link to copy under: the last one, or a new one when there is none or it is
    `instead_of`. Written down and committed before Google is asked."""
    async with way.scope() as session:
        await take_write_lock(session, way.business_id)
        if await paused_since(session, way.business_id) != way.paused_at:
            raise _Over
        if await google_account(session, way.business_id) != way.account:
            raise CalendarError(CalendarCode.UNAVAILABLE)  # connected to another since
        last = await last_link(session, way.business_id, row.id, way.account)
        if last is not None and (
            instead_of is None or last.event_id != instead_of.event_id
        ):
            return last  # another page's too
        event_id = None if last is not None else hers
        if event_id is None or await linked(session, way.business_id, [event_id]):
            before = "" if last is None else last.event_id
            event_id = event_id_from_key(
                f"diary_copy|{row.id}|{way.paused_at.isoformat()}|{way.account}|"
                f"{before}"
            )
        await link(session, way.business_id, row.id, event_id, way.account)
        made = await last_link(session, way.business_id, row.id, way.account)
        assert made is not None
        return made


async def _confirm(way: _Way, its: Link, event: ListedEvent) -> None:
    """Google has it. Where the owner chose to stay meanwhile, this copy is one that
    `stay_here` could not see yet: it is taken back here."""
    async with way.scope() as session:
        await take_write_lock(session, way.business_id)
        if await paused_since(session, way.business_id) == way.paused_at:
            await see(session, way.business_id, [(its.event_id, seen_version(event))])
            return
        found = await linked(session, way.business_id, [its.event_id])
    if any(_may_vanish(one, event, way.settings) for one in found):
        with contextlib.suppress(CalendarError, _Changed):
            await _remove(way.calendar, its.event_id, event.version, way.settings)
            async with way.scope() as session:
                await forget(session, way.business_id, [its.event_id])
    raise _Over


# --- the end, one of three ---


async def switch_to_google(
    scope: Scope,
    business_id: uuid.UUID,
    now: datetime,
    *,
    google: GoogleCalendars | None,
    bookings: OwnBookings,
    settings: Settings,
    choices: Sequence[BackChoice] = (),
    removals: Collection[str] = (),
) -> DiarySettings | BackView:
    """Book in Google from now on: the settings then, or the view when something is
    still missing there, or would be removed there and is not among `removals`, the
    events the owner was shown; then the mode is as it was. Google is read now; what was
    read back before does not count. Pressed again after it changed: the settings."""
    async with scope() as session:
        await require_role(session, business_id, MANAGERS)
        if await read_mode(session, business_id) is Mode.GOOGLE:
            return await read_settings(session, business_id)
        paused_at = await _paused(session, business_id)
        account = await google_account(session, business_id)
        rows = await ahead(session, business_id, now, account)
    calendar = await _must_reach(scope, business_id, google, account)
    seen = await _look(scope, business_id, now, rows, calendar, bookings, settings)
    plan = _plan(seen, choices, settings)
    missing = [*plan.add, *(one for one, _ in (*plan.move, *plan.conflicts))]
    if missing:
        lost = [
            one.link.event_id
            for one in missing
            if one.link is not None and _copied(one, paused_at)
        ]
        async with scope() as session:
            done = await _still_going(session, business_id, paused_at, account)
            if done is not None:
                return done
            await unsee(session, business_id, lost)  # so that it is copied again
            beside = await _beside(session, business_id, now)
        return _view(paused_at, plan, len(rows), beside)
    # "Ours" on a conflict was said of an event the owner saw.
    named = {*removals, *(c.event_id for c in choices if c.keep is Keep.OURS)}
    if any(event.event_id not in named for _, event in plan.remove):
        async with scope() as session:
            done = await _still_going(session, business_id, paused_at, account)
            if done is not None:
                return done
            beside = await _beside(session, business_id, now)
        return _view(paused_at, plan, len(rows), beside)
    # Everything is there. Now, and only now, what is cancelled here leaves Google.
    try:
        async with asyncio.timeout(settings.diary_switch_read_seconds):
            for first in range(0, len(plan.remove), _AT_ONCE):
                async with scope() as session:  # nothing goes for an attempt that ended
                    done = await _still_going(session, business_id, paused_at, account)
                if done is not None:
                    return done
                answers = await asyncio.gather(
                    *(
                        _remove(calendar, event.event_id, event.version, settings)
                        for _, event in plan.remove[first : first + _AT_ONCE]
                    ),
                    return_exceptions=True,
                )
                for answer in answers:
                    if isinstance(answer, BaseException):
                        raise answer
    except _Changed:  # in this moment: shown as it is now
        return await back_view(
            scope,
            business_id,
            now,
            google=google,
            bookings=bookings,
            settings=settings,
        )
    except (CalendarError, TimeoutError):
        raise SwitchRefused(SwitchReason.GOOGLE) from None
    async with scope() as session:
        done = await _still_going(session, business_id, paused_at, account)
        if done is not None:
            return done
        await see(
            session,
            business_id,
            [
                *((event.event_id, seen_version(event)) for _, event in plan.there),
                *((event.event_id, KEPT) for _, event in plan.kept),
            ],
        )
        return await _to_google(
            session,
            business_id,
            {
                "appointments": len(plan.there),
                "removed": len(plan.remove),
                "kept": len(plan.kept),
            },
        )


async def _to_google(
    session: AsyncSession, business_id: uuid.UUID, counts: Mapping[str, int]
) -> DiarySettings:
    await session.execute(
        text(
            "update public.diary_settings set mode = 'google', paused_at = null, "
            "updated_at = now() where business_id = :b"
        ),
        {"b": business_id},
    )
    await _audit(
        session,
        business_id,
        AuditAction.DIARY_MODE_CHANGED,
        {"mode": Mode.GOOGLE.value, "copied": bool(counts), **counts},
    )
    return await read_settings(session, business_id)


async def _audit(
    session: AsyncSession,
    business_id: uuid.UUID,
    action: AuditAction,
    payload: Mapping[str, AuditValue],
) -> None:
    await record(
        session,
        business_id=business_id,
        action=action,
        target_type=AuditTarget.BUSINESS,
        target_id=business_id,
        payload=payload,
    )


async def leave_without_google(
    scope: Scope, business_id: uuid.UUID, *, confirmed: bool
) -> DiarySettings:
    """Back to Google with nothing copied, paused or not, after the owner's own
    confirmation. Whatever was copied already stays there: it is right. Refused while a
    working connection is there, whether or not Google answers now."""
    async with scope() as session:
        await require_role(session, business_id, MANAGERS)
        await take_write_lock(session, business_id)
        if await read_mode(session, business_id) is Mode.GOOGLE:
            return await read_settings(session, business_id)
        if not confirmed:
            raise SwitchRefused(SwitchReason.NOT_CONFIRMED)
        if not await _may_leave(session, business_id):
            raise SwitchRefused(SwitchReason.GOOGLE_CONNECTED)
        return await _to_google(session, business_id, {})


async def stay_here(
    scope: Scope,
    business_id: uuid.UUID,
    *,
    google: GoogleCalendars | None,
    settings: Settings,
) -> BackStay:
    """End the attempt: the diary takes bookings again at once, whatever Google says.
    Then the copies this attempt made are removed from Google, each only if nobody wrote
    on it; events that were moved in place stay, they say what the diary says. What is
    not gone is named. Called again, it tries what was left."""
    async with scope() as session:
        await require_role(session, business_id, MANAGERS)
        await take_write_lock(session, business_id)
        await _own(session, business_id)
        paused_at = await paused_since(session, business_id)
        if paused_at is not None:
            await give_up(session, business_id, paused_at)
            await session.execute(
                text(
                    "update public.diary_settings set paused_at = null, "
                    "updated_at = now() where business_id = :b"
                ),
                {"b": business_id},
            )
        account = await google_account(session, business_id)
        back = await given_up(session, business_id)
        if paused_at is not None:
            await _audit(
                session,
                business_id,
                AuditAction.DIARY_COPY_STOPPED,
                {"copies": len(back)},
            )
    left = {one.link.event_id: one for one in back if one.link is not None}
    edited: list[Linked] = []
    unknown: list[Linked] = []
    gone: list[str] = []
    try:
        calendar = await _must_reach(scope, business_id, google, account)
    except SwitchRefused:
        calendar = None
    if calendar is not None:
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(settings.diary_switch_read_seconds):
                every = [
                    (event_id, one)
                    for event_id, one in left.items()
                    if one.link is not None and one.link.account == account
                ]
                for first in range(0, len(every), _AT_ONCE):
                    some = every[first : first + _AT_ONCE]
                    answers = await asyncio.gather(
                        *(_take_back(calendar, one, settings) for _, one in some),
                        return_exceptions=True,
                    )
                    for (event_id, one), answer in zip(some, answers, strict=True):
                        if isinstance(answer, CalendarError):
                            continue  # not known: it is left
                        if isinstance(answer, _Changed):
                            edited.append(one)
                        elif isinstance(answer, BaseException):
                            raise answer
                        elif answer:
                            gone.append(event_id)
                        elif one.link is not None and not one.link.settled:
                            unknown.append(one)
                        del left[event_id]
    async with scope() as session:
        if await google_account(session, business_id) == account:
            await forget(session, business_id, gone)
    return BackStay(
        left=[_shown(one) for one in left.values()],
        edited=[_shown(one) for one in edited],
        unknown=[_shown(one) for one in unknown],
    )


async def _take_back(calendar: GoogleCalendar, one: Linked, settings: Settings) -> bool:
    """Remove a copy of ours. False: it is not there, and was never read back, so a
    create may still land: its link stays. Raises `_Changed` and `CalendarError`."""
    assert one.link is not None
    event_id, version = one.link.event_id, one.link.version
    if version == KEPT:  # the owner made it a series: not ours to remove
        raise _Changed
    if version is None:
        async with _call(settings):
            found = await events_by_id(
                calendar, {event_id: (one.starts_at, one.ends_at)}
            )
        event = found[event_id]
        if event is None:
            return False
        if not _removable(one, event, settings):
            raise _Changed
        version = event.version
    await _remove(calendar, event_id, version, settings)
    return True

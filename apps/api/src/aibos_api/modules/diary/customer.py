"""What a customer's booking, move and cancellation ask of the diary (T352, T353,
ADR-046): which times each person has, the appointment a yes makes, and the changes a
yes makes to it. Code decides; the model only names what it wants.

Who may. The worker is no user: it passes `as_job=True` and Row-Level Security holds
it to its own business's rows: to reading, to adding appointments, and to changing one
the receptionist booked that is still booked and ahead. A member (the playground)
passes nothing: the desk's roles are checked here, and the policies say the same.

WHOSE APPOINTMENT IS NOT DECIDED HERE. An appointment is named by the request key its
booking made: the caller hands only the keys of the chat's own contact (T353, point 1).

What is the published version's. The treatment's length, its name and the zone it was
published in come with the call (`Treatment`): an unpublished edit of the Brain never
reaches a customer. A move keeps the appointment's own length. Staff, hours, time off,
appointments and the booking rules are read as they are now.

Every write is made under the business's write lock and checks everything again there.
It returns inside the caller's transaction: nobody is told "booked", "moved" or
"cancelled" before that transaction commits. A booking or a move also ends the waiting
request it answers (T394, `waitlist_end.py`), in that transaction, and only where the
channel itself gave the appointment's number: a typed one may be somebody else's, whose
request it must not end. A refusal is
`DiaryRefused`, a code and nothing of the customer's."""

import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.audit.service import AuditAction
from aibos_api.modules.diary.appointments import (
    audit_appointment,
    customer_bounds,
    find_appointment,
    insert_appointment,
    people_starts,
    write_appointment,
)
from aibos_api.modules.diary.models import (
    AppointmentStatus,
    AppointmentView,
    Approval,
    CustomerBooking,
    CustomerChange,
    DiarySettings,
    Mode,
    StaffView,
)
from aibos_api.modules.diary.staff import staff_rows
from aibos_api.modules.diary.store import (
    APPOINTMENT_COLUMNS,
    DESK,
    MEMBERS,
    busy_between,
    paused_since,
    read_services,
    read_settings,
    take_write_lock,
)
from aibos_api.modules.diary.waitlist_end import end_requests
from aibos_api.modules.identity.businesses import (
    business_zone,
    read_time_zone,
    require_role,
)
from aibos_api.modules.integrations.availability import MAX_RANGE_DAYS

__all__ = [
    "DiaryRefused",
    "Look",
    "PersonTimes",
    "Refusal",
    "Standing",
    "Treatment",
    "Upcoming",
    "appointment_by_key",
    "customer_book",
    "customer_cancel",
    "customer_look",
    "customer_move",
    "customer_rules",
    "customer_team",
    "customer_upcoming",
]


class Refusal(StrEnum):
    # The business does not book in our diary, or not now: a copy back to Google (T354).
    DIARY_OFF = "diary_off"
    # The salon approves this booking itself (`always`, or a first visit).
    APPROVAL_NEEDED = "approval_needed"
    # Deleted from the Brain, no published length, or nobody active does it.
    NOT_BOOKABLE = "service_not_bookable"
    TIME_ZONE = "time_zone_differs"  # the published and the live zone differ
    TAKEN = "time_taken"  # another appointment of this person is there, gap included
    # This person has no such customer start now: the person or a booking rule.
    NOT_FREE = "time_not_free"
    # No appointment of this key that the receptionist booked: one answer for all.
    NOT_CHANGEABLE = "not_changeable"
    TOO_LATE = "too_late"  # past the salon's limit before the start
    # Not booked any more, or not at the time and person the summary showed.
    CHANGED = "appointment_changed"


class DiaryRefused(Exception):
    """Nothing was written. The message is the code."""

    def __init__(self, reason: Refusal) -> None:
        super().__init__(reason.value)
        self.reason = reason


@dataclass(frozen=True)
class Treatment:
    """The treatment as the chat's pinned version has it."""

    service_id: uuid.UUID
    name: str
    duration_minutes: int | None
    time_zone: str


@dataclass(frozen=True)
class Standing:
    """The person and time of an appointment as the summary showed them."""

    staff_id: uuid.UUID
    starts_at: datetime


@dataclass(frozen=True)
class KeptAppointment:
    """What is asked of an appointment whoever it is for."""

    staff_id: uuid.UUID
    starts_at: datetime
    ends_at: datetime
    booked: bool
    customer_change: str | None


@dataclass(frozen=True)
class Upcoming:
    """A booked appointment that is still ahead, at its time now. `changeable`: the
    customer may move or cancel it here (the receptionist booked it, the salon books in
    the diary and its limit has not passed)."""

    request_key: uuid.UUID
    service_id: uuid.UUID
    service_name: str
    staff_id: uuid.UUID
    person_name: str
    starts_at: datetime
    ends_at: datetime
    changeable: bool


@dataclass(frozen=True)
class PersonTimes:
    """One active person who does the treatment. `starts` are in the business's zone,
    earliest first, and may be none. `booked` counts their booked appointments per
    local day asked about; a day with none is absent."""

    staff_id: uuid.UUID
    name: str
    starts: list[datetime]
    booked: Mapping[date, int]


@dataclass(frozen=True)
class Look:
    """The rules as they are now, and `people` in the diary's own order."""

    rules: DiarySettings
    people: list[PersonTimes]


async def customer_rules(
    session: AsyncSession, business_id: uuid.UUID, *, as_job: bool = False
) -> DiarySettings:
    """The mode and the booking rules as they are now: what a chat needs of them."""
    if not as_job:
        await require_role(session, business_id, DESK)
    return await read_settings(session, business_id)


async def customer_team(
    session: AsyncSession,
    business_id: uuid.UUID,
    now: datetime,
    *,
    as_job: bool = False,
) -> list[StaffView]:
    """Every active person: who else a summary or a yes could be naming."""
    if not as_job:
        await require_role(session, business_id, DESK)
    return [p for p in await staff_rows(session, business_id, now) if p.is_active]


async def customer_look(
    session: AsyncSession,
    business_id: uuid.UUID,
    treatment: Treatment,
    first_day: date,
    last_day: date,
    now: datetime,
    *,
    verified_phone: str | None,
    as_job: bool = False,
    moving: uuid.UUID | None = None,
) -> Look:
    """The starts a customer may take from `first_day` to `last_day` (notice, last
    bookable day, step, hours, breaks, time off, closed dates and gap), per person.
    `verified_phone` is the channel's own number for the chat, or None. `moving` is the
    request key of an appointment to move: its own time counts as free, the times are
    for its own length, and where it stands now is not offered. Raises `DiaryRefused`:
    for a time only about the appointment to move; a look with no free time has empty
    `starts`."""
    if not as_job:
        await require_role(session, business_id, DESK)
    moved: AppointmentView | None = None
    if moving is not None:
        moved = await _ours(session, business_id, moving)
        if moved.status is not AppointmentStatus.BOOKED:
            raise DiaryRefused(Refusal.CHANGED)
        _in_time(moved, await read_settings(session, business_id), now)
    rules, zone, minutes = await _open_to_customers(
        session, business_id, treatment, now, verified_phone, moved=moved
    )
    people = [
        person
        for person in await staff_rows(session, business_id, now)
        if person.is_active
        and treatment.service_id in person.service_ids
        and (moved is None or rules.customer_picks_staff or person.id == moved.staff_id)
    ]
    if not people:
        raise DiaryRefused(Refusal.NOT_BOOKABLE)
    earliest, horizon = customer_bounds(rules, now, zone)
    first_day = max(first_day, earliest.astimezone(zone).date())
    # One look holds at most `MAX_RANGE_DAYS` days: a longer one is cut.
    last_day = min(last_day, horizon, first_day + timedelta(days=MAX_RANGE_DAYS - 1))
    if first_day > last_day:
        return Look(
            rules,
            [PersonTimes(p.id, p.name, [], {}) for p in people],
        )
    found: list[PersonTimes] = []
    for person, day, starts in await people_starts(
        session,
        business_id,
        people,
        rules,
        zone,
        duration_minutes=minutes,
        earliest=earliest,
        first_day=first_day,
        last_day=last_day,
        without=None if moved is None else moved.id,
    ):
        if moved is not None and person.id == moved.staff_id:
            starts = [s for s in starts if s.timestamp() != moved.starts_at.timestamp()]
        booked: dict[date, int] = {}
        for appointment in day.appointments:
            on = appointment.start.astimezone(zone).date()
            if first_day <= on <= last_day:
                booked[on] = booked.get(on, 0) + 1
        found.append(PersonTimes(person.id, person.name, starts, booked))
    return Look(rules, found)


async def customer_book(
    session: AsyncSession,
    business_id: uuid.UUID,
    treatment: Treatment,
    booking: CustomerBooking,
    now: datetime,
    *,
    verified_phone: str | None,
    as_job: bool = False,
) -> tuple[AppointmentView, bool]:
    """Book a customer's time. The flag is False when the key was used already: then
    its appointment is returned as it is NOW (the desk may have moved or cancelled it,
    and the caller must compare), nothing is written and no rule is asked again.
    Raises `DiaryRefused`."""
    if not as_job:
        await require_role(session, business_id, DESK)
    await take_write_lock(session, business_id)
    before = await find_appointment(
        session, business_id, "request_key", booking.request_key
    )
    if before is not None:
        return before, False
    rules, zone, minutes = await _open_to_customers(
        session, business_id, treatment, now, verified_phone
    )
    doing = [
        person
        for person in await staff_rows(session, business_id, now)
        if person.is_active and treatment.service_id in person.service_ids
    ]
    if not doing:
        raise DiaryRefused(Refusal.NOT_BOOKABLE)
    person = next((p for p in doing if p.id == booking.staff_id), None)
    if person is None:
        raise DiaryRefused(Refusal.NOT_FREE)
    # Sums are made on UTC: on the wall clock one is wrong at a clock change.
    start = booking.starts_at.astimezone(UTC)
    end = start + timedelta(minutes=minutes)
    await _check_free(session, business_id, person, rules, zone, start, end, now)
    try:
        made = await insert_appointment(
            session,
            business_id,
            staff_id=person.id,
            service_id=treatment.service_id,
            service_name=treatment.name,
            starts_at=start,
            ends_at=end,
            customer_name=booking.customer_name,
            phone=booking.phone,
            request_key=booking.request_key,
            answers=booking.answers,
        )
    except AppError as error:
        if error.code is not ErrorCode.TIME_TAKEN:
            raise
        raise DiaryRefused(Refusal.TAKEN) from None
    ended = 0
    if verified_phone == made.phone:
        ended = await end_requests(session, business_id, made, now, as_job=as_job)
    await audit_appointment(
        session,
        business_id,
        AuditAction.DIARY_APPOINTMENT_ADDED,
        made,
        {"outside_rules": False},
        waitlist_ended=ended,
    )
    return made, True


async def appointment_by_key(
    session: AsyncSession,
    business_id: uuid.UUID,
    request_key: uuid.UUID,
    *,
    as_job: bool = False,
) -> AppointmentView | None:
    """The appointment a booking's key made, as it is now (its `status`, person and
    times), or None. Whatever the mode: a booking that was made stays true."""
    if not as_job:
        await require_role(session, business_id, MEMBERS)
    return await find_appointment(session, business_id, "request_key", request_key)


async def appointments_by_key(
    session: AsyncSession,
    business_id: uuid.UUID,
    request_keys: Collection[uuid.UUID],
    *,
    as_job: bool = False,
) -> dict[uuid.UUID, KeptAppointment]:
    """The appointments these keys made, as they are now, whatever their status and the
    mode. No customer's name, phone or answers are read."""
    if not as_job:
        await require_role(session, business_id, MEMBERS)
    result = await session.execute(
        text(
            "select request_key, staff_id, starts_at, ends_at, status = 'booked', "
            "customer_change from public.diary_appointments "
            "where business_id = :b and request_key = any(:keys)"
        ),
        {"b": business_id, "keys": list(request_keys)},
    )
    return {row[0]: KeptAppointment(*row[1:]) for row in result}


async def customer_upcoming(
    session: AsyncSession,
    business_id: uuid.UUID,
    request_keys: Collection[uuid.UUID],
    now: datetime,
    *,
    as_job: bool = False,
) -> list[Upcoming]:
    """Which of the appointments these keys made are booked and still ahead, at their
    time now, earliest first. A key of no such appointment is left out. No customer's
    name, phone or answers are read."""
    if not as_job:
        await require_role(session, business_id, MEMBERS)
    if not request_keys:
        return []
    rules = await read_settings(session, business_id)
    paused = await paused_since(session, business_id) is not None
    result = await session.execute(
        text(
            "select a.request_key, a.service_id, a.service_name, a.staff_id, "
            "s.name, a.starts_at, a.ends_at, a.by_receptionist "
            "from public.diary_appointments a join public.diary_staff s "
            "on s.business_id = a.business_id and s.id = a.staff_id "
            "where a.business_id = :b and a.request_key = any(:keys) "
            "and a.status = 'booked' and a.starts_at > :now "
            "order by a.starts_at, a.id"
        ),
        {"b": business_id, "keys": list(request_keys), "now": now},
    )
    return [
        Upcoming(
            row.request_key,
            row.service_id,
            row.service_name,
            row.staff_id,
            row.name,
            row.starts_at,
            row.ends_at,
            rules.mode is Mode.OWN
            and not paused
            and row.by_receptionist
            and not _too_late(row.starts_at, rules, now),
        )
        for row in result
    ]


async def customer_move(
    session: AsyncSession,
    business_id: uuid.UUID,
    treatment: Treatment,
    request_key: uuid.UUID,
    shown: Standing,
    staff_id: uuid.UUID,
    starts_at: datetime,
    now: datetime,
    *,
    verified_phone: str | None,
    as_job: bool = False,
) -> tuple[AppointmentView, bool]:
    """Move the appointment of this key from where the summary showed it to
    `staff_id` at `starts_at`, in one UPDATE, under every rule of a customer's booking;
    its treatment and length stay. `treatment` is the appointment's own, as published
    (its `duration_minutes` is not used). The flag is False when the customer's move
    there was made already: nothing is written. Raises `DiaryRefused`, and then the old
    time stands."""
    if not as_job:
        await require_role(session, business_id, DESK)
    await take_write_lock(session, business_id)
    before = await _ours(session, business_id, request_key)
    start = starts_at.astimezone(UTC)
    target = (staff_id, start.timestamp())
    was = (shown.staff_id, shown.starts_at.timestamp())
    here = (before.staff_id, before.starts_at.timestamp())
    if target != was and here == target and _made(before, CustomerChange.MOVED):
        return before, False
    rules = await _booking_here(session, business_id)
    if before.status is not AppointmentStatus.BOOKED or here != was:
        raise DiaryRefused(Refusal.CHANGED)
    _in_time(before, rules, now)
    _, zone, minutes = await _open_to_customers(
        session, business_id, treatment, now, verified_phone, moved=before
    )
    person = next(
        (
            p
            for p in await staff_rows(session, business_id, now)
            if p.id == staff_id
            and p.is_active
            and before.service_id in p.service_ids
            and (rules.customer_picks_staff or p.id == before.staff_id)
        ),
        None,
    )
    # Where it stands already is no move, and must not be marked as one.
    if person is None or target == here:
        raise DiaryRefused(Refusal.NOT_FREE)
    end = start + timedelta(minutes=minutes)
    await _check_free(
        session, business_id, person, rules, zone, start, end, now, without=before.id
    )
    moved = await _change(
        session,
        business_id,
        before,
        "staff_id = :staff, starts_at = :start, ends_at = :end, "
        "customer_change = 'moved'",
        {"staff": person.id, "start": start, "end": end},
    )
    ended = 0
    if verified_phone == moved.phone:
        ended = await end_requests(
            session,
            business_id,
            moved,
            now,
            moved_from=before.starts_at,
            as_job=as_job,
        )
    await audit_appointment(
        session,
        business_id,
        AuditAction.DIARY_APPOINTMENT_MOVED,
        moved,
        {"from_staff_id": str(before.staff_id), "by": "customer"},
        waitlist_ended=ended,
    )
    return moved, True


async def customer_cancel(
    session: AsyncSession,
    business_id: uuid.UUID,
    request_key: uuid.UUID,
    shown: Standing,
    now: datetime,
    *,
    as_job: bool = False,
) -> tuple[AppointmentView, bool]:
    """Cancel the appointment of this key, if it stands where the summary showed it.
    Allowed also where the salon approves bookings itself. The flag is False when the
    customer cancelled it already: nothing is written. Raises `DiaryRefused`."""
    if not as_job:
        await require_role(session, business_id, DESK)
    await take_write_lock(session, business_id)
    before = await _ours(session, business_id, request_key)
    was = (shown.staff_id, shown.starts_at.timestamp())
    here = (before.staff_id, before.starts_at.timestamp())
    if here == was and _made(before, CustomerChange.CANCELLED):
        return before, False
    rules = await _booking_here(session, business_id)
    if before.status is not AppointmentStatus.BOOKED or here != was:
        raise DiaryRefused(Refusal.CHANGED)
    _in_time(before, rules, now)
    gone = await _change(
        session,
        business_id,
        before,
        "status = 'cancelled', customer_change = 'cancelled'",
        {},
    )
    await audit_appointment(
        session,
        business_id,
        AuditAction.DIARY_APPOINTMENT_CANCELLED,
        gone,
        {"by": "customer"},
    )
    return gone, True


async def _booking_here(session: AsyncSession, business_id: uuid.UUID) -> DiarySettings:
    """The rules, where the business books in our diary now: not while its appointments
    are copied back to Google (T354)."""
    rules = await read_settings(session, business_id)
    if (
        rules.mode is not Mode.OWN
        or await paused_since(session, business_id) is not None
    ):
        raise DiaryRefused(Refusal.DIARY_OFF)
    return rules


async def _ours(
    session: AsyncSession, business_id: uuid.UUID, request_key: uuid.UUID
) -> AppointmentView:
    """The appointment of this key, if the receptionist booked it: the desk's, and one
    that is not there, are the same refusal."""
    found = await find_appointment(
        session,
        business_id,
        "request_key",
        request_key,
        receptionist_s=True,
    )
    if found is None:
        raise DiaryRefused(Refusal.NOT_CHANGEABLE)
    return found


def _made(appointment: AppointmentView, change: CustomerChange) -> bool:
    """Does the appointment already show the customer's own `change`?"""
    status = (
        AppointmentStatus.CANCELLED
        if change is CustomerChange.CANCELLED
        else AppointmentStatus.BOOKED
    )
    return (appointment.status, appointment.customer_change) == (status, change)


def _too_late(starts_at: datetime, rules: DiarySettings, now: datetime) -> bool:
    """Has the salon's limit before the present start passed (or the start itself)?"""
    start = starts_at.astimezone(UTC)
    return now >= start or now > start - timedelta(minutes=rules.cancel_until_minutes)


def _in_time(appointment: AppointmentView, rules: DiarySettings, now: datetime) -> None:
    if _too_late(appointment.starts_at, rules, now):
        raise DiaryRefused(Refusal.TOO_LATE)


async def _change(
    session: AsyncSession,
    business_id: uuid.UUID,
    before: AppointmentView,
    assignments: str,
    values: Mapping[str, object],
) -> AppointmentView:
    """The customer's one UPDATE, of the row as `before` read it. `assignments` is this
    module's own text, never a value. No row touched is a refusal, never a success:
    the job's policy also asks the database's clock."""
    try:
        changed = await write_appointment(
            session,
            f"update public.diary_appointments set {assignments}, updated_at = now() "
            "where business_id = :b and id = :id and status = 'booked' "
            "and by_receptionist and staff_id = :was_staff and starts_at = :was_start "
            f"returning {APPOINTMENT_COLUMNS}",
            {
                **values,
                "b": business_id,
                "id": before.id,
                "was_staff": before.staff_id,
                "was_start": before.starts_at,
            },
        )
    except AppError as error:
        if error.code is not ErrorCode.TIME_TAKEN:
            raise
        raise DiaryRefused(Refusal.TAKEN) from None
    if changed is None:
        raise DiaryRefused(Refusal.CHANGED)
    return changed


async def _check_free(
    session: AsyncSession,
    business_id: uuid.UUID,
    person: StaffView,
    rules: DiarySettings,
    zone: ZoneInfo,
    start: datetime,
    end: datetime,
    now: datetime,
    *,
    without: uuid.UUID | None = None,
) -> None:
    """Refuse a start that is not one of this person's customer starts now. `start`
    and `end` are in UTC."""
    day = start.astimezone(zone).date()
    earliest, horizon = customer_bounds(rules, now, zone)
    free: list[datetime] = []
    if earliest.astimezone(zone).date() <= day <= horizon:
        ((_, _, free),) = await people_starts(
            session,
            business_id,
            [person],
            rules,
            zone,
            duration_minutes=(end - start) // timedelta(minutes=1),
            earliest=earliest,
            first_day=day,
            last_day=day,
            without=without,
        )
    # By the instant: two zones' times of a repeated hour never compare equal.
    if start.timestamp() not in {s.timestamp() for s in free}:
        gap = timedelta(minutes=rules.gap_minutes)
        near = await busy_between(
            session,
            business_id,
            start - gap,
            end + gap,
            staff_id=person.id,
            without=without,
        )
        raise DiaryRefused(Refusal.TAKEN if near else Refusal.NOT_FREE)


async def _open_to_customers(
    session: AsyncSession,
    business_id: uuid.UUID,
    treatment: Treatment,
    now: datetime,
    verified_phone: str | None,
    *,
    moved: AppointmentView | None = None,
) -> tuple[DiarySettings, ZoneInfo, int]:
    """What holds for every person and time: the mode, the salon's approval, the zone
    and the treatment. Returns the rules, the zone and the length: the published one,
    or the own length of the appointment being `moved`, whose treatment must be the one
    given."""
    rules = await _booking_here(session, business_id)
    if rules.approval is Approval.ALWAYS or (
        rules.approval is Approval.FIRST_VISIT
        and not await _has_been_here(session, business_id, verified_phone, now)
    ):
        raise DiaryRefused(Refusal.APPROVAL_NEEDED)
    zone = await read_time_zone(session, business_id)
    if zone != treatment.time_zone:
        raise DiaryRefused(Refusal.TIME_ZONE)
    if moved is None:
        minutes = treatment.duration_minutes
    elif moved.service_id == treatment.service_id:
        minutes = (moved.ends_at - moved.starts_at) // timedelta(minutes=1)
    else:
        minutes = None
    if minutes is None or treatment.service_id not in await read_services(
        session, business_id
    ):
        raise DiaryRefused(Refusal.NOT_BOOKABLE)
    return rules, business_zone(zone), minutes


async def _has_been_here(
    session: AsyncSession,
    business_id: uuid.UUID,
    verified_phone: str | None,
    now: datetime,
) -> bool:
    """A booked appointment of this number, in this diary, that has ended."""
    if verified_phone is None:
        return False
    return (
        await session.scalar(
            text(
                "select 1 from public.diary_appointments where business_id = :b "
                "and phone = :phone and status = 'booked' and ends_at <= :now limit 1"
            ),
            {"b": business_id, "phone": verified_phone, "now": now},
        )
    ) is not None

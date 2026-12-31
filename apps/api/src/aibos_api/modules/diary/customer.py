"""What a customer's booking asks of the diary (T352, ADR-046): which times each person
has, and the appointment a yes makes. Code decides; the model only names what it wants.

Who may. The worker is no user: it passes `as_job=True` and Row-Level Security holds
it to its own business's rows, to reading, and to adding appointments. A member (the
playground) passes nothing: the desk's roles are checked here, and the policies say the
same. No entry here moves or cancels anything.

What is the published version's. The treatment's length, its name and the zone it was
published in come with the call (`Treatment`): an unpublished edit of the Brain never
reaches a customer. Staff, hours, time off, appointments and the booking rules are read
as they are now.

`customer_book` writes under the business's write lock and checks everything again
there. It returns inside the caller's transaction: nobody is told "booked" before that
transaction commits. A refusal is `DiaryRefused`, a code and nothing of the
customer's."""

import uuid
from collections.abc import Mapping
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
)
from aibos_api.modules.diary.models import (
    AppointmentView,
    Approval,
    CustomerBooking,
    DiarySettings,
    Mode,
    StaffView,
)
from aibos_api.modules.diary.staff import staff_rows
from aibos_api.modules.diary.store import (
    DESK,
    MEMBERS,
    busy_between,
    read_services,
    read_settings,
    take_write_lock,
)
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
    "Treatment",
    "appointment_by_key",
    "customer_book",
    "customer_look",
    "customer_rules",
    "customer_team",
]


class Refusal(StrEnum):
    DIARY_OFF = "diary_off"  # the business does not book in our diary
    # The salon approves this booking itself (`always`, or a first visit).
    APPROVAL_NEEDED = "approval_needed"
    # Deleted from the Brain, no published length, or nobody active does it.
    NOT_BOOKABLE = "service_not_bookable"
    TIME_ZONE = "time_zone_differs"  # the published and the live zone differ
    TAKEN = "time_taken"  # another appointment of this person is there, gap included
    # This person has no such customer start now: the person or a booking rule.
    NOT_FREE = "time_not_free"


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
) -> Look:
    """The starts a customer may take from `first_day` to `last_day` (notice, last
    bookable day, step, hours, breaks, time off, closed dates and gap), per person.
    `verified_phone` is the channel's own number for the chat, or None. Raises
    `DiaryRefused`, never for a time: a look with no free time has empty `starts`."""
    if not as_job:
        await require_role(session, business_id, DESK)
    rules, zone, minutes = await _open_to_customers(
        session, business_id, treatment, now, verified_phone
    )
    people = [
        person
        for person in await staff_rows(session, business_id, now)
        if person.is_active and treatment.service_id in person.service_ids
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
    ):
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
            duration_minutes=minutes,
            earliest=earliest,
            first_day=day,
            last_day=day,
        )
    # By the instant: two zones' times of a repeated hour never compare equal.
    if start.timestamp() not in {s.timestamp() for s in free}:
        gap = timedelta(minutes=rules.gap_minutes)
        near = await busy_between(
            session, business_id, start - gap, end + gap, staff_id=person.id
        )
        raise DiaryRefused(Refusal.TAKEN if near else Refusal.NOT_FREE)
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
    await audit_appointment(
        session,
        business_id,
        AuditAction.DIARY_APPOINTMENT_ADDED,
        made,
        {"outside_rules": False},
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


async def _open_to_customers(
    session: AsyncSession,
    business_id: uuid.UUID,
    treatment: Treatment,
    now: datetime,
    verified_phone: str | None,
) -> tuple[DiarySettings, ZoneInfo, int]:
    """What holds for every person and time: the mode, the salon's approval, the zone
    and the treatment. Returns the rules, the zone and the published length."""
    rules = await read_settings(session, business_id)
    if rules.mode is not Mode.OWN:
        raise DiaryRefused(Refusal.DIARY_OFF)
    if rules.approval is Approval.ALWAYS or (
        rules.approval is Approval.FIRST_VISIT
        and not await _has_been_here(session, business_id, verified_phone, now)
    ):
        raise DiaryRefused(Refusal.APPROVAL_NEEDED)
    zone = await read_time_zone(session, business_id)
    if zone != treatment.time_zone:
        raise DiaryRefused(Refusal.TIME_ZONE)
    minutes = treatment.duration_minutes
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

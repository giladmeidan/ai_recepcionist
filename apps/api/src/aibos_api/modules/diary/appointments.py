"""Free times and the changes to an appointment (T347, ADR-046).

Every change takes the business's write lock, reads what it needs again, and writes in
one statement. A move is one UPDATE: if the new time is refused, the old one was never
let go. The database's exclusion constraint has the last word on an overlap.
"""

import asyncio
import uuid
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.settings import Settings
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.brain.models import EntryKind, HoursEntry
from aibos_api.modules.brain.service import read_entries
from aibos_api.modules.diary.free import PersonDay, free_starts, opening_hours, reasons
from aibos_api.modules.diary.models import (
    AppointmentRequest,
    AppointmentStatus,
    AppointmentView,
    DiarySettings,
    FreeTimes,
    Mode,
    MoveRequest,
    Reason,
    StaffFreeTimes,
    StaffView,
)
from aibos_api.modules.diary.staff import read_staff, read_time_off
from aibos_api.modules.diary.store import (
    APPOINTMENT_COLUMNS,
    DESK,
    MEMBERS,
    appointment_view,
    booked_between,
    invalid,
    is_overlap,
    not_found,
    read_services,
    read_settings,
    refused,
    take_write_lock,
)
from aibos_api.modules.identity.businesses import (
    business_zone,
    get_business,
    require_role,
)
from aibos_api.modules.integrations.availability import Interval

_DAY = timedelta(days=1)
_TAKEN = "Another appointment holds this time."


async def _zone(session: AsyncSession, business_id: uuid.UUID) -> ZoneInfo:
    return business_zone((await get_business(session, business_id)).time_zone)


async def _person_days(
    session: AsyncSession,
    business_id: uuid.UUID,
    people: list[StaffView],
    start: datetime,
    end: datetime,
    *,
    without: uuid.UUID | None = None,
) -> Mapping[uuid.UUID, PersonDay]:
    """Hours, appointments and time off of `people` around `[start, end)`; a day on each
    side, so a gap at the edge is seen."""
    start, end = start - _DAY, end + _DAY
    dated = [
        day
        for day in await read_entries(session, business_id, EntryKind.HOURS)
        if isinstance(day, HoursEntry)
    ]
    booked = await booked_between(session, business_id, start, end, without=without)
    off = await read_time_off(session, business_id, start, end)
    return {
        person.id: PersonDay(
            hours=opening_hours(person.hours, dated),
            appointments=[
                Interval(a.starts_at, a.ends_at)
                for a in booked
                if a.staff_id == person.id
            ],
            time_off=[
                Interval(t.starts_at, t.ends_at)
                for t in off
                if t.staff_id in (None, person.id)
            ],
        )
        for person in people
    }


async def free_times(
    session: AsyncSession,
    business_id: uuid.UUID,
    service_id: uuid.UUID,
    first_day: date,
    last_day: date,
    now: datetime,
    *,
    staff_id: uuid.UUID | None = None,
    for_customer: bool = True,
) -> FreeTimes:
    """The free starts of each active person who does the treatment. For a customer the
    shortest notice and the last bookable day hold; for the desk, only the past is
    left out."""
    await require_role(session, business_id, MEMBERS)
    service = (await read_services(session, business_id)).get(service_id)
    if service is None:
        raise not_found()
    zone = await _zone(session, business_id)
    rules = await read_settings(session, business_id)
    earliest = now
    if for_customer:
        earliest = now + timedelta(minutes=rules.min_notice_minutes)
        horizon = now.astimezone(zone).date() + timedelta(days=rules.horizon_days)
        last_day = min(last_day, horizon)
    people = [
        person
        for person in await read_staff(session, business_id, now)
        if person.is_active
        and service_id in person.service_ids
        and staff_id in (None, person.id)
    ]
    duration = service.duration_minutes
    found: list[StaffFreeTimes] = []
    if duration is not None and first_day <= last_day:
        midnight = datetime.min.time()
        days = await _person_days(
            session,
            business_id,
            people,
            datetime.combine(first_day, midnight, tzinfo=zone),
            datetime.combine(last_day + _DAY, midnight, tzinfo=zone),
        )

        def starts_of(person: StaffView) -> StaffFreeTimes:
            return StaffFreeTimes(
                staff_id=person.id,
                starts=free_starts(
                    days[person.id],
                    duration_minutes=duration,
                    gap_minutes=rules.gap_minutes,
                    step_minutes=rules.step_minutes,
                    zone=zone,
                    earliest=earliest,
                    first_day=first_day,
                    last_day=last_day,
                ),
            )

        # Pure work that can take a second for 50 people: a thread, one person at a
        # time, so every other request goes on meanwhile.
        found = [await asyncio.to_thread(starts_of, person) for person in people]
    else:
        found = [StaffFreeTimes(staff_id=person.id, starts=[]) for person in people]
    return FreeTimes(service_id=service_id, duration_minutes=duration, staff=found)


async def list_appointments(
    session: AsyncSession,
    business_id: uuid.UUID,
    start: datetime,
    end: datetime,
    *,
    staff_id: uuid.UUID | None = None,
) -> list[AppointmentView]:
    """Every appointment that overlaps `[start, end)`, whatever its status."""
    await require_role(session, business_id, MEMBERS)
    result = await session.execute(
        text(
            f"select {APPOINTMENT_COLUMNS} from public.diary_appointments "
            "where business_id = :b and starts_at < :end and ends_at > :start "
            "and (cast(:staff as uuid) is null or staff_id = :staff) "
            "order by starts_at, id"
        ),
        {"b": business_id, "start": start, "end": end, "staff": staff_id},
    )
    return [appointment_view(row) for row in result.mappings()]


async def get_appointment(
    session: AsyncSession, business_id: uuid.UUID, appointment_id: uuid.UUID
) -> AppointmentView:
    await require_role(session, business_id, MEMBERS)
    return await _read(session, business_id, "id", appointment_id) or _missing()


def _missing() -> AppointmentView:
    raise not_found()


async def _read(
    session: AsyncSession, business_id: uuid.UUID, column: str, value: uuid.UUID
) -> AppointmentView | None:
    row = (
        (
            await session.execute(
                text(
                    f"select {APPOINTMENT_COLUMNS} from public.diary_appointments "
                    f"where business_id = :b and {column} = :v"
                ),
                {"b": business_id, "v": value},
            )
        )
        .mappings()
        .one_or_none()
    )
    return None if row is None else appointment_view(row)


async def _open_for_writing(
    session: AsyncSession, business_id: uuid.UUID
) -> DiarySettings:
    """The role, the lock and the mode, in that order."""
    await require_role(session, business_id, DESK)
    await take_write_lock(session, business_id)
    rules = await read_settings(session, business_id)
    if rules.mode is not Mode.OWN:
        raise refused(ErrorCode.DIARY_OFF, "This business does not use our diary.")
    return rules


async def _check_time(
    session: AsyncSession,
    business_id: uuid.UUID,
    rules: DiarySettings,
    *,
    staff_id: uuid.UUID,
    service_id: uuid.UUID,
    start: datetime,
    end: datetime,
    now: datetime,
    settings: Settings,
    outside_rules: bool,
    without: uuid.UUID | None = None,
) -> None:
    """Refuse a time that another appointment holds (always), a person who is inactive
    (always), and a time outside the rules (unless `outside_rules`)."""
    back = timedelta(days=settings.diary_days_back)
    if not now - back <= start <= now + timedelta(days=settings.diary_days_ahead):
        raise invalid("starts_at", "out_of_range", "too far from today")
    people = await read_staff(session, business_id, now)
    person = next((p for p in people if p.id == staff_id), None)
    if person is None:
        raise invalid("staff_id", "unknown", "no such person")
    if await booked_between(
        session, business_id, start, end, staff_id=staff_id, without=without
    ):
        raise refused(ErrorCode.TIME_TAKEN, _TAKEN)
    broken: list[Reason] = []
    if not person.is_active:
        broken.append(Reason.INACTIVE)
    if not outside_rules:
        if service_id not in person.service_ids:
            broken.append(Reason.SERVICE)
        days = await _person_days(
            session, business_id, [person], start, end, without=without
        )
        broken += reasons(
            days[staff_id],
            start=start,
            end=end,
            gap_minutes=rules.gap_minutes,
            zone=await _zone(session, business_id),
        )
    if broken:
        raise refused(
            ErrorCode.TIME_NOT_FREE, "This time is not free by the rules.", broken
        )


async def _write(
    session: AsyncSession, sql: str, values: Mapping[str, Any]
) -> AppointmentView:
    """One INSERT or UPDATE of one row, in a savepoint: a lost overlap is `time_taken`
    and leaves the transaction usable."""
    try:
        async with session.begin_nested():
            row = (await session.execute(text(sql), dict(values))).mappings().one()
    except IntegrityError as error:
        if not is_overlap(error):
            raise
        raise refused(ErrorCode.TIME_TAKEN, _TAKEN) from None
    return appointment_view(row)


async def _audit(
    session: AsyncSession,
    business_id: uuid.UUID,
    action: AuditAction,
    appointment: AppointmentView,
    payload: Mapping[str, str | int | bool | None] | None = None,
) -> None:
    await record(
        session,
        business_id=business_id,
        action=action,
        target_type=AuditTarget.DIARY_APPOINTMENT,
        target_id=appointment.id,
        payload={"staff_id": str(appointment.staff_id), **(payload or {})},
    )


async def add_appointment(
    session: AsyncSession,
    business_id: uuid.UUID,
    data: AppointmentRequest,
    now: datetime,
    *,
    settings: Settings,
) -> tuple[AppointmentView, bool]:
    """Book a time by hand. The flag is False when the key was used already: then the
    appointment it made is returned as it is now, and nothing is written. The key with
    other details is refused: the caller must not take the old booking for the new
    one."""
    rules = await _open_for_writing(session, business_id)
    before = await _read(session, business_id, "request_key", data.request_key)
    if before is not None:
        length = before.ends_at - before.starts_at
        if data.duration_minutes not in (None, length // timedelta(minutes=1)) or (
            before.staff_id,
            before.service_id,
            before.starts_at,
            before.customer_name,
            before.phone,
        ) != (
            data.staff_id,
            data.service_id,
            data.starts_at,
            data.customer_name,
            data.phone,
        ):
            raise _wrong_state("key_used")
        return before, False
    service = (await read_services(session, business_id)).get(data.service_id)
    if service is None:
        raise invalid("service_id", "unknown", "the treatment is not in the Brain")
    minutes = data.duration_minutes or service.duration_minutes
    if minutes is None:
        raise invalid("duration_minutes", "missing", "the treatment has no length")
    end = data.starts_at + timedelta(minutes=minutes)
    await _check_time(
        session,
        business_id,
        rules,
        staff_id=data.staff_id,
        service_id=data.service_id,
        start=data.starts_at,
        end=end,
        now=now,
        settings=settings,
        outside_rules=data.outside_rules,
    )
    made = await _write(
        session,
        "insert into public.diary_appointments (business_id, staff_id, service_id, "
        "service_name, starts_at, ends_at, customer_name, phone, request_key) values "
        "(:b, :staff, :service, :service_name, :start, :end, :name, :phone, :key) "
        f"returning {APPOINTMENT_COLUMNS}",
        {
            "b": business_id,
            "staff": data.staff_id,
            "service": data.service_id,
            "service_name": service.name,
            "start": data.starts_at,
            "end": end,
            "name": data.customer_name,
            "phone": data.phone,
            "key": data.request_key,
        },
    )
    await _audit(
        session,
        business_id,
        AuditAction.DIARY_APPOINTMENT_ADDED,
        made,
        {"outside_rules": data.outside_rules},
    )
    return made, True


async def _booked(
    session: AsyncSession, business_id: uuid.UUID, appointment_id: uuid.UUID
) -> AppointmentView:
    found = await get_appointment(session, business_id, appointment_id)
    if found.status is not AppointmentStatus.BOOKED:
        raise _wrong_state(found.status.value)
    return found


def _wrong_state(kind: str) -> AppError:
    return refused(
        ErrorCode.APPOINTMENT_STATE, "The appointment cannot change this way.", [kind]
    )


async def move_appointment(
    session: AsyncSession,
    business_id: uuid.UUID,
    appointment_id: uuid.UUID,
    data: MoveRequest,
    now: datetime,
    *,
    settings: Settings,
) -> AppointmentView:
    """Another time, another person, or both, in one step."""
    rules = await _open_for_writing(session, business_id)
    before = await _booked(session, business_id, appointment_id)
    staff_id = data.staff_id or before.staff_id
    end = data.starts_at + (before.ends_at - before.starts_at)
    if (staff_id, data.starts_at) == (before.staff_id, before.starts_at):
        return before
    await _check_time(
        session,
        business_id,
        rules,
        staff_id=staff_id,
        service_id=before.service_id,
        start=data.starts_at,
        end=end,
        now=now,
        settings=settings,
        outside_rules=data.outside_rules,
        without=appointment_id,
    )
    moved = await _write(
        session,
        "update public.diary_appointments set staff_id = :staff, starts_at = :start, "
        "ends_at = :end, updated_at = now() "
        "where business_id = :b and id = :id and status = 'booked' "
        f"returning {APPOINTMENT_COLUMNS}",
        {
            "b": business_id,
            "id": appointment_id,
            "staff": staff_id,
            "start": data.starts_at,
            "end": end,
        },
    )
    await _audit(
        session,
        business_id,
        AuditAction.DIARY_APPOINTMENT_MOVED,
        moved,
        {
            "from_staff_id": str(before.staff_id),
            "outside_rules": data.outside_rules,
        },
    )
    return moved


async def _set_status(
    session: AsyncSession,
    business_id: uuid.UUID,
    appointment: AppointmentView,
    status: AppointmentStatus,
    action: AuditAction,
) -> AppointmentView:
    changed = await _write(
        session,
        "update public.diary_appointments set status = :status, updated_at = now() "
        "where business_id = :b and id = :id and status = :before "
        f"returning {APPOINTMENT_COLUMNS}",
        {
            "b": business_id,
            "id": appointment.id,
            "status": status.value,
            "before": appointment.status.value,
        },
    )
    await _audit(session, business_id, action, changed)
    return changed


async def cancel_appointment(
    session: AsyncSession, business_id: uuid.UUID, appointment_id: uuid.UUID
) -> AppointmentView:
    """Cancelled already: the same answer, nothing written."""
    await _open_for_writing(session, business_id)
    found = await get_appointment(session, business_id, appointment_id)
    if found.status is AppointmentStatus.CANCELLED:
        return found
    if found.status is not AppointmentStatus.BOOKED:
        raise _wrong_state(found.status.value)
    return await _set_status(
        session,
        business_id,
        found,
        AppointmentStatus.CANCELLED,
        AuditAction.DIARY_APPOINTMENT_CANCELLED,
    )


async def mark_no_show(
    session: AsyncSession,
    business_id: uuid.UUID,
    appointment_id: uuid.UUID,
    no_show: bool,
    now: datetime,
) -> AppointmentView:
    """Say that the customer did not come, once the time has started, or take it
    back."""
    await _open_for_writing(session, business_id)
    found = await get_appointment(session, business_id, appointment_id)
    wanted = AppointmentStatus.NO_SHOW if no_show else AppointmentStatus.BOOKED
    if found.status is wanted:
        return found
    if found.status is AppointmentStatus.CANCELLED:
        raise _wrong_state(found.status.value)
    if no_show and found.starts_at > now:
        raise _wrong_state("not_started")
    return await _set_status(
        session,
        business_id,
        found,
        wanted,
        AuditAction.DIARY_APPOINTMENT_NO_SHOW
        if no_show
        else AuditAction.DIARY_APPOINTMENT_NO_SHOW_UNDONE,
    )

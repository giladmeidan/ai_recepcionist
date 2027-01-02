"""Free times and the changes to an appointment (T347, ADR-046).

Every change takes the business's write lock, reads what it needs again, and writes in
one statement. A move is one UPDATE: if the new time is refused, the old one was never
let go. The database's exclusion constraint has the last word on an overlap.
"""

import asyncio
import json
import uuid
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.settings import Settings
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.brain.models import EntryKind, HoursEntry
from aibos_api.modules.brain.service import read_entries
from aibos_api.modules.diary.free import PersonDay, free_starts, opening_hours, reasons
from aibos_api.modules.diary.models import (
    AppointmentAnswer,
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
from aibos_api.modules.diary.staff import read_staff, time_off_rows
from aibos_api.modules.diary.store import (
    APPOINTMENT_COLUMNS,
    DESK,
    MEMBERS,
    appointment_view,
    busy_between,
    invalid,
    is_overlap,
    not_found,
    read_services,
    read_settings,
    refuse_paused,
    refused,
    take_write_lock,
)
from aibos_api.modules.diary.waitlist_end import (
    end_requests,
    request_gone,
    request_is_open,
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


async def person_days(
    session: AsyncSession,
    business_id: uuid.UUID,
    people: list[StaffView],
    start: datetime,
    end: datetime,
    *,
    without: uuid.UUID | None = None,
) -> Mapping[uuid.UUID, PersonDay]:
    """Hours, appointments and time off of `people` around `[start, end)`; a day on each
    side, so a gap at the edge is seen. It checks no role: its caller did, or is a
    job."""
    start, end = start - _DAY, end + _DAY
    dated = [
        day
        for day in await read_entries(session, business_id, EntryKind.HOURS)
        if isinstance(day, HoursEntry)
    ]
    booked = await busy_between(session, business_id, start, end, without=without)
    off = await time_off_rows(session, business_id, start, end)
    return {
        person.id: PersonDay(
            hours=opening_hours(person.hours, dated),
            appointments=booked.get(person.id, []),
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
    moving: uuid.UUID | None = None,
) -> FreeTimes:
    """The free starts of each active person who does the treatment. For a customer the
    shortest notice and the last bookable day hold; for the desk, only the past is
    left out. `moving` names the appointment being moved: its own time counts as free,
    and the times are for its own length."""
    await require_role(session, business_id, MEMBERS)
    service = (await read_services(session, business_id)).get(service_id)
    if service is None:
        raise not_found()
    zone = await _zone(session, business_id)
    rules = await read_settings(session, business_id)
    earliest = now
    if for_customer:
        earliest, horizon = customer_bounds(rules, now, zone)
        last_day = min(last_day, horizon)
    people = [
        person
        for person in await read_staff(session, business_id, now)
        if person.is_active
        and service_id in person.service_ids
        and staff_id in (None, person.id)
    ]
    duration = service.duration_minutes
    if moving is not None:
        moved = await find_appointment(session, business_id, "id", moving) or _missing()
        duration = (moved.ends_at - moved.starts_at) // timedelta(minutes=1)
    found: list[StaffFreeTimes] = []
    if duration is not None and first_day <= last_day:
        found = [
            StaffFreeTimes(staff_id=person.id, starts=starts)
            for person, _, starts in await people_starts(
                session,
                business_id,
                people,
                rules,
                zone,
                duration_minutes=duration,
                earliest=earliest,
                first_day=first_day,
                last_day=last_day,
                without=moving,
            )
        ]
    else:
        found = [StaffFreeTimes(staff_id=person.id, starts=[]) for person in people]
    return FreeTimes(service_id=service_id, duration_minutes=duration, staff=found)


def customer_bounds(
    rules: DiarySettings, now: datetime, zone: ZoneInfo
) -> tuple[datetime, date]:
    """For a customer: the earliest start (the shortest notice) and the last bookable
    day."""
    return (
        now + timedelta(minutes=rules.min_notice_minutes),
        now.astimezone(zone).date() + timedelta(days=rules.horizon_days),
    )


async def people_starts(
    session: AsyncSession,
    business_id: uuid.UUID,
    people: list[StaffView],
    rules: DiarySettings,
    zone: ZoneInfo,
    *,
    duration_minutes: int,
    earliest: datetime,
    first_day: date,
    last_day: date,
    without: uuid.UUID | None = None,
) -> list[tuple[StaffView, PersonDay, list[datetime]]]:
    """Each of `people` with what is known of them over the days and their free starts,
    in the order given; the appointment `without` holds no time. It checks no role."""
    midnight = datetime.min.time()
    days = await person_days(
        session,
        business_id,
        people,
        datetime.combine(first_day, midnight, tzinfo=zone),
        datetime.combine(last_day + _DAY, midnight, tzinfo=zone),
        without=without,
    )

    def starts_of(person: StaffView) -> list[datetime]:
        return free_starts(
            days[person.id],
            duration_minutes=duration_minutes,
            gap_minutes=rules.gap_minutes,
            step_minutes=rules.step_minutes,
            zone=zone,
            earliest=earliest,
            first_day=first_day,
            last_day=last_day,
        )

    # Pure work that can take a second for 50 people: a thread, one person at a time,
    # so every other request goes on meanwhile.
    return [
        (person, days[person.id], await asyncio.to_thread(starts_of, person))
        for person in people
    ]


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
    found = await find_appointment(session, business_id, "id", appointment_id)
    return found or _missing()


def _missing() -> AppointmentView:
    raise not_found()


async def find_appointment(
    session: AsyncSession,
    business_id: uuid.UUID,
    column: str,
    value: uuid.UUID,
    *,
    receptionist_s: bool = False,
) -> AppointmentView | None:
    """By `id` or `request_key` (never a caller's text); `receptionist_s`: only one the
    receptionist booked. It checks no role."""
    row = (
        (
            await session.execute(
                text(
                    f"select {APPOINTMENT_COLUMNS} from public.diary_appointments "
                    f"where business_id = :b and {column} = :v"
                    + (" and by_receptionist" if receptionist_s else "")
                ),
                {"b": business_id, "v": value},
            )
        )
        .mappings()
        .one_or_none()
    )
    return None if row is None else appointment_view(row)


async def open_for_writing(
    session: AsyncSession, business_id: uuid.UUID
) -> DiarySettings:
    """The role, the lock, the mode and the pause (T354), in that order."""
    await require_role(session, business_id, DESK)
    await take_write_lock(session, business_id)
    rules = await read_settings(session, business_id)
    if rules.mode is not Mode.OWN:
        raise refused(ErrorCode.DIARY_OFF, "This business does not use our diary.")
    await refuse_paused(session, business_id)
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
    if await busy_between(
        session, business_id, start, end, staff_id=staff_id, without=without
    ):
        raise refused(ErrorCode.TIME_TAKEN, _TAKEN)
    broken: list[Reason] = []
    if not person.is_active:
        broken.append(Reason.INACTIVE)
    if not outside_rules:
        if service_id not in person.service_ids:
            broken.append(Reason.SERVICE)
        days = await person_days(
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


async def insert_appointment(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    staff_id: uuid.UUID,
    service_id: uuid.UUID,
    service_name: str,
    starts_at: datetime,
    ends_at: datetime,
    customer_name: str,
    phone: str,
    request_key: uuid.UUID,
    answers: list[AppointmentAnswer] | None = None,
) -> AppointmentView:
    """The one INSERT, after the caller's checks. A lost overlap is `time_taken`. The
    columns are the ones the job role may name."""
    stored = [a.model_dump() for a in answers or []]
    return await _write(
        session,
        "insert into public.diary_appointments (business_id, staff_id, service_id, "
        "service_name, starts_at, ends_at, customer_name, phone, request_key, "
        "answers) values (:b, :staff, :service, :service_name, :start, :end, :name, "
        ":phone, :key, cast(:answers as jsonb)) "
        f"returning {APPOINTMENT_COLUMNS}",
        {
            "b": business_id,
            "staff": staff_id,
            "service": service_id,
            "service_name": service_name,
            "start": starts_at,
            "end": ends_at,
            "name": customer_name,
            "phone": phone,
            "key": request_key,
            "answers": json.dumps(stored, ensure_ascii=False) if stored else None,
        },
    )


async def write_appointment(
    session: AsyncSession, sql: str, values: Mapping[str, Any]
) -> AppointmentView | None:
    """One INSERT or UPDATE of one row, in a savepoint: a lost overlap is `time_taken`
    and leaves the transaction usable. None: it touched no row."""
    try:
        async with session.begin_nested():
            row = (
                (await session.execute(text(sql), dict(values)))
                .mappings()
                .one_or_none()
            )
    except IntegrityError as error:
        if not is_overlap(error):
            raise
        raise refused(ErrorCode.TIME_TAKEN, _TAKEN) from None
    except DataError:
        # A value the database cannot read: its message quotes it (T352).
        raise invalid(
            "appointment", "value", "a value the diary cannot store"
        ) from None
    return None if row is None else appointment_view(row)


async def _write(
    session: AsyncSession, sql: str, values: Mapping[str, Any]
) -> AppointmentView:
    """A write at the desk. One that touches no row is a refusal, never a success."""
    written = await write_appointment(session, sql, values)
    if written is None:
        raise _wrong_state("changed")
    return written


async def audit_appointment(
    session: AsyncSession,
    business_id: uuid.UUID,
    action: AuditAction,
    appointment: AppointmentView,
    payload: Mapping[str, str | int | bool | None] | None = None,
    *,
    waitlist_ended: int = 0,
) -> None:
    """`waitlist_ended`: how many waiting requests the change ended (T394); left out of
    the event when none did."""
    ended = {"waitlist_ended": waitlist_ended} if waitlist_ended else {}
    await record(
        session,
        business_id=business_id,
        action=action,
        target_type=AuditTarget.DIARY_APPOINTMENT,
        target_id=appointment.id,
        payload={"staff_id": str(appointment.staff_id), **(payload or {}), **ended},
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
    rules = await open_for_writing(session, business_id)
    before = await find_appointment(
        session, business_id, "request_key", data.request_key
    )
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
    await _still_waits(session, business_id, data.waitlist_id)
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
    made = await insert_appointment(
        session,
        business_id,
        staff_id=data.staff_id,
        service_id=data.service_id,
        service_name=service.name,
        starts_at=data.starts_at,
        ends_at=end,
        customer_name=data.customer_name,
        phone=data.phone,
        request_key=data.request_key,
    )
    ended = await end_requests(
        session, business_id, made, now, saved_from=data.waitlist_id
    )
    await audit_appointment(
        session,
        business_id,
        AuditAction.DIARY_APPOINTMENT_ADDED,
        made,
        {"outside_rules": data.outside_rules},
        waitlist_ended=ended,
    )
    return made, True


async def _still_waits(
    session: AsyncSession, business_id: uuid.UUID, waitlist_id: uuid.UUID | None
) -> None:
    """Refuse a change saved from a waiting request that has ended, before the time is
    looked at: what ended it may be the appointment that holds the time."""
    if waitlist_id is not None and not await request_is_open(
        session, business_id, waitlist_id
    ):
        raise request_gone()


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
    rules = await open_for_writing(session, business_id)
    before = await _booked(session, business_id, appointment_id)
    staff_id = data.staff_id or before.staff_id
    end = data.starts_at + (before.ends_at - before.starts_at)
    if (staff_id, data.starts_at) == (before.staff_id, before.starts_at):
        # Nothing moves: the same move again, whose request has ended already, or one
        # that still waits and ends here.
        if data.waitlist_id is not None and await request_is_open(
            session, business_id, data.waitlist_id
        ):
            await end_requests(
                session,
                business_id,
                before,
                now,
                moved_from=before.starts_at,
                saved_from=data.waitlist_id,
            )
            await record(
                session,
                business_id=business_id,
                action=AuditAction.DIARY_WAITLIST_REMOVED,
                target_type=AuditTarget.DIARY_WAITLIST,
                target_id=data.waitlist_id,
                payload={},
            )
        return before
    await _still_waits(session, business_id, data.waitlist_id)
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
        "ends_at = :end, customer_change = null, updated_at = now() "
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
    ended = await end_requests(
        session,
        business_id,
        moved,
        now,
        moved_from=before.starts_at,
        saved_from=data.waitlist_id,
    )
    await audit_appointment(
        session,
        business_id,
        AuditAction.DIARY_APPOINTMENT_MOVED,
        moved,
        {
            "from_staff_id": str(before.staff_id),
            "outside_rules": data.outside_rules,
        },
        waitlist_ended=ended,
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
        "update public.diary_appointments set status = :status, "
        "customer_change = null, updated_at = now() "
        "where business_id = :b and id = :id and status = :before "
        f"returning {APPOINTMENT_COLUMNS}",
        {
            "b": business_id,
            "id": appointment.id,
            "status": status.value,
            "before": appointment.status.value,
        },
    )
    await audit_appointment(session, business_id, action, changed)
    return changed


async def cancel_appointment(
    session: AsyncSession, business_id: uuid.UUID, appointment_id: uuid.UUID
) -> AppointmentView:
    """Cancelled already: the same answer, nothing written."""
    await open_for_writing(session, business_id)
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
    await open_for_writing(session, business_id)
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

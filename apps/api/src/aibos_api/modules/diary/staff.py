"""Settings, staff and time off (T347). Every function checks the caller's role itself;
Row-Level Security says the same."""

import uuid
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.settings import Settings
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.brain.models import EmployeeEntry, EntryKind
from aibos_api.modules.brain.service import read_entries
from aibos_api.modules.diary.draft_view import require_checked
from aibos_api.modules.diary.models import (
    DiarySettings,
    Mode,
    Rules,
    Shift,
    StaffRequest,
    StaffView,
    TimeOffAdded,
    TimeOffRequest,
    TimeOffView,
)
from aibos_api.modules.diary.store import (
    MANAGERS,
    MEMBERS,
    booked_between,
    invalid,
    not_found,
    paused_since,
    read_services,
    read_settings,
    refuse_paused,
    refused,
    take_write_lock,
)
from aibos_api.modules.identity.businesses import require_role


async def get_settings(session: AsyncSession, business_id: uuid.UUID) -> DiarySettings:
    await require_role(session, business_id, MEMBERS)
    return await read_settings(session, business_id)


async def save_rules(
    session: AsyncSession, business_id: uuid.UUID, rules: Rules
) -> DiarySettings:
    """Replace the rules. The mode does not change here."""
    await require_role(session, business_id, MANAGERS)
    await take_write_lock(session, business_id)
    values = rules.model_dump(mode="json")
    names = list(values)
    await session.execute(
        text(
            f"insert into public.diary_settings (business_id, {', '.join(names)}) "
            f"values (:b, {', '.join(':' + n for n in names)}) "
            "on conflict (business_id) do update set "
            + ", ".join(f"{n} = excluded.{n}" for n in names)
            + ", updated_at = now()"
        ),
        {"b": business_id, **values},
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.DIARY_RULES_UPDATED,
        target_type=AuditTarget.BUSINESS,
        target_id=business_id,
        payload={"template": rules.template, "questions": len(rules.questions)},
    )
    return await read_settings(session, business_id)


def allowed_here(settings: Settings) -> bool:
    """Whether our diary can be switched on: only where `APP_ENV=local` was GIVEN (the
    setting's default does not count), as the add-on cannot be bought yet (T355)."""
    return "app_env" in settings.model_fields_set and settings.app_env == "local"


async def set_mode(
    session: AsyncSession, business_id: uuid.UUID, mode: Mode, *, settings: Settings
) -> DiarySettings:
    """Switch between Google and our diary. `own` only where `allowed_here`, and not
    while an open draft has an item to check (T351). Not during the copy back to Google
    either (T354): `switch_back.py` ends that."""
    await require_role(session, business_id, MANAGERS)
    if mode is Mode.OWN and not allowed_here(settings):
        raise refused(
            ErrorCode.DIARY_MODE_REFUSED, "Our diary cannot be switched on here yet."
        )
    await take_write_lock(session, business_id)
    before = await read_settings(session, business_id)
    if before.mode is mode:
        return before
    if await paused_since(session, business_id) is not None:
        raise refused(
            ErrorCode.DIARY_MODE_REFUSED,
            "The appointments are being copied back to Google.",
        )
    if mode is Mode.OWN:
        await require_checked(session, business_id)
    await session.execute(
        text(
            "insert into public.diary_settings (business_id, mode) values (:b, :mode) "
            "on conflict (business_id) do update set mode = excluded.mode, "
            "updated_at = now()"
        ),
        {"b": business_id, "mode": mode.value},
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.DIARY_MODE_CHANGED,
        target_type=AuditTarget.BUSINESS,
        target_id=business_id,
        payload={"mode": mode.value},
    )
    return await read_settings(session, business_id)


async def _employee_ids(
    session: AsyncSession, business_id: uuid.UUID
) -> set[uuid.UUID]:
    rows = await read_entries(session, business_id, EntryKind.EMPLOYEE)
    return {row.id for row in rows if isinstance(row, EmployeeEntry)}


async def read_staff(
    session: AsyncSession, business_id: uuid.UUID, now: datetime
) -> list[StaffView]:
    """Everyone, active first, then by name. A treatment or a linked employee the Brain
    no longer holds is left out, so what is shown can be saved as it is."""
    await require_role(session, business_id, MEMBERS)
    return await staff_rows(session, business_id, now)


async def staff_rows(
    session: AsyncSession, business_id: uuid.UUID, now: datetime
) -> list[StaffView]:
    """`read_staff` with no role check: only Row-Level Security limits it, so the
    caller has checked the membership (or is a job, T352)."""
    by = {"b": business_id}
    people = await session.execute(
        text(
            "select s.id, s.name, s.is_active, s.employee_id, "
            "(select count(*) from public.diary_appointments a "
            " where a.business_id = s.business_id and a.staff_id = s.id "
            " and a.status = 'booked' and a.ends_at > :now) as upcoming "
            "from public.diary_staff s where s.business_id = :b "
            "order by s.is_active desc, s.name, s.id"
        ),
        {**by, "now": now},
    )
    known = await read_services(session, business_id)
    employees = await _employee_ids(session, business_id)
    services: dict[uuid.UUID, list[uuid.UUID]] = {}
    for staff_id, service_id in await session.execute(
        text(
            "select staff_id, service_id from public.diary_staff_services "
            "where business_id = :b order by service_id"
        ),
        by,
    ):
        if service_id in known:
            services.setdefault(staff_id, []).append(service_id)
    hours: dict[uuid.UUID, list[Shift]] = {}
    for staff_id, weekday, starts, ends in await session.execute(
        text(
            "select staff_id, weekday, to_char(starts_at, 'HH24:MI'), "
            "to_char(ends_at, 'HH24:MI') from public.diary_staff_hours "
            "where business_id = :b order by weekday, starts_at"
        ),
        by,
    ):
        hours.setdefault(staff_id, []).append(
            Shift(weekday=weekday, starts_at=starts, ends_at=ends)
        )
    return [
        StaffView(
            id=row.id,
            name=row.name,
            is_active=row.is_active,
            employee_id=row.employee_id if row.employee_id in employees else None,
            service_ids=services.get(row.id, []),
            hours=hours.get(row.id, []),
            upcoming_appointments=row.upcoming,
        )
        for row in people
    ]


async def save_staff(
    session: AsyncSession,
    business_id: uuid.UUID,
    staff_id: uuid.UUID | None,
    data: StaffRequest,
    now: datetime,
    *,
    limit: int,
) -> StaffView:
    """Add a person (`staff_id` None) or replace one, with their treatments and hours.
    Making a person inactive keeps their appointments."""
    await require_role(session, business_id, MANAGERS)
    await take_write_lock(session, business_id)
    known = await read_services(session, business_id)
    if any(service not in known for service in data.service_ids):
        raise invalid("service_ids", "unknown", "a treatment is not in the Brain")
    if data.employee_id is not None and data.employee_id not in await _employee_ids(
        session, business_id
    ):
        raise invalid("employee_id", "unknown", "the employee is not in the Brain")
    fields = {
        "b": business_id,
        "name": data.name,
        "active": data.is_active,
        "employee": data.employee_id,
    }
    created = staff_id is None
    if staff_id is None:
        count = await session.scalar(
            text("select count(*) from public.diary_staff where business_id = :b"),
            {"b": business_id},
        )
        if (count or 0) >= limit:
            raise AppError(ErrorCode.ENTRY_LIMIT_REACHED, 409, "The list is full.")
        staff_id = await session.scalar(
            text(
                "insert into public.diary_staff "
                "(business_id, name, is_active, employee_id) "
                "values (:b, :name, :active, :employee) returning id"
            ),
            fields,
        )
    else:
        staff_id = await session.scalar(
            text(
                "update public.diary_staff set name = :name, is_active = :active, "
                "employee_id = :employee, updated_at = now() "
                "where business_id = :b and id = :id returning id"
            ),
            {**fields, "id": staff_id},
        )
    if staff_id is None:
        raise not_found()
    mine = {"b": business_id, "s": staff_id}
    for table in ("diary_staff_services", "diary_staff_hours"):
        await session.execute(
            text(
                f"delete from public.{table} where business_id = :b and staff_id = :s"
            ),
            mine,
        )
    if data.service_ids:
        await session.execute(
            text(
                "insert into public.diary_staff_services "
                "(business_id, staff_id, service_id) values (:b, :s, :service)"
            ),
            [{**mine, "service": service} for service in data.service_ids],
        )
    if data.hours:
        await session.execute(
            text(
                "insert into public.diary_staff_hours "
                "(business_id, staff_id, weekday, starts_at, ends_at) values "
                "(:b, :s, :weekday, cast(:starts_at as time), cast(:ends_at as time))"
            ),
            [{**mine, **shift.model_dump()} for shift in data.hours],
        )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.DIARY_STAFF_CREATED
        if created
        else AuditAction.DIARY_STAFF_UPDATED,
        target_type=AuditTarget.DIARY_STAFF,
        target_id=staff_id,
        payload={
            "active": data.is_active,
            "services": len(data.service_ids),
            "shifts": len(data.hours),
        },
    )
    return next(
        person
        for person in await read_staff(session, business_id, now)
        if person.id == staff_id
    )


async def staff_exists(
    session: AsyncSession, business_id: uuid.UUID, staff_id: uuid.UUID
) -> bool:
    return (
        await session.scalar(
            text("select 1 from public.diary_staff where business_id = :b and id = :s"),
            {"b": business_id, "s": staff_id},
        )
    ) is not None


async def read_time_off(
    session: AsyncSession, business_id: uuid.UUID, start: datetime, end: datetime
) -> list[TimeOffView]:
    """What overlaps `[start, end)`, earliest first."""
    await require_role(session, business_id, MEMBERS)
    return await time_off_rows(session, business_id, start, end)


async def time_off_rows(
    session: AsyncSession, business_id: uuid.UUID, start: datetime, end: datetime
) -> list[TimeOffView]:
    """`read_time_off` with no role check, as `staff_rows` is."""
    rows = await session.execute(
        text(
            "select id, staff_id, starts_at, ends_at from public.diary_time_off "
            "where business_id = :b and starts_at < :end and ends_at > :start "
            "order by starts_at, id"
        ),
        {"b": business_id, "start": start, "end": end},
    )
    return [TimeOffView.model_validate(dict(row)) for row in rows.mappings()]


async def add_time_off(
    session: AsyncSession,
    business_id: uuid.UUID,
    data: TimeOffRequest,
    now: datetime,
    *,
    limit: int,
) -> TimeOffAdded:
    """Block the time and say which booked appointments are inside it. It moves and
    cancels none of them. The same person and times again (a second click): the row that
    is there, and nothing written."""
    await require_role(session, business_id, MANAGERS)
    if data.ends_at <= now:  # it blocks nothing, and the count below would miss it
        raise invalid("ends_at", "past", "the time off has ended already")
    await take_write_lock(session, business_id)
    await refuse_paused(session, business_id)
    if data.staff_id is not None and not await staff_exists(
        session, business_id, data.staff_id
    ):
        raise invalid("staff_id", "unknown", "no such person")
    affected = await booked_between(
        session, business_id, data.starts_at, data.ends_at, staff_id=data.staff_id
    )
    there = await read_time_off(session, business_id, data.starts_at, data.ends_at)
    for off in there:
        if (off.staff_id, off.starts_at, off.ends_at) == (
            data.staff_id,
            data.starts_at,
            data.ends_at,
        ):
            return TimeOffAdded(time_off=off, affected=affected)
    count = await session.scalar(
        text(
            # Google's events that a switch brought (T354) are not the owner's list.
            "select count(*) from public.diary_time_off "
            "where business_id = :b and ends_at > :now and event_id is null"
        ),
        {"b": business_id, "now": now},
    )
    if (count or 0) >= limit:
        raise AppError(ErrorCode.ENTRY_LIMIT_REACHED, 409, "The list is full.")
    row = (
        (
            await session.execute(
                text(
                    "insert into public.diary_time_off "
                    "(business_id, staff_id, starts_at, ends_at) "
                    "values (:b, :staff, :start, :end) "
                    "returning id, staff_id, starts_at, ends_at"
                ),
                {
                    "b": business_id,
                    "staff": data.staff_id,
                    "start": data.starts_at,
                    "end": data.ends_at,
                },
            )
        )
        .mappings()
        .one()
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.DIARY_TIME_OFF_ADDED,
        target_type=AuditTarget.DIARY_TIME_OFF,
        target_id=row["id"],
        payload={"everyone": data.staff_id is None, "affected": len(affected)},
    )
    return TimeOffAdded(
        time_off=TimeOffView.model_validate(dict(row)), affected=affected
    )


async def remove_time_off(
    session: AsyncSession, business_id: uuid.UUID, time_off_id: uuid.UUID
) -> None:
    await require_role(session, business_id, MANAGERS)
    await take_write_lock(session, business_id)
    await refuse_paused(session, business_id)
    removed = await session.scalar(
        text(
            "delete from public.diary_time_off "
            "where business_id = :b and id = :id returning id"
        ),
        {"b": business_id, "id": time_off_id},
    )
    if removed is None:
        raise not_found()
    await record(
        session,
        business_id=business_id,
        action=AuditAction.DIARY_TIME_OFF_REMOVED,
        target_type=AuditTarget.DIARY_TIME_OFF,
        target_id=time_off_id,
        payload={},
    )

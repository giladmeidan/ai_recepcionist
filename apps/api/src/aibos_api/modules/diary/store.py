"""The diary's shared reads, its write lock and its refusals (T347)."""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail
from aibos_api.modules.brain.models import STORED, EntryKind, ServiceEntry
from aibos_api.modules.brain.service import read_entries
from aibos_api.modules.diary.models import AppointmentView, DiarySettings, Mode
from aibos_api.modules.identity.businesses import Role
from aibos_api.modules.integrations.availability import Interval

MEMBERS = frozenset(Role)
DESK = frozenset({Role.OWNER, Role.ADMINISTRATOR, Role.OPERATOR})
MANAGERS = frozenset({Role.OWNER, Role.ADMINISTRATOR})

_NO_OVERLAP = "diary_appointments_no_overlap"
_RULES = (
    "mode, paused_at, waitlist, template, min_notice_minutes, horizon_days, "
    "gap_minutes, step_minutes, cancel_until_minutes, customer_picks_staff, "
    "approval, questions"
)
_BOOKED_BETWEEN = (
    "business_id = :b and status = 'booked' "
    "and starts_at < :end and ends_at > :start "
    "and (cast(:staff as uuid) is null or staff_id = :staff)"
)
APPOINTMENT_COLUMNS = (
    "id, staff_id, service_id, service_name, starts_at, ends_at, customer_name, "
    "phone, status, answers, customer_change"
)


async def take_write_lock(session: AsyncSession, business_id: uuid.UUID) -> None:
    """One write at a time per business, so a check and the write after it are one step.
    The exclusion constraint holds without it; this is what makes the gap and the time
    off hold too when two people save together."""
    await session.execute(
        text("select pg_advisory_xact_lock(hashtext('diary.write'), hashtext(:b))"),
        {"b": str(business_id)},
    )


async def read_mode(session: AsyncSession, business_id: uuid.UUID) -> Mode:
    """Which calendar the business books in: what every chat asks before anything."""
    row = (
        await session.execute(
            text("select mode from public.diary_settings where business_id = :b"),
            {"b": business_id},
        )
    ).one_or_none()
    return Mode.GOOGLE if row is None else Mode(row.mode)


async def paused_since(
    session: AsyncSession, business_id: uuid.UUID
) -> datetime | None:
    """Since when the appointments stand still while they are copied back to Google
    (T354, `switch_back.py`); None: no pause. A write path asks it under the write
    lock, which starting the pause takes too: a change is copied, or it is refused."""
    return await session.scalar(  # type: ignore[no-any-return]
        text("select paused_at from public.diary_settings where business_id = :b"),
        {"b": business_id},
    )


async def refuse_paused(session: AsyncSession, business_id: uuid.UUID) -> None:
    if await paused_since(session, business_id) is not None:
        raise refused(
            ErrorCode.DIARY_PAUSED,
            "The appointments are being copied back to Google.",
        )


async def read_settings(session: AsyncSession, business_id: uuid.UUID) -> DiarySettings:
    """The business's mode and rules; `google` and the default rules with no row."""
    row = (
        (
            await session.execute(
                text(
                    f"select {_RULES} from public.diary_settings where business_id = :b"
                ),
                {"b": business_id},
            )
        )
        .mappings()
        .one_or_none()
    )
    return (
        DiarySettings()
        if row is None
        else DiarySettings.model_validate(dict(row), context=STORED)
    )


async def read_services(
    session: AsyncSession, business_id: uuid.UUID
) -> dict[uuid.UUID, ServiceEntry]:
    rows = await read_entries(session, business_id, EntryKind.SERVICE)
    return {row.id: row for row in rows if isinstance(row, ServiceEntry)}


def appointment_view(row: Any) -> AppointmentView:
    # Stored text was cleaned when it was written: read as it is.
    return AppointmentView.model_validate(
        {**row, "answers": row["answers"] or []}, context=STORED
    )


async def booked_between(
    session: AsyncSession,
    business_id: uuid.UUID,
    start: datetime,
    end: datetime,
    *,
    staff_id: uuid.UUID | None = None,
) -> list[AppointmentView]:
    """The booked appointments that overlap `[start, end)`, earliest first, whole: for
    the desk. A caller that only needs who is busy when takes `busy_between`."""
    result = await session.execute(
        text(
            f"select {APPOINTMENT_COLUMNS} from public.diary_appointments "
            f"where {_BOOKED_BETWEEN} order by starts_at, id"
        ),
        {
            "b": business_id,
            "start": start,
            "end": end,
            "staff": staff_id,
        },
    )
    return [appointment_view(row) for row in result.mappings().all()]


async def busy_between(
    session: AsyncSession,
    business_id: uuid.UUID,
    start: datetime,
    end: datetime,
    *,
    staff_id: uuid.UUID | None = None,
    without: uuid.UUID | None = None,
) -> dict[uuid.UUID, list[Interval]]:
    """When each person is booked in `[start, end)`, earliest first; nobody else is in
    it. No customer's name, phone or answers are read (T352). One row a person: a full
    salon's month is 20,000 appointments, and the waiting list reads it whole (T394)."""
    result = await session.execute(
        text(
            "select staff_id, array_agg(starts_at order by starts_at, id) as starts, "
            "array_agg(ends_at order by starts_at, id) as ends "
            f"from public.diary_appointments where {_BOOKED_BETWEEN} "
            "and (cast(:without as uuid) is null or id <> :without) "
            "group by staff_id"
        ),
        {
            "b": business_id,
            "start": start,
            "end": end,
            "staff": staff_id,
            "without": without,
        },
    )
    return {
        row.staff_id: [
            Interval(*times) for times in zip(row.starts, row.ends, strict=True)
        ]
        for row in result
    }


def is_overlap(error: IntegrityError) -> bool:
    """An exclusion violation (23P01) of the no-overlap constraint, nothing else."""
    driver = error.orig
    diag = getattr(driver, "diag", None)
    return (
        getattr(driver, "sqlstate", None) == "23P01"
        and getattr(diag, "constraint_name", None) == _NO_OVERLAP
    )


def not_found() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404, "Not found.")


def invalid(field: str, kind: str, message: str) -> AppError:
    """A 422 like the request validation's, for what only the database can tell."""
    return AppError(
        ErrorCode.VALIDATION_ERROR,
        422,
        "The input is not valid.",
        details=[ErrorDetail(loc=["body", field], msg=message, type=kind)],
    )


def refused(code: ErrorCode, message: str, kinds: Sequence[str] = ()) -> AppError:
    return AppError(
        code,
        409,
        message,
        details=[
            ErrorDetail(loc=["body", "starts_at"], msg=message, type=kind)
            for kind in kinds
        ]
        or None,
    )

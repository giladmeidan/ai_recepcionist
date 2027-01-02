"""How a booking or a move ends a waiting request (T394, ADR-046). It runs inside the
change's own transaction, after its one write: both are kept or neither.

A request of the same number and treatment ends when the new start is `inside` its days,
weekdays and hours, whoever the person is and whether or not the list is turned on. One
the desk saved from is named, and always ends.

Order of locks: the business's write lock, the appointment, the request, as
`private.erase_customer` takes the last two. It is one indexed read, and nothing more
when nobody waits. The worker reaches the requests only through two functions, and a
member through their own rights.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.diary.models import AppointmentView
from aibos_api.modules.diary.store import refused
from aibos_api.modules.diary.waitlist_match import Asked, inside
from aibos_api.modules.identity.businesses import business_zone, read_time_zone

_DAYS = "w.id, w.first_day, w.last_day, w.from_time, w.until_time, w.weekdays"


async def request_is_open(
    session: AsyncSession, business_id: uuid.UUID, waitlist_id: uuid.UUID
) -> bool:
    return (
        await session.scalar(
            text(
                "select 1 from public.diary_waitlist "
                "where business_id = :b and id = :id"
            ),
            {"b": business_id, "id": waitlist_id},
        )
    ) is not None


def request_gone() -> AppError:
    return refused(ErrorCode.WAITLIST_GONE, "The waiting request has ended.")


async def end_requests(
    session: AsyncSession,
    business_id: uuid.UUID,
    appointment: AppointmentView,
    *,
    saved_from: uuid.UUID | None = None,
    as_job: bool = False,
) -> int:
    """End what this booked appointment answers, and `saved_from` whatever it asks for.
    How many ended. Raises `waitlist_gone` if `saved_from` is not there any more: its
    caller's transaction, the booking included, is then rolled back."""
    values = {"b": business_id, "a": appointment.id}
    found = (
        await session.execute(
            text(f"select {_DAYS} from private.waitlist_asks(:a) w")
            if as_job
            else text(
                f"select {_DAYS} from public.diary_waitlist w "
                "join public.diary_appointments a on a.business_id = w.business_id "
                "and a.phone = w.phone and a.service_id = w.service_id "
                "where a.business_id = :b and a.id = :a"
            ),
            values,
        )
    ).all()
    ended = set() if saved_from is None else {saved_from}
    if found:
        zone = business_zone(await read_time_zone(session, business_id))
        for row in found:
            asked = Asked(
                id=row.id,
                first_day=row.first_day,
                last_day=row.last_day,
                from_time=row.from_time,
                until_time=row.until_time,
                weekdays=None if row.weekdays is None else frozenset(row.weekdays),
            )
            if inside(asked, appointment.starts_at, zone):
                ended.add(row.id)
    if not ended:
        return 0
    if as_job:
        count: int = (
            await session.execute(
                text("select private.waitlist_end(:a, cast(:ids as uuid[]))"),
                {"a": appointment.id, "ids": list(ended)},
            )
        ).scalar_one()
        return count
    gone = set(
        (
            await session.execute(
                text(
                    "delete from public.diary_waitlist "
                    "where business_id = :b and id = any(:ids) returning id"
                ),
                {"b": business_id, "ids": list(ended)},
            )
        ).scalars()
    )
    if saved_from is not None and saved_from not in gone:
        raise request_gone()
    return len(gone)

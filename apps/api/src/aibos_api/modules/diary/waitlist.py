"""The salon's waiting list over the stored diary (T394). What fits what is
`waitlist_match`'s; here is what is read and written, and who may.

Only open requests are kept, and nothing of a match: every read compares them with the
diary as it is now. With the list off, on Google or while the diary is paused, a read
looks at nothing and a write is refused. No name and no number is logged or put in the
audit.
"""

import asyncio
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from psycopg.types.multirange import Multirange
from psycopg.types.range import Range
from sqlalchemy import text
from sqlalchemy.exc import DataError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.settings import Settings
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.brain.models import ServiceEntry
from aibos_api.modules.diary.appointments import open_for_writing, person_days
from aibos_api.modules.diary.models import (
    AppointmentView,
    DiarySettings,
    Mode,
    Reason,
)
from aibos_api.modules.diary.staff import staff_rows
from aibos_api.modules.diary.store import (
    APPOINTMENT_COLUMNS,
    MANAGERS,
    MEMBERS,
    appointment_view,
    invalid,
    not_found,
    read_services,
    read_settings,
    refused,
)
from aibos_api.modules.diary.waitlist_match import (
    Coming,
    Openings,
    Person,
    Waiting,
    anybody_works,
    inside,
    is_open,
    order_key,
)
from aibos_api.modules.diary.waitlist_models import (
    CalledStretch,
    WaitlistAdded,
    WaitlistCallRequest,
    WaitlistCount,
    WaitlistFit,
    WaitlistRequest,
    WaitlistRow,
    WaitlistView,
)
from aibos_api.modules.identity.businesses import (
    business_zone,
    get_business,
    require_role,
)
from aibos_api.modules.integrations.availability import Interval

# A request ends at most this many days after the day it was made.
WAIT_DAYS = 30
# A member may insert an appointment at any finite time; a year the code cannot read
# would break the list (as in `gift_desk`).
_LATEST = datetime(2101, 1, 1, tzinfo=UTC)
_COLUMNS = (
    "id, customer_name, phone, service_id, staff_id, any_time, first_day, last_day, "
    "from_time, until_time, weekdays, called_at, called_times, created_at"
)


@dataclass(frozen=True)
class _Row:
    """An open request as stored, and the appointment of its customer there already."""

    waiting: Waiting
    customer_name: str
    phone: str
    called_at: datetime | None
    there: AppointmentView | None

    @property
    def coming(self) -> Coming | None:
        there = self.there
        return None if there is None else Coming(there.starts_at, there.ends_at)


@dataclass(frozen=True)
class _Salon:
    """What a look needs of the salon."""

    zone: ZoneInfo
    rules: DiarySettings
    services: Mapping[uuid.UUID, ServiceEntry]

    def minutes(self, row: _Row) -> int | None:
        """How long a start must be free: as long as the appointment there already,
        which the salon would move (it keeps its length), else as the treatment."""
        service = self.services.get(row.waiting.service_id)
        if service is None:
            return None
        if row.coming is not None:
            there = row.coming
            return (there.ends_at - there.starts_at) // timedelta(minutes=1)
        return service.duration_minutes


def _is_on(rules: DiarySettings) -> bool:
    return rules.mode is Mode.OWN and rules.paused_at is None and rules.waitlist


async def _salon(
    session: AsyncSession, business_id: uuid.UUID, rules: DiarySettings
) -> _Salon:
    business = await get_business(session, business_id)
    return _Salon(
        zone=business_zone(business.time_zone),
        rules=rules,
        services=await read_services(session, business_id),
    )


async def _open_to_write(session: AsyncSession, business_id: uuid.UUID) -> _Salon:
    """The role, the diary's write lock, its mode and pause, and the list's switch."""
    rules = await open_for_writing(session, business_id)
    if not rules.waitlist:
        raise refused(ErrorCode.WAITLIST_OFF, "The waiting list is turned off.")
    return await _salon(session, business_id, rules)


async def _rows(
    session: AsyncSession, business_id: uuid.UUID, now: datetime, zone: ZoneInfo
) -> list[_Row]:
    """The open requests. One that is over and not deleted yet is left out."""
    stored = (
        await session.execute(
            text(
                f"select {_COLUMNS} from public.diary_waitlist where business_id = :b"
            ),
            {"b": business_id},
        )
    ).all()
    if not stored:
        return []
    there: dict[tuple[str, uuid.UUID], AppointmentView] = {}
    visits = await session.execute(
        text(
            f"select {APPOINTMENT_COLUMNS} from public.diary_appointments "
            "where business_id = :b and status = 'booked' "
            "and starts_at >= :since and starts_at < :latest "
            "and phone = any(:phones) and service_id = any(:services) "
            "order by starts_at, id"
        ),
        {
            "b": business_id,
            "since": min(now, *(row.created_at for row in stored)),
            "latest": _LATEST,
            "phones": [row.phone for row in stored],
            "services": [row.service_id for row in stored],
        },
    )
    came: dict[tuple[str, uuid.UUID], datetime] = {}  # the last that started
    for visit in map(appointment_view, visits.mappings()):
        key = (visit.phone, visit.service_id)
        if visit.starts_at <= now:
            came[key] = visit.starts_at
        else:
            there.setdefault(key, visit)
    found: list[_Row] = []
    for row in stored:
        key = (row.phone, row.service_id)
        waiting = Waiting(
            id=row.id,
            service_id=row.service_id,
            staff_id=row.staff_id,
            any_time=row.any_time,
            first_day=row.first_day,
            last_day=row.last_day,
            from_time=row.from_time,
            until_time=row.until_time,
            weekdays=None if row.weekdays is None else frozenset(row.weekdays),
            called=[Interval(part.lower, part.upper) for part in row.called_times],
            created_at=row.created_at,
        )
        started_since = key in came and came[key] >= row.created_at
        if is_open(waiting, now, zone, started=started_since):
            found.append(
                _Row(
                    waiting=waiting,
                    customer_name=row.customer_name,
                    phone=row.phone,
                    called_at=row.called_at,
                    there=there.get(key),
                )
            )
    return found


async def _people(
    session: AsyncSession,
    business_id: uuid.UUID,
    services: set[uuid.UUID],
    now: datetime,
    zone: ZoneInfo,
) -> list[Person]:
    """The active people who do any of these treatments, in the diary's order, with all
    that takes their time in the coming month: one read for everybody."""
    people = [
        person
        for person in await staff_rows(session, business_id, now)
        if person.is_active and services.intersection(person.service_ids)
    ]
    today = now.astimezone(zone).date()
    days = await person_days(
        session,
        business_id,
        people,
        datetime.combine(today, time.min, tzinfo=zone),
        datetime.combine(today + timedelta(days=WAIT_DAYS + 1), time.min, tzinfo=zone),
    )
    return [
        Person(person.id, frozenset(person.service_ids), days[person.id])
        for person in people
    ]


def _openings(people: Sequence[Person], salon: _Salon, now: datetime) -> Openings:
    today = now.astimezone(salon.zone).date()
    return Openings(
        people,
        gap_minutes=salon.rules.gap_minutes,
        step_minutes=salon.rules.step_minutes,
        zone=salon.zone,
        now=now,
        last_day=today + timedelta(days=min(WAIT_DAYS, salon.rules.horizon_days)),
    )


def _view(row: _Row, openings: Openings, salon: _Salon) -> WaitlistRow:
    one = row.waiting
    fit = openings.first(one, salon.minutes(row), row.coming)
    return WaitlistRow(
        id=one.id,
        customer_name=row.customer_name,
        phone=row.phone,
        service_id=one.service_id,
        staff_id=one.staff_id,
        any_time=one.any_time,
        first_day=one.first_day,
        last_day=one.last_day,
        from_time=_clock(one.from_time),
        until_time=_clock(one.until_time),
        weekdays=None if one.weekdays is None else sorted(one.weekdays),
        called_at=row.called_at,
        called=[
            CalledStretch(
                starts_at=c.start.astimezone(salon.zone),
                ends_at=c.end.astimezone(salon.zone),
            )
            for c in one.called
        ],
        created_at=one.created_at,
        appointment=row.there,
        fit=None
        if fit is None
        else WaitlistFit(
            staff_id=fit.staff_id, starts_at=fit.starts_at, ends_at=fit.ends_at
        ),
    )


def _clock(at: time | None) -> str | None:
    return None if at is None else f"{at:%H:%M}"


def _time(at: str | None) -> time | None:
    return None if at is None else time.fromisoformat(at)


async def _look(
    people: Sequence[Person], rows: Sequence[_Row], salon: _Salon, now: datetime
) -> list[WaitlistRow]:
    """Pure work that can take a part of a second: a thread, so every other request goes
    on meanwhile."""

    def match() -> list[WaitlistRow]:
        openings = _openings(people, salon, now)
        return [_view(row, openings, salon) for row in rows]

    return await asyncio.to_thread(match)


async def read_waitlist(
    session: AsyncSession, business_id: uuid.UUID, now: datetime
) -> WaitlistView:
    await require_role(session, business_id, MEMBERS)
    rules = await read_settings(session, business_id)
    if not _is_on(rules):
        return WaitlistView(on=False, rows=[])
    salon = await _salon(session, business_id, rules)
    rows = await _rows(session, business_id, now, salon.zone)
    if not rows:
        return WaitlistView(on=True, rows=[])
    rows.sort(key=lambda row: order_key(row.waiting, row.coming, salon.zone))
    asked = {row.waiting.service_id for row in rows}
    people = await _people(session, business_id, asked, now, salon.zone)
    views = await _look(people, rows, salon, now)
    views.sort(key=lambda view: view.fit is None)  # stable: each part keeps its order
    return WaitlistView(on=True, rows=views)


async def count_waitlist(
    session: AsyncSession, business_id: uuid.UUID, now: datetime
) -> WaitlistCount:
    rows = (await read_waitlist(session, business_id, now)).rows
    return WaitlistCount(
        waiting=len(rows), fits=sum(row.fit is not None for row in rows)
    )


def _days_of(data: WaitlistRequest, today: date) -> tuple[date, date]:
    """The days that are stored: from today, to a month ahead at most."""
    last = today + timedelta(days=WAIT_DAYS)
    first_day, last_day = data.first_day or today, data.last_day or last
    if last_day < today:
        raise invalid("last_day", "past", "the days have passed")
    if first_day > last:
        raise invalid("first_day", "too_far", f"must be within {WAIT_DAYS} days")
    return max(first_day, today), min(last_day, last)


async def add_request(
    session: AsyncSession,
    business_id: uuid.UUID,
    data: WaitlistRequest,
    now: datetime,
    *,
    settings: Settings,
) -> WaitlistAdded:
    """Write a request down. One of the same number and treatment is replaced, in this
    transaction."""
    salon = await _open_to_write(session, business_id)
    first_day, last_day = _days_of(data, now.astimezone(salon.zone).date())
    service = salon.services.get(data.service_id)
    if service is None:
        raise invalid("service_id", "unknown", "the treatment is not in the Brain")
    if service.duration_minutes is None:
        raise invalid("service_id", "no_length", "the treatment has no length")
    asked = Waiting(
        id=uuid.uuid4(),
        service_id=data.service_id,
        staff_id=data.staff_id,
        any_time=data.any_time,
        first_day=first_day,
        last_day=last_day,
        from_time=_time(data.from_time),
        until_time=_time(data.until_time),
        weekdays=None if data.weekdays is None else frozenset(data.weekdays),
        called=(),
        created_at=now,
    )
    people = await _people(session, business_id, {data.service_id}, now, salon.zone)
    if data.staff_id is not None and all(p.id != data.staff_id for p in people):
        raise await _not_offered(session, business_id, data.staff_id, now)
    if not anybody_works(people, asked, salon.zone, now):
        raise invalid("first_day", "nobody_works", "nobody works on any of these days")
    same = (data.phone, data.service_id)
    others, replaced = 0, False
    for row in await _rows(session, business_id, now, salon.zone):
        if (row.phone, row.waiting.service_id) == same:
            replaced = True
        else:
            others += 1
    if others >= settings.diary_waitlist_limit:
        raise AppError(ErrorCode.ENTRY_LIMIT_REACHED, 409, "The list is full.")
    await _store(session, business_id, asked, data)
    await record(
        session,
        business_id=business_id,
        action=AuditAction.DIARY_WAITLIST_ADDED,
        target_type=AuditTarget.DIARY_WAITLIST,
        target_id=asked.id,
        payload={
            "service_id": str(data.service_id),
            "any_time": data.any_time,
            "replaced": replaced,
        },
    )
    stored = await _find(session, business_id, asked.id, now, salon.zone)
    (view,) = await _look(people, [stored], salon, now)
    return WaitlistAdded(row=view, replaced=replaced)


async def _not_offered(
    session: AsyncSession, business_id: uuid.UUID, staff_id: uuid.UUID, now: datetime
) -> AppError:
    """Why the named person is not among those who do the treatment."""
    everyone = {
        person.id: person for person in await staff_rows(session, business_id, now)
    }
    if staff_id not in everyone:
        return invalid("staff_id", "unknown", "no such person")
    reason = Reason.SERVICE if everyone[staff_id].is_active else Reason.INACTIVE
    return invalid("staff_id", reason.value, "the person does not do this treatment")


async def _store(
    session: AsyncSession, business_id: uuid.UUID, one: Waiting, data: WaitlistRequest
) -> None:
    key = {"b": business_id, "phone": data.phone, "service": one.service_id}
    await session.execute(
        text(
            "delete from public.diary_waitlist where business_id = :b "
            "and phone = :phone and service_id = :service"
        ),
        key,
    )
    try:
        async with session.begin_nested():
            await session.execute(
                text(
                    "insert into public.diary_waitlist (business_id, id, "
                    "customer_name, phone, service_id, staff_id, any_time, first_day, "
                    "last_day, from_time, until_time, weekdays, created_at, "
                    "updated_at) "
                    "values (:b, :id, :name, :phone, :service, :staff, :any_time, "
                    ":first_day, :last_day, :from_time, :until_time, "
                    "cast(:weekdays as smallint[]), :now, :now)"
                ),
                {
                    **key,
                    "id": one.id,
                    "name": data.customer_name,
                    "staff": one.staff_id,
                    "any_time": one.any_time,
                    "first_day": one.first_day,
                    "last_day": one.last_day,
                    "from_time": one.from_time,
                    "until_time": one.until_time,
                    "weekdays": one.weekdays and sorted(one.weekdays),
                    "now": one.created_at,
                },
            )
    except DataError:
        # A value the database cannot read: its message quotes it (T352).
        raise invalid("request", "value", "a value the list cannot store") from None


async def _find(
    session: AsyncSession,
    business_id: uuid.UUID,
    waitlist_id: uuid.UUID,
    now: datetime,
    zone: ZoneInfo,
) -> _Row:
    """One of the open requests; 404 for one that is over, or not there."""
    for row in await _rows(session, business_id, now, zone):
        if row.waiting.id == waitlist_id:
            return row
    raise not_found()


async def mark_called(
    session: AsyncSession,
    business_id: uuid.UUID,
    waitlist_id: uuid.UUID,
    data: WaitlistCallRequest,
    now: datetime,
) -> WaitlistRow:
    """Mark the whole free stretch the shown start is in as phoned about, or take that
    mark back. A time that has gone meanwhile is marked all the same. Stretches that
    have passed are dropped. The hour of a call is stored once for the row, so after a
    mark is taken back nobody knows whose it was: it goes."""
    salon = await _open_to_write(session, business_id)
    row = await _find(session, business_id, waitlist_id, now, salon.zone)
    one = row.waiting
    if data.called and not inside(one, data.starts_at, salon.zone):
        raise invalid("starts_at", "outside", "not a time the customer waits for")
    people = await _people(session, business_id, {one.service_id}, now, salon.zone)
    called_at = row.called_at
    if data.called:
        stretch = await asyncio.to_thread(
            lambda: _openings(people, salon, now).stretch(
                one, salon.minutes(row), row.coming, data.starts_at
            )
        )
        called, called_at = [*one.called, stretch], now
    else:
        called = [c for c in one.called if not c.start <= data.starts_at < c.end]
        if len(called) < len(one.called):
            called_at = None
    called = [c for c in called if c.end > now]
    await _save_called(
        session,
        business_id,
        one.id,
        called,
        called_at=called_at if called else None,
        now=now,
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.DIARY_WAITLIST_CALLED,
        target_type=AuditTarget.DIARY_WAITLIST,
        target_id=one.id,
        payload={"called": data.called},
    )
    stored = await _find(session, business_id, one.id, now, salon.zone)
    (view,) = await _look(people, [stored], salon, now)
    return view


async def _save_called(
    session: AsyncSession,
    business_id: uuid.UUID,
    waitlist_id: uuid.UUID,
    called: Sequence[Interval],
    *,
    called_at: datetime | None,
    now: datetime,
) -> None:
    times: Multirange[Any] = Multirange([Range(c.start, c.end) for c in called])
    await session.execute(
        text(
            "update public.diary_waitlist set called_at = :at, "
            "called_times = cast(:times as tstzmultirange), updated_at = :now "
            "where business_id = :b and id = :id"
        ),
        {
            "b": business_id,
            "id": waitlist_id,
            "at": called_at,
            "times": times,
            "now": now,
        },
    )


async def remove_request(
    session: AsyncSession, business_id: uuid.UUID, waitlist_id: uuid.UUID
) -> None:
    await _open_to_write(session, business_id)
    removed = await session.scalar(
        text(
            "delete from public.diary_waitlist "
            "where business_id = :b and id = :id returning id"
        ),
        {"b": business_id, "id": waitlist_id},
    )
    if removed is None:
        raise not_found()
    await record(
        session,
        business_id=business_id,
        action=AuditAction.DIARY_WAITLIST_REMOVED,
        target_type=AuditTarget.DIARY_WAITLIST,
        target_id=waitlist_id,
        payload={},
    )


async def switch_waitlist(
    session: AsyncSession, business_id: uuid.UUID, on: bool
) -> DiarySettings:
    """Turn the list on or off. Off keeps the open requests; the same again writes
    nothing."""
    await require_role(session, business_id, MANAGERS)
    rules = await open_for_writing(session, business_id)
    if rules.waitlist is on:
        return rules
    await session.execute(
        text(
            "update public.diary_settings set waitlist = :on, updated_at = now() "
            "where business_id = :b"
        ),
        {"b": business_id, "on": on},
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.DIARY_WAITLIST_SWITCHED,
        target_type=AuditTarget.BUSINESS,
        target_id=business_id,
        payload={"on": on},
    )
    return await read_settings(session, business_id)

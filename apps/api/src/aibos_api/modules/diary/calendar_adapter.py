"""Our diary behind `PeopleCalendarPort` (T352, ADR-046): how the receptionist's tools
look and book in it. `tools` imports no `diary`: whoever makes a turn builds this and
hands it over as the calendar.

EACH CALL IS ITS OWN SHORT TRANSACTION, from `scope`: the worker's job scope for the
business (`as_job=True`) or a member's (the playground). The caller holds none while it
waits (ADR-030). A result is returned only after its transaction committed.

THE REQUEST KEY IS MADE BY CODE from the event id, which code made from the booking key:
the same yes again is the same appointment, and `read_booking` finds it. A move keeps
both, so a move and a cancellation name the appointment by the event id too (T353).

WHAT IS KNOWN AFTER A FAILURE. A rule's refusal is raised inside the transaction, so
nothing was written (`SLOT_TAKEN`, `PeopleRefused`, `BAD_REQUEST`). Anything else, a
failed commit among it, is `UNAVAILABLE`: unknown. No error, log line or traceback here
carries the database's message: it can quote the row it refused."""

import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError
from aibos_api.modules.diary.appointments import customer_bounds
from aibos_api.modules.diary.customer import (
    DiaryRefused,
    Refusal,
    Standing,
    Treatment,
    appointment_by_key,
    appointments_by_key,
    customer_book,
    customer_cancel,
    customer_look,
    customer_move,
    customer_rules,
    customer_team,
    customer_upcoming,
)
from aibos_api.modules.diary.models import (
    AppointmentAnswer,
    AppointmentStatus,
    AppointmentView,
    CustomerBooking,
    Mode,
)
from aibos_api.modules.diary.store import paused_since, read_mode
from aibos_api.modules.identity.businesses import business_zone
from aibos_api.modules.integrations.calendar_choice import DiaryHas
from aibos_api.modules.integrations.calendar_port import (
    BusyInterval,
    CalendarCapabilities,
    CalendarCode,
    CalendarError,
    CalendarEvent,
    EventState,
    OwnAppointment,
    PeopleCode,
    PeopleLook,
    PeopleRefused,
    PeopleRules,
    PersonAnswer,
    PersonBooking,
    PersonTimes,
    TeamMember,
    TreatmentAsk,
)

__all__ = ["DiaryCalendar", "OwnDiaries", "request_key_of"]

logger = logging.getLogger(__name__)

# Fixed for ever: a changed value would forget which appointment an event id made.
_REQUEST_KEYS = uuid.UUID("5f0c2a9e-7d1b-4c58-9b43-1e6a0d2f8c31")
_TAKEN = (Refusal.TAKEN, Refusal.NOT_FREE)


def request_key_of(event_id: str) -> uuid.UUID:
    """The diary's request key of the booking with this event id."""
    return uuid.uuid5(_REQUEST_KEYS, event_id)


class DiaryCalendar:
    """One business's diary. Not Google's kind of calendar: it takes no bare event and
    removes none, so the port's `free_busy`, `create_event`, `read_event_state` and
    `delete_event` are refused."""

    capabilities = CalendarCapabilities(
        provider="diary",
        free_busy=False,
        create_event=False,
        refuses_overlap=True,
        people=True,
    )

    def __init__(
        self,
        scope: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        business_id: uuid.UUID,
        *,
        as_job: bool,
    ) -> None:
        self._scope, self._business_id, self._as_job = scope, business_id, as_job

    async def rules(self) -> PeopleRules:
        async def read(session: AsyncSession) -> PeopleRules:
            rules = await customer_rules(
                session, self._business_id, as_job=self._as_job
            )
            return PeopleRules(rules.customer_picks_staff, tuple(rules.questions))

        return await self._in_transaction(read)

    async def team(self, now: datetime) -> tuple[TeamMember, ...]:
        async def read(session: AsyncSession) -> tuple[TeamMember, ...]:
            people = await customer_team(
                session, self._business_id, now, as_job=self._as_job
            )
            return tuple(
                TeamMember(p.id, p.name, frozenset(p.service_ids)) for p in people
            )

        return await self._in_transaction(read)

    async def look(
        self,
        ask: TreatmentAsk,
        first_day: date,
        last_day: date,
        *,
        now: datetime,
        verified_phone: str | None,
        moving: str | None = None,
    ) -> PeopleLook:
        async def read(session: AsyncSession) -> PeopleLook:
            found = await customer_look(
                session,
                self._business_id,
                _treatment(ask),
                first_day,
                last_day,
                now,
                verified_phone=verified_phone,
                as_job=self._as_job,
                moving=None if moving is None else request_key_of(moving),
            )
            zone = business_zone(ask.time_zone)
            return PeopleLook(
                found.rules.customer_picks_staff,
                customer_bounds(found.rules, now, zone)[1],
                tuple(
                    PersonTimes(p.staff_id, p.name, p.starts, p.booked)
                    for p in found.people
                ),
            )

        return await self._in_transaction(read)

    async def book(
        self,
        ask: TreatmentAsk,
        *,
        event_id: str,
        person_id: uuid.UUID,
        start: datetime,
        customer_name: str,
        phone: str,
        answers: Sequence[PersonAnswer],
        now: datetime,
        verified_phone: str | None,
    ) -> PersonBooking:
        try:
            booking = CustomerBooking(
                request_key=request_key_of(event_id),
                staff_id=person_id,
                starts_at=start,
                customer_name=customer_name,
                phone=phone,
                answers=[
                    AppointmentAnswer(question=a.question, answer=a.answer)
                    for a in answers
                ],
            )
        except ValueError:
            # The error quotes the customer's words: it goes no further.
            raise CalendarError(CalendarCode.BAD_REQUEST) from None

        async def write(session: AsyncSession) -> AppointmentView:
            made, _ = await customer_book(
                session,
                self._business_id,
                _treatment(ask),
                booking,
                now,
                verified_phone=verified_phone,
                as_job=self._as_job,
            )
            return made

        return _booking(event_id, await self._in_transaction(write))

    async def read_booking(self, event_id: str) -> PersonBooking | None:
        made = await self._appointment(event_id)
        return None if made is None else _booking(event_id, made)

    async def has(self, event_ids: Sequence[str]) -> DiaryHas:
        """`integrations.calendar_choice.DiaryRecord`."""
        by_key = {request_key_of(event_id): event_id for event_id in event_ids}

        async def read(session: AsyncSession) -> DiaryHas:
            found = await appointments_by_key(
                session, self._business_id, by_key.keys(), as_job=self._as_job
            )
            mode = await read_mode(session, self._business_id)
            return DiaryHas(
                mode is Mode.OWN,
                {
                    by_key[key]: PersonBooking(
                        by_key[key],
                        kept.starts_at,
                        kept.ends_at,
                        kept.staff_id,
                        kept.booked,
                        kept.customer_change,
                    )
                    for key, kept in found.items()
                },
            )

        return await self._in_transaction(read)

    async def upcoming(
        self, event_ids: Sequence[str], *, now: datetime
    ) -> tuple[OwnAppointment, ...]:
        by_key = {request_key_of(event_id): event_id for event_id in event_ids}
        if not by_key:
            return ()

        async def read(session: AsyncSession) -> tuple[OwnAppointment, ...]:
            found = await customer_upcoming(
                session, self._business_id, list(by_key), now, as_job=self._as_job
            )
            return tuple(
                OwnAppointment(
                    by_key[a.request_key],
                    a.starts_at,
                    a.ends_at,
                    a.staff_id,
                    a.person_name,
                    a.service_id,
                    a.service_name,
                    a.changeable,
                )
                for a in found
            )

        return await self._in_transaction(read)

    async def move(
        self,
        ask: TreatmentAsk,
        *,
        event_id: str,
        shown_person_id: uuid.UUID,
        shown_start: datetime,
        person_id: uuid.UUID,
        start: datetime,
        now: datetime,
        verified_phone: str | None,
    ) -> PersonBooking:
        # A time with no offset would be read in this machine's own zone.
        if shown_start.tzinfo is None or start.tzinfo is None:
            raise CalendarError(CalendarCode.BAD_REQUEST)

        async def write(session: AsyncSession) -> AppointmentView:
            moved, _ = await customer_move(
                session,
                self._business_id,
                _treatment(ask),
                request_key_of(event_id),
                Standing(shown_person_id, shown_start),
                person_id,
                start,
                now,
                verified_phone=verified_phone,
                as_job=self._as_job,
            )
            return moved

        return _booking(event_id, await self._in_transaction(write))

    async def cancel(
        self,
        *,
        event_id: str,
        shown_person_id: uuid.UUID,
        shown_start: datetime,
        now: datetime,
    ) -> PersonBooking:
        if shown_start.tzinfo is None:
            raise CalendarError(CalendarCode.BAD_REQUEST)

        async def write(session: AsyncSession) -> AppointmentView:
            gone, _ = await customer_cancel(
                session,
                self._business_id,
                request_key_of(event_id),
                Standing(shown_person_id, shown_start),
                now,
                as_job=self._as_job,
            )
            return gone

        return _booking(event_id, await self._in_transaction(write))

    async def get_event(self, event_id: str) -> CalendarEvent | None:
        """A booked appointment only: a cancelled one is gone."""
        made = await self._appointment(event_id)
        if made is None or made.status is not AppointmentStatus.BOOKED:
            return None
        return CalendarEvent(event_id, made.starts_at, made.ends_at, made.service_name)

    async def free_busy(self, start: datetime, end: datetime) -> list[BusyInterval]:
        raise CalendarError(CalendarCode.BAD_REQUEST)

    async def create_event(
        self,
        *,
        event_id: str,
        start: datetime,
        end: datetime,
        summary: str,
        description: str | None = None,
    ) -> CalendarEvent:
        raise CalendarError(CalendarCode.BAD_REQUEST)

    async def read_event_state(self, event_id: str) -> EventState | None:
        raise CalendarError(CalendarCode.BAD_REQUEST)

    async def delete_event(self, event_id: str, *, version: str) -> bool:
        raise CalendarError(CalendarCode.BAD_REQUEST)

    async def _appointment(self, event_id: str) -> AppointmentView | None:
        async def read(session: AsyncSession) -> AppointmentView | None:
            return await appointment_by_key(
                session,
                self._business_id,
                request_key_of(event_id),
                as_job=self._as_job,
            )

        return await self._in_transaction(read)

    async def _in_transaction[T](
        self, work: Callable[[AsyncSession], Awaitable[T]]
    ) -> T:
        try:
            async with self._scope() as session:
                result = await work(session)
        except DiaryRefused as refused:
            if refused.reason in _TAKEN:
                raise CalendarError(CalendarCode.SLOT_TAKEN) from None
            raise PeopleRefused(PeopleCode[refused.reason.name]) from None
        except AppError:
            # A role or a value the diary refuses, raised before the commit.
            raise CalendarError(CalendarCode.BAD_REQUEST) from None
        except Exception as error:  # noqa: BLE001 - unknown, and quoted nowhere
            logger.warning("diary call failed: %s", type(error).__name__)
            raise CalendarError(CalendarCode.UNAVAILABLE) from None
        return result


class OwnDiaries:
    """The diaries as `CalendarDirectory` asks them (`integrations.calendars.Diaries`):
    `as_job` for the worker's job principal, not for a member (the playground)."""

    def __init__(self, *, as_job: bool) -> None:
        self._as_job = as_job

    async def in_use(self, session: AsyncSession, business_id: uuid.UUID) -> bool:
        return await read_mode(session, business_id) is Mode.OWN

    async def paused(self, session: AsyncSession, business_id: uuid.UUID) -> bool:
        return await paused_since(session, business_id) is not None

    def calendar(
        self,
        scope: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        business_id: uuid.UUID,
    ) -> DiaryCalendar:
        return DiaryCalendar(scope, business_id, as_job=self._as_job)


def _treatment(ask: TreatmentAsk) -> Treatment:
    return Treatment(ask.service_id, ask.name, ask.duration_minutes, ask.time_zone)


def _booking(event_id: str, made: AppointmentView) -> PersonBooking:
    return PersonBooking(
        event_id,
        made.starts_at,
        made.ends_at,
        made.staff_id,
        made.status is AppointmentStatus.BOOKED,
        None if made.customer_change is None else made.customer_change.value,
    )

"""A salon moves from Google to our own diary (T354 step 2, ADR-046), on a throwaway
database and the fake Google, with no route.

Every booking here is the receptionist's own `create_booking`, in a calendar the turn
was handed by the real directory, through the real Google adapter. By the brief's
criteria: 1 what moves; 2 a person for each, and two at one hour; 3 a change since the
list, and a failure at any write; 4 the race of a booking and a switch, on connections
of their own; 11 the roles; 12 no name, phone or title where it must not be. The rows of
`diary_copies` are the isolation matrix's."""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.core.errors import AppError
from aibos_api.core.jobs.business import JobScope, business_scope
from aibos_api.modules.diary import switch as switch_module
from aibos_api.modules.diary.calendar_adapter import OwnDiaries, request_key_of
from aibos_api.modules.diary.customer import Treatment, customer_look, customer_upcoming
from aibos_api.modules.diary.models import (
    DiarySettings,
    Mode,
    TimeOffRequest,
)
from aibos_api.modules.diary.staff import add_time_off
from aibos_api.modules.diary.switch import (
    SwitchReason,
    SwitchRefused,
    switch_list,
    switch_to_own,
)
from aibos_api.modules.diary.switch_models import (
    BlockFor,
    EventChoice,
    PersonChoice,
    SwitchList,
    SwitchPress,
)
from aibos_api.modules.integrations.calendar_port import CalendarPort
from aibos_api.modules.integrations.calendars import CalendarDirectory, demo_directory
from aibos_api.modules.integrations.fake_google import FakeEvent
from aibos_api.modules.integrations.google_calendar import GoogleCalendar
from aibos_api.modules.tools import ToolOutcome, execute_calendar_tool
from aibos_api.modules.tools.switch_reads import SwitchBookings
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_booking_tools import NAME, PHONE, World, body
from tests.integration.test_businesses import (
    AuthUsers,
    Target,
    throwaway,
    worker_engine,
)
from tests.integration.test_google_booking import (
    Google,
    engine,
    google_built,
    sessions,
    throwaway_db,
)
from tests.support.booking_world import HAIRCUT, MONDAY_MORNING, TUESDAY, at
from tests.support.diary_mode import set_mode
from tests.support.throwaway_db import JobPrincipal

__all__ = ["engine", "google_built", "sessions", "throwaway", "throwaway_db"]

pytestmark = pytest.mark.anyio

ZONE = ZoneInfo("Asia/Jerusalem")
TITLE = "רופא שיניים של אורית"
# What a move writes; none of it may be there after a refusal.
WRITTEN = ("diary_appointments", "diary_time_off", "diary_settings", "audit_events")


class Salon:
    """`Google`'s business, connected, with Noa and Dana in the diary: both do the
    haircut, every day from 09:00 to 17:00."""

    def __init__(self, google: Google) -> None:
        self.google, self.fake, self.target = google, google.fake, google.target
        self.world, self.business = google.world, google.business
        self.settings = google.target.settings.model_copy(update={"app_env": "local"})
        self.now = MONDAY_MORNING
        self.directory = CalendarDirectory(
            lambda _business: None,
            google=google.google,
            diaries=OwnDiaries(as_job=False),
        )
        self.target.sql(
            "insert into public.services (business_id, id, name, duration_minutes) "
            f"values ('{self.business}', '{HAIRCUT}', 'תספורת אישה', 60)"
        )
        self.noa, self.dana = self.person("נועה"), self.person("דנה")

    def person(self, name: str, *, active: bool = True) -> uuid.UUID:
        made = uuid.uuid4()
        self.target.sql(
            "insert into public.diary_staff (business_id, id, name, is_active) values "
            f"('{self.business}', '{made}', '{name}', {active}); "
            "insert into public.diary_staff_services (business_id, staff_id, "
            f"service_id) values ('{self.business}', '{made}', '{HAIRCUT}'); "
            "insert into public.diary_staff_hours (business_id, staff_id, weekday, "
            f"starts_at, ends_at) select '{self.business}', '{made}', d, '09:00', "
            "'17:00' from generate_series(0, 6) d"
        )
        return made

    # --- the receptionist ---

    async def calendar(self) -> CalendarPort | None:
        """What a turn that starts now is handed."""

        async def nothing() -> list[Any]:
            return []

        return await self.directory.prepare(
            self.business, nothing, scope=self.google.scope()
        )

    async def book(
        self,
        hour: int,
        *,
        calendar: CalendarPort | None = None,
        day: date = TUESDAY,
        **more: Any,
    ) -> ToolOutcome:
        """A new chat's customer says yes to a haircut at `hour`."""
        chat = more.pop("chat", None) or await self.world.conversation()
        held = calendar or await self.calendar()
        return await self.world.book(
            chat,
            start=at(day, hour),
            context=self.world.context(chat, calendar=held, **more),
        )

    async def booked(self, hour: int, **more: Any) -> tuple[uuid.UUID, str]:
        """The id of a booking that was made, and its event id."""
        outcome = await self.book(hour, **more)
        assert outcome.outcome == "booked" and outcome.result_id is not None
        (event_id,) = self.target.sql(
            f"select event_id from public.bookings where id = '{outcome.result_id}'"
        )
        return outcome.result_id, event_id

    def limits(self, **values: float) -> None:
        """The switch's limits as an operator sets them, past their bounds too."""
        self.settings = self.settings.model_copy(
            update={f"diary_switch_{name}": value for name, value in values.items()}
        )

    # --- the owner ---

    def writes(
        self,
        event_id: str,
        start: datetime,
        *,
        hours: float = 1,
        title: str = TITLE,
        **fields: Any,
    ) -> FakeEvent:
        """An event of the owner's own in Google."""
        made = FakeEvent(
            event_id,
            start.astimezone(UTC),
            (start + timedelta(hours=hours)).astimezone(UTC),
            title,
            "Asia/Jerusalem",
            **fields,
        )
        self.fake.events[event_id] = made
        return made

    def _parts(self, user: uuid.UUID | None) -> dict[str, Any]:
        return {
            "scope": self.google.scope(user),
            "business_id": self.business,
            "google": self.google.google,
            "bookings": SwitchBookings(),
            "settings": self.settings,
        }

    async def look(self, *, user: uuid.UUID | None = None, **more: Any) -> SwitchList:
        return await switch_list(now=self.now, **{**self._parts(user), **more})

    async def press(
        self, press: SwitchPress, *, user: uuid.UUID | None = None, **more: Any
    ) -> DiarySettings | SwitchList:
        return await switch_to_own(
            press=press, now=self.now, **{**self._parts(user), **more}
        )

    async def move(self, *people: uuid.UUID) -> None:
        """Look and press, each appointment to the next of `people`."""
        seen = await self.look()
        done = await self.press(decided(seen, *people))
        assert isinstance(done, DiarySettings) and done.mode is Mode.OWN

    async def back(self) -> None:
        """Google again with no copy: what was there then is Google's only."""
        set_mode(self.target.sql, self.business, "google")

    async def other_account(self) -> None:
        """The owner connects another Google account, which has none of the events."""
        self.fake.email, self.fake.events = "somebody.else@example.com", {}
        await self.google.connect()

    # --- what is there ---

    def mode(self) -> str:
        found = self.target.sql("select mode from public.diary_settings")
        return found[0] if found else "google"

    def appointments(self) -> list[str]:
        return self.target.sql(
            "select staff_id || ' ' || to_char(starts_at at time zone "
            "'Asia/Jerusalem', 'MM-DD HH24:MI') || '-' || to_char(ends_at at time "
            "zone 'Asia/Jerusalem', 'HH24:MI') || ' ' || status "
            "from public.diary_appointments order by starts_at, staff_id"
        )

    def blocks(self) -> list[str]:
        return self.target.sql(
            "select coalesce(staff_id::text, 'everyone') || ' ' || to_char(starts_at "
            "at time zone 'Asia/Jerusalem', 'MM-DD HH24:MI') || '-' || to_char(ends_at "
            "at time zone 'Asia/Jerusalem', 'HH24:MI') "
            "from public.diary_time_off order by starts_at, staff_id"
        )

    def state(self) -> dict[str, list[str]]:
        """Every row a move could write, as it is."""
        return {
            table: self.target.sql(
                f"select row_to_json(t)::text from public.{table} t order by 1"
            )
            for table in WRITTEN
        }


def decided(
    seen: SwitchList, *people: uuid.UUID, events: list[EventChoice] | None = None
) -> SwitchPress:
    return SwitchPress(
        seen_at=seen.seen_at,
        fingerprint=seen.fingerprint,
        appointments=[
            PersonChoice(id=a.id, staff_id=people[n % len(people)])
            for n, a in enumerate(seen.appointments)
        ],
        events=events or [],
    )


@pytest.fixture
async def salon(
    throwaway: Target,
    sessions: SessionFactory,
    engine: AsyncEngine,
    auth_users: AuthUsers,
) -> Salon:
    google = Google(
        World(throwaway, sessions, engine, auth_users), auth_users, sessions
    )
    await google.connect()
    return Salon(google)


async def refused(call: Awaitable[Any]) -> SwitchRefused:
    with pytest.raises(SwitchRefused) as error:
        await call
    return error.value


# --- criterion 1: what moves ---


async def test_everything_ahead_moves_at_the_time_google_has_it(
    salon: Salon, caplog: pytest.LogCaptureFixture
) -> None:
    """Three of hers (one moved by the owner), two events and a weekly series."""
    caplog.set_level(logging.DEBUG)
    first, second, third = [(await salon.booked(hour))[1] for hour in (9, 10, 11)]
    wednesday = TUESDAY + timedelta(days=1)
    salon.fake.events[second].edit(start=at(wednesday, 13), end=at(wednesday, 15))
    salon.writes("lunch", at(TUESDAY, 13))
    salon.writes("noasclass", at(TUESDAY, 14))
    salon.writes("meeting", at(wednesday, 9), recurrence=("RRULE:FREQ=WEEKLY;COUNT=3",))
    salon.writes("maybe", at(TUESDAY, 16), transparent=True)
    google_before = {k: replace(e) for k, e in salon.fake.events.items()}

    seen = await salon.look()
    assert [(a.starts_at, a.ends_at, a.staff_id) for a in seen.appointments] == [
        (at(TUESDAY, 9), at(TUESDAY, 10), None),  # two could do it: nobody is guessed
        (at(TUESDAY, 11), at(TUESDAY, 12), None),
        (at(wednesday, 13), at(wednesday, 15), None),
    ]
    assert seen.appointments[0].customer_name == NAME
    assert [(e.key, e.title, e.times) for e in seen.events] == [
        ("lunch", TITLE, 1),
        ("noasclass", TITLE, 1),
        ("meeting", TITLE, 3),
    ]
    assert seen.until - seen.seen_at == timedelta(days=180)
    assert (seen.google_read, seen.gone, seen.not_read) == (True, [], [])
    assert (
        TITLE not in repr(seen) and NAME not in repr(seen) and PHONE not in repr(seen)
    )

    done = await salon.press(
        decided(
            seen,
            salon.noa,
            salon.dana,
            events=[
                EventChoice(key="noasclass", block=BlockFor.PERSON, staff_id=salon.noa),
                EventChoice(key="meeting", block=BlockFor.EVERYONE),
            ],
        )
    )

    assert isinstance(done, DiarySettings) and done.mode is Mode.OWN
    assert salon.mode() == "own"
    noa, dana = salon.noa, salon.dana
    assert salon.appointments() == [
        f"{noa} 06-01 09:00-10:00 booked",
        f"{dana} 06-01 11:00-12:00 booked",
        f"{noa} 06-02 13:00-15:00 booked",
    ]
    assert salon.blocks() == [
        "everyone 06-01 13:00-14:00",  # no choice: everyone
        f"{noa} 06-01 14:00-15:00",
        "everyone 06-02 09:00-10:00",
        "everyone 06-09 09:00-10:00",
        "everyone 06-16 09:00-10:00",
    ]
    assert salon.fake.events == google_before  # Google is only read
    assert salon.target.sql(
        "select distinct customer_name || phone || by_receptionist || service_name "
        "from public.diary_appointments"
    ) == [f"{NAME}{PHONE}falseתספורת אישה"]

    async with salon.google.scope()() as session:
        # She offers none of it.
        look = await customer_look(
            session,
            salon.business,
            Treatment(HAIRCUT, "תספורת אישה", 60, "Asia/Jerusalem"),
            TUESDAY,
            TUESDAY,
            salon.now,
            verified_phone=None,
        )
        # The same customer's "when is my appointment?", by the event id of her row.
        keys = [request_key_of(e) for e in (first, second, third)]
        found = await customer_upcoming(session, salon.business, keys, salon.now)
    hours = {
        p.staff_id: {s.astimezone(ZONE).strftime("%H:%M") for s in p.starts}
        for p in look.people
    }
    assert {"09:00", "13:00", "14:00"}.isdisjoint(hours[noa]) and "11:00" in hours[noa]
    assert {"11:00", "13:00"}.isdisjoint(hours[dana]) and "14:00" in hours[dana]
    assert [(u.request_key, u.starts_at, u.changeable) for u in found] == [
        (keys[0], at(TUESDAY, 9), False),
        (keys[2], at(TUESDAY, 11), False),
        (keys[1], at(wednesday, 13), False),
    ]

    # Criterion 12: one audit event, counts only; no title anywhere, no customer in the
    # audit or a log line.
    assert salon.target.sql(
        "select payload::text from public.audit_events where action = "
        "'diary_mode.changed'"
    ) == [
        (
            '{"mode": "own", "blocks": 5, "removed": 0, "come_back": 0, '
            '"blocks_kept": 0, "google_read": true, '
            '"already_here": 0, '
            '"appointments": 3}'
        )
    ]
    audit = " ".join(salon.state()["audit_events"])
    for text in (TITLE, NAME, PHONE):
        assert text not in audit and text not in caplog.text
    assert all(TITLE not in row for rows in salon.state().values() for row in rows)


async def test_her_booking_is_found_wherever_the_owner_put_its_event(
    salon: Salon,
) -> None:
    """Moved past the days read, marked free, made a series, deleted, moved to the
    past: only the deleted one is gone."""
    made = [await salon.booked(hour) for hour in (9, 10, 11, 14, 15)]
    far, free, series, deleted, past = [event_id for _, event_id in made]
    gone_id = made[3][0]
    events = salon.fake.events
    next_year = date(2028, 3, 1)
    events[far].edit(start=at(next_year, 9), end=at(next_year, 10))
    events[free].edit(transparent=True)
    events[series].edit(recurrence=("RRULE:FREQ=WEEKLY;COUNT=2",))
    events[deleted].edit(cancelled=True)
    events[past].edit(
        start=MONDAY_MORNING - timedelta(days=3), end=MONDAY_MORNING - timedelta(days=2)
    )

    seen = await salon.look()
    assert [a.starts_at for a in seen.appointments] == [
        at(TUESDAY, 10),
        at(TUESDAY, 11),
        at(next_year, 9),
    ]
    assert [(e.key, e.times) for e in seen.events] == [(series, 1)]  # the second time
    assert ([g.id for g in seen.gone], seen.not_read) == ([gone_id], [])
    await salon.move(salon.noa)
    assert len(salon.appointments()) == 3 and len(salon.blocks()) == 1


async def test_a_block_is_cut_to_the_days_read(salon: Salon) -> None:
    """A holiday that has begun, and one far longer than a time off may be."""
    salon.writes("begun", MONDAY_MORNING - timedelta(hours=2), hours=4)
    salon.writes("years", MONDAY_MORNING + timedelta(days=100), hours=24 * 900)
    await salon.move()
    until = MONDAY_MORNING + timedelta(days=180)
    assert salon.target.sql(
        "select event_id || ' ' || extract(epoch from starts_at)::bigint || ' ' || "
        "extract(epoch from ends_at)::bigint from public.diary_time_off "
        "order by starts_at"
    ) == [
        (
            f"begun {MONDAY_MORNING.timestamp():.0f} "
            f"{(MONDAY_MORNING + timedelta(hours=2)).timestamp():.0f}"
        ),
        (
            f"years {(MONDAY_MORNING + timedelta(days=100)).timestamp():.0f} "
            f"{until.timestamp():.0f}"
        ),
    ]


async def test_one_active_person_is_filled_in(salon: Salon) -> None:
    salon.target.sql(
        f"update public.diary_staff set is_active = false where id = '{salon.dana}'"
    )
    await salon.booked(9)
    assert [a.staff_id for a in (await salon.look()).appointments] == [salon.noa]


async def test_without_a_connection_nothing_is_read_and_it_says_so(
    salon: Salon,
) -> None:
    booking, _ = await salon.booked(9)
    salon.target.sql("delete from public.integrations")
    seen = await salon.look()
    assert (seen.google_read, seen.appointments, seen.gone) == (False, [], [])
    assert [(n.id, n.customer_name) for n in seen.not_read] == [(booking, NAME)]
    done = await salon.press(decided(seen), google=None)
    assert isinstance(done, DiarySettings) and salon.mode() == "own"
    assert salon.appointments() == salon.blocks() == []


async def test_five_hundred_events_move_in_one_press_and_one_more_is_refused(
    salon: Salon,
) -> None:
    """At the bound, inside the deadline of one transaction."""
    await salon.booked(9)
    for n in range(499):
        salon.writes(f"e{n}", MONDAY_MORNING + timedelta(hours=2 * n + 1))
    await salon.move(salon.noa)
    assert len(salon.blocks()) == 499 and len(salon.appointments()) == 1
    # They do not fill the list of what the owner types.
    async with salon.google.scope()() as session:
        await add_time_off(
            session,
            salon.business,
            TimeOffRequest(starts_at=at(TUESDAY, 9), ends_at=at(TUESDAY, 10)),
            salon.now,
            limit=1,
        )
    await salon.back()
    salon.writes("onemore", at(TUESDAY, 9))
    assert (await refused(salon.look())).reason is SwitchReason.TOO_MANY


# --- criterion 2: what the owner must decide ---


async def test_nothing_moves_until_every_appointment_has_an_active_person(
    salon: Salon,
) -> None:
    one, _ = await salon.booked(9)
    two, _ = await salon.booked(10)
    salon.writes("lunch", at(TUESDAY, 13))
    gone = salon.person("רות", active=False)
    seen = await salon.look()
    before = salon.state()

    def press(**changes: Any) -> SwitchPress:
        return decided(seen, salon.noa).model_copy(update=changes)

    def choice(booking: uuid.UUID, staff_id: uuid.UUID) -> PersonChoice:
        return PersonChoice(id=booking, staff_id=staff_id)

    ruth = EventChoice(key="lunch", block=BlockFor.PERSON, staff_id=gone)
    other = EventChoice(key="nothing", block=BlockFor.NOBODY)
    fine = choice(one, salon.noa)
    cases: list[tuple[SwitchPress, SwitchReason, tuple[uuid.UUID, ...]]] = [
        (press(appointments=[fine]), SwitchReason.NO_PERSON, (two,)),
        (press(appointments=[fine, choice(two, gone)]), SwitchReason.PERSON, (two,)),
        (
            press(appointments=[fine, choice(two, uuid.uuid4())]),
            SwitchReason.PERSON,
            (two,),
        ),
        (
            press(appointments=[fine, choice(uuid.uuid4(), salon.noa)]),
            SwitchReason.UNKNOWN_CHOICE,
            (),
        ),
        (press(events=[ruth]), SwitchReason.PERSON, ()),
        (press(events=[other]), SwitchReason.UNKNOWN_CHOICE, ()),
    ]
    for sent, reason, named in cases:
        error = await refused(salon.press(sent))
        assert (error.reason, error.bookings) == (reason, named)
    assert salon.state() == before and salon.mode() == "google"


async def test_two_at_one_hour_for_one_person_are_refused_by_name(
    salon: Salon,
) -> None:
    """Two of hers, and one of hers with an appointment the diary has already."""
    one, _ = await salon.booked(9)
    two, event = await salon.booked(10)
    salon.fake.events[event].edit(start=at(TUESDAY, 9, 30), end=at(TUESDAY, 10, 30))
    (desk,) = salon.target.sql(
        "insert into public.diary_appointments (business_id, staff_id, service_id, "
        "service_name, starts_at, ends_at, customer_name, phone, request_key) values "
        f"('{salon.business}', '{salon.dana}', '{HAIRCUT}', 'x', "
        f"'{at(TUESDAY, 10, 15).isoformat()}', '{at(TUESDAY, 11).isoformat()}', 'x', "
        "'+972500000000', gen_random_uuid()) returning id"
    )
    seen = await salon.look()
    before = salon.state()

    both = await refused(salon.press(decided(seen, salon.noa)))
    assert both.reason is SwitchReason.SAME_HOUR
    assert (set(both.bookings), both.appointments) == ({one, two}, ())
    with_desk = await refused(salon.press(decided(seen, salon.noa, salon.dana)))
    assert with_desk.reason is SwitchReason.SAME_HOUR
    assert (with_desk.bookings, with_desk.appointments) == ((two,), (uuid.UUID(desk),))
    assert salon.state() == before
    # Two people at one hour is what the diary is for.
    done = await salon.press(decided(seen, salon.dana, salon.noa))
    assert isinstance(done, DiarySettings)


async def test_a_booking_that_is_no_appointment_any_more_is_named(
    salon: Salon,
) -> None:
    """All day, in the days read or past them, or longer than a day."""
    near, event = await salon.booked(9)
    far, far_event = await salon.booked(10)
    long, long_event = await salon.booked(11)
    fine, _ = await salon.booked(14)
    salon.fake.events[event].edit(all_day=True, end=at(TUESDAY, 9) + timedelta(days=1))
    later = at(date(2028, 3, 1), 9)
    salon.fake.events[far_event].edit(
        all_day=True, start=later, end=later + timedelta(days=1)
    )
    salon.fake.events[long_event].edit(end=at(TUESDAY, 12) + timedelta(days=1))
    seen = await salon.look()
    assert {a.id for a in seen.appointments if a.too_long} == {near, far, long}
    error = await refused(salon.press(decided(seen, salon.noa)))
    assert error.reason is SwitchReason.TOO_LONG
    assert set(error.bookings) == {near, far, long} and fine not in error.bookings


# --- what refuses the whole move ---


async def test_a_salon_that_is_not_ready_is_refused(salon: Salon) -> None:
    seen = await salon.look()
    press = decided(seen)
    before = salon.state()

    async def both(reason: SwitchReason, **more: Any) -> None:
        assert (await refused(salon.look(**more))).reason is reason
        assert (await refused(salon.press(press, **more))).reason is reason

    cloud = salon.settings.model_copy(update={"app_env": "production"})
    await both(SwitchReason.NOT_ALLOWED, settings=cloud)

    for operation, kind in (("list", "server_error"), ("list", "timeout")):
        salon.fake.fail(operation, kind, times=2)
        await both(SwitchReason.GOOGLE)
    _, event = await salon.booked(9)
    salon.fake.events[event].edit(cancelled=True)
    salon.fake.fail("get", "server_error", times=2)  # "is it gone?" has no answer
    await both(SwitchReason.GOOGLE)
    salon.target.sql("update public.integrations set status = 'needs_reconnect'")
    await both(SwitchReason.GOOGLE)
    salon.target.sql("update public.integrations set status = 'connected'")

    for missing in (
        "update public.services set duration_minutes = null",
        (
            "update public.services set duration_minutes = 60; "
            "delete from public.diary_staff_hours"
        ),
        "update public.diary_staff set is_active = false",
    ):
        salon.target.sql(missing)
        await both(SwitchReason.NO_TEAM)
    salon.target.sql("update public.diary_staff set is_active = true")
    salon.target.sql(
        "insert into public.diary_drafts (business_id, state) values "
        f"('{salon.business}', 'open'); insert into public.employees (business_id, "
        f"name) values ('{salon.business}', 'רות')"
    )
    for call in (salon.look(), salon.press(press)):
        with pytest.raises(AppError) as unchecked:
            await call
        assert unchecked.value.status_code == 409
    after = salon.state()
    assert {t: after[t] for t in WRITTEN[:3]} == {t: before[t] for t in WRITTEN[:3]}


async def test_a_google_that_answers_too_slowly_is_refused(salon: Salon) -> None:
    """One bound on the whole read, however many calls it takes."""
    salon.limits(read_seconds=0.2)

    async def slow(operation: str) -> None:
        await asyncio.sleep(0.15)

    await salon.look()  # has its access token
    salon.fake.before = slow
    for n in range(3):
        salon.writes(f"e{n}", at(TUESDAY, 9 + n))
    salon.fake.page_size = 1
    assert (await refused(salon.look())).reason is SwitchReason.GOOGLE


async def test_only_an_owner_or_an_administrator_moves_the_salon(salon: Salon) -> None:
    seen = await salon.look()
    assert seen.google_read  # connected, and nothing is ahead
    other = salon.google.second

    async def status() -> set[int]:
        found = set()
        for call in (
            salon.look(user=other),
            salon.press(decided(seen), user=other),
        ):
            with pytest.raises(AppError) as error:
                await call
            found.add(error.value.status_code)
        return found

    assert await status() == {404}
    for role in ("operator", "viewer"):
        salon.google.member(other, role)
        assert await status() == {403}
    assert salon.mode() == "google"
    salon.google.member(other, "administrator")
    assert isinstance(await salon.press(decided(seen), user=other), DiarySettings)


# --- criterion 3: nothing, or all of it ---


async def test_a_change_in_google_since_the_list_writes_nothing(salon: Salon) -> None:
    _, event = await salon.booked(9)
    salon.writes("lunch", at(TUESDAY, 13))

    def add() -> None:
        salon.writes("new", at(TUESDAY, 15))

    def drop() -> None:
        salon.fake.events["new"].edit(cancelled=True)

    def move() -> None:
        salon.fake.events["lunch"].edit(start=at(TUESDAY, 14), end=at(TUESDAY, 15))

    def rename() -> None:
        salon.fake.events["lunch"].edit(summary="אחר")

    def cancel_hers() -> None:
        salon.fake.events[event].edit(cancelled=True)

    for change in (add, drop, move, rename, cancel_hers):
        seen = await salon.look()
        before = salon.state()
        change()
        shown = await salon.press(decided(seen, salon.noa))
        assert isinstance(shown, SwitchList), change.__name__
        assert shown.fingerprint != seen.fingerprint
        assert salon.state() == before and salon.mode() == "google"
    # The list it answered is the one to press on.
    assert isinstance(shown, SwitchList)
    assert isinstance(await salon.press(decided(shown, salon.noa)), DiarySettings)


async def test_a_list_looked_at_for_long_is_read_anew_and_a_short_while_is_not(
    salon: Salon,
) -> None:
    """Time passing is no change: the press reads the same days again."""
    salon.writes("soon", MONDAY_MORNING + timedelta(minutes=5), hours=0.25)
    edge = MONDAY_MORNING + timedelta(days=180, minutes=10)
    salon.writes("edge", edge)
    seen = await salon.look()
    salon.now = MONDAY_MORNING + timedelta(hours=2)
    shown = await salon.press(decided(seen))
    assert isinstance(shown, SwitchList)
    assert shown.seen_at == salon.now and [e.key for e in shown.events] == ["edge"]
    salon.now += timedelta(minutes=50)
    assert isinstance(await salon.press(decided(shown)), DiarySettings)


async def test_how_far_how_many_and_how_long_are_settings(salon: Salon) -> None:
    await salon.booked(9)
    for n, days in enumerate((1, 2, 40)):
        salon.writes(f"e{n}", at(TUESDAY + timedelta(days=days), 12))
    salon.limits(days=30, events=3, list_minutes=5)
    seen = await salon.look()
    assert seen.until - seen.seen_at == timedelta(days=30)
    assert [e.key for e in seen.events] == ["e0", "e1"]
    salon.now = MONDAY_MORNING + timedelta(minutes=6)
    shown = await salon.press(decided(seen, salon.noa))
    assert isinstance(shown, SwitchList) and shown.seen_at == salon.now
    salon.limits(events=2)
    assert (await refused(salon.look())).reason is SwitchReason.TOO_MANY


@pytest.fixture
def breaks(salon: Salon) -> Iterator[Callable[[str], None]]:
    """The next write to a table fails, as a database that gives up does."""
    made: list[str] = []
    salon.target.sql(
        "create function public.switch_breaks() returns trigger language plpgsql "
        "as $$ begin raise exception 'no more'; end $$"
    )

    def at_table(table: str) -> None:
        made.append(table)
        salon.target.sql(
            f"create trigger switch_breaks before insert or update on public.{table} "
            "for each row execute function public.switch_breaks()"
        )

    yield at_table
    for table in made:
        salon.target.sql(f"drop trigger if exists switch_breaks on public.{table}")
    salon.target.sql("drop function public.switch_breaks()")


@pytest.mark.parametrize("table", WRITTEN)
async def test_a_failure_at_any_write_leaves_everything_as_it_was(
    salon: Salon, breaks: Callable[[str], None], table: str
) -> None:
    await salon.booked(9)
    salon.writes("lunch", at(TUESDAY, 13))
    seen = await salon.look()
    before = salon.state()
    breaks(table)
    with pytest.raises(DBAPIError) as error:
        await salon.press(decided(seen, salon.noa))
    assert NAME not in str(error.value) and PHONE not in str(error.value)
    assert salon.state() == before and salon.mode() == "google"


async def test_no_connection_is_held_during_any_google_call(
    salon: Salon, engine: AsyncEngine
) -> None:
    _, event = await salon.booked(9)
    salon.fake.events[event].edit(cancelled=True)  # so it is asked for by its id too
    held: list[tuple[str, int]] = []

    async def look(operation: str) -> None:
        held.append((operation, engine.pool.checkedout()))  # type: ignore[attr-defined]

    salon.fake.before = look
    await salon.move()
    assert {operation for operation, _ in held} >= {"list", "get"}
    assert all(count == 0 for _, count in held)


# --- pressed twice, and moved twice ---


async def test_pressed_twice_it_moves_once(salon: Salon) -> None:
    await salon.booked(9)
    press = decided(await salon.look(), salon.noa)
    answers = await asyncio.gather(salon.press(press), salon.press(press))
    assert all(isinstance(a, DiarySettings) for a in answers)
    assert isinstance(await salon.press(press), DiarySettings)
    assert len(salon.appointments()) == 1
    assert (await refused(salon.look())).reason is SwitchReason.ALREADY
    assert salon.target.sql(
        "select count(*) from public.audit_events where action = 'diary_mode.changed'"
    ) == ["1"]


async def test_moved_a_second_time_google_s_state_wins_and_nothing_is_doubled(
    salon: Salon,
) -> None:
    """Back on Google two changed places, one cancelled at the desk before was written
    on there since, one cancelled at the desk was touched by nobody, and one did not
    change; a block moved and one is gone. The two cancelled here stay cancelled."""
    events = [(await salon.booked(hour))[1] for hour in (9, 10, 11, 14, 16)]
    salon.writes("lunch", at(TUESDAY, 13))
    salon.writes("doctor", at(TUESDAY, 15))
    await salon.move(salon.noa)
    for event in (events[2], events[4]):
        salon.target.sql(
            "update public.diary_appointments set status = 'cancelled' "
            f"where request_key = '{request_key_of(event)}'"
        )
    by_hand = (at(TUESDAY, 8), at(TUESDAY, 9))
    async with salon.google.scope()() as session:
        await add_time_off(
            session,
            salon.business,
            TimeOffRequest(starts_at=by_hand[0], ends_at=by_hand[1]),
            salon.now,
            limit=500,
        )
    await salon.back()
    held = salon.fake.events
    held[events[0]].edit(start=at(TUESDAY, 10), end=at(TUESDAY, 11))
    held[events[1]].edit(start=at(TUESDAY, 9), end=at(TUESDAY, 10))
    held[events[2]].edit(summary="חוזרת בכל זאת")
    held["lunch"].edit(start=at(TUESDAY, 12), end=at(TUESDAY, 13))
    held["doctor"].edit(cancelled=True)

    seen = await salon.look()
    assert [(a.starts_at, a.staff_id) for a in seen.appointments] == [
        (at(TUESDAY, 9), salon.noa),  # who had it, not a guess
        (at(TUESDAY, 10), salon.noa),
    ]
    assert [a.starts_at for a in seen.cancelled_here] == [
        at(TUESDAY, 11),
        at(TUESDAY, 16),
    ]
    assert seen.already_here == 1
    done = await salon.press(decided(seen, salon.noa))
    assert isinstance(done, DiarySettings)
    noa = salon.noa
    assert salon.appointments() == [
        f"{noa} 06-01 09:00-10:00 booked",
        f"{noa} 06-01 10:00-11:00 booked",
        f"{noa} 06-01 11:00-12:00 cancelled",  # the desk's word stands
        f"{noa} 06-01 14:00-15:00 booked",
        f"{noa} 06-01 16:00-17:00 cancelled",
    ]
    assert salon.blocks() == [
        "everyone 06-01 08:00-09:00",  # typed by hand: it stays
        "everyone 06-01 12:00-13:00",
    ]


async def test_a_switch_without_google_keeps_the_earlier_blocks(salon: Salon) -> None:
    """Review S5: nothing was read, so nothing says that they ended."""
    salon.writes("lunch", at(TUESDAY, 13))
    salon.writes("doctor", at(TUESDAY, 15))
    await salon.move()
    before = salon.blocks()
    await salon.back()
    assert (await salon.look()).blocks_kept == 0  # read again, they are replaced
    salon.target.sql("delete from public.integrations")
    seen = await salon.look()
    assert (seen.google_read, seen.blocks_kept) == (False, 2)
    await salon.move()
    assert salon.blocks() == before and len(before) == 2


async def test_cancelled_here_and_still_in_google_is_asked_about(salon: Salon) -> None:
    """Review S3: appointments cancelled at the desk, whose events stand in Google: two
    that nobody touched and two the owner moved there since. All are named, at Google's
    time; each stays cancelled unless the owner brings it back, with a person."""
    events = [(await salon.booked(hour))[1] for hour in (9, 10, 11, 16)]
    await salon.move(salon.noa)
    keys = ", ".join(f"'{request_key_of(e)}'" for e in events)
    salon.target.sql(
        "update public.diary_appointments set status = 'cancelled' "
        f"where request_key in ({keys})"
    )
    await salon.back()
    for event, hour in ((events[2], 14), (events[3], 15)):
        salon.fake.events[event].edit(
            start=at(TUESDAY, hour), end=at(TUESDAY, hour + 1)
        )
    seen = await salon.look()
    assert (seen.appointments, seen.events, seen.already_here) == ([], [], 0)
    assert [
        (a.starts_at, a.customer_name, a.staff_id) for a in seen.cancelled_here
    ] == [
        (at(TUESDAY, 9), NAME, salon.noa),
        (at(TUESDAY, 10), NAME, salon.noa),
        (at(TUESDAY, 14), NAME, salon.noa),
        (at(TUESDAY, 15), NAME, salon.noa),
    ]
    _, second, _, moved = seen.cancelled_here
    nobody = decided(seen).model_copy(
        update={"come_back": [PersonChoice(id=uuid.uuid4(), staff_id=salon.noa)]}
    )
    assert (await refused(salon.press(nobody))).reason is SwitchReason.UNKNOWN_CHOICE
    press = decided(seen).model_copy(
        update={
            "come_back": [
                PersonChoice(id=one.id, staff_id=salon.dana) for one in (second, moved)
            ]
        }
    )
    assert isinstance(await salon.press(press), DiarySettings)
    assert salon.appointments() == [
        f"{salon.noa} 06-01 09:00-10:00 cancelled",
        f"{salon.dana} 06-01 10:00-11:00 booked",
        f"{salon.noa} 06-01 11:00-12:00 cancelled",
        f"{salon.dana} 06-01 15:00-16:00 booked",
    ]


async def test_another_google_account_says_nothing_of_what_is_here(
    salon: Salon,
) -> None:
    """Review S6: its 404 is no deletion. A booking that never moved here is named as
    gone; what is here is named as not known, and stays."""
    _, event_id = await salon.booked(9)
    salon.writes("lunch", at(TUESDAY, 13))
    await salon.move(salon.noa)
    await salon.back()
    never_here, _ = await salon.booked(10)
    mine = salon.fake.events
    await salon.other_account()
    seen = await salon.look()
    assert seen.google_read and seen.appointments == seen.removed == []
    assert [(g.id, g.customer_name) for g in seen.gone] == [(never_here, NAME)]
    assert [(n.starts_at, n.customer_name) for n in seen.not_read] == [
        (at(TUESDAY, 9), NAME)
    ]
    await salon.move()
    assert salon.appointments() == [f"{salon.noa} 06-01 09:00-10:00 booked"]
    await salon.back()
    # The first account again, its address in other letters: known at once.
    salon.fake.email, salon.fake.events = " Salon.Owner@Example.com", mine
    await salon.google.connect()
    seen = await salon.look()
    assert (seen.already_here, seen.not_read, seen.removed) == (1, [], [])
    mine[event_id].edit(cancelled=True)
    assert len((await salon.look()).removed) == 1
    # A digest, never the address.
    (stored,) = salon.target.sql("select account from public.diary_copies")
    assert len(stored) == 64 and "salon" not in stored


# --- criterion 4: a customer's yes in the same instant ---


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(switch_module, "LOOK_AGAIN_SECONDS", 0.02)


async def test_a_booking_in_flight_is_waited_for_and_then_shown(salon: Salon) -> None:
    """The booking came first: Google is being written to when the owner presses."""
    seen = await salon.look()
    writing, go_on = asyncio.Event(), asyncio.Event()

    async def hold(operation: str) -> None:
        if operation == "insert":
            writing.set()
            await go_on.wait()

    salon.fake.before = hold
    yes = asyncio.create_task(salon.book(9))
    await writing.wait()
    press = asyncio.create_task(salon.press(decided(seen)))
    await asyncio.sleep(0.3)
    assert not press.done() and salon.mode() == "google"
    go_on.set()
    assert (await yes).outcome == "booked"
    shown = await press
    assert isinstance(shown, SwitchList) and salon.mode() == "google"
    assert [a.starts_at for a in shown.appointments] == [at(TUESDAY, 9)]
    assert shown.events == []
    await salon.move(salon.noa)
    assert salon.appointments() == [f"{salon.noa} 06-01 09:00-10:00 booked"]


async def test_a_booking_that_does_not_end_refuses_the_press(salon: Salon) -> None:
    salon.limits(wait_seconds=0.1)
    seen = await salon.look()
    salon.target.sql(
        "insert into public.booking_claims (business_id, booking_key, starts_at, "
        f"ends_at) values ('{salon.business}', 'create_booking:x', now(), "
        "now() + interval '1 hour')"
    )
    assert (await refused(salon.press(decided(seen)))).reason is SwitchReason.BOOKING
    assert salon.mode() == "google"
    # Its process died: past the bound of the work behind it, it holds nobody up.
    salon.target.sql(
        "update public.booking_claims set created_at = now() - interval '91 seconds', "
        "lease_ends_at = now() - interval '31 seconds'"
    )
    assert isinstance(await salon.press(decided(seen)), DiarySettings)


async def test_a_turn_that_still_holds_google_writes_nothing_after_the_move(
    salon: Salon,
) -> None:
    """The switch came first. The turn took its calendar before it."""
    held = await salon.calendar()
    assert isinstance(held, GoogleCalendar)
    await salon.move()
    salon.fake.calls.clear()
    chat = await salon.world.conversation()
    outcome = await salon.book(9, calendar=held, chat=chat)
    assert body(outcome)["error"] == "calendar_unavailable"
    # An earlier try of hers may have made it: that is still not known.
    (key,) = salon.target.sql(
        "select idempotency_key from public.tool_invocations"
    ) or [""]
    assert key == ""  # a refusal keeps no key
    again = await salon.book(
        9, calendar=held, chat=chat, unconfirmed=frozenset({outcome.booking_key})
    )
    assert body(again)["error"] == "booking_unconfirmed"
    assert salon.fake.calls == [] and salon.fake.events == {}
    assert salon.world.count("bookings") == salon.world.count("booking_claims") == 0
    # The next turn gets the diary.
    assert (await salon.calendar()).capabilities.people  # type: ignore[union-attr]


async def test_the_demo_calendar_is_asked_too(salon: Salon) -> None:
    """It takes no claim, and a turn that holds it is refused the same way."""
    salon.target.sql("delete from public.integrations")
    salon.directory = demo_directory(
        salon.settings.model_copy(update={"calendar_demo": True}),
        lambda: MONDAY_MORNING,
        google=salon.google.google,
        diaries=OwnDiaries(as_job=False),
    )
    held = await salon.calendar()
    assert held is not None and held.capabilities.provider == "demo"
    await salon.move()
    outcome = await salon.book(9, calendar=held)
    assert body(outcome)["error"] == "calendar_unavailable"
    assert salon.world.count("bookings") == 0


async def test_the_worker_s_turn_asks_as_the_job_role(
    salon: Salon, throwaway: Target, google_built: tuple[str, JobPrincipal]
) -> None:
    """A customer's own turn runs in the worker, as `aibos_job`."""
    made = worker_engine(throwaway.settings, google_built[0], google_built[1])
    try:
        job: JobScope = business_scope(made, job_role=google_built[1].role)

        def side() -> AbstractAsyncContextManager[AsyncSession]:
            return job.side(salon.business)

        async def nothing() -> list[Any]:
            return []

        directory = CalendarDirectory(
            lambda _business: None,
            google=salon.google.google,
            diaries=OwnDiaries(as_job=True),
        )
        held = await directory.prepare(salon.business, nothing, scope=side)
        assert held is not None and held.capabilities.provider == "google"
        chat, late = [await salon.world.conversation() for _ in range(2)]
        mine, salon.world.scope = salon.world.scope, side
        assert (await salon.book(9, calendar=held, chat=chat)).outcome == "booked"
        salon.world.scope = mine
        await salon.move(salon.noa)
        salon.world.scope = side
        outcome = await salon.book(10, calendar=held, chat=late)
    finally:
        await made.dispose()
    assert body(outcome)["error"] == "calendar_unavailable"
    assert len(salon.fake.events) == salon.world.count("bookings") == 1


@asynccontextmanager
async def slow_writes(salon: Salon, table: str) -> AsyncIterator[None]:
    """A transaction that writes to `table` stays open for 0.4 seconds after it."""
    salon.target.sql(
        "create function public.switch_slow() returns trigger language plpgsql as $$ "
        "begin perform pg_sleep(0.4); return new; end $$; "
        f"create trigger switch_slow after insert on public.{table} "
        "for each row execute function public.switch_slow()"
    )
    try:
        yield
    finally:
        salon.target.sql(
            f"drop trigger switch_slow on public.{table}; "
            "drop function public.switch_slow()"
        )


async def test_whoever_takes_the_lock_first_wins_and_the_other_sees_it(
    salon: Salon,
) -> None:
    """Both orders with both transactions open at once, on two connections."""
    held = await salon.calendar()
    assert held is not None
    # The claim's transaction is open when the press reaches the locks.
    seen = await salon.look()
    async with slow_writes(salon, "booking_claims"):
        yes = asyncio.create_task(salon.book(9, calendar=held))
        await asyncio.sleep(0.15)
        shown = await salon.press(decided(seen))
        assert (await yes).outcome == "booked"
    assert isinstance(shown, SwitchList) and len(shown.appointments) == 1
    # The switch's transaction is open when the claim wants the lock.
    async with slow_writes(salon, "diary_settings"):
        press = asyncio.create_task(salon.press(decided(shown, salon.noa)))
        while salon.target.sql(
            "select count(*) from pg_stat_activity where datname = current_database() "
            "and wait_event = 'PgSleep'"
        ) == ["0"]:
            await asyncio.sleep(0.01)
        outcome = await salon.book(10, calendar=held)
        assert isinstance(await press, DiarySettings)
    assert body(outcome)["error"] == "calendar_unavailable"
    assert len(salon.fake.events) == salon.world.count("bookings") == 1
    assert len(salon.appointments()) == 1


@pytest.mark.parametrize("closed", [False, True])
async def test_a_finish_that_outlived_the_wait_never_says_booked(
    salon: Salon, closed: bool
) -> None:
    """A machine that slept between Google's answer and the row: the claim is old, the
    switch went through, and then the work goes on. `closed`: its turn is gone too."""
    writing, go_on = asyncio.Event(), asyncio.Event()

    async def hold(operation: str) -> None:
        if operation == "insert":
            writing.set()
            await go_on.wait()

    async def enter(_session: AsyncSession) -> None:
        if closed and go_on.is_set():
            raise RuntimeError("the turn was closed")

    chat = await salon.world.conversation()
    held = await salon.calendar()
    salon.fake.before = hold
    yes = asyncio.create_task(
        execute_calendar_tool(
            salon.world.scope,
            salon.world.context(chat, calendar=held),
            "create_booking",
            {
                "service_id": str(HAIRCUT),
                "start": at(TUESDAY, 9).isoformat(),
                "name": NAME,
                "phone": PHONE,
            },
            enter=enter,
        )
    )
    await writing.wait()
    salon.target.sql(
        "update public.booking_claims set created_at = now() - interval '5 minutes', "
        "lease_ends_at = now() - interval '4 minutes'"
    )
    await salon.move()
    go_on.set()
    if closed:
        with pytest.raises(RuntimeError, match="closed"):
            await yes
    else:
        assert body(await yes)["error"] == "booking_unconfirmed"
    assert salon.world.count("bookings") == 0 and salon.appointments() == []
    assert salon.target.sql("select outcome from public.booking_claims") == ["released"]


async def test_a_booking_made_while_the_press_works_is_never_lost(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Made whole after Google's list was read, and again just before the locks."""
    _, event = await salon.booked(14)
    salon.fake.events[event].edit(cancelled=True)  # asked for by its id, after the list
    hours = iter((9, 10))

    async def between(operation: str) -> None:
        if operation == "get":
            salon.fake.before = None
            await salon.booked(next(hours))

    salon.fake.before = between
    seen = await salon.look()
    assert [a.starts_at for a in seen.appointments] == [at(TUESDAY, 9)]
    assert (seen.events, len(seen.gone), seen.not_read) == ([], 1, [])

    move = switch_module._move

    async def late(*args: Any) -> DiarySettings:
        monkeypatch.setattr(switch_module, "_move", move)
        await salon.booked(next(hours))
        return await move(*args)

    monkeypatch.setattr(switch_module, "_move", late)
    shown = await salon.press(decided(seen, salon.noa))
    assert isinstance(shown, SwitchList) and salon.mode() == "google"
    assert [a.starts_at for a in shown.appointments] == [
        at(TUESDAY, 9),
        at(TUESDAY, 10),
    ]


async def after[T](late: float, act: Awaitable[T]) -> T:
    await asyncio.sleep(late)
    return await act


async def or_refused[T](act: Awaitable[T]) -> T | SwitchRefused:
    try:
        return await act
    except SwitchRefused as error:
        return error


async def test_twenty_rounds_of_a_yes_and_a_switch_at_once(salon: Salon) -> None:
    """Every round: booked means it is in the record in use, and anything else means
    that Google and the rows have nothing of it. Never both, never neither. The first
    two rounds are one after the other, each way round, so that both orders are seen
    on any machine; the rest race."""
    orders: list[str] = []
    for n in range(20):
        # An hour of its own each round, where the salon is open.
        day = TUESDAY + timedelta(days=(0, 1, 2, 5, 6, 7)[n % 6])
        hour = (9, 10, 11, 13)[n // 6]
        start = at(day, hour)
        held = await salon.calendar()
        assert isinstance(held, GoogleCalendar)
        press = decided(await salon.look(), salon.noa)
        hers = salon.book(hour, calendar=held, day=day)
        switch = salon.press(press)
        done: DiarySettings | SwitchList | SwitchRefused
        if n == 0:
            outcome, done = await hers, await switch
        elif n == 1:
            done, outcome = await switch, await hers
        else:
            outcome, done = await asyncio.gather(
                after((n % 5) * 0.012, hers), or_refused(switch)
            )
        rows = salon.target.sql(
            "select event_id from public.bookings where starts_at = "
            f"'{start.isoformat()}'"
        )
        in_google = [e for e in salon.fake.events.values() if e.start == start]
        if outcome.outcome == "booked":
            assert len(rows) == len(in_google) == 1
            # It came first, so the owner was shown it and nothing moved yet. Where the
            # machine is so slow that it was still under way, she is told to try again.
            orders.append("booking")
            if isinstance(done, SwitchRefused):
                assert done.reason is SwitchReason.BOOKING
            else:
                assert isinstance(done, SwitchList)
            assert salon.mode() == "google"
            await salon.move(salon.noa)
            assert (
                sum(f"{start:%m-%d %H:%M}" in row for row in salon.appointments()) == 1
            )
        else:
            orders.append("switch")
            assert body(outcome)["error"] == "calendar_unavailable"
            assert rows == [] and in_google == []
            assert isinstance(done, DiarySettings) and salon.mode() == "own"
        await salon.back()
    assert orders[:2] == ["booking", "switch"]

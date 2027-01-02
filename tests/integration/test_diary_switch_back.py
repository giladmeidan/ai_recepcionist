"""A salon goes back from our own diary to Google (T354 step 3, ADR-046), on a throwaway
database and the fake Google, with no route. The salon and its bookings are
`test_diary_switch.py`'s; a booking of hers in our diary is the real tool's.

By the brief's criteria: 5 every appointment is in Google once, whatever is lost on the
way, and only then the mode changes; 6 a copy that fails, and "stay"; 7 the pause, and
its race with a booking; 8 there, back and there again; 12 no customer where it must not
be."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.jobs.business import JobScope, business_scope
from aibos_api.modules.diary import switch as switch_module
from aibos_api.modules.diary import switch_back as switch_back_module
from aibos_api.modules.diary.appointments import (
    add_appointment,
    cancel_appointment,
    mark_no_show,
    move_appointment,
)
from aibos_api.modules.diary.calendar_adapter import DiaryCalendar, request_key_of
from aibos_api.modules.diary.models import (
    AppointmentRequest,
    DiarySettings,
    Mode,
    MoveRequest,
    TimeOffRequest,
)
from aibos_api.modules.diary.staff import add_time_off, remove_time_off
from aibos_api.modules.diary.switch import SwitchReason
from aibos_api.modules.diary.switch_back import (
    back_view,
    copy_next,
    leave_without_google,
    start_back,
    stay_here,
    switch_to_google,
)
from aibos_api.modules.diary.switch_models import (
    BackAppointment,
    BackChoice,
    BackStay,
    BackStep,
    BackView,
    GoogleRead,
    Keep,
)
from aibos_api.modules.integrations.calendar_port import (
    PeopleCode,
    PeopleRefused,
    TreatmentAsk,
)
from aibos_api.modules.integrations.fake_google import FakeEvent
from aibos_api.modules.tools import ToolOutcome, execute_calendar_tool, looked_times
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_booking_tools import NAME, PHONE, World, body
from tests.integration.test_businesses import (
    AuthUsers,
    Target,
    throwaway,
    worker_engine,
)
from tests.integration.test_diary_switch import Salon, after, decided, refused
from tests.integration.test_google_booking import (
    Google,
    engine,
    google_built,
    sessions,
    throwaway_db,
)
from tests.support.booking_world import HAIRCUT, MONDAY_MORNING, TUESDAY, at
from tests.support.throwaway_db import JobPrincipal

__all__ = ["engine", "google_built", "sessions", "throwaway", "throwaway_db"]

pytestmark = pytest.mark.anyio

WEDNESDAY = TUESDAY + timedelta(days=1)
DESK_PHONE = "+972541112233"


class Back(Salon):
    """The salon on its own diary: Noa and Dana, every day 09:00 to 17:00."""

    async def view(self, **more: Any) -> BackView:
        return await back_view(now=self.now, **{**self.way(), **more})

    async def start(self, **more: Any) -> BackView:
        return await start_back(now=self.now, **{**self.way(), **more})

    async def copy(self, **more: Any) -> BackStep:
        return await copy_next(now=self.now, **{**self.way(), **more})

    async def finish(self, **more: Any) -> DiarySettings | BackView:
        return await switch_to_google(now=self.now, **{**self.way(), **more})

    async def stay(self) -> BackStay:
        return await stay_here(
            self.google.scope(),
            self.business,
            google=self.google.google,
            settings=self.settings,
        )

    async def leave(self, confirmed: bool = True) -> DiarySettings:
        return await leave_without_google(
            self.google.scope(), self.business, confirmed=confirmed
        )

    def way(self, user: uuid.UUID | None = None) -> dict[str, Any]:
        return self._parts(user)

    async def copy_all(self, **more: Any) -> list[BackStep]:
        """The page: batch after batch, until the last says so."""
        steps = [await self.copy(**more)]
        while steps[-1].after is not None:
            steps.append(await self.copy(after=steps[-1].after, **more))
        return steps

    async def go_back(self) -> None:
        await self.start()
        await self.copy_all()
        done = await self.finish(removals=ids((await self.view()).removals))
        assert isinstance(done, DiarySettings) and done.mode is Mode.GOOGLE

    # --- the desk, and a customer in a chat ---

    async def desk(
        self, hour: int, staff: uuid.UUID, *, day: date = TUESDAY, name: str = NAME
    ) -> uuid.UUID:
        async with self.google.scope()() as session:
            made, _ = await add_appointment(
                session,
                self.business,
                AppointmentRequest(
                    request_key=uuid.uuid4(),
                    staff_id=staff,
                    service_id=HAIRCUT,
                    starts_at=at(day, hour),
                    customer_name=name,
                    phone=DESK_PHONE,
                ),
                self.now,
                settings=self.settings,
            )
        return made.id

    async def moved(self, appointment: uuid.UUID, hour: int) -> None:
        async with self.google.scope()() as session:
            await move_appointment(
                session,
                self.business,
                appointment,
                MoveRequest(starts_at=at(TUESDAY, hour)),
                self.now,
                settings=self.settings,
            )

    async def cancelled(self, appointment: uuid.UUID) -> None:
        async with self.google.scope()() as session:
            await cancel_appointment(session, self.business, appointment)

    def own(self) -> DiaryCalendar:
        return DiaryCalendar(self.google.scope(), self.business, as_job=False)

    async def chat(
        self,
        hour: int,
        person: str,
        *,
        calendar: Any = None,
        day: date = TUESDAY,
        scope: Any = None,
        between: Callable[[], Awaitable[Any]] | None = None,
    ) -> ToolOutcome:
        """A customer asks who is free, and says yes; `scope`: in the worker's turn;
        `between`: what happens after she was shown the times."""
        chat = await self.world.conversation()
        mine = self.world.scope
        self.world.scope = scope or mine
        try:
            return await self._yes(chat, hour, person, calendar, day, between)
        finally:
            self.world.scope = mine

    async def _yes(
        self,
        chat: uuid.UUID,
        hour: int,
        person: str,
        calendar: Any,
        day: date,
        between: Callable[[], Awaitable[Any]] | None,
    ) -> ToolOutcome:
        held = calendar or self.own()
        looked = await execute_calendar_tool(
            self.world.scope,
            self.world.context(chat, calendar=held),
            "check_availability",
            {
                "service_id": str(HAIRCUT),
                "from_date": day.isoformat(),
                "person": person,
            },
        )
        if between is not None:
            await between()
        reads = [r for r in (looked.read, looked.offered) if r is not None]
        return await self.world.book(
            chat,
            start=at(day, hour),
            context=self.world.context(
                chat,
                calendar=held,
                turn=2,
                contact_phone=PHONE,
                looked=looked_times(reads),
                previous_reply=(
                    f"לקבוע תספורת אישה ביום {day:%d.%m.%Y} בשעה {hour:02}:00 אצל "
                    f"{person} על שם {NAME}, טלפון 050-1234567?"
                ),
            ),
            person=person,
        )

    async def chatted(self, hour: int, person: str, **more: Any) -> str:
        """Her booking in our diary: its event id, which Google has never seen."""
        outcome = await self.chat(hour, person, **more)
        assert outcome.outcome == "booked", outcome.content
        (event_id,) = self.target.sql(
            f"select event_id from public.bookings where id = '{outcome.result_id}'"
        )
        return event_id

    def id_of(self, event_id: str) -> uuid.UUID:
        """The appointment that a booking's event stands for."""
        (found,) = self.target.sql(
            "select id from public.diary_appointments "
            f"where request_key = '{request_key_of(event_id)}'"
        )
        return uuid.UUID(found)

    # --- what is there ---

    def paused(self) -> bool:
        return self.target.sql(
            "select paused_at is not null from public.diary_settings"
        ) in (["true"], ["t"], ["True"])

    def standing(self) -> dict[str, FakeEvent]:
        return {k: e for k, e in self.fake.events.items() if not e.cancelled}

    def hours(self) -> list[str]:
        """Google's events, `<day> <hour> <title>`, earliest first."""
        return sorted(
            f"{e.start.astimezone(at(TUESDAY, 9).tzinfo):%m-%d %H:%M} {e.summary}"
            for e in self.standing().values()
        )

    def diary(self) -> list[str]:
        """What `hours` must be: every booked appointment of the diary."""
        return self.target.sql(
            "select to_char(a.starts_at at time zone 'Asia/Jerusalem', "
            "'MM-DD HH24:MI') || ' ' || a.service_name || ' · ' || a.customer_name "
            "|| ' · ' || s.name from public.diary_appointments a "
            "join public.diary_staff s on s.id = a.staff_id "
            "where a.status = 'booked' order by 1"
        )


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(switch_module, "LOOK_AGAIN_SECONDS", 0.02)


@pytest.fixture
async def connected(
    throwaway: Target,
    sessions: SessionFactory,
    engine: AsyncEngine,
    auth_users: AuthUsers,
) -> Back:
    google = Google(
        World(throwaway, sessions, engine, auth_users), auth_users, sessions
    )
    await google.connect()
    return Back(google)


@pytest.fixture
async def salon(connected: Back) -> Back:
    await connected.move()
    return connected


def ids(shown: list[BackAppointment]) -> list[str]:
    return [str(one.event_id) for one in shown]


async def twelve(salon: Back) -> None:
    """Ten of the desk and two a customer made in a chat; 10:00 on Tuesday is taken
    by both people."""
    for hour in (9, 10, 11, 13, 14):
        await salon.desk(hour, salon.noa)
    for hour in (9, 10, 11):
        await salon.desk(hour, salon.noa, day=WEDNESDAY)
    await salon.desk(10, salon.dana)
    await salon.desk(13, salon.dana, day=WEDNESDAY)
    await salon.chatted(15, "נועה")
    await salon.chatted(16, "דנה")


# --- criterion 5: every appointment once, and only then Google ---


async def test_twelve_appointments_reach_google_once_each(
    salon: Back, caplog: pytest.LogCaptureFixture, engine: AsyncEngine
) -> None:
    caplog.set_level(logging.DEBUG)
    await twelve(salon)
    hers = set(salon.target.sql("select event_id from public.bookings"))
    before = await salon.view()
    assert (before.paused_at, before.google, before.total) == (
        None,
        GoogleRead.READ,
        12,
    )
    assert (before.copied, before.to_add, before.to_move) == (0, 12, 0)
    assert salon.fake.inserts == [] and not salon.paused()

    held: list[int] = []

    async def look(operation: str) -> None:
        held.append(engine.pool.checkedout())  # type: ignore[attr-defined]

    salon.fake.before = look
    started = await salon.start()
    assert started.paused_at is not None and started.to_add == 12
    steps = await salon.copy_all()
    assert [(s.copied, s.failed, s.conflicts) for s in steps] == [
        (5, [], []),
        (10, [], []),
        (12, [], []),
    ]
    assert salon.mode() == "own"
    done = await salon.finish()
    assert isinstance(done, DiarySettings) and done.mode is Mode.GOOGLE
    assert salon.mode() == "google" and not salon.paused()
    assert salon.hours() == salon.diary() and len(salon.hours()) == 12
    assert held and not any(held)  # no connection is held during any call of Google
    # Her booking's row still names its event.
    assert hers < set(salon.fake.events) and len(hers) == 2
    assert salon.fake.problems == []
    # As today's bookings: nobody is invited, the phone as the owner dials it.
    assert {i["body"]["description"] for i in salon.fake.inserts} >= {
        "טלפון: 054-111-2233"
    }
    # Pressed again: the same answer.
    assert isinstance(await salon.finish(), DiarySettings)

    # Criterion 12.
    audits = salon.target.sql("select payload::text from public.audit_events")
    assert (
        '{"kept": 0, "mode": "google", "copied": true, "removed": 0, '
        '"appointments": 12}'
    ) in audits
    everything = " ".join(
        salon.target.sql("select row_to_json(a)::text from public.audit_events a")
    )
    for word in (NAME, PHONE, DESK_PHONE, "054-111", "תספורת"):
        assert word not in everything and word not in caplog.text
    assert NAME not in repr(before) + repr(steps)
    assert not any(
        NAME in row or "תספורת" in row
        for row in salon.target.sql(
            "select row_to_json(c)::text from public.diary_copies c"
        )
    )


@pytest.mark.parametrize("call", ["insert", "get"])
@pytest.mark.parametrize("kind", ["timeout", "timeout_after", "server_error"])
async def test_an_answer_that_is_lost_is_looked_up_and_never_copied_twice(
    salon: Back, call: str, kind: str
) -> None:
    """Before and after Google did it, on every second call."""
    await twelve(salon)
    await salon.start()
    count = 0

    async def lose(operation: str) -> None:
        nonlocal count
        if operation == call:
            count += 1
            if count % 2:
                salon.fake.fail(call, kind)

    salon.fake.before = lose
    for _ in range(4):  # what was not confirmed is tried again from the start
        steps = await salon.copy_all()
        if steps[-1].copied == 12:
            break
        assert salon.mode() == "own"
    salon.fake.before = None
    assert isinstance(await salon.finish(), DiarySettings)
    assert salon.hours() == salon.diary() and len(salon.fake.events) == 12


async def test_a_second_press_and_two_tabs_copy_once(salon: Back) -> None:
    await twelve(salon)
    both = await asyncio.gather(salon.start(), salon.start())
    assert both[0].paused_at == both[1].paused_at is not None
    await asyncio.gather(*(salon.copy_all() for _ in range(3)))
    assert salon.hours() == salon.diary() and len(salon.fake.events) == 12
    answers = await asyncio.gather(salon.finish(), salon.finish())
    assert all(isinstance(a, DiarySettings) for a in answers)
    assert (
        len(
            salon.target.sql(
                "select 1 from public.audit_events where action = "
                "'diary_mode.changed' and payload->>'mode' = 'google'"
            )
        )
        == 1
    )


async def test_a_page_that_was_closed_goes_on_where_it_was(salon: Back) -> None:
    await twelve(salon)
    await salon.start()
    await salon.copy()
    reopened = await salon.view()
    assert (reopened.copied, reopened.to_add, reopened.total) == (5, 7, 12)
    assert reopened.paused_at is not None
    step = await salon.copy()
    await salon.copy()
    made = next(iter(salon.fake.events.values()))
    made.edit(cancelled=True)  # by the owner, in between
    short = await salon.finish()
    assert isinstance(short, BackView) and short.to_add == 1
    assert salon.mode() == "own" and salon.paused() and step.copied == 10
    # It is copied again, under another id: Google does not take that one twice.
    await salon.copy_all()
    assert isinstance(await salon.finish(), DiarySettings)
    assert salon.hours() == salon.diary() and len(salon.fake.events) == 13


async def test_what_one_batch_holds_is_a_setting(salon: Back) -> None:
    await twelve(salon)
    await salon.start()
    salon.limits(batch=7)
    assert (await salon.copy()).copied == 7
    salon.limits(copy_seconds=0)  # begins one, and no more
    assert (await salon.copy()).copied == 8


@pytest.mark.parametrize("bound", ["item_seconds", "call_seconds"])
async def test_a_google_that_hangs_holds_an_appointment_for_its_setting_only(
    salon: Back, bound: str
) -> None:
    await salon.desk(9, salon.noa)
    await salon.start()
    salon.limits(**{bound: 0.1})

    async def hang(operation: str) -> None:
        if operation == "insert":
            await asyncio.sleep(60)

    salon.fake.before = hang
    async with asyncio.timeout(5):
        assert len((await salon.copy()).failed) == 1


async def test_a_connection_that_expires_in_the_middle(salon: Back) -> None:
    await twelve(salon)
    await salon.start()
    await salon.copy()
    assert salon.fake.revoke(salon.google.refresh_token())
    step = await salon.copy()
    assert step.copied == 5 and len(step.failed) == 5
    assert salon.google.status() == "needs_reconnect"
    for call in (salon.copy(), salon.finish()):
        assert (await refused(call)).reason is SwitchReason.GOOGLE
    seen = await salon.view()  # said, not raised
    assert (seen.google, seen.total, seen.copied) == (GoogleRead.UNREADABLE, 12, 5)
    assert seen.paused_at is not None and salon.mode() == "own"
    await salon.google.connect()
    await salon.copy_all()
    assert isinstance(await salon.finish(), DiarySettings)
    assert salon.hours() == salon.diary() and len(salon.fake.events) == 12


async def test_without_google_nothing_starts(salon: Back) -> None:
    salon.fake.fail("list", "server_error")
    assert (await refused(salon.start())).reason is SwitchReason.GOOGLE
    salon.target.sql("delete from public.integrations")
    assert (await salon.view()).google is GoogleRead.NONE
    assert (await refused(salon.start())).reason is SwitchReason.NO_GOOGLE
    assert not salon.paused()


async def test_nothing_goes_on_without_a_start(salon: Back) -> None:
    await salon.desk(9, salon.noa)
    for call in (salon.copy(), salon.finish()):
        assert (await refused(call)).reason is SwitchReason.NOT_PAUSED
    assert salon.fake.events == {} and salon.mode() == "own"
    await salon.go_back()
    for other in (salon.view(), salon.start(), salon.copy(), salon.stay()):
        assert (await refused(other)).reason is SwitchReason.ALREADY_GOOGLE


# --- what Google holds already ---


async def test_her_earlier_bookings_keep_their_events(connected: Back) -> None:
    """One as it was, one moved here, one cancelled here, one whose customer did not
    come, and an event of the owner's own."""
    salon = connected
    same, moved, cancelled, missed = [
        (await salon.booked(hour))[1] for hour in (9, 10, 11, 14)
    ]
    salon.writes("lunch", at(TUESDAY, 13))
    await salon.move(salon.noa)
    await salon.moved(salon.id_of(moved), 15)
    await salon.cancelled(salon.id_of(cancelled))
    async with salon.google.scope()() as session:
        await mark_no_show(
            session, salon.business, salon.id_of(missed), True, at(TUESDAY, 14, 5)
        )
    salon.fake.inserts.clear()
    title = salon.fake.events[moved].summary

    seen = await salon.view()
    assert (seen.total, seen.copied, seen.to_add, seen.to_move) == (2, 1, 0, 1)
    assert [(r.event_id, r.starts_at, r.booked) for r in seen.removals] == [
        (cancelled, at(TUESDAY, 11), False),
        (missed, at(TUESDAY, 14), False),
    ]
    assert seen.conflicts == []
    await salon.start()
    await salon.copy_all()
    assert salon.fake.deletes == []  # only at the end, after every copy is confirmed
    shown = ids(seen.removals)
    salon.fake.fail("delete", "timeout_after")
    assert (await refused(salon.finish(removals=shown))).reason is SwitchReason.GOOGLE
    assert salon.mode() == "own" and salon.paused()
    assert isinstance(await salon.finish(removals=shown), DiarySettings)
    assert salon.fake.inserts == []
    assert set(salon.standing()) == {same, moved, "lunch"}
    event = salon.fake.events[moved]
    assert (event.start, event.end) == (at(TUESDAY, 15), at(TUESDAY, 16))
    assert event.summary == title
    assert {d["id"] for d in salon.fake.deletes} == {cancelled, missed}


async def test_only_what_the_owner_was_shown_leaves_google(connected: Back) -> None:
    """Panel m1: cancelled here after the page was opened. Nothing is removed, not even
    the one that was shown, until the owner has seen both."""
    salon = connected
    shown, later = [(await salon.booked(hour))[1] for hour in (9, 10)]
    await salon.move(salon.noa)
    await salon.cancelled(salon.id_of(shown))
    seen = ids((await salon.view()).removals)
    assert seen == [shown]
    await salon.cancelled(salon.id_of(later))
    await salon.start()
    await salon.copy_all()
    for removals in ([], seen):
        fresh = await salon.finish(removals=removals)
        assert isinstance(fresh, BackView) and salon.mode() == "own"
        assert ids(fresh.removals) == [shown, later] and salon.paused()
        assert salon.fake.deletes == []
    assert isinstance(await salon.finish(removals=[shown, later]), DiarySettings)
    assert salon.standing() == {}


async def test_time_off_of_our_diary_is_counted_and_the_blocks_from_google_are_not(
    connected: Back,
) -> None:
    """Panel M3: nothing takes it to Google, so the page says how much there is."""
    salon = connected
    salon.writes("lunch", at(TUESDAY, 13))
    await salon.move()
    assert (await salon.view()).time_off == 0 and len(salon.blocks()) == 1
    for start, end in ((at(TUESDAY, 9), at(TUESDAY, 10)), (salon.now, at(TUESDAY, 9))):
        async with salon.google.scope()() as session:
            await add_time_off(
                session,
                salon.business,
                TimeOffRequest(starts_at=start, ends_at=end),
                salon.now,
                limit=500,
            )
    salon.target.sql(
        "insert into public.diary_time_off (business_id, starts_at, ends_at) values "
        f"('{salon.business}', '{salon.now - timedelta(days=2)}', '{salon.now}')"
    )
    assert (await salon.view()).time_off == 2
    await salon.start()
    salon.target.sql("update public.integrations set status = 'needs_reconnect'")
    unread = await salon.view()
    assert (unread.google, unread.time_off) == (GoogleRead.UNREADABLE, 2)


@pytest.mark.parametrize("kind", ["timeout", "timeout_after"])
async def test_a_move_whose_answer_is_lost(connected: Back, kind: str) -> None:
    salon = connected
    _, event_id = await salon.booked(9)
    await salon.move(salon.noa)
    await salon.moved(salon.id_of(event_id), 15)
    await salon.start()
    salon.fake.fail("patch", kind)
    assert (await salon.copy()).copied == 1
    assert isinstance(await salon.finish(), DiarySettings)
    assert salon.fake.events[event_id].start == at(TUESDAY, 15)
    assert len(salon.fake.events) == 1


async def test_an_event_the_owner_changed_is_never_written_over(
    connected: Back,
) -> None:
    """Four of hers, each changed here and in Google: the owner says whose word counts,
    about the version they saw and no other."""
    salon = connected
    ours, theirs, drop, leave = [
        (await salon.booked(hour))[1] for hour in (9, 10, 11, 14)
    ]
    await salon.move(salon.noa)
    await salon.moved(salon.id_of(ours), 15)
    await salon.moved(salon.id_of(theirs), 16)
    await salon.cancelled(salon.id_of(drop))
    await salon.cancelled(salon.id_of(leave))
    events = salon.fake.events
    for n, event_id in enumerate((ours, theirs, drop, leave)):
        hour = at(WEDNESDAY, 9 + n)
        events[event_id].edit(start=hour, end=hour + timedelta(hours=1))

    await salon.start()
    step = await salon.copy()
    assert {c.event_id for c in step.conflicts} == {ours, theirs}
    seen = await salon.finish()
    assert isinstance(seen, BackView) and salon.mode() == "own"
    assert {c.event_id for c in seen.conflicts} == {ours, theirs, drop, leave}
    assert salon.fake.patches == [] and salon.fake.deletes == []

    def choices(shown: BackView) -> list[BackChoice]:
        return [
            BackChoice(
                event_id=str(c.event_id),
                version=str(c.version),
                keep=Keep.OURS if c.event_id in (ours, drop) else Keep.GOOGLE,
            )
            for c in shown.conflicts
        ]

    said = choices(seen)
    for event_id in (ours, drop):  # changed once more, after the owner looked
        events[event_id].edit(summary="עוד שינוי")
    await salon.copy_all(choices=said)
    again = await salon.finish(choices=said)
    assert isinstance(again, BackView)
    assert {c.event_id for c in again.conflicts} == {ours, drop}
    assert salon.fake.patches == [] and salon.fake.deletes == []

    said += choices(again)
    await salon.copy_all(choices=said)
    assert isinstance(await salon.finish(choices=said), DiarySettings)
    assert events[ours].start == at(TUESDAY, 15)
    assert events[theirs].start == at(WEDNESDAY, 10)
    assert events[drop].cancelled and not events[leave].cancelled

    # There again: what the owner left as Google has it is listed as Google has it, and
    # the one that is cancelled here waits for their word.
    shown = await salon.look()
    assert [a.starts_at for a in shown.appointments] == [at(WEDNESDAY, 10)]
    assert [a.starts_at for a in shown.cancelled_here] == [at(WEDNESDAY, 12)]
    assert shown.events == [] and shown.already_here == 1


async def test_an_all_day_event_is_given_its_hour_again_on_the_owner_s_word(
    connected: Back,
) -> None:
    salon = connected
    _, event_id = await salon.booked(9)
    await salon.move(salon.noa)
    event = salon.fake.events[event_id]
    midnight = at(TUESDAY, 0)
    event.edit(all_day=True, start=midnight, end=midnight + timedelta(days=1))
    await salon.start()
    (conflict,) = (await salon.copy()).conflicts
    said = [BackChoice(event_id=event_id, version=event.etag, keep=Keep.OURS)]
    await salon.copy_all(choices=said)
    assert conflict.google_all_day and salon.fake.problems == []
    assert isinstance(await salon.finish(), DiarySettings)
    assert (event.all_day, event.start) == (False, at(TUESDAY, 9))


async def test_a_change_in_the_very_moment_is_a_conflict(connected: Back) -> None:
    """Google refuses the version (412), for a move and for a removal."""
    salon = connected
    moved, dropped = [(await salon.booked(hour))[1] for hour in (9, 10)]
    await salon.move(salon.noa)
    await salon.moved(salon.id_of(moved), 15)
    await salon.cancelled(salon.id_of(dropped))
    await salon.start()

    def just_before(call: str, event_id: str) -> Callable[[str], Awaitable[None]]:
        async def change(operation: str) -> None:
            if operation == call:
                salon.fake.before = None
                hour = at(WEDNESDAY, 9)
                salon.fake.events[event_id].edit(
                    start=hour, end=hour + timedelta(hours=1)
                )

        return change

    salon.fake.before = just_before("patch", moved)
    step = await salon.copy()
    assert [c.event_id for c in step.conflicts] == [moved]
    said = [
        BackChoice(event_id=moved, version=str(c.version), keep=Keep.OURS)
        for c in step.conflicts
    ]
    await salon.copy(choices=said)
    salon.fake.before = just_before("delete", dropped)
    seen = await salon.finish(removals=[dropped])
    assert isinstance(seen, BackView) and salon.mode() == "own" and salon.paused()
    assert [c.event_id for c in seen.conflicts] == [dropped]
    assert not salon.fake.events[dropped].cancelled


async def test_an_event_deleted_in_google_is_made_again(connected: Back) -> None:
    salon = connected
    _, event_id = await salon.booked(9)
    await salon.move(salon.noa)
    salon.fake.events[event_id].edit(cancelled=True)
    await salon.go_back()
    (made,) = salon.standing()
    assert made != event_id and salon.hours() == salon.diary()
    # There again: known by its new event.
    shown = await salon.look()
    assert (shown.already_here, shown.appointments, shown.events) == (1, [], [])


@pytest.mark.parametrize("keep", list(Keep))
async def test_a_title_the_owner_wrote_is_never_removed_without_a_word(
    connected: Back, keep: Keep
) -> None:
    """Review S1: cancelled here, and in Google only the title changed."""
    salon = connected
    _, event_id = await salon.booked(9)
    await salon.move(salon.noa)
    await salon.cancelled(salon.id_of(event_id))
    event = salon.fake.events[event_id]
    event.edit(summary="לשאול אותה על הצבע")
    await salon.start()
    await salon.copy_all()
    seen = await salon.finish()
    assert isinstance(seen, BackView) and not event.cancelled
    assert [c.event_id for c in seen.conflicts] == [event_id] and not seen.removals
    said = [BackChoice(event_id=event_id, version=event.etag, keep=keep)]
    assert isinstance(await salon.finish(choices=said), DiarySettings)
    assert event.cancelled is (keep is Keep.OURS)


async def test_a_series_the_owner_made_is_never_removed(connected: Back) -> None:
    """Review S2: the booking's event was made weekly, in Google."""
    salon = connected
    _, event_id = await salon.booked(9)
    event = salon.fake.events[event_id]
    event.edit(recurrence=("RRULE:FREQ=WEEKLY;COUNT=4",))
    await salon.move(salon.noa)
    assert salon.target.sql("select version from public.diary_copies") == ["kept"]
    await salon.start()
    await salon.copy_all()  # it is there, at its hour: nothing is written
    assert salon.fake.patches == [] and len(salon.fake.events) == 1
    await salon.stay()
    await salon.cancelled(salon.id_of(event_id))
    await salon.start()
    await salon.copy_all()
    seen = await salon.finish()
    assert isinstance(seen, BackView) and not event.cancelled
    assert [(c.event_id, c.google_series) for c in seen.conflicts] == [(event_id, True)]
    # Not even on the owner's word here: the other weeks are not this appointment's.
    said = [BackChoice(event_id=event_id, version=event.etag, keep=Keep.OURS)]
    assert isinstance(await salon.finish(choices=said), DiarySettings)
    assert not event.cancelled and salon.fake.deletes == []


async def test_an_appointment_moved_here_gets_its_own_event_beside_a_series(
    connected: Back,
) -> None:
    salon = connected
    _, event_id = await salon.booked(9)
    await salon.move(salon.noa)
    await salon.moved(salon.id_of(event_id), 15)
    event = salon.fake.events[event_id]
    event.edit(recurrence=("RRULE:FREQ=WEEKLY;COUNT=4",))
    await salon.start()
    (conflict,) = (await salon.copy()).conflicts
    assert conflict.google_series
    said = [BackChoice(event_id=event_id, version=event.etag, keep=Keep.OURS)]
    await salon.copy_all(choices=said)
    assert isinstance(await salon.finish(choices=said), DiarySettings)
    assert salon.fake.patches == salon.fake.deletes == []
    (made,) = [e for key, e in salon.standing().items() if key != event_id]
    assert made.start == at(TUESDAY, 15) and event.start == at(TUESDAY, 9)


async def test_to_another_google_account_everything_is_copied_anew(
    connected: Back,
) -> None:
    """Review S6: a link of one account is no copy in the other, either way."""
    salon = connected
    await salon.booked(9)
    await salon.move(salon.noa)
    await salon.desk(10, salon.dana)
    await salon.chatted(11, "נועה")
    await salon.go_back()
    first = salon.fake.events
    await salon.move()
    await salon.other_account()
    seen = await salon.view()
    assert (seen.total, seen.copied, seen.to_add) == (3, 0, 3)
    await salon.go_back()
    assert salon.hours() == salon.diary() and len(salon.fake.events) == 3
    assert not any(e.cancelled for e in first.values())
    # And the first one again: its own copies are known.
    await salon.move()
    salon.fake.email, salon.fake.events = "salon.owner@example.com", first
    await salon.google.connect()
    assert (await salon.view()).copied == 3


async def test_stay_from_another_account_says_what_is_left(salon: Back) -> None:
    """Its 404 says nothing of the copies in the first."""
    await salon.desk(9, salon.noa)
    await salon.start()
    await salon.copy_all()
    first = salon.fake.events
    await salon.other_account()
    done = await salon.stay()
    assert [e.starts_at for e in done.left] == [at(TUESDAY, 9)]
    salon.fake.email, salon.fake.events = "salon.owner@example.com", first
    await salon.google.connect()
    assert (await salon.stay()).left == [] and salon.standing() == {}


async def test_more_than_one_list_holds(
    salon: Back, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A Google calendar past the bound of one list does not keep a salon here."""
    await salon.desk(9, salon.noa)
    for n in range(520):
        salon.writes(f"e{n}", MONDAY_MORNING + timedelta(hours=8 * n + 1))
    await salon.go_back()
    assert len(salon.fake.events) == 521


# --- criterion 6: a copy that fails, and "stay" ---


async def test_one_that_fails_is_named_and_stay_takes_the_others_back(
    salon: Back,
) -> None:
    await twelve(salon)
    salon.writes("lunch", at(WEDNESDAY, 15))
    await salon.start()
    count = 0

    async def seventh(operation: str) -> None:
        nonlocal count
        count += operation == "insert"
        if operation == "insert" and count >= 7 and count <= 11:
            salon.fake.fail("insert", "server_error")

    salon.fake.before = seventh
    steps = await salon.copy_all()
    salon.fake.before = None
    failed = [f for s in steps for f in s.failed]
    assert [f.customer_name for f in failed] == [NAME] and steps[-1].copied == 11
    seen = await salon.finish()
    assert isinstance(seen, BackView) and seen.to_add == 1
    assert salon.mode() == "own" and salon.paused()

    copies = {k: e for k, e in salon.standing().items() if k != "lunch"}
    edited = next(iter(copies))
    copies[edited].edit(summary="שיניתי בגוגל")
    before = salon.appointments()
    done = await salon.stay()
    assert done.left == [] and len(done.edited) == 1
    assert set(salon.standing()) == {"lunch", edited}
    assert salon.mode() == "own" and not salon.paused()
    assert salon.appointments() == before
    # She books again, and so does the desk.
    assert await salon.calendar() is not None
    await salon.chatted(14, "דנה", day=WEDNESDAY)
    # A later attempt: everything once more, and the one the owner changed is there.
    await salon.go_back()
    assert edited in salon.standing()
    del salon.fake.events["lunch"]
    assert [h[:11] for h in salon.hours()] == [d[:11] for d in salon.diary()]


async def test_stay_when_google_does_not_answer(salon: Back) -> None:
    """The owner stays anyway; what is left there is named, tried again when asked, and
    never comes back as a second appointment or a block."""
    noa = await salon.desk(9, salon.noa)
    await salon.desk(10, salon.dana)
    await salon.start()
    await salon.copy_all()
    salon.fake.fail("delete", "server_error", times=2)
    done = await salon.stay()
    assert [e.starts_at for e in done.left] == [at(TUESDAY, 9), at(TUESDAY, 10)]
    assert salon.mode() == "own" and not salon.paused()
    assert len(salon.standing()) == 2
    salon.fake.fail("delete", "timeout_after")  # one goes, unheard
    salon.fake.fail("delete", "server_error")
    assert len((await salon.stay()).left) == 2 and len(salon.standing()) == 1

    # Left standing, and the appointment moves on here.
    await salon.moved(noa, 15)
    await salon.back()
    shown = await salon.look()
    assert not (shown.events or shown.appointments or shown.removed)
    await salon.press(decided(shown))
    assert salon.blocks() == [] and len(salon.appointments()) == 2
    # And the next way back leaves each there once, under ids of its own.
    await salon.go_back()
    assert salon.hours() == salon.diary() and len(salon.standing()) == 2


async def test_a_removal_that_lands_late_takes_no_later_copy_with_it(
    salon: Back,
) -> None:
    """Asked for when the owner stayed, done by Google after the next copy began: the
    event is never counted as a copy, so its going takes nothing."""
    await salon.desk(9, salon.noa)
    await salon.start()
    await salon.copy_all()
    (first,) = salon.standing()
    salon.fake.fail("delete", "timeout")
    assert len((await salon.stay()).left) == 1
    assert list(salon.standing()) == [first]
    await salon.start()
    await salon.copy_all()
    assert first not in salon.standing()
    assert isinstance(await salon.finish(), DiarySettings)
    assert salon.hours() == salon.diary()


@pytest.mark.parametrize(
    ("after", "tolerance", "edited"),
    [(None, 10, False), (3600, 10, True), (5, 10, False), (5, 2, True)],
)
async def test_stay_removes_a_copy_never_read_back_only_if_nobody_wrote_on_it(
    salon: Back, after: int | None, tolerance: int, edited: bool
) -> None:
    """Review S1: the event was made, and reading it back failed. Changed within the
    reconciler's tolerance, a setting, it still counts as our own create."""
    salon.settings = salon.settings.model_copy(
        update={"calendar_reconcile_touch_tolerance_seconds": tolerance}
    )
    await salon.desk(9, salon.noa)
    await salon.start()

    async def fail_after(operation: str) -> None:
        if salon.fake.events:
            salon.fake.fail("get", "server_error")

    salon.fake.before = fail_after
    assert len((await salon.copy()).failed) == 1
    salon.fake.before = None
    salon.fake._failures.clear()
    (event,) = salon.fake.events.values()
    if after is not None:
        event.edit(summary="מעדיפה שקט", after=timedelta(seconds=after))
    done = await salon.stay()
    assert (len(done.edited), done.left, done.unknown) == (int(edited), [], [])
    assert event.cancelled is not edited


async def test_stay_names_a_copy_google_never_answered_for(salon: Back) -> None:
    """Review S7: it is not there now, and may still come. After some minutes it does
    not."""
    await salon.desk(9, salon.noa)
    await salon.start()
    salon.fake.fail("insert", "timeout", times=5)
    assert len((await salon.copy()).failed) == 1
    done = await salon.stay()
    assert [u.starts_at for u in done.unknown] == [at(TUESDAY, 9)]
    assert (done.left, done.edited) == ([], [])
    salon.target.sql(
        "update public.diary_copies set created_at = created_at - interval '6 minutes',"
        " updated_at = updated_at - interval '6 minutes'"
    )
    assert (await salon.stay()).unknown == []


async def test_an_edit_while_the_copy_is_read_back_is_not_taken_back(
    salon: Back,
) -> None:
    """The owner stays and writes on the event before the other page reads it."""
    await salon.desk(9, salon.noa)
    await salon.start()
    reading, go_on = asyncio.Event(), asyncio.Event()

    async def hold(operation: str) -> None:
        if operation == "get" and salon.fake.events and not reading.is_set():
            reading.set()
            await go_on.wait()

    salon.fake.before = hold
    copy = asyncio.create_task(salon.copy())
    await reading.wait()
    (event,) = salon.fake.events.values()
    event.edit(summary="מעדיפה שקט")
    assert len((await salon.stay()).edited) == 1
    go_on.set()
    assert (await refused(copy)).reason is SwitchReason.NOT_PAUSED
    assert not event.cancelled


async def test_stay_while_a_copy_is_on_its_way(salon: Back) -> None:
    """Another page is still copying: what it makes after the stay is taken back."""
    await salon.desk(9, salon.noa)
    await salon.start()
    writing, go_on = asyncio.Event(), asyncio.Event()

    async def hold(operation: str) -> None:
        if operation == "insert":
            writing.set()
            await go_on.wait()

    salon.fake.before = hold
    copy = asyncio.create_task(salon.copy())
    await writing.wait()
    done = await salon.stay()  # nothing of it is there yet
    assert (done.left, len(done.unknown)) == ([], 1)
    go_on.set()
    assert (await refused(copy)).reason is SwitchReason.NOT_PAUSED
    assert salon.standing() == {} and salon.mode() == "own"
    assert salon.target.sql("select event_id from public.diary_copies") == []


async def test_stay_just_before_a_copy_is_made(connected: Back) -> None:
    """Nothing is made for an attempt that has ended."""
    salon = connected
    _, event_id = await salon.booked(9)
    await salon.move(salon.noa)
    salon.fake.events[event_id].edit(cancelled=True)
    await salon.start()
    salon.fake.inserts.clear()

    async def stay(operation: str) -> None:
        salon.fake.before = None
        await salon.stay()

    salon.fake.before = stay
    assert (await refused(salon.copy())).reason is SwitchReason.NOT_PAUSED
    assert salon.fake.inserts == [] and salon.standing() == {}


async def test_an_event_moved_in_place_stays_where_the_diary_has_it(
    connected: Back,
) -> None:
    salon = connected
    _, event_id = await salon.booked(9)
    await salon.move(salon.noa)
    await salon.moved(salon.id_of(event_id), 15)
    await salon.start()
    await salon.copy_all()
    done = await salon.stay()
    assert (done.left, done.edited) == ([], [])
    assert salon.standing()[event_id].start == at(TUESDAY, 15)
    await salon.go_back()
    assert list(salon.standing()) == [event_id]


async def test_stay_never_asks_google_to_remove_a_series(salon: Back) -> None:
    """Panel S12: the owner made a copy weekly before it was read back."""
    await salon.desk(9, salon.noa)
    await salon.start()

    async def weekly(operation: str) -> None:
        if operation == "get" and salon.fake.events:
            salon.fake.before = None
            (event,) = salon.fake.events.values()
            event.edit(recurrence=("RRULE:FREQ=WEEKLY;COUNT=4",))

    salon.fake.before = weekly
    assert (await salon.copy()).copied == 1
    assert salon.target.sql("select version from public.diary_copies") == ["kept"]
    for _ in range(2):
        done = await salon.stay()
        assert [e.starts_at for e in done.edited] == [at(TUESDAY, 9)]
        assert (done.left, done.unknown, salon.fake.deletes) == ([], [], [])
    assert len(salon.standing()) == 1


@pytest.mark.parametrize("connection", ["expired", "removed"])
async def test_stay_after_part_of_a_copy_with_no_connection(
    salon: Back, connection: str
) -> None:
    """Panel Q4: she books here at once; the five stay there and are named, until
    Google is connected again."""
    await twelve(salon)
    await salon.start()
    await salon.copy()
    if connection == "expired":
        salon.fake.revoke(salon.google.refresh_token())
    else:
        salon.target.sql("delete from public.integrations")
    done = await salon.stay()
    assert (len(done.left), done.edited, done.unknown) == (5, [], [])
    assert salon.mode() == "own" and not salon.paused()
    assert await salon.calendar() is not None and len(salon.standing()) == 5
    await salon.google.connect()
    done = await salon.stay()
    assert (done.left, done.edited, done.unknown) == ([], [], [])
    assert salon.standing() == {}
    await salon.go_back()
    assert salon.hours() == salon.diary() and len(salon.standing()) == 12


async def test_google_that_is_connected_is_not_left_blind(salon: Back) -> None:
    """Panel M1: with a working connection she would book there and not know what is
    only here, also while Google is slow."""
    await salon.desk(9, salon.noa)
    await salon.start()
    before = salon.state()
    assert not (await salon.view()).can_leave
    assert (await refused(salon.leave())).reason is SwitchReason.GOOGLE_CONNECTED
    salon.fake.fail("list", "server_error", times=2)
    seen = await salon.view()
    assert (seen.google, seen.can_leave) == (GoogleRead.UNREADABLE, False)
    assert (await refused(salon.leave())).reason is SwitchReason.GOOGLE_CONNECTED
    assert salon.state() == before


@pytest.mark.parametrize("connection", ["needs_reconnect", "none"])
async def test_leaving_without_google_needs_its_own_yes(
    salon: Back, connection: str
) -> None:
    """Google is gone for good: nothing is copied, and the audit says so. She has no
    calendar then, so she takes messages."""
    await salon.desk(9, salon.noa)
    await salon.start()
    if connection == "none":
        salon.target.sql("delete from public.integrations")
    else:  # found out by the very look that says whether the way is open
        salon.fake.revoke(salon.google.refresh_token())
    assert (await salon.view()).can_leave

    assert (await refused(salon.leave(False))).reason is SwitchReason.NOT_CONFIRMED
    assert salon.mode() == "own" and salon.paused()
    assert (await salon.leave()).mode is Mode.GOOGLE
    assert salon.mode() == "google" and not salon.paused()
    assert salon.fake.events == {} and await salon.calendar() is None
    assert '{"mode": "google", "copied": false}' in salon.target.sql(
        "select payload::text from public.audit_events"
    )


async def test_left_after_part_of_a_copy_and_back_here_doubles_nothing(
    salon: Back,
) -> None:
    """Panel Q4: five of twelve are in Google when the connection ends."""
    await twelve(salon)
    await salon.start()
    await salon.copy()
    salon.fake.revoke(salon.google.refresh_token())
    assert len((await salon.copy()).failed) == 5
    await salon.leave()
    before = salon.diary()
    await salon.google.connect()
    seen = await salon.look()
    assert (seen.appointments, seen.events, seen.removed) == ([], [], [])
    assert (seen.cancelled_here, seen.gone, seen.not_read) == ([], [], [])
    await salon.press(decided(seen))
    assert salon.diary() == before and len(before) == 12 and salon.blocks() == []
    await salon.go_back()
    assert salon.hours() == before and len(salon.fake.events) == 12


# --- two pages: what happens while one of them reads Google ---


async def again(salon: Back) -> None:
    await salon.stay()
    await salon.start()


async def other_google(salon: Back) -> None:
    await salon.other_account()


@pytest.mark.parametrize("removes", [False, True])
@pytest.mark.parametrize(
    ("meanwhile", "reason"),
    [
        (Back.stay, SwitchReason.NOT_PAUSED),
        (again, SwitchReason.NOT_PAUSED),
        (other_google, SwitchReason.GOOGLE),
    ],
)
async def test_an_attempt_that_ended_while_google_was_read_finishes_nothing(
    connected: Back,
    removes: bool,
    meanwhile: Callable[[Back], Awaitable[Any]],
    reason: SwitchReason,
) -> None:
    """Panel Q1: the end is held at Google's list. All is there, and with `removes` an
    event of a cancelled appointment waits to go: it stays too."""
    salon = connected
    _, event_id = await salon.booked(9)
    _, dropped = await salon.booked(10)
    await salon.move(salon.noa)
    if removes:
        await salon.cancelled(salon.id_of(dropped))
    await salon.start()
    await salon.copy_all()
    first = salon.fake.events
    salon.fake.deletes.clear()

    async def hold(operation: str) -> None:
        if operation == "list":
            salon.fake.before = None
            listed = dict(salon.fake.events)
            await meanwhile(salon)
            if meanwhile is other_google:  # what the page reads is still the first
                salon.fake.events = listed

    salon.fake.before = hold
    finish = salon.finish(removals=[dropped] if removes else [])
    assert (await refused(finish)).reason is reason
    assert salon.mode() == "own" and salon.fake.deletes == []
    assert not any(first[one].cancelled for one in (event_id, dropped))
    assert salon.paused() is (meanwhile is not Back.stay)


async def test_an_end_that_finds_its_copies_taken_back_says_the_pause_is_over(
    salon: Back,
) -> None:
    """Panel Q1: "stay" removed them before the list was answered, so they are missing:
    the page must not show that as an attempt that goes on."""
    await salon.desk(9, salon.noa)
    await salon.start()
    await salon.copy_all()

    async def hold(operation: str) -> None:
        if operation == "list":
            salon.fake.before = None
            await salon.stay()

    salon.fake.before = hold
    assert (await refused(salon.finish())).reason is SwitchReason.NOT_PAUSED
    assert salon.mode() == "own" and salon.standing() == {}


async def test_a_batch_never_writes_to_an_account_connected_just_now(
    salon: Back, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Panel Q1: between reading whose links count and being handed the calendar. The
    link was written and its create never answered, so nothing else asks."""
    await salon.desk(9, salon.noa)
    await salon.start()
    salon.fake.fail("insert", "timeout", times=5)
    assert len((await salon.copy()).failed) == 1
    links = salon.target.sql("select account, version from public.diary_copies")
    reach = switch_module.connected_google

    async def another(*way: Any) -> Any:
        monkeypatch.setattr(switch_back_module, "connected_google", reach)
        await salon.other_account()
        return await reach(*way)

    monkeypatch.setattr(switch_back_module, "connected_google", another)
    salon.fake.inserts.clear()
    assert (await refused(salon.copy())).reason is SwitchReason.GOOGLE
    assert salon.fake.inserts == [] and salon.fake.events == {}
    assert salon.target.sql("select account, version from public.diary_copies") == links


# --- criterion 7: nothing changes during the pause ---


async def test_no_path_changes_an_appointment_during_the_pause(salon: Back) -> None:
    noa = await salon.desk(9, salon.noa)
    event_id = await salon.chatted(15, "נועה")
    # As the worker's role makes it: hers to move and to cancel.
    salon.target.sql(
        "update public.diary_appointments set by_receptionist = true "
        f"where request_key = '{request_key_of(event_id)}'"
    )
    held = salon.own()  # a turn that began before the pause
    assert (await held.upcoming([event_id], now=salon.now))[0].changeable
    async with salon.google.scope()() as session:
        off = await add_time_off(
            session,
            salon.business,
            TimeOffRequest(starts_at=at(WEDNESDAY, 9), ends_at=at(WEDNESDAY, 10)),
            salon.now,
            limit=500,
        )
    assert (await salon.calendar()).capabilities.people  # type: ignore[union-attr]
    before = salon.appointments(), salon.blocks()
    # A customer was shown the times, and the pause begins before the yes.
    booked = await salon.chat(11, "נועה", calendar=held, between=salon.start)
    assert body(booked)["error"] == "no_calendar" and salon.paused()

    async def add_off() -> None:
        async with salon.google.scope()() as session:
            await add_time_off(
                session,
                salon.business,
                TimeOffRequest(starts_at=at(WEDNESDAY, 11), ends_at=at(WEDNESDAY, 12)),
                salon.now,
                limit=500,
            )

    async def drop_off() -> None:
        async with salon.google.scope()() as session:
            await remove_time_off(session, salon.business, off.time_off.id)

    async def missed() -> None:
        async with salon.google.scope()() as session:
            await mark_no_show(session, salon.business, noa, True, at(TUESDAY, 10))

    for call in (
        salon.desk(11, salon.noa),
        salon.moved(noa, 11),
        salon.cancelled(noa),
        missed(),
        add_off(),
        drop_off(),
    ):
        with pytest.raises(AppError) as error:
            await call
        assert error.value.code is ErrorCode.DIARY_PAUSED, call

    # A new turn of hers has no calendar, so she takes a message.
    assert await salon.calendar() is None
    # One that began before is refused as well, whatever it asks.
    moving = held.move(
        TreatmentAsk(HAIRCUT, "תספורת אישה", 60, "Asia/Jerusalem"),
        event_id=event_id,
        shown_person_id=salon.noa,
        shown_start=at(TUESDAY, 15),
        person_id=salon.noa,
        start=at(TUESDAY, 16),
        now=salon.now,
        verified_phone=PHONE,
    )
    cancelling = held.cancel(
        event_id=event_id,
        shown_person_id=salon.noa,
        shown_start=at(TUESDAY, 15),
        now=salon.now,
    )
    for change in (moving, cancelling):
        with pytest.raises(PeopleRefused) as refusal:
            await change
        assert refusal.value.code is PeopleCode.DIARY_OFF
    assert not any(a.changeable for a in await held.upcoming([event_id], now=salon.now))
    assert (salon.appointments(), salon.blocks()) == before

    await salon.stay()
    assert await salon.calendar() is not None
    await salon.moved(noa, 11)


async def test_twenty_rounds_of_a_booking_and_the_pause_at_once(salon: Back) -> None:
    """On connections of their own: a yes in the same instant is booked and then copied,
    or refused. Never booked and not copied. The first four rounds are one after the
    other, the chat and the desk each way round, so that both orders are seen on any
    machine; the rest race."""
    orders: list[bool] = []
    for n in range(20):
        day = TUESDAY + timedelta(days=(0, 1, 2, 5, 6, 7)[n % 6])
        hour = (9, 10, 11, 13)[n // 6]
        start = at(day, hour)

        async def yes(hour: int = hour, day: date = day, n: int = n) -> bool:
            if n % 2:
                try:
                    await salon.desk(hour, salon.noa, day=day)
                except AppError as error:
                    assert error.code is ErrorCode.DIARY_PAUSED
                    return False
                return True
            outcome = await salon.chat(hour, "נועה", day=day)
            return outcome.outcome == "booked"

        if n < 2:
            booked, _ = await yes(), await salon.start()
        elif n < 4:
            _, booked = await salon.start(), await yes()
        else:
            booked, _ = await asyncio.gather(
                after((n % 5) * 0.01, yes()), after((n // 5) * 0.03, salon.start())
            )
        orders.append(booked)
        rows = salon.target.sql(
            "select 1 from public.diary_appointments where status = 'booked' "
            f"and starts_at = '{start.isoformat()}'"
        )
        assert len(rows) == booked
        await salon.copy_all()
        assert isinstance(await salon.finish(), DiarySettings)
        in_google = [e for e in salon.standing().values() if e.start == start]
        assert len(in_google) == booked and salon.hours() == salon.diary()
        seen = await salon.look()
        assert not (seen.appointments or seen.events or seen.removed)
        assert isinstance(await salon.press(decided(seen)), DiarySettings)
    assert orders[:4] == [True, True, False, False]


async def test_a_booking_that_holds_the_lock_is_waited_for(salon: Back) -> None:
    """The booking's transaction is open when the pause wants the lock."""
    async with salon.google.scope()() as session:
        await add_appointment(
            session,
            salon.business,
            AppointmentRequest(
                request_key=uuid.uuid4(),
                staff_id=salon.noa,
                service_id=HAIRCUT,
                starts_at=at(TUESDAY, 9),
                customer_name=NAME,
                phone=DESK_PHONE,
            ),
            salon.now,
            settings=salon.settings,
        )
        start = asyncio.create_task(salon.start())
        await asyncio.sleep(0.3)
        assert not start.done() and not salon.paused()
    assert (await start).total == 1


async def test_the_worker_s_turn_sees_the_pause_and_her_fresh_booking_is_waited_for(
    salon: Back, throwaway: Target, google_built: tuple[str, JobPrincipal]
) -> None:
    """A customer's own turn runs in the worker, as `aibos_job`. Its appointment is
    written a moment before the row that names its event: until then it is not copied,
    or it would get another id."""
    made = worker_engine(throwaway.settings, google_built[0], google_built[1])
    try:
        job: JobScope = business_scope(made, job_role=google_built[1].role)

        def side() -> AbstractAsyncContextManager[AsyncSession]:
            return job.side(salon.business)

        held = DiaryCalendar(side, salon.business, as_job=True)
        event_id = await salon.chatted(9, "נועה", calendar=held, scope=side)
        refusal = await salon.chat(
            10, "נועה", calendar=held, scope=side, between=salon.start
        )
        assert body(refusal)["error"] == "no_calendar"
    finally:
        await made.dispose()
    salon.target.sql("update public.bookings set calendar_provider = 'demo'")  # unseen
    step = await salon.copy()
    assert [f.starts_at for f in step.failed] == [at(TUESDAY, 9)]
    assert salon.fake.events == {}
    salon.target.sql("update public.bookings set calendar_provider = 'diary'")
    await salon.copy()
    assert isinstance(await salon.finish(), DiarySettings)
    assert list(salon.fake.events) == [event_id]


# --- criterion 8: there, back and there again ---


async def test_there_back_and_there_again_doubles_nothing(connected: Back) -> None:
    salon = connected
    for hour in (9, 10):
        await salon.booked(hour)
    salon.writes("lunch", at(TUESDAY, 13))
    await salon.move(salon.noa)
    desk_same = await salon.desk(14, salon.noa)
    desk_moved = await salon.desk(15, salon.dana)
    desk_deleted = await salon.desk(16, salon.dana)
    await salon.go_back()
    first = salon.appointments()
    links = dict(
        row.split(" ")
        for row in salon.target.sql(
            "select appointment_id || ' ' || event_id from public.diary_copies"
        )
    )
    # Nothing changed: silent, and nothing is asked.
    seen = await salon.look()
    assert (seen.appointments, seen.removed, seen.already_here) == ([], [], 5)
    assert [e.key for e in seen.events] == ["lunch"]

    salon.fake.events[links[str(desk_moved)]].edit(
        start=at(WEDNESDAY, 9), end=at(WEDNESDAY, 10)
    )
    salon.fake.events[links[str(desk_deleted)]].edit(cancelled=True)
    seen = await salon.look()
    assert [(a.id, a.starts_at, a.staff_id) for a in seen.appointments] == [
        (desk_moved, at(WEDNESDAY, 9), salon.dana)
    ]
    assert [(a.id, a.starts_at) for a in seen.removed] == [
        (desk_deleted, at(TUESDAY, 16))
    ]
    assert seen.already_here == 3
    assert isinstance(await salon.press(decided(seen, salon.dana)), DiarySettings)
    noa, dana = salon.noa, salon.dana
    assert len(first) == 5 and salon.appointments() == [
        f"{noa} 06-01 09:00-10:00 booked",
        f"{noa} 06-01 10:00-11:00 booked",
        f"{noa} 06-01 14:00-15:00 booked",
        f"{dana} 06-01 16:00-17:00 cancelled",
        f"{dana} 06-02 09:00-10:00 booked",
    ]
    assert salon.blocks() == ["everyone 06-01 13:00-14:00"]
    assert desk_same
    # And once more to Google: nothing is written, nothing is removed.
    salon.fake.inserts.clear()
    events = {k: replace(e) for k, e in salon.fake.events.items()}
    await salon.go_back()
    assert salon.fake.inserts == [] and salon.fake.events == events


# --- who ---


async def test_only_an_owner_or_an_administrator_goes_back(salon: Back) -> None:
    await salon.desk(9, salon.noa)
    other = salon.google.second

    async def status() -> set[int]:
        way = salon.way(other)
        scope = salon.google.scope(other)
        found = set()
        for call in (
            salon.view(**way),
            salon.start(**way),
            salon.copy(**way),
            salon.finish(**way),
            stay_here(
                scope,
                salon.business,
                google=salon.google.google,
                settings=salon.settings,
            ),
            leave_without_google(scope, salon.business, confirmed=True),
        ):
            with pytest.raises(AppError) as error:
                await call
            found.add(error.value.status_code)
        return found

    assert await status() == {404}
    for role in ("operator", "viewer"):
        salon.google.member(other, role)
        assert await status() == {403}
    await salon.start()
    assert await status() == {403}
    assert salon.fake.events == {} and salon.mode() == "own"
    salon.google.member(other, "administrator")
    await salon.copy(**salon.way(other))
    assert isinstance(await salon.finish(**salon.way(other)), DiarySettings)

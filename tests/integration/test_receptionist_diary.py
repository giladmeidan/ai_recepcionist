"""The booking tools on our own diary (T352 step 2): the real tools, the real adapter
and the real database, as the worker's job principal and as a member. Faults are put in
by a wrapper around the real adapter.

THROWAWAY ONLY: the fresh database of `test_diary.py`'s job tests. No model and nothing
outside this machine. No chat reaches any of this yet (step 3): each test hands the
tools what the turn will hand them (the reply before, the customer's words, the chat's
looks).

By the brief's criteria: 1 and 2 a person per booking; 3 "booked" only after the diary
committed, and every unknown result; 4 refused with nothing written; 5 the person in the
summary and the yes; 6 the answers, and no customer text outside the appointment; 9 the
salon's approval; 10 an appointment the desk changed. What the diary itself refuses is
`test_diary.py`'s."""

import asyncio
import json
import logging
import traceback
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Any

import pytest
from aibos_api.modules.diary.calendar_adapter import DiaryCalendar
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.calendar_port import (
    CalendarCode,
    CalendarError,
    PeopleCalendarPort,
    event_id_from_key,
)
from aibos_api.modules.receptionist import start_conversation
from aibos_api.modules.tools import (
    PERMISSION_BOOK,
    ToolContext,
    ToolOutcome,
    execute_calendar_tool,
    looked_times,
    read_back,
)
from aibos_api.modules.tools import booking as booking_module
from aibos_api.modules.tools.contact_bookings import BookingRow
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_booking_tools import publish
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_diary import (  # noqa: F401
    NOW,
    VERIFIED,
    Diary,
    clock,
    diary,
    job,
    span,
)
from tests.support.booking_world import HAIRCUT, document

pytestmark = pytest.mark.anyio

NAME, MARK = "אורית כהן", "XMARKER"
QUESTIONS = ["מה אורך השיער?", "יש רגישות?"]


class Faulty:
    """The real adapter with faults: for each call of `method`, in order, what happens
    to it. `before`: a timeout and the call is never made. `after`: the call is made
    and its answer lost. `hang`: made, and no answer until the caller's bound. None: as
    it is."""

    def __init__(self, inner: PeopleCalendarPort) -> None:
        self.inner = inner
        self.faults: dict[str, list[str | None]] = {}
        self.calls: list[str] = []

    def __getattr__(self, name: str) -> Any:
        real = getattr(self.inner, name)
        if not asyncio.iscoroutinefunction(real):
            return real

        async def call(*args: Any, **kwargs: Any) -> Any:
            self.calls.append(name)
            queue = self.faults.get(name)
            fault = queue.pop(0) if queue else None
            if fault == "before":
                raise CalendarError(CalendarCode.TIMEOUT)
            result = await real(*args, **kwargs)
            if fault == "after":
                raise CalendarError(CalendarCode.TIMEOUT)
            if fault == "hang":
                await asyncio.sleep(30)
            return result

        return call


class World:
    """A salon on our diary with three people, a published version of it, and the
    tools as a turn would call them."""

    def __init__(
        self,
        diary: Diary,  # noqa: F811
        scope: Callable[[], AbstractAsyncContextManager[AsyncSession]],
    ) -> None:
        self.diary, self.scope = diary, scope
        self.business = diary.business
        self.calendar = Faulty(DiaryCalendar(scope, diary.business, as_job=True))
        self.document = document()
        self.people: dict[str, str] = {}
        self.reads: dict[uuid.UUID, list[dict[str, Any]]] = {}

    async def open(self, **rules: Any) -> "World":
        salon = self.diary
        salon.target.sql(
            "insert into public.services (business_id, id, name, duration_minutes) "
            f"values ('{self.business}', '{HAIRCUT}', 'תספורת אישה', 60)"
        )
        salon.cut = HAIRCUT
        await salon.own()
        for name in ("נועה", "דנה", "מיכל"):
            self.people[name] = await salon.person(name)
        await salon.ok(
            "PUT",
            "/settings",
            {"step_minutes": 60, "questions": QUESTIONS, **rules},
        )
        publish(salon.target, self.business, salon.users[0].id)
        return self

    async def conversation(self) -> uuid.UUID:
        me = UserContext(user_id=self.diary.users[0].id)
        async with user_session_scope(self.diary.factory, me) as session:
            made = await start_conversation(
                session, self.business, channel="playground"
            )
        self.reads[made.conversation_id] = []
        return made.conversation_id

    def context(self, conversation: uuid.UUID, **more: Any) -> ToolContext:
        values: dict[str, Any] = {
            "business_id": self.business,
            "conversation_id": conversation,
            "turn": 2,
            "customer_texts": ("כן",),
            "permissions": frozenset({PERMISSION_BOOK}),
            "contact_phone": VERIFIED,
            "document": self.document,
            "now": NOW,
            "calendar": self.calendar,
            "looked": looked_times(self.reads[conversation]),
        }
        return ToolContext(**{**values, **more})

    async def run(
        self, context: ToolContext, name: str, given: dict[str, Any]
    ) -> ToolOutcome:
        kept = self.reads[context.conversation_id]

        async def leave(session: AsyncSession, outcome: ToolOutcome) -> None:
            for read in (outcome.read, outcome.offered):
                if read is not None:
                    kept.append(read)

        return await execute_calendar_tool(
            self.scope, context, name, given, leave=leave
        )

    async def look(
        self, conversation: uuid.UUID, person: str | None = None, **more: Any
    ) -> ToolOutcome:
        return await self.run(
            self.context(conversation, **more),
            "check_availability",
            {
                "service_id": str(HAIRCUT),
                "from_date": "2027-01-11",
                "person": person,
            },
        )

    async def book(
        self,
        conversation: uuid.UUID,
        hour: int,
        person: str,
        *,
        answers: list[dict[str, str]] | None = None,
        name: str = NAME,
        reply: str | None = None,
        phone: str | None = None,
        **more: Any,
    ) -> ToolOutcome:
        """A yes to a summary of Monday 11 January at `hour` with `person`."""
        more.setdefault(
            "previous_reply",
            reply
            or f"לקבוע תספורת אישה ביום שני 11.1 בשעה {hour:02}:00 אצל {person} "
            f"על שם {name}?",
        )
        return await self.run(
            self.context(conversation, **more),
            "create_booking",
            {
                "service_id": str(HAIRCUT),
                "start": clock(f"{hour:02}:00"),
                "name": name,
                "phone": phone,
                "person": person,
                "answers": answers,
            },
        )

    def appointments(self) -> list[str]:
        """`<hour> <person> <status>` of each, earliest first."""
        return self.diary.target.sql(
            "select to_char(a.starts_at at time zone 'Asia/Jerusalem', 'HH24') || ' ' "
            "|| s.name || ' ' || a.status from public.diary_appointments a "
            "join public.diary_staff s on s.id = a.staff_id "
            f"where a.business_id = '{self.business}' order by a.starts_at, s.name"
        )

    def count(self, table: str) -> int:
        return int(
            self.diary.target.sql(
                f"select count(*) from public.{table} "
                f"where business_id = '{self.business}'"
            )[0]
        )

    def answers(self) -> Any:
        (stored,) = self.diary.target.sql(
            "select answers::text from public.diary_appointments "
            f"where business_id = '{self.business}'"
        )
        return json.loads(stored)


@pytest.fixture
async def world(diary: Diary, job: Any) -> AsyncIterator[World]:  # noqa: F811
    yield await World(diary, lambda: job(diary.business)).open()


def body(outcome: ToolOutcome) -> dict[str, Any]:
    return json.loads(outcome.content)  # type: ignore[no-any-return]


def answered(*texts: str) -> list[dict[str, str]]:
    """The model's `answers`: the salon's questions in their order, each with a text."""
    return [
        {"question": q, "answer": a} for q, a in zip(QUESTIONS, texts, strict=False)
    ]


def told(outcome: ToolOutcome) -> list[tuple[str, str]]:
    """The hour and person of each time a result gives."""
    return [(s["start"][11:13], s["person"]) for s in body(outcome)["slots"]]


# --- a person per booking -------------------------------------------------------------


async def test_three_chats_book_one_hour_each_with_another_person(
    world: World,
) -> None:
    given: list[str] = []
    for _ in range(3):
        chat = await world.conversation()
        found = await world.look(chat)
        person = dict(told(found))["10"]  # whoever is free, picked by code
        booked = await world.book(chat, 10, person)
        assert (booked.outcome, body(booked)["person"]) == ("booked", person)
        given.append(person)
    # Each time the one with the fewest that day; a tie in the diary's order (by name).
    assert given == ["דנה", "מיכל", "נועה"]
    assert world.appointments() == [f"10 {name} booked" for name in sorted(given)]
    assert world.count("bookings") == 3
    providers = world.diary.target.sql(
        "select distinct calendar_provider from public.bookings "
        f"where business_id = '{world.business}'"
    )
    assert providers == ["diary"]
    assert "10" not in dict(told(await world.look(await world.conversation())))


async def test_one_chat_books_one_hour_with_two_people(world: World) -> None:
    chat = await world.conversation()
    await world.look(chat, "נועה")
    await world.look(chat, "דנה")
    first = await world.book(chat, 10, "נועה")
    second = await world.book(chat, 10, "דנה", name="טל כהן", turn=3)
    assert (first.outcome, second.outcome, second.repeat) == ("booked", "booked", False)
    assert world.appointments() == ["10 דנה booked", "10 נועה booked"]
    assert world.count("bookings") == 2


async def test_two_chats_that_confirm_one_person_together_make_one_appointment(
    world: World,
) -> None:
    for hour in (10, 11, 12):
        chats = [await world.conversation() for _ in range(2)]
        for chat in chats:
            await world.look(chat, "נועה")
        both = await asyncio.gather(*(world.book(c, hour, "נועה") for c in chats))
        assert sorted(o.error_code or "booked" for o in both) == [
            "booked",
            "slot_taken",
        ]
        (loser,) = [o for o in both if o.error_code]
        others = told(loser)
        assert others[0][0] == str(hour) and others[0][1] != "נועה"
        assert {person for _, person in others[1:]} == {"נועה"}
    assert (len(world.appointments()), world.count("bookings")) == (3, 3)


# --- "booked" only after the diary committed -----------------------------------------


async def chat_that_saw(world: World, person: str = "נועה") -> uuid.UUID:
    chat = await world.conversation()
    assert (await world.look(chat, person)).status == "succeeded"
    world.calendar.calls.clear()
    return chat


def assert_counts(world: World, appointments: int, bookings: int) -> None:
    assert (len(world.appointments()), world.count("bookings")) == (
        appointments,
        bookings,
    )


async def test_a_write_that_never_reached_the_diary_is_not_known_and_not_written_again(
    world: World,
) -> None:
    chat = await chat_that_saw(world)
    world.calendar.faults["book"] = ["before"]
    outcome = await world.book(chat, 10, "נועה")
    assert (outcome.error_code, outcome.outcome) == ("booking_unconfirmed", None)
    assert world.calendar.calls.count("book") == 1
    assert_counts(world, 0, 0)
    assert outcome.booking_key is not None


@pytest.mark.parametrize("fault", ["after", "hang"])
async def test_a_lost_answer_is_read_back(
    world: World, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    monkeypatch.setattr(booking_module, "CALENDAR_CALL_SECONDS", 2.0)
    chat = await chat_that_saw(world)
    world.calendar.faults["book"] = [fault]
    outcome = await world.book(chat, 10, "נועה")
    assert (outcome.outcome, outcome.repeat) == ("booked", False)
    assert world.calendar.calls.count("book") == 1
    assert_counts(world, 1, 1)


async def test_a_lost_answer_with_a_failed_read_back_heals_on_the_retry(
    world: World,
) -> None:
    chat = await chat_that_saw(world)
    world.calendar.faults["book"] = ["after"]
    world.calendar.faults["read_booking"] = [None, "before"]
    outcome = await world.book(chat, 10, "נועה")
    assert outcome.error_code == "booking_unconfirmed"
    assert_counts(world, 1, 0)
    again = await world.book(
        chat, 10, "נועה", turn=3, unconfirmed=frozenset({outcome.booking_key or ""})
    )
    assert again.outcome == "booked"
    assert world.calendar.calls.count("book") == 1
    assert_counts(world, 1, 1)


async def test_a_stop_between_the_appointment_and_its_row_heals_on_the_retry(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat = await chat_that_saw(world)

    async def dies(*_: Any) -> ToolOutcome:
        raise RuntimeError("the process stopped")

    with monkeypatch.context() as broken:
        broken.setattr(booking_module, "_write_booking", dies)
        with pytest.raises(RuntimeError):
            await world.book(chat, 10, "נועה")
    assert_counts(world, 1, 0)
    assert (await world.book(chat, 10, "נועה", turn=3)).outcome == "booked"
    assert_counts(world, 1, 1)


async def test_the_same_call_twice_is_one_appointment(world: World) -> None:
    chat = await chat_that_saw(world)
    first, second = await asyncio.gather(
        world.book(chat, 10, "נועה"), world.book(chat, 10, "נועה")
    )
    assert [first.outcome, second.outcome] == ["booked", "booked"]
    assert sorted([first.repeat, second.repeat]) == [False, True]
    third = await world.book(chat, 10, "נועה", turn=3)
    assert (third.repeat, body(third)["already_done"], body(third)["person"]) == (
        True,
        True,
        "נועה",
    )
    assert_counts(world, 1, 1)


async def test_a_calendar_that_does_not_answer_a_look_books_nothing(
    world: World,
) -> None:
    chat = await chat_that_saw(world)
    world.calendar.faults["look"] = ["before"]
    assert (await world.look(chat)).error_code == "calendar_unavailable"
    world.calendar.faults["rules"] = ["before"]
    refused = await world.book(chat, 10, "נועה")
    assert refused.error_code == "calendar_unavailable"
    assert_counts(world, 0, 0)


# --- refused, nothing written ---------------------------------------------------------


async def test_only_a_start_and_person_a_look_returned_is_booked(world: World) -> None:
    chat = await chat_that_saw(world)
    for hour, person in ((10, "דנה"), (8, "נועה"), (17, "נועה")):
        refused = await world.book(chat, hour, person)
        assert refused.error_code == "time_not_offered"
    assert_counts(world, 0, 0)
    assert "book" not in world.calendar.calls
    unknown = await world.look(chat, "רותם")
    assert (unknown.error_code, body(unknown)["people"]) == (
        "unknown_person",
        ["דנה", "מיכל", "נועה"],
    )


async def test_a_rule_that_changed_after_the_look_refuses_and_offers_others(
    world: World,
) -> None:
    chat = await chat_that_saw(world)
    off = {"starts_at": clock("10:00"), "ends_at": clock("12:00")}
    await world.diary.ok("POST", "/time-off", {**off, "staff_id": world.people["נועה"]})
    refused = await world.book(chat, 10, "נועה")
    assert refused.error_code == "slot_taken"
    assert told(refused) == [
        ("10", "דנה"),
        ("12", "נועה"),
        ("13", "נועה"),
        ("14", "נועה"),
    ]
    assert_counts(world, 0, 0)
    # The other times count as looked at: a yes to one of them books it.
    assert (await world.book(chat, 10, "דנה", turn=3)).outcome == "booked"


async def test_a_person_made_inactive_after_the_look_is_refused(world: World) -> None:
    chat = await chat_that_saw(world)
    await world.diary.ok(
        "PUT",
        f"/staff/{world.people['נועה']}",
        {"name": "נועה", "is_active": False, "service_ids": [], "hours": []},
    )
    assert (await world.book(chat, 10, "נועה")).error_code == "slot_taken"
    assert_counts(world, 0, 0)


async def test_the_published_length_counts_and_the_horizon_is_the_salon_s(
    diary: Diary,  # noqa: F811
    job: Any,  # noqa: F811
) -> None:
    world = await World(diary, lambda: job(diary.business)).open(horizon_days=3)
    diary.target.sql(
        "update public.services set duration_minutes = 240 "
        f"where business_id = '{world.business}'"
    )
    chat = await chat_that_saw(world)
    assert (await world.book(chat, 16, "נועה")).outcome == "booked"
    (minutes,) = diary.target.sql(
        "select extract(epoch from ends_at - starts_at)::int / 60 "
        f"from public.diary_appointments where business_id = '{world.business}'"
    )
    assert minutes == "60"
    far = await world.run(
        world.context(chat),
        "check_availability",
        {"service_id": str(HAIRCUT), "from_date": "2027-01-14", "person": None},
    )
    assert (far.error_code, body(far)["last_day"]) == ("too_far", "2027-01-13")
    assert "14 days" not in far.content
    long = await world.run(
        world.context(chat),
        "check_availability",
        {
            "service_id": str(HAIRCUT),
            "from_date": "2027-01-11",
            "to_date": "2027-03-01",
            "person": None,
        },
    )
    assert long.status == "succeeded"
    assert long.read is not None and long.read["last_day"] == "2027-01-13"


async def test_a_simulation_and_a_diary_switched_off_book_nothing(
    world: World,
) -> None:
    chat = await chat_that_saw(world)
    simulated = await world.book(chat, 10, "נועה", simulation=True)
    assert simulated.error_code == "not_available"
    assert (await world.look(chat, simulation=True)).error_code == "not_available"
    await world.diary.ok("PUT", "/mode", {"mode": "google"})
    assert (await world.book(chat, 10, "נועה")).error_code == "no_calendar"
    assert (await world.look(chat)).error_code == "no_calendar"
    assert_counts(world, 0, 0)


@pytest.mark.parametrize("approval", ["always", "first_visit"])
async def test_a_booking_the_salon_approves_itself_gets_no_times(
    world: World, approval: str
) -> None:
    chat = await chat_that_saw(world)
    await world.diary.ok("PUT", "/settings", {"approval": approval})
    looked = await world.look(chat)
    assert looked.error_code == "approval_needed"
    assert "slots" not in body(looked) and looked.read is None
    assert (await world.book(chat, 10, "נועה")).error_code == "approval_needed"
    assert_counts(world, 0, 0)
    if approval == "first_visit":
        # A number that has been here, and no number (the playground).
        world.diary.target.sql(
            "insert into public.diary_appointments (business_id, staff_id, "
            "service_id, service_name, starts_at, ends_at, customer_name, phone, "
            f"request_key) values ('{world.business}', '{world.people['נועה']}', "
            f"'{HAIRCUT}', 'תספורת', '{clock('09:00', 4)}', '{clock('10:00', 4)}', "
            f"'{NAME}', '{VERIFIED}', gen_random_uuid())"
        )
        assert (await world.look(chat)).status == "succeeded"
        none = await world.look(chat, contact_phone=None)
        assert none.error_code == "approval_needed"


# --- the person in the summary and the yes --------------------------------------------


async def test_no_booking_when_the_summary_left_the_person_out(world: World) -> None:
    chat = await chat_that_saw(world)
    reply = f"לקבוע תספורת אישה ביום שני 11.1 בשעה 10:00 על שם {NAME}?"
    refused = await world.book(chat, 10, "נועה", reply=reply)
    assert (refused.error_code, body(refused)["missing"]) == (
        "read_back_incomplete",
        ["person"],
    )
    other = await world.book(chat, 10, "נועה", customer_texts=("כן, אבל אצל מיכל",))
    assert other.error_code == "not_a_yes"
    assert_counts(world, 0, 0)
    yes = await world.book(chat, 10, "נועה", customer_texts=("כן, אצל נועה",))
    assert yes.outcome == "booked"


# --- the salon's questions ------------------------------------------------------------


async def test_the_answers_the_customer_wrote_reach_the_appointment(
    world: World,
) -> None:
    chat = await chat_that_saw(world)
    said = ("השיער ארוך מאוד", "כן")
    outcome = await world.book(
        chat,
        10,
        "נועה",
        answers=answered("ארוך מאוד", "אין רגישות"),  # the second was never written
        customer_texts=said,
    )
    assert outcome.outcome == "booked"
    stored = [
        {"question": QUESTIONS[0], "answer": "השיער ארוך מאוד"},  # her whole message
        {"question": QUESTIONS[1], "answer": None},
    ]
    assert world.answers() == stored
    listed = await world.diary.ok(
        "GET", "/appointments", **span(clock("10:00"), clock("11:00"))
    )
    (shown,) = listed["appointments"]
    assert shown["answers"] == stored


async def test_a_skipped_question_still_books(world: World) -> None:
    chat = await chat_that_saw(world)
    assert (await world.book(chat, 10, "נועה")).outcome == "booked"
    assert [a["answer"] for a in world.answers()] == [None, None]


async def test_no_answer_text_leaves_the_appointment_even_when_the_database_fails(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    said = (f"התשובה היא {MARK}-answer", "כן")
    given: dict[str, Any] = {
        "answers": answered(f"{MARK}-answer"),
        "customer_texts": said,
    }
    target = world.diary.target
    # A database error that quotes the row it refused.
    target.sql(
        "create function public.t352_fail() returns trigger language plpgsql as "
        "$$ begin raise exception 'refused: %', new.answers::text; end $$"
    )
    target.sql(
        "create trigger t352_fail before insert on public.diary_appointments "
        "for each row execute function public.t352_fail()"
    )
    try:
        chat = await chat_that_saw(world)
        failed = await world.book(chat, 10, "נועה", **given)
    finally:
        target.sql("drop trigger t352_fail on public.diary_appointments")
        target.sql("drop function public.t352_fail()")
    assert failed.error_code == "booking_unconfirmed"
    assert_counts(world, 0, 0)
    booked = await world.book(chat, 10, "נועה", turn=3, **given)
    assert booked.outcome == "booked"
    assert world.answers()[0]["answer"] == said[0]
    written = [failed.content, booked.content, caplog.text, traceback.format_exc()]
    for table in ("audit_events", "tool_invocations", "bookings", "llm_calls"):
        written += target.sql(
            f"select row_to_json(t)::text from public.{table} t "
            f"where t.business_id = '{world.business}'"
        )
    assert MARK not in "".join(written)
    assert MARK not in json.dumps([booked.action, world.reads[chat]])


# --- an appointment the desk changed --------------------------------------------------


async def booked_chat(world: World) -> tuple[uuid.UUID, str]:
    chat = await chat_that_saw(world)
    assert (await world.book(chat, 10, "נועה")).outcome == "booked"
    (made,) = world.diary.target.sql(
        "select id from public.diary_appointments "
        f"where business_id = '{world.business}'"
    )
    return chat, made


async def told_next_chat(world: World) -> tuple[str, int | None]:
    """What a later chat's "when is my appointment" is built from: the booking's row
    checked against the diary."""
    (stored,) = world.diary.target.sql(
        "select row_to_json(b)::text from public.bookings b "
        f"where business_id = '{world.business}'"
    )
    row = json.loads(stored)
    (check,) = await read_back(
        world.calendar,
        [
            BookingRow(
                uuid.UUID(row["id"]),
                row["event_id"],
                row["calendar_provider"],
                row["service_name"],
                row["customer_name"],
                datetime.fromisoformat(row["starts_at"]),
                datetime.fromisoformat(row["ends_at"]),
            )
        ],
        NOW,
    )
    zone = datetime.fromisoformat(clock("10:00")).tzinfo
    hour = None if check.start is None else check.start.astimezone(zone).hour
    return check.state, hour


@pytest.mark.parametrize("change", ["cancelled", "moved", "another person"])
async def test_an_appointment_the_desk_changed_is_never_said_to_be_booked(
    world: World, change: str
) -> None:
    chat, made = await booked_chat(world)
    assert await told_next_chat(world) == ("held", 10)
    if change == "cancelled":
        await world.diary.ok("POST", f"/appointments/{made}/cancel")
        expected: tuple[str, int | None] = ("gone", None)
    elif change == "moved":
        move: dict[str, Any] = {"starts_at": clock("14:00")}
        await world.diary.ok("POST", f"/appointments/{made}/move", move)
        expected = ("held", 14)
    else:
        move = {"starts_at": clock("10:00"), "staff_id": str(world.people["דנה"])}
        await world.diary.ok("POST", f"/appointments/{made}/move", move)
        expected = ("held", 10)
    again = await world.book(chat, 10, "נועה", turn=3)
    assert (again.error_code, again.outcome, again.action) == (
        "booking_changed",
        None,
        None,
    )
    assert await told_next_chat(world) == expected
    assert_counts(world, 1, 1)


async def test_a_repeat_the_diary_cannot_answer_is_not_known(world: World) -> None:
    chat, _ = await booked_chat(world)
    world.calendar.faults["read_booking"] = ["before"]
    again = await world.book(chat, 10, "נועה", turn=3)
    assert (again.error_code, again.outcome) == ("booking_unconfirmed", None)
    assert again.booking_key is not None


async def test_the_appointment_is_found_by_the_event_id_the_code_made(
    world: World,
) -> None:
    await booked_chat(world)
    (stored,) = world.diary.target.sql(
        "select booking_key || ' ' || event_id from public.bookings "
        f"where business_id = '{world.business}'"
    )
    key, event_id = stored.split(" ")
    assert event_id == event_id_from_key(key)
    found = await world.calendar.get_event(event_id)
    assert found is not None
    assert found.start == datetime.fromisoformat(clock("10:00"))
    assert await world.calendar.get_event(event_id_from_key("another")) is None
    assert await world.calendar.read_booking(event_id_from_key("another")) is None
    for refused in (
        world.calendar.free_busy(NOW, NOW),
        world.calendar.create_event(event_id=event_id, start=NOW, end=NOW, summary="x"),
        world.calendar.delete_event(event_id, version="1"),
    ):
        with pytest.raises(CalendarError) as raised:
            await refused
        assert raised.value.code is CalendarCode.BAD_REQUEST


# --- the playground: a member ---------------------------------------------------------


@pytest.mark.parametrize("role", ["owner", "operator", "viewer"])
async def test_a_member_books_as_their_role_allows(
    diary: Diary,  # noqa: F811
    job: Any,  # noqa: F811
    role: str,
) -> None:
    world = await World(diary, lambda: job(diary.business)).open()
    chat = await world.conversation()
    me = UserContext(user_id=diary.users[0].id)

    def mine() -> AbstractAsyncContextManager[AsyncSession]:
        return user_session_scope(diary.factory, me)

    world.scope = mine
    world.calendar = Faulty(DiaryCalendar(mine, diary.business, as_job=False))
    assert (await world.look(chat, "נועה", contact_phone=None)).status == "succeeded"
    diary.role(role)
    written = "050-7654321"
    booked = await world.book(
        chat,
        10,
        "נועה",
        phone=written,
        contact_phone=None,
        customer_texts=(f"הטלפון שלי {written}", "כן"),
        reply="לקבוע תספורת אישה ביום שני 11.1 בשעה 10:00 אצל נועה על שם "
        f"{NAME}, {written}?",
    )
    # The diary's write is for the desk's roles.
    if role == "viewer":
        assert booked.outcome is None and booked.status != "succeeded"
        assert_counts(world, 0, 0)
    else:
        assert booked.outcome == "booked"
        assert_counts(world, 1, 1)


# --- what the panel found -------------------------------------------------------------


async def test_a_yes_that_names_someone_no_look_returned_books_nothing(
    world: World,
) -> None:
    """A person with no hours is offered by no look, and is still somebody else."""
    await world.diary.person("אשר", hours=[])
    chat = await chat_that_saw(world)
    outcome = await world.book(chat, 10, "נועה", customer_texts=("כן, עם אשר",))
    assert outcome.error_code == "not_a_yes"
    assert_counts(world, 0, 0)


async def test_a_team_that_cannot_be_read_books_nothing(world: World) -> None:
    chat = await chat_that_saw(world)
    world.calendar.faults["team"] = ["before"]
    outcome = await world.book(chat, 10, "נועה")
    assert outcome.error_code == "calendar_unavailable"
    assert "book" not in world.calendar.calls
    assert_counts(world, 0, 0)


async def test_an_unknown_try_the_desk_then_cancelled_is_told_as_changed(
    world: World,
) -> None:
    chat = await chat_that_saw(world)
    world.calendar.faults["book"] = ["after"]
    world.calendar.faults["read_booking"] = [None, "before"]
    outcome = await world.book(chat, 10, "נועה")
    assert outcome.error_code == "booking_unconfirmed"
    world.diary.target.sql(
        "update public.diary_appointments set status = 'cancelled' "
        f"where business_id = '{world.business}'"
    )
    again = await world.book(
        chat, 10, "נועה", turn=3, unconfirmed=frozenset({outcome.booking_key or ""})
    )
    # The diary said it: not "unknown" again.
    assert again.error_code == "booking_changed"
    assert_counts(world, 1, 0)


async def test_a_number_the_customer_typed_is_not_the_verified_one_at_the_write(
    world: World,
) -> None:
    """A first visit needs the salon's approval, and only the channel's own number
    says who has been here: a typed one proves nothing."""
    world.diary.target.sql(
        "insert into public.diary_appointments (business_id, staff_id, service_id, "
        "service_name, starts_at, ends_at, customer_name, phone, request_key) values "
        f"('{world.business}', '{world.people['נועה']}', '{HAIRCUT}', 'תספורת', "
        f"'{clock('09:00', 4)}', '{clock('10:00', 4)}', '{NAME}', '{VERIFIED}', "
        "gen_random_uuid())"
    )
    chat = await chat_that_saw(world)
    await world.diary.ok("PUT", "/settings", {"approval": "first_visit"})
    outcome = await world.book(
        chat,
        10,
        "נועה",
        phone=VERIFIED,
        contact_phone=None,
        customer_texts=(f"הטלפון שלי {VERIFIED}", "כן"),
        reply="לקבוע תספורת אישה ביום שני 11.1 בשעה 10:00 אצל נועה על שם "
        f"{NAME}, {VERIFIED}?",
    )
    assert outcome.error_code == "approval_needed"
    assert world.count("bookings") == 0

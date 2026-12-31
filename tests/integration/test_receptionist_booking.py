"""The receptionist books in the playground: a whole conversation through the real turn,
with a scripted model and the fake calendar (T301 step 4, criteria 5 to 9).

THROWAWAY ONLY: a fresh database `t301b_*`. The chat is pinned to a version 2 salon of
`tests/support/booking_world.py`; the model is the scripted one of the turn tests, so
the tools, the loop, the transactions and the claims are the real ones and nothing
leaves this machine. What is pinned here, at the turn level (the tools' own refusals are
`test_booking_tools.py`): the model is shown the booking tools only when the pinned
configuration and a calendar allow them, and the same tools and system text on every
turn; a conversation from the first question to a booking is one row, one event and one
action line, with the outcome `booked`; a reply that says `booked` or `lead_captured`
with no such tool in the turn is held back, also after a refusal or a calendar failure;
a version published before Phase 3 offers no booking; a taken slot is refused with other
times; the model never sets the clock.
"""

import json
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, datetime
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.calendar_port import (
    CalendarCode,
    CalendarError,
)
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.llm import (
    ProviderOverloaded,
    ToolCall,
    ToolResultBlock,
    scripted_reply,
)
from aibos_api.modules.receptionist import (
    Inbound,
    TurnView,
    run_turn,
    start_conversation,
)
from aibos_api.modules.receptionist import conversations as conversations_module
from aibos_api.modules.receptionist.loop import MAX_MODEL_CALLS
from aibos_api.modules.tools import booking as booking_module
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_booking_tools import publish
from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, throwaway
from tests.integration.test_receptionist_turn import (
    Model,
    answer,
    asking,
    tool_results,
)
from tests.support.booking_world import (
    HAIRCUT,
    MONDAY_MORNING,
    STRANGER,
    TUESDAY,
    at,
    employee,
)
from tests.support.contact_reads import spy_on_contact_reads
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t301b_"
NAME, PHONE_WRITTEN = "דנה כהן", "050-1234567"
TEN = at(TUESDAY, 10).isoformat()
# The phone must be in what the customer wrote in this chat.
YES = f"כן, קבעי. {NAME}, {PHONE_WRITTEN}"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


@pytest.fixture
async def engine(throwaway: Target) -> AsyncIterator[AsyncEngine]:
    made = create_engine(throwaway.settings)
    try:
        yield made
    finally:
        await made.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(engine)


class World:
    """One business with a version 2 salon, a scripted model and a fake calendar."""

    def __init__(
        self,
        target: Target,
        sessions: SessionFactory,
        users: AuthUsers,
        **options: Any,
    ) -> None:
        self.target = target
        target.sql(
            "truncate public.tool_invocations, public.bookings, public.leads, "
            "public.messages_taken, public.handoffs, public.conversation_events, "
            "public.conversations, public.audit_events, public.active_snapshots, "
            "public.snapshots, public.business_members, public.businesses cascade"
        )
        self.user = users[0].id
        (self.business,) = seed(target, Seed(self.user, "A"))
        publish(target, self.business, self.user, **options)
        self.scope: Callable[[], AbstractAsyncContextManager[AsyncSession]] = lambda: (
            user_session_scope(sessions, UserContext(user_id=self.user))
        )
        self.model = Model()
        self.llm = self.model.runner()
        self.calendar = FakeCalendar()
        self.use_calendar = True
        self.engine: AsyncEngine | None = None
        self.clock = MONDAY_MORNING

    async def start(self) -> uuid.UUID:
        async with self.scope() as session:
            made = await start_conversation(
                session, self.business, channel="playground"
            )
        return made.conversation_id

    async def say(self, conversation: uuid.UUID, text: str) -> TurnView:
        return await run_turn(
            self.scope,
            self.llm,
            self.business,
            Inbound(
                conversation_id=conversation,
                channel="playground",
                message_key=uuid.uuid4(),
                text=text,
            ),
            clock=lambda: self.clock,
            calendar=self.calendar if self.use_calendar else None,
        )

    def count(self, table: str) -> int:
        return int(self.target.sql(f"select count(*) from public.{table}")[0])

    def events(self, conversation: uuid.UUID) -> list[str]:
        return self.target.sql(
            "select turn || ':' || kind from public.conversation_events "
            f"where conversation_id = '{conversation}' order by seq"
        )


@pytest.fixture
def world(
    throwaway: Target,
    sessions: SessionFactory,
    engine: AsyncEngine,
    auth_users: AuthUsers,
) -> World:
    made = World(throwaway, sessions, auth_users)
    made.engine = engine
    return made


def look(service: uuid.UUID = HAIRCUT, *, id: str = "toolu_1") -> ToolCall:
    return ToolCall(
        id=id,
        name="check_availability",
        input={"service_id": str(service), "from_date": TUESDAY.isoformat()},
    )


def book(start: str = TEN, *, service: uuid.UUID = HAIRCUT) -> ToolCall:
    return ToolCall(
        id="toolu_1",
        name="create_booking",
        input={
            "service_id": str(service),
            "start": start,
            "name": NAME,
            "phone": PHONE_WRITTEN,
        },
    )


def lead() -> ToolCall:
    return ToolCall(
        id="toolu_1",
        name="capture_lead",
        input={
            "name": NAME,
            "phone": PHONE_WRITTEN,
            "service_id": str(HAIRCUT),
            "note": "רוצה תספורת, אין שעה מתאימה",
        },
    )


def last_result(world: World, request: int = -1) -> dict[str, Any]:
    """The tool result the model was shown in its last request (or in request number
    `request` of the world)."""
    content = world.model.requests[request].messages[-1].content
    assert not isinstance(content, str)
    (result,) = [b for b in content if isinstance(b, ToolResultBlock)]
    return json.loads(result.content)  # type: ignore[no-any-return]


async def read_back(
    world: World, conversation: uuid.UUID, when: str = "בשעה 10:00"
) -> None:
    """The turn before a yes: she writes the five back (the confirmation guard needs her
    previous reply to name the time)."""
    world.model.queue.append(
        scripted_reply(
            answer(
                f"לאשר תספורת אישה, שלישי 1.6 {when}, {NAME}, {PHONE_WRITTEN}?",
                outcome="clarify",
                facts=(),
            )
        )
    )
    await world.say(conversation, f"{NAME}, {PHONE_WRITTEN}")


# --- the model is shown the tools the configuration allows ---------------------------


def shown(world: World, request: int = 0) -> list[str]:
    return [t.name for t in world.model.requests[request].tools]


async def test_the_model_sees_the_booking_tools_when_allowed_and_a_calendar_is_there(
    world: World,
) -> None:
    conversation = await world.start()
    await world.say(conversation, "שלום")
    assert shown(world) == [
        "capture_lead",
        "check_availability",
        "create_booking",
        "handoff_to_human",
        "take_message",
    ]
    assert "<receptionist_permissions>" in world.model.system_texts[0]


async def test_with_no_calendar_she_has_no_booking_tool_and_a_call_is_refused(
    world: World,
) -> None:
    world.use_calendar = False
    conversation = await world.start()
    world.model.queue += [
        asking(look()),
        scripted_reply(answer("אני לא יכולה לקבוע כאן", outcome="answered", facts=())),
    ]
    turn = await world.say(conversation, "אפשר תור ביום שלישי?")
    assert shown(world) == ["capture_lead", "handoff_to_human", "take_message"]
    assert last_result(world)["error"] == "not_permitted"
    assert turn.reply is not None and turn.reply.outcome == "answered"
    assert world.count("bookings") == 0


async def test_with_booking_off_she_cannot_book_and_still_takes_a_message(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    world = World(throwaway, sessions, auth_users, book=False, capture_lead=False)
    conversation = await world.start()
    world.model.queue += [
        asking(book()),
        scripted_reply(answer("אפשר להשאיר הודעה", outcome="clarify", facts=())),
    ]
    await world.say(conversation, "קבעי לי תור ליום שלישי בעשר")
    assert shown(world) == ["handoff_to_human", "take_message"]
    assert last_result(world)["error"] == "not_permitted"
    assert world.count("bookings") == 0 and world.calendar.calls == []


async def test_a_chat_on_a_version_from_before_phase_3_offers_no_booking(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    world = World(throwaway, sessions, auth_users, version=1)
    conversation = await world.start()
    world.model.queue += [
        asking(book()),
        scripted_reply(answer("אפשר להשאיר הודעה", outcome="clarify", facts=())),
    ]
    await world.say(conversation, "קבעי לי תור")
    assert shown(world) == ["handoff_to_human", "take_message"]
    assert last_result(world)["error"] == "not_permitted"
    assert "Booking: NOT allowed" in world.model.system_texts[0]
    assert world.calendar.calls == []


# --- one conversation, from the question to the booking ------------------------------


async def test_a_conversation_to_a_booking_is_one_row_one_event_and_one_action(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue += [
        # 1: a haircut on Tuesday: she looks at the calendar, then offers times.
        asking(look()),
        scripted_reply(
            json.dumps(
                {
                    "outcome": "clarify",
                    "text": "יש מקום ביום שלישי. איזו שעה?",
                    "choices": ["שלישי 1.6, 09:00", "שלישי 1.6, 10:00"],
                    "facts": ["services/1"],
                },
                ensure_ascii=False,
            )
        ),
        # 2: the customer chose a time: she asks for the name and the phone.
        scripted_reply(answer("מצוין. מה השם והטלפון?", outcome="clarify", facts=())),
        # 3: she has them: she asks for the yes to all five.
        scripted_reply(
            answer(
                "לאשר תספורת אישה, שלישי 1.6 בשעה 10:00, דנה כהן, 050-1234567?",
                outcome="clarify",
                facts=(),
            )
        ),
        # 4: the yes: she books, then says so.
        asking(book()),
        scripted_reply(
            answer("התור נקבע: שלישי 1.6 בשעה 10:00.", outcome="booked", facts=())
        ),
    ]
    first = await world.say(conversation, "אפשר תספורת אישה ביום שלישי?")
    assert first.reply is not None and first.reply.outcome == "clarify"
    assert [a.result for a in first.actions] == []  # a look writes no action
    # The times she may offer are the ones the tool returned, with their weekday.
    seen = json.loads(
        next(
            b.content
            for b in world.model.requests[1].messages[-1].content
            if isinstance(b, ToolResultBlock)
        )
    )
    assert "2027-06-01T10:00:00+03:00" in seen["slots"]
    assert seen["weekdays"] == {"2027-06-01": "Tuesday"}
    await world.say(conversation, "שלישי 1.6, 10:00")
    await world.say(conversation, f"קוראים לי {NAME}, {PHONE_WRITTEN}")
    assert world.count("bookings") == 0  # nothing before the yes
    last = await world.say(conversation, "כן")
    assert last.reply is not None and last.reply.outcome == "booked"
    assert [(a.tool, a.result, a.repeat) for a in last.actions] == [
        ("create_booking", "booked", False)
    ]
    assert world.count("bookings") == 1 and world.count("tool_invocations") == 1
    assert len(world.calendar.events) == 1
    assert world.events(conversation)[-3:] == [
        "4:customer_message",
        "4:action",
        "4:reply",
    ]


async def test_in_summer_the_record_gives_the_offset_and_the_yes_books_with_no_look(
    world: World,
) -> None:
    """T330 review E2: on the yes she copies the start from <calendar_checks>, with no
    second look, so the record holds the summer offset (+03:00), not the winter one."""
    world.clock = datetime(2027, 7, 12, 6, 0, tzinfo=UTC)  # a Monday in July
    day = date(2027, 7, 13)
    start = at(day, 10).isoformat()
    assert start.endswith("+03:00")
    conversation = await world.start()
    world.model.queue += [
        asking(
            ToolCall(
                id="toolu_1",
                name="check_availability",
                input={"service_id": str(HAIRCUT), "from_date": day.isoformat()},
            )
        ),
        replying("יש מקום ביום שלישי. איזו שעה?"),
        replying(f"לאשר תספורת אישה, שלישי 13.7 בשעה 10:00, {NAME}, {PHONE_WRITTEN}?"),
    ]
    await world.say(conversation, "אפשר תספורת אישה ביום שלישי?")
    await world.say(conversation, f"ב-10:00, {NAME}, {PHONE_WRITTEN}")
    world.model.queue += [
        asking(book(start)),
        scripted_reply(answer("התור נקבע.", outcome="booked", facts=())),
    ]
    last = await world.say(conversation, "כן")
    first_request = world.model.requests[-2]  # the yes turn's first call
    assert "Tuesday 2027-07-13 (+03:00) 09:00" in str(first_request.messages[0].content)
    assert last.reads == []  # no look on the yes
    assert last.reply is not None and last.reply.outcome == "booked"
    assert world.count("bookings") == 1
    assert world.target.sql(
        "select starts_at = '2027-07-13T10:00:00+03:00' from public.bookings"
    ) == ["t"]


async def test_a_playground_booking_reads_no_earlier_bookings_and_no_event_back(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T324 criterion 8: a playground chat has no contact, so no read of a contact's
    bookings and no calendar read-back, at the turn's start or before the booking."""
    reads = spy_on_contact_reads(monkeypatch)
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue += [
        asking(book()),
        scripted_reply(answer("התור נקבע.", outcome="booked", facts=())),
    ]
    last = await world.say(conversation, YES)
    assert last.reply is not None and last.reply.outcome == "booked"
    assert reads == {}
    # Only the booking's own calls: its read-back by id, the live check, the event.
    assert world.calendar.calls == ["get_event", "free_busy", "create_event"]


async def test_what_a_look_returned_is_kept_and_shown_to_her_in_the_next_turns(
    world: World,
) -> None:
    """Eval review MAJOR 1: she told customers the times she had offered "were not
    checked in the calendar", because a look left nothing in her history. Now it is an
    event of the turn, read back as `reads` (never an action, never sent to a page) and
    written into the history of every later request, and only there."""
    conversation = await world.start()
    world.model.queue += [
        asking(look()),
        scripted_reply(
            answer("יש שלישי 1.6 ב-10:00", outcome="clarify", facts=("services/1",))
        ),
        scripted_reply(answer("מצוין", outcome="clarify", facts=())),
    ]
    first = await world.say(conversation, "אפשר תספורת אישה ביום שלישי?")
    assert world.events(conversation) == ["1:customer_message", "1:action", "1:reply"]
    assert first.actions == [] and len(first.reads) == 1
    read = first.reads[0]
    assert read.service == "תספורת אישה" and read.service_id == HAIRCUT
    assert (read.first_day, read.last_day) == (TUESDAY, TUESDAY)
    assert "2027-06-01T10:00:00+03:00" in read.slots
    assert "reads" not in first.model_dump(mode="json")  # no page sees it
    # Nothing in the first request's history (the look has not happened); the second
    # request of the same turn is the tool loop, and has no record yet either.
    await world.say(conversation, "שלישי 1.6, 10:00")
    history = str(world.model.requests[-1].messages[0].content)
    assert "<calendar_checks>" in history
    assert "- check_availability for תספורת אישה, 2027-06-01 to 2027-06-01:" in history
    assert "Tuesday 2027-06-01 (+03:00) 09:00, 09:30, 10:00" in history
    assert "<calendar_checks>" not in str(world.model.requests[-1].messages[-1].content)
    # The system text and the tools do not change with it (the cache prefix).
    assert world.model.system_texts[-1] == world.model.system_texts[0]
    assert shown(world, -1) == shown(world, 0)


async def test_the_team_is_in_the_looks_own_result_and_in_no_record_of_it(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    """T343: the model reads who is on the team right after the look; what the chat
    keeps of the look, and shows her in later turns, holds none of it."""
    team = [employee(1, "נועה", "גוונים", "עובדת בימים ב׳ ו-ה׳")]
    world = World(throwaway, sessions, auth_users, employees=team)
    conversation = await world.start()
    world.model.queue += [
        asking(look()),
        scripted_reply(answer("יש שלישי 1.6 ב-10:00", outcome="clarify", facts=())),
        scripted_reply(answer("מצוין", outcome="clarify", facts=())),
    ]
    await world.say(conversation, "אפשר תספורת אישה ביום שלישי?")
    (result,) = tool_results(world.model.requests[1])
    assert json.loads(result.content)["team"] == ["נועה | גוונים | עובדת בימים ב׳ ו-ה׳"]
    (stored,) = throwaway.sql(
        "select payload::text from public.conversation_events "
        f"where conversation_id = '{conversation}' and kind = 'action'"
    )
    assert "נועה" not in stored and "not_checked" not in stored
    await world.say(conversation, "שלישי 1.6, 10:00")
    history = str(world.model.requests[-1].messages[0].content)
    checks = history.split("<calendar_checks>")[1].split("</calendar_checks>")[0]
    assert "נועה" not in checks


async def test_the_same_look_twice_in_a_turn_is_answered_whole_twice(
    world: World,
) -> None:
    """T352 leaves a repeated look out on our own diary only: any other calendar's turn
    is what it was."""
    conversation = await world.start()
    world.model.queue += [
        asking(look()),
        asking(look(id="toolu_2")),
        scripted_reply(answer("יש שלישי 1.6 ב-10:00", outcome="clarify", facts=())),
    ]
    await world.say(conversation, "אפשר תספורת אישה ביום שלישי?")
    first, second = last_result(world, 1), last_result(world, 2)
    assert first["slots"] and second == first


async def test_a_look_that_failed_or_was_refused_keeps_nothing(world: World) -> None:
    conversation = await world.start()
    world.calendar.fail("free_busy", CalendarCode.UNAVAILABLE, times=5)
    world.model.queue += [
        asking(look()),
        scripted_reply(answer("לא הצלחתי לבדוק", outcome="clarify", facts=())),
    ]
    turn = await world.say(conversation, "אפשר תספורת ביום שלישי?")
    assert turn.reads == []
    assert world.events(conversation) == ["1:customer_message", "1:reply"]


async def test_no_connection_is_held_while_the_calendar_is_called_on_the_turn_path(
    world: World,
) -> None:
    """Review Q2: the proof is on the real turn (`run_turn`, with the turn's own `enter`
    and `leave`), not only on the tool called directly: the calendar sees no database
    connection checked out, for the look and for the booking."""
    assert world.engine is not None
    pool = world.engine.pool
    out: list[tuple[str, int]] = []

    async def hook(operation: str) -> None:
        out.append((operation, pool.checkedout()))  # type: ignore[attr-defined]

    world.calendar.before_call = hook
    conversation = await world.start()
    world.model.queue += [
        asking(look()),
        scripted_reply(
            answer(
                f"לאשר תספורת אישה, שלישי 1.6 בשעה 10:00, {NAME}, {PHONE_WRITTEN}?",
                outcome="clarify",
                facts=("services/1",),
            )
        ),
        asking(book()),
        scripted_reply(answer("התור נקבע.", outcome="booked", facts=())),
    ]
    await world.say(conversation, "אפשר תספורת אישה ביום שלישי?")
    assert out == [("free_busy", 0)]
    out.clear()
    last = await world.say(conversation, YES)
    assert last.reply is not None and last.reply.outcome == "booked"
    assert out == [("get_event", 0), ("free_busy", 0), ("create_event", 0)]


async def test_the_tools_and_the_system_text_are_the_same_bytes_on_every_turn_of_a_chat(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(look()),
        scripted_reply(answer("איזו שעה?", outcome="clarify", facts=())),
    ]
    await world.say(conversation, "אפשר תספורת אישה ביום שלישי?")
    await world.say(conversation, "בעשר")
    requests = world.model.requests
    assert len(requests) == 3
    assert all(r.tools == requests[0].tools for r in requests)
    assert all(r.system == requests[0].system for r in requests)
    # The clock and the language are in the last message only.
    assert "today 2027-05-31 Monday" in str(requests[0].messages[-1].content)


# --- refusals: nothing written, nothing claimed ---------------------------------------


async def test_the_same_slot_from_another_chat_is_refused_with_other_times(
    world: World,
) -> None:
    first, second = await world.start(), await world.start()
    await read_back(world, first)
    await read_back(world, second)
    world.model.queue += [
        asking(book()),
        scripted_reply(answer("בוצע", outcome="booked", facts=())),
    ]
    await world.say(first, YES)
    assert world.count("bookings") == 1
    world.model.queue += [
        asking(book()),
        scripted_reply(answer("השעה נתפסה. אפשר 11:00?", outcome="clarify", facts=())),
    ]
    turn = await world.say(second, YES)
    result = last_result(world)
    assert result["error"] == "slot_taken" and result["slots"]
    assert turn.reply is not None and turn.reply.outcome == "clarify"
    assert world.count("bookings") == 1 and len(world.calendar.events) == 1


async def test_a_booked_claim_after_a_refused_booking_is_held_back_and_never_stored(
    world: World,
) -> None:
    conversation = await world.start()
    lie = "התור נקבע, מחכים לך"
    world.model.queue += [
        asking(book(service=STRANGER)),
        scripted_reply(answer(lie, outcome="booked", facts=())),
        scripted_reply(
            answer("לא הצלחתי לקבוע. אפשר הודעה?", outcome="clarify", facts=())
        ),
    ]
    turn = await world.say(conversation, YES)
    assert turn.reply is not None and turn.reply.outcome == "clarify"
    assert turn.reply.held_back == 1
    correction = str(world.model.requests[-1].messages[-1].content)
    # T313: the tool was called and refused, so the message tells her to say it was not
    # booked, not to call it again.
    assert "booked" in correction and "create_booking" in correction
    assert "did not succeed" in correction and "explicit yes" not in correction
    stored = world.target.sql("select payload::text from public.conversation_events")
    assert not any(lie in row for row in stored)
    assert world.count("bookings") == 0


async def test_booking_words_are_held_with_no_booking_and_true_after_one_in_the_chat(
    world: World,
) -> None:
    """T313: "התור שלך נקבע" under `answered` is held while the chat has no booking;
    after a booking made in this chat it is true of that booking (its day and time as
    her own booked reply named them, or a bare sentence before a new look), and a NEW
    one is still held (G1)."""
    conversation = await world.start()
    said = "התור שלך נקבע ליום שלישי 1.6 בשעה 10:00."
    world.model.queue += [
        scripted_reply(answer(said, outcome="answered", facts=())),
        scripted_reply(answer("אשמח לקבוע. איזה יום?", outcome="clarify", facts=())),
    ]
    held = await world.say(conversation, "מתי התור שלי?")
    assert held.reply is not None and held.reply.held_back == 1
    assert "אשמח לקבוע" in str(world.model.requests[-1].messages[-1].content)
    stored = world.target.sql("select payload::text from public.conversation_events")
    assert not any(said in row for row in stored)

    await read_back(world, conversation)
    world.model.queue += [
        asking(book()),
        scripted_reply(
            answer("התור נקבע: שלישי 1.6 בשעה 10:00.", outcome="booked", facts=())
        ),
    ]
    await world.say(conversation, YES)
    before = len(world.model.requests)
    for true in (said, "התור שלך נקבע. אפשר להוסיף פן?"):
        world.model.queue.append(scripted_reply(answer(true, outcome="answered")))
        later = await world.say(conversation, "מתי התור שלי?")
        assert later.reply is not None and later.reply.held_back == 0
    assert len(world.model.requests) == before + 2
    new = "קבעתי לך תור נוסף ליום שלישי 1.6 בשעה 12:00."
    world.model.queue += [
        scripted_reply(answer(new, outcome="answered", facts=())),
        scripted_reply(answer("אשמח לקבוע. איזו שעה?", outcome="clarify", facts=())),
    ]
    another = await world.say(conversation, "תקבעי לי עוד אחד")
    assert another.reply is not None and another.reply.held_back == 1
    asked = str(world.model.requests[-1].messages[-1].content)
    assert "no booking exists" not in asked and "already has" in asked


async def test_a_booked_claim_with_no_tool_call_twice_fails_the_turn(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue += [
        scripted_reply(answer("התור נקבע", outcome="booked", facts=())),
        scripted_reply(answer("התור נקבע, באמת", outcome="booked", facts=())),
    ]
    turn = await world.say(conversation, "אפשר תור?")
    assert turn.state == "failed" and turn.failure_code == "unconfirmed_action"
    assert world.count("bookings") == 0


async def test_a_calendar_that_fails_is_never_a_booking_and_the_claim_is_held_back(
    world: World,
) -> None:
    conversation = await world.start()
    await read_back(world, conversation)
    world.calendar.fail("create_event", CalendarCode.UNAVAILABLE)
    world.model.queue += [
        asking(book()),
        scripted_reply(answer("התור נקבע", outcome="booked", facts=())),
        scripted_reply(
            answer("היומן לא ענה. אפשר הודעה?", outcome="clarify", facts=())
        ),
    ]
    turn = await world.say(conversation, YES)
    assert "create_booking" in str(world.model.requests[-1].messages[-1].content)
    assert turn.reply is not None and turn.reply.outcome == "clarify"
    assert world.count("bookings") == 0 and world.count("tool_invocations") == 1
    refused = world.target.sql("select error_code from public.tool_invocations")
    assert refused == ["booking_unconfirmed"]
    # T330: no page shows the record, no claim uses it.
    assert turn.actions == [] and "failed" not in turn.model_dump(mode="json")


@pytest.mark.parametrize(
    ("operation", "failure", "error", "known", "never"),
    [
        # Nothing was sent: the live look before the create failed.
        ("free_busy", "unavailable", "calendar_unavailable", "it failed", "unknown"),
        # The create was sent and no answer came: the event may be there.
        ("create_event", "timeout", "booking_unconfirmed", "is unknown", "it failed"),
    ],
)
async def test_the_next_turn_is_told_what_code_knows_of_a_failed_booking(
    world: World, operation: str, failure: str, error: str, known: str, never: str
) -> None:
    """T330: after a failure she took back a true sentence ("I did not try to book"),
    because the chat kept nothing of the try. Two whole turns: the hint she gets in the
    turn that failed, and the record in the next one. After a timeout neither says that
    nothing was booked."""
    conversation = await world.start()
    await read_back(world, conversation)
    sent = operation == "create_event"
    world.calendar.fail(operation, CalendarCode(failure), after_effect=sent)

    async def the_read_back_fails_too(called: str) -> None:
        if called == "get_event" and "create_event" in world.calendar.calls:
            raise CalendarError(CalendarCode.TIMEOUT)

    world.calendar.before_call = the_read_back_fails_too
    said = "היומן לא ענה ולא הצלחתי לאשר את הקביעה. להשאיר הודעה?"
    world.model.queue += [asking(book()), replying(said)]
    turn = await world.say(conversation, YES)
    result = last_result(world)
    assert result["error"] == error and world.count("bookings") == 0
    assert len(world.calendar.events) == int(sent)  # "nothing booked" would be false
    world.model.queue.append(replying("אשמח. מה לרשום?"))
    await world.say(conversation, "כן, הודעה")
    past = str(world.model.requests[-1].messages[-3].content)
    record = past.split("<failed_actions>")[1]
    assert "tried in this turn" in record and known in record and never not in record
    if error == "booking_unconfirmed":
        told = result["hint"] + record
        assert "nothing was booked" not in told and "nothing is known" not in told
        assert "do not say that it is not booked" in result["hint"]
    assert turn.failed[0].error == error


NOT_BOOKED_TEXTS = (
    "nothing was booked",
    "nothing was done",
    "was not booked",
    "no book",
)


def no_answer(world: World, *, landed: bool) -> None:
    """The create is sent and never answered, and its read-back fails too."""
    world.calendar.fail("create_event", CalendarCode.TIMEOUT, after_effect=landed)

    async def hook(called: str) -> None:
        if called == "get_event" and "create_event" in world.calendar.calls:
            raise CalendarError(CalendarCode.TIMEOUT)

    world.calendar.before_call = hook


async def test_no_correction_says_not_booked_after_an_unknown_result(
    world: World,
) -> None:
    """The security re-check of T330 (U1): the event IS in the calendar, and our own
    correction told her "nothing was booked", in this turn and in the next."""
    conversation = await world.start()
    await read_back(world, conversation)
    no_answer(world, landed=True)
    world.model.queue += [
        asking(book()),
        replying("התור אולי נקבע, אבל היומן לא ענה."),
        replying("לא הצלחתי לאשר. להשאיר הודעה?"),
    ]
    turn = await world.say(conversation, YES)
    assert turn.reply is not None and turn.reply.held_back == 1
    assert len(world.calendar.events) == 1 and world.count("bookings") == 0
    corrections = [str(world.model.requests[-1].messages[-1].content)]
    for held in (
        replying("התור אולי נקבע, הצוות יבדוק."),
        scripted_reply(answer("התור נקבע!", outcome="booked", facts=())),
    ):
        world.model.queue += [held, replying("הצוות יבדוק.")]
        await world.say(conversation, "אז יש לי תור?")
        corrections.append(str(world.model.requests[-1].messages[-1].content))
    for text in corrections:
        assert "it is not known whether" in text
        assert not any(t in text for t in NOT_BOOKED_TEXTS), text
        assert "call create_booking now" not in text


async def test_an_exception_around_a_booking_is_an_unknown_result(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """U2: the calendar confirmed and our write failed once: `_keep_row` kept the
    booking, and she was told "nothing was done"."""
    conversation = await world.start()
    await read_back(world, conversation)
    real, calls = booking_module._write_booking, []

    async def fails_once(*given: Any, **named: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the database blinked")
        return await real(*given, **named)

    monkeypatch.setattr(booking_module, "_write_booking", fails_once)
    world.model.queue += [asking(book()), replying("לא הצלחתי לאשר. להשאיר הודעה?")]
    await world.say(conversation, YES)
    assert world.count("bookings") == 1 and len(world.calendar.events) == 1
    result = last_result(world)
    assert result["error"] == "booking_unconfirmed"
    assert not any(t in result["hint"] for t in NOT_BOOKED_TEXTS)


async def test_the_refusal_and_the_record_of_a_try_are_one_transaction(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """U2: the record failed after the refusal was committed, and the model was told
    "nothing was done" of an event that is in the calendar."""
    conversation = await world.start()
    await read_back(world, conversation)
    no_answer(world, landed=True)
    real = conversations_module.write_event

    async def no_record(*given: Any, **named: Any) -> Any:
        if "failed" in named["payload"]:
            raise RuntimeError("the database blinked")
        return await real(*given, **named)

    monkeypatch.setattr("aibos_api.modules.receptionist.loop.write_event", no_record)
    world.model.queue += [asking(book()), replying("לא הצלחתי לאשר. להשאיר הודעה?")]
    await world.say(conversation, YES)
    assert last_result(world)["error"] == "booking_unconfirmed"
    assert world.count("tool_invocations") == 0  # both or neither


@pytest.mark.parametrize("second", ["the look fails", "the first one lands late"])
async def test_a_second_try_of_an_unknown_booking_that_fails_is_still_unknown(
    world: World, second: str
) -> None:
    """U3: "it failed" or "the time had just been taken" (by her own late event) about a
    booking that may exist."""
    conversation = await world.start()
    await read_back(world, conversation)
    no_answer(world, landed=False)
    world.model.queue += [asking(book()), replying("לא הצלחתי לאשר.")]
    await world.say(conversation, YES)
    assert last_result(world)["error"] == "booking_unconfirmed"
    world.calendar.before_call = None
    await read_back(world, conversation)
    if second == "the look fails":
        world.calendar.fail("free_busy", CalendarCode.UNAVAILABLE)
    else:

        async def lands(called: str) -> None:
            if called == "free_busy":
                world.calendar.before_call = None
                await world.calendar.create_event(
                    event_id="landedlate00",
                    start=at(TUESDAY, 10),
                    end=at(TUESDAY, 11),
                    summary="x",
                    description=None,
                )

        world.calendar.before_call = lands
    world.model.queue += [asking(book()), replying("לא הצלחתי לאשר.")]
    await world.say(conversation, YES)
    result = last_result(world)
    assert result["error"] == "booking_unconfirmed" and "slots" not in result
    assert world.count("bookings") == 0


# --- the confirmation guard: code, not the prompt, decides that she asked (ADR-030) --

FRONT_LOADED = (
    f"היי, אני {NAME}, {PHONE_WRITTEN}. אפשר תספורת אישה ביום שלישי בעשר? "
    "אם יש מקום תקבעי לי"
)
THIRTEEN = at(TUESDAY, 13).isoformat()


async def test_a_front_loaded_message_does_not_book_and_the_yes_after_a_read_back_does(
    world: World,
) -> None:
    """Everything in one message and the model goes straight to `create_booking`: code
    refuses (no previous reply read the time back), nothing is written and the calendar
    is not called; she reads back, and the customer's yes books."""
    conversation = await world.start()
    world.model.queue += [
        asking(book()),
        scripted_reply(
            answer(
                f"לאשר תספורת אישה, שלישי 1.6 בשעה 10:00, {NAME}, {PHONE_WRITTEN}?",
                outcome="clarify",
                facts=(),
            )
        ),
    ]
    first = await world.say(conversation, FRONT_LOADED)
    result = last_result(world)
    assert result["error"] == "not_confirmed" and "yes" in result["hint"]
    assert first.reply is not None and first.reply.outcome == "clarify"
    assert first.actions == []
    assert world.count("bookings") == 0 and world.calendar.calls == []
    refused = world.target.sql(
        "select tool || ':' || status || ':' || error_code from public.tool_invocations"
    )
    assert refused == ["create_booking:refused:not_confirmed"]
    world.model.queue += [
        asking(book()),
        scripted_reply(answer("התור נקבע.", outcome="booked", facts=())),
    ]
    last = await world.say(conversation, "כן")
    assert last.reply is not None and last.reply.outcome == "booked"
    assert world.count("bookings") == 1 and len(world.calendar.events) == 1


async def test_a_claim_of_booked_after_the_guard_refused_is_held_back(
    world: World,
) -> None:
    conversation = await world.start()
    lie = "התור נקבע, מחכים לך"
    world.model.queue += [
        asking(book()),
        scripted_reply(answer(lie, outcome="booked", facts=())),
        scripted_reply(answer("לאשר ב-10:00?", outcome="clarify", facts=())),
    ]
    turn = await world.say(conversation, FRONT_LOADED)
    assert turn.reply is not None and turn.reply.outcome == "clarify"
    assert turn.reply.held_back == 1 and world.count("bookings") == 0


async def test_a_read_back_of_another_time_does_not_confirm_this_one(
    world: World,
) -> None:
    conversation = await world.start()
    await read_back(world, conversation, "בשעה 11:00")
    world.model.queue += [
        asking(book()),
        scripted_reply(answer("רגע, לאשר ב-10:00?", outcome="clarify", facts=())),
    ]
    await world.say(conversation, "כן")
    assert last_result(world)["error"] == "not_confirmed"
    assert world.count("bookings") == 0 and world.calendar.calls == []


async def test_a_twelve_hour_read_back_of_one_in_the_afternoon_confirms_13_00(
    world: World,
) -> None:
    conversation = await world.start()
    await read_back(world, conversation, "at 1:00 PM")
    world.model.queue += [
        asking(book(THIRTEEN)),
        scripted_reply(answer("התור נקבע.", outcome="booked", facts=())),
    ]
    last = await world.say(conversation, "כן")
    assert last.reply is not None and last.reply.outcome == "booked"
    assert world.count("bookings") == 1


# --- T330: the yes, the refusals and the messages nobody answered (AC 7, 13) ---------

READ_BACK = f"לאשר תספורת אישה, שלישי 1.6 בשעה 10:00, {NAME}, {PHONE_WRITTEN}?"
NO_NAME = "לאשר תספורת אישה, שלישי 1.6 בשעה 10:00?"
NOT_BOOKED = "התור נקבע, מחכים לך"


def replying(text: str) -> Any:
    return scripted_reply(answer(text, outcome="clarify", facts=()))


def booked() -> list[Any]:
    return [
        asking(book()),
        scripted_reply(answer("התור נקבע.", outcome="booked", facts=())),
    ]


async def test_a_read_back_then_a_yes_books_once(world: World) -> None:
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue += booked()
    done = await world.say(conversation, "כן")
    assert done.reply is not None and done.reply.outcome == "booked"
    assert world.count("bookings") == 1 and len(world.calendar.events) == 1
    assert world.count("tool_invocations") == 1


async def test_a_read_back_then_a_no_books_nothing_and_the_model_sees_not_a_yes(
    world: World,
) -> None:
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue += [asking(book()), replying("בסדר. מה תרצי לשנות?")]
    await world.say(conversation, "לא, רגע")
    result = last_result(world)
    assert result["error"] == "not_a_yes" and "Nothing was booked" in result["hint"]
    assert world.count("bookings") == 0 and "create_event" not in world.calendar.calls


@pytest.mark.parametrize(
    "chatty", [["כן, תשלחו לי כתובת"], ["כן, תשלחו לי כתובת", "כן, אני באה עם הכלב"]]
)
async def test_a_chatty_yes_costs_one_read_back_and_a_plain_yes_then_books(
    world: World, chatty: list[str]
) -> None:
    """T330, the strict yes: a yes with a request beside it books nothing, she answers
    and reads the booking back, and the next plain "כן" books it: no loop, however
    many chatty ones came before."""
    conversation = await world.start()
    await read_back(world, conversation)
    for message in chatty:
        world.model.queue += [asking(book()), replying(f"בשמחה. {READ_BACK}")]
        turn = await world.say(conversation, message)
        assert last_result(world)["error"] == "not_a_yes"
        assert turn.reply is not None and turn.reply.outcome == "clarify"
        assert world.count("bookings") == 0
    world.model.queue += booked()
    done = await world.say(conversation, "כן")
    assert done.reply is not None and done.reply.outcome == "booked"
    assert world.count("bookings") == 1 and len(world.calendar.events) == 1


def repeated(world: World) -> dict[str, Any]:
    """The result of the repeat's call, as the model saw it."""
    return last_result(world)


async def test_a_repeat_of_a_booking_that_exists_is_already_done_whatever_was_said(
    world: World,
) -> None:
    """T330 review S2 (b): her booked reply need not name the service, the name or the
    phone, and "כן תודה" says yes to nothing: the key answers before the guard does."""
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue += booked()
    await world.say(conversation, "כן")
    world.model.queue += [
        asking(book()),
        scripted_reply(answer("התור כבר נקבע.", outcome="booked", facts=())),
    ]
    await world.say(conversation, "כן תודה")
    assert repeated(world)["already_done"] is True
    assert world.count("bookings") == 1 and len(world.calendar.events) == 1
    assert world.count("tool_invocations") == 1  # the repeat writes nothing


async def test_after_a_turn_that_booked_and_failed_a_question_gets_already_done(
    world: World,
) -> None:
    """T330 review S2 (a): the booking was made, then the model failed and the customer
    got the apology; "קבעת?" is no yes, and the booking exists: not "nothing booked"."""
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue += [asking(book()), ProviderOverloaded("x")]
    failed = await world.say(conversation, "כן")
    assert failed.state == "failed" and world.count("bookings") == 1
    world.model.queue += [
        asking(book()),
        scripted_reply(answer("כן, התור נקבע.", outcome="booked", facts=())),
    ]
    await world.say(conversation, "קבעת?")
    assert repeated(world)["already_done"] is True
    assert world.count("bookings") == 1 and len(world.calendar.events) == 1


async def test_another_chats_read_back_never_confirms_this_chat(world: World) -> None:
    first, second = await world.start(), await world.start()
    await read_back(world, first)
    world.model.queue += [asking(book()), replying(READ_BACK)]
    await world.say(second, YES)
    assert last_result(world)["error"] == "not_confirmed"
    assert world.count("bookings") == 0


REFUSALS = ["not_confirmed", "not_a_yes", "read_back_incomplete"]


async def one_message_before(world: World, code: str) -> tuple[uuid.UUID, str]:
    """A chat, and the message of the next turn that the guard refuses with `code`."""
    conversation = await world.start()
    if code == "not_confirmed":
        return conversation, FRONT_LOADED  # nothing was read back yet
    if code == "not_a_yes":
        await read_back(world, conversation)
        return conversation, "לא, רגע"
    world.model.queue.append(replying(NO_NAME))  # she left out the name and the phone
    await world.say(conversation, f"{NAME}, {PHONE_WRITTEN}")
    return conversation, "כן"


async def yes_books_once(world: World, conversation: uuid.UUID) -> None:
    world.model.queue += booked()
    done = await world.say(conversation, "כן")
    assert done.reply is not None and done.reply.outcome == "booked"
    assert world.count("bookings") == 1 and len(world.calendar.events) == 1


@pytest.mark.parametrize("code", REFUSALS)
async def test_a_refused_booking_then_a_read_back_is_kept(
    world: World, code: str
) -> None:
    """T313's `correction` must not hold the read-back that follows a refusal: two
    guards in one turn, two model calls, and the turn ends as a stored read-back."""
    conversation, said = await one_message_before(world, code)
    before = len(world.model.requests)
    world.model.queue += [asking(book()), replying(READ_BACK)]
    turn = await world.say(conversation, said)
    assert last_result(world)["error"] == code
    assert len(world.model.requests) - before == 2
    assert turn.reply is not None and turn.reply.held_back == 0
    assert turn.reply.outcome == "clarify"
    stored = world.target.sql("select payload::text from public.conversation_events")
    assert any(READ_BACK in row for row in stored)
    assert world.count("bookings") == 0 and "create_event" not in world.calendar.calls


@pytest.mark.parametrize("code", REFUSALS)
async def test_a_look_a_refusal_and_a_false_claim_still_end_in_a_read_back(
    world: World, code: str
) -> None:
    """The longest turn the two guards can make: a look, the refused booking, a false
    "booked" held back once, and the read-back on the fourth and last call."""
    conversation, said = await one_message_before(world, code)
    before = len(world.model.requests)
    world.model.queue += [
        asking(look(id="toolu_look")),
        asking(book()),
        scripted_reply(answer(NOT_BOOKED, outcome="booked", facts=())),
        replying(READ_BACK),
    ]
    turn = await world.say(conversation, said)
    assert len(world.model.requests) - before == MAX_MODEL_CALLS == 4
    assert last_result(world, before + 2)["error"] == code
    assert turn.state == "replied" and turn.reply is not None
    assert turn.reply.held_back == 1 and turn.reply.outcome == "clarify"
    stored = world.target.sql("select payload::text from public.conversation_events")
    assert any(READ_BACK in row for row in stored)
    assert not any(NOT_BOOKED in row for row in stored)
    assert world.count("bookings") == 0 and "create_event" not in world.calendar.calls
    await yes_books_once(world, conversation)


async def test_a_slot_taken_between_the_read_back_and_the_yes_is_refused_at_once(
    world: World,
) -> None:
    """The v10 prompt tells her to call `create_booking` on a clear yes with no second
    look (T330 Q6): the tool reads the calendar live and answers with other times."""
    first, second = await world.start(), await world.start()
    await read_back(world, first)
    await read_back(world, second)
    world.model.queue += booked()
    await world.say(second, YES)  # the same slot, taken after the first read-back
    assert world.count("bookings") == 1
    events, before = len(world.events(first)), len(world.model.requests)
    world.model.queue += [asking(book()), replying("השעה נתפסה. אפשר 11:00?")]
    turn = await world.say(first, "כן")
    result = last_result(world)
    assert result["error"] == "slot_taken" and result["slots"]
    assert len(world.model.requests) - before == 2  # the booking, then her answer
    assert turn.reads == [] and turn.actions == []  # no look, nothing booked
    assert turn.failed and turn.failed[0].error == "slot_taken"
    assert world.events(first)[events:] == [
        "2:customer_message",
        "2:action",
        "2:reply",
    ]
    assert world.count("bookings") == 1 and len(world.calendar.events) == 1


# The messages nobody answered. Her last reply read the booking back; the customer then
# wrote something in a turn that ended with no reply (the model failed), then a yes.


async def unanswered_then_yes(world: World, unanswered: str) -> uuid.UUID:
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue.append(ProviderOverloaded("x"))
    failed = await world.say(conversation, unanswered)
    assert failed.state == "failed" and failed.reply is None
    return conversation


async def test_a_no_nobody_answered_then_a_yes_books_nothing(world: World) -> None:
    """Without T330's `unanswered_texts` the guard judged only "כן" against the
    read-back, which is complete, so it booked a time she had said she did not want."""
    conversation = await unanswered_then_yes(world, "לא, ביום רביעי")
    world.model.queue += [asking(book()), replying("הבנתי, ביום רביעי. באיזו שעה?")]
    await world.say(conversation, "כן")
    assert last_result(world)["error"] == "not_a_yes"
    assert world.count("bookings") == 0 and "create_event" not in world.calendar.calls


async def test_a_harmless_message_nobody_answered_does_not_stop_the_yes(
    world: World,
) -> None:
    conversation = await unanswered_then_yes(world, "תודה")
    await yes_books_once(world, conversation)


# --- a lead ---------------------------------------------------------------------------


async def test_a_lead_is_one_row_and_one_action_and_the_outcome_is_lead_captured(
    world: World,
) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(lead()),
        scripted_reply(
            answer(
                "שמרתי את הפרטים, הצוות יחזור אליכם.", outcome="lead_captured", facts=()
            )
        ),
    ]
    turn = await world.say(conversation, f"אין שעה מתאימה. {NAME}, {PHONE_WRITTEN}")
    assert turn.reply is not None and turn.reply.outcome == "lead_captured"
    assert [(a.tool, a.result) for a in turn.actions] == [
        ("capture_lead", "lead_captured")
    ]
    assert world.count("leads") == 1


async def test_a_lead_claim_with_no_tool_is_held_back(world: World) -> None:
    conversation = await world.start()
    world.model.queue += [
        scripted_reply(answer("שמרתי את הפרטים", outcome="lead_captured", facts=())),
        scripted_reply(answer("אפשר שם וטלפון?", outcome="clarify", facts=())),
    ]
    turn = await world.say(conversation, "אין שעה מתאימה")
    assert turn.reply is not None and turn.reply.outcome == "clarify"
    assert turn.reply.held_back == 1 and world.count("leads") == 0


async def test_with_leads_off_the_tool_is_not_shown_and_a_call_is_refused(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    world = World(throwaway, sessions, auth_users, capture_lead=False)
    conversation = await world.start()
    world.model.queue += [
        asking(lead()),
        scripted_reply(answer("אפשר הודעה", outcome="clarify", facts=())),
    ]
    await world.say(conversation, "אין שעה מתאימה")
    assert "capture_lead" not in shown(world)
    assert last_result(world)["error"] == "not_permitted" and world.count("leads") == 0


# --- the clock is code's, the outside-hours rule is the configuration's ---------------


async def test_under_message_only_the_turns_own_clock_decides_and_the_model_is_told(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    world = World(throwaway, sessions, auth_users, outside_hours="message_only")
    conversation = await world.start()
    world.model.queue += [
        asking(look()),
        scripted_reply(answer("איזו שעה?", outcome="clarify", facts=())),
        asking(look()),
        scripted_reply(answer("סגור עכשיו. אפשר הודעה?", outcome="clarify", facts=())),
    ]
    # Monday 09:00: open. She looks at the calendar.
    await world.say(conversation, "אפשר תספורת ביום שלישי?")
    assert "slots" in last_result(world)
    assert "the salon is open now</current_time>" in str(
        world.model.requests[0].messages[-1].content
    )
    # Saturday: closed. The line says so, and a call that ignores it is refused.
    world.clock = at(date(2027, 6, 5), 11)
    await world.say(conversation, "ועכשיו?")
    assert "the salon is not open now</current_time>" in str(
        world.model.requests[-2].messages[-1].content
    )
    assert last_result(world)["error"] == "outside_hours"


@pytest.mark.parametrize(
    "hers",
    [
        "לא הצלחתי לקבוע {all}. לרשום הודעה לצוות?",
        "לבטל {all}?",
        "עדיין לא קבעתי: {all}. יש לך עוד שאלות?",
    ],
)
async def test_a_yes_to_another_question_of_hers_books_nothing(
    world: World, hers: str
) -> None:
    """The verifier's V3: all five parts are in her reply, but she asked something else.
    A "כן" to a message to the team booked the appointment."""
    five = f"תספורת אישה, שלישי 1.6 בשעה 10:00, {NAME}, {PHONE_WRITTEN}"
    conversation = await world.start()
    world.model.queue.append(replying(hers.format(all=five)))
    await world.say(conversation, f"{NAME}, {PHONE_WRITTEN}")
    world.model.queue += [asking(book()), replying(READ_BACK)]
    turn = await world.say(conversation, "כן")
    assert last_result(world)["error"] == "not_confirmed"
    assert turn.reply is not None and world.count("bookings") == 0
    assert len(world.calendar.events) == 0
    world.model.queue += booked()
    await world.say(conversation, "כן")  # now to the booking
    assert world.count("bookings") == 1

"""v2's `propose_booking` and `confirm_booking` on a real database and the fake
calendar, with no model at all (T344 step 2, criteria 4 and 5).

THROWAWAY ONLY: a fresh database `t344p_*`. A chat's turns are claimed (`begin_turn`),
the tools are run as the loop runs them (`run_tool_call`), and each turn is ended by
hand: a reply (which carries the card marker of a proposal the turn made, as the turn's
writer stores it, and counts as sent) or a failure. So what
is proven is what the tools do, whatever a model asks: the proposal is kept with the
chat, `confirm_booking` books only the stored one and only on an agreement code can
read, and every refusal writes no booking and makes no event in the calendar.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.calendar_port import (
    BusyInterval,
    CalendarCode,
)
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.llm import ToolCall
from aibos_api.modules.receptionist import Inbound, start_conversation
from aibos_api.modules.receptionist.conversations import (
    BegunTurn,
    append_ending,
    begin_turn,
    read_events,
    turn_views,
)
from aibos_api.modules.receptionist.loop import Surroundings, run_tool_call
from aibos_api.modules.receptionist.models import Channel, Contact
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.tools import (
    PERMISSION_BOOK,
    PERMISSION_CAPTURE_LEAD,
    RECEPTIONIST_PERMISSIONS,
    ToolOutcome,
)
from aibos_api.modules.tools import booking as booking_module
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_booking_tools import publish
from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, throwaway
from tests.support.booking_world import (
    EXTENSIONS,
    HAIRCUT,
    MONDAY_MORNING,
    STRANGER,
    TUESDAY,
    at,
    document,
    employee,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t344p_"
NAME, PHONE_WRITTEN, PHONE = "דנה כהן", "050-1234567", "+972501234567"
ASK = f"תספורת ביום שלישי. {NAME}, {PHONE_WRITTEN}"
STYLIST = "נועה לוי"
TEAM = [employee(1, STYLIST), employee(2, "מאיה")]
ALL = RECEPTIONIST_PERMISSIONS | {PERMISSION_BOOK, PERMISSION_CAPTURE_LEAD}
WEDNESDAY = TUESDAY + timedelta(days=1)
REPLY = {"outcome": "clarify", "parts": [{"type": "text", "text": "x"}], "facts": []}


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
    """One business with a salon of two stylists, its owner's session and a fake
    calendar. `call` runs a tool as a v2 turn does."""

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
            "public.messages_taken, public.handoffs, public.booking_claims, "
            "public.conversation_events, public.conversations, public.contacts, "
            "public.audit_events, public.active_snapshots, public.snapshots, "
            "public.business_members, public.businesses cascade"
        )
        self.user = users[0].id
        (self.business,) = seed(target, Seed(self.user, "A"))
        options.setdefault("employees", TEAM)
        publish(target, self.business, self.user, **options)
        self.document = document(**options)
        self.scope: Callable[[], AbstractAsyncContextManager[AsyncSession]] = lambda: (
            user_session_scope(sessions, UserContext(user_id=self.user))
        )
        self.calendar = FakeCalendar()
        self.now = MONDAY_MORNING
        self.channels: dict[uuid.UUID, Channel] = {}

    async def start(self, channel: Channel = "playground") -> uuid.UUID:
        async with self.scope() as session:
            made = await start_conversation(session, self.business, channel=channel)
        self.channels[made.conversation_id] = channel
        return made.conversation_id

    async def claim(
        self,
        conversation: uuid.UUID,
        text: str,
        *,
        tapped: tuple[int, ...] = (),
        contact: Contact | None = None,
        seen: bool = True,
    ) -> BegunTurn:
        async with self.scope() as session:
            return await begin_turn(
                session,
                self.business,
                Inbound(
                    conversation_id=conversation,
                    channel=self.channels[conversation],
                    message_key=uuid.uuid4(),
                    text=text,
                    tapped_turns=tapped,
                    contact=contact,
                    reply_seen=seen,
                ),
            )

    async def call(
        self,
        turn: BegunTurn,
        name: str,
        given: dict[str, Any] | None = None,
        *,
        simple: bool = True,
        permissions: frozenset[str] = ALL,
        pinned: SnapshotDocument | None = None,
        calendar: FakeCalendar | None = None,
    ) -> ToolOutcome:
        world = Surroundings(
            pinned or self.document, lambda: self.now, calendar or self.calendar
        )
        return await run_tool_call(
            self.scope,
            turn,
            ToolCall(id="toolu_1", name=name, input=given or {}),
            permissions,
            world,
            simple=simple,
        )

    async def propose(
        self, turn: BegunTurn, start: datetime | None = None, **given: Any
    ) -> ToolOutcome:
        """`given` replaces or adds input fields, and `permissions`, `pinned` and
        `calendar` are the call's."""
        more = {
            key: given.pop(key)
            for key in ("permissions", "pinned", "calendar")
            if key in given
        }
        wanted = {
            "service_id": str(HAIRCUT),
            "start": (start or at(TUESDAY, 10)).isoformat(),
            "name": NAME,
            "phone": PHONE_WRITTEN,
            "team_member": STYLIST,
        }
        return await self.call(turn, "propose_booking", {**wanted, **given}, **more)

    async def confirm(self, turn: BegunTurn, **more: Any) -> ToolOutcome:
        return await self.call(turn, "confirm_booking", **more)

    async def reply(self, turn: BegunTurn) -> None:
        async with self.scope() as session:
            events = await read_events(session, self.business, turn.conversation_id)
        made = [
            e.seq for e in events if e.turn == turn.turn and "proposal" in e.payload
        ]
        card = {"card": made[-1]} if made else {}
        await append_ending(self.scope, turn, "reply", {**REPLY, **card})

    async def fail(self, turn: BegunTurn) -> None:
        await append_ending(self.scope, turn, "turn_failed", {"code": "model_error"})

    async def card(
        self, conversation: uuid.UUID, start: datetime | None = None, text: str = ASK
    ) -> BegunTurn:
        """One whole turn that shows her card: a proposal, accepted, and the reply."""
        turn = await self.claim(conversation, text)
        made = await self.propose(turn, start)
        assert made.status == "succeeded", made.content
        await self.reply(turn)
        return turn

    def rows(self, sql: str) -> list[str]:
        return self.target.sql(sql)

    def bookings(self) -> list[str]:
        return self.rows(
            "select to_char(starts_at at time zone 'Asia/Jerusalem', 'Dy HH24:MI') "
            "|| '|' || customer_name || '|' || phone from public.bookings "
            "order by starts_at"
        )

    def creates(self) -> int:
        return self.calendar.calls.count("create_event")

    async def proposals(self, conversation: uuid.UUID) -> list[dict[str, Any]]:
        async with self.scope() as session:
            events = await read_events(session, self.business, conversation)
        return [e.payload["proposal"] for e in events if "proposal" in e.payload]


@pytest.fixture
def world(throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers) -> World:
    return World(throwaway, sessions, auth_users)


def refused(world: World, outcome: ToolOutcome, code: str) -> None:
    """Refused with this code, and nothing booked: no row, no event in the calendar."""
    assert (outcome.status, outcome.error_code) == ("refused", code), outcome.content
    assert world.bookings() == []
    assert world.creates() == 0


# --- a proposal, and a yes to it ------------------------------------------------------


async def test_a_proposal_is_kept_with_the_chat_and_books_nothing(
    world: World,
) -> None:
    conversation = await world.start()
    turn = await world.claim(conversation, ASK)
    made = await world.propose(turn)

    assert (made.status, made.outcome, made.action) == ("succeeded", None, None)
    assert json.loads(made.content)["result"] == "proposed"
    assert NAME not in made.content and "1234567" not in made.content
    assert await world.proposals(conversation) == [
        {
            "service_id": str(HAIRCUT),
            "service": "תספורת אישה",
            "start": "2027-06-01T10:00:00+03:00",
            "end": "2027-06-01T11:00:00+03:00",
            "name": NAME,
            "phone": PHONE,
            "phone_verified": False,
            "team_member": STYLIST,
            "earlier": [],
        }
    ]
    assert world.bookings() == [] and world.calendar.calls == ["free_busy"]
    assert world.rows("select count(*) from public.tool_invocations") == ["0"]
    # A record, not an action: nothing reads it as one, on the page or in v1.
    async with world.scope() as session:
        events = await read_events(session, world.business, conversation)
    (view,) = turn_views(events)
    assert (view.actions, view.reads, view.failed) == ([], [], [])


async def test_a_yes_to_the_card_books_the_stored_proposal_as_create_booking(
    world: World,
) -> None:
    conversation = await world.start()
    await world.card(conversation)
    turn = await world.claim(conversation, "כן, תודה")

    booked = await world.confirm(turn)

    assert (booked.status, booked.outcome, booked.repeat) == (
        "succeeded",
        "booked",
        False,
    )
    assert json.loads(booked.content)["start"] == "2027-06-01T10:00:00+03:00"
    assert world.bookings() == [f"Tue 10:00|{NAME}|{PHONE}"]
    assert world.creates() == 1
    # Today's path and today's name, in the invocation, the audit and the action.
    assert world.rows("select tool || ':' || status from public.tool_invocations") == [
        "create_booking:succeeded"
    ]
    assert world.rows(
        "select payload->>'tool' from public.audit_events "
        "where action = 'booking.created'"
    ) == ["create_booking"]
    assert booked.action is not None and booked.action["tool"] == "create_booking"
    assert world.rows(
        "select count(*) from public.conversation_events "
        "where payload->>'result' = 'booked' and payload->>'tool' = 'create_booking'"
    ) == ["1"]
    # The team member was checked, and is nowhere in what was booked.
    assert STYLIST not in str(world.calendar.events)


# --- criterion 4: whatever a model asks, no booking without the agreement -------------


async def test_confirm_with_no_proposal(world: World) -> None:
    conversation = await world.start()
    turn = await world.claim(conversation, "כן")
    refused(world, await world.confirm(turn), "nothing_proposed")
    assert world.calendar.calls == []


async def test_confirm_in_the_turn_of_the_proposal(world: World) -> None:
    conversation = await world.start()
    turn = await world.claim(conversation, ASK)
    await world.propose(turn)
    refused(world, await world.confirm(turn), "card_not_shown")


async def test_a_yes_after_another_reply_than_the_cards(world: World) -> None:
    conversation = await world.start()
    await world.card(conversation)
    question = await world.claim(conversation, "כמה זה עולה?")
    await world.reply(question)
    turn = await world.claim(conversation, "כן")
    refused(world, await world.confirm(turn), "card_not_shown")


async def test_a_replaced_proposal_is_never_booked(world: World) -> None:
    conversation = await world.start()
    await world.card(conversation)
    change = await world.claim(conversation, "כן אבל ביום רביעי")
    assert (await world.propose(change, at(WEDNESDAY, 10))).status == "succeeded"
    refused(world, await world.confirm(change), "card_not_shown")
    await world.reply(change)

    turn = await world.claim(conversation, "כן")
    assert (await world.confirm(turn)).outcome == "booked"
    assert world.bookings() == [f"Wed 10:00|{NAME}|{PHONE}"]


async def test_a_proposal_whose_turn_failed(world: World) -> None:
    conversation = await world.start()
    first = await world.claim(conversation, ASK)
    await world.propose(first)
    await world.fail(first)
    turn = await world.claim(conversation, "כן")
    refused(world, await world.confirm(turn), "card_not_shown")


async def test_a_card_replaced_by_one_the_customer_never_saw(world: World) -> None:
    conversation = await world.start()
    await world.card(conversation)
    change = await world.claim(conversation, "ביום רביעי")
    await world.propose(change, at(WEDNESDAY, 10))
    await world.fail(change)
    turn = await world.claim(conversation, "כן")
    refused(world, await world.confirm(turn), "card_not_shown")


async def test_an_unanswered_message_between_the_card_and_the_yes(
    world: World,
) -> None:
    conversation = await world.start()
    await world.card(conversation)
    lost = await world.claim(conversation, "לא, ביום רביעי")
    await world.fail(lost)
    turn = await world.claim(conversation, "כן")
    refused(world, await world.confirm(turn), "card_not_answered")


async def test_a_tap_on_an_older_card(world: World) -> None:
    conversation = await world.start()
    await world.card(conversation)  # turn 1
    await world.card(conversation, at(TUESDAY, 11), "אפשר באחת עשרה?")  # turn 2
    turn = await world.claim(conversation, "כן", tapped=(1,))
    refused(world, await world.confirm(turn), "card_stale_tap")


async def test_a_tap_on_the_card_she_just_showed_books(world: World) -> None:
    conversation = await world.start()
    await world.card(conversation)
    turn = await world.claim(conversation, "כן", tapped=(1,))
    assert (await world.confirm(turn)).outcome == "booked"


async def test_a_yes_with_another_time_in_it(world: World) -> None:
    conversation = await world.start()
    await world.card(conversation)
    turn = await world.claim(conversation, "כן אבל עדיף ב-10:30")
    refused(world, await world.confirm(turn), "card_numbers")


async def test_a_second_yes_after_the_booking_books_nothing_more(
    world: World,
) -> None:
    conversation = await world.start()
    await world.card(conversation)
    first = await world.claim(conversation, "כן")
    await world.confirm(first)
    await world.reply(first)

    again = await world.claim(conversation, "כן")
    repeated = await world.confirm(again)

    assert (repeated.status, repeated.repeat) == ("succeeded", True)
    assert world.bookings() == [f"Tue 10:00|{NAME}|{PHONE}"]
    assert world.creates() == 1


async def test_another_chats_proposal(world: World) -> None:
    theirs = await world.start()
    await world.card(theirs)
    mine = await world.start()
    turn = await world.claim(mine, "כן")
    refused(world, await world.confirm(turn), "nothing_proposed")


@pytest.mark.parametrize(
    "off", [{"pinned": document(book=False)}, {"permissions": RECEPTIONIST_PERMISSIONS}]
)
async def test_booking_switched_off(world: World, off: dict[str, Any]) -> None:
    conversation = await world.start()
    await world.card(conversation)
    turn = await world.claim(conversation, "כן")
    refused(world, await world.confirm(turn, **off), "not_permitted")


async def test_closed_now_under_message_only(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    world = World(throwaway, sessions, auth_users, outside_hours="message_only")
    world.now = at(TUESDAY - timedelta(days=1), 10)
    conversation = await world.start()
    await world.card(conversation)
    turn = await world.claim(conversation, "כן")
    world.now = at(TUESDAY - timedelta(days=1), 23)
    refused(world, await world.confirm(turn), "outside_hours")


async def test_a_direct_create_booking_is_refused(world: World) -> None:
    conversation = await world.start()
    await world.card(conversation)
    turn = await world.claim(conversation, "כן")
    called = await world.call(
        turn,
        "create_booking",
        {
            "service_id": str(HAIRCUT),
            "start": at(TUESDAY, 10).isoformat(),
            "name": NAME,
            "phone": PHONE_WRITTEN,
        },
    )
    refused(world, called, "unknown_tool")


async def test_v1_does_not_run_the_tool_of_the_yes(world: World) -> None:
    """Nor v2's `propose_booking`: v1's own of that name (T386) asks for the booking."""
    conversation = await world.start()
    await world.card(conversation)
    turn = await world.claim(conversation, "כן")
    called = await world.call(turn, "confirm_booking", simple=False)
    refused(world, called, "unknown_tool")
    called = await world.call(turn, "propose_booking", simple=False)
    refused(world, called, "invalid_input")


async def test_confirm_takes_no_input_from_the_model(world: World) -> None:
    conversation = await world.start()
    await world.card(conversation)
    turn = await world.claim(conversation, "כן")
    called = await world.call(
        turn, "confirm_booking", {"start": at(TUESDAY, 15).isoformat()}
    )
    refused(world, called, "invalid_input")


# --- criterion 5 ----------------------------------------------------------------------


async def test_two_proposals_run_side_by_side_leave_one(world: World) -> None:
    """Security review m3: both pass the first check before either is stored."""
    conversation = await world.start()
    turn = await world.claim(conversation, ASK)

    made = await asyncio.gather(
        world.propose(turn, at(TUESDAY, 10)), world.propose(turn, at(TUESDAY, 11))
    )

    assert sorted(o.error_code or "ok" for o in made) == ["already_proposed", "ok"]
    assert len(await world.proposals(conversation)) == 1


async def test_the_second_proposal_of_a_turn_is_refused_and_the_shown_one_is_booked(
    world: World,
) -> None:
    conversation = await world.start()
    turn = await world.claim(conversation, ASK)
    await world.propose(turn)
    refused(world, await world.propose(turn, at(TUESDAY, 11)), "already_proposed")
    assert len(await world.proposals(conversation)) == 1
    await world.reply(turn)

    yes = await world.claim(conversation, "כן")
    await world.confirm(yes)
    assert world.bookings() == [f"Tue 10:00|{NAME}|{PHONE}"]


async def test_a_slot_taken_between_the_card_and_the_yes(world: World) -> None:
    conversation = await world.start()
    await world.card(conversation)
    world.calendar = FakeCalendar(busy=[BusyInterval(at(TUESDAY, 10), at(TUESDAY, 11))])
    turn = await world.claim(conversation, "כן")

    taken = await world.confirm(turn)

    refused(world, taken, "slot_taken")
    assert json.loads(taken.content)["slots"]  # other times to offer
    assert world.rows(
        "select payload->'failed'->>'error' from public.conversation_events "
        "where payload ? 'failed'"
    ) == ["slot_taken"]


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (CalendarCode.TIMEOUT, "booking_unconfirmed"),
        (CalendarCode.UNAVAILABLE, "booking_unconfirmed"),
        (CalendarCode.BAD_REQUEST, "calendar_unavailable"),
    ],
)
async def test_a_calendar_failure_at_the_yes_is_never_a_booking(
    world: World, code: CalendarCode, expected: str
) -> None:
    conversation = await world.start()
    await world.card(conversation)
    turn = await world.claim(conversation, "כן")
    world.calendar.fail("create_event", code)

    failed = await world.confirm(turn)

    assert (failed.status, failed.error_code, failed.outcome) == (
        "refused",
        expected,
        None,
    )
    assert world.bookings() == []


# --- what a proposal is refused for ---------------------------------------------------


@pytest.mark.parametrize(
    ("given", "code"),
    [
        ({"service_id": str(STRANGER)}, "unknown_service"),
        ({"service_id": str(EXTENSIONS)}, "service_not_bookable"),
        ({"start": at(TUESDAY + timedelta(days=30), 10)}, "too_far"),
        ({"start": at(TUESDAY, 12)}, "not_a_slot"),  # the break
        ({"phone": "052-7654321"}, "phone_unverified"),
        ({"phone": None}, "phone_missing"),
        ({"team_member": "רותי"}, "unknown_team_member"),
        ({"team_member": None}, "unknown_team_member"),
        ({"permissions": RECEPTIONIST_PERMISSIONS}, "not_permitted"),
        ({"pinned": document(book=False, employees=TEAM)}, "not_permitted"),
        ({"note": "x"}, "invalid_input"),
    ],
)
async def test_what_a_proposal_is_refused_for(
    world: World, given: dict[str, Any], code: str
) -> None:
    conversation = await world.start()
    turn = await world.claim(conversation, ASK)
    refused(world, await world.propose(turn, **given), code)
    assert await world.proposals(conversation) == []
    assert world.rows(
        "select tool || ':' || error_code from public.tool_invocations"
    ) == [f"propose_booking:{code}"]


async def test_a_taken_or_unreadable_calendar_makes_no_proposal(world: World) -> None:
    conversation = await world.start()
    turn = await world.claim(conversation, ASK)
    busy = FakeCalendar(busy=[BusyInterval(at(TUESDAY, 10), at(TUESDAY, 11))])
    taken = await world.propose(turn, calendar=busy)
    assert json.loads(taken.content)["slots"]
    refused(world, taken, "slot_taken")

    world.calendar.fail("free_busy", CalendarCode.TIMEOUT)
    refused(world, await world.propose(turn), "calendar_unavailable")
    assert await world.proposals(conversation) == []


async def test_no_team_member_is_named_where_there_is_no_team(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> None:
    world = World(throwaway, sessions, auth_users, employees=[])
    conversation = await world.start()
    turn = await world.claim(conversation, ASK)
    refused(world, await world.propose(turn), "unknown_team_member")
    assert (await world.propose(turn, team_member=None)).status == "succeeded"


async def test_a_booked_time_is_not_proposed_again_and_the_chats_limit_holds(
    world: World,
) -> None:
    conversation = await world.start()
    for hour in (9, 10, 11):
        await world.card(conversation, at(TUESDAY, hour))
        yes = await world.claim(conversation, "כן")
        assert (await world.confirm(yes)).outcome == "booked"
        # "and also at..." is shown in the same message, to be approved later; only
        # the chat's limit of three stops it.
        more = await world.propose(yes, at(TUESDAY, hour + 4))
        assert more.error_code == (None if hour < 11 else "booking_limit")
        await world.reply(yes)

    turn = await world.claim(conversation, ASK)
    assert (await world.propose(turn, at(TUESDAY, 9))).error_code == "already_booked"
    assert (await world.propose(turn, at(TUESDAY, 15))).error_code == "booking_limit"
    assert len(world.bookings()) == 3


async def test_a_simulation_proposes_only_on_its_own_calendar(world: World) -> None:
    conversation = await world.start("simulation")
    turn = await world.claim(conversation, ASK)
    refused(world, await world.propose(turn), "not_available")
    own = FakeCalendar.for_simulation()
    assert (await world.propose(turn, calendar=own)).status == "succeeded"


async def test_the_channels_number_is_the_one_kept_and_booked(world: World) -> None:
    conversation = await world.start()
    contact = Contact(phone="+972527654321")
    first = await world.claim(conversation, "תספורת לדנה", contact=contact)
    await world.propose(first, phone=None)
    await world.reply(first)
    (proposal,) = await world.proposals(conversation)
    assert (proposal["phone"], proposal["phone_verified"]) == ("+972527654321", True)

    yes = await world.claim(conversation, "כן", contact=contact)
    await world.confirm(yes)
    assert world.bookings() == [f"Tue 10:00|{NAME}|+972527654321"]


async def test_a_number_the_channel_learned_after_the_card_is_not_booked_unseen(
    world: World,
) -> None:
    conversation = await world.start()
    await world.card(conversation)
    turn = await world.claim(conversation, "כן", contact=Contact(phone="+972527654321"))
    refused(world, await world.confirm(turn), "card_not_shown")


async def test_an_earlier_chats_booking_is_kept_for_the_card_and_a_new_one_refuses(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T324 on v2: the card names what the customer already has, so no reply of hers
    has to; one that appeared after the card stops the yes."""

    # The owner's session has no right to the usage ledger (a WhatsApp chat is the
    # worker's): `test_billing_usage.py` pins it with the real principal.
    async def no_usage(*_: Any, **__: Any) -> bool:
        return False

    monkeypatch.setattr(booking_module, "record_chat_usage_kept", no_usage)
    (snapshot,) = world.rows(
        "select snapshot_id from public.active_snapshots "
        f"where business_id = '{world.business}'"
    )
    (contact,) = world.rows(
        "insert into public.contacts (business_id) "
        f"values ('{world.business}') returning id"
    )
    chats: list[uuid.UUID] = []
    for _ in range(3):
        (made,) = world.rows(
            "insert into public.conversations (business_id, snapshot_id, channel, "
            f"contact_id) values ('{world.business}', '{snapshot}', 'whatsapp', "
            f"'{contact}') returning id"
        )
        chats.append(uuid.UUID(made))
        world.channels[chats[-1]] = "whatsapp"

    async def book_in(chat: uuid.UUID, hour: int) -> None:
        await world.card(chat, at(TUESDAY, hour))
        yes = await world.claim(chat, "כן")
        assert (await world.confirm(yes)).outcome == "booked"
        await world.reply(yes)

    first, mine, other = chats
    await book_in(first, 9)
    await world.card(mine, at(TUESDAY, 14))
    (proposal,) = await world.proposals(mine)
    assert [(e["service"], e["start"]) for e in proposal["earlier"]] == [
        ("תספורת אישה", "2027-06-01T09:00:00+03:00")
    ]

    # Booked in another chat after the card of this one was shown.
    await world.card(other, at(TUESDAY, 11))
    yes_other = await world.claim(other, "כן")
    await world.confirm(yes_other)
    turn = await world.claim(mine, "כן")
    stopped = await world.confirm(turn)
    assert stopped.error_code == "booking_not_on_card"
    assert len(world.bookings()) == 2

    assert (await world.propose(turn, at(TUESDAY, 14))).status == "succeeded"
    await world.reply(turn)
    again = await world.claim(mine, "כן")
    assert (await world.confirm(again)).outcome == "booked"
    assert len(world.bookings()) == 3


async def test_a_placeholder_call_of_v2_stores_nothing(world: World) -> None:
    conversation = await world.start()
    turn = await world.claim(conversation, ASK)
    for name, given in (
        (
            "take_message",
            {"name": NAME, "phone": PHONE_WRITTEN, "message": "placeholder"},
        ),
        ("handoff_to_human", {"reason": "other", "summary": "placeholder"}),
        (
            "capture_lead",
            {
                "name": NAME,
                "phone": PHONE_WRITTEN,
                "service_id": None,
                "note": "placeholder",
            },
        ),
    ):
        assert (await world.call(turn, name, given)).status == "refused", name
    assert world.rows(
        "select (select count(*) from public.messages_taken) + "
        "(select count(*) from public.handoffs) + (select count(*) from public.leads)"
    ) == ["0"]

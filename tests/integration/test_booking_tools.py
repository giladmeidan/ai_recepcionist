"""The booking tools on a real database and the fake calendar (T301 step 3).

THROWAWAY ONLY: a fresh database `t301t_*`, never the shared one. The calendar is the
fake of `integrations`, so nothing leaves this machine, and the chat is a real
conversation pinned to a version 2 snapshot of a small salon
(`tests/support/booking_world.py`), inserted as `postgres` so these tests do not
depend on the Brain or the model.

What is pinned (criteria 5 to 10 of the brief, the parts the tools meet): a booking is
one row, one event, one invocation and one audit event; a retry makes none more and asks
no calendar; a slot taken by another chat or since the offer is refused with other
times;
a calendar that fails or times out is never a booking, and a retry completes it; no
transaction is open while the calendar is called; every refusal writes no booking and
asks no calendar; a lead is captured only when allowed; no name, phone or note is in the
audit, the invocations or the logs.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.calendar_port import CalendarCode, CalendarError
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.receptionist import start_conversation
from aibos_api.modules.snapshots.document import canonical_text, content_hash_of
from aibos_api.modules.tools import (
    PERMISSION_BOOK,
    PERMISSION_CAPTURE_LEAD,
    RECEPTIONIST_PERMISSIONS,
    ToolContext,
    ToolOutcome,
    execute,
    execute_calendar_tool,
)
from aibos_api.modules.tools import booking as booking_module
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, throwaway
from tests.support.booking_world import (
    COLOUR,
    EXTENSIONS,
    HAIRCUT,
    MONDAY_MORNING,
    SATURDAY,
    STRANGER,
    TUESDAY,
    at,
    document,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t301t_"
NAME, PHONE_WRITTEN, PHONE = "דנה כהן", "050-1234567", "+972501234567"
NOTE = "רוצה צבע אחרי הצהריים"
SAID = (f"קוראים לי {NAME}", f"הטלפון שלי {PHONE_WRITTEN}")
ALL = RECEPTIONIST_PERMISSIONS | {PERMISSION_BOOK, PERMISSION_CAPTURE_LEAD}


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


def publish(
    target: Target, business: uuid.UUID, owner: uuid.UUID, **options: Any
) -> None:
    typed = document(**options)
    written = canonical_text(typed.model_dump(mode="json"))
    target.sql(
        "insert into public.snapshots (id, business_id, version, schema_version, "
        "document, content_hash, size_chars, published_by) values "
        f"('{uuid.uuid4()}', '{business}', 1, {typed.schema_version}, "
        f"$doc${written}$doc$::jsonb, '{content_hash_of(written)}', {len(written)}, "
        f"'{owner}'); "
        "insert into public.active_snapshots (business_id, snapshot_id) "
        f"select '{business}', id from public.snapshots "
        f"where business_id = '{business}'"
    )


class World:
    """One business with a version 2 salon, a user in it, and a fake calendar."""

    def __init__(
        self,
        target: Target,
        sessions: SessionFactory,
        engine: AsyncEngine,
        users: AuthUsers,
        **options: Any,
    ) -> None:
        self.target, self.engine = target, engine
        # The database is shared by the module: every world starts from empty tables.
        target.sql(
            "truncate public.tool_invocations, public.bookings, public.leads, "
            "public.conversation_events, public.conversations, public.audit_events, "
            "public.active_snapshots, public.snapshots, public.business_members, "
            "public.businesses cascade"
        )
        self.user = users[0].id
        (self.business,) = seed(target, Seed(self.user, "A"))
        publish(target, self.business, self.user, **options)
        self.document = document(**options)
        self.scope: Callable[[], AbstractAsyncContextManager[AsyncSession]] = lambda: (
            user_session_scope(sessions, UserContext(user_id=self.user))
        )
        self.sessions = sessions
        self.calendar = FakeCalendar()

    async def conversation(self) -> uuid.UUID:
        async with self.scope() as session:
            made = await start_conversation(
                session, self.business, channel="playground"
            )
        return made.conversation_id

    def context(
        self,
        conversation: uuid.UUID,
        *,
        permissions: frozenset[str] = ALL,
        calendar: Any = ...,
        now: datetime | None = MONDAY_MORNING,
        **more: Any,
    ) -> ToolContext:
        return ToolContext(
            business_id=self.business,
            conversation_id=conversation,
            turn=1,
            customer_texts=more.pop("customer_texts", SAID),
            permissions=permissions,
            document=self.document,
            now=now,
            calendar=self.calendar if calendar is ... else calendar,
            **more,
        )

    async def book(
        self,
        conversation: uuid.UUID,
        *,
        service: uuid.UUID = HAIRCUT,
        start: datetime | None = None,
        context: ToolContext | None = None,
        **given: Any,
    ) -> ToolOutcome:
        return await execute_calendar_tool(
            self.scope,
            context or self.context(conversation),
            "create_booking",
            {
                "service_id": str(service),
                "start": (start or at(TUESDAY, 10)).isoformat(),
                "name": NAME,
                "phone": PHONE_WRITTEN,
                **given,
            },
        )

    async def look(self, conversation: uuid.UUID, **given: Any) -> ToolOutcome:
        return await execute_calendar_tool(
            self.scope,
            self.context(conversation),
            "check_availability",
            {"service_id": str(HAIRCUT), "from_date": TUESDAY.isoformat(), **given},
        )

    async def lead(
        self, conversation: uuid.UUID, context: ToolContext | None = None, **given: Any
    ) -> ToolOutcome:
        async with self.scope() as session:
            return await execute(
                session,
                context or self.context(conversation),
                "capture_lead",
                {
                    "name": NAME,
                    "phone": PHONE_WRITTEN,
                    "service_id": str(COLOUR),
                    "note": NOTE,
                    **given,
                },
            )

    def count(self, table: str) -> int:
        return int(self.target.sql(f"select count(*) from public.{table}")[0])

    def invocations(self) -> list[str]:
        return self.target.sql(
            "select tool || ':' || status || ':' || coalesce(error_code, '') "
            "from public.tool_invocations order by created_at, id"
        )


@pytest.fixture
def world(
    throwaway: Target,
    sessions: SessionFactory,
    engine: AsyncEngine,
    auth_users: AuthUsers,
) -> World:
    return World(throwaway, sessions, engine, auth_users)


def body(outcome: ToolOutcome) -> dict[str, Any]:
    import json

    return json.loads(outcome.content)  # type: ignore[no-any-return]


# --- a booking: one row, one event, one invocation, one audit event -----------------


async def test_a_booking_is_one_row_one_event_one_invocation_and_one_audit_event(
    world: World,
) -> None:
    conversation = await world.conversation()
    outcome = await world.book(conversation)
    assert (outcome.status, outcome.outcome, outcome.repeat) == (
        "succeeded",
        "booked",
        False,
    )
    assert body(outcome)["result"] == "booked"
    assert body(outcome)["start"] == "2027-06-01T10:00:00+03:00"  # the salon's own time
    assert body(outcome)["end"] == "2027-06-01T11:00:00+03:00"
    assert outcome.action is not None and outcome.action["result"] == "booked"
    assert outcome.action["result_id"] == str(outcome.result_id)
    assert world.calendar.calls == ["get_event", "free_busy", "create_event"]
    (event,) = world.calendar.events.values()
    assert event.start == at(TUESDAY, 10) and event.end == at(TUESDAY, 11)
    row = world.target.sql(
        "select concat_ws('|', service_id, service_name, customer_name, phone, "
        "calendar_provider, starts_at at time zone 'utc', event_id, id) "
        "from public.bookings"
    )
    assert row == [
        (
            f"{HAIRCUT}|תספורת אישה|{NAME}|{PHONE}|demo|2027-06-01 07:00:00"
            f"|{event.event_id}|{outcome.result_id}"
        )
    ]
    assert world.invocations() == ["create_booking:succeeded:"]
    audit = world.target.sql(
        "select action || ' ' || target_type || ' ' || target_id || ' ' || payload "
        "from public.audit_events where action like 'booking.%'"
    )
    payload = (
        f'{{"tool": "create_booking", "service_id": "{HAIRCUT}", "tool_version": 1}}'
    )
    assert audit == [f"booking.created booking {outcome.result_id} {payload}"]


async def test_check_availability_offers_the_free_starts_and_writes_nothing(
    world: World,
) -> None:
    conversation = await world.conversation()
    world.calendar.add_busy(at(TUESDAY, 10), at(TUESDAY, 10, 30))  # busy 10:00-10:30
    outcome = await world.look(conversation)
    result = body(outcome)
    assert outcome.status == "succeeded" and not outcome.is_error
    assert outcome.action is None and outcome.outcome is None  # a read backs no claim
    assert result["time_zone"] == "Asia/Jerusalem" and result["service_id"] == str(
        HAIRCUT
    )
    # A 60-minute service. 09:00 ends as the busy time starts and 10:30 starts as it
    # ends (both free); 09:30 and 10:00 overlap it. The break is 12-13, closing is 17.
    assert result["slots"] == [
        f"2027-06-01T{hour}:00+03:00"
        for hour in (
            "09:00",
            "10:30",
            "11:00",
            "13:00",
            "13:30",
            "14:00",
            "14:30",
            "15:00",
            "15:30",
            "16:00",
        )
    ]
    assert result["more"] is False
    assert world.calendar.calls == ["free_busy"]
    assert world.count("tool_invocations") == 0 and world.count("bookings") == 0


async def test_a_long_range_is_cut_to_the_earliest_starts_and_says_there_are_more(
    world: World,
) -> None:
    conversation = await world.conversation()
    result = body(
        await world.look(
            conversation, to_date=(TUESDAY + timedelta(days=2)).isoformat()
        )
    )
    assert len(result["slots"]) == booking_module.MAX_SLOTS and result["more"] is True
    assert result["slots"] == sorted(result["slots"])


# --- a retry, another chat, a slot taken since the offer ----------------------------


async def test_the_same_call_again_is_one_event_and_one_booking_and_asks_no_calendar(
    world: World,
) -> None:
    conversation = await world.conversation()
    first = await world.book(conversation)
    calls = list(world.calendar.calls)
    again = await world.book(
        conversation, name="דנה"
    )  # another name: still the same booking
    assert (again.status, again.repeat, again.outcome) == ("succeeded", True, "booked")
    assert again.result_id == first.result_id and body(again)["already_done"] is True
    assert again.action is not None and again.action["repeat"] is True
    assert world.calendar.calls == calls  # the calendar was not asked
    assert (world.count("bookings"), len(world.calendar.events)) == (1, 1)
    assert world.invocations() == ["create_booking:succeeded:"]
    assert world.count("audit_events") >= 1 and world.target.sql(
        "select count(*) from public.audit_events where action = 'booking.created'"
    ) == ["1"]


async def test_the_same_slot_from_another_chat_is_refused_with_other_times(
    world: World,
) -> None:
    first, second = await world.conversation(), await world.conversation()
    assert (await world.book(first)).outcome == "booked"
    refused = await world.book(second)
    assert (refused.status, refused.error_code, refused.is_error) == (
        "refused",
        "slot_taken",
        True,
    )
    assert refused.outcome is None and refused.action is None
    offered = body(refused)["slots"]
    assert offered and len(offered) <= booking_module.MAX_ALTERNATIVES
    assert "2027-06-01T10:00:00+03:00" not in offered  # not the taken one
    assert (world.count("bookings"), len(world.calendar.events)) == (1, 1)
    assert world.invocations() == [
        "create_booking:succeeded:",
        "create_booking:refused:slot_taken",
    ]


async def test_a_slot_taken_between_the_offer_and_the_confirmation_is_refused(
    world: World,
) -> None:
    conversation = await world.conversation()
    offered = body(await world.look(conversation))["slots"]
    assert "2027-06-01T10:00:00+03:00" in offered
    world.calendar.add_busy(at(TUESDAY, 10, 30), at(TUESDAY, 11))  # the owner took it
    refused = await world.book(
        conversation, start=datetime.fromisoformat("2027-06-01T10:00:00+03:00")
    )
    assert refused.error_code == "slot_taken"
    assert world.count("bookings") == 0 and world.calendar.events == {}


async def test_the_calendar_that_refuses_an_overlap_is_the_second_guard(
    world: World,
) -> None:
    conversation = await world.conversation()

    # The live read says free (nothing busy yet), and the busy time lands between that
    # read and the create: the adapter refuses.
    async def hook(operation: str) -> None:
        if operation == "create_event":
            world.calendar.add_busy(at(TUESDAY, 10), at(TUESDAY, 11))

    world.calendar.before_call = hook
    refused = await world.book(conversation)
    assert (refused.error_code, world.count("bookings")) == ("slot_taken", 0)
    assert world.calendar.events == {}


@pytest.mark.parametrize(
    ("label", "start"),
    [
        ("between steps", at(TUESDAY, 10, 10)),
        ("in the break", at(TUESDAY, 12, 30)),
        ("before opening", at(TUESDAY, 8)),
        ("not fitting before closing", at(TUESDAY, 16, 30)),
        ("a closed day", at(SATURDAY, 10)),
        ("in the past", at(TUESDAY - timedelta(days=3), 10)),
    ],
)
async def test_a_start_that_is_not_a_slot_is_refused_and_nothing_is_written(
    world: World, label: str, start: datetime
) -> None:
    conversation = await world.conversation()
    refused = await world.book(conversation, start=start)
    assert refused.error_code == "not_a_slot", label
    assert (world.count("bookings"), len(world.calendar.events)) == (0, 0)


# --- the calendar fails, or does not answer -----------------------------------------


@pytest.mark.parametrize("failing", ["get_event", "free_busy", "create_event"])
@pytest.mark.parametrize("code", [CalendarCode.UNAVAILABLE, CalendarCode.TIMEOUT])
async def test_a_calendar_failure_is_never_a_booking_and_a_retry_completes_it(
    world: World, failing: str, code: CalendarCode
) -> None:
    conversation = await world.conversation()
    world.calendar.fail(failing, code)
    failed = await world.book(conversation)
    assert (failed.status, failed.error_code, failed.outcome) == (
        "refused",
        "calendar_unavailable",
        None,
    )
    assert failed.action is None
    assert (world.count("bookings"), len(world.calendar.events)) == (0, 0)
    # The model may ask again with the same call: now it works, once.
    retried = await world.book(conversation)
    assert (retried.outcome, retried.repeat) == ("booked", False)
    assert (world.count("bookings"), len(world.calendar.events)) == (1, 1)


async def test_a_timeout_whose_event_exists_is_read_back_and_booked_once(
    world: World,
) -> None:
    conversation = await world.conversation()
    world.calendar.fail("create_event", CalendarCode.TIMEOUT, after_effect=True)
    outcome = await world.book(conversation)
    # The calendar made the event and then did not answer: the read-back found it, so it
    # is confirmed by the calendar itself, not guessed from the silence.
    assert outcome.outcome == "booked" and world.calendar.calls[-1] == "get_event"
    assert (world.count("bookings"), len(world.calendar.events)) == (1, 1)


async def test_a_timeout_and_a_failed_read_back_is_not_a_booking_a_retry_finds_it(
    world: World,
) -> None:
    conversation = await world.conversation()
    world.calendar.fail("create_event", CalendarCode.TIMEOUT, after_effect=True)
    seen: list[str] = []

    async def hook(operation: str) -> None:
        seen.append(operation)
        if seen == ["get_event", "free_busy", "create_event", "get_event"]:
            raise CalendarError(CalendarCode.UNAVAILABLE)  # the read-back

    world.calendar.before_call = hook
    failed = await world.book(conversation)
    assert failed.error_code == "calendar_unavailable"
    assert (world.count("bookings"), len(world.calendar.events)) == (
        0,
        1,
    )  # unknown to us
    # The retry reads the event back first and completes the booking: one of each.
    world.calendar.before_call = None
    retried = await world.book(conversation)
    assert (retried.outcome, retried.repeat) == ("booked", False)
    assert (world.count("bookings"), len(world.calendar.events)) == (1, 1)
    assert world.calendar.calls[-1] == "get_event"  # no second create


async def test_a_calendar_that_hangs_is_a_timeout_not_a_booking(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    conversation = await world.conversation()
    monkeypatch.setattr(booking_module, "CALENDAR_CALL_SECONDS", 0.05)

    async def hook(operation: str) -> None:
        if operation == "create_event":
            await asyncio.sleep(5)

    world.calendar.before_call = hook
    failed = await asyncio.wait_for(world.book(conversation), 5)
    assert failed.error_code == "calendar_unavailable"
    assert (world.count("bookings"), len(world.calendar.events)) == (0, 0)


# --- no transaction while the calendar is called ------------------------------------


async def test_no_database_connection_is_held_while_the_calendar_is_called(
    world: World,
) -> None:
    conversation = await world.conversation()
    checked_out: list[tuple[str, int]] = []

    async def hook(operation: str) -> None:
        # One short transaction before and one after: never one around the call.
        checked_out.append((operation, world.engine.pool.checkedout()))  # type: ignore[attr-defined]
        await asyncio.sleep(0.2)  # a slow calendar

    world.calendar.before_call = hook
    assert (await world.book(conversation)).outcome == "booked"
    assert checked_out == [("get_event", 0), ("free_busy", 0), ("create_event", 0)]
    checked_out.clear()
    await world.look(conversation)
    assert checked_out == [("free_busy", 0)]
    # And not even a write that is waiting for the calendar is open: the database holds
    # no transaction of ours that is idle in a transaction.
    assert world.target.sql(
        "select count(*) from pg_stat_activity where state = 'idle in transaction' "
        "and datname = current_database()"
    ) == ["0"]


async def test_the_callers_transactions_bracket_the_call_the_action_is_with_the_row(
    world: World,
) -> None:
    conversation = await world.conversation()
    steps: list[str] = []

    async def enter(session: AsyncSession) -> None:
        steps.append("enter")

    async def leave(session: AsyncSession, outcome: ToolOutcome) -> None:
        steps.append("leave")
        # Written in the booking's own transaction, as the turn writes its `action`.
        await session.execute(
            text(
                "insert into public.conversation_events (business_id, conversation_id, "
                "seq, turn, kind, payload) values (:b, :c, 1, 1, 'action', "
                "cast(:p as jsonb))"
            ),
            {"b": world.business, "c": conversation, "p": '{"result": "booked"}'},
        )

    async def hook(operation: str) -> None:
        steps.append(operation)

    world.calendar.before_call = hook
    outcome = await execute_calendar_tool(
        world.scope,
        world.context(conversation),
        "create_booking",
        {
            "service_id": str(HAIRCUT),
            "start": at(TUESDAY, 10).isoformat(),
            "name": NAME,
            "phone": PHONE_WRITTEN,
        },
        enter=enter,
        leave=leave,
    )
    assert outcome.outcome == "booked"
    assert steps == [
        "enter",
        "get_event",
        "free_busy",
        "create_event",
        "enter",
        "leave",
    ]
    assert world.count("conversation_events") == 1


async def test_a_failing_leave_takes_the_row_and_a_stopping_enter_writes_nothing(
    world: World,
) -> None:
    conversation = await world.conversation()

    class Stop(Exception):
        pass

    async def leave(session: AsyncSession, outcome: ToolOutcome) -> None:
        raise Stop

    given = {
        "service_id": str(HAIRCUT),
        "start": at(TUESDAY, 10).isoformat(),
        "name": NAME,
        "phone": PHONE_WRITTEN,
    }
    with pytest.raises(Stop):
        await execute_calendar_tool(
            world.scope,
            world.context(conversation),
            "create_booking",
            given,
            leave=leave,
        )
    # The event exists, the row, the invocation and the audit event do not: all or none.
    assert (world.count("bookings"), world.count("tool_invocations")) == (0, 0)
    assert world.target.sql(
        "select count(*) from public.audit_events where action = 'booking.created'"
    ) == ["0"]

    calls = {"n": 0}

    async def enter(session: AsyncSession) -> None:
        calls["n"] += 1
        if calls["n"] == 2:  # the second transaction: the turn is closed meanwhile
            raise Stop

    with pytest.raises(Stop):
        await execute_calendar_tool(
            world.scope,
            world.context(conversation),
            "create_booking",
            given,
            enter=enter,
        )
    assert world.count("bookings") == 0
    # The next call finds its own event and writes the row.
    assert (await world.book(conversation)).outcome == "booked"
    assert (world.count("bookings"), len(world.calendar.events)) == (1, 1)


async def test_two_identical_calls_at_once_make_one_event_and_one_booking(
    world: World,
) -> None:
    conversation = await world.conversation()

    async def hook(operation: str) -> None:
        await asyncio.sleep(0)  # let the other call run between the steps

    world.calendar.before_call = hook
    one, two = await asyncio.gather(world.book(conversation), world.book(conversation))
    assert {one.outcome, two.outcome} == {"booked"}
    assert sorted([one.repeat, two.repeat]) == [False, True]
    assert (world.count("bookings"), len(world.calendar.events)) == (1, 1)


# --- everything code refuses: a code, nothing written, no calendar asked ------------


async def test_what_code_refuses_is_a_code_and_writes_no_booking_and_asks_no_calendar(
    world: World,
) -> None:
    conversation = await world.conversation()
    ctx = world.context
    cases: list[tuple[str, Any]] = [
        ("not_permitted", ctx(conversation, permissions=RECEPTIONIST_PERMISSIONS)),
        ("no_calendar", ctx(conversation, calendar=None)),
        ("not_available", ctx(conversation, now=None)),
    ]
    for code, context in cases:
        refused = await world.book(conversation, context=context)
        assert (refused.status, refused.error_code, refused.outcome) == (
            "refused",
            code,
            None,
        )
    given_cases: list[tuple[str, dict[str, Any]]] = [
        ("unknown_service", {"service": STRANGER}),
        ("service_not_bookable", {"service": EXTENSIONS}),
        ("phone_unverified", {"phone": "052-9999999"}),
        ("phone_missing", {"phone": None}),
        ("invalid_input", {"name": ""}),
        ("too_far", {"start": at(TUESDAY + timedelta(days=60), 10)}),
    ]
    for code, given in given_cases:
        refused = await world.book(conversation, **given)
        assert refused.error_code == code, code
        assert refused.is_error and json_error(refused) == code
    # A simulated customer does not book; the permission alone does not decide it.
    sim = world.context(conversation, simulation=True)
    assert (await world.book(conversation, context=sim)).error_code == "not_available"
    assert world.calendar.calls == []
    assert (world.count("bookings"), len(world.calendar.events)) == (0, 0)
    assert world.target.sql(
        "select count(*) from public.tool_invocations where status = 'refused'"
    ) == [str(len(cases) + 6 + 1)]
    assert world.target.sql(
        "select count(*) from public.audit_events where action = 'booking.created'"
    ) == ["0"]


def json_error(outcome: ToolOutcome) -> str:
    return str(body(outcome)["error"])


@pytest.mark.parametrize(
    ("options", "now", "code"),
    [
        ({"book": False}, MONDAY_MORNING, "not_permitted"),
        ({"version": 1}, MONDAY_MORNING, "not_permitted"),  # published before Phase 3
        ({"outside_hours": "message_only"}, at(SATURDAY, 10), "outside_hours"),
    ],
)
async def test_the_pinned_configuration_is_enforced_in_code_when_the_caller_grants_all(
    throwaway: Target,
    sessions: SessionFactory,
    engine: AsyncEngine,
    auth_users: AuthUsers,
    options: dict[str, Any],
    now: datetime,
    code: str,
) -> None:
    world = World(throwaway, sessions, engine, auth_users, **options)
    conversation = await world.conversation()
    context = world.context(conversation, now=now)
    for refused in (
        await world.book(conversation, context=context),
        await execute_calendar_tool(
            world.scope,
            context,
            "check_availability",
            {"service_id": str(HAIRCUT), "from_date": TUESDAY.isoformat()},
        ),
    ):
        assert (refused.status, refused.error_code) == ("refused", code)
    assert world.calendar.calls == [] and world.count("bookings") == 0


async def test_under_message_only_the_salon_books_while_it_is_open(
    throwaway: Target,
    sessions: SessionFactory,
    engine: AsyncEngine,
    auth_users: AuthUsers,
) -> None:
    world = World(throwaway, sessions, engine, auth_users, outside_hours="message_only")
    conversation = await world.conversation()
    context = world.context(conversation, now=at(TUESDAY, 9, 30))
    assert (await world.book(conversation, context=context)).outcome == "booked"


# --- a lead -------------------------------------------------------------------------


async def test_a_lead_is_one_row_one_audit_event_and_a_repeat_is_the_same_lead(
    world: World,
) -> None:
    conversation = await world.conversation()
    done = await world.lead(conversation)
    assert (done.status, done.outcome, done.repeat) == (
        "succeeded",
        "lead_captured",
        False,
    )
    assert done.action is not None and done.action["result"] == "lead_captured"
    assert world.target.sql(
        "select concat_ws('|', customer_name, phone, service_id, service_name, note) "
        "from public.leads"
    ) == [f"{NAME}|{PHONE}|{COLOUR}|צבע|{NOTE}"]
    again = await world.lead(conversation, note="הערה אחרת")
    assert (again.repeat, again.result_id) == (True, done.result_id)
    assert world.count("leads") == 1
    assert world.target.sql(
        "select action || ' ' || payload from public.audit_events "
        "where action = 'lead.captured'"
    ) == [
        (
            "lead.captured "
            f'{{"tool": "capture_lead", "service_id": "{COLOUR}", "tool_version": 1}}'
        )
    ]
    none_named = await world.lead(
        conversation, service_id=None
    )  # no service: another lead
    assert none_named.repeat is False and world.count("leads") == 2


@pytest.mark.parametrize(
    ("options", "calendar", "code"),
    [
        ({"capture_lead": False}, ..., "not_permitted"),
        ({"version": 1}, ..., "not_permitted"),
        ({"outside_hours": "message_only"}, ..., "outside_hours"),
    ],
)
async def test_a_lead_is_captured_only_when_the_pinned_configuration_allows_it(
    throwaway: Target,
    sessions: SessionFactory,
    engine: AsyncEngine,
    auth_users: AuthUsers,
    options: dict[str, Any],
    calendar: Any,
    code: str,
) -> None:
    world = World(throwaway, sessions, engine, auth_users, **options)
    conversation = await world.conversation()
    now = at(SATURDAY, 10) if code == "outside_hours" else MONDAY_MORNING
    refused = await world.lead(conversation, world.context(conversation, now=now))
    assert (refused.status, refused.error_code) == ("refused", code)
    assert world.count("leads") == 0


async def test_a_lead_needs_no_calendar_and_a_service_that_is_not_there_is_refused(
    world: World,
) -> None:
    conversation = await world.conversation()
    no_calendar = world.context(conversation, calendar=None)
    assert (await world.lead(conversation, no_calendar)).outcome == "lead_captured"
    refused = await world.lead(conversation, service_id=str(STRANGER))
    assert refused.error_code == "unknown_service" and world.count("leads") == 1
    # Without its permission from the caller the tool is not run either.
    bare = world.context(conversation, permissions=RECEPTIONIST_PERMISSIONS)
    assert (await world.lead(conversation, bare)).error_code == "not_permitted"


# --- what is never written where it does not belong ---------------------------------


async def test_no_name_phone_or_note_is_in_the_audit_the_invocations_or_the_logs(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    conversation = await world.conversation()
    await world.book(conversation)
    await world.book(conversation, start=at(TUESDAY, 10, 10))  # a refusal
    await world.book(conversation, phone="052-9999999")  # another
    await world.lead(conversation)
    world.calendar.fail("get_event", CalendarCode.UNAVAILABLE)
    await world.book(conversation, start=at(TUESDAY, 14))  # a calendar failure
    secrets = [NAME, "כהן", PHONE, PHONE_WRITTEN, "0501234567", NOTE, "צבע אחרי"]
    audit = " ".join(world.target.sql("select payload::text from public.audit_events"))
    invocations = " ".join(
        world.target.sql("select row_to_json(t)::text from public.tool_invocations t")
    )
    for secret in secrets:
        assert secret not in audit, secret
        assert secret not in invocations, secret
        assert secret not in caplog.text, secret
    # What the model is told on a refusal is a code and a fixed hint, never the input.
    refused = await world.book(conversation, phone="052-9999999")
    assert "052" not in refused.content and "9999999" not in refused.content

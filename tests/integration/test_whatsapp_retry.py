# ruff: noqa: F811 - the fixtures of `test_whatsapp_turn.py` are imported by name
"""A fault of the model on WhatsApp (T381 part A): the message is tried again, the
customer is told once, and after the hour, or when a second try is not safe, a person is
asked. The worker's real turn on a throwaway database, the fake port, a scripted model.

THROWAWAY ONLY (the fixtures of `test_channel_tables.py`). Nothing sleeps: a turn says
how long it waits (`deferred_seconds`) and the test ages the stored rows by that long.

By the brief's criteria: 1 one line and then one answer; 2 a person after an hour; 3 a
turn that wrote is never tried again; 5 no retry when blocked, paused or capped; and the
attempts count toward no limit."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.modules.channels.faults import RetryPolicy
from aibos_api.modules.integrations.calendar_port import CalendarCode, CalendarError
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.llm import (
    AuthenticationFailed,
    InvalidOutput,
    ModelRefused,
    ProviderOverloaded,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
    RequestRejected,
    SpendLimitReached,
    ToolCall,
)
from aibos_api.modules.receptionist import whatsapp_texts as texts
from aibos_api.modules.receptionist.models import MAX_TURNS
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_conversations_inbox import Api, rows_of
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    LIMITS,
    Chat,
    api_engine,
    booking,
    chat,
    engine,
    read_back_of,
    said,
    with_buttons,
)

pytestmark = pytest.mark.anyio

POLICY = RetryPolicy()
HOLDING = texts.HOLDING["he"]
TEAM = texts.TEAM_WILL_ANSWER["he"]


def down() -> ProviderOverloaded:
    return ProviderOverloaded("the provider is overloaded")


def age(chat: Chat, seconds: float) -> None:
    """Let `seconds` pass: everything stored is that much older."""
    back = f"interval '{seconds} seconds'"
    sent = f"received_at = received_at - {back}"
    delivered = f"delivery_status_at = delivery_status_at - {back}"
    for statement in (
        f"update public.channel_messages set {sent}, {delivered}",
        f"update public.conversation_events set created_at = created_at - {back}",
        f"update public.llm_calls set created_at = created_at - {back}",
    ):
        chat.table(f"{statement} where business_id = '{chat.business}'")


async def turn(chat: Chat, **changes: Any) -> Any:
    """One job run, with the retries on as the worker has them."""
    return await chat.run(**{"faults": POLICY, **changes})


async def fails(chat: Chat, times: int, error: Any = None) -> list[float]:
    """Run `times` attempts that fail, letting each asked wait pass. The waits."""
    waits: list[float] = []
    for _ in range(times):
        chat.model.queue.append(error or down())
        report = await turn(chat)
        assert chat.model.queue == [], "the attempt did not ask the model"
        assert report.deferred_seconds is not None
        waits.append(report.deferred_seconds)
        age(chat, report.deferred_seconds + 0.5)
    return waits


def endings(chat: Chat) -> list[str]:
    return chat.table(
        "select coalesce(payload ->> 'code', kind) "
        "|| case when payload ->> 'retry' = 'true' then ' retry' else '' end "
        "from public.conversation_events where business_id = "
        f"'{chat.business}' and kind in ('reply', 'turn_failed') "
        "order by created_at, seq"
    )


def handoffs(chat: Chat) -> list[str]:
    return chat.table(
        "select reason from public.handoffs where business_id = "
        f"'{chat.business}' order by created_at"
    )


# --- criterion 1: one line, then one answer -------------------------------------------


async def test_the_model_is_down_for_ten_minutes_one_line_then_one_answer(
    chat: Chat,
) -> None:
    chat.inbound("כמה עולה תספורת?")
    waits = await fails(chat, 3)
    # Three more messages while she waits: they join, and nothing is said about them.
    for words in ("הלו?", "אתם שם?", "ואיפה אתם?"):
        chat.inbound(words, age=5)
    waits += await fails(chat, 3)

    assert chat.bodies() == [HOLDING]  # the greeting comes with it, and once
    for base, waited in zip((30, 60, 120, 240, 480, 480), waits, strict=True):
        assert base * 0.9 - 2 <= waited <= base * 1.1
    assert endings(chat) == ["model_overloaded retry"] * 6
    assert handoffs(chat) == []

    chat.model.queue.append(said("120 שקלים, ברחוב הרצל."))
    report = await turn(chat)

    assert report.turns == 1 and report.deferred_seconds is None
    assert chat.bodies() == [HOLDING, "120 שקלים, ברחוב הרצל."]
    # Everything unanswered in ONE turn, each message read once.
    last = str(chat.model.requests[-1].messages[-1].content)
    assert "כמה עולה תספורת?\nהלו?\nאתם שם?\nואיפה אתם?" in last
    assert len(chat.model.requests[-1].messages) == 1
    again = await turn(chat)
    assert again.turns == 0 and again.deferred_seconds is None


async def test_a_job_that_wakes_early_asks_nothing_and_waits_the_rest(
    chat: Chat,
) -> None:
    chat.inbound("היי")
    chat.model.queue.append(down())
    first = await turn(chat)
    assert first.deferred_seconds is not None
    asked = chat.asked()
    chat.inbound("עוד הודעה", age=5)  # its job runs after the quiet gap, not in 30 s

    early = await turn(chat)

    assert chat.asked() == asked and early.turns == 0
    assert early.deferred_seconds is not None and 20 < early.deferred_seconds <= 33


async def test_a_retried_turn_asks_exactly_what_it_would_have_asked(
    chat: Chat,
) -> None:
    """Brief: the request of a working turn is as if the failures had not happened."""
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום, איך אפשר לעזור?"))
    await turn(chat)
    chat.inbound("כמה עולה תספורת?")
    chat.model.queue.append(said("120"))
    await turn(chat)
    straight = chat.model.requests[-1]
    # The same second turn again, after failures this time.
    chat.table(
        "delete from public.conversation_events where turn = 2 and business_id = "
        f"'{chat.business}'"
    )
    chat.table(
        "delete from public.channel_messages where business_id = "
        f"'{chat.business}' and direction = 'outbound' and turn = 2"
    )
    await fails(chat, 2)
    chat.model.queue.append(said("120"))
    await turn(chat)

    retried = chat.model.requests[-1]
    assert retried.messages == straight.messages
    assert retried.system == straight.system and retried.tools == straight.tools


@pytest.mark.parametrize(
    "error",
    [
        ProviderOverloaded("x"),
        ProviderTimeout("x"),
        RateLimited("x"),
        AuthenticationFailed("x"),
        ProviderUnavailable("x"),
        TimeoutError(),
    ],
    ids=lambda e: type(e).__name__,
)
async def test_which_faults_are_tried_again(chat: Chat, error: BaseException) -> None:
    chat.inbound("היי")
    await fails(chat, 1, error)
    assert endings(chat)[-1].endswith(" retry") and chat.bodies() == [HOLDING]


async def test_a_process_with_no_key_is_tried_again(chat: Chat) -> None:
    chat.inbound("היי")
    report = await turn(chat, llm=None)
    assert report.deferred_seconds is not None
    assert endings(chat) == ["model_unavailable retry"]
    assert chat.bodies() == [HOLDING]


@pytest.mark.parametrize(
    "error",
    [ModelRefused("x"), InvalidOutput("x"), RequestRejected("x")],
    ids=lambda e: type(e).__name__,
)
async def test_other_faults_apologise_once_and_a_second_in_a_row_asks_a_person(
    chat: Chat, error: BaseException
) -> None:
    chat.inbound("היי")
    chat.model.queue.append(error)
    first = await turn(chat)
    assert first.deferred_seconds is None and handoffs(chat) == []
    assert chat.bodies() == [texts.FAILURE["he"]]

    chat.inbound("ועכשיו?")
    chat.model.queue.append(error)
    await turn(chat)

    assert handoffs(chat) == ["receptionist_failed"]
    assert chat.bodies() == [texts.FAILURE["he"], TEAM]


async def test_a_reply_between_two_faults_starts_the_count_again(chat: Chat) -> None:
    for item in (ModelRefused("x"), said("כן"), ModelRefused("x")):
        chat.inbound("היי שוב")
        chat.model.queue.append(item)
        await turn(chat)
    assert handoffs(chat) == []


async def test_a_spending_limit_is_not_tried_again(chat: Chat) -> None:
    for _ in range(2):
        chat.inbound("היי")
        chat.model.queue.append(SpendLimitReached("x"))
        report = await turn(chat)
        assert report.deferred_seconds is None
    assert endings(chat) == ["budget_exhausted"] * 2 and handoffs(chat) == []


# --- criterion 2: over an hour --------------------------------------------------------


async def test_down_for_over_an_hour_the_chat_waits_for_a_person_once(
    chat: Chat,
) -> None:
    chat.inbound("אפשר תור?")
    waits: list[float] = []
    for _ in range(30):
        chat.model.queue.append(down())
        report = await turn(chat)
        if report.deferred_seconds is None:
            break
        waits.append(report.deferred_seconds)
        age(chat, report.deferred_seconds + 0.5)

    assert 3600 <= sum(waits) + len(waits) * 0.5 <= 3600 + 530
    assert handoffs(chat) == ["receptionist_failed"]
    assert chat.bodies() == [HOLDING, TEAM]
    assert endings(chat)[-1] == "model_overloaded"  # taken: no job comes for it
    # She stays silent there until the chat is given back.
    asked = chat.asked()
    chat.inbound("מישהו?")
    await turn(chat)
    assert chat.asked() == asked and chat.bodies() == [HOLDING, TEAM]
    assert handoffs(chat) == ["receptionist_failed"]
    assert chat.table(
        "select count(*) from public.audit_events where business_id = "
        f"'{chat.business}' and action = 'handoff.requested'"
    ) == ["1"]


# --- criterion 3: only when safe ------------------------------------------------------


LEAVE_A_MESSAGE = ToolCall(
    id="toolu_m",
    name="take_message",
    input={"name": "רוני", "phone": "0501234567", "message": "תגידו לדנה שאאחר"},
)


async def test_a_turn_that_wrote_and_then_failed_is_never_tried_again(
    chat: Chat,
) -> None:
    chat.inbound("תגידו לדנה שאאחר, 0501234567")
    chat.model.queue += [
        asking(LEAVE_A_MESSAGE),
        down(),
    ]
    report = await turn(chat)

    assert report.deferred_seconds is None
    assert chat.number("select count(*) from public.messages_taken") == 1
    assert handoffs(chat) == ["receptionist_failed"] and chat.bodies() == [TEAM]
    asked = chat.asked()
    age(chat, 600)
    await turn(chat)
    assert chat.asked() == asked
    assert chat.number("select count(*) from public.messages_taken") == 1


async def test_a_writing_call_cut_by_the_deadline_is_a_write_that_may_have_happened(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No row says what a call cut in the middle did: a person, never a second try."""
    from aibos_api.modules.receptionist import loop

    async def hangs(*args: Any, **kwargs: Any) -> Any:
        raise TimeoutError

    monkeypatch.setattr(loop, "execute", hangs)
    chat.inbound("אני רוצה לדבר עם מישהו")
    chat.model.queue += [
        asking(
            ToolCall(
                id="toolu_h",
                name="handoff_to_human",
                input={"reason": "customer_requested", "summary": "ביקשה אדם"},
            )
        ),
        ProviderTimeout("x"),
    ]
    await turn(chat)

    assert endings(chat) == ["model_timeout"]
    assert handoffs(chat) == ["receptionist_failed"]


# --- criterion 5: no retry when blocked, paused or capped -----------------------------


async def test_blocked_while_the_model_worked_no_retry(chat: Chat) -> None:
    chat.inbound("היי")
    chat.model.queue.append(down())
    chat.model.hold = True
    running = asyncio.create_task(turn(chat))
    await chat.model.entered.wait()
    chat.table(
        "insert into public.contact_blocks (business_id, contact_id, blocked_by) "
        f"values ('{chat.business}', '{chat.contact}', '{chat.user}')"
    )
    chat.model.hold = False
    chat.model.release.set()
    report = await running

    assert report.deferred_seconds is None
    assert endings(chat) == ["model_overloaded"] and handoffs(chat) == []


async def test_taken_over_while_she_waits_the_next_try_is_silent(chat: Chat) -> None:
    chat.inbound("היי")
    await fails(chat, 1)
    (conversation,) = chat.chats()
    chat.table(
        "insert into public.handoffs (business_id, conversation_id, reason, summary) "
        f"values ('{chat.business}', '{conversation}', 'owner_took_over', 'נלקחה')"
    )
    asked = chat.asked()

    report = await turn(chat)

    assert chat.asked() == asked and report.deferred_seconds is None
    assert chat.bodies() == [HOLDING] and endings(chat)[-1] == "paused"


async def test_over_the_cap_the_next_try_asks_no_model(chat: Chat) -> None:
    chat.inbound("היי")
    await fails(chat, 1)
    asked = chat.asked()

    await turn(chat, limits=replace(LIMITS, business_cap_usd=Decimal(0)))

    assert chat.asked() == asked
    assert chat.bodies() == [HOLDING, TEAM]
    assert endings(chat)[-1] == "budget_exhausted"
    assert handoffs(chat) == ["receptionist_failed"]


# --- the attempts count toward no limit -----------------------------------------------


async def test_attempts_count_toward_no_limit_of_the_customer_or_the_chat(
    chat: Chat,
) -> None:
    tight = replace(
        LIMITS,
        turns_per_window=1,
        replies_per_day=1,
        parts_per_day=4,
        reply_max_parts=4,
        duplicate_min_chars=1,
        duplicate_repeats=1,
    )
    chat.inbound("כמה עולה תספורת אישה אצלכם?")
    for _ in range(4):
        chat.model.queue.append(down())
        report = await turn(chat, limits=tight)
        assert chat.model.queue == []
        age(chat, (report.deferred_seconds or 0) + 0.5)
    chat.model.queue.append(said("120"))
    await turn(chat, limits=tight)

    assert chat.bodies() == [HOLDING, "120"]


async def test_attempts_are_not_turns_of_the_chat(chat: Chat) -> None:
    chat.inbound("היי")
    chat.model.queue.append(said("כן"))
    await turn(chat)
    chat.inbound("ועוד")
    await fails(chat, 3)
    # Fill the chat to one under its 40 real turns: the retries do not take a place.
    (conversation,) = chat.chats()
    for number in range(5, 5 + MAX_TURNS - 2):
        chat.table(
            "insert into public.conversation_events (business_id, conversation_id, "
            "seq, turn, kind, payload, message_key) values "
            f"('{chat.business}', '{conversation}', {number * 10}, {number}, "
            "'customer_message', '{\"text\": \"x\"}'::jsonb, gen_random_uuid())"
        )
        chat.table(
            "insert into public.conversation_events (business_id, conversation_id, "
            "seq, turn, kind, payload) values "
            f"('{chat.business}', '{conversation}', {number * 10 + 1}, {number}, "
            "'turn_failed', '{\"code\": \"interrupted\"}'::jsonb)"
        )
    chat.model.queue.append(said("הנה"))

    await turn(chat)

    assert len(chat.chats()) == 1 and chat.bodies()[-1] == "הנה"


async def test_without_the_retry_policy_a_fault_is_as_before(chat: Chat) -> None:
    """A run that passes no policy (the eval script, a test) never waits an hour."""
    chat.inbound("היי")
    chat.model.queue.append(down())
    report = await chat.run()
    assert report.deferred_seconds is None
    assert endings(chat) == ["model_overloaded"]
    assert chat.bodies() == [texts.FAILURE["he"]]


async def test_the_owner_reads_one_answered_turn_not_the_tries(
    chat: Chat, api_engine: AsyncEngine, auth_users: AuthUsers, throwaway: Target
) -> None:
    api = Api(chat, api_engine, auth_users, throwaway)
    chat.now = datetime.now(UTC)
    chat.inbound("כמה עולה תספורת?")
    await fails(chat, 2)
    (chat_id,) = chat.chats()

    waiting = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    # what waits for its next try is one failed turn, and no failure of the chat
    assert [t["state"] for t in waiting["turns"]] == ["failed"]
    assert waiting["turns"][0]["greeting"] == chat.greeting
    (row,) = (await rows_of(api))["rows"]
    assert row["counts"]["failed_turns"] == 0
    assert (row["outcome"], waiting["outcome"]) == ("failed", "failed")

    chat.model.queue.append(said("120 שקלים"))
    age(chat, 600)
    await turn(chat)

    answered = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    assert [t["state"] for t in answered["turns"]] == ["replied"]
    assert answered["turns"][0]["customer_text"] == "כמה עולה תספורת?"
    assert answered["turns"][0]["greeting"] == chat.greeting
    (row,) = (await rows_of(api))["rows"]
    assert row["counts"]["failed_turns"] == 0
    assert (row["outcome"], answered["outcome"]) == ("answered", "answered")


# --- a try that ends in anything but an answer asks a person --------------------------


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (InvalidOutput("x"), "model_invalid_output"),
        (SpendLimitReached("x"), "budget_exhausted"),
    ],
)
async def test_a_try_that_fails_another_way_asks_a_person(
    chat: Chat, error: BaseException, code: str
) -> None:
    chat.inbound("כמה עולה תספורת?")
    await fails(chat, 1)
    chat.model.queue.append(error)

    report = await turn(chat)

    assert report.deferred_seconds is None
    assert endings(chat) == ["model_overloaded retry", code]
    assert handoffs(chat) == ["receptionist_failed"]
    assert chat.bodies() == [HOLDING, TEAM]


async def test_a_platform_cap_reached_while_she_waits_asks_a_person(
    chat: Chat,
) -> None:
    async def reached() -> bool:
        return True

    chat.inbound(kind="audio", handled="fixed_reply")
    chat.inbound("היי")
    await fails(chat, 1)

    await turn(
        chat,
        limits=replace(LIMITS, business_cap_usd=Decimal(0)),
        platform_reached=reached,
    )

    assert handoffs(chat) == ["receptionist_failed"]
    assert chat.bodies()[-1] == TEAM


async def test_a_message_that_passes_a_day_while_being_tried_asks_a_person(
    chat: Chat,
) -> None:
    chat.inbound("אפשר תור?")
    await fails(chat, 1)
    chat.now += timedelta(hours=25)
    age(chat, 600)
    asked = chat.asked()

    await turn(chat)

    assert chat.asked() == asked
    assert handoffs(chat) == ["receptionist_failed"]
    assert chat.bodies() == [HOLDING]  # the window is closed: nothing can be sent


@pytest.mark.parametrize(
    "error", [InvalidOutput("x"), RequestRejected("x"), SpendLimitReached("x")]
)
async def test_a_turn_that_wrote_and_failed_any_way_asks_a_person_at_once(
    chat: Chat, error: BaseException
) -> None:
    chat.inbound("תגידו לדנה שאאחר, 0501234567")
    chat.model.queue += [asking(LEAVE_A_MESSAGE), error]

    await turn(chat)

    assert chat.number("select count(*) from public.messages_taken") == 1
    assert handoffs(chat) == ["receptionist_failed"]
    assert chat.bodies() == [TEAM]


# --- a write the deadline cut, and a booking nobody knows the end of ------------------


async def test_a_booking_the_real_deadline_cut_is_never_tried_again(
    chat: Chat,
) -> None:
    """The calendar answers after the turn's deadline. The write goes on behind it, so
    at the turn's end there is no row that shows it."""
    chat.inbound("אפשר תספורת אישה ביום שלישי בעשר?")
    chat.model.queue.append(with_buttons(read_back_of(10)))
    await turn(chat)
    age(chat, 60)
    calendar = chat.calendar
    assert isinstance(calendar, FakeCalendar)
    done = asyncio.Event()

    async def slow(operation: str) -> None:
        if operation == "create_event":
            await asyncio.sleep(3.0)
            done.set()

    calendar.before_call = slow
    chat.inbound("כן")
    chat.model.queue.append(asking(booking()))

    report = await turn(chat, turn_deadline_seconds=1.5)

    assert report.deferred_seconds is None
    assert endings(chat)[-1] == "turn_timeout"
    assert handoffs(chat) == ["receptionist_failed"]
    # the write finishes behind the turn: one booking, and no second try makes another
    await done.wait()
    for _ in range(100):
        if chat.number("select count(*) from public.bookings") == 1:
            break
        await asyncio.sleep(0.05)
    assert chat.number("select count(*) from public.bookings") == 1


async def test_a_booking_with_an_unknown_result_then_a_fault_is_never_tried_again(
    chat: Chat,
) -> None:
    chat.inbound("אפשר תספורת אישה ביום שלישי בעשר?")
    chat.model.queue.append(with_buttons(read_back_of(10)))
    await turn(chat)
    age(chat, 60)
    calendar = chat.calendar
    assert isinstance(calendar, FakeCalendar)
    calendar.fail("create_event", CalendarCode.TIMEOUT, after_effect=True)

    async def the_read_back_fails_too(operation: str) -> None:
        if operation == "get_event" and "create_event" in calendar.calls:
            raise CalendarError(CalendarCode.TIMEOUT)

    calendar.before_call = the_read_back_fails_too
    chat.inbound("כן")
    chat.model.queue += [asking(booking()), down()]

    report = await turn(chat)

    assert report.deferred_seconds is None
    assert chat.table(
        "select error_code from public.tool_invocations where business_id = "
        f"'{chat.business}'"
    ) == ["booking_unconfirmed"]
    assert handoffs(chat) == ["receptionist_failed"] and chat.bodies()[-1] == TEAM


async def test_taken_over_while_the_model_works_no_retry_and_no_second_handoff(
    chat: Chat,
) -> None:
    chat.inbound("היי")
    chat.model.queue.append(down())
    chat.model.hold = True
    running = asyncio.create_task(turn(chat))
    await chat.model.entered.wait()
    (conversation,) = chat.chats()
    chat.table(
        "insert into public.handoffs (business_id, conversation_id, reason, summary) "
        f"values ('{chat.business}', '{conversation}', 'owner_took_over', 'נלקחה')"
    )
    chat.model.hold = False
    chat.model.release.set()

    report = await running

    assert report.deferred_seconds is None
    assert handoffs(chat) == ["owner_took_over"]
    assert HOLDING not in chat.bodies()


async def test_the_window_closing_while_she_works_on_a_try_asks_a_person(
    chat: Chat,
) -> None:
    chat.inbound("אפשר תור?")
    await fails(chat, 1)
    chat.model.queue.append(said("כן, אפשר"))
    chat.model.entered.clear()
    chat.model.hold = True
    running = asyncio.create_task(turn(chat))
    await chat.model.entered.wait()
    chat.now += timedelta(hours=25)
    chat.model.hold = False
    chat.model.release.set()
    await running

    assert chat.bodies() == [HOLDING]
    assert handoffs(chat) == ["receptionist_failed"]

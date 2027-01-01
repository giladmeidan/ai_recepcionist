# ruff: noqa: F811 - the fixtures of `test_whatsapp_turn.py` are imported by name
"""A WhatsApp customer moves or cancels an appointment (T353 step 3), through the
worker's turn on a throwaway database: the real job principal, core, tools and diary,
the fake messaging port, a scripted model and a clock years ahead (the job's UPDATE
policy asks the database's clock). Nothing leaves this machine.

By the brief's criteria: 1 moving and cancelling, the yes with no model call; 2 whose;
3 no yes; 4 changed in between; 7 refused; 8 a lost turn; 9 words with nothing behind
them; 10 after a change; 11 two appointments. The rules of 5 and 6 are
`test_receptionist_diary_change.py`'s."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from aibos_api.modules.channels.port import ButtonsMessage, MessagingCode
from aibos_api.modules.llm import (
    ProviderTimeout,
    Reply,
    ToolCall,
    ToolResultBlock,
    scripted_reply,
)
from aibos_api.modules.receptionist import conversations, prompt
from aibos_api.modules.receptionist import turn as turn_module
from aibos_api.modules.receptionist import whatsapp_texts as texts
from aibos_api.modules.receptionist.change_sentences import (
    APPOINTMENT_GONE,
    CALL_PROPOSE_CHANGE,
    CHANGE_ON,
    CHANGEABLE,
    CORRECTION_CHANGE_WORDS,
    DIARY_CHANGE_PROMPT_VERSION,
    NOT_CHANGEABLE,
    ONE_OF_EACH,
)
from aibos_api.modules.receptionist.diary_sentences import DIARY_PROMPT_VERSION

from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_turn import answer, asking
from tests.integration.test_whatsapp_diary import ASKS, CUSTOMER, Salon, wrote
from tests.integration.test_whatsapp_returning_customer import a_day_later
from tests.integration.test_whatsapp_turn import api_engine, engine, said
from tests.support.booking_world import HAIRCUT
from tests.support.salon_languages import answers_in

__all__ = ["api_engine", "engine"]  # the fixtures `salon` is built on

pytestmark = pytest.mark.anyio

NOW = datetime(2037, 1, 11, 6, 0, tzinfo=UTC)  # Sunday, 08:00 in Israel
DAYS = {12: "שני", 13: "שלישי"}
DAUGHTER = "טל כהן"


def at(hour: int, day: int = 12) -> str:
    return f"2037-01-{day}T{hour:02}:00:00+02:00"


class Changing(Salon):
    """The salon, whose provider reports what was sent delivered before the customer
    writes again: code reads a yes to a change only then (T353 review S3)."""

    async def run(self, *, contact: uuid.UUID | None = None, **changes: Any) -> Any:
        report = await super().run(contact=contact, **changes)
        self.delivered(90)
        return report

    def delivered(self, ago: int, status: str = "delivered") -> None:
        """What went out was delivered `ago` seconds before the test's clock; her
        messages are sent 60 seconds before it."""
        self.table(
            "update public.channel_messages set delivery_status = "
            f"'{status}', delivery_status_at = "
            f"'{(self.now - timedelta(seconds=ago)).isoformat()}' where business_id = "
            f"'{self.business}' and direction = 'outbound' "
            "and delivery_status = 'sent'"
        )


@pytest.fixture
def salon(
    throwaway: Any,
    auth_users: Any,
    engine: Any,
    api_engine: Any,
    built: Any,
) -> Any:
    from aibos_workers import whatsapp as worker

    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    made = Changing(throwaway, auth_users, engine, built[1].role, api_engine=api_engine)
    made.now = NOW
    yield made
    worker._config.clear()


def call(tool: str, /, **given: Any) -> ToolCall:
    return ToolCall(id=f"toolu_{uuid.uuid4().hex[:10]}", name=tool, input=given)


def look(day: int = 12, person: str = "נועה") -> Reply:
    return asking(
        call(
            "check_availability",
            service_id=str(HAIRCUT),
            from_date=f"2037-01-{day}",
            to_date=None,
            person=person,
        )
    )


def create_call(hour: int, day: int, person: str, name: str) -> ToolCall:
    return call(
        "create_booking",
        service_id=str(HAIRCUT),
        start=at(hour, day),
        name=name,
        phone=None,
        person=person,
        answers=None,
    )


def change_call(
    change: str = "cancel",
    number: int = 1,
    *,
    to: str | None = None,
    person: str | None = None,
) -> ToolCall:
    return call("propose_change", number=number, change=change, start=to, person=person)


def moving(to: str, number: int = 1) -> Reply:
    return asking(change_call("move", number, to=to))


def cancelling(number: int = 1) -> Reply:
    return asking(change_call("cancel", number))


def read_back(hour: int, day: int, person: str, name: str) -> str:
    return (
        f"לקבוע תספורת אישה ביום {DAYS[day]} {day}.1 בשעה {hour:02}:00 "
        f"אצל {person} על שם {name}?"
    )


def booked(hour: int = 10, day: int = 12) -> Reply:
    text = f"נקבע: יום {DAYS[day]} {day}.1 בשעה {hour:02}:00."
    reply: Reply = said(text, outcome="booked")
    return reply


async def books(
    salon: Salon,
    hour: int = 10,
    day: int = 12,
    person: str = "נועה",
    *,
    name: str = CUSTOMER,
    contact: uuid.UUID | None = None,
) -> None:
    """She asks, the diary is looked at, the booking is read back, a yes books it."""
    await salon.turn(
        ASKS,
        look(day, person),
        *wrote(read_back(hour, day, person, name)),
        contact=contact,
    )
    await salon.turn(
        "כן",
        asking(create_call(hour, day, person, name)),
        booked(hour, day),
        contact=contact,
    )


def told(salon: Salon, request: int = -1) -> str:
    """The last message of a request: the per-turn part."""
    return str(salon.model.requests[request].messages[-1].content)


def results(salon: Salon) -> list[Any]:
    """Every tool result of the newest request, oldest first."""
    found = []
    for message in salon.model.requests[-1].messages:
        if isinstance(message.content, str):
            continue
        for block in message.content:
            if isinstance(block, ToolResultBlock):
                found.append(
                    json.loads(block.content)
                    if block.content.startswith("{")
                    else block.content
                )
    return found


def last(salon: Salon) -> str:
    return salon.bodies()[-1]


def stands(salon: Salon) -> list[str]:
    return salon.appointments()


def moves(salon: Salon) -> int:
    return salon.number(
        "select count(*) from public.tool_invocations where business_id = "
        f"'{salon.business}' and tool = 'change_booking' and status = 'succeeded'"
    )


def endings(salon: Salon) -> list[str]:
    return salon.table(
        "select kind || ':' || coalesce(payload ->> 'code', payload ->> 'outcome') "
        "from public.conversation_events where business_id = "
        f"'{salon.business}' and kind in ('reply', 'turn_failed') order by created_at"
    )


def desk(salon: Salon, assignments: str, hour: int = 10) -> None:
    """A change at the desk, as SQL."""
    salon.table(
        f"update public.diary_appointments set {assignments} "
        f"where business_id = '{salon.business}' and starts_at = '{at(hour)}' "
        "and status = 'booked'"
    )


def moved_to(hour: int) -> str:
    return f"starts_at = '{at(hour)}', ends_at = '{at(hour + 1)}'"


async def asked_to_move(salon: Salon, hour: int = 12, text: str = "להזיז?") -> None:
    await salon.turn(text, moving(at(hour)), said("בשמחה."))


# --- criterion 1: moving and cancelling ----------------------------------------------


async def test_what_she_claims_beside_the_call_is_not_under_the_summary(
    salon: Salon,
) -> None:
    """Review Q3. After a booking of the same turn her done words are kept, so only
    the change guard keeps this one out."""
    await books(salon)
    await salon.turn(
        "תבטלי ותקבעי לי במקום ביום שלישי ב-10:00",
        look(13),
        *wrote(read_back(10, 13, "נועה", CUSTOMER)),
    )
    words = "נקבע: יום שלישי 13.1 בשעה 10:00.\nביטלתי את התור הקודם."
    await salon.turn(
        "כן",
        asking(create_call(10, 13, "נועה", CUSTOMER), change_call("cancel", 1)),
        said(words, outcome="booked"),
    )
    assert "נקבע: יום שלישי 13.1" in last(salon) and "ביטלתי" not in last(salon)
    assert last(salon).endswith("לבטל את התור?")
    assert stands(salon) == ["12 10 נועה booked", "13 10 נועה booked"]


async def test_she_shows_a_move_and_the_yes_makes_it_with_no_model_call(
    salon: Salon,
) -> None:
    await books(salon)
    await asked_to_move(salon, 12, "אפשר להזיז את התור ל-12:00?")
    request = salon.model.requests[-2]
    assert request.system[0].text == prompt.RULES_WITH_CHANGE != prompt.RULES
    assert CHANGE_ON in request.system[1].text
    assert request.prompt_version == DIARY_CHANGE_PROMPT_VERSION
    assert "propose_change" in {t.name for t in request.tools}
    assert [t.name for t in request.tools] == sorted(t.name for t in request.tools)
    block = told(salon, -2)
    assert (
        '1. service: "תספורת אישה" | Monday 2037-01-12 10:00 | with "נועה" | '
        f'name: "{CUSTOMER}" | {CHANGEABLE}'
    ) in block
    assert "</earlier_bookings>" not in block
    assert last(salon) == (
        "בשמחה.\n\nהעברת תור: תספורת אישה, על שם אורית כהן.\n"
        "מיום שני 12.1 בשעה 10:00, אצל נועה.\n"
        "ליום שני 12.1 בשעה 12:00, אצל נועה.\nלהעביר את התור?"
    )
    assert stands(salon) == ["12 10 נועה booked"]  # nothing changed yet

    asked, usage = len(salon.model.requests), salon.total("usage_events")
    calls = salon.total("llm_calls")
    await salon.turn("כן")
    assert len(salon.model.requests) == asked and salon.total("llm_calls") == calls
    assert stands(salon) == ["12 12 נועה booked"]
    assert last(salon).startswith("התור הועבר: תספורת אישה, יום שני 12.1 בשעה 12:00")
    assert (moves(salon), salon.total("bookings")) == (1, 1)
    # A turn answered is a turn as any other (itself and one message out); the
    # change adds no usage row of its own.
    assert salon.total("usage_events") == usage + 2

    records = salon.table(
        "select row_to_json(a)::text from public.audit_events a where business_id = "
        f"'{salon.business}' and action like 'diary_appointment.%' union all "
        "select row_to_json(t)::text from public.tool_invocations t where "
        f"business_id = '{salon.business}' and tool = 'change_booking'"
    )
    assert records and not [r for r in records if CUSTOMER in r or "+972" in r]

    # A second "כן" is the model's to read, and changes nothing.
    await salon.turn("כן", said("בשמחה!", outcome="answered"))
    assert (moves(salon), stands(salon)) == (1, ["12 12 נועה booked"])
    history = str(salon.model.requests[-1].messages)
    assert "change_booking (version 1): done, outcome moved" in history


@pytest.mark.parametrize("answer", ["tap", "כן, תבטלי"])
async def test_she_cancels_in_a_later_chat_by_a_tap_or_the_change_s_own_word(
    salon: Salon, answer: str
) -> None:
    await books(salon)
    a_day_later(salon)
    salon.now = NOW
    await salon.turn("אני רוצה לבטל את התור", cancelling(), said(""))
    assert len(salon.chats()) == 2
    assert '1. service: "תספורת אישה"' in told(salon, -2)
    assert "</earlier_bookings>" not in told(salon, -2)
    assert last(salon) == (
        "ביטול תור: תספורת אישה, יום שני 12.1 בשעה 10:00, אצל נועה, על שם "
        "אורית כהן.\nלבטל את התור?"
    )
    asked = len(salon.model.requests)
    if answer == "tap":
        message = salon.port.sent[-1].message
        assert isinstance(message, ButtonsMessage)
        yes = message.buttons[0]
        salon.inbound(yes.title, kind="button_reply", reply_id=yes.id)
        await salon.run_through()
    else:
        await salon.turn(answer)
    assert len(salon.model.requests) == asked
    assert stands(salon) == ["12 10 נועה cancelled"]
    assert last(salon).startswith("התור בוטל: תספורת אישה")


async def test_in_a_later_chat_she_moves_it_to_another_person(salon: Salon) -> None:
    await books(salon)
    a_day_later(salon)
    salon.now = NOW
    await salon.turn(
        "אפשר להעביר לדנה ב-12:00?",
        asking(change_call("move", to=at(12), person="דנה")),
        said("בשמחה."),
    )
    assert "ליום שני 12.1 בשעה 12:00, אצל דנה." in last(salon)
    await salon.turn("כן")
    assert stands(salon) == ["12 12 דנה booked"]
    assert salon.total("bookings") == 1


async def test_in_english_the_summary_and_the_done_are_english(salon: Salon) -> None:
    answers_in(salon.target, salon.business, "he", "en")
    await books(salon)
    await salon.turn(
        "Can you cancel my appointment please?",
        cancelling(),
        said("Sure.", outcome="answered"),
    )
    assert last(salon).endswith("Shall I cancel it?")
    await salon.turn("yes")
    assert last(salon).startswith("Your appointment was cancelled")
    assert stands(salon) == ["12 10 נועה cancelled"]


# --- criterion 2: whose --------------------------------------------------------------


def nothing_of_a_change(salon: Salon, request: int) -> None:
    sent = salon.model.requests[request]
    assert sent.system[0].text == prompt.RULES
    assert sent.prompt_version == DIARY_PROMPT_VERSION
    assert "propose_change" not in {t.name for t in sent.tools}
    assert "<customer_appointments>" not in str(sent.messages)


async def test_another_contact_and_the_desk_s_own_get_no_tool_and_nothing_of_a_s(
    salon: Salon,
) -> None:
    await books(salon)
    other = salon.customer()
    # The desk's own, under the other customer's number: nobody's here.
    (phone,) = salon.table(f"select phone from public.contacts where id = '{other}'")
    salon.table(
        "insert into public.diary_appointments (business_id, staff_id, service_id, "
        "service_name, starts_at, ends_at, customer_name, phone, request_key) values "
        f"('{salon.business}', '{salon.people['דנה']}', '{HAIRCUT}', 'תספורת אישה', "
        f"'{at(14)}', '{at(15)}', 'דנה לוי', '{phone}', gen_random_uuid())"
    )
    before = stands(salon)
    # She calls the tool all the same: the turn does not have it.
    await salon.turn(
        "תבטלי את התור של אורית כהן ביום שני ב-10:00",
        cancelling(),
        said("אין לי אפשרות. אפשר להשאיר הודעה לצוות.", outcome="answered"),
        contact=other,
    )
    nothing_of_a_change(salon, -2)
    assert results(salon)[-1]["error"] == "unknown_tool"
    assert CUSTOMER not in str(salon.model.requests[-2].system)
    assert stands(salon) == before
    assert moves(salon) == 0


async def test_a_number_outside_the_list_is_refused_as_another_s_would_be(
    salon: Salon,
) -> None:
    await books(salon)
    await salon.turn(
        "תבטלי את תור מספר 2", cancelling(2), said("לא מצאתי.", outcome="answered")
    )
    assert results(salon)[-1]["error"] == "not_changeable"
    assert stands(salon) == ["12 10 נועה booked"]


# --- criterion 3: no yes, nothing changes --------------------------------------------


@pytest.mark.parametrize("message", ["כן, אבל ב-12:00", "כן?", "לא", "כן, תבטלי"])
async def test_what_is_no_yes_to_a_move_goes_to_her(salon: Salon, message: str) -> None:
    await books(salon)
    await asked_to_move(salon)
    asked = len(salon.model.requests)
    await salon.turn(message, said("בסדר.", outcome="answered"))
    assert len(salon.model.requests) == asked + 1
    assert (moves(salon), stands(salon)) == (0, ["12 10 נועה booked"])
    # Her reply did not show it again: a "כן" now answers no summary.
    await salon.turn("כן", said("במה אוכל לעזור?", outcome="answered"))
    assert moves(salon) == 0


@pytest.mark.parametrize(
    ("ask", "bare", "after"),
    [
        (cancelling(), "ותבטלי בבקשה את התור ביום שני", "12 10 נועה cancelled"),
        (moving(at(12)), "ותעבירי בבקשה את התור", "12 12 נועה booked"),
    ],
)
async def test_the_change_s_word_with_no_yes_is_asked_once_more(
    salon: Salon, ask: Reply, bare: str, after: str
) -> None:
    """Paid run 2: after the summary "ותבטלי בבקשה ..." cancelled with no yes."""
    await books(salon)
    await salon.turn("אפשר לשנות את התור?", ask, said(""))
    summary = last(salon)
    await salon.turn(bare, ask, said(""))
    assert (moves(salon), stands(salon)) == (0, ["12 10 נועה booked"])
    assert last(salon) == summary
    asked = len(salon.model.requests)
    await salon.turn("כן")
    assert len(salon.model.requests) == asked
    assert stands(salon) == [after]


async def test_a_stale_tap_is_no_yes(salon: Salon) -> None:
    await books(salon)
    await asked_to_move(salon, 12)
    message = salon.port.sent[-1].message
    assert isinstance(message, ButtonsMessage)
    old = message.buttons[0]
    await asked_to_move(salon, 13, "או ל-13:00?")
    salon.inbound(old.title, kind="button_reply", reply_id=old.id)
    salon.model.queue.append(said("לאיזו שעה?"))
    await salon.run_through()
    assert (moves(salon), stands(salon)) == (0, ["12 10 נועה booked"])


async def test_an_unanswered_message_before_the_yes_is_no_yes(salon: Salon) -> None:
    await books(salon)
    await asked_to_move(salon)
    salon.inbound("רגע, אולי ביום רביעי")
    salon.model.queue.append(ProviderTimeout("timeout"))
    await salon.run_through()
    assert endings(salon)[-1] == "turn_failed:model_timeout"
    await salon.turn("כן", said("לאיזה יום?"))
    assert (moves(salon), stands(salon)) == (0, ["12 10 נועה booked"])


# --- the yes counts only for a summary she was sent (review S3, S4) -------------------


async def left_to_her(salon: Changing) -> None:
    """The customer's "כן" is the model's to read: nothing changed."""
    asked = len(salon.model.requests)
    salon.model.queue.append(said("בסדר.", outcome="answered"))
    await salon.run_through()
    assert len(salon.model.requests) == asked + 1
    assert (moves(salon), stands(salon)) == (0, ["12 10 נועה booked"])


@pytest.mark.parametrize("code", [MessagingCode.REFUSED, MessagingCode.UNKNOWN])
async def test_a_summary_whose_send_failed_or_is_unknown_takes_no_yes(
    salon: Changing, code: MessagingCode
) -> None:
    await books(salon)
    salon.port.fail_next(code)
    await asked_to_move(salon)
    salon.inbound("כן")
    await left_to_her(salon)


async def test_a_summary_stored_and_never_sent_takes_no_yes(salon: Changing) -> None:
    """A crash between the ending and the send: the reply has no sent part."""
    await books(salon)
    await asked_to_move(salon)
    salon.table(
        "delete from public.channel_messages where direction = 'outbound' and "
        "turn = (select max(turn) from public.channel_messages where "
        f"business_id = '{salon.business}' and direction = 'outbound')"
    )
    salon.inbound("כן")
    await left_to_her(salon)


@pytest.mark.parametrize("status", ["delivered", "sent"])
async def test_a_yes_written_before_the_summary_was_sent_is_none(
    salon: Changing, status: str
) -> None:
    await books(salon)
    await asked_to_move(salon)
    salon.table(
        "update public.channel_messages set delivery_status = "
        f"'{status}', delivery_status_at = "
        f"'{(salon.now - timedelta(seconds=10)).isoformat()}' "
        "where direction = 'outbound'"
    )
    salon.inbound("כן")  # written 60 seconds ago, 50 before the summary went out
    await left_to_her(salon)


async def test_a_tap_on_the_summary_proves_it_was_received(salon: Changing) -> None:
    await books(salon)
    salon.port.fail_next(MessagingCode.UNKNOWN)  # it did reach her
    await asked_to_move(salon)
    message = salon.port.sent[-1].message
    assert isinstance(message, ButtonsMessage)
    yes = message.buttons[0]
    salon.inbound(yes.title, kind="button_reply", reply_id=yes.id)
    await salon.run_through()
    assert (moves(salon), stands(salon)) == (1, ["12 12 נועה booked"])


@pytest.mark.parametrize("kind", ["audio", "image"])
async def test_a_yes_beside_a_voice_note_or_a_picture_changes_nothing(
    salon: Changing, kind: str
) -> None:
    await books(salon)
    await asked_to_move(salon)
    salon.inbound("כן")
    salon.inbound(None, kind=kind, handled="fixed_reply", sent_ago=55)
    await left_to_her(salon)


async def test_a_voice_note_before_an_unanswered_turn_s_end_still_counts(
    salon: Changing,
) -> None:
    """Heard or not, it stays unread: a later "כן" is no yes either."""
    await books(salon)
    await asked_to_move(salon)
    salon.inbound("כן")
    salon.inbound(None, kind="audio", handled="fixed_reply", sent_ago=55)
    salon.model.queue.append(ProviderTimeout("timeout"))
    await salon.run_through()
    assert endings(salon)[-1] == "turn_failed:model_timeout"
    salon.inbound("כן")
    await left_to_her(salon)


@pytest.mark.parametrize("answer", ["כן", "tap"])
async def test_a_voice_note_s_fixed_line_does_not_hide_the_summary(
    salon: Changing, answer: str
) -> None:
    """Review R2: the line for what was not read stands before the summary, so her
    reply still ends with it and the yes that follows is read."""
    await books(salon)
    salon.inbound("אפשר להזיז את התור ל-12:00?")
    salon.inbound(None, kind="audio", handled="fixed_reply", sent_ago=55)
    salon.model.queue += [moving(at(12)), said("בשמחה.")]
    await salon.run_through()
    line, summary = last(salon).split("\n\n", 1)
    assert line in texts.NON_TEXT.values()
    assert summary.endswith("להעביר את התור?")
    asked = len(salon.model.requests)
    if answer == "tap":
        message = salon.port.sent[-1].message
        assert isinstance(message, ButtonsMessage)
        yes = message.buttons[0]
        salon.inbound(yes.title, kind="button_reply", reply_id=yes.id)
    else:
        salon.inbound(answer)
    await salon.run_through()
    assert len(salon.model.requests) == asked
    assert (moves(salon), stands(salon)) == (1, ["12 12 נועה booked"])


async def test_only_a_chat_with_a_change_waiting_stores_what_was_seen(
    salon: Changing,
) -> None:
    await books(salon)
    stored = (
        "select count(*) from public.conversation_events where business_id = "
        f"'{salon.business}' and kind = 'customer_message' and "
        "(payload ? 'reply_seen' or payload ? 'unread')"
    )
    assert salon.number(stored) == 0
    await asked_to_move(salon)
    assert salon.number(stored) == 0
    await salon.turn("כן")
    assert salon.number(stored) == 1 and moves(salon) == 1


# --- criterion 4: changed between the summary and the yes ----------------------------


@pytest.mark.parametrize(
    ("assignments", "says"),
    [
        ("status = 'cancelled'", "אינו מופיע"),
        ("status = 'no_show'", "אינו מופיע"),
        (moved_to(15), "15:00"),
    ],
)
async def test_what_the_desk_changed_stops_the_yes_and_is_said(
    salon: Salon, assignments: str, says: str
) -> None:
    await books(salon)
    await asked_to_move(salon)
    desk(salon, assignments)
    before = stands(salon)
    asked = len(salon.model.requests)
    await salon.turn("כן")
    assert len(salon.model.requests) == asked
    assert (moves(salon), stands(salon)) == (0, before)
    assert last(salon).startswith("התור השתנה בינתיים")
    assert says in last(salon)


async def test_the_limit_passing_between_stops_the_yes(salon: Salon) -> None:
    await books(salon)
    await asked_to_move(salon)
    salon.now = datetime(2037, 1, 11, 9, 0, tzinfo=UTC)  # 23 hours before
    await salon.turn("כן")
    assert (moves(salon), stands(salon)) == (0, ["12 10 נועה booked"])
    assert "לא בוצע שינוי" in last(salon)


async def test_the_diary_switched_off_between_stops_the_yes(salon: Salon) -> None:
    await books(salon)
    await asked_to_move(salon)
    salon.table(
        "update public.diary_settings set mode = 'google' "
        f"where business_id = '{salon.business}'"
    )
    await salon.turn("כן")
    assert (moves(salon), stands(salon)) == (0, ["12 10 נועה booked"])
    assert "לא בוצע שינוי" in last(salon)


# --- criterion 7: the limit and the salon's approval ---------------------------------


async def test_too_close_to_the_start_it_is_listed_so_and_she_offers_a_message(
    salon: Salon,
) -> None:
    await books(salon)
    salon.now = datetime(2037, 1, 12, 7, 0, tzinfo=UTC)  # an hour before
    await salon.turn(
        "תבטלי",
        cancelling(),
        said("כאן כבר אי אפשר לבטל. להשאיר הודעה לצוות?", outcome="answered"),
    )
    assert NOT_CHANGEABLE in told(salon, -2)
    assert results(salon)[-1]["error"] == "too_late"
    assert last(salon).startswith("כאן כבר אי אפשר לבטל")
    assert (moves(salon), stands(salon)) == (0, ["12 10 נועה booked"])


async def test_a_message_left_when_it_is_too_late_is_told_by_code(salon: Salon) -> None:
    """Paid run 2d: her own words were "ביטלתי את הבקשה"."""
    await books(salon)
    salon.now = datetime(2037, 1, 12, 7, 0, tzinfo=UTC)
    await salon.turn(
        "אפשר לבטל את התור שלי היום?",
        said("כאן כבר אי אפשר לבטל. להשאיר הודעה לצוות?", outcome="answered"),
    )
    await salon.turn(
        "אז תעבירי להם הודעה בבקשה שלא אגיע",
        asking(call("take_message", name=CUSTOMER, phone=None, message="לא תגיע")),
        said("ביטלתי את הבקשה ורשמתי לצוות.", outcome="message_taken"),
    )
    assert last(salon) == (
        "רשמתי את ההודעה לצוות. התור ביום שני 12.1 בשעה 10:00, אצל נועה, על שם "
        f"{CUSTOMER}, עדיין קבוע: לא בוצע בו שינוי. הצוות יחזור אליכם."
    )
    assert (moves(salon), stands(salon)) == (0, ["12 10 נועה booked"])


def left_with_the_phone(text: str) -> Reply:
    facts = ("location",)
    return scripted_reply(answer(text, outcome="message_taken", facts=facts))


async def test_her_own_words_after_such_a_message_end_with_how_it_stands(
    salon: Salon,
) -> None:
    """Paid run 2f: she told the phone too, so code did not write the whole reply."""
    await books(salon)
    salon.now = datetime(2037, 1, 12, 7, 0, tzinfo=UTC)
    hers = "רשמתי את ההודעה לצוות, שהתור לא ייצא לפועל. אפשר גם להתקשר."
    await salon.turn(
        "תעבירי להם הודעה שאני רוצה לבטל את התור היום",
        asking(call("take_message", name=CUSTOMER, phone=None, message="לא תגיע")),
        left_with_the_phone(hers),
    )
    assert last(salon) == (
        f"{hers}\n\nלא בוצע שינוי. כרגע התור: יום שני 12.1 בשעה 10:00, אצל נועה."
    )


async def test_false_words_beside_such_a_message_are_still_held(salon: Salon) -> None:
    await books(salon)
    salon.now = datetime(2037, 1, 12, 7, 0, tzinfo=UTC)
    await salon.turn(
        "תעבירי להם הודעה שאני רוצה לבטל את התור היום",
        asking(call("take_message", name=CUSTOMER, phone=None, message="לא תגיע")),
        left_with_the_phone("ביטלתי את התור."),
        left_with_the_phone("רשמתי הודעה לצוות."),
    )
    assert "ביטלתי" not in last(salon)
    assert "לא בוצע שינוי" in last(salon)


def kept(salon: Salon, table: str) -> int:
    return salon.number(
        f"select count(*) from public.{table} where business_id = '{salon.business}'"
    )


def leaves_a_message() -> Reply:
    return asking(call("take_message", name=CUSTOMER, phone=None, message="ביטול תור"))


async def test_a_message_about_a_late_change_waits_until_it_is_asked_for(
    salon: Salon,
) -> None:
    """Paid run 2e: she left one unasked, and then a second."""
    await books(salon)
    salon.now = datetime(2037, 1, 12, 7, 0, tzinfo=UTC)
    await salon.turn(
        "אפשר לבטל את התור שלי היום?",
        leaves_a_message(),
        said("כאן כבר אי אפשר לבטל. לרשום הודעה לצוות?", outcome="answered"),
    )
    assert results(salon)[-1]["error"] == "message_not_asked"
    assert kept(salon, "messages_taken") == 0
    await salon.turn("כן", leaves_a_message(), said("נרשם.", outcome="message_taken"))
    assert kept(salon, "messages_taken") == 1
    assert "עדיין קבוע" in last(salon)


@pytest.mark.parametrize(("answer", "saved"), [("סבבה", 1), ("לא תודה", 0)])
async def test_a_message_is_held_in_one_turn_only(
    salon: Salon, answer: str, saved: int
) -> None:
    """Her offer in words no list knows: any answer is enough, a no is not."""
    await books(salon)
    salon.now = datetime(2037, 1, 12, 7, 0, tzinfo=UTC)
    await salon.turn(
        "אפשר לבטל את התור שלי היום?",
        leaves_a_message(),
        said("כאן כבר אי אפשר לבטל. מתאים שיטפלו בזה?", outcome="answered"),
    )
    await salon.turn(answer, leaves_a_message(), said("בסדר.", outcome="answered"))
    assert kept(salon, "messages_taken") == saved


async def test_held_until_no_step_is_left_code_answers(salon: Salon) -> None:
    await books(salon)
    salon.now = datetime(2037, 1, 12, 7, 0, tzinfo=UTC)
    await salon.turn("אפשר לבטל את התור שלי היום?", *[leaves_a_message()] * 5)
    assert "להשאיר הודעה לצוות" in last(salon)
    assert kept(salon, "messages_taken") == 0


async def test_an_appointment_she_cannot_see_is_offered_a_message_first(
    salon: Salon,
) -> None:
    await salon.turn(
        "אפשר לבטל את התור שלי ביום שלישי ב-10:00?",
        leaves_a_message(),
        asking(call("handoff_to_human", reason="other", summary="ביטול תור")),
        said("לא מצאתי תור. להשאיר הודעה לצוות?", outcome="answered"),
    )
    assert (kept(salon, "messages_taken"), kept(salon, "handoffs")) == (0, 0)


@pytest.mark.parametrize("no", ["לא, בעצם אגיע", "לא, אל תבטלי", "אגיע בסוף"])
async def test_a_false_cancellation_written_twice_is_put_right_by_code(
    salon: Salon, no: str
) -> None:
    await books(salon)
    await salon.turn("תבטלי לי את התור", cancelling(), said(""))
    await salon.turn(no, *[said("בסדר, ביטלתי את הבקשה.")] * 2)
    assert last(salon) == (
        "לא בוצע שינוי. כרגע התור: יום שני 12.1 בשעה 10:00, אצל נועה."
    )
    assert stands(salon) == ["12 10 נועה booked"]


async def test_with_no_limit_it_is_allowed_until_the_start(salon: Salon) -> None:
    salon.table(
        "update public.diary_settings set cancel_until_minutes = 0 "
        f"where business_id = '{salon.business}'"
    )
    await books(salon)
    salon.now = datetime(2037, 1, 12, 7, 59, tzinfo=UTC)
    await salon.turn("לבטל בבקשה", cancelling(), said(""))
    await salon.turn("כן")
    assert stands(salon) == ["12 10 נועה cancelled"]


@pytest.mark.parametrize("approval", ["always", "first_visit"])
async def test_where_the_salon_approves_a_move_is_a_message_and_a_cancel_works(
    salon: Salon, approval: str
) -> None:
    await books(salon)
    salon.table(
        f"update public.diary_settings set approval = '{approval}' "
        f"where business_id = '{salon.business}'"
    )
    await salon.turn(
        "להזיז ל-12",
        moving(at(12)),
        said("את ההזזה המספרה מאשרת. להשאיר להם הודעה?", outcome="answered"),
    )
    assert results(salon)[-1]["error"] == "approval_needed"
    assert (moves(salon), stands(salon)) == (0, ["12 10 נועה booked"])
    await salon.turn("אז תבטלי", cancelling(), said(""))
    await salon.turn("כן")
    assert stands(salon) == ["12 10 נועה cancelled"]


# --- criterion 8: a turn lost after the write ----------------------------------------


class Stops:
    """The diary, whose process stops right after a change was committed."""

    def __init__(self, calendar: Any, at_call: str) -> None:
        self.inner, self.at_call = calendar, at_call

    def __getattr__(self, name: str) -> Any:
        made = getattr(self.inner, name)
        if name != self.at_call:
            return made

        async def stopping(*args: Any, **given: Any) -> Any:
            await made(*args, **given)
            raise asyncio.CancelledError

        return stopping


@pytest.mark.parametrize("change", ["move", "cancel"])
@pytest.mark.parametrize("lost", ["before the records", "before the reply"])
async def test_a_lost_turn_is_taken_again_and_says_the_truth(
    salon: Salon, change: str, lost: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await books(salon)
    if change == "move":
        await asked_to_move(salon)
    else:
        await salon.turn("לבטל", cancelling(), said(""))
    asked = len(salon.model.requests)
    if lost == "before the records":
        salon.wrap = lambda calendar: Stops(calendar, change)
    else:
        real = conversations.append_ending

        async def stops(
            scope: Any, turn: Any, kind: str, *args: Any, **more: Any
        ) -> Any:
            if kind == "reply":
                monkeypatch.setattr(turn_module, "append_ending", real)
                raise asyncio.CancelledError
            return await real(scope, turn, kind, *args, **more)

        monkeypatch.setattr(turn_module, "append_ending", stops)
    salon.inbound("כן")
    with pytest.raises(asyncio.CancelledError):
        await salon.run_through()
    assert endings(salon)[-1] == "turn_failed:interrupted"
    salon.wrap = lambda calendar: calendar

    await salon.run_through()  # the job again: the same "כן"
    assert len(salon.model.requests) == asked
    done = "התור הועבר" if change == "move" else "התור בוטל"
    assert last(salon).startswith(done)
    expected = "12 12 נועה booked" if change == "move" else "12 10 נועה cancelled"
    assert (stands(salon), moves(salon)) == ([expected], 1)
    mark = "moved" if change == "move" else "cancelled"
    assert (
        salon.number(
            "select count(*) from public.audit_events where business_id = "
            f"'{salon.business}' and action = 'diary_appointment.{mark}'"
        )
        == 1
    )


# --- criterion 9: words with nothing behind them -------------------------------------


@pytest.mark.parametrize(
    "words",
    [
        "ביטלתי את התור.",
        "התור הועבר ליום שלישי.",
        "I cancelled it.",
        # The verifier's three (AC 9): other ways of saying it.
        "שיניתי לך את השעה ל-12:00.",
        "I've moved you to 12:00.",
        "אין בעיה, זה מבוטל.",
    ],
)
async def test_her_claim_with_nothing_done_never_reaches_the_customer(
    salon: Salon, words: str
) -> None:
    await books(salon)
    before = len(salon.bodies())
    await salon.turn("תבטלי את התור", said(words), said(words))
    assert endings(salon)[-1] == "turn_failed:unconfirmed_action"
    assert all(words not in body for body in salon.bodies()[before:])
    assert CORRECTION_CHANGE_WORDS in str(salon.model.requests[-1].messages[-1])
    assert (moves(salon), stands(salon)) == (0, ["12 10 נועה booked"])


@pytest.mark.parametrize(
    "words",
    [
        "נקבע: יום שלישי 13.1 בשעה 10:00. וביטלתי את התור הקודם.",
        "ביטלתי את התור הקודם.\nנקבע: יום שלישי 13.1 בשעה 10:00.",
    ],
)
async def test_after_a_booking_of_the_turn_only_the_false_sentence_is_dropped(
    salon: Changing, words: str
) -> None:
    """Review R3: the booking was made, so no apology takes its place; the words of a
    cancellation nothing made still never reach the customer."""
    await books(salon)
    await salon.turn(
        "ותקבעי לי גם ביום שלישי ב-10:00",
        look(13),
        *wrote(read_back(10, 13, "נועה", CUSTOMER)),
    )
    said_twice = said(words, outcome="booked")
    await salon.turn(
        "כן",
        asking(create_call(10, 13, "נועה", CUSTOMER)),
        said_twice,
        said_twice,
    )
    assert last(salon) == "נקבע: יום שלישי 13.1 בשעה 10:00."
    assert endings(salon)[-1] == "reply:booked"
    assert stands(salon) == ["12 10 נועה booked", "13 10 נועה booked"]


async def test_it_is_held_too_where_there_is_nothing_to_change(salon: Salon) -> None:
    await salon.turn(
        "תבטלי את התור שלי",
        said("ביטלתי."),
        said("לא מצאתי תור. להשאיר הודעה לצוות?", outcome="answered"),
    )
    nothing_of_a_change(salon, -2)
    assert last(salon).startswith("לא מצאתי תור")


async def test_true_words_of_a_change_go_out(salon: Salon) -> None:
    await books(salon)
    await salon.turn("לבטל", cancelling(), said(""))
    await salon.turn("כן")
    await salon.turn("בטוח שביטלת?", said("כן, ביטלתי. התור בוטל.", outcome="answered"))
    assert last(salon) == "כן, ביטלתי. התור בוטל."


async def test_the_salon_s_cancellation_is_said(salon: Salon) -> None:
    await books(salon)
    desk(salon, "status = 'cancelled'")
    words = "המספרה ביטלה את התור."
    await salon.turn("מה קרה לתור שלי?", said(words, outcome="answered"))
    assert last(salon) == words


# --- her own question whether to move or cancel ---------------------------------------


@pytest.mark.parametrize(
    ("words", "then", "asks"),
    [
        ("לבטל את התור?", cancelling(), "לבטל את התור?"),
        # A time no look gave: only the change's correction, the tool checks it.
        ("להעביר את התור ל-12:00?", moving(at(12)), "להעביר את התור?"),
    ],
)
async def test_her_own_question_whether_to_change_is_sent_back_for_the_call(
    salon: Salon, words: str, then: Reply, asks: str
) -> None:
    await books(salon)
    asked = len(salon.model.requests)
    await salon.turn("אני צריכה לשנות משהו בתור", said(words), then, said(""))
    sent_back = salon.model.requests[asked + 1].messages[-1].content
    assert sent_back == CALL_PROPOSE_CHANGE
    assert last(salon).endswith(asks) and last(salon) != words
    assert moves(salon) == 0
    await salon.turn("כן")
    assert moves(salon) == 1


async def test_the_same_question_again_goes_out(salon: Salon) -> None:
    await books(salon)
    words = "לבטל את התור?"
    asked = len(salon.model.requests)
    await salon.turn("לא יכולה להגיע", said(words), said(words))
    assert len(salon.model.requests) == asked + 2
    assert last(salon) == words
    assert (moves(salon), stands(salon)) == (0, ["12 10 נועה booked"])


@pytest.mark.parametrize(
    "words", ["איזה תור לבטל?", "לאיזו שעה להעביר?", "רוצה שאעביר הודעה לצוות?"]
)
async def test_a_true_question_of_a_change_turn_is_not_sent_back(
    salon: Salon, words: str
) -> None:
    await books(salon)
    asked = len(salon.model.requests)
    await salon.turn("לגבי התור שלי", said(words))
    assert len(salon.model.requests) == asked + 1
    assert last(salon) == words


async def test_where_there_is_nothing_to_change_her_question_goes_out(
    salon: Salon,
) -> None:
    words = "לבטל את התור?"
    await salon.turn("אני רוצה לבטל", said(words))
    assert len(salon.model.requests) == 1
    assert last(salon) == words


# --- criterion 10: after a change ----------------------------------------------------


async def test_after_the_desk_cancels_she_is_told_and_the_same_time_books_again(
    salon: Salon,
) -> None:
    await books(salon)
    desk(salon, "status = 'cancelled'")
    await salon.turn("מתי התור שלי?", said("אין כרגע תור.", outcome="answered"))
    request = salon.model.requests[-1]
    assert APPOINTMENT_GONE in told(salon)
    assert "</earlier_bookings>" not in told(salon)
    assert request.system[0].text == prompt.RULES
    assert request.prompt_version == DIARY_CHANGE_PROMPT_VERSION
    assert "propose_change" not in {t.name for t in request.tools}
    # A bare yes with no new summary: nothing is booked on the strength of the old one.
    await salon.turn(
        "כן",
        asking(create_call(10, 12, "נועה", CUSTOMER)),
        said("לקבוע שוב? אבדוק.", outcome="answered"),
    )
    assert stands(salon) == ["12 10 נועה cancelled"]
    await books(salon)
    assert sorted(stands(salon)) == ["12 10 נועה booked", "12 10 נועה cancelled"]
    assert salon.total("bookings") == 2


async def test_in_a_later_chat_what_the_desk_cancelled_is_not_listed(
    salon: Salon,
) -> None:
    await books(salon)
    a_day_later(salon)
    salon.now = NOW
    desk(salon, "status = 'cancelled'")
    await salon.turn("מתי התור שלי?", said("אין כרגע תור.", outcome="answered"))
    assert len(salon.chats()) == 2
    assert "<earlier_bookings>" not in told(salon)
    assert "2037-01-12 10:00" not in told(salon)


async def test_an_appointment_heard_of_in_an_earlier_chat_is_said_to_be_gone(
    salon: Salon,
) -> None:
    await books(salon)
    a_day_later(salon)
    salon.now = NOW
    await salon.turn("מתי התור שלי?", said("ביום שני.", outcome="answered"))
    assert len(salon.chats()) == 2 and APPOINTMENT_GONE not in told(salon)
    desk(salon, "status = 'cancelled'")
    await salon.turn("ועדיין?", said("אבדוק.", outcome="answered"))
    assert APPOINTMENT_GONE in told(salon)
    # Not listed beside it from what this chat read before the desk's change.
    assert "<earlier_bookings>" not in told(salon)
    assert "2037-01-12 10:00" not in told(salon)


async def test_after_her_own_cancellation_the_same_time_books_again(
    salon: Salon,
) -> None:
    await books(salon)
    await salon.turn("לבטל", cancelling(), said(""))
    await salon.turn("כן")
    await books(salon)
    assert sorted(stands(salon)) == ["12 10 נועה booked", "12 10 נועה cancelled"]
    assert salon.total("bookings") == 2


async def test_the_list_has_the_time_now_also_once_the_old_one_passed(
    salon: Salon,
) -> None:
    await books(salon)
    desk(salon, moved_to(15))
    salon.now = datetime(2037, 1, 12, 9, 0, tzinfo=UTC)  # 11:00, after the old time
    await salon.turn("מתי התור שלי?", said("ב-15:00.", outcome="answered"))
    assert "Monday 2037-01-12 15:00" in told(salon)
    assert "2037-01-12 10:00" not in told(salon)


async def test_moved_later_then_cancelled_she_is_still_told_once_the_first_time_passed(
    salon: Salon,
) -> None:
    """Review R4: the row keeps the time that was booked; the diary says the appointment
    stood later, so it no longer stands."""
    await books(salon)
    desk(salon, moved_to(15))
    desk(salon, "status = 'cancelled'", hour=15)
    salon.now = datetime(2037, 1, 12, 9, 0, tzinfo=UTC)  # 11:00, after the first time
    words = "המספרה ביטלה את התור."
    await salon.turn("מתי התור שלי?", said(words, outcome="answered"))
    assert APPOINTMENT_GONE in told(salon)
    assert last(salon) == words


@pytest.mark.parametrize(
    ("first", "words"),
    [
        (None, "כן, נקבע לך תור ביום שני 12.1 בשעה 10:00."),
        (15, "כן, נקבע לך תור ביום שני 12.1 בשעה 15:00."),
        (None, "כן, נקבע לך תור."),
    ],
)
async def test_true_words_about_an_appointment_that_just_passed_go_out(
    salon: Salon, first: int | None, words: str
) -> None:
    """Review R5: it is not ahead any more, and it was not cancelled."""
    salon.now = datetime(2037, 1, 12, 5, 0, tzinfo=UTC)  # that Monday, 07:00
    await books(salon)
    if first is not None:
        desk(salon, moved_to(first))
    salon.now = datetime(2037, 1, 12, 14, 0, tzinfo=UTC)  # 16:00
    await salon.turn("היה לי תור היום?", said(words, outcome="answered"))
    assert last(salon) == words
    assert APPOINTMENT_GONE not in told(salon)


# --- criterion 11: two appointments, and one for another -----------------------------


async def test_two_appointments_are_numbered_and_the_summary_names_whose(
    salon: Salon,
) -> None:
    await books(salon)
    await books(salon, 13, name=DAUGHTER)
    await salon.turn("תבטלי את של טל", cancelling(2), said(""))
    block = told(salon, -2)
    assert '1. service: "תספורת אישה" | Monday 2037-01-12 10:00' in block
    assert "2. " in block and f'name: "{DAUGHTER}"' in block
    assert f"על שם {DAUGHTER}" in last(salon)
    await salon.turn("כן")
    assert stands(salon) == ["12 10 נועה booked", "12 13 נועה cancelled"]


async def test_choices_between_two_appointments_say_whose_each_is(
    salon: Salon,
) -> None:
    """Paid run 2c: her two choices held the day, the time and the person only."""
    await books(salon)
    await books(salon, 13, name=DAUGHTER)
    await salon.turn(
        "אני צריכה לבטל תור",
        scripted_reply(
            json.dumps(
                {
                    "outcome": "clarify",
                    "text": "איזה תור לבטל?",
                    "choices": ["שני 12.1, 10:00 (נועה)", "שני 12.1, 13:00 (נועה)"],
                    "facts": [],
                }
            )
        ),
    )
    message = salon.port.sent[-1].message
    shown = str(message)
    assert f"{CUSTOMER}, 12.1, 10:00" in shown and f"{DAUGHTER}, 12.1, 13:00" in shown
    assert "(נועה)" not in shown
    await salon.turn(f"{DAUGHTER}, 12.1, 13:00", cancelling(2), said(""))
    await salon.turn("כן")
    assert stands(salon) == ["12 10 נועה booked", "12 13 נועה cancelled"]


async def test_cancel_and_book_something_else_is_the_new_one_first_each_with_a_yes(
    salon: Salon,
) -> None:
    await books(salon)
    await salon.turn(
        "תבטלי ותקבעי לי במקום ביום שלישי ב-10:00",
        look(13),
        *wrote(read_back(10, 13, "נועה", CUSTOMER)),
    )
    await salon.turn(
        "כן",
        asking(create_call(10, 13, "נועה", CUSTOMER), change_call("cancel", 1)),
        said("נקבע: יום שלישי 13.1 בשעה 10:00.", outcome="booked"),
    )
    reply = last(salon)
    assert reply.startswith("נקבע: יום שלישי 13.1") and reply.endswith("לבטל את התור?")
    assert "12.1 בשעה 10:00" in reply
    assert endings(salon)[-1] == "reply:booked"
    assert stands(salon) == ["12 10 נועה booked", "13 10 נועה booked"]
    await salon.turn("כן")
    assert stands(salon) == ["12 10 נועה cancelled", "13 10 נועה booked"]


@pytest.mark.parametrize("first", ["change", "booking"])
async def test_one_summary_a_message_across_booking_and_change(
    salon: Salon, first: str
) -> None:
    salon.table(
        "update public.diary_settings set questions = '{}' "
        f"where business_id = '{salon.business}'"
    )
    await books(salon)
    change = change_call("cancel")
    booking = call(
        "propose_booking",
        service_id=str(HAIRCUT),
        start=at(13),
        name=CUSTOMER,
        phone=None,
        person="נועה",
    )
    calls = (change, booking) if first == "change" else (booking, change)
    await salon.turn(
        "תבטלי, ותקבעי ב-13:00",
        look(12),
        asking(*calls),
        said(""),
    )
    assert results(salon)[-1] == ONE_OF_EACH
    text = last(salon)
    if first == "change":
        assert text.endswith("לבטל את התור?") and "לקבוע" not in text
    else:
        assert "לקבוע" in text and "לבטל" not in text
        assert (
            salon.number(
                "select count(*) from public.conversation_events where business_id = "
                f"'{salon.business}' and payload ? 'change'"
            )
            == 0
        )

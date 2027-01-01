"""The receptionist books what the summary showed, on a calendar that knows no people
(T386, criteria 4 to 6): through the real turn, with a scripted model and the fake
calendar. THROWAWAY ONLY (`test_receptionist_booking.py`'s world)."""

import uuid
from typing import Any

import pytest
from aibos_api.modules.integrations.calendar_port import CalendarCode
from aibos_api.modules.llm import ProviderTimeout, ToolCall, scripted_reply
from aibos_api.modules.receptionist.booking_sentences import BOOKING_PROMPT_VERSION
from aibos_api.modules.receptionist.models import ChoicesPart, TurnView
from aibos_api.modules.tools.booking_summary import NOT_CHECKED_RULE

from tests.integration.test_receptionist_booking import (  # noqa: F401
    NAME,
    PHONE_WRITTEN,
    SUMMARY,
    TEN,
    World,
    booked,
    engine,
    last_result,
    propose,
    read_back,
    replying,
    said_in,
    sessions,
    shown,
    sums_up,
    throwaway,
    throwaway_db,
    world,
)
from tests.integration.test_receptionist_turn import answer, asking
from tests.support.booking_world import COLOUR, HAIRCUT, TUESDAY, at
from tests.support.salon_languages import answers_in

pytestmark = pytest.mark.anyio

ELEVEN = at(TUESDAY, 11).isoformat()
DETAILS = f"{NAME}, {PHONE_WRITTEN}"


def create(**changes: Any) -> ToolCall:
    """What she types again after the yes."""
    given = {
        "service_id": str(HAIRCUT),
        "start": TEN,
        "name": NAME,
        "phone": PHONE_WRITTEN,
    }
    return ToolCall(
        id=f"toolu_{uuid.uuid4().hex[:8]}",
        name="create_booking",
        input={**given, **changes},
    )


def rows(world: World) -> list[str]:  # noqa: F811
    return world.target.sql(
        "select b.service_name || '|' || b.customer_name || '|' || b.phone || '|' || "
        "to_char(b.starts_at at time zone 'Asia/Jerusalem', 'DD HH24:MI') "
        "from public.bookings b order by b.created_at"
    )


SHOWN = f"תספורת אישה|{NAME}|+972501234567|01 10:00"


def labels(turn: TurnView) -> list[str]:
    assert turn.reply is not None
    return [
        o.label
        for part in turn.reply.parts
        if isinstance(part, ChoicesPart)
        for o in part.options
    ]


# --- criterion 4: the summary is code's, and the yes to it books ----------------------


async def test_the_summary_is_code_s_text_and_a_yes_books_it(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    world.model.queue += sums_up(words="תודה. לקבוע לך בשלישי ב-10:00?")
    turn = await world.say(conversation, DETAILS)
    assert said_in(turn) == f"תודה.\n\n{SUMMARY}"  # her own question is left out
    assert labels(turn) == ["כן", "לא"]
    assert rows(world) == []
    world.model.queue += booked()
    done = await world.say(conversation, "כן")
    assert done.reply is not None and done.reply.outcome == "booked"
    assert rows(world) == [SHOWN]


async def test_in_english_too(world: World) -> None:  # noqa: F811
    answers_in(world.target, world.business, "he", "en")
    conversation = await world.start()
    world.model.queue += [
        asking(propose(name="Kate Lee")),
        replying("Thank you."),
    ]
    turn = await world.say(
        conversation, f"A haircut on Tuesday at 10 please. Kate Lee, {PHONE_WRITTEN}"
    )
    assert said_in(turn) == (
        "Thank you.\n\nYour appointment: תספורת אישה, Tuesday 1.6 at 10:00, under the "
        "name Kate Lee, phone 050-123-4567.\nShall I book it?"
    )
    assert labels(turn) == ["Yes", "No"]
    world.model.queue += [
        asking(create()),
        scripted_reply(answer("It is booked.", outcome="booked", facts=())),
    ]
    await world.say(conversation, "yes")
    assert rows(world) == [SHOWN.replace(NAME, "Kate Lee")]


async def test_the_summary_goes_out_when_the_model_fails_after_it(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    world.model.queue += [asking(propose()), ProviderTimeout("x")]
    turn = await world.say(conversation, DETAILS)
    assert said_in(turn) == SUMMARY


# --- criterion 5: the yes books what was shown, once, and nothing else does -----------


@pytest.mark.parametrize(
    "typed",
    [
        {"service_id": str(COLOUR)},
        {"name": "מישהי אחרת"},
        {"start": ELEVEN},
        {"phone": None},
        {"service_id": str(COLOUR), "name": "x", "start": ELEVEN, "phone": "1"},
    ],
    ids=["service", "name", "time", "phone", "all"],
)
async def test_what_she_types_after_the_yes_does_not_count(
    world: World,  # noqa: F811
    typed: dict[str, Any],
) -> None:
    """B3: her second typing named another thing than her own summary."""
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue += [
        asking(create(**typed)),
        asking(create(**typed)),  # and once more: it is the same booking
        scripted_reply(answer("התור נקבע.", outcome="booked", facts=())),
    ]
    done = await world.say(conversation, "כן")
    assert done.reply is not None and done.reply.outcome == "booked"
    assert rows(world) == [SHOWN] and len(world.calendar.events) == 1


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("לא", "not_a_yes"),
        ("לא, תודה", "not_a_yes"),
        ("כמה זה עולה?", "not_a_yes"),
        ("כן, אבל ב-11:00", "not_a_yes"),
        ("אפשר ביום רביעי?", "not_a_yes"),
    ],
)
async def test_a_no_a_question_or_a_change_books_nothing(
    world: World,  # noqa: F811
    message: str,
    code: str,
) -> None:
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue += [asking(create()), replying("הבנתי. איזו שעה מתאימה?")]
    await world.say(conversation, message)
    assert last_result(world)["error"] == code
    assert rows(world) == [] and world.calendar.events == {}


async def test_the_yes_is_to_the_newest_summary(world: World) -> None:  # noqa: F811
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue += sums_up(ELEVEN)
    await world.say(conversation, "בעצם ב-11:00")
    world.model.queue += booked()  # she types 10:00, the older one
    await world.say(conversation, "כן")
    assert rows(world) == [SHOWN.replace("10:00", "11:00")]


async def test_a_yes_after_a_reply_without_the_summary_books_nothing(
    world: World,  # noqa: F811
) -> None:
    """The summary is two replies back: what the customer says yes to now is another
    message."""
    conversation = await world.start()
    await read_back(world, conversation)
    # She is told once that the summary was left behind, and answers the same.
    world.model.queue += [replying("התספורת נמשכת 60 דקות.")] * 2
    turn = await world.say(conversation, "כמה זמן זה לוקח?")
    assert "ended with the summary" in str(world.model.requests[-1].messages[-1])
    assert said_in(turn) == "התספורת נמשכת 60 דקות."
    world.model.queue += [asking(create()), *sums_up()]
    before = len(world.model.requests)
    again = await world.say(conversation, "כן")
    assert last_result(world, before + 1)["error"] == "not_confirmed"
    assert rows(world) == [] and said_in(again).endswith(SUMMARY)


async def test_her_own_words_are_no_summary_however_like_it_they_are(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    world.model.queue += [replying(SUMMARY)] * 2
    await world.say(conversation, DETAILS)
    world.model.queue += [asking(create()), replying("רגע.")]
    await world.say(conversation, "כן")
    assert last_result(world)["error"] == "not_confirmed"
    assert rows(world) == []


async def test_after_a_yes_a_second_question_is_turned_into_the_booking(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    await read_back(world, conversation)
    before = len(world.model.requests)
    world.model.queue += [replying("רק לוודא, לקבוע?"), *booked()]
    done = await world.say(conversation, "כן")
    assert done.reply is not None and done.reply.outcome == "booked"
    first, second = (r.messages[-1].content for r in world.model.requests[before:][:2])
    for told in (first, second):  # in the last message, and in place of her reply
        assert "says yes to the summary" in str(told) and TEN in str(told)
    assert rows(world) == [SHOWN]


async def test_her_own_read_back_is_turned_into_the_summary(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(ToolCall(id="l", name="check_availability", input=LOOK)),
        replying(f"לאשר תספורת אישה, שלישי 1.6 בשעה 10:00, {NAME}?"),
        *sums_up(),
    ]
    turn = await world.say(conversation, f"תספורת אישה בשלישי ב-10:00. {DETAILS}")
    assert said_in(turn) == f"תודה.\n\n{SUMMARY}"
    assert turn.reply is not None and turn.reply.held_back == 1


LOOK = {"service_id": str(HAIRCUT), "from_date": TUESDAY.isoformat()}


async def test_her_look_says_a_treatment_no_line_names_is_still_offered(
    world: World,  # noqa: F811
) -> None:
    """In scope 5 (B2): she refused a free time because no team line named the
    treatment. The recorded chat of the second receptionist pins that hers is as it
    was."""
    conversation = await world.start()
    world.model.queue += [
        asking(ToolCall(id="l", name="check_availability", input=LOOK)),
        replying("יש בשלישי ב-10:00. איך קוראים לך?"),
    ]
    await world.say(conversation, "תספורת אישה בשלישי?")
    found = last_result(world)
    assert TEN in found["slots"] and found["not_checked"] == NOT_CHECKED_RULE


# --- criterion 6: what she is shown, and what `propose_booking` refuses ---------------


async def test_she_is_shown_create_booking_only_after_a_summary(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    world.model.queue.append(replying("איזה יום מתאים?"))
    await world.say(conversation, "תור לתספורת, בבקשה")
    await read_back(world, conversation)
    assert all("create_booking" not in shown(world, n) for n in range(3))
    world.model.queue.append(replying("בטח. מה לשנות?"))
    await world.say(conversation, "רגע, לא")
    assert "create_booking" in shown(world, -1)
    assert {r.prompt_version for r in world.model.requests} == {BOOKING_PROMPT_VERSION}


@pytest.mark.parametrize(
    ("given", "error"),
    [
        ({"start": at(TUESDAY, 20).isoformat()}, "not_a_slot"),
        ({"phone": "050-9999999"}, "phone_unverified"),
        ({"service_id": str(uuid.uuid4())}, "unknown_service"),
        ({"name": ""}, "invalid_input"),
    ],
    ids=["closed", "a phone nobody wrote", "no such service", "no name"],
)
async def test_no_summary_of_what_could_not_be_booked(
    world: World,  # noqa: F811
    given: dict[str, Any],
    error: str,
) -> None:
    conversation = await world.start()
    world.model.queue += [asking(propose(**given)), replying("איזו שעה מתאימה?")]
    turn = await world.say(conversation, DETAILS)
    assert last_result(world)["error"] == error
    assert said_in(turn) == "איזו שעה מתאימה?"
    assert turn.reply is not None and turn.reply.card is None
    assert world.calendar.events == {}


async def test_no_summary_of_a_taken_time_or_an_unread_calendar(
    world: World,  # noqa: F811
) -> None:
    first, second = await world.start(), await world.start()
    await read_back(world, first)
    world.model.queue += booked()
    await world.say(first, "כן")
    world.model.queue += [asking(propose()), replying("השעה נתפסה. איזו שעה אחרת?")]
    await world.say(second, DETAILS)
    result = last_result(world)
    assert result["error"] == "slot_taken" and result["slots"]
    world.calendar.fail("free_busy", CalendarCode.UNAVAILABLE)
    world.model.queue += [asking(propose(ELEVEN)), replying("היומן לא ענה.")]
    await world.say(second, "אז ב-11:00")
    assert last_result(world)["error"] == "calendar_unavailable"


async def test_one_summary_a_message(world: World) -> None:  # noqa: F811
    """A mother and her daughter: one yes books one."""
    conversation = await world.start()
    world.model.queue += [
        asking(propose(), propose(ELEVEN, name="טל כהן")),
        replying("תודה."),
    ]
    turn = await world.say(conversation, f"{DETAILS}. וגם לבת שלי טל כהן")
    results = world.model.requests[-1].messages[-1].content
    assert "already_proposed" in str(results)
    assert said_in(turn).endswith(SUMMARY)
    world.model.queue += booked()
    await world.say(conversation, "כן")
    assert rows(world) == [SHOWN]

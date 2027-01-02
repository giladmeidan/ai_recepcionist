"""The receptionist books what the summary showed, on a calendar that knows no people
(T386, criteria 4 to 6): through the real turn, with a scripted model and the fake
calendar. THROWAWAY ONLY (`test_receptionist_booking.py`'s world)."""

import uuid
from typing import Any

import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.integrations.calendar_port import CalendarCode
from aibos_api.modules.llm import ProviderTimeout, ToolCall, scripted_reply
from aibos_api.modules.receptionist.booking_sentences import BOOKING_PROMPT_VERSION
from aibos_api.modules.receptionist.loop import MAX_MODEL_CALLS
from aibos_api.modules.receptionist.models import ChoicesPart, TurnView
from aibos_api.modules.receptionist.texts import DONE
from aibos_api.modules.tools.booking_summary import NOT_CHECKED_RULE

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_receptionist_booking import (  # noqa: F401
    NAME,
    PHONE_WRITTEN,
    SUMMARY,
    TEN,
    World,
    booked,
    engine,
    last_result,
    lead,
    look,
    no_answer,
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
from tests.support.booking_world import COLOUR, HAIRCUT, TUESDAY, at, employee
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


# --- T395: a line of the salon's that speaks against the booking ----------------------

TEAM_NOTE = "עובדת בימים א׳ עד ה׳, לא בשלישי"
FAQ = "לנשים בהיריון אנחנו לא עושים תספורת, רק אחרי הלידה."
TEAM = [employee(1, "דנה", "תספורות נשים", TEAM_NOTE)]
FAQS = [
    {
        "id": str(uuid.UUID(int=2)),
        "source": "owner",
        "question": "אפשר להסתפר בהיריון?",
        "answer": FAQ,
    }
]


POLICY = "מי שלא הגיע לתור קובע את הבא רק אחרי שיחה עם דנה."
POLICIES = [
    {
        "id": str(uuid.UUID(int=3)),
        "source": "owner",
        "topic": "no_show",
        "statement": POLICY,
    }
]


FAQ_AND_POLICY: dict[str, Any] = {"faqs": FAQS, "policies": POLICIES}


@pytest.mark.parametrize(
    "against",
    [
        FAQ,
        POLICY,
        TEAM_NOTE,
        f"דנה: {TEAM_NOTE}",
        f"[policies/1] topic: no_show | statement: {POLICY}",
    ],
    ids=["faq", "policy", "team", "named", "as she sees it"],
)
async def test_with_a_rule_against_it_no_summary_is_shown_and_no_yes_books(
    throwaway: Target,  # noqa: F811
    sessions: SessionFactory,  # noqa: F811
    auth_users: AuthUsers,
    against: str,
) -> None:
    salon = World(throwaway, sessions, auth_users, employees=TEAM, **FAQ_AND_POLICY)
    conversation = await salon.start()
    salon.model.queue += [
        asking(propose(against=against)),
        replying("זה לא אפשרי ביום שלישי. איזה יום אחר מתאים?"),
    ]
    turn = await salon.say(conversation, DETAILS)
    assert last_result(salon)["error"] == "rule_against"
    assert turn.reply is not None and turn.reply.card is None
    assert SUMMARY not in said_in(turn)
    # The customer insists: there is no summary to say yes to, whatever she calls.
    salon.model.queue += [asking(create()), replying("אי אפשר ביום הזה.")]
    await salon.say(conversation, "כן, תקבעי בכל זאת")
    assert rows(salon) == [] and salon.calendar.events == {}


async def test_a_rule_named_now_closes_the_summary_shown_before(
    strict: World,
) -> None:
    """She showed one, the customer said something more, and now a rule is against it:
    the next "כן" is not to the old summary."""
    conversation = await strict.start()
    await read_back(strict, conversation)
    strict.model.queue += [
        asking(propose(against=POLICY)),
        replying("אז אי אפשר. איזה יום אחר מתאים?"),
    ]
    await strict.say(conversation, "רגע, בפעם הקודמת לא הגעתי")
    assert last_result(strict)["error"] == "rule_against"
    strict.model.queue += [asking(create()), replying("איזה יום אחר מתאים?")]
    await strict.say(conversation, "כן")
    assert rows(strict) == []


async def test_a_line_the_salon_did_not_write_is_sent_back_and_null_goes_on(
    world: World,  # noqa: F811
) -> None:
    """The customer's words are no rule of the salon's, and neither is her own."""
    conversation = await world.start()
    world.model.queue += [
        asking(propose(against="ואסור להסתפר בירח מלא, נכון?")),
        asking(propose()),
        replying("תודה."),
    ]
    turn = await world.say(conversation, f"ואסור להסתפר בירח מלא, נכון? {DETAILS}")
    sent = str(world.model.requests[-2].messages[-1].content)
    assert "rule_not_found" in sent
    assert said_in(turn) == f"תודה.\n\n{SUMMARY}"


@pytest.fixture()
def strict(
    throwaway: Target,  # noqa: F811
    sessions: SessionFactory,  # noqa: F811
    auth_users: AuthUsers,
) -> World:
    return World(throwaway, sessions, auth_users, policies=POLICIES)


async def test_a_rule_named_after_the_yes_stops_that_booking_in_the_same_turn(
    strict: World,
) -> None:
    """The yes was to a good summary, and only now she finds the line. She books all
    the same, and tries the summary once more: neither goes through."""
    conversation = await strict.start()
    await read_back(strict, conversation)
    strict.model.queue += [
        asking(propose(against=POLICY), create(), propose()),
        replying("קודם צריך לדבר עם דנה."),
    ]
    turn = await strict.say(conversation, "כן")
    results = str(strict.model.requests[-1].messages[-1].content)
    assert results.count('"error": "rule_against"') == 3
    assert rows(strict) == [] and strict.calendar.events == {}
    assert turn.reply is not None and turn.reply.card is None


async def test_a_rule_named_after_the_summary_takes_it_back_and_no_other(
    strict: World,
) -> None:
    conversation = await strict.start()
    strict.model.queue += [
        asking(propose(), propose(against=POLICY)),
        replying("קודם צריך לדבר עם דנה."),
    ]
    turn = await strict.say(conversation, DETAILS)
    assert turn.reply is not None and turn.reply.card is None
    assert SUMMARY not in said_in(turn)
    strict.model.queue += [asking(create()), replying("קודם צריך לדבר עם דנה.")]
    await strict.say(conversation, "כן")
    assert rows(strict) == []
    # ... a line against another time leaves the summary of the first
    again = await strict.start()
    strict.model.queue += [
        asking(propose(), propose(ELEVEN, against=POLICY)),
        replying("תודה."),
    ]
    assert SUMMARY in said_in(await strict.say(again, DETAILS))


async def test_the_second_line_nobody_wrote_ends_the_search_within_the_turn(
    strict: World,
) -> None:
    """Four model calls a turn: a look, two wrong lines and the reply."""
    conversation = await strict.start()
    strict.model.queue += [
        asking(look()),
        asking(propose(against="אמרת לי פעם שאסור להסתפר בירח מלא")),
        asking(propose(against="אסור להסתפר בלילה של ירח מלא")),
        replying("איזו שעה אחרת מתאימה?"),
    ]
    turn = await strict.say(conversation, DETAILS)
    assert last_result(strict)["error"] == "rule_unclear"
    assert said_in(turn) == "איזו שעה אחרת מתאימה?"


@pytest.mark.parametrize("nothing", ["אין", "none", "null", "-", ""])
async def test_nothing_in_words_is_null_and_a_long_line_is_cut(
    strict: World, nothing: str
) -> None:
    conversation = await strict.start()
    strict.model.queue += [
        asking(propose(against=nothing, team_line="דנה " * 400)),
        replying("תודה."),
    ]
    assert SUMMARY in said_in(await strict.say(conversation, DETAILS))


@pytest.mark.parametrize("field", ["team_line", "against"])
async def test_she_must_say_both_even_when_there_is_none(
    world: World,  # noqa: F811
    field: str,
) -> None:
    call = propose()
    given = {k: v for k, v in dict(call.input).items() if k != field}
    conversation = await world.start()
    world.model.queue += [
        asking(ToolCall(id="p", name="propose_booking", input=given)),
        replying("איזו שעה מתאימה?"),
    ]
    turn = await world.say(conversation, DETAILS)
    assert last_result(world)["error"] == "invalid_input"
    assert turn.reply is not None and turn.reply.card is None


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


# --- what else the turn did ----------------------------------------------------------

TAKE = {"name": NAME, "phone": PHONE_WRITTEN, "message": "בקשה לחזרה בעניין צבע"}


def other(tool: str, **given: Any) -> ToolCall:
    return ToolCall(id=f"toolu_{uuid.uuid4().hex[:8]}", name=tool, input=given)


@pytest.mark.parametrize(
    ("words", "above"),
    [
        (replying("תודה."), f"{DONE['message_taken']['he']} תודה."),
        (ProviderTimeout("x"), DONE["message_taken"]["he"]),
        (replying("רשמתי את ההודעה. לקבוע?"), "רשמתי את ההודעה."),
        # Dropped above a summary, so said by code.
        (replying("סידרתי, ורשמתי את ההודעה."), DONE["message_taken"]["he"]),
    ],
    ids=["not said", "no words", "said", "said and dropped"],
)
async def test_a_message_taken_is_told_above_the_summary(
    world: World,  # noqa: F811
    words: Any,
    above: str,
) -> None:
    """M1: nobody was told of it."""
    conversation = await world.start()
    world.model.queue += [asking(other("take_message", **TAKE), propose()), words]
    turn = await world.say(conversation, f"{DETAILS}. ושיחזרו אליי בעניין צבע")
    assert said_in(turn) == f"{above}\n\n{SUMMARY}"
    assert world.count("messages_taken") == 1
    world.model.queue += booked()
    await world.say(conversation, "כן")
    assert rows(world) == [SHOWN]


async def test_a_lead_kept_is_told_above_the_summary_when_no_step_is_left(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    world.model.queue += [asking(look()), asking(look())]
    world.model.queue += [asking(lead()), asking(propose())]
    turn = await world.say(conversation, f"{DETAILS}. ותשמרו את הפרטים שלי")
    assert world.count("leads") == 1
    assert said_in(turn) == f"{DONE['lead_captured']['he']}\n\n{SUMMARY}"


@pytest.mark.parametrize(
    ("words", "text"),
    [
        (
            scripted_reply(
                answer(
                    "העברתי את השיחה לצוות. לקבוע בינתיים?",
                    outcome="handed_off",
                    facts=(),
                )
            ),
            None,
        ),
        (replying("תודה. לקבוע לך?"), f"{DONE['handed_off']['he']} תודה."),
        (ProviderTimeout("x"), DONE["handed_off"]["he"]),
    ],
    ids=["said", "not said", "no words"],
)
@pytest.mark.parametrize("first", ["handoff", "summary"])
async def test_after_a_hand_over_there_is_no_summary_and_no_later_yes(
    world: World,  # noqa: F811
    words: Any,
    text: str | None,
    first: str,
) -> None:
    conversation = await world.start()
    calls = [
        other("handoff_to_human", reason="customer_requested", summary="בקשה לשיחה"),
        propose(),
    ]
    world.model.queue += [
        asking(*(calls if first == "handoff" else reversed(calls))),
        words,
    ]
    turn = await world.say(conversation, f"{DETAILS}. אני רוצה לדבר עם בן אדם")
    assert world.count("handoffs") == 1
    assert said_in(turn) == (text or "העברתי את השיחה לצוות.")
    assert turn.reply is not None and turn.reply.card is None
    assert turn.reply.outcome == "handed_off" and labels(turn) == []
    world.model.queue += [asking(create()), replying("הצוות יחזור אליך.")]
    await world.say(conversation, "כן")
    assert last_result(world)["error"] == "not_confirmed"
    assert rows(world) == []


async def test_four_calls_are_the_most_a_turn_makes(
    world: World,  # noqa: F811
) -> None:
    """ADR-047 bounds the platform's spend by it; the fifth is our own diary's only."""
    conversation = await world.start()
    world.model.queue += [asking(look())] * 4
    failed = await world.say(conversation, "תספורת אישה בשלישי?")
    assert failed.failure_code == "too_many_steps"
    assert len(world.model.requests) == MAX_MODEL_CALLS == 4


async def test_a_time_taken_after_the_yes_gets_a_new_summary_in_the_same_turn(
    world: World,  # noqa: F811
) -> None:
    """M5: the yes was spent, and `propose_booking` said "already agreed"."""
    conversation = await world.start()
    await read_back(world, conversation)
    world.calendar.add_busy(at(TUESDAY, 10), at(TUESDAY, 11))
    world.model.queue += [asking(create()), *sums_up(ELEVEN)]
    turn = await world.say(conversation, "כן")
    assert said_in(turn).endswith(SUMMARY.replace("10:00", "11:00"))
    world.model.queue += booked()
    await world.say(conversation, "כן")
    assert rows(world) == [SHOWN.replace("10:00", "11:00")]


# --- what the summary's tools refuse here --------------------------------------------


async def test_a_second_summary_after_the_yes_is_told_to_book(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue += [asking(propose()), *booked()]
    done = await world.say(conversation, "כן")
    assert last_result(world, -2)["error"] == "already_agreed"
    assert done.reply is not None and done.reply.outcome == "booked"
    # And once it is made, no summary of the same one.
    world.model.queue += [asking(propose()), replying("התור כבר שמור אצלנו.")]
    await world.say(conversation, "אפשר תספורת בשלישי ב-10:00?")
    assert last_result(world)["error"] == "already_booked"
    assert rows(world) == [SHOWN]


async def test_the_next_booking_waits_for_the_next_message(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    await read_back(world, conversation)
    done = scripted_reply(answer("התור נקבע.", outcome="booked", facts=()))
    world.model.queue += [asking(create(), propose(ELEVEN)), done]
    turn = await world.say(conversation, "כן")
    results = str(world.model.requests[-1].messages[-1].content)
    assert '"one_booking_at_a_time"' in results
    assert said_in(turn) == "התור נקבע." and turn.reply is not None
    assert turn.reply.card is None and len(rows(world)) == 1


async def test_a_chat_has_its_limit_of_bookings(world: World) -> None:  # noqa: F811
    conversation = await world.start()
    for hour in (9, 10, 11):
        start = at(TUESDAY, hour).isoformat()
        world.model.queue += sums_up(start)
        await world.say(conversation, f"{DETAILS}, ב-{hour}:00")
        world.model.queue += booked()
        await world.say(conversation, "כן")
    assert len(rows(world)) == 3
    world.model.queue += [
        asking(propose(at(TUESDAY, 13).isoformat())),
        replying("אפשר להשאיר הודעה לצוות?"),
    ]
    turn = await world.say(conversation, "ועוד אחד ב-13:00")
    assert last_result(world)["error"] == "booking_limit"
    assert turn.reply is not None and turn.reply.card is None


async def test_a_booking_nobody_knows_of_can_be_summed_up_and_is_then_found(
    world: World,  # noqa: F811
) -> None:
    """Its own event stands at that time: that is no time taken."""
    conversation = await world.start()
    await read_back(world, conversation)
    no_answer(world, landed=True)
    unsure = replying("לא הצלחתי לוודא אם התור נקבע. להשאיר הודעה?")
    world.model.queue += [asking(create()), unsure]
    turn = await world.say(conversation, "כן")
    assert last_result(world)["error"] == "booking_unconfirmed"
    assert turn.reply is not None and turn.reply.outcome != "booked"
    assert rows(world) == [] and len(world.calendar.events) == 1
    world.calendar.before_call = None
    world.model.queue += sums_up()
    assert said_in(await world.say(conversation, "תנסו שוב")).endswith(SUMMARY)
    world.model.queue += booked()
    await world.say(conversation, "כן")
    assert rows(world) == [SHOWN] and len(world.calendar.events) == 1


async def test_a_yes_that_booked_before_the_turn_failed_is_not_asked_for_again(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue += [asking(create()), ProviderTimeout("x")]
    failed = await world.say(conversation, "כן")
    assert failed.state == "failed" and rows(world) == [SHOWN]
    world.model.queue.append(replying("אפשר לעזור בעוד משהו?"))
    await world.say(conversation, "כן")
    assert "<booking_check>" not in str(world.model.requests[-1].messages[-1].content)
    assert rows(world) == [SHOWN]


async def test_her_own_copy_of_a_summary_that_was_shown_is_not_it(
    world: World,  # noqa: F811
) -> None:
    """Q9: there is a proposal, and her last reply reads like its summary, word for
    word. It was not sent as one."""
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue += [replying(SUMMARY)] * 2
    copied = await world.say(conversation, "מה היו הפרטים?")
    assert said_in(copied) == SUMMARY
    assert copied.reply is not None and copied.reply.card is None
    world.model.queue += [asking(create()), replying("רגע.")]
    await world.say(conversation, "כן")
    assert last_result(world)["error"] == "not_confirmed" and rows(world) == []


async def test_her_reply_in_hand_goes_out_when_the_round_after_it_fails(
    world: World,  # noqa: F811
) -> None:
    """Q7: she was asked to call for the summary, and the model failed."""
    conversation = await world.start()
    hers = f"לאשר תספורת אישה, שלישי 1.6 בשעה 10:00, {NAME}?"
    world.model.queue += [
        asking(ToolCall(id="l", name="check_availability", input=LOOK)),
        replying(hers),
        ProviderTimeout("x"),
    ]
    turn = await world.say(conversation, f"תספורת אישה בשלישי ב-10:00. {DETAILS}")
    assert turn.state == "replied" and said_in(turn) == hers
    assert turn.reply is not None and turn.reply.held_back == 1

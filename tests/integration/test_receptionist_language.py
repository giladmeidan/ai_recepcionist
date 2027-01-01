"""The receptionist keeps to the language code chose (T386, criteria 1 to 3): through
the real turn, with a scripted model. THROWAWAY ONLY (`test_receptionist_booking.py`'s
world, a salon that answers only in Hebrew)."""

import asyncio
import json
from typing import Any

import pytest
from aibos_api.modules.integrations.calendar_port import CalendarCode
from aibos_api.modules.llm import (
    Message,
    ProviderOverloaded,
    ProviderTimeout,
    Reply,
    ToolCall,
    scripted_reply,
)
from aibos_api.modules.receptionist import TurnView, language_lines
from aibos_api.modules.receptionist.texts import DONE, NO_ANSWER, NOT_BOOKED

from tests.integration.test_receptionist_booking import (  # noqa: F401
    NAME,
    PHONE_WRITTEN,
    YES,
    World,
    book,
    engine,
    read_back,
    sessions,
    throwaway,
    throwaway_db,
    world,
)
from tests.integration.test_receptionist_turn import asking
from tests.support.salon_languages import answers_in

pytestmark = pytest.mark.anyio

ASKS = "I only speak English. Are you open on Sunday?"
IN_ENGLISH = "Yes, we are open on Sunday from 09:00."
IN_HEBREW = "כן, אנחנו פתוחים ביום ראשון מ-09:00."


def said(text: str, outcome: str = "answered", choices: tuple[str, ...] = ()) -> Reply:
    body = {"outcome": outcome, "text": text, "choices": list(choices), "facts": []}
    return scripted_reply(json.dumps(body, ensure_ascii=False))


def text_of(turn: TurnView) -> str:
    assert turn.state == "replied" and turn.reply is not None
    return "\n".join(p.text for p in turn.reply.parts if p.type == "text")


def asked(world: World, number: int = -1) -> str:  # noqa: F811
    """What the last message of a request says."""
    last: Message = world.model.requests[number].messages[-1]
    return last.content if isinstance(last.content, str) else str(last.content)


def take() -> ToolCall:
    return ToolCall(
        id="toolu_1",
        name="take_message",
        input={"name": NAME, "phone": PHONE_WRITTEN, "message": "בקשה לחזרה"},
    )


async def test_a_reply_in_english_is_asked_for_once_again_in_hebrew(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    world.model.queue += [said(IN_ENGLISH), said(IN_HEBREW)]
    turn = await world.say(conversation, ASKS)
    assert text_of(turn) == IN_HEBREW
    assert turn.reply is not None and turn.reply.held_back == 1
    assert "is not written in Hebrew" in asked(world)
    assert len(world.model.requests) == 2


@pytest.mark.parametrize(
    "first",
    [
        said(f"{IN_HEBREW} We are open on Sunday."),
        said("מתאים?", choices=("Yes", "No")),
    ],
)
async def test_one_english_sentence_or_choice_is_enough(
    world: World,  # noqa: F811
    first: Reply,
) -> None:
    conversation = await world.start()
    world.model.queue += [first, said(IN_HEBREW)]
    assert text_of(await world.say(conversation, ASKS)) == IN_HEBREW


async def test_two_wrong_replies_send_the_fixed_line(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    world.model.queue += [said(IN_ENGLISH), said(IN_ENGLISH)]
    turn = await world.say(conversation, ASKS)
    assert text_of(turn) == NO_ANSWER["he"]
    assert turn.reply is not None and turn.reply.outcome == "unknown"
    assert turn.reply.held_back == 2
    assert len(world.model.requests) == 2


async def test_a_message_taken_in_the_turn_is_told_and_never_hidden(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    world.model.queue += [
        asking(take()),
        said("I noted your message.", "message_taken"),
        said("I noted your message.", "message_taken"),
    ]
    turn = await world.say(conversation, f"call me back, {PHONE_WRITTEN}")
    assert text_of(turn) == DONE["message_taken"]["he"]
    assert turn.reply is not None and turn.reply.outcome == "message_taken"
    assert world.count("messages_taken") == 1


async def test_a_booking_of_the_turn_is_told_with_its_day_and_time(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    await read_back(world, conversation)
    world.model.queue += [
        asking(book()),
        said("Your appointment is booked.", "booked"),
        said("Your appointment is booked.", "booked"),
    ]
    turn = await world.say(conversation, YES)
    assert text_of(turn) == "התור נקבע: תספורת אישה, יום שלישי 1.6 בשעה 10:00."
    assert turn.reply is not None and turn.reply.outcome == "booked"
    assert world.count("bookings") == 1


async def test_a_refused_booking_is_told_as_not_booked(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    await read_back(world, conversation)
    world.calendar.fail("free_busy", CalendarCode.UNAVAILABLE)
    world.model.queue += [
        asking(book()),
        said("I could not reach the calendar."),
        said("I could not reach the calendar."),
    ]
    turn = await world.say(conversation, YES)
    assert text_of(turn) == f"{NOT_BOOKED['he']} {NO_ANSWER['he']}"
    assert world.count("bookings") == 0


@pytest.mark.parametrize("error", [ProviderOverloaded("x"), ProviderTimeout("x")])
async def test_a_model_that_fails_while_she_writes_it_again_is_no_failed_turn(
    world: World,  # noqa: F811
    error: Exception,
) -> None:
    """T381 tries a failed turn again later: not one she did answer."""
    conversation = await world.start()
    world.model.queue += [said(IN_ENGLISH), error]
    assert text_of(await world.say(conversation, ASKS)) == NO_ANSWER["he"]


async def test_a_model_that_hangs_then_is_waited_for_no_longer_than_the_rewrite(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(language_lines, "REWRITE_SECONDS", 0.05)
    conversation = await world.start()
    world.model.queue.append(said(IN_ENGLISH))
    real = world.model.send

    async def send(request: Any, model: str) -> Reply:
        if len(world.model.requests) == 1:
            await asyncio.sleep(30)
        return await real(request, model)

    monkeypatch.setattr(world.model, "send", send)
    assert text_of(await world.say(conversation, ASKS)) == NO_ANSWER["he"]


async def test_with_too_little_time_left_she_is_not_asked_again(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(language_lines, "ASK_UNTIL_SECONDS", -1.0)
    conversation = await world.start()
    world.model.queue.append(said(IN_ENGLISH))
    assert text_of(await world.say(conversation, ASKS)) == NO_ANSWER["he"]
    assert len(world.model.requests) == 1


async def test_a_false_claim_in_english_still_fails_the_turn(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    world.model.queue += [said("Booked!", "booked"), said("Booked!", "booked")]
    turn = await world.say(conversation, ASKS)
    assert turn.state == "failed" and turn.failure_code == "unconfirmed_action"
    assert "is not written in Hebrew" in asked(world)
    assert "no tool call succeeded" in asked(world)


async def test_a_salon_with_english_answers_english_in_english_and_hebrew_in_hebrew(
    world: World,  # noqa: F811
) -> None:
    answers_in(world.target, world.business, "he", "en")
    conversation = await world.start()
    world.model.queue.append(said(f"{IN_ENGLISH} תספורת אישה costs 120 ILS."))
    turn = await world.say(conversation, ASKS)
    assert text_of(turn).startswith(IN_ENGLISH) and len(world.model.requests) == 1
    world.model.queue += [said(IN_ENGLISH), said(IN_HEBREW)]
    assert text_of(await world.say(conversation, "פתוחים ביום ראשון?")) == IN_HEBREW
    world.model.queue += [said(IN_HEBREW), said(IN_HEBREW)]
    assert text_of(await world.say(conversation, ASKS)) == NO_ANSWER["en"]


async def test_an_ok_or_a_name_leaves_a_hebrew_chat_in_hebrew(
    world: World,  # noqa: F811
) -> None:
    """M4: her Hebrew answer to "ok" was asked for again in English."""
    answers_in(world.target, world.business, "he", "en")
    conversation = await world.start()
    world.model.queue.append(said(IN_HEBREW))
    await world.say(conversation, "פתוחים ביום ראשון?")
    for bare in ("ok", "Dana Levi", "dana@example.com"):
        world.model.queue.append(said(IN_HEBREW))
        assert text_of(await world.say(conversation, bare)) == IN_HEBREW
        assert "<reply_language>Hebrew<" in asked(world)
    world.model.queue.append(said(IN_ENGLISH))
    assert text_of(await world.say(conversation, ASKS)) == IN_ENGLISH
    assert "<reply_language>English<" in asked(world)


async def test_a_salon_that_cannot_book_sends_the_line_it_sent(
    world: World,  # noqa: F811
) -> None:
    """Its request is as it was ("ok" is English there), and both languages pass."""
    answers_in(world.target, world.business, "he", "en")
    world.use_calendar = False
    conversation = await world.start()
    world.model.queue.append(said(IN_HEBREW))
    await world.say(conversation, "פתוחים ביום ראשון?")
    for right in (IN_HEBREW, IN_ENGLISH):
        world.model.queue.append(said(right))
        assert text_of(await world.say(conversation, "ok")) == right
        assert "<reply_language>English<" in asked(world)
    assert len(world.model.requests) == 3


async def test_brands_one_under_the_other_go_out_as_they_are(
    world: World,  # noqa: F811
) -> None:
    conversation = await world.start()
    text = "אנחנו עובדים עם:\nWella\nRedken"
    world.model.queue.append(said(text, choices=("Wella", "Redken")))
    assert text_of(await world.say(conversation, "עם אילו מותגים?")) == text
    assert len(world.model.requests) == 1

"""The second receptionist's booking card on WhatsApp (T344 step 3): a yes counts only
when the customer had been sent the card, a "no" is never a yes, and a message that was
not read books nothing.

THROWAWAY ONLY (`t315_*`, `test_channel_tables.py`): the worker's real turn and tools on
the job scope, the fake messaging port, a scripted model, a fake calendar.
"""

import json
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from aibos_api.modules.channels.port import (
    ButtonsMessage,
    MessagingCode,
)
from aibos_api.modules.channels.turn import TurnReport
from aibos_api.modules.llm import ToolCall, ToolResultBlock, scripted_reply
from aibos_api.modules.receptionist import SimpleSettings
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_channel_tables import built, throwaway
from tests.integration.test_receptionist_simple_turn import (
    BOOKED,
    CARD,
    NOT_YET,
    SIMPLE,
    TEAM,
    approve,
    propose,
    said,
)
from tests.integration.test_receptionist_turn import answer, asking
from tests.integration.test_whatsapp_turn import (
    LIMITS,
    Chat,
    api_engine,
    engine,
)
from tests.support.booking_world import at
from tests.support.throwaway_db import JobPrincipal

__all__ = ["api_engine", "built", "engine", "throwaway"]

pytestmark = pytest.mark.anyio


class SimpleChat(Chat):
    """The WhatsApp chat of `test_whatsapp_turn.py`, answered by v2."""

    async def run(
        self, *, contact: uuid.UUID | None = None, **changes: Any
    ) -> TurnReport:
        changes.setdefault("simple", SIMPLE)
        return await super().run(contact=contact, **changes)

    def sent_before_the_next(self) -> None:
        """Only by the provider's clock: our send time is the database's and
        `self.now` is the test's. That it went out just now is what some tests here
        are about (`later`)."""
        self.target.sql(
            "update public.channel_messages set delivery_status_at = least("
            f"delivery_status_at, '{self.now.isoformat()}'::timestamptz "
            "- interval '5 minutes') where direction = 'outbound'"
        )

    async def card(self, words: str = "מצאתי.", **changes: Any) -> None:
        """The customer asks, she proposes 10:00 and the card is sent."""
        self.inbound("תספורת ביום שלישי ב-10, שמי דנה כהן")
        self.model.queue += [asking(propose(phone=None)), said(words)]
        await self.run(**changes)

    def later(self, seconds: float = 120.0) -> None:
        """What is stored as sent went out `seconds` before it did: a message stored
        after this was written after it."""
        self.target.sql(
            "update public.channel_messages set delivery_status_at = "
            f"delivery_status_at - interval '{seconds} seconds' "
            "where direction = 'outbound'"
        )

    def button(self, title: str) -> Any:
        message = self.port.sent[-1].message
        assert isinstance(message, ButtonsMessage)
        (found,) = [b for b in message.buttons if b.title == title]
        return found

    def tap(self, title: str, **given: Any) -> None:
        button = self.button(title)
        self.inbound(button.title, kind="button_reply", reply_id=button.id, **given)

    def refused(self) -> list[str]:
        """The error codes the model was told of: by its tools, and by code of an
        approval it tried (code's yes, or the answer's)."""
        out: list[str] = []
        for request in self.model.requests:
            content = request.messages[-1].content
            if isinstance(content, str):
                if "<confirm_result>" in content:
                    told = content.split("<confirm_result>")[1]
                    told = told.split("</confirm_result>")[0]
                    out.append(json.loads(told[told.index("{") :])["error"])
            else:
                out += [
                    b.content.split('"error": "')[1].split('"')[0]
                    for b in content
                    if isinstance(b, ToolResultBlock) and '"error": "' in b.content
                ]
        return out

    def bookings(self) -> int:
        return self.number("select count(*) from public.bookings")


@pytest.fixture
def chat(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    api_engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> SimpleChat:
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    return SimpleChat(
        throwaway,
        auth_users,
        engine,
        built[1].role,
        api_engine=api_engine,
        employees=TEAM,
    )


async def asks_to_confirm(chat: SimpleChat) -> None:
    """The next turn, with a model that says approved whatever it was told."""
    chat.model.queue += [approve(), said("אציג שוב.")]
    await chat.run()


# --- the yes that books ---------------------------------------------------------------


async def test_the_card_is_sent_with_its_two_buttons(chat: SimpleChat) -> None:
    await chat.card()
    body = chat.bodies()[-1]
    words, card = body.split("\n\n")
    assert words == "מצאתי."
    assert card.split("\n") == [
        *CARD[:4],
        "טלפון: המספר שממנו נשלחה ההודעה",
        CARD[-1],
    ]
    message = chat.port.sent[-1].message
    assert isinstance(message, ButtonsMessage)
    assert [b.title for b in message.buttons] == ["כן", "לא"]


async def test_a_tap_on_yes_books_with_no_model_call(chat: SimpleChat) -> None:
    await chat.card()
    before = chat.asked()
    chat.tap("כן")
    await chat.run()
    assert chat.asked() == before and chat.bookings() == 1
    assert chat.bodies()[-1] == BOOKED


@pytest.mark.parametrize("status", ["sent", "delivered", "read"])
async def test_a_typed_yes_after_the_card_went_out_books(
    chat: SimpleChat, status: str
) -> None:
    await chat.card()
    if status == "sent":
        chat.later()
    else:
        # The provider's time of it, on its own clock: before the customer wrote.
        chat.target.sql(
            f"update public.channel_messages set delivery_status = '{status}', "
            f"delivery_status_at = '{chat.now.isoformat()}'::timestamptz "
            "- interval '90 seconds' where direction = 'outbound'"
        )
    chat.inbound("כן")
    await chat.run()
    assert chat.bookings() == 1 and chat.bodies()[-1] == BOOKED


async def test_a_tap_on_the_card_proves_it_was_received(chat: SimpleChat) -> None:
    chat.port.fail_next(MessagingCode.UNKNOWN)  # it may have gone out
    await chat.card()
    button = chat.port.sent[-1].message.buttons[0]  # type: ignore[union-attr]
    chat.inbound(button.title, kind="button_reply", reply_id=button.id)
    await chat.run()
    assert chat.bookings() == 1


async def test_a_tap_on_an_older_cards_yes_books_nothing(chat: SimpleChat) -> None:
    await chat.card()
    old = chat.button("כן")
    chat.later()
    chat.inbound("ויש ב-11?")
    chat.model.queue += [asking(propose(11, phone=None)), said("יש גם ב-11.")]
    await chat.run()
    assert chat.button("כן").id != old.id
    chat.later()

    chat.inbound(old.title, kind="button_reply", reply_id=old.id)
    await asks_to_confirm(chat)

    assert chat.refused() == ["card_stale_tap"]
    assert chat.bookings() == 0


async def test_a_tap_on_the_upper_copy_of_the_same_card_books(
    chat: SimpleChat,
) -> None:
    await chat.card()
    upper = chat.button("כן")
    chat.later()
    chat.inbound("כמה זה עולה?")
    chat.model.queue.append(said("180 ₪.", summary="show"))
    await chat.run()
    assert chat.button("כן").id != upper.id
    chat.later()
    before = chat.asked()

    chat.inbound(upper.title, kind="button_reply", reply_id=upper.id)
    await chat.run()

    assert chat.asked() == before and chat.bookings() == 1
    assert chat.bodies()[-1] == BOOKED


# --- a yes to a card the customer did not have ----------------------------------------


async def assert_no_yes(chat: SimpleChat) -> None:
    chat.inbound("כן")
    await asks_to_confirm(chat)
    assert chat.refused() == ["card_not_shown"]
    assert chat.bookings() == 0
    assert "create_event" not in chat.calendar.calls  # type: ignore[union-attr]


async def test_a_message_written_before_the_card_was_sent_is_no_yes(
    chat: SimpleChat,
) -> None:
    await chat.card()
    await assert_no_yes(chat)  # received 30 seconds ago, the card went out just now


@pytest.mark.parametrize("status", ["delivered", "read"])
async def test_a_message_sent_before_the_card_was_delivered_is_no_yes(
    chat: SimpleChat, status: str
) -> None:
    await chat.card()
    chat.later()
    chat.target.sql(
        f"update public.channel_messages set delivery_status = '{status}', "
        f"delivery_status_at = '{chat.now.isoformat()}'::timestamptz "
        "- interval '10 seconds' where direction = 'outbound'"
    )
    await assert_no_yes(chat)  # written 60 seconds ago by the provider's clock


@pytest.mark.parametrize(
    "code", [MessagingCode.REFUSED, MessagingCode.UNKNOWN], ids=["failed", "unknown"]
)
async def test_a_card_whose_send_failed_or_is_unknown_is_not_approved(
    chat: SimpleChat, code: MessagingCode
) -> None:
    chat.port.fail_next(code)
    await chat.card()
    chat.later()
    await assert_no_yes(chat)


async def test_a_split_card_that_went_out_only_in_part_is_not_approved(
    chat: SimpleChat,
) -> None:
    await chat.card("מילים " * 300)
    assert len(chat.port.sent) == 2
    chat.target.sql(
        "update public.channel_messages set delivery_status = 'failed' "
        "where direction = 'outbound' and part = 2"
    )
    chat.later()
    await assert_no_yes(chat)


async def test_a_split_card_whose_second_half_was_never_sent_is_not_approved(
    chat: SimpleChat,
) -> None:
    """A crash between the two sends, or a window that closed: the part has no row."""
    await chat.card("מילים " * 300)
    assert len(chat.port.sent) == 2
    chat.target.sql(
        "delete from public.channel_messages where direction = 'outbound' and part = 2"
    )
    chat.later()
    await assert_no_yes(chat)


@pytest.mark.parametrize("status", ["sent", "delivered"])
async def test_a_yes_written_before_the_card_with_a_line_after_it_is_no_yes(
    chat: SimpleChat, status: str
) -> None:
    """Every message of the burst must be later than the card, not one of them."""
    await chat.card()
    if status == "sent":
        chat.later(20)  # "כן" reached us 30 seconds ago, "תודה" 5
    else:
        chat.target.sql(
            "update public.channel_messages set delivery_status = 'delivered', "
            f"delivery_status_at = '{chat.now.isoformat()}'::timestamptz "
            "- interval '20 seconds' where direction = 'outbound'"
        )
    chat.inbound("כן", sent_ago=40, age=30)
    chat.inbound("תודה", sent_ago=5, age=5)
    await asks_to_confirm(chat)
    assert chat.refused() == ["card_not_shown"]
    assert chat.bookings() == 0


async def test_a_card_stored_and_never_sent_is_not_approved(chat: SimpleChat) -> None:
    """A crash between the ending and the send, or a window that closed: no rows."""
    await chat.card()
    chat.target.sql("delete from public.channel_messages where direction = 'outbound'")
    await assert_no_yes(chat)


async def test_an_apology_sent_in_place_of_a_long_card_is_not_the_card(
    chat: SimpleChat,
) -> None:
    one_part = replace(LIMITS, reply_max_parts=1)
    await chat.card("מילים " * 300, limits=one_part)
    assert "טלפון" not in chat.bodies()[-1]  # the card did not go
    chat.later()
    chat.inbound("כן")
    chat.model.queue += [approve(), said("אציג שוב.")]
    await chat.run(limits=one_part)
    assert chat.refused() == ["card_not_shown"]
    assert chat.bookings() == 0


async def test_a_yes_written_before_the_card_and_received_late_is_no_yes(
    chat: SimpleChat,
) -> None:
    """The listener was down, or Meta retried: we receive it after the card went out,
    and the provider says it was written nine minutes before (the clock here is today's,
    as our send time is)."""
    chat.now = datetime.now(UTC)
    day = (chat.now + timedelta(days=3)).date()
    while day.weekday() != 1:  # a Tuesday, within the booking horizon
        day += timedelta(days=1)
    chat.inbound("תספורת ביום שלישי ב-10, שמי דנה כהן")
    start = at(day, 10).isoformat()
    found = propose(phone=None)
    proposed = ToolCall(
        id=found.id, name=found.name, input={**found.input, "start": start}
    )
    chat.model.queue += [asking(proposed), said("מצאתי.")]
    await chat.run()
    assert "לקבוע את התור?" in chat.bodies()[-1]
    chat.later(120)
    chat.inbound("כן", sent_ago=600)
    await asks_to_confirm(chat)
    assert chat.refused() == ["card_not_shown"] and chat.bookings() == 0


@pytest.mark.parametrize(
    "change",
    [
        ("רגע, עדיף ב-14:00 ביום רביעי. " + "כי " * 700)[:1999],  # dropped whole
        "כן " * 660 + "אבל ב-14:00" + " " * 5 + "בבקשה " * 10,  # its tail is cut
    ],
    ids=["an_older_line_is_dropped", "a_long_message_loses_its_tail"],
)
async def test_a_yes_after_words_that_were_cut_off_shows_the_card_again(
    chat: SimpleChat, change: str
) -> None:
    await chat.card()
    chat.later()
    if change.startswith("כן "):
        chat.inbound(change, sent_ago=40)
    else:
        chat.inbound(change, sent_ago=50, age=40)
        chat.inbound("כן", sent_ago=40)
    chat.model.queue += [approve(), asking(propose(phone=None)), said("")]
    await chat.run()
    assert chat.refused() == ["message_unread"] and chat.bookings() == 0


# --- a no, and what was not read ------------------------------------------------------


async def test_a_tap_on_no_books_nothing_whatever_the_model_does(
    chat: SimpleChat,
) -> None:
    await chat.card()
    chat.tap("לא")
    await asks_to_confirm(chat)
    assert chat.refused() == ["card_declined"] and chat.bookings() == 0
    assert chat.bodies()[-1].endswith(NOT_YET)


async def test_yes_then_no_in_one_burst_books_nothing(chat: SimpleChat) -> None:
    await chat.card()
    chat.tap("כן", sent_ago=40)
    chat.tap("לא", sent_ago=30)
    await asks_to_confirm(chat)
    assert chat.refused() == ["card_declined"] and chat.bookings() == 0


@pytest.mark.parametrize("kind", ["audio", "image"])
async def test_a_yes_beside_a_message_that_was_not_read_shows_the_card_again(
    chat: SimpleChat, kind: str
) -> None:
    await chat.card()
    chat.later()
    chat.inbound(None, kind=kind, handled="fixed_reply", sent_ago=50)
    chat.inbound("כן", sent_ago=40)
    chat.model.queue += [asking(propose(phone=None)), said("")]
    await chat.run()
    assert chat.refused() == ["message_unread"]
    assert chat.bookings() == 0
    assert chat.bodies()[-1].split("\n")[-1] == CARD[-1]
    # The new card was sent; a yes to it, with nothing else, books.
    chat.later()
    chat.tap("כן")
    await chat.run()
    assert chat.bookings() == 1


async def test_a_voice_note_alone_takes_the_card_down(chat: SimpleChat) -> None:
    await chat.card()
    chat.later()
    chat.inbound(None, kind="audio", handled="fixed_reply")
    await chat.run()
    chat.later()
    chat.inbound("כן")
    await asks_to_confirm(chat)
    assert chat.refused() == ["card_not_shown"] and chat.bookings() == 0


async def test_v1s_turns_carry_neither_fact(chat: SimpleChat) -> None:
    """The stored rows of a v1 turn are as before T344."""
    chat.inbound("שלום")
    chat.model.queue.append(scripted_reply(answer("שלום", facts=())))
    await chat.run(simple=None)
    chat.later()
    chat.inbound("כן")
    chat.inbound(None, kind="audio", handled="fixed_reply")  # not read
    chat.model.queue.append(scripted_reply(answer("כן?", facts=())))
    await chat.run(simple=None)
    replies = "select count(*) from public.conversation_events where kind = 'reply'"
    assert chat.number(replies) == 2  # two real turns, each with its reply
    assert (
        chat.number(
            "select count(*) from public.conversation_events where "
            "payload ?| array['reply_seen', 'unread', 'card']"
        )
        == 0
    )


async def test_the_settings_reach_the_core(chat: SimpleChat) -> None:
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום"))
    await chat.run(
        simple=SimpleSettings(effort="low", max_calls=2, max_output_tokens=3000)
    )
    (request,) = chat.model.requests
    assert (request.effort, request.max_tokens) == ("low", 3000)

# ruff: noqa: F811 - the fixtures of `test_whatsapp_turn.py` are imported by name
"""What the WhatsApp turn does when things go wrong, and the bounds that keep one
customer from holding the worker (T315 fix pass: review R1, R2, S1, Q1, Q3, QA 8).

THROWAWAY ONLY (`t315_*`), the fixtures and the `Chat` of `test_whatsapp_turn.py`. A
turn that died, a reply that was stored and never sent, a send that half went
through, two jobs for one contact at once, a customer who never stops typing, more
messages than one turn takes, a chat of 40 turns. Nothing sleeps: a turn that wants
to wait says how long (`deferred_seconds`) and the test lets that time pass."""

import asyncio
import json
from dataclasses import replace
from typing import Any

import pytest
from aibos_api.modules.channels import jobs as channel_jobs
from aibos_api.modules.channels import turn as turn_module
from aibos_api.modules.channels.fake import FakeMessaging
from aibos_api.modules.channels.port import ButtonsMessage, MessagingCode, TextMessage
from aibos_api.modules.channels.turn import MAX_ROUNDS, RECOVER_AFTER_SECONDS
from aibos_api.modules.llm import scripted_reply
from aibos_api.modules.receptionist.models import MAX_TURNS

from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    LIMITS,
    Chat,
    api_engine,
    chat,
    engine,
    said,
)

pytestmark = pytest.mark.anyio


# --- helpers: a chat that already has turns, written as the turn itself writes them ---


def seed_turn(
    chat: Chat,
    conversation: str,
    turn: int,
    *,
    sources: list[str],
    ending: dict[str, Any] | None,
    kind: str = "turn_failed",
    age: float = 0.0,
) -> None:
    """One turn of a chat: the customer's message (naming `sources`) and, when `ending`
    is given, its ending, both written `age` seconds ago."""
    seq = (turn - 1) * 2 + 1
    first = json.dumps({"text": "הודעה", "sources": sources}, ensure_ascii=False)
    chat.target.sql(
        "insert into public.conversation_events (business_id, conversation_id, seq, "
        "turn, kind, payload, message_key, created_at) values "
        f"('{chat.business}', '{conversation}', {seq}, {turn}, 'customer_message', "
        f"$j${first}$j$::jsonb, gen_random_uuid(), now() - interval '{age} seconds')"
    )
    if ending is not None:
        body = json.dumps(ending, ensure_ascii=False)
        chat.target.sql(
            "insert into public.conversation_events (business_id, conversation_id, "
            "seq, turn, kind, payload, created_at) values "
            f"('{chat.business}', '{conversation}', {seq + 1}, {turn}, '{kind}', "
            f"$j${body}$j$::jsonb, now() - interval '{age} seconds')"
        )


def seed_chat(chat: Chat) -> str:
    (made,) = chat.target.sql(
        "insert into public.conversations (business_id, snapshot_id, channel, "
        "contact_id) select a.business_id, a.snapshot_id, 'whatsapp', "
        f"'{chat.contact}' from public.active_snapshots a "
        f"where a.business_id = '{chat.business}' returning id"
    )
    return made


def reply_of(text: str) -> dict[str, Any]:
    return {
        "outcome": "answered",
        "parts": [{"kind": "text", "text": text}],
        "facts": [],
    }


def taken(chat: Chat) -> list[int]:
    """How many messages each turn's first event took, in order."""
    return [
        int(n)
        for n in chat.table(
            "select jsonb_array_length(payload -> 'sources') from "
            "public.conversation_events where kind = 'customer_message' "
            f"and business_id = '{chat.business}' order by seq"
        )
    ]


# --- R1: a turn that never ended hands its messages to the next one ---


async def test_a_turn_that_died_is_waited_for_then_closed_and_its_messages_are_answered(
    chat: Chat,
) -> None:
    first = chat.inbound("אני רוצה תור", age=300, sent_ago=300)
    conversation = seed_chat(chat)
    seed_turn(chat, conversation, 1, sources=[first], ending=None, age=30)
    second = chat.inbound("ועוד שאלה", age=40, sent_ago=40)
    chat.model.queue.append(said("הנה"))

    # Young (30 s): maybe still running. She waits, asks nothing, takes nothing.
    waiting = await chat.run()
    assert waiting.deferred_seconds == 3.0 and chat.asked() == 0
    assert chat.events() == ["1:customer_message"]

    # Dead (over 2 minutes with no ending): closed as interrupted, and BOTH messages
    # are answered, the one the dead turn had taken included. The customer who wrote
    # first is not left without an answer.
    chat.table(
        "update public.conversation_events set created_at = now() - interval '130 s'"
    )
    report = await chat.run()

    assert report.turns == 1 and chat.asked() == 1
    last = str(chat.model.requests[0].messages[-1].content)
    assert "אני רוצה תור" in last and "ועוד שאלה" in last
    assert chat.events() == [
        "1:customer_message",
        "1:turn_failed",
        "2:customer_message",
        "2:reply",
    ]
    assert chat.bodies() == ["הנה"]  # one answer, no apology for the dead turn
    assert taken(chat) == [1, 2]
    assert second in chat.table(
        "select payload -> 'sources' ->> 1 from public.conversation_events "
        "where turn = 2 and kind = 'customer_message'"
    )
    await chat.run()
    assert chat.asked() == 1 and len(chat.port.sent) == 1


async def test_a_turn_that_died_with_nothing_new_written_is_still_answered(
    chat: Chat,
) -> None:
    only = chat.inbound("שלום", age=400, sent_ago=400)
    seed_turn(chat, seed_chat(chat), 1, sources=[only], ending=None, age=200)
    chat.model.queue.append(said("שלום לך"))
    report = await chat.run()
    assert report.turns == 1 and chat.bodies() == ["שלום לך"]


# --- R2: a reply that was stored and never sent ---


async def crash_before_the_send(chat: Chat, monkeypatch: pytest.MonkeyPatch) -> None:
    """The process dies between the turn's ending and its send."""

    async def dies(*_args: Any, **_kwargs: Any) -> Any:
        raise asyncio.CancelledError

    with monkeypatch.context() as patch:
        patch.setattr(turn_module, "deliver_turn", dies)
        with pytest.raises(asyncio.CancelledError):
            await chat.run()


async def test_a_reply_stored_and_never_sent_goes_out_once_with_the_jobs_own_retry(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום לך"))
    await crash_before_the_send(chat, monkeypatch)
    assert chat.events() == ["1:customer_message", "1:reply"]
    assert chat.port.sent == [] and chat.outbound() == []

    # The retry is scheduled after RECOVER_AFTER_SECONDS (the definition says so): when
    # it runs, it sends the stored reply, without asking the model again.
    assert channel_jobs.WHATSAPP_TURN.retry_wait_seconds > RECOVER_AFTER_SECONDS
    chat.table(
        "update public.conversation_events set created_at = created_at - "
        f"interval '{channel_jobs.WHATSAPP_TURN.retry_wait_seconds} seconds'"
    )
    retry = await chat.run()
    assert retry.sent.sent == 1 and chat.bodies() == ["שלום לך"]
    assert chat.asked() == 1

    for _ in range(3):  # and never twice
        await chat.run()
    assert chat.bodies() == ["שלום לך"] and len(chat.outbound()) == 1


async def test_a_reply_that_may_still_be_sending_is_not_sent_by_a_second_job(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום לך"))
    await crash_before_the_send(chat, monkeypatch)
    await chat.run()  # the turn ended seconds ago: the first job may be sending it
    assert chat.port.sent == []


async def test_an_old_reply_is_not_sent_ahead_of_the_answer_to_what_came_after_it(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat.inbound("מה השעות?", age=100, sent_ago=100)
    chat.model.queue.append(said("אנחנו פתוחות עד שש"))
    await crash_before_the_send(chat, monkeypatch)
    chat.table(
        "update public.conversation_events set created_at = now() - interval '60 s'"
    )
    chat.inbound("ובשישי?", age=30, sent_ago=30)
    chat.model.queue.append(said("בשישי עד שתיים"))

    await chat.run()

    assert chat.bodies() == ["בשישי עד שתיים"]  # the stale answer never went out
    await chat.run()
    assert chat.bodies() == ["בשישי עד שתיים"]


async def test_a_pending_send_row_left_by_a_crash_is_unknown_and_never_sent_again(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום לך"))
    await crash_before_the_send(chat, monkeypatch)
    # The process wrote the row, then died inside the call (no result recorded).
    conversation = chat.chats()[0]
    chat.table(
        "insert into public.channel_messages (business_id, connection_id, contact_id, "
        "conversation_id, direction, kind, turn, part, delivery_status) values "
        f"('{chat.business}', '{chat.connection}', '{chat.contact}', "
        f"'{conversation}', 'outbound', 'text', 1, 1, 'pending')"
    )
    chat.table(
        "update public.conversation_events set created_at = created_at - "
        "interval '60 seconds'"
    )

    await chat.run()
    await chat.run()

    assert chat.port.sent == []
    assert chat.outbound() == ["1.1:unknown:"]


class SecondFails(FakeMessaging):
    """The first part goes out; the second raises `code` (before or after delivery), or
    an exception nobody planned for when `code` is None."""

    def __init__(self, code: MessagingCode | None) -> None:
        super().__init__()
        self._code = code
        self.calls = 0

    def _second(self) -> None:
        self.calls += 1
        if self.calls == 2:
            if self._code is None:
                raise RuntimeError("an adapter bug")
            self.fail_next(self._code)

    async def send_text(
        self,
        account_id: str,
        to: str,
        message: TextMessage,
        *,
        phone: str | None = None,
    ) -> Any:
        self._second()
        return await super().send_text(account_id, to, message, phone=phone)

    async def send_buttons(
        self,
        account_id: str,
        to: str,
        message: ButtonsMessage,
        *,
        phone: str | None = None,
    ) -> Any:
        self._second()
        return await super().send_buttons(account_id, to, message, phone=phone)


@pytest.mark.parametrize(
    ("code", "status"),
    [
        (MessagingCode.UNKNOWN, "unknown"),
        (MessagingCode.REFUSED, "failed"),
        (None, "unknown"),  # an exception nobody expected: it may have been sent
    ],
)
async def test_after_a_part_that_did_not_go_through_the_later_parts_are_never_sent(
    chat: Chat, code: MessagingCode | None, status: str
) -> None:
    chat.inbound("מה המחירים?")
    # A body over the interactive limit goes as a text first, then the choices.
    long_text = "מחירון. " + "תספורת אישה 120 שקלים. " * 60
    chat.model.queue.append(
        scripted_reply(
            json.dumps(
                {
                    "outcome": "answered",
                    "text": long_text,
                    "choices": ["לקבוע תור", "להשאיר הודעה"],
                    "facts": [],
                },
                ensure_ascii=False,
            )
        )
    )
    port = SecondFails(code)
    report = await chat.run(messaging=port)
    assert report.sent.sent == 1
    assert len(chat.outbound()) == 2
    assert chat.outbound()[0].startswith("1.1:sent:")
    assert chat.outbound()[1].startswith(f"1.2:{status}:")
    before = len(port.sent)

    # No later job sends the rest.
    chat.table(
        "update public.conversation_events set created_at = created_at - "
        "interval '60 seconds'"
    )
    for _ in range(2):
        await chat.run(messaging=port)
    assert len(port.sent) == before
    assert chat.asked() == 1


# --- Q1: two jobs for one contact at the same moment ---


async def test_two_jobs_for_one_contact_at_once_answer_once(chat: Chat) -> None:
    chat.inbound("שלום")
    chat.model.queue += [said("תשובה אחת"), said("תשובה שנייה, שלא צריכה לצאת")]
    first, second = await asyncio.gather(chat.run(), chat.run())

    assert chat.asked() == 1
    assert chat.bodies() == ["תשובה אחת"]
    assert len(chat.chats()) == 1  # not one chat for each job
    assert first.turns + second.turns == 1


# --- QA 8: the bounds ---


async def test_a_customer_who_never_stops_typing_is_answered_after_the_bound(
    chat: Chat,
) -> None:
    # A message every 2 seconds for 25 seconds: always inside the 3-second gap.
    for ago in range(25, 0, -2):
        chat.inbound(f"עוד הודעה {ago}", age=float(ago), sent_ago=float(ago))
    chat.model.queue.append(said("אני כאן"))
    report = await chat.run()
    assert report.deferred_seconds is None and report.turns == 1
    assert chat.bodies() == ["אני כאן"]


async def test_a_customer_who_is_still_typing_gets_a_wait_and_no_answer_yet(
    chat: Chat,
) -> None:
    for ago in (7, 5, 3, 1):
        chat.inbound(f"הודעה {ago}", age=float(ago), sent_ago=float(ago))
    report = await chat.run()
    assert report.turns == 0 and chat.asked() == 0
    assert report.deferred_seconds is not None and 1.9 < report.deferred_seconds <= 2.0


async def test_more_messages_than_one_turn_takes_are_answered_by_the_next_rounds(
    chat: Chat,
) -> None:
    total = turn_module.SOURCES_PER_TURN + 5
    chat.table(
        "insert into public.channel_messages (business_id, connection_id, contact_id, "
        "direction, provider_message_id, kind, handled_as, body, provider_timestamp, "
        "received_at) select "
        f"'{chat.business}', '{chat.connection}', '{chat.contact}', 'inbound', "
        "'wamid.bulk.' || n, 'text', 'turn', 'הודעה ' || n, "
        f"to_timestamp({(chat.now).timestamp()} - 600 + n), now() - interval '60 s' "
        f"from generate_series(1, {total}) as n"
    )
    chat.model.queue += [said("קיבלתי"), said("וגם את אלה")]
    report = await chat.run()
    assert report.turns == 2 and chat.asked() == 2
    assert taken(chat) == [turn_module.SOURCES_PER_TURN, 5]
    assert "הודעה 101" in str(chat.model.requests[1].messages[-1].content)
    assert "הודעה 101" not in str(chat.model.requests[0].messages[-1].content)
    await chat.run()
    assert chat.asked() == 2


async def test_a_job_that_used_its_rounds_schedules_itself_again_at_once(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One message per round: each is taken by its own turn only if the first is over
    # before the next is stored, so the test stores them between the rounds.
    chat.model.queue += [said("אחת")] * (MAX_ROUNDS + 2)
    stored = 0

    def next_message() -> None:
        nonlocal stored
        stored += 1
        chat.inbound(f"הודעה {stored}", age=30, sent_ago=30)

    async def turns_that_bring_more(*args: Any, **kwargs: Any) -> Any:
        next_message()
        return await original(*args, **kwargs)

    original = turn_module.deliver_turn
    next_message()
    monkeypatch.setattr(turn_module, "deliver_turn", turns_that_bring_more)
    report = await chat.run()
    assert report.turns == MAX_ROUNDS
    assert report.deferred_seconds == 0.0 and chat.delays[-1] == 0.0


async def test_a_chat_of_forty_turns_continues_in_a_new_one(chat: Chat) -> None:
    old = seed_chat(chat)
    for turn in range(1, MAX_TURNS + 1):
        seed_turn(
            chat,
            old,
            turn,
            sources=[f"wamid.old.{turn}"],
            ending=reply_of("תשובה"),
            kind="reply",
        )
    chat.inbound("עוד שאלה")
    chat.model.queue.append(said("הנה"))
    # Forty replies seeded "just now", with no outbound rows, are not what this test is
    # about: T320's short window, replies a day and the parts an unsent reply reserves
    # are all out of its way.
    roomy = replace(
        LIMITS,
        turns_per_window=MAX_TURNS + 1,
        replies_per_day=MAX_TURNS + 1,
        parts_per_day=(MAX_TURNS + 1) * LIMITS.reply_max_parts,
    )
    await chat.run(limits=roomy)
    chats = chat.chats()
    assert len(chats) == 2 and chats[0] == old
    assert chat.bodies() == ["הנה"]
    assert (
        chat.number(
            "select count(*) from public.conversation_events where conversation_id = "
            f"'{chats[1]}'"
        )
        == 2
    )


def test_the_jobs_retry_waits_longer_than_a_send_may_take_to_finish() -> None:
    # Recovery acts on a turn that ended RECOVER_AFTER_SECONDS ago; the retry comes
    # after that, and the adapter's own timeout (10 s in the simulator's) is below it.
    assert channel_jobs.RECOVER_AFTER_SECONDS == RECOVER_AFTER_SECONDS
    assert channel_jobs.WHATSAPP_TURN.retry_wait_seconds > RECOVER_AFTER_SECONDS
    assert RECOVER_AFTER_SECONDS > 10.0

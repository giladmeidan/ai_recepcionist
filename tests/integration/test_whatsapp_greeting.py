# ruff: noqa: F811 - the fixtures of `test_channel_tables.py` are imported by name
"""The salon's greeting reaches a WhatsApp customer (T313 F1): code puts it on the first
message of a new chat, from the version the chat is pinned to, once. `Chat` and the
throwaway database are `test_whatsapp_turn.py`'s; `received()` is what the customer got,
word for word. How the text is joined and split is `test_channels_turn.py`'s."""

import asyncio
import json
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from aibos_api.modules.channels.jobs import RECOVER_AFTER_SECONDS
from aibos_api.modules.channels.port import (
    ButtonsMessage,
    ListMessage,
    MessagingCode,
    TextMessage,
)
from aibos_api.modules.llm import scripted_reply
from aibos_api.modules.receptionist import whatsapp_texts as texts
from aibos_api.modules.snapshots.document import canonical_text, content_hash_of
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_conversations_inbox import Api, api  # noqa: F401
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_pause import HANDOFF, WANT_A_PERSON
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    Chat,
    api_engine,
    chat,
    engine,
    said,
)
from tests.integration.test_whatsapp_turn_faults import crash_before_the_send
from tests.support.booking_world import document
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

DEFAULT = "שלום, אני המזכירה הדיגיטלית של מספרת דנה. איך אפשר לעזור?"
OWN = "היי, כאן העוזרת הדיגיטלית של דנה, כיף שכתבת!"

type Make = Callable[..., Chat]


@pytest.fixture
def make(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> Make:
    return lambda **options: Chat(
        throwaway, auth_users, engine, built[1].role, **options
    )


async def say(
    chat: Chat, text: str | None, answer: str | None = None, **how: Any
) -> None:
    chat.inbound(text, **how)
    if answer is not None:
        chat.model.queue.append(said(answer))
    await chat.run()


def age_the_chat(chat: Chat, hours: int = 25) -> None:
    chat.table(
        "update public.conversation_events set created_at = created_at - "
        f"interval '{hours} hours'; update public.conversations set created_at = "
        f"created_at - interval '{hours} hours'"
    )


def age_the_endings(chat: Chat) -> None:
    chat.table(
        "update public.conversation_events set created_at = created_at - "
        f"interval '{RECOVER_AFTER_SECONDS + 5} seconds'"
    )


# --- once per chat ---


async def test_a_new_chat_opens_with_the_owners_greeting_and_the_next_turn_does_not(
    make: Make,
) -> None:
    chat = make(greeting=OWN)
    await say(chat, "כמה עולה תספורת?", "120 שקלים")
    assert chat.received() == [f"{OWN}\n\n120 שקלים"]
    assert len(chat.outbound()) == 1  # one message, not two
    await say(chat, "ומתי פתוח?", "עד חמש")
    assert chat.received()[1:] == ["עד חמש"]

    # The model never sees it: the history is the words she wrote herself, and no
    # request says anything of the greeting but the line that was there before (which
    # the owner's wishes quote).
    second = chat.model.requests[1]
    assert OWN not in str(second.messages) and "120 שקלים" in str(second.messages)
    stored = chat.table(
        "select payload::text from public.conversation_events where kind = 'reply'"
    )
    assert len(stored) == 2 and all(OWN not in line for line in stored)


async def test_a_salon_that_set_none_opens_with_the_default_and_her_name(
    chat: Chat,
) -> None:
    await say(chat, "שלום", "במה אפשר לעזור?")
    assert chat.received() == [f"{DEFAULT}\n\nבמה אפשר לעזור?"]


async def test_the_owners_text_is_cleaned_as_her_own_replies_are(make: Make) -> None:
    chat = make(greeting="**היי**,\u200b <b>כאן</b> \u202eדנה")
    await say(chat, "שלום", "במה לעזור?")
    assert chat.received() == ["היי, כאן דנה\n\nבמה לעזור?"]


async def test_a_returning_customer_whose_chat_ended_is_greeted_again(
    chat: Chat,
) -> None:
    await say(chat, "היי", "שלום")
    age_the_chat(chat)
    await say(chat, "חזרתי", "ברוכה השבה")
    assert len(chat.chats()) == 2
    assert chat.received() == [f"{DEFAULT}\n\nשלום", f"{DEFAULT}\n\nברוכה השבה"]


# --- a retry, a crash and a failed send ---


async def test_a_retried_job_never_greets_twice(chat: Chat) -> None:
    await say(chat, "היי", "שלום")
    for _ in range(3):
        await chat.run()
    age_the_endings(chat)
    await chat.run()  # old enough for the recovery to look at it
    assert chat.received() == [f"{DEFAULT}\n\nשלום"]


async def test_a_reply_recovered_after_a_crash_still_carries_it_once(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    chat.inbound("היי")
    chat.model.queue.append(said("שלום"))
    await crash_before_the_send(chat, monkeypatch)
    age_the_endings(chat)
    await chat.run()
    assert chat.received() == [f"{DEFAULT}\n\nשלום"]
    await say(chat, "עוד שאלה", "עוד תשובה")
    assert chat.received()[1:] == ["עוד תשובה"]


async def test_a_first_reply_that_may_still_be_going_out_is_not_followed_by_a_second(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another job of the contact is between the first turn's ending and its send: the
    next turn cannot know, so it does not greet."""
    chat.inbound("היי")
    chat.model.queue.append(said("שלום"))
    await crash_before_the_send(chat, monkeypatch)
    await say(chat, "עוד שאלה", "עוד תשובה")
    assert chat.received() == ["עוד תשובה"]


@pytest.mark.parametrize(
    ("code", "greeted"),
    [(MessagingCode.REFUSED, True), (MessagingCode.UNKNOWN, False)],
)
async def test_a_first_message_that_never_arrived_leaves_the_greeting_to_the_next(
    make: Make, code: MessagingCode, greeted: bool
) -> None:
    """A definite refusal reached nobody; an unknown result may have, so it counts. The
    greeting is the one of the version the CHAT is pinned to, not the live one."""
    chat = make(greeting=OWN)
    chat.port.fail_next(code)
    await say(chat, "היי", "שלום")
    go_live(chat, "ברכה של גרסה חדשה")
    await say(chat, "יש מישהו?", "כן")
    assert chat.received()[-1] == (f"{OWN}\n\nכן" if greeted else "כן")


def go_live(chat: Chat, greeting: str) -> None:
    """A second version, live from now on."""
    typed = document(greeting=greeting)
    written = canonical_text(typed.model_dump(mode="json"))
    made = uuid.uuid4()
    chat.table(
        "insert into public.snapshots (id, business_id, version, schema_version, "
        "document, content_hash, size_chars, published_by) values "
        f"('{made}', '{chat.business}', 2, {typed.schema_version}, "
        f"$doc${written}$doc$::jsonb, '{content_hash_of(written)}', {len(written)}, "
        f"'{chat.user}'); update public.active_snapshots set snapshot_id = '{made}' "
        f"where business_id = '{chat.business}'"
    )


async def test_a_chat_that_was_going_on_before_this_rule_is_not_greeted_midway(
    chat: Chat,
) -> None:
    await say(chat, "היי", "שלום")
    chat.table("update public.conversation_events set payload = payload - 'greeting'")
    await say(chat, "עוד", "תשובה")
    assert chat.received()[1:] == ["תשובה"]


# --- the longest greeting, with choices and a long reply ---


def offering(text: str, *labels: str) -> Any:
    return scripted_reply(
        json.dumps(
            {
                "outcome": "clarify",
                "text": text,
                "choices": list(labels),
                "facts": [],
            },
            ensure_ascii=False,
        )
    )


@pytest.mark.parametrize(
    ("labels", "kind"),
    [((), TextMessage), (("א", "ב"), ButtonsMessage), (("א" * 22, "ב"), ListMessage)],
)
async def test_the_longest_greeting_and_a_long_reply_all_arrive_in_whatsapps_limits(
    make: Make, labels: tuple[str, ...], kind: type
) -> None:
    """The fake port refuses what WhatsApp would: nothing here is over a limit, nothing
    is cut, and the choices come last."""
    greeting = ("ברוכים הבאים " * 30)[:299] + "."
    assert len(greeting) == 300
    reply = ("תספורת נשים עולה מאה ועשרים " * 72)[:1999] + "."  # the longest reply
    chat = make(greeting=greeting)
    chat.inbound("שלום")
    chat.model.queue.append(offering(reply, *labels))
    report = await chat.run()
    assert report.sent.failed == 0 and all(":sent:" in row for row in chat.outbound())
    assert " ".join(" ".join(chat.received()).split()) == f"{greeting} {reply}"
    assert isinstance(chat.port.sent[-1].message, kind)


# --- a first reply that code wrote ---


async def test_a_voice_note_first_gets_the_greeting_and_the_fixed_line(
    chat: Chat,
) -> None:
    await say(chat, None, kind="audio", handled="fixed_reply")
    assert chat.received() == [f"{DEFAULT}\n\n{texts.NON_TEXT['he']}"]
    await say(chat, "אז בכתב", "בשמחה")
    assert chat.received()[1:] == ["בשמחה"]


async def test_a_first_turn_that_fails_apologises_after_the_greeting(
    chat: Chat,
) -> None:
    chat.inbound("שלום")
    await chat.run(llm=None)
    assert chat.received() == [f"{DEFAULT}\n\n{texts.FAILURE['he']}"]


async def test_a_handoff_first_gets_the_greeting_and_the_silence_after_it_none(
    chat: Chat,
) -> None:
    chat.inbound(WANT_A_PERSON)
    chat.model.queue += [asking(HANDOFF), said("העברתי לצוות", outcome="handed_off")]
    await chat.run()
    await say(chat, "יש מישהו?")  # paused: taken in silence
    assert chat.received() == [f"{DEFAULT}\n\nהעברתי לצוות"]


# --- what the owner reads in "שיחות" ---


async def test_the_owner_sees_the_greeting_on_the_message_that_carried_it(
    api: Api,
) -> None:
    world = api.world
    world.port.fail_next(MessagingCode.REFUSED)
    await say(world, "היי", "שלום")  # reached nobody, greeting included
    await say(world, "יש מישהו?", "כן")
    await say(world, "מצוין", "במה לעזור?")
    (chat_id,) = world.chats()
    seen = (await api.call("GET", f"/conversations/{chat_id}/inbox")).json()
    assert [t["greeting"] for t in seen["turns"]] == [None, DEFAULT, None]
    # Her own words stay her own words.
    assert seen["turns"][1]["reply"]["parts"] == [{"type": "text", "text": "כן"}]


async def test_two_jobs_at_once_greet_once(chat: Chat) -> None:
    chat.inbound("היי")
    chat.model.queue.append(said("שלום"))
    await asyncio.gather(chat.run(), chat.run())
    assert chat.received() == [f"{DEFAULT}\n\nשלום"]

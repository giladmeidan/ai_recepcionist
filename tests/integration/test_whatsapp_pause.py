# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""A handoff pauses her on that WhatsApp chat (T309 step 2, ADR-042), on a throwaway
database: the worker's real turn, the fake port, a scripted model. Time is the
database's: a test "waits" by ageing every row it wrote (`age_all`), so a day passes in
no time and the turn still reads it by `now()` as it does for real.

What is pinned (the brief's criteria): 1 a handoff's own reply goes out once and the
batches after it are silent `paused` records that call no model, 2 a voice note, a
repeated text, a late message and a flood send nothing (also through `recover` and a
retry) and 60 batches stay in one chat, 3 after a resume her next message starts a new
chat, 4 a paused chat idle for a day ends (Q3) and the handoff stays, 5 the
contact-limit line writes a `contact_limit` handoff and pauses her (Q4), 6 a handoff in
the playground or a simulation pauses nothing. Also: every reader of an outbound row
accepts the null turn of a staff reply, and a staff reply is no T320 count. The cassette
replays of criterion 6 are `test_receptionist_cassettes.py`,
`test_whatsapp_cassettes.py` and `test_simulation_cassettes.py`, unchanged."""

import json
import uuid
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.core.db import create_session_factory
from aibos_api.modules.channels.jobs import RECOVER_AFTER_SECONDS
from aibos_api.modules.channels.store import apply_status
from aibos_api.modules.channels.turn import (
    cap_line_told,
    read_contact_counts,
)
from aibos_api.modules.channels.updates import StatusUpdate
from aibos_api.modules.channels.usage_reads import sent_part_ids
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.llm import ToolCall
from aibos_api.modules.receptionist import Inbound, run_turn, start_conversation
from aibos_api.modules.receptionist import whatsapp_texts as texts

from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_turn import (  # noqa: F401 - fixtures
    LIMITS,
    PRIVATE_TEXT,
    Chat,
    api_engine,
    chat,
    engine,
    said,
)

pytestmark = pytest.mark.anyio

HANDOFF = ToolCall(
    id="toolu_1",
    name="handoff_to_human",
    input={"reason": "customer_requested", "summary": "רוצה לדבר עם בן אדם"},
)
WANT_A_PERSON = "אני רוצה לדבר עם בן אדם"
LONG = "מה השעות שלכם ביום שישי בבוקר"  # over the duplicate's 20 characters


# --- helpers ------------------------------------------------------------------------


def age_all(world: Chat, seconds: float) -> None:
    """Move everything the turn reads back in time."""
    world.table(
        "update public.channel_messages set received_at = received_at - "
        f"interval '{seconds} seconds'; "
        "update public.conversation_events set created_at = created_at - "
        f"interval '{seconds} seconds'; "
        "update public.conversations set created_at = created_at - "
        f"interval '{seconds} seconds'; "
        "update public.llm_calls set created_at = created_at - "
        f"interval '{seconds} seconds'"
    )


async def handed_off(world: Chat, **changes: Any) -> None:
    """The customer asks for a person and the model hands off: her one reply."""
    world.inbound(WANT_A_PERSON)
    world.model.queue += [asking(HANDOFF), said("העברתי לצוות", outcome="handed_off")]
    await world.run(**changes)


def resume(world: Chat, conversation: str) -> None:
    """What step 3's route writes (the owner gave the chat back), as `postgres`."""
    world.table(
        "insert into public.conversation_resumes (business_id, conversation_id, "
        f"resumed_by) values ('{world.business}', '{conversation}', '{world.user}')"
    )


def paused_turns(world: Chat) -> list[str]:
    return world.table(
        "select turn from public.conversation_events "
        f"where business_id = '{world.business}' and kind = 'turn_failed' "
        "and payload ->> 'code' = 'paused' order by turn"
    )


def spent_rows(world: Chat) -> int:
    return world.number(
        f"select count(*) from public.llm_calls where business_id = '{world.business}'"
    )


def outbound_rows(world: Chat) -> int:
    return world.number(
        "select count(*) from public.channel_messages "
        f"where business_id = '{world.business}' and direction = 'outbound'"
    )


def taken_once(world: Chat) -> None:
    """Every inbound message is in the `sources` of exactly one turn."""
    inbound = world.table(
        "select provider_message_id from public.channel_messages "
        f"where business_id = '{world.business}' and direction = 'inbound' order by 1"
    )
    taken = world.table(
        "select jsonb_array_elements_text(payload -> 'sources') "
        "from public.conversation_events "
        f"where business_id = '{world.business}' and kind = 'customer_message' "
        "order by 1"
    )
    assert taken == inbound


async def silent_batches(world: Chat, *messages: str, **changes: Any) -> None:
    """One batch per message: each is written, a job runs, and nothing may be asked or
    sent."""
    for body in messages:
        world.inbound(body)
        await world.run(quiet_gap_seconds=0.0, **changes)


# --- criterion 1 --------------------------------------------------------------------


async def test_the_handoff_reply_goes_out_once_and_later_batches_are_silent_records(
    chat: Chat,
) -> None:
    await handed_off(chat)
    assert chat.bodies() == ["העברתי לצוות"]
    asked, calls, rows = chat.asked(), spent_rows(chat), outbound_rows(chat)
    assert paused_turns(chat) == []

    await silent_batches(chat, "יש מישהו?", "היי???", "תודה רבה")

    assert (chat.asked(), spent_rows(chat), outbound_rows(chat)) == (asked, calls, rows)
    assert chat.bodies() == ["העברתי לצוות"] and len(chat.port.sent) == 1
    assert paused_turns(chat) == ["2", "3", "4"]  # one closed record per batch
    assert len(chat.chats()) == 1  # in her chat, not a new one
    taken_once(chat)
    # Each is one silent closed record: no apology, no line, no cap or contact audit.
    assert chat.table(
        "select kind || ':' || coalesce(payload ->> 'code', '') "
        "from public.conversation_events where turn = 3 order by seq"
    ) == ["customer_message:", "turn_failed:paused"]
    assert chat.audited() == []


async def test_a_refused_hand_over_pauses_nothing_and_she_goes_on(chat: Chat) -> None:
    """T343: a summary with no Hebrew letter ("placeholder") is no hand-over."""
    mistaken = HANDOFF.model_copy(
        update={"input": {"reason": "customer_requested", "summary": "placeholder"}}
    )
    chat.inbound("היי, אפשר לקבוע תור?")
    chat.model.queue += [asking(mistaken), said("בשמחה, לאיזה יום?")]
    await chat.run()
    chat.inbound("ליום שלישי")
    chat.model.queue += [said("באיזו שעה?")]
    await chat.run(quiet_gap_seconds=0.0)

    assert chat.bodies() == ["בשמחה, לאיזה יום?", "באיזו שעה?"]
    assert chat.number("select count(*) from public.handoffs") == 0
    assert paused_turns(chat) == []


# --- criterion 2 --------------------------------------------------------------------


async def test_a_voice_note_a_repeat_a_late_message_and_a_flood_send_nothing(
    chat: Chat,
) -> None:
    tight = replace(
        LIMITS,
        turns_per_window=1,
        replies_per_day=1,
        parts_per_day=2,
        reply_max_parts=1,
    )
    await handed_off(chat, limits=tight)
    asked, rows = chat.asked(), outbound_rows(chat)

    chat.inbound(None, kind="audio", handled="fixed_reply")  # a voice note
    await chat.run(limits=tight, quiet_gap_seconds=0.0)
    await silent_batches(chat, LONG, LONG, LONG, limits=tight)  # the same words again
    chat.inbound("הודעה ישנה", sent_ago=3 * 24 * 3600, age=60)  # past the window
    await chat.run(limits=tight, quiet_gap_seconds=0.0)
    for n in range(12):  # a flood past every one of the limits
        chat.inbound(f"הצפה {n}")
    await chat.run(limits=tight, quiet_gap_seconds=0.0)

    assert (chat.asked(), outbound_rows(chat)) == (asked, rows)
    assert len(chat.port.sent) == 1
    assert chat.bodies() == ["העברתי לצוות"]
    assert chat.audited() == []  # no contact_* or window line, no cap
    taken_once(chat)
    assert chat.table(
        "select count(*) from public.conversation_events "
        "where kind = 'turn_failed' and payload ->> 'code' <> 'paused'"
    ) == ["0"]

    # `recover` and a job retry: the paused record is old enough to be looked at again,
    # and still nothing is sent.
    age_all(chat, RECOVER_AFTER_SECONDS + 5)
    for _ in range(2):
        again = await chat.run(limits=tight)
        assert (again.sent.sent, again.turns) == (0, 0)
    assert (chat.asked(), outbound_rows(chat), len(chat.port.sent)) == (asked, rows, 1)


async def test_sixty_batches_stay_in_the_paused_chat(chat: Chat) -> None:
    await handed_off(chat)
    for n in range(60):
        chat.inbound(f"עוד הודעה {n}")
        await chat.run(quiet_gap_seconds=0.0)
    assert len(chat.chats()) == 1  # past the 40-turn rule, still one chat
    assert len(paused_turns(chat)) == 60
    assert (
        chat.number(
            "select max(turn) from public.conversation_events "
            f"where business_id = '{chat.business}'"
        )
        == 61
    )
    assert len(chat.port.sent) == 1 and chat.asked() == 2
    taken_once(chat)


# --- criteria 3 and 4 ---------------------------------------------------------------


async def test_after_a_resume_her_next_message_starts_a_new_chat_and_is_answered(
    chat: Chat,
) -> None:
    await handed_off(chat)
    await silent_batches(chat, f"בינתיים {PRIVATE_TEXT}")
    (first,) = chat.chats()
    resume(chat, first)
    # A newer version goes live during the pause: the new chat is on it.
    chat.table(
        "insert into public.snapshots (id, business_id, version, schema_version, "
        "document, content_hash, size_chars, published_by) select gen_random_uuid(), "
        f"business_id, 2, schema_version, document, content_hash, size_chars, "
        f"published_by from public.snapshots where business_id = '{chat.business}'; "
        "update public.active_snapshots set snapshot_id = (select id from "
        f"public.snapshots where business_id = '{chat.business}' and version = 2) "
        f"where business_id = '{chat.business}'"
    )
    chat.inbound("שלום, חזרתי")
    chat.model.queue.append(said("שלום, איך אפשר לעזור?"))
    asked = chat.asked()

    await chat.run()

    assert chat.asked() == asked + 1
    assert chat.bodies() == ["העברתי לצוות", "שלום, איך אפשר לעזור?"]
    assert len(chat.chats()) == 2
    assert chat.table(
        "select v.version from public.conversations c join public.snapshots v "
        "on v.business_id = c.business_id and v.id = c.snapshot_id "
        f"where c.business_id = '{chat.business}' order by c.created_at, c.id"
    ) == ["1", "2"]
    # She is given nothing of the pause: not her words, not the handoff.
    request = str(chat.model.requests[-1].messages)
    assert "שלום, חזרתי" in request
    assert PRIVATE_TEXT not in request and WANT_A_PERSON not in request
    taken_once(chat)


async def test_a_paused_chat_idle_for_a_day_ends_and_the_handoff_stays(
    chat: Chat,
) -> None:
    await handed_off(chat)
    await silent_batches(chat, "יש מישהו?")
    age_all(chat, 25 * 3600)
    chat.inbound("שלום שוב", sent_ago=30)
    chat.model.queue.append(said("שלום!"))

    await chat.run()

    assert chat.bodies() == ["העברתי לצוות", "שלום!"]
    assert len(chat.chats()) == 2
    assert chat.number("select count(*) from public.handoffs") == 1  # still listed
    assert chat.number("select count(*) from public.conversation_resumes") == 0


async def test_a_chat_that_is_not_idle_stays_paused_however_many_days_the_pause_lasts(
    chat: Chat,
) -> None:
    """Q3: silent records are messages from her too; each restarts the 24 hours."""
    await handed_off(chat)
    for _ in range(3):
        age_all(chat, 20 * 3600)
        await silent_batches(chat, "מישהו שם?")
    assert len(chat.chats()) == 1 and len(paused_turns(chat)) == 3
    assert len(chat.port.sent) == 1


# --- criterion 5 --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "changes"),
    [
        ("contact_cap", {"replies_per_day": 1}),
        ("contact_parts", {"parts_per_day": 4}),
        ("contact_budget", {"contact_spend_share": Decimal("0.000001")}),
    ],
)
async def test_the_contact_limit_line_writes_a_handoff_and_pauses_her(
    chat: Chat, code: str, changes: dict[str, Any]
) -> None:
    """Each of the three limits of one contact (T320) that tells her once writes the
    same handoff and pauses her."""
    one = replace(LIMITS, **changes)
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום, במה אפשר לעזור?"))
    await chat.run(limits=one)

    chat.inbound(f"שאלה נוספת {PRIVATE_TEXT}")
    await chat.run(limits=one)  # the limit: one polite line, and now a person is asked

    assert chat.table(
        "select payload ->> 'code' from public.conversation_events "
        "where kind = 'turn_failed'"
    ) == [code]
    assert chat.bodies() == ["שלום, במה אפשר לעזור?", texts.CONTACT_LIMIT["he"]]
    (row,) = chat.table(
        "select reason || '|' || summary from public.handoffs "
        f"where business_id = '{chat.business}'"
    )
    reason, summary = row.split("|", 1)
    assert reason == "contact_limit"
    assert PRIVATE_TEXT not in summary and summary  # fixed, from code
    (audit,) = chat.table(
        "select payload::text from public.audit_events "
        "where action = 'handoff.requested'"
    )
    assert json.loads(audit) == {"reason": "contact_limit", "source": "code"}
    assert chat.table(
        "select target_type from public.audit_events where action = 'handoff.requested'"
    ) == ["handoff"]
    asked, rows = chat.asked(), outbound_rows(chat)

    await silent_batches(chat, "מישהו?", "הלו", limits=one)  # she is paused now

    assert (chat.asked(), outbound_rows(chat)) == (asked, rows)
    assert len(paused_turns(chat)) == 2
    assert chat.number("select count(*) from public.handoffs") == 1  # none is added
    assert (
        chat.number(
            "select count(*) from public.audit_events "
            "where action = 'handoff.requested'"
        )
        == 1
    )


async def test_a_silent_limit_stop_writes_no_handoff(chat: Chat) -> None:
    """After a resume the contact is not told twice in the roll: the stop is silent
    (`notify` false) and no person is asked again; the new chat is not paused."""
    one = replace(LIMITS, replies_per_day=1)
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום"))
    await chat.run(limits=one)
    chat.inbound("עוד")
    await chat.run(limits=one)  # told, handoff, paused
    (first,) = chat.chats()
    resume(chat, first)
    chat.inbound("ועוד אחת")
    await chat.run(limits=one)

    assert chat.number("select count(*) from public.handoffs") == 1
    assert len(chat.chats()) == 2
    assert chat.bodies().count(texts.CONTACT_LIMIT["he"]) == 1
    assert paused_turns(chat) == []  # the new chat is not paused


async def test_a_business_cap_stop_is_not_a_handoff(chat: Chat) -> None:
    """Only the contact's own limits ask for a person: the business's day cap is the
    platform's, the line says so and nobody is waiting."""
    tiny = replace(LIMITS, business_cap_usd=LIMITS.business_cap_usd * 0)
    chat.inbound("שלום")
    await chat.run(limits=tiny)
    assert chat.number("select count(*) from public.handoffs") == 0
    assert paused_turns(chat) == []


# --- criterion 6 --------------------------------------------------------------------


async def test_a_handoff_in_the_playground_or_a_simulation_pauses_nothing(
    chat: Chat,
) -> None:
    sessions = create_session_factory(chat.api_engine)

    def as_member() -> Any:
        return user_session_scope(sessions, UserContext(user_id=chat.user))

    async with as_member() as session:
        playground = (
            await start_conversation(session, chat.business, channel="playground")
        ).conversation_id

    async def says(text: str) -> Any:
        return await run_turn(
            as_member,
            chat.model.runner(),
            chat.business,
            Inbound(
                conversation_id=playground,
                channel="playground",
                message_key=uuid.uuid4(),
                text=text,
            ),
            clock=lambda: chat.now,
        )

    chat.model.queue += [asking(HANDOFF), said("מעבירה", outcome="handed_off")]
    await says(WANT_A_PERSON)
    assert chat.number("select count(*) from public.handoffs") == 1
    # She goes on answering in the playground chat (no pause there)...
    chat.model.queue.append(said("כן, אני כאן"))
    again = await says("אפשר עוד שאלה?")
    assert again.reply is not None and again.reply.parts
    # ... and a handoff of a simulation chat, of the same business, stops no customer.
    simulated = chat.table(
        "insert into public.conversations (business_id, snapshot_id, channel) "
        f"select business_id, snapshot_id, 'simulation' from public.conversations "
        f"where id = '{playground}' returning id"
    )[0]
    chat.table(
        "insert into public.handoffs (business_id, conversation_id, reason, summary) "
        f"values ('{chat.business}', '{simulated}', 'customer_requested', 'x')"
    )
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום, במה אפשר לעזור?"))

    await chat.run()

    assert chat.bodies() == ["שלום, במה אפשר לעזור?"]
    assert paused_turns(chat) == []


# --- the readers of an outbound row accept the null turn of a staff reply ----------


def staff_reply_row(world: Chat, conversation: str, provider_id: str) -> str:
    """A staff reply as step 4 will write it: no turn, no part, `staff_reply_id` set."""
    reply = world.table(
        "insert into public.staff_replies (business_id, conversation_id, author_id, "
        f"body, client_key) values ('{world.business}', '{conversation}', "
        f"'{world.user}', 'תשובה מהצוות', 'k1') returning id"
    )[0]
    return world.table(
        "insert into public.channel_messages (business_id, connection_id, contact_id, "
        "conversation_id, direction, kind, delivery_status, provider_message_id, "
        "staff_reply_id) values "
        f"('{world.business}', '{world.connection}', '{world.contact}', "
        f"'{conversation}', 'outbound', 'text', 'sent', '{provider_id}', '{reply}') "
        "returning id"
    )[0]


async def test_a_staff_reply_is_no_part_and_no_reply_of_the_limits_and_breaks_no_reader(
    chat: Chat,
) -> None:
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום"))
    await chat.run()
    (conversation,) = chat.chats()
    before = chat.number("select count(*) from public.channel_messages")
    async with chat.scope.side(chat.business) as session:
        counts_before = await read_contact_counts(
            session,
            chat.business,
            chat.contact,
            uuid.UUID(conversation),
            LIMITS,
            typed_text="שלום שלום שלום שלום שלום",
        )
    row = staff_reply_row(chat, conversation, "wamid.staff.1")
    assert chat.number("select count(*) from public.channel_messages") == before + 1

    async with chat.scope.side(chat.business) as session:
        # `_COUNTS` and `_LAST_REPLIES`: neither a part nor a reply of the contact
        counts = await read_contact_counts(
            session,
            chat.business,
            chat.contact,
            uuid.UUID(conversation),
            LIMITS,
            typed_text="שלום שלום שלום שלום שלום",
        )
        assert replace(counts, oldest_turn_age_seconds=None) == replace(
            counts_before, oldest_turn_age_seconds=None
        )
        assert counts.parts == 1 and counts.replies == 1
        # `_CAP_TOLD`, at the claim (turn null) and at the send (a turn)
        assert not await cap_line_told(
            session, chat.business, uuid.UUID(conversation), 86400.0
        )
        assert not await cap_line_told(
            session, chat.business, uuid.UUID(conversation), 86400.0, 1
        )
        # `store.apply_status`: a delivery status moves the staff row forward
        moved = await apply_status(
            session,
            chat.business,
            StatusUpdate("wamid.staff.1", "delivered", chat.now),
        )
        assert moved
        # the billing reconciliation's reader lists it by id
        now = chat.now
        listed = await sent_part_ids(
            session,
            chat.business,
            now - timedelta(days=3650),
            now + timedelta(days=3650),
        )
        assert row in listed
    assert chat.table(
        f"select delivery_status from public.channel_messages where id = '{row}'"
    ) == ["delivered"]
    # and a job that runs with the row there answers the next message as before
    chat.inbound("עוד שאלה")
    chat.model.queue.append(said("בבקשה"))
    await chat.run()
    assert chat.bodies() == ["שלום", "בבקשה"]

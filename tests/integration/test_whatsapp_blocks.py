# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""A blocked contact is held, never answered (T321 step 2, ADR-043), on a throwaway
database: the real webhook route and door, the worker's real turn, the fake port, a
scripted model. Time is the database's: rows are placed in the past with `age`, and a
block is a row of `contact_blocks` written as `postgres` (the owner's route is step 3).

What is pinned (the brief's criteria): 6 a blocked contact's text, tap, voice note and
picture through the signed webhook are stored and wake no job, and a job that runs for
her asks no model, calls no tool, writes no event and sends nothing; 7 messages stored
and queued before the block, a T320 throttle wait and a staff reply are all answered
nothing (the reply's row says `contact_blocked_at_send`); 8 after an unblock her next
message is answered once and what she wrote while blocked (or was waiting at the block)
is never answered, also through a job retry and `recover`; 9 a message racing a block
is held or answered, never both, and a turn running at the block sends its one reply;
10 a paused chat or a contact stopped by a limit gets no new record from a flood after
a block; 15 no text, phone or user id reaches a log or an audit payload. The tenant
case (blocked in A, written to B) is in the webhook test below."""

import asyncio
import json
import logging
import uuid
from dataclasses import replace

import pytest
from aibos_api.modules.channels import Customer, Delivery
from aibos_api.modules.channels import jobs as channel_jobs
from aibos_api.modules.channels.jobs import RECOVER_AFTER_SECONDS
from aibos_api.modules.channels.webhook import Outcome, handle_body
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_conversations_inbox import (
    ContactLock,
    settle,
)
from tests.integration.test_whatsapp_pause import (
    age_all,
    handed_off,
    outbound_rows,
    paused_turns,
    spent_rows,
)
from tests.integration.test_whatsapp_turn import (  # noqa: F401 - fixtures
    LIMITS,
    PRIVATE_TEXT,
    USER_ID,
    VERIFIED_PHONE,
    Chat,
    api_engine,
    chat,
    engine,
    said,
)
from tests.integration.test_whatsapp_turn_faults import crash_before_the_send
from tests.integration.test_whatsapp_webhook import (  # noqa: F401 - fixtures
    HEBREW,
    Rig,
    rig,
    world,
)

pytestmark = pytest.mark.anyio

HELD = "contact_blocked"
HELD_AT_SEND = "contact_blocked_at_send"
# `blocked_by` has no foreign key: the owner's id as the route will write it.
AUTHOR = uuid.uuid4()


# --- the block, as the owner's route will write it (step 3), as `postgres` -----------


def block(world: Chat, *, reason: str = "'spam'") -> None:
    world.table(
        "insert into public.contact_blocks (business_id, contact_id, reason, "
        f"blocked_by) values ('{world.business}', '{world.contact}', {reason}, "
        f"'{world.user}')"
    )


def unblock(world: Chat) -> None:
    world.table(
        "update public.contact_blocks set unblocked_at = now(), "
        f"unblocked_by = '{world.user}' where business_id = '{world.business}' "
        f"and contact_id = '{world.contact}' and unblocked_at is null"
    )


def nothing_happened(world: Chat) -> tuple[int, int, int, int, int, int]:
    """Everything a turn writes or spends: model asks, `llm_calls`, tool calls, the
    chat's events, its conversations and the outbound rows."""
    return (
        world.asked(),
        spent_rows(world),
        world.number(
            "select count(*) from public.tool_invocations "
            f"where business_id = '{world.business}'"
        ),
        world.number(
            "select count(*) from public.conversation_events "
            f"where business_id = '{world.business}'"
        ),
        world.number(
            "select count(*) from public.conversations "
            f"where business_id = '{world.business}'"
        ),
        outbound_rows(world),
    )


def audits(world: Chat) -> list[str]:
    """The payload of every `channel.message_skipped`, as the reason and its keys."""
    return world.table(
        "select (payload ->> 'reason') || ':' || (select string_agg(k, ',' order by k) "
        "from jsonb_object_keys(payload) k) from public.audit_events "
        f"where business_id = '{world.business}' "
        "and action = 'channel.message_skipped' order by created_at"
    )


def sources_of_turns(world: Chat) -> list[list[str]]:
    return [
        row.split(",")
        for row in world.table(
            "select (select string_agg(s, ',' order by s) from "
            "jsonb_array_elements_text(payload -> 'sources') s) "
            "from public.conversation_events "
            f"where business_id = '{world.business}' and kind = 'customer_message' "
            "order by turn"
        )
    ]


def taken(world: Chat) -> list[str]:
    """Every provider id some turn took."""
    return [pid for sources in sources_of_turns(world) for pid in sources]


def second_contact(world: Chat) -> uuid.UUID:
    """Another customer of the same business (no phone), with her own user id."""
    (made,) = world.table(
        f"insert into public.contacts (business_id) values ('{world.business}') "
        "returning id"
    )
    world.table(
        "insert into public.contact_identities (business_id, channel, "
        f"provider_user_id, contact_id) values ('{world.business}', 'whatsapp', "
        f"'IL.2222', '{made}')"
    )
    return uuid.UUID(made)


async def test_one_contacts_block_and_unblock_leave_another_of_the_business_answered(
    chat: Chat,
) -> None:
    """Q1 of T321's review: the block and the unblock key on the contact. Dropping that
    predicate would silence the whole business, or hide a neighbour's waiting
    messages."""
    other = second_contact(chat)
    chat.inbound("שלום, כמה עולה תספורת?")
    chat.inbound("ומה השעות שלכם?", contact=other)
    block(chat)  # contact X

    chat.model.queue.append(said("אנחנו פתוחים", outcome="answered"))
    answered = await chat.run(contact=other, quiet_gap_seconds=0.0)
    held = await chat.run(quiet_gap_seconds=0.0)  # X: nothing

    assert (answered.turns, held.turns) == (1, 0)
    assert chat.bodies() == ["אנחנו פתוחים"] and chat.asked() == 1

    # Y writes again and waits; X is unblocked at once: Y's waiting message is still
    # answered, not hidden by X's `unblocked_at`.
    waiting = chat.inbound("ועוד שאלה", contact=other, age=5)
    unblock(chat)
    chat.model.queue.append(said("בשמחה", outcome="answered"))
    again = await chat.run(contact=other, quiet_gap_seconds=0.0)

    assert again.turns == 1 and chat.bodies()[-1] == "בשמחה"
    assert waiting in taken(chat)


# --- criteria 6 and 7: a job that runs for a blocked contact ---------------------


async def test_a_job_that_runs_for_a_blocked_contact_asks_nothing_and_sends_nothing(
    chat: Chat, caplog: pytest.LogCaptureFixture
) -> None:
    ids = [
        chat.inbound(f"שלום {PRIVATE_TEXT}, כמה עולה תספורת?"),
        chat.inbound("מחר 10:00", kind="button_reply", reply_id="slot:1"),
        chat.inbound(None, kind="audio", handled="fixed_reply"),
        chat.inbound(None, kind="image", handled="fixed_reply"),
    ]
    block(chat)  # after they were stored (and their job queued), before it runs
    before = nothing_happened(chat)
    caplog.set_level(logging.DEBUG)

    report = await chat.run(quiet_gap_seconds=0.0)

    assert (report.turns, report.closed_turns, report.deferred_seconds) == (0, 0, None)
    assert nothing_happened(chat) == before == (0, 0, 0, 0, 0, 0)
    assert chat.port.sent == [] and chat.bodies() == []
    # They are all still there, readable.
    assert chat.table(
        "select provider_message_id from public.channel_messages "
        f"where business_id = '{chat.business}' and direction = 'inbound' order by 1"
    ) == sorted(ids)
    # One audit event, ids and codes only (criterion 15).
    assert audits(chat) == [f"{HELD}:channel,contact_id,reason"]
    written = caplog.text + "".join(
        chat.table("select payload::text from public.audit_events")
    )
    for secret in (PRIVATE_TEXT, VERIFIED_PHONE, USER_ID, *ids):
        assert secret not in written


@pytest.mark.parametrize("blocked", [False, True])
async def test_a_throttle_wait_is_no_wait_and_no_record_for_a_blocked_contact(
    chat: Chat, blocked: bool
) -> None:
    tight = replace(LIMITS, turns_per_window=1)
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום לך"))
    await chat.run(limits=tight, quiet_gap_seconds=0.0)
    chat.inbound("ועוד שאלה")
    if blocked:
        block(chat)
    before = nothing_happened(chat)

    report = await chat.run(limits=tight, quiet_gap_seconds=0.0)

    if blocked:
        assert report.deferred_seconds is None  # no T320 wait: nothing comes back
        assert nothing_happened(chat) == before
        assert audits(chat) == [f"{HELD}:channel,contact_id,reason"]
    else:  # the control: the same message waits for the window to free
        assert report.deferred_seconds is not None and report.deferred_seconds > 0
        assert audits(chat)[0].startswith("contact_throttled:")
    assert chat.bodies() == ["שלום לך"]


@pytest.mark.parametrize("blocked", [False, True])
async def test_a_staff_reply_written_before_the_block_is_not_sent_and_says_so(
    chat: Chat, blocked: bool
) -> None:
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום לך"))
    await chat.run(quiet_gap_seconds=0.0)
    (conversation,) = chat.chats()
    chat.table(
        "insert into public.staff_replies (business_id, conversation_id, author_id, "
        f"body, client_key) values ('{chat.business}', '{conversation}', "
        f"'{chat.user}', 'תשובה מהצוות', 'k1')"
    )
    if blocked:
        block(chat)
    sent = len(chat.port.sent)

    report = await chat.run(quiet_gap_seconds=0.0)

    row = chat.table(
        "select m.delivery_status || '|' || coalesce(m.delivery_error_code, '') "
        "from public.staff_replies r join public.channel_messages m "
        "on m.business_id = r.business_id and m.staff_reply_id = r.id "
        f"where r.business_id = '{chat.business}'"
    )
    if blocked:
        assert row == [f"failed|{HELD_AT_SEND}"]
        assert (report.sent.sent, len(chat.port.sent)) == (0, sent)
        assert audits(chat) == [f"{HELD_AT_SEND}:channel,conversation_id,reason"]
    else:  # the control: the same reply goes out
        assert report.sent.sent == 1 and len(chat.port.sent) == sent + 1
        assert row[0].startswith("sent|")
        assert audits(chat) == []


@pytest.mark.parametrize("blocked", [False, True])
async def test_recover_sends_a_lost_reply_to_nobody_blocked(
    chat: Chat, monkeypatch: pytest.MonkeyPatch, blocked: bool
) -> None:
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום לך"))
    await crash_before_the_send(chat, monkeypatch)
    assert chat.port.sent == []
    if blocked:
        block(chat)
    chat.table(
        "update public.conversation_events set created_at = created_at - "
        f"interval '{channel_jobs.WHATSAPP_TURN.retry_wait_seconds} seconds'"
    )

    for _ in range(2):  # the job's retry, and another
        await chat.run(quiet_gap_seconds=0.0)

    assert chat.bodies() == ([] if blocked else ["שלום לך"])
    assert chat.asked() == 1  # never asked again


# --- criterion 8: after an unblock ---------------------------------------------------


async def test_after_an_unblock_only_her_next_message_is_answered_and_once(
    chat: Chat,
) -> None:
    waiting = chat.inbound("הודעה שחיכתה", age=90)  # stored, its job not yet run
    block(chat)
    held = [chat.inbound("בזמן החסימה 1"), chat.inbound("בזמן החסימה 2")]
    held.append(chat.inbound(None, kind="audio", handled="fixed_reply"))
    await chat.run(quiet_gap_seconds=0.0)
    assert nothing_happened(chat) == (0,) * 6
    unblock(chat)
    chat.model.queue.append(said("שלום לך"))

    mine = chat.inbound("סוף סוף", age=0)  # after the unblock
    report = await chat.run(quiet_gap_seconds=0.0)

    assert (report.turns, chat.bodies()) == (1, ["שלום לך"])
    # Only what she wrote after the unblock is in the turn, and the model was shown only
    # that.
    assert sources_of_turns(chat) == [[mine]]
    asked = str(chat.model.requests[0].messages[-1].content)
    assert "סוף סוף" in asked
    assert not any(words in asked for words in ("הודעה שחיכתה", "בזמן החסימה"))
    # A retry, a recovery and another job answer none of the held ones either.
    sent, rows = len(chat.port.sent), outbound_rows(chat)
    await chat.run(quiet_gap_seconds=0.0)
    age_all(chat, RECOVER_AFTER_SECONDS + 5)
    await chat.run(quiet_gap_seconds=0.0)
    assert (len(chat.port.sent), outbound_rows(chat), chat.asked()) == (sent, rows, 1)
    assert waiting not in taken(chat)
    assert not set(held) & set(taken(chat))


async def test_a_second_block_and_unblock_hold_what_came_between_too(
    chat: Chat,
) -> None:
    first = chat.inbound("לפני הכול", age=120)
    block(chat)
    unblock(chat)
    chat.model.queue.append(said("שלום לך"))
    second = chat.inbound("אחרי החסימה הראשונה", age=0)
    await chat.run(quiet_gap_seconds=0.0)
    assert sources_of_turns(chat) == [[second]]  # `first` was waiting at the block

    block(chat)
    third = chat.inbound("בזמן החסימה השנייה", age=0)
    await chat.run(quiet_gap_seconds=0.0)
    unblock(chat)
    chat.model.queue.append(said("עוד תשובה"))
    fourth = chat.inbound("אחרי השנייה", age=0)
    await chat.run(quiet_gap_seconds=0.0)

    assert sources_of_turns(chat) == [[second], [fourth]]
    assert chat.bodies() == ["שלום לך", "עוד תשובה"]
    assert first not in taken(chat)
    assert third not in taken(chat)


# --- criterion 9: a turn running at the block, and a message racing it --------------


async def test_a_turn_running_when_the_block_is_placed_sends_its_one_reply(
    chat: Chat,
) -> None:
    chat.inbound("שלום, כמה עולה תספורת?")
    chat.model.hold = True
    chat.model.queue.append(said("תספורת עולה 120 שקלים", outcome="answered"))
    job = asyncio.create_task(chat.run(quiet_gap_seconds=0.0))
    await asyncio.wait_for(chat.model.entered.wait(), 30)  # claimed, asking the model
    block(chat)
    later = chat.inbound("ועוד משהו", age=0)  # arrives while she works and is blocked

    chat.model.release.set()
    report = await asyncio.wait_for(job, 30)

    assert (report.turns, chat.bodies()) == (1, ["תספורת עולה 120 שקלים"])
    # The next round of the same job found the block: nothing more, the message is held.
    assert chat.asked() == 1 and later not in taken(chat)
    assert len(chat.port.sent) == 1


@pytest.mark.parametrize("first", ["message", "block"])
async def test_a_message_racing_a_block_is_held_in_either_order_never_answered(
    rig: Rig, engine: AsyncEngine, first: str
) -> None:
    world = rig.world
    sender = rig.sender(customer=Customer("IL.race", None))
    assert (await rig.post(sender.deliver(sender.text("ראשונה")))).status_code == 200
    contact = rig.world.target.sql(
        "select contact_id from public.contact_identities "
        f"where business_id = '{world.a}' and provider_user_id = 'IL.race'"
    )[0]
    rig.world.target.sql("delete from procrastinate.procrastinate_jobs")
    later = sender.deliver(sender.text("שנייה"))

    def place_block() -> None:
        world.target.sql(
            "begin; select pg_advisory_xact_lock(hashtext('channels.contact'), "
            f"hashtext('{contact}')); "
            "insert into public.contact_blocks (business_id, contact_id, blocked_by) "
            f"values ('{world.a}', '{contact}', '{AUTHOR}'); commit"
        )

    async def message() -> object:
        return await rig.post(later)

    async def the_block() -> None:
        await asyncio.to_thread(place_block)

    async with ContactLock(engine, uuid.UUID(contact)) as held:
        tasks = []
        for step in (
            [message, the_block] if first == "message" else [the_block, message]
        ):
            tasks.append(asyncio.create_task(step()))
            await settle()
        assert not any(t.done() for t in tasks), "a writer ignored the contact's lock"
        await held.release()
    await asyncio.wait_for(asyncio.gather(*tasks), 30)

    # The message is stored in both orders (the owner reads it). Whoever went first, the
    # block is open before any job of hers can answer: a job queued before it finds the
    # block at its claim (the tests above), and one after it is never queued.
    assert rig.rows(world.a, "body", "body = 'שנייה'") == ["שנייה"]
    assert len(rig.jobs()) == (1 if first == "message" else 0)
    assert rig.count("public.contact_blocks", world.a) == 1


# --- criterion 10: floods after a block ---------------------------------------------


async def test_sixty_messages_to_a_paused_chat_after_a_block_add_no_turn_or_event(
    chat: Chat,
) -> None:
    await handed_off(chat)
    block(chat)
    before = nothing_happened(chat)

    for n in range(60):
        chat.inbound(f"הצפה {n}")
    await chat.run(quiet_gap_seconds=0.0)

    assert nothing_happened(chat) == before
    assert paused_turns(chat) == []
    assert chat.bodies() == ["העברתי לצוות"]


async def test_a_contact_a_limit_stopped_gets_no_new_record_from_a_flood_after_a_block(
    chat: Chat,
) -> None:
    tight = replace(LIMITS, replies_per_day=1)
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום לך"))
    await chat.run(limits=tight, quiet_gap_seconds=0.0)
    chat.inbound("עוד אחת")
    await chat.run(limits=tight, quiet_gap_seconds=0.0)  # the limit stops her here
    assert chat.table(
        "select count(*) from public.conversation_events "
        "where kind = 'turn_failed' and payload ->> 'code' like 'contact_%'"
    ) == ["1"]
    block(chat)
    before = nothing_happened(chat)
    audited = len(audits(chat))

    for n in range(30):
        chat.inbound(f"הצפה {n}")
    for _ in range(3):
        await chat.run(limits=tight, quiet_gap_seconds=0.0)

    assert nothing_happened(chat) == before
    assert len(audits(chat)) - audited == 3  # one `contact_blocked` per job that ran
    assert set(audits(chat)[audited:]) == {f"{HELD}:channel,contact_id,reason"}


# --- criterion 6, the webhook: stored, no job -----------------------------------------


async def test_a_blocked_contacts_messages_are_stored_and_wake_no_job_and_b_is_answered(
    rig: Rig, caplog: pytest.LogCaptureFixture
) -> None:
    world = rig.world
    sender = rig.sender(customer=Customer("IL.1111", "972501234567"))
    await rig.post(sender.deliver(sender.text("ראשונה")))
    contact = world.target.sql(
        "select contact_id from public.contact_identities "
        f"where business_id = '{world.a}' and provider_user_id = 'IL.1111'"
    )[0]
    world.target.sql(
        "insert into public.contact_blocks (business_id, contact_id, reason, "
        f"blocked_by) values ('{world.a}', '{contact}', 'abuse', '{AUTHOR}')"
    )
    world.target.sql("delete from procrastinate.procrastinate_jobs")
    before = rig.count("public.channel_messages", world.a)

    delivery = sender.deliver(
        sender.text(HEBREW),
        sender.button_reply("slot:1", "מחר 10:00", context_id="wamid.out.1"),
        sender.audio(),
        sender.image("caption"),
    )
    caplog.set_level(logging.DEBUG)
    assert (await rig.post(delivery)).status_code == 200

    # All four are stored and readable, and no job was queued for them.
    assert rig.count("public.channel_messages", world.a) == before + 4
    assert rig.jobs() == []
    assert (
        rig.count("public.llm_calls", world.a),
        rig.count("public.conversation_events", world.a),
    ) == (0, 0)
    # Criterion 15 on the held path: nothing she wrote, no phone, no user id in a log.
    for private in (HEBREW, "מחר 10:00", "caption", "972501234567", "IL.1111"):
        assert private not in caplog.text
    # The same person writing to business B is another contact there, and is answered.
    sender_b = rig.sender("acc-b", customer=Customer("IL.1111", "972501234567"))
    assert (await rig.post(sender_b.deliver(sender_b.text(HEBREW)))).status_code == 200
    (job,) = rig.jobs()
    assert job["business_id"] == str(world.b)

    # Lifted, her next message wakes a job again.
    world.target.sql(
        "update public.contact_blocks set unblocked_at = now(), "
        f"unblocked_by = '{AUTHOR}' where business_id = '{world.a}'"
    )
    world.target.sql("delete from procrastinate.procrastinate_jobs")
    assert (await rig.post(sender.deliver(sender.text("אחרי")))).status_code == 200
    assert [j["business_id"] for j in rig.jobs()] == [str(world.a)]


async def test_blocking_one_contact_wakes_a_job_for_the_next_customer_of_the_business(
    rig: Rig,
) -> None:
    """Q1 of T321's review: the block is on the contact, not on the business."""
    world = rig.world
    x = rig.sender(customer=Customer("IL.3333", None), id_prefix="wamid.x")
    y = rig.sender(customer=Customer("IL.4444", None), id_prefix="wamid.y")
    for sender in (x, y):
        assert (
            await rig.post(sender.deliver(sender.text("ראשונה")))
        ).status_code == 200
    ids = {
        name: world.target.sql(
            "select contact_id from public.contact_identities "
            f"where business_id = '{world.a}' and provider_user_id = '{name}'"
        )[0]
        for name in ("IL.3333", "IL.4444")
    }
    world.target.sql(
        "insert into public.contact_blocks (business_id, contact_id, blocked_by) "
        f"values ('{world.a}', '{ids['IL.3333']}', '{AUTHOR}')"
    )
    world.target.sql("delete from procrastinate.procrastinate_jobs")

    assert (await rig.post(x.deliver(x.text("שנייה")))).status_code == 200
    assert rig.jobs() == []  # she is held
    assert (await rig.post(y.deliver(y.text("שנייה")))).status_code == 200
    (job,) = rig.jobs()  # the next customer of the same business is woken
    assert job["payload"]["contact_id"] == ids["IL.4444"]


async def test_the_outcome_counts_held_messages_and_nothing_else_of_them(
    rig: Rig,
) -> None:
    world = rig.world
    sender = rig.sender(customer=Customer("IL.2222", None))
    await rig.post(sender.deliver(sender.text("ראשונה")))
    contact = world.target.sql(
        "select contact_id from public.contact_identities "
        f"where business_id = '{world.a}' and provider_user_id = 'IL.2222'"
    )[0]
    world.target.sql(
        "insert into public.contact_blocks (business_id, contact_id, blocked_by) "
        f"values ('{world.a}', '{contact}', '{AUTHOR}')"
    )
    delivery: Delivery = sender.deliver(
        sender.text("א"), sender.text("ב"), sender.audio()
    )

    outcome: Outcome = await handle_body(rig.door, rig.queue, json.loads(delivery.body))

    assert (outcome.stored, outcome.held, outcome.turns_queued) == (3, 3, 0)

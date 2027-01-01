# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""One customer cannot silence the salon (T320 step 3), on a throwaway database: the
worker's real turn, the fake port, a scripted model. Time is the database's: a test
"waits" by ageing every row it wrote (`age_all`), so a window of 10 minutes or a roll of
24 hours passes in no time, and the turn still reads it by `now()` as it does for real.

What is pinned (the brief's criteria): 2 twenty jobs for one contact never run more
turns than the window allows, 5 a fast customer over the line waits and is answered
together, 4 and 12 a fast booking and a long conversation are never slowed, 6 a flood
of 45 virtual minutes is slowed, told once and silenced while a second customer is
answered every time, 7 parts stop before replies, 8 replies, 9 spend, 10 voice notes,
11 repeated text (answered once more, silent the third time), 13 every code is
audited and no text is, 14 no mix of fixed lines
passes the parts limit by more than the one contact line, 15 another business's
contact with the same id is answered. Criterion 3 (a signed body sent again adds
nothing) is the first test of `test_whatsapp_turn.py`, which still runs."""

import asyncio
import json
import time
import uuid
from dataclasses import replace
from typing import Any

import pytest
from aibos_api.modules.channels import MessagingCode
from aibos_api.modules.channels import turn as turn_module
from aibos_api.modules.channels.outbox import send_outgoing
from aibos_api.modules.llm import scripted_reply
from aibos_api.modules.receptionist import whatsapp_texts as texts

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_pause import resume
from tests.integration.test_whatsapp_turn import (  # noqa: F401 - fixtures
    LIMITS,
    PRIVATE_TEXT,
    USER_ID,
    Chat,
    api_engine,
    booking,
    chat,
    engine,
    said,
    summing,
)
from tests.support.salon_languages import answers_in
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

LONG = "מה השעות שלכם ביום שישי בבוקר"  # over 20 characters
LINE = texts.CONTACT_LIMIT["he"]


# --- helpers ------------------------------------------------------------------------


def age_all(chat: Chat, seconds: float) -> None:
    """Move everything the turn reads back in time: what the customer sent, what was
    sent to her, every event and the model calls."""
    chat.table(
        "update public.channel_messages set received_at = received_at - "
        f"interval '{seconds} seconds'; "
        "update public.conversation_events set created_at = created_at - "
        f"interval '{seconds} seconds'; "
        "update public.conversations set created_at = created_at - "
        f"interval '{seconds} seconds'; "
        "update public.llm_calls set created_at = created_at - "
        f"interval '{seconds} seconds'"
    )


def spend(chat: Chat, conversation: str, dollars: str) -> None:
    chat.table(
        "insert into public.llm_calls (business_id, conversation_id, provider, "
        "requested_model, prompt_version, purpose, input_tokens, output_tokens, "
        "cache_read_tokens, cache_creation_tokens, cost_usd, latency_ms, outcome) "
        f"values ('{chat.business}', '{conversation}', 'scripted', "
        f"'claude-haiku-5-5', 'v', 'receptionist', 1, 1, 0, 0, {dollars}, 1, 'ok')"
    )


def seed_outbound(
    chat: Chat,
    conversation: str,
    turns: range,
    parts: int,
    status: str = "sent",
) -> None:
    """Outbound rows as if earlier replies of `parts` parts each had been sent."""
    chat.table(
        "insert into public.channel_messages (business_id, connection_id, contact_id, "
        "conversation_id, direction, kind, turn, part, delivery_status, "
        "provider_message_id) select "
        f"'{chat.business}', '{chat.connection}', '{chat.contact}', "
        f"'{conversation}', 'outbound', 'text', t, p, '{status}', "
        "'wamid.seed.' || t || '.' || p "
        f"from generate_series({turns.start}, {turns.stop - 1}) t, "
        f"generate_series(1, {parts}) p"
    )


def inbound_many(
    chat: Chat,
    count: int,
    *,
    age: float,
    spread: float = 2.0,
    kind: str = "text",
    contact: uuid.UUID | None = None,
) -> None:
    """`count` messages in one statement, `spread` seconds apart, the newest `age`
    seconds old (by the database's clock)."""
    voice = kind != "text"
    handled = "'fixed_reply'" if voice else "'turn'"
    body = "null" if voice else "'שורה ' || substr(md5(random()::text), 1, 8)"
    chat.table(
        "insert into public.channel_messages (business_id, connection_id, "
        "contact_id, direction, provider_message_id, kind, handled_as, body, "
        "provider_timestamp, received_at) select "
        f"'{chat.business}', '{chat.connection}', '{contact or chat.contact}', "
        f"'inbound', 'wamid.many.' || gen_random_uuid(), '{kind}', {handled}, "
        f"{body}, "
        f"to_timestamp({chat.now.timestamp()}) - interval '60 seconds' "
        f"+ n * interval '{spread} seconds', "
        f"now() - interval '{age} seconds' "
        f"- (({count} - n) * interval '{spread} seconds') "
        f"from generate_series(1, {count}) n"
    )


def taken_once(chat: Chat) -> None:
    """Every inbound message is in the `sources` of exactly one turn."""
    inbound = chat.table(
        "select provider_message_id from public.channel_messages "
        f"where business_id = '{chat.business}' and direction = 'inbound' order by 1"
    )
    taken = chat.table(
        "select jsonb_array_elements_text(payload -> 'sources') "
        "from public.conversation_events "
        f"where business_id = '{chat.business}' and kind = 'customer_message' "
        "order by 1"
    )
    assert taken == inbound


def most_turns_in_a_window(chat: Chat, seconds: float) -> int:
    """The most answered turns of the main contact inside any window of `seconds`."""
    return chat.number(
        "with answered as (select e.created_at from public.conversation_events e "
        "join public.conversations v on v.business_id = e.business_id "
        f"and v.id = e.conversation_id and v.contact_id = '{chat.contact}' "
        f"where e.business_id = '{chat.business}' and e.kind = 'customer_message' "
        "and exists (select 1 from public.conversation_events x "
        "where x.business_id = e.business_id and x.conversation_id = "
        "e.conversation_id and x.turn = e.turn and x.kind = 'reply')) "
        "select coalesce(max((select count(*) from answered b "
        f"where b.created_at <= a.created_at and b.created_at > a.created_at - "
        f"interval '{seconds} seconds')), 0) from answered a"
    )


def stopped(chat: Chat) -> list[str]:
    return chat.table(
        "select payload ->> 'code' || ':' || coalesce(payload ->> 'notify', '') "
        "from public.conversation_events "
        f"where business_id = '{chat.business}' and kind = 'turn_failed' "
        "and payload ->> 'code' like 'contact_%' order by created_at, seq"
    )


def lines_sent(chat: Chat, line: str) -> int:
    return chat.bodies().count(line)


def non_failed_parts(chat: Chat) -> int:
    return chat.number(
        "select count(*) from public.channel_messages "
        f"where business_id = '{chat.business}' and direction = 'outbound' "
        "and delivery_status <> 'failed'"
    )


async def one_turn(chat: Chat, text: str, **changes: Any) -> Any:
    """The customer writes `text`, the receptionist answers, a little time passes."""
    chat.inbound(text)
    chat.model.queue.append(said(f"תשובה ל{text}"))
    return await chat.run(**changes)


def with_choices(text: str, *labels: str) -> Any:
    return scripted_reply(
        json.dumps(
            {"outcome": "clarify", "text": text, "choices": list(labels), "facts": []},
            ensure_ascii=False,
        )
    )


# --- criterion 2: concurrent jobs for one contact -----------------------------------


async def test_twenty_concurrent_jobs_never_run_more_turns_than_the_window_allows(
    chat: Chat,
) -> None:
    few = replace(LIMITS, turns_per_window=3)

    async def job(n: int) -> None:
        chat.inbound(f"שאלה {n}")
        await chat.run(limits=few, quiet_gap_seconds=0.0)

    await asyncio.gather(*(job(n) for n in range(20)))
    assert most_turns_in_a_window(chat, few.window_seconds) <= 3
    assert chat.asked() <= 3
    # Nothing is lost: as the window frees, the rest is answered, each message once.
    for _ in range(40):
        report = await chat.run(limits=few, quiet_gap_seconds=0.0)
        if report.deferred_seconds is None:
            break
        age_all(chat, report.deferred_seconds + 0.2)
    else:
        raise AssertionError("the waiting never ended")
    taken_once(chat)
    assert most_turns_in_a_window(chat, few.window_seconds) <= 3
    assert non_failed_parts(chat) <= few.parts_per_day + 1


async def test_a_claim_in_the_gap_before_a_reply_is_sent_counts_its_parts(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S1, deterministic: job A's ending is written and its send is held (a second
    worker's view); job B claims in that gap. Without the reservation A's two parts are
    unseen and the contact ends at 11 parts of a limit of 8 (+1)."""
    small = replace(LIMITS, parts_per_day=8, reply_max_parts=2)
    await one_turn(chat, "שלום", limits=small, quiet_gap_seconds=0.0)  # 1 part
    (conversation,) = chat.chats()
    seed_outbound(chat, conversation, range(101, 106), 1)  # 5 more: 6 parts
    assert non_failed_parts(chat) == 6
    real = send_outgoing  # the function `turn` imported, patched there below
    arrived, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def held(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:  # job A: its ending is written, no outbound row yet
            arrived.set()
            await release.wait()
        return await real(*args, **kwargs)

    monkeypatch.setattr(turn_module, "send_outgoing", held)
    chat.inbound("שאלה ראשונה")  # a text and a voice note: the answer and the line
    chat.inbound(None, kind="audio", handled="fixed_reply")
    chat.model.queue.append(said("תשובה א"))
    job_a = asyncio.create_task(chat.run(limits=small, quiet_gap_seconds=0.0))
    await arrived.wait()
    chat.inbound("שאלה שנייה")
    chat.inbound(None, kind="audio", handled="fixed_reply")
    chat.model.queue.append(said("תשובה ב"))
    await chat.run(limits=small, quiet_gap_seconds=0.0)  # job B, in the gap
    release.set()
    await job_a
    chat.inbound("שאלה שלישית")
    await chat.run(limits=small, quiet_gap_seconds=0.0)
    assert non_failed_parts(chat) <= small.parts_per_day + 1
    assert lines_sent(chat, LINE) <= 1


# --- criteria 4 and 12: a fast, legitimate customer is never slowed -----------------


async def test_a_fast_booking_of_twelve_turns_is_never_slowed_and_books(
    chat: Chat,
) -> None:
    # Two choices at turn 2, tapped at turn 3; the customer answers 5 to 10 s after
    # each reply.
    tap_label = "יום שלישי בעשר בבוקר"
    script: list[tuple[str, Any, dict[str, Any]]] = [
        ("היי, אפשר לקבוע תור?", said("בטח, לאיזה שירות?"), {}),
        ("תספורת אישה", with_choices("ביום שלישי?", tap_label, "אחר"), {}),
        (tap_label, said("מעולה"), {"reply_id": "2:c1"}),
    ]
    for n in range(3, 10):
        script.append((f"שאלה {n} על המחיר", said(f"תשובה {n}"), {}))
    script += [
        (
            "אפשר תספורת אישה ביום שלישי בעשר?",
            summing(),
            {},
        ),
        ("כן, קבעי", asking(booking("050-9999999")), {}),
    ]
    assert len(script) == 12
    for index, (text, reply, extra) in enumerate(script):
        chat.inbound(text, **extra)
        chat.model.queue += reply if isinstance(reply, list) else [reply]
        if index == 11:
            chat.model.queue.append(
                said("התור נקבע: שלישי 1.6 בשעה 10:00.", outcome="booked")
            )
        report = await chat.run()
        assert report.deferred_seconds is None and report.turns == 1, index
        age_all(chat, 5 + index % 6)  # 5 to 10 seconds
    assert chat.number("select count(*) from public.bookings") == 1
    assert chat.bodies()[-1].startswith("התור נקבע")
    taken_once(chat)
    # Every message answered: twelve turns, twelve replies.
    assert most_turns_in_a_window(chat, 600) == 12
    assert (
        chat.number(
            "select count(*) from public.conversation_events "
            f"where business_id = '{chat.business}' and kind = 'reply'"
        )
        == 12
    )


async def test_a_conversation_of_twenty_five_turns_a_minute_apart_is_never_limited(
    chat: Chat,
) -> None:
    for n in range(25):
        report = await one_turn(chat, f"שאלה מספר {n} על השירותים")
        assert report.deferred_seconds is None and report.turns == 1, n
        age_all(chat, 60)
    assert stopped(chat) == []
    assert len(chat.port.sent) == 25
    taken_once(chat)


# --- criterion 5: a fast customer over the line waits, nothing is lost --------------


async def test_the_thirteenth_turn_in_ten_minutes_waits_and_all_three_are_answered(
    chat: Chat,
) -> None:
    for n in range(12):
        report = await one_turn(chat, f"שאלה {n}")
        assert report.deferred_seconds is None
        age_all(chat, 20)
    asked = chat.asked()
    waits = []
    for n in (12, 13, 14):  # three messages arrive while the window is full
        chat.inbound(f"שאלה {n}")
        report = await chat.run()
        assert report.turns == 0 and report.deferred_seconds is not None
        waits.append(report.deferred_seconds)
    assert chat.asked() == asked  # no model call while she waits
    # Never longer than until the oldest turn leaves the window (turn 1 began 240 s
    # ago), and never less than a second.
    assert all(1.0 <= w <= 600 - 235 for w in waits), waits
    assert chat.audited().count("contact_throttled") == 3
    age_all(chat, max(waits) + 0.5)
    chat.model.queue.append(said("עונה על שלוש"))
    report = await chat.run()  # the waiting job runs with no new message
    assert report.turns == 1 and report.deferred_seconds is None
    assert chat.asked() == asked + 1
    # The last reply answers the last message, and each message is in one turn.
    assert "שאלה 14" in str(chat.model.requests[-1].messages[-1])
    taken_once(chat)
    assert chat.bodies()[-1] == "עונה על שלוש"


# --- criterion 6: a flood -----------------------------------------------------------


async def test_a_flood_is_slowed_told_once_and_silenced_and_others_are_answered(
    chat: Chat,
) -> None:
    started = time.monotonic()
    other = _second_contact(chat)
    chat.model.queue += [said(f"תשובה {n}") for n in range(200)]
    # The scripted model costs next to nothing, so the flooder's share of the cap would
    # never be reached: each of HER calls is given a cost of a cent (a row, as in
    # criterion 9), and the share (a quarter of the cap) is what must stop her.
    cent = "0.01"
    # One step is the 20 seconds a flood's turn takes (the quiet gap's own bound), and
    # `due` is when the waiting job next runs.
    step, due = 20.0, 0.0
    elapsed, told_at = 0.0, None
    voice_left = 20
    answered_other = 0
    while elapsed < 45 * 60 and (told_at is None or elapsed < told_at + 120):
        inbound_many(chat, 10, age=1.0, spread=2.0)  # a line every 2 seconds
        if voice_left and int(elapsed) % 100 == 0:
            inbound_many(chat, 1, age=1.0, kind="audio")
            voice_left -= 1
        writes = int(elapsed) % 60 == 0  # the second customer writes every minute
        if writes:
            chat.inbound("מה השעות?", contact=other, age=20)
        if elapsed >= due:
            before = chat.asked()
            report = await chat.run(quiet_gap_seconds=0.0)
            for _ in range(chat.asked() - before):
                spend(chat, chat.chats()[0], cent)
            if report.deferred_seconds is not None:
                due = elapsed + report.deferred_seconds
        if writes:
            before = len(chat.port.sent)
            second = await chat.run(contact=other, quiet_gap_seconds=0.0)
            assert second.deferred_seconds is None  # she is never slowed
            answered_other += len(chat.port.sent) - before
        if told_at is None and lines_sent(chat, LINE):
            told_at = elapsed
        age_all(chat, step)
        elapsed += step
    # Finally the job runs with no new message and takes what is left.
    for _ in range(5):
        report = await chat.run(quiet_gap_seconds=0.0)
        if report.deferred_seconds is None:
            break
        age_all(chat, report.deferred_seconds + 0.2)
    assert told_at is not None, "the contact line never came"
    # The window was really full: she was slowed, and never past the limit.
    assert "contact_throttled" in chat.audited()
    assert most_turns_in_a_window(chat, 600) == 12
    taken_once(chat)
    assert lines_sent(chat, LINE) == 1  # once, and then silence
    # Her share of the cap is what stops her (the parts and replies limits have their
    # own tests: 7 and 8), then silence.
    assert stopped(chat)[0] == "contact_budget:true"
    assert all(code.endswith(":false") for code in stopped(chat)[1:])
    flooder = chat.number(
        "select count(*) from public.channel_messages "
        f"where business_id = '{chat.business}' and direction = 'outbound' "
        f"and contact_id = '{chat.contact}' and delivery_status <> 'failed'"
    )
    assert flooder <= 61
    # Her spend is within her share of the cap, plus the one call that was in flight.
    spent = chat.table(
        "select coalesce(sum(l.cost_usd), 0) from public.llm_calls l "
        "join public.conversations v on v.id = l.conversation_id "
        f"where v.contact_id = '{chat.contact}'"
    )
    assert 0.25 <= float(spent[0]) <= 0.26, spent
    # The other customer was answered every time she wrote, and was told no limit.
    minutes = int(elapsed // 60)
    assert answered_other >= minutes - 1
    print(
        f"flood: {int(elapsed // 60)} virtual minutes, first stop {stopped(chat)[0]} "
        f"at minute {int(told_at // 60)}, flooder parts {flooder}, "
        f"{len(chat.audited())} audit rows, {time.monotonic() - started:.1f} s"
    )
    assert time.monotonic() - started < 90, "the flood test must stay quick"


def _second_contact(chat: Chat) -> uuid.UUID:
    (made,) = chat.table(
        "insert into public.contacts (business_id, phone, phone_verified) values "
        f"('{chat.business}', null, false) returning id"
    )
    chat.table(
        "insert into public.contact_identities (business_id, channel, "
        f"provider_user_id, contact_id) values ('{chat.business}', 'whatsapp', "
        f"'IL.2222', '{made}')"
    )
    return uuid.UUID(made)


# --- criterion 7: parts stop before replies -----------------------------------------


async def test_replies_of_three_parts_stop_the_contact_on_parts_before_replies(
    chat: Chat,
) -> None:
    await one_turn(chat, "שלום")
    (conversation,) = chat.chats()
    seed_outbound(chat, conversation, range(101, 119), 3)  # 54 parts, 18 replies
    chat.inbound("שאלה")
    await chat.run()  # 1 + 54 = 55 parts: 55 + 4 <= 60, still answered
    assert chat.asked() == 2
    seed_outbound(chat, conversation, range(130, 131), 2)  # 57 parts
    chat.inbound("עוד שאלה")
    await chat.run()
    assert chat.asked() == 2 and stopped(chat) == ["contact_parts:true"]
    assert lines_sent(chat, LINE) == 1
    assert non_failed_parts(chat) <= 61
    chat.inbound("ועוד")
    await chat.run()
    assert lines_sent(chat, LINE) == 1  # silence


async def test_a_reply_over_the_ceiling_sends_one_apology_and_a_retry_sends_the_same(
    chat: Chat,
) -> None:
    long = ("שלום " * 300).strip()  # 1,499 characters: a text, then the choices
    narrow = replace(LIMITS, reply_max_parts=1)
    chat.inbound("שאלה")
    chat.model.queue.append(with_choices(long, "א", "ב"))
    await chat.run(limits=narrow)
    assert chat.bodies() == [texts.FAILURE["he"]]  # the apology, one part
    assert long not in " ".join(chat.bodies())
    assert chat.audited() == ["reply_too_many_parts"]
    assert non_failed_parts(chat) == 1
    # A recovery renders the same: nothing more is sent, nothing more is recorded.
    age_all(chat, 600)
    await chat.run(limits=narrow)
    assert chat.bodies() == [texts.FAILURE["he"]]
    assert chat.audited() == ["reply_too_many_parts"]
    assert non_failed_parts(chat) == 1


async def test_the_same_reply_goes_whole_when_the_ceiling_allows_its_parts(
    chat: Chat,
) -> None:
    long = ("שלום " * 300).strip()
    chat.inbound("שאלה")
    chat.model.queue.append(with_choices(long, "א", "ב"))
    await chat.run()  # the default ceiling, 4
    assert texts.FAILURE["he"] not in chat.bodies()
    assert 2 <= non_failed_parts(chat) <= 3
    assert chat.audited() == []


async def test_a_reply_of_exactly_the_ceiling_is_sent_whole_and_one_more_is_not(
    chat: Chat,
) -> None:
    long = ("שלום " * 300).strip()
    chat.inbound("שאלה")
    chat.model.queue.append(with_choices(long, "א", "ב"))
    await chat.run()  # the default ceiling: how many parts does it render to?
    parts = non_failed_parts(chat)
    assert 2 <= parts <= 3
    age_all(chat, 30)
    exact = replace(LIMITS, reply_max_parts=parts)
    chat.inbound("שאלה אחרת")
    chat.model.queue.append(with_choices(long, "א", "ב"))
    await chat.run(limits=exact)
    assert non_failed_parts(chat) == 2 * parts  # whole, no apology
    assert texts.FAILURE["he"] not in chat.bodies() and chat.audited() == []
    age_all(chat, 30)
    under = replace(LIMITS, reply_max_parts=parts - 1)
    chat.inbound("שאלה שלישית")
    chat.model.queue.append(with_choices(long, "א", "ב"))
    await chat.run(limits=under)
    assert chat.bodies()[-1] == texts.FAILURE["he"]
    assert chat.audited() == ["reply_too_many_parts"]


# --- criterion 8: replies in a day --------------------------------------------------


async def test_the_replies_limit_tells_once_and_lifts_when_the_oldest_is_a_day_old(
    chat: Chat,
) -> None:
    three = replace(LIMITS, replies_per_day=3)
    for n in range(3):
        await one_turn(chat, f"שאלה {n}", limits=three)
        age_all(chat, 1800)
    chat.inbound("שאלה רביעית")
    await chat.run(limits=three)
    assert chat.asked() == 3 and stopped(chat) == ["contact_cap:true"]
    assert chat.bodies()[-1] == LINE
    sent = len(chat.port.sent)
    chat.inbound("ועוד אחת")
    await chat.run(limits=three)
    assert len(chat.port.sent) == sent and chat.asked() == 3  # nothing
    # T309 (Q4): the stop asked for a person, so her chat is paused and stays so while
    # she writes within a day. A day after her last message the chat is over, the roll
    # has lifted, and she is answered in a new one.
    age_all(chat, 24 * 3600 + 60)
    chat.inbound("שאלה אחרי יום")
    chat.model.queue.append(said("בוקר טוב"))
    await chat.run(limits=three)
    assert chat.asked() == 4 and chat.bodies()[-1] == "בוקר טוב"
    assert len(chat.chats()) == 2
    taken_once(chat)


async def test_a_part_that_failed_to_send_is_not_counted_as_a_part(chat: Chat) -> None:
    await one_turn(chat, "שלום")
    (conversation,) = chat.chats()
    seed_outbound(chat, conversation, range(101, 161), 3, status="failed")  # 180 rows
    chat.inbound("שאלה")
    await chat.run()
    assert stopped(chat) == [] and chat.asked() == 2  # answered: only 1 part counts


async def test_the_contact_line_is_not_counted_as_a_reply(chat: Chat) -> None:
    """A stop notice is not an answer: once the first real reply leaves the roll, the
    contact has one reply left, not two, and is answered again."""
    two = replace(LIMITS, replies_per_day=2, day_seconds=3600.0)
    await one_turn(chat, "ראשונה", limits=two)
    age_all(chat, 2000)
    await one_turn(chat, "שניה", limits=two)
    age_all(chat, 100)
    chat.inbound("שלישית")
    await chat.run(limits=two)  # two replies in the hour: a stop, and her line
    assert stopped(chat) == ["contact_cap:true"] and chat.bodies()[-1] == LINE
    age_all(chat, 1600)  # the first reply is 3,700 s old: out; the second is in
    (stopped_chat,) = chat.chats()
    # T309 (Q4): the stop paused her; the owner gives the chat back.
    resume(chat, stopped_chat)
    chat.inbound("רביעית")
    chat.model.queue.append(said("רביעית נענית"))
    await chat.run(limits=two)
    assert chat.bodies()[-1] == "רביעית נענית"


# --- criterion 9: spend -------------------------------------------------------------


async def test_a_contact_at_her_share_of_the_cap_is_told_once_and_another_is_answered(
    chat: Chat,
) -> None:
    other = _second_contact(chat)
    await one_turn(chat, "שלום")
    (conversation,) = chat.chats()
    spend(chat, conversation, "0.25")
    chat.inbound("שאלה")
    await chat.run()
    assert chat.asked() == 1 and stopped(chat) == ["contact_budget:true"]
    assert chat.bodies()[-1] == LINE
    chat.inbound("שוב")
    await chat.run()
    assert lines_sent(chat, LINE) == 1
    chat.inbound("שלום, מה השעות?", contact=other)
    chat.model.queue.append(said("פתוח עד חמש"))
    await chat.run(contact=other)
    assert chat.bodies()[-1] == "פתוח עד חמש"


async def test_an_english_customer_gets_the_english_contact_line(chat: Chat) -> None:
    answers_in(chat.target, chat.business, "he", "en")
    await one_turn(chat, "Hello, how much is a haircut?")
    (conversation,) = chat.chats()
    spend(chat, conversation, "0.30")
    chat.inbound("And a colour, please?")
    await chat.run()
    assert chat.bodies()[-1] == texts.CONTACT_LIMIT["en"]


async def test_a_hebrew_only_salon_tells_her_in_hebrew(chat: Chat) -> None:
    await one_turn(chat, "Hello, how much is a haircut?")
    (conversation,) = chat.chats()
    spend(chat, conversation, "0.30")
    chat.inbound("And a colour, please?")
    await chat.run()
    assert chat.bodies()[-1] == LINE


async def test_the_contact_line_goes_once_across_her_chats_and_each_contact_has_her_own(
    chat: Chat,
) -> None:
    """QA 2: the line is once per contact per roll, not per chat; a second contact at a
    limit after the first was told still gets hers."""
    three = replace(LIMITS, replies_per_day=3, day_seconds=3 * 86400.0)
    for n in range(3):
        await one_turn(chat, f"שאלה {n}", limits=three)
        age_all(chat, 60)
    chat.inbound("רביעית")
    await chat.run(limits=three)
    assert stopped(chat) == ["contact_cap:true"] and lines_sent(chat, LINE) == 1
    # A day and an hour later her chat is idle, so a new one starts; the roll is three
    # days, so she is still at the limit and has already been told.
    age_all(chat, 25 * 3600)
    chat.inbound("אחרי יום")
    sent = len(chat.port.sent)
    await chat.run(limits=three)
    assert len(chat.chats()) == 2
    assert stopped(chat) == ["contact_cap:true", "contact_cap:false"]
    assert lines_sent(chat, LINE) == 1 and len(chat.port.sent) == sent
    assert non_failed_parts(chat) <= three.parts_per_day + 1
    # Another contact of the business reaches her own limit: her own line.
    other = _second_contact(chat)
    chat.inbound("שלום, מה השעות?", contact=other)
    chat.model.queue.append(said("פתוח עד חמש"))
    await chat.run(contact=other, limits=three)
    other_chat = chat.chats()[-1]
    spend(chat, other_chat, "0.25")
    chat.inbound("ועוד שאלה", contact=other)
    await chat.run(contact=other, limits=three)
    assert chat.bodies()[-1] == LINE and lines_sent(chat, LINE) == 2


async def test_the_business_cap_and_its_line_roll_over_the_day_setting(
    chat: Chat,
) -> None:
    """R3: the business's spend and the once-per-chat cap line use `day_seconds`, like
    every per-day count (a one-hour roll here), not a fixed 24 hours."""
    hour = replace(LIMITS, day_seconds=3600.0)
    await one_turn(chat, "שלום", limits=hour)
    (conversation,) = chat.chats()
    spend(chat, conversation, "1.00")
    chat.inbound("שאלה", reply_id=None)
    await chat.run(limits=hour)
    assert (
        chat.bodies()[-1] == texts.CAP_REACHED["he"]
        and lines_sent(chat, texts.CAP_REACHED["he"]) == 1
    )
    age_all(chat, 7200)  # two hours: the spend and the line are out of the hour
    chat.inbound("שאלה אחרי שעתיים")
    chat.model.queue.append(said("נענית"))
    await chat.run(limits=hour)
    assert chat.bodies()[-1] == "נענית"  # the cap is not reached in the last hour
    spend(chat, conversation, "1.00")  # the business is at its cap again
    chat.inbound("ועוד אחת")
    await chat.run(limits=hour)
    # Her chat was told two hours ago: told again (a fixed 24 hours would stay silent).
    assert lines_sent(chat, texts.CAP_REACHED["he"]) == 2


# --- criterion 10: voice notes ------------------------------------------------------


async def test_twenty_voice_notes_in_a_burst_cost_no_model_call_and_one_line(
    chat: Chat,
) -> None:
    inbound_many(chat, 20, age=30, kind="audio")
    report = await chat.run()
    assert chat.asked() == 0 and report.closed_turns == 1
    assert chat.bodies() == [texts.NON_TEXT["he"]]


async def test_voice_notes_after_a_stop_get_nothing_and_at_the_cap_the_cap_line(
    chat: Chat,
) -> None:
    await one_turn(chat, "שלום")
    (conversation,) = chat.chats()
    spend(chat, conversation, "0.25")
    chat.inbound(None, kind="audio", handled="fixed_reply")
    await chat.run()
    assert stopped(chat) == ["contact_budget:true"] and chat.bodies()[-1] == LINE
    sent = len(chat.port.sent)
    chat.inbound(None, kind="audio", handled="fixed_reply")
    await chat.run()
    assert len(chat.port.sent) == sent  # nothing after a stop
    # T309 (Q4): the stop paused her; the owner gives the chat back.
    resume(chat, conversation)
    # The business at its cap: a voice note gets the cap line, once for the chat.
    spend(chat, conversation, "1.00")
    chat.inbound(None, kind="audio", handled="fixed_reply")
    await chat.run()
    assert chat.bodies()[-1] == texts.CAP_REACHED["he"]
    sent = len(chat.port.sent)
    chat.inbound(None, kind="audio", handled="fixed_reply")
    await chat.run()
    assert len(chat.port.sent) == sent
    assert texts.NON_TEXT["he"] not in chat.bodies()


# --- criterion 11: repeated text ----------------------------------------------------


async def test_the_first_repeat_is_answered_the_third_time_is_not_for_a_while(
    chat: Chat,
) -> None:
    """Owner's ruling (E1): a customer whose answer did not help is answered once more;
    only the same words a third time in a row, each answered, are not."""
    await one_turn(chat, LONG)
    age_all(chat, 30)
    chat.inbound(LONG)  # the first repeat
    chat.model.queue.append(said("עוד פעם"))
    await chat.run()
    assert chat.asked() == 2 and len(chat.port.sent) == 2
    age_all(chat, 30)
    chat.inbound(LONG)  # the third time
    chat.model.queue.append(said("לא אמורה להישלח"))
    await chat.run()
    assert chat.asked() == 2 and len(chat.port.sent) == 2  # no call, no reply
    assert chat.audited()[-1] == "duplicate"
    assert chat.events()[-2:] == ["3:customer_message", "3:turn_failed"]
    taken_once(chat)
    age_all(chat, 600)  # more than ten minutes after her replies
    chat.inbound(LONG)
    await chat.run()
    assert chat.asked() == 3 and len(chat.port.sent) == 3


async def test_a_reply_that_failed_to_send_is_not_one_the_customer_got(
    chat: Chat,
) -> None:
    """QA 1, with a single repeat as the rule (a non-default value): her answer never
    arrived, she writes the same words again, and she is answered, not dropped."""
    one = replace(LIMITS, duplicate_repeats=1)
    chat.port.fail_next(MessagingCode.REFUSED)
    await one_turn(chat, LONG, limits=one)
    assert chat.outbound() == ["1.1:failed:"]
    age_all(chat, 30)
    chat.inbound(LONG)
    chat.model.queue.append(said("הנה התשובה"))
    await chat.run(limits=one)
    assert chat.asked() == 2 and chat.bodies() == ["הנה התשובה"]
    assert "duplicate" not in chat.audited()
    # The same words once more, after one that WAS delivered: silent with one repeat.
    age_all(chat, 30)
    chat.inbound(LONG)
    await chat.run(limits=one)
    assert chat.asked() == 2 and chat.audited()[-1] == "duplicate"


async def test_a_failed_send_between_two_answers_does_not_make_the_third_a_duplicate(
    chat: Chat,
) -> None:
    """With the default two repeats: answered, answered but never delivered, again: the
    run is broken by the undelivered one, so she is answered."""
    await one_turn(chat, LONG)
    age_all(chat, 30)
    chat.port.fail_next(MessagingCode.REFUSED)
    await one_turn(chat, LONG)
    age_all(chat, 30)
    chat.inbound(LONG)
    chat.model.queue.append(said("שלישית נענית"))
    await chat.run()
    assert chat.asked() == 3 and chat.bodies()[-1] == "שלישית נענית"


async def test_a_yes_twice_and_a_tap_twice_are_answered_both_times(chat: Chat) -> None:
    label = "יום ראשון בבוקר בעשר וחצי"  # a tap's words are over 20 characters
    chat.inbound("אפשר תור?")
    chat.model.queue.append(with_choices("מתי?", label, "אחר"))
    await chat.run()
    for expected in (2, 3):
        age_all(chat, 5)
        chat.inbound(label, reply_id="1:c1")
        chat.model.queue.append(said("רשמתי"))
        await chat.run()
        assert chat.asked() == expected
    for expected in (4, 5):
        age_all(chat, 5)
        chat.inbound("כן")
        chat.model.queue.append(said("בסדר"))
        await chat.run()
        assert chat.asked() == expected
    assert "duplicate" not in chat.audited()


# --- criterion 13: codes in the audit, no text anywhere -----------------------------


async def test_every_stop_and_wait_has_its_code_and_nothing_private_is_written(
    chat: Chat, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    few = replace(LIMITS, turns_per_window=1, replies_per_day=3)
    await one_turn(chat, f"{PRIVATE_TEXT} שלום", limits=few)
    chat.inbound(f"{PRIVATE_TEXT} שניה")
    await chat.run(limits=few)  # a wait
    age_all(chat, 700)
    await one_turn(chat, f"{PRIVATE_TEXT} שלישית", limits=few)
    age_all(chat, 700)
    await one_turn(chat, f"{PRIVATE_TEXT} רביעית", limits=few)
    chat.inbound(f"{PRIVATE_TEXT} חמישית")
    await chat.run(limits=few)  # a stop
    await chat.run(limits=few)
    chat.inbound(f"{PRIVATE_TEXT} חמישית")
    await chat.run(limits=few)  # the same words again
    codes = chat.audited()
    assert "contact_throttled" in codes and "contact_cap" in codes
    audits = " ".join(chat.table("select payload::text from public.audit_events"))
    for kept in (caplog.text, audits):
        assert PRIVATE_TEXT not in kept
        assert "1234567" not in kept and USER_ID not in kept and "IL.1111" not in kept
    assert "contact_cap" in audits and "turns_in_window" in audits


# --- criterion 14: no mix of fixed lines passes the parts limit ---------------------


async def test_no_mix_of_fixed_lines_takes_a_contact_past_the_limit_by_more_than_one(
    chat: Chat,
) -> None:
    small = replace(LIMITS, parts_per_day=8, reply_max_parts=2)
    await one_turn(chat, "שלום", limits=small)
    (conversation,) = chat.chats()
    for round_ in range(14):
        if round_ == 4:
            spend(chat, conversation, "1.00")  # the business is at its cap
        if round_ == 9:
            chat.table(
                "update public.llm_calls set created_at = created_at - "
                "interval '25 hours'"
            )
        if round_ % 2 == 0:
            chat.inbound(None, kind="audio", handled="fixed_reply")
        else:
            chat.inbound(f"שאלה {round_}")
        # Every fifth round the model is unavailable: the one-part apology.
        no_model = {"llm": None} if round_ % 5 == 3 else {}
        await chat.run(limits=small, quiet_gap_seconds=0.0, **no_model)
        age_all(chat, 5)
        assert non_failed_parts(chat) <= small.parts_per_day + 1, round_
    assert lines_sent(chat, LINE) <= 1
    assert texts.FAILURE["he"] in chat.bodies()  # the mix really had an apology
    assert texts.NON_TEXT["he"] in chat.bodies() and texts.CAP_REACHED["he"] in (
        chat.bodies()
    )


# --- the owner's rule: every limit is a setting the claim really reads --------------


async def test_the_window_the_roll_and_the_repeat_are_the_settings_values(
    chat: Chat,
) -> None:
    mine = replace(
        LIMITS,
        replies_per_day=2,
        day_seconds=3600.0,
        turns_per_window=1,
        window_seconds=60.0,
        duplicate_window_seconds=30.0,
        duplicate_min_chars=5,
        duplicate_repeats=1,
    )
    await one_turn(chat, "ראשונה", limits=mine)
    age_all(chat, 5)
    chat.inbound("שניה")
    report = await chat.run(limits=mine)
    assert report.deferred_seconds is not None and 1 <= report.deferred_seconds <= 55
    age_all(chat, 56)  # the one turn is over a minute old, not over ten
    chat.model.queue.append(said("שניה נענתה"))
    assert (await chat.run(limits=mine)).turns == 1
    age_all(chat, 61)
    chat.inbound("שלישית")  # two replies in this hour: the third is a stop
    await chat.run(limits=mine)
    assert stopped(chat) == ["contact_cap:true"] and chat.bodies()[-1] == LINE
    age_all(chat, 3601)  # past the roll of one hour: she is answered again
    (stopped_chat,) = chat.chats()
    # T309 (Q4): the stop paused her; the owner gives the chat back.
    resume(chat, stopped_chat)
    chat.inbound("רביעית")
    chat.model.queue.append(said("רביעית נענתה"))
    await chat.run(limits=mine)
    assert chat.bodies()[-1] == "רביעית נענתה"
    # A repeat of five characters counts, within thirty seconds.
    age_all(chat, 5)
    chat.inbound("רביעית")
    asked = chat.asked()
    await chat.run(limits=mine)
    assert chat.asked() == asked and chat.audited()[-1] == "duplicate"
    age_all(chat, 61)  # over thirty seconds after her reply, and the window is free
    chat.inbound("רביעית")
    await chat.run(limits=mine)
    assert chat.asked() == asked + 1


# --- criterion 15: another business's contact, the same id --------------------------


async def test_a_contact_of_another_business_with_the_same_id_is_answered(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: Any,
    built: tuple[str, JobPrincipal],
) -> None:
    one = Chat(throwaway, auth_users, engine, built[1].role)
    two = Chat(throwaway, auth_users, engine, built[1].role, account="acc-b")
    assert one.business != two.business and USER_ID == "IL.1111"
    await one_turn(one, "שלום")
    (conversation,) = one.chats()
    spend(one, conversation, "0.50")
    seed_outbound(one, conversation, range(101, 120), 3)
    one.inbound("שאלה")
    await one.run()
    assert stopped(one) == ["contact_budget:true"]  # the first business stops her
    # The second business's contact, the same provider id, is answered; her counts
    # hold none of the first business's rows.
    await one_turn(two, "שלום, מה השעות?")
    assert two.bodies() == ["תשובה לשלום, מה השעות?"] and stopped(two) == []
    assert two.audited() == []

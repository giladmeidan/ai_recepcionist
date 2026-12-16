# ruff: noqa: F811 - the fixtures of `test_whatsapp_turn.py` are imported by name
"""The plan's limits in shadow (T458): after a customer's reply is delivered the worker
asks `billing.entitlements` what the plan would have limited and writes ONE audit event
for each turn and booking it would have. A throwaway database, the real job principal,
the real turn and tools, the fake messaging port, a scripted model and a clock only a
test moves (the fixtures of `test_whatsapp_turn.py`); nothing here reads the wall clock:
the period is the fixed clock's, and a trigger of the throwaway database stamps every
usage row with that same instant where a test counts usage.

What is pinned: no read and no row with `off`; the customer gets exactly the same turn
with `shadow` (events, parts, usage); each reason through the real turn and booking;
what is never checked (a fixed line, a closed turn, a failed turn, a window skip, a
recovery, the owner's own chats); a retried job records once; every fault is swallowed
and the next round runs; nothing a person said or is reaches a row or a log line; the
real worker handler on its settings; `allowance_left` against the preview. The table of
what is limited is `apps/api/tests/test_billing_entitlements.py`; the job principal's
grants and the cross-business case are the tenant-isolation suite's."""

import asyncio
import copy
import json
import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from aibos_api.core.db import create_session_factory
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.jobs.port import JobContext, JobId
from aibos_api.modules.billing import entitlements
from aibos_api.modules.billing.catalog import CATALOG_PATH, Catalog
from aibos_api.modules.billing.entitlements import PAYLOAD_KEYS, allowance_left
from aibos_api.modules.billing.rating import RatingError
from aibos_api.modules.billing.statements import preview
from aibos_api.modules.billing.subscriptions import start_trial
from aibos_api.modules.channels import WHATSAPP_TURN
from aibos_api.modules.channels import turn as turn_module
from aibos_api.modules.channels.turn import RECOVER_AFTER_SECONDS
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.llm import ProviderTimeout
from aibos_api.modules.receptionist import StoredReply, start_conversation
from aibos_api.modules.receptionist.conversations import start_simulation_chat
from aibos_api.modules.receptionist.models import TextPart
from aibos_workers import whatsapp
from sqlalchemy import text

from tests.integration.test_businesses import AuthUsers
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    LIMITS,
    NAME,
    USER_ID,
    VERIFIED_PHONE,
    Chat,
    booking,
    chat,
    engine,
    said,
)
from tests.integration.test_whatsapp_turn_faults import seed_chat, seed_turn
from tests.support.booking_world import TUESDAY, at
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

PLAN = "plan.placeholder.monthly.ils.v1"
ADDON = "addon.placeholder-booking.monthly.ils.v1"
TURN, BOOKING = "receptionist.turn", "booking.confirmed"
# The period holding the fixed clock (31 May 2027): [10 May, 10 June), local dates.
ANCHOR = date(2027, 5, 10)
WOULD_LIMIT = "billing_entitlement.would_limit"
SHADOW: dict[str, Any] = {"billing_enforcement": "shadow"}
Row = tuple[str, str, dict[str, Any]]  # target type, target id, payload


# --- the world ------------------------------------------------------------------------


async def subscribe(
    chat: Chat, prices: tuple[str, ...] = (PLAN, ADDON), status: str = "active"
) -> None:
    """A subscription whose period holds the clock, in `status`, with no trial left."""
    async with chat.scope(chat.business) as session:
        await start_trial(session, chat.business, list(prices), ANCHOR)
    chat.target.sql(
        f"update public.billing_subscriptions set status = '{status}', "
        f"trial_ends_at = null where business_id = '{chat.business}'"
    )


def limits(chat: Chat) -> list[Row]:
    """The business's would-limit events, as `postgres` reads them."""
    out: list[Row] = []
    for line in chat.table(
        "select target_type || '|' || target_id || '|' || payload::text "
        f"from public.audit_events where business_id = '{chat.business}' "
        f"and action = '{WOULD_LIMIT}' order by created_at"
    ):
        kind, target, payload = line.split("|", 2)
        out.append((kind, target, json.loads(payload)))
    return out


def stored(chat: Chat) -> dict[str, Any]:
    """Everything a customer's turn leaves, without the ids that differ per business:
    the events, the parts and what was sent, the usage rows, the model's calls and the
    rest of the audit trail."""
    return {
        "events": chat.events(),
        "outbound": chat.outbound(),
        "bodies": chat.bodies(),
        "usage": chat.table(
            "select metric || '|' || quantity || '|' || source_kind from "
            f"public.usage_events where business_id = '{chat.business}' order by 1"
        ),
        "asked": chat.asked(),
        "audit": chat.table(
            "select action || '|' || target_type from public.audit_events "
            f"where business_id = '{chat.business}' and action <> '{WOULD_LIMIT}' "
            "and action not like 'billing_subscription.%' order by 1"
        ),
    }


@pytest.fixture
def twin(
    chat: Chat,
    auth_users: AuthUsers,
    built: tuple[str, JobPrincipal],
) -> Chat:
    """A second business with the same salon, to run the same turn on with `off`."""
    return Chat(chat.target, auth_users, chat.engine, built[1].role, account="acc-2")


@pytest.fixture
def frozen_ledger(chat: Chat) -> Iterator[None]:
    """Every usage row of the throwaway database is recorded at the test's clock, so a
    count in the clock's period never depends on when the test runs."""
    chat.target.sql(
        "create function public.t458_freeze() returns trigger language plpgsql as "
        f"$f$ begin new.recorded_at := '{chat.now.isoformat()}'; return new; end $f$"
    )
    chat.target.sql(
        "create trigger t458_freeze before insert on public.usage_events "
        "for each row execute function public.t458_freeze()"
    )
    yield
    chat.target.sql("drop trigger t458_freeze on public.usage_events")
    chat.target.sql("drop function public.t458_freeze()")


def booking_allowance(included: int) -> Catalog:
    """The committed catalog, the booking add-on's allowance (no overage) changed."""
    data = copy.deepcopy(json.loads(CATALOG_PATH.read_text("utf-8")))
    for price in data["prices"]:
        for allowance in price["allowances"]:
            if allowance["metric"] == BOOKING:
                allowance["included"] = included
    return Catalog.model_validate(data)


async def ask_a_question(
    chat: Chat, text: str = "כמה עולה תספורת?", **deps: Any
) -> Any:
    chat.inbound(text)
    chat.model.queue.append(said("תספורת אישה עולה 120 שקלים.", outcome="answered"))
    return await chat.run(**deps)


async def book(chat: Chat, hour: int, question: str, **deps: Any) -> None:
    """One booking on WhatsApp: the read-back, then the yes that books `hour`."""
    chat.inbound(question)
    chat.model.queue.append(said(f"לאשר תספורת אישה, שלישי 1.6 בשעה {hour}:00?"))
    await chat.run(**deps)
    chat.inbound(f"כן, קבעי את זה ({hour})")
    chat.model.queue += [
        asking(booking(start=at(TUESDAY, hour).isoformat())),
        said(f"התור נקבע: שלישי 1.6 בשעה {hour}:00.", outcome="booked"),
    ]
    await chat.run(**deps)


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the turn asked `entitlements.would_limit` (the event of each call)."""
    calls: list[str] = []
    real = turn_module.would_limit

    async def watched(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs["event"])
        return await real(*args, **kwargs)

    monkeypatch.setattr(turn_module, "would_limit", watched)
    return calls


# --- off: nothing is read, nothing is written -----------------------------------------


async def test_with_off_a_turn_that_books_makes_no_entitlement_read_and_no_row(
    chat: Chat, spy: list[str]
) -> None:
    # No subscription: with `shadow` this business would get a row for each turn.
    await book(chat, 10, "אפשר תספורת אישה ביום שלישי בעשר?")
    assert chat.number("select count(*) from public.bookings") == 1
    assert spy == [] and limits(chat) == []


async def test_with_shadow_the_same_booking_is_asked_once_for_each_turn_and_booking(
    chat: Chat, spy: list[str]
) -> None:
    await book(chat, 10, "אפשר תספורת אישה ביום שלישי בעשר?", **SHADOW)
    assert spy == ["turn", "turn", "booking"]  # two replies, one booking made


# --- the customer gets exactly what `off` gives ---------------------------------------


async def test_a_suspended_business_gets_the_same_turn_with_shadow_as_with_off(
    chat: Chat, twin: Chat
) -> None:
    for each in (chat, twin):
        await subscribe(each, status="suspended")
    await ask_a_question(twin)  # off
    await ask_a_question(chat, billing_enforcement="shadow")

    assert stored(chat) == stored(twin)
    assert stored(chat)["events"] == ["1:customer_message", "1:reply"]
    assert len(chat.port.sent) == len(twin.port.sent) == 1
    assert [s.message for s in chat.port.sent] == [s.message for s in twin.port.sent]
    assert limits(twin) == []
    ((kind, target, payload),) = limits(chat)
    assert (kind, target) == ("business", str(chat.business))
    assert set(payload) == set(PAYLOAD_KEYS)
    assert (payload["event"], payload["reason"], payload["status"]) == (
        "turn",
        "suspended",
        "suspended",
    )
    assert payload["metric"] == TURN and payload["included"] is None
    assert payload["conversation_id"] == chat.chats()[0]


# --- each reason, through the real turn and booking -----------------------------------


async def test_a_business_with_no_subscription_records_no_subscription(
    chat: Chat,
) -> None:
    await ask_a_question(chat, billing_enforcement="shadow")
    ((kind, target, payload),) = limits(chat)
    assert (kind, target) == ("business", str(chat.business))
    assert payload == {
        "event": "turn",
        "reason": "no_subscription",
        "metric": TURN,
        "status": "none",
        "used": None,
        "included": None,
        "period": None,
        "conversation_id": chat.chats()[0],
    }


async def test_a_plan_without_the_booking_addon_limits_each_booking_once(
    chat: Chat,
) -> None:
    await subscribe(chat, (PLAN,))
    for hour, question in ((10, "תור אחד?"), (11, "ועוד תור אחד אפשר?")):
        await book(chat, hour, question, **SHADOW)
    # The turns are within the plan; each booking is not (it has no booking feature).
    rows = limits(chat)
    assert [(k, p["event"], p["reason"], p["metric"]) for k, _, p in rows] == [
        ("booking", "booking", "feature_not_included", BOOKING)
    ] * 2
    ids = chat.table(
        f"select id from public.bookings where business_id = '{chat.business}'"
    )
    assert sorted(t for _, t, _ in rows) == sorted(ids)
    # The same booking asked for again is the key's `already_done`: no second row.
    chat.inbound("כן, תקבעי את זה שוב")
    again = booking(start=at(TUESDAY, 11).isoformat())
    chat.model.queue += [asking(again), said("כבר קבוע.", outcome="booked")]
    await chat.run(billing_enforcement="shadow")
    assert chat.number("select count(*) from public.bookings") == 2
    assert chat.table(
        "select payload ->> 'repeat' from public.conversation_events "
        f"where kind = 'action' and payload ->> 'result' = 'booked' "
        f"and business_id = '{chat.business}' order by seq"
    ) == ["false", "false", "true"]
    assert len(limits(chat)) == 2


async def test_the_third_booking_of_an_allowance_of_two_is_limited_and_not_before(
    chat: Chat, frozen_ledger: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(entitlements, "load_catalog", lambda: booking_allowance(2))
    await subscribe(chat)
    for hour, question in ((9, "תור ראשון?"), (10, "תור שני?")):
        await book(chat, hour, question, **SHADOW)
    assert limits(chat) == []  # two of two: nothing limited
    await book(chat, 11, "ותור שלישי?", **SHADOW)
    ((kind, target, payload),) = limits(chat)
    third = chat.table(
        f"select id from public.bookings where business_id = '{chat.business}' "
        "order by starts_at desc limit 1"
    )[0]
    assert (kind, target) == ("booking", third)
    assert {
        k: payload[k] for k in ("event", "reason", "metric", "used", "included")
    } == {
        "event": "booking",
        "reason": "allowance_used",
        "metric": BOOKING,
        "used": 3,
        "included": 2,
    }
    assert payload["status"] == "active" and payload["period"] == 0
    # The customer still got her booking, whatever the plan would have said.
    assert chat.number("select count(*) from public.bookings") == 3
    assert chat.bodies()[-1].startswith("התור נקבע")


# --- what is never asked --------------------------------------------------------------


async def control(chat: Chat) -> None:
    """An ordinary question is asked about: one row. It proves the earlier turns of a
    test were skipped by the rule and not by a check that never runs."""
    before = len(limits(chat))
    await ask_a_question(chat, "שאלה רגילה לגמרי", billing_enforcement="shadow")
    assert len(limits(chat)) == before + 1


async def test_a_fixed_line_for_a_voice_note_is_not_a_turn_and_is_not_asked(
    chat: Chat, spy: list[str]
) -> None:
    chat.inbound(None, kind="audio", handled="fixed_reply")
    report = await chat.run(billing_enforcement="shadow")
    assert report.closed_turns == 1 and chat.events()[-1] == "1:reply"
    assert spy == [] and limits(chat) == []
    await control(chat)
    assert spy == ["turn"]


async def test_a_turn_closed_by_a_contact_limit_is_not_asked(
    chat: Chat, spy: list[str]
) -> None:
    one = replace(LIMITS, replies_per_day=1)
    await ask_a_question(chat, billing_enforcement="shadow", limits=one)
    assert len(limits(chat)) == 1
    chat.pass_time(5)
    chat.inbound("אפשר עוד שאלה?")
    await chat.run(billing_enforcement="shadow", limits=one)
    assert chat.table(
        "select payload ->> 'code' from public.conversation_events "
        f"where kind = 'turn_failed' and business_id = '{chat.business}'"
    ) == ["contact_cap"]
    assert spy == ["turn"] and len(limits(chat)) == 1  # the first turn's only


async def test_a_turn_that_failed_is_not_asked(chat: Chat, spy: list[str]) -> None:
    chat.inbound("שלום")
    chat.model.queue.append(ProviderTimeout("slow"))
    await chat.run(billing_enforcement="shadow")
    assert chat.events()[-1] == "1:turn_failed"
    assert spy == [] and limits(chat) == []
    await control(chat)


async def test_a_message_from_a_week_ago_and_a_late_reply_are_not_asked(
    chat: Chat, spy: list[str]
) -> None:
    chat.inbound("שלום", sent_ago=7 * 24 * 3600, age=7 * 24 * 3600)
    await chat.run(billing_enforcement="shadow")
    assert spy == [] and limits(chat) == []
    # A reply that finishes after the window closed is stored, not sent, and not asked.
    chat.inbound("שלום שוב", sent_ago=23 * 3600 + 59 * 60 + 30)
    chat.model.queue.append(said("שלום לך"))
    chat.model.hold = True
    task = asyncio.create_task(chat.run(billing_enforcement="shadow"))
    await chat.model.entered.wait()
    chat.now += timedelta(minutes=2)
    chat.model.release.set()
    report = await task
    assert report.turns == 1 and report.skipped == 1 and chat.port.sent == []
    assert spy == [] and limits(chat) == []


async def test_a_recovered_reply_is_not_asked_and_a_retried_job_records_once(
    chat: Chat, spy: list[str]
) -> None:
    # The reply was stored and the process died before the send: the next job sends it.
    first = chat.inbound("אני רוצה תור", age=300, sent_ago=300)
    conversation = seed_chat(chat)
    seed_turn(
        chat,
        conversation,
        1,
        sources=[first],
        ending=StoredReply(
            outcome="answered", parts=[TextPart(text="בטח")], facts=[]
        ).model_dump(mode="json"),
        kind="reply",
        age=RECOVER_AFTER_SECONDS + 60,
    )
    await chat.run(billing_enforcement="shadow")
    assert chat.bodies() == ["בטח"] and spy == [] and limits(chat) == []
    # A turn the job answered is recorded once, whatever the queue runs again.
    await ask_a_question(chat, billing_enforcement="shadow")
    assert len(limits(chat)) == 1
    for _ in range(3):
        await chat.run(billing_enforcement="shadow")
    assert len(limits(chat)) == 1 and spy == ["turn"]


# --- the owner's own chats are never limited ------------------------------------------


async def test_a_playground_a_simulation_and_a_customers_chat_are_told_apart(
    chat: Chat,
) -> None:
    (snapshot,) = chat.table(
        f"select id from public.snapshots where business_id = '{chat.business}'"
    )
    sessions = create_session_factory(chat.engine)
    async with user_session_scope(sessions, UserContext(user_id=chat.user)) as member:
        playground = (
            await start_conversation(member, chat.business, channel="playground")
        ).conversation_id
    async with chat.scope(chat.business) as session:
        simulated = (
            await start_simulation_chat(session, chat.business, uuid.UUID(snapshot))
        ).conversation_id
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום"))
    await chat.run()
    customers = uuid.UUID(chat.chats()[0])
    async with chat.scope(chat.business) as session:

        async def verdict(conversation: uuid.UUID) -> Any:
            return await entitlements.would_limit(
                session, chat.business, conversation, event="turn", now=chat.now
            )

        # No subscription: a customer's turn is limited, the owner's tools never are.
        assert (await verdict(customers)).reason.value == "no_subscription"
        assert await verdict(playground) is None
        assert await verdict(simulated) is None
        assert await verdict(uuid.uuid4()) is None  # a chat that is not there
    assert limits(chat) == []  # nothing wrote anything


# --- a fault never touches the customer's turn ----------------------------------------


async def two_rounds(chat: Chat, **deps: Any) -> Any:
    """One job, two rounds: a second message is stored as the first reply goes out."""
    chat.model.queue += [said("אחת"), said("שתיים")]
    sent = [False]
    original = turn_module.deliver_turn

    async def more_arrives(*args: Any, **kwargs: Any) -> Any:
        if not sent[0]:
            sent[0] = True
            chat.inbound("ועוד שאלה", age=30, sent_ago=30)
        return await original(*args, **kwargs)

    chat.inbound("שאלה ראשונה", age=30, sent_ago=30)
    turn_module.deliver_turn = more_arrives  # type: ignore[assignment]
    try:
        return await chat.run(**deps)
    finally:
        turn_module.deliver_turn = original  # type: ignore[assignment]


async def read_that_raises(session: Any, *_: Any, **__: Any) -> Any:
    await session.execute(text("select 1 / 0"))


async def read_that_hangs(*_: Any, **__: Any) -> Any:
    await asyncio.Event().wait()  # never set: only the bound ends it


def refused_payload(*_: Any, **__: Any) -> dict[str, Any]:
    return {"Bad Key": 1}


@pytest.mark.parametrize("fault", ["lost_price", "database", "payload", "hang"])
async def test_a_fault_in_the_check_changes_nothing_the_customer_gets(
    chat: Chat,
    twin: Chat,
    fault: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    deps: dict[str, Any] = {"billing_enforcement": "shadow"}
    if fault == "lost_price":
        for each in (chat, twin):
            await subscribe(each)
        # The price the subscription holds is gone from the catalog: `rate` refuses.
        chat.target.sql(
            "update public.billing_subscription_items set price_id = "
            f"'plan.gone.monthly.ils.v1' where business_id = '{chat.business}' "
            f"and price_id = '{PLAN}'"
        )
    elif fault == "database":
        monkeypatch.setattr(entitlements, "read_facts", read_that_raises)
    elif fault == "payload":
        monkeypatch.setattr(entitlements, "payload_of", refused_payload)
    else:
        monkeypatch.setattr(entitlements, "read_facts", read_that_hangs)
        deps["shadow_timeout_seconds"] = 0.05
    off = await two_rounds(twin)
    with caplog.at_level("DEBUG"):
        shadow = await two_rounds(chat, **deps)  # the job succeeds: nothing raised

    assert (shadow.turns, shadow.sent.sent) == (off.turns, off.sent.sent) == (2, 2)
    assert stored(chat) == stored(twin)
    assert limits(chat) == []  # a fault leaves no row
    warned = [r for r in caplog.records if "shadow check" in r.getMessage()]
    assert len(warned) == 2  # one line for each check that failed, the next round ran
    for record in warned:
        fields = record.fields  # type: ignore[attr-defined]
        assert set(fields) == {"error", "business_id"}
        assert fields["business_id"] == str(chat.business)
        assert VERIFIED_PHONE not in str(fields) and USER_ID not in str(fields)


async def test_a_cancelled_job_is_not_swallowed_by_the_check(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = asyncio.Event()

    async def waits(*_: Any, **__: Any) -> Any:
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(entitlements, "read_facts", waits)
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום"))
    task = asyncio.create_task(chat.run(billing_enforcement="shadow"))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


# --- nothing a person said or is ------------------------------------------------------


async def test_no_phone_contact_id_name_or_text_reaches_a_record_or_a_log_line(
    chat: Chat, caplog: pytest.LogCaptureFixture
) -> None:
    text = "קוראים לי דנה כהן והמספר שלי 050-1234567"
    with caplog.at_level("DEBUG"):
        await ask_a_question(chat, text, billing_enforcement="shadow")
    ((_, _, payload),) = limits(chat)
    assert set(payload) == set(PAYLOAD_KEYS)
    everything = json.dumps(limits(chat), ensure_ascii=False) + "\n".join(
        r.getMessage() + str(getattr(r, "fields", "")) for r in caplog.records
    )
    secrets = (VERIFIED_PHONE, "0501234567", "050-1234567", USER_ID, NAME, "דנה")
    for secret in (*secrets, str(chat.contact), str(chat.user), "קוראים לי"):
        assert secret not in everything, secret


# --- the real worker handler ----------------------------------------------------------


async def test_the_worker_handler_on_its_settings_records_one_event_for_a_turn(
    chat: Chat, throwaway: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The production path: `handle_whatsapp_turn` as the process configures it from its
    settings, with the job principal's own side transactions and the fake port."""
    monkeypatch.setattr(whatsapp, "process_llm", lambda: chat.model.runner())
    monkeypatch.setattr(whatsapp, "process_gate", lambda: None)
    settings = throwaway.settings.model_copy(
        update={
            "app_env": "local",
            "calendar_demo": False,
            "billing_enforcement": "shadow",
        }
    )
    before = list(whatsapp._config)
    try:
        config = whatsapp.configure(settings, messaging=chat.port)
        whatsapp._config[:] = [replace(config, clock=lambda: chat.now)]
        whatsapp.use_queue(InMemoryJobQueue([WHATSAPP_TURN]))
        chat.inbound("כמה עולה תספורת?")
        chat.model.queue.append(said("תספורת אישה עולה 120 שקלים."))
        context = JobContext(
            business_id=chat.business,
            job_id=JobId(1),
            attempt=1,
            job_name=WHATSAPP_TURN.name,
            session=None,  # type: ignore[arg-type]
            side=lambda: chat.scope.side(chat.business),
        )
        await whatsapp.handle_whatsapp_turn(context, chat.payload())
    finally:
        whatsapp._config[:] = before
    assert chat.bodies() == ["תספורת אישה עולה 120 שקלים."]
    ((kind, _, payload),) = limits(chat)
    assert kind == "business" and set(payload) == set(PAYLOAD_KEYS)
    assert (payload["event"], payload["reason"]) == ("turn", "no_subscription")


# --- the allowance left is what the preview shows -------------------------------------


async def test_the_allowance_left_is_the_previews_for_an_item_active_half_the_period(
    chat: Chat,
) -> None:
    await subscribe(chat)
    # The booking add-on from 25 May: 16 of the period's 31 days, 200 x 16 / 31 = 103.
    chat.target.sql(
        "update public.billing_subscription_items set active_from = '2027-05-25' "
        f"where business_id = '{chat.business}' and price_id = '{ADDON}'"
    )
    for n in range(5):
        chat.target.sql(
            "insert into public.usage_events (business_id, metric, quantity, "
            "source_kind, source_id, recorded_at) values "
            f"('{chat.business}', '{BOOKING}', 1, 'booking', 'k{n}', "
            f"'{(chat.now - timedelta(days=1)).isoformat()}')"
        )
    async with chat.scope(chat.business) as session:
        shown = await preview(session, chat.business, chat.now)
        assert shown is not None
        left = await allowance_left(session, chat.business, BOOKING, chat.now)
    assert shown.included[BOOKING] == 103 and shown.usage[BOOKING] == 5
    assert left == shown.included[BOOKING] - shown.usage[BOOKING] == 98


async def test_a_lost_price_is_a_rating_error_for_the_read_not_a_guess(
    chat: Chat,
) -> None:
    await subscribe(chat)
    chat.target.sql(
        "update public.billing_subscription_items set price_id = "
        f"'plan.gone.monthly.ils.v1' where business_id = '{chat.business}' "
        f"and price_id = '{PLAN}'"
    )
    async with chat.scope(chat.business) as session:
        with pytest.raises(RatingError):
            await allowance_left(session, chat.business, TURN, chat.now)

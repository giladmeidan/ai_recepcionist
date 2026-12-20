# ruff: noqa: F811 - the fixtures of `test_whatsapp_turn.py` are imported by name
"""The usage ledger on a throwaway database (T453): the three writers (a WhatsApp
part sent, a receptionist turn completed, a booking confirmed), each in the transaction
of its event and once per source; the owner's playground and a simulation recording
nothing; a rolled-back turn, send or booking leaving no row; a period's edges; and
"חיוב" showing this period's usage after one booking on WhatsApp. THROWAWAY ONLY
(the fixtures of `test_whatsapp_turn.py`: a business with a published salon, a WhatsApp
connection and a contact, the job principal's scope, the fake port, a scripted model).
The table's grants and policies are the tenant-isolation suite's.
"""

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import SessionFactory, create_session_factory
from aibos_api.modules.billing.catalog import load_catalog
from aibos_api.modules.billing.periods import Cycle, period_at, period_number
from aibos_api.modules.billing.rating import PinnedItem, included_units
from aibos_api.modules.billing.statements import close_period
from aibos_api.modules.billing.subscriptions import start_trial
from aibos_api.modules.billing.usage import (
    BOOKING_CONFIRMED,
    RECEPTIONIST_TURN,
    SOURCE_BOOKING,
    SOURCE_CHANNEL_MESSAGE,
    SOURCE_CONVERSATION_TURN,
    WHATSAPP_OUTBOUND_PART,
    record_chat_usage,
    record_chat_usage_kept,
    record_usage,
    usage_totals,
)
from aibos_api.modules.channels import sent_part_ids
from aibos_api.modules.channels.port import MessagingCode
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.llm import ProviderTimeout
from aibos_api.modules.receptionist import (
    Inbound,
    run_turn,
    start_conversation,
)
from aibos_api.modules.receptionist import whatsapp_texts as texts
from aibos_api.modules.receptionist.conversations import (
    BegunTurn,
    append_ending,
    begin_turn_as_job,
    start_simulation_chat,
)
from aibos_api.modules.receptionist.turn import finish_turn
from aibos_api.modules.tools import confirmed_booking_keys
from aibos_workers.billing import period_sources

from tests.integration.test_businesses import AuthUsers, Seed, bearer, seed
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_turn import asking, tool_results
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    Chat,
    api_engine,
    booking,
    chat,
    engine,
    read_back_and_yes,
    said,
)

pytestmark = pytest.mark.anyio

PLAN = "plan.placeholder.monthly.ils.v1"
ADDON = "addon.placeholder-booking.monthly.ils.v1"
METRICS = (WHATSAPP_OUTBOUND_PART, RECEPTIONIST_TURN, BOOKING_CONFIRMED)


def ledger(chat: Chat) -> dict[str, int]:
    """The business's usage rows by metric, read as `postgres`."""
    rows = chat.table(
        "select metric || '|' || sum(quantity) from public.usage_events "
        f"where business_id = '{chat.business}' group by metric"
    )
    return {r.split("|")[0]: int(r.split("|")[1]) for r in rows}


def rows(chat: Chat) -> int:
    return chat.number(
        "select count(*) from public.usage_events "
        f"where business_id = '{chat.business}'"
    )


async def book_on_whatsapp(chat: Chat) -> None:
    """Two turns: the read-back, then the booking the customer said yes to."""
    await read_back_and_yes(chat)
    chat.model.queue += [
        asking(booking()),
        said("התור נקבע: שלישי 1.6 בשעה 10:00.", outcome="booked"),
    ]
    await chat.run()
    assert chat.number("select count(*) from public.bookings") == 1


# --- the three writers, once per source ----------------------------------------------


async def test_a_whatsapp_booking_records_its_parts_its_turns_and_its_booking(
    chat: Chat,
) -> None:
    await book_on_whatsapp(chat)
    sent = len(chat.port.sent)
    assert sent >= 2
    assert ledger(chat) == {
        WHATSAPP_OUTBOUND_PART: sent,
        RECEPTIONIST_TURN: 2,
        BOOKING_CONFIRMED: 1,
    }
    # The sources are the events' own ids: the message rows, `<chat>:<turn>`, the key.
    assert chat.table(
        "select source_kind || '|' || count(distinct source_id) from "
        f"public.usage_events where business_id = '{chat.business}' "
        "group by source_kind order by 1"
    ) == ["booking|1", f"channel_message|{sent}", "conversation_turn|2"]
    assert (
        chat.number(
            "select count(*) from public.usage_events u join public.channel_messages m "
            "on m.business_id = u.business_id and m.id::text = u.source_id "
            "where u.source_kind = 'channel_message' and m.delivery_status = 'sent'"
        )
        == sent
    )


async def test_a_retried_job_and_a_repeated_booking_call_record_each_source_once(
    chat: Chat,
) -> None:
    await book_on_whatsapp(chat)
    once = ledger(chat)
    # The queue runs the same job again: nothing new to answer, nothing to send.
    await chat.run()
    assert ledger(chat) == once
    # The model asks for the same booking again: the key answers `already_done`, no
    # second booking and no second usage row (the new turn itself is one more turn).
    chat.inbound("כן, תקבעי לי את זה")
    chat.model.queue += [asking(booking()), said("כבר קבוע.", outcome="booked")]
    await chat.run()
    assert chat.number("select count(*) from public.bookings") == 1
    assert ledger(chat)[BOOKING_CONFIRMED] == 1
    assert ledger(chat)[RECEPTIONIST_TURN] == once[RECEPTIONIST_TURN] + 1


async def test_each_writer_called_twice_for_one_source_writes_one_row(
    chat: Chat,
) -> None:
    await book_on_whatsapp(chat)
    before = rows(chat)
    (part,) = chat.table(
        "select id from public.channel_messages where direction = 'outbound' "
        f"and business_id = '{chat.business}' order by turn, part limit 1"
    )
    (key,) = chat.table(
        f"select booking_key from public.bookings where business_id = '{chat.business}'"
    )
    (conversation,) = chat.chats()
    async with chat.scope.side(chat.business) as session:
        for metric, kind, source in (
            (WHATSAPP_OUTBOUND_PART, SOURCE_CHANNEL_MESSAGE, part),
            (RECEPTIONIST_TURN, SOURCE_CONVERSATION_TURN, f"{conversation}:1"),
            (BOOKING_CONFIRMED, SOURCE_BOOKING, key),
        ):
            for _ in range(2):
                assert not await record_chat_usage(
                    session,
                    chat.business,
                    uuid.UUID(conversation),
                    metric,
                    1,
                    kind,
                    source,
                )
        # The raw writer says so too: first True, then False.
        assert await record_usage(
            session, chat.business, BOOKING_CONFIRMED, 1, "booking", "another-key"
        )
        assert not await record_usage(
            session, chat.business, BOOKING_CONFIRMED, 1, "booking", "another-key"
        )
    assert rows(chat) == before + 1


@pytest.mark.parametrize(
    ("code", "status"),
    [(MessagingCode.UNKNOWN, "unknown"), (MessagingCode.REFUSED, "failed")],
)
async def test_a_message_that_failed_or_may_have_arrived_is_not_counted(
    chat: Chat, code: MessagingCode, status: str
) -> None:
    """A part is counted when the provider accepted it (`sent`): not a refusal, and not
    an outcome nobody knows. The turn she completed still is one."""
    chat.inbound("שלום, כמה עולה תספורת?")
    chat.model.queue.append(said("תספורת עולה 120."))
    chat.port.fail_next(code)
    await chat.run()
    assert chat.table(
        "select delivery_status from public.channel_messages where direction = "
        f"'outbound' and business_id = '{chat.business}'"
    ) == [status]
    assert ledger(chat) == {RECEPTIONIST_TURN: 1}


# --- the owner's tools record nothing ------------------------------------------------


async def book_in_playground(chat: Chat) -> None:
    """The owner's own booking in the playground: it books; the ledger records none."""
    sessions: SessionFactory = create_session_factory(chat.api_engine)

    def as_member() -> Any:
        return user_session_scope(sessions, UserContext(user_id=chat.user))

    async with as_member() as session:
        conversation = (
            await start_conversation(session, chat.business, channel="playground")
        ).conversation_id

    async def says(text: str) -> None:
        await run_turn(
            as_member,
            chat.model.runner(),
            chat.business,
            Inbound(
                conversation_id=conversation,
                channel="playground",
                message_key=uuid.uuid4(),
                text=text,
            ),
            clock=lambda: chat.now,
            calendar=FakeCalendar(),
        )

    chat.model.queue.append(
        said("לאשר תספורת אישה, שלישי 1.6 בשעה 10:00, דנה כהן, 050-1234567?")
    )
    await says("תספורת אישה בעשר, דנה כהן 050-1234567")
    chat.model.queue += [
        asking(booking("050-1234567")),
        said("נקבע", outcome="booked"),
    ]
    await says("כן, קבעי")


async def test_the_playground_records_nothing_not_even_a_booking(chat: Chat) -> None:
    await book_in_playground(chat)
    assert chat.number("select count(*) from public.bookings") == 1  # it did book
    assert chat.number("select count(*) from public.conversation_events") >= 4
    assert rows(chat) == 0


async def test_a_simulated_chat_records_nothing_not_even_a_simulated_booking(
    chat: Chat,
) -> None:
    (snapshot,) = chat.table(
        f"select id from public.snapshots where business_id = '{chat.business}'"
    )

    def side() -> Any:
        return chat.scope.side(chat.business)

    async with side() as session:
        simulated = await start_simulation_chat(
            session, chat.business, uuid.UUID(snapshot)
        )
    calendar = FakeCalendar.for_simulation()

    async def says(text: str) -> None:
        async with side() as session:
            begun = await begin_turn_as_job(
                session,
                chat.business,
                Inbound(
                    conversation_id=simulated.conversation_id,
                    channel="simulation",
                    message_key=uuid.uuid4(),
                    text=text,
                ),
            )
        await finish_turn(
            side,
            chat.model.runner(),
            begun,
            clock=lambda: chat.now,
            calendar=calendar,
            as_job=True,
        )

    chat.model.queue.append(
        said("לאשר תספורת אישה, שלישי 1.6 בשעה 10:00, דנה כהן, 050-1234567?")
    )
    await says("תספורת אישה בעשר, דנה כהן 050-1234567")
    chat.model.queue += [
        asking(booking("050-1234567")),
        said("נקבע", outcome="booked"),
    ]
    await says("כן, קבעי")
    assert chat.table(
        "select simulated::text from public.bookings "
        f"where business_id = '{chat.business}'"
    ) == ["true"]
    assert rows(chat) == 0


# --- one transaction with the event --------------------------------------------------


class Boom(Exception):
    pass


def fail_after_writing(
    monkeypatch: pytest.MonkeyPatch, target: str, *, times: int | None = None
) -> None:
    """Make the writer at `aibos_api.modules.<target>` write its row and then raise, for
    `times` calls (every call when None): what is left of the event shows whether the
    row went with it. The real writer is the one this file imports."""
    real = {
        "record_chat_usage": record_chat_usage,
        "record_chat_usage_kept": record_chat_usage_kept,
    }[target.rpartition(".")[2]]
    calls = 0

    async def record(*args: Any, **kwargs: Any) -> bool:
        nonlocal calls
        calls += 1
        written = await real(*args, **kwargs)
        if times is None or calls <= times:
            raise Boom
        return written

    monkeypatch.setattr(f"aibos_api.modules.{target}", record)


def usage_fault(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fault of the ledger itself (a missing grant, a bad metric) that repeats: the
    row is written inside the savepoint of `record_chat_usage_kept`, then it fails."""
    fail_after_writing(monkeypatch, "billing.usage.record_chat_usage")


async def test_a_turn_whose_ledger_write_fails_ends_as_internal_error_with_no_usage(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_after_writing(monkeypatch, "receptionist.turn.record_chat_usage")
    chat.inbound("שלום, כמה עולה תספורת?")
    chat.model.queue.append(said("תספורת עולה 120."))
    await chat.run()
    # Nothing outside has happened yet, so the whole ending rolls back: the reply is not
    # stored, the turn fails with its code and no turn is counted.
    assert chat.table(
        "select kind || ':' || coalesce(payload ->> 'code', '') from "
        "public.conversation_events where kind in ('reply', 'turn_failed') "
        f"and business_id = '{chat.business}'"
    ) == ["turn_failed:internal_error"]
    # Her apology went out as a part (a sent message is billed whatever it says).
    assert RECEPTIONIST_TURN not in ledger(chat)


async def test_a_send_whose_transaction_rolls_back_is_not_counted_either(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_after_writing(monkeypatch, "channels.outbox.record_chat_usage_kept")
    chat.inbound("שלום, כמה עולה תספורת?")
    chat.model.queue.append(said("תספורת עולה 120."))
    with pytest.raises(Boom):
        await chat.run()
    # The row says `pending`, as a crash after the send leaves it, and the ledger has
    # no part: a rolled-back transaction leaves no usage row.
    assert chat.table(
        "select delivery_status from public.channel_messages where direction = "
        f"'outbound' and business_id = '{chat.business}'"
    ) == ["pending"]
    assert WHATSAPP_OUTBOUND_PART not in ledger(chat)


async def test_a_ledger_fault_never_undoes_a_part_the_provider_accepted(
    chat: Chat, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    usage_fault(monkeypatch)
    chat.inbound("שלום, כמה עולה תספורת?")
    chat.model.queue.append(said("תספורת עולה 120."))
    with caplog.at_level("ERROR"):
        await chat.run()
    # The part is `sent` with the provider's id (Meta's statuses can find it), nothing
    # is retried or stopped, the savepoint took the usage row with it, the fault is
    # logged and the customer's number is nowhere in it.
    sent = chat.outbound()
    assert len(sent) == len(chat.port.sent) >= 1
    assert all(":sent:" in o and not o.endswith(":") for o in sent), sent
    assert WHATSAPP_OUTBOUND_PART not in ledger(chat)
    assert rows(chat) == 1 and ledger(chat) == {RECEPTIONIST_TURN: 1}
    missed = [
        r for r in caplog.records if r.getMessage() == "a usage row was not recorded"
    ]
    assert len(missed) == len(sent)
    assert "Boom" in str(missed[0].fields)  # type: ignore[attr-defined]


async def test_a_booking_whose_transaction_keeps_failing_leaves_no_usage(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    await read_back_and_yes(chat)
    fail_after_writing(monkeypatch, "tools.booking.record_chat_usage_kept")
    chat.model.queue += [asking(booking()), said("לא הצלחתי לקבוע.")]
    await chat.run()
    # The transaction and the kept-row transaction both roll back: no row, and no
    # usage row either (the calendar event of this case is the booking tests' business).
    assert chat.number("select count(*) from public.bookings") == 0
    assert BOOKING_CONFIRMED not in ledger(chat)


async def test_a_one_shot_failure_after_the_ledger_write_keeps_the_booking_once(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    await read_back_and_yes(chat)
    fail_after_writing(monkeypatch, "tools.booking.record_chat_usage_kept", times=1)
    chat.model.queue += [asking(booking()), said("לא הצלחתי לקבוע.")]
    await chat.run()
    # The first transaction rolled back with its usage row; the kept-row transaction
    # made the booking and recorded it: one booking, one usage row, one calendar event.
    assert chat.number("select count(*) from public.bookings") == 1
    assert ledger(chat)[BOOKING_CONFIRMED] == 1
    assert isinstance(chat.calendar, FakeCalendar) and len(chat.calendar.events) == 1
    # The same key asked again answers as a repeat and records nothing more.
    chat.inbound("כן, תקבעי לי את זה")
    chat.model.queue += [asking(booking()), said("כבר קבוע.", outcome="booked")]
    await chat.run()
    # Her last reply was the apology, which reads nothing back: the key still answers
    # first (T330 review S2), so the model is told it is done, never "nothing booked".
    (result,) = tool_results(chat.model.requests[-1])
    assert json.loads(result.content)["already_done"] is True
    assert chat.number("select count(*) from public.bookings") == 1
    assert ledger(chat)[BOOKING_CONFIRMED] == 1
    assert len(chat.calendar.events) == 1


async def test_a_ledger_fault_never_loses_a_booking_the_calendar_confirmed(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    await read_back_and_yes(chat)
    usage_fault(monkeypatch)
    chat.model.queue += [
        asking(booking()),
        said("התור נקבע: שלישי 1.6 בשעה 10:00.", outcome="booked"),
    ]
    await chat.run()
    # Only the usage row rolled back (its savepoint): the calendar event, the booking
    # row and its audit event stand; she is told it is booked.
    assert isinstance(chat.calendar, FakeCalendar) and len(chat.calendar.events) == 1
    assert chat.number("select count(*) from public.bookings") == 1
    assert (
        chat.number(
            "select count(*) from public.audit_events where action = 'booking.created' "
            f"and business_id = '{chat.business}'"
        )
        == 1
    )
    assert BOOKING_CONFIRMED not in ledger(chat)
    assert chat.events()[-1] == "2:reply"


# --- what is not a turn --------------------------------------------------------------


async def test_a_turn_the_model_failed_on_is_not_counted_and_only_the_apology_is(
    chat: Chat,
) -> None:
    chat.inbound("שלום")
    chat.model.queue.append(ProviderTimeout("slow"))
    await chat.run()
    assert chat.events() == ["1:customer_message", "1:turn_failed"]
    assert chat.bodies() == [texts.FAILURE["he"]]
    assert ledger(chat) == {WHATSAPP_OUTBOUND_PART: 1}  # a turn she got no answer to
    # A writer that comes late for that turn stores nothing and is not billed: `also`
    # never runs, as for a turn that was `interrupted` meanwhile.
    ran: list[int] = []

    async def also(session: Any) -> None:
        ran.append(1)
        await record_usage(
            session, chat.business, RECEPTIONIST_TURN, 1, "conversation_turn", "late"
        )

    (conversation,) = chat.chats()
    (snapshot,) = chat.table(
        "select snapshot_id from public.conversations "
        f"where id = '{conversation}' and business_id = '{chat.business}'"
    )
    late = BegunTurn(
        business_id=chat.business,
        conversation_id=uuid.UUID(conversation),
        turn=1,
        snapshot_id=uuid.UUID(snapshot),
        channel="whatsapp",
        text="שלום",
        contact_phone=None,
        contact_name=None,
    )
    seen = await append_ending(
        lambda: chat.scope.side(chat.business),
        late,
        "reply",
        {"text": "late"},
        also=also,
    )
    assert ran == [] and seen.state == "failed"
    assert chat.events() == ["1:customer_message", "1:turn_failed"]
    assert ledger(chat) == {WHATSAPP_OUTBOUND_PART: 1}


async def test_a_fixed_line_is_not_a_turn_only_its_part_is_counted(chat: Chat) -> None:
    chat.inbound(None, kind="audio", handled="fixed_reply")
    await chat.run()
    assert chat.asked() == 0 and chat.bodies() == [texts.NON_TEXT["he"]]
    assert chat.events() == ["1:customer_message", "1:reply"]
    assert ledger(chat) == {WHATSAPP_OUTBOUND_PART: 1}  # no model call, no turn


# --- the period's edges --------------------------------------------------------------


async def test_a_row_at_the_exact_end_of_a_period_is_the_next_periods(
    chat: Chat,
) -> None:
    start = datetime(2027, 1, 31, 22, 0, tzinfo=UTC)  # Feb 1 00:00 in Jerusalem
    end = datetime(2027, 2, 28, 22, 0, tzinfo=UTC)
    after = datetime(
        2027, 3, 31, 21, 0, tzinfo=UTC
    )  # Apr 1 00:00 (UTC+3 from 26 March)
    for second, when in enumerate(
        (
            start - timedelta(seconds=1),  # the period before
            start,
            end - timedelta(seconds=1),
            end,  # the next period's
        )
    ):
        chat.target.sql(
            "insert into public.usage_events (business_id, metric, quantity, "
            "source_kind, source_id, recorded_at) values "
            f"('{chat.business}', '{RECEPTIONIST_TURN}', 1, 'conversation_turn', "
            f"'edge:{second}', '{when.isoformat()}')"
        )
    chat.target.sql(
        "insert into public.usage_events (business_id, metric, quantity, source_kind, "
        f"source_id, recorded_at) values ('{chat.business}', '{BOOKING_CONFIRMED}', 3, "
        f"'booking', 'edge', '{start.isoformat()}')"
    )
    sessions = create_session_factory(chat.api_engine)
    async with user_session_scope(sessions, UserContext(user_id=chat.user)) as session:
        february = await usage_totals(session, chat.business, start, end)
        march = await usage_totals(session, chat.business, end, after)
        nothing = await usage_totals(session, chat.business, end, end)
    assert february == {RECEPTIONIST_TURN: 2, BOOKING_CONFIRMED: 3}
    assert march == {RECEPTIONIST_TURN: 1}
    assert nothing == {}


# --- "חיוב" ---------------------------------------------------------------------------


class Screen:
    def __init__(self, chat: Chat, settings: Any, user: Any) -> None:
        app = create_app(settings)
        app.state.session_factory = create_session_factory(chat.api_engine)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://t",
        )
        self.url = f"/v1/businesses/{chat.business}/billing"
        self.headers = bearer(user)

    async def subscription(self) -> dict[str, Any]:
        sent = await self.client.get(self.url, headers=self.headers)
        assert sent.status_code == 200, sent.text
        subscription: dict[str, Any] | None = sent.json()["subscription"]
        assert subscription is not None
        return subscription

    async def usage(self) -> dict[str, dict[str, Any]]:
        return {line["metric"]: line for line in (await self.subscription())["usage"]}


@pytest.fixture
async def screen(
    chat: Chat, throwaway: Any, auth_users: AuthUsers
) -> AsyncIterator[Screen]:
    made = Screen(chat, throwaway.settings, auth_users[0])
    try:
        yield made
    finally:
        await made.client.aclose()


async def start_in_this_period(
    chat: Chat, plan: list[str], *, days_ago: int = 3, trial_over: bool = True
) -> date:
    """A subscription whose period began `days_ago` days ago; its anchor. By default
    it is `active` with no trial, so the whole period is billed; `trial_over=False`
    keeps the 14-day trial `start_trial` gives."""
    (today,) = chat.table("select (now() at time zone 'Asia/Jerusalem')::date")
    anchor = date.fromisoformat(today) - timedelta(days=days_ago)
    async with chat.scope(chat.business) as session:
        await start_trial(session, chat.business, plan, anchor)
    if trial_over:
        chat.target.sql(
            "update public.billing_subscriptions set status = 'active', "
            f"trial_ends_at = null where business_id = '{chat.business}'"
        )
    return anchor


async def test_after_one_booking_on_whatsapp_the_screen_shows_this_periods_usage(
    chat: Chat, screen: Screen
) -> None:
    await start_in_this_period(chat, [PLAN, ADDON])
    empty = await screen.usage()
    assert {k: v["used"] for k, v in empty.items()} == dict.fromkeys(METRICS, 0)
    await book_on_whatsapp(chat)
    seen = await screen.usage()
    assert seen[WHATSAPP_OUTBOUND_PART]["used"] == len(chat.port.sent)
    assert seen[RECEPTIONIST_TURN]["used"] == 2
    assert seen[BOOKING_CONFIRMED]["used"] == 1
    # Against the allowance the subscription's prices give for the whole period (the
    # plan's 300 turns and 1000 parts, the add-on's 200 bookings), and the unit.
    assert {k: (v["included"], v["unit"]) for k, v in seen.items()} == {
        WHATSAPP_OUTBOUND_PART: (1000, "message"),
        RECEPTIONIST_TURN: (300, "turn"),
        BOOKING_CONFIRMED: (200, "booking"),
    }


async def test_an_addon_from_mid_period_is_prorated_and_the_period_before_is_not_shown(
    chat: Chat, screen: Screen
) -> None:
    anchor = await start_in_this_period(chat, [PLAN, ADDON])
    mid = anchor + timedelta(days=14)
    chat.target.sql(
        "update public.billing_subscription_items set active_from = "
        f"'{mid.isoformat()}' where business_id = '{chat.business}' "
        f"and price_id = '{ADDON}'"
    )
    sent = await screen.client.get(screen.url, headers=screen.headers)
    period = sent.json()["subscription"]["period"]
    start = datetime.fromisoformat(period["start"])
    # One row a second before the period started and one on its first instant: only the
    # second is this period's.
    for source, when in (("before", start - timedelta(seconds=1)), ("first", start)):
        chat.target.sql(
            "insert into public.usage_events (business_id, metric, quantity, "
            "source_kind, source_id, recorded_at) values "
            f"('{chat.business}', '{RECEPTIONIST_TURN}', 5, 'conversation_turn', "
            f"'{source}', '{when.isoformat()}')"
        )
    seen = await screen.usage()
    assert seen[RECEPTIONIST_TURN]["used"] == 5
    zone = ZoneInfo("Asia/Jerusalem")
    now = datetime.fromisoformat(chat.table("select now()")[0])
    expected = included_units(
        load_catalog(),
        period_at(anchor, Cycle.MONTHLY, now, zone),
        [PinnedItem(PLAN, 1, anchor, None), PinnedItem(ADDON, 1, mid, None)],
    )
    # The add-on's 200 bookings count for the days it is active, not the whole period.
    assert 0 < seen[BOOKING_CONFIRMED]["included"] < 200
    assert {k: v["included"] for k, v in seen.items()} == {
        WHATSAPP_OUTBOUND_PART: expected[WHATSAPP_OUTBOUND_PART],
        RECEPTIONIST_TURN: expected[RECEPTIONIST_TURN],
        BOOKING_CONFIRMED: expected[BOOKING_CONFIRMED],
    }


async def test_a_price_the_catalog_lost_still_shows_what_was_used(
    chat: Chat, screen: Screen
) -> None:
    await start_in_this_period(chat, [PLAN])
    chat.target.sql(
        "update public.billing_subscription_items set price_id = "
        f"'plan.gone.monthly.ils.v1' where business_id = '{chat.business}'"
    )
    await book_on_whatsapp(chat)
    seen = await screen.usage()
    assert seen[RECEPTIONIST_TURN]["used"] == 2
    assert {v["included"] for v in seen.values()} == {None}


async def test_a_period_across_the_clocks_change_and_another_business_are_ignored(
    chat: Chat,
) -> None:
    """The salon's March 2027 runs from Mar 1 00:00 (UTC+2) to Apr 1 00:00 (UTC+3: the
    clocks went forward on 26 March), 743 hours long. The user is a member of a second
    business too, so Row-Level Security shows both: only the explicit filter keeps the
    other one out."""
    period = period_number(
        date(2027, 3, 1), Cycle.MONTHLY, 0, ZoneInfo("Asia/Jerusalem")
    )
    assert (period.start, period.end) == (
        datetime(2027, 2, 28, 22, 0, tzinfo=UTC),
        datetime(2027, 3, 31, 21, 0, tzinfo=UTC),
    )
    (other,) = seed(chat.target, Seed(chat.user, "B"))
    for business, source, when, quantity in (
        (chat.business, "a-before", period.start - timedelta(seconds=1), 100),
        (chat.business, "a-first", period.start, 1),
        (chat.business, "a-after-change", datetime(2027, 3, 26, 21, 30, tzinfo=UTC), 2),
        (chat.business, "a-last", period.end - timedelta(seconds=1), 4),
        (chat.business, "a-next", period.end, 100),
        (other, "b-inside", datetime(2027, 3, 15, 9, 0, tzinfo=UTC), 1000),
    ):
        chat.target.sql(
            "insert into public.usage_events (business_id, metric, quantity, "
            "source_kind, source_id, recorded_at) values "
            f"('{business}', '{RECEPTIONIST_TURN}', {quantity}, 'conversation_turn', "
            f"'{source}', '{when.isoformat()}')"
        )
    sessions = create_session_factory(chat.api_engine)
    async with user_session_scope(sessions, UserContext(user_id=chat.user)) as session:
        mine = await usage_totals(session, chat.business, period.start, period.end)
        theirs = await usage_totals(session, other, period.start, period.end)
    assert mine == {RECEPTIONIST_TURN: 7}
    assert theirs == {RECEPTIONIST_TURN: 1000}


async def test_the_usage_card_is_what_the_bill_counts_trial_units_apart(
    chat: Chat, screen: Screen
) -> None:
    """T455 review R2: the card and the preview read one function. The trial ended mid
    period: its units are the trial's, the paid window is what rates, and the allowance
    is the plan's over the billed days only, with an add-on that began later still
    prorated. The card says what the owner's preview rates."""
    anchor = await start_in_this_period(
        chat, [PLAN, ADDON], days_ago=20, trial_over=False
    )
    trial_end = anchor + timedelta(days=14)
    mid = anchor + timedelta(days=17)
    chat.target.sql(
        "update public.billing_subscription_items set active_from = "
        f"'{mid.isoformat()}' where business_id = '{chat.business}' "
        f"and price_id = '{ADDON}'"
    )
    zone = ZoneInfo("Asia/Jerusalem")

    def at(day: date, hour: int = 12) -> datetime:
        return datetime(day.year, day.month, day.day, hour, tzinfo=zone)

    for source, when, quantity in (
        ("in-trial", at(anchor + timedelta(days=2)), 100),
        ("after-trial", at(trial_end + timedelta(days=1)), 40),
    ):
        chat.target.sql(
            "insert into public.usage_events (business_id, metric, quantity, "
            "source_kind, source_id, recorded_at) values "
            f"('{chat.business}', '{RECEPTIONIST_TURN}', {quantity}, "
            f"'conversation_turn', '{source}', '{when.isoformat()}')"
        )
    subscription = await screen.subscription()
    card = {line["metric"]: line for line in subscription["usage"]}
    assert card[RECEPTIONIST_TURN]["used"] == 40  # the paid window, not 140
    assert subscription["trial_end_day"] == trial_end.isoformat()
    trial = {line["metric"]: line["used"] for line in subscription["trial_usage"]}
    assert trial[RECEPTIONIST_TURN] == 100
    period = subscription["period"]
    shaped = period_number(anchor, Cycle.MONTHLY, 0, zone)
    assert (period["first_day"], period["end_day"]) == (
        shaped.first_day.isoformat(),
        shaped.end_day.isoformat(),
    )
    expected = included_units(
        load_catalog(),
        shaped,
        [PinnedItem(PLAN, 1, anchor, None), PinnedItem(ADDON, 1, mid, None)],
        trial_end,
    )
    assert {k: v["included"] for k, v in card.items()} == {k: expected[k] for k in card}
    full = included_units(
        load_catalog(),
        shaped,
        [PinnedItem(PLAN, 1, anchor, None), PinnedItem(ADDON, 1, mid, None)],
    )
    assert expected[RECEPTIONIST_TURN] < full[RECEPTIONIST_TURN]  # prorated, not whole
    # The owner's preview says the same, line for line.
    sent = await screen.client.get(f"{screen.url}/preview", headers=screen.headers)
    assert sent.status_code == 200, sent.text
    preview = sent.json()["preview"]
    assert {line["metric"]: line for line in preview["usage"]} == card
    assert {line["metric"]: line for line in preview["trial_usage"]} == {
        line["metric"]: line for line in subscription["trial_usage"]
    }


# --- the close's reconciliation, with the real readers -------------------------------


async def test_the_real_readers_agree_with_the_ledger_and_the_close_counts_a_lost_row(
    chat: Chat,
) -> None:
    """T455 review QA 4: `confirmed_booking_keys` and `sent_part_ids` read the rows the
    real writers made, in the ledger's own key format; a booking of the owner's tools, a
    failed or unknown part and a row at the period's end are not in them; and a ledger
    row that was lost is counted, with `reconciled` true (a fault in a reader would make
    it false, which this test sees)."""
    await book_on_whatsapp(chat)
    for code in (MessagingCode.UNKNOWN, MessagingCode.REFUSED):
        chat.inbound("שלום, כמה עולה תספורת?")
        chat.model.queue.append(said("תספורת עולה 120."))
        chat.port.fail_next(code)
        await chat.run()
    anchor = await start_in_this_period(chat, [PLAN, ADDON], days_ago=40)
    zone = ZoneInfo("Asia/Jerusalem")
    period = period_number(anchor, Cycle.MONTHLY, 0, zone)
    inside = (period.start + timedelta(days=2)).isoformat()
    chat.target.sql(
        f"update public.bookings set created_at = '{inside}' "
        f"where business_id = '{chat.business}'; "
        f"update public.channel_messages set created_at = '{inside}' "
        f"where business_id = '{chat.business}'"
    )
    statuses = chat.table(
        "select delivery_status from public.channel_messages where direction = "
        f"'outbound' and business_id = '{chat.business}'"
    )
    assert {"unknown", "failed", "sent"} <= set(statuses)
    ledger_bookings = chat.table(
        "select source_id from public.usage_events where business_id = "
        f"'{chat.business}' and metric = '{BOOKING_CONFIRMED}' order by 1"
    )
    ledger_parts = chat.table(
        "select source_id from public.usage_events where business_id = "
        f"'{chat.business}' and metric = '{WHATSAPP_OUTBOUND_PART}' order by 1"
    )
    assert len(ledger_bookings) == 1 and len(ledger_parts) >= 2

    async def read(start: datetime, end: datetime) -> tuple[list[str], list[str]]:
        async with chat.scope(chat.business) as session:
            return (
                await confirmed_booking_keys(session, chat.business, start, end),
                await sent_part_ids(session, chat.business, start, end),
            )

    assert await read(period.start, period.end) == (
        ledger_bookings,
        sorted(ledger_parts),
    )  # the ledger's keys and ids: sent parts only, no unknown, no failed
    # the period's own edges: its first instant is in it, its end is the next one's
    chat.target.sql(
        f"update public.bookings set created_at = '{period.end.isoformat()}'; "
        f"update public.channel_messages set created_at = '{period.end.isoformat()}'"
    )
    assert await read(period.start, period.end) == ([], [])
    assert await read(period.end, period.end + timedelta(days=31)) == (
        ledger_bookings,
        sorted(ledger_parts),
    )
    chat.target.sql(
        f"update public.bookings set created_at = '{period.start.isoformat()}'; "
        f"update public.channel_messages set created_at = '{period.start.isoformat()}'"
    )
    assert (await read(period.start, period.end))[0] == ledger_bookings
    # the owner's own tools are not the ledger's: a playground booking, inside the
    # period, is not read
    chat.target.sql(
        f"update public.bookings set created_at = '{inside}' "
        f"where business_id = '{chat.business}'"
    )
    await book_in_playground(chat)
    assert chat.number("select count(*) from public.bookings") == 2
    chat.target.sql(
        f"update public.bookings set created_at = '{inside}' "
        f"where business_id = '{chat.business}'"
    )
    assert (await read(period.start, period.end))[0] == ledger_bookings
    # The close with the worker's own reader: nothing missing, reconciled; then one
    # booking row and one part row of the ledger lost.
    chat.target.sql(
        "delete from public.usage_events where business_id = "
        f"'{chat.business}' and ((metric = '{BOOKING_CONFIRMED}') or source_id = "
        f"'{ledger_parts[0]}')"
    )
    async with chat.scope(chat.business) as session:
        result = await close_period(
            session,
            chat.business,
            period.end + timedelta(hours=1),
            sources=period_sources,
        )

    assert result.outcome == "closed" and result.reconciled
    assert (result.missing_bookings, result.missing_parts) == (1, 1)

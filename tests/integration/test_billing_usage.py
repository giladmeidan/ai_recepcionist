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

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import SessionFactory, create_session_factory
from aibos_api.modules.billing.subscriptions import start_trial
from aibos_api.modules.billing.usage import (
    BOOKING_CONFIRMED,
    RECEPTIONIST_TURN,
    SOURCE_BOOKING,
    SOURCE_CHANNEL_MESSAGE,
    SOURCE_CONVERSATION_TURN,
    WHATSAPP_OUTBOUND_PART,
    record_chat_usage,
    record_usage,
    usage_totals,
)
from aibos_api.modules.channels.port import MessagingCode
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.receptionist import Inbound, run_turn, start_conversation
from aibos_api.modules.receptionist.conversations import (
    begin_turn_as_job,
    start_simulation_chat,
)
from aibos_api.modules.receptionist.turn import finish_turn

from tests.integration.test_businesses import AuthUsers, bearer
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_whatsapp_turn import (  # noqa: F401
    Chat,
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


async def test_the_playground_records_nothing_not_even_a_booking(chat: Chat) -> None:
    sessions: SessionFactory = create_session_factory(chat.engine)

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

    chat.model.queue.append(said("לאשר שלישי 1.6 בשעה 10:00? 050-1234567"))
    await says("תספורת אישה בעשר, דנה כהן 050-1234567")
    chat.model.queue += [
        asking(booking("050-1234567")),
        said("נקבע", outcome="booked"),
    ]
    await says("כן, קבעי")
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

    chat.model.queue.append(said("לאשר שלישי 1.6 בשעה 10:00? 050-1234567"))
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


def fail_after_writing(monkeypatch: pytest.MonkeyPatch, module: str) -> None:
    """Make `module`'s `record_chat_usage` write its row and then raise: what is left
    of the event's transaction shows whether the row went with it."""

    async def record(*args: Any, **kwargs: Any) -> bool:
        await record_chat_usage(*args, **kwargs)
        raise Boom

    monkeypatch.setattr(f"aibos_api.modules.{module}.record_chat_usage", record)


async def test_a_turn_whose_transaction_fails_leaves_no_reply_and_no_usage(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_after_writing(monkeypatch, "receptionist.turn")
    chat.inbound("שלום, כמה עולה תספורת?")
    chat.model.queue.append(said("תספורת עולה 120."))
    await chat.run()
    # The reply was not stored with the row: the turn ends as a failure, with a code.
    assert chat.table(
        "select kind from public.conversation_events where kind in "
        f"('reply', 'turn_failed') and business_id = '{chat.business}'"
    ) == ["turn_failed"]
    # Her apology went out as a part (a sent message is billed whatever it says), and
    # no turn was counted.
    assert RECEPTIONIST_TURN not in ledger(chat)


async def test_a_part_whose_transaction_fails_is_not_counted_either(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    fail_after_writing(monkeypatch, "channels.outbox")
    chat.inbound("שלום, כמה עולה תספורת?")
    chat.model.queue.append(said("תספורת עולה 120."))
    with pytest.raises(Boom):
        await chat.run()
    # The row says `pending`, as a crash after the send leaves it, and the ledger has
    # no part: the retry never sends it again (T315) and nothing is billed twice.
    assert chat.table(
        "select delivery_status from public.channel_messages where direction = "
        f"'outbound' and business_id = '{chat.business}'"
    ) == ["pending"]
    assert WHATSAPP_OUTBOUND_PART not in ledger(chat)


async def test_a_booking_whose_transaction_fails_leaves_no_usage(
    chat: Chat, monkeypatch: pytest.MonkeyPatch
) -> None:
    await read_back_and_yes(chat)
    fail_after_writing(monkeypatch, "tools.booking")
    chat.model.queue += [asking(booking()), said("לא הצלחתי לקבוע.")]
    await chat.run()
    assert chat.number("select count(*) from public.bookings") == 0
    assert BOOKING_CONFIRMED not in ledger(chat)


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
    sessions = create_session_factory(chat.engine)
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
        app.state.session_factory = create_session_factory(chat.engine)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://t",
        )
        self.url = f"/v1/businesses/{chat.business}/billing"
        self.headers = bearer(user)

    async def usage(self) -> dict[str, dict[str, Any]]:
        sent = await self.client.get(self.url, headers=self.headers)
        assert sent.status_code == 200, sent.text
        subscription = sent.json()["subscription"]
        assert subscription is not None
        return {line["metric"]: line for line in subscription["usage"]}


@pytest.fixture
async def screen(
    chat: Chat, throwaway: Any, auth_users: AuthUsers
) -> AsyncIterator[Screen]:
    made = Screen(chat, throwaway.settings, auth_users[0])
    try:
        yield made
    finally:
        await made.client.aclose()


async def start_in_this_period(chat: Chat, plan: list[str]) -> None:
    (today,) = chat.table("select (now() at time zone 'Asia/Jerusalem')::date")
    async with chat.scope(chat.business) as session:
        await start_trial(
            session,
            chat.business,
            plan,
            date.fromisoformat(today) - timedelta(days=3),
        )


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

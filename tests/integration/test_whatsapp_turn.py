# ruff: noqa: F811 - the fixtures of `test_channel_tables.py` are imported by name
"""The worker's WhatsApp turn on a throwaway database (T315 step 4): the real job
principal's scope, the real turn and tools, the fake messaging port, a scripted model
and a fake clock. Nothing leaves this machine and nothing really sleeps.

THROWAWAY ONLY: `t315_*` (the fixtures of `test_channel_tables.py`), a business with a
published salon of `tests/support/booking_world.py`. Inbound messages are inserted as
`postgres` with the age the case needs (what the webhook stores is
`test_whatsapp_webhook.py`'s); one test goes through the real webhook route.

What is pinned, in the brief's order: the chain webhook, job, turn, send; the fold of a
burst (in the order it was SENT) and its quiet gap; each message answered once, also
under a retry and a race; the 24-hour window before and at the send; a new chat after
a day's idle; no live version; the day's spend cap; failures (one apology) and sends
that are never repeated; messages that are not text; a verified phone reaching the
booking tool; and the demo calendar shared by the API and the worker."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.errors import AppError
from aibos_api.core.jobs.business import business_scope
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.settings import Settings
from aibos_api.modules.channels import (
    CHANNEL_JOBS,
    Customer,
    PayloadBuilder,
    WhatsappTurnPayload,
)
from aibos_api.modules.channels.door import DatabaseDoor
from aibos_api.modules.channels.fake import FakeMessaging
from aibos_api.modules.channels.port import (
    ButtonsMessage,
    ListMessage,
    MessagingCode,
    TextMessage,
)
from aibos_api.modules.channels.protect import ProtectionLimits
from aibos_api.modules.channels.turn import TurnDeps, TurnReport, run_whatsapp_turn
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.integrations.calendar_port import CalendarPort
from aibos_api.modules.integrations.calendars import demo_directory
from aibos_api.modules.integrations.fake_calendar import FakeCalendar
from aibos_api.modules.llm import (
    ProviderTimeout,
    ToolCall,
    ToolResultBlock,
    scripted_reply,
)
from aibos_api.modules.receptionist import (
    Inbound,
    run_turn,
    start_conversation,
)
from aibos_api.modules.receptionist import whatsapp_texts as texts
from aibos_api.modules.receptionist.conversations import (
    BegunTurn,
    begin_turn_as_job,
    greeting_of,
    greeting_to_send,
)
from aibos_api.modules.receptionist.turn import finish_turn
from aibos_api.modules.snapshots.document import canonical_text, content_hash_of
from aibos_api.modules.tools import booked_events
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_booking_tools import publish
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    worker_engine,
)
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_turn import Model, answer, asking
from tests.integration.test_whatsapp_webhook import (
    SECRET,
    webhook_settings,
)
from tests.support.booking_world import (
    FAR_MONDAY_MORNING,
    FAR_TUESDAY,
    HAIRCUT,
    MONDAY_MORNING,
    NO_RULE,
    TUESDAY,
    at,
    document,
)
from tests.support.salon_languages import answers_in
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

ACCOUNT = "acc-a"
USER_ID = "IL.1111"
VERIFIED_PHONE = "+972501234567"
NAME = "דנה כהן"
NINE, TEN = at(TUESDAY, 9).isoformat(), at(TUESDAY, 10).isoformat()
# The approved defaults of every protection limit (T320, plan section 5 O5), written
# out so a test of the turn does not depend on the machine's `.env`. A test that wants
# another value uses `dataclasses.replace`.
LIMITS = ProtectionLimits(
    business_cap_usd=Decimal("1.00"),
    contact_spend_share=Decimal("0.25"),
    parts_per_day=60,
    replies_per_day=40,
    turns_per_window=12,
    window_seconds=600.0,
    day_seconds=86400.0,
    reply_max_parts=4,
    duplicate_window_seconds=600.0,
    duplicate_min_chars=20,
    duplicate_repeats=2,
)


def said(text: str, *, outcome: str = "clarify") -> Any:
    return scripted_reply(answer(text, outcome=outcome, facts=()))


@pytest.fixture
async def engine(
    throwaway: Target, built: tuple[str, JobPrincipal]
) -> AsyncIterator[AsyncEngine]:
    """The job scope's engine, on the worker login (T043)."""
    made = worker_engine(throwaway.settings, built[0], built[1])
    try:
        yield made
    finally:
        await made.dispose()


@pytest.fixture
async def api_engine(throwaway: Target) -> AsyncIterator[AsyncEngine]:
    """The user side's engine, on the API login (T043): a test that serves routes as a
    signed-in user beside a job scope uses this one for the user and `engine` (the
    worker login) for the job."""
    made = create_engine(throwaway.settings)
    try:
        yield made
    finally:
        await made.dispose()


class Chat:
    """One business with a salon, a WhatsApp connection and (when asked) a contact, and
    everything the turn is handed: the job principal's scope, the fake port, a scripted
    model, a clock that only a test moves and a `defer` that records how long the turn
    asked to be scheduled again (nothing waits; `pass_time` is the queue's delay)."""

    def __init__(
        self,
        target: Target,
        users: AuthUsers,
        engine: AsyncEngine,
        job_role: str,
        *,
        live: bool = True,
        phone: str | None = VERIFIED_PHONE,
        account: str = ACCOUNT,
        api_engine: AsyncEngine | None = None,
        **options: Any,
    ) -> None:
        # `engine` is the job scope's, on the worker login (T043); `api_engine` is the
        # user side's, on the API login, for a test that also serves a signed-in owner.
        self.target, self.engine, self._api_engine = target, engine, api_engine
        self.user = users[0].id
        self.greeting = greeting_of(document(**options))
        (self.business,) = seed(target, Seed(self.user, "A"))
        if live:
            publish(target, self.business, self.user, **options)
        (made,) = target.sql(
            "insert into public.channel_connections (business_id, channel, provider, "
            f"provider_account_id) values ('{self.business}', 'whatsapp', "
            f"'whatsapp_cloud', '{account}') returning id"
        )
        self.connection = uuid.UUID(made)
        verified = "true" if phone else "false"
        given = f"'{phone}'" if phone else "null"
        (contact,) = target.sql(
            "insert into public.contacts (business_id, phone, phone_verified) values "
            f"('{self.business}', {given}, {verified}) returning id"
        )
        self.contact = uuid.UUID(contact)
        target.sql(
            "insert into public.contact_identities (business_id, channel, "
            f"provider_user_id, contact_id) values ('{self.business}', 'whatsapp', "
            f"'{USER_ID}', '{self.contact}')"
        )
        self.scope = business_scope(engine, job_role=job_role)
        self.model = Model()
        self.port = FakeMessaging()
        self.now = MONDAY_MORNING
        self.delays: list[float] = []
        self.calendar: CalendarPort | None = FakeCalendar()
        self.count = 0

    @property
    def api_engine(self) -> AsyncEngine:
        """The engine for a user session (the API login). A `Chat` made without one has
        none: pass `api_engine=` where a test acts as a signed-in owner."""
        assert self._api_engine is not None, "this Chat was made without an api_engine"
        return self._api_engine

    # --- what the customer wrote ---

    def inbound(
        self,
        body: str | None = None,
        *,
        kind: str = "text",
        handled: str = "turn",
        age: float = 30.0,
        sent_ago: float = 60.0,
        reply_id: str | None = None,
        contact: uuid.UUID | None = None,
    ) -> str:
        """Store one inbound message `age` seconds ago (by the database's clock), sent
        `sent_ago` seconds before the test's clock. Returns the provider's id."""
        self.count += 1
        pid = f"wamid.in.{uuid.uuid4().hex[:12]}.{self.count}"
        shown = "null" if body is None else f"$b${body}$b$"
        tap = "null" if reply_id is None else f"'{reply_id}'"
        sent = (self.now - timedelta(seconds=sent_ago)).timestamp()
        self.target.sql(
            "insert into public.channel_messages (business_id, connection_id, "
            "contact_id, direction, provider_message_id, kind, handled_as, body, "
            "reply_id, provider_timestamp, received_at) values "
            f"('{self.business}', '{self.connection}', '{contact or self.contact}', "
            "'inbound', "
            f"'{pid}', '{kind}', '{handled}', {shown}, {tap}, to_timestamp({sent}), "
            f"now() - interval '{age} seconds')"
        )
        return pid

    def quiet_left(self) -> float:
        """How much of the 3 quiet seconds is left since the newest message, by the
        database's clock at this moment, to the microsecond it is read in."""
        (left,) = self.target.sql(
            "select (3 - extract(epoch from clock_timestamp() - max(received_at))) "
            f"from public.channel_messages where contact_id = '{self.contact}' "
            "and direction = 'inbound'"
        )
        return float(left)

    def age_everything(self, seconds: float) -> None:
        self.target.sql(
            "update public.channel_messages set received_at = received_at - "
            f"interval '{seconds} seconds', delivery_status_at = delivery_status_at - "
            f"interval '{seconds} seconds'"
        )

    def sent_before_the_next(self) -> None:
        """What went out was sent before what she writes next, as in a real chat: a yes
        counts only then (T386 M2). Our send time is the database's clock, and her
        messages are stored as some seconds old, by it and by the test's clock."""
        earlier = (
            f"least(now(), '{self.now.isoformat()}'::timestamptz) - "
            "interval '5 minutes'"
        )
        self.target.sql(
            f"update public.channel_messages set delivery_status_at = {earlier} "
            f"where direction = 'outbound' and delivery_status_at > {earlier}"
        )

    # --- the turn ---

    async def defer(self, seconds: float) -> None:
        self.delays.append(seconds)

    def pass_time(self, seconds: float) -> None:
        self.age_everything(seconds)

    def deps(self, **changes: Any) -> TurnDeps:
        async def calendar() -> CalendarPort | None:
            return self.calendar

        values: dict[str, Any] = {
            "side": lambda: self.scope.side(self.business),
            "messaging": self.port,
            "llm": self.model.runner(),
            "calendar": calendar,
            "clock": lambda: self.now,
            "defer": self.defer,
            "limits": LIMITS,
            "platform_reached": None,
        }
        return TurnDeps(**{**values, **changes})

    def payload(self, contact: uuid.UUID | None = None) -> WhatsappTurnPayload:
        return WhatsappTurnPayload(
            contact_id=contact or self.contact, connection_id=self.connection
        )

    async def run(
        self, *, contact: uuid.UUID | None = None, **changes: Any
    ) -> TurnReport:
        report = await run_whatsapp_turn(
            self.deps(**changes), self.business, self.payload(contact)
        )
        self.sent_before_the_next()
        return report

    async def run_through(self, **changes: Any) -> TurnReport:
        """Run, and run again after each wait the turn asked for, as the queue would:
        the time it asked for passes (a little more), until a run ends without one."""
        report = await self.run(**changes)
        for _ in range(60):
            if report.deferred_seconds is None:
                return report
            self.pass_time(report.deferred_seconds + 0.2)
            report = await self.run(**changes)
        raise AssertionError("the turn kept asking to wait")

    # --- what happened ---

    def asked(self) -> int:
        return len(self.model.requests)

    def bodies(self) -> list[str]:
        """What was sent in her own words: the salon's greeting, which code puts on a
        new chat's first message (T313 F1, `test_whatsapp_greeting.py`), is left out."""
        return [b.removeprefix(f"{self.greeting}\n\n") for b in self.received()]

    def received(self) -> list[str]:
        """What the customer got, word for word."""
        out: list[str] = []
        for sent in self.port.sent:
            message = sent.message
            assert isinstance(message, TextMessage | ButtonsMessage | ListMessage)
            out.append(message.body)
        return out

    def table(self, sql: str) -> list[str]:
        return self.target.sql(sql)

    def number(self, sql: str) -> int:
        return int(self.target.sql(sql)[0])

    def chats(self) -> list[str]:
        return self.table(
            "select id from public.conversations where business_id = "
            f"'{self.business}' and channel = 'whatsapp' order by created_at, id"
        )

    def events(self) -> list[str]:
        return self.table(
            "select turn || ':' || kind from public.conversation_events "
            f"where business_id = '{self.business}' order by created_at, seq"
        )

    def outbound(self) -> list[str]:
        return self.table(
            "select turn || '.' || part || ':' || delivery_status || ':' || "
            "coalesce(provider_message_id, '') from public.channel_messages "
            f"where business_id = '{self.business}' and direction = 'outbound' "
            "order by turn, part"
        )

    def audited(self) -> list[str]:
        return self.table(
            "select payload ->> 'reason' from public.audit_events "
            f"where business_id = '{self.business}' "
            "and action = 'channel.message_skipped' order by created_at"
        )


@pytest.fixture
def chat(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    api_engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> Chat:
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    return Chat(throwaway, auth_users, engine, built[1].role, api_engine=api_engine)


# --- the chain: a signed message to a reply ---


async def test_a_signed_message_becomes_a_job_then_one_reply_and_a_repeat_is_nothing(
    chat: Chat, throwaway: Target, built: tuple[str, JobPrincipal]
) -> None:
    chat.now = datetime(2026, 12, 11, 12, 0, 30, tzinfo=UTC)
    queue = ProcrastinateJobQueue(throwaway.settings, CHANNEL_JOBS)
    door = DatabaseDoor(chat.engine, job_role=built[1].role)
    app = create_app(
        webhook_settings(throwaway.settings), jobs=queue, webhook_door=door
    )
    sender = PayloadBuilder(
        SECRET,
        ACCOUNT,
        customer=Customer(USER_ID, None),
        clock=lambda: datetime(2026, 12, 11, 12, 0, 0, tzinfo=UTC),
    )
    delivery = sender.deliver(sender.text("שלום, כמה עולה תספורת?"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        sent = await client.post(
            "/v1/webhooks/whatsapp", content=delivery.body, headers=delivery.headers
        )
        assert sent.status_code == 200
        (line,) = chat.table(
            "select args::text from procrastinate.procrastinate_jobs "
            "where task_name = 'channels.whatsapp_turn'"
        )
        # One waiting job for the contact, a quiet gap from now, under its lock.
        assert chat.table(
            "select queueing_lock || '|' || (scheduled_at > now())::text "
            "from procrastinate.procrastinate_jobs "
            "where task_name = 'channels.whatsapp_turn'"
        ) == [f"{chat.business}:whatsapp_turn:{chat.contact}|true"]
        payload = WhatsappTurnPayload.model_validate(json.loads(line)["payload"])
        assert payload.contact_id == chat.contact  # the identity found the contact
        chat.model.queue.append(said("תספורת אישה עולה 120 שקלים", outcome="answered"))

        report = await chat.run_through()  # the quiet gap passes, then she answers

        assert (report.turns, report.sent.sent) == (1, 1)
        assert chat.bodies() == ["תספורת אישה עולה 120 שקלים"]
        assert chat.port.sent[0].account_id == ACCOUNT
        assert chat.port.sent[0].to == USER_ID
        assert chat.outbound() == ["1.1:sent:wamid.fake.1"]
        assert chat.events() == ["1:customer_message", "1:reply"]
        # Her chat is on the live version, as a WhatsApp chat of this contact.
        assert (
            chat.number(
                "select count(*) from public.conversations c join "
                "public.active_snapshots a on a.business_id = c.business_id "
                "and a.snapshot_id = c.snapshot_id "
                f"where c.contact_id = '{chat.contact}' and c.channel = 'whatsapp'"
            )
            == 1
        )
        assert (
            chat.number(
                "select count(*) from public.llm_calls where business_id = "
                f"'{chat.business}' and conversation_id is not null"
            )
            == 1
        )

        # The same job again, and the same delivery again a week later: nothing.
        again = await chat.run()
        assert (again.turns, again.sent.sent) == (0, 0)
        replay = await client.post(
            "/v1/webhooks/whatsapp", content=delivery.body, headers=delivery.headers
        )
        assert replay.status_code == 200
        await chat.run()
    assert chat.asked() == 1 and len(chat.port.sent) == 1
    assert chat.events() == ["1:customer_message", "1:reply"]


# --- the fold and the quiet gap ---


async def test_a_burst_is_one_turn_read_in_the_order_it_was_sent(chat: Chat) -> None:
    chat.inbound("תספורת מחר", sent_ago=10)  # stored first, sent last
    chat.inbound("היי", sent_ago=30)
    chat.inbound("רציתי לקבוע", sent_ago=20)
    chat.model.queue.append(said("איזו שעה?"))

    report = await chat.run()

    assert report.turns == 1 and chat.asked() == 1
    last = chat.model.requests[0].messages[-1].content
    assert "היי\nרציתי לקבוע\nתספורת מחר" in str(last)
    # E1: the contact's phone is verified, and she is told so (not asked for it)
    assert "<contact_phone>known" in str(last)
    assert chat.bodies() == ["איזו שעה?"]
    # One message_key from the three provider ids, and each message counted once.
    assert chat.events() == ["1:customer_message", "1:reply"]
    assert (
        chat.number(
            "select jsonb_array_length(payload -> 'sources') from "
            "public.conversation_events where kind = 'customer_message'"
        )
        == 3
    )
    again = await chat.run()
    assert again.turns == 0 and chat.asked() == 1


async def test_she_waits_until_the_customer_is_quiet_and_takes_what_came_meanwhile(
    chat: Chat,
) -> None:
    chat.inbound("היי", age=1.0)
    chat.model.queue.append(said("כן?"))

    # 3 seconds of quiet, 1 passed: she asks to be woken in 2, and has asked nothing.
    # The turn reads the message's age by the database's clock, so the exact wait is
    # between what that clock leaves just before the turn and just after it (T392).
    most = chat.quiet_left()
    waiting = await chat.run()
    least = chat.quiet_left()

    assert waiting.deferred_seconds is not None and most <= 2.0
    assert least <= waiting.deferred_seconds <= most and chat.asked() == 0
    chat.pass_time(1.0)
    chat.inbound("עוד דבר", age=0.0)  # written while she waited
    still = await chat.run()
    assert still.deferred_seconds is not None and 0 < still.deferred_seconds <= 3.0
    assert chat.asked() == 0
    chat.pass_time(3.2)
    await chat.run()

    assert chat.asked() == 1
    assert "היי\nעוד דבר" in str(chat.model.requests[0].messages[-1].content)
    assert chat.events() == ["1:customer_message", "1:reply"]


async def test_a_tap_and_a_number_are_read_as_the_option_she_gave(chat: Chat) -> None:
    labels = ["בוקר מוקדם בבקשה", "אחר הצהריים בבקשה", "ערב", "בלילה", "לפני שחר"]
    first = scripted_reply(
        json.dumps(
            {
                "outcome": "clarify",
                "text": "מתי נוח?",
                "choices": labels,
                "facts": [],
            },
            ensure_ascii=False,
        )
    )
    chat.model.queue += [first, said("רשמתי"), said("רשמתי שוב")]
    chat.inbound("שלום")
    await chat.run()
    assert isinstance(chat.port.sent[0].message, ListMessage)  # five: a list
    row_id = chat.port.sent[0].message.rows[1].id
    chat.inbound("אחר הצהריים", kind="list_reply", reply_id=row_id, age=30, sent_ago=30)
    await chat.run()
    assert "אחר הצהריים בבקשה" in str(chat.model.requests[1].messages[-1].content)
    # A tap whose id we never gave is plain text, never an option.
    chat.inbound("כותרת", kind="button_reply", reply_id="9:c1")
    await chat.run()
    assert "<customer_message>\nכותרת\n" in str(
        chat.model.requests[2].messages[-1].content
    )


# --- once, under a retry and under a race ---


async def test_a_message_that_arrives_during_a_turn_is_answered_once_by_the_next(
    chat: Chat,
) -> None:
    chat.inbound("שאלה ראשונה")
    chat.model.queue += [said("תשובה ראשונה"), said("תשובה שנייה")]
    chat.model.hold = True

    first = asyncio.create_task(chat.run())
    await chat.model.entered.wait()
    chat.inbound("שאלה שנייה")

    # The second job finds her turn running: it schedules itself and ends, no wait.
    chat.pass_time(5.0)
    waiting = await chat.run()
    assert waiting.deferred_seconds == 3.0 and waiting.turns == 0
    chat.model.hold = False
    chat.model.release.set()
    await first
    second = await chat.run()

    assert chat.asked() == 2
    assert "שאלה ראשונה" in str(chat.model.requests[0].messages[-1].content)
    assert "שאלה שנייה" in str(chat.model.requests[1].messages[-1].content)
    assert "שאלה ראשונה" not in str(chat.model.requests[1].messages[-1].content)
    assert sorted(chat.events()) == sorted(
        ["1:customer_message", "1:reply", "2:customer_message", "2:reply"]
    )
    assert sorted(chat.bodies()) == ["תשובה ראשונה", "תשובה שנייה"]
    assert len(chat.outbound()) == 2
    assert second.sent.failed == 0


async def test_a_job_retried_after_its_turn_sends_nothing_and_asks_nothing(
    chat: Chat,
) -> None:
    chat.inbound("היי")
    chat.model.queue.append(said("שלום"))
    await chat.run()
    for _ in range(3):
        again = await chat.run()
        assert (again.turns, again.sent.sent) == (0, 0)
    assert chat.asked() == 1 and chat.bodies() == ["שלום"]


async def test_a_refused_part_is_failed_and_no_later_job_sends_it_again(
    chat: Chat,
) -> None:
    chat.inbound("היי")
    chat.model.queue.append(said("שלום"))
    chat.port.fail_next(MessagingCode.REFUSED)  # the first send is refused: no row sent
    await chat.run()
    assert chat.outbound() == ["1.1:failed:"]
    # A refused part is `failed` and is never tried again by any later job.
    await chat.run()
    assert chat.bodies() == [] and chat.asked() == 1


# --- the 24-hour window ---


async def test_a_message_older_than_a_day_is_stored_and_not_answered_and_it_is_recorded(
    chat: Chat,
) -> None:
    chat.inbound("שלום", sent_ago=7 * 24 * 3600, age=7 * 24 * 3600)
    report = await chat.run()
    assert report.turns == 0 and chat.asked() == 0 and chat.port.sent == []
    assert chat.audited() == ["window_closed"]
    # It is TAKEN, once: later jobs find nothing, so nothing is recorded again.
    for _ in range(3):
        await chat.run()
    assert chat.audited() == ["window_closed"]
    assert chat.events() == ["1:customer_message", "1:turn_failed"]
    assert chat.asked() == 0 and chat.port.sent == [] and chat.outbound() == []


async def test_a_late_message_is_taken_by_the_turn_of_the_fresh_one_after_it(
    chat: Chat,
) -> None:
    late = chat.inbound("ישנה", sent_ago=3 * 24 * 3600, age=60)
    chat.inbound("חדשה", sent_ago=30, age=30)
    chat.model.queue.append(said("שלום"))
    await chat.run()
    await chat.run()
    assert chat.audited() == ["window_closed"]
    assert chat.asked() == 1
    last = str(chat.model.requests[0].messages[-1].content)
    assert "חדשה" in last and "ישנה" not in last  # never read
    assert chat.events() == ["1:customer_message", "1:reply"]
    assert (
        chat.number(
            "select count(*) from public.conversation_events where kind = "
            f"'customer_message' and payload -> 'sources' @> to_jsonb('{late}'::text)"
        )
        == 1
    )


async def test_a_reply_that_finishes_after_the_window_closed_is_not_sent(
    chat: Chat,
) -> None:
    chat.inbound("שלום", sent_ago=23 * 3600 + 59 * 60 + 30)
    chat.model.queue.append(said("שלום לך"))
    chat.model.hold = True
    task = asyncio.create_task(chat.run())
    await chat.model.entered.wait()
    chat.now += timedelta(minutes=2)  # the window closed while she worked
    chat.model.release.set()
    report = await task
    assert report.turns == 1 and chat.port.sent == [] and report.skipped == 1
    assert chat.audited() == ["window_closed_at_send"]
    assert chat.events() == ["1:customer_message", "1:reply"]  # what she said is kept
    assert chat.outbound() == []


# --- a chat, and when a new one starts ---


async def test_a_chat_idle_for_a_day_starts_a_new_one_on_the_version_live_now(
    chat: Chat,
) -> None:
    chat.inbound("היי")
    chat.model.queue += [said("שלום"), said("שלום שוב")]
    await chat.run()
    (first,) = chat.chats()
    chat.inbound("אני חוזרת")
    await chat.run()
    assert chat.chats() == [first]  # the same chat while it is warm
    chat.table(
        "update public.conversation_events set created_at = created_at - "
        "interval '25 hours'; update public.conversations set created_at = "
        "created_at - interval '25 hours'"
    )
    chat.inbound("שוב היי")
    chat.model.queue.append(said("ברוכה השבה"))
    await chat.run()
    chats = chat.chats()
    assert len(chats) == 2 and chats[0] == first
    # The new chat does not carry the old one's history.
    assert "היי" not in str(chat.model.requests[-1].messages[:-1])


async def test_with_no_live_version_the_messages_are_stored_and_nothing_is_answered(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> None:
    quiet = Chat(throwaway, auth_users, engine, built[1].role, live=False)
    quiet.inbound("שלום")
    report = await quiet.run()
    assert report.turns == 0 and quiet.asked() == 0 and quiet.port.sent == []
    assert quiet.chats() == []
    assert quiet.number("select count(*) from public.channel_messages") == 1
    # Published later, the same message is answered by the next job.
    publish(throwaway, quiet.business, quiet.user)
    quiet.model.queue.append(said("שלום, נעים להכיר"))
    await quiet.run()
    assert quiet.bodies() == ["שלום, נעים להכיר"]


# --- the day's spend cap ---


async def test_at_the_daily_cap_there_is_no_model_call_and_one_line_a_day(
    chat: Chat,
) -> None:
    # This is the BUSINESS's cap: one customer's own share of it (T320) is not in play.
    wide = replace(LIMITS, contact_spend_share=Decimal(1))
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום"))
    await chat.run(limits=wide)
    (conversation,) = chat.chats()

    def spend(dollars: str, hours_ago: int = 0) -> None:
        chat.table(
            "insert into public.llm_calls (business_id, conversation_id, provider, "
            "requested_model, prompt_version, purpose, input_tokens, output_tokens, "
            "cache_read_tokens, cache_creation_tokens, cost_usd, latency_ms, outcome, "
            "created_at) values "
            f"('{chat.business}', '{conversation}', 'scripted', 'claude-haiku-5-5', "
            f"'v', 'receptionist', 1, 1, 0, 0, {dollars}, 1, 'ok', "
            f"now() - interval '{hours_ago} hours')"
        )

    spend("0.60")
    chat.inbound("שאלה")
    chat.model.queue.append(said("עוד תשובה"))
    await chat.run(limits=wide)
    assert chat.asked() == 2  # 0.60 of 1.00: still allowed
    spend("0.40")
    asked = chat.asked()
    chat.inbound("ועוד שאלה")
    await chat.run(limits=wide)
    assert chat.asked() == asked  # no model call
    assert chat.bodies()[-1] == texts.CAP_REACHED["he"]
    sent = len(chat.port.sent)
    chat.inbound("ושוב")
    await chat.run(limits=wide)
    assert chat.asked() == asked and len(chat.port.sent) == sent  # told once
    # Yesterday's spend does not count: a day later she answers again.
    chat.table(
        "update public.llm_calls set created_at = created_at - interval '25 hours'; "
        "update public.conversation_events set created_at = created_at - "
        "interval '25 hours' where payload ->> 'code' = 'budget_exhausted'"
    )
    chat.inbound("בוקר טוב")
    chat.model.queue.append(said("בוקר אור"))
    await chat.run(limits=wide)
    assert chat.asked() == asked + 1
    assert chat.bodies()[-1] == "בוקר אור"


async def test_only_this_businesss_whatsapp_spend_counts_toward_its_cap(
    chat: Chat,
) -> None:
    """T315 review QA 9: the owner's playground testing, and another business's
    WhatsApp spend, never use up this business's day."""
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום"))
    await chat.run()
    (snapshot,) = chat.table(
        "select snapshot_id from public.conversations where business_id = "
        f"'{chat.business}'"
    )

    def spend(business: Any, conversation: str, dollars: str) -> None:
        chat.table(
            "insert into public.llm_calls (business_id, conversation_id, provider, "
            "requested_model, prompt_version, purpose, input_tokens, output_tokens, "
            "cache_read_tokens, cache_creation_tokens, cost_usd, latency_ms, outcome) "
            f"values ('{business}', '{conversation}', 'scripted', 'claude-haiku-5-5', "
            f"'v', 'receptionist', 1, 1, 0, 0, {dollars}, 1, 'ok')"
        )

    # the owner's playground chat in the SAME business, far over the cap
    (playground,) = chat.table(
        "insert into public.conversations (business_id, snapshot_id, channel) values "
        f"('{chat.business}', '{snapshot}', 'playground') returning id"
    )
    spend(chat.business, playground, "5.00")
    # ANOTHER business's WhatsApp chat, far over the cap
    (other,) = seed(chat.target, Seed(chat.user, "B"))
    publish(chat.target, other, chat.user)
    (other_snapshot,) = chat.table(
        f"select id from public.snapshots where business_id = '{other}'"
    )
    (theirs,) = chat.table(
        "insert into public.conversations (business_id, snapshot_id, channel) values "
        f"('{other}', '{other_snapshot}', 'whatsapp') returning id"
    )
    spend(other, theirs, "5.00")

    asked = chat.asked()
    chat.inbound("שאלה")
    chat.model.queue.append(said("עונה"))
    await chat.run()
    assert chat.asked() == asked + 1 and chat.bodies()[-1] == "עונה"


# --- failures, and a send that may have reached the customer ---


async def test_a_failed_turn_is_one_apology_and_never_repeated(chat: Chat) -> None:
    chat.inbound("שלום")
    chat.model.queue.append(ProviderTimeout("slow"))
    report = await chat.run()
    assert report.turns == 1 and chat.bodies() == [texts.FAILURE["he"]]
    await chat.run()
    await chat.run()
    assert chat.bodies() == [texts.FAILURE["he"]]  # once
    assert (
        chat.number(
            "select count(*) from public.channel_messages where direction = 'inbound'"
        )
        == 1
    )  # her message is kept
    # The next message is answered normally.
    chat.inbound("ניסיון נוסף")
    chat.model.queue.append(said("הנה אני"))
    await chat.run()
    assert chat.bodies()[-1] == "הנה אני"


async def test_with_no_model_in_the_process_the_turn_ends_honestly(chat: Chat) -> None:
    answers_in(chat.target, chat.business, "he", "en")
    chat.inbound("hello there")
    await chat.run(llm=None)
    (told,) = chat.bodies()  # behind the salon's greeting
    assert told.endswith(f"\n\n{texts.FAILURE['en']}")  # in the customer's language


@pytest.mark.parametrize("languages", [("he",), ("he", "en")], ids=",".join)
async def test_code_s_own_lines_are_in_a_language_the_salon_speaks(
    chat: Chat, languages: tuple[str, ...]
) -> None:
    """T386 criterion 1: an English customer. The list's button, the line for a voice
    note alone and beside a text, and the apology."""
    answers_in(chat.target, chat.business, *languages)
    line = languages[-1]
    chat.inbound("Hello, which time is free?")
    choices = ["09:00", "10:00", "11:00", "12:00"]
    offered = {"outcome": "clarify", "text": "📅", "choices": choices, "facts": []}
    chat.model.queue.append(scripted_reply(json.dumps(offered, ensure_ascii=False)))
    await chat.run()
    (sent,) = chat.port.sent
    message = sent.message
    assert isinstance(message, ListMessage)
    assert message.button_text == texts.LIST_BUTTON[line]
    chat.inbound(None, kind="audio")
    await chat.run()
    assert chat.bodies()[-1] == texts.NON_TEXT[line]
    chat.inbound("I can wait")
    chat.inbound(None, kind="audio")
    chat.model.queue.append(said("👍"))
    await chat.run()
    assert chat.bodies()[-1] == texts.NON_TEXT[line]
    chat.inbound("And now?")
    await chat.run(llm=None)
    assert chat.bodies()[-1] == texts.FAILURE[line]


async def test_a_version_nobody_can_read_leaves_the_line_to_the_customer_s_letters(
    chat: Chat,
) -> None:
    chat.inbound("hello there")
    chat.model.queue.append(said("👍"))
    await chat.run()
    chat.table(
        "alter table public.snapshots disable trigger user; "
        "update public.snapshots set content_hash = repeat('0', 64); "
        "alter table public.snapshots enable trigger user"
    )
    chat.inbound(None, kind="audio")
    await chat.run()
    assert chat.bodies()[-1] == texts.NON_TEXT["en"]


@pytest.mark.parametrize(
    ("code", "status"),
    [
        (MessagingCode.UNKNOWN, "unknown"),
        (MessagingCode.REFUSED, "failed"),
        (MessagingCode.BAD_REQUEST, "failed"),
    ],
)
async def test_a_send_that_failed_or_may_have_arrived_is_never_sent_again(
    chat: Chat, code: MessagingCode, status: str
) -> None:
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום"))
    chat.port.fail_next(code)
    await chat.run()
    assert chat.outbound() == [f"1.1:{status}:"]  # no provider id either way
    sent_before = len(chat.port.sent)
    for _ in range(2):
        await chat.run()
    assert len(chat.port.sent) == sent_before and chat.asked() == 1


# --- messages that are not text ---


async def test_a_voice_note_gets_one_fixed_line_and_no_model_call(chat: Chat) -> None:
    chat.inbound(None, kind="audio", handled="fixed_reply")
    report = await chat.run()
    assert report.closed_turns == 1 and chat.asked() == 0
    assert chat.bodies() == [texts.NON_TEXT["he"]]
    await chat.run()
    assert chat.bodies() == [texts.NON_TEXT["he"]]  # counted as answered
    assert chat.events() == ["1:customer_message", "1:reply"]
    # And it is a message: the next written one is answered by her.
    chat.inbound("אז כתבתי")
    chat.model.queue.append(said("קיבלתי"))
    await chat.run()
    assert chat.bodies()[-1] == "קיבלתי"


async def test_a_voice_note_with_text_is_answered_for_the_text_and_the_line_comes_once(
    chat: Chat,
) -> None:
    chat.inbound(None, kind="image", handled="fixed_reply", sent_ago=50)
    chat.inbound("כמה עולה צבע?", sent_ago=40)
    chat.model.queue.append(said("צבע עולה 300 שקלים", outcome="answered"))
    await chat.run()
    assert chat.asked() == 1
    said_out = " ".join(chat.bodies())
    assert "צבע עולה 300 שקלים" in said_out
    assert said_out.count(texts.NON_TEXT["he"]) == 1


async def test_a_reaction_is_ignored_and_wakes_no_turn(chat: Chat) -> None:
    chat.inbound(None, kind="reaction", handled="ignored")
    report = await chat.run()
    assert report.turns == 0 and report.closed_turns == 0
    assert chat.asked() == 0 and chat.port.sent == [] and chat.chats() == []


# --- the verified phone, and what she says without one ---


def booking(phone: str = "050-9999999", start: str = TEN) -> ToolCall:
    return ToolCall(
        id="toolu_1",
        name="create_booking",
        input={
            "service_id": str(HAIRCUT),
            "start": start,
            "name": NAME,
            "phone": phone,
        },
    )


def summing(
    start: str = TEN, *, name: str = NAME, phone: str | None = None
) -> list[Any]:
    """Her two steps of a turn that ends with the summary code writes (T386): its two
    buttons are the yes and the no."""
    given = {"service_id": str(HAIRCUT), "start": start, "name": name, "phone": phone}
    call = ToolCall(
        id=f"toolu_{uuid.uuid4().hex[:8]}",
        name="propose_booking",
        input=NO_RULE | given,
    )
    return [asking(call), said("תודה.")]


async def read_back_and_yes(chat: Chat) -> None:
    chat.inbound("אפשר תספורת אישה ביום שלישי בעשר?")
    chat.model.queue += summing()
    await chat.run()
    chat.inbound("כן, קבעי")


async def summary_shown(chat: Chat) -> None:
    chat.inbound("אפשר תספורת אישה ביום שלישי בעשר?")
    chat.model.queue += summing()
    await chat.run()


@pytest.mark.parametrize("books", [True, False])
@pytest.mark.parametrize("status", ["sent", "delivered", "read"])
async def test_a_yes_written_before_the_summary_was_sent_gets_it_again(
    chat: Chat, status: str, books: bool
) -> None:
    """M2: "great, thanks a lot", typed while she was answering, booked."""
    await summary_shown(chat)
    chat.target.sql(
        f"update public.channel_messages set delivery_status = '{status}', "
        f"delivery_status_at = '{chat.now.isoformat()}'::timestamptz "
        "- interval '10 seconds' where direction = 'outbound'"
    )
    chat.inbound("מעולה, תודה רבה")  # written 50 seconds before it went out
    # Whether she tries to book or only answers, she is told to show it again.
    chat.model.queue += [asking(booking()) if books else said("בשמחה!"), *summing()]
    await chat.run()
    told = str(chat.model.requests[-2].messages[-1].content)
    assert ("not a plain yes" if books else "not read as a yes") in told
    assert chat.number("select count(*) from public.bookings") == 0
    assert chat.bodies()[-1].endswith("לקבוע את התור?")
    chat.inbound("כן")
    chat.model.queue += [asking(booking()), said("התור נקבע.", outcome="booked")]
    await chat.run()
    assert chat.number("select count(*) from public.bookings") == 1


async def test_a_number_learnt_after_the_summary_asks_for_a_new_one(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> None:
    """T386 Q4: the yes was to a booking with the number she typed; the channel's own
    would be booked instead, and she was not told of it."""
    chat = Chat(throwaway, auth_users, engine, built[1].role, phone=None)
    chat.inbound("תספורת אישה בשלישי בעשר, דנה כהן, 050-7654321")
    chat.model.queue += summing(phone="050-7654321")
    await chat.run()
    assert "050-765-4321" in chat.bodies()[-1]
    chat.target.sql(
        f"update public.contacts set phone = '{VERIFIED_PHONE}', phone_verified = true "
        f"where id = '{chat.contact}'"
    )
    chat.inbound("כן")
    chat.model.queue += [asking(booking()), *summing()]
    await chat.run()
    refused = chat.target.sql(
        "select error_code from public.tool_invocations where status = 'refused' "
        f"and business_id = '{chat.business}'"
    )
    assert refused == ["not_confirmed"]
    assert chat.number("select count(*) from public.bookings") == 0
    assert "050-765-4321" not in chat.bodies()[-1]  # the summary of the number known


async def test_a_tap_on_the_summary_s_yes_needs_no_word_of_the_provider(
    chat: Chat,
) -> None:
    await summary_shown(chat)
    chat.target.sql(
        "update public.channel_messages set delivery_status = 'unknown' "
        "where direction = 'outbound'"
    )
    message = chat.port.sent[-1].message
    assert isinstance(message, ButtonsMessage)
    chat.inbound(
        message.buttons[0].title, kind="button_reply", reply_id=message.buttons[0].id
    )
    chat.model.queue += [asking(booking()), said("התור נקבע.", outcome="booked")]
    await chat.run()
    assert chat.number("select count(*) from public.bookings") == 1


async def test_a_yes_beside_a_voice_note_books_nothing(chat: Chat) -> None:
    """Nobody heard what it says: the summary is shown again."""
    await summary_shown(chat)
    chat.inbound("כן")
    chat.inbound(None, kind="audio", handled="fixed_reply", sent_ago=55)
    chat.model.queue += [asking(booking()), *summing()]
    await chat.run()
    assert chat.number("select count(*) from public.bookings") == 0
    assert chat.bodies()[-1].endswith("לקבוע את התור?")


async def test_the_verified_phone_is_the_one_the_booking_stores(chat: Chat) -> None:
    await read_back_and_yes(chat)
    chat.model.queue += [
        asking(booking("050-9999999")),  # a number the customer never wrote
        said("התור נקבע: שלישי 1.6 בשעה 10:00.", outcome="booked"),
    ]
    await chat.run()
    assert chat.table(
        f"select phone from public.bookings where business_id = '{chat.business}'"
    ) == [VERIFIED_PHONE]
    assert chat.bodies()[-1].startswith("התור נקבע")


ELEVEN = at(TUESDAY, 11).isoformat()


def yes_button(chat: Chat) -> Any:
    """The "כן" button of the last message she sent."""
    message = chat.port.sent[-1].message
    assert isinstance(message, ButtonsMessage)
    return message.buttons[0]


def tap_yes(chat: Chat, button: Any) -> None:
    chat.inbound(button.title, kind="button_reply", reply_id=button.id)


async def test_a_tap_on_an_older_reads_back_yes_books_nothing_and_the_newest_one_does(
    chat: Chat,
) -> None:
    """T330 review S3: the "כן" of the 10:00 read-back, tapped after she wrote the 11:00
    one, is no yes to 11:00. She reads 11:00 back again; a tap on that "כן" books it."""
    chat.inbound("אפשר תספורת אישה ביום שלישי בעשר?")
    chat.model.queue += summing()
    await chat.run()
    old_yes = yes_button(chat)
    chat.inbound("ויש ב-11:00?")
    chat.model.queue += summing(ELEVEN)
    await chat.run()
    assert yes_button(chat).id != old_yes.id

    tap_yes(chat, old_yes)  # the first reply's "כן", after the second read-back
    before = len(chat.model.requests)
    chat.model.queue += [asking(booking(start=ELEVEN)), *summing(ELEVEN)]
    await chat.run()
    (block,) = [
        b
        for b in chat.model.requests[before + 1].messages[-1].content
        if isinstance(b, ToolResultBlock)
    ]
    assert json.loads(block.content)["error"] == "not_a_yes"
    assert chat.number("select count(*) from public.bookings") == 0
    assert isinstance(chat.calendar, FakeCalendar) and not chat.calendar.events

    tap_yes(chat, yes_button(chat))  # the newest read-back's own "כן"
    chat.model.queue += [
        asking(booking(start=ELEVEN)),
        said("התור נקבע: שלישי 1.6 בשעה 11:00.", outcome="booked"),
    ]
    await chat.run()
    assert (
        chat.number(
            f"select count(*) from public.bookings where starts_at = '{ELEVEN}'"
        )
        == 1
    )
    assert len(chat.calendar.events) == 1


async def test_a_tap_on_the_last_reads_back_yes_books(chat: Chat) -> None:
    chat.inbound("אפשר תספורת אישה ביום שלישי בעשר?")
    chat.model.queue += summing()
    await chat.run()
    tap_yes(chat, yes_button(chat))
    chat.model.queue += [
        asking(booking()),
        said("התור נקבע: שלישי 1.6 בשעה 10:00.", outcome="booked"),
    ]
    await chat.run()
    assert chat.number("select count(*) from public.bookings") == 1


async def test_a_contact_without_a_phone_cannot_book_with_a_number_never_written(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> None:
    nobody = Chat(throwaway, auth_users, engine, built[1].role, phone=None)
    nobody.inbound("אפשר תספורת אישה ביום שלישי בעשר?")
    call, _ = summing(phone="050-9999999")
    nobody.model.queue += [call, said("אפשר מספר טלפון?")]
    await nobody.run()
    # E1: a contact with no verified phone is NOT told one is known
    assert "<contact_phone>" not in str(nobody.model.requests[0].messages[-1].content)
    result = nobody.model.requests[-1].messages[-1].content
    assert not isinstance(result, str)
    (block,) = [b for b in result if isinstance(b, ToolResultBlock)]
    assert json.loads(block.content)["error"] == "phone_unverified"
    assert nobody.number("select count(*) from public.bookings") == 0


async def test_a_handoff_without_a_phone_is_told_not_to_promise_a_call(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> None:
    handoff = ToolCall(
        id="toolu_1",
        name="handoff_to_human",
        input={"reason": "customer_requested", "summary": "רוצה לדבר עם דנה"},
    )

    async def note_of(world: Chat) -> str | None:
        world.inbound("אני רוצה לדבר עם דנה")
        world.model.queue += [asking(handoff), said("העברתי לצוות")]
        await world.run()
        content = world.model.requests[-1].messages[-1].content
        assert not isinstance(content, str)
        (block,) = [b for b in content if isinstance(b, ToolResultBlock)]
        return json.loads(block.content).get("note")  # type: ignore[no-any-return]

    nobody = Chat(throwaway, auth_users, engine, built[1].role, phone=None)
    note = await note_of(nobody)
    assert note is not None and "do not promise a call" in note
    throwaway.sql("delete from public.businesses")
    known = Chat(throwaway, auth_users, engine, built[1].role)
    assert await note_of(known) is None  # a verified phone: nothing to warn about


def message_call(name: str, message: str, id: str = "toolu_1") -> ToolCall:
    """As the model called it in the recording: no phone, the contact's is known."""
    return ToolCall(
        id=id,
        name="take_message",
        input={"name": name, "phone": None, "message": message},
    )


async def test_a_message_nobody_asked_for_is_not_stored_and_she_answers(
    chat: Chat,
) -> None:
    """T343: "-" and "placeholder" in the middle of a booking."""
    chat.inbound("אפשר לקבוע תספורת ביום שלישי?")
    chat.model.queue += [asking(message_call("-", "placeholder")), said("באיזו שעה?")]
    await chat.run()
    assert chat.bodies() == ["באיזו שעה?"]
    assert chat.number("select count(*) from public.messages_taken") == 0
    assert chat.table(
        "select tool || ':' || error_code from public.tool_invocations"
    ) == ["take_message:text_not_hebrew"]


async def test_an_english_message_is_sent_again_in_hebrew_and_is_stored(
    chat: Chat,
) -> None:
    chat.inbound("Can someone call me back about colour?")
    chat.model.queue += [
        asking(message_call("Dana", "Call back about colour")),
        asking(message_call("Dana", "בקשה לשיחה חוזרת על צבע", id="toolu_2")),
        said("רשמתי את ההודעה, והצוות יחזור אליך.", outcome="message_taken"),
    ]
    await chat.run()
    # T386: this salon answers only in Hebrew.
    assert chat.bodies() == ["רשמתי את ההודעה, והצוות יחזור אליך."]
    assert chat.table(
        "select customer_name || '|' || message from public.messages_taken"
    ) == ["Dana|בקשה לשיחה חוזרת על צבע"]


# --- the demo calendar, shared by the API and the worker ---


async def test_a_slot_booked_on_whatsapp_is_taken_in_the_playground_and_the_reverse(
    chat: Chat, throwaway: Target, settings: Settings
) -> None:
    # `booked_events` leaves out a booking that has ended by the database's clock.
    chat.now = FAR_MONDAY_MORNING
    nine, ten = at(FAR_TUESDAY, 9).isoformat(), at(FAR_TUESDAY, 10).isoformat()
    demo = settings.model_copy(update={"app_env": "local", "calendar_demo": True})
    worker_side = demo_directory(demo, lambda: chat.now)
    api_side = demo_directory(demo, lambda: chat.now)
    sessions: SessionFactory = create_session_factory(chat.api_engine)

    def as_member() -> Any:
        return user_session_scope(sessions, UserContext(user_id=chat.user))

    async def worker_calendar() -> CalendarPort | None:
        async def load() -> Any:
            async with chat.scope.side(chat.business) as session:
                return await booked_events(session, chat.business)

        return await worker_side.prepare(chat.business, load)

    async def playground_calendar() -> CalendarPort | None:
        async def load() -> Any:
            async with as_member() as session:
                return await booked_events(session, chat.business)

        return await api_side.prepare(chat.business, load)

    async def playground_says(conversation: uuid.UUID, text: str) -> None:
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
            calendar=await playground_calendar(),
        )

    async def playground_chat() -> uuid.UUID:
        async with as_member() as session:
            return (
                await start_conversation(session, chat.business, channel="playground")
            ).conversation_id

    def result_error(offset: int = -1) -> str | None:
        content = chat.model.requests[offset].messages[-1].content
        assert not isinstance(content, str)
        (block,) = [b for b in content if isinstance(b, ToolResultBlock)]
        return json.loads(block.content).get("error")  # type: ignore[no-any-return]

    chat.calendar = None  # the deps below ask the real directories

    async def whatsapp_calendar() -> CalendarPort | None:
        return await worker_calendar()

    # 1. WhatsApp books 10:00.
    chat.inbound("אפשר תספורת אישה ביום שלישי בעשר?")
    chat.model.queue += summing(ten)
    await chat.run(calendar=whatsapp_calendar)
    chat.inbound("כן, קבעי")
    chat.model.queue += [asking(booking(start=ten)), said("נקבע", outcome="booked")]
    await chat.run(calendar=whatsapp_calendar)
    assert chat.number("select count(*) from public.bookings") == 1

    # 2. The playground, with calendar memory of its own, is refused the same time.
    conversation = await playground_chat()
    call, _ = summing(ten, phone="050-1234567")
    chat.model.queue += [call, said("השעה נתפסה", outcome="clarify")]
    await playground_says(conversation, "תספורת אישה בעשר, דנה כהן 050-1234567")
    assert result_error() == "slot_taken"
    assert chat.number("select count(*) from public.bookings") == 1

    # 3. The playground takes 09:00; then WhatsApp is refused it.
    chat.model.queue += summing(nine, phone="050-1234567")
    await playground_says(conversation, "מה לגבי תשע? 050-1234567")
    chat.model.queue += [
        asking(booking("050-1234567", nine)),
        said("נקבע", outcome="booked"),
    ]
    await playground_says(conversation, "כן, קבעי")
    assert chat.number("select count(*) from public.bookings") == 2
    chat.inbound("אפשר גם בתשע?")
    call, _ = summing(nine)
    chat.model.queue += [call, said("השעה נתפסה")]
    await chat.run(calendar=whatsapp_calendar)
    assert result_error() == "slot_taken"
    assert chat.number("select count(*) from public.bookings") == 2


# --- no customer text in a log line or an audit payload (T315 review Q5) ----------

PRIVATE_TEXT = "פרטי-ZXQ-4417"


async def test_no_customer_text_or_phone_reaches_a_log_line_or_an_audit_payload(
    chat: Chat, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    # the fold of a burst, a reply, a refused send, a model that fails, the late message
    chat.inbound(f"{PRIVATE_TEXT} שלום", sent_ago=40)
    chat.inbound(f"עוד {PRIVATE_TEXT}", sent_ago=30)
    chat.model.queue.append(said(f"קיבלתי {PRIVATE_TEXT}"))
    await chat.run_through()
    chat.inbound(f"שוב {PRIVATE_TEXT}")
    chat.model.queue.append(said(f"עונה {PRIVATE_TEXT}"))
    chat.port.fail_next(MessagingCode.REFUSED)
    await chat.run_through()
    chat.inbound(f"ושוב {PRIVATE_TEXT}")  # the script is empty: the model path fails
    await chat.run_through()
    chat.inbound(f"ישנה {PRIVATE_TEXT}", sent_ago=3 * 24 * 3600, age=60)
    await chat.run_through()

    logged = caplog.text
    audits = " ".join(chat.table("select payload::text from public.audit_events"))
    for kept in (logged, audits):
        assert PRIVATE_TEXT not in kept
        assert "1234567" not in kept and "050" not in kept
    assert caplog.records  # the turn did log something: the test looked at real lines


# --- a stored draft never reaches a customer (T368) -----------------------------------


def plant_draft(chat: Chat, **options: Any) -> str:
    """A stored draft (a snapshot row with no version), as `postgres`; its id."""
    typed = document(**options)
    written = canonical_text(typed.model_dump(mode="json"))
    made = str(uuid.uuid4())
    chat.target.sql(
        "insert into public.snapshots (id, business_id, schema_version, document, "
        "content_hash, size_chars, published_by) values "
        f"('{made}', '{chat.business}', {typed.schema_version}, "
        f"$doc${written}$doc$::jsonb, '{content_hash_of(written)}', {len(written)}, "
        f"'{chat.user}')"
    )
    return made


@pytest.mark.parametrize("live", [True, False])
async def test_a_customer_s_new_chat_is_never_on_a_stored_draft(
    live: bool,
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> None:
    """Criterion 5."""
    chat = Chat(throwaway, auth_users, engine, built[1].role, live=live)
    draft = plant_draft(chat, greeting="ברוכים הבאים לטיוטה")  # newer than the live one
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום, נעים להכיר"))
    await chat.run()
    pinned = chat.table(
        "select s.version::text from public.conversations c join public.snapshots s "
        "on s.business_id = c.business_id and s.id = c.snapshot_id "
        f"where c.business_id = '{chat.business}'"
    )
    assert pinned == (["1"] if live else [])
    assert chat.asked() == (1 if live else 0)
    assert not any("לטיוטה" in body for body in chat.received())
    assert draft


async def test_a_whatsapp_chat_planted_on_a_draft_is_never_answered(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> None:
    """Criterion 6: the database cannot refuse such a row, so code does, at the
    greeting, at the claim and at the turn."""
    chat = Chat(throwaway, auth_users, engine, built[1].role)
    draft = plant_draft(chat, greeting="ברוכים הבאים לטיוטה")
    (planted,) = throwaway.sql(
        "insert into public.conversations (business_id, snapshot_id, channel, "
        f"contact_id) values ('{chat.business}', '{draft}', 'whatsapp', "
        f"'{chat.contact}') returning id"
    )
    conversation = uuid.UUID(planted)
    chat.inbound("שלום")
    with pytest.raises(AppError) as refused:
        await chat.run()
    assert refused.value.status_code == 404
    for read in (greeting_to_send, begin_turn_as_job):
        async with chat.scope(chat.business) as session:
            with pytest.raises(AppError) as refused:
                if read is greeting_to_send:
                    await greeting_to_send(session, chat.business, conversation)
                else:
                    await begin_turn_as_job(
                        session,
                        chat.business,
                        Inbound(
                            conversation_id=conversation,
                            channel="whatsapp",
                            message_key=uuid.uuid4(),
                            text="שלום",
                        ),
                    )
            assert refused.value.status_code == 404
    assert chat.asked() == 0 and chat.port.sent == [] and chat.events() == []

    # A turn claimed some other way: the turn's own read refuses it too.
    throwaway.sql(
        "insert into public.conversation_events (business_id, conversation_id, seq, "
        f"turn, kind, payload, message_key) values ('{chat.business}', "
        f"'{conversation}', 1, 1, 'customer_message', '{{\"text\": \"x\"}}'::jsonb, "
        "gen_random_uuid())"
    )
    begun = BegunTurn(
        business_id=chat.business,
        conversation_id=conversation,
        turn=1,
        snapshot_id=uuid.UUID(draft),
        channel="whatsapp",
        text="x",
        contact_phone=None,
        contact_name=None,
    )
    ended = await finish_turn(
        lambda: chat.scope.side(chat.business),
        chat.model.runner(),
        begun,
        as_job=True,
    )
    assert ended.state == "failed" and chat.asked() == 0 and chat.port.sent == []

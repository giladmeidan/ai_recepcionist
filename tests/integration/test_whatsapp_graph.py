# ruff: noqa: F811 - the fixtures of the files imported from are imported by name
"""The worker sends through Meta's Graph adapter, on a throwaway database that holds
T318's migration, against the fake Graph (T318 step 3; brief criterion 4).

What is pinned: a signed inbound message on a REAL connection is answered through the
Graph adapter with THAT connection's sealed token (the fake sees the bearer, the
number id and the recipient: the verified phone, or the business-scoped user id when the
contact has none); a definite refusal is `failed`, a timeout or a 5xx `unknown`, and
neither is sent again by a retry; a SIMULATED connection's turn never reaches Graph and
never opens a token; a connection whose token is gone or does not open sends nothing and
is `failed` with `token_refused`; the webhook path never reads a token; the token is in
no row, audit event, log line or job payload; and a staff reply from "שיחות" goes the
same way.

The migration is applied to the throwaway database only (an unmerged migration never
stays on the shared one), so every test here runs on the database `built` makes."""

import base64
import logging
import os
import re
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.credentials import CredentialBinding, CredentialKeyring
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.jobs.port import JobContext, JobId
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.modules.channels import (
    CHANNEL_JOBS,
    WHATSAPP_TOKEN_PURPOSE,
    WHATSAPP_TURN,
    Customer,
    PayloadBuilder,
    open_whatsapp_token,
)
from aibos_api.modules.channels import turn as turn_module
from aibos_api.modules.channels.door import DatabaseDoor
from aibos_api.modules.channels.fake_graph import FakeGraph
from aibos_api.modules.channels.jobs import RECOVER_AFTER_SECONDS
from aibos_api.modules.channels.outbox import SendReport
from aibos_api.modules.channels.turn import TurnReport
from aibos_api.modules.integrations.calendar_choice import DiaryHas
from aibos_workers import whatsapp
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_conversations_inbox import (  # noqa: F401 - fixtures
    OWNER_TEXT,
    Api,
    api,
    close_window,
)
from tests.integration.test_whatsapp_pause import age_all, handed_off
from tests.integration.test_whatsapp_turn import (  # noqa: F401 - fixtures
    USER_ID,
    VERIFIED_PHONE,
    Chat,
    api_engine,
    engine,
    said,
)
from tests.integration.test_whatsapp_webhook import SECRET, webhook_settings
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

NUMBER = "104000000000001"  # a Meta number id: digits, so the connection is real
TOKEN = "EAAB-integration-token-sentinel-9f8e7d"
KEY = os.urandom(32)
KEYRING = CredentialKeyring((("t1", KEY),))
KEY_SETTING = "t1:" + base64.urlsafe_b64encode(KEY).decode().rstrip("=")
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def chat(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    api_engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> Chat:
    """A salon with a REAL connection (a number id of digits) and a contact with a
    verified phone."""
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    return Chat(
        throwaway,
        auth_users,
        engine,
        built[1].role,
        account=NUMBER,
        api_engine=api_engine,
    )


def seal(
    world: Chat,
    token: str = TOKEN,
    *,
    business: uuid.UUID | None = None,
    connection: uuid.UUID | None = None,
    bound_to: uuid.UUID | None = None,
) -> None:
    """The token sealed as `postgres`, as connect will (step 4) with the owner's
    session; `bound_to` seals it for another connection while storing it under this one
    (a moved row)."""
    here = business or world.business
    row = connection or world.connection
    sealed = KEYRING.seal(
        CredentialBinding(here, bound_to or row, WHATSAPP_TOKEN_PURPOSE), token
    )
    world.table(
        "insert into public.channel_credentials (business_id, connection_id, purpose, "
        f"key_id, nonce, ciphertext) values ('{here}', '{row}', "
        f"'{WHATSAPP_TOKEN_PURPOSE}', '{sealed.key_id}', "
        f"decode('{sealed.nonce.hex()}', 'hex'), "
        f"decode('{sealed.ciphertext.hex()}', 'hex'))"
    )


class Worker:
    """The worker's handler as `worker.py` binds it, with the fake Graph's client, the
    simulator's port played by the world's fake and the job principal's side
    transactions of the business."""

    def __init__(
        self, world: Chat, graph: FakeGraph, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.world, self.graph = world, graph
        self.opened = 0
        monkeypatch.setattr(whatsapp, "process_llm", lambda: world.model.runner())
        monkeypatch.setattr(whatsapp, "process_gate", lambda: None)

        async def counted(*args: Any) -> SecretStr | None:
            self.opened += 1
            return await open_whatsapp_token(*args)

        monkeypatch.setattr(whatsapp, "open_whatsapp_token", counted)
        settings = world.target.settings.model_copy(
            update={
                "app_env": "local",
                "whatsapp_app_secret": SecretStr(SECRET),
                "connection_credentials_key": SecretStr(KEY_SETTING),
            }
        )
        config = whatsapp.configure(
            settings, messaging=world.port, graph_http=graph.client()
        )
        whatsapp._config[0] = replace(config, clock=lambda: world.now)
        whatsapp.use_queue(InMemoryJobQueue([WHATSAPP_TURN]))

    async def run(self) -> None:
        world = self.world
        context = JobContext(
            business_id=world.business,
            job_id=JobId(1),
            attempt=1,
            job_name=WHATSAPP_TURN.name,
            session=None,  # type: ignore[arg-type]
            side=lambda: world.scope.side(world.business),
        )
        await whatsapp.handle_whatsapp_turn(context, world.payload())


@pytest.fixture(autouse=True)
def forget_config() -> Any:
    before = list(whatsapp._config)
    yield
    whatsapp._config[:] = before


@pytest.fixture
def graph() -> FakeGraph:
    fake = FakeGraph()
    fake.add_number(NUMBER, TOKEN)
    return fake


@pytest.fixture
def worker(chat: Chat, graph: FakeGraph, monkeypatch: pytest.MonkeyPatch) -> Worker:
    seal(chat)
    return Worker(chat, graph, monkeypatch)


def delivery_of(world: Chat) -> list[str]:
    """`turn.part:status:error:provider id` of each outbound row."""
    return world.table(
        "select coalesce(turn::text, '-') || '.' || coalesce(part::text, '-') || ':' "
        "|| delivery_status || ':' || coalesce(delivery_error_code, '') || ':' || "
        "coalesce(provider_message_id, '') from public.channel_messages "
        f"where business_id = '{world.business}' and direction = 'outbound' "
        "order by received_at, turn, part"
    )


# --- criterion 4: a real connection's reply goes through Graph -----------------


async def test_the_worker_hands_a_turn_our_diary_s_record(
    worker: Worker, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T354: also where there is no calendar, which is when it is needed."""
    given: list[Any] = []

    async def keep(deps: Any, *_: Any) -> Any:
        given.append(deps)
        return TurnReport()

    monkeypatch.setattr(whatsapp, "run_whatsapp_turn", keep)
    await worker.run()
    assert await given[0].calendar() is None
    assert (await given[0].diary.has(["e0000"])) == DiaryHas(in_use=False)


async def test_the_reply_goes_through_graph_with_that_connections_token_and_phone(
    chat: Chat, worker: Worker, graph: FakeGraph, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    asked_by = chat.inbound("שלום, כמה עולה תספורת?")
    chat.model.queue.append(said("תספורת אישה עולה 120 שקלים", outcome="answered"))

    await worker.run()

    # T326: before the model, her typing indicator for the customer's message, with
    # the same connection's token, as the first call and before the send.
    (typing,) = graph.typing
    assert (typing.number_id, typing.bearer) == (NUMBER, TOKEN)
    assert typing.message_id == asked_by
    assert graph.calls == ["typing", "send"]
    (one,) = graph.sent
    assert (one.number_id, one.bearer) == (NUMBER, TOKEN)
    assert (one.to, one.recipient) == (VERIFIED_PHONE, None)  # the verified phone
    assert one.body["text"] == {
        "body": f"{chat.greeting}\n\nתספורת אישה עולה 120 שקלים"
    }
    assert graph.problems == []
    assert chat.port.sent == []  # the simulator's port was never used
    assert delivery_of(chat) == [f"1.1:sent::{one.message_id}"]
    # opened for the typing call and for the one send, each under the job principal
    assert worker.opened == 2
    assert TOKEN not in caplog.text


async def test_a_recovered_reply_goes_to_the_verified_phone_too(
    chat: Chat, worker: Worker, graph: FakeGraph, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Q2: `recover` is the third place the destination is built: the process died
    after the ending was stored and before it was sent; the next job sends it to the
    phone."""
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום! איך אפשר לעזור?", outcome="answered"))
    real = turn_module.deliver_turn

    async def lost(*args: Any, **kwargs: Any) -> SendReport:
        return SendReport()  # the process died here

    monkeypatch.setattr(turn_module, "deliver_turn", lost)
    await worker.run()
    assert graph.sent == [] and delivery_of(chat) == []

    monkeypatch.setattr(turn_module, "deliver_turn", real)
    age_all(chat, RECOVER_AFTER_SECONDS + 5)
    await worker.run()

    (one,) = graph.sent
    assert (one.to, one.recipient) == (VERIFIED_PHONE, None)
    assert one.body["text"] == {"body": f"{chat.greeting}\n\nשלום! איך אפשר לעזור?"}
    assert delivery_of(chat) == [f"1.1:sent::{one.message_id}"]


async def test_a_contact_with_no_verified_phone_is_sent_to_as_its_business_scoped_id(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
    graph: FakeGraph,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    world = Chat(
        throwaway, auth_users, engine, built[1].role, account=NUMBER, phone=None
    )
    seal(world)
    worker = Worker(world, graph, monkeypatch)
    world.inbound("שלום")
    world.model.queue.append(said("שלום! איך אפשר לעזור?", outcome="answered"))

    await worker.run()

    (one,) = graph.sent
    assert (one.to, one.recipient) == (None, USER_ID)
    assert graph.problems == []


async def test_a_definite_refusal_is_failed_and_a_retry_does_not_send_it_again(
    chat: Chat, worker: Worker, graph: FakeGraph
) -> None:
    graph.fail("send", "recipient_not_allowed")
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום", outcome="answered"))

    await worker.run()
    assert delivery_of(chat) == ["1.1:failed:refused:"]
    assert graph.calls == ["typing", "send"] and graph.sent == []

    await worker.run()  # the job retried: the row exists, nothing is sent again
    assert graph.calls == ["typing", "send"] and graph.sent == []
    assert delivery_of(chat) == ["1.1:failed:refused:"]


@pytest.mark.parametrize(
    ("kind", "reached"),
    [
        ("timeout", False),
        ("server_error", False),
        ("unknown_4xx", False),
        ("timeout_after", True),  # Meta took it, the answer never came
        ("reset", True),
        ("unreadable_200", True),
    ],
)
async def test_a_timeout_or_a_5xx_is_unknown_and_never_sent_again(
    chat: Chat, worker: Worker, graph: FakeGraph, kind: str, reached: bool
) -> None:
    graph.fail("send", kind)
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום", outcome="answered"))

    await worker.run()
    assert delivery_of(chat) == ["1.1:unknown:unknown:"]
    assert len(graph.sent) == int(reached)

    await worker.run()
    await worker.run()
    # one attempt of each in all, whatever retried
    assert graph.calls == ["typing", "send"]
    assert len(graph.sent) == int(reached)
    assert delivery_of(chat) == ["1.1:unknown:unknown:"]


async def test_a_simulated_connections_turn_makes_no_graph_call_and_opens_no_token(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
    graph: FakeGraph,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    world = Chat(
        throwaway, auth_users, engine, built[1].role, account="sim.integration"
    )
    assert world.table(
        "select simulated::text from public.channel_connections "
        f"where id = '{world.connection}'"
    ) == ["true"]
    worker = Worker(world, graph, monkeypatch)
    world.inbound("שלום")
    world.model.queue.append(said("שלום", outcome="answered"))

    await worker.run()

    assert graph.calls == [] and worker.opened == 0
    assert [s.account_id for s in world.port.sent] == [
        "sim.integration"
    ]  # the window's
    assert delivery_of(world) == ["1.1:sent::wamid.fake.1"]


async def test_the_simulators_chat_is_unchanged_beside_a_real_number(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
    graph: FakeGraph,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Criterion 8: after the owner connected the real number (a connection and its
    sealed token), the simulator's chat of the same business is as before: her reply
    goes to the window, no Graph call is made, the real number's token is not opened and
    not touched."""
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    world = Chat(
        throwaway, auth_users, engine, built[1].role, account="sim.integration"
    )
    (real,) = throwaway.sql(
        "insert into public.channel_connections (business_id, channel, provider, "
        f"provider_account_id) values ('{world.business}', 'whatsapp', "
        f"'whatsapp_cloud', '{NUMBER}') returning id"
    )
    seal(world, connection=uuid.UUID(real))
    before = world.table(
        "select encode(ciphertext, 'hex') from public.channel_credentials "
        f"where business_id = '{world.business}'"
    )
    worker = Worker(world, graph, monkeypatch)
    world.inbound("שלום")
    world.model.queue.append(said("שלום", outcome="answered"))

    await worker.run()

    assert graph.calls == [] and worker.opened == 0
    assert [s.account_id for s in world.port.sent] == ["sim.integration"]
    assert delivery_of(world) == ["1.1:sent::wamid.fake.1"]
    assert (
        world.table(
            "select encode(ciphertext, 'hex') from public.channel_credentials "
            f"where business_id = '{world.business}'"
        )
        == before
    )
    assert world.table(
        "select count(*) from public.channel_connections "
        f"where business_id = '{world.business}' and status = 'active'"
    ) == ["2"]


@pytest.mark.parametrize("how", ["disconnected", "moved", "altered"])
async def test_a_token_that_is_gone_or_does_not_open_sends_nothing(
    chat: Chat,
    graph: FakeGraph,
    monkeypatch: pytest.MonkeyPatch,
    how: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    if how == "disconnected":
        pass  # "ניתוק" deletes the sealed row: there is none
    elif how == "moved":
        seal(chat, bound_to=uuid.uuid4())  # a ciphertext sealed for another connection
    else:
        seal(chat)
        chat.table(
            "update public.channel_credentials set ciphertext = "
            "ciphertext || '\\x00'::bytea "
            f"where business_id = '{chat.business}'"
        )  # altered in place: the tag fails
    worker = Worker(chat, graph, monkeypatch)
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום", outcome="answered"))

    await worker.run()

    assert graph.calls == []  # nothing left the machine
    assert delivery_of(chat) == ["1.1:failed:token_refused:"]
    assert TOKEN not in caplog.text


# --- the token is in no row, audit event, log line or job payload --------------


async def test_the_token_is_in_no_row_no_audit_event_and_no_log_line(
    chat: Chat, worker: Worker, graph: FakeGraph, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    graph.fail("send", "token")  # Meta refuses it, with whatever the error carries
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום", outcome="answered"))
    await worker.run()
    for table in (
        "channel_messages",
        "audit_events",
        "conversation_events",
        "llm_calls",
        "usage_events",
        "contacts",
        "channel_connections",
    ):
        found = chat.number(
            f"select count(*) from public.{table} t where t::text like '%{TOKEN}%'"
        )
        assert found == 0, table
    assert (
        chat.number(
            "select count(*) from procrastinate.procrastinate_jobs j "
            f"where j::text like '%{TOKEN}%'"
        )
        == 0
    )
    assert TOKEN not in caplog.text


# --- the webhook path never reads a token --------------------------------------


async def test_the_webhook_path_never_reads_or_opens_a_token(
    chat: Chat,
    throwaway: Target,
    built: tuple[str, JobPrincipal],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A signed message on a real connection is stored and wakes one job; nothing in
    the API process opens a token (the job role could read the table: only code
    decides)."""
    seal(chat)
    touched: list[str] = []

    def no_open(*_a: Any, **_k: Any) -> Any:
        touched.append("open")
        raise AssertionError("the webhook opened a credential")

    monkeypatch.setattr(CredentialKeyring, "open", no_open)
    queue = ProcrastinateJobQueue(throwaway.settings, CHANNEL_JOBS)
    door = DatabaseDoor(chat.engine, job_role=built[1].role)
    app = create_app(
        webhook_settings(throwaway.settings), jobs=queue, webhook_door=door
    )
    sender = PayloadBuilder(
        SECRET,
        NUMBER,
        customer=Customer(USER_ID, None),
        clock=lambda: datetime(2026, 12, 11, 12, 0, 0, tzinfo=UTC),
    )
    delivery = sender.deliver(sender.text("שלום"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        sent = await client.post(
            "/v1/webhooks/whatsapp", content=delivery.body, headers=delivery.headers
        )
    assert sent.status_code == 200 and touched == []
    assert (
        chat.number(
            "select count(*) from procrastinate.procrastinate_jobs "
            "where task_name = 'channels.whatsapp_turn'"
        )
        == 1
    )


WEBHOOK_PATH = (
    "router.py",
    "webhook.py",
    "door.py",
    "store.py",
    "updates.py",
    "signature.py",
    "builder.py",
    "jobs.py",
)


@pytest.mark.parametrize("name", WEBHOOK_PATH)
def test_no_file_of_the_webhook_path_names_the_token_table_or_its_reader(
    name: str,
) -> None:
    source = (ROOT / "apps/api/src/aibos_api/modules/channels" / name).read_text(
        encoding="utf-8"
    )
    code = re.sub(r'""".*?"""', "", source, flags=re.DOTALL)  # a docstring may say it
    for forbidden in (
        "channel_credentials",
        "open_whatsapp_token",
        "CredentialKeyring",
    ):
        assert forbidden not in code, f"{name} names {forbidden}"


# --- a staff reply goes the same way -------------------------------------------


async def test_a_staff_reply_goes_through_graph_with_the_connections_token(
    chat: Chat,
    api: Api,
    graph: FakeGraph,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seal(chat)
    worker = Worker(chat, graph, monkeypatch)
    await handed_off(chat)  # her handoff reply goes through the world's port
    (chat_id,) = chat.chats()
    assert (await api.reply(chat_id)).status_code == 201
    before = len(chat.port.sent)

    await worker.run()

    (one,) = graph.sent
    assert (one.number_id, one.bearer) == (NUMBER, TOKEN)
    assert (one.to, one.recipient) == (VERIFIED_PHONE, None)
    assert one.body["text"] == {"body": OWNER_TEXT}
    assert len(chat.port.sent) == before  # never the simulator's port
    rows = chat.table(
        "select delivery_status || '|' || coalesce(provider_message_id, '') "
        "from public.channel_messages where staff_reply_id is not null"
    )
    assert rows == [f"sent|{one.message_id}"]
    # a retry sends nothing again
    await worker.run()
    assert len(graph.sent) == 1 and graph.calls == ["send"]

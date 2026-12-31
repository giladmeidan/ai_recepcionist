"""The worker's binding of the job `channels.whatsapp_turn` (T315 review Q4), with no
database and no model: what the handler hands to the core's `run_whatsapp_turn`
(`TurnDeps`) is what `configure` was given. The turn itself is
`tests/integration/test_whatsapp_turn.py`."""

import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.jobs.port import JobContext, JobId, PermanentJobError
from aibos_api.core.settings import Settings
from aibos_api.modules.channels import (
    WHATSAPP_TURN,
    FakeMessaging,
    GraphMessaging,
    WhatsappTurnPayload,
)
from aibos_api.modules.channels.jobs import turn_lock_name
from aibos_api.modules.receptionist import SimpleSettings
from aibos_workers import whatsapp
from pydantic import SecretStr

pytestmark = pytest.mark.anyio

BUSINESS = uuid.uuid4()
PAYLOAD = WhatsappTurnPayload(contact_id=uuid.uuid4(), connection_id=uuid.uuid4())


class NoRows:
    def one_or_none(self) -> None:
        return None


class Row:
    def __init__(self, simulated: bool) -> None:
        self.simulated = simulated

    def first(self) -> "Row":
        return self


class NoConnection:
    def first(self) -> None:
        return None

    def one_or_none(self) -> None:
        return None


class Session:
    """The side transaction's session: the fake queue never touches it; the calendar
    lookup (T303) finds no Google Calendar connection in it. The one connection query
    (T318: which adapter) is answered from `KIND`: `simulated`, `real` or `gone`."""

    async def execute(self, statement: Any, *_args: Any, **_kwargs: Any) -> Any:
        if "channel_connections" in str(statement):
            if KIND[0] == "gone":
                return NoConnection()
            return Row(KIND[0] == "simulated")
        return NoRows()


KIND = ["simulated"]


@pytest.fixture(autouse=True)
def a_simulated_connection() -> Iterator[None]:
    KIND[0] = "simulated"
    yield
    KIND[0] = "simulated"


@asynccontextmanager
async def side() -> AsyncIterator[Any]:
    yield Session()


def context() -> JobContext:
    return JobContext(
        business_id=BUSINESS,
        job_id=JobId(1),
        attempt=1,
        job_name=WHATSAPP_TURN.name,
        session=Session(),  # type: ignore[arg-type]
        side=side,
    )


def settings(**more: Any) -> Settings:
    return Settings(
        app_env="local",
        whatsapp_app_secret=SecretStr("s"),
        database_url=SecretStr("postgresql://u:pw@127.0.0.1:1/db"),
        supabase_url="http://127.0.0.1:54321",
        **more,
    )


@pytest.fixture(autouse=True)
def forget_config() -> Iterator[None]:
    before = list(whatsapp._config)
    yield
    whatsapp._config[:] = before


@pytest.fixture
def turns(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, uuid.UUID, Any]]:
    """What the handler handed to the core, instead of running a turn."""
    seen: list[tuple[Any, uuid.UUID, Any]] = []

    async def run(deps: Any, business_id: uuid.UUID, payload: Any) -> None:
        seen.append((deps, business_id, payload))

    monkeypatch.setattr(whatsapp, "run_whatsapp_turn", run)
    return seen


async def test_the_turn_gets_the_cap_the_gap_and_the_port_the_process_was_given(
    turns: list[tuple[Any, uuid.UUID, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    port = FakeMessaging()
    model = object()
    monkeypatch.setattr(whatsapp, "process_llm", lambda: model)
    whatsapp.configure(
        settings(
            whatsapp_daily_cap_usd=0.25,
            whatsapp_quiet_gap_seconds=7.0,
            whatsapp_contact_turns_per_window=5,
            whatsapp_contact_parts_per_day=30,
            whatsapp_contact_replies_per_day=9,
            whatsapp_contact_window_seconds=120,
            whatsapp_contact_day_seconds=7200,
            whatsapp_contact_spend_share=0.5,
            whatsapp_reply_max_parts=2,
            whatsapp_duplicate_window_seconds=60,
            whatsapp_duplicate_min_chars=8,
            whatsapp_duplicate_repeats=3,
        ),
        messaging=port,
    )
    whatsapp.use_queue(InMemoryJobQueue([WHATSAPP_TURN]))
    await whatsapp.handle_whatsapp_turn(context(), PAYLOAD)
    ((deps, business_id, payload),) = turns
    assert (business_id, payload) == (BUSINESS, PAYLOAD)
    # the cap and the gap are the settings', not a number written in the handler
    assert deps.limits.business_cap_usd == Decimal("0.25")
    assert deps.quiet_gap_seconds == 7.0
    # every per-customer limit is a setting too: none is a number in the turn (T320)
    limits = deps.limits
    assert (limits.turns_per_window, limits.parts_per_day, limits.replies_per_day) == (
        5,
        30,
        9,
    )
    assert (limits.window_seconds, limits.day_seconds) == (120, 7200)
    assert limits.contact_spend_share == Decimal("0.5") and limits.reply_max_parts == 2
    assert (limits.duplicate_window_seconds, limits.duplicate_min_chars) == (60, 8)
    assert limits.duplicate_repeats == 3
    assert deps.messaging is port and deps.llm is model


async def test_the_turn_is_handed_the_billing_enforcement_the_process_was_given(
    turns: list[tuple[Any, uuid.UUID, Any]],
) -> None:
    """T458: `off` unless the settings say `shadow`; the worker is the only reader."""
    for given, expected in ((None, "off"), ("off", "off"), ("shadow", "shadow")):
        turns.clear()
        whatsapp.configure(
            settings() if given is None else settings(billing_enforcement=given),
            messaging=FakeMessaging(),
        )
        whatsapp.use_queue(InMemoryJobQueue([WHATSAPP_TURN]))
        await whatsapp.handle_whatsapp_turn(context(), PAYLOAD)
        ((deps, _, _),) = turns
        assert deps.billing_enforcement == expected


async def test_the_turn_is_handed_v2s_settings_only_when_the_switch_is_on(
    turns: list[tuple[Any, uuid.UUID, Any]],
) -> None:
    """T344: none means v1; with `RECEPTIONIST_V2` on, the bounded settings."""
    for given, expected in (
        (settings(), None),
        (
            settings(receptionist_v2=True, receptionist_v2_max_calls=3),
            SimpleSettings(effort="high", max_calls=3, max_output_tokens=8000),
        ),
    ):
        turns.clear()
        whatsapp.configure(given, messaging=FakeMessaging())
        whatsapp.use_queue(InMemoryJobQueue([WHATSAPP_TURN]))
        await whatsapp.handle_whatsapp_turn(context(), PAYLOAD)
        ((deps, _, _),) = turns
        assert deps.simple == expected


async def test_the_turn_is_handed_the_process_gate_to_ask_at_the_claim(
    turns: list[tuple[Any, uuid.UUID, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """T323 (review R1/Q3): delete `platform_reached=` from the handler and a voice note
    at the platform cap gets the wrong fixed line; nothing else would notice."""

    class Gate:
        async def reached(self) -> bool:
            return True

    gate = Gate()
    monkeypatch.setattr(whatsapp, "process_llm", lambda: None)
    monkeypatch.setattr(whatsapp, "process_gate", lambda: gate)
    whatsapp.configure(settings(), messaging=FakeMessaging())
    whatsapp.use_queue(InMemoryJobQueue([WHATSAPP_TURN]))
    await whatsapp.handle_whatsapp_turn(context(), PAYLOAD)
    assert turns[0][0].platform_reached == gate.reached
    turns.clear()
    monkeypatch.setattr(whatsapp, "process_gate", lambda: None)  # no gate: not asked
    await whatsapp.handle_whatsapp_turn(context(), PAYLOAD)
    assert turns[0][0].platform_reached is None


async def test_a_turn_that_must_wait_schedules_itself_once_with_the_contacts_lock(
    turns: list[tuple[Any, uuid.UUID, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(whatsapp, "process_llm", lambda: None)
    queue = InMemoryJobQueue([WHATSAPP_TURN])
    whatsapp.configure(settings(), messaging=FakeMessaging())
    whatsapp.use_queue(queue)
    await whatsapp.handle_whatsapp_turn(context(), PAYLOAD)
    deps = turns[0][0]
    await deps.defer(3.0)
    await deps.defer(3.0)  # the second finds one waiting: nothing new
    (job,) = queue.jobs
    assert job.name == WHATSAPP_TURN.name and job.business_id == BUSINESS
    assert job.queueing_lock == f"{BUSINESS}:{turn_lock_name(PAYLOAD.contact_id)}"
    assert job.delay_seconds == 3.0
    assert str(PAYLOAD.contact_id) in str(job.stored)


async def test_the_business_calendar_is_the_demo_one_only_when_the_demo_is_on(
    turns: list[tuple[Any, uuid.UUID, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(whatsapp, "process_llm", lambda: None)
    loaded: list[uuid.UUID] = []

    async def booked(_session: Any, business_id: uuid.UUID) -> list[Any]:
        loaded.append(business_id)
        return []

    monkeypatch.setattr(whatsapp, "booked_events", booked)
    for demo, expect_calendar in ((False, False), (True, True)):
        turns.clear()
        whatsapp.configure(settings(calendar_demo=demo), messaging=FakeMessaging())
        whatsapp.use_queue(InMemoryJobQueue([WHATSAPP_TURN]))
        await whatsapp.handle_whatsapp_turn(context(), PAYLOAD)
        found = await turns[0][0].calendar()
        assert (found is not None) is expect_calendar
    # the demo calendar was seeded from this business's own booking rows
    assert loaded == [BUSINESS]


@pytest.mark.parametrize("missing", ["config", "adapter", "queue"])
async def test_a_process_with_no_adapter_or_queue_fails_for_good_before_any_claim(
    missing: str, turns: list[tuple[Any, uuid.UUID, Any]]
) -> None:
    whatsapp._config.clear()
    if missing != "config":
        whatsapp.configure(
            settings(), messaging=None if missing == "adapter" else FakeMessaging()
        )
        if missing != "queue":
            whatsapp.use_queue(InMemoryJobQueue([WHATSAPP_TURN]))
    with pytest.raises(PermanentJobError):
        await whatsapp.handle_whatsapp_turn(context(), PAYLOAD)
    # no turn was started, so nothing was claimed and the messages stay unanswered
    assert turns == []


# --- T318: the adapter is the connection's kind --------------------------------------


async def test_a_simulated_connection_gets_the_simulators_port_and_never_graph(
    turns: list[tuple[Any, uuid.UUID, Any]],
) -> None:
    port = FakeMessaging()
    built: list[Any] = []
    whatsapp.configure(settings(), messaging=port)

    def build(source: Any) -> FakeMessaging:
        built.append(source)
        return port

    whatsapp._config[0] = replace(whatsapp._config[0], graph=build)
    whatsapp.use_queue(InMemoryJobQueue([WHATSAPP_TURN]))
    await whatsapp.handle_whatsapp_turn(context(), PAYLOAD)
    assert turns[0][0].messaging is port
    assert built == []  # no Graph adapter was even built


async def test_a_real_connection_gets_a_graph_adapter_with_its_own_token_source(
    turns: list[tuple[Any, uuid.UUID, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    KIND[0] = "real"
    opened: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def open_token(
        side_: Any, keyring: Any, business_id: uuid.UUID, connection_id: uuid.UUID
    ) -> SecretStr:
        opened.append((business_id, connection_id))
        return SecretStr("tok-a")

    monkeypatch.setattr(whatsapp, "open_whatsapp_token", open_token)
    simulator = FakeMessaging()
    whatsapp.configure(settings(), messaging=simulator)
    whatsapp.use_queue(InMemoryJobQueue([WHATSAPP_TURN]))
    await whatsapp.handle_whatsapp_turn(context(), PAYLOAD)
    port = turns[0][0].messaging
    assert isinstance(port, GraphMessaging)
    # nothing was opened at the handler: the token is opened by each send, not at start
    assert opened == []
    assert (await port._token_source()) == SecretStr("tok-a")
    assert opened == [(BUSINESS, PAYLOAD.connection_id)]


async def test_a_real_connection_in_a_process_with_no_graph_adapter_fails_for_good(
    turns: list[tuple[Any, uuid.UUID, Any]],
) -> None:
    KIND[0] = "real"
    whatsapp.configure(settings(), messaging=FakeMessaging())
    whatsapp._config[0] = replace(whatsapp._config[0], graph=None)
    whatsapp.use_queue(InMemoryJobQueue([WHATSAPP_TURN]))
    with pytest.raises(PermanentJobError):
        await whatsapp.handle_whatsapp_turn(context(), PAYLOAD)
    assert turns == []


async def test_a_connection_that_is_gone_has_nothing_to_answer(
    turns: list[tuple[Any, uuid.UUID, Any]],
) -> None:
    KIND[0] = "gone"
    whatsapp.configure(settings(), messaging=FakeMessaging())
    whatsapp.use_queue(InMemoryJobQueue([WHATSAPP_TURN]))
    await whatsapp.handle_whatsapp_turn(context(), PAYLOAD)
    assert turns == []


async def test_the_process_builds_one_graph_client_that_ignores_the_environments_proxy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T318: a proxy variable must not be able to carry a token elsewhere, and the
    version and deadlines are the settings' (no number written in the worker)."""
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("ALL_PROXY", "http://proxy.invalid:3128")

    async def no_token() -> SecretStr | None:
        return None

    whatsapp.configure(
        settings(
            whatsapp_graph_version="v26.0",
            whatsapp_graph_send_seconds=7,
            whatsapp_graph_connect_seconds=2,
        ),
        messaging=None,
    )
    graph = whatsapp._config[0].graph
    assert graph is not None
    port = graph(no_token)
    assert isinstance(port, GraphMessaging)
    http = port._http
    assert http.trust_env is False and http._mounts == {}
    assert port._version == "v26.0" and port._send_seconds == 7
    assert http.timeout.connect != 2  # the client's own default: each send sets its own
    assert port._timeout.connect == 2 and port._timeout.read == 7

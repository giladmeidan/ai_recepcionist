"""The job `channels.whatsapp_turn` in the worker (T315 step 4, ADR-032 decision 6):
a customer wrote on WhatsApp, answer once. This file only binds it: everything that
decides is `aibos_api.modules.channels.turn`, which a throwaway database, the fake
port and a scripted model test without a process.

WHAT THE PROCESS CONFIGURES, once, at start (`configure`, called by `worker.py` with the
settings it loaded; a handler never reads settings itself):

- the spend cap and the quiet gap (`WHATSAPP_DAILY_CAP_USD`,
  `WHATSAPP_QUIET_GAP_SECONDS`), and every per-customer limit of T320
  (`WHATSAPP_CONTACT_*`, `WHATSAPP_REPLY_MAX_PARTS`, `WHATSAPP_DUPLICATE_*`), built into
  one `ProtectionLimits` (`limits_from_settings`): a change takes effect at the next
  start;
- the business calendars: per turn, our own diary for a business whose mode is `own`
  (T352, under the job principal), else the business's Google Calendar connection, read
  and opened under the job principal (T303: the worker refreshes its own access token,
  and marks the connection `needs_reconnect` itself at `invalid_grant`), else
  the SAME local demo calendar the API has when `CALENDAR_DEMO` is on
  (`demo_directory`), so a slot booked here is busy in the playground and the reverse
  (each read takes in the `bookings` rows, `FollowingCalendar`). Google is reached
  through one HTTP client for the process (the fake Google with
  `GOOGLE_CALENDAR_FAKE=1`, local only);
- `BILLING_ENFORCEMENT` (T458): `off`, or `shadow`, which records after each model
  turn's reply what the plan would have limited (`channels.turn._shadow`); a change
  takes effect at the next start;
- which receptionist answers (`RECEPTIONIST_V2` and its limits, T344), carried by
  each turn;
- how a turn the model could not answer is tried again and when a person is asked
  (`WHATSAPP_RETRY_*`, T381, `channels.faults`), carried by each turn;
- for a real connection, the read that marks it when Meta refuses its token (T381,
  `channels.reconnect`), over the same HTTP client to Meta as the sends;
- the job queue (`use_queue`, called by `worker.py` once it has built it): a turn
  that must wait (the quiet gap, a running turn) schedules ITSELF again through it
  instead of sleeping, because it would hold its place, and one of the lane's jobs
  that every business shares;
- the messaging ports (T318): the simulator's (`WHATSAPP_SIM=1`, local only; `make
  start`) for a connection the database marks `simulated`, and Meta's Graph adapter for
  every other one. The choice is made per job by ONE answer, the connection's generated
  column `simulated` (a simulated connection never reaches Graph; a real one never
  reaches the simulator's window), read in a side transaction before anything is
  claimed. The Graph adapter is built per job around that connection's `TokenSource`:
  the sealed token is opened under the job principal at each send, in memory, and never
  cached across sends or turns, put in a payload or written to a log (ADR-033). With no
  adapter for the connection's kind, the job fails permanently BEFORE it claims
  anything, so the customer's messages stay unanswered and a later start answers them;
  a connection that is gone or disconnected has nothing to answer.

The model port is the process's one, shared with the other jobs and their budget
(`aibos_workers.extract.process_llm`); a process with no key has none, and a turn then
ends `model_unavailable` with the fixed apology. Each model call's `llm_calls` row, each
tool call and each event is written in a side transaction of the job
(`JobContext.side_transaction`): the attempt's own transaction stays idle while the
model works and is never held by it."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from typing import Literal

import httpx
from aibos_api.core.credentials import CredentialKeyring
from aibos_api.core.jobs.port import JobContext, JobQueuePort, PermanentJobError
from aibos_api.core.settings import Settings
from aibos_api.modules.channels import (
    WHATSAPP_TURN,
    GraphMessaging,
    MessagingPort,
    TokenSource,
    WhatsappTurnPayload,
    connection_is_simulated,
    open_whatsapp_token,
)
from aibos_api.modules.channels.fake_graph import FakeGraph
from aibos_api.modules.channels.faults import RetryPolicy
from aibos_api.modules.channels.jobs import turn_lock_name
from aibos_api.modules.channels.protect import ProtectionLimits, limits_from_settings
from aibos_api.modules.channels.reconnect import ConnectionWatch
from aibos_api.modules.channels.turn import TurnDeps, run_whatsapp_turn
from aibos_api.modules.diary.calendar_adapter import OwnDiaries
from aibos_api.modules.integrations.calendar_port import CalendarEvent, CalendarPort
from aibos_api.modules.integrations.calendars import CalendarDirectory, demo_directory
from aibos_api.modules.integrations.connections import GoogleCalendars, Scope
from aibos_api.modules.integrations.fake_google import FakeGoogle
from aibos_api.modules.receptionist import SimpleSettings, simple_settings
from aibos_api.modules.tools import booked_events
from pydantic import SecretStr

from aibos_workers.extract import process_gate, process_llm

__all__ = [
    "WHATSAPP_TURN",
    "GraphFactory",
    "WhatsappConfig",
    "business_calendar",
    "calendar_directory",
    "configure",
    "handle_whatsapp_turn",
    "use_queue",
]

_NO_ADAPTER = (
    "this process has no WhatsApp messaging adapter: nothing was answered, and the "
    "customer's messages stay unanswered"
)


# One request to Google: inside the 10 s bound of one calendar call (ADR-030).
GOOGLE_HTTP_SECONDS = 8.0

# Meta's adapter for ONE connection, given the source of that connection's token.
type GraphFactory = Callable[[TokenSource], MessagingPort]


def _utc_now() -> datetime:
    return datetime.now(UTC)


async def business_calendar(
    calendars: CalendarDirectory, side: Scope, business_id: uuid.UUID
) -> CalendarPort | None:
    """The business's calendar for one WhatsApp turn, read under the job principal's
    side transactions (`side`): our own diary when the business books in it (T352), its
    Google connection when connected (the job may write to it), else the demo calendar
    seeded from its booking rows, else none."""

    async def load() -> list[CalendarEvent]:
        async with side() as session:
            return await booked_events(session, business_id)

    return await calendars.prepare(business_id, load, scope=side, writer=True)


@dataclass(frozen=True)
class WhatsappConfig:
    limits: ProtectionLimits
    quiet_gap_seconds: float
    calendars: CalendarDirectory
    messaging: MessagingPort | None
    # T318: Meta's adapter for a real connection; None in a process with no Graph
    # adapter (a test of the simulator's path), whose real connections are then left
    # unanswered. `keyring` opens a real connection's sealed token.
    graph: GraphFactory | None = None
    keyring: CredentialKeyring = field(default_factory=lambda: CredentialKeyring(()))
    clock: Callable[[], datetime] = _utc_now
    queue: JobQueuePort | None = None
    # T458: `off`, or `shadow` (after the reply, record what the plan would have
    # limited); the settings refuse anything else.
    billing_enforcement: Literal["off", "shadow"] = "off"
    # T344: the second receptionist's settings when its switch is on; none means v1.
    simple: SimpleSettings | None = None
    # T381: how a failed turn is tried again; None: the apology, as before.
    retry: RetryPolicy | None = None
    # T381: makes the watch of one real connection (`side`, `business_id`,
    # `connection_id`); None with no Graph adapter.
    watch: Callable[..., ConnectionWatch] | None = None


_config: list[WhatsappConfig] = []


def meta_client(settings: Settings) -> httpx.AsyncClient:
    """The HTTP client to Meta: `trust_env=False`, so no proxy variable can carry a
    token elsewhere; the fake Graph with `WHATSAPP_GRAPH_FAKE=1`, local only."""
    if settings.whatsapp_graph_fake:
        return FakeGraph(version=settings.whatsapp_graph_version).client()
    return httpx.AsyncClient(trust_env=False)


def graph_factory(
    settings: Settings, http: httpx.AsyncClient | None = None
) -> GraphFactory:
    """The Graph adapter's factory for this process: one HTTP client for the process
    (`http`, else `meta_client`), and for each connection an adapter around that
    connection's token source, with the settings' version and deadlines."""
    client = http or meta_client(settings)

    def build(token_source: TokenSource) -> MessagingPort:
        return GraphMessaging(
            client,
            version=settings.whatsapp_graph_version,
            send_seconds=settings.whatsapp_graph_send_seconds,
            connect_seconds=settings.whatsapp_graph_connect_seconds,
            typing_seconds=settings.whatsapp_graph_typing_seconds,
            app_secret=settings.whatsapp_app_secret.get_secret_value(),
            token_source=token_source,
        )

    return build


def calendar_directory(settings: Settings) -> CalendarDirectory:
    """The calendars a process reaches: our own diary, a connected Google calendar, the
    local demo's. The HTTP client to Google lives as long as the process."""
    http = (
        FakeGoogle(redirect_uri=settings.google_calendar_redirect_uri).client()
        if settings.google_calendar_fake
        else httpx.AsyncClient(timeout=GOOGLE_HTTP_SECONDS)
    )
    google = GoogleCalendars.from_settings(settings, http, _utc_now)
    return demo_directory(
        settings, _utc_now, google=google, diaries=OwnDiaries(as_job=True)
    )


def configure(
    settings: Settings,
    *,
    messaging: MessagingPort | None = None,
    graph_http: httpx.AsyncClient | None = None,
) -> WhatsappConfig:
    """Build and keep the process's WhatsApp configuration from its settings.
    `messaging` is the simulator's adapter, for a simulated connection (or none).
    `graph_http` is the HTTP client of Meta's adapter, for a test (the fake Graph's).
    The HTTP client to Meta lives as long as the process."""
    http = graph_http or meta_client(settings)
    keyring = CredentialKeyring.from_setting(settings.connection_credentials_key)
    made = WhatsappConfig(
        limits=limits_from_settings(settings),
        quiet_gap_seconds=settings.whatsapp_quiet_gap_seconds,
        calendars=calendar_directory(settings),
        messaging=messaging,
        graph=graph_factory(settings, http),
        keyring=keyring,
        billing_enforcement=settings.billing_enforcement,
        simple=simple_settings(settings),
        retry=RetryPolicy(
            first_seconds=settings.whatsapp_retry_first_seconds,
            max_gap_seconds=settings.whatsapp_retry_max_gap_seconds,
            for_seconds=settings.whatsapp_retry_for_seconds,
        ),
        watch=partial(
            ConnectionWatch,
            keyring=keyring,
            http=http,
            version=settings.whatsapp_graph_version,
            deadline_seconds=settings.whatsapp_graph_send_seconds,
            connect_seconds=settings.whatsapp_graph_connect_seconds,
        ),
    )
    _config[:] = [made]
    return made


def use_queue(queue: JobQueuePort) -> None:
    """The queue the process runs jobs from, so a turn can schedule itself again."""
    if _config:
        _config[0] = replace(_config[0], queue=queue)


def _token_source(
    config: WhatsappConfig, context: JobContext, payload: WhatsappTurnPayload
) -> TokenSource:
    """The connection's token, opened at each send under the job principal's side
    transactions and never kept (`channels.token`)."""

    async def source() -> SecretStr | None:
        return await open_whatsapp_token(
            context.side_transaction,
            config.keyring,
            context.business_id,
            payload.connection_id,
        )

    return source


async def handle_whatsapp_turn(
    context: JobContext, payload: WhatsappTurnPayload
) -> None:
    if not _config:
        raise PermanentJobError(_NO_ADAPTER)
    config = _config[0]
    if config.queue is None:
        raise PermanentJobError(_NO_ADAPTER)
    queue = config.queue
    business_id: uuid.UUID = context.business_id
    # The adapter is the connection's kind, by one column (T318). A connection that is
    # gone has nothing to answer.
    async with context.side_transaction() as session:
        simulated = await connection_is_simulated(
            session, business_id, payload.connection_id
        )
    if simulated is None:
        return
    messaging = (
        config.messaging
        if simulated
        else config.graph(_token_source(config, context, payload))
        if config.graph is not None
        else None
    )
    if messaging is None:
        raise PermanentJobError(_NO_ADAPTER)

    async def defer(seconds: float) -> None:
        # The same lock the webhook uses: a message that comes meanwhile joins this job.
        async with context.side_transaction() as session:
            await queue.enqueue_once(
                session,
                WHATSAPP_TURN,
                business_id=business_id,
                payload=payload,
                queueing_lock=turn_lock_name(payload.contact_id),
                delay_seconds=seconds,
            )

    async def calendar() -> CalendarPort | None:
        return await business_calendar(
            config.calendars, context.side_transaction, business_id
        )

    deps = TurnDeps(
        side=context.side_transaction,
        messaging=messaging,
        llm=process_llm(),
        calendar=calendar,
        diary=config.calendars.diary_record(context.side_transaction, business_id),
        clock=config.clock,
        defer=defer,
        quiet_gap_seconds=config.quiet_gap_seconds,
        limits=config.limits,
        platform_reached=gate.reached if (gate := process_gate()) else None,
        billing_enforcement=config.billing_enforcement,
        simple=config.simple,
        faults=config.retry,
        connection=None
        if simulated or config.watch is None
        else config.watch(
            side=context.side_transaction,
            business_id=business_id,
            connection_id=payload.connection_id,
        ),
    )
    await run_whatsapp_turn(deps, business_id, payload)

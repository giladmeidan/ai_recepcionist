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
- the business calendars: per turn, the business's Google Calendar connection, read and
  opened under the job principal (T303: the worker refreshes its own access token, and
  marks the connection `needs_reconnect` itself when Google says `invalid_grant`), else
  the SAME local demo calendar the API has when `CALENDAR_DEMO` is on
  (`demo_directory`), so a slot booked here is busy in the playground and the reverse
  (each read takes in the `bookings` rows, `FollowingCalendar`). Google is reached
  through one HTTP client for the process (the fake Google with
  `GOOGLE_CALENDAR_FAKE=1`, local only);
- `BILLING_ENFORCEMENT` (T458): `off`, or `shadow`, which records after each model
  turn's reply what the plan would have limited (`channels.turn._shadow`); a change
  takes effect at the next start;
- the job queue (`use_queue`, called by `worker.py` once it has built it): a turn
  that must wait (the quiet gap, a running turn) schedules ITSELF again through it
  instead of sleeping, because the worker is one process for every business;
- the messaging port: the simulator's (`WHATSAPP_SIM=1`, local only; `make start`) or,
  from T318, Meta's, plugged in here by `worker.py`. With none, the job fails
  permanently BEFORE it claims anything, so the customer's messages stay unanswered and
  a later start answers them.

The model port is the process's one, shared with the other jobs and their budget
(`aibos_workers.extract.process_llm`); a process with no key has none, and a turn then
ends `model_unavailable` with the fixed apology. Each model call's `llm_calls` row, each
tool call and each event is written in a side transaction of the job
(`JobContext.side_transaction`): the attempt's own transaction stays idle while the
model works and is never held by it."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal

import httpx
from aibos_api.core.jobs.port import JobContext, JobQueuePort, PermanentJobError
from aibos_api.core.settings import Settings
from aibos_api.modules.channels import WHATSAPP_TURN, MessagingPort, WhatsappTurnPayload
from aibos_api.modules.channels.jobs import turn_lock_name
from aibos_api.modules.channels.protect import ProtectionLimits, limits_from_settings
from aibos_api.modules.channels.turn import TurnDeps, run_whatsapp_turn
from aibos_api.modules.integrations.calendar_port import CalendarEvent, CalendarPort
from aibos_api.modules.integrations.calendars import CalendarDirectory, demo_directory
from aibos_api.modules.integrations.connections import GoogleCalendars, Scope
from aibos_api.modules.integrations.fake_google import FakeGoogle
from aibos_api.modules.tools import booked_events

from aibos_workers.extract import process_gate, process_llm

__all__ = [
    "WHATSAPP_TURN",
    "WhatsappConfig",
    "business_calendar",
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


def _utc_now() -> datetime:
    return datetime.now(UTC)


async def business_calendar(
    calendars: CalendarDirectory, side: Scope, business_id: uuid.UUID
) -> CalendarPort | None:
    """The business's calendar for one WhatsApp turn, read under the job principal's
    side transactions (`side`): its Google connection when connected (the job may write
    to it), else the demo calendar seeded from its booking rows, else none."""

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
    clock: Callable[[], datetime] = _utc_now
    queue: JobQueuePort | None = None
    # T458: `off`, or `shadow` (after the reply, record what the plan would have
    # limited); the settings refuse anything else.
    billing_enforcement: Literal["off", "shadow"] = "off"


_config: list[WhatsappConfig] = []


def configure(
    settings: Settings, *, messaging: MessagingPort | None = None
) -> WhatsappConfig:
    """Build and keep the process's WhatsApp configuration from its settings.
    `messaging` is the adapter the process started with (the simulator's, or none).
    The HTTP client to Google lives as long as the process."""
    http = (
        FakeGoogle(redirect_uri=settings.google_calendar_redirect_uri).client()
        if settings.google_calendar_fake
        else httpx.AsyncClient(timeout=GOOGLE_HTTP_SECONDS)
    )
    google = GoogleCalendars.from_settings(settings, http, _utc_now)
    made = WhatsappConfig(
        limits=limits_from_settings(settings),
        quiet_gap_seconds=settings.whatsapp_quiet_gap_seconds,
        calendars=demo_directory(settings, _utc_now, google=google),
        messaging=messaging,
        billing_enforcement=settings.billing_enforcement,
    )
    _config[:] = [made]
    return made


def use_queue(queue: JobQueuePort) -> None:
    """The queue the process runs jobs from, so a turn can schedule itself again."""
    if _config:
        _config[0] = replace(_config[0], queue=queue)


async def handle_whatsapp_turn(
    context: JobContext, payload: WhatsappTurnPayload
) -> None:
    if not _config:
        raise PermanentJobError(_NO_ADAPTER)
    config = _config[0]
    if config.messaging is None or config.queue is None:
        raise PermanentJobError(_NO_ADAPTER)
    queue = config.queue
    business_id: uuid.UUID = context.business_id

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
        messaging=config.messaging,
        llm=process_llm(),
        calendar=calendar,
        clock=config.clock,
        defer=defer,
        quiet_gap_seconds=config.quiet_gap_seconds,
        limits=config.limits,
        platform_reached=gate.reached if (gate := process_gate()) else None,
        billing_enforcement=config.billing_enforcement,
    )
    await run_whatsapp_turn(deps, business_id, payload)

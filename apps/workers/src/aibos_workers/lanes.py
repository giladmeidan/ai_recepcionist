"""What each lane of the worker is: its jobs, its set-up, and how many connections it
may open (T379, ADR-047).

A process serves one lane, or both (`lane=None`, the command line's `all`):

- `customers` answers customers on WhatsApp: `channels.whatsapp_turn` and nothing else,
  so nobody's answer waits behind a file reading;
- `background` does everything else: readings, simulations, billing, the calendar
  clean-up, the clean-up of old data (T384), and their ticks.

Which lane a job has is its definition's (`core/jobs/port.py`). Every process knows
every definition, because it sweeps the jobs of a dead worker of any lane; it runs, and
is set up for, its own lane's only.

CONNECTIONS. A job holds one connection for its whole attempt and takes more for short
writes: a turn one, a reading one for each part it reads at a time. `connections` turns
the number of jobs into the most each of a process's pools may open; `worker.py` hands
them to what opens them, and the queue sizes its own pool from the same number. The sums
are in `docs/runbooks/job-queue.md`."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from aibos_api.core.credentials import CredentialKeyring
from aibos_api.core.jobs.port import Binding, JobError, Lane
from aibos_api.core.retention_settings import (
    RetentionNotConfigured,
    load_retention_settings,
)
from aibos_api.core.settings import Settings
from aibos_api.modules.billing.demo_payments import DemoPayments
from aibos_api.modules.billing.jobs import SAVE_CARD
from aibos_api.modules.sources.reading import CONCURRENCY as PARTS_AT_ONCE

from aibos_workers import calendar_reconcile, retention, simulation
from aibos_workers.billing import (
    BILLING_CLOSE,
    BILLING_COLLECT,
    configure_payments,
    handle_billing_close,
    handle_billing_collect,
    handle_billing_save_card,
)
from aibos_workers.calendar_reconcile import (
    CALENDAR_RECONCILE,
    handle_calendar_reconcile,
)
from aibos_workers.extract import EXTRACT, configure_llm, handle_extract
from aibos_workers.retention import RETENTION_CLEAN, handle_retention_clean
from aibos_workers.sample import PING, handle_ping
from aibos_workers.simulation import SIMULATION_SCENARIO, handle_simulation_scenario
from aibos_workers.website import READ_WEBSITE, enable_demo_sites, handle_read_website
from aibos_workers.whatsapp import (
    WHATSAPP_TURN,
    WhatsappConfig,
    calendar_directory,
    handle_whatsapp_turn,
)

__all__ = [
    "GATE_CONNECTIONS",
    "HANDLERS",
    "TICK_CONNECTIONS",
    "Connections",
    "StartupRefused",
    "connections",
    "handlers_of",
    "jobs_at_once",
    "set_up",
]

# Each later job adds its binding here; the queues key the table by definition name, and
# the definition names the lane.
HANDLERS: tuple[Binding[Any], ...] = (
    Binding(PING, handle_ping),
    Binding(EXTRACT, handle_extract),
    Binding(READ_WEBSITE, handle_read_website),
    Binding(WHATSAPP_TURN, handle_whatsapp_turn),
    Binding(SIMULATION_SCENARIO, handle_simulation_scenario),
    Binding(BILLING_CLOSE, handle_billing_close),
    Binding(BILLING_COLLECT, handle_billing_collect),
    Binding(SAVE_CARD, handle_billing_save_card),  # T460: queued by the API
    Binding(CALENDAR_RECONCILE, handle_calendar_reconcile),  # T331
    Binding(RETENTION_CLEAN, handle_retention_clean),  # T384
)

# The spend gate reads one short sum before a turn or a part of a reading, so calls that
# start together take the two in turn for a few milliseconds each (measured:
# `docs/runbooks/job-queue.md`); the ticks' loops (billing, the calendar reconciler, old
# data) each run one short step at a time. The watch (T381) shares the ticks' two in
# every serving process: its look, its mails and its beat take one each, a step at a
# time.
GATE_CONNECTIONS = 2
TICK_CONNECTIONS = 2


class StartupRefused(JobError):
    """The process was asked for something it will not do. The message is fixed text."""


def handlers_of(
    lane: Lane | None, handlers: Sequence[Binding[Any]]
) -> tuple[Binding[Any], ...]:
    """The bindings a process of `lane` runs."""
    return tuple(b for b in handlers if lane in (None, b.definition.lane))


def jobs_at_once(settings: Settings, lane: Lane | None) -> int:
    """How many jobs a process of `lane` runs at the same moment."""
    return sum(
        jobs
        for served, jobs in (
            (Lane.CUSTOMERS, settings.worker_customer_jobs),
            (Lane.BACKGROUND, settings.worker_background_jobs),
        )
        if lane in (None, served)
    )


@dataclass(frozen=True)
class Connections:
    """The most each engine of a process opens. The queue's own pool is not here: it is
    sized from the jobs where it is opened (`ProcrastinateJobQueue.open`)."""

    jobs: int  # the attempts and their side transactions
    gate: int = GATE_CONNECTIONS
    ticks: int = TICK_CONNECTIONS  # the ticks' and the watch's


def connections(settings: Settings, lane: Lane | None) -> Connections:
    turns = 0 if lane is Lane.BACKGROUND else settings.worker_customer_jobs
    background = 0 if lane is Lane.CUSTOMERS else settings.worker_background_jobs
    # An attempt, and beside it one short write (a turn) or one for each part (a
    # reading); two more, so that a job that starts never waits for one that ends.
    return Connections(jobs=2 * turns + (1 + PARTS_AT_ONCE) * background + 2)


def set_up(
    settings: Settings, lane: Lane | None, *, whatsapp: Callable[[], WhatsappConfig]
) -> None:
    """Configure what this lane's handlers need, once, before the first job. Each step
    may refuse the start: a demo on a stack that is not local, no spend cap.

    `whatsapp` builds and keeps the WhatsApp turn's configuration; the caller makes it,
    because it chooses the messaging adapter."""
    customers = lane in (None, Lane.CUSTOMERS)
    background = lane in (None, Lane.BACKGROUND)
    if background:
        # T207: the invented demo sites, for a local stack that says so; the worker
        # does not start with them on anywhere else.
        enable_demo_sites(settings)
    # T323: no model call without the platform's spend cap (ADR-039): the worker does
    # not start without `LLM_PLATFORM_DAILY_CAP_USD` outside an explicit local stack.
    try:
        configure_llm(settings, connections=GATE_CONNECTIONS)
    except ValueError as refused:
        raise StartupRefused(str(refused)) from None
    turn = whatsapp() if customers else None
    if background:
        simulation.configure(settings)  # T306: the day's cap of a run's cost
        # T331: the calendar reconciler's policy (bounded settings) and the calendars a
        # WhatsApp turn reaches: that turn's own here, or the same ones made again.
        calendar_reconcile.configure(
            settings,
            calendar_directory(settings) if turn is None else turn.calendars,
        )
        # T457: the payment gateway. Only the local demo's exists before a real adapter
        # (a later task); with none, nothing is charged and the collection tick is off.
        configure_payments(
            DemoPayments() if settings.payments_demo else None,
            CredentialKeyring.from_setting(settings.connection_credentials_key),
        )
        # T384: how long old data is kept (nothing is deleted while the switch is off).
        try:
            retention.configure(load_retention_settings())
        except RetentionNotConfigured as refused:
            raise StartupRefused(str(refused)) from None

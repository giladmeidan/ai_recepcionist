"""The worker process: the job table, `run` and `python -m aibos_workers` (ADR-001).

This calls code from `aibos_api` and holds no business logic. It is the one module of
`aibos_workers` that may build the database door (`open_business_scope`) and open the
queue: a static test (`test_entrypoint.py`) keeps every other module away from both.

`main` is what `python -m aibos_workers` runs. It reads settings and refuses to start
without `WORKER_DATABASE_URL` (T043, ADR-044: the worker logs in as `aibos_worker` for
every engine it builds, the job scope, the queue pool and its LISTEN connection, the
billing lookups and the platform cap, and never uses `DATABASE_URL`; one fixed line, no
URL). It checks at startup that the database is reachable, that its login cannot bypass
Row-Level Security nor become `authenticated` (the API's login can) and that the queue
is installed (`ProcrastinateJobQueue.preflight`), then runs jobs until the first
SIGINT or SIGTERM (Procrastinate's handlers), waits for the running job up to
`SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS`, and exits 0. Every failure ends with one JSON line
of ours at ERROR as the last line, built from our own fixed text or an exception's class
name (never an exception's text, which can hold a URL), and a non-zero exit code. A
failure while running (a side task, a lost connection, a login refused at a new
connection) is the same: exit 1, never `worker stopped` (T053); the library's own lines
about it come first. Those lines show an exception's class name and `task[id]`, never
exception text, a traceback or a job's arguments, and Python warnings are logged as
JSON lines too, not printed on stderr.

Exit codes: 0 stopped or drained, 1 any startup or run failure, 130 Ctrl-C that reached
Python's own handler (during startup, or a second one while stopping), 2 a bad flag.

A Ctrl-C during startup is always 130 (T053): `asyncio.run` turns it into a cancel of
the main task, and whatever error that cancel turns into on the way out of a library is
treated as the cancel (`_serve`). SIGTERM during startup keeps its default disposition
(the process is terminated, -15): nothing is held and no job has been fetched yet. After
`worker started` the first signal is graceful. A second SIGINT keeps the graceful wait,
then exits 130; a second SIGTERM kills the process at once and can leave the running
job `doing` (docs/runbooks/job-queue.md section 4).
"""

import argparse
import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from aibos_api.core import db
from aibos_api.core.credentials import CredentialKeyring
from aibos_api.core.db import UnsafeDatabaseRole
from aibos_api.core.jobs.business import JOB_ROLE, open_business_scope
from aibos_api.core.jobs.port import Binding, BusinessScope, JobDefinition, JobError
from aibos_api.core.jobs.procrastinate_adapter import (
    DEFAULT_SCHEMA,
    QUEUE_ROLE,
    SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS,
    STALLED_SWEEP_SECONDS,
    WORKER_CONCURRENCY,
    ProcrastinateJobQueue,
    install_library_record_policy,
)
from aibos_api.core.logs import configure_logging
from aibos_api.core.settings import Settings, WorkerDatabaseUrlMissing, load_settings
from aibos_api.modules.billing.charges import collect_due_businesses
from aibos_api.modules.billing.demo_payments import DemoPayments
from aibos_api.modules.billing.jobs import SAVE_CARD
from aibos_api.modules.billing.statements import due_businesses
from aibos_api.modules.channels import simulator_messaging
from aibos_api.modules.tools import calendar_due_businesses
from pydantic import ValidationError

from aibos_workers.billing import (
    BILLING_CLOSE,
    BILLING_CLOSE_LOCK,
    BILLING_COLLECT,
    BILLING_COLLECT_LOCK,
    ClosePayload,
    CollectPayload,
    TickResult,
    configure_payments,
    enqueue_due,
    handle_billing_close,
    handle_billing_collect,
    handle_billing_save_card,
    payments_configured,
)
from aibos_workers.calendar_reconcile import (
    CALENDAR_RECONCILE,
    CALENDAR_RECONCILE_LOCK,
    ReconcilePayload,
    handle_calendar_reconcile,
)
from aibos_workers.calendar_reconcile import configure as configure_reconcile
from aibos_workers.calendar_reconcile import enqueue_due as enqueue_reconciles
from aibos_workers.extract import EXTRACT, configure_llm, handle_extract
from aibos_workers.sample import PING, PingPayload, handle_ping
from aibos_workers.simulation import (
    SIMULATION_SCENARIO,
    handle_simulation_scenario,
)
from aibos_workers.simulation import configure as configure_simulation
from aibos_workers.simulation import use_queue as use_simulation_queue
from aibos_workers.website import READ_WEBSITE, enable_demo_sites, handle_read_website
from aibos_workers.whatsapp import (
    WHATSAPP_TURN,
    configure,
    handle_whatsapp_turn,
    use_queue,
)

__all__ = [
    "DEFINITIONS",
    "DEV_SAMPLE_BUSINESS_ID",
    "HANDLERS",
    "SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS",
    "Options",
    "main",
    "run",
    "run_process",
]

logger = logging.getLogger(__name__)

# Each later job adds its binding here; the queues key the table by definition name.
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
)
DEFINITIONS: tuple[JobDefinition[Any], ...] = tuple(b.definition for b in HANDLERS)

# The business `--enqueue-sample` enqueues for. The sample job touches no table, so it
# need not be a `businesses` row. Written in the runbook and the README.
DEV_SAMPLE_BUSINESS_ID = UUID("34343434-3434-4343-8343-343434343434")

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_INTERRUPTED = 130  # 128 + SIGINT: Ctrl-C that reached Python's own handler

_SAMPLE_NOTE = "make-worker"
_SAMPLE_ONLY_LOCAL = (
    "--enqueue-sample is for the local stack only: it needs APP_ENV=local set "
    "explicitly."
)


class StartupRefused(JobError):
    """The process was asked for something it will not do. The message is fixed text."""


@dataclass(frozen=True)
class Options:
    """What the command line asks for. There is no flag for the schema, the queue role,
    the handlers or the timeout: production has no test seam."""

    drain: bool = False
    enqueue_sample: bool = False


async def sweep_stalled(queue: ProcrastinateJobQueue) -> None:
    """One sweep for jobs a dead worker left `doing` (T066). A failed sweep is one log
    line with its class name, never the worker's end: the next one tries again."""
    try:
        result = await queue.recover_stalled_jobs()
    except Exception as error:  # noqa: BLE001 - only the class goes in the log
        logger.warning(f"the stalled-job sweep failed ({type(error).__name__})")
        return
    if result.retried or result.failed:
        logger.info(
            "stalled jobs recovered",
            extra={
                "fields": {
                    "retried": list(result.retried),
                    "failed": list(result.failed),
                }
            },
        )


async def sweep_forever(queue: ProcrastinateJobQueue, interval: float) -> None:
    """A sweep every `interval` seconds, until cancelled (the process runs it beside the
    worker; the first one ran before the worker started)."""
    while True:
        await asyncio.sleep(interval)
        await sweep_stalled(queue)


# How long a stopping worker waits for a billing tick in flight before it cancels it.
TICK_STOP_SECONDS = 5.0


async def stop_ticks(biller: asyncio.Future[None], stop: asyncio.Event) -> None:
    """Stop the billing loop and wait for it: a tick in flight finishes (a lookup and a
    few enqueues, well under the bound), one that does not is cancelled. Safe to call
    twice."""
    stop.set()
    try:
        await asyncio.wait_for(asyncio.shield(biller), TICK_STOP_SECONDS)
    except Exception:  # noqa: BLE001 - a timeout, or a tick that raised
        biller.cancel()
        await asyncio.gather(biller, return_exceptions=True)


async def billing_tick(
    session_factory: db.SessionFactory,
    queue: ProcrastinateJobQueue,
    scope: BusinessScope,
) -> TickResult:
    """One tick of the billing close (T455, ADR-040). The lookup runs on the worker's
    login, in a transaction of its own, and returns business ids only; each close is
    then queued in that business's own job-principal transaction (`scope`), once while
    one waits (the queueing lock)."""

    async def due() -> Sequence[UUID]:
        async with db.session_scope(session_factory) as session:
            return await due_businesses(session)

    async def enqueue_one(business_id: UUID) -> bool:
        async with scope(business_id) as session:
            job = await queue.enqueue_once(
                session,
                BILLING_CLOSE,
                business_id=business_id,
                payload=ClosePayload(),
                queueing_lock=BILLING_CLOSE_LOCK,
            )
        return job is not None

    return await enqueue_due(due, enqueue_one)


async def collect_tick(
    session_factory: db.SessionFactory,
    queue: ProcrastinateJobQueue,
    scope: BusinessScope,
) -> TickResult:
    """One tick of the billing collection (T457, ADR-041): the close's shape, with
    `private.billing_collect_due` for the lookup and the queueing lock
    `billing-collect`."""

    async def due() -> Sequence[UUID]:
        async with db.session_scope(session_factory) as session:
            return await collect_due_businesses(session)

    async def enqueue_one(business_id: UUID) -> bool:
        async with scope(business_id) as session:
            job = await queue.enqueue_once(
                session,
                BILLING_COLLECT,
                business_id=business_id,
                payload=CollectPayload(),
                queueing_lock=BILLING_COLLECT_LOCK,
            )
        return job is not None

    return await enqueue_due(due, enqueue_one)


async def billing_ticks(
    session_factory: db.SessionFactory,
    queue: ProcrastinateJobQueue,
    scope: BusinessScope,
    *,
    collect: bool,
) -> None:
    """The close's tick, then (with a payment gateway configured) the collection's. A
    tick never raises, so the second runs even when the first found nothing."""
    await billing_tick(session_factory, queue, scope)
    if collect:
        await collect_tick(session_factory, queue, scope)


async def calendar_reconcile_tick(
    session_factory: db.SessionFactory,
    queue: ProcrastinateJobQueue,
    scope: BusinessScope,
    *,
    grace: timedelta,
    keep_age: timedelta,
    limit: int,
) -> TickResult:
    """One tick of the calendar reconciler (T331). The lookup
    (`private.calendar_claims_due`) runs on the worker's login, in a transaction of its
    own, and returns business ids only; each run is then queued in that business's own
    job-principal transaction, once while one waits (the queueing lock, which the queue
    scopes by business, so one business's waiting job never stops another's)."""

    async def due() -> Sequence[UUID]:
        async with db.session_scope(session_factory) as session:
            return await calendar_due_businesses(
                session, grace=grace, keep_age=keep_age, limit=limit
            )

    async def enqueue_one(business_id: UUID) -> bool:
        async with scope(business_id) as session:
            job = await queue.enqueue_once(
                session,
                CALENDAR_RECONCILE,
                business_id=business_id,
                payload=ReconcilePayload(),
                queueing_lock=CALENDAR_RECONCILE_LOCK,
            )
        return job is not None

    return await enqueue_reconciles(due, enqueue_one)


async def tick_forever(
    tick: Callable[[], Awaitable[object]],
    interval: float,
    stop: asyncio.Event | None = None,
    *,
    what: str = "billing",
) -> None:
    """`tick` now and then every `interval` seconds, until cancelled or until `stop` is
    set. A tick that raises (`billing_tick` does not) is one log line, named by `what`,
    never the end of the loop. The process stops it with `stop`, not by cancelling: a
    query cut off in flight makes the driver log a warning, and a shutdown ends with its
    own line."""
    while stop is None or not stop.is_set():
        try:
            await tick()
        except Exception as error:  # noqa: BLE001 - only the class goes in the log
            logger.warning(f"the {what} tick failed ({type(error).__name__})")
        if stop is None:
            await asyncio.sleep(interval)
            continue
        try:
            await asyncio.wait_for(stop.wait(), interval)
        except TimeoutError:
            pass


async def run(
    queue: ProcrastinateJobQueue,
    *,
    scope: BusinessScope,
    wait: bool = True,
) -> None:
    """Run the jobs in `HANDLERS`; `wait=False` returns once the queue is drained.

    `scope` has no default: each handler runs on the session the scope yields, in a
    transaction that carries the job's business. The process (`_serve`) gets it from
    `open_business_scope(settings)` and calls `queue.run_worker` itself, because it
    also passes the signal handlers, the shutdown bound and the ready hook.
    """
    await queue.run_worker(HANDLERS, scope, wait=wait)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m aibos_workers",
        description="Run the job-queue worker until SIGINT or SIGTERM (Ctrl-C).",
    )
    parser.add_argument(
        "--drain",
        action="store_true",
        help="run what is queued, then exit 0 instead of waiting for more",
    )
    parser.add_argument(
        "--enqueue-sample",
        action="store_true",
        help="first enqueue one sample.ping job (local stack only, APP_ENV=local)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """`python -m aibos_workers`: parse the flags (a bad one exits 2), run, return the
    exit code."""
    parsed = _parser().parse_args(argv)
    return run_process(
        Options(drain=parsed.drain, enqueue_sample=parsed.enqueue_sample)
    )


def run_process(
    options: Options,
    *,
    schema: str = DEFAULT_SCHEMA,
    queue_role: str = QUEUE_ROLE,
    job_role: str = JOB_ROLE,
    shutdown_timeout: float = SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS,
    handlers: Sequence[Binding[Any]] = HANDLERS,
    sweep_interval: float = STALLED_SWEEP_SECONDS,
    billing_interval: float | None = None,
    reconcile_interval: float | None = None,
) -> int:
    """Settings, logging, the run and the error mapping; returns the exit code.

    The keyword arguments are for test children (a throwaway schema, queue role, job
    role, shutdown bound and handler table): `main` passes none of them, so the command
    line has no such flag. Every handler runs as the job role (`aibos_job`, T047).
    """
    configure_logging("INFO")
    try:
        settings = load_settings()
    except ValidationError as error:
        logger.error(_settings_message(error))
        return EXIT_FAILED
    configure_logging(settings.log_level)
    # Warnings become log records (`py.warnings`) instead of stderr text, and every
    # record goes through the policy from here on: library records lose exception text,
    # tracebacks and job arguments, ours lose tracebacks (T053, D5 and fix pass).
    logging.captureWarnings(True)
    install_library_record_policy()
    try:
        # T043: the worker's own login, before anything builds an engine. Fixed text.
        _ = settings.worker_engine_url
        # The sample is for a local stack that says so: APP_ENV defaults to "local",
        # so a hosted deployment that never set it must not pass this check.
        if options.enqueue_sample and not (
            "app_env" in settings.model_fields_set and settings.app_env == "local"
        ):
            raise StartupRefused(_SAMPLE_ONLY_LOCAL)
        # T207: the invented demo sites, for a local stack that says so; the worker
        # does not start with them on anywhere else.
        enable_demo_sites(settings)
        # T323: no model call without the platform's spend cap (ADR-039): the worker
        # does not start without `LLM_PLATFORM_DAILY_CAP_USD` outside an explicit local
        # stack.
        try:
            configure_llm(settings)
        except ValueError as refused:
            raise StartupRefused(str(refused)) from None
        # T315: the WhatsApp turn's cap, quiet gap, calendars and adapter. The
        # simulator's only with `WHATSAPP_SIM=1` (the settings allow that on a local
        # stack only); Meta's is T318.
        whatsapp = configure(settings, messaging=simulator_messaging(settings))
        configure_simulation(settings)  # T306: the day's cap of a run's cost
        # T331: the calendar reconciler's policy (bounded settings) and the same
        # calendars a WhatsApp turn reaches (a connected Google calendar, opened under
        # the job principal).
        configure_reconcile(settings, whatsapp.calendars)
        # T457: the payment gateway. Only the local demo's exists before a real adapter
        # (a later task); with none, nothing is charged and the collection tick is off.
        configure_payments(
            DemoPayments() if settings.payments_demo else None,
            CredentialKeyring.from_setting(settings.connection_credentials_key),
        )
        asyncio.run(
            _serve(
                settings,
                options,
                schema=schema,
                queue_role=queue_role,
                job_role=job_role,
                shutdown_timeout=shutdown_timeout,
                handlers=handlers,
                sweep_interval=sweep_interval,
                billing_interval=billing_interval,
                reconcile_interval=reconcile_interval,
            )
        )
    except KeyboardInterrupt:
        # Ctrl-C that reached Python's own handler: before the worker's handlers are in
        # (startup), or a second Ctrl-C while it is stopping.
        logger.warning("interrupted (SIGINT)")
        return EXIT_INTERRUPTED
    except (JobError, UnsafeDatabaseRole, WorkerDatabaseUrlMissing) as error:
        # Our own messages: written to hold no URL, user or password.
        logger.error(str(error))
        return EXIT_FAILED
    except Exception as error:  # noqa: BLE001 - anything else is one line, class only
        # Anything else: its class name only, because its text can hold a URL.
        logger.error(f"the worker failed ({type(error).__name__})")
        return EXIT_FAILED
    return EXIT_OK


def _settings_message(error: ValidationError) -> str:
    """The settings validators' fixed messages, never the value that was rejected."""
    parts = []
    for item in error.errors(include_input=False, include_url=False):
        if item["type"] == "value_error":
            parts.append(str(item["msg"]).removeprefix("Value error, "))
        else:
            name = ".".join(str(part) for part in item["loc"]) or "settings"
            parts.append(f"{name} is invalid.")
    return " ".join(parts) or "the settings are invalid."


async def _serve(
    settings: Settings,
    options: Options,
    *,
    schema: str,
    queue_role: str,
    job_role: str = JOB_ROLE,
    shutdown_timeout: float,
    handlers: Sequence[Binding[Any]] = HANDLERS,
    sweep_interval: float = STALLED_SWEEP_SECONDS,
    billing_interval: float | None = None,
    reconcile_interval: float | None = None,
) -> None:
    """The run step: check, open, optionally enqueue the sample, run, close.

    A Ctrl-C reaches this task as a cancel (`asyncio.run`). Should any library turn that
    cancel into another error on its way out, the error is re-raised as the cancel, so
    the process still ends with 130 (T053, D2). A pending cancel from outside is what
    `cancelling()` counts; `asyncio.timeout` takes its own cancel back before it raises
    `TimeoutError`, so a real timeout is never mistaken for an interrupt.
    """
    try:
        await _run(
            settings,
            options,
            schema=schema,
            queue_role=queue_role,
            job_role=job_role,
            shutdown_timeout=shutdown_timeout,
            handlers=handlers,
            sweep_interval=sweep_interval,
            billing_interval=billing_interval,
            reconcile_interval=reconcile_interval,
        )
    except Exception:
        task = asyncio.current_task()
        if task is not None and task.cancelling() > 0:
            raise asyncio.CancelledError from None
        raise


async def _run(
    settings: Settings,
    options: Options,
    *,
    schema: str,
    queue_role: str,
    job_role: str,
    shutdown_timeout: float,
    handlers: Sequence[Binding[Any]],
    sweep_interval: float,
    billing_interval: float | None = None,
    reconcile_interval: float | None = None,
) -> None:
    definitions = tuple(binding.definition for binding in handlers)
    queue = ProcrastinateJobQueue(
        settings, definitions, schema=schema, queue_role=queue_role, login="worker"
    )
    await queue.preflight()
    use_queue(queue)  # T315: a WhatsApp turn that must wait schedules itself again
    use_simulation_queue(queue)  # T306: a scenario queues the next one
    # T455: the billing tick's lookup is the one call that runs on the login itself (no
    # job role): its own engine on the worker login (T043), which refuses a login that
    # can bypass RLS like the scope's, built here because only this file builds one.
    lookup_engine = db.create_engine(settings, login="worker")
    async with open_business_scope(settings, job_role=job_role) as scope:
        sweeper: asyncio.Future[None] | None = None
        biller: asyncio.Future[None] | None = None
        reconciler: asyncio.Future[None] | None = None
        stop_ticking = asyncio.Event()
        try:
            if options.enqueue_sample:
                async with scope(DEV_SAMPLE_BUSINESS_ID) as session:
                    await queue.enqueue(
                        session,
                        PING,
                        business_id=DEV_SAMPLE_BUSINESS_ID,
                        payload=PingPayload(note=_SAMPLE_NOTE),
                    )
            await queue.open()
            # T066: before the worker fetches anything, put back what a dead worker
            # left `doing`; a serving worker then sweeps every `sweep_interval` too (a
            # draining one is done when the queue is).
            await sweep_stalled(queue)
            if not options.drain:
                sweeper = asyncio.ensure_future(sweep_forever(queue, sweep_interval))
                factory = db.create_session_factory(lookup_engine)
                if any(b.definition == BILLING_CLOSE for b in handlers):
                    biller = asyncio.ensure_future(
                        tick_forever(
                            lambda: billing_ticks(
                                factory,
                                queue,
                                scope,
                                collect=payments_configured()
                                and any(
                                    b.definition == BILLING_COLLECT for b in handlers
                                ),
                            ),
                            settings.billing_tick_seconds
                            if billing_interval is None
                            else billing_interval,
                            stop_ticking,
                        )
                    )
                if any(b.definition == CALENDAR_RECONCILE for b in handlers):
                    # T331: a serving worker only (a draining one is done when the queue
                    # is). Its own loop beside billing's, so a slow lookup of one never
                    # delays the other's.
                    reconciler = asyncio.ensure_future(
                        tick_forever(
                            lambda: calendar_reconcile_tick(
                                factory,
                                queue,
                                scope,
                                grace=timedelta(
                                    seconds=settings.calendar_reconcile_grace_seconds
                                ),
                                keep_age=timedelta(
                                    days=settings.calendar_claims_keep_days
                                ),
                                limit=settings.calendar_reconcile_businesses_per_tick,
                            ),
                            settings.calendar_reconcile_tick_seconds
                            if reconcile_interval is None
                            else reconcile_interval,
                            stop_ticking,
                            what="calendar reconcile",
                        )
                    )
            started = {
                "schema": schema,
                "jobs": sorted(d.name for d in definitions),
                "mode": "drain" if options.drain else "serve",
                "concurrency": WORKER_CONCURRENCY,
                "shutdown_timeout_seconds": shutdown_timeout,
            }
            await queue.run_worker(
                handlers,
                scope,
                wait=not options.drain,
                install_signal_handlers=True,
                shutdown_timeout=shutdown_timeout,
                # Logged once Procrastinate's handlers are in: a signal after this line
                # is a graceful stop (exit 0).
                on_ready=lambda: logger.info(
                    "worker started", extra={"fields": started}
                ),
            )
            # The tick ends BEFORE the last line: a lookup still in flight would log
            # after it (and its connection is closed only below).
            if biller is not None:
                await stop_ticks(biller, stop_ticking)
            if reconciler is not None:
                await stop_ticks(reconciler, stop_ticking)
            logger.info("worker stopped")
        finally:
            if sweeper is not None:
                sweeper.cancel()
                await asyncio.gather(sweeper, return_exceptions=True)
            if biller is not None:
                await stop_ticks(biller, stop_ticking)
            if reconciler is not None:
                await stop_ticks(reconciler, stop_ticking)
            await lookup_engine.dispose()
            await queue.close()

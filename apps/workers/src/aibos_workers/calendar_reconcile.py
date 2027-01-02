"""The job `calendar.reconcile` and the tick that queues it (T331 step 4, ADR-030 note).

`calendar.reconcile` runs the calendar reconciler (`modules/tools/claims.py`) for ONE
business: it removes an event our booking made in Google with no `bookings` row behind
it, and deletes old booking claims. The decisions are in `claims.py` and the SQL in
`claims_store.py`; this file only binds them to the queue.

THE JOB uses the job principal's SIDE transactions only (`JobContext.side_transaction`):
the `SqlClaimStore` and the calendar lookup each open one short transaction per call, so
no transaction of ours is open while Google is called (ADR-030 decision 6). The
attempt's own transaction is never used. The calendar is the business's connected
Google one, opened under the job principal, or none. NOT the calendar its turns book in:
after a switch to our own diary that is the diary, or none while it is copied back
(T354), and an event left in Google before the switch must still go. The
`GoogleCalendars` is that of a `CalendarDirectory` made like the WhatsApp turn's: the
background process has one of its own, a process that serves both lanes shares one. The
run's one line is `calendar reconcile ran`, with the business id and counts only.

THE TICK finds businesses with claims to settle; it settles nothing. A serving worker
(never a draining one) asks `private.calendar_claims_due` (the worker's login only, ids
only) every `CALENDAR_RECONCILE_TICK_SECONDS` and queues one job per business in that
business's own job-principal transaction. `worker.py` builds the lookup's session (a
handler module may not) and passes it here as a function.

WHAT THE QUEUE'S TWO LOCKS GUARANTEE (read in `aibos_enqueue_v4`, the adapter):

- The QUEUEING lock (`calendar-reconcile`) allows at most one WAITING (`todo`) job per
  business and lock: the function puts the business id in front of the name, so one
  business's waiting job never blocks another's. One name for every business is
  therefore right: a tick queues one job per due business, and a second tick while a
  business's job still waits queues nothing. A job that is RUNNING does not hold it: a
  tick during a long run queues the next job, which waits behind it.
- The LOCK (T379, ADR-047) lets one background job of a business run at a time, in
  every worker process together, so the waiting job starts only when the running one has
  ended. Two runs can still overlap when a worker whose heartbeat
  stopped is swept and is not dead after all, and the job is safe then, because nothing
  depends on exclusion for SAFETY: a delete is protected by the reconciler's own claim
  (a lease the database enforces against every same-slot booking), not by the lock. Two
  such runs both hold `reconcile:<key>` (the same key does not exclude itself); each
  `finish` deletes only its own claim row; the second's delete of an event already gone
  reads `False` ("gone", still audited).
  The worst overlap is one duplicate `calendar_event.removed` audit event, and only
  between a `read_event_state` and a `delete_event` of the same key. A transaction-level
  advisory lock would exclude them, but only by holding a transaction open during every
  calendar call, which ADR-030 decision 6 forbids, so none is used.

NO JOB TIMEOUT cuts a run: the definition has none and the queue sets none. The only
cuts are the worker's graceful stop (20 s, then a cancel) and a dead worker's
stalled-job recovery. A cancel mid-delete is the reconciler's own documented case: the
claim keeps its lease (at most `BOOKING_SECONDS`, during which a same-key retry gets
`slot_taken`) and the sweep takes it after the grace. `max_attempts = 1`: a job that
raised, or whose worker died, is not run again by the queue (a recovered stalled job
whose last allowed attempt was the lost one is finished `failed`, never started over a
delete that may still be in flight); the next tick is the retry, a tick later and so
after the reconciler's lease has run out.

A FAILURE of one business, or of the lookup, is one log line with the error's class: it
never ends the tick or skips the next business.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta

from aibos_api.core.jobs.port import JobContext, JobDefinition, PermanentJobError
from aibos_api.core.settings import Settings
from aibos_api.modules.integrations.calendars import CalendarDirectory
from aibos_api.modules.tools import ReconcilePolicy, SqlClaimStore, reconcile_business
from pydantic import BaseModel, ConfigDict

from aibos_workers.billing import TickResult

__all__ = [
    "CALENDAR_RECONCILE",
    "CALENDAR_RECONCILE_LOCK",
    "ReconcileConfig",
    "ReconcilePayload",
    "TickResult",
    "configure",
    "enqueue_due",
    "handle_calendar_reconcile",
    "reconcile_config",
]

logger = logging.getLogger(__name__)

# The queueing lock. The queue scopes it by business (see the module docstring).
CALENDAR_RECONCILE_LOCK = "calendar-reconcile"


class ReconcilePayload(BaseModel):
    """A run needs nothing from its payload: it reads what is due when it runs."""

    model_config = ConfigDict(extra="forbid")


# One attempt (see the module docstring): the tick is the retry.
CALENDAR_RECONCILE = JobDefinition(
    name="calendar.reconcile",
    payload_model=ReconcilePayload,
    max_attempts=1,
    priority=10,
)


@dataclass(frozen=True)
class ReconcileConfig:
    """What the process runs the reconciler with, from its settings (read once, at
    start): the calendars it reaches and the bounded policy."""

    calendars: CalendarDirectory
    policy: ReconcilePolicy


_config: list[ReconcileConfig] = []


def reconcile_config(
    settings: Settings, calendars: CalendarDirectory
) -> ReconcileConfig:
    """The process's configuration from its (bounded) settings. The bounds in
    `core/settings.py` sit inside what `ReconcilePolicy` accepts, so this never raises
    for settings that loaded (a test pins it)."""
    return ReconcileConfig(
        calendars=calendars,
        policy=ReconcilePolicy(
            grace=timedelta(seconds=settings.calendar_reconcile_grace_seconds),
            max_claims=settings.calendar_reconcile_claims_per_run,
            keep_age=timedelta(days=settings.calendar_claims_keep_days),
            delete_margin=timedelta(
                seconds=settings.calendar_reconcile_delete_margin_seconds
            ),
            touch_tolerance=timedelta(
                seconds=settings.calendar_reconcile_touch_tolerance_seconds
            ),
            max_run=timedelta(seconds=settings.calendar_reconcile_run_seconds),
        ),
    )


def configure(settings: Settings, calendars: CalendarDirectory) -> None:
    """Keep the process's reconciler configuration (called once by `worker.py`)."""
    _config[:] = [reconcile_config(settings, calendars)]


def forget() -> None:
    """Forget the configuration (a test)."""
    _config.clear()


async def handle_calendar_reconcile(
    context: JobContext, payload: ReconcilePayload
) -> None:
    if not _config:
        raise PermanentJobError(
            "this process has no calendar reconciler configuration: nothing was run"
        )
    config = _config[0]
    business_id = context.business_id
    # Side transactions only (the attempt's own stays idle): the calendar lookup (the
    # Google connection, a token refresh) and every store call are short transactions
    # of their own, committed before Google is asked anything.
    google = config.calendars.google
    calendar = None
    if google is not None:
        found = await google.lookup(context.side_transaction, business_id, writer=True)
        calendar = found.calendar
    result = await reconcile_business(
        business_id,
        calendar,
        SqlClaimStore(context.side_transaction, business_id),
        policy=config.policy,
    )
    logger.info(
        "calendar reconcile ran",
        extra={
            "fields": {
                "business_id": str(business_id),
                "swept": result.swept,
                "removed": result.removed,
                "gone": result.gone,
                "no_event": result.no_event,
                "changed": result.changed,
                "skipped_booked": result.skipped_booked,
                "skipped_young": result.skipped_young,
                "skipped_live": result.skipped_live,
                "skipped_past": result.skipped_past,
                "late": result.late,
                "deferred": result.deferred,
                "unreached": result.unreached,
                "stopped": result.stopped,
            }
        },
    )


async def enqueue_due(
    due: Callable[[], Awaitable[Sequence[uuid.UUID]]],
    enqueue_one: Callable[[uuid.UUID], Awaitable[bool]],
) -> TickResult:
    """One tick: `due()` is the lookup, `enqueue_one(business_id)` queues one run and
    says whether a job was queued (False: one was already waiting). Neither failing
    stops the tick; each is one log line with the error's class."""
    try:
        ids = list(await due())
    except Exception as error:  # noqa: BLE001 - only the class goes in the log
        logger.warning(f"the calendar reconcile lookup failed ({type(error).__name__})")
        return TickResult(0, 0, -1)
    queued = failed = 0
    for business_id in ids:
        try:
            if await enqueue_one(business_id):
                queued += 1
        except Exception as error:  # noqa: BLE001 - one business never stops the rest
            failed += 1
            logger.warning(
                f"a calendar reconcile could not be queued ({type(error).__name__})",
                extra={"fields": {"business_id": str(business_id)}},
            )
    if ids:
        logger.info(
            "calendar reconcile tick",
            extra={"fields": {"found": len(ids), "queued": queued, "failed": failed}},
        )
    return TickResult(len(ids), queued, failed)

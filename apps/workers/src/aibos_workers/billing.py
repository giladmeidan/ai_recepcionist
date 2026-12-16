"""The job `billing.close_period` and the tick that queues it (T455, ADR-040).

THE TICK finds businesses with a billing period to close; it does not close anything. A
serving worker (never a draining one) asks `private.billing_due_businesses` for their
ids every `BILLING_TICK_SECONDS` and, for each, puts one `billing.close_period` job on
the queue in that business's own job-principal transaction, with the queueing lock
`billing-close`, so a second tick while the first job still waits queues nothing. The
lookup is the one thing in the process that crosses businesses: it returns ids only, and
the loop holds no other cross-business read. `worker.py` builds the lookup's session (a
handler module may not build one) and passes it here as a function.

A FAILURE of one business, or of the lookup, is one log line with the error's class: it
never ends the tick, skips the next business or stops the worker; the next tick tries
again.

THE JOB runs the close in the business's own transaction: the period's end is read
from the database's clock, the statement is written once (the subscription row's lock
and the unique period key), and a job that runs twice writes nothing the second time.
The reconciliation reads (`tools`, `channels`) run in the same transaction, as the same
principal.
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from aibos_api.core.jobs.port import JobContext, JobDefinition
from aibos_api.modules.billing.statements import PeriodSources, close_period_now
from aibos_api.modules.channels import sent_part_ids
from aibos_api.modules.tools import confirmed_booking_keys
from pydantic import BaseModel, ConfigDict

__all__ = [
    "BILLING_CLOSE",
    "BILLING_CLOSE_LOCK",
    "ClosePayload",
    "TickResult",
    "enqueue_due",
    "handle_billing_close",
    "period_sources",
]

logger = logging.getLogger(__name__)

BILLING_CLOSE_LOCK = "billing-close"


class ClosePayload(BaseModel):
    """A close needs nothing from its payload: it reads what is due when it runs."""

    model_config = ConfigDict(extra="forbid")


BILLING_CLOSE = JobDefinition(
    name="billing.close_period",
    payload_model=ClosePayload,
    max_attempts=3,
    retry_wait_seconds=60,
)


async def period_sources(
    session: Any, business_id: UUID, start: datetime, end: datetime
) -> PeriodSources:
    """What the period's writers hold, for the reconciliation."""
    return PeriodSources(
        booking_keys=await confirmed_booking_keys(session, business_id, start, end),
        part_ids=await sent_part_ids(session, business_id, start, end),
    )


async def handle_billing_close(context: JobContext, payload: ClosePayload) -> None:
    result = await close_period_now(
        context.session, context.business_id, sources=period_sources
    )
    logger.info(
        "billing close ran",
        extra={
            "fields": {
                "business_id": str(context.business_id),
                "outcome": result.outcome,
                "period": result.period_number,
                "missing_bookings": result.missing_bookings,
                "missing_parts": result.missing_parts,
            }
        },
    )


@dataclass(frozen=True)
class TickResult:
    """What one tick did: `found` businesses due, `queued` closes put on the queue,
    `failed` businesses (or the lookup, as -1) that could not be queued."""

    found: int
    queued: int
    failed: int


async def enqueue_due(
    due: Callable[[], Awaitable[Sequence[UUID]]],
    enqueue_one: Callable[[UUID], Awaitable[bool]],
) -> TickResult:
    """One tick: `due()` is the lookup, `enqueue_one(business_id)` queues one close and
    says whether a job was queued (False: one was already waiting). Neither failing
    stops the tick; each is one log line with the error's class."""
    try:
        ids = list(await due())
    except Exception as error:  # noqa: BLE001 - only the class goes in the log
        logger.warning(f"the billing lookup failed ({type(error).__name__})")
        return TickResult(0, 0, -1)
    queued = failed = 0
    for business_id in ids:
        try:
            if await enqueue_one(business_id):
                queued += 1
        except Exception as error:  # noqa: BLE001 - one business never stops the rest
            failed += 1
            logger.warning(
                f"a billing close could not be queued ({type(error).__name__})",
                extra={"fields": {"business_id": str(business_id)}},
            )
    if ids:
        logger.info(
            "billing tick",
            extra={"fields": {"found": len(ids), "queued": queued, "failed": failed}},
        )
    return TickResult(len(ids), queued, failed)

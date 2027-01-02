"""The clean-up of old data (T384, ADR-053): the job `retention.clean` for one salon,
and the tick that queues it.

OFF IS THE DEFAULT, and the switch is in the database (`scripts/retention.py on`). Off,
the job counts what would go and writes the counts; on, it deletes. What is old, whose
it is and whether the switch is on is decided in the database (`..._retention.sql`);
this file chooses the order, the size of a step and when to stop.

THE WAITING LIST COMES FIRST, in a transaction of its own and with the switch on or off
(T394): a request that is over is no old data, it goes at once (ADR-053's note).

THE ORDER puts what points at something before what it points at: chats and messages,
practice chats, simulations, drafts, appointments, customers, versions, suggestions,
files. Each step is a short side transaction of its own, so a run that is cut leaves
whole things only and the next one goes on from there. After `RUN_SECONDS` a run stops;
a salon whose run did not end is due again at the next tick.

A FILE is deleted from storage first and marked in the database after, so a stop between
the two repeats a delete that finds nothing. Storage that is down or not set up leaves
the files for another day and stops nothing else.

THE TICK asks which salons nobody has looked at for 23 hours and queues one job for
each, in its own job transaction; then it counts, or deletes, the queue's own finished
jobs. `worker.py` builds the sessions (a handler module may not).
"""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any

from aibos_api.core import retention_store
from aibos_api.core.jobs.port import JobContext, JobDefinition, PermanentJobError
from aibos_api.core.retention_settings import RetentionSettings
from aibos_api.core.storage import StoragePort, StorageUnavailable
from aibos_api.core.storage_settings import StorageNotConfigured
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import DBAPIError

from aibos_workers.extract import process_storage

__all__ = [
    "RETENTION_CLEAN",
    "RETENTION_LOCK",
    "STEPS",
    "TICK_SECONDS",
    "CleanPayload",
    "configure",
    "handle_retention_clean",
    "periods",
    "queue_due",
    "tidy_finished_jobs",
]

logger = logging.getLogger(__name__)

RETENTION_LOCK = "retention-clean"
# The database says who is due, so a tick that finds nobody costs one short read.
TICK_SECONDS = 900.0
SALONS_PER_TICK = 100
# One run stops after this and goes on at the next tick: less than a stopping worker
# waits (20 s), and little of the salon's one background place, which a reading may
# want.
RUN_SECONDS = 15.0
# Each kind, in order, and how many go in one transaction.
STEPS: tuple[tuple[str, int], ...] = (
    ("chats", 50),
    ("messages", 2000),
    ("practice", 50),
    ("simulations", 5),
    ("drafts", 50),
    ("appointments", 500),
    ("contacts", 200),
    ("versions", 20),
    ("suggestions", 500),
)
FILES_AT_ONCE = 20
JOBS_AT_ONCE = 1000
JOB_STEPS_PER_TICK = 50
_SWITCHED_OFF = "55000"


class CleanPayload(BaseModel):
    """A run needs nothing from its payload: the database says what is due."""

    model_config = ConfigDict(extra="forbid")


# One attempt: the tick is the retry. The last of its lane: nobody waits for it.
RETENTION_CLEAN = JobDefinition(
    name="retention.clean", payload_model=CleanPayload, max_attempts=1, priority=0
)

_periods: list[RetentionSettings] = []


def configure(settings: RetentionSettings | None) -> None:
    """Keep the process's periods (`lanes.set_up`, once); None forgets them (a test)."""
    _periods[:] = [] if settings is None else [settings]


def periods() -> dict[str, int]:
    if not _periods:
        raise PermanentJobError("this process has no retention periods")
    return _periods[0].days()


@dataclass
class _Run:
    """One salon's run: when it must stop, and whether it was stopped."""

    context: JobContext
    days: dict[str, int]
    until: float
    clock: Callable[[], float]

    def late(self) -> bool:
        return self.clock() >= self.until

    async def step(self, kind: str, size: int) -> int:
        async with self.context.side_transaction() as session:
            return await retention_store.delete(session, kind, self.days, size)

    async def files(self, storage: Callable[[], StoragePort]) -> bool:
        """False when the time was up."""
        while not self.late():
            async with self.context.side_transaction() as session:
                old = await retention_store.files(session, self.days, FILES_AT_ONCE)
            if not old:
                return True
            for file in old:
                await storage().delete(file.path)
                async with self.context.side_transaction() as session:
                    await retention_store.file_deleted(
                        session, file.source_id, self.days
                    )
        return False


async def handle_retention_clean(
    context: JobContext,
    payload: CleanPayload,
    *,
    storage: Callable[[], StoragePort] = process_storage,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    days = periods()
    business = str(context.business_id)
    async with context.side_transaction() as session:
        over = await retention_store.clean_waitlist(session)
    if over:
        logger.info(
            "waiting requests that were over are deleted",
            extra={"fields": {"business_id": business, "requests": over}},
        )
    async with context.side_transaction() as session:
        look = await retention_store.start(session, days)
    if look.mode == "count":
        _ran(business, "count", look.counts)
        return
    run = _Run(context, days, clock() + RUN_SECONDS, clock)
    try:
        counts = await _delete(run, storage)
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) != _SWITCHED_OFF:
            raise
        logger.info(
            "old data: switched off during a run",
            extra={"fields": {"business_id": business}},
        )
        return
    if counts is None:
        logger.info(
            "old data: the rest at the next tick",
            extra={"fields": {"business_id": business}},
        )
        return
    _ran(business, "delete", counts)


async def _delete(
    run: _Run, storage: Callable[[], StoragePort]
) -> dict[str, int] | None:
    """What went, or None when the time was up before everything was."""
    for kind, size in STEPS:
        while await run.step(kind, size):
            if run.late():
                return None
        if run.late():
            return None
    try:
        if not await run.files(storage):
            return None
    except (StorageUnavailable, StorageNotConfigured) as error:
        logger.warning(f"old files could not be deleted ({type(error).__name__})")
    async with run.context.side_transaction() as session:
        return await retention_store.finish(session)


def _ran(business: str, mode: str, counts: dict[str, int]) -> None:
    logger.info(
        "old data looked at",
        extra={"fields": {"business_id": business, "mode": mode, **counts}},
    )


# --- the tick -------------------------------------------------------------------------


async def queue_due(
    due: Callable[[], Awaitable[Sequence[uuid.UUID]]],
    enqueue_one: Callable[[uuid.UUID], Awaitable[bool]],
) -> int:
    """Queue one run for each salon that is due; how many were queued. Neither the
    lookup nor one salon failing raises: each is a log line with the error's class."""
    try:
        found = list(await due())
    except Exception as error:  # noqa: BLE001 - only the class goes in the log
        logger.warning(f"the old-data lookup failed ({type(error).__name__})")
        return 0
    queued = 0
    for business_id in found:
        try:
            queued += await enqueue_one(business_id)
        except Exception as error:  # noqa: BLE001 - one salon never stops the rest
            logger.warning(
                f"an old-data run could not be queued ({type(error).__name__})",
                extra={"fields": {"business_id": str(business_id)}},
            )
    return queued


async def tidy_finished_jobs(
    transaction: Callable[[], AbstractAsyncContextManager[Any]], days: dict[str, int]
) -> None:
    """The queue's own finished jobs, once a day: counted, or deleted a part at a time,
    at most `JOB_STEPS_PER_TICK` parts."""
    for _ in range(JOB_STEPS_PER_TICK):
        async with transaction() as session:
            look = await retention_store.finished_jobs(session, days, JOBS_AT_ONCE)
        if look is None:
            return
        if look.over:
            logger.info(
                "old jobs looked at",
                extra={"fields": {"mode": look.mode, "jobs": look.jobs}},
            )
            return

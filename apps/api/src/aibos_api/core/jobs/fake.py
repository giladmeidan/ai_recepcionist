"""`InMemoryJobQueue`: the synchronous in-process queue for tests (overview section 4).

It validates exactly like the real adapter and runs jobs inline, the highest priority
first as the real fetch does, retries included (the wait is ignored, the attempt count
is honoured). It ignores the `session`, so it has no
rollback semantics: transaction behaviour is proven against Postgres only.

`unscoped` is the fake's default scope. It lives here and nowhere else, so a real worker
cannot be started with it by default (T033).
"""

from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.jobs.port import (
    PAYLOAD_KEY,
    Binding,
    BusinessScope,
    JobDefinition,
    JobId,
    JobStatus,
    Lane,
    UnknownJob,
    bindings_by_name,
    execute_job,
    place_of,
    should_retry,
    validate_enqueue,
    validate_once,
)


@asynccontextmanager
async def unscoped(business_id: UUID) -> AsyncIterator[AsyncSession]:
    """The fake's default business scope: it sets nothing and reaches no database.

    It yields a session with no engine behind it: any statement raises
    `sqlalchemy.exc.UnboundExecutionError`, so a test that wants a database runs against
    Postgres with `business_scope` (integration tests), not against the fake.
    """
    session = AsyncSession()
    try:
        yield session
    finally:
        await session.close()


@dataclass
class JobRecord:
    """A queued job as tests see it; `attempts` counts handler calls so far."""

    id: JobId
    name: str
    business_id: UUID
    stored: dict[str, Any]
    status: JobStatus = JobStatus.TODO
    attempts: int = 0
    last_error: str | None = None
    queueing_lock: str | None = None
    delay_seconds: float = 0.0
    lane: Lane = Lane.BACKGROUND
    priority: int = 20
    place: int = 0


class InMemoryJobQueue:
    def __init__(
        self, definitions: Iterable[JobDefinition[Any]], *, turns_per_business: int = 3
    ) -> None:
        self._known = {d.name: d for d in definitions}
        self._turns_per_business = turns_per_business
        self._jobs: list[JobRecord] = []

    @property
    def jobs(self) -> list[JobRecord]:
        return list(self._jobs)

    async def enqueue[P: BaseModel](
        self,
        session: AsyncSession,
        job: JobDefinition[P],
        *,
        business_id: UUID,
        payload: P,
    ) -> JobId:
        stored = validate_enqueue(self._known, job, business_id, payload)
        record = JobRecord(
            id=JobId(len(self._jobs) + 1),
            name=job.name,
            business_id=business_id,
            stored=stored,
            lane=job.lane,
            priority=job.priority,
            place=self._place(job, stored),
        )
        self._jobs.append(record)
        return record.id

    async def enqueue_once[P: BaseModel](
        self,
        session: AsyncSession,
        job: JobDefinition[P],
        *,
        business_id: UUID,
        payload: P,
        queueing_lock: str,
        delay_seconds: float = 0.0,
    ) -> JobId | None:
        stored = validate_enqueue(self._known, job, business_id, payload)
        validate_once(job, queueing_lock, delay_seconds)
        scoped = f"{business_id}:{queueing_lock}"
        if any(
            r.queueing_lock == scoped and r.status is JobStatus.TODO for r in self._jobs
        ):
            return None
        record = JobRecord(
            id=JobId(len(self._jobs) + 1),
            name=job.name,
            business_id=business_id,
            stored=stored,
            queueing_lock=scoped,
            delay_seconds=delay_seconds,
            lane=job.lane,
            priority=job.priority,
            place=self._place(job, stored),
        )
        self._jobs.append(record)
        return record.id

    def _place(self, job: JobDefinition[Any], stored: Mapping[str, Any]) -> int:
        return place_of(job, stored[PAYLOAD_KEY], self._turns_per_business)

    async def run_pending(
        self, handlers: Iterable[Binding[Any]], scope: BusinessScope = unscoped
    ) -> None:
        """Run queued jobs until none is runnable, by priority and then in order.

        A job's `retry_wait_seconds` is ignored on purpose: waiting is the real queue's
        scheduling, and a unit test must not sleep. The attempt count is honoured.
        """
        table = bindings_by_name(handlers)
        while waiting := [r for r in self._jobs if r.status is JobStatus.TODO]:
            await self._run_once(
                min(waiting, key=lambda r: (-r.priority, r.id)), table, scope
            )

    async def _run_once(
        self,
        record: JobRecord,
        handlers: Mapping[str, Binding[Any]],
        scope: BusinessScope,
    ) -> None:
        record.attempts += 1
        binding = handlers.get(record.name)
        try:
            if binding is None:
                raise UnknownJob(f"no handler for job {record.name!r}")
            await execute_job(
                binding, scope, record.stored, job_id=record.id, attempt=record.attempts
            )
        except Exception as error:  # noqa: BLE001 - a handler may raise anything
            record.last_error = type(error).__name__
            limit = binding.definition.max_attempts if binding else 1
            retry = should_retry(error, attempt=record.attempts, max_attempts=limit)
            record.status = JobStatus.TODO if retry else JobStatus.FAILED
        else:
            record.status = JobStatus.SUCCEEDED

"""`JobQueuePort`: how application code enqueues background work (ADR-016).

Enqueue always takes the caller's `AsyncSession`, so the job is written in the caller's
transaction: it exists if the transaction commits and does not if it rolls back. Callers
pass a `business_id` from verified membership, never one taken from a request body.

Delivery is at-least-once, so a handler must be idempotent. A payload carries
identifiers, not content or secrets: the queue library logs a job's arguments.

The two implementations (the fake and the Procrastinate adapter) call `validate_enqueue`
and `execute_job` and decide retries with `should_retry`, so they cannot drift apart.

A handler reaches the database through `JobContext.session` and nothing else: the
session the business scope yields, in a transaction that already carries the job's
business (ADR-018 Decision 9; the real scope is `business.business_scope`).
"""

from collections.abc import Awaitable, Callable, Iterable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, NewType, Protocol
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

JobId = NewType("JobId", int)

BUSINESS_ID_KEY = "business_id"
PAYLOAD_KEY = "payload"


class JobError(Exception):
    """Base of the errors the queue raises on purpose."""


class JobRejected(JobError):
    """The job was not accepted: a bad or missing `business_id`, or an invalid payload.

    The message never contains the payload.
    """


class UnknownJob(JobError):
    """A job definition this queue was not built with (or has no handler for)."""


class PermanentJobError(JobError):
    """A handler raises this to fail the job without retries."""


class JobNotFound(JobError):
    """No job has this id (in this queue's schema)."""


class JobQueueUnavailable(JobError):
    """The queue could not take the job or its worker pool could not be opened: a
    dropped
    connection, a timeout, a queue schema that is not there. The message names no
    secret.
    A user route answers 503 `unavailable` for it (T091, T206). Defined here, not in the
    adapter, so a module can catch it without importing the library's adapter."""


class JobStatus(StrEnum):
    TODO = "todo"
    DOING = "doing"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    ABORTED = "aborted"


class Lane(StrEnum):
    """The queue a job waits in (T379, ADR-047). A customer is waiting for a job of
    `customers`; everything else is `background`."""

    CUSTOMERS = "customers"
    BACKGROUND = "background"


# The fixed lists the database checks (`aibos_enqueue_v3` and `_v4`): a lane's
# priorities, the higher one first in its lane, and how many places one business may
# have in `customers`. At most one job of a business runs per place; `background` has
# one place.
LANE_PRIORITIES: Mapping[Lane, frozenset[int]] = {
    Lane.CUSTOMERS: frozenset({40}),
    Lane.BACKGROUND: frozenset({0, 10, 20, 30}),
}
MAX_PLACES = 8


@dataclass(frozen=True)
class JobDefinition[P: BaseModel]:
    """A kind of job: its name, its payload model, its retry policy and its lane.

    `max_attempts` is the total number of handler calls (first run included).
    `retry_wait_seconds` is a constant wait between attempts.
    `lane` and `priority` say where the job waits and what goes before it there; the
    default is a reading's. `spread_by` names the payload's id field that spreads a
    business's jobs over its places (`place_of`): jobs with one id never run together.
    Without it all of a business's jobs of the lane have one place. Call sites give none
    of the three: the queue reads them here.
    """

    name: str
    payload_model: type[P]
    max_attempts: int = 3
    retry_wait_seconds: int = 0
    lane: Lane = Lane.BACKGROUND
    priority: int = 20
    spread_by: str | None = None

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.retry_wait_seconds < 0:
            raise ValueError("retry_wait_seconds must not be negative")
        if self.priority not in LANE_PRIORITIES[self.lane]:
            raise ValueError("priority is not one of the lane's")
        if self.spread_by is None:
            return
        if self.lane is not Lane.CUSTOMERS:
            raise ValueError("only the customers lane has more than one place")
        field = self.payload_model.model_fields.get(self.spread_by)
        if field is None or field.annotation is not UUID:
            raise ValueError("spread_by is not a UUID field of the payload")


def place_of(job: JobDefinition[Any], stored_payload: object, places: int) -> int:
    """The job's place, 0 to `places` - 1, from the payload as it is stored. Raises
    pydantic's `ValidationError` for a payload that is not the definition's."""
    if job.spread_by is None:
        return 0
    payload = job.payload_model.model_validate(stored_payload)
    spread: UUID = getattr(payload, job.spread_by)
    return spread.int % places


type BusinessScope = Callable[[UUID], AbstractAsyncContextManager[AsyncSession]]

# A short transaction of its own, under the same role, business, marker and end check as
# the attempt's (ADR-026 decision 2).
type SideScope = Callable[[], AbstractAsyncContextManager[AsyncSession]]


def side_scope_of(scope: BusinessScope, business_id: UUID) -> SideScope | None:
    """The side transactions a scope offers for `business_id`: its `side` attribute (the
    real scope has one, `business.JobScope`), or None (the fake's, a test's plain
    function)."""
    side = getattr(scope, "side", None)
    if side is None:
        return None
    return lambda: side(business_id)


@dataclass(frozen=True)
class JobContext:
    """What a handler is told about the run. `attempt` counts from 1.

    `session` is the one door to the database: the session the business scope yielded,
    inside the one transaction of this attempt, which runs as the job principal
    (`aibos_job`, T047) with the job's business set. The scope commits it when the
    handler returns and rolls it back when the handler raises. A handler cannot commit,
    roll back or close it: the session raises `business.HandlerSessionMisuse` before any
    SQL is sent, and no statement or connection call may end the transaction. It must
    not switch its role, change the job's business or clear its marker either: the scope
    looks again before it commits, and fails the attempt without a retry
    (`business.JobPrincipalChanged`) if it LEFT any of them changed. A handler that
    changes them, acts and puts them back is not caught (a recorded residual, ADR-020
    Decision 6). A statement whose failure the
    handler wants to survive goes in a savepoint (`session.begin_nested()`): a database
    error caught without one leaves the transaction aborted, and the scope then fails
    the attempt (`business.JobTransactionAborted`) instead of committing a silent
    rollback. A handler never builds its own engine or session (a static test over
    `aibos_workers` checks the imports).
    """

    business_id: UUID
    job_id: JobId
    attempt: int
    job_name: str
    session: AsyncSession
    # Short transactions beside the attempt's own (see `side_transaction`); None where
    # the scope has none.
    side: SideScope | None = None

    def side_transaction(self) -> AbstractAsyncContextManager[AsyncSession]:
        """A transaction of its own, committed when the block ends, whatever happens to
        the attempt's: for a row that must survive a rolled-back attempt (a model call's
        cost, invariant 12) or that the screen must see while the attempt runs (a
        status). Same role, business, marker and end check as `session`. Never touch,
        inside it, a row the attempt's own transaction has changed: it would wait for
        it. A scope without side transactions raises `JobError`."""
        if self.side is None:
            raise JobError("this scope has no side transactions")
        return self.side()


type JobHandler[P: BaseModel] = Callable[[JobContext, P], Awaitable[None]]


@dataclass(frozen=True)
class Binding[P: BaseModel]:
    """A definition and the handler that runs it."""

    definition: JobDefinition[P]
    handler: JobHandler[P]


def bindings_by_name(bindings: Iterable[Binding[Any]]) -> dict[str, Binding[Any]]:
    """The handler table both queues use, keyed by the definition's own name."""
    table: dict[str, Binding[Any]] = {}
    for binding in bindings:
        name = binding.definition.name
        if name in table:
            raise ValueError(f"two handlers for job {name!r}")
        table[name] = binding
    return table


class JobQueuePort(Protocol):
    async def enqueue[P: BaseModel](
        self,
        session: AsyncSession,
        job: JobDefinition[P],
        *,
        business_id: UUID,
        payload: P,
    ) -> JobId:
        """Queue `job` for `business_id` in `session`'s transaction.

        Raises `JobRejected` (bad `business_id` or payload) or `UnknownJob`.
        """
        ...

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
        """`enqueue`, but at most one waiting job holds `queueing_lock` (per business: a
        lock never reaches another business's job), and the job is not run before
        `delay_seconds` have passed on the DATABASE's clock. None, and nothing written,
        when a waiting job already holds the lock: that job will do the work (a handler
        must therefore read what is to be done when it runs, not take it from its
        payload). A job that is running does not hold the lock. Same errors as
        `enqueue`; `JobRejected` too for a lock over 128 characters or a delay outside
        0 to 86400 seconds.
        """
        ...


MAX_QUEUEING_LOCK = 128
MAX_DELAY_SECONDS = 86400.0


def validate_once(
    job: JobDefinition[Any], queueing_lock: object, delay: object
) -> None:
    """The extra checks of `enqueue_once`, shared by both queues."""
    if (
        not isinstance(queueing_lock, str)
        or not 1 <= len(queueing_lock) <= MAX_QUEUEING_LOCK
    ):
        raise JobRejected(f"job {job.name!r}: the queueing lock is not valid")
    if (
        isinstance(delay, bool)
        or not isinstance(delay, int | float)
        or not 0 <= delay <= MAX_DELAY_SECONDS
    ):
        raise JobRejected(f"job {job.name!r}: the delay is not valid")


def validate_enqueue[P: BaseModel](
    known: Mapping[str, JobDefinition[Any]],
    job: JobDefinition[P],
    business_id: object,
    payload: object,
) -> dict[str, Any]:
    """Check an enqueue and return the JSON-able arguments to store.

    Nothing is stored or opened before this passes.
    """
    if known.get(job.name) != job:
        raise UnknownJob(f"job {job.name!r} is not known to this queue")
    if not isinstance(business_id, UUID):
        raise JobRejected(f"job {job.name!r}: business_id must be a UUID")
    if not isinstance(payload, job.payload_model):
        raise JobRejected(
            f"job {job.name!r}: payload is not a {job.payload_model.__name__}"
        )
    try:
        # Re-validate: an instance built with `model_construct` skips validation.
        checked = job.payload_model.model_validate(payload.model_dump(mode="json"))
    except ValueError:
        # `ValidationError` and `PydanticSerializationError` (a value that cannot be
        # written as JSON) are both `ValueError`s. The message never carries the value.
        raise JobRejected(f"job {job.name!r}: payload failed validation") from None
    return {
        BUSINESS_ID_KEY: str(business_id),
        PAYLOAD_KEY: checked.model_dump(mode="json"),
    }


async def execute_job(
    binding: Binding[Any],
    scope: BusinessScope,
    stored: Mapping[str, Any],
    *,
    job_id: JobId,
    attempt: int,
) -> None:
    """Run one attempt: re-validate the stored arguments, enter the scope, call.

    A row that does not hold a valid `business_id` and payload never reaches the scope
    or the handler (`JobRejected`), however it got into the queue. The handler runs with
    the session the scope yielded; leaving the scope commits it or, on an error, rolls
    it back.
    """
    definition = binding.definition
    business_id = _stored_business_id(definition, stored.get(BUSINESS_ID_KEY))
    try:
        payload = definition.payload_model.model_validate(stored.get(PAYLOAD_KEY))
    except ValidationError:
        raise JobRejected(
            f"job {definition.name!r}: stored payload is invalid"
        ) from None
    async with scope(business_id) as session:
        context = JobContext(
            business_id=business_id,
            job_id=job_id,
            attempt=attempt,
            job_name=definition.name,
            session=session,
            side=side_scope_of(scope, business_id),
        )
        await binding.handler(context, payload)


def _stored_business_id(definition: JobDefinition[Any], raw: object) -> UUID:
    failure = JobRejected(f"job {definition.name!r}: stored business_id is not a UUID")
    if not isinstance(raw, str):
        raise failure
    try:
        return UUID(raw)
    except ValueError:
        raise failure from None


def should_retry(error: BaseException, *, attempt: int, max_attempts: int) -> bool:
    """Whether the failed `attempt` is followed by another one."""
    if isinstance(error, JobRejected | UnknownJob | PermanentJobError):
        return False
    return attempt < max_attempts

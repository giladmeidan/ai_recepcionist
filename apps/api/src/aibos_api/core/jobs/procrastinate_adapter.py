"""`ProcrastinateJobQueue`: the Procrastinate adapter for `JobQueuePort` (ADR-016).

This is the only file in the repo that imports `procrastinate`.

Two sides, and an API process uses only the first:

- Enqueue: `enqueue(session, ...)` runs Procrastinate's defer on the psycopg connection
  behind the caller's SQLAlchemy session. The job joins the caller's transaction and no
  pool is opened. The queue schema is on the transaction's `search_path` for the call,
  and the previous value is put back.
- Worker: `open`/`close` own a small psycopg pool whose connections have the queue
  schema on their `search_path`; `run_worker` runs one Procrastinate task per handler.

The queue connection is cross-tenant by nature (it fetches every business's jobs), so
only a worker may open it. Until T006 and T019 give it a narrow role, `DATABASE_URL` is
the local `postgres` superuser, and the queue is not protected by Row-Level Security.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import procrastinate
import psycopg_pool
from procrastinate import retry as procrastinate_retry
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.db import (
    _KEEPALIVE_ARGS,
    CONNECT_TIMEOUT_SECONDS,
    POOL_TIMEOUT_SECONDS,
)
from aibos_api.core.jobs.port import (
    Binding,
    BusinessScope,
    JobDefinition,
    JobError,
    JobId,
    JobStatus,
    execute_job,
    should_retry,
    unscoped,
    validate_enqueue,
)
from aibos_api.core.settings import Settings

DEFAULT_SCHEMA = "procrastinate"
# A queue connection waits no longer than the engine's connections do to be served.
POOL_MIN_SIZE = 1
POOL_MAX_SIZE = 3
CLOCK_SKEW_SECONDS = 1
_SCHEMA_NAME = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_SET_SEARCH_PATH = text("select set_config('search_path', :value, true)")
_GET_SEARCH_PATH = text("select current_setting('search_path')")


class JobQueueUnavailable(JobError):
    """The worker's connection pool could not be opened. The message names no secret."""


@dataclass(frozen=True)
class JobSnapshot:
    """A job's status and handler-call count, for tests and operations."""

    status: JobStatus
    attempts: int


class _RetryByDefinition(procrastinate_retry.BaseRetryStrategy):
    """Retries up to the definition's `max_attempts` calls; never a permanent error."""

    def __init__(self, definition: JobDefinition[Any]) -> None:
        self._definition = definition

    def get_retry_decision(
        self, *, exception: BaseException, job: procrastinate.jobs.Job
    ) -> procrastinate_retry.RetryDecision | None:
        # `job.attempts` counts the runs before this one (0 on the first run).
        if not should_retry(
            exception,
            attempt=job.attempts + 1,
            max_attempts=self._definition.max_attempts,
        ):
            return None
        wait = self._definition.retry_wait_seconds
        # Procrastinate stamps a retry with this process's clock, and the database
        # compares it with its own `now()`. The two differ by a millisecond or so, so
        # a retry "now" can be a hair in the database's future and a draining worker
        # would exit instead of retrying. "No wait" therefore means "a little ago".
        retry_at = datetime.now(UTC) + timedelta(seconds=wait or -CLOCK_SKEW_SECONDS)
        return procrastinate_retry.RetryDecision(retry_at=retry_at)


class ProcrastinateJobQueue:
    def __init__(
        self,
        settings: Settings,
        definitions: Iterable[JobDefinition[Any]],
        *,
        schema: str = DEFAULT_SCHEMA,
    ) -> None:
        if not _SCHEMA_NAME.fullmatch(schema):
            raise ValueError("schema must be a lower-case identifier")
        self._schema = schema
        self._known = {d.name: d for d in definitions}
        url = settings.engine_url
        # Held only here, and never in `repr`. The `options` put the queue schema on
        # every pooled connection's search_path (Procrastinate's SQL is unqualified).
        self._connect_args: dict[str, Any] = {
            "host": url.host,
            "port": url.port,
            "user": url.username,
            "password": url.password,
            "dbname": url.database,
            "options": f"-c search_path={schema}",
            "connect_timeout": CONNECT_TIMEOUT_SECONDS,
            **_KEEPALIVE_ARGS,
        }
        self._connector = procrastinate.PsycopgConnector()
        self._app = procrastinate.App(connector=self._connector)  # defer only
        self._pool: psycopg_pool.AsyncConnectionPool | None = None

    def __repr__(self) -> str:
        names = sorted(self._known)
        return f"ProcrastinateJobQueue(schema={self._schema!r}, jobs={names!r})"

    # Enqueue (API side) -------------------------------------------------------

    async def enqueue[P: BaseModel](
        self,
        session: AsyncSession,
        job: JobDefinition[P],
        *,
        business_id: UUID,
        payload: P,
    ) -> JobId:
        stored = validate_enqueue(self._known, job, business_id, payload)
        connection = await session.connection()
        driver = (await connection.get_raw_connection()).driver_connection
        deferrer = self._app.configure_task(
            job.name, allow_unknown=True, connection=driver
        )
        # A savepoint, so a failed defer (and the search_path change) is undone without
        # poisoning the caller's transaction.
        async with session.begin_nested():
            previous = (await session.execute(_GET_SEARCH_PATH)).scalar_one()
            await session.execute(_SET_SEARCH_PATH, {"value": f'"{self._schema}"'})
            job_id = await deferrer.defer_async(**stored)
            await session.execute(_SET_SEARCH_PATH, {"value": previous})
        return JobId(job_id)

    # Worker side --------------------------------------------------------------

    async def open(self) -> None:
        """Open the worker's pool. Fails fast, with a message that names no secret."""
        if self._pool is not None:
            return
        pool = psycopg_pool.AsyncConnectionPool(
            conninfo="",
            kwargs=self._connect_args,
            min_size=POOL_MIN_SIZE,
            max_size=POOL_MAX_SIZE,
            timeout=POOL_TIMEOUT_SECONDS,
            check=psycopg_pool.AsyncConnectionPool.check_connection,
            open=False,
        )
        try:
            await pool.open(wait=True, timeout=POOL_TIMEOUT_SECONDS)
        except Exception as error:  # noqa: BLE001 - whatever failed, say only its type
            await pool.close()
            raise JobQueueUnavailable(
                f"cannot open the job queue connection pool ({type(error).__name__})"
            ) from None
        self._pool = pool
        await self._connector.open_async(pool)

    async def close(self) -> None:
        pool, self._pool = self._pool, None
        if pool is not None:
            await pool.close()

    async def run_worker(
        self,
        handlers: Mapping[str, Binding[Any]],
        scope: BusinessScope = unscoped,
        *,
        wait: bool,
        install_signal_handlers: bool = False,
    ) -> None:
        """Run jobs for the given handlers; `wait=False` returns once drained.

        Opens the pool if it is not open, and closes it again in that case.
        LISTEN/NOTIFY is used only when the worker stays alive (`wait=True`).
        """
        owns_pool = self._pool is None
        if owns_pool:
            await self.open()
        try:
            app = procrastinate.App(connector=self._connector)
            for binding in handlers.values():
                self._register(app, binding, scope)
            await app.run_worker_async(
                wait=wait,
                listen_notify=wait,
                install_signal_handlers=install_signal_handlers,
            )
        finally:
            if owns_pool:
                await self.close()

    @staticmethod
    def _register(
        app: procrastinate.App, binding: Binding[Any], scope: BusinessScope
    ) -> None:
        definition = binding.definition

        @app.task(
            name=definition.name,
            pass_context=True,
            retry=_RetryByDefinition(definition),
        )
        async def run(context: procrastinate.JobContext, /, **stored: Any) -> None:
            job = context.job
            assert job.id is not None
            await execute_job(
                binding,
                scope,
                stored,
                job_id=JobId(job.id),
                attempt=job.attempts + 1,
            )

    # Test and operations helpers (not on the port) -----------------------------

    async def apply_schema(self) -> None:
        """Install Procrastinate's own schema into the queue schema. Tests only."""
        await procrastinate.schema.SchemaManager(self._connector).apply_schema_async()

    async def job_status(self, job_id: JobId) -> JobSnapshot:
        row = await self._connector.execute_query_one_async(
            "select status::text as status, attempts from procrastinate_jobs "
            "where id = %(job_id)s",
            job_id=int(job_id),
        )
        return JobSnapshot(status=JobStatus(row["status"]), attempts=row["attempts"])

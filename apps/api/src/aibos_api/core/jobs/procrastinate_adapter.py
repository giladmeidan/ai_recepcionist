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

import asyncio
import contextlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import procrastinate
from procrastinate import retry as procrastinate_retry
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import URL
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
    JobNotFound,
    JobStatus,
    bindings_by_name,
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
CLOCK_SKEW_SECONDS = 5
_SCHEMA_NAME = re.compile(r"[a-z_][a-z0-9_]{0,62}")
# Schemas that belong to Postgres or to Supabase (some are exposed by PostgREST): the
# queue never lives in one of them (ADR-016). Any `pg_` name is reserved by Postgres.
_RESERVED_SCHEMAS = frozenset(
    {
        "public",
        "information_schema",
        "auth",
        "storage",
        "graphql",
        "graphql_public",
        "extensions",
        "realtime",
        "supabase_functions",
        "vault",
    }
)
_SET_SEARCH_PATH = text("select set_config('search_path', :value, true)")
_GET_SEARCH_PATH = text("select current_setting('search_path')")


def _check_schema(schema: str) -> None:
    if not _SCHEMA_NAME.fullmatch(schema):
        raise ValueError(
            "schema must be a lower-case identifier of at most 63 characters"
        )
    if schema in _RESERVED_SCHEMAS or schema.startswith("pg_"):
        raise ValueError("schema is reserved by Postgres or Supabase")


def build_connect_kwargs(url: URL, *, schema: str | None = None) -> dict[str, Any]:
    """Connection keywords for libpq, from the same URL the API's engine uses.

    The URL's query parameters (`sslmode`, `sslrootcert`, `target_session_attrs`, a
    socket `host`, ...) are kept, so the worker connects as the engine does. With a
    `schema`, `-c search_path=<schema>` is appended to any `options` the URL carries
    (the queue's SQL is unqualified). The timeouts and keepalives are the engine's.
    """
    kwargs: dict[str, Any] = {
        key: value if isinstance(value, str) else value[-1]
        for key, value in url.query.items()
    }
    named = {
        "host": url.host,
        "port": url.port,
        "user": url.username,
        "password": url.password,
        "dbname": url.database,
    }
    kwargs.update({key: value for key, value in named.items() if value is not None})
    if schema is not None:
        _check_schema(schema)
        options = [kwargs.get("options"), f"-c search_path={schema}"]
        kwargs["options"] = " ".join(part for part in options if part)
    kwargs.update(connect_timeout=CONNECT_TIMEOUT_SECONDS, **_KEEPALIVE_ARGS)
    return kwargs


class JobQueueUnavailable(JobError):
    """The worker's connection pool could not be opened. The message names no secret."""


@dataclass(frozen=True)
class JobSnapshot:
    """A job's status and handler-call count, for tests and operations."""

    status: JobStatus
    attempts: int
    scheduled_at: datetime | None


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
        _check_schema(schema)
        self._schema = schema
        self._known = {d.name: d for d in definitions}
        # Held only here, and never in `repr`.
        self._connect_args = build_connect_kwargs(settings.engine_url, schema=schema)
        # Enqueue defers on the caller's connection, so this connector is never opened.
        self._defer_app = procrastinate.App(connector=procrastinate.PsycopgConnector())
        # The worker side: a fresh connector (and so a fresh pool) on every `open`.
        self._connector: procrastinate.PsycopgConnector | None = None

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
        deferrer = self._defer_app.configure_task(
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

    @property
    def is_open(self) -> bool:
        return self._connector is not None

    async def open(self) -> None:
        """Open the worker's pool. Fails fast, with a message that names no secret.

        Every open builds a new connector that owns its pool, so an adapter can be
        opened again after `close()`.
        """
        if self._connector is not None:
            return
        connector = procrastinate.PsycopgConnector(
            conninfo="",
            kwargs=self._connect_args,
            min_size=POOL_MIN_SIZE,
            max_size=POOL_MAX_SIZE,
            timeout=POOL_TIMEOUT_SECONDS,
        )
        try:
            # The pool's own wait for a first connection is 30 s; bound it here.
            async with asyncio.timeout(POOL_TIMEOUT_SECONDS):
                await connector.open_async()
        except Exception as error:  # noqa: BLE001 - whatever failed, say only its type
            await _discard(connector)
            raise JobQueueUnavailable(
                f"cannot open the job queue connection pool ({type(error).__name__})"
            ) from None
        except BaseException:
            await _discard(connector)
            raise
        self._connector = connector

    async def close(self) -> None:
        connector, self._connector = self._connector, None
        if connector is not None:
            await connector.close_async()

    async def run_worker(
        self,
        handlers: Iterable[Binding[Any]],
        scope: BusinessScope = unscoped,
        *,
        wait: bool,
    ) -> None:
        """Run jobs for the given handlers; `wait=False` returns once drained.

        Opens the pool if it is not open, and closes it again in that case.
        LISTEN/NOTIFY is used only when the worker stays alive (`wait=True`). Signal
        handlers are not installed: the process that runs the worker (T019) owns those.
        """
        table = bindings_by_name(handlers)  # before any connection is made
        owns_pool = not self.is_open
        if owns_pool:
            await self.open()
        try:
            app = procrastinate.App(connector=self._open_connector())
            # Every App registers Procrastinate's own tasks (`remove_old_jobs`). A queue
            # row naming one would run without our envelope check and could delete other
            # businesses' job rows, so the worker's table holds only our bindings.
            app.tasks.clear()
            for binding in table.values():
                self._register(app, binding, scope)
            await app.run_worker_async(
                wait=wait, listen_notify=wait, install_signal_handlers=False
            )
        finally:
            if owns_pool:
                await self.close()

    def _open_connector(self) -> procrastinate.PsycopgConnector:
        if self._connector is None:
            raise JobQueueUnavailable("the job queue is not open")
        return self._connector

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
        await procrastinate.schema.SchemaManager(
            self._open_connector()
        ).apply_schema_async()

    async def job_status(self, job_id: JobId) -> JobSnapshot:
        """The job's status. Operations and tests only: never put this behind a route
        (ids are sequential and there is no business filter). Raises `JobNotFound`."""
        connector = self._open_connector()
        try:
            row: dict[str, Any] | None = await connector.execute_query_one_async(
                "select status::text as status, attempts, scheduled_at "
                "from procrastinate_jobs where id = %(job_id)s",
                job_id=int(job_id),
            )
        except procrastinate.exceptions.NoResult:
            row = None
        if row is None:
            raise JobNotFound(f"no job {int(job_id)} in this queue")
        return JobSnapshot(
            status=JobStatus(row["status"]),
            attempts=row["attempts"],
            scheduled_at=row["scheduled_at"],
        )


async def _discard(connector: procrastinate.PsycopgConnector) -> None:
    """Stop a half-opened pool so no connection attempt is left running."""
    with contextlib.suppress(Exception):
        await connector.close_async()

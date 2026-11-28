"""`ProcrastinateJobQueue`: the Procrastinate adapter for `JobQueuePort`.

ADR-016 chose the library and ADR-018 the roles and the enqueue function.

This is the only file in the repo that imports `procrastinate`.

Two sides, and an API process uses only the first:

- Enqueue: `enqueue(session, ...)` calls `<schema>.aibos_enqueue_v1` on the caller's
  session, inside a savepoint. The job joins the caller's transaction and no pool is
  opened. The login role (`aibos_api`) has EXECUTE on that one `SECURITY DEFINER`
  function and nothing else in the queue schema; the function takes the business from
  the transaction's job business setting (`business.apply_job_business`), so the caller
  sets it first. The adapter checks that it names the same business as `business_id`
  before it calls the function.
- Worker: `open`/`close` own a small psycopg pool whose connections have the queue
  schema on their `search_path`. Every new connection (the pool's and Procrastinate's
  LISTEN connection) is checked with the API's bypass-role decision, then narrowed with
  a switch to `aibos_queue`, the one role with rights on the queue tables. `run_worker`
  runs one Procrastinate task per handler. `preflight()` is the worker process's startup
  check (T034): it reaches the database, refuses a login that can bypass RLS and checks
  that the queue is installed, each with one plain message, before the pool opens.

The queue connection is cross-tenant by nature (it fetches every business's jobs), so
only a worker may open it. It logs in with `DATABASE_URL` (`aibos_api`) and switches
role; code running as `aibos_api` could switch the same way (ADR-018, residual).
"""

import asyncio
import contextlib
import json
import logging
import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import procrastinate
import psycopg
from procrastinate import retry as procrastinate_retry
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import URL
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core import db
from aibos_api.core.db import (
    _KEEPALIVE_ARGS,
    CONNECT_TIMEOUT_SECONDS,
    POOL_TIMEOUT_SECONDS,
)
from aibos_api.core.jobs.business import BUSINESS_SETTING
from aibos_api.core.jobs.port import (
    PAYLOAD_KEY,
    Binding,
    BusinessScope,
    JobDefinition,
    JobError,
    JobId,
    JobNotFound,
    JobRejected,
    JobStatus,
    bindings_by_name,
    execute_job,
    should_retry,
    validate_enqueue,
)
from aibos_api.core.settings import Settings

DEFAULT_SCHEMA = "procrastinate"
# A queue connection waits no longer than the engine's connections do to be served.
POOL_MIN_SIZE = 1
POOL_MAX_SIZE = 3
CLOCK_SKEW_SECONDS = 5
_SCHEMA_NAME = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_ROLE_NAME = _SCHEMA_NAME  # the same plain lower-case identifier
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
# One Procrastinate worker task at a time (W10). Concurrency above 1 needs a design of
# its own (pool size, handler isolation), so it is a constant, not an option.
WORKER_CONCURRENCY = 1
# How long a stopping worker waits for a running job before it cancels it (the library
# default waits forever). Under the common 30 s termination grace of container hosts,
# so the worker records its jobs itself before a SIGKILL arrives (T034 O5).
SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS = 20.0
# The whole `preflight` (connect, two queries) is bounded: two connect timeouts and a
# little more, for a host name that resolves twice.
PREFLIGHT_TIMEOUT_SECONDS = 2 * CONNECT_TIMEOUT_SECONDS + 2
# The role that holds the queue's table rights (migration `queue_role`). The pool's
# connections log in as `DATABASE_URL` and switch to it once, after the bypass check.
QUEUE_ROLE = "aibos_queue"
# The function's fixed error (invalid_parameter_value) and `permission denied`
# (insufficient_privilege): the only database errors that mean "refused".
_REFUSAL_SQLSTATES = frozenset({"22023", "42501"})
_READ_BUSINESS = text(f"select current_setting('{BUSINESS_SETTING}', true)")
_CANNOT_CHECK_LOGIN = (
    "The database login could not be checked for Row-Level Security bypass. "
    "Run make up."
)


# What the worker needs before it opens its pool: the queue role, the login's right to
# switch to it, and the queue's table. The catalogs are readable by every role.
_INSTALL_QUERY = (
    "select r.rolname is not null, "
    "coalesce(pg_has_role(current_user, r.oid, 'SET'), false), "
    "exists (select 1 from pg_namespace n join pg_class c on c.relnamespace = n.oid "
    "where n.nspname = %(schema)s and c.relname = 'procrastinate_jobs' "
    "and c.relkind = 'r') "
    "from (select 1) as one left join pg_roles r on r.rolname = %(role)s"
)
_RUNBOOK = "docs/runbooks/job-queue.md section 1"


def _check_schema(schema: str) -> None:
    if not _SCHEMA_NAME.fullmatch(schema):
        raise ValueError(
            "schema must be a lower-case identifier of at most 63 characters"
        )
    if schema in _RESERVED_SCHEMAS or schema.startswith("pg_"):
        raise ValueError("schema is reserved by Postgres or Supabase")


def _check_role(role: str) -> None:
    if not _ROLE_NAME.fullmatch(role):
        raise ValueError(
            "queue role must be a lower-case identifier of at most 63 characters"
        )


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


class JobQueueNotInstalled(JobError):
    """The database is reachable, but the queue is not there: the schema, the role, or
    the login's right to switch to the role. The message names the schema or the role
    (our own constants), never the login, the URL or the password."""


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
        queue_role: str = QUEUE_ROLE,
    ) -> None:
        _check_schema(schema)
        _check_role(queue_role)
        self._schema = schema
        # The role the worker's connections switch to (tests use a throwaway one).
        self._queue_role = queue_role
        self._known = {d.name: d for d in definitions}
        # Held only here, and never in `repr`.
        self._connect_args = build_connect_kwargs(settings.engine_url, schema=schema)
        # `schema` passed `_check_schema` above: a lower-case identifier, safe to quote.
        self._enqueue_sql = text(
            f'select "{schema}".aibos_enqueue_v1(:task_name, cast(:payload as jsonb))'
        )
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
        failure: DBAPIError | None = None
        job_id = 0
        try:
            await _check_business_name(session, job, business_id)
            # A savepoint, so a refusal leaves the caller's transaction usable.
            async with session.begin_nested():
                result = await session.execute(
                    self._enqueue_sql,
                    {
                        "task_name": job.name,
                        "payload": json.dumps(stored[PAYLOAD_KEY]),
                    },
                )
                job_id = result.scalar_one()
        except DBAPIError as error:
            failure = error
        if failure is not None:
            # Said outside the `except` block so no driver text (statement, parameters)
            # is chained to what the caller sees.
            sqlstate = getattr(failure.orig, "sqlstate", None)
            if sqlstate in _REFUSAL_SQLSTATES:
                # The function's fixed error, or `permission denied` for a role that
                # may not call it: the caller's fault, never retried.
                raise JobRejected(f"job {job.name!r}: the database refused the job")
            # Anything else is the database's or the deployment's: a dropped
            # connection, a timeout, a queue schema that is not there. A caller may
            # retry it, and an operator needs to see it.
            raise JobQueueUnavailable(
                f"job {job.name!r}: the job queue could not take the job "
                f"({type(failure.orig).__name__})"
            )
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
        guard = _QueueConnectionGuard(self._queue_role)
        connector = procrastinate.PsycopgConnector(
            conninfo="",
            kwargs=self._connect_args,
            min_size=POOL_MIN_SIZE,
            max_size=POOL_MAX_SIZE,
            timeout=POOL_TIMEOUT_SECONDS,
            configure=guard,
        )
        failure: BaseException | None = None
        opening = asyncio.ensure_future(connector.open_async())
        refused = asyncio.ensure_future(guard.refused.wait())
        try:
            # The pool's own wait for a first connection is 30 s; bound it here. A
            # refused login ends the wait at once: the pool would retry it quietly.
            await asyncio.wait(
                {opening, refused},
                timeout=POOL_TIMEOUT_SECONDS,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if opening.done() and not opening.cancelled():
                failure = opening.exception()
            else:
                failure = TimeoutError()
        except BaseException:
            await _discard(connector)
            raise
        finally:
            for task in (opening, refused):
                task.cancel()
            await asyncio.gather(opening, refused, return_exceptions=True)
        if failure is None and guard.refusal is None:
            self._connector = connector
            return
        await _discard(connector)
        if guard.refusal is not None:
            # The login is unsafe, whatever else happened: say so, not "timed out".
            raise db.UnsafeDatabaseRole(guard.refusal)
        raise JobQueueUnavailable(
            f"cannot open the job queue connection pool ({type(failure).__name__})"
        )

    async def preflight(self) -> None:
        """The worker's startup check, on one short connection of its own (T034).

        In order, each failure one plain message with no secret:

        1. the database cannot be reached: `JobQueueUnavailable`, naming `host:port`;
        2. the login can bypass Row-Level Security (or is running as another role):
           `db.UnsafeDatabaseRole`, the same refusal `open()` gives every pool
           connection, here before anything else is read;
        3. the queue role, the login's right to switch to it, or the queue's table is
           missing: `JobQueueNotInstalled`, naming the schema or the role and the
           runbook.

        `open()` still refuses a bypass login on every connection (the second layer);
        this makes the cause plain instead of a timeout. It leaves nothing open.
        """
        refusal: str | None = None
        facts: tuple[bool, bool, bool] | None = None
        failure: BaseException | None = None
        connected = False
        try:
            async with asyncio.timeout(PREFLIGHT_TIMEOUT_SECONDS):
                async with await psycopg.AsyncConnection.connect(
                    **self._connect_args, autocommit=True
                ) as connection:
                    connected = True
                    refusal = await _QueueConnectionGuard._refusal(connection)
                    if refusal is None:
                        row = await (
                            await connection.execute(
                                _INSTALL_QUERY,
                                {"schema": self._schema, "role": self._queue_role},
                            )
                        ).fetchone()
                        facts = None if row is None else (row[0], row[1], row[2])
        except (psycopg.Error, TimeoutError, OSError) as error:
            failure = error
        if failure is not None:
            # Said outside the `except` block, with the class name only: libpq's text
            # can hold the user and the database name.
            doing = (
                "the job queue could not be checked"
                if connected
                else "cannot reach the database"
            )
            raise JobQueueUnavailable(
                f"{doing} at {self._where()} ({type(failure).__name__}). Run make up."
            )
        if refusal is not None:
            raise db.UnsafeDatabaseRole(refusal)
        if facts is None:
            raise JobQueueUnavailable(
                f"the job queue could not be checked at {self._where()}. Run make up."
            )
        role_exists, may_switch, installed = facts
        if not role_exists:
            raise JobQueueNotInstalled(
                f"the job queue role '{self._queue_role}' does not exist. "
                f"Apply the queue migrations ({_RUNBOOK})."
            )
        if not may_switch:
            raise JobQueueNotInstalled(
                f"the database login cannot switch to the job queue role "
                f"'{self._queue_role}'. Apply the queue migrations ({_RUNBOOK})."
            )
        if not installed:
            raise JobQueueNotInstalled(
                f"the job queue is not installed: the schema '{self._schema}' has no "
                f"procrastinate_jobs table. Apply the queue migrations ({_RUNBOOK})."
            )

    def _where(self) -> str:
        """`host:port` of the database, never the user or the password."""
        host = self._connect_args.get("host") or "localhost"
        port = self._connect_args.get("port") or 5432
        return f"{host}:{port}"

    async def close(self) -> None:
        connector, self._connector = self._connector, None
        if connector is not None:
            await connector.close_async()

    async def run_worker(
        self,
        handlers: Iterable[Binding[Any]],
        scope: BusinessScope,
        *,
        wait: bool,
        install_signal_handlers: bool = False,
        shutdown_timeout: float = SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS,
        on_ready: Callable[[], None] | None = None,
    ) -> None:
        """Run jobs for the given handlers; `wait=False` returns once drained.

        `scope` has no default: a worker that runs without a business scope would hand a
        handler no session. The process builds it with `business.open_business_scope`.

        Opens the pool if it is not open, and closes it again in that case.
        LISTEN/NOTIFY is used only when the worker stays alive (`wait=True`).

        - `install_signal_handlers`: Procrastinate's own SIGINT and SIGTERM handlers.
          The first signal stops fetching, waits for the running job up to
          `shutdown_timeout`, cancels it if it is still running (the job is retried or
          `aborted`, by its retry policy), unregisters the worker and returns. The
          process (T034) passes True; in-process tests keep False.
        - `shutdown_timeout`: that wait, in seconds. Procrastinate's default is
          "forever", so a value that is `None`, zero, negative or not finite raises
          `ValueError` before any connection.
        - `on_ready`: called once, on the event loop, when the worker runs with its
          signal handlers installed (a signal from then on is a graceful stop). The
          library registers the worker and prunes stalled ones first, two database
          round trips before that point. It fires on the library's `Starting worker`
          record (pinned 3.12), through `call_soon`, so it runs after the handlers are
          in; if that text ever changed, the process would never log `worker started`.
        - Concurrency is 1 (`WORKER_CONCURRENCY`).
        """
        if not (
            isinstance(shutdown_timeout, int | float)
            and 0 < shutdown_timeout < math.inf
        ):
            raise ValueError("shutdown_timeout must be a finite number of seconds > 0")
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
            ready = _CallOnStart(on_ready) if on_ready is not None else None
            if ready is not None:
                _WORKER_LOGGER.addFilter(ready)
            try:
                await app.run_worker_async(
                    wait=wait,
                    listen_notify=wait,
                    concurrency=WORKER_CONCURRENCY,
                    shutdown_graceful_timeout=float(shutdown_timeout),
                    install_signal_handlers=install_signal_handlers,
                )
            finally:
                if ready is not None:
                    _WORKER_LOGGER.removeFilter(ready)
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

    # Operations and test helper (not on the port) -----------------------------

    async def job_status(self, job_id: JobId) -> JobSnapshot:
        """The job's status. Operations and tests only: never put this behind a route
        (ids are sequential and there is no business filter), and the API process
        never opens the queue. A test fails if a module outside `aibos_api.core.jobs`
        imports this adapter or names this method. Raises `JobNotFound`."""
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


async def _check_business_name(
    session: AsyncSession, job: JobDefinition[Any], business_id: UUID
) -> None:
    """Refuse an enqueue whose transaction does not carry `business_id` as its job
    business.

    The function reads the business from that setting and trusts it only with this
    transaction's marker; this says so early and plainly, and catches a caller that set
    the business for one id and enqueued for another. No message holds an id.
    """
    raw = (await session.execute(_READ_BUSINESS)).scalar_one()
    if not raw:
        raise JobRejected(
            f"job {job.name!r}: no job business in this transaction "
            "(call apply_job_business first)"
        )
    if raw != str(business_id):
        raise JobRejected(
            f"job {job.name!r}: the transaction's job business is another business"
        )


_WORKER_LOGGER = logging.getLogger("procrastinate.worker.worker")


class _CallOnStart(logging.Filter):
    """Calls `callback` once, on the next loop iteration after the library logs that its
    worker is starting. That record is written in the same synchronous stretch that
    installs the signal handlers, so a `call_soon` runs after they are in."""

    def __init__(self, callback: Callable[[], None]) -> None:
        super().__init__()
        self._callback: Callable[[], None] | None = callback

    def filter(self, record: logging.LogRecord) -> bool:
        if self._callback is not None and record.getMessage().startswith(
            "Starting worker"
        ):
            callback, self._callback = self._callback, None
            asyncio.get_running_loop().call_soon(callback)
        return True


class _QueueConnectionGuard:
    """The pool's `configure` callback: check the login, then become `aibos_queue`.

    Runs on every new physical connection, the pool's and Procrastinate's LISTEN
    connection alike. It shares the API's query and decision (`db._ROLE_QUERY`,
    `db.bypass_refusal`) but not its event function: that one needs SQLAlchemy's
    greenlet adapter and cannot run on a raw psycopg connection.
    """

    def __init__(self, queue_role: str) -> None:
        self._queue_role = queue_role
        self.refusal: str | None = None
        self.refused = asyncio.Event()

    async def __call__(self, connection: psycopg.AsyncConnection[Any]) -> None:
        reason = await self._refusal(connection)
        if reason is not None:
            self.refusal = reason
            self.refused.set()
            with contextlib.suppress(Exception):
                await connection.close()
            raise db.UnsafeDatabaseRole(reason)
        await connection.execute(f'set role "{self._queue_role}"')
        # The pool throws away a connection that `configure` leaves in a transaction,
        # and a rolled-back role switch would be undone. On a LISTEN connection
        # (autocommit) this is a no-op.
        await connection.commit()

    @staticmethod
    async def _refusal(connection: psycopg.AsyncConnection[Any]) -> str | None:
        """Why this login must not be used, or None.

        The shared role query tests `current_user`, so a superuser login whose URL
        carries `options=-c role=aibos_api` would pass it, and a switch back to the
        session role would hand the superuser back. A login that is already running as
        another role is therefore refused first, here, before the shared decision.
        """
        who = await (
            await connection.execute("select session_user::text, current_user::text")
        ).fetchone()
        if who is None:
            return _CANNOT_CHECK_LOGIN
        if who[0] != who[1]:
            return (
                f"The database login '{who[0]}' is running as the role '{who[1]}' "
                "(a role option in DATABASE_URL?). The job queue refuses it: the "
                "check would test that role, not the login. Run make up."
            )
        row = await (await connection.execute(db._ROLE_QUERY)).fetchone()
        if row is None:
            return _CANNOT_CHECK_LOGIN
        return db.bypass_refusal(db.RoleFacts(*row))


async def _discard(connector: procrastinate.PsycopgConnector) -> None:
    """Stop a half-opened pool so no connection attempt is left running."""
    with contextlib.suppress(Exception):
        await connector.close_async()

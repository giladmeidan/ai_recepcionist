"""`ProcrastinateJobQueue`: the Procrastinate adapter for `JobQueuePort`.

ADR-016 chose the library and ADR-018 the roles and the enqueue function.

This is the only file in the repo that imports `procrastinate`.

Two sides, and an API process uses only the first:

- Enqueue: `enqueue(session, ...)` calls `<schema>.aibos_enqueue_v3` on the caller's
  session, inside a savepoint (`enqueue_once` calls `_v4`, which only a job may). The
  job joins the caller's transaction and no pool is opened. The adapter passes the
  definition's lane and priority and the place it works out (T379, ADR-047); the
  function checks them and writes the lock. The login role (`aibos_api`) has EXECUTE on
  the plain `SECURITY DEFINER` functions (v3, and v1 for processes that run older code)
  and nothing else in the queue schema; the function takes the business from
  the transaction's job business setting (`business.apply_job_business`), so the caller
  sets it first. The adapter checks that it names the same business as `business_id`
  before it calls the function.
- Worker: `open`/`close` own a small psycopg pool whose connections have the queue
  schema on their `search_path`. Every new connection (the pool's and Procrastinate's
  LISTEN connection) is checked with the API's bypass-role decision, then narrowed with
  a switch to `aibos_queue`, the one role with rights on the queue tables. `run_worker`
  runs one Procrastinate task per handler, as many jobs at once as the queue was built
  for (`jobs`), from one lane or from all (`lane`, T379, ADR-047). `preflight()` is the
  worker process's startup check (T034): it reaches the database, refuses a login that
  can bypass RLS and checks that the queue is installed, each with one plain message,
  before the pool opens.

The queue connection is cross-tenant by nature (it fetches every business's jobs), so
only a worker may open it. The worker builds it with `login="worker"`: the pool and the
LISTEN connection log in with `WORKER_DATABASE_URL` (`aibos_worker`, T043, ADR-044), the
one login that may switch to `aibos_queue`, and refuse a login that may become
`authenticated`. The API builds the same class to enqueue only (a user's own
transaction, `aibos_enqueue_v3`): it never opens the pool and holds no queue membership,
so code running as `aibos_api` can no longer switch to the queue role (ADR-018's
residual, closed).

T053: a failure while the worker runs (a side task that fails, a fetch that fails, a
login refused at its next new connection) ends `run_worker` with one of our own errors
instead of a library exception or a normal return. `LibraryRecordPolicy` is the worker
process's rule for the library's log records: an exception's class name, never its
text or traceback, and `task[id]` instead of a job's call arguments.
"""

import asyncio
import contextlib
import json
import logging
import math
import os
import re
import socket
import time
from collections import OrderedDict
from collections.abc import Callable, Coroutine, Iterable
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
    BUSINESS_ID_KEY,
    PAYLOAD_KEY,
    Binding,
    BusinessScope,
    JobDefinition,
    JobError,
    JobId,
    JobNotFound,
    JobQueueUnavailable,
    JobRejected,
    JobStatus,
    Lane,
    bindings_by_name,
    execute_job,
    place_of,
    should_retry,
    validate_enqueue,
    validate_once,
)
from aibos_api.core.settings import Settings

DEFAULT_SCHEMA = "procrastinate"
# A queue connection waits no longer than the engine's connections do to be served.
POOL_MIN_SIZE = 1
# The pool of a worker that runs one job at a time; one more for every two jobs more
# (T379), which each need a connection for a moment as they start and as they end.
POOL_MAX_SIZE = 3
# T066: a job is stalled when it is `doing` and its worker's last heartbeat is older
# than this (the library's default `stalled_worker_timeout`, and what the start-up prune
# uses), or its worker row is gone. The worker process sweeps at its start and every
# `STALLED_SWEEP_SECONDS`.
STALLED_WORKER_SECONDS = 30.0
STALLED_SWEEP_SECONDS = 60.0
# T379: a job whose run ended here this long ago and is still `doing` has lost the write
# of its end, and nothing else would ever free its place (`recover_stalled_jobs`).
UNWRITTEN_END_SECONDS = 30.0
# The queue the older enqueue functions (v1, v2) write to, and how many of its jobs one
# statement moves to their lanes.
_OLD_QUEUE = "default"
_MOVE_BATCH = 500
# A retry with no wait is stamped at this instant, which every database clock has
# passed (see `_RetryByDefinition`).
RETRY_AT_ONCE = datetime(1970, 1, 1, tzinfo=UTC)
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
# How long a stopping worker waits for a running job before it cancels it (the library
# default waits forever). Under the common 30 s termination grace of container hosts,
# so the worker records its jobs itself before a SIGKILL arrives (T034 O5).
SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS = 20.0
# The whole `preflight` (connect, two queries) is bounded: two connect timeouts and a
# little more, for a host name that resolves twice.
PREFLIGHT_TIMEOUT_SECONDS = 2 * CONNECT_TIMEOUT_SECONDS + 2
# After the bound, how long the check may take to end once its socket is shut.
_HANG_UP_SECONDS = 1.0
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


@dataclass(frozen=True)
class StalledSweep:
    """What one sweep did: the ids of the jobs it put back in the queue, the ids it left
    `failed` because the run that was lost was their last allowed one, and whether it
    did nothing because another worker was sweeping."""

    retried: tuple[int, ...] = ()
    failed: tuple[int, ...] = ()
    skipped: bool = False


def utc_now() -> datetime:
    """The default clock: an aware UTC datetime."""
    return datetime.now(UTC)


class _RetryByDefinition(procrastinate_retry.BaseRetryStrategy):
    """Retries up to the definition's `max_attempts` calls; never a permanent error."""

    def __init__(
        self, definition: JobDefinition[Any], clock: Callable[[], datetime]
    ) -> None:
        self._definition = definition
        self._clock = clock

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
        # The database fetches a job only when `scheduled_at <= now()` on ITS clock
        # (`procrastinate_fetch_job_v2`), and this process cannot read that clock: the
        # Docker VM's lags the laptop's after a sleep. A retry stamped by our clock
        # can land in the database's future, and a draining worker then ends its run
        # with the job left `todo` (T062, T049). So a retry with no wait is stamped
        # at a fixed past instant; Procrastinate's `RetryDecision` says a `retry_at`
        # in the past "may be retried immediately", and its SQL stores it verbatim.
        # The fetch orders by `priority, id`, not `scheduled_at`, so the 1970 stamp
        # moves no job ahead of another; a Procrastinate upgrade must re-check that.
        # Residual: a retry with a real wait is still stamped by this clock, so a skew
        # of `s` seconds lengthens or shortens that wait by `s` (a delay, never a
        # hang). Cosmetic: a retry with no wait logs a `scheduled` event dated
        # 1970-01-01 and leaves `scheduled_at` at that date. Nothing of ours acts on
        # either; operators see that `scheduled_at` through `job_status` and the
        # runbook's query, where 1970-01-01 means "retried at once".
        if wait == 0:
            retry_at = RETRY_AT_ONCE
        else:
            retry_at = self._clock() + timedelta(seconds=wait)
        return procrastinate_retry.RetryDecision(retry_at=retry_at)


class ProcrastinateJobQueue:
    def __init__(
        self,
        settings: Settings,
        definitions: Iterable[JobDefinition[Any]],
        *,
        schema: str = DEFAULT_SCHEMA,
        queue_role: str = QUEUE_ROLE,
        clock: Callable[[], datetime] = utc_now,
        login: db.Login = "api",
        lane: Lane | None = None,
        jobs: int = 1,
    ) -> None:
        """`lane` and `jobs` are the worker's: the queue it reads (None: every one) and
        how many jobs it runs at once. `definitions` are ALL the jobs there are,
        whatever the lane: any worker sweeps every lane's stalled jobs."""
        _check_schema(schema)
        _check_role(queue_role)
        if jobs < 1:
            raise ValueError("jobs must be at least 1")
        self._schema = schema
        # Stamps a retry that waits (tests move it; see `_RetryByDefinition`).
        self._clock = clock
        # The role the worker's connections switch to (tests use a throwaway one).
        self._queue_role = queue_role
        self._known = {d.name: d for d in definitions}
        self._turns_per_business = settings.worker_turns_per_business
        self._lane = lane
        self._jobs = jobs
        # The runs that ended in this process since the last sweep, by job id: which run
        # it was (the attempts before it) and when it ended, on this process's clock.
        self._ended: dict[int, tuple[int, float]] = {}
        # Held only here, and never in `repr`. The worker side (`open`, `preflight`)
        # uses the URL of `login`; with `login="worker"` and no `WORKER_DATABASE_URL`
        # this raises `WorkerDatabaseUrlMissing` (fixed text). The API's enqueue side
        # never opens it and never needs the worker's URL.
        self._connect_args = build_connect_kwargs(
            settings.worker_engine_url if login == "worker" else settings.engine_url,
            schema=schema,
        )
        # `schema` passed `_check_schema` above: a lower-case identifier, safe to quote.
        self._enqueue_sql = text(
            f'select "{schema}".aibos_enqueue_v3(:task_name, cast(:payload as jsonb), '
            ":lane, :priority, :place)"
        )
        self._enqueue_once_sql = text(
            f'select "{schema}".aibos_enqueue_v4(:task_name, cast(:payload as jsonb), '
            ":lane, :priority, :place, :lock, cast(:delay as double precision))"
        )
        # The worker side: a fresh connector (and so a fresh pool) on every `open`.
        self._connector: procrastinate.PsycopgConnector | None = None
        # The open pool's guard, kept so a refusal while running can be read (T053).
        self._guard: _QueueConnectionGuard | None = None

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
        job_id = await self._run_enqueue(
            session,
            job,
            business_id,
            self._enqueue_sql,
            self._arguments(job, stored),
        )
        assert job_id is not None  # the plain function never answers NULL
        return job_id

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
        return await self._run_enqueue(
            session,
            job,
            business_id,
            self._enqueue_once_sql,
            {
                **self._arguments(job, stored),
                "lock": queueing_lock,
                "delay": float(delay_seconds),
            },
        )

    def _arguments(
        self, job: JobDefinition[Any], stored: dict[str, Any]
    ) -> dict[str, Any]:
        """What both functions take: the job, and where its definition puts it."""
        payload = stored[PAYLOAD_KEY]
        return {
            "task_name": job.name,
            "payload": json.dumps(payload),
            "lane": job.lane.value,
            "priority": job.priority,
            "place": place_of(job, payload, self._turns_per_business),
        }

    async def _run_enqueue(
        self,
        session: AsyncSession,
        job: JobDefinition[Any],
        business_id: UUID,
        statement: Any,
        parameters: dict[str, Any],
    ) -> JobId | None:
        failure: DBAPIError | None = None
        job_id: int | None = None
        try:
            await _check_business_name(session, job, business_id)
            # A savepoint, so a refusal leaves the caller's transaction usable.
            async with session.begin_nested():
                result = await session.execute(statement, parameters)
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
        return None if job_id is None else JobId(job_id)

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
            max_size=POOL_MAX_SIZE + self._jobs // 2,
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
            self._guard = guard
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
        opened: list[psycopg.AsyncConnection[Any]] = []

        async def check() -> tuple[str | None, tuple[bool, bool, bool] | None]:
            async with await psycopg.AsyncConnection.connect(
                **self._connect_args, autocommit=True
            ) as connection:
                opened.append(connection)
                refusal = await _QueueConnectionGuard._refusal(connection)
                if refusal is not None:
                    return refusal, None
                row = await (
                    await connection.execute(
                        _INSTALL_QUERY,
                        {"schema": self._schema, "role": self._queue_role},
                    )
                ).fetchone()
                return None, None if row is None else (row[0], row[1], row[2])

        refusal: str | None = None
        facts: tuple[bool, bool, bool] | None = None
        failure: BaseException | None = None
        try:
            refusal, facts = await _within(check(), opened, PREFLIGHT_TIMEOUT_SECONDS)
        except (psycopg.Error, TimeoutError, OSError) as error:
            failure = error
        connected = bool(opened)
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
        """Run the lane's jobs, as many at once as the queue was built for, with the
        given handlers; `wait=False` returns once drained.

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
          round trips before that point. It fires on the library's start record, keyed
          on its documented `action` attribute (`start_worker`, pinned 3.12; T053), not
          on its text, through `call_soon`, so it runs after the handlers are in.
        - A drained run (`wait=False`) takes one job at a time, whatever `jobs` says:
          with more, the library stops at the first fetch that finds nothing, also when
          a job only waits for its place.
        - A failure while running ends the run (T053, D4): a side task that failed
          (the library then stops and returns normally) or an exception out of the
          library. It raises `JobQueueUnavailable`, naming `host:port`, the failing
          part and class names, never an exception's text.
        - A refused connection ends the run too: when the pool's guard refuses a new
          connection while the worker runs (the login gained a bypass), the library's
          run is cancelled, which is its own graceful stop (the running job is waited
          for up to the bound, then cancelled; the worker unregisters). Whenever the
          guard refused during the run, however the run ended, `db.UnsafeDatabaseRole`
          is raised, before any other failure.
        - A cancel from outside (a second Ctrl-C) is passed to the library's run,
          which still finishes its graceful stop, and then re-raised. A cancel or
          `KeyboardInterrupt` is never mapped.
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
            records = _WorkerRecords(on_ready)
            guard = self._guard
            _WORKER_LOGGER.addFilter(records)
            # No `queues` at all is the library's "every queue".
            only_lane: dict[str, Any] = (
                {} if self._lane is None else {"queues": [self._lane.value]}
            )
            try:
                failure = await _run_until_refused(
                    app.run_worker_async(
                        wait=wait,
                        listen_notify=wait,
                        **only_lane,
                        concurrency=self._jobs if wait else 1,
                        shutdown_graceful_timeout=float(shutdown_timeout),
                        install_signal_handlers=install_signal_handlers,
                    ),
                    guard,
                )
            finally:
                _WORKER_LOGGER.removeFilter(records)
            refused = guard is not None and guard.refusal is not None
            if refused or failure is not None or records.side_task is not None:
                # Raised outside any `except` block, so no library text is chained.
                raise self._run_failure(records.side_task, failure)
        finally:
            if owns_pool:
                await self.close()

    def _run_failure(
        self, side_task: tuple[str, str] | None, failure: Exception | None
    ) -> Exception:
        """What a failure while running is raised as (D4). Our own text only."""
        guard = self._guard
        if guard is not None and guard.refusal is not None:
            # The login became unsafe while running: say so, whatever failed after.
            return db.UnsafeDatabaseRole(guard.refusal)
        if side_task is not None:
            name, error = side_task
            part = f"its {name} side task"
        else:
            part, error = "its job queue connection", _class_names(failure)
        return JobQueueUnavailable(
            f"the worker stopped while running: {part} failed at {self._where()} "
            f"({error}). Run make up, then start the worker again."
        )

    def _open_connector(self) -> procrastinate.PsycopgConnector:
        if self._connector is None:
            raise JobQueueUnavailable("the job queue is not open")
        return self._connector

    def _register(
        self, app: procrastinate.App, binding: Binding[Any], scope: BusinessScope
    ) -> None:
        definition = binding.definition

        @app.task(
            name=definition.name,
            pass_context=True,
            retry=_RetryByDefinition(definition, self._clock),
        )
        async def run(context: procrastinate.JobContext, /, **stored: Any) -> None:
            job = context.job
            assert job.id is not None
            try:
                await execute_job(
                    binding,
                    scope,
                    stored,
                    job_id=JobId(job.id),
                    attempt=job.attempts + 1,
                )
            finally:
                # The library writes the job's end after this. Should that write fail,
                # the next sweep finds the job here (`_unwritten_ends`).
                self._ended[job.id] = (job.attempts, time.monotonic())

    async def recover_stalled_jobs(
        self,
        *,
        seconds_since_heartbeat: float = STALLED_WORKER_SECONDS,
        seconds_since_end: float = UNWRITTEN_END_SECONDS,
    ) -> StalledSweep:
        """T066: put back the jobs a worker left `doing` when it died (SIGKILL, a second
        SIGTERM, a host kill, a lost database): Procrastinate's own `get_stalled_jobs`
        and `retry_job`. A job whose lost run was its last allowed one
        (`attempts + 1 >= max_attempts`) is finished `failed` instead, so a job that
        keeps killing its worker cannot loop; a job of a name this process has no
        definition for is left alone.

        T379: also the jobs whose run ended in THIS process `seconds_since_end` ago and
        that are still `doing`, because the write of their end failed (a short database
        fault). Their worker is alive, so nothing else takes them, and their place would
        stay shut until a restart. They are treated the same way.

        ONE SWEEP AT A TIME: the sweep holds an advisory lock (per queue schema) on a
        connection of its own, and a worker that cannot take it returns at once with
        `skipped=True`, so two workers sweeping together run a job once. The jobs it
        retries have a fresh `scheduled_at` stamp (`RETRY_AT_ONCE`) and the library
        counts the lost run as an attempt. Delivery stays at-least-once: a handler may
        run twice for one job and is idempotent (ADR-016).

        Nothing of a job is logged here but its id."""
        connector = self._open_connector()
        manager = procrastinate.App(connector=connector).job_manager
        retried: list[int] = []
        failed: list[int] = []
        async with connector.pool.connection() as lock:
            row = await (
                await lock.execute(
                    "select pg_try_advisory_lock(hashtext('procrastinate.sweep'), "
                    "hashtext(%s))",
                    (self._schema,),
                )
            ).fetchone()
            if row is None or not row[0]:
                return StalledSweep(skipped=True)
            try:
                stalled = {
                    job.id: job
                    for job in [
                        *await manager.get_stalled_jobs(
                            seconds_since_heartbeat=seconds_since_heartbeat
                        ),
                        *await self._unwritten_ends(manager, seconds_since_end),
                    ]
                }
                for job in stalled.values():
                    assert job.id is not None
                    definition = self._known.get(job.task_name)
                    if definition is None:
                        continue
                    try:
                        if job.attempts + 1 >= definition.max_attempts:
                            await manager.finish_job_by_id_async(
                                job.id,
                                procrastinate.jobs.Status.FAILED,
                                delete_job=False,
                            )
                            failed.append(job.id)
                        else:
                            await manager.retry_job(job, retry_at=RETRY_AT_ONCE)
                            retried.append(job.id)
                    except procrastinate.exceptions.ConnectorException:
                        # The job is no longer `doing` (its worker came back and
                        # finished it, or a sweep outside this lock did): leave it.
                        continue
            finally:
                await lock.execute(
                    "select pg_advisory_unlock(hashtext('procrastinate.sweep'), "
                    "hashtext(%s))",
                    (self._schema,),
                )
        return StalledSweep(retried=tuple(retried), failed=tuple(failed))

    async def _unwritten_ends(
        self, manager: procrastinate.manager.JobManager, seconds: float
    ) -> list[procrastinate.jobs.Job]:
        """The jobs still `doing` whose run ended here at least `seconds` ago. A run is
        named by the attempts before it, which every end and every retry raises, so a
        job that started again, here or elsewhere, is not one of them. One of them stays
        in the list until a later sweep finds it ended, so a sweep that fails loses
        none."""
        now = time.monotonic()
        due = {
            job_id: attempts
            for job_id, (attempts, ended) in self._ended.items()
            if now - ended >= seconds
        }
        if not due:
            return []
        unwritten = {
            job.id: job
            for job in await manager.list_jobs_async(
                id=list(due), status=procrastinate.jobs.Status.DOING.value
            )
            if job.id is not None and due[job.id] == job.attempts
        }
        for job_id in due.keys() - unwritten.keys():
            if self._ended[job_id][0] == due[job_id]:  # not a later run's entry
                del self._ended[job_id]
        return list(unwritten.values())

    async def move_old_jobs(self) -> int:
        """T379 (ADR-047): give the jobs that older code queued (v1 and v2 write to the
        queue `default`, which no lane reads) the lane, priority and lock a new job of
        their kind gets. Returns how many were moved.

        Only the waiting jobs of this worker's own lane: a job of another lane is that
        lane's, a name this process does not know stays where it is, and one that an
        older worker runs is finished by it (or swept, and then moved). A row that is no
        valid job moves without a lock, and fails when it runs, as it always did.
        Nothing tells a worker of a moved job: it is fetched by the library's next look,
        within its 5 s. Two workers may move at once: each takes the rows the other has
        not locked."""
        mine = {
            name: definition
            for name, definition in self._known.items()
            if self._lane in (None, definition.lane)
        }
        moved = 0
        while True:
            async with self._open_connector().pool.connection() as connection:
                rows = await (
                    await connection.execute(
                        "select id, task_name, args from procrastinate_jobs "
                        "where queue_name = %s and status = 'todo' "
                        "and task_name = any(%s) "
                        "order by id limit %s for update skip locked",
                        (_OLD_QUEUE, list(mine), _MOVE_BATCH),
                    )
                ).fetchall()
                async with connection.cursor() as cursor:
                    await cursor.executemany(
                        "update procrastinate_jobs set queue_name = %s, "
                        "priority = %s, lock = %s, lock_mode = 'mutex' where id = %s",
                        [
                            (
                                mine[name].lane.value,
                                mine[name].priority,
                                self._lock_of(mine[name], args),
                                job_id,
                            )
                            for job_id, name, args in rows
                        ],
                    )
            moved += len(rows)
            if len(rows) < _MOVE_BATCH:
                return moved

    def _lock_of(self, job: JobDefinition[Any], args: Any) -> str | None:
        """The lock `aibos_enqueue_v3` and `_v4` write for this job; None for stored
        arguments that are not a valid job's."""
        try:
            business = UUID(args[BUSINESS_ID_KEY])
            place = place_of(job, args[PAYLOAD_KEY], self._turns_per_business)
        except (KeyError, TypeError, ValueError, AttributeError):
            return None
        return f"{business}:{job.lane.value}:{place}"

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


async def _run_until_refused(
    run: Coroutine[Any, Any, None], guard: "_QueueConnectionGuard | None"
) -> Exception | None:
    """Run the library's worker until it returns, or until the guard refuses a new
    connection; returns the library's exception, if any (T053, S1).

    On a refusal the run is cancelled: `Worker.run` answers a cancel with its graceful
    stop (it waits for the running job up to the bound, cancels it, unregisters) and
    then re-raises it, so the run ends cancelled and the caller reports the refusal. A
    cancel of this task from outside is passed on the same way, then re-raised.
    """
    runner = asyncio.ensure_future(run)
    refused = asyncio.ensure_future(guard.refused.wait()) if guard else None
    try:
        try:
            await asyncio.wait(
                {runner} if refused is None else {runner, refused},
                return_when=asyncio.FIRST_COMPLETED,
            )
        except asyncio.CancelledError:
            runner.cancel()
            await asyncio.wait({runner})
            raise
        if not runner.done():
            runner.cancel()
            await asyncio.wait({runner})
    finally:
        if refused is not None:
            refused.cancel()
            await asyncio.gather(refused, return_exceptions=True)
    if runner.cancelled():
        return None
    error = runner.exception()
    if error is None or isinstance(error, Exception):
        return error
    raise error


async def _within[T](
    work: Coroutine[Any, Any, T],
    opened: list[psycopg.AsyncConnection[Any]],
    seconds: float,
) -> T:
    """Run `work`, the preflight check; `TimeoutError` after `seconds` (T053).

    At the bound the check's connection is hung up (its socket shut), not its query
    cancelled. psycopg answers a cancel during a query by sending the server a cancel
    request and waiting up to 5 s more for the query to end, with a WARNING line; 10 s
    and two lines when the cancel request stalls too. A shut socket ends psycopg's wait
    at once with an `OperationalError`, which is dropped: the bound is the failure. A
    check still connecting (no query in flight) is cancelled. A cancel from outside (a
    Ctrl-C) stops the check the same way, then is re-raised.
    """
    task = asyncio.ensure_future(work)
    try:
        done, _ = await asyncio.wait({task}, timeout=seconds)
    except asyncio.CancelledError:
        await _stop_check(task, opened)
        raise
    if not done:
        await _stop_check(task, opened)
        raise TimeoutError
    return task.result()


async def _stop_check(
    task: "asyncio.Future[Any]", opened: list[psycopg.AsyncConnection[Any]]
) -> None:
    if opened:
        _hang_up(opened[0])
        await asyncio.wait({task}, timeout=_HANG_UP_SECONDS)
    if not task.done():
        task.cancel()
    await asyncio.gather(task, return_exceptions=True)


def _hang_up(connection: psycopg.AsyncConnection[Any]) -> None:
    """Shut the connection's socket (on a duplicate of its descriptor, so the
    descriptor psycopg holds stays valid until psycopg closes it)."""
    with contextlib.suppress(Exception):
        duplicate = os.dup(connection.pgconn.socket)
        with socket.socket(fileno=duplicate) as sock:
            sock.shutdown(socket.SHUT_RDWR)


# The library's side-task names are fixed words; anything else is not echoed.
_SIDE_TASK_NAME = re.compile(r"[a-z_]{1,40}")


def _class_names(error: BaseException | None) -> str:
    """`Outer from Cause`: the class names of an error and its direct cause."""
    if error is None:
        return "unknown error"
    name = type(error).__name__
    if error.__cause__ is not None:
        name += f" from {type(error.__cause__).__name__}"
    return name


class _WorkerRecords(logging.Filter):
    """Reads the library's worker records by their documented `action` attribute
    (Procrastinate's logging docs: "You can match on this"; pinned 3.12).

    - `start_worker`: calls `on_ready` once, on the next loop iteration. That record is
      written in the same synchronous stretch that installs the signal handlers, so a
      `call_soon` runs after they are in.
    - `side_task_failed`: keeps the first one's task name and exception class names
      (`_class_names`; the library then stops the worker and returns normally, which
      would read as a clean stop). Never the exception's text.
    """

    def __init__(self, on_ready: Callable[[], None] | None) -> None:
        super().__init__()
        self._on_ready = on_ready
        self.side_task: tuple[str, str] | None = None

    def filter(self, record: logging.LogRecord) -> bool:
        action = getattr(record, "action", None)
        if action == "start_worker" and self._on_ready is not None:
            callback, self._on_ready = self._on_ready, None
            asyncio.get_running_loop().call_soon(callback)
        elif action == "side_task_failed" and self.side_task is None:
            name = getattr(record, "task_name", None)
            if not (isinstance(name, str) and _SIDE_TASK_NAME.fullmatch(name)):
                name = "unnamed"
            error = record.exc_info[1] if record.exc_info else None
            self.side_task = (name, _class_names(error))
        return True


# How many job call strings the policy remembers, to clean a later record of the same
# job that does not carry the `job` extra (the library's "Waiting for job to finish").
_CALL_STRINGS_KEPT = 256
# An exception text shorter than this is not replaced in a message: "1" or "x" would
# also match ids, durations and words (T053 fix pass, Code 1).
_SHORTEST_TEXT_REPLACED = 6
# How deep the policy looks into container arguments for exceptions.
_ARGUMENT_DEPTH = 4


class LibraryRecordPolicy(logging.Filter):
    """The worker process's rule for log records (T034 S4, T053 D5 and fix pass).

    Every record, our own `aibos_*` ones included: `exc_info`, `exc_text` and
    `stack_info` are dropped, and the exception's class name goes into
    `fields["error"]` (other fields are kept). Our own messages are otherwise unchanged:
    they hold fixed text or a class name already.

    Every other record (Procrastinate, psycopg, `psycopg.pool`, asyncio), in this order:

    1. A job's call string (`task[id](key=value, ...)`, the payload included), learned
       from the library's `job` extra, becomes `task[id]` in this and every later
       record. Call strings go first, so an exception whose text is one of the job's
       arguments cannot break the match.
    2. Every exception the record carries (`exc_info`, the message itself, the
       arguments and what they contain, an exception group's members, and the causes
       and contexts of all of them) becomes its class name: in the arguments directly,
       and as `str(exc)` or `repr(exc)` in the formatted message. A text shorter than
       `_SHORTEST_TEXT_REPLACED` is left alone (it would also match ids and numbers).
       An exception's text can hold a URL, a login or customer text.

    The message is then frozen (`msg` set, `args` empty). Installed on the root
    handlers by `install_library_record_policy` (the worker process only, O9).
    Residual: an exception's text that a library has cut or rewritten before logging
    it, and the reprs of a failed callback's arguments in asyncio's
    `Exception in callback` line, are not recognised.
    """

    def __init__(self) -> None:
        super().__init__()
        self._calls: OrderedDict[str, str] = OrderedDict()

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name.startswith("aibos_"):
            _drop_traceback(record, None)
            return True
        errors = _carried_exceptions(record)
        if isinstance(record.msg, BaseException):
            record.msg = type(record.msg).__name__
        record.args = _without_exceptions(record.args)
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - a bad format string: keep the bare text
            message = str(record.msg)
        self._learn(getattr(record, "job", None))
        for call, short in sorted(
            self._calls.items(), key=lambda item: len(item[0]), reverse=True
        ):
            message = message.replace(call, short)
        for error in errors:
            name = type(error).__name__
            for text_ in (repr(error), str(error)):
                if len(text_) >= _SHORTEST_TEXT_REPLACED and text_ != name:
                    message = message.replace(text_, name)
        _drop_traceback(record, errors[0] if errors else None)
        record.msg, record.args = message, ()
        return True

    def _learn(self, job: object) -> None:
        if not isinstance(job, dict):
            return
        call, name, job_id = job.get("call_string"), job.get("task_name"), job.get("id")
        if isinstance(call, str) and isinstance(name, str):
            self._calls[call] = f"{name}[{job_id}]"
            self._calls.move_to_end(call)
            while len(self._calls) > _CALL_STRINGS_KEPT:
                self._calls.popitem(last=False)


def _drop_traceback(record: logging.LogRecord, fallback: BaseException | None) -> None:
    """Drop `exc_info`, `exc_text` and `stack_info`; put the class name of the
    record's exception (or of `fallback`) into `fields["error"]`."""
    kind: type[BaseException] | None = None
    if record.exc_info and record.exc_info[0] is not None:
        kind = record.exc_info[0]
    elif fallback is not None:
        kind = type(fallback)
    if kind is not None:
        fields = getattr(record, "fields", None)
        kept = dict(fields) if isinstance(fields, dict) else {}
        record.fields = {**kept, "error": kind.__name__}
    record.exc_info, record.exc_text, record.stack_info = None, None, None


def _exceptions_in(value: object, depth: int = 0) -> list[BaseException]:
    """The exceptions in an argument: itself, or inside a list, tuple, set or dict."""
    if isinstance(value, BaseException):
        return [value]
    if depth >= _ARGUMENT_DEPTH:
        return []
    if isinstance(value, dict):
        items: Iterable[object] = [*value.keys(), *value.values()]
    elif isinstance(value, list | tuple | set | frozenset):
        items = value
    else:
        return []
    return [error for item in items for error in _exceptions_in(item, depth + 1)]


def _carried_exceptions(record: logging.LogRecord) -> list[BaseException]:
    """The exceptions a record carries (`exc_info`, the message, the arguments and
    their contents), with group members, causes and contexts."""
    found: list[BaseException] = []
    pending: list[BaseException] = []
    if record.exc_info and isinstance(record.exc_info[1], BaseException):
        pending.append(record.exc_info[1])
    if isinstance(record.msg, BaseException):
        pending.append(record.msg)
    pending += _exceptions_in(record.args)
    while pending:
        error = pending.pop()
        if any(error is seen for seen in found):
            continue
        found.append(error)
        pending += [e for e in (error.__cause__, error.__context__) if e is not None]
        if isinstance(error, BaseExceptionGroup):
            pending += list(error.exceptions)
    # Longest text first, so an exception whose text holds another's is replaced whole.
    return sorted(found, key=lambda e: len(repr(e)), reverse=True)


def _without_exceptions(args: Any) -> Any:
    """The record's arguments with each exception replaced by its class name."""
    if isinstance(args, dict):
        return {
            key: type(value).__name__ if isinstance(value, BaseException) else value
            for key, value in args.items()
        }
    if isinstance(args, tuple):
        return tuple(
            type(value).__name__ if isinstance(value, BaseException) else value
            for value in args
        )
    return args


def install_library_record_policy() -> None:
    """Put one `LibraryRecordPolicy` on the root's JSON handler (`configure_logging`'s,
    marked `_aibos_json`), the worker process's only output. Not on any other handler:
    the policy changes the record itself, so on a handler another program added (a
    test runner's capture) it would change what that program sees. The worker process
    calls it after `configure_logging`; calling it again adds nothing."""
    for handler in logging.getLogger().handlers:
        if not getattr(handler, "_aibos_json", False):
            continue
        if not any(isinstance(f, LibraryRecordPolicy) for f in handler.filters):
            handler.addFilter(LibraryRecordPolicy())


class _QueueConnectionGuard:
    """The pool's `configure` callback: check the login, then become `aibos_queue`.

    Runs on every new physical connection, the pool's and Procrastinate's LISTEN
    connection alike. It shares the API's queries and decisions (`db._ROLE_QUERY`,
    `db.bypass_refusal`, and for the worker's login `db._WORKER_SWITCH_QUERY`: a login
    that can become `authenticated` is refused, T043) but not its event function: that
    one needs SQLAlchemy's greenlet adapter and cannot run on a raw psycopg connection.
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
                "(a role option in the login's URL?). The job queue refuses it: the "
                "check would test that role, not the login. Run make up."
            )
        row = await (await connection.execute(db._ROLE_QUERY)).fetchone()
        if row is None:
            return _CANNOT_CHECK_LOGIN
        reason = db.bypass_refusal(db.RoleFacts(*row))
        if reason is not None:
            return reason
        # T043 (ADR-044 decision 4): the queue pool is the worker's, and the worker's
        # login must not be able to become `authenticated` (the API's login can).
        switch = await (await connection.execute(db._WORKER_SWITCH_QUERY)).fetchone()
        if switch is None:
            return _CANNOT_CHECK_LOGIN
        return db.worker_switch_refusal(who[0], switch[0])


async def _discard(connector: procrastinate.PsycopgConnector) -> None:
    """Stop a half-opened pool so no connection attempt is left running."""
    with contextlib.suppress(Exception):
        await connector.close_async()

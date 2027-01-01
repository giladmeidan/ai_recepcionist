"""The job's business: the setting an enqueue or a handler runs for.

`apply_job_business` is the one place that sets it. One statement, every value a bound
parameter or a database function, every setting transaction-local (`true`), so nothing
reaches the next transaction on a pooled connection (ADR-017 Decision 2, ADR-018).

The queue's enqueue functions (`procrastinate.aibos_enqueue_v3`, `_v4` and the two older
ones) take no `business_id` argument. They read the business from
`aibos.job_business_id`, a setting of its own that is not one of the JWT claim settings
that identity owns (owner decision 2026-11-28), so a caller cannot name a business in an
argument and no token claim can reach it. Any role can set a custom setting, so the
value is trusted only together with a marker set in the same statement:
`aibos.job_xact` is this transaction's id (`pg_current_xact_id()`), and each function
refuses a business whose marker is not the id of the transaction it runs in. A value
left on a pooled connection at session level, by someone who forgot this helper later,
carries an older id (or none) and is refused.

`apply_job_business` never changes the role. An API enqueue transaction runs it as
`aibos_api`, and a role switch there would give API code tenant reach with no user.

THE JOB PRINCIPAL (T047, ADR-020; ADR-017 Decision 8). `business_scope` is the
business scope a real worker runs every handler in (ADR-018 Decision 9). It switches
the handler's transaction to the NOLOGIN job role (`aibos_job`) with
`set_config('role', ..., true)`, after `apply_job_business` and before the handler: the
worker login's own attributes never apply to tenant rows, and Row-Level Security lets
the role see a row only when the row's business is the job's business, set in the same
transaction with that transaction's marker (`private.job_business_id()`). The switch is
transaction-local, so the next transaction on the pooled connection runs as the login
again, with no business and no marker. There is no scope without the role: `job_role`
is a required argument, so no handler transaction runs as the login (T076).

Any role can set the business and marker settings, and a role reset (`SET LOCAL ROLE
NONE`) is open to every user, so a handler can change them inside its own transaction.
Code cannot fence that in process. The scope instead looks again, after the handler
returns and before it commits: the role must still be the job role, and the business and
the marker still the scope's own, or the attempt is rolled back and failed without a
retry (`JobPrincipalChanged`). **What this catches, and what it does not.** It reads the
final state only. A handler that leaves its role, business or marker changed is caught.
A handler that changes them, acts, and puts them back is NOT: the writes it made while
switched commit with the job, including an enqueue for another business and, once a
later task grants the job role a write, that write. Its reads while switched are
likewise unseen. That is a recorded residual of the same class as ADR-018 Decision 5
and ADR-017's. Since T043 the worker has a login of its own, so the API login can no
longer switch role at all; what remains is the worker login's trust boundary (code on it
can name another business mid-transaction; ADR-044 decision 6 accepts it), and a test
pins it so the claim cannot drift.

The session a handler is given refuses `commit`, `rollback`, `close`, `reset` and its
connection's commit and rollback (`HandlerSessionMisuse`): the methods are overridden,
and an engine-level guard refuses the transaction-control statements (`COMMIT`, `END`,
`ABORT`, `ROLLBACK`, `PREPARE TRANSACTION`, ...) and any commit or rollback of the
connection while a handler runs. The scope also compares the transaction id at the start
and at the end and fails the attempt if it moved, so a route the guard misses (a
statement it cannot read, built inside a function) is at least noticed; the work it
committed stays committed. Like the static walker, this guards against mistakes, not
against a handler that is determined to reach around it.

`open_business_scope` builds the scope on an engine of its own and disposes that engine:
the one call the worker process makes (T034).
"""

import re
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any
from uuid import UUID

from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError, InvalidRequestError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from aibos_api.core import db
from aibos_api.core.jobs.port import BusinessScope, JobError, PermanentJobError
from aibos_api.core.settings import Settings

_IN_FAILED_TRANSACTION = "25P02"  # SQLSTATE in_failed_sql_transaction

BUSINESS_SETTING = "aibos.job_business_id"
XACT_SETTING = "aibos.job_xact"
# The job principal's name (migration `job_role`). The worker passes it; a test passes a
# throwaway name.
JOB_ROLE = "aibos_job"
_IDENTIFIER = re.compile(r"[a-z_][a-z0-9_]{0,62}")

_SAME_ROLE = text("select current_user = session_user")
_PROBE = text("select 1")
# The role switch: transaction-local (`true`), the name a bound parameter.
_SWITCH_ROLE = text("select set_config('role', :role, true)")
_XACT = text("select pg_current_xact_id()::pg_catalog.text")
# `conn.info` belongs to the DBAPI connection: the scope sets this key while a handler
# runs on it, and the engine-level guards below refuse transaction control then.
_HANDLER_RUNNING = "aibos_handler_running"
# A statement (or the start of any statement of a multi-statement string) that ends the
# transaction. `ROLLBACK TO SAVEPOINT` is a savepoint and stays allowed.
_TRANSACTION_CONTROL = re.compile(
    r"(?:^|;)\s*(?:commit|end|abort|prepare\s+transaction"
    r"|rollback(?!\s+(?:work\s+|transaction\s+)?to\b))\b",
    re.IGNORECASE,
)
# After the handler: still the job role, still the scope's business, still this
# transaction's marker. `is not distinct from` so an unset setting is a mismatch, not
# an unknown.
_STILL_THE_JOB = text(
    "select current_user::pg_catalog.text is not distinct from "
    "cast(:role as pg_catalog.text), "
    f"pg_catalog.current_setting('{BUSINESS_SETTING}', true) is not distinct from "
    "cast(:business as pg_catalog.text), "
    f"pg_catalog.current_setting('{XACT_SETTING}', true) is not distinct from "
    "pg_catalog.pg_current_xact_id()::pg_catalog.text"
)
_SET_JOB_BUSINESS = text(
    f"select set_config('{BUSINESS_SETTING}', :business, true), "
    f"set_config('{XACT_SETTING}', pg_current_xact_id()::text, true)"
)


class JobTransactionAborted(JobError):
    """The handler returned, but a database error it caught aborted the transaction.

    Committing would have been answered with a silent ROLLBACK: the attempt's writes
    lost and the job marked done. The scope raises this instead, so the attempt is
    rolled back and the job is retried or failed by its policy. The message holds no
    URL or value.
    """


class JobPrincipalChanged(PermanentJobError):
    """The handler changed its role, its business or its marker inside its own
    transaction (a `set local role`, a new `aibos.job_business_id`, a cleared marker).

    Raised after the handler returned and before the commit, so the attempt is rolled
    back and the job fails without a retry: a handler that does this is wrong, and
    running it again would not make it right. The message holds no role, business or
    value.
    """


class HandlerSessionMisuse(PermanentJobError):
    """A handler called `commit`, `rollback` or `close` on the session it was given.

    The scope owns the transaction: a commit inside would split the handler's work from
    the job's business and its marker, and a rollback or close would end it under the
    scope. Raised before any SQL is sent; the job fails without a retry.
    """


class UnsafeJobConnection(JobError):
    """The pooled connection is not running as its login (a handler switched role).

    The connection is discarded (never returned to the pool) and the attempt is retried
    on a new one. The message holds no role name, URL or password.
    """


def job_business_text(business_id: UUID) -> str:
    """The setting's value for `business_id`. Refuses anything that is not a `UUID`."""
    if not isinstance(business_id, UUID):
        # No value in the message: it could be anything the caller passed.
        raise TypeError("business_id must be a UUID")
    return str(business_id)


async def apply_job_business(session: AsyncSession, business_id: UUID) -> None:
    """Make the open transaction carry `business_id` as the job's business.

    Call it as the first statement of a transaction that enqueues (`business_scope` does
    it for a handler). Raises `TypeError` before any SQL when `business_id` is not a
    `UUID`.
    """
    await session.execute(
        _SET_JOB_BUSINESS, {"business": job_business_text(business_id)}
    )


async def _refuse_a_switched_role(session: AsyncSession) -> None:
    """Refuse a connection that runs as another role than its login, and drop it.

    A role switch is session-level: committing it would carry it into every
    later job on this backend, as a role the engine's login check never saw. The check
    is the scope's first statement. The connection is invalidated, so the pool discards
    it when the session closes.
    """
    same = (await session.execute(_SAME_ROLE)).scalar_one()
    if same:
        return
    connection = await session.connection()
    await connection.invalidate()
    raise UnsafeJobConnection(
        "the job's database connection is running as a role other than its login; "
        "it was discarded"
    )


async def _refuse_an_aborted_transaction(session: AsyncSession) -> None:
    """Raise `JobTransactionAborted` when the handler left the transaction aborted."""
    failure: DBAPIError | None = None
    try:
        await session.execute(_PROBE)
    except DBAPIError as error:
        if getattr(error.orig, "sqlstate", None) != _IN_FAILED_TRANSACTION:
            raise  # a dropped connection or the like: the ordinary, retried failure
        failure = error
    if failure is not None:
        # Said outside the `except` block so no driver text is chained to it.
        raise JobTransactionAborted(
            "the handler returned, but its transaction had been aborted by a database "
            "error it caught (use a savepoint, `session.begin_nested()`); the attempt "
            "was rolled back"
        )


def _misuse(what: str) -> HandlerSessionMisuse:
    return HandlerSessionMisuse(
        f"a handler must not {what}: the scope commits or rolls back the attempt's one "
        "transaction (use `begin_nested()` for a savepoint)"
    )


def _handler_is_running_on(conn: Any) -> bool:
    try:
        return bool(conn.info.get(_HANDLER_RUNNING))
    except InvalidRequestError:
        # An invalidated connection has no `info` until it is rolled back: the scope
        # discarded it (`UnsafeJobConnection`), so no handler runs on it.
        return False


def _guard_statement(
    conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: Any
) -> None:
    """`before_cursor_execute`: while a handler runs on this connection, refuse a
    statement that ends the transaction."""
    if _handler_is_running_on(conn) and _TRANSACTION_CONTROL.search(statement):
        raise _misuse("end the transaction with a statement")


def _guard_commit(conn: Any) -> None:
    """`commit` and `rollback` connection events (a `get_transaction().commit()`, the
    connection's own commit): refused while a handler runs."""
    if _handler_is_running_on(conn):
        raise _misuse("commit or roll back its connection")


def _install_guards(engine: AsyncEngine) -> None:
    """Once per engine (a scope may be built several times on one)."""
    target = engine.sync_engine
    for name, listener in (
        ("before_cursor_execute", _guard_statement),
        ("commit", _guard_commit),
        ("rollback", _guard_commit),
    ):
        if not event.contains(target, name, listener):
            event.listen(target, name, listener)


class _HandlerSession(AsyncSession):
    """The session a handler is given: `commit`, `rollback`, `close` and `reset` raise
    `HandlerSessionMisuse` (no SQL is sent) until the scope lifts the guard to end the
    transaction itself. Savepoints (`begin_nested`) work as usual."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._handler_is_running = True

    def release_to_the_scope(self) -> None:
        self._handler_is_running = False

    def _refuse(self, name: str) -> None:
        if self._handler_is_running:
            raise _misuse(f"call {name}() on its session")

    async def reset(self) -> None:
        self._refuse("reset")
        await super().reset()

    async def commit(self) -> None:
        self._refuse("commit")
        await super().commit()

    async def rollback(self) -> None:
        self._refuse("rollback")
        await super().rollback()

    async def close(self) -> None:
        self._refuse("close")
        await super().close()


async def _refuse_a_moved_transaction(session: AsyncSession, started: object) -> None:
    """Raise `HandlerSessionMisuse` when the handler's transaction is not the one the
    scope began: something committed or rolled it back, by a route the guards missed."""
    if (await session.execute(_XACT)).scalar_one() != started:
        raise _misuse("end the attempt's transaction")


async def _refuse_a_changed_principal(
    session: AsyncSession, job_role: str, business_id: UUID
) -> None:
    """Raise `JobPrincipalChanged` unless the transaction is still the job's: the job
    role, the scope's business, this transaction's marker."""
    row = (
        await session.execute(
            _STILL_THE_JOB,
            {"role": job_role, "business": job_business_text(business_id)},
        )
    ).one()
    if not all(row):
        raise JobPrincipalChanged(
            "the handler changed its database role, the job's business or its marker "
            "inside its transaction; the attempt was rolled back"
        )


class JobScope:
    """The scope `business_scope` returns: called with a business it opens the attempt's
    transaction; `side` opens another one on a connection of its own (ADR-026 decision
    2). Both are the same thing, so a side transaction has the role, the business, the
    marker, the guards and the end check of the attempt's own and commits when its block
    ends."""

    def __init__(
        self,
        open_transaction: Callable[[UUID], AbstractAsyncContextManager[AsyncSession]],
    ) -> None:
        self._open = open_transaction

    def __call__(self, business_id: UUID) -> AbstractAsyncContextManager[AsyncSession]:
        return self._open(business_id)

    def side(self, business_id: UUID) -> AbstractAsyncContextManager[AsyncSession]:
        return self._open(business_id)


def business_scope(engine: AsyncEngine, *, job_role: str) -> JobScope:
    """The business scope for a worker: one transaction per handler call, on `engine`.

    Per call it opens a session and, in the session's one transaction: checks that the
    connection still runs as its login (`UnsafeJobConnection` otherwise: a previous
    handler switched role, and the connection is discarded), runs `apply_job_business`,
    switches the transaction to `job_role` (`set_config('role', ..., true)`), and yields
    the session. When the handler returns it checks that the transaction was not aborted
    (`JobTransactionAborted`: a handler that caught a database error without a
    savepoint would otherwise be committed as a silent ROLLBACK, its writes lost and the
    job marked done) and that the transaction is still the job's
    (`JobPrincipalChanged`), then commits. When the
    handler raises, it rolls back (`db.session_scope`). The handler's work and the job's
    business marker therefore live and end in the same transaction, and nothing of the
    job's business, nor its role, reaches the next transaction on the pooled connection.

    `job_role` is required and has no default (T076): there is no scope whose handler
    runs as the login. The worker passes `JOB_ROLE` (through `open_business_scope`); a
    test passes its throwaway name. A `job_role` that is not a plain lower-case
    identifier (`None` included) is a `ValueError`, before any connection.

    A handler must not commit, roll back, close or reset the session it is given, nor
    end its transaction by any statement (`HandlerSessionMisuse`, and the attempt fails
    if the transaction id moved), must not switch its role, and must use a savepoint
    (`begin_nested`) around a statement whose failure it wants to survive.

    Refuses an engine that does not carry the worker guard (`db.create_engine(settings,
    login="worker")` adds it, T043 step 5): a login that could bypass Row-Level
    Security, or become `authenticated` (the API's login), must never serve a job. An
    engine on the API login is refused the same way. Raises `ValueError` here, before
    any connection or SQL (the check runs at construction only).
    Pass the engine itself, not an `execution_options` copy of it. The caller owns the
    engine (and disposes it).
    """
    if not isinstance(job_role, str) or not _IDENTIFIER.fullmatch(job_role):
        raise ValueError("job_role must be a plain lower-case identifier")
    if not event.contains(engine.sync_engine, "connect", db.refuse_bypass_or_user_role):
        raise ValueError(
            "the business scope needs an engine from db.create_engine(settings, "
            'login="worker"), which refuses a database login that can bypass '
            "Row-Level Security or become the API's role (an engine on the API login "
            "cannot run a job)"
        )
    _install_guards(engine)
    factory: db.SessionFactory = async_sessionmaker(
        engine, class_=_HandlerSession, expire_on_commit=False
    )

    @asynccontextmanager
    async def scope(business_id: UUID) -> AsyncIterator[AsyncSession]:
        async with db.session_scope(factory) as session:
            guarded = session
            assert isinstance(guarded, _HandlerSession)
            info: dict[str, Any] | None = None
            try:
                await _refuse_a_switched_role(session)
                await apply_job_business(session, business_id)
                await session.execute(_SWITCH_ROLE, {"role": job_role})
                started = (await session.execute(_XACT)).scalar_one()
                sync_connection = (await session.connection()).sync_connection
                assert sync_connection is not None
                info = sync_connection.info
                info[_HANDLER_RUNNING] = True
                yield session
                info.pop(_HANDLER_RUNNING, None)
                await _refuse_an_aborted_transaction(session)
                await _refuse_a_moved_transaction(session, started)
                await _refuse_a_changed_principal(session, job_role, business_id)
            finally:
                # Whatever happened, the scope ends the transaction now (commit, or
                # rollback and close): its own calls are not the handler's.
                if info is not None:
                    info.pop(_HANDLER_RUNNING, None)
                guarded.release_to_the_scope()

    return JobScope(scope)


@asynccontextmanager
async def open_business_scope(
    settings: Settings, *, job_role: str = JOB_ROLE, connections: int | None = None
) -> AsyncIterator[BusinessScope]:
    """The business scope on an engine this function makes and disposes (T034).

    The worker process's one door to the database: `db.create_engine(settings,
    login="worker")` (the engine on `WORKER_DATABASE_URL`, T043, that refuses a login
    which can bypass RLS or become `authenticated`, and raises
    `WorkerDatabaseUrlMissing` without one), `business_scope` on that very
    engine, and `engine.dispose()` on the way out, after a normal exit or an exception.
    Both properties hold by construction: the engine is never an `execution_options`
    copy (that would drop the bypass guard, T033 O4), and it is never left undisposed.
    Raises `ValueError`, after disposing the engine, if the engine has no bypass guard.
    Every handler runs as `job_role` (`aibos_job`; a test child passes a throwaway
    name). `connections` is the most the engine may open (`db.create_engine`).

    Only the worker process calls this (`aibos_workers.worker`); a test fails on any
    other caller, so a handler or a route cannot open a scope of its own.
    """
    engine = db.create_engine(settings, login="worker", connections=connections)
    try:
        yield business_scope(engine, job_role=job_role)
    finally:
        await engine.dispose()

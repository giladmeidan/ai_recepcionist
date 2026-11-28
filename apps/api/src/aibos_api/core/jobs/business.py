"""The job's business: the setting an enqueue or a handler runs for.

`apply_job_business` is the one place that sets it. One statement, every value a bound
parameter or a database function, every setting transaction-local (`true`), so nothing
reaches the next transaction on a pooled connection (ADR-017 Decision 2, ADR-018).

The queue's `procrastinate.aibos_enqueue_v1` takes no `business_id` argument. It reads
the business from `aibos.job_business_id`, a setting of its own that is not one of the
JWT claim settings that identity owns (owner decision 2026-11-28), so a caller cannot
name a business in an argument and no token claim can reach it. Any role can set a
custom setting, so the value is trusted only together with a marker set in the same
statement:
`aibos.job_xact` is this transaction's id (`pg_current_xact_id()`), and the function
refuses a business whose marker is not the id of the transaction it runs in. A value
left on a pooled connection at session level, by someone who forgot this helper later,
carries an older id (or none) and is refused.

The role is not changed (it stays `aibos_api`). A job therefore carries its business
but not a tenant principal: the handler's session has no privilege on any tenant table
and fails closed with `permission denied` (ADR-017 Decision 3). A principal for jobs is
ADR-017 Decision 8, designed by the first job that reads tenant data.

`business_scope` is the business scope a real worker runs every handler in
(ADR-018 Decision 9). `open_business_scope` builds it on an engine of its own and
disposes that engine: the one call the worker process makes (T034).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from aibos_api.core import db
from aibos_api.core.jobs.port import BusinessScope, JobError
from aibos_api.core.settings import Settings

_IN_FAILED_TRANSACTION = "25P02"  # SQLSTATE in_failed_sql_transaction

BUSINESS_SETTING = "aibos.job_business_id"
XACT_SETTING = "aibos.job_xact"

_SAME_ROLE = text("select current_user = session_user")
_PROBE = text("select 1")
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


def business_scope(engine: AsyncEngine) -> BusinessScope:
    """The business scope for a worker: one transaction per handler call, on `engine`.

    Per call it opens a session and, in the session's one transaction: checks that the
    connection still runs as its login (`UnsafeJobConnection` otherwise: a previous
    handler switched role, and the connection is discarded), runs `apply_job_business`,
    and yields the session. When the handler returns it checks that the transaction was
    not aborted (`JobTransactionAborted`: a handler that caught a database error without
    a savepoint would otherwise be committed as a silent ROLLBACK, its writes lost and
    the job marked done), then commits. When the handler raises, it rolls back
    (`db.session_scope`). The handler's work and the job's business marker therefore
    live and end in the same transaction, and nothing of the job's business reaches the
    next transaction on the pooled connection.

    A handler must not commit, roll back, close or switch the role of the session it is
    given, and must use a savepoint (`begin_nested`) around a statement whose failure it
    wants to survive.

    Refuses an engine that does not carry the bypass guard (`db.create_engine` adds it):
    a login that could bypass Row-Level Security must never serve a job. Raises
    `ValueError` here, before any connection (the check runs at construction only).
    Pass the engine itself, not an `execution_options` copy of it. The caller owns the
    engine (and disposes it).
    """
    if not event.contains(engine.sync_engine, "connect", db.refuse_bypass_role):
        raise ValueError(
            "the business scope needs an engine from db.create_engine, which refuses "
            "a database login that can bypass Row-Level Security"
        )
    factory = db.create_session_factory(engine)

    @asynccontextmanager
    async def scope(business_id: UUID) -> AsyncIterator[AsyncSession]:
        async with db.session_scope(factory) as session:
            await _refuse_a_switched_role(session)
            await apply_job_business(session, business_id)
            yield session
            await _refuse_an_aborted_transaction(session)

    return scope


@asynccontextmanager
async def open_business_scope(settings: Settings) -> AsyncIterator[BusinessScope]:
    """The business scope on an engine this function makes and disposes (T034).

    The worker process's one door to the database: `db.create_engine(settings)` (the
    engine that refuses a login which can bypass RLS), `business_scope` on that very
    engine, and `engine.dispose()` on the way out, after a normal exit or an exception.
    Both properties hold by construction: the engine is never an `execution_options`
    copy (that would drop the bypass guard, T033 O4), and it is never left undisposed.
    Raises `ValueError`, after disposing the engine, if the engine has no bypass guard.

    Only the worker process calls this (`aibos_workers.worker`); a test fails on any
    other caller, so a handler or a route cannot open a scope of its own.
    """
    engine = db.create_engine(settings)
    try:
        yield business_scope(engine)
    finally:
        await engine.dispose()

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

`business_scope(engine)` is the business scope a real worker runs every handler in
(ADR-018 Decision 9).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from aibos_api.core import db
from aibos_api.core.jobs.port import BusinessScope

BUSINESS_SETTING = "aibos.job_business_id"
XACT_SETTING = "aibos.job_xact"

_SET_JOB_BUSINESS = text(
    f"select set_config('{BUSINESS_SETTING}', :business, true), "
    f"set_config('{XACT_SETTING}', pg_current_xact_id()::text, true)"
)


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


def business_scope(engine: AsyncEngine) -> BusinessScope:
    """The business scope for a worker: one transaction per handler call, on `engine`.

    Per call it opens a session, runs `apply_job_business` as the first statement of the
    session's one transaction, yields that session, commits when the handler returns and
    rolls back when it raises (`db.session_scope`). The handler's work and the job's
    business marker therefore live and end in the same transaction, and nothing of the
    job's business reaches the next transaction on the pooled connection.

    A handler must not commit, roll back or close the session it is given.

    Refuses an engine that does not carry the bypass guard (`db.create_engine` adds it):
    a login that could bypass Row-Level Security must never serve a job. Raises
    `ValueError` here, before any connection. The caller owns the engine (and disposes
    it).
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
            await apply_job_business(session, business_id)
            yield session

    return scope

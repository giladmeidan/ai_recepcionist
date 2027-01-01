"""Enqueue from a user's transaction (ADR-018 decision 8, decided by T206; ADR-026).

A user route runs as `authenticated`, which has nothing in the queue's schema. The plain
enqueue the queue gives the API's login (`aibos_enqueue_v3`) is executable by that login
and the job role only. So for the ONE enqueue the transaction-local role goes back to
the session user (the login, `aibos_api`) and, as soon as the enqueue is done, to
`authenticated` again. Nothing
else runs in between: no user statement, no policy-bound read. The role is
transaction-local (never a session-level setting), so the next transaction on a pooled
connection starts as the login's own default either way.

The caller has checked the role (`require_role`) before it calls this. The job's
business
is the one the caller names, set in the same transaction with its marker
(`business.apply_job_business`); the queue function refuses any other.

Rejected: EXECUTE for `authenticated` with a membership check inside the function (it
changes a pinned function and opens the queue's schema to every signed-in user).
"""

from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.jobs.business import apply_job_business
from aibos_api.core.jobs.port import JobDefinition, JobId, JobQueuePort

_TO_LOGIN = text("select set_config('role', session_user, true)")
_TO_USER = text("select set_config('role', 'authenticated', true)")


async def enqueue_from_user_transaction[P: BaseModel](
    queue: JobQueuePort,
    session: AsyncSession,
    job: JobDefinition[P],
    *,
    business_id: UUID,
    payload: P,
) -> JobId:
    """Queue `job` for `business_id` in the user's own transaction (it exists if the
    transaction commits and not if it rolls back). Raises what `enqueue` raises
    (`JobRejected`, `UnknownJob`, `JobQueueUnavailable`); the role is `authenticated`
    again when it does, wherever the transaction is still usable."""
    await session.execute(_TO_LOGIN)
    try:
        await apply_job_business(session, business_id)
        job_id = await queue.enqueue(
            session, job, business_id=business_id, payload=payload
        )
    except BaseException:
        # A refusal inside the queue's savepoint leaves the transaction alive: put the
        # role back so a caller that handles the error never runs as the login. If the
        # transaction is aborted this cannot run, and nothing else can either.
        try:
            await session.execute(_TO_USER)
        except DBAPIError:
            pass
        raise
    await session.execute(_TO_USER)
    return job_id

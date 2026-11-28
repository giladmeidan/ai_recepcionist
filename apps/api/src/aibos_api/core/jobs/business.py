"""The job's business: the setting an enqueue (later a handler) runs for.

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

The role is not changed (it stays `aibos_api`).
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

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

    Call it as the first statement of a transaction that enqueues (or, from T033, runs a
    handler). Raises `TypeError` before any SQL when `business_id` is not a `UUID`.
    """
    await session.execute(
        _SET_JOB_BUSINESS, {"business": job_business_text(business_id)}
    )

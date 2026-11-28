"""Job claims: the business an enqueue (later a handler) runs for, as settings.

`apply_job_claims` is the one place that sets them. It is the job-side twin of
`identity._auth_context.apply_user_context`: one statement, every value a bound
parameter, every setting transaction-local (`true`), so nothing reaches the next
transaction on a pooled connection (ADR-017 Decision 2, ADR-018).

The queue's `procrastinate.aibos_enqueue_v1` reads `business_id` from
`request.jwt.claims`, so a caller cannot name a business in an argument: server code
sets the claims first. The role is not changed (it stays `aibos_api`); only the claims
are set, and the legacy single-claim settings that the Supabase helpers read first are
blanked, so a stale session-level value cannot win over the context.

The shape is `{"business_id": "<uuid>"}`. `business_id` is not in identity's
`CLAIM_ALLOWLIST`, so a token can never put one into the claims (a test keeps it so).
"""

import json
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

CLAIMS_SETTING = "request.jwt.claims"
BUSINESS_ID_CLAIM = "business_id"

_SET_JOB_CLAIMS = text(
    "select set_config('request.jwt.claims', :claims, true), "
    "set_config('request.jwt.claim.sub', '', true), "
    "set_config('request.jwt.claim', '', true), "
    "set_config('request.jwt.claim.role', '', true), "
    "set_config('request.jwt.claim.email', '', true)"
)


def job_claims_json(business_id: UUID) -> str:
    """The claims text for `business_id`. Refuses anything that is not a `UUID`."""
    if not isinstance(business_id, UUID):
        # No value in the message: it could be anything the caller passed.
        raise TypeError("business_id must be a UUID")
    return json.dumps({BUSINESS_ID_CLAIM: str(business_id)})


async def apply_job_claims(session: AsyncSession, business_id: UUID) -> None:
    """Make the open transaction carry `business_id` as its job claims.

    Call it as the first statement of a transaction that enqueues (or, from T033, runs a
    handler). Raises `TypeError` before any SQL when `business_id` is not a `UUID`.
    """
    claims = job_claims_json(business_id)
    await session.execute(_SET_JOB_CLAIMS, {"claims": claims})

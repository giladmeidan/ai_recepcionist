"""The private setter: the caller's identity, as transaction-local Postgres settings.

Only `service.user_session_scope` calls this, as the first statement of a transaction.
One statement, one round trip, every value a bound parameter (never string-formatted
SQL). All three settings are transaction-local (`true`), so they end with the
transaction and cannot reach the next one on the same pooled connection:

- `role` becomes `authenticated`: the non-bypass role the API login role may switch to.
- `request.jwt.claims` is the JSON that the Supabase helpers (`auth.uid()`,
  `auth.jwt()`) read.
- `request.jwt.claim.sub` is the legacy single claim. `auth.uid()` reads it first, so it
  is set to the same value and nothing depends on that order.
"""

import json
from typing import TYPE_CHECKING

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from aibos_api.modules.identity.service import UserContext

_SET_CONTEXT = text(
    "select set_config('role', 'authenticated', true), "
    "set_config('request.jwt.claims', :claims, true), "
    "set_config('request.jwt.claim.sub', :sub, true)"
)


async def apply_user_context(session: AsyncSession, context: "UserContext") -> None:
    """Make the open transaction run as `authenticated` with this user's claims."""
    sub = str(context.user_id)
    # `sub` and `role` always win over whatever the extra claims say.
    claims = {**context.claims, "sub": sub, "role": "authenticated"}
    await session.execute(
        _SET_CONTEXT,
        {"claims": json.dumps(claims, ensure_ascii=False), "sub": sub},
    )

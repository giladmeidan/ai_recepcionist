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
- The other legacy settings that the helpers read first (`request.jwt.claim`, `.role`,
  `.email`) are blanked, so a stale session-level value on a pooled connection can never
  win over the context: this statement alone decides what every `auth.*` helper returns.
- `statement_timeout` is `USER_STATEMENT_TIMEOUT`: a statement that runs longer is
  cancelled (SQLSTATE 57014), so no user request can hold a connection indefinitely.
"""

import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from aibos_api.modules.identity.service import UserContext

# The statement timeout of a user transaction: the value Supabase gives `authenticated`
# as a role setting, which does not apply after the switch to that role (T006). A
# statement that hits it is a 57014 `QueryCanceled`, which `is_database_unavailable`
# answers with a 503. It is enforced by the server, so it is the backstop: the client's
# own transaction deadline (`service.USER_TRANSACTION_DEADLINE_SECONDS`, 4 s) is shorter
# and ends the wait on a network that went silent, which this cannot.
USER_STATEMENT_TIMEOUT = "8s"

_SET_CONTEXT = text(
    "select set_config('role', 'authenticated', true), "
    "set_config('request.jwt.claims', :claims, true), "
    "set_config('request.jwt.claim.sub', :sub, true), "
    "set_config('request.jwt.claim', '', true), "
    "set_config('request.jwt.claim.role', '', true), "
    "set_config('request.jwt.claim.email', '', true), "
    "set_config('statement_timeout', :timeout, true)"
)


def to_json(value: Any) -> str:
    """JSON text for the claims; `UserContext` holds them in read-only containers."""

    def plain(item: Any) -> Any:
        if isinstance(item, Mapping):
            return dict(item)
        raise TypeError(f"not JSON serialisable: {type(item).__name__}")

    return json.dumps(value, ensure_ascii=False, allow_nan=False, default=plain)


async def apply_user_context(session: AsyncSession, context: "UserContext") -> None:
    """Make the open transaction run as `authenticated` with this user's claims."""
    sub = str(context.user_id)
    # `sub` and `role` always win over whatever the extra claims say.
    claims = {**context.claims, "sub": sub, "role": "authenticated"}
    await session.execute(
        _SET_CONTEXT,
        {"claims": to_json(claims), "sub": sub, "timeout": USER_STATEMENT_TIMEOUT},
    )

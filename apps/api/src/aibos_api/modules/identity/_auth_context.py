"""The private setter: the caller's identity, as transaction-local Postgres settings.

Only `service.user_session_scope` calls this, as the first statement of a transaction.
One statement, one round trip, every value a bound parameter (never string-formatted
SQL). Every setting is transaction-local (`true`), so it ends with the transaction and
cannot reach the next one on the same pooled connection:

- `role` becomes `authenticated`: the non-bypass role the API login role may switch to.
- `request.jwt.claims` is the JSON that the Supabase helpers (`auth.uid()`,
  `auth.jwt()`) read.
- `request.jwt.claim.sub` is the legacy single claim. `auth.uid()` reads it first, so it
  is set to the same value and nothing depends on that order.
- The other legacy settings that the helpers read first (`request.jwt.claim`, `.role`,
  `.email`) are blanked, so a stale session-level value on a pooled connection can never
  win over the context: this statement alone decides what every `auth.*` helper returns.
- `statement_timeout` is `USER_STATEMENT_TIMEOUT`: a statement that runs longer is
  cancelled by the server (SQLSTATE 57014), before the client's own deadline.
- `idle_in_transaction_session_timeout` is `USER_IDLE_IN_TRANSACTION_TIMEOUT`: a backend
  whose client gave up while the transaction was live is ended by the server, which
  releases its locks (T068).
"""

import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from aibos_api.modules.identity.service import UserContext

# The two server-side bounds of a user transaction (T068). The client's own deadline,
# `service.USER_TRANSACTION_DEADLINE_SECONDS` (4 s, plus at most two 0.25 s gaps), ends
# the client's wait on anything, including a network that went silent; these two bound
# what the server does, which the client deadline cannot.
#
# The statement timeout is shorter than the deadline, so a single slow statement on a
# healthy network ends on the server with 57014 (a 503 through
# `is_database_unavailable`): the client rolls back and the connection goes back to the
# pool. Were it longer, the deadline would cancel the statement first, which costs a
# cancel connection, a discarded pooled connection and a fresh connect per request
# (T036 security S5). It also ends an orphaned backend's statement, and the abort that
# follows releases its locks. Supabase's own role setting for `authenticated` (8 s) does
# not apply after the role switch (T006), so this is the only value in force.
USER_STATEMENT_TIMEOUT = "3s"
# The idle-in-transaction timeout is longer than the client's whole bound (4.5 s from
# the scope opening, and the context statement is the first statement), so it never
# ends a live request's transaction; only a backend whose client is gone stays idle
# this long. The server then ends the session and its locks are released. Limit: a
# transaction-local setting reverts when a statement error aborts the transaction, so
# a backend left in an aborted transaction is not ended by this. It holds no lock there
# (the abort released them), only a connection slot until server-side TCP keepalive
# notices (follow-up row T090). An error inside a savepoint (`begin_nested`, as the job
# queue's `enqueue` uses) aborts only the savepoint: the outer transaction stays live
# with its locks and this setting, so the server ends that backend after this timeout
# too, which holds a lock up to the statement timeout plus this one (8 s).
USER_IDLE_IN_TRANSACTION_TIMEOUT = "5s"

_SET_CONTEXT = text(
    "select set_config('role', 'authenticated', true), "
    "set_config('request.jwt.claims', :claims, true), "
    "set_config('request.jwt.claim.sub', :sub, true), "
    "set_config('request.jwt.claim', '', true), "
    "set_config('request.jwt.claim.role', '', true), "
    "set_config('request.jwt.claim.email', '', true), "
    "set_config('statement_timeout', :timeout, true), "
    "set_config('idle_in_transaction_session_timeout', :idle_timeout, true)"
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
        {
            "claims": to_json(claims),
            "sub": sub,
            "timeout": USER_STATEMENT_TIMEOUT,
            "idle_timeout": USER_IDLE_IN_TRANSACTION_TIMEOUT,
        },
    )

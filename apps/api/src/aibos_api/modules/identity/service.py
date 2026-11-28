"""identity's database surface: who is calling, and a session that runs as them.

`user_session_scope` is the only way user data is read or written. It opens one
transaction with `core.db.session_scope` and applies the caller's context as the
first statement, before the session is handed out, so no caller can hold a user
session without it. With no context the API's login role has no privilege on a
tenant table, so a path that forgets this fails with "permission denied" and never
bypasses Row-Level Security (ADR-017). Verifying the JWT and building the
`UserContext` is T007's job.
"""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from types import MappingProxyType
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.db import SessionFactory, session_scope
from aibos_api.modules.identity._auth_context import apply_user_context, to_json

# A verified Supabase JWT's own claims are about 1 to 2 KB. Anything near this cap is
# not a token, and it would be copied into every statement of the transaction.
MAX_CLAIMS_BYTES = 8 * 1024


def _read_only(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _read_only(item) for key, item in value.items()})
    if isinstance(value, list | tuple):
        return tuple(_read_only(item) for item in value)
    return value


class UserContext(BaseModel):
    """The verified caller. `user_id` is the JWT `sub`; `claims` are the other verified
    claims. `sub` and `role` in `claims` are ignored: the database always sees the
    `user_id` and the role `authenticated`. Built when the request is authenticated, so
    a bad user id or claims that are not JSON (or over 8 KB) fail here, before any
    connection is used. The claims are deeply read-only: mappings become read-only views
    and lists become tuples."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=False)

    user_id: UUID
    claims: Mapping[str, Any] = Field(default_factory=dict)

    @field_validator("claims")
    @classmethod
    def _json_small_read_only(cls, claims: Mapping[str, Any]) -> Mapping[str, Any]:
        try:
            encoded = to_json(claims)
        except (TypeError, ValueError):
            raise ValueError("claims must be JSON values (no NaN)") from None
        if len(encoded.encode()) > MAX_CLAIMS_BYTES:
            raise ValueError(f"claims are larger than {MAX_CLAIMS_BYTES} bytes")
        return _read_only(claims)  # type: ignore[no-any-return]


@asynccontextmanager
async def user_session_scope(
    factory: SessionFactory, context: UserContext
) -> AsyncIterator[AsyncSession]:
    """One transaction that runs as `context.user_id` (RLS applies), committed on a
    normal exit and rolled back on an exception. Do not commit or roll back inside."""
    async with session_scope(factory) as session:
        await apply_user_context(session, context)
        yield session

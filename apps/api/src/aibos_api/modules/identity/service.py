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
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.db import SessionFactory, session_scope
from aibos_api.modules.identity._auth_context import apply_user_context


class UserContext(BaseModel):
    """The verified caller. `user_id` is the JWT `sub`; `claims` are the other verified
    claims. `sub` and `role` in `claims` are ignored: the database always sees the
    `user_id` and the role `authenticated`. Built when the request is authenticated, so
    a bad user id fails before any connection is used."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=False)

    user_id: UUID
    claims: Mapping[str, Any] = Field(default_factory=dict)


@asynccontextmanager
async def user_session_scope(
    factory: SessionFactory, context: UserContext
) -> AsyncIterator[AsyncSession]:
    """One transaction that runs as `context.user_id` (RLS applies), committed on a
    normal exit and rolled back on an exception. Do not commit or roll back inside."""
    async with session_scope(factory) as session:
        await apply_user_context(session, context)
        yield session

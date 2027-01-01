"""The per-account rate limits as route dependencies (T051).

Each depends on `get_current_user`, so a request with no valid token is a 401 and never
counts (nothing is limited before sign-in), and each is declared on the ROUTE
(`dependencies=[...]`), which FastAPI solves before the handler's own parameters: the
user transaction (`UserSessionDep`) is not opened for a refused request, and nothing is
written. The key is the verified user id. The count is a short transaction of the user's
own, over before `UserSessionDep` opens, so a request never holds two connections; a
count that cannot be read is a 503. Counters: `core.rate_limit`.
"""

from typing import Annotated

from fastapi import Depends, Request

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.rate_limit import Allowance, RequestLimits
from aibos_api.modules.identity.service import (
    UserContext,
    UserScope,
    UserScopeDep,
    get_current_user,
)


async def _take(
    limits: RequestLimits,
    allowance: Allowance,
    scope: UserScope,
    user: UserContext,
    what: str,
) -> None:
    retry_after = await limits.take(scope, user.user_id, allowance)
    if retry_after:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            429,
            f"Too many {what}; try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )


async def brain_write_limit(
    request: Request,
    user: Annotated[UserContext, Depends(get_current_user)],
    scope: UserScopeDep,
) -> None:
    """Every change to the Brain: a save, an entry, an undo, a decision."""
    limits: RequestLimits = request.app.state.limits
    await _take(limits, limits.brain_writes, scope, user, "changes to the Brain")


async def diary_write_limit(
    request: Request,
    user: Annotated[UserContext, Depends(get_current_user)],
    scope: UserScopeDep,
) -> None:
    """Every change to our own diary (T347): a counter of its own, so a busy desk does
    not use up the Brain's."""
    limits: RequestLimits = request.app.state.limits
    await _take(limits, limits.diary_writes, scope, user, "changes to the diary")


async def take_draft_start(
    request: Request, scope: UserScope, user: UserContext
) -> None:
    """A start of a chat on the draft (T368). The receptionist's dependency calls it,
    not the route: only the body says that the draft is asked for."""
    limits: RequestLimits = request.app.state.limits
    await _take(limits, limits.draft_starts, scope, user, "chats on the draft")


async def publish_limit(
    request: Request,
    user: Annotated[UserContext, Depends(get_current_user)],
    scope: UserScopeDep,
) -> None:
    """Publish and rollback: one counter."""
    limits: RequestLimits = request.app.state.limits
    await _take(limits, limits.publishes, scope, user, "publishes and rollbacks")

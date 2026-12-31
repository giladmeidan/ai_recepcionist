"""The per-account rate limits as route dependencies (T051).

Each depends on `get_current_user`, so a request with no valid token is a 401 and never
counts (nothing is limited before sign-in), and each is declared on the ROUTE
(`dependencies=[...]`), which FastAPI solves before the handler's own parameters: the
user transaction (`UserSessionDep`) is not opened for a refused request, and nothing is
written. The key is the verified user id. Counters: `core.rate_limit`.
"""

from typing import Annotated

from fastapi import Depends, Request

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.rate_limit import RequestLimits, SlidingWindow
from aibos_api.modules.identity.service import UserContext, get_current_user


def _take(window: SlidingWindow, user: UserContext, what: str) -> None:
    retry_after = window.take(str(user.user_id))
    if retry_after is not None:
        raise AppError(
            ErrorCode.RATE_LIMITED,
            429,
            f"Too many {what}; try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )


async def brain_write_limit(
    request: Request, user: Annotated[UserContext, Depends(get_current_user)]
) -> None:
    """Every change to the Brain: a save, an entry, an undo, a decision."""
    limits: RequestLimits = request.app.state.limits
    _take(limits.brain_writes, user, "changes to the Brain")


async def diary_write_limit(
    request: Request, user: Annotated[UserContext, Depends(get_current_user)]
) -> None:
    """Every change to our own diary (T347): a counter of its own, so a busy desk does
    not use up the Brain's."""
    limits: RequestLimits = request.app.state.limits
    _take(limits.diary_writes, user, "changes to the diary")


async def publish_limit(
    request: Request, user: Annotated[UserContext, Depends(get_current_user)]
) -> None:
    """Publish and rollback: one counter."""
    limits: RequestLimits = request.app.state.limits
    _take(limits.publishes, user, "publishes and rollbacks")

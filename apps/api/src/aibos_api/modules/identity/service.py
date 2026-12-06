"""identity's database surface: who is calling, and a session that runs as them.

`user_session_scope` is the only way user data is read or written. It opens one
transaction with `core.db.session_scope` and applies the caller's context as the
first statement, before the session is handed out, so no caller can hold a user
session without it. With no context the API's login role has no privilege on a
tenant table, so a path that forgets this fails with "permission denied" and never
bypasses Row-Level Security (ADR-017).

A route that needs a signed-in user takes `UserSessionDep`: it checks the bearer token
(`get_current_user`, the only place a `UserContext` is built from a request) and only
then opens `user_session_scope` for that user. A refused token costs no database
connection. Never take `SessionDep` in a user route.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.db import (
    SessionFactory,
    TransactionDeadlineExceeded,
    UnsafeDatabaseRole,
    is_database_unavailable,
    session_scope,
    transaction_deadline,
)
from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.settings import Settings
from aibos_api.modules.identity._auth_context import apply_user_context, to_json
from aibos_api.modules.identity._jwt import (
    JwksKeySource,
    KeysUnavailable,
    TokenInvalid,
    TokenVerifier,
)

_log = logging.getLogger("aibos_api.identity")
# The whole token check, including a fetch of the keys, ends inside this, so a caller
# gets an answer within 5 s even when Auth stalls. The fetch itself times out sooner.
VERIFY_DEADLINE_SECONDS = 4.0
# The whole user transaction (waiting for a pooled connection, connecting, the context
# statement, the route's statements, the commit) ends inside this, plus
# `core.db.DEADLINE_CLEANUP_SECONDS`, so a database that goes silent answers 503 within
# 5 s like `/health`. It starts after the token check, which has its own bound above.
# The server-side bounds sit on either side of it (`_auth_context`, T068): the statement
# timeout (3 s) is shorter, so a single slow statement ends on the server and the
# connection is kept; the idle-in-transaction timeout (5 s) is longer, so it ends only a
# backend whose client gave up. A statement timeout cannot end a client's wait on a
# network that stopped answering; this deadline does.
USER_TRANSACTION_DEADLINE_SECONDS = 4.0
_UNAUTHENTICATED = "Authentication is required."
_bearer = HTTPBearer(auto_error=False, bearerFormat="JWT")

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
    normal exit and rolled back on an exception. Do not commit or roll back inside.

    The whole transaction, from opening the session to the commit or the rollback, ends
    within `USER_TRANSACTION_DEADLINE_SECONDS` (plus at most two short gaps, see
    `core.db.transaction_deadline`) or raises `core.db.TransactionDeadlineExceeded`.
    What happens to the connection depends on where the deadline lands:
    - inside a driver wait (a statement, the pre-ping, the commit): SQLAlchemy treats
      the cancellation as a disconnect and invalidates the connection, so it is never
      checked back in;
    - in a wait that is not the database, on a healthy network: the transaction is
      rolled back and the same connection goes back to the pool. That is safe because
      the role, the claims and both server-side timeouts are transaction-local, so the
      rollback clears them (a test pins it). Limits:
    - the deadline crosses the `yield`, so the scope must be entered and exited in one
      task (FastAPI does this for `UserSessionDep`; another caller that does not gets
      undefined behaviour);
    - a body that does long work that is not the database is cut at the deadline too:
      long work goes to the job queue, handlers stay fast;
    - a deadline that falls during the commit means the outcome is unknown, not that
      nothing happened.
    """
    async with (
        transaction_deadline(USER_TRANSACTION_DEADLINE_SECONDS),
        session_scope(factory) as session,
    ):
        await apply_user_context(session, context)
        yield session


def create_token_verifier(settings: Settings) -> TokenVerifier:
    """The token check for `settings`: the real keys of Supabase Auth. Fetches nothing
    until the first token arrives, so the app starts while Auth is down."""
    return TokenVerifier(
        issuer=settings.supabase_issuer,
        keys=JwksKeySource(settings.supabase_jwks_url),
    )


def _unauthenticated() -> AppError:
    return AppError(
        ErrorCode.UNAUTHENTICATED,
        401,
        _UNAUTHENTICATED,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> UserContext:
    """Check `Authorization: Bearer <token>` completely and return the caller.

    Every refusal is the same 401 with the same message. A token that cannot be checked
    because the keys cannot be fetched is a 503, so a web app does not sign anyone out
    because Auth is down. Only the failure's class name is logged, never the token.
    """
    # Two `Authorization` headers are ambiguous (a proxy and this app could read
    # different ones), so they are refused.
    if credentials is None or len(request.headers.getlist("authorization")) > 1:
        raise _unauthenticated()
    verifier: TokenVerifier = request.app.state.token_verifier
    try:
        # The check may fetch keys over the network (blocking), so it runs in a thread.
        verified = await asyncio.wait_for(
            asyncio.to_thread(verifier.verify, credentials.credentials),
            VERIFY_DEADLINE_SECONDS,
        )
    except TokenInvalid as exc:
        _log.warning("access token rejected", extra={"fields": {"error": exc.reason}})
        raise _unauthenticated() from None
    except (KeysUnavailable, TimeoutError) as exc:
        _log.warning(
            "token keys unavailable", extra={"fields": {"error": type(exc).__name__}}
        )
        raise AppError(
            ErrorCode.AUTH_UNAVAILABLE, 503, "Sign-in is temporarily unavailable."
        ) from None
    try:
        return UserContext(user_id=verified.user_id, claims=verified.claims)
    except ValidationError:  # claims too large or not JSON: not a token we serve
        _log.warning("access token rejected", extra={"fields": {"error": "BadClaims"}})
        raise _unauthenticated() from None


async def get_user_session(
    request: Request, user: Annotated[UserContext, Depends(get_current_user)]
) -> AsyncIterator[AsyncSession]:
    """The dependency behind `UserSessionDep`: `user_session_scope` for the caller.

    A database that cannot be used is a 503 `database_unavailable`, wherever it shows:
    opening the scope (pool, connect, the role check, the context statement), a
    statement the route runs, or the commit on exit, and a transaction that outlasts its
    deadline (`TransactionDeadlineExceeded`: a database that went silent). Which
    failures count is `core.db.is_database_unavailable`; anything else is raised
    unchanged, so a bug or a `permission denied` (ADR-017's fail-closed signal) stays a
    500. `user_session_scope` maps nothing: other callers get the raw exception,
    including `TransactionDeadlineExceeded`.
    """
    factory: SessionFactory = request.app.state.session_factory
    try:
        async with user_session_scope(factory, user) as session:
            yield session
    except Exception as exc:
        if not is_database_unavailable(exc):
            raise
        # The class names only: the driver's text names the host and the user.
        if isinstance(exc, UnsafeDatabaseRole):
            # Invariant 3: the answer is the same 503, but this is not an outage.
            _log.error(
                "database login can bypass RLS; connection refused",
                extra={"fields": {"error": type(exc).__name__}},
            )
        else:
            fields: dict[str, Any] = {"error": type(exc).__name__}
            if isinstance(exc, DBAPIError):
                fields["driver_error"] = type(exc.orig).__name__
            if isinstance(exc, TransactionDeadlineExceeded):
                # 1: the first interruption was enough; more: a wait did not let go.
                fields["interruptions"] = exc.interruptions
            _log.warning("database unavailable", extra={"fields": fields})
        raise AppError(
            ErrorCode.DATABASE_UNAVAILABLE, 503, "The database is unavailable."
        ) from None


@dataclass(frozen=True)
class UserToken:
    """The access token of the caller, AFTER it was verified (T206). Its one use is to
    be
    handed to a service that checks the user itself, as Storage does with the policies
    on
    `storage.objects`, instead of a key of the stack. It never appears in a `repr`, a
    log
    or an error."""

    value: str = field(repr=False)


async def get_user_token(
    _user: Annotated[UserContext, Depends(get_current_user)],
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> UserToken:
    """The bearer token of a request that `get_current_user` accepted: the dependency on
    it means no unchecked token is ever returned."""
    if credentials is None:  # unreachable: get_current_user refused it
        raise _unauthenticated()
    return UserToken(credentials.credentials)


UserTokenDep = Annotated[UserToken, Depends(get_user_token)]

# `scope="function"`: the commit happens before the response is sent (see `core.db`).
UserSessionDep = Annotated[AsyncSession, Depends(get_user_session, scope="function")]

# A function that opens a fresh session, in its own transaction, as one verified user.
UserScope = Callable[[], AbstractAsyncContextManager[AsyncSession]]


async def get_user_scope(
    request: Request, user: Annotated[UserContext, Depends(get_current_user)]
) -> UserScope:
    """The dependency behind `UserScopeDep`: `user_session_scope` for the caller, as a
    function a long piece of work can call again and again.

    For work that outlives its request (a receptionist turn runs up to 90 s, in a task
    of its own, with no database connection held while the model works) and so cannot
    keep the request's session. THE TOKEN IS VERIFIED ONCE, here, when the request
    starts; every scope this returns runs as that verified user, for as long as the work
    lasts (90 s at most), without checking the token again. A token that expires or is
    revoked meanwhile does not stop the turn that was already accepted; the next request
    is checked again. Each scope is its own short transaction with the caller's context
    set first and the same deadline as `UserSessionDep`; a scope must be entered and
    exited inside one task. This is the only place a session scope is built from a
    request, so no code outside this file opens a user session (`test_user_routes.py`).
    A route that takes it also takes `UserSessionDep`, which keeps every route under the
    rule that it is served through the user's session.
    """
    factory: SessionFactory = request.app.state.session_factory
    return lambda: user_session_scope(factory, user)


UserScopeDep = Annotated[UserScope, Depends(get_user_scope)]

"""integrations' HTTP edge (T303 step 4, ADR-034). Only `app.py` imports this. Thin:
the rules are in `connections.py` (`GoogleCalendars`, on `app.state.google`).

- `GET .../integrations`: the card ("חיבורים"), for any member: whether connecting works
  on this machine (`configured`) and the Google Calendar connection, if any. Never a
  secret: the row holds none.
- `POST .../integrations/google-calendar/connect` (owner, administrator): stores an
  attempt and answers Google's authorization address. The web's server action
  redirects the browser there, and only there.
- `POST /v1/integrations/google-calendar/callback`: the web's callback route posts what
  Google sent back (`state` with `code` or `error`) with the user's own token; the
  answer says where to land (the attempt's business and locale) and the outcome, a
  refusal's code included. A refusal is not an HTTP error: the web shows it as a notice.
  The business is found by the state's hash in the caller's own scope, never from the
  request alone.
- `POST .../integrations/google-calendar/check` and `DELETE .../integrations/google-
  calendar` (owner, administrator): "בדיקת חיבור" and "ניתוק".

NO TRANSACTION IS OPEN DURING A GOOGLE CALL (ADR-030 decision 6), so the work that may
call Google (the callback's exchange, the check, the revoke) runs in a dependency BEFORE
`UserSessionDep` opens (the way `sources/router.py` reads an upload): the service opens
and commits its own short transactions through `UserScopeDep`. The route's own session
is the rule of every user route (`test_user_routes.py`) and writes nothing.

No answer and no OpenAPI field holds a token, a code, a state, a verifier, a ciphertext,
a key or the client secret (criterion 2).
"""

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from aibos_api.core.db import is_database_unavailable
from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope
from aibos_api.core.openapi import AUTH_RESPONSES, BUSINESS_RESPONSES, ROLE_RESPONSES
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.identity.service import UserScopeDep, UserSessionDep
from aibos_api.modules.integrations.connections import (
    ConnectionView,
    ConnectRefused,
    GoogleCalendars,
    NotConnected,
)

_log = logging.getLogger("aibos_api.modules.integrations")

router = APIRouter(tags=["integrations"])

_BUSINESS = "/v1/businesses/{business_id}/integrations"
MEMBERS = frozenset(Role)

# What Google may send back, bounded: a state is 43 characters (`new_state`), a code a
# few hundred, an error a short word.
MAX_STATE = 256
MAX_CODE = 2048
MAX_ERROR = 256


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GoogleCalendarCard(_Model):
    """The connection as the card shows it. `capabilities` are what she can do with it
    (`check_availability`, `create_booking`); cancel and move are not supported."""

    status: Literal["connected", "needs_reconnect"]
    account_email: str | None
    capabilities: list[str]
    connected_at: datetime
    last_checked_at: datetime | None
    last_check_code: Literal["ok", "invalid_grant", "unreadable", "unavailable"] | None


class IntegrationsView(_Model):
    """`configured`: a Google client and a credentials key are set on this machine, so
    connecting can work (else the card says it is not set up here). `google_calendar`:
    the business's connection, or null."""

    configured: bool
    google_calendar: GoogleCalendarCard | None


class ConnectRequest(_Model):
    """`locale`: the language the browser comes back in."""

    locale: Literal["he", "en"]


class ConnectStarted(_Model):
    """Google's authorization address: the web redirects the browser there."""

    authorization_url: str


class CallbackRequest(_Model):
    """What Google sent the browser back with, as the web's callback route read it."""

    state: str = Field(min_length=1, max_length=MAX_STATE)
    code: str | None = Field(default=None, min_length=1, max_length=MAX_CODE)
    error: str | None = Field(default=None, min_length=1, max_length=MAX_ERROR)


Outcome = Literal[
    "connected",
    "reconnected",
    "not_set_up",
    "unknown_state",
    "other_user",
    "used",
    "expired",
    "not_allowed",
    "cancelled",
    "google_error",
    "token_failed",
    "missing_scope",
    "no_refresh_token",
]


class CallbackResult(_Model):
    """Where the browser lands and what it is told. `business_id` and `locale` are the
    attempt's, null when no attempt was found (`unknown_state`, `not_set_up`). Any
    outcome but `connected` and `reconnected` stored nothing."""

    outcome: Outcome
    business_id: uuid.UUID | None
    locale: Literal["he", "en"] | None


class CheckResult(_Model):
    """After "בדיקת חיבור": the connection's status and what the check found (`ok`;
    `invalid_grant` or `unreadable`: it needs reconnecting; `unavailable`: Google did
    not answer, nothing was marked)."""

    status: Literal["connected", "needs_reconnect"]
    code: Literal["ok", "invalid_grant", "unreadable", "unavailable"]


class Disconnected(_Model):
    """`revoked`: Google confirmed the access was revoked. False still disconnected:
    the secret is deleted either way."""

    revoked: bool


def _google(request: Request) -> GoogleCalendars:
    google: GoogleCalendars = request.app.state.google
    return google


def _card(view: ConnectionView) -> GoogleCalendarCard:
    return GoogleCalendarCard(
        status=view.status,
        account_email=view.account_email,
        capabilities=list(view.capabilities),
        connected_at=view.connected_at,
        last_checked_at=view.last_checked_at,
        last_check_code=view.last_check_code,  # type: ignore[arg-type]
    )


def _not_set_up() -> AppError:
    return AppError(
        ErrorCode.UNAVAILABLE,
        503,
        "Connecting a calendar is not set up on this machine.",
    )


def _not_connected() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404, "There is no calendar connection.")


async def _guarded[T](work: Callable[[], Awaitable[T]]) -> T:
    """The service's own transactions, with a database that cannot be used answered as
    the user routes do (503 `database_unavailable`)."""
    try:
        return await work()
    except AppError:
        raise
    except Exception as error:
        if is_database_unavailable(error):
            _log.warning(
                "database unavailable",
                extra={"fields": {"error": type(error).__name__}},
            )
            raise AppError(
                ErrorCode.DATABASE_UNAVAILABLE, 503, "The database is unavailable."
            ) from None
        raise


# --- the card -------------------------------------------------------------------------


@router.get(_BUSINESS, responses=BUSINESS_RESPONSES)
async def get_integrations(
    business_id: uuid.UUID, request: Request, session: UserSessionDep
) -> IntegrationsView:
    """The business's connections as the card shows them. Any member."""
    await require_role(session, business_id, MEMBERS)
    google = _google(request)
    view = await google.read(session, business_id)
    return IntegrationsView(
        configured=google.configured,
        google_calendar=None if view is None else _card(view),
    )


# --- connect --------------------------------------------------------------------------


async def start_connect(
    business_id: uuid.UUID,
    body: ConnectRequest,
    request: Request,
    scope: UserScopeDep,
) -> ConnectStarted:
    google = _google(request)
    try:
        url = await _guarded(
            lambda: google.start_connect(scope, business_id, locale=body.locale)
        )
    except ConnectRefused:
        raise _not_set_up() from None
    return ConnectStarted(authorization_url=url)


@router.post(
    f"{_BUSINESS}/google-calendar/connect",
    responses={
        **BUSINESS_RESPONSES,
        **ROLE_RESPONSES,
        503: {
            "model": ErrorEnvelope,
            "description": (
                "unavailable: connecting is not set up on this machine (no Google "
                "client or no credentials key); also auth_unavailable or "
                "database_unavailable."
            ),
        },
    },
)
async def connect_google_calendar(
    started: Annotated[ConnectStarted, Depends(start_connect, scope="function")],
    _session: UserSessionDep,
) -> ConnectStarted:
    """Start connecting the business's Google Calendar: an attempt is stored (10
    minutes, single use; a new start replaces the earlier one) and Google's
    authorization address is answered. Owner and administrator only."""
    return started


async def finish_connect(
    body: CallbackRequest, request: Request, scope: UserScopeDep
) -> CallbackResult:
    google = _google(request)
    try:
        made = await _guarded(
            lambda: google.finish_connect(
                scope, state=body.state, code=body.code, error=body.error
            )
        )
    except ConnectRefused as refused:
        _log.info(
            "calendar connect refused",
            extra={"fields": {"code": refused.code.value}},
        )
        return CallbackResult(
            outcome=refused.code.value,
            business_id=refused.business_id,
            locale=_locale(refused.locale),
        )
    return CallbackResult(
        outcome="reconnected" if made.reconnected else "connected",
        business_id=made.business_id,
        locale=_locale(made.locale),
    )


def _locale(value: str | None) -> Literal["he", "en"] | None:
    return value if value in ("he", "en") else None  # type: ignore[return-value]


@router.post("/v1/integrations/google-calendar/callback", responses=AUTH_RESPONSES)
async def finish_google_calendar_connect(
    result: Annotated[CallbackResult, Depends(finish_connect, scope="function")],
    _session: UserSessionDep,
) -> CallbackResult:
    """Finish a connect with what Google sent back. The attempt is found by the
    state's hash among the caller's own; it must be the caller's, unused, unexpired,
    and the caller still an owner or an administrator. A refusal stores nothing and is
    the outcome's code, not an error."""
    return result


# --- check and disconnect -------------------------------------------------------------


async def run_check(
    business_id: uuid.UUID, request: Request, scope: UserScopeDep
) -> CheckResult:
    google = _google(request)
    try:
        checked = await _guarded(lambda: google.check(scope, business_id))
    except ConnectRefused:
        raise _not_set_up() from None
    except NotConnected:
        raise _not_connected() from None
    return CheckResult(status=checked.status, code=checked.code.value)


@router.post(
    f"{_BUSINESS}/google-calendar/check",
    responses={
        **BUSINESS_RESPONSES,
        **ROLE_RESPONSES,
        503: {
            "model": ErrorEnvelope,
            "description": (
                "unavailable: not set up on this machine; also auth_unavailable or "
                "database_unavailable."
            ),
        },
    },
)
async def check_google_calendar(
    checked: Annotated[CheckResult, Depends(run_check, scope="function")],
    _session: UserSessionDep,
) -> CheckResult:
    """ "בדיקת חיבור": a live token refresh and a one-day free/busy. Healthy: the last
    check is updated; expired or revoked: the connection needs reconnecting; Google
    down: nothing is marked and the code is `unavailable`. 404 when there is no
    connection. Owner and administrator only."""
    return checked


async def run_disconnect(
    business_id: uuid.UUID, request: Request, scope: UserScopeDep
) -> Disconnected:
    google = _google(request)
    try:
        revoked = await _guarded(lambda: google.disconnect(scope, business_id))
    except NotConnected:
        raise _not_connected() from None
    return Disconnected(revoked=revoked)


@router.delete(
    f"{_BUSINESS}/google-calendar",
    responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES},
)
async def disconnect_google_calendar(
    done: Annotated[Disconnected, Depends(run_disconnect, scope="function")],
    _session: UserSessionDep,
) -> Disconnected:
    """ "ניתוק": the connection and its secret are deleted and the access is revoked at
    Google, best effort (a failed revoke still disconnects). 404 when there is no
    connection. Owner and administrator only."""
    return done

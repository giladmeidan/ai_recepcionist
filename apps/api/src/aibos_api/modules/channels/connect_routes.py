"""The HTTP edge of the business's own WhatsApp number (T318 step 4). Only `app.py`
imports this. Thin: the rules are in `whatsapp_connect.py` (`WhatsappConnections`, on
`app.state.whatsapp`).

- `GET .../channels/whatsapp`: the card, for any member: whether connecting works on
  this machine (`configured`), the business's real number if any, and whether the
  simulator's connection is there too. Never a secret: the row holds none.
- `POST .../channels/whatsapp/connect` (owner, administrator): the number id and the
  token; Meta is asked, and only an answer for that number writes anything. It is
  idempotent: the same number again re-seals the token (a reconnect). A refusal is
  not an HTTP error: the answer is its `outcome`, nothing was stored, and the web
  shows a notice (the way T303's callback does).
- `POST .../channels/whatsapp/check` and `DELETE .../channels/whatsapp` (owner,
  administrator): "בדיקת חיבור" and "ניתוק".

NO TRANSACTION IS OPEN DURING A CALL TO META (ADR-030 decision 6), so the work that
may call Meta runs in a dependency BEFORE `UserSessionDep` opens, as T303's router
does: the service opens and commits its own short transactions through `UserScopeDep`.
The route's own session is the rule of every user route (`test_user_routes.py`) and
writes nothing.

The token is a request field and nowhere else: no answer, no OpenAPI response field, no
log line and no audit row holds it. A validation error never echoes the input
(`core/errors.py`)."""

import logging
import re
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from aibos_api.core.db import is_database_unavailable
from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope
from aibos_api.core.openapi import BUSINESS_RESPONSES, ROLE_RESPONSES
from aibos_api.modules.channels.whatsapp_connect import (
    ConnectRefused,
    NotConnected,
    WhatsappCard,
    WhatsappConnections,
)
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.identity.service import UserScopeDep, UserSessionDep

_log = logging.getLogger("aibos_api.modules.channels")

router = APIRouter(tags=["channels"])

_PATH = "/v1/businesses/{business_id}/channels/whatsapp"
MEMBERS = frozenset(Role)
# Meta's number id is digits; a token is printable ASCII without a space.
MAX_NUMBER_ID = 32
MAX_TOKEN = 4096
_NUMBER_ID = re.compile(r"[0-9]{1,32}")
_TOKEN = re.compile(r"[\x21-\x7e]{1,4096}")

CheckCode = Literal[
    "ok", "token_refused", "number_not_found", "unreadable", "unavailable"
]
Outcome = Literal[
    "connected",
    "reconnected",
    "not_set_up",
    "token_refused",
    "number_not_found",
    "unavailable",
    "number_taken",
    "second_number",
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WhatsappNumberCard(_Model):
    """The number as the card shows it. `status`: `connected`, or `needs_reconnect` when
    the last check found the token or the number refused. The names are as Meta shows
    them (null if Meta sent none we can show)."""

    id: uuid.UUID
    status: Literal["connected", "needs_reconnect"]
    phone_number_id: str
    display_phone_number: str | None
    verified_name: str | None
    last_checked_at: datetime | None
    last_check_code: CheckCode | None


class WhatsappView(_Model):
    """`configured`: a credentials key is set on this machine, so a token can be kept.
    `whatsapp`: the business's real number, or null. `simulator`: the simulator's
    connection exists and is active (local; the business's real number is separate)."""

    configured: bool
    whatsapp: WhatsappNumberCard | None
    simulator: bool


class WhatsappConnectRequest(_Model):
    """Meta's number id (digits) and the access token the owner made for it. The token
    is read once, proved with Meta and kept sealed; it is never shown again."""

    phone_number_id: str = Field(min_length=1, max_length=MAX_NUMBER_ID)
    access_token: SecretStr = Field(min_length=1, max_length=MAX_TOKEN)

    @field_validator("phone_number_id")
    @classmethod
    def _digits(cls, value: str) -> str:
        if not _NUMBER_ID.fullmatch(value):
            raise ValueError("a number id is digits")
        return value

    @field_validator("access_token")
    @classmethod
    def _printable(cls, value: SecretStr) -> SecretStr:
        if not _TOKEN.fullmatch(value.get_secret_value()):
            raise ValueError("a token is printable characters without spaces")
        return value


class WhatsappConnectResult(_Model):
    """`outcome`: `connected`, `reconnected`, or why it was refused (nothing stored).
    `whatsapp` is the card after a connect, null after a refusal."""

    outcome: Outcome
    whatsapp: WhatsappNumberCard | None


class WhatsappCheckResult(_Model):
    """After "בדיקת חיבור": what the check found and the card as it now stands.
    `unavailable`: Meta did not answer, nothing was stored."""

    code: CheckCode
    whatsapp: WhatsappNumberCard


def _service(request: Request) -> WhatsappConnections:
    service: WhatsappConnections = request.app.state.whatsapp
    return service


def _card(card: WhatsappCard) -> WhatsappNumberCard:
    return WhatsappNumberCard(
        id=card.id,
        status=card.status,
        phone_number_id=card.phone_number_id,
        display_phone_number=card.display_phone_number,
        verified_name=card.verified_name,
        last_checked_at=card.last_checked_at,
        last_check_code=card.last_check_code,  # type: ignore[arg-type]
    )


def _not_set_up() -> AppError:
    return AppError(
        ErrorCode.UNAVAILABLE,
        503,
        "Connecting a WhatsApp number is not set up on this machine.",
    )


def _not_connected() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404, "There is no WhatsApp connection.")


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


_UNAVAILABLE_503: dict[int | str, dict[str, Any]] = {
    503: {
        "model": ErrorEnvelope,
        "description": (
            "unavailable: not set up on this machine (no credentials key); also "
            "auth_unavailable or database_unavailable."
        ),
    }
}


# --- the card -------------------------------------------------------------------------


@router.get(_PATH, responses=BUSINESS_RESPONSES)
async def get_whatsapp_connection(
    business_id: uuid.UUID, request: Request, session: UserSessionDep
) -> WhatsappView:
    """The business's WhatsApp number as the card shows it. Any member."""
    await require_role(session, business_id, MEMBERS)
    service = _service(request)
    card, simulator = await service.read(session, business_id)
    return WhatsappView(
        configured=service.configured,
        whatsapp=None if card is None else _card(card),
        simulator=simulator,
    )


# --- connect --------------------------------------------------------------------------


async def run_connect(
    business_id: uuid.UUID,
    body: WhatsappConnectRequest,
    request: Request,
    scope: UserScopeDep,
) -> WhatsappConnectResult:
    service = _service(request)
    try:
        made = await _guarded(
            lambda: service.connect(
                scope, business_id, body.phone_number_id, body.access_token
            )
        )
    except ConnectRefused as refused:
        _log.info(
            "whatsapp connect refused",
            extra={"fields": {"code": refused.code.value}},
        )
        return WhatsappConnectResult(outcome=refused.code.value, whatsapp=None)
    return WhatsappConnectResult(
        outcome="reconnected" if made.reconnected else "connected",
        whatsapp=_card(made.card),
    )


@router.post(f"{_PATH}/connect", responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES})
async def connect_whatsapp_number(
    result: Annotated[WhatsappConnectResult, Depends(run_connect, scope="function")],
    _session: UserSessionDep,
) -> WhatsappConnectResult:
    """Prove the number and the token with Meta, then keep the number and the sealed
    token. The same number again replaces the token (a reconnect). A refusal stores
    nothing and is the outcome's code, not an error. Owner and administrator only."""
    return result


# --- check and disconnect -------------------------------------------------------------


async def run_check(
    business_id: uuid.UUID, request: Request, scope: UserScopeDep
) -> WhatsappCheckResult:
    service = _service(request)
    try:
        checked = await _guarded(lambda: service.check(scope, business_id))
    except ConnectRefused:
        raise _not_set_up() from None
    except NotConnected:
        raise _not_connected() from None
    return WhatsappCheckResult(code=checked.code.value, whatsapp=_card(checked.card))


@router.post(
    f"{_PATH}/check",
    responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES, **_UNAVAILABLE_503},
)
async def check_whatsapp_number(
    checked: Annotated[WhatsappCheckResult, Depends(run_check, scope="function")],
    _session: UserSessionDep,
) -> WhatsappCheckResult:
    """ "בדיקת חיבור": read the number again with the stored token. The code is stored
    with the time; a token or number Meta refuses makes the card say it needs
    reconnecting; Meta not answering stores nothing (`unavailable`). 404 when there is
    no connection. Owner and administrator only."""
    return checked


async def run_disconnect(
    business_id: uuid.UUID, request: Request, scope: UserScopeDep
) -> None:
    service = _service(request)
    try:
        await _guarded(lambda: service.disconnect(scope, business_id))
    except NotConnected:
        raise _not_connected() from None


@router.delete(
    _PATH, status_code=204, responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES}
)
async def disconnect_whatsapp_number(
    _done: Annotated[None, Depends(run_disconnect, scope="function")],
    _session: UserSessionDep,
) -> None:
    """ "ניתוק": the sealed token is deleted and the number stops receiving; a signed
    message for it is answered and stored nowhere. The token is not revoked at Meta (the
    owner removes it there). 404 when there is no connection. Owner and administrator
    only."""

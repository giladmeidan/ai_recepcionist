"""The WhatsApp webhook's HTTP edge (T315 step 3, ADR-031 and ADR-032 decision 7). Only
`app.py` imports this. It is PUBLIC: no user, no token. Its whole defence is the checks
below, in this order, and a refusal stops at the first one with nothing stored and no
job queued.

- Off (`WHATSAPP_WEBHOOK_ENABLED` unset): both routes answer 404, as if they were not
  there. On, the settings refused to load without the app secret and the verify token.
- GET: the handshake. `hub.mode` is `subscribe` and `hub.verify_token` equals the
  platform's verify token, compared in constant time; the challenge is echoed as plain
  text. Anything else is 403.
- POST: no signature header, 403, before a byte is read. Then the body is read with its
  cap ENFORCED WHILE READING (3 MB plus a margin; a larger declared length is refused
  before any read, a stream that grows past the cap stops there): 413. Then HMAC-SHA256
  over the RAW bytes against `X-Hub-Signature-256`, in constant time, before the body is
  parsed: 403. Only then is it parsed, and a body that is not JSON or not the shape we
  know is 200 with nothing stored (Meta would retry anything else for 7 days).
- A database or queue failure is 503 so Meta retries; storing once makes the retry safe
  (`webhook.handle_body`). Never the service role (`door.py`).

It logs counts only: never a message's text, a user id, a phone number or a message
id."""

import json
import logging
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from aibos_api.core.db import is_database_unavailable
from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope
from aibos_api.core.jobs.port import JobQueuePort, JobQueueUnavailable
from aibos_api.core.settings import Settings
from aibos_api.modules.channels.door import WebhookDoor
from aibos_api.modules.channels.signature import (
    verify_signature,
    verify_token_matches,
)
from aibos_api.modules.channels.webhook import handle_body

_log = logging.getLogger("aibos_api.modules.channels")

router = APIRouter(prefix="/v1/webhooks", tags=["channels"])

# Meta posts up to 3 MB; the margin is for a proxy's framing, not for a bigger payload.
MAX_BODY_BYTES = 3 * 1024 * 1024 + 64 * 1024
SIGNATURE_HEADER = "x-hub-signature-256"
# Meta's challenge is a number; this is the plain-text echo's whole alphabet.
_CHALLENGE = re.compile(r"[A-Za-z0-9_.-]{1,128}")


class WebhookAck(BaseModel):
    status: Literal["ok"]


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    if not settings.whatsapp_webhook_enabled:
        raise AppError(ErrorCode.NOT_FOUND, 404, "Not found.")
    return settings


def _refused() -> AppError:
    return AppError(ErrorCode.FORBIDDEN, 403, "Refused.")


@router.get(
    "/whatsapp",
    response_class=PlainTextResponse,
    responses={
        200: {
            "content": {"text/plain": {"schema": {"type": "string"}}},
            "description": "The handshake: the challenge, echoed.",
        },
        403: {
            "model": ErrorEnvelope,
            "description": "The verify token or the mode is wrong.",
        },
        404: {"model": ErrorEnvelope, "description": "The webhook is off."},
    },
)
async def verify_whatsapp_webhook(
    request: Request,
    mode: Annotated[str | None, Query(alias="hub.mode")] = None,
    token: Annotated[str | None, Query(alias="hub.verify_token")] = None,
    challenge: Annotated[str | None, Query(alias="hub.challenge")] = None,
) -> PlainTextResponse:
    settings = _settings(request)
    expected = settings.whatsapp_verify_token.get_secret_value()
    if (
        mode != "subscribe"
        or not verify_token_matches(expected, token)
        or challenge is None
        or not _CHALLENGE.fullmatch(challenge)
    ):
        raise _refused()
    return PlainTextResponse(challenge)


def _too_large() -> AppError:
    return AppError(ErrorCode.HTTP_ERROR, 413, "The body is too large.")


async def _read_capped(request: Request) -> bytes:
    """The body, read at most `MAX_BODY_BYTES`: a declared length over it is refused
    before any read, and a stream that grows past it stops there."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise _too_large()
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise _too_large()
        chunks.append(chunk)
    return b"".join(chunks)


@router.post(
    "/whatsapp",
    responses={
        403: {
            "model": ErrorEnvelope,
            "description": "The signature is missing or does not match the body.",
        },
        404: {"model": ErrorEnvelope, "description": "The webhook is off."},
        413: {"model": ErrorEnvelope, "description": "The body is over the cap."},
        503: {
            "model": ErrorEnvelope,
            "description": (
                "The database or the job queue could not take it: Meta retries. "
                "Nothing was kept."
            ),
        },
    },
)
async def receive_whatsapp_webhook(request: Request) -> WebhookAck:
    settings = _settings(request)
    header = request.headers.get(SIGNATURE_HEADER)
    if not header:
        raise _refused()
    raw = await _read_capped(request)
    if not verify_signature(
        settings.whatsapp_app_secret.get_secret_value(), raw, header
    ):
        raise _refused()
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):
        return WebhookAck(status="ok")  # not JSON: nothing to store, nothing to retry
    door: WebhookDoor | None = getattr(request.app.state, "webhook_door", None)
    queue: JobQueuePort | None = request.app.state.job_queue
    if door is None or queue is None:
        raise AppError(ErrorCode.UNAVAILABLE, 503, "The channel is not available.")
    try:
        outcome = await handle_body(
            door,
            queue,
            body,
            wake_delay_seconds=settings.whatsapp_quiet_gap_seconds,
        )
    except JobQueueUnavailable:
        raise AppError(
            ErrorCode.UNAVAILABLE, 503, "The job queue is unavailable."
        ) from None
    except Exception as error:
        # Anything else is a 500 (the error handler's), which Meta retries as well.
        if not is_database_unavailable(error):
            raise
        raise AppError(
            ErrorCode.DATABASE_UNAVAILABLE, 503, "The database is unavailable."
        ) from None
    _log.info("whatsapp webhook", extra={"fields": vars(outcome)})
    return WebhookAck(status="ok")

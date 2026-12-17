"""A cap on the size of a request's body, checked before anything parses it (T051).

A pure ASGI middleware, like `correlation.py`, and inside it, so a 413 carries the
request ID. It runs before sign-in, before the database and before the body is parsed,
so a 30 MB body never reaches a handler (T102 S4: one froze the API for 7 s).

- A declared `Content-Length` over the cap is refused before a single byte of the body
  is read.
- A body with no length (chunked) is counted as the application pulls it; the one that
  crosses the cap is answered 413 at once, nothing more is pulled (the cap plus the
  chunk that crossed it at most), and the application is told the client went away.

Exactly two routes cap their own body while they read it and are exempt (`EXEMPT`): the
document upload (10 MB, `sources.limits`) and the WhatsApp webhook (3 MB, whose
signature is checked over the whole body). A test walks the route table, so a new route
with a body is capped unless it is added here on purpose.
"""

import re
from collections.abc import Iterable

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from aibos_api.core.correlation import request_id_of
from aibos_api.core.errors import ErrorBody, ErrorCode, ErrorEnvelope

# (method, path as the router writes it). Each reads its body in chunks and refuses a
# longer one itself.
EXEMPT: tuple[tuple[str, str], ...] = (
    ("POST", "/v1/businesses/{business_id}/sources/files"),
    ("POST", "/v1/webhooks/whatsapp"),
)

_MESSAGE = "The request body is too large."


def _matcher(path: str) -> re.Pattern[str]:
    parts = re.split(r"\{[^}/]+\}", path)
    return re.compile("[^/]+".join(re.escape(part) for part in parts))


def is_exempt(
    method: str,
    path: str,
    exempt: Iterable[tuple[str, str]] = EXEMPT,
) -> bool:
    """Whether the route `method path` caps its own body (the whole path compared)."""
    return any(
        method == m and _matcher(template).fullmatch(path) is not None
        for m, template in exempt
    )


def _declared_length(scope: Scope) -> int | None:
    for name, value in scope["headers"]:
        if name == b"content-length":
            text = value.decode("latin-1").strip()
            return int(text) if text.isascii() and text.isdigit() else None
    return None


class BodyLimitMiddleware:
    """Answers 413 `request_too_large` to a body over `max_bytes`."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def _refuse(self, scope: Scope, send: Send) -> None:
        envelope = ErrorEnvelope(
            error=ErrorBody(
                code=ErrorCode.REQUEST_TOO_LARGE,
                message=_MESSAGE,
                request_id=request_id_of(scope),
            )
        )
        # The rest of the body is never read, so the connection is not reused.
        response = JSONResponse(
            envelope.model_dump(mode="json", exclude_none=True),
            status_code=413,
            headers={"Connection": "close"},
        )

        async def no_receive() -> Message:
            return {"type": "http.disconnect"}

        await response(scope, no_receive, send)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or is_exempt(scope["method"], scope["path"]):
            await self.app(scope, receive, send)
            return
        declared = _declared_length(scope)
        if declared is not None and declared > self.max_bytes:
            await self._refuse(scope, send)
            return

        seen = 0
        started = False  # the application began its own answer
        refused = False  # we sent the 413; whatever the application says now is dropped

        async def counted_receive() -> Message:
            nonlocal seen, refused
            if refused:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > self.max_bytes:
                    refused = True
                    if not started:
                        await self._refuse(scope, send)
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal started
            if refused:
                return
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counted_receive, guarded_send)
        except Exception:
            # The application met the disconnect we gave it; the answer is sent.
            if not refused:
                raise

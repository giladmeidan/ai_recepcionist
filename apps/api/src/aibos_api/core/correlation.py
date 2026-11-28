"""Request IDs: one per request, in `X-Request-ID`, the error envelope and the logs.

A pure ASGI middleware (not `BaseHTTPMiddleware`, which breaks contextvars and
streaming).
"""

import logging
import re
import time
import uuid
from collections.abc import Iterator, MutableMapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HEADER = "X-Request-ID"
_MAX_LOGGED_PATH = 512
_VALID_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")
_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
_access_log = logging.getLogger("aibos_api.access")
_error_log = logging.getLogger("aibos_api.errors")


def current_request_id() -> str | None:
    """The ID of the request being handled, or None outside a request."""
    return _request_id.get()


def resolve_request_id(incoming: str | None) -> str:
    """Use the client's ID only if it is a short, plain token; never echo others."""
    if incoming is not None and _VALID_ID.fullmatch(incoming):
        return incoming
    return uuid.uuid4().hex


@contextmanager
def bind_request_id(request_id: str) -> Iterator[None]:
    token = _request_id.set(request_id)
    try:
        yield
    finally:
        _request_id.reset(token)


def request_id_of(scope: MutableMapping[str, Any]) -> str:
    """The ID the middleware stored on the scope (the contextvar may be gone)."""
    state: dict[str, Any] = scope.get("state", {})
    return str(state.get("request_id", ""))


class RequestContextMiddleware:
    """Assigns the request ID, adds it to the response, writes one access line."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = next(
            (v.decode("latin-1") for k, v in scope["headers"] if k == b"x-request-id"),
            None,
        )
        request_id = resolve_request_id(incoming)
        scope.setdefault("state", {})["request_id"] = request_id
        status = (
            500  # what ServerErrorMiddleware (outside us) sends if we see an exception
        )
        started = time.perf_counter()
        path: str = scope["path"]  # never the query string
        path_fields: dict[str, Any] = {"path": path[:_MAX_LOGGED_PATH]}
        if len(path) > _MAX_LOGGED_PATH:
            path_fields["path_truncated"] = True

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[HEADER] = request_id
            await send(message)

        with bind_request_id(request_id):
            try:
                await self.app(scope, receive, send_with_id)
            except Exception:
                # Log here, where the ID is bound; the handler on `Exception` only
                # builds the response (it runs outside this middleware).
                _error_log.exception("unhandled exception")
                raise
            finally:
                _access_log.info(
                    "request",
                    extra={
                        "fields": {
                            "method": scope["method"],
                            **path_fields,
                            "status": status,
                            "duration_ms": round(
                                (time.perf_counter() - started) * 1000, 2
                            ),
                        }
                    },
                )

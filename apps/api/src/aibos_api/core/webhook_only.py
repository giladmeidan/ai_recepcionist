"""The listener the tunnel reaches (T318 step 6, ADR-032 decision 7 note).

`make start-live` runs the API twice: the normal one on 127.0.0.1:8010 (nothing reaches
it from outside), and this one on 127.0.0.1:8011, which the Cloudflare quick tunnel
points at. This one is the same application wrapped so that it answers ONLY the WhatsApp
webhook: a GET (Meta's handshake) or a POST (its messages) on exactly the webhook path.
Every other path, and every other method on that path, is 404 with the same body, before
the application sees the request: no health route, no sign-in, no owner route, no
websocket. The lifespan passes through, so the application opens and closes its
database engine as usual.

The check is on the path as the server parsed it, compared whole:
`/v1/webhooks/whatsapp/`, `/V1/...`, `/v1/webhooks/whatsapp/x` and a path with `..` in
it are all 404 (the application's own slash redirect is never reached)."""

import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]

WHATSAPP_WEBHOOK_PATH = "/v1/webhooks/whatsapp"
_NOT_FOUND = json.dumps(
    {"error": {"code": "not_found", "message": "Not found."}}
).encode()


class WebhookOnly:
    """An ASGI application that forwards the webhook's two requests to `inner` and
    answers 404 to everything else."""

    def __init__(
        self,
        inner: Callable[[Scope, Receive, Send], Awaitable[None]],
        path: str = WHATSAPP_WEBHOOK_PATH,
        methods: tuple[str, ...] = ("GET", "POST"),
    ) -> None:
        self.inner = inner
        self.path = path
        self.methods = methods

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope["type"]
        if kind == "lifespan" or (
            kind == "http"
            and scope["path"] == self.path
            and scope["method"] in self.methods
        ):
            await self.inner(scope, receive, send)
        elif kind == "http":
            await send(
                {
                    "type": "http.response.start",
                    "status": 404,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(_NOT_FOUND)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": _NOT_FOUND})
        elif kind == "websocket":
            await receive()  # the connect event
            await send({"type": "websocket.close", "code": 1008})

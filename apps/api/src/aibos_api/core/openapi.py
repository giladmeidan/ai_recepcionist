"""What the OpenAPI spec says about errors and operation IDs, for every route.

Passed to `FastAPI(...)` in `create_app`; it reaches routes declared on the app and
routes in included routers alike. Two rules for module authors:

- Never override `default` in a route's `responses`. A route's own `default` replaces
  this one, and a route with parameters but no `default`, `4XX` or `422` gets FastAPI's
  `HTTPValidationError`, a body this API never returns.
- An explicit error status (`404`, `409`, `503`) uses `{"model": ErrorEnvelope}`.

A STREAMING ROUTE (server-sent events, T105) takes `response_class=StreamingResponse`,
whose media type is None, so FastAPI declares every error under `application/json` and
the envelope checker passes as it is. Its 200 is declared with `event_stream_response(
<event model>)` and the route's `openapi_extra=EVENT_STREAM`; `install_event_streams`
(called by `create_app`) then moves that 200 from `application/json` to
`text/event-stream`, so the spec says the body is a stream whose events are that model
(a union of event types, discriminated by `type`). Do not use FastAPI's
`EventSourceResponse`: it needs a generator route, and a user session that commits
before the stream starts cannot be a dependency of one. Errors a stream route can answer
before it starts stay the ordinary JSON envelope.

The operation ID is the handler function's name. It must be unique across the API, so
name a handler for what it does (`create_proposal`), declare one method per route, and
pass `operation_id=` to resolve a collision. `make contracts` fails on a duplicate.
"""

from typing import Any

from fastapi import FastAPI
from fastapi.routing import APIRoute
from pydantic import BaseModel

from aibos_api.core.errors import ErrorEnvelope

ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    "default": {
        "model": ErrorEnvelope,
        "description": "Error. The body is the error envelope; error.code says which.",
    }
}

# For a route that needs a signed-in user: add to its `responses`.
AUTH_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorEnvelope, "description": "No valid access token."},
    503: {
        "model": ErrorEnvelope,
        "description": (
            "Sign-in or the database is temporarily unavailable; error.code is "
            "auth_unavailable or database_unavailable."
        ),
    },
}

# For a route under `/v1/businesses/{business_id}`: who is asking, whether the business
# is theirs, and whether the path and the body are valid. A write adds `ROLE_RESPONSES`.
BUSINESS_RESPONSES: dict[int | str, dict[str, Any]] = {
    **AUTH_RESPONSES,
    404: {
        "model": ErrorEnvelope,
        "description": "Not there, or not the caller's (the same answer).",
    },
    422: {"model": ErrorEnvelope, "description": "The input is not valid."},
}
ROLE_RESPONSES: dict[int | str, dict[str, Any]] = {
    403: {"model": ErrorEnvelope, "description": "The caller's role may not do this."}
}


# T051: for a route behind a per-account rate limit (`modules/identity/limits.py`).
RATE_LIMIT_RESPONSES: dict[int | str, dict[str, Any]] = {
    429: {
        "model": ErrorEnvelope,
        "description": (
            "rate_limited: this account made too many of these in a short time. "
            "Nothing was written; `Retry-After` says in seconds when to try again."
        ),
    }
}


def operation_id(route: APIRoute) -> str:
    return route.name


# A route whose 200 is a `text/event-stream` carries this in `openapi_extra`.
EVENT_STREAM: dict[str, Any] = {"x-event-stream": True}
_MARK = "x-event-stream"
_JSON = "application/json"
_STREAM = "text/event-stream"


def event_stream_response(
    model: type[BaseModel], description: str
) -> dict[int | str, dict[str, Any]]:
    """The `responses` entry of a streaming route's 200: `model` is the schema of ONE
    event of the stream."""
    return {200: {"model": model, "description": description}}


def install_event_streams(app: FastAPI) -> None:
    """Make `app.openapi()` declare the 200 of every route marked `EVENT_STREAM` under
    `text/event-stream` instead of `application/json` (FastAPI puts a declared model
    under the route's own media type, and a `StreamingResponse` has none)."""
    original = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            _move_streams(original())
        return app.openapi_schema or original()

    app.openapi = openapi  # type: ignore[method-assign]


def _move_streams(spec: dict[str, Any]) -> None:
    for item in spec.get("paths", {}).values():
        for operation in item.values():
            if not isinstance(operation, dict) or operation.pop(_MARK, None) is None:
                continue
            content = operation["responses"]["200"]["content"]
            if _JSON in content:
                content[_STREAM] = content.pop(_JSON)

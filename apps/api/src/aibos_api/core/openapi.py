"""What the OpenAPI spec says about errors and operation IDs, for every route.

Passed to `FastAPI(...)` in `create_app`; it reaches routes declared on the app and
routes in included routers alike. Two rules for module authors:

- Never override `default` in a route's `responses`. A route's own `default` replaces
  this one, and a route with parameters but no `default`, `4XX` or `422` gets FastAPI's
  `HTTPValidationError`, a body this API never returns.
- An explicit error status (`404`, `409`, `503`) uses `{"model": ErrorEnvelope}`.

A non-JSON route (SSE, `EventSourceResponse`) is not covered yet: FastAPI puts the app
`default` under that route's own media type. The first streaming task decides its error
declaration and updates the checker.

The operation ID is the handler function's name. It must be unique across the API, so
name a handler for what it does (`create_proposal`), declare one method per route, and
pass `operation_id=` to resolve a collision. `make contracts` fails on a duplicate.
"""

from typing import Any

from fastapi.routing import APIRoute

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


def operation_id(route: APIRoute) -> str:
    return route.name

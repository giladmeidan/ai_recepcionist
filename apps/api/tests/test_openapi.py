"""The spec tells the truth about errors and has readable, unique operation IDs (T017).

`problems` is the checker: a plain function that returns what is wrong with a spec, so
the tests of its unhappy paths can assert on the text. The probe routes cover the cases
the real app has no route for yet: path, query and body input, in an included router and
straight on the app.
"""

import re
import warnings
from collections.abc import Callable
from typing import Any

import pytest
from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

ENVELOPE_REF = "#/components/schemas/ErrorEnvelope"
METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")


class ProbeItem(BaseModel):
    name: str
    count: int


def _refs_of(response: dict[str, Any]) -> dict[str, str | None]:
    """The schema ref of every content type of a response (`None` if it has none)."""
    content = response.get("content", {})
    found: dict[str, str | None] = {}
    for media, body in content.items():
        ref = body.get("schema", {}).get("$ref")
        found[media] = ref if isinstance(ref, str) else None
    return found


def _ref_of(response: dict[str, Any]) -> str | None:
    return _refs_of(response).get("application/json")


def _is_error_status(status: str) -> bool:
    """`default`, a status of 400 or more, or a range key (`4XX`, `5XX`)."""
    return (
        status == "default"
        or re.fullmatch(r"[45]XX", status) is not None
        or (status.isdigit() and int(status) >= 400)
    )


def problems(spec: dict[str, Any]) -> list[str]:
    """Everything in `spec` that breaks the error contract; empty when it holds."""
    found: list[str] = []
    seen: dict[str, list[str]] = {}
    for path, item in spec["paths"].items():
        for method in METHODS:
            operation = item.get(method)
            if operation is None:
                continue
            where = f"{method.upper()} {path}"
            responses = operation["responses"]
            if "default" not in responses:
                found.append(f"{where}: no default response")
            for status, response in responses.items():
                if not _is_error_status(status):
                    continue
                refs = _refs_of(response)
                # Every media type, not only JSON: the handlers return JSON, so a
                # second type that is not the envelope would be a false claim.
                if not refs or any(ref != ENVELOPE_REF for ref in refs.values()):
                    found.append(f"{where}: {status} is not ErrorEnvelope")
            seen.setdefault(operation["operationId"], []).append(where)
    for operation_id, wheres in seen.items():
        if len(wheres) > 1:
            found.append(f"duplicate operation ID {operation_id}: {', '.join(wheres)}")
    schemas = spec.get("components", {}).get("schemas", {})
    for name in ("ValidationError", "HTTPValidationError"):
        if name in schemas:
            found.append(f"components has {name}")
    return found


def probe_router() -> APIRouter:
    router = APIRouter(prefix="/v1/_probe")

    @router.get("/items/{item_id}")
    async def probe_get_item(item_id: int, limit: int) -> dict[str, int]:
        return {"item_id": item_id, "limit": limit}

    @router.post("/items")
    async def probe_create_item(body: ProbeItem) -> ProbeItem:
        return body

    @router.get("/conflict", responses={409: {"model": ErrorEnvelope}})
    async def probe_conflict() -> None:
        raise AppError(ErrorCode.HTTP_ERROR, 409, "conflict for tests")

    @router.get("/boom")
    async def probe_boom() -> None:
        raise RuntimeError("boom-sentinel")

    return router


def add_probe(app: FastAPI) -> FastAPI:
    app.include_router(probe_router())

    @app.get("/_probe/direct")
    async def probe_direct(q: int) -> dict[str, int]:
        return {"q": q}

    return app


@pytest.fixture
def probe_app(app: FastAPI) -> FastAPI:
    return add_probe(app)


def operation(spec: dict[str, Any], path: str, method: str) -> dict[str, Any]:
    found: dict[str, Any] = spec["paths"][path][method]
    return found


def test_every_operation_of_the_real_app_satisfies_the_error_contract(
    app: FastAPI,
) -> None:
    spec = app.openapi()
    assert spec["paths"]  # the checker has something to check
    assert problems(spec) == []
    assert operation(spec, "/health", "get")["operationId"] == "health"


def test_probe_routes_get_the_envelope_and_readable_ids(probe_app: FastAPI) -> None:
    spec = probe_app.openapi()
    assert problems(spec) == []
    expected = {
        ("/v1/_probe/items/{item_id}", "get"): "probe_get_item",
        ("/v1/_probe/items", "post"): "probe_create_item",
        ("/_probe/direct", "get"): "probe_direct",
    }
    for (path, method), name in expected.items():
        op = operation(spec, path, method)
        assert op["operationId"] == name
        assert "422" not in op["responses"]
        assert _ref_of(op["responses"]["default"]) == ENVELOPE_REF


def test_a_plain_fastapi_app_fails_the_checker() -> None:
    plain = FastAPI()
    plain.include_router(probe_router())
    found = problems(plain.openapi())
    # Nothing declares the envelope, so every operation lacks `default`; FastAPI added
    # its own 422 to the two routes with input (not an error status we accept).
    assert "GET /v1/_probe/items/{item_id}: no default response" in found
    assert "POST /v1/_probe/items: no default response" in found
    assert "GET /v1/_probe/items/{item_id}: 422 is not ErrorEnvelope" in found
    assert "POST /v1/_probe/items: 422 is not ErrorEnvelope" in found
    assert "components has HTTPValidationError" in found
    assert "components has ValidationError" in found


def _bad_router(**router_options: Any) -> APIRouter:
    router = APIRouter(prefix="/_probe/r", **router_options)

    @router.get("/route", responses={"default": {"description": "x"}})
    async def probe_router_override() -> None:
        return None

    return router


def _router_level_override() -> APIRouter:
    router = APIRouter(prefix="/_probe/r", responses={"default": {"description": "x"}})

    @router.get("/route")
    async def probe_router_level() -> None:
        return None

    return router


def test_a_route_that_overrides_default_is_named(app: FastAPI) -> None:
    @app.get("/_probe/override", responses={"default": {"description": "x"}})
    async def probe_override() -> None:
        return None

    found = problems(app.openapi())
    assert found == ["GET /_probe/override: default is not ErrorEnvelope"]


@pytest.mark.parametrize(
    ("router", "named"),
    [
        (_bad_router(), "GET /_probe/r/route"),
        (_router_level_override(), "GET /_probe/r/route"),
    ],
    ids=["route-level-in-router", "router-level"],
)
def test_an_override_of_default_in_an_included_router_is_named(
    app: FastAPI, router: APIRouter, named: str
) -> None:
    app.include_router(router)
    assert problems(app.openapi()) == [f"{named}: default is not ErrorEnvelope"]


@pytest.mark.parametrize("status", [404, "4XX", "5XX"])
def test_an_explicit_error_status_without_the_envelope_is_named(
    app: FastAPI, status: int | str
) -> None:
    @app.get("/_probe/untyped", responses={status: {"description": "x"}})
    async def probe_untyped() -> None:
        return None

    found = problems(app.openapi())
    assert found == [f"GET /_probe/untyped: {status} is not ErrorEnvelope"]


def test_an_error_response_with_a_second_media_type_is_named(app: FastAPI) -> None:
    @app.get(
        "/_probe/two-types",
        responses={404: {"model": ErrorEnvelope, "content": {"text/html": {}}}},
    )
    async def probe_two_types() -> None:
        return None

    found = problems(app.openapi())
    assert found == ["GET /_probe/two-types: 404 is not ErrorEnvelope"]


def test_a_duplicate_operation_id_is_named(app: FastAPI) -> None:
    def router_with_same(prefix: str) -> APIRouter:
        router = APIRouter(prefix=prefix)

        @router.get("/same")
        async def same() -> None:
            return None

        return router

    app.include_router(router_with_same("/a"))
    app.include_router(router_with_same("/b"))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # FastAPI warns about the duplicate
        found = problems(app.openapi())
    assert len(found) == 1
    assert found[0].startswith("duplicate operation ID same:")
    assert "GET /a/same" in found[0] and "GET /b/same" in found[0]


# --- what the API returns matches what the spec declares -----------------------------


@pytest.fixture
def client(probe_app: FastAPI) -> TestClient:
    return TestClient(probe_app, raise_server_exceptions=False)


def declared(spec: dict[str, Any], path: str, method: str, status: int) -> str | None:
    """The schema ref the spec gives that status: the explicit entry, else `default`."""
    responses = operation(spec, path, method)["responses"]
    return _ref_of(responses.get(str(status), responses["default"]))


def assert_envelope(body: dict[str, Any]) -> None:
    parsed = ErrorEnvelope.model_validate(body)
    assert parsed.model_dump(mode="json", exclude_none=True) == body


Call = Callable[[TestClient], Any]


@pytest.mark.parametrize(
    ("path", "method", "call", "status", "code"),
    [
        (
            "/v1/_probe/items/{item_id}",
            "get",
            lambda c: c.get("/v1/_probe/items/1", params={"limit": "abc"}),
            422,
            "validation_error",
        ),
        (
            "/v1/_probe/items",
            "post",
            lambda c: c.post("/v1/_probe/items", json={"name": "x"}),
            422,
            "validation_error",
        ),
        (
            "/v1/_probe/conflict",
            "get",
            lambda c: c.get("/v1/_probe/conflict"),
            409,
            "http_error",
        ),
        (
            "/v1/_probe/boom",
            "get",
            lambda c: c.get("/v1/_probe/boom"),
            500,
            "internal_error",
        ),
    ],
    ids=["query-422", "body-422", "app-error-409", "unhandled-500"],
)
def test_runtime_error_bodies_match_the_declared_schema(
    client: TestClient,
    probe_app: FastAPI,
    path: str,
    method: str,
    call: Call,
    status: int,
    code: str,
) -> None:
    response = call(client)
    assert response.status_code == status
    body = response.json()
    assert_envelope(body)
    assert body["error"]["code"] == code
    if status == 422:
        assert body["error"]["details"]
    if status == 500:
        assert "boom-sentinel" not in response.text
    assert declared(probe_app.openapi(), path, method, status) == ENVELOPE_REF


def test_the_identity_route_declares_its_errors_and_a_bearer_scheme(
    app: FastAPI,
) -> None:
    spec = app.openapi()
    me = operation(spec, "/v1/me", "get")
    assert me["operationId"] == "get_me"
    for status in ("401", "503", "default"):
        assert _ref_of(me["responses"][status]) == ENVELOPE_REF
    schemes = spec["components"]["securitySchemes"]
    assert any(
        s["type"] == "http" and s["scheme"] == "bearer" for s in schemes.values()
    )
    assert me["security"]  # the route says it needs the scheme
    # The 503 says which two things can be down, so a client can tell them apart.
    unavailable = me["responses"]["503"]["description"]
    assert "auth_unavailable" in unavailable
    assert "database_unavailable" in unavailable


# --- a stream route (T105): the 200 is `text/event-stream`, errors stay JSON ----


class ProbeEvent(BaseModel):
    kind: str


def stream_probe(app: FastAPI) -> FastAPI:
    from aibos_api.core.openapi import (
        EVENT_STREAM,
        event_stream_response,
        install_event_streams,
    )
    from fastapi.responses import StreamingResponse

    @app.get(
        "/v1/_probe/stream",
        response_class=StreamingResponse,
        openapi_extra=EVENT_STREAM,
        responses={
            **event_stream_response(ProbeEvent, "events"),
            409: {"model": ErrorEnvelope},
        },
    )
    async def probe_stream() -> StreamingResponse:
        raise AppError(ErrorCode.HTTP_ERROR, 409, "busy for tests")

    @app.get("/v1/_probe/plain-stream", response_class=StreamingResponse)
    async def probe_plain_stream() -> StreamingResponse:
        return StreamingResponse(iter([b"x"]), media_type="text/event-stream")

    install_event_streams(app)
    return app


def test_a_stream_route_declares_its_events_and_its_errors_as_json(
    app: FastAPI,
) -> None:
    spec = stream_probe(app).openapi()
    ok = operation(spec, "/v1/_probe/stream", "get")["responses"]["200"]
    assert list(ok["content"]) == ["text/event-stream"]  # no JSON claim for the 200
    assert ok["content"]["text/event-stream"]["schema"] == {
        "$ref": "#/components/schemas/ProbeEvent"
    }
    assert "x-event-stream" not in operation(spec, "/v1/_probe/stream", "get")
    assert problems(spec) == []  # every error status is still the JSON envelope
    responses = operation(spec, "/v1/_probe/stream", "get")["responses"]
    assert list(responses["409"]["content"]) == ["application/json"]
    assert list(responses["default"]["content"]) == ["application/json"]
    # A stream route that declared no event model keeps FastAPI's own output.
    plain = operation(spec, "/v1/_probe/plain-stream", "get")["responses"]
    assert "200" in plain and problems(spec) == []


def test_the_chat_send_route_of_the_real_app_declares_the_event_union(
    app: FastAPI,
) -> None:
    spec = app.openapi()
    path = "/v1/businesses/{business_id}/conversations/{conversation_id}/messages"
    send = operation(spec, path, "post")
    ok = send["responses"]["200"]["content"]
    assert list(ok) == ["text/event-stream"]
    assert ok["text/event-stream"]["schema"] == {
        "$ref": "#/components/schemas/ChatEvent"
    }
    union = spec["components"]["schemas"]["ChatEvent"]
    assert {r["$ref"].rsplit("/", 1)[1] for r in union["oneOf"]} == {
        "PartialEvent",
        "ActionEvent",
        "DoneEvent",
        "FailedEvent",
    }
    assert union["discriminator"]["propertyName"] == "type"
    for status in ("401", "404", "409", "422", "503", "default"):
        assert _ref_of(send["responses"][status]) == ENVELOPE_REF
    assert problems(spec) == []

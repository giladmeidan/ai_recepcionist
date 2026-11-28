"""The spec tells the truth about errors and has readable, unique operation IDs (T017).

`problems` is the checker: a plain function that returns what is wrong with a spec, so
the tests of its unhappy paths can assert on the text. The probe routes cover the cases
the real app has no route for yet: path, query and body input, in an included router and
straight on the app.
"""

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


def _ref_of(response: dict[str, Any]) -> str | None:
    schema = response.get("content", {}).get("application/json", {}).get("schema", {})
    ref = schema.get("$ref")
    return ref if isinstance(ref, str) else None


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
                is_error = status == "default" or (
                    status.isdigit() and int(status) >= 400
                )
                if is_error and _ref_of(response) != ENVELOPE_REF:
                    found.append(f"{where}: {status} is not ErrorEnvelope")
            if "422" in responses and "HTTPValidationError" in str(responses["422"]):
                found.append(f"{where}: HTTPValidationError response")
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

    @router.get("/conflict")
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
    assert any("HTTPValidationError" in p for p in found)
    assert any("GET /v1/_probe/items/{item_id}: no default" in p for p in found)


def test_a_route_that_overrides_default_is_named(app: FastAPI) -> None:
    @app.get("/_probe/override", responses={"default": {"description": "x"}})
    async def probe_override() -> None:
        return None

    found = problems(app.openapi())
    assert found == ["GET /_probe/override: default is not ErrorEnvelope"]


def test_an_explicit_error_status_without_the_envelope_is_named(app: FastAPI) -> None:
    @app.get("/_probe/untyped", responses={404: {"description": "x"}})
    async def probe_untyped() -> None:
        return None

    found = problems(app.openapi())
    assert found == ["GET /_probe/untyped: 404 is not ErrorEnvelope"]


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
    assert declared(probe_app.openapi(), path, method, status) == ENVELOPE_REF

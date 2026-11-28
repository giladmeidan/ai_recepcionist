"""The error envelope: one shape, stable codes, a request ID, no leaked internals."""

from collections.abc import Callable
from typing import Annotated, Any

import pytest
from aibos_api.core.errors import AppError, ErrorCode
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Payload(BaseModel):
    count: int


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=3)]
    age: Annotated[int, Field(ge=18)]

    @field_validator("name")
    @classmethod
    def _not_reserved(cls, value: str) -> str:
        if value == "root":
            raise ValueError("reserved name")
        return value


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    @app.post("/_t/payload")
    def payload(body: Payload) -> dict[str, int]:
        return {"count": body.count}

    @app.get("/_t/app-error")
    def app_error() -> None:
        raise AppError(ErrorCode.HTTP_ERROR, 409, "conflict for tests")

    @app.get("/_t/teapot")
    def teapot() -> None:
        raise HTTPException(status_code=418, detail="short and stout")

    @app.post("/_t/strict")
    def strict(body: Strict) -> None:
        return None

    @app.get("/_t/query")
    def query(n: int) -> None:
        return None

    @app.get("/_t/dict-detail")
    def dict_detail() -> None:
        raise HTTPException(status_code=409, detail={"leak": "DETAIL-SENTINEL"})

    @app.get("/_t/boom")
    def boom() -> None:
        raise RuntimeError("boom-sentinel")

    return TestClient(app, raise_server_exceptions=False)


def _error(response_json: dict[str, object]) -> dict[str, object]:
    assert set(response_json) == {"error"}
    error = response_json["error"]
    assert isinstance(error, dict)
    return error


def _details(response_json: dict[str, object]) -> list[dict[str, Any]]:
    details = _error(response_json)["details"]
    assert isinstance(details, list)
    return details


def test_envelope_on_unknown_route(client: TestClient) -> None:
    response = client.get("/nope")
    assert response.status_code == 404
    error = _error(response.json())
    assert error["code"] == "not_found"
    assert error["request_id"] == response.headers["x-request-id"]
    assert isinstance(error["message"], str)
    assert "details" not in error


def test_envelope_on_wrong_method(client: TestClient) -> None:
    response = client.post("/health")
    assert response.status_code == 405
    assert _error(response.json())["code"] == "method_not_allowed"
    assert "GET" in response.headers["allow"]


def test_error_validation_lists_loc_msg_type_and_never_echoes_input(
    client: TestClient,
) -> None:
    response = client.post("/_t/payload", json={"count": "typed-sentinel"})
    assert response.status_code == 422
    error = _error(response.json())
    assert error["code"] == "validation_error"
    details = error["details"]
    assert isinstance(details, list) and details
    assert all(set(item) == {"loc", "msg", "type"} for item in details)
    assert details[0]["loc"] == ["body", "count"]
    assert "typed-sentinel" not in response.text


def test_error_validation_on_malformed_json_never_echoes_the_body(
    client: TestClient,
) -> None:
    response = client.post(
        "/_t/payload",
        content='{"count": malformed-sentinel',
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422
    assert _error(response.json())["code"] == "validation_error"
    assert "malformed-sentinel" not in response.text


def test_error_app_error_keeps_its_status_and_code(client: TestClient) -> None:
    response = client.get("/_t/app-error")
    assert response.status_code == 409
    error = _error(response.json())
    assert error["code"] == "http_error"
    assert error["message"] == "conflict for tests"
    assert error["request_id"] == response.headers["x-request-id"]


def test_error_other_http_exception_keeps_status_with_http_error_code(
    client: TestClient,
) -> None:
    response = client.get("/_t/teapot")
    assert response.status_code == 418
    assert _error(response.json())["code"] == "http_error"


def test_error_unexpected_exception_is_a_500_without_internals(
    client: TestClient, logged: Callable[[], list[dict[str, object]]]
) -> None:
    response = client.get("/_t/boom")
    assert response.status_code == 500
    error = _error(response.json())
    assert error["code"] == "internal_error"
    assert "boom-sentinel" not in response.text
    assert "Traceback" not in response.text
    request_id = response.headers["x-request-id"]
    assert error["request_id"] == request_id

    records = logged()
    errors = [r for r in records if r["level"] == "ERROR"]
    assert len(errors) == 1
    assert errors[0]["request_id"] == request_id
    assert "RuntimeError: boom-sentinel" in str(errors[0]["exception"])
    access = [r for r in records if r["logger"] == "aibos_api.access"]
    assert [r["status"] for r in access] == [500]


def test_error_validation_constraint_errors_drop_ctx_and_input(
    client: TestClient,
) -> None:
    response = client.post("/_t/strict", json={"name": "ab", "age": 3})
    assert response.status_code == 422
    details = _details(response.json())
    assert len(details) == 2  # several errors at once
    assert {tuple(d["loc"]) for d in details} == {("body", "name"), ("body", "age")}
    assert all(set(d) == {"loc", "msg", "type"} for d in details)
    assert '"ctx"' not in response.text and '"input"' not in response.text


def test_error_validation_custom_validator_message_has_no_ctx(
    client: TestClient,
) -> None:
    response = client.post("/_t/strict", json={"name": "root", "age": 30})
    (detail,) = _details(response.json())
    assert detail["type"] == "value_error"
    assert set(detail) == {"loc", "msg", "type"}
    assert '"ctx"' not in response.text


def test_error_validation_on_a_query_parameter(client: TestClient) -> None:
    response = client.get("/_t/query", params={"n": "query-sentinel"})
    assert response.status_code == 422
    (detail,) = _details(response.json())
    assert detail["loc"] == ["query", "n"]
    assert set(detail) == {"loc", "msg", "type"}
    assert "query-sentinel" not in response.text


def test_error_non_string_http_detail_gets_the_generic_phrase(
    client: TestClient,
) -> None:
    response = client.get("/_t/dict-detail")
    assert response.status_code == 409
    assert _error(response.json())["message"] == "Conflict"
    assert "DETAIL-SENTINEL" not in response.text


def test_error_string_http_detail_is_kept_as_the_message(client: TestClient) -> None:
    response = client.get("/_t/teapot")
    assert _error(response.json())["message"] == "short and stout"

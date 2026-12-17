"""T051: request limits. The body cap (step 1) and, in later steps, the per-account
rate limits and the business cap's refusals."""

import json
from collections.abc import Callable, MutableMapping
from typing import Any
from uuid import uuid4

import pytest
from aibos_api.core.body_limit import EXEMPT, BodyLimitMiddleware, is_exempt
from aibos_api.core.errors import ErrorCode
from aibos_api.core.settings import ENV_FILE, Settings
from fastapi import FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from pydantic import ValidationError

CAP = 262144
BUSINESS = uuid4()
POLICIES = f"/v1/businesses/{BUSINESS}/brain/policies"
UPLOAD = f"/v1/businesses/{BUSINESS}/sources/files"
WEBHOOK = "/v1/webhooks/whatsapp"

Message = MutableMapping[str, Any]


def _json_of_size(size: int) -> bytes:
    """A JSON object of exactly `size` bytes."""
    overhead = len(b'{"x":""}')
    return b'{"x":"' + b"a" * (size - overhead) + b'"}'


def test_body_a_body_one_byte_over_the_cap_is_413_with_no_token_and_no_database(
    app: FastAPI,
) -> None:
    """The database URL is unreachable and no token is sent: no handler ran."""
    client = TestClient(app)
    for method, path in (("PUT", POLICIES), ("POST", "/v1/businesses")):
        response = client.request(
            method,
            path,
            content=_json_of_size(CAP + 1),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 413, path
        error = response.json()["error"]
        assert error["code"] == "request_too_large"
        assert error["request_id"] == response.headers["x-request-id"]
        assert "details" not in error


def test_body_exactly_the_cap_passes_the_middleware(app: FastAPI) -> None:
    response = TestClient(app).put(
        POLICIES,
        content=_json_of_size(CAP),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 401  # got as far as sign-in


def test_body_the_cap_is_a_setting(make_app: Callable[..., FastAPI]) -> None:
    client = TestClient(make_app(request_body_max_bytes=1024))
    headers = {"content-type": "application/json"}
    assert (
        client.put(POLICIES, content=_json_of_size(1025), headers=headers).status_code
        == 413
    )
    assert (
        client.put(POLICIES, content=_json_of_size(1024), headers=headers).status_code
        == 401
    )


def test_body_a_client_request_id_is_kept_on_a_413(app: FastAPI) -> None:
    response = TestClient(app).put(
        POLICIES, content=b"x" * (CAP + 1), headers={"X-Request-ID": "mine-123"}
    )
    assert response.status_code == 413
    assert response.headers["x-request-id"] == "mine-123"
    assert response.json()["error"]["request_id"] == "mine-123"


# --- the middleware itself, over raw ASGI: what is pulled --------------------


class _Inner:
    """An application that reads the whole body, as FastAPI does, and answers 200."""

    def __init__(self) -> None:
        self.called = False
        self.read = 0

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        self.called = True
        more = True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                break
            self.read += len(message.get("body", b""))
            more = message.get("more_body", False)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


def _scope(path: str, headers: list[tuple[bytes, bytes]], method: str = "POST") -> Any:
    return {
        "type": "http",
        "method": method,
        "path": path,
        "headers": headers,
        "state": {"request_id": "rid"},
    }


async def _run(
    inner: Any, scope: Any, chunks: Callable[[], Message]
) -> tuple[list[Message], int]:
    sent: list[Message] = []
    pulled = 0

    async def receive() -> Message:
        nonlocal pulled
        pulled += 1
        return chunks()

    async def send(message: Message) -> None:
        sent.append(message)

    await BodyLimitMiddleware(inner, max_bytes=CAP)(scope, receive, send)
    return sent, pulled


def _status(sent: list[Message]) -> int:
    return int(next(m["status"] for m in sent if m["type"] == "http.response.start"))


@pytest.mark.anyio
async def test_body_a_declared_length_over_the_cap_pulls_no_byte() -> None:
    inner = _Inner()

    def never() -> Message:
        raise AssertionError("a body byte was pulled")

    sent, pulled = await _run(
        inner,
        _scope("/v1/businesses", [(b"content-length", str(CAP + 1).encode())]),
        never,
    )
    assert _status(sent) == 413
    assert pulled == 0 and not inner.called


@pytest.mark.anyio
async def test_body_a_chunked_body_stops_being_pulled_past_the_cap() -> None:
    inner = _Inner()
    chunk = 65536

    def endless() -> Message:  # 30 MB would be 480 of these, and never ends here
        return {"type": "http.request", "body": b"x" * chunk, "more_body": True}

    sent, pulled = await _run(inner, _scope(POLICIES, []), endless)
    assert _status(sent) == 413
    assert (
        json.loads(next(m["body"] for m in sent if m["type"] == "http.response.body"))[
            "error"
        ]["code"]
        == ErrorCode.REQUEST_TOO_LARGE
    )
    assert pulled * chunk <= CAP + chunk
    # What the application says after it was refused is dropped: one answer only.
    assert sum(m["type"] == "http.response.start" for m in sent) == 1


@pytest.mark.anyio
async def test_body_a_chunked_body_of_exactly_the_cap_passes() -> None:
    inner = _Inner()
    half = CAP // 2
    parts = [
        {"type": "http.request", "body": b"x" * half, "more_body": True},
        {"type": "http.request", "body": b"x" * half, "more_body": False},
    ]

    def two() -> Message:
        return parts.pop(0)

    sent, _ = await _run(inner, _scope(POLICIES, []), two)
    assert _status(sent) == 200 and inner.read == CAP


def _always(message: Message) -> Callable[[], Message]:
    return lambda: message


@pytest.mark.anyio
async def test_body_the_two_exempt_routes_are_not_capped() -> None:
    for method, path in (("POST", UPLOAD), ("POST", WEBHOOK)):
        inner = _Inner()
        big = 3 * CAP
        body: Message = {"type": "http.request", "body": b"x" * big, "more_body": False}
        sent, _ = await _run(
            inner,
            _scope(path, [(b"content-length", str(big).encode())], method),
            _always(body),
        )
        assert _status(sent) == 200, path
        assert inner.read == big


# --- the route table ----------------------------------------------


def _concrete(path: str) -> str:
    out = path
    while "{" in out:
        start = out.index("{")
        out = out[:start] + str(uuid4()) + out[out.index("}") + 1 :]
    return out


def test_body_every_route_is_capped_but_the_two_exempt(app: FastAPI) -> None:
    exempt_seen: set[tuple[str, str]] = set()
    with_body = 0
    for route in iter_route_contexts(app.routes):
        original = route.original_route
        assert isinstance(original, APIRoute) and route.path is not None
        for method in sorted(route.methods or ()):
            concrete = _concrete(route.path)
            if is_exempt(method, concrete):
                exempt_seen.add((method, route.path))
                continue
            if original.body_field is not None:
                with_body += 1
    assert exempt_seen == set(EXEMPT)
    assert with_body > 20  # the walk found the body routes


def test_body_a_route_with_a_body_outside_the_exempt_two_is_capped(
    app: FastAPI,
) -> None:
    """The exemption compares the whole path and the method, not a prefix."""
    assert is_exempt("POST", UPLOAD) and is_exempt("POST", WEBHOOK)
    for method, path in (
        ("PUT", UPLOAD),
        ("GET", UPLOAD),
        ("POST", UPLOAD + "/x"),
        ("POST", UPLOAD + "/"),
        ("POST", f"/v1/businesses/{BUSINESS}/sources/website"),
        ("POST", f"/v1/businesses/{BUSINESS}/x/sources/files"),
        ("POST", WEBHOOK + "/x"),
        ("PUT", WEBHOOK),
        ("POST", "/v1/businesses"),
    ):
        assert not is_exempt(method, path), (method, path)


# --- the settings ----------------------------------------------

_LIMIT_SETTINGS = (
    ("request_body_max_bytes", 262144, 1024, 4194304),
    ("error_details_max_items", 50, 1, 500),
    ("error_details_max_chars", 200, 20, 2000),
    ("brain_write_rate_limit", 120, 1, 100000),
    ("brain_write_rate_window_seconds", 60, 1, 86400),
    ("publish_rate_limit", 20, 1, 100000),
    ("publish_rate_window_seconds", 600, 1, 86400),
    ("max_businesses_per_account", 10, 1, 1000),
)


def test_settings_each_request_limit_has_its_default_and_its_bounds(
    make_settings: Callable[..., Settings],
) -> None:
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    for name, default, low, high in _LIMIT_SETTINGS:
        assert getattr(make_settings(), name) == default, name
        for good in (low, high):
            assert getattr(make_settings(**{name: good}), name) == good, name
        for bad in (low - 1, high + 1):
            with pytest.raises(ValidationError, match=name):
                make_settings(**{name: bad})
        assert f"# {name.upper()}=" in example, name

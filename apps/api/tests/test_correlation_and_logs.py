import asyncio
import json
import logging
import re
import uuid
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from aibos_api.core import correlation
from aibos_api.core.correlation import (
    RequestContextMiddleware,
    bind_request_id,
    current_request_id,
    resolve_request_id,
)
from aibos_api.core.logs import configure_logging
from fastapi import FastAPI
from fastapi.testclient import TestClient

HEX32 = re.compile(r"[0-9a-f]{32}")
HEX_CHARS = frozenset("0123456789abcdef")
INVALID_IDS = [
    "bad id with spaces",
    "x" * 65,
    'say"hi',
    "line\nbreak",
    "abc\n",
    "\u00e9",
    "",
    "a/b",
]


def test_correlation_generates_a_32_hex_id_when_none_is_sent() -> None:
    assert HEX32.fullmatch(resolve_request_id(None))


@pytest.mark.parametrize("value", ["verify-abc-123", "A.b_c-9", "x" * 64])
def test_correlation_keeps_a_valid_incoming_id(value: str) -> None:
    assert resolve_request_id(value) == value


@pytest.mark.parametrize("value", INVALID_IDS)
def test_correlation_replaces_an_invalid_id(value: str) -> None:
    result = resolve_request_id(value)
    assert HEX32.fullmatch(result)
    assert result != value


def test_correlation_valid_header_is_echoed_and_logged(
    app: FastAPI, logged: Callable[[], list[dict[str, object]]]
) -> None:
    response = TestClient(app).get(
        "/health", headers={"X-Request-ID": "verify-abc-123"}
    )
    assert response.headers["x-request-id"] == "verify-abc-123"
    (line,) = logged()
    assert line["request_id"] == "verify-abc-123"


@pytest.mark.parametrize("value", ["bad id with spaces", "x" * 65, 'say"hi', "a/b"])
def test_correlation_invalid_header_is_replaced_and_never_logged(
    app: FastAPI, capsys: pytest.CaptureFixture[str], value: str
) -> None:
    response = TestClient(app).get("/health", headers={"X-Request-ID": value})
    assert HEX32.fullmatch(response.headers["x-request-id"])
    assert value not in capsys.readouterr().out


async def call_asgi(
    app: FastAPI, headers: list[tuple[bytes, bytes]], path: str = "/health"
) -> list[dict[str, Any]]:
    """Send one raw HTTP request through the app, in the caller's own task."""
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "query_string": b"",
        "headers": headers,
    }
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    await app(scope, receive, send)  # type: ignore[arg-type]
    return sent


def _id_header(sent: list[dict[str, Any]]) -> str:
    headers = dict(sent[0]["headers"])
    return str(headers[b"x-request-id"].decode())


HOSTILE_RAW_HEADERS = [
    b"evil\nsecond-line",
    b"abc\n",  # a `$`-anchored pattern would accept this trailing newline
    b"abc\r",
    b"",
    "\u00e9".encode(),
    "\u00e9".encode("latin-1"),
    b"x" * 65,
]


def _log_strings(value: object) -> Iterator[str]:
    """Every string in a parsed log record: keys and values, nested."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _log_strings(key)
            yield from _log_strings(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _log_strings(item)


def _needles(raw: bytes) -> tuple[list[str], list[str]]:
    """Forms of a hostile value that must not be logged: (substring, exact) needles.

    A form with a non-hex character cannot appear in a random hex ID, so it is searched
    as a substring. A hex-only piece (such as `abc`) could sit inside a random ID, so
    it is matched only as a whole log string, which a 32-character ID never equals.
    """
    decoded = raw.decode("latin-1")  # as the middleware decodes it
    forms = [decoded, decoded.encode("unicode_escape").decode("ascii")]
    forms += re.split(r"[\s\x00-\x1f\x7f-\x9f]+", decoded)  # control chars, spaces
    if len(decoded) > 64:
        forms.append(decoded[:64])  # a leak cut to the longest valid ID
    forms = list(dict.fromkeys(f for f in forms if f))
    substring = [f for f in forms if set(f) - HEX_CHARS]
    return substring, [f for f in forms if f not in substring]


async def assert_hostile_header_is_replaced_and_never_logged(
    app: FastAPI, logged: Callable[[], list[dict[str, object]]], raw: bytes
) -> None:
    substring, exact = _needles(raw)
    # A random 32-hex ID must never match a needle, or this test would fail at random.
    for needle in substring:
        assert set(needle) - HEX_CHARS, f"needle {needle!r} could match a hex ID"
    for needle in exact:
        assert not HEX32.fullmatch(needle), f"needle {needle!r} could be an ID"

    sent = await call_asgi(app, [(b"x-request-id", raw)])
    assert sent[0]["status"] == 200
    header_id = _id_header(sent)
    assert HEX32.fullmatch(header_id)
    assert header_id != raw.decode("latin-1")

    records = logged()
    (access,) = [r for r in records if r["logger"] == "aibos_api.access"]
    assert access["request_id"] == header_id
    texts = [text for record in records for text in _log_strings(record)]
    for needle in substring:
        assert not any(needle in text for text in texts), needle
    for needle in exact:
        assert needle not in texts


@pytest.mark.anyio
@pytest.mark.parametrize("raw", HOSTILE_RAW_HEADERS)
async def test_correlation_hostile_header_is_replaced_and_never_logged(
    app: FastAPI, logged: Callable[[], list[dict[str, object]]], raw: bytes
) -> None:
    await assert_hostile_header_is_replaced_and_never_logged(app, logged, raw)


@pytest.mark.anyio
@pytest.mark.parametrize("raw", HOSTILE_RAW_HEADERS)
async def test_correlation_hostile_header_check_holds_when_the_generated_id_has_abc(
    app: FastAPI,
    logged: Callable[[], list[dict[str, object]]],
    monkeypatch: pytest.MonkeyPatch,
    raw: bytes,
) -> None:
    # Only the correlation module's view of `uuid` is replaced, not the global module.
    forced = uuid.UUID(hex="abc" * 10 + "ab")
    monkeypatch.setattr(correlation, "uuid", SimpleNamespace(uuid4=lambda: forced))
    assert "abc" in correlation.resolve_request_id(None)
    await assert_hostile_header_is_replaced_and_never_logged(app, logged, raw)


@pytest.mark.anyio
async def test_correlation_with_two_headers_the_first_is_used(app: FastAPI) -> None:
    sent = await call_asgi(
        app, [(b"x-request-id", b"first-id"), (b"x-request-id", b"second-id")]
    )
    assert _id_header(sent) == "first-id"


def test_correlation_empty_header_over_http_gets_a_fresh_id(app: FastAPI) -> None:
    response = TestClient(app).get("/health", headers={"X-Request-ID": ""})
    assert HEX32.fullmatch(response.headers["x-request-id"])


@pytest.mark.anyio
async def test_correlation_context_is_reset_after_a_normal_request(
    app: FastAPI,
) -> None:
    # Same task as the test: a missing reset would leave the ID set here.
    await call_asgi(app, [(b"x-request-id", b"leak-check")])
    assert current_request_id() is None


@pytest.mark.anyio
async def test_correlation_context_is_reset_after_an_unhandled_exception(
    app: FastAPI,
) -> None:
    @app.get("/_t/boom")
    def boom() -> None:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await call_asgi(app, [(b"x-request-id", b"leak-check")], "/_t/boom")
    assert current_request_id() is None


def test_correlation_bind_request_id_restores_the_outer_value() -> None:
    assert current_request_id() is None
    with bind_request_id("outer"):
        with bind_request_id("inner"):
            assert current_request_id() == "inner"
        assert current_request_id() == "outer"
    assert current_request_id() is None


def test_correlation_bind_request_id_resets_when_the_block_raises() -> None:
    with pytest.raises(ValueError), bind_request_id("temp"):
        raise ValueError("x")
    assert current_request_id() is None


def test_correlation_lifespan_runs_through_the_app(app: FastAPI) -> None:
    with TestClient(app) as client:  # `with` runs startup and shutdown (lifespan scope)
        assert client.get("/health").status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize("scope_type", ["lifespan", "websocket"])
async def test_correlation_non_http_scopes_pass_through_untouched(
    capsys: pytest.CaptureFixture[str], scope_type: str
) -> None:
    seen: list[dict[str, Any]] = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        seen.append(scope)

    async def receive() -> dict[str, Any]:
        return {}

    async def send(message: Any) -> None:
        raise AssertionError("the middleware must not send for a non-HTTP scope")

    scope = {"type": scope_type}  # a lifespan scope has no headers or path
    await RequestContextMiddleware(inner)(scope, receive, send)
    assert seen == [{"type": scope_type}]
    assert capsys.readouterr().out == ""


@pytest.mark.anyio
async def test_correlation_concurrent_requests_keep_separate_ids(app: FastAPI) -> None:
    @app.get("/_t/slow")
    async def slow(delay: float) -> dict[str, str | None]:
        before = current_request_id()
        await asyncio.sleep(delay)
        return {"before": before, "after": current_request_id()}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        first, second = await asyncio.gather(
            client.get(
                "/_t/slow", params={"delay": 0.05}, headers={"X-Request-ID": "one"}
            ),
            client.get(
                "/_t/slow", params={"delay": 0.01}, headers={"X-Request-ID": "two"}
            ),
        )
    assert first.json() == {"before": "one", "after": "one"}
    assert second.json() == {"before": "two", "after": "two"}
    assert current_request_id() is None


def test_logs_access_line_has_required_keys_and_no_query_string(
    app: FastAPI, capsys: pytest.CaptureFixture[str]
) -> None:
    response = TestClient(app).get("/health?token=sentinel-q7")
    out = capsys.readouterr().out
    assert "sentinel-q7" not in out
    (line,) = [json.loads(s) for s in out.splitlines() if s]
    assert line["method"] == "GET"
    assert line["path"] == "/health"
    assert line["status"] == 200
    assert isinstance(line["duration_ms"], int | float)
    assert line["request_id"] == response.headers["x-request-id"]
    assert line["level"] == "INFO"
    assert line["logger"] == "aibos_api.access"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT[\d:.]+(\+00:00|Z)", str(line["ts"]))


def test_logs_every_record_is_one_json_object(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("INFO")
    logging.getLogger("aibos_api.t").info("multi\nline message")
    logging.getLogger("uvicorn.error").info("from uvicorn")
    try:
        raise ValueError("kaboom")
    except ValueError:
        logging.getLogger("aibos_api.t").exception("failed")
    lines = logged()
    assert [x["message"] for x in lines] == [
        "multi\nline message",
        "from uvicorn",
        "failed",
    ]
    assert all({"ts", "level", "logger", "message"} <= set(x) for x in lines)
    assert "request_id" not in lines[0]
    assert "ValueError: kaboom" in str(lines[2]["exception"])


def test_logs_configure_is_idempotent_and_uvicorn_access_is_off() -> None:
    configure_logging("INFO")
    configure_logging("DEBUG")
    ours = [h for h in logging.getLogger().handlers if getattr(h, "_aibos_json", False)]
    assert len(ours) == 1
    assert logging.getLogger().level == logging.DEBUG
    assert logging.getLogger("uvicorn.access").disabled is True
    assert logging.getLogger("uvicorn.error").handlers == []
    assert logging.getLogger("uvicorn.error").propagate is True


def test_logs_path_is_capped_and_marked_truncated(
    app: FastAPI, logged: Callable[[], list[dict[str, object]]]
) -> None:
    TestClient(app).get("/" + "A" * 3000)
    (line,) = logged()
    assert isinstance(line["path"], str) and len(line["path"]) == 512
    assert line["path_truncated"] is True
    assert line["status"] == 404


def test_logs_short_path_is_not_marked_truncated(
    app: FastAPI, logged: Callable[[], list[dict[str, object]]]
) -> None:
    TestClient(app).get("/health")
    (line,) = logged()
    assert "path_truncated" not in line


@pytest.mark.parametrize(
    ("method", "path", "status"), [("GET", "/nope", 404), ("POST", "/health", 405)]
)
def test_logs_access_line_for_routing_errors(
    app: FastAPI,
    logged: Callable[[], list[dict[str, object]]],
    method: str,
    path: str,
    status: int,
) -> None:
    response = TestClient(app).request(method, path)
    (line,) = logged()
    assert line["logger"] == "aibos_api.access"
    assert line["method"] == method
    assert line["path"] == path
    assert line["status"] == status
    assert line["request_id"] == response.headers["x-request-id"]


def test_logs_uvicorn_records_use_the_json_formatter_and_access_is_off(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    # Simulate what uvicorn's own logging config leaves behind before our factory runs.
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.addHandler(logging.StreamHandler())
        uvicorn_logger.propagate = False
    configure_logging("INFO")
    logging.getLogger("uvicorn").info("plain-uvicorn")
    logging.getLogger("uvicorn.error").info("plain-error")
    logging.getLogger("uvicorn.access").info("access-line")
    assert [(x["logger"], x["message"]) for x in logged()] == [
        ("uvicorn", "plain-uvicorn"),
        ("uvicorn.error", "plain-error"),
    ]


def test_logs_log_level_reaches_uvicorn_loggers(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    logging.getLogger("uvicorn.error").setLevel(logging.INFO)  # as uvicorn leaves it
    configure_logging("WARNING")
    logging.getLogger("uvicorn.error").info("quiet")
    logging.getLogger("uvicorn.error").warning("loud")
    assert [x["message"] for x in logged()] == ["loud"]
    configure_logging("DEBUG")
    logging.getLogger("uvicorn.error").debug("detail")
    assert [x["message"] for x in logged()] == ["detail"]


def test_logs_outbound_http_calls_never_log_their_query_string(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("DEBUG")
    transport = httpx.MockTransport(lambda request: httpx.Response(200))
    with httpx.Client(transport=transport) as client:
        client.get("https://maps.example/api?key=APIKEY-SENTINEL")
    assert "APIKEY-SENTINEL" not in json.dumps(logged())


def test_logs_fields_cannot_overwrite_the_core_keys(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("INFO")
    forged = {
        "level": "X",
        "request_id": "forged",
        "message": "forged",
        "ts": "x",
        "logger": "x",
        "exception": "forged",
        "kept": "yes",
    }
    with bind_request_id("real-id"):
        logging.getLogger("aibos_api.t").warning(
            "real message", extra={"fields": forged}
        )
    (line,) = logged()
    assert line["level"] == "WARNING"
    assert line["logger"] == "aibos_api.t"
    assert line["message"] == "real message"
    assert line["request_id"] == "real-id"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT[\d:.]+(\+00:00|Z)", str(line["ts"]))
    assert "exception" not in line  # no exception was logged
    assert line["kept"] == "yes"  # other keys still pass through

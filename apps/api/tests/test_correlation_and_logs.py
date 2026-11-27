import asyncio
import json
import logging
import re
from collections.abc import Callable

import httpx
import pytest
from aibos_api.core.correlation import current_request_id, resolve_request_id
from aibos_api.core.logs import configure_logging
from fastapi import FastAPI
from fastapi.testclient import TestClient

HEX32 = re.compile(r"[0-9a-f]{32}")
INVALID_IDS = ["bad id with spaces", "x" * 65, 'say"hi', "line\nbreak", "", "a/b"]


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


def test_correlation_newline_header_is_never_logged(
    app: FastAPI, capsys: pytest.CaptureFixture[str]
) -> None:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/health",
        "query_string": b"",
        "headers": [(b"x-request-id", b"evil\nsecond-line")],
        "state": {},
    }
    sent: list[dict[str, object]] = []

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, object]) -> None:
        sent.append(message)

    asyncio.run(app(scope, receive, send))  # type: ignore[arg-type]
    out = capsys.readouterr().out
    assert "second-line" not in out
    assert sent[0]["status"] == 200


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

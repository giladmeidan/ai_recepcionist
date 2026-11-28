import json
import re
import socket
import threading
import time
from collections.abc import Callable, Iterator

import pytest
from aibos_api.app import create_app
from aibos_api.core.settings import Settings
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

SENTINEL = "pw-sentinel"


def test_health_returns_ok(app: FastAPI) -> None:
    # The database check is overridden by the `app` fixture (it needs no database);
    # the real check is shown by tests/integration.
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["x-request-id"])


def test_health_is_the_only_public_route(app: FastAPI) -> None:
    client = TestClient(app)
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def _assert_database_unavailable(
    response_json: dict[str, object],
    header: str,
    captured: str,
) -> None:
    assert response_json == {
        "error": {
            "code": "database_unavailable",
            "message": "The database is unavailable.",
            "request_id": header,
        }
    }
    assert SENTINEL not in json.dumps(response_json)
    assert SENTINEL not in captured
    assert "127.0.0.1" not in json.dumps(response_json)


def test_health_unreachable_database_is_503_with_a_fixed_envelope(
    make_settings: Callable[..., Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    app = create_app(make_settings())  # port 1 refuses connections; no override
    # `with` runs the lifespan, which creates the engine.
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 503
    out = capsys.readouterr().out
    _assert_database_unavailable(response.json(), response.headers["x-request-id"], out)
    lines = [json.loads(x) for x in out.splitlines() if x]  # every line is JSON
    access = next(x for x in lines if x["logger"] == "aibos_api.access")
    assert access["status"] == 503
    failure = next(x for x in lines if x["logger"] == "aibos_api.health")
    assert failure["error"] == "OperationalError"  # the type only, never its text


@pytest.fixture
def silent_listener() -> Iterator[int]:
    """A TCP port that accepts connections and never answers."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(8)
    held: list[socket.socket] = []
    stop = threading.Event()

    def accept() -> None:
        server.settimeout(0.1)
        while not stop.is_set():
            try:
                held.append(server.accept()[0])
            except OSError:
                continue

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    yield int(server.getsockname()[1])
    stop.set()
    thread.join()
    for conn in held:
        conn.close()
    server.close()


def test_health_database_that_never_answers_is_503_within_five_seconds(
    make_settings: Callable[..., Settings],
    silent_listener: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    url = SecretStr(f"postgresql://u:{SENTINEL}@127.0.0.1:{silent_listener}/db")
    app = create_app(make_settings(database_url=url))
    with TestClient(app) as client:
        started = time.perf_counter()
        response = client.get("/health")
        elapsed = time.perf_counter() - started
    assert response.status_code == 503
    assert elapsed < 5  # the connect timeout (3 s) is what stops the wait
    _assert_database_unavailable(
        response.json(), response.headers["x-request-id"], capsys.readouterr().out
    )

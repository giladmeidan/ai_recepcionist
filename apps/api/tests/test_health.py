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
USER = "healthuser-sentinel"
# What the whole of `/health` may take; the product promise is 5 s.
LIMIT_SECONDS = 5
# A hard stop for the tests themselves: if a bound is removed they fail, not hang.
HARD_STOP_SECONDS = 12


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
    everything = json.dumps(response_json) + captured
    for secret in (SENTINEL, USER, "127.0.0.1", "port 1", "127.0.0.1:1"):
        assert secret not in everything


def _unreachable(make_settings: Callable[..., Settings]) -> Settings:
    url = f"postgresql://{USER}:{SENTINEL}@127.0.0.1:1/db"
    return make_settings(database_url=SecretStr(url))


def test_health_unreachable_database_is_503_with_a_fixed_envelope(
    make_settings: Callable[..., Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    app = create_app(_unreachable(make_settings))  # port 1 refuses; no override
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
    # Nothing but the fixed keys: a detail added to this record would show up here.
    assert set(failure) == {
        "ts",
        "level",
        "logger",
        "message",
        "request_id",
        "error",
    }


@pytest.fixture
def silent_listener() -> Iterator[int]:
    """A TCP port that accepts connections and never answers."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(64)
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


def _stalled_settings(make_settings: Callable[..., Settings], port: int) -> Settings:
    url = f"postgresql://{USER}:{SENTINEL}@127.0.0.1:{port}/db"
    return make_settings(database_url=SecretStr(url))


def _timed_get(
    client: TestClient, results: list[tuple[int, float, str, str]]
) -> Callable[[], None]:
    def call() -> None:
        started = time.perf_counter()
        response = client.get("/health")
        results.append(
            (
                response.status_code,
                time.perf_counter() - started,
                response.headers["x-request-id"],
                response.text,
            )
        )

    return call


def test_health_database_that_never_answers_is_503_within_five_seconds(
    make_settings: Callable[..., Settings],
    silent_listener: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = create_app(_stalled_settings(make_settings, silent_listener))
    results: list[tuple[int, float, str, str]] = []

    def scenario() -> None:
        with TestClient(app) as client:
            _timed_get(client, results)()

    # In a thread with a hard stop: without the bounds this fails instead of hanging.
    runner = threading.Thread(target=scenario, daemon=True)
    runner.start()
    runner.join(HARD_STOP_SECONDS)
    assert not runner.is_alive(), "the health check was not bounded"
    ((status, elapsed, request_id, text),) = results
    assert status == 503
    assert elapsed < LIMIT_SECONDS
    _assert_database_unavailable(json.loads(text), request_id, capsys.readouterr().out)


def test_health_twenty_concurrent_checks_against_a_silent_database_each_end_in_time(
    make_settings: Callable[..., Settings], silent_listener: int
) -> None:
    # More callers than pooled connections (5 + 10 overflow): the rest wait on the pool.
    app = create_app(_stalled_settings(make_settings, silent_listener))
    results: list[tuple[int, float, str, str]] = []

    def scenario() -> None:
        with TestClient(app) as client:
            callers = [
                threading.Thread(target=_timed_get(client, results), daemon=True)
                for _ in range(20)
            ]
            for caller in callers:
                caller.start()
            for caller in callers:
                caller.join()

    runner = threading.Thread(target=scenario, daemon=True)
    runner.start()
    runner.join(HARD_STOP_SECONDS)
    assert not runner.is_alive(), "the health checks were not bounded"
    assert len(results) == 20
    assert {status for status, *_ in results} == {503}
    assert max(elapsed for _, elapsed, *_ in results) < LIMIT_SECONDS

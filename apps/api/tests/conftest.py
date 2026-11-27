"""Shared fixtures. Unit tests are hermetic: they never read the root `.env`."""

import json
import logging
from collections.abc import Callable, Iterator

import pytest
from aibos_api.app import create_app
from aibos_api.core.settings import Settings
from fastapi import FastAPI

_ENV_KEYS = ("APP_ENV", "LOG_LEVEL", "X_REQUEST_ID")
_LOGGERS = ("", "uvicorn", "uvicorn.error", "uvicorn.access", "httpx")


@pytest.fixture(autouse=True)
def hermetic_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Drop config from the developer's shell and undo global logging changes."""
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    saved = [
        (log, log.level, list(log.handlers), log.propagate, log.disabled)
        for log in map(logging.getLogger, _LOGGERS)
    ]
    # httpx logs each TestClient call (with its URL) at INFO; that is not the API.
    logging.getLogger("httpx").disabled = True
    yield
    for log, level, handlers, propagate, disabled in saved:
        log.setLevel(level)
        log.handlers[:] = handlers
        log.propagate = propagate
        log.disabled = disabled


@pytest.fixture
def app() -> FastAPI:
    return create_app(Settings())


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def logged(capsys: pytest.CaptureFixture[str]) -> Callable[[], list[dict[str, object]]]:
    """Parse stdout as JSON lines (fails if any line is not JSON)."""

    def read() -> list[dict[str, object]]:
        return [json.loads(x) for x in capsys.readouterr().out.splitlines() if x]

    return read

"""Shared fixtures. Unit tests are hermetic: they never read the root `.env`."""

import json
import logging
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from aibos_api.app import create_app
from aibos_api.core.health import check_database
from aibos_api.core.settings import Settings
from fastapi import FastAPI
from pydantic import SecretStr

# The repository root, so a unit test can share `tests/support` (the salon the booking
# tools read) with the integration tests (`--import-mode=importlib` adds no path).
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

_ENV_KEYS = ("APP_ENV", "LOG_LEVEL", "DATABASE_URL", "SUPABASE_URL")
# Port 1 refuses connections, so a unit test that reaches for the database fails fast
# instead of touching a real one. The password is a sentinel that must never be printed.
UNREACHABLE_URL = "postgresql://u:pw-sentinel@127.0.0.1:1/db"
# The URL the local stack uses; nothing in a unit test fetches from it.
SUPABASE_TEST_URL = "http://127.0.0.1:54321"
_LOGGERS = (
    "",
    "uvicorn",
    "uvicorn.error",
    "uvicorn.access",
    "httpx",
    "httpcore",
    "httpx2",
    "httpcore2",
    "anthropic",
)


@pytest.fixture(autouse=True)
def hermetic_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Drop config from the developer's shell and undo global logging changes."""
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    saved = [
        (log, log.level, list(log.handlers), log.propagate, log.disabled)
        for log in map(logging.getLogger, _LOGGERS)
    ]
    yield
    for log, level, handlers, propagate, disabled in saved:
        log.setLevel(level)
        log.handlers[:] = handlers
        log.propagate = propagate
        log.disabled = disabled


async def _database_is_fine() -> None:
    return None


@pytest.fixture
def database_url() -> str:
    return UNREACHABLE_URL


@pytest.fixture
def make_settings() -> Callable[..., Settings]:
    """`Settings` with the unreachable test URL unless a test passes its own."""

    def build(**values: object) -> Settings:
        values.setdefault("database_url", SecretStr(UNREACHABLE_URL))
        values.setdefault("supabase_url", SUPABASE_TEST_URL)
        return Settings(**values)  # type: ignore[arg-type]

    return build


@pytest.fixture
def make_app(make_settings: Callable[..., Settings]) -> Callable[..., FastAPI]:
    """An app whose database check always passes, so a test of something else (logs,
    request IDs) needs no database. Tests of the check itself use `create_app`."""

    def build(**values: object) -> FastAPI:
        built = create_app(make_settings(**values))
        built.dependency_overrides[check_database] = _database_is_fine
        return built

    return build


@pytest.fixture
def app(make_app: Callable[..., FastAPI]) -> FastAPI:
    return make_app()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def logged(capsys: pytest.CaptureFixture[str]) -> Callable[[], list[dict[str, object]]]:
    """Parse stdout as JSON lines (fails if any line is not JSON)."""

    def read() -> list[dict[str, object]]:
        return [json.loads(x) for x in capsys.readouterr().out.splitlines() if x]

    return read

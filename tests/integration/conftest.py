"""Integration stage: real local Postgres, reached exactly as the API reaches it.

Settings come from `load_settings()` (the root `.env` plus the environment) and the
engine from `aibos_api.core.db`. If the stack is not there, the whole run stops with a
failure: an integration stage that skips is a stage that passed by doing nothing.
Only the host and port are ever printed, never the password or the full URL.
"""

from collections.abc import AsyncIterator

import psycopg
import pytest
from aibos_api.core.db import create_engine
from aibos_api.core.settings import Settings, load_settings
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine

CONNECT_SECONDS = 3


def pytest_sessionstart(session: pytest.Session) -> None:
    try:
        settings = load_settings()
    except ValidationError:
        pytest.exit(
            "integration: DATABASE_URL is not set (or is not a postgresql:// URL). "
            "Run make up, which writes it to the root .env.",
            returncode=1,
        )
    url = settings.engine_url
    try:
        with psycopg.connect(
            host=url.host,
            port=url.port,
            user=url.username,
            password=url.password,
            dbname=url.database,
            connect_timeout=CONNECT_SECONDS,
        ) as connection:
            connection.execute("select 1")
    except psycopg.Error:
        pytest.exit(
            f"integration: cannot reach Postgres at {url.host}:{url.port}. "
            "Run make up (the stack must be running).",
            returncode=1,
        )


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def settings() -> Settings:
    return load_settings()


@pytest.fixture
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    """A fresh engine per test: an engine belongs to the event loop it first used."""
    created = create_engine(settings)
    try:
        yield created
    finally:
        await created.dispose()

"""The database session against real Postgres.

These tests write no rows and run no DDL, and they assume nothing about what is in the
database. They connect as the local `postgres` superuser, so they prove connectivity
and transaction behaviour, not tenant isolation (T009's suite, with T006's role).
"""

import uuid

import pytest
from aibos_api.app import create_app
from aibos_api.core.db import SessionFactory, create_session_factory, session_scope
from aibos_api.core.settings import Settings
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.anyio


def probe_name() -> str:
    """A setting name no other run, worktree or test shares."""
    return f"aibos.t014_{uuid.uuid4().hex}"


async def read_setting(factory: SessionFactory, name: str) -> tuple[str | None, int]:
    """The setting's value (None or '' when unset) and the backend process ID."""
    async with session_scope(factory) as session:
        row = (
            await session.execute(
                text("select current_setting(:name, true), pg_backend_pid()"),
                {"name": name},
            )
        ).one()
    return row[0], row[1]


def test_health_with_the_real_settings_reports_the_database_ok(
    settings: Settings,
) -> None:
    with TestClient(create_app(settings)) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


async def test_session_scope_commits_on_a_normal_exit(engine: AsyncEngine) -> None:
    factory = create_session_factory(engine)
    name = probe_name()
    async with session_scope(factory) as session:
        pid_inside = (
            await session.execute(
                text("select pg_backend_pid(), set_config(:name, 'v', false)"),
                {"name": name},
            )
        ).one()[0]
    value, pid_after = await read_setting(factory, name)
    assert pid_after == pid_inside  # the same connection, so the setting is visible
    assert value == "v"


async def test_session_scope_rolls_back_on_an_exception(engine: AsyncEngine) -> None:
    factory = create_session_factory(engine)
    name = probe_name()
    with pytest.raises(RuntimeError, match="boom"):
        async with session_scope(factory) as session:
            await session.execute(
                text("select set_config(:name, 'v', false)"), {"name": name}
            )
            raise RuntimeError("boom")
    value, _ = await read_setting(factory, name)
    assert not value  # None or '': the session-level setting went with the rollback


async def test_a_transaction_local_setting_does_not_leak_into_the_next_transaction(
    engine: AsyncEngine,
) -> None:
    factory = create_session_factory(engine)
    name = probe_name()
    async with session_scope(factory) as session:
        pid_inside = (
            await session.execute(
                text("select pg_backend_pid(), set_config(:name, 'v', true)"),
                {"name": name},
            )
        ).one()[0]
        seen_inside = (
            await session.execute(
                text("select current_setting(:name, true)"), {"name": name}
            )
        ).scalar_one()
    assert seen_inside == "v"
    value, pid_after = await read_setting(factory, name)
    assert pid_after == pid_inside  # the same connection, and still nothing left over
    assert not value


async def test_a_failing_statement_does_not_show_its_bound_parameters(
    engine: AsyncEngine,
) -> None:
    sentinel = f"param-sentinel-{uuid.uuid4().hex}"
    factory = create_session_factory(engine)
    table = f"no_such_table_{uuid.uuid4().hex}"
    with pytest.raises(SQLAlchemyError) as excinfo:
        async with session_scope(factory) as session:
            await session.execute(
                text(f'select cast(:p as text) from "{table}"'), {"p": sentinel}
            )
    assert table in str(excinfo.value)  # it failed for the reason we meant
    assert sentinel not in str(excinfo.value)
    assert sentinel not in repr(excinfo.value)

"""The database session against real Postgres.

These tests write no rows and run no DDL, and they assume nothing about what is in the
database. They connect as the local `postgres` superuser, so they prove connectivity
and transaction behaviour, not tenant isolation (T009's suite, with T006's role).
"""

import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from aibos_api.app import create_app
from aibos_api.core.db import SessionFactory, create_session_factory, session_scope
from aibos_api.core.settings import Settings
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import QueuePool

pytestmark = pytest.mark.anyio


def pool_of(engine: AsyncEngine) -> QueuePool:
    pool = engine.sync_engine.pool
    assert isinstance(pool, QueuePool)
    return pool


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
    assert pool_of(engine).checkedout() == 0  # the connection went back to the pool
    value, pid_after = await read_setting(factory, name)
    assert pid_after == pid_inside  # the same connection, so the setting is visible
    assert value == "v"


async def test_session_scope_rolls_back_on_an_exception(engine: AsyncEngine) -> None:
    factory = create_session_factory(engine)
    name = probe_name()
    with pytest.raises(RuntimeError, match="boom"):
        async with session_scope(factory) as session:
            pid_inside = (
                await session.execute(
                    text("select pg_backend_pid(), set_config(:name, 'v', false)"),
                    {"name": name},
                )
            ).one()[0]
            raise RuntimeError("boom")
    assert pool_of(engine).checkedout() == 0  # also returned after an exception
    value, pid_after = await read_setting(factory, name)
    assert (
        pid_after == pid_inside
    )  # the same connection, so the rollback is what cleared it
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


# --- /health against a database that stalls, drops connections or comes back ---------
# These go through a proxy (the `proxy` fixture) so the real Postgres can be made to
# misbehave without touching it. Each call is run with a hard stop, so a missing bound
# fails the test instead of hanging it.


def run_bounded(scenario: Callable[[], None], seconds: float = 25) -> None:
    """Run a whole scenario in a thread with a hard stop, re-raising what it raised.

    If a bound in the code is removed, the test fails here instead of hanging.
    """
    failure: list[BaseException] = []

    def target() -> None:
        try:
            scenario()
        except BaseException as exc:  # noqa: BLE001 - re-raised below
            failure.append(exc)

    runner = threading.Thread(target=target, daemon=True)
    runner.start()
    runner.join(seconds)
    assert not runner.is_alive(), "the scenario did not finish: a timeout is missing"
    if failure:
        raise failure[0]


def get_health(client: TestClient) -> tuple[int, float]:
    started = time.perf_counter()
    status = client.get("/health").status_code
    return status, time.perf_counter() - started


def test_health_stalled_established_connection_is_503_in_time_then_recovers(
    proxy: Any,  # a FreezableProxy (conftest.py); conftest cannot be imported here
    settings_via: Callable[[int], Settings],
) -> None:
    app = create_app(settings_via(proxy.start()))

    def scenario() -> None:
        with TestClient(app) as client:
            assert get_health(client)[0] == 200  # a pooled connection now exists
            assert proxy.accepted == 1
            proxy.freeze()  # the connection stays open and goes silent
            status, elapsed = get_health(client)
            assert status == 503
            assert elapsed < 5
            proxy.thaw()
            # The cancelled connection is invalidated, not reused: this check is served
            # by a new one, and once the background cleanup ends nothing is checked out.
            assert get_health(client)[0] == 200
            assert proxy.accepted >= 2
            pool = pool_of(app.state.engine)
            deadline = time.monotonic() + 20
            while pool.checkedout() and time.monotonic() < deadline:
                time.sleep(0.1)
            assert pool.checkedout() == 0

    run_bounded(scenario)


def test_health_recovers_after_the_server_drops_every_connection(
    proxy: Any, settings_via: Callable[[int], Settings]
) -> None:
    # Like a Postgres restart: the pooled connection is dead, the next check replaces it
    # (pool_pre_ping) instead of answering 503 for a database that is up.
    app = create_app(settings_via(proxy.start()))

    def scenario() -> None:
        with TestClient(app) as client:
            assert get_health(client)[0] == 200
            proxy.kill_connections()
            assert get_health(client)[0] == 200
            assert proxy.accepted == 2

    run_bounded(scenario)


def test_health_is_503_while_the_database_is_down_and_200_once_it_is_back(
    proxy: Any, settings_via: Callable[[int], Settings]
) -> None:
    port = proxy.free_port()
    app = create_app(settings_via(port))  # nothing listens on the port yet

    def scenario() -> None:
        with TestClient(app) as client:
            assert get_health(client)[0] == 503
            proxy.start(port)
            assert get_health(client)[0] == 200

    run_bounded(scenario)

"""The statement timeout of a user transaction (T008, criteria 17 and 18).

The context statement of `user_session_scope` sets `statement_timeout` for the
transaction (ADR-017 Decision 2, T008): Supabase gives `authenticated` 8 s as a role
setting, which does not apply after `set_config('role', ...)`. These tests run on the
shared database and create nothing: they only read settings and sleep.
"""

import time
import uuid
from collections.abc import AsyncIterator
from typing import Protocol

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import (
    create_engine,
    create_session_factory,
    is_database_unavailable,
    session_scope,
)
from aibos_api.core.settings import Settings
from aibos_api.modules.identity import _auth_context
from aibos_api.modules.identity.service import (
    UserContext,
    UserSessionDep,
    user_session_scope,
)
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

pytestmark = pytest.mark.anyio


class AuthUser(Protocol):
    @property
    def id(self) -> uuid.UUID: ...
    @property
    def token(self) -> str: ...


AuthUsers = tuple[AuthUser, AuthUser]
USER = UserContext(user_id=uuid.UUID("11111111-1111-4111-8111-111111111111"))


@pytest.fixture
async def one_connection(settings: Settings) -> AsyncIterator[AsyncEngine]:
    """The API's engine settings with a pool of one: every transaction below runs on the
    same connection, so a setting that leaked would be seen by the next one."""
    from aibos_api.core import db

    engine = create_async_engine(
        settings.engine_url, hide_parameters=True, pool_size=1, max_overflow=0
    )
    db.guard_against_bypass_role(engine)
    try:
        yield engine
    finally:
        await engine.dispose()


async def setting(session: object) -> str:
    result = await session.execute(text("select current_setting('statement_timeout')"))  # type: ignore[attr-defined]
    return str(result.scalar_one())


async def test_timeout_is_set_inside_the_scope_and_gone_after_it(
    one_connection: AsyncEngine,
) -> None:
    factory = create_session_factory(one_connection)
    async with session_scope(factory) as session:
        before = await setting(session)
    async with user_session_scope(factory, USER) as session:
        inside = await setting(session)
    async with session_scope(factory) as session:
        after = await setting(session)
    print("statement_timeout before / inside / after:", before, inside, after)
    assert inside == "3s"  # T068: under the 4 s client deadline
    assert after == before == "0"  # the login role's own value again


async def test_timed_out_statement_is_57014_and_is_database_unavailable(
    one_connection: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = create_session_factory(one_connection)
    monkeypatch.setattr(_auth_context, "USER_STATEMENT_TIMEOUT", "200ms")
    started = time.perf_counter()
    with pytest.raises(OperationalError) as excinfo:
        async with user_session_scope(factory, USER) as session:
            await session.execute(text("select pg_sleep(10)"))
    elapsed = time.perf_counter() - started
    assert getattr(excinfo.value.orig, "sqlstate", None) == "57014"
    assert is_database_unavailable(excinfo.value)
    assert elapsed < 5  # not a timing test: the 57014 already shows the sleep was cut
    # The next transaction on the same pool works, and has the normal timeout again.
    monkeypatch.undo()
    async with user_session_scope(factory, USER) as session:
        assert await setting(session) == "3s"
        assert (await session.execute(text("select 1"))).scalar_one() == 1


async def test_a_route_whose_statement_times_out_answers_503_and_logs_no_sql(
    settings: Settings,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = create_app(settings)

    @app.get("/v1/probe-slow-statement")
    async def probe_slow_statement(session: UserSessionDep) -> dict[str, int]:
        await session.execute(text("select pg_sleep(10), 't008-sentinel-statement'"))
        return {"ok": 1}

    engine = create_engine(settings)
    app.state.session_factory = create_session_factory(engine)
    monkeypatch.setattr(_auth_context, "USER_STATEMENT_TIMEOUT", "200ms")
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    headers = {"Authorization": f"Bearer {auth_users[0].token}"}
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            started = time.perf_counter()
            slow = await http.get("/v1/probe-slow-statement", headers=headers)
            elapsed = time.perf_counter() - started
            monkeypatch.undo()
            after = await http.get("/v1/me", headers=headers)
    finally:
        await engine.dispose()
    out = capsys.readouterr().out
    assert slow.status_code == 503, slow.text
    assert slow.json()["error"]["code"] == "database_unavailable"
    assert elapsed < 5  # the 503 above already shows the sleep was cut short
    assert "driver_error" in out
    assert "QueryCanceled" in out
    assert "t008-sentinel-statement" not in out  # no SQL text in the log
    assert "pg_sleep" not in out
    assert after.status_code == 200, after.text

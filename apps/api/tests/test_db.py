"""Unit tests for `core.db`: how the engine is built and who owns it. No database."""

import importlib
from collections.abc import Callable
from typing import Any, Self

import pytest
from aibos_api.app import create_app
from aibos_api.core import db
from aibos_api.core.db import SessionDep, get_session
from aibos_api.core.settings import Settings
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

MODULES = [
    "identity",
    "audit",
    "llm",
    "brain",
    "proposals",
    "sources",
    "onboarding",
    "snapshots",
    "integrations",
    "tools",
    "receptionist",
    "simulation",
]


def test_db_engine_uses_the_psycopg_driver(
    make_settings: Callable[..., Settings],
) -> None:
    engine = db.create_engine(make_settings())
    assert engine.url.drivername == "postgresql+psycopg"
    assert engine.dialect.driver == "psycopg"


def test_db_engine_hides_bound_parameters_and_sets_a_connect_timeout(
    make_settings: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}
    real = create_async_engine

    def spy(*args: Any, **kwargs: Any) -> AsyncEngine:
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(db, "create_async_engine", spy)
    engine = db.create_engine(make_settings())
    assert seen["hide_parameters"] is True
    assert seen["connect_args"]["connect_timeout"] == db.CONNECT_TIMEOUT_SECONDS
    assert seen["connect_args"]["keepalives"] == 1  # a dead peer is noticed
    assert "tcp_user_timeout" in seen["connect_args"]
    assert seen["pool_timeout"] == db.POOL_TIMEOUT_SECONDS
    assert seen["pool_pre_ping"] is True  # a connection the server dropped is replaced
    assert 2 <= db.CONNECT_TIMEOUT_SECONDS <= 4
    assert db.POOL_TIMEOUT_SECONDS <= 4  # both fit under the 5 s `/health` promise
    assert engine.sync_engine.hide_parameters is True


def test_db_engine_url_repr_hides_the_password(
    make_settings: Callable[..., Settings],
) -> None:
    engine = db.create_engine(make_settings())
    assert "pw-sentinel" not in repr(engine)
    assert "pw-sentinel" not in str(engine.url)


def test_db_lifespan_creates_one_engine_and_disposes_of_it(
    make_settings: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    disposed: list[AsyncEngine] = []
    original = AsyncEngine.dispose

    async def spy(self: AsyncEngine, close: bool = True) -> None:
        disposed.append(self)
        await original(self, close)

    monkeypatch.setattr(AsyncEngine, "dispose", spy)
    app = create_app(make_settings())
    assert not hasattr(app.state, "engine")  # nothing is created before startup
    with TestClient(app):
        engine = app.state.engine
        assert isinstance(engine, AsyncEngine)
        assert isinstance(app.state.session_factory, async_sessionmaker)
        assert app.state.session_factory.kw["bind"] is engine
        assert app.state.session_factory.class_ is AsyncSession
        assert app.state.session_factory.kw["expire_on_commit"] is False
        assert disposed == []
    assert disposed == [engine]


@pytest.mark.parametrize("name", MODULES)
def test_modules_every_module_package_imports_and_has_a_docstring(name: str) -> None:
    module = importlib.import_module(f"aibos_api.modules.{name}")
    assert module.__doc__


class _FakeTransaction:
    def __init__(self, log: list[str], fail_on_commit: bool) -> None:
        self.log, self.fail_on_commit = log, fail_on_commit

    async def __aenter__(self) -> None:
        self.log.append("begin")

    async def __aexit__(self, exc_type: object, *_: object) -> None:
        if exc_type is None:
            self.log.append("commit")
            if self.fail_on_commit:
                raise RuntimeError("commit failed")
        else:
            self.log.append("rollback")


class _FakeSession:
    def __init__(self, log: list[str], fail_on_commit: bool) -> None:
        self.log, self.fail_on_commit = log, fail_on_commit

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        self.log.append("close")

    def begin(self) -> _FakeTransaction:
        return _FakeTransaction(self.log, self.fail_on_commit)


def _app_with_fake_session(log: list[str], fail_on_commit: bool) -> FastAPI:
    app = FastAPI()
    app.state.session_factory = lambda: _FakeSession(log, fail_on_commit)

    @app.get("/via-session-dep")
    async def via_session_dep(session: SessionDep) -> dict[str, bool]:
        log.append("handler")
        return {"ok": True}

    @app.get("/via-plain-depends")
    async def via_plain_depends(
        session: Any = Depends(get_session),  # noqa: B008
    ) -> dict[str, bool]:
        log.append("handler")
        return {"ok": True}

    return app


def test_db_session_dep_a_failed_commit_is_an_error_not_a_2xx() -> None:
    log: list[str] = []
    client = TestClient(
        _app_with_fake_session(log, True), raise_server_exceptions=False
    )
    response = client.get("/via-session-dep")
    assert response.status_code == 500
    assert log == ["begin", "handler", "commit", "close"]


def test_db_session_dep_success_is_a_200_after_the_commit() -> None:
    log: list[str] = []
    client = TestClient(_app_with_fake_session(log, False))
    assert client.get("/via-session-dep").status_code == 200
    assert log == ["begin", "handler", "commit", "close"]


def test_db_a_plain_get_session_dependency_commits_after_the_response_is_sent() -> None:
    # Why `SessionDep` exists: this is the behaviour it avoids (FastAPI 0.165). If a
    # FastAPI upgrade changes it, this test says so and the README note can go.
    log: list[str] = []
    client = TestClient(
        _app_with_fake_session(log, True), raise_server_exceptions=False
    )
    assert client.get("/via-plain-depends").status_code == 200

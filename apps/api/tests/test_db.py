"""Unit tests for `core.db`: how the engine is built and who owns it. No database."""

import importlib
from collections.abc import Callable
from typing import Any

import pytest
from aibos_api.app import create_app
from aibos_api.core import db
from aibos_api.core.settings import Settings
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
    assert seen["connect_args"] == {"connect_timeout": db.CONNECT_TIMEOUT_SECONDS}
    assert 2 <= db.CONNECT_TIMEOUT_SECONDS <= 4  # `/health` must answer within 5 s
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

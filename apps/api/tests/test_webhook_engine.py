"""Which engines the application builds, and for whom (T043 D2, ADR-044 decision 2).

The API serves signed-in users on `DATABASE_URL` (`aibos_api`), which can no longer
become the job role. The webhook door is the one part of it that opens a job scope, so
it gets an engine of its own on `WORKER_DATABASE_URL`, built only where the webhook is
on.
No database: engines are lazy and the startup check is a spy."""

from collections.abc import Callable
from typing import Any

import pytest
from aibos_api import app as app_module
from aibos_api.app import create_app
from aibos_api.core import db
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.settings import Settings, WorkerDatabaseUrlMissing
from aibos_api.modules.channels import WHATSAPP_TURN
from aibos_api.modules.channels.door import DatabaseDoor
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

# Placeholders put together here, so no line of this file reads as a credential pair to
# a secret scanner (a false positive on PR 179, R6). Nothing connects to them.
API_NAME = "engine-a"
WORKER_NAME = "engine-w"
SENTINEL = "sentinel-" + "x1"
API_URL = f"postgresql://{API_NAME}:{SENTINEL}@127.0.0.1:1/db"
WORKER_URL = f"postgresql://{WORKER_NAME}:{SENTINEL}@127.0.0.1:1/db"


class Seen:
    """What the app built: each engine with its login, each startup check, each
    disposal."""

    def __init__(self) -> None:
        self.engines: list[tuple[str, AsyncEngine]] = []
        self.checked: list[tuple[str, str]] = []
        self.disposed: list[AsyncEngine] = []


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> Seen:
    seen = Seen()
    real_create = db.create_engine
    real_dispose = AsyncEngine.dispose

    def create(
        settings: Settings, *, login: str = "api", connections: int | None = None
    ) -> AsyncEngine:
        engine = real_create(settings, login=login, connections=connections)  # type: ignore[arg-type]
        seen.engines.append((login, engine))
        return engine

    async def check(engine: AsyncEngine, login: str = "api") -> None:
        user = engine.url.username
        assert user is not None
        seen.checked.append((login, user))

    async def dispose(self: AsyncEngine, close: bool = True) -> None:
        seen.disposed.append(self)
        await real_dispose(self, close)

    monkeypatch.setattr(app_module, "create_engine", create)
    monkeypatch.setattr(app_module, "check_role_at_startup", check)
    monkeypatch.setattr(AsyncEngine, "dispose", dispose)
    return seen


def settings_with(make_settings: Callable[..., Settings], **values: Any) -> Settings:
    values.setdefault("database_url", SecretStr(API_URL))
    return make_settings(**values)


def webhook_on(**more: Any) -> dict[str, Any]:
    return {
        "whatsapp_webhook_enabled": True,
        "whatsapp_app_secret": SecretStr("unit-test-app-secret"),
        "whatsapp_verify_token": SecretStr("unit-test-verify-token"),
        **more,
    }


def test_with_the_webhook_off_the_app_builds_no_engine_on_the_workers_login(
    make_settings: Callable[..., Settings], seen: Seen
) -> None:
    """Even where `.env` holds the worker's URL (`make up` writes it)."""
    settings = settings_with(make_settings, worker_database_url=SecretStr(WORKER_URL))
    with TestClient(create_app(settings, jobs=InMemoryJobQueue([WHATSAPP_TURN]))) as c:
        assert c.app.state.webhook_door is None  # type: ignore[attr-defined]
    assert [login for login, _ in seen.engines] == ["api"]
    assert seen.checked == [("api", API_NAME)]


def test_the_webhook_off_needs_no_worker_url_at_all(
    make_settings: Callable[..., Settings], seen: Seen
) -> None:
    with TestClient(create_app(settings_with(make_settings))):
        pass
    assert [login for login, _ in seen.engines] == ["api"]


def test_with_the_webhook_on_one_engine_on_the_workers_login_serves_only_the_door(
    make_settings: Callable[..., Settings], seen: Seen
) -> None:
    settings = settings_with(
        make_settings, **webhook_on(worker_database_url=SecretStr(WORKER_URL))
    )
    with TestClient(create_app(settings, jobs=InMemoryJobQueue([WHATSAPP_TURN]))) as c:
        door = c.app.state.webhook_door  # type: ignore[attr-defined]
        api_engine = c.app.state.engine  # type: ignore[attr-defined]
        assert isinstance(door, DatabaseDoor)
        assert [login for login, _ in seen.engines] == ["api", "worker"]
        (_, first), (_, second) = seen.engines
        assert api_engine is first and first is not second
        # The door's sessions and job scope are on the worker's engine, not the API's.
        assert door._factory.kw["bind"] is second
        assert second.url.username == WORKER_NAME
        assert api_engine.url.username == API_NAME
        # The user routes' session factory stays on the API's.
        assert c.app.state.session_factory.kw["bind"] is first  # type: ignore[attr-defined]
    # Each engine is checked once, by its own rule: the API's switch check never runs
    # on the door's login (the worker may become the job role; the API may not).
    assert seen.checked == [("api", API_NAME), ("worker", WORKER_NAME)]
    assert {id(e) for _, e in seen.engines} <= {id(e) for e in seen.disposed}


def test_a_door_that_was_handed_over_builds_no_engine_on_the_workers_login(
    make_settings: Callable[..., Settings], seen: Seen
) -> None:
    class Door:
        async def connection_for(self, provider: str, account_id: str) -> None:
            return None

        def business_session(self, business_id: Any) -> Any:
            raise AssertionError("not used")

    settings = settings_with(make_settings, **webhook_on())
    with TestClient(
        create_app(
            settings, jobs=InMemoryJobQueue([WHATSAPP_TURN]), webhook_door=Door()
        )
    ):
        pass
    assert [login for login, _ in seen.engines] == ["api"]


def test_the_webhook_on_without_the_workers_login_does_not_start(
    make_settings: Callable[..., Settings], seen: Seen
) -> None:
    """A fixed line, no URL, and never a fall back to `DATABASE_URL`."""
    settings = settings_with(make_settings, **webhook_on())
    with (
        pytest.raises(WorkerDatabaseUrlMissing) as raised,
        TestClient(create_app(settings)),
    ):
        pass
    assert "postgresql" not in str(raised.value) and SENTINEL not in str(raised.value)
    assert [login for login, _ in seen.engines] == ["api"]  # no door was made


def test_the_listener_builds_and_checks_no_engine_on_the_apis_login(
    monkeypatch: pytest.MonkeyPatch,
    make_settings: Callable[..., Settings],
    seen: Seen,
) -> None:
    """S8: the one process the internet can reach serves a single path, which uses the
    door on the worker's login. It holds the worker's login and nothing of the API's
    (`DATABASE_URL` is read by the settings and never connected to)."""
    settings = settings_with(
        make_settings,
        **webhook_on(worker_database_url=SecretStr(WORKER_URL), app_env="local"),
    )
    monkeypatch.setenv("APP_ENV", "local")  # the model's own settings have defaults
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setattr(app_module, "load_settings", lambda: settings)
    listener = app_module.create_webhook_listener()
    inner: Any = listener.inner
    with TestClient(inner):
        assert isinstance(inner.state.webhook_door, DatabaseDoor)
        assert inner.state.engine is None and inner.state.session_factory is None
    assert [login for login, _ in seen.engines] == ["worker"]
    assert seen.checked == [("worker", WORKER_NAME)]
    assert {id(e) for _, e in seen.engines} <= {id(e) for e in seen.disposed}

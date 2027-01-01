"""Unit tests for `core.db`: how the engine is built and who owns it. No database."""

import importlib
from collections.abc import Callable
from typing import Any, Self

import psycopg
import pytest
import sqlalchemy.exc
from aibos_api.app import create_app
from aibos_api.core import db
from aibos_api.core.db import SessionDep, get_session
from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.settings import Settings, WorkerDatabaseUrlMissing
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from psycopg import errors as pg_errors
from pydantic import SecretStr
from sqlalchemy import event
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
    # Without a size, the library's (the scripts'); with one, exactly that many.
    assert "pool_size" not in seen and "max_overflow" not in seen
    db.create_engine(make_settings(), connections=18)
    assert (seen["pool_size"], seen["max_overflow"]) == (18, 0)
    assert engine.sync_engine.hide_parameters is True


def test_db_the_api_s_two_engines_open_at_most_what_the_settings_say(
    make_settings: Callable[..., Settings], database_url: str
) -> None:
    """T383: the requests' engine and the webhook door's, with no overflow."""
    app = create_app(
        make_settings(
            api_database_connections=7,
            api_webhook_connections=3,
            whatsapp_webhook_enabled=True,
            whatsapp_app_secret=SecretStr("secret"),
            whatsapp_verify_token=SecretStr("token"),
            worker_database_url=SecretStr(database_url),
        )
    )
    with TestClient(app):
        door = app.state.webhook_door._factory.kw["bind"]
        for engine, size in ((app.state.engine, 7), (door, 3)):
            pool = engine.sync_engine.pool
            assert (pool.size(), pool._max_overflow) == (size, 0)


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


# --- T007: the role guard (criteria 19 to 21), the decision and its wiring ----------


def facts(**changes: Any) -> db.RoleFacts:
    base: dict[str, Any] = {
        "name": "aibos_api",
        "is_superuser": False,
        "bypasses_rls": False,
        "can_set_bypass_role": False,
    }
    return db.RoleFacts(**{**base, **changes})


def test_role_guard_a_plain_login_is_accepted() -> None:
    assert db.bypass_refusal(facts()) is None


@pytest.mark.parametrize(
    "changes",
    [
        {"is_superuser": True},
        {"bypasses_rls": True},
        {"can_set_bypass_role": True},  # e.g. `authenticator`, which can switch role
        {"is_superuser": True, "bypasses_rls": True, "can_set_bypass_role": True},
    ],
)
def test_role_guard_each_way_to_bypass_rls_is_refused(changes: dict[str, bool]) -> None:
    message = db.bypass_refusal(facts(name="some_login", **changes))
    assert message is not None
    assert "Row-Level Security" in message
    assert "make up" in message
    assert "some_login" in message  # the role may be named


class _FakeCursor:
    """Answers each query with its own row, as the real database does (T044)."""

    def __init__(
        self,
        login_row: tuple[Any, ...] | None,
        role_row: tuple[Any, ...] | None,
        log: list[str],
        member_of: str | None = None,
    ) -> None:
        self.login_row, self.role_row, self.log = login_row, role_row, log
        self.member_of = member_of  # a role the login is a member of (API check)
        self._last = ""

    def execute(self, sql: str) -> None:
        self._last = sql
        self.log.append("execute")

    def fetchone(self) -> tuple[Any, ...] | None:
        if self._last == db._API_SWITCH_QUERY:
            return None if self.member_of is None else (self.member_of,)
        return self.login_row if self._last == db._LOGIN_QUERY else self.role_row

    def close(self) -> None:
        self.log.append("cursor-close")


class _FakeDbapiConnection:
    def __init__(
        self,
        row: tuple[Any, ...] | None,
        login_row: tuple[Any, ...] | None = ("aibos_api", "aibos_api"),
        member_of: str | None = None,
    ) -> None:
        self.row, self.login_row, self.member_of = row, login_row, member_of
        self.log: list[str] = []

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self.login_row, self.row, self.log, self.member_of)

    def rollback(self) -> None:
        self.log.append("rollback")

    def close(self) -> None:
        self.log.append("close")


def test_role_guard_the_connect_check_leaves_no_transaction_open() -> None:
    connection = _FakeDbapiConnection(("aibos_api", False, False, False))
    db.refuse_bypass_role(connection, None)
    # the login query, the role query and the membership query, on one cursor
    assert connection.log == [
        "execute",
        "execute",
        "execute",
        "cursor-close",
        "rollback",
    ]


def test_role_guard_the_connect_check_raises_and_closes_a_bypass_connection() -> None:
    connection = _FakeDbapiConnection(("postgres", True, False, False))
    with pytest.raises(db.UnsafeDatabaseRole, match="postgres") as excinfo:
        db.refuse_bypass_role(connection, None)
    assert "close" in connection.log
    assert "make up" in str(excinfo.value)


def test_role_guard_a_missing_role_row_is_refused() -> None:
    # No row for `current_user` means the check cannot tell: do not guess "fine".
    with pytest.raises(db.UnsafeDatabaseRole):
        db.refuse_bypass_role(_FakeDbapiConnection(None), None)


def test_role_guard_every_engine_the_app_creates_has_the_connect_check(
    make_settings: Callable[..., Settings],
) -> None:
    engine = db.create_engine(make_settings())
    assert event.contains(engine.sync_engine, "connect", db.refuse_bypass_role)


def test_role_guard_the_app_refuses_to_start_when_the_check_refuses(
    make_settings: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuse(engine: AsyncEngine) -> None:
        raise db.UnsafeDatabaseRole("the role can bypass Row-Level Security")

    monkeypatch.setattr("aibos_api.app.check_role_at_startup", refuse)
    app = create_app(make_settings())
    with pytest.raises(db.UnsafeDatabaseRole), TestClient(app):
        pass


def test_role_guard_the_app_starts_when_the_database_is_unreachable(
    make_settings: Callable[..., Settings],
) -> None:
    # T014's promise: `/health` reports a down database, so the app must start.
    app = create_app(make_settings())
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"


def test_role_guard_health_reports_a_refused_connection_as_503(
    make_settings: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    from aibos_api.core import health

    async def refuse(factory: Any) -> None:
        raise db.UnsafeDatabaseRole("the role can bypass Row-Level Security")

    monkeypatch.setattr(health, "_select_one", refuse)
    with TestClient(create_app(make_settings())) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"


# --- T030: which failures mean "the database is unavailable" -------------------------


def _wrapped(error: Exception, *, invalidated: bool = False) -> Exception:
    """`error` wrapped the way SQLAlchemy wraps what the driver raises."""
    return sqlalchemy.exc.DBAPIError.instance(
        "select 1", None, error, psycopg.Error, connection_invalidated=invalidated
    )


# (id, exception, is the database unavailable). Builds lazily so one bad row does not
# stop the module from importing.
CLASSIFIER_ROWS: list[tuple[str, Callable[[], BaseException], bool]] = [
    ("operational-no-sqlstate", lambda: _wrapped(psycopg.OperationalError("x")), True),
    ("08006-connection-failure", lambda: _wrapped(pg_errors.ConnectionFailure()), True),
    ("53300-too-many", lambda: _wrapped(pg_errors.TooManyConnections()), True),
    ("57014-query-canceled", lambda: _wrapped(pg_errors.QueryCanceled()), True),
    ("57P01-admin-shutdown", lambda: _wrapped(pg_errors.AdminShutdown()), True),
    ("57P03-cannot-connect", lambda: _wrapped(pg_errors.CannotConnectNow()), True),
    (
        "invalidated-interface-error",
        lambda: _wrapped(psycopg.InterfaceError("x"), invalidated=True),
        True,
    ),
    ("unsafe-database-role", lambda: db.UnsafeDatabaseRole("x"), True),
    ("pool-timeout", lambda: sqlalchemy.exc.TimeoutError("x"), True),
    ("transaction-deadline", lambda: db.TransactionDeadlineExceeded("x"), True),
    ("40P01-deadlock", lambda: _wrapped(pg_errors.DeadlockDetected()), False),
    ("40001-serialization", lambda: _wrapped(pg_errors.SerializationFailure()), False),
    ("55P03-lock-not-available", lambda: _wrapped(pg_errors.LockNotAvailable()), False),
    (
        "42501-insufficient-privilege",
        lambda: _wrapped(pg_errors.InsufficientPrivilege()),
        False,
    ),
    ("42P01-undefined-table", lambda: _wrapped(pg_errors.UndefinedTable()), False),
    ("23505-unique-violation", lambda: _wrapped(pg_errors.UniqueViolation()), False),
    ("22012-division-by-zero", lambda: _wrapped(pg_errors.DivisionByZero()), False),
    (
        "25P03-idle-in-transaction-timeout",
        lambda: _wrapped(pg_errors.IdleInTransactionSessionTimeout()),
        False,
    ),
    (
        "interface-error-not-invalidated",
        lambda: _wrapped(psycopg.InterfaceError()),
        False,
    ),
    ("builtin-timeout-error", lambda: TimeoutError("x"), False),
    ("connection-error", lambda: ConnectionError("x"), False),
    ("os-error", lambda: OSError("x"), False),
    ("runtime-error", lambda: RuntimeError("x"), False),
    ("app-error", lambda: AppError(ErrorCode.NOT_FOUND, 404, "x"), False),
]


@pytest.mark.parametrize(
    ("build", "expected"),
    [pytest.param(b, e, id=i) for i, b, e in CLASSIFIER_ROWS],
)
def test_db_database_unavailable_classifier(
    build: Callable[[], BaseException], expected: bool
) -> None:
    assert db.is_database_unavailable(build()) is expected


# --- T043: the two logins' switch rules (ADR-044 decision 4) -----------------------


def test_switch_guard_the_api_login_is_refused_for_another_role_only() -> None:
    assert db.api_switch_refusal("aibos_api", None) is None
    message = db.api_switch_refusal("some_login", "some_job_role")
    assert message is not None
    assert "some_login" in message and "some_job_role" in message
    assert "make up" in message


def test_switch_guard_the_worker_login_is_refused_only_when_it_can_become_a_user() -> (
    None
):
    assert db.worker_switch_refusal("aibos_worker", False) is None
    message = db.worker_switch_refusal("some_login", True)
    assert message is not None
    assert "some_login" in message and "authenticated" in message
    assert "WORKER_DATABASE_URL" in message


def test_switch_guard_a_worker_engine_checks_its_connections_further_than_the_api() -> (
    None
):
    log: list[str] = []

    class Cursor(_FakeCursor):
        def fetchone(self) -> tuple[Any, ...] | None:
            if self._last == db._WORKER_SWITCH_QUERY:
                return (True,)  # this login can become `authenticated`
            return super().fetchone()

    class Connection(_FakeDbapiConnection):
        def cursor(self) -> _FakeCursor:
            return Cursor(self.login_row, self.row, log)

    plain = ("aibos_api", False, False, False)
    asked: list[str] = []

    class Asking(Cursor):
        def execute(self, sql: str) -> None:
            asked.append(sql)
            super().execute(sql)

    class Watching(Connection):
        def cursor(self) -> _FakeCursor:
            return Asking(self.login_row, self.row, log)

    # The API's check asks its own question (a membership other than `authenticated`),
    # never the worker's; the worker's asks the worker's and refuses.
    db.refuse_bypass_role(Watching(plain), None)
    assert db._API_SWITCH_QUERY in asked and db._WORKER_SWITCH_QUERY not in asked
    asked.clear()
    with pytest.raises(db.UnsafeDatabaseRole, match="authenticated"):
        db.refuse_bypass_or_user_role(Watching(plain), None)
    assert db._WORKER_SWITCH_QUERY in asked and db._API_SWITCH_QUERY not in asked


def test_switch_guard_the_api_check_refuses_a_member_of_the_job_role() -> None:
    row = ("aibos_api", False, False, False)
    db.refuse_bypass_role(_FakeDbapiConnection(row), None)  # a member of nothing else
    connection = _FakeDbapiConnection(row, member_of="aibos_job")
    with pytest.raises(db.UnsafeDatabaseRole, match="aibos_job") as refused:
        db.refuse_bypass_role(connection, None)
    assert "close" in connection.log  # the connection is closed, never served
    assert "postgresql" not in str(refused.value)


def test_switch_guard_both_questions_ask_for_a_membership_not_the_set_right() -> None:
    """S6: a grant with `inherit true, set false` gives a login the other role's table
    rights and policies, so each guard asks `MEMBER` (any membership), never `SET`.
    The catalog cases with stand-in roles are in
    `tests/integration/test_worker_login.py`
    (`test_an_inherit_only_grant_is_refused_by_both_guards`)."""
    for query in (db._API_SWITCH_QUERY, db._WORKER_SWITCH_QUERY):
        assert "'MEMBER'" in query and "'SET'" not in query


def test_switch_guard_a_worker_engine_has_its_own_connect_check_and_url(
    make_settings: Callable[..., Settings],
) -> None:
    worker = SecretStr("postgresql://aibos_worker:pw@127.0.0.1:1/db")
    engine = db.create_engine(make_settings(worker_database_url=worker), login="worker")
    assert engine.url.username == "aibos_worker"
    assert event.contains(engine.sync_engine, "connect", db.refuse_bypass_or_user_role)
    assert not event.contains(engine.sync_engine, "connect", db.refuse_bypass_role)
    api = db.create_engine(make_settings())
    assert not event.contains(api.sync_engine, "connect", db.refuse_bypass_or_user_role)


def test_switch_guard_a_worker_engine_without_the_url_fails_with_fixed_text(
    make_settings: Callable[..., Settings],
) -> None:
    with pytest.raises(WorkerDatabaseUrlMissing, match="WORKER_DATABASE_URL"):
        db.create_engine(make_settings(), login="worker")

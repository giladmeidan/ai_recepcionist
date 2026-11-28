"""T044: the API engine refuses a login that runs as another role (`session_user`
differs from `current_user`), on real Postgres.

A "disguised login" is a throwaway login `t044_<hex>` granted a throwaway target role
`t044_<hex>` `with set true`, connecting with `options=-c role=<target>` added to the
real `DATABASE_URL`. Neither role is `aibos_api`; nothing here grants to or joins a
real role. Both roles are dropped in a `finally`. The login helper is a copy (test
modules do not import each other).
"""

import logging
import secrets
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
import psycopg
import pytest
from aibos_api.app import create_app
from aibos_api.core import db
from aibos_api.core.db import UnsafeDatabaseRole, create_engine
from aibos_api.core.settings import Settings
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

AdminSql = Callable[[str], list[str]]


class MakeDisguised(Protocol):
    def __call__(self, login_options: str = "") -> "Disguised": ...


MEMBERSHIPS = (
    "select string_agg(m.rolname || '<-' || g.rolname, ',' "
    "order by m.rolname, g.rolname) "
    "from pg_auth_members am join pg_roles m on m.oid = am.member "
    "join pg_roles g on g.oid = am.roleid "
    "where m.rolname = 'aibos_api' or g.rolname = 'aibos_api'"
)


@dataclass
class Disguised:
    login: str
    target: str
    password: str
    settings: Settings
    plain: Settings  # the same login with no role option

    def conninfo(self, **extra: Any) -> dict[str, Any]:
        url = self.settings.engine_url
        return {
            "host": url.host,
            "port": url.port,
            "user": self.login,
            "password": self.password,
            "dbname": url.database,
            "connect_timeout": 3,
            **extra,
        }


def _with_url(settings: Settings, url: Any) -> Settings:
    value = SecretStr(url.render_as_string(hide_password=False))
    return settings.model_copy(update={"database_url": value})


@pytest.fixture
def make_disguised(admin_sql: AdminSql, settings: Settings) -> Iterator[MakeDisguised]:
    made: list[str] = []  # in creation order: target, login, ...

    def make(login_options: str = "") -> Disguised:
        target = f"t044_{secrets.token_hex(4)}"
        login = f"t044_{secrets.token_hex(4)}"
        password = secrets.token_hex(16)
        admin_sql(f"create role {target} nologin")
        made.append(target)
        admin_sql(f"create role {login} login {login_options} password '{password}'")
        made.append(login)
        admin_sql(f"grant {target} to {login} with set true")
        plain_url = settings.engine_url.set(username=login, password=password)
        url = plain_url.update_query_dict({"options": f"-c role={target}"})
        return Disguised(
            login,
            target,
            password,
            _with_url(settings, url),
            _with_url(settings, plain_url),
        )

    try:
        yield make
    finally:
        for name in reversed(made):  # logins first, then their targets
            admin_sql(f"drop role if exists {name}")


def assert_no_secret(
    secret: str, error: BaseException, caplog: pytest.LogCaptureFixture
) -> None:
    texts = list(caplog.messages) + [r.exc_text or "" for r in caplog.records]
    link: BaseException | None = error
    seen: list[BaseException] = []
    while link is not None and link not in seen:
        seen.append(link)
        texts += [str(link), repr(link)]
        link = link.__cause__ or link.__context__
    assert all(secret not in part for part in texts)
    assert all("postgresql://" not in part for part in texts)


# AC 3 and AC 8: startup refuses a disguised login ---


def test_startup_refuses_a_disguised_login(
    make_disguised: MakeDisguised, caplog: pytest.LogCaptureFixture
) -> None:
    d = make_disguised()
    with (
        caplog.at_level(logging.DEBUG),
        pytest.raises(UnsafeDatabaseRole) as raised,
        TestClient(create_app(d.settings)),
    ):
        pytest.fail("the app started")  # pragma: no cover
    message = str(raised.value)
    assert f"'{d.login}'" in message and f"'{d.target}'" in message
    assert "running as the role" in message
    assert "make up" in message
    assert_no_secret(d.password, raised.value, caplog)


# AC 4: the real hazard ---


def test_a_bypassrls_login_disguised_as_a_plain_role_is_refused(
    make_disguised: MakeDisguised,
) -> None:
    d = make_disguised("bypassrls")
    # Control: the old check alone says "fine" about this connection.
    with psycopg.connect(**d.conninfo(options=f"-c role={d.target}")) as raw:
        who = raw.execute("select session_user::text, current_user::text").fetchone()
        facts = raw.execute(db._ROLE_QUERY).fetchone()
    assert who == (d.login, d.target)
    assert facts == (d.target, False, False, False)
    # The login really is privileged: without the option the role check refuses it.
    with psycopg.connect(**d.conninfo()) as plain:
        privileged = plain.execute(db._ROLE_QUERY).fetchone()
    assert privileged is not None and privileged[2] is True
    # With the new check the engine refuses it.
    with (
        pytest.raises(UnsafeDatabaseRole, match="running as the role"),
        TestClient(create_app(d.settings)),
    ):
        pytest.fail("the app started")  # pragma: no cover


# AC 5, AC 8: every new pooled connection is refused ---


@pytest.mark.anyio
async def test_every_new_connection_is_refused_and_the_pool_is_left_empty(
    make_disguised: MakeDisguised, caplog: pytest.LogCaptureFixture
) -> None:
    d = make_disguised()
    engine = create_engine(d.settings)
    try:
        with caplog.at_level(logging.DEBUG):
            errors: list[UnsafeDatabaseRole] = []
            for _ in range(2):
                with pytest.raises(UnsafeDatabaseRole) as raised:
                    async with engine.connect():
                        pytest.fail("connected")  # pragma: no cover
                errors.append(raised.value)
        assert engine.pool.checkedout() == 0  # type: ignore[attr-defined]
        for error in errors:
            assert_no_secret(d.password, error, caplog)
    finally:
        await engine.dispose()


# AC 6: /health maps the refusal to 503 database_unavailable ---


@pytest.mark.anyio
async def test_health_answers_503_database_unavailable_on_a_refused_engine(
    make_disguised: MakeDisguised,
) -> None:
    d = make_disguised()
    engine = create_engine(d.settings)
    try:
        app = create_app(d.settings)  # no lifespan: the engine below is the only one
        app.state.session_factory = db.create_session_factory(engine)
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            response = await http.get("/health")
    finally:
        await engine.dispose()
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"


# AC 7: the normal login still works ---


@pytest.mark.anyio
async def test_the_real_login_runs_as_itself(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        row = (
            await connection.execute(
                text("select session_user::text, current_user::text")
            )
        ).one()
    assert tuple(row) == ("aibos_api", "aibos_api")


# A role setting stored on the login is seen too (optional case) ---


def test_a_role_setting_stored_on_the_login_is_refused_too(
    make_disguised: MakeDisguised, admin_sql: AdminSql
) -> None:
    d = make_disguised()
    admin_sql(f"alter role {d.login} set role = '{d.target}'")  # no URL option
    with (
        pytest.raises(UnsafeDatabaseRole, match="running as the role"),
        TestClient(create_app(d.plain)),
    ):
        pytest.fail("the app started")  # pragma: no cover


# AC 11: nothing is left behind ---


@pytest.fixture(scope="module", autouse=True)
def leaves_no_trace(admin_sql: AdminSql) -> Iterator[None]:
    """After the module: no `t044%` role is left, and the roles `aibos_api` belongs to
    and the members it has are the same as before."""
    before = admin_sql(MEMBERSHIPS)
    yield
    leftovers = admin_sql("select count(*) from pg_roles where rolname like 't044%'")
    after = admin_sql(MEMBERSHIPS)
    print("t044 roles left:", leftovers, "| aibos_api memberships before:", before)
    print("aibos_api memberships after:", after)
    assert leftovers == ["0"]
    assert before == after

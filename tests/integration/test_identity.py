"""The identity API against the real local stack (T007): real Auth tokens, real JWKS,
the real `aibos_api` database login, and the startup role guard.

Users are made through local Auth with random `t007-` addresses and deleted at the end
of the run (`auth_users`); no test assumes `auth.users` is empty. A run makes two
sign-ups.
Throwaway database roles are made and dropped through `admin_sql`.
"""

import asyncio
import base64
import json
import os
import secrets
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any, Protocol

import httpx
import httpx2
import jwt
import pytest
from aibos_api.app import create_app
from aibos_api.core import db
from aibos_api.core.db import UnsafeDatabaseRole, create_session_factory, session_scope
from aibos_api.core.settings import Settings
from aibos_api.modules.identity._jwt import LEEWAY_SECONDS
from aibos_api.modules.identity.service import UserSessionDep
from dotenv import dotenv_values
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

# conftest.py cannot be imported from a test file, so these mirror its types.
AdminSql = Callable[[str], list[str]]


class AuthUser(Protocol):
    @property
    def id(self) -> uuid.UUID: ...
    @property
    def email(self) -> str: ...
    @property
    def token(self) -> str: ...


AuthUsers = tuple[AuthUser, AuthUser]
REPO_ROOT = Path(__file__).resolve().parents[2]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    """The real app (real settings and JWKS) with its lifespan: the guard runs."""
    with TestClient(create_app(settings), raise_server_exceptions=False) as running:
        yield running


# --- criteria 12, 14, 18: the route with a real token --------------------------------


def test_identity_me_returns_the_database_view_of_a_real_user(
    client: TestClient, auth_users: AuthUsers
) -> None:
    user_a, _ = auth_users
    response = client.get("/v1/me", headers=bearer(user_a.token))
    assert response.status_code == 200, response.text
    assert response.json() == {"id": str(user_a.id), "email": user_a.email}


def test_identity_the_app_as_aibos_api_starts_and_serves_health(
    client: TestClient,
) -> None:
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize("kind", ["publishable-key", "random-string"])
def test_identity_other_bearer_values_are_refused(
    client: TestClient, kind: str, publishable_key: str
) -> None:
    value = publishable_key if kind == "publishable-key" else secrets.token_urlsafe(40)
    response = client.get("/v1/me", headers=bearer(value))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


def _hs256_token(secret: str, settings: Settings) -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "role": "authenticated",
            "aud": "authenticated",
            "sub": str(uuid.uuid4()),
            "iat": now,
            "exp": now + 600,
            "iss": settings.supabase_issuer,
        },
        secret,
        algorithm="HS256",
    )


def test_identity_an_hs256_token_signed_with_a_shared_secret_is_refused(
    client: TestClient, settings: Settings
) -> None:
    # The local anon key is such a token: HS256, signed with a secret the stack shares.
    token = _hs256_token("a-shared-secret-of-at-least-32-bytes!!", settings)
    assert client.get("/v1/me", headers=bearer(token)).status_code == 401


def test_identity_an_hs256_token_signed_with_the_stacks_real_jwt_secret_is_refused(
    client: TestClient, settings: Settings
) -> None:
    secret = os.environ.get("JWT_SECRET") or dotenv_values(REPO_ROOT / ".env").get(
        "JWT_SECRET"
    )
    if not secret:
        pytest.skip(
            "JWT_SECRET is not in the environment or .env (make up does not write it; "
            "`supabase status -o env` prints it), so the stack's real secret is unknown"
        )
    # With the real shared secret the token is perfectly signed, and still refused:
    # the API only accepts ES256 from the published keys.
    assert (
        client.get("/v1/me", headers=bearer(_hs256_token(secret, settings))).status_code
        == 401
    )


# --- criterion 13: the right user, and only that one ---------------------------------


def test_identity_each_user_gets_their_own_id(
    client: TestClient, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    assert client.get("/v1/me", headers=bearer(user_a.token)).json()["id"] == str(
        user_a.id
    )
    assert client.get("/v1/me", headers=bearer(user_b.token)).json()["id"] == str(
        user_b.id
    )


def test_identity_a_token_with_another_users_id_put_in_the_payload_is_refused(
    client: TestClient, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    head, payload, signature = user_a.token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    claims["sub"] = str(user_b.id)
    forged = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    response = client.get("/v1/me", headers=bearer(f"{head}.{forged}.{signature}"))
    assert response.status_code == 401


@pytest.fixture
async def one_connection_engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(
        settings.engine_url,
        hide_parameters=True,
        pool_size=1,
        max_overflow=0,
        pool_timeout=db.POOL_TIMEOUT_SECONDS,
    )
    db.guard_against_bypass_role(engine)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.mark.anyio
async def test_identity_concurrent_users_on_a_pool_of_one_each_get_their_own_id(
    settings: Settings, one_connection_engine: AsyncEngine, auth_users: AuthUsers
) -> None:
    user_a, user_b = auth_users
    app = create_app(settings)  # no lifespan: the engine below is the only one
    app.state.session_factory = create_session_factory(one_connection_engine)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
        users = [user_a, user_b] * 10
        responses = await asyncio.gather(
            *(http.get("/v1/me", headers=bearer(u.token)) for u in users)
        )
    for user, response in zip(users, responses, strict=True):
        assert response.status_code == 200, response.text
        assert response.json()["id"] == str(user.id)


# --- criterion 21: the decision query as aibos_api -----------------------------------


@pytest.mark.anyio
async def test_identity_the_role_query_runs_as_aibos_api_and_says_no_bypass(
    engine: AsyncEngine,
) -> None:
    async with session_scope(create_session_factory(engine)) as session:
        row = (await session.execute(text(db._ROLE_QUERY))).one()
        version = (await session.execute(text("show server_version"))).scalar_one()
    print("role query as aibos_api:", tuple(row), "server_version:", version)
    assert tuple(row) == ("aibos_api", False, False, False)


# --- criteria 19 and 20: the startup role guard --------------------------------------


class Logins:
    """Throwaway login roles made through `admin_sql`, dropped by the fixture."""

    def __init__(self, admin_sql: AdminSql, settings: Settings) -> None:
        self.admin_sql, self.settings = admin_sql, settings
        self.made: list[str] = []
        self.passwords: dict[str, str] = {}

    def create(self, options: str = "") -> str:
        name = f"t007_{secrets.token_hex(4)}"
        self.passwords[name] = secrets.token_hex(16)
        self.admin_sql(
            f"create role {name} login {options} password '{self.passwords[name]}'"
        )
        self.made.append(name)
        return name

    def settings_for(self, role: str, port: int | None = None) -> Settings:
        """The real settings, but logging in as `role` (optionally through `port`)."""
        url = self.settings.engine_url.set(
            username=role,
            password=self.passwords[role],
            port=port or self.settings.engine_url.port,
        )
        value = SecretStr(url.render_as_string(hide_password=False))
        return self.settings.model_copy(update={"database_url": value})


@pytest.fixture
def logins(admin_sql: AdminSql, settings: Settings) -> Iterator[Logins]:
    made = Logins(admin_sql, settings)
    try:
        yield made
    finally:
        for name in reversed(made.made):
            admin_sql(f"drop role if exists {name}")


def test_identity_the_app_refuses_to_start_on_a_bypassrls_login(
    logins: Logins,
) -> None:
    role = logins.create("bypassrls")
    app = create_app(logins.settings_for(role))
    with pytest.raises(UnsafeDatabaseRole) as excinfo, TestClient(app):
        pytest.fail("the app started")  # pragma: no cover
    message = str(excinfo.value)
    assert "Row-Level Security" in message
    assert "make up" in message
    # Nothing in the whole exception chain (cause, context) holds the URL or password.
    chain: list[BaseException] = []
    link: BaseException | None = excinfo.value
    while link is not None and link not in chain:
        chain.append(link)
        link = link.__cause__ or link.__context__
    for part in chain:
        for text_ in (str(part), repr(part)):
            assert logins.passwords[role] not in text_
            assert "postgresql://" not in text_


def test_identity_the_app_refuses_a_login_that_can_set_role_to_a_bypass_role(
    logins: Logins, admin_sql: AdminSql
) -> None:
    target = f"t007_{secrets.token_hex(4)}"
    admin_sql(f"create role {target} nologin bypassrls")
    role = logins.create()
    try:
        admin_sql(f"grant {target} to {role} with set true")
        with (
            pytest.raises(UnsafeDatabaseRole, match="switch to a role"),
            TestClient(create_app(logins.settings_for(role))),
        ):
            pytest.fail("the app started")  # pragma: no cover
    finally:
        admin_sql(f"drop role if exists {target}")


@pytest.mark.anyio
async def test_identity_database_down_at_startup_the_app_starts_then_refuses(
    logins: Logins, proxy: Any, auth_users: AuthUsers, settings: Settings
) -> None:
    role = logins.create("bypassrls")
    port = proxy.free_port()  # nothing listens here yet: the database is "down"
    app = create_app(logins.settings_for(role, port))
    control = create_app(
        settings.model_copy(
            update={
                "database_url": SecretStr(
                    settings.engine_url.set(port=port).render_as_string(
                        hide_password=False
                    )
                )
            }
        )
    )  # the normal `aibos_api` login, through the same proxy
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    control_transport = httpx.ASGITransport(app=control, raise_app_exceptions=False)
    async with (
        app.router.lifespan_context(app),  # starts: nothing can be reached
        httpx.AsyncClient(transport=transport, base_url="http://t") as http,
    ):
        assert (await http.get("/health")).status_code == 503
        proxy.start(port)  # the database "comes back"
        # Control: the proxy does forward, so the 503 below is the guard and not a
        # broken proxy.
        async with (
            control.router.lifespan_context(control),
            httpx.AsyncClient(transport=control_transport, base_url="http://t") as ok,
        ):
            assert (await ok.get("/health")).status_code == 200
        health = await http.get("/health")
        assert health.status_code == 503
        assert health.json()["error"]["code"] == "database_unavailable"
        me = await http.get("/v1/me", headers=bearer(auth_users[0].token))
        # `UnsafeDatabaseRole` is refused as before; only its answer is now a 503.
        assert me.status_code == 503, me.text
        assert me.json()["error"]["code"] == "database_unavailable"
        assert str(auth_users[0].id) not in me.text


@pytest.mark.anyio
async def test_identity_the_role_check_runs_once_per_connection_not_per_transaction(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs: list[int] = []
    real = db.refuse_bypass_role

    def counting(dbapi_connection: object, record: object) -> None:
        runs.append(1)
        real(dbapi_connection, record)

    monkeypatch.setattr(db, "refuse_bypass_role", counting)
    engine = create_async_engine(
        settings.engine_url, hide_parameters=True, pool_size=1, max_overflow=0
    )
    db.guard_against_bypass_role(engine)
    try:
        factory = create_session_factory(engine)
        for _ in range(20):
            async with session_scope(factory) as session:
                await session.execute(text("select 1"))
    finally:
        await engine.dispose()
    assert runs == [1]


# --- T030: a database outage on a user route is a 503 --------------------------------

UNAVAILABLE_MESSAGE = "The database is unavailable."


def run_bounded(scenario: Callable[[], None], seconds: float = 25) -> None:
    """Run a whole scenario in a thread with a hard stop, re-raising what it raised, so
    a missing timeout in the code fails the test instead of hanging it."""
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


def assert_database_unavailable(response: httpx2.Response) -> None:
    assert response.status_code == 503, response.text
    assert response.json() == {
        "error": {
            "code": "database_unavailable",
            "message": UNAVAILABLE_MESSAGE,
            "request_id": response.headers["x-request-id"],
        }
    }


def test_identity_database_down_gives_503_within_5_seconds_and_200_once_it_is_back(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    auth_users: AuthUsers,
) -> None:
    user = auth_users[0]
    port = proxy.free_port()  # nothing listens on the port yet
    app = create_app(settings_via(port))

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            started = time.perf_counter()
            down = client.get("/v1/me", headers=bearer(user.token))
            elapsed = time.perf_counter() - started
            print(
                f"database down: /v1/me answered {down.status_code} in {elapsed:.2f} s"
            )
            assert_database_unavailable(down)
            assert elapsed < 5
            proxy.start(port)  # the database "comes back"
            back = client.get("/v1/me", headers=bearer(user.token))
            assert back.status_code == 200, back.text
            assert back.json()["id"] == str(user.id)

    run_bounded(scenario)


def with_probes(app: FastAPI, sqlstates: list[str | None]) -> FastAPI:
    """Add routes under `UserSessionDep` that run a slow statement and a forbidden one.
    `sqlstates` collects the SQLSTATE the forbidden one raised, as the driver saw it."""

    @app.get("/v1/probe-slow")
    async def probe_slow(session: UserSessionDep) -> dict[str, str]:
        # Under T068's 3 s statement timeout, so only the dropped connection can end it.
        await session.execute(text("select pg_sleep(2.5), 't030-mid-statement'"))
        return {"slept": "yes"}

    @app.get("/v1/probe-forbidden")
    async def probe_forbidden(session: UserSessionDep) -> dict[str, str]:
        try:
            await session.execute(text("select set_config('role', 'postgres', true)"))
        except Exception as exc:
            sqlstates.append(getattr(getattr(exc, "orig", None), "sqlstate", None))
            raise
        return {"allowed": "yes"}

    return app


def test_identity_a_connection_dropped_while_the_routes_statement_runs_is_503(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    auth_users: AuthUsers,
    admin_sql: AdminSql,
) -> None:
    user = auth_users[0]
    app = with_probes(create_app(settings_via(proxy.start())), [])
    in_flight = (
        "select count(*) from pg_stat_activity where usename = 'aibos_api' "
        "and state = 'active' and query like '%t030-mid-statement%'"
    )

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            answers: list[httpx2.Response] = []
            caller = threading.Thread(
                target=lambda: answers.append(
                    client.get("/v1/probe-slow", headers=bearer(user.token))
                ),
                daemon=True,
            )
            caller.start()
            deadline = time.monotonic() + 10
            while admin_sql(in_flight) != ["1"]:  # wait for the statement, not a sleep
                assert time.monotonic() < deadline, "the statement never started"
                time.sleep(0.05)
            proxy.kill_connections()
            caller.join(10)
            assert not caller.is_alive()
            assert_database_unavailable(answers[0])
            after = client.get("/v1/me", headers=bearer(user.token))
            assert after.status_code == 200, after.text

    run_bounded(scenario)


def test_identity_a_real_permission_denied_in_the_transaction_stays_a_500(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    auth_users: AuthUsers,
) -> None:
    sqlstates: list[str | None] = []
    app = with_probes(create_app(settings_via(proxy.start())), sqlstates)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(
            "/v1/probe-forbidden", headers=bearer(auth_users[0].token)
        )
    print("permission denied inside a user transaction: SQLSTATE", sqlstates)
    assert sqlstates == ["42501"]  # ADR-017's fail-closed signal, not an outage
    assert response.status_code == 500, response.text
    assert response.json()["error"]["code"] == "internal_error"


# --- T030: the clock-skew check in `sign_up`, tested without any network -------------

ClockSkew = Callable[[str, float], str | None]


def _token_issued_at(iat: float) -> str:
    # The signature is irrelevant: the skew check reads the claim without verifying it.
    return jwt.encode({"iat": iat}, "x" * 32, algorithm="HS256")


NOW = 1_800_000_000.0


def test_clock_skew_a_token_from_the_future_names_the_skew_and_the_fix(
    clock_skew: ClockSkew,
) -> None:
    message = clock_skew(_token_issued_at(NOW + 60), NOW)
    assert message is not None
    for part in ("clock skew", "+60 s", f"{LEEWAY_SECONDS} s leeway"):
        assert part in message
    assert "restart Docker Desktop" in message


def test_clock_skew_a_token_from_the_past_names_the_skew_with_its_sign(
    clock_skew: ClockSkew,
) -> None:
    message = clock_skew(_token_issued_at(NOW - 60), NOW)
    assert message is not None
    assert "-60 s" in message
    assert "clock skew" in message


@pytest.mark.parametrize("offset", [LEEWAY_SECONDS, -LEEWAY_SECONDS, 9, 0])
def test_clock_skew_within_the_leeway_is_no_skew(
    clock_skew: ClockSkew, offset: int
) -> None:
    assert clock_skew(_token_issued_at(NOW + offset), NOW) is None


def test_clock_skew_just_past_the_leeway_is_skew(clock_skew: ClockSkew) -> None:
    assert clock_skew(_token_issued_at(NOW + LEEWAY_SECONDS + 1), NOW) is not None
    assert clock_skew(_token_issued_at(NOW - LEEWAY_SECONDS - 1), NOW) is not None

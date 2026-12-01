"""A database outage on a user route is a 503, never a 500 (T030, criteria 2 to 5).

`get_user_session` maps the failures that `core.db.is_database_unavailable` calls an
outage to 503 `database_unavailable`, around the whole user scope: opening it, the
statements the route runs, and the commit. Everything else keeps its status, so a
bug, a `permission denied` (ADR-017's fail-closed signal) or a provider error in a
route body is never called an outage.
"""

import asyncio
import json
import socket
import threading
import time
from collections.abc import AsyncGenerator, Callable, Iterator
from types import SimpleNamespace
from typing import Any, Self, cast
from uuid import UUID

import httpx2
import jwt
import psycopg
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import UnsafeDatabaseRole
from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.openapi import AUTH_RESPONSES
from aibos_api.core.settings import Settings
from aibos_api.modules.identity._jwt import TokenInvalid, TokenVerifier
from aibos_api.modules.identity.service import (
    UserContext,
    UserSessionDep,
    get_user_session,
)
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import errors as pg_errors
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

KID = "outage-kid"
USER_ID = UUID("11111111-1111-4111-8111-111111111111")
SENTINEL = "pw-sentinel"
DB_USER = "outageuser-sentinel"
# Under /health's 5 s promise; a missing bound fails the test instead of hanging it.
LIMIT_SECONDS = 5
# The user-transaction deadline (4 s plus 0.5 s clean-up, T036) covers the pool wait and
# the connect, so the 20 callers answer inside the same 5 s as one caller.
POOLED_LIMIT_SECONDS = 5
HARD_STOP_SECONDS = 15
UNAVAILABLE_BODY = {
    "code": "database_unavailable",
    "message": "The database is unavailable.",
}


@pytest.fixture(scope="module")
def signing_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


class _Keys:
    def __init__(self, key: ec.EllipticCurvePrivateKey) -> None:
        self.key = key.public_key()

    def signing_key(self, kid: str) -> Any:
        if kid != KID:
            raise TokenInvalid("UnknownKeyId")
        return self.key


@pytest.fixture
def token(signing_key: ec.EllipticCurvePrivateKey, make_settings: Any) -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "iss": make_settings().supabase_issuer,
            "aud": "authenticated",
            "role": "authenticated",
            "sub": str(USER_ID),
            "iat": now,
            "exp": now + 3600,
        },
        signing_key,
        algorithm="ES256",
        headers={"kid": KID},
    )


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def app_on(settings: Settings, signing_key: ec.EllipticCurvePrivateKey) -> FastAPI:
    app = create_app(settings)  # no override: the real database path
    app.state.token_verifier = TokenVerifier(
        settings.supabase_issuer, _Keys(signing_key)
    )
    return app


def database_settings(make_settings: Callable[..., Settings], port: int) -> Settings:
    url = f"postgresql://{DB_USER}:{SENTINEL}@127.0.0.1:{port}/db"
    return make_settings(database_url=SecretStr(url))


def assert_unavailable(response: httpx2.Response) -> None:
    assert response.status_code == 503, response.text
    assert response.json() == {
        "error": {**UNAVAILABLE_BODY, "request_id": response.headers["x-request-id"]}
    }


# --- criterion 2: a refused database ------------------------------------------------


def test_outage_a_refused_database_is_503_with_the_health_body_and_a_clean_log(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    token: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = app_on(database_settings(make_settings, 1), signing_key)  # port 1 refuses
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/v1/me", headers=bearer(token))
    assert_unavailable(response)
    out = capsys.readouterr().out
    lines = [json.loads(x) for x in out.splitlines() if x]
    (outage,) = [x for x in lines if x["message"] == "database unavailable"]
    assert outage["logger"] == "aibos_api.identity"
    assert outage["level"] == "WARNING"
    assert outage["request_id"] == response.headers["x-request-id"]
    assert outage["error"] == "OperationalError"
    assert outage["driver_error"] == "OperationalError"
    assert set(outage) == {
        "ts",
        "level",
        "logger",
        "message",
        "request_id",
        "error",
        "driver_error",
    }
    everything = response.text + out
    for secret in (SENTINEL, DB_USER, "127.0.0.1", "port 1", "Traceback"):
        assert secret not in everything
    assert not any("exception" in x for x in lines)  # no traceback line at all


# --- criterion 3: bounded time ------------------------------------------------------


@pytest.fixture
def silent_listener() -> Iterator[int]:
    """A TCP port that accepts connections and never answers."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(64)
    held: list[socket.socket] = []
    stop = threading.Event()

    def accept() -> None:
        server.settimeout(0.1)
        while not stop.is_set():
            try:
                held.append(server.accept()[0])
            except OSError:
                continue

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    yield int(server.getsockname()[1])
    stop.set()
    thread.join()
    for conn in held:
        conn.close()
    server.close()


Result = tuple[int, float, str, str]  # status, seconds, request id, body


def _timed_get(
    client: TestClient, token: str, results: list[Result]
) -> Callable[[], None]:
    def call() -> None:
        started = time.perf_counter()
        response = client.get("/v1/me", headers=bearer(token))
        results.append(
            (
                response.status_code,
                time.perf_counter() - started,
                response.headers["x-request-id"],
                response.text,
            )
        )

    return call


def _run_bounded(
    settings: Settings,
    signing_key: ec.EllipticCurvePrivateKey,
    token: str,
    callers: int,
) -> list[Result]:
    results: list[Result] = []

    def scenario() -> None:
        with TestClient(
            app_on(settings, signing_key), raise_server_exceptions=False
        ) as client:
            threads = [
                threading.Thread(target=_timed_get(client, token, results), daemon=True)
                for _ in range(callers)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

    runner = threading.Thread(target=scenario, daemon=True)
    runner.start()
    runner.join(HARD_STOP_SECONDS)
    assert not runner.is_alive(), "the user route was not bounded"
    return results


def _assert_all_unavailable(results: list[Result], count: int, limit: float) -> float:
    assert len(results) == count
    assert {status for status, *_ in results} == {503}, results
    for _, _, request_id, body in results:
        assert json.loads(body) == {
            "error": {**UNAVAILABLE_BODY, "request_id": request_id}
        }
    slowest = max(elapsed for _, elapsed, *_ in results)
    print(f"slowest of {count}: {slowest:.2f} s")
    assert slowest < limit
    return slowest


def test_outage_a_database_that_never_answers_is_503_in_under_five_seconds(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    token: str,
    silent_listener: int,
) -> None:
    settings = database_settings(make_settings, silent_listener)
    results = _run_bounded(settings, signing_key, token, 1)
    _assert_all_unavailable(results, 1, LIMIT_SECONDS)


def test_outage_twenty_concurrent_users_against_a_silent_database_each_get_503_in_time(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    token: str,
    silent_listener: int,
) -> None:
    # More callers than pooled connections (5 + 10): the rest wait on the pool, then
    # give up with the pool's timeout, which is an outage too.
    settings = database_settings(make_settings, silent_listener)
    results = _run_bounded(settings, signing_key, token, 20)
    _assert_all_unavailable(results, 20, POOLED_LIMIT_SECONDS)


# --- criterion 4: the route body and the commit -------------------------------------


def _invalidated() -> Exception:
    return DBAPIError.instance(
        "select 1",
        None,
        psycopg.OperationalError("connection lost"),
        psycopg.Error,
        connection_invalidated=True,
    )


class _Transaction:
    def __init__(self, session: "FakeSession") -> None:
        self.session = session

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, exc_type: object, *_: object) -> None:
        if exc_type is None and self.session.commit_error is not None:
            raise self.session.commit_error  # the commit that fails


class FakeSession:
    """A stand-in `AsyncSession`. `fail_context` fails the context statement,
    `fail_statement` the route's statements, `commit_error` the commit, and
    `open_error` the opening of the session itself."""

    def __init__(
        self,
        *,
        open_error: BaseException | None = None,
        fail_context: BaseException | None = None,
        fail_statement: BaseException | None = None,
        commit_error: BaseException | None = None,
    ) -> None:
        self.open_error = open_error
        self.fail_context = fail_context
        self.fail_statement = fail_statement
        self.commit_error = commit_error

    async def __aenter__(self) -> Self:
        if self.open_error is not None:
            raise self.open_error
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def begin(self) -> _Transaction:
        return _Transaction(self)

    async def execute(self, statement: Any, params: Any = None) -> Any:
        if "set_config" in str(statement):
            if self.fail_context is not None:
                raise self.fail_context
            return SimpleNamespace()
        if self.fail_statement is not None:
            raise self.fail_statement
        return SimpleNamespace(one=lambda: (USER_ID, "someone@example.com"))


def probe_app(app: FastAPI) -> FastAPI:
    @app.get("/v1/probe-statement", responses=AUTH_RESPONSES)
    async def probe_statement(session: UserSessionDep) -> dict[str, int]:
        await session.execute(text("select 1"))
        return {"ok": 1}

    @app.get("/v1/probe-not-found", responses=AUTH_RESPONSES)
    async def probe_not_found(session: UserSessionDep) -> dict[str, int]:
        raise AppError(ErrorCode.NOT_FOUND, 404, "No such thing.")

    @app.get("/v1/probe-provider", responses=AUTH_RESPONSES)
    async def probe_provider(session: UserSessionDep) -> dict[str, int]:
        raise ConnectionError("a provider is down")

    return app


def _get(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    token: str,
    session: FakeSession,
    path: str = "/v1/probe-statement",
) -> httpx2.Response:
    app = probe_app(app_on(make_settings(), signing_key))
    with TestClient(app, raise_server_exceptions=False) as client:
        app.state.session_factory = lambda: session
        response: httpx2.Response = client.get(path, headers=bearer(token))
    return response


OUTAGES: list[tuple[str, dict[str, Any]]] = [
    ("open", {"open_error": UnsafeDatabaseRole("x")}),
    ("pool", {"open_error": PoolTimeoutError("x")}),
    ("context-statement", {"fail_context": _invalidated()}),
    ("route-statement", {"fail_statement": _invalidated()}),
    ("commit", {"commit_error": _invalidated()}),
]


@pytest.mark.parametrize("faults", [pytest.param(f, id=i) for i, f in OUTAGES])
def test_outage_a_failure_at_any_point_of_the_user_scope_is_503(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    token: str,
    faults: dict[str, Any],
) -> None:
    response = _get(make_settings, signing_key, token, FakeSession(**faults))
    assert_unavailable(response)  # a failed commit is never a 200


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(
            DBAPIError.instance(
                "select 1", None, pg_errors.InsufficientPrivilege(), psycopg.Error
            ),
            id="42501-permission-denied",
        ),
        pytest.param(
            DBAPIError.instance(
                "select 1", None, pg_errors.DeadlockDetected(), psycopg.Error
            ),
            id="40P01-deadlock",
        ),
    ],
)
def test_outage_a_permission_denied_or_a_deadlock_stays_a_500(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    token: str,
    error: Exception,
) -> None:
    session = FakeSession(fail_statement=error)
    response = _get(make_settings, signing_key, token, session)
    assert response.status_code == 500, response.text
    assert response.json()["error"]["code"] == "internal_error"


def test_outage_the_routes_own_app_error_is_not_changed(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    token: str,
) -> None:
    response = _get(
        make_settings, signing_key, token, FakeSession(), "/v1/probe-not-found"
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_outage_a_provider_error_in_a_route_body_is_not_a_database_outage(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    token: str,
) -> None:
    response = _get(
        make_settings, signing_key, token, FakeSession(), "/v1/probe-provider"
    )
    assert response.status_code == 500, response.text
    assert response.json()["error"]["code"] == "internal_error"


def test_outage_a_working_fake_session_is_a_200(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    token: str,
) -> None:
    # The control for the cases above: the fake itself is not what fails them.
    response = _get(make_settings, signing_key, token, FakeSession())
    assert response.status_code == 200, response.text


def test_outage_a_login_that_can_bypass_rls_is_503_but_logged_as_an_error(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    token: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Invariant 3 broken is not an outage an operator should read as one: the answer is
    # the same 503, but the log line is an ERROR of its own.
    session = FakeSession(open_error=UnsafeDatabaseRole("the role 'x' can bypass RLS"))
    response = _get(make_settings, signing_key, token, session)
    assert_unavailable(response)
    out = capsys.readouterr().out
    lines = [json.loads(x) for x in out.splitlines() if x]
    (refused,) = [
        x
        for x in lines
        if x["logger"] == "aibos_api.identity" and "bypass" in x["message"]
    ]
    assert refused["level"] == "ERROR"
    assert refused["message"] == "database login can bypass RLS; connection refused"
    assert refused["error"] == "UnsafeDatabaseRole"
    assert set(refused) == {"ts", "level", "logger", "message", "request_id", "error"}
    assert not any(x["message"] == "database unavailable" for x in lines)
    assert "the role 'x'" not in out  # the role text stays out of the log line


def test_outage_the_503_carries_no_exception_chain() -> None:
    # `raise ... from None`: nothing that chains to the driver's exception (its text
    # names the host and the user) can reach a handler that logs tracebacks.
    user = UserContext(user_id=USER_ID)
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                session_factory=lambda: FakeSession(fail_statement=_invalidated())
            )
        )
    )

    async def scenario() -> AppError:
        steps = cast(
            AsyncGenerator[Any, None],
            get_user_session(request, user),  # type: ignore[arg-type]
        )
        await anext(steps)  # the route gets its session
        with pytest.raises(AppError) as excinfo:
            await steps.athrow(_invalidated())  # and its statement fails
        return excinfo.value

    error = asyncio.run(scenario())
    assert error.code == ErrorCode.DATABASE_UNAVAILABLE
    assert error.__cause__ is None
    assert error.__suppress_context__ is True


# --- criterion 5: the token is checked first ----------------------------------------


def test_outage_a_refused_token_is_still_401_while_the_database_is_down(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    token: str,
) -> None:
    app = app_on(database_settings(make_settings, 1), signing_key)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/v1/me", headers=bearer(token + "x"))
        assert response.status_code == 401, response.text
        assert response.json()["error"]["code"] == "unauthenticated"
        assert client.get("/v1/me").status_code == 401  # no token at all

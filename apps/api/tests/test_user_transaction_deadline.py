"""The deadline of a user transaction (T036), without a database.

`core.db.transaction_deadline` is two nested `asyncio.timeout`s: the inner cancels the
pending await (the driver then asks the server to cancel, which on a silent network
goes nowhere), the outer interrupts that clean-up so the connection is closed at once.
`identity.user_session_scope` runs inside it, so a user route answers 503
`database_unavailable` within a bound even when the database goes silent. The same
behaviour on a real network is in `tests/integration/test_user_transaction_deadline.py`.
"""

import asyncio
import json
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, Self
from uuid import UUID

import jwt
import pytest
from aibos_api.app import create_app
from aibos_api.core import db
from aibos_api.core.db import (
    DEADLINE_CLEANUP_SECONDS,
    TransactionDeadlineExceeded,
    is_database_unavailable,
    transaction_deadline,
)
from aibos_api.core.health import CHECK_TIMEOUT_SECONDS
from aibos_api.core.openapi import AUTH_RESPONSES
from aibos_api.core.settings import Settings
from aibos_api.modules.identity import _auth_context, service
from aibos_api.modules.identity._jwt import TokenInvalid, TokenVerifier
from aibos_api.modules.identity.service import (
    USER_TRANSACTION_DEADLINE_SECONDS,
    UserSessionDep,
)
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import text

# --- criterion 1: the constants ------------------------------------------------------


def test_deadline_constants_fit_the_five_second_promise() -> None:
    assert USER_TRANSACTION_DEADLINE_SECONDS + DEADLINE_CLEANUP_SECONDS < 5
    assert DEADLINE_CLEANUP_SECONDS > 0


def test_deadline_is_shorter_than_the_servers_statement_timeout() -> None:
    # The client gives up first; `statement_timeout` is the server-side backstop.
    timeout = _auth_context.USER_STATEMENT_TIMEOUT
    assert timeout.endswith("s")
    assert USER_TRANSACTION_DEADLINE_SECONDS < float(timeout.removesuffix("s"))


def test_deadline_is_not_shorter_than_the_health_check() -> None:
    assert USER_TRANSACTION_DEADLINE_SECONDS >= CHECK_TIMEOUT_SECONDS


# --- criterion 2: the classifier -----------------------------------------------------


def test_deadline_exceeded_is_an_outage_but_is_not_an_os_or_timeout_error() -> None:
    error = TransactionDeadlineExceeded("x")
    assert is_database_unavailable(error) is True
    # A generic `except OSError` / `except TimeoutError` elsewhere must not catch it.
    assert not isinstance(error, OSError | TimeoutError)
    for other in (TimeoutError("x"), OSError("x")):
        assert is_database_unavailable(other) is False


# --- criteria 3 to 6: the helper -----------------------------------------------------

DEADLINE = 0.2
CLEANUP = 0.1


def run(coro: Callable[[], Any]) -> Any:
    async def main() -> Any:
        try:
            return await coro()
        finally:
            # Every case ends with no cancellation request left on the task.
            task = asyncio.current_task()
            assert task is not None
            assert task.cancelling() == 0

    return asyncio.run(main())


def test_deadline_a_body_that_finishes_in_time_is_untouched() -> None:
    async def body() -> str:
        async with transaction_deadline(DEADLINE, CLEANUP):
            await asyncio.sleep(0.01)
            return "done"

    assert run(body) == "done"


def test_deadline_the_bodys_own_exception_comes_out_unchanged() -> None:
    sentinel = ValueError("its own")

    async def body() -> None:
        async with transaction_deadline(DEADLINE, CLEANUP):
            raise sentinel

    with pytest.raises(ValueError) as excinfo:
        run(body)
    assert excinfo.value is sentinel


def test_deadline_a_body_blocked_on_an_await_raises_after_the_deadline() -> None:
    async def body() -> float:
        started = time.perf_counter()
        with pytest.raises(TransactionDeadlineExceeded):
            async with transaction_deadline(DEADLINE, CLEANUP):
                await asyncio.sleep(10)
        return time.perf_counter() - started

    elapsed = run(body)
    assert DEADLINE <= elapsed < DEADLINE + CLEANUP  # the first stage is enough


def test_deadline_a_body_that_swallows_the_first_cancel_is_interrupted_again() -> None:
    seen: list[str] = []

    async def body() -> float:
        started = time.perf_counter()
        with pytest.raises(TransactionDeadlineExceeded):
            async with transaction_deadline(DEADLINE, CLEANUP):
                try:
                    await asyncio.sleep(10)
                except asyncio.CancelledError:
                    seen.append("first")
                    try:
                        await asyncio.sleep(10)  # the driver's cancel attempt
                    except asyncio.CancelledError:
                        seen.append("second")  # the second stage reached the clean-up
                        raise
                    raise
        return time.perf_counter() - started

    elapsed = run(body)
    assert seen == ["first", "second"]
    assert DEADLINE + CLEANUP <= elapsed < DEADLINE + CLEANUP + 0.5


def test_deadline_the_error_is_not_chained_to_the_cancellation() -> None:
    async def body() -> TransactionDeadlineExceeded:
        with pytest.raises(TransactionDeadlineExceeded) as excinfo:
            async with transaction_deadline(DEADLINE, CLEANUP):
                await asyncio.sleep(10)
        return excinfo.value

    error = run(body)
    assert error.__cause__ is None
    assert error.__suppress_context__ is True


def test_deadline_a_timeout_error_the_body_raises_itself_is_not_a_deadline() -> None:
    async def body() -> None:
        async with transaction_deadline(DEADLINE, CLEANUP):
            raise TimeoutError("a provider timed out")

    with pytest.raises(TimeoutError) as excinfo:
        run(body)
    assert not isinstance(excinfo.value, TransactionDeadlineExceeded)
    assert str(excinfo.value) == "a provider timed out"


def test_deadline_a_cancel_from_outside_the_task_is_still_a_cancel() -> None:
    async def main() -> None:
        async def victim() -> None:
            async with transaction_deadline(5, 1):
                await asyncio.sleep(10)

        task = asyncio.create_task(victim())
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert task.cancelled()

    asyncio.run(main())


def test_deadline_an_outer_timeout_shorter_than_the_deadline_keeps_its_own_error() -> (
    None
):
    async def body() -> None:
        async with asyncio.timeout(0.05), transaction_deadline(5, 1):
            await asyncio.sleep(10)

    with pytest.raises(TimeoutError) as excinfo:
        run(body)
    assert not isinstance(excinfo.value, TransactionDeadlineExceeded)


# --- criterion 7: through the real FastAPI stack, without a database ------------------

KID = "deadline-kid"
USER_ID = UUID("11111111-1111-4111-8111-111111111111")
SQL_SENTINEL = "t036-sql-sentinel"
PARAM_SENTINEL = "t036-param-sentinel"
FAST_DEADLINE = 0.3
FAST_CLEANUP = 0.2
# The scaled bound: the deadline, its clean-up and margin. The real constants are
# measured on a real network in tests/integration/test_user_transaction_deadline.py.
FAST_LIMIT = 1.5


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


class _Transaction:
    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None


class StuckSession:
    """A stand-in `AsyncSession` whose route statement never returns and, like psycopg
    on a silent network, swallows the first cancellation to attempt its own clean-up."""

    def __init__(self) -> None:
        self.cancelled_twice = False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def begin(self) -> _Transaction:
        return _Transaction()

    async def execute(self, statement: Any, params: Any = None) -> Any:
        if "set_config" in str(statement):
            return SimpleNamespace()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            try:
                await asyncio.sleep(60)  # the cancel request that goes nowhere
            except asyncio.CancelledError:
                self.cancelled_twice = True
                raise
            raise
        return SimpleNamespace()


def test_deadline_a_user_route_whose_statement_never_returns_is_503_in_time(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(service, "USER_TRANSACTION_DEADLINE_SECONDS", FAST_DEADLINE)
    monkeypatch.setattr(db, "DEADLINE_CLEANUP_SECONDS", FAST_CLEANUP)
    settings = make_settings()
    app = create_app(settings)
    app.state.token_verifier = TokenVerifier(
        settings.supabase_issuer, _Keys(signing_key)
    )
    now = int(time.time())
    token = jwt.encode(
        {
            "iss": settings.supabase_issuer,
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

    @app.get("/v1/probe-stuck", responses=AUTH_RESPONSES)
    async def probe_stuck(session: UserSessionDep) -> dict[str, int]:
        await session.execute(
            text(f"select pg_sleep(9), '{SQL_SENTINEL}', :p"), {"p": PARAM_SENTINEL}
        )
        return {"ok": 1}

    stuck = StuckSession()
    with TestClient(app, raise_server_exceptions=False) as client:
        app.state.session_factory = lambda: stuck
        started = time.perf_counter()
        response = client.get(
            "/v1/probe-stuck", headers={"Authorization": f"Bearer {token}"}
        )
        elapsed = time.perf_counter() - started
    assert response.status_code == 503, response.text
    assert response.json() == {
        "error": {
            "code": "database_unavailable",
            "message": "The database is unavailable.",
            "request_id": response.headers["x-request-id"],
        }
    }
    assert FAST_DEADLINE <= elapsed < FAST_LIMIT
    assert stuck.cancelled_twice  # the second stage reached the stuck clean-up
    out = capsys.readouterr().out
    with capsys.disabled():
        print(f"T036 scaled 503 after {elapsed:.2f} s (limit {FAST_LIMIT} s)")
    lines = [json.loads(x) for x in out.splitlines() if x]
    (outage,) = [x for x in lines if x["message"] == "database unavailable"]
    assert outage["logger"] == "aibos_api.identity"
    assert outage["error"] == "TransactionDeadlineExceeded"
    assert not any("exception" in x for x in lines)  # no traceback line at all
    for secret in (SQL_SENTINEL, PARAM_SENTINEL, "pg_sleep", "Traceback"):
        assert secret not in out
        assert secret not in response.text

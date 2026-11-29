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
import logging
import threading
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
    # Worst case: the first interruption lands outside the database (the rollback is
    # then the first database await to meet a silent network), so the driver needs a
    # second one and the block ends on the third: deadline + 2 * gap.
    worst = USER_TRANSACTION_DEADLINE_SECONDS + 2 * DEADLINE_CLEANUP_SECONDS
    assert worst < 5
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
# A wall-clock bound with room for a loaded runner; the flags above are the real check.
SLACK_SECONDS = 5.0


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
    interrupted: list[str] = []

    async def body() -> float:
        started = time.perf_counter()
        with pytest.raises(TransactionDeadlineExceeded):
            async with transaction_deadline(DEADLINE, CLEANUP):
                try:
                    await asyncio.sleep(10)
                except asyncio.CancelledError:
                    interrupted.append("first")
                    raise
        return time.perf_counter() - started

    elapsed = run(body)
    # Absolute slack for a loaded runner; "the first stage was enough" is the flag:
    # the body never saw a second interruption.
    assert DEADLINE <= elapsed < SLACK_SECONDS
    assert interrupted == ["first"]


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
                        seen.append("second")  # reached the clean-up
                        raise
                    raise
        return time.perf_counter() - started

    elapsed = run(body)
    assert seen == ["first", "second"]
    assert DEADLINE + CLEANUP <= elapsed < SLACK_SECONDS


def test_deadline_keeps_interrupting_until_the_block_exits() -> None:
    # The first interruption lands in the body's own await (not the database), then the
    # unwinding (a rollback) is itself stuck and needs a second and a third.
    seen: list[str] = []

    async def body() -> float:
        started = time.perf_counter()
        with pytest.raises(TransactionDeadlineExceeded) as excinfo:
            async with transaction_deadline(DEADLINE, CLEANUP):
                try:
                    await asyncio.sleep(10)
                except asyncio.CancelledError:
                    seen.append("first")
                    for name in ("second", "third"):
                        try:
                            await asyncio.sleep(10)
                        except asyncio.CancelledError:
                            seen.append(name)
                    raise
        assert excinfo.value.interruptions >= 3
        return time.perf_counter() - started

    elapsed = run(body)
    assert seen == ["first", "second", "third"]
    assert DEADLINE + 2 * CLEANUP <= elapsed < SLACK_SECONDS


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


def test_deadline_a_cancel_from_outside_during_the_clean_up_is_still_a_cancel() -> None:
    # A client disconnect or a shutdown that arrives after the deadline fired, while the
    # body is still cleaning up: it must not be turned into a 503.
    async def main() -> None:
        async def victim() -> None:
            async with transaction_deadline(0.1, 5):
                try:
                    await asyncio.sleep(10)
                except asyncio.CancelledError:
                    await asyncio.sleep(10)  # the clean-up, which swallowed the first

        task = asyncio.create_task(victim())
        await asyncio.sleep(0.3)  # the deadline has fired by now
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert task.cancelled()

    asyncio.run(main())


def test_deadline_a_timeout_error_after_a_swallowed_cancel_is_not_a_deadline() -> None:
    # R5: the body swallows the deadline's cancel, then raises a TimeoutError of its
    # own (a provider timed out in its clean-up). Only a cancellation that this block
    # sent becomes TransactionDeadlineExceeded, so this stays a TimeoutError.
    async def body() -> None:
        async with transaction_deadline(DEADLINE, CLEANUP):
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                raise TimeoutError("a provider timed out in clean-up") from None

    with pytest.raises(TimeoutError) as excinfo:
        run(body)
    assert not isinstance(excinfo.value, TransactionDeadlineExceeded)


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
# The scaled bound: the deadline plus two gaps, with margin. The real constants are
# measured on a real network in tests/integration/test_user_transaction_deadline.py.
FAST_LIMIT = 1.5
# A missing bound fails the test at this hard stop instead of waiting out a 60 s fake.
HARD_STOP_SECONDS = 8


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


async def _driver_wait(owner: "StuckSession") -> None:
    """Wait the way psycopg does on a silent network: the first interruption starts a
    clean-up (a cancel request that goes nowhere), the second ends it."""
    try:
        await asyncio.sleep(60)
    except asyncio.CancelledError:
        owner.interruptions += 1
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            owner.interruptions += 1
            raise
        raise


class _Transaction:
    def __init__(self, session: "StuckSession") -> None:
        self.session = session

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        if self.session.exit_stuck:  # the commit or the rollback meets the silence
            await _driver_wait(self.session)


class StuckSession:
    """A stand-in `AsyncSession` on a network that went silent. With `statement_stuck`
    the route's statement never returns; with `exit_stuck` the commit (normal exit) or
    the rollback (an exception) never returns. Both wait like the driver does."""

    def __init__(self, *, statement_stuck: bool = False, exit_stuck: bool = False):
        self.statement_stuck = statement_stuck
        self.exit_stuck = exit_stuck
        self.interruptions = 0

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    def begin(self) -> _Transaction:
        return _Transaction(self)

    async def execute(self, statement: Any, params: Any = None) -> Any:
        if "set_config" not in str(statement) and self.statement_stuck:
            await _driver_wait(self)
        return SimpleNamespace()


# (id, the session's silence, the route). The route is `/v1/probe-<route>`.
ROUTE_CASES = [
    pytest.param({"statement_stuck": True}, "statement", 2, id="statement"),
    # The deadline lands in the route's own await (not the database); the rollback that
    # follows meets the silent network, and it is the driver's first interruption there.
    pytest.param({"exit_stuck": True}, "elsewhere", 2, id="not-a-statement"),
    # The commit on exit: a deadline that sat inside `session_scope` would not cover it.
    pytest.param({"exit_stuck": True}, "quick", 2, id="commit"),
]


def _bounded(fn: Callable[[], None]) -> None:
    failure: list[BaseException] = []

    def target() -> None:
        try:
            fn()
        except BaseException as exc:  # noqa: BLE001 - re-raised below
            failure.append(exc)

    runner = threading.Thread(target=target, daemon=True)
    runner.start()
    runner.join(HARD_STOP_SECONDS)
    assert not runner.is_alive(), "the user route was not bounded"
    if failure:
        raise failure[0]


@pytest.mark.parametrize(("faults", "route", "interruptions"), ROUTE_CASES)
def test_deadline_a_user_route_on_a_silent_database_is_503_in_time(
    make_settings: Callable[..., Settings],
    signing_key: ec.EllipticCurvePrivateKey,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    faults: dict[str, bool],
    route: str,
    interruptions: int,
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

    @app.get("/v1/probe-statement", responses=AUTH_RESPONSES)
    async def probe_statement(session: UserSessionDep) -> dict[str, int]:
        await session.execute(
            text(f"select pg_sleep(9), '{SQL_SENTINEL}', :p"), {"p": PARAM_SENTINEL}
        )
        return {"ok": 1}

    @app.get("/v1/probe-elsewhere", responses=AUTH_RESPONSES)
    async def probe_elsewhere(session: UserSessionDep) -> dict[str, int]:
        await session.execute(text(f"select 1, '{SQL_SENTINEL}'"))
        await asyncio.sleep(60)  # a provider call, not the database
        return {"ok": 1}

    @app.get("/v1/probe-quick", responses=AUTH_RESPONSES)
    async def probe_quick(session: UserSessionDep) -> dict[str, int]:
        await session.execute(text(f"select 1, '{SQL_SENTINEL}'"))
        return {"ok": 1}

    stuck = StuckSession(**faults)
    answer: dict[str, Any] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            app.state.session_factory = lambda: stuck
            started = time.perf_counter()
            answer["response"] = client.get(
                f"/v1/probe-{route}", headers={"Authorization": f"Bearer {token}"}
            )
            answer["elapsed"] = time.perf_counter() - started

    _bounded(scenario)
    response, elapsed = answer["response"], answer["elapsed"]
    assert response.status_code == 503, response.text
    assert response.json() == {
        "error": {
            "code": "database_unavailable",
            "message": "The database is unavailable.",
            "request_id": response.headers["x-request-id"],
        }
    }
    assert FAST_DEADLINE <= elapsed < FAST_LIMIT
    # The driver-like wait was interrupted until it let go: its clean-up saw a second.
    assert stuck.interruptions == interruptions
    out = capsys.readouterr().out
    with capsys.disabled():
        print(f"T036 scaled 503 ({route}) after {elapsed:.2f} s (limit {FAST_LIMIT} s)")
    lines = [json.loads(x) for x in out.splitlines() if x.startswith("{")]
    (outage,) = [x for x in lines if x["message"] == "database unavailable"]
    assert outage["logger"] == "aibos_api.identity"
    assert outage["error"] == "TransactionDeadlineExceeded"
    assert outage["interruptions"] >= 2  # more than one means the wait did not let go
    assert not any("exception" in x for x in lines)  # no traceback line at all
    for secret in (SQL_SENTINEL, PARAM_SENTINEL, "pg_sleep", "Traceback"):
        assert secret not in out
        assert secret not in response.text


# --- S2: psycopg's own warning must not carry the host -------------------------------


def test_deadline_psycopgs_cancel_failure_warning_loses_the_host_and_port(
    make_settings: Callable[..., Settings], caplog: pytest.LogCaptureFixture
) -> None:
    # psycopg logs "query cancellation failed: <libpq text>" when its cancel request
    # cannot connect, and the libpq text names the host and port. `create_engine`
    # installs a filter that keeps the first part only.
    db.create_engine(make_settings())
    logger = logging.getLogger("psycopg")
    with caplog.at_level(logging.WARNING, logger="psycopg"):
        logger.warning(
            "query cancellation failed: %s",
            'connection to server at "127.0.0.1", port 54322 failed: refused',
        )
        logger.warning("cancellation timeout expired")  # no host: unchanged
    assert caplog.messages == [
        "query cancellation failed",
        "cancellation timeout expired",
    ]
    # Installed once, not once per engine.
    db.create_engine(make_settings())
    assert sum(isinstance(f, db.CancelFailureFilter) for f in logger.filters) == 1

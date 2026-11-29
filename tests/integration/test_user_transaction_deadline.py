"""A silent database connection answers 503 within 5 s on a user route (T036).

Real local Postgres behind `FreezableProxy`: `freeze()` stops forwarding in both
directions without closing anything, so an established connection goes silent (a
stalled middlebox, a paused server) and so does psycopg's cancel request, which is a
new connection through the same proxy. TCP keepalive cannot see this (the proxy's own
kernel answers the probes), so these tests show the transaction deadline, not
keepalive. Real constants, a real token from local Auth, `aibos_api` with RLS on.

Nothing is written: every statement is a read or `pg_sleep`. Every scenario runs under
a hard stop, so a missing bound fails the test instead of hanging the stage. The
timings are printed (run with `-s`).
"""

import asyncio
import json
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any, Protocol

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core import db
from aibos_api.core.settings import Settings
from aibos_api.modules.identity.service import UserSessionDep
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

# What a caller is promised: the same 5 s as /health.
LIMIT_SECONDS = 5.0
HARD_STOP_SECONDS = 25
PROXY_SETTLE_SECONDS = 0.3  # more than the proxy's 0.1 s poll, see its use below
AdminSql = Callable[[str], list[str]]


class AuthUser(Protocol):
    @property
    def id(self) -> uuid.UUID: ...
    @property
    def token(self) -> str: ...


AuthUsers = tuple[AuthUser, AuthUser]


def run_bounded(
    scenario: Callable[[], None], seconds: float = HARD_STOP_SECONDS
) -> None:
    """Run a whole scenario in a thread with a hard stop, re-raising what it raised."""
    failure: list[BaseException] = []

    def target() -> None:
        try:
            scenario()
        except BaseException as exc:  # noqa: BLE001 - re-raised below
            failure.append(exc)

    runner = threading.Thread(target=target, daemon=True)
    runner.start()
    runner.join(seconds)
    assert not runner.is_alive(), "the scenario did not finish: a deadline is missing"
    if failure:
        raise failure[0]


def bearer(user: AuthUser) -> dict[str, str]:
    return {"Authorization": f"Bearer {user.token}"}


def report(capsys: pytest.CaptureFixture[str], line: str) -> None:
    """Print past the log capture, so the numbers are shown with `-s`."""
    with capsys.disabled():
        print(f"T036 {line}")


class Answer:
    """What one request returned, and when it started and ended (monotonic seconds)."""

    def __init__(self) -> None:
        self.response: httpx.Response | None = None
        self.started = 0.0
        self.ended = 0.0

    @property
    def elapsed(self) -> float:
        return self.ended - self.started

    @property
    def status(self) -> int:
        assert self.response is not None
        return self.response.status_code


def call_in_thread(
    client: TestClient, path: str, user: AuthUser
) -> tuple[threading.Thread, Answer]:
    """Start `GET path` in a thread, so the test can act while it is in flight."""
    answer = Answer()

    def run() -> None:
        answer.started = time.perf_counter()
        answer.response = client.get(path, headers=bearer(user))
        answer.ended = time.perf_counter()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, answer


def wait_until(condition: Callable[[], bool], what: str, seconds: float = 10) -> None:
    """Wait for a condition, never a fixed sleep."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"never happened: {what}"
        time.sleep(0.05)


def active_count(admin_sql: AdminSql, sentinel: str) -> int:
    (count,) = admin_sql(
        "select count(*) from pg_stat_activity where usename = 'aibos_api' "
        f"and state = 'active' and query like '%{sentinel}%' "
        "and pid <> pg_backend_pid()"
    )
    return int(count)


def assert_unavailable(response: httpx.Response | None) -> None:
    assert response is not None
    assert response.status_code == 503, response.text
    assert response.json() == {
        "error": {
            "code": "database_unavailable",
            "message": "The database is unavailable.",
            "request_id": response.headers["x-request-id"],
        }
    }


def assert_clean_log(
    capsys: pytest.CaptureFixture[str],
    settings: Settings,
    sentinels: tuple[str, ...],
    expiries: int = 1,
) -> None:
    """Criterion 15: the one API log line for an expiry is `database unavailable` with
    `error: TransactionDeadlineExceeded`, and nothing sensitive is in the output."""
    captured = capsys.readouterr()
    everything = captured.out + captured.err
    lines = [json.loads(x) for x in captured.out.splitlines() if x.startswith("{")]
    outages = [x for x in lines if x["message"] == "database unavailable"]
    assert len(outages) == expiries, outages
    for outage in outages:
        assert outage["logger"] == "aibos_api.identity"
        assert outage["error"] == "TransactionDeadlineExceeded"
    assert not any("exception" in x for x in lines)  # no traceback line at all
    password = settings.engine_url.password
    assert password
    for forbidden in (*sentinels, "pg_sleep", password, "postgresql://", "Traceback"):
        assert forbidden not in everything


def with_probes(
    app: FastAPI,
    sentinel: str,
    *,
    sleep_seconds: int = 3,
    reached: threading.Event | None = None,
    release: threading.Event | None = None,
) -> FastAPI:
    """Routes under `UserSessionDep`, each a read only."""

    @app.get("/v1/probe-sleep")
    async def probe_sleep(session: UserSessionDep) -> dict[str, str]:
        await session.execute(text(f"select pg_sleep({sleep_seconds}), '{sentinel}'"))
        return {"slept": "yes"}

    @app.get("/v1/probe-pid")
    async def probe_pid(session: UserSessionDep) -> dict[str, int]:
        pid = (await session.execute(text("select pg_backend_pid()"))).scalar_one()
        return {"pid": int(pid)}

    @app.get("/v1/probe-commit")
    async def probe_commit(session: UserSessionDep) -> dict[str, str]:
        await session.execute(text(f"select 1, '{sentinel}'"))
        assert reached is not None and release is not None
        reached.set()
        while not release.is_set():  # the test freezes the proxy, then releases
            await asyncio.sleep(0.01)
        return {"returned": "yes"}  # the commit on exit meets the silent network

    return app


# --- criterion 9: silent mid-statement ----------------------------------------------


def test_deadline_a_connection_that_goes_silent_mid_statement_is_503_in_time(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    settings: Settings,
    auth_users: AuthUsers,
    admin_sql: AdminSql,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sentinel = f"t036-mid-{uuid.uuid4().hex[:8]}"
    app = with_probes(create_app(settings_via(proxy.start())), sentinel)
    numbers: dict[str, float] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            caller, answer = call_in_thread(client, "/v1/probe-sleep", auth_users[0])
            wait_until(
                lambda: active_count(admin_sql, sentinel) == 1, "the statement ran"
            )
            frozen_at = time.perf_counter()
            proxy.freeze()  # no socket is closed
            caller.join(HARD_STOP_SECONDS - 5)
            assert not caller.is_alive(), "the route was not bounded"
            assert_unavailable(answer.response)
            numbers["from_request"] = answer.elapsed
            numbers["from_freeze"] = answer.ended - frozen_at

    run_bounded(scenario)
    assert_clean_log(capsys, settings, (sentinel,))
    report(
        capsys,
        f"silent mid-statement: 503 {numbers['from_request']:.2f} s from the request "
        f"start, {numbers['from_freeze']:.2f} s from the freeze",
    )
    assert numbers["from_request"] < LIMIT_SECONDS


# --- criterion 10: a silent pooled connection (pre-ping) ------------------------------


def test_deadline_a_silent_pooled_connection_is_503_in_time_on_the_next_request(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    settings: Settings,
    auth_users: AuthUsers,
    capsys: pytest.CaptureFixture[str],
) -> None:
    app = create_app(settings_via(proxy.start()))
    numbers: dict[str, float] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            first = client.get("/v1/me", headers=bearer(auth_users[0]))
            assert first.status_code == 200, first.text  # the connection is pooled now
            proxy.freeze()
            started = time.perf_counter()
            second = client.get("/v1/me", headers=bearer(auth_users[0]))
            numbers["elapsed"] = time.perf_counter() - started
            assert_unavailable(second)

    run_bounded(scenario)
    assert_clean_log(capsys, settings, ())
    report(
        capsys,
        f"silent pooled connection (pre-ping): 503 {numbers['elapsed']:.2f} s",
    )
    assert numbers["elapsed"] < LIMIT_SECONDS


# --- criterion 11: silent at commit -------------------------------------------------


def test_deadline_a_connection_that_goes_silent_before_the_commit_is_503_in_time(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    settings: Settings,
    auth_users: AuthUsers,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sentinel = f"t036-commit-{uuid.uuid4().hex[:8]}"
    reached, release = threading.Event(), threading.Event()
    app = with_probes(
        create_app(settings_via(proxy.start())),
        sentinel,
        reached=reached,
        release=release,
    )
    numbers: dict[str, float] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            caller, answer = call_in_thread(client, "/v1/probe-commit", auth_users[0])
            assert reached.wait(10), "the route never ran its statement"
            frozen_at = time.perf_counter()
            proxy.freeze()
            # `FreezableProxy` checks its flag once per pass of a 0.1 s `select`, so a
            # chunk that arrives during that wait is still forwarded. Let each pump
            # come round to the flag before the COMMIT is sent, or the commit would
            # pass through and the test would not be silent at the commit.
            time.sleep(PROXY_SETTLE_SECONDS)
            release.set()  # the route returns; the commit on exit is what hangs
            caller.join(HARD_STOP_SECONDS - 5)
            assert not caller.is_alive(), "the commit was not bounded"
            assert_unavailable(answer.response)
            numbers["from_freeze"] = answer.ended - frozen_at

    run_bounded(scenario)
    assert_clean_log(capsys, settings, (sentinel,))
    report(
        capsys, f"silent at commit: 503 {numbers['from_freeze']:.2f} s from the freeze"
    )
    assert numbers["from_freeze"] < LIMIT_SECONDS


# --- criterion 12: the stuck connection is not reused -------------------------------


def test_deadline_the_discarded_connection_is_not_reused_and_the_next_request_works(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    settings: Settings,
    auth_users: AuthUsers,
    admin_sql: AdminSql,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sentinel = f"t036-reuse-{uuid.uuid4().hex[:8]}"
    port = proxy.start()
    app = with_probes(create_app(settings_via(port)), sentinel)
    # The API's engine settings with a pool of one: every request below would run on the
    # same connection, so a stuck one handed out again would be seen at once.
    engine = create_async_engine(
        settings_via(port).engine_url,
        hide_parameters=True,
        pool_size=1,
        max_overflow=0,
        pool_pre_ping=True,
        pool_timeout=db.POOL_TIMEOUT_SECONDS,
        connect_args={"connect_timeout": db.CONNECT_TIMEOUT_SECONDS},
    )
    db.guard_against_bypass_role(engine)
    numbers: dict[str, Any] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            app.state.session_factory = db.create_session_factory(engine)
            try:
                before = client.get("/v1/probe-pid", headers=bearer(auth_users[0]))
                assert before.status_code == 200, before.text
                numbers["pid_before"] = before.json()["pid"]
                caller, answer = call_in_thread(
                    client, "/v1/probe-sleep", auth_users[0]
                )
                wait_until(
                    lambda: active_count(admin_sql, sentinel) == 1, "the statement ran"
                )
                proxy.freeze()
                caller.join(HARD_STOP_SECONDS - 10)
                assert not caller.is_alive(), "the route was not bounded"
                assert_unavailable(answer.response)
                numbers["elapsed"] = answer.elapsed
                # Nothing waits in the background holding the connection.
                numbers["checked_out"] = engine.pool.checkedout()  # type: ignore[attr-defined]
                proxy.thaw()
                after = client.get("/v1/probe-pid", headers=bearer(auth_users[0]))
                assert after.status_code == 200, after.text
                numbers["pid_after"] = after.json()["pid"]
                me = client.get("/v1/me", headers=bearer(auth_users[0]))
                assert me.status_code == 200, me.text
            finally:
                assert client.portal is not None
                client.portal.call(engine.dispose)

    run_bounded(scenario)
    report(
        capsys,
        f"not reused: 503 {numbers['elapsed']:.2f} s, checked out after "
        f"{numbers['checked_out']}, backend pid {numbers['pid_before']} -> "
        f"{numbers['pid_after']}",
    )
    assert numbers["elapsed"] < LIMIT_SECONDS
    assert numbers["checked_out"] == 0
    assert numbers["pid_after"] != numbers["pid_before"]  # a new connection
    assert_clean_log(capsys, settings, (sentinel,))


# --- criterion 13: a slow statement on a healthy network ------------------------------


def test_deadline_a_slow_statement_on_a_healthy_network_is_503_and_the_server_cancels(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    settings: Settings,
    auth_users: AuthUsers,
    admin_sql: AdminSql,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sentinel = f"t036-slow-{uuid.uuid4().hex[:8]}"
    # Longer than the deadline (4 s), shorter than the 8 s statement timeout.
    app = with_probes(
        create_app(settings_via(proxy.start())), sentinel, sleep_seconds=6
    )
    numbers: dict[str, float] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            started = time.perf_counter()
            response = client.get("/v1/probe-sleep", headers=bearer(auth_users[0]))
            numbers["elapsed"] = time.perf_counter() - started
            assert_unavailable(response)
            # Stage 1 asked the server to cancel, and it did: the statement does not run
            # on until its own end (6 s after it started, 2 s after this answer).
            ended = time.monotonic()
            wait_until(
                lambda: active_count(admin_sql, sentinel) == 0,
                "the server cancelled the statement",
                seconds=1.0,
            )
            numbers["gone_after"] = time.monotonic() - ended

    run_bounded(scenario)
    assert_clean_log(capsys, settings, (sentinel,))
    report(
        capsys,
        f"healthy network, slow statement: 503 {numbers['elapsed']:.2f} s, statement "
        f"gone {numbers['gone_after']:.2f} s after the answer",
    )
    assert numbers["elapsed"] < LIMIT_SECONDS

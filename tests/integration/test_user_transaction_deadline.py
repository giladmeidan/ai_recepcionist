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

import httpx2
import pytest
from aibos_api.app import create_app
from aibos_api.core import db
from aibos_api.core.db import SessionDep
from aibos_api.core.settings import Settings
from aibos_api.modules.identity.service import UserSessionDep
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

# What a caller is promised: the same 5 s as /health.
LIMIT_SECONDS = 5.0
HARD_STOP_SECONDS = 25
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
        self.response: httpx2.Response | None = None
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


def assert_unavailable(response: httpx2.Response | None) -> None:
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
    port: int,
    expiries: int = 1,
    interruptions: int = 1,
) -> None:
    """Criterion 15: the one API log line for an expiry is `database unavailable` with
    `error: TransactionDeadlineExceeded`, and nothing sensitive is in the output: no
    SQL, no password or URL, and (psycopg's own cancel warning) no host or port.
    `interruptions` is the least the line must report: 1 when the first interruption
    ended the block, 2 or more when a wait did not let go."""
    captured = capsys.readouterr()
    everything = captured.out + captured.err
    lines = [json.loads(x) for x in captured.out.splitlines() if x.startswith("{")]
    outages = [x for x in lines if x["message"] == "database unavailable"]
    assert len(outages) == expiries, outages
    for outage in outages:
        assert outage["logger"] == "aibos_api.identity"
        assert outage["error"] == "TransactionDeadlineExceeded"
        assert outage["interruptions"] >= interruptions
    assert not any("exception" in x for x in lines)  # no traceback line at all
    password = settings.engine_url.password
    assert password
    forbidden_text = (
        *sentinels,
        "pg_sleep",
        password,
        "postgresql://",
        "Traceback",
        "127.0.0.1",
        f"port {port}",
    )
    for forbidden in forbidden_text:
        assert forbidden not in everything


class OneConnection:
    """The API's engine settings with a pool of one, and a record of its pool events:
    every request runs on the same connection, so a connection handed out again would be
    seen at once, and `events` shows directly what the pool did with each connection."""

    def __init__(self, settings: Settings) -> None:
        self.events: list[tuple[str, Any]] = []
        self.engine: AsyncEngine = create_async_engine(
            settings.engine_url,
            hide_parameters=True,
            pool_size=1,
            max_overflow=0,
            pool_pre_ping=True,
            pool_timeout=db.POOL_TIMEOUT_SECONDS,
            connect_args={"connect_timeout": db.CONNECT_TIMEOUT_SECONDS},
        )
        db.guard_against_bypass_role(self.engine)
        pool = self.engine.sync_engine.pool

        def record(name: str) -> Callable[..., None]:
            def listener(dbapi_connection: Any, *_: Any) -> None:
                self.events.append((name, dbapi_connection))

            return listener

        for name in ("checkout", "checkin", "invalidate"):
            event.listen(pool, name, record(name))

    def install(self, app: FastAPI) -> None:
        app.state.session_factory = db.create_session_factory(self.engine)

    def checked_out(self) -> int:
        return int(self.engine.pool.checkedout())  # type: ignore[attr-defined]

    def last_checkout(self) -> Any:
        return [c for name, c in self.events if name == "checkout"][-1]

    def after_last_checkout(self, name: str, connection: Any) -> bool:
        """Did the pool see `name` for `connection` after its latest checkout?"""
        start = max(i for i, (n, _) in enumerate(self.events) if n == "checkout")
        return any(n == name and c is connection for n, c in self.events[start:])


def with_probes(
    app: FastAPI,
    sentinel: str,
    *,
    sleep_seconds: float = 3,
    statements: int = 1,
    reached: threading.Event | None = None,
    release: threading.Event | None = None,
) -> FastAPI:
    """Routes under `UserSessionDep`, each a read only."""

    @app.get("/v1/probe-sleep")
    async def probe_sleep(session: UserSessionDep) -> dict[str, str]:
        for _ in range(statements):
            await session.execute(
                text(f"select pg_sleep({sleep_seconds}), '{sentinel}'")
            )
        return {"slept": "yes"}

    @app.get("/v1/probe-pid")
    async def probe_pid(session: UserSessionDep) -> dict[str, int]:
        pid = (await session.execute(text("select pg_backend_pid()"))).scalar_one()
        return {"pid": int(pid)}

    @app.get("/v1/probe-elsewhere")
    async def probe_elsewhere(session: UserSessionDep) -> dict[str, str]:
        await session.execute(text(f"select 1, '{sentinel}'"))
        assert reached is not None
        reached.set()
        await asyncio.sleep(10)  # a wait that is not the database (a provider call)
        return {"slept": "yes"}

    @app.get("/v1/probe-sub")
    async def probe_sub(session: UserSessionDep) -> dict[str, Any]:
        row = (
            await session.execute(
                text(
                    "select pg_backend_pid(), "
                    "(current_setting('request.jwt.claims')::json ->> 'sub')"
                )
            )
        ).one()
        return {"pid": int(row[0]), "sub": row[1]}

    @app.get("/v1/probe-context")
    async def probe_context(session: SessionDep) -> dict[str, Any]:
        # No user context: what a connection carries when it is handed out again.
        row = (
            await session.execute(
                text(
                    "select pg_backend_pid(), current_user::text, "
                    "coalesce(current_setting('request.jwt.claims', true), ''), "
                    "current_setting('statement_timeout')"
                )
            )
        ).one()
        return {"pid": int(row[0]), "user": row[1], "claims": row[2], "timeout": row[3]}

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
    port = proxy.start()
    app = with_probes(create_app(settings_via(port)), sentinel)
    numbers: dict[str, float] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            # Warm the token keys first (a cold app fetches them from local Auth on its
            # first request), so the number below is the deadline and not that fetch.
            warm = client.get("/v1/me", headers=bearer(auth_users[0]))
            assert warm.status_code == 200, warm.text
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
    assert_clean_log(capsys, settings, (sentinel,), port, interruptions=2)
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
    port = proxy.start()
    app = create_app(settings_via(port))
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
    assert_clean_log(capsys, settings, (), port, interruptions=2)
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
    port = proxy.start()
    app = with_probes(
        create_app(settings_via(port)), sentinel, reached=reached, release=release
    )
    numbers: dict[str, float] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            caller, answer = call_in_thread(client, "/v1/probe-commit", auth_users[0])
            assert reached.wait(10), "the route never ran its statement"
            frozen_at = time.perf_counter()
            proxy.freeze()
            # `freeze()` returns only when nothing more will be forwarded, so the COMMIT
            # the route sends once released meets a silent network. A 200 here would be
            # a real finding, not a race.
            release.set()  # the route returns; the commit on exit is what hangs
            caller.join(HARD_STOP_SECONDS - 5)
            assert not caller.is_alive(), "the commit was not bounded"
            assert_unavailable(answer.response)
            numbers["from_freeze"] = answer.ended - frozen_at

    run_bounded(scenario)
    assert_clean_log(capsys, settings, (sentinel,), port, interruptions=2)
    report(
        capsys, f"silent at commit: 503 {numbers['from_freeze']:.2f} s from the freeze"
    )
    assert numbers["from_freeze"] < LIMIT_SECONDS


# --- criteria 12 and Q1: the discarded connection is not reused -----------------------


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
    pool = OneConnection(settings_via(port))
    numbers: dict[str, Any] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            pool.install(app)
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
                numbers["checked_out"] = pool.checked_out()
                numbers["invalidated"] = pool.after_last_checkout(
                    "invalidate", pool.last_checkout()
                )
                numbers["checked_in"] = pool.after_last_checkout(
                    "checkin", pool.last_checkout()
                )
                proxy.thaw()
                after = client.get("/v1/probe-pid", headers=bearer(auth_users[0]))
                assert after.status_code == 200, after.text
                numbers["pid_after"] = after.json()["pid"]
                me = client.get("/v1/me", headers=bearer(auth_users[0]))
                assert me.status_code == 200, me.text
            finally:
                assert client.portal is not None
                client.portal.call(pool.engine.dispose)

    run_bounded(scenario)
    report(
        capsys,
        f"not reused: 503 {numbers['elapsed']:.2f} s, checked out after "
        f"{numbers['checked_out']}, backend pid {numbers['pid_before']} -> "
        f"{numbers['pid_after']}",
    )
    assert numbers["elapsed"] < LIMIT_SECONDS
    assert numbers["checked_out"] == 0
    assert numbers["invalidated"]  # the pool discarded it ...
    assert not numbers["checked_in"]  # ... and never took it back with the context
    assert numbers["pid_after"] != numbers["pid_before"]  # a new connection
    assert_clean_log(capsys, settings, (sentinel,), port, interruptions=2)


def test_deadline_a_slow_statement_on_a_healthy_network_invalidates_the_connection(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    settings: Settings,
    auth_users: AuthUsers,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The path where invalidation is the only barrier: the first interruption alone
    # ends it, psycopg's cancel works and leaves the connection usable, with the
    # transaction's role and claims still set on it. Only SQLAlchemy treating the
    # cancellation as a disconnect keeps it from being handed out again. Under the
    # mutant `sqlalchemy.util.is_exit_exception = lambda e: False` this test is red.
    sentinel = f"t036-healthy-{uuid.uuid4().hex[:8]}"
    port = proxy.start()
    # T068: two statements, each under the 3 s statement timeout, together past the
    # 4 s deadline, so the deadline (not the server's 57014) lands in the second one.
    app = with_probes(
        create_app(settings_via(port)), sentinel, sleep_seconds=2.5, statements=2
    )
    pool = OneConnection(settings_via(port))
    numbers: dict[str, Any] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            pool.install(app)
            try:
                before = client.get("/v1/probe-pid", headers=bearer(auth_users[0]))
                numbers["pid_before"] = before.json()["pid"]
                slow = client.get("/v1/probe-sleep", headers=bearer(auth_users[0]))
                assert_unavailable(slow)
                connection = pool.last_checkout()
                numbers["invalidated"] = pool.after_last_checkout(
                    "invalidate", connection
                )
                numbers["checked_in"] = pool.after_last_checkout("checkin", connection)
                after = client.get("/v1/probe-pid", headers=bearer(auth_users[0]))
                numbers["pid_after"] = after.json()["pid"]
            finally:
                assert client.portal is not None
                client.portal.call(pool.engine.dispose)

    run_bounded(scenario)
    report(
        capsys,
        f"healthy network, pool of one: invalidated {numbers['invalidated']}, "
        f"backend pid {numbers['pid_before']} -> {numbers['pid_after']}",
    )
    assert numbers["invalidated"]
    assert not numbers["checked_in"]
    assert numbers["pid_after"] != numbers["pid_before"]
    assert_clean_log(capsys, settings, (sentinel,), port)


# --- the expiry outside a statement (R1, S1, S3, Q2) ----------------------------------


def test_deadline_an_expiry_outside_a_statement_on_a_silent_network_is_503_in_time(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    settings: Settings,
    auth_users: AuthUsers,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The deadline lands in a wait that is not the database; the rollback that follows
    # is the first database wait to meet the silent network. With only two interruptions
    # psycopg ran its whole clean-up and this answered after about 14.5 s.
    sentinel = f"t036-elsewhere-{uuid.uuid4().hex[:8]}"
    reached = threading.Event()
    port = proxy.start()
    app = with_probes(create_app(settings_via(port)), sentinel, reached=reached)
    pool = OneConnection(settings_via(port))
    numbers: dict[str, Any] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            pool.install(app)
            try:
                before = client.get("/v1/probe-pid", headers=bearer(auth_users[0]))
                numbers["pid_before"] = before.json()["pid"]
                caller, answer = call_in_thread(
                    client, "/v1/probe-elsewhere", auth_users[0]
                )
                assert reached.wait(10), "the route never ran its statement"
                frozen_at = time.perf_counter()
                proxy.freeze()  # the next bytes are the ROLLBACK, seconds from now
                caller.join(HARD_STOP_SECONDS - 10)
                assert not caller.is_alive(), "the rollback was not bounded"
                assert_unavailable(answer.response)
                numbers["from_freeze"] = answer.ended - frozen_at
                numbers["checked_out"] = pool.checked_out()
                numbers["invalidated"] = pool.after_last_checkout(
                    "invalidate", pool.last_checkout()
                )
                proxy.thaw()
                after = client.get("/v1/probe-pid", headers=bearer(auth_users[0]))
                numbers["pid_after"] = after.json()["pid"]
            finally:
                assert client.portal is not None
                client.portal.call(pool.engine.dispose)

    run_bounded(scenario)
    report(
        capsys,
        f"expiry outside a statement, silent: 503 {numbers['from_freeze']:.2f} s from "
        f"the freeze, checked out {numbers['checked_out']}",
    )
    assert numbers["from_freeze"] < LIMIT_SECONDS
    assert numbers["checked_out"] == 0
    assert numbers["invalidated"]
    assert numbers["pid_after"] != numbers["pid_before"]
    assert_clean_log(capsys, settings, (sentinel,), port, interruptions=3)


def test_deadline_an_expiry_outside_a_statement_on_a_healthy_network_reuses_it_clean(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    settings: Settings,
    auth_users: AuthUsers,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # S3: the one path where a connection that hit the deadline is handed out again.
    # The rollback is what keeps user A's transaction-local role, claims and statement
    # timeout from reaching the next request on the same backend.
    sentinel = f"t036-clean-{uuid.uuid4().hex[:8]}"
    reached = threading.Event()
    port = proxy.start()
    app = with_probes(create_app(settings_via(port)), sentinel, reached=reached)
    pool = OneConnection(settings_via(port))
    a, b = auth_users
    numbers: dict[str, Any] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            pool.install(app)
            try:
                before = client.get("/v1/probe-sub", headers=bearer(a))
                numbers["pid_before"] = before.json()["pid"]
                expired = client.get("/v1/probe-elsewhere", headers=bearer(a))
                assert_unavailable(expired)
                connection = pool.last_checkout()
                numbers["invalidated"] = pool.after_last_checkout(
                    "invalidate", connection
                )
                numbers["checked_in"] = pool.after_last_checkout("checkin", connection)
                clean = client.get("/v1/probe-context", headers=bearer(a))
                numbers["context"] = clean.json()
                as_b = client.get("/v1/probe-sub", headers=bearer(b))
                numbers["as_b"] = as_b.json()
            finally:
                assert client.portal is not None
                client.portal.call(pool.engine.dispose)

    run_bounded(scenario)
    context = numbers["context"]
    report(
        capsys,
        f"expiry outside a statement, healthy: same backend {numbers['pid_before']} -> "
        f"{context['pid']}, user {context['user']}, claims {context['claims']!r}, "
        f"statement_timeout {context['timeout']}",
    )
    assert not numbers["invalidated"]  # rolled back, not discarded ...
    assert numbers["checked_in"]  # ... so the same backend is handed out again
    assert context["pid"] == numbers["pid_before"]  # the reuse the next lines inspect
    assert context["user"] == "aibos_api"  # no `authenticated`
    assert context["claims"] == ""  # no claims of user A
    assert context["timeout"] == "0"  # the login role's own value, not the user's 3s
    assert numbers["as_b"] == {"pid": context["pid"], "sub": str(b.id)}
    assert_clean_log(capsys, settings, (sentinel,), port)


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
    port = proxy.start()
    # T068: two statements, each under the 3 s statement timeout, together past the
    # 4 s deadline, so the deadline (not the server's 57014) lands in the second one.
    # 2.75 s each: left alone, the second would end about 1.5 s after the answer, so
    # the 1 s window below tells the server's cancel from its natural end.
    app = with_probes(
        create_app(settings_via(port)), sentinel, sleep_seconds=2.75, statements=2
    )
    numbers: dict[str, float] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            started = time.perf_counter()
            response = client.get("/v1/probe-sleep", headers=bearer(auth_users[0]))
            numbers["elapsed"] = time.perf_counter() - started
            assert_unavailable(response)
            # Stage 1 asked the server to cancel, and it did: the statement does not run
            # on until its own end (the second one: about 1.5 s after this answer).
            ended = time.monotonic()
            wait_until(
                lambda: active_count(admin_sql, sentinel) == 0,
                "the server cancelled the statement",
                seconds=1.0,
            )
            numbers["gone_after"] = time.monotonic() - ended

    run_bounded(scenario)
    assert_clean_log(capsys, settings, (sentinel,), port)
    report(
        capsys,
        f"healthy network, slow statement: 503 {numbers['elapsed']:.2f} s, statement "
        f"gone {numbers['gone_after']:.2f} s after the answer",
    )
    assert numbers["elapsed"] < LIMIT_SECONDS

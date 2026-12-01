"""The server-side bounds behind the user-transaction deadline (T068).

The context statement sets two transaction-local bounds the server enforces:
- `statement_timeout` (3 s, under the 4 s client deadline): a slow statement on a
  healthy network ends on the server with 57014, so the client rolls back and keeps the
  connection instead of cancelling it and throwing it away (T036 security S5);
- `idle_in_transaction_session_timeout` (5 s, over the client's whole 4.5 s bound): a
  backend whose client gave up while its transaction was live is ended by the server,
  so its locks are released (the orphaned backend).

A transaction-local setting reverts when a statement error aborts the transaction, so
an orphan left in an aborted transaction is not ended by the idle timeout. It holds no
lock there (the abort releases them), only a connection slot (follow-up row T090).

Real local Postgres, real constants unless a test says it patches one, `aibos_api` with
RLS on. `FreezableProxy.freeze()` makes a connection silent (no RST, no FIN). Nothing is
written: reads, `pg_sleep` and advisory transaction locks. Every scenario runs under a
hard stop, and every backend a scenario leaves is terminated in `finally`. Timings are
printed (run with `-s`).
"""

import asyncio
import json
import secrets
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any, Protocol

import pytest
from aibos_api.app import create_app
from aibos_api.core import db
from aibos_api.core.db import SessionDep, TransactionDeadlineExceeded
from aibos_api.core.settings import Settings
from aibos_api.modules.identity import _auth_context
from aibos_api.modules.identity.service import (
    UserContext,
    UserSessionDep,
    user_session_scope,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

# What a caller is promised on a user route (T036): the same 5 s as /health.
LIMIT_SECONDS = 5.0
# The decided bounds, as numbers (criterion 1 pins the strings).
STATEMENT_TIMEOUT_SECONDS = 3.0
IDLE_TIMEOUT_SECONDS = 5.0
# Room for a loaded shared stack on a server-side timer, and for `admin_sql`'s own
# round trip (a `psql` in the db container) in each poll.
SERVER_SLACK_SECONDS = 2.0
HARD_STOP_SECONDS = 30
AdminSql = Callable[[str], list[str]]
USER = UserContext(user_id=uuid.UUID("33333333-3333-4333-8333-333333333333"))


class AuthUser(Protocol):
    @property
    def id(self) -> uuid.UUID: ...
    @property
    def token(self) -> str: ...


AuthUsers = tuple[AuthUser, AuthUser]


# --- helpers --------------------------------------------------------------------------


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
    assert not runner.is_alive(), "the scenario did not finish: a bound is missing"
    if failure:
        raise failure[0]


def wait_until(condition: Callable[[], bool], what: str, seconds: float = 10) -> float:
    """Poll a condition (never a fixed sleep); return the monotonic time it held."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, f"never happened: {what}"
        time.sleep(0.05)
    return time.monotonic()


def report(capsys: pytest.CaptureFixture[str], line: str) -> None:
    with capsys.disabled():
        print(f"T068 {line}")


def bearer(user: AuthUser) -> dict[str, str]:
    return {"Authorization": f"Bearer {user.token}"}


def lock_key() -> int:
    """A fresh advisory lock key, so parallel runs on the shared stack never meet."""
    return secrets.randbelow(2**62) + 1


def lock_is_free(admin_sql: AdminSql, key: int) -> bool:
    # A try-lock in the admin's own transaction, released when it ends.
    (free,) = admin_sql(f"select pg_try_advisory_xact_lock({key})")
    return free == "t"


def backend_state(admin_sql: AdminSql, pid: int) -> str:
    """The backend's `pg_stat_activity` state, or `gone`."""
    rows = admin_sql(
        f"select coalesce(state, '') from pg_stat_activity where pid = {pid}"
    )
    return rows[0] if rows else "gone"


def terminate(admin_sql: AdminSql, pid: int | None) -> None:
    if pid is not None:
        admin_sql(f"select pg_terminate_backend({pid})")


def active_pids(admin_sql: AdminSql, sentinel: str) -> list[int]:
    rows = admin_sql(
        "select pid from pg_stat_activity where usename = 'aibos_api' "
        f"and state = 'active' and query like '%{sentinel}%' "
        "and pid <> pg_backend_pid()"
    )
    return [int(x) for x in rows if x]


def log_lines(captured: str) -> list[dict[str, Any]]:
    return [json.loads(x) for x in captured.splitlines() if x.startswith("{")]


def assert_nothing_sensitive(
    everything: str, settings: Settings, sentinels: tuple[str, ...], port: int | None
) -> None:
    """Criterion 11: no SQL, sentinel, password, URL, host, port or traceback."""
    password = settings.engine_url.password
    assert password
    forbidden = [*sentinels, "pg_sleep", "pg_advisory", password, "postgresql://"]
    forbidden += ["Traceback", "127.0.0.1"]
    if port is not None:
        forbidden.append(f"port {port}")
    for text_ in forbidden:
        assert text_ not in everything, text_


def assert_unavailable(response: Any) -> None:
    assert response is not None
    assert response.status_code == 503, response.text
    assert response.json() == {
        "error": {
            "code": "database_unavailable",
            "message": "The database is unavailable.",
            "request_id": response.headers["x-request-id"],
        }
    }


class Answer:
    def __init__(self) -> None:
        # No `httpx.Response` annotation: TestClient's response type changes with
        # lane B's T104 (httpx2).
        self.response: Any = None
        self.started = 0.0
        self.ended = 0.0

    @property
    def elapsed(self) -> float:
        return self.ended - self.started


def call_in_thread(
    client: TestClient, path: str, user: AuthUser
) -> tuple[threading.Thread, Answer]:
    answer = Answer()

    def run() -> None:
        answer.started = time.perf_counter()
        answer.response = client.get(path, headers=bearer(user))
        answer.ended = time.perf_counter()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, answer


class OneConnection:
    """The API's engine settings with a pool of one, and the pool's events, so the test
    sees directly whether the connection was kept or thrown away."""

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
        for name in ("checkout", "checkin", "invalidate"):
            event.listen(self.engine.sync_engine.pool, name, self._record(name))

    def _record(self, name: str) -> Callable[..., None]:
        def listener(dbapi_connection: Any, *_: Any) -> None:
            self.events.append((name, dbapi_connection))

        return listener

    def install(self, app: FastAPI) -> None:
        app.state.session_factory = db.create_session_factory(self.engine)

    def since_last_checkout(self, name: str) -> bool:
        start = max(i for i, (n, _) in enumerate(self.events) if n == "checkout")
        connection = self.events[start][1]
        return any(n == name and c is connection for n, c in self.events[start:])


def with_probes(app: FastAPI, sentinel: str) -> FastAPI:
    """Routes under `UserSessionDep` (and one without a user), each a read only."""

    @app.get("/v1/t068-pid")
    async def t068_pid(session: UserSessionDep) -> dict[str, int]:
        pid = (await session.execute(text("select pg_backend_pid()"))).scalar_one()
        return {"pid": int(pid)}

    @app.get("/v1/t068-sub")
    async def t068_sub(session: UserSessionDep) -> dict[str, Any]:
        row = (
            await session.execute(
                text(
                    "select pg_backend_pid(), "
                    "(current_setting('request.jwt.claims')::json ->> 'sub')"
                )
            )
        ).one()
        return {"pid": int(row[0]), "sub": row[1]}

    @app.get("/v1/t068-slow")
    async def t068_slow(session: UserSessionDep) -> dict[str, str]:
        # One statement longer than the statement timeout and the deadline.
        await session.execute(text(f"select pg_sleep(6), '{sentinel}'"))
        return {"slept": "yes"}

    @app.get("/v1/t068-two-statements")
    async def t068_two_statements(session: UserSessionDep) -> dict[str, str]:
        # Each under the statement timeout, together past the deadline.
        for _ in range(2):
            await session.execute(text(f"select pg_sleep(2.5), '{sentinel}'"))
        return {"slept": "yes"}

    @app.get("/v1/t068-stuck")
    async def t068_stuck(session: UserSessionDep) -> dict[str, str]:
        await session.execute(text(f"select pg_sleep(10), '{sentinel}'"))
        return {"slept": "yes"}

    @app.get("/v1/t068-idle-then-read")
    async def t068_idle_then_read(session: UserSessionDep) -> dict[str, str]:
        await session.execute(text("select 1"))
        await asyncio.sleep(0.6)  # longer than the patched idle timeout
        await session.execute(text(f"select 2, '{sentinel}'"))
        return {"read": "yes"}

    @app.get("/v1/t068-idle-then-commit")
    async def t068_idle_then_commit(session: UserSessionDep) -> dict[str, str]:
        await session.execute(text(f"select 1, '{sentinel}'"))
        await asyncio.sleep(0.6)  # longer than the patched idle timeout
        return {"returned": "yes"}  # the commit on exit meets the ended backend

    @app.get("/v1/t068-context")
    async def t068_context(session: SessionDep) -> dict[str, Any]:
        row = (
            await session.execute(
                text(
                    "select pg_backend_pid(), current_user::text, "
                    "current_setting('statement_timeout'), "
                    "current_setting('idle_in_transaction_session_timeout')"
                )
            )
        ).one()
        return {"pid": int(row[0]), "user": row[1], "statement": row[2], "idle": row[3]}

    return app


# --- criterion 3: set inside the scope, gone after it ---------------------------------


def test_bounds_are_set_inside_the_scope_and_gone_after_it(settings: Settings) -> None:
    numbers: dict[str, Any] = {}
    query = text(
        "select pg_backend_pid(), current_setting('statement_timeout'), "
        "current_setting('idle_in_transaction_session_timeout')"
    )

    async def main() -> None:
        engine = create_async_engine(
            settings.engine_url, hide_parameters=True, pool_size=1, max_overflow=0
        )
        db.guard_against_bypass_role(engine)
        factory = db.create_session_factory(engine)
        try:
            async with user_session_scope(factory, USER) as session:
                numbers["inside"] = tuple((await session.execute(query)).one())
            async with db.session_scope(factory) as session:
                numbers["after"] = tuple((await session.execute(query)).one())
        finally:
            await engine.dispose()

    run_bounded(lambda: asyncio.run(main()))
    print("pid, statement_timeout, idle timeout inside / after:", numbers)
    pid_inside, *inside = numbers["inside"]
    pid_after, *after = numbers["after"]
    assert inside == ["3s", "5s"]
    assert pid_after == pid_inside  # the same pooled connection ...
    assert after == ["0", "0"]  # ... back to the login role's own values


# --- criterion 4: the orphan in a live transaction releases its lock ------------------


def test_an_orphan_in_a_live_transaction_is_ended_by_the_server_and_frees_its_lock(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    settings: Settings,
    admin_sql: AdminSql,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The client gives up at the deadline while its transaction is live and holds a
    # lock (the deadline lands in a wait that is not the database, and the rollback
    # meets a silent network). Without the idle timeout the backend keeps the lock
    # until the server's TCP keepalive notices, about 2 h.
    sentinel = f"t068-orphan-{uuid.uuid4().hex[:8]}"
    key = lock_key()
    port = proxy.start()
    numbers: dict[str, Any] = {}

    async def client_side() -> None:
        engine = db.create_engine(settings_via(port))
        factory = db.create_session_factory(engine)
        started = time.perf_counter()
        try:
            with pytest.raises(TransactionDeadlineExceeded):
                async with user_session_scope(factory, USER) as session:
                    row = await session.execute(
                        text(
                            f"select pg_backend_pid(), pg_advisory_xact_lock({key}), "
                            f"'{sentinel}'"
                        )
                    )
                    numbers["pid"] = int(row.one()[0])
                    numbers["last_statement"] = time.monotonic()
                    # Held while the transaction lives (the server's timer is 5 s away).
                    numbers["held"] = not await asyncio.to_thread(
                        lock_is_free, admin_sql, key
                    )
                    await asyncio.to_thread(proxy.freeze)
                    await asyncio.sleep(10)  # a provider call, say
            numbers["client"] = time.perf_counter() - started
        finally:
            await engine.dispose()

    def scenario() -> None:
        try:
            asyncio.run(client_side())
            # Not asserted "still held" here: the client gives up about 0.5 s before
            # the server's timer, so that check would race. The build log's mutant run
            # (no idle timeout: the lock is never freed) is what shows the test bites.
            numbers["freed"] = wait_until(
                lambda: lock_is_free(admin_sql, key),
                "the server ended the orphan and its lock was released",
                seconds=IDLE_TIMEOUT_SECONDS + SERVER_SLACK_SECONDS + 5,
            )
            # Polled: the row can outlive the lock by a moment.
            wait_until(
                lambda: backend_state(admin_sql, numbers["pid"]) == "gone",
                "the server ended the orphan's session",
                seconds=SERVER_SLACK_SECONDS,
            )
            numbers["state"] = "gone"
        finally:
            terminate(admin_sql, numbers.get("pid"))

    run_bounded(scenario)
    captured = capsys.readouterr()
    after_last = numbers["freed"] - numbers["last_statement"]
    report(
        capsys,
        f"orphan, live transaction: client gave up after {numbers['client']:.2f} s; "
        f"lock free {after_last:.2f} s after the last statement; backend "
        f"{numbers['state']}",
    )
    assert numbers["held"]  # the orphan really held the lock ...
    assert numbers["client"] < LIMIT_SECONDS
    assert after_last < IDLE_TIMEOUT_SECONDS + SERVER_SLACK_SECONDS  # ... until then
    assert numbers["state"] == "gone"  # the server ended the session
    assert_nothing_sensitive(captured.out + captured.err, settings, (sentinel,), port)


# --- criterion 5: the orphan mid-statement --------------------------------------------


def test_an_orphan_mid_statement_ends_at_the_statement_timeout_and_frees_its_lock(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    settings: Settings,
    admin_sql: AdminSql,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sentinel = f"t068-midstmt-{uuid.uuid4().hex[:8]}"
    key = lock_key()
    port = proxy.start()
    numbers: dict[str, Any] = {}

    def freeze_then_watch() -> None:
        """Freeze once the statement runs, then poll the lock from here, while the
        client is still waiting on its deadline: the release comes before it returns."""
        try:
            wait_until(lambda: len(active_pids(admin_sql, sentinel)) == 1, "it ran")
            proxy.freeze()
            # Held while the statement runs (the statement timeout is 3 s away).
            numbers["held"] = not lock_is_free(admin_sql, key)
            numbers["freed"] = wait_until(
                lambda: lock_is_free(admin_sql, key),
                "the statement timeout aborted the orphan's transaction",
                seconds=STATEMENT_TIMEOUT_SECONDS + SERVER_SLACK_SECONDS + 5,
            )
        except BaseException as exc:  # noqa: BLE001 - reported by the scenario
            numbers["watch_failed"] = exc

    watcher = threading.Thread(target=freeze_then_watch, daemon=True)

    async def client_side() -> None:
        engine = db.create_engine(settings_via(port))
        factory = db.create_session_factory(engine)
        started = time.perf_counter()
        try:
            with pytest.raises(TransactionDeadlineExceeded):
                async with user_session_scope(factory, USER) as session:
                    row = await session.execute(
                        text(f"select pg_backend_pid(), pg_advisory_xact_lock({key})")
                    )
                    numbers["pid"] = int(row.one()[0])
                    watcher.start()
                    numbers["statement"] = time.monotonic()
                    await session.execute(text(f"select pg_sleep(10), '{sentinel}'"))
            numbers["client"] = time.perf_counter() - started
            numbers["client_ended"] = time.monotonic()
        finally:
            await engine.dispose()

    def scenario() -> None:
        try:
            asyncio.run(client_side())
            assert watcher.ident is not None, "the scope ended before the statement"
            watcher.join(STATEMENT_TIMEOUT_SECONDS + SERVER_SLACK_SECONDS + 10)
            assert not watcher.is_alive(), "the watcher did not finish"
            if "watch_failed" in numbers:
                raise numbers["watch_failed"]
            numbers["state"] = backend_state(admin_sql, numbers["pid"])
        finally:
            terminate(admin_sql, numbers.get("pid"))

    run_bounded(scenario)
    captured = capsys.readouterr()
    after_start = numbers["freed"] - numbers["statement"]
    report(
        capsys,
        f"orphan mid-statement: client gave up after {numbers['client']:.2f} s; lock "
        f"free {after_start:.2f} s after the statement started; backend "
        f"{numbers['state']!r} (holds no lock; T090)",
    )
    assert numbers["held"]  # the orphan really held the lock ...
    assert numbers["client"] < LIMIT_SECONDS
    assert after_start < STATEMENT_TIMEOUT_SECONDS + SERVER_SLACK_SECONDS  # ... till
    # The server released it on its own, while the client was still waiting.
    assert numbers["freed"] < numbers["client_ended"]
    assert_nothing_sensitive(captured.out + captured.err, settings, (sentinel,), port)


# --- criterion 6: a slow statement on a healthy network keeps its connection (S5) -----


def test_a_slow_statement_on_a_healthy_network_ends_on_the_server_keeps_the_connection(
    settings: Settings,
    auth_users: AuthUsers,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The kept connection is now the common path after a 57014, so what it carries
    # into the next request matters: nothing of user A, and user B sees only B.
    sentinel = f"t068-slow-{uuid.uuid4().hex[:8]}"
    a, b = auth_users
    app = with_probes(create_app(settings), sentinel)
    pool = OneConnection(settings)
    numbers: dict[str, Any] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            pool.install(app)
            try:
                before = client.get("/v1/t068-pid", headers=bearer(a))
                assert before.status_code == 200, before.text
                numbers["pid_before"] = before.json()["pid"]
                started = time.perf_counter()
                slow = client.get("/v1/t068-slow", headers=bearer(a))
                numbers["elapsed"] = time.perf_counter() - started
                assert_unavailable(slow)
                numbers["invalidated"] = pool.since_last_checkout("invalidate")
                numbers["checked_in"] = pool.since_last_checkout("checkin")
                context = client.get("/v1/t068-context")  # no user context
                assert context.status_code == 200, context.text
                numbers["context"] = context.json()
                as_b = client.get("/v1/t068-sub", headers=bearer(b))
                assert as_b.status_code == 200, as_b.text
                numbers["as_b"] = as_b.json()
                after = client.get("/v1/t068-pid", headers=bearer(a))
                assert after.status_code == 200, after.text
                numbers["pid_after"] = after.json()["pid"]
            finally:
                assert client.portal is not None
                client.portal.call(pool.engine.dispose)

    run_bounded(scenario)
    captured = capsys.readouterr()
    outages = [
        x for x in log_lines(captured.out) if x["message"] == "database unavailable"
    ]
    report(
        capsys,
        f"healthy slow statement: context after {numbers['context']}, user B "
        f"{numbers['as_b']}",
    )
    report(
        capsys,
        f"healthy slow statement: 503 {numbers['elapsed']:.2f} s, invalidated "
        f"{numbers['invalidated']}, backend pid {numbers['pid_before']} -> "
        f"{numbers['pid_after']}",
    )
    assert numbers["elapsed"] < 4.0  # the server ended it before the client deadline
    assert len(outages) == 1, outages
    assert outages[0]["error"] == "OperationalError"
    assert outages[0]["driver_error"] == "QueryCanceled"
    assert "interruptions" not in outages[0]  # the deadline never fired
    assert not numbers["invalidated"]  # no discard ...
    assert numbers["checked_in"]  # ... it went back to the pool ...
    assert numbers["pid_after"] == numbers["pid_before"]  # ... and served the next one
    assert numbers["context"] == {
        "pid": numbers["pid_before"],  # the kept backend, handed out again ...
        "user": "aibos_api",  # ... with no `authenticated`
        "statement": "0",  # ... and the login role's own timeouts
        "idle": "0",
    }
    assert numbers["as_b"] == {"pid": numbers["pid_before"], "sub": str(b.id)}
    assert_nothing_sensitive(captured.out + captured.err, settings, (sentinel,), None)


# --- criterion 7: a live client whose transaction the server ended --------------------


def test_a_live_client_whose_transaction_the_server_ended_answers_503(
    settings: Settings,
    auth_users: AuthUsers,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Only a blocked event loop can leave a live request idle past 5 s; a short patched
    # timeout stands in for it. The answer must be the 503, never a 500.
    sentinel = f"t068-ended-{uuid.uuid4().hex[:8]}"
    app = with_probes(create_app(settings), sentinel)
    pool = OneConnection(settings)
    numbers: dict[str, Any] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            pool.install(app)
            try:
                before = client.get("/v1/t068-pid", headers=bearer(auth_users[0]))
                numbers["pid_before"] = before.json()["pid"]
                monkeypatch.setattr(
                    _auth_context, "USER_IDLE_IN_TRANSACTION_TIMEOUT", "200ms"
                )
                ended = client.get(
                    "/v1/t068-idle-then-read", headers=bearer(auth_users[0])
                )
                assert_unavailable(ended)
                numbers["invalidated"] = pool.since_last_checkout("invalidate")
                # The same, met by the commit on exit instead of a statement.
                at_commit = client.get(
                    "/v1/t068-idle-then-commit", headers=bearer(auth_users[0])
                )
                monkeypatch.undo()
                assert_unavailable(at_commit)
                numbers["invalidated_at_commit"] = pool.since_last_checkout(
                    "invalidate"
                )
                after = client.get("/v1/t068-pid", headers=bearer(auth_users[0]))
                assert after.status_code == 200, after.text
                numbers["pid_after"] = after.json()["pid"]
            finally:
                monkeypatch.undo()
                assert client.portal is not None
                client.portal.call(pool.engine.dispose)

    run_bounded(scenario)
    captured = capsys.readouterr()
    outages = [
        x for x in log_lines(captured.out) if x["message"] == "database unavailable"
    ]
    report(
        capsys,
        f"server ended a live transaction: 503, driver error "
        f"{outages[0].get('driver_error') if outages else None}, backend pid "
        f"{numbers['pid_before']} -> {numbers['pid_after']}",
    )
    assert len(outages) == 2, outages  # the statement, then the commit
    for outage in outages:
        assert outage["driver_error"] == "IdleInTransactionSessionTimeout"
    assert numbers["invalidated"]
    assert numbers["invalidated_at_commit"]
    assert numbers["pid_after"] != numbers["pid_before"]
    assert_nothing_sensitive(captured.out + captured.err, settings, (sentinel,), None)


# --- criterion 9: one past the deadline beside healthy requests (T036 Q8) -------------


def test_one_request_past_the_deadline_does_not_disturb_another_users_requests(
    settings: Settings,
    auth_users: AuthUsers,
    admin_sql: AdminSql,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sentinel = f"t068-beside-{uuid.uuid4().hex[:8]}"
    app = with_probes(create_app(settings), sentinel)  # the app's own engine and pool
    a, b = auth_users
    numbers: dict[str, Any] = {"b": []}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            warm = client.get("/v1/me", headers=bearer(b))  # keys fetched once
            assert warm.status_code == 200, warm.text
            caller, answer = call_in_thread(client, "/v1/t068-two-statements", a)
            wait_until(lambda: len(active_pids(admin_sql, sentinel)) == 1, "A ran")
            (numbers["pid_a"],) = active_pids(admin_sql, sentinel)
            while caller.is_alive() and len(numbers["b"]) < 20:
                started = time.perf_counter()
                response = client.get("/v1/t068-sub", headers=bearer(b))
                ended = time.perf_counter()
                assert response.status_code == 200, response.text
                numbers["b"].append((response.json(), started, ended))
                time.sleep(0.2)
            caller.join(HARD_STOP_SECONDS - 10)
            assert not caller.is_alive(), "A was not bounded"
            assert_unavailable(answer.response)
            numbers["a"] = answer
            after = client.get("/v1/t068-sub", headers=bearer(a))
            assert after.status_code == 200, after.text
            numbers["after"] = after.json()

    run_bounded(scenario)
    captured = capsys.readouterr()
    outages = [
        x for x in log_lines(captured.out) if x["message"] == "database unavailable"
    ]
    a_answer: Answer = numbers["a"]
    during = [x for x in numbers["b"] if x[2] < a_answer.ended]
    report(
        capsys,
        f"beside: A 503 {a_answer.elapsed:.2f} s on backend {numbers['pid_a']}; "
        f"{len(during)} B requests answered 200 meanwhile, on backends "
        f"{sorted({x[0]['pid'] for x in during})}",
    )
    assert a_answer.elapsed < LIMIT_SECONDS
    assert len(during) >= 3  # B kept being served while A was stuck
    for body, _, _ in numbers["b"]:
        assert body["sub"] == str(b.id)
        assert body["pid"] != numbers["pid_a"]
    assert numbers["after"]["sub"] == str(a.id)
    assert len(outages) == 1, outages
    assert outages[0]["error"] == "TransactionDeadlineExceeded"
    assert_nothing_sensitive(captured.out + captured.err, settings, (sentinel,), None)


# --- criterion 10: two stuck at once on a silent network (T036 Q8) --------------------


def test_two_requests_stuck_at_once_on_a_silent_network_both_answer_in_time(
    proxy: Any,
    settings_via: Callable[[int], Settings],
    settings: Settings,
    auth_users: AuthUsers,
    admin_sql: AdminSql,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sentinel = f"t068-twostuck-{uuid.uuid4().hex[:8]}"
    port = proxy.start()
    app = with_probes(create_app(settings_via(port)), sentinel)
    numbers: dict[str, Any] = {}

    def scenario() -> None:
        with TestClient(app, raise_server_exceptions=False) as client:
            for user in auth_users:  # keys fetched, one connection pooled per user
                warm = client.get("/v1/me", headers=bearer(user))
                assert warm.status_code == 200, warm.text
            calls = [call_in_thread(client, "/v1/t068-stuck", u) for u in auth_users]
            wait_until(lambda: len(active_pids(admin_sql, sentinel)) == 2, "both ran")
            proxy.freeze()
            for caller, _ in calls:
                caller.join(HARD_STOP_SECONDS - 10)
                assert not caller.is_alive(), "a stuck request was not bounded"
            numbers["elapsed"] = [answer.elapsed for _, answer in calls]
            for _, answer in calls:
                assert_unavailable(answer.response)
            proxy.thaw()
            after = client.get("/v1/me", headers=bearer(auth_users[0]))
            assert after.status_code == 200, after.text

    run_bounded(scenario)
    captured = capsys.readouterr()
    outages = [
        x for x in log_lines(captured.out) if x["message"] == "database unavailable"
    ]
    report(
        capsys,
        "two stuck at once: 503 after "
        + ", ".join(f"{x:.2f} s" for x in numbers["elapsed"]),
    )
    assert all(x < LIMIT_SECONDS for x in numbers["elapsed"])
    assert len(outages) == 2, outages
    assert {x["error"] for x in outages} == {"TransactionDeadlineExceeded"}
    assert_nothing_sensitive(captured.out + captured.err, settings, (sentinel,), port)

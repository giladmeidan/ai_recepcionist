"""`python -m aibos_workers` as a process, in the cases that need no database (T034).

Subprocesses run `sys.executable -m aibos_workers` from the repo root with an explicit
environment, the password only in the environment (never in argv), and a `timeout=` so a
hang fails the test instead of the suite. The running, signal and queue-check cases need
the stack and live in `tests/integration/test_worker_process.py`.

"One line" means one JSON object on stdout at level ERROR, nothing on stderr, no
traceback. "No secret" means the sentinel password and `postgresql://` appear nowhere in
stdout or stderr.
"""

import asyncio
import json
import logging
import os
import queue
import socket
import struct
import subprocess
import sys
import threading
import time
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar

import procrastinate
import psycopg
import pytest
from aibos_api.core.db import UnsafeDatabaseRole
from aibos_api.core.jobs.port import JobQueueUnavailable
from aibos_api.core.jobs.procrastinate_adapter import (
    ProcrastinateJobQueue,
    StalledSweep,
    _QueueConnectionGuard,
)
from aibos_api.core.settings import Settings
from aibos_workers import worker
from pydantic import SecretStr

REPO_ROOT = Path(__file__).resolve().parents[3]
SENTINEL = "pw-sentinel-t034"
SUPABASE_URL = "http://127.0.0.1:54321"
# psycopg 3.3.9 `AsyncConnection.wait`: after a cancelled query it waits this long for
# the server to end it, then closes the connection.
PSYCOPG_CANCEL_WAIT_SECONDS = 5
# What the worker's startup check must keep to. Written here, not read from the product:
# a longer bound there must fail the test (T337).
PREFLIGHT_BOUND_SECONDS = 8


def closed_port() -> int:
    """A port that was bound and released, so connecting to it is refused."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def run_module(
    *args: str, env: dict[str, str] | None = None, timeout: float = 20
) -> subprocess.CompletedProcess[str]:
    base = {
        "PATH": os.environ.get("PATH", ""),
        "SUPABASE_URL": SUPABASE_URL,  # hermetic: no root .env needed
        # Pinned, because the root .env may set them: the "one line" cases need INFO,
        # and the sample needs an explicit local.
        "LOG_LEVEL": "INFO",
        "APP_ENV": "local",
    }
    return subprocess.run(
        [sys.executable, "-m", "aibos_workers", *args],
        cwd=REPO_ROOT,
        env={**base, **(env or {})},
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def database_url(port: int) -> str:
    return f"postgresql://aibos_api:{SENTINEL}@127.0.0.1:{port}/postgres"


def worker_url(port: int) -> str:
    return f"postgresql://aibos_worker:{SENTINEL}@127.0.0.1:{port}/postgres"


def logins(port: int, query: str = "") -> dict[str, str]:
    """Both settings a worker process needs (T043): `DATABASE_URL` is still required by
    the settings, `WORKER_DATABASE_URL` is what the worker connects with."""
    return {
        "DATABASE_URL": database_url(port) + query,
        "WORKER_DATABASE_URL": worker_url(port) + query,
    }


def one_error_line(result: subprocess.CompletedProcess[str]) -> dict[str, object]:
    """The single ERROR line on stdout, parsed. Nothing else is printed anywhere."""
    assert result.stderr == ""
    lines = result.stdout.splitlines()
    assert len(lines) == 1, lines
    entry = json.loads(lines[0])
    assert entry["level"] == "ERROR"
    assert "Traceback" not in result.stdout
    assert SENTINEL not in result.stdout + result.stderr
    assert "postgresql://" not in result.stdout + result.stderr
    assert isinstance(entry, dict)
    return entry


# AC 4 ------------------------------------------------------------------------------


def test_help_exits_zero_and_lists_the_flags() -> None:
    result = run_module("--help")
    assert result.returncode == 0
    for flag in ("--drain", "--enqueue-sample", "--lane {customers,background,all}"):
        assert flag in result.stdout


@pytest.mark.parametrize("arguments", [["--no-such-flag"], ["--lane", "default"]])
def test_an_unknown_flag_or_lane_exits_two(arguments: list[str]) -> None:
    result = run_module(*arguments)
    assert result.returncode == 2
    assert arguments[-1] in result.stderr


@pytest.mark.parametrize(
    "flag", ["--schema", "--role", "--queue-role", "--handlers", "--shutdown-timeout"]
)
def test_the_command_line_has_no_flag_for_the_test_seam(flag: str) -> None:
    result = run_module(flag, "x")
    assert result.returncode == 2
    assert flag in result.stderr


# AC 7 ------------------------------------------------------------------------------


def test_an_unreachable_database_is_one_line_naming_host_port_and_make_up() -> None:
    port = closed_port()
    result = run_module("--drain", env=logins(port), timeout=10)
    assert result.returncode == 1
    message = str(one_error_line(result)["message"])
    assert f"127.0.0.1:{port}" in message and "make up" in message
    assert "cannot reach" in message


# T043 AC 8 (ADR-044 decision 3): the worker's own login ---------------------------


def test_the_worker_connects_with_its_own_login_never_database_url() -> None:
    """The two URLs point at different closed ports: the line names the worker's."""
    api_port, worker_port = closed_port(), closed_port()
    result = run_module(
        "--drain",
        env={
            "DATABASE_URL": database_url(api_port),
            "WORKER_DATABASE_URL": worker_url(worker_port),
        },
        timeout=10,
    )
    assert result.returncode == 1
    message = str(one_error_line(result)["message"])
    assert f"127.0.0.1:{worker_port}" in message
    assert f"127.0.0.1:{api_port}" not in message


@pytest.mark.parametrize("worker_value", ["", "   "])
def test_the_worker_refuses_to_start_without_its_own_login(worker_value: str) -> None:
    """`DATABASE_URL` is set and reachable-looking; the worker still does not use it.
    An empty value in the environment beats the root `.env`. One fixed line, no URL,
    and no connection was tried."""
    port = closed_port()
    result = run_module(
        "--drain",
        env={
            "DATABASE_URL": database_url(port),
            "WORKER_DATABASE_URL": worker_value,
        },
        timeout=10,
    )
    assert result.returncode == 1
    message = str(one_error_line(result)["message"])
    assert message == (
        "WORKER_DATABASE_URL is required here. Run make up (it writes the worker login "
        "once the aibos_worker role exists, T043)."
    )
    assert "cannot reach" not in message  # so no connection was tried


def test_a_malformed_worker_url_never_echoes_the_rejected_value() -> None:
    result = run_module(
        "--drain",
        env={
            "DATABASE_URL": database_url(1),
            "WORKER_DATABASE_URL": f"mysql://u:{SENTINEL}@h/db",
        },
    )
    assert result.returncode == 1 and result.stderr == ""
    assert SENTINEL not in result.stdout
    assert len(result.stdout.splitlines()) == 1


# T053 AC 6: a server that completes the handshake, then never answers --------------


class SilentPostgres:
    """A fake Postgres on `127.0.0.1:<port>`: it refuses SSL and GSS encryption (`N`),
    answers a startup message with AuthenticationOk, a few `ParameterStatus`,
    `BackendKeyData` and `ReadyForQuery`, then reads every query and never replies. A
    cancel request is counted, then its connection closed, as a real server would,
    or, with `cancel_stalls`, read and never answered (a frozen network). Each
    connection has its own thread; all are daemons. `hung_up` gets, for each connection
    that finished the handshake, when it was answered and when the client hung up."""

    PARAMETERS: ClassVar[dict[str, str]] = {
        "server_version": "17.0",
        "server_encoding": "UTF8",
        "client_encoding": "UTF8",
        "DateStyle": "ISO, MDY",
        "TimeZone": "UTC",
        "integer_datetimes": "on",
        "standard_conforming_strings": "on",
    }

    def __init__(self, *, cancel_stalls: bool = False) -> None:
        self.cancel_stalls = cancel_stalls
        self.cancel_requests = 0
        self.hung_up: queue.Queue[tuple[float, float]] = queue.Queue()
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = int(self.server.getsockname()[1])
        self.connections: list[socket.socket] = []
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self) -> None:
        for sock in [self.server, *self.connections]:
            sock.close()

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            self.connections.append(client)
            threading.Thread(target=self._serve, args=(client,), daemon=True).start()

    @staticmethod
    def _read(client: socket.socket, size: int) -> bytes:
        data = b""
        while len(data) < size:
            chunk = client.recv(size - len(data))
            if not chunk:
                raise OSError("closed")
            data += chunk
        return data

    @staticmethod
    def _message(kind: bytes, body: bytes) -> bytes:
        return kind + struct.pack("!I", len(body) + 4) + body

    def _serve(self, client: socket.socket) -> None:
        try:
            while True:  # SSLRequest / GSSENCRequest, then the startup message
                (length,) = struct.unpack("!I", self._read(client, 4))
                body = self._read(client, length - 4)
                (code,) = struct.unpack("!I", body[:4])
                if code in (80877103, 80877104):  # SSL or GSS encryption: refuse
                    client.sendall(b"N")
                    continue
                if code == 80877102:  # CancelRequest
                    self.cancel_requests += 1
                    if self.cancel_stalls:
                        while client.recv(65536):
                            pass
                    client.close()
                    return
                break
            reply = self._message(b"R", struct.pack("!I", 0))  # AuthenticationOk
            for name, value in self.PARAMETERS.items():
                reply += self._message(b"S", f"{name}\0{value}\0".encode())
            reply += self._message(b"K", struct.pack("!II", 4242, 2424))
            reply += self._message(b"Z", b"I")
            client.sendall(reply)
            answered = time.monotonic()
            try:
                while client.recv(65536):  # read every query, answer nothing
                    pass
            finally:  # a reset is a hang-up too
                self.hung_up.put((answered, time.monotonic()))
        except OSError:
            return


@pytest.fixture
def silent_postgres(request: pytest.FixtureRequest) -> Iterator[SilentPostgres]:
    server = SilentPostgres(cancel_stalls=request.param == "cancel_stalls")
    yield server
    server.close()


@pytest.mark.parametrize(
    "silent_postgres", ["cancel_closes", "cancel_stalls"], indirect=True
)
def test_a_database_that_completes_the_handshake_then_never_answers_is_one_line_at_the_preflight_bound(  # noqa: E501 - the name AC 6 gives
    silent_postgres: SilentPostgres,
) -> None:
    """The bound is real (8 s), not shortened. At the bound the preflight hangs up its
    connection instead of cancelling the query: psycopg would answer a cancel by
    sending a cancel request and waiting 5 s more (10 s when that request stalls too),
    with one or two WARNING lines of its own (T053 build log, fix pass).

    Measured by the server, from its answer to the handshake, so the time the process
    takes to start, which depends on the machine, does not count (T337)."""
    port = silent_postgres.port
    result = run_module(
        "--drain",
        env=logins(port, "?sslmode=disable&gssencmode=disable"),
        # Well past the bound, with room for a slow start, so an overrun fails on the
        # assertions below, not here.
        timeout=PREFLIGHT_BOUND_SECONDS + 2 * PSYCOPG_CANCEL_WAIT_SECONDS + 30,
    )
    assert result.returncode == 1
    answered, hung_up = silent_postgres.hung_up.get(timeout=5)
    held = hung_up - answered
    # Not earlier: the connect itself succeeded, so `connect_timeout` did not end it.
    assert PREFLIGHT_BOUND_SECONDS - 0.5 <= held < PREFLIGHT_BOUND_SECONDS + 3, held
    assert silent_postgres.hung_up.empty()  # one connection, no second try
    assert one_error_line(result)["message"] == (
        f"the job queue could not be checked at 127.0.0.1:{port} (TimeoutError). "
        "Run make up."
    )
    assert silent_postgres.cancel_requests == 0  # hung up, never cancelled


# T053 fix pass (Code 4, QA 1, Security S1): `run_worker` maps a failure while
# running, with no database: an adapter that counts as open and a library run replaced.


@pytest.fixture
def open_queue() -> ProcrastinateJobQueue:
    queue = ProcrastinateJobQueue(
        _settings(
            database_url=SecretStr(database_url(5)),
            worker_database_url=SecretStr(worker_url(5)),
        ),
        [],
        login="worker",
    )
    queue._connector = procrastinate.PsycopgConnector(conninfo="")  # never used
    queue._guard = _QueueConnectionGuard("aibos_queue")
    return queue


def connector_failure() -> procrastinate.exceptions.ConnectorException:
    try:
        try:
            raise psycopg.OperationalError(f"postgresql://u:{SENTINEL}@h/db")
        except psycopg.OperationalError as inner:
            raise procrastinate.exceptions.ConnectorException("wrapped") from inner
    except procrastinate.exceptions.ConnectorException as outer:
        return outer


def run_with(queue: ProcrastinateJobQueue, library_run: Any) -> BaseException | None:
    """Run `queue.run_worker` with the library's run replaced; the error it raised."""

    async def scenario() -> None:
        await asyncio.wait_for(queue.run_worker([], None, wait=True), timeout=5)  # type: ignore[arg-type]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(procrastinate.App, "run_worker_async", library_run)
        try:
            asyncio.run(scenario())
        except BaseException as error:  # noqa: BLE001 - returned for the assertions
            return error
    return None


RUN_LINE = (
    "the worker stopped while running: {part} failed at 127.0.0.1:5 "
    "(ConnectorException from OperationalError). "
    "Run make up, then start the worker again."
)


def assert_no_text(error: BaseException | None) -> None:
    assert error is not None
    assert SENTINEL not in str(error) and SENTINEL not in repr(error)
    assert error.__cause__ is None and error.__context__ is None


def test_a_library_exception_while_running_is_one_line_with_class_names_only(
    open_queue: ProcrastinateJobQueue,
) -> None:
    async def fails(self: object, **kwargs: object) -> None:
        raise connector_failure()

    error = run_with(open_queue, fails)
    assert isinstance(error, JobQueueUnavailable)
    assert str(error) == RUN_LINE.format(part="its job queue connection")
    assert_no_text(error)


def test_a_failed_side_task_then_a_normal_return_is_one_line_naming_the_task(
    open_queue: ProcrastinateJobQueue,
) -> None:
    async def side_task_fails(self: object, **kwargs: object) -> None:
        logging.getLogger("procrastinate.worker.worker").error(
            "Side task listener failed",
            exc_info=connector_failure(),
            extra={"action": "side_task_failed", "task_name": "listener"},
        )

    error = run_with(open_queue, side_task_fails)
    assert isinstance(error, JobQueueUnavailable)
    assert str(error) == RUN_LINE.format(part="its listener side task")
    assert_no_text(error)


REFUSAL = "The database login 't053' can bypass Row-Level Security (test)."


def test_a_refusal_during_a_run_that_returns_normally_is_still_the_refusal(
    open_queue: ProcrastinateJobQueue,
) -> None:
    """Security S1: a drain that finishes on older connections, or a graceful stop,
    after the guard refused a new one."""
    guard = open_queue._guard
    assert guard is not None

    async def refused_then_returns(self: object, **kwargs: object) -> None:
        guard.refusal = REFUSAL  # the guard's record, as `__call__` leaves it

    error = run_with(open_queue, refused_then_returns)
    assert isinstance(error, UnsafeDatabaseRole) and str(error) == REFUSAL


def test_a_refusal_while_running_stops_the_library_run_gracefully(
    open_queue: ProcrastinateJobQueue,
) -> None:
    """Security S1: the run is cancelled, which `Worker.run` answers with its graceful
    stop; the refusal is raised after it."""
    guard = open_queue._guard
    assert guard is not None
    seen: list[str] = []

    def refuse() -> None:  # what `_QueueConnectionGuard.__call__` does on a refusal
        guard.refusal = REFUSAL
        guard.refused.set()

    async def runs_until_cancelled(self: object, **kwargs: object) -> None:
        asyncio.get_running_loop().call_later(0.05, refuse)
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            seen.append("graceful stop")
            await asyncio.sleep(0.05)  # the library's wait for the running job
            seen.append("stopped")
            raise

    error = run_with(open_queue, runs_until_cancelled)
    assert seen == ["graceful stop", "stopped"]
    assert isinstance(error, UnsafeDatabaseRole) and str(error) == REFUSAL


def test_a_cancel_from_outside_reaches_the_library_run_and_is_not_mapped(
    open_queue: ProcrastinateJobQueue,
) -> None:
    """A second Ctrl-C cancels the main task: the library's graceful stop must finish
    before the cancel goes on (criterion 3), and it is never mapped to an error."""
    seen: list[str] = []

    async def runs(self: object, **kwargs: object) -> None:
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            seen.append("graceful stop")
            await asyncio.sleep(0.05)  # the library's wait for the running job
            seen.append("stopped")
            raise

    async def scenario() -> list[str]:
        task = asyncio.ensure_future(open_queue.run_worker([], None, wait=True))  # type: ignore[arg-type]
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return list(seen)  # read before `asyncio.run` cancels what is left

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(procrastinate.App, "run_worker_async", runs)
        assert asyncio.run(scenario()) == ["graceful stop", "stopped"]


# T053 fix pass (Security S5): a warning is a JSON line through the policy -----------


def test_a_python_warning_is_a_json_log_line_not_stderr_text(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean_logging: None,
) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url(1))
    monkeypatch.setenv("WORKER_DATABASE_URL", worker_url(1))
    monkeypatch.setenv("SUPABASE_URL", SUPABASE_URL)
    # An explicit local stack, so the platform cap (T323) has its local default: CI has
    # no .env, and this test is about logging, not the cap.
    monkeypatch.setenv("APP_ENV", "local")

    async def warns(*args: object, **kwargs: object) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("always")
            warnings.warn("t053 sample warning", RuntimeWarning, stacklevel=1)

    monkeypatch.setattr(worker, "_serve", warns)
    try:
        assert worker.main([]) == 0
    finally:
        logging.captureWarnings(False)
    out = capsys.readouterr()
    assert out.err == ""
    (line,) = [json.loads(text) for text in out.out.splitlines()]
    assert line["logger"] == "py.warnings" and "t053 sample warning" in line["message"]


# AC 12 -----------------------------------------------------------------------------


def test_an_empty_database_url_is_the_validators_message() -> None:
    result = run_module("--drain", env={"DATABASE_URL": ""})
    assert result.returncode == 1
    message = str(one_error_line(result)["message"])
    assert message.startswith("DATABASE_URL is required. Run make up")
    assert "Value error" not in message


def test_a_malformed_database_url_never_echoes_the_rejected_value() -> None:
    result = run_module("--drain", env={"DATABASE_URL": f"mysql://u:{SENTINEL}@h/db"})
    assert result.returncode == 1 and result.stderr == ""
    assert SENTINEL not in result.stdout
    assert len(result.stdout.splitlines()) == 1


# AC 16 -----------------------------------------------------------------------------


def test_the_sample_is_refused_outside_the_local_stack_before_any_connection() -> None:
    port = closed_port()
    result = run_module(
        "--enqueue-sample",
        "--drain",
        env={**logins(port), "APP_ENV": "production"},
    )
    assert result.returncode == 1
    message = str(one_error_line(result)["message"])
    assert "local stack only" in message
    assert "cannot reach" not in message  # so no connection was tried


# AC 13 (in-process) ----------------------------------------------------------------


@pytest.fixture
def clean_logging() -> Iterator[None]:
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


def test_an_unexpected_error_is_its_class_name_only(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean_logging: None,
) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url(1))
    monkeypatch.setenv("WORKER_DATABASE_URL", worker_url(1))
    monkeypatch.setenv("SUPABASE_URL", SUPABASE_URL)
    # An explicit local stack, so the platform cap (T323) has its local default: CI has
    # no .env, and this test is about logging, not the cap.
    monkeypatch.setenv("APP_ENV", "local")

    async def explode(*args: object, **kwargs: object) -> None:
        raise RuntimeError(f"postgresql://u:{SENTINEL}@h/db")

    monkeypatch.setattr(worker, "_serve", explode)
    assert worker.main([]) == 1
    out = capsys.readouterr()
    (line,) = out.out.splitlines()
    entry = json.loads(line)
    assert entry["level"] == "ERROR" and "RuntimeError" in entry["message"]
    assert SENTINEL not in out.out + out.err
    assert "postgresql://" not in out.out + out.err
    assert out.err == ""


def test_an_interrupt_while_starting_exits_130_with_one_line(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean_logging: None,
) -> None:
    monkeypatch.setenv("DATABASE_URL", database_url(1))
    monkeypatch.setenv("WORKER_DATABASE_URL", worker_url(1))
    monkeypatch.setenv("SUPABASE_URL", SUPABASE_URL)
    # An explicit local stack, so the platform cap (T323) has its local default: CI has
    # no .env, and this test is about logging, not the cap.
    monkeypatch.setenv("APP_ENV", "local")

    async def interrupted(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(worker, "_serve", interrupted)
    assert worker.main([]) == 130
    (line,) = capsys.readouterr().out.splitlines()
    assert json.loads(line)["message"] == "interrupted (SIGINT)"


# S2: the sample needs APP_ENV set explicitly to local --------------------------------


def _settings(**values: object) -> Settings:
    values.setdefault("database_url", SecretStr(database_url(1)))
    values.setdefault("worker_database_url", SecretStr(worker_url(1)))
    values.setdefault("supabase_url", SUPABASE_URL)
    return Settings(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("settings", "code"),
    [
        (_settings(), 1),  # APP_ENV never set: the default "local" must not count
        (_settings(app_env="production"), 1),
        (_settings(app_env="local"), 0),
    ],
    ids=["unset", "production", "local"],
)
def test_the_sample_needs_an_explicit_local_app_env(
    settings: Settings,
    code: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    clean_logging: None,
) -> None:
    async def nothing(*args: object, **kwargs: object) -> None:
        return None

    monkeypatch.setattr(worker, "load_settings", lambda: settings)
    monkeypatch.setattr(worker, "_serve", nothing)
    assert worker.run_process(worker.Options(enqueue_sample=True)) == code
    assert ("local stack only" in capsys.readouterr().out) == (code == 1)


# Q1: the process passes the bound, the signal handlers and the mode to run_worker -----


@pytest.mark.parametrize("drain", [True, False])
def test_serve_passes_the_bound_the_handlers_and_the_mode_to_run_worker(
    drain: bool, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    seen: dict[str, Any] = {}
    order: list[str] = []

    async def nothing(self: object) -> None:
        return None

    async def sweep(self: object) -> StalledSweep:
        order.append("sweep")
        return StalledSweep()

    async def move(self: object) -> int:
        order.append("move")
        return 0

    async def run_worker(
        self: object, handlers: object, scope: object, **kw: Any
    ) -> None:
        order.append("run")
        seen.update(kw)

    for name in ("preflight", "open", "close"):
        monkeypatch.setattr(ProcrastinateJobQueue, name, nothing)
    monkeypatch.setattr(ProcrastinateJobQueue, "recover_stalled_jobs", sweep)
    monkeypatch.setattr(ProcrastinateJobQueue, "move_old_jobs", move)
    monkeypatch.setattr(ProcrastinateJobQueue, "run_worker", run_worker)

    # T455: a serving worker starts the billing tick; this test has no database for it
    # (the tick's own tests are `test_billing_tick.py`).
    async def no_tick(*args: object) -> None:
        return None

    monkeypatch.setattr(worker, "billing_tick", no_tick)
    with caplog.at_level(logging.INFO):
        asyncio.run(
            worker._serve(
                _settings(),
                worker.Options(drain=drain),
                schema="procrastinate",
                queue_role="aibos_queue",
                shutdown_timeout=3.5,
            )
        )
    assert seen["shutdown_timeout"] == 3.5
    assert seen["install_signal_handlers"] is True
    assert seen["wait"] is (not drain)
    # T066: the stalled jobs are put back BEFORE the worker fetches anything; T379: then
    # the jobs of older code are moved, those just put back too.
    assert order == ["sweep", "move", "run"]
    assert [r.getMessage() for r in caplog.records] == ["worker stopped"]
    with caplog.at_level(logging.INFO):
        seen["on_ready"]()  # `worker started` is only logged when the hook fires
    started = caplog.records[-1]
    assert started.getMessage() == "worker started"
    assert started.fields["shutdown_timeout_seconds"] == 3.5  # type: ignore[attr-defined]


# Q9: the runbook quotes what the code says ---------------------------------------

RUNBOOK = REPO_ROOT / "docs/runbooks/job-queue.md"
ADAPTER = REPO_ROOT / "apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py"
WORKER = REPO_ROOT / "apps/workers/src/aibos_workers/worker.py"


@pytest.mark.parametrize(
    ("fragment", "source"),
    [
        ("cannot reach the database", ADAPTER),
        ("the job queue could not be checked", ADAPTER),
        ("does not exist. ", ADAPTER),
        ("cannot switch to the job queue role", ADAPTER),
        ("procrastinate_jobs table. Apply the queue migrations", ADAPTER),
        ("is for the local stack only: it needs APP_ENV=local set", WORKER),
        ("interrupted (SIGINT)", WORKER),
        ("the worker failed (", WORKER),
        # T053: the lines of a failure while running
        ("the worker stopped while running: ", ADAPTER),
        ("Run make up, then start the worker again.", ADAPTER),
        ("side task", ADAPTER),
        ("its job queue connection", ADAPTER),
    ],
)
def test_every_startup_line_the_runbook_quotes_is_in_the_code(
    fragment: str, source: Path
) -> None:
    assert fragment in source.read_text(encoding="utf-8")
    section = RUNBOOK.read_text(encoding="utf-8").split("## 4. Running the worker")[1]
    assert fragment in section

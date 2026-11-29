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
import socket
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar

import pytest
from aibos_api.core.jobs.procrastinate_adapter import (
    PREFLIGHT_TIMEOUT_SECONDS,
    ProcrastinateJobQueue,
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


def test_help_exits_zero_and_lists_the_two_flags() -> None:
    result = run_module("--help")
    assert result.returncode == 0
    assert "--drain" in result.stdout and "--enqueue-sample" in result.stdout


def test_an_unknown_flag_exits_two() -> None:
    result = run_module("--no-such-flag")
    assert result.returncode == 2
    assert "--no-such-flag" in result.stderr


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
    result = run_module("--drain", env={"DATABASE_URL": database_url(port)}, timeout=10)
    assert result.returncode == 1
    message = str(one_error_line(result)["message"])
    assert f"127.0.0.1:{port}" in message and "make up" in message
    assert "cannot reach" in message


# T053 AC 6: a server that completes the handshake, then never answers --------------


class SilentPostgres:
    """A fake Postgres on `127.0.0.1:<port>`: it refuses SSL and GSS encryption (`N`),
    answers a startup message with AuthenticationOk, a few `ParameterStatus`,
    `BackendKeyData` and `ReadyForQuery`, then reads every query and never replies. A
    cancel request is read and its connection closed, as a real server would, without
    touching the query. Each connection has its own thread; all are daemons."""

    PARAMETERS: ClassVar[dict[str, str]] = {
        "server_version": "17.0",
        "server_encoding": "UTF8",
        "client_encoding": "UTF8",
        "DateStyle": "ISO, MDY",
        "TimeZone": "UTC",
        "integer_datetimes": "on",
        "standard_conforming_strings": "on",
    }

    def __init__(self) -> None:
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
                if code == 80877102:  # CancelRequest: nothing to cancel, hang up
                    client.close()
                    return
                break
            reply = self._message(b"R", struct.pack("!I", 0))  # AuthenticationOk
            for name, value in self.PARAMETERS.items():
                reply += self._message(b"S", f"{name}\0{value}\0".encode())
            reply += self._message(b"K", struct.pack("!II", 4242, 2424))
            reply += self._message(b"Z", b"I")
            client.sendall(reply)
            while client.recv(65536):  # read every query, answer nothing
                pass
        except OSError:
            return


@pytest.fixture
def silent_postgres() -> Iterator[SilentPostgres]:
    server = SilentPostgres()
    yield server
    server.close()


def test_a_database_that_completes_the_handshake_then_never_answers_is_one_line_at_the_preflight_bound(  # noqa: E501 - the name AC 6 gives
    silent_postgres: SilentPostgres,
) -> None:
    """The bound is real (8 s), not shortened. What the run showed (T053 build log):
    at the bound psycopg cancels the query, then waits up to 5 s more for the server
    to end it (`AsyncConnection.wait`) and logs one WARNING of its own before closing.
    So the process ends about 13 s after the start, with that line before ours."""
    port = silent_postgres.port
    url = f"{database_url(port)}?sslmode=disable&gssencmode=disable"
    started = time.monotonic()
    result = run_module(
        "--drain",
        env={"DATABASE_URL": url},
        timeout=PREFLIGHT_TIMEOUT_SECONDS + PSYCOPG_CANCEL_WAIT_SECONDS + 3,
    )
    elapsed = time.monotonic() - started
    assert result.returncode == 1
    # Not earlier: the connect itself succeeded, so `connect_timeout` did not end it.
    assert elapsed >= PREFLIGHT_TIMEOUT_SECONDS - 0.5, elapsed
    assert result.stderr == ""
    assert SENTINEL not in result.stdout and "Traceback" not in result.stdout
    assert "postgresql://" not in result.stdout
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    assert [(line["level"], line["logger"], line["message"]) for line in lines] == [
        (
            "WARNING",
            "psycopg",
            "query not terminated after cancellation: closing connection",
        ),
        (
            "ERROR",
            "aibos_workers.worker",
            (
                f"the job queue could not be checked at 127.0.0.1:{port} "
                "(TimeoutError). Run make up."
            ),
        ),
    ]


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
        env={"DATABASE_URL": database_url(port), "APP_ENV": "production"},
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
    monkeypatch.setenv("SUPABASE_URL", SUPABASE_URL)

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
    monkeypatch.setenv("SUPABASE_URL", SUPABASE_URL)

    async def interrupted(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(worker, "_serve", interrupted)
    assert worker.main([]) == 130
    (line,) = capsys.readouterr().out.splitlines()
    assert json.loads(line)["message"] == "interrupted (SIGINT)"


# S2: the sample needs APP_ENV set explicitly to local --------------------------------


def _settings(**values: object) -> Settings:
    values.setdefault("database_url", SecretStr(database_url(1)))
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

    async def nothing(self: object) -> None:
        return None

    async def run_worker(
        self: object, handlers: object, scope: object, **kw: Any
    ) -> None:
        seen.update(kw)

    for name in ("preflight", "open", "close"):
        monkeypatch.setattr(ProcrastinateJobQueue, name, nothing)
    monkeypatch.setattr(ProcrastinateJobQueue, "run_worker", run_worker)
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

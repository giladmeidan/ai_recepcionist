"""`python -m aibos_workers` as a process, in the cases that need no database (T034).

Subprocesses run `sys.executable -m aibos_workers` from the repo root with an explicit
environment, the password only in the environment (never in argv), and a `timeout=` so a
hang fails the test instead of the suite. The running, signal and queue-check cases need
the stack and live in `tests/integration/test_worker_process.py`.

"One line" means one JSON object on stdout at level ERROR, nothing on stderr, no
traceback. "No secret" means the sentinel password and `postgresql://` appear nowhere in
stdout or stderr.
"""

import json
import logging
import os
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from aibos_workers import worker

REPO_ROOT = Path(__file__).resolve().parents[3]
SENTINEL = "pw-sentinel-t034"
SUPABASE_URL = "http://127.0.0.1:54321"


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


def test_the_command_line_has_no_test_seam() -> None:
    result = run_module("--help")
    for word in ("schema", "role", "handler", "timeout"):
        assert word not in result.stdout.lower()


# AC 7 ------------------------------------------------------------------------------


def test_an_unreachable_database_is_one_line_naming_host_port_and_make_up() -> None:
    port = closed_port()
    result = run_module("--drain", env={"DATABASE_URL": database_url(port)}, timeout=10)
    assert result.returncode == 1
    message = str(one_error_line(result)["message"])
    assert f"127.0.0.1:{port}" in message and "make up" in message
    assert "cannot reach" in message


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
    assert json.loads(line)["message"] == "interrupted while starting"

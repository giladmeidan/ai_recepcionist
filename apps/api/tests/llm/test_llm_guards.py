"""The test-side guards: the socket guard, and the gate that keeps recording opt-in."""

import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest
from aibos_api.modules.llm import LLMSettings, ProviderUnavailable, build_claude_port

from .support import (
    SocketGuard,
    is_loopback,
    make_request,
    names_to_clear,
    recording_requested,
)

HERE = Path(__file__).resolve().parent


# --- the socket guard (R2, Q2) -------------------------------------------------------


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "localhost", "::1", b"127.0.0.1", b"localhost"]
)
def test_loopback_names_are_allowed_as_str_or_bytes(host: str | bytes) -> None:
    assert is_loopback(host)


@pytest.mark.parametrize(
    "host", ["192.0.2.1", "example.com", b"example.com", b"8.8.8.8"]
)
def test_everything_else_is_outside(host: str | bytes) -> None:
    assert not is_loopback(host)


def test_the_guard_blocks_and_records_an_outside_connection(
    socket_guard: SocketGuard,
) -> None:
    assert socket_guard.active
    with (
        socket.socket(socket.AF_INET) as raw,
        pytest.raises(AssertionError, match="outbound connection blocked"),
    ):
        raw.connect(("192.0.2.1", 80))  # past any lookup: the connect itself
    with pytest.raises(AssertionError, match="outbound name lookup blocked"):
        socket.create_connection(("192.0.2.1", 80), timeout=1)
    assert socket_guard.hits == ["connect '192.0.2.1'", "lookup '192.0.2.1'"]
    socket_guard.hits.clear()  # provoked on purpose


def test_the_guard_blocks_name_lookups_as_str_and_bytes(
    socket_guard: SocketGuard,
) -> None:
    for host in ("example.com", b"example.com"):
        with pytest.raises(AssertionError, match="outbound name lookup blocked"):
            socket.getaddrinfo(host, 80)
    assert len(socket_guard.hits) == 2
    socket_guard.hits.clear()


def test_the_guard_lets_loopback_through(socket_guard: SocketGuard) -> None:
    assert socket.getaddrinfo(b"127.0.0.1", 80)
    with pytest.raises(OSError) as refused:  # nothing listens on port 1: a real refusal
        socket.create_connection(("127.0.0.1", 1), timeout=1)
    assert not isinstance(refused.value, AssertionError)
    assert socket_guard.hits == []


@pytest.mark.anyio
async def test_the_guard_fires_even_when_the_sdk_wraps_the_error(
    socket_guard: SocketGuard,
) -> None:
    settings = LLMSettings(anthropic_api_key="sk-ant-x")  # type: ignore[arg-type]
    # No transport: the SDK would really connect. It turns the guard's error into a
    # connection error, the adapter into ProviderUnavailable: a test that only expects
    # an LLMError would pass, so the hit itself is what the fixture fails on.
    port = build_claude_port(
        settings, base_url="https://example.invalid", max_retries=0
    )
    with pytest.raises(ProviderUnavailable):
        await port.complete(make_request())
    assert socket_guard.hits and "example.invalid" in socket_guard.hits[0]
    socket_guard.hits.clear()


def test_a_test_that_swallows_a_blocked_call_still_fails_at_teardown() -> None:
    env = {k: v for k, v in os.environ.items() if k != "LLM_RECORD"}
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(HERE / "probe_guard_fires.py"),
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode != 0, done.stdout[-500:]
    assert "reached outside this machine" in done.stdout


@pytest.mark.parametrize("name", ["HTTPS_PROXY", "https_proxy"])
def test_the_guard_sees_the_real_host_behind_a_proxy_on_this_machine(name: str) -> None:
    """The SDK takes its proxy from the environment. Through one on loopback the guard
    would let the request out unseen (T336), so the fixture takes the variable away. In
    a process of its own, because the variable must be there before the fixture runs."""
    guarded = test_the_guard_fires_even_when_the_sdk_wraps_the_error.__name__
    with socket.socket() as probe:  # bound and released: nothing listens there
        probe.bind(("127.0.0.1", 0))
        proxy = f"http://127.0.0.1:{probe.getsockname()[1]}"
    clean = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{Path(__file__).resolve()}::{guarded}",
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        env={**clean, name: proxy},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-500:]
    assert "1 passed" in done.stdout


# --- recording stays opt-in (S3, R4) -------------------------------------------------

RECORD_TEST = "test_record_cassettes"


@pytest.mark.parametrize(
    ("env", "keyword", "args", "expected"),
    [
        ({"LLM_RECORD": "1"}, RECORD_TEST, ["apps/api/tests/llm"], True),
        ({"LLM_RECORD": "1"}, "", [f"apps/api/tests/llm/x.py::{RECORD_TEST}"], True),
        # a stray variable with the test not named: `make test`, `make verify`
        ({"LLM_RECORD": "1"}, "", [], False),
        ({"LLM_RECORD": "1"}, "", ["apps/api/tests"], False),
        ({"LLM_RECORD": "1"}, "adapter", ["apps/api/tests/llm"], False),
        # named, but not switched on
        ({}, RECORD_TEST, [], False),
        ({"LLM_RECORD": "0"}, RECORD_TEST, [], False),
    ],
)
def test_recording_needs_the_switch_and_the_test_named(
    env: dict[str, str], keyword: str, args: list[str], expected: bool
) -> None:
    assert recording_requested(env, keyword, args) is expected


def test_a_recording_run_keeps_its_key_budget_and_switch_and_nothing_else() -> None:
    env = {
        "LLM_RECORD": "1",
        "LLM_RUN_BUDGET_USD": "0.05",
        "ANTHROPIC_API_KEY": "k",
        "ANTHROPIC_BASE_URL": "https://elsewhere",
        "ANTHROPIC_LOG": "debug",
        "LLM_DEFAULT_MODEL": "claude-opus-5-5",
        "HTTPS_PROXY": "http://127.0.0.1:1",
        "https_proxy": "http://127.0.0.1:1",
        "NO_PROXY": "localhost",
        "PATH": "/bin",
    }
    assert sorted(names_to_clear(env, recording=True)) == [
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_LOG",
        "LLM_DEFAULT_MODEL",
    ]
    assert sorted(names_to_clear(env, recording=False)) == sorted(
        n for n in env if n != "PATH"
    )

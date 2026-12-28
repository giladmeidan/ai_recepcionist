"""Shared helpers of the llm tests (a plain module: unique names for mypy).

No provider library is imported here, so the port tests run without the adapter.
"""

import socket
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from aibos_api.modules.llm import LLMRequest, Message
from pydantic import BaseModel

CASSETTES = Path(__file__).resolve().parent / "cassettes"
TEST_KEY = "sk-ant-test-KEY-SENTINEL-0001"
TEST_BASE_URL = "https://configured.example"
RECORD_TEST = "test_record_cassettes"


class Booking(BaseModel):
    name: str
    party_size: int


def make_request(**overrides: Any) -> LLMRequest:
    values: dict[str, Any] = {
        "max_tokens": 200,
        "messages": (Message(role="user", content="שלום"),),
        "purpose": "test",
        "prompt_version": "test-v1",
    }
    values.update(overrides)
    return LLMRequest(**values)


def is_loopback(host: object) -> bool:
    """A name or address that stays on this machine (`str` or `bytes`)."""
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    return isinstance(host, str) and (
        host in ("localhost", "::1") or host.startswith("127.")
    )


class SocketGuard:
    """Records every outside connection or name lookup a test attempts.

    The attempt also raises, but the SDK turns that into a connection error, so a test
    that expects an error could pass while the guard fires: the fixture fails the test
    at teardown if `hits` is not empty. A test that provokes it on purpose clears it.
    """

    def __init__(self) -> None:
        self.hits: list[str] = []
        self.active = False

    def install(self, monkeypatch: Any) -> None:
        real_connect = socket.socket.connect
        real_getaddrinfo = socket.getaddrinfo
        guard = self

        def connect(self: socket.socket, address: Any) -> None:
            if self.family in (socket.AF_INET, socket.AF_INET6) and not is_loopback(
                address[0]
            ):
                guard.hits.append(f"connect {address[0]!r}")
                raise AssertionError(f"outbound connection blocked: {address[0]!r}")
            real_connect(self, address)

        def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
            if host is not None and not is_loopback(host):
                guard.hits.append(f"lookup {host!r}")
                raise AssertionError(f"outbound name lookup blocked: {host!r}")
            return real_getaddrinfo(host, *args, **kwargs)

        monkeypatch.setattr(socket.socket, "connect", connect)
        monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
        self.active = True


def recording_requested(
    env: Mapping[str, str], keyword: str, args: Sequence[str]
) -> bool:
    """True only for the deliberate recording run: `LLM_RECORD=1` AND the recording test
    selected by name (`-k test_record_cassettes` or its node id). A stray `LLM_RECORD`
    left in a shell must never make `make test` or `make verify` record."""
    named = RECORD_TEST in keyword or any(RECORD_TEST in arg for arg in args)
    return env.get("LLM_RECORD") == "1" and named


def names_to_clear(env: Mapping[str, str], recording: bool) -> list[str]:
    """The `ANTHROPIC_*` and `LLM_*` variables a test must not see. While recording, the
    command line's key, budget and switch are kept, and a proxy with them: the recording
    needs the network. Any other test loses every `*_proxy` variable: behind a proxy on
    this machine (a cloud machine has one) the guard would see only loopback, not the
    real host."""
    keep = (
        {"LLM_RECORD", "LLM_RUN_BUDGET_USD", "ANTHROPIC_API_KEY"}
        if recording
        else set()
    )
    return [
        n
        for n in env
        if (n.startswith(("ANTHROPIC_", "LLM_")) and n not in keep)
        or (n.lower().endswith("_proxy") and not recording)
    ]

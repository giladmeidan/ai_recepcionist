"""Shared helpers of the llm tests (a plain module: unique names for mypy).

No provider library is imported here, so the port tests run without the adapter.
"""

import socket
from pathlib import Path
from typing import Any

from aibos_api.modules.llm import LLMCallRecord, LLMRequest, Message
from pydantic import BaseModel

CASSETTES = Path(__file__).resolve().parent / "cassettes"
TEST_KEY = "sk-ant-test-KEY-SENTINEL-0001"
TEST_BASE_URL = "https://configured.example"


class Booking(BaseModel):
    name: str
    party_size: int


class ListSink:
    """A `CallSink` that keeps what it gets."""

    def __init__(self) -> None:
        self.records: list[LLMCallRecord] = []

    async def record(self, record: LLMCallRecord) -> None:
        self.records.append(record)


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
    return isinstance(host, str) and (
        host in ("localhost", "::1") or host.startswith("127.")
    )


def block_outbound_sockets(monkeypatch: Any) -> None:
    """Fail any test that opens a non-loopback connection or resolves a real name."""
    real_connect = socket.socket.connect
    real_getaddrinfo = socket.getaddrinfo

    def connect(self: socket.socket, address: Any) -> None:
        if self.family in (socket.AF_INET, socket.AF_INET6) and not is_loopback(
            address[0]
        ):
            raise AssertionError(f"outbound connection blocked: {address[0]}")
        real_connect(self, address)

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host is not None and not is_loopback(host):
            raise AssertionError(f"outbound name lookup blocked: {host}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)

"""Hermetic llm tests: no `ANTHROPIC_*`, `LLM_*` or proxy from the shell, no outside
sockets.

The one exception is the opt-in recording session (`LLM_RECORD=1` with the recording
test selected by name), which needs the network on purpose and is skipped everywhere
else.
"""

import os
from collections.abc import Iterator

import pytest

from .support import SocketGuard, names_to_clear, recording_requested


def recording(config: pytest.Config) -> bool:
    return recording_requested(
        os.environ, str(config.getoption("keyword", "") or ""), list(config.args)
    )


@pytest.fixture(autouse=True)
def socket_guard(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[SocketGuard]:
    is_recording = recording(request.config)
    for name in names_to_clear(os.environ, is_recording):
        monkeypatch.delenv(name)
    guard = SocketGuard()
    if not is_recording:
        # With no proxy variable at all, a Mac's own proxy settings would be used.
        monkeypatch.setenv("NO_PROXY", "*")
        guard.install(monkeypatch)
    yield guard
    assert guard.hits == [], "a test reached outside this machine"

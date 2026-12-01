"""Hermetic llm tests: no `ANTHROPIC_*` or `LLM_*` from the shell, no outbound sockets.

The one exception is the opt-in recording session (`LLM_RECORD=1`), which needs the
network on purpose and is skipped everywhere else.
"""

import os
from collections.abc import Iterator

import pytest

from .support import block_outbound_sockets


@pytest.fixture(autouse=True)
def llm_hermetic(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    recording = os.environ.get("LLM_RECORD") == "1"
    for name in [n for n in os.environ if n.startswith(("ANTHROPIC_", "LLM_"))]:
        if not (recording and name in ("LLM_RECORD", "ANTHROPIC_API_KEY")):
            monkeypatch.delenv(name)
    if not recording:
        block_outbound_sockets(monkeypatch)
    yield

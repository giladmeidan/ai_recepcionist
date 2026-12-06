"""The worker binds `sources.extract` (T206): the table has it, and the model port is
built once per process, or is None when the root `.env` holds no key."""

import pytest
from aibos_api.modules.llm import LLMConfigurationError, ScriptedLLM
from aibos_workers import extract, worker


def test_the_worker_runs_the_extraction_beside_the_sample() -> None:
    assert {b.definition.name for b in worker.HANDLERS} == {
        "sample.ping",
        "sources.extract",
    }
    binding = next(b for b in worker.HANDLERS if b.definition.name == "sources.extract")
    assert binding.handler is extract.handle_extract
    # Two attempts (the brief, ADR-026 decision 2).
    assert binding.definition.max_attempts == 2


def test_the_port_is_built_once_and_a_missing_key_is_no_port(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[int] = []

    def no_key(*args: object, **kwargs: object) -> None:
        built.append(1)
        raise LLMConfigurationError("no key")

    monkeypatch.setattr(extract, "_port", [])
    monkeypatch.setattr(extract, "build_claude_port", no_key)
    assert extract.process_llm() is None and extract.process_llm() is None
    assert built == [1]  # asked once; a process with no key is told once

    fake = ScriptedLLM()
    monkeypatch.setattr(extract, "_port", [])
    monkeypatch.setattr(extract, "build_claude_port", lambda *a, **k: fake)
    assert extract.process_llm() is fake and extract.process_llm() is fake

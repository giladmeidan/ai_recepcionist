"""The worker binds `sources.extract` (T206): the table has it, and the model port is
built once per process, or is None when the root `.env` holds no key."""

import pytest
from aibos_api.modules.llm import LLMConfigurationError, ScriptedLLM
from aibos_workers import extract, website, worker


def test_the_worker_runs_the_extraction_beside_the_sample() -> None:
    assert {b.definition.name for b in worker.HANDLERS} == {
        "sample.ping",
        "sources.extract",
        "sources.read_website",
        "channels.whatsapp_turn",
        "simulation.scenario",
        "billing.close_period",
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


def test_the_worker_runs_the_website_reading_with_the_guarded_adapter() -> None:
    binding = next(
        b for b in worker.HANDLERS if b.definition.name == "sources.read_website"
    )
    assert binding.handler is website.handle_read_website
    assert binding.definition.max_attempts == 2  # the brief: two attempts


def test_the_website_job_is_handed_the_guarded_fetcher_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review Q4: a worker that gave the job another fetcher would read the owner's
    address with no guard at connect time. The factory is handed down itself, so each
    attempt builds its own port, and it is the production one."""
    import asyncio
    from typing import Any

    from aibos_api.core import fetch

    seen: dict[str, Any] = {}

    async def record(context: object, payload: object, **kwargs: Any) -> None:
        seen.update(kwargs)

    monkeypatch.setattr(website, "read_website_source", record)
    monkeypatch.setattr(website, "_demo_pages", None)  # the demo is off unless asked
    asyncio.run(website.handle_read_website(object(), object()))  # type: ignore[arg-type]
    assert seen["fetcher"] is fetch.guarded_fetcher
    assert isinstance(seen["fetcher"](), fetch.GuardedFetcher)

"""The worker binds `sources.extract` (T206): the table has it, and the model port is
built once per process, or is None when the root `.env` holds no key."""

from decimal import Decimal

import pytest
from aibos_api.core.settings import Settings
from aibos_api.core.storage_settings import (
    ReadStorageSettings,
    StorageNotConfigured,
)
from aibos_api.modules.llm import (
    DatabasePlatformSpend,
    LLMConfigurationError,
    LLMSettings,
    ScriptedLLM,
    SpendCap,
)
from aibos_workers import extract, website, worker
from pydantic import SecretStr

pytestmark = pytest.mark.anyio


def test_the_worker_runs_the_extraction_beside_the_sample() -> None:
    assert {b.definition.name for b in worker.HANDLERS} == {
        "sample.ping",
        "sources.extract",
        "sources.read_website",
        "channels.whatsapp_turn",
        "simulation.scenario",
        "billing.close_period",
        "billing.collect",
        "billing.save_card",
        "calendar.reconcile",
        "retention.clean",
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
    monkeypatch.setattr(extract, "_gate", ["gate"])
    monkeypatch.setattr(extract, "build_claude_port", no_key)
    assert extract.process_llm() is None and extract.process_llm() is None
    assert built == [1]  # asked once; a process with no key is told once

    fake = ScriptedLLM()
    monkeypatch.setattr(extract, "_port", [])
    monkeypatch.setattr(extract, "build_claude_port", lambda *a, **k: fake)
    assert extract.process_llm() is fake and extract.process_llm() is fake


def settings_with(**values: object) -> Settings:
    return Settings(
        database_url=SecretStr("postgresql://u:p@127.0.0.1:1/x"),
        worker_database_url=SecretStr("postgresql://w:p@127.0.0.1:1/x"),
        supabase_url="http://127.0.0.1:54321",
        **values,  # type: ignore[arg-type]
    )


def test_the_workers_port_is_bounded_by_the_platform_cap_and_holds_no_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T323 (criterion 4): the process port is built on the platform gate of the
    settings, never on a lifetime budget."""
    monkeypatch.setattr(extract, "_port", [])
    monkeypatch.setattr(extract, "_gate", [])
    extract.configure_llm(
        settings_with(
            llm_platform_daily_cap_usd=3, llm_platform_per_business_ceiling_usd=2
        )
    )
    monkeypatch.setattr(
        "aibos_api.modules.llm._claude.load_llm_settings",
        lambda: LLMSettings(anthropic_api_key=SecretStr("sk-ant-test-not-real")),
    )
    port = extract.process_llm()
    assert port is not None
    platform = getattr(port, "platform", None)
    assert platform is not None and platform.cap == Decimal(3)
    with pytest.raises(LookupError):
        _ = port.budget  # type: ignore[attr-defined]


def test_a_worker_nobody_configured_has_no_model_and_one_without_a_cap_cannot_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(extract, "_port", [])
    monkeypatch.setattr(extract, "_gate", [])
    assert extract.process_llm() is None  # no cap configured: no model
    with pytest.raises(ValueError, match="LLM_PLATFORM_DAILY_CAP_USD"):
        extract.configure_llm(settings_with(app_env="production"))
    assert extract._gate == []


def test_run_process_refuses_to_start_without_the_platform_cap(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(worker, "load_settings", lambda: settings_with(app_env="prod"))
    assert worker.run_process(worker.Options()) == worker.EXIT_FAILED
    assert "LLM_PLATFORM_DAILY_CAP_USD" in caplog.text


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


def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """The worker configured from NON-DEFAULT settings (T323, review R1/Q1/Q3): the
    sources cap, the window and the platform cap are not the defaults, so a handler
    that built its own would show."""
    monkeypatch.setattr(extract, "_port", [])
    monkeypatch.setattr(extract, "_gate", [])
    monkeypatch.setattr(extract, "_cap", [])
    extract.configure_llm(
        settings_with(
            llm_platform_daily_cap_usd=3,
            llm_platform_per_business_ceiling_usd=2,
            llm_spend_read_deadline_seconds=1.5,
            sources_daily_cap_usd=0.3,
            llm_spend_window_seconds=7200,
        )
    )


def test_the_worker_builds_the_sources_cap_and_the_platform_window_from_its_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configured(monkeypatch)
    assert extract.process_cap() == SpendCap(Decimal("0.3"), 7200)
    gate = extract.process_gate()
    assert gate is not None and (gate.cap, gate.window_seconds) == (Decimal(3), 7200)
    reader = gate.reader  # the ceiling and the read deadline are the settings' (S1, R2)
    assert isinstance(reader, DatabasePlatformSpend)
    assert (reader.per_business_ceiling_usd, reader.deadline_seconds) == (
        Decimal(2),
        1.5,
    )


async def test_the_extraction_handler_hands_the_job_the_sources_cap_and_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Delete `cap=process_cap()` from the handler and this fails; without it a business
    would read documents with no cap at all."""
    configured(monkeypatch)
    seen: dict[str, object] = {}

    async def record(context: object, payload: object, **kwargs: object) -> None:
        seen.update(kwargs)

    fake = ScriptedLLM()
    monkeypatch.setattr(extract, "extract_source", record)
    monkeypatch.setattr(extract, "process_llm", lambda: fake)
    await extract.handle_extract(object(), object())  # type: ignore[arg-type]
    assert seen == {
        "llm": fake,
        "cap": SpendCap(Decimal("0.3"), 7200),
        # Handed down itself: the storage is set up at the first file, not before.
        "storage": extract.process_storage,
    }


def test_the_file_storage_is_set_up_once_at_the_first_file_with_the_read_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The worker loads the pair that reads and deletes, and never the API's."""
    built: list[object] = []

    def adapter(settings: object) -> object:
        built.append(settings)
        return object()

    settings = ReadStorageSettings(
        storage_endpoint_url="http://127.0.0.1:1",
        storage_region="us-east-1",
        storage_bucket="documents",
        storage_read_key_id=SecretStr("read-id"),
        storage_read_key_secret=SecretStr("read-secret"),
    )
    monkeypatch.setattr(extract, "_storage", [])
    monkeypatch.setattr(extract, "load_read_storage_settings", lambda: settings)
    monkeypatch.setattr(extract, "s3_storage", adapter)
    assert built == []  # nothing at import, nothing at the start
    assert extract.process_storage() is extract.process_storage()
    assert built == [settings]


def test_a_worker_with_no_storage_settings_says_so_at_each_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unset() -> object:
        raise StorageNotConfigured("STORAGE_BUCKET is not set. Run make up.")

    monkeypatch.setattr(extract, "_storage", [])
    monkeypatch.setattr(extract, "load_read_storage_settings", unset)
    for _ in range(2):
        with pytest.raises(StorageNotConfigured):
            extract.process_storage()


async def test_the_website_handler_hands_the_job_the_same_sources_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configured(monkeypatch)
    seen: dict[str, object] = {}

    async def record(context: object, payload: object, **kwargs: object) -> None:
        seen.update(kwargs)

    monkeypatch.setattr(website, "read_website_source", record)
    await website.handle_read_website(object(), object())  # type: ignore[arg-type]
    assert seen["cap"] == SpendCap(Decimal("0.3"), 7200)

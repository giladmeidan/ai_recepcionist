"""The worker's binding of the job `simulation.scenario` (T306 fix pass, Q5), with no
database and no model: a process that was not configured refuses the job before it
plays anything, and the last attempt (and only the last) turns an error into a failed
result. The scenario itself is `tests/integration/test_simulation_runs.py`."""

import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.jobs.port import JobContext, JobId, PermanentJobError
from aibos_api.core.settings import Settings
from aibos_api.modules.receptionist import SimpleSettings
from aibos_api.modules.simulation import (
    SIMULATION_JOBS,
    SIMULATION_SCENARIO,
    ScenarioPayload,
)
from aibos_workers import simulation
from pydantic import SecretStr

pytestmark = pytest.mark.anyio

BUSINESS = uuid.uuid4()
PAYLOAD = ScenarioPayload(run_id=uuid.uuid4(), index=1)


@asynccontextmanager
async def side() -> AsyncIterator[Any]:
    yield object()


def context(attempt: int) -> JobContext:
    return JobContext(
        business_id=BUSINESS,
        job_id=JobId(1),
        attempt=attempt,
        job_name=SIMULATION_SCENARIO.name,
        session=object(),  # type: ignore[arg-type]
        side=side,
    )


def settings(**more: Any) -> Settings:
    return Settings(
        app_env="local",
        database_url=SecretStr("postgresql://u:pw@127.0.0.1:1/db"),
        supabase_url="http://127.0.0.1:54321",
        **more,
    )


@pytest.fixture(autouse=True)
def forget_config() -> Iterator[None]:
    before = list(simulation._config)
    yield
    simulation._config[:] = before


@pytest.fixture
def played(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, uuid.UUID, Any]]:
    seen: list[tuple[Any, uuid.UUID, Any]] = []

    async def run(deps: Any, business_id: uuid.UUID, payload: Any) -> None:
        seen.append((deps, business_id, payload))

    monkeypatch.setattr(simulation, "run_scenario", run)
    monkeypatch.setattr(simulation, "process_llm", lambda: None)
    return seen


async def test_a_process_that_was_not_configured_refuses_before_playing(
    played: list[tuple[Any, uuid.UUID, Any]],
) -> None:
    simulation._config[:] = []
    with pytest.raises(PermanentJobError):
        await simulation.handle_simulation_scenario(context(1), PAYLOAD)
    # Configured but with no queue to chain on: the same.
    simulation.configure(settings())
    with pytest.raises(PermanentJobError):
        await simulation.handle_simulation_scenario(context(1), PAYLOAD)
    assert played == []


async def test_only_the_last_attempt_ends_an_error_as_a_failed_result(
    played: list[tuple[Any, uuid.UUID, Any]],
) -> None:
    simulation.configure(settings(simulation_daily_cap_usd=0.5))
    simulation.use_queue(InMemoryJobQueue(SIMULATION_JOBS))
    for attempt in range(1, SIMULATION_SCENARIO.max_attempts + 2):
        await simulation.handle_simulation_scenario(context(attempt), PAYLOAD)
    last = SIMULATION_SCENARIO.max_attempts
    assert [d.final_attempt for d, _, _ in played] == [
        attempt >= last for attempt in range(1, last + 2)
    ]
    assert not played[0][0].final_attempt and played[last - 1][0].final_attempt
    assert played[0][0].daily_cap_usd == Decimal("0.5")


async def test_the_scenario_is_played_in_the_configured_spend_window(
    played: list[tuple[Any, uuid.UUID, Any]],
) -> None:
    """T323 (review Q1): a non-default window reaches the scenario's cap check."""
    config = simulation.configure(
        settings(simulation_daily_cap_usd=0.5, llm_spend_window_seconds=7200)
    )
    assert config.window_seconds == 7200
    simulation.use_queue(InMemoryJobQueue(SIMULATION_JOBS))
    await simulation.handle_simulation_scenario(context(1), PAYLOAD)
    assert played[0][0].window_seconds == 7200


async def test_the_scenario_is_handed_v2s_settings_only_when_the_switch_is_on(
    played: list[tuple[Any, uuid.UUID, Any]],
) -> None:
    """T344: none means v1; with `RECEPTIONIST_V2` on, the bounded settings."""
    for given in (settings(), settings(receptionist_v2=True)):
        simulation.configure(given)
        simulation.use_queue(InMemoryJobQueue(SIMULATION_JOBS))
        await simulation.handle_simulation_scenario(context(1), PAYLOAD)
    assert [d.simple for d, _, _ in played] == [
        None,
        SimpleSettings(effort="high", max_calls=6, max_output_tokens=8000),
    ]

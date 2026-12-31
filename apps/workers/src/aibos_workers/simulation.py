"""The job `simulation.scenario` in the worker (T306 step 2, ADR-036 decision 4): play
one scenario of a run, write its result, queue the next. This file only binds it:
everything that decides is `aibos_api.modules.simulation.jobs`, which a throwaway
database and a scripted model test without a process.

WHAT THE PROCESS CONFIGURES, once, at start (`configure`, called by `worker.py` with the
settings it loaded; a handler never reads settings itself): the day's cost cap
(`SIMULATION_DAILY_CAP_USD`); which receptionist plays (`RECEPTIONIST_V2`, T344); and,
from `use_queue`, the queue the next scenario is put on. Without the cap or the queue,
the job fails permanently BEFORE it plays anything.

The model is the process's one, shared with the other jobs and their budget
(`aibos_workers.extract.process_llm`); a process with no key has none, and every
scenario of a run then ends failed `model_unavailable`."""

from dataclasses import dataclass, replace
from decimal import Decimal

from aibos_api.core.jobs.port import JobContext, JobQueuePort, PermanentJobError
from aibos_api.core.settings import Settings
from aibos_api.modules.receptionist import SimpleSettings, simple_settings
from aibos_api.modules.simulation.jobs import (
    SIMULATION_SCENARIO,
    ScenarioDeps,
    ScenarioPayload,
    next_scenario_on,
    run_scenario,
)

from aibos_workers.extract import process_llm

__all__ = [
    "SIMULATION_SCENARIO",
    "SimulationConfig",
    "configure",
    "handle_simulation_scenario",
    "use_queue",
]

_NOT_CONFIGURED = "this process was not configured to run simulations"


@dataclass(frozen=True)
class SimulationConfig:
    daily_cap_usd: Decimal
    window_seconds: int
    queue: JobQueuePort | None = None
    simple: SimpleSettings | None = None  # T344: none means v1


_config: list[SimulationConfig] = []


def configure(settings: Settings) -> SimulationConfig:
    made = SimulationConfig(
        Decimal(str(settings.simulation_daily_cap_usd)),
        settings.llm_spend_window_seconds,
        simple=simple_settings(settings),
    )
    _config[:] = [made]
    return made


def use_queue(queue: JobQueuePort) -> None:
    """The queue the process runs jobs from, so a scenario can queue the next."""
    if _config:
        _config[0] = replace(_config[0], queue=queue)


async def handle_simulation_scenario(
    context: JobContext, payload: ScenarioPayload
) -> None:
    if not _config or _config[0].queue is None:
        raise PermanentJobError(_NOT_CONFIGURED)
    config = _config[0]
    queue = config.queue
    assert queue is not None

    deps = ScenarioDeps(
        side=context.side_transaction,
        llm=process_llm(),
        enqueue_next=next_scenario_on(queue, context.business_id),
        daily_cap_usd=config.daily_cap_usd,
        window_seconds=config.window_seconds,
        simple=config.simple,
        final_attempt=context.attempt >= SIMULATION_SCENARIO.max_attempts,
    )
    await run_scenario(deps, context.business_id, payload)

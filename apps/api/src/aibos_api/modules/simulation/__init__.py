"""simulation: Scenario generation, runs, assertions, reports (T306, ADR-036).

`scenarios` makes the scenarios of a draft, `checks` judges what a chat left, `runner`
plays one scenario, `jobs` is the chain a run is made of, `service` starts and reads
runs. The HTTP edge (`router`) is imported only by `app.py`."""

from aibos_api.modules.simulation.jobs import (
    SIMULATION_JOBS,
    SIMULATION_SCENARIO,
    ScenarioDeps,
    ScenarioPayload,
    next_scenario_on,
    run_scenario,
)

__all__ = [
    "SIMULATION_JOBS",
    "SIMULATION_SCENARIO",
    "ScenarioDeps",
    "ScenarioPayload",
    "next_scenario_on",
    "run_scenario",
]

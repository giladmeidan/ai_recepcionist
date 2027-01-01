"""simulation's HTTP edge (T306, ADR-036). Only `app.py` imports this.

Any member reads; an owner or administrator starts a run. The model is read from the
app (`app.state.llm`) and not through `LLMDep`, so a viewer or a stranger is refused
(403, 404) before the model is asked about."""

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Request

from aibos_api.core.errors import ErrorEnvelope
from aibos_api.core.jobs.port import JobQueuePort
from aibos_api.core.openapi import BUSINESS_RESPONSES, ROLE_RESPONSES
from aibos_api.core.settings import Settings
from aibos_api.modules.identity.service import UserSessionDep
from aibos_api.modules.simulation import service
from aibos_api.modules.simulation.service import (
    RunDetail,
    RunSummary,
    ScenarioDetail,
    SimulationOverview,
    StartRun,
)

router = APIRouter(
    prefix="/v1/businesses/{business_id}/simulation", tags=["simulation"]
)


def _cap(request: Request) -> Decimal:
    settings: Settings = request.app.state.settings
    return Decimal(str(settings.simulation_daily_cap_usd))


def _window(request: Request) -> int:
    settings: Settings = request.app.state.settings
    return settings.llm_spend_window_seconds


def _now(request: Request) -> datetime:
    clock: Callable[[], datetime] = request.app.state.clock
    return clock()


def _prompt_version(request: Request) -> str:
    return service.agent_prompt_version(
        receptionist_v2=request.app.state.settings.receptionist_v2
    )


@router.get("", responses=BUSINESS_RESPONSES)
async def get_simulation(
    business_id: UUID, request: Request, session: UserSessionDep
) -> SimulationOverview:
    """What the simulation screen opens with: the draft's hash and whether it can be
    played, the scenarios it would be played with, whether a short test will do (T369),
    the latest run on this draft and the latest run at all, and what the day's
    simulations have cost against the cap. Any member."""
    return await service.get_overview(
        session,
        business_id,
        clock=_now(request),
        daily_cap=_cap(request),
        window_seconds=_window(request),
        prompt_version=_prompt_version(request),
        team=request.app.state.team_hours,
    )


@router.post(
    "/runs",
    status_code=202,
    responses={
        **BUSINESS_RESPONSES,
        **ROLE_RESPONSES,
        409: {
            "model": ErrorEnvelope,
            "description": (
                "simulation_running: a run of this business has not finished; or "
                "simulation_not_ready: the draft cannot be played (one detail per "
                "reason of the `document` gate), or a short test was asked for where "
                "only the full one will do (one detail at `short`, its type the "
                "reason)."
            ),
        },
        429: {
            "model": ErrorEnvelope,
            "description": "simulation_cap_reached: the day's cost is reached.",
        },
    },
)
async def start_simulation_run(
    business_id: UUID, body: StartRun, request: Request, session: UserSessionDep
) -> RunSummary:
    """Store the draft and start a run of it, in the background: the scenarios are
    played one job at a time and read with `get_simulation_run`. 503 `model_unavailable`
    when this process has no model, 503 `unavailable` when the job queue is down.
    Owner or administrator only; nothing is written for a refusal."""
    queue: JobQueuePort | None = getattr(request.app.state, "job_queue", None)
    return await service.start_run(
        session,
        business_id,
        body.mode,
        queue=queue,
        model_available=getattr(request.app.state, "llm", None) is not None,
        clock=_now(request),
        daily_cap=_cap(request),
        window_seconds=_window(request),
        prompt_version=_prompt_version(request),
        team=request.app.state.team_hours,
        scope=body.scope,
    )


@router.get("/runs/{run_id}", responses=BUSINESS_RESPONSES)
async def get_simulation_run(
    business_id: UUID, run_id: UUID, session: UserSessionDep
) -> RunDetail:
    """One run: its counters and state (`running`, `finished` or `stalled`) and every
    scenario with its result so far (`pending` until it is written). Any member."""
    return await service.get_run(session, business_id, run_id)


@router.get("/runs/{run_id}/scenarios/{key}", responses=BUSINESS_RESPONSES)
async def get_simulation_scenario(
    business_id: UUID, run_id: UUID, key: str, session: UserSessionDep
) -> ScenarioDetail:
    """One scenario of a run: its checks (a code and its params; the screen writes the
    reason) and the chat it played, on the draft or version it ran on. Any member."""
    return await service.get_scenario(session, business_id, run_id, key)

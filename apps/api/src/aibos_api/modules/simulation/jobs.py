"""The job a run is made of (T306 D4, ADR-036 decision 4): `simulation.scenario`.

The definition lives here so the API can queue the first scenario of a run (in the
request's own transaction) and the worker can bind the handler (`aibos_workers.
simulation`), which only builds `ScenarioDeps`. THE PAYLOAD IS TWO VALUES, a run's id
and the scenario's place in it (1 to the run's count): the queue's library logs a job's
arguments, and everything else is read from the run.

A RUN IS A CHAIN. Scenario 1 is queued by the request; each job plays ITS scenario,
writes its result and, in the SAME transaction, queues the next. Its lane is
`background` and its priority the lowest there (T379, ADR-047): no customer waits behind
a scenario, and every other background job goes first. A business has one background job
at a time, and a run never holds that place for minutes: a file its owner uploads
meanwhile waits behind at most one scenario (seconds), never behind the whole run.
Because the result and the next job are one transaction, a retry that finds
the result there has nothing to queue, and a retry that does not find it plays again in
its own chat (`runner.chat_id`: a retried job never starts a second one) and its turns'
keys are the same, so nothing is asked of the model twice for a line that has an ending.

A FAILURE IS A RESULT. A scenario that cannot be played (the model is not wired, the
day's cap is reached, the turn failed, or on the last attempt any unexpected error) ends
as a failed result with its reason as a check, and the chain goes on: a run always
reaches its last scenario, or is stalled when its worker died (derived, `service.py`).
An attempt before the last one that fails for an unexpected reason raises, so the queue
retries it; the retry waits longer than a stale turn does, so it finds the chat's open
turn closed."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.jobs.port import (
    JobDefinition,
    JobQueuePort,
    PermanentJobError,
    SideScope,
)
from aibos_api.modules.llm import SinkBinder
from aibos_api.modules.receptionist import SIMPLE_PROMPT_VERSION, SimpleSettings
from aibos_api.modules.simulation.checks import Check, check, stored_checks
from aibos_api.modules.simulation.runner import chat_id, play
from aibos_api.modules.simulation.short import (
    base_id,
    base_version_of,
    scenarios_of_run,
)
from aibos_api.modules.snapshots.service import get_snapshot_for_job

__all__ = [
    "RETRY_WAIT_SECONDS",
    "SIMULATION_JOBS",
    "SIMULATION_SCENARIO",
    "ScenarioDeps",
    "ScenarioPayload",
    "next_scenario_on",
    "run_scenario",
]

_log = logging.getLogger("aibos_api.modules.simulation")

# Longer than a chat's stale turn (`conversations.STALE_TURN_SECONDS`, 120 s): a retry
# finds a dead attempt's open turn closed instead of busy.
RETRY_WAIT_SECONDS = 125
MAX_ATTEMPTS = 2


class ScenarioPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: uuid.UUID
    index: int = Field(ge=1, le=200)


SIMULATION_SCENARIO = JobDefinition(
    name="simulation.scenario",
    payload_model=ScenarioPayload,
    max_attempts=MAX_ATTEMPTS,
    retry_wait_seconds=RETRY_WAIT_SECONDS,
    priority=0,  # after everything else in the background lane
)
# What a process that only ENQUEUES simulation jobs must know (a queue refuses a job it
# does not know): the API's own queue adds this to the other jobs.
SIMULATION_JOBS = (SIMULATION_SCENARIO,)

# Queue the next scenario of the run, in the session of the transaction that wrote the
# result. At most one waiting job per run (a queueing lock), so a duplicate is dropped.
type EnqueueNext = Callable[[AsyncSession, ScenarioPayload], Awaitable[None]]


def next_scenario_on(queue: JobQueuePort, business_id: uuid.UUID) -> EnqueueNext:
    """The `enqueue_next` of a process that runs jobs from `queue`: the next scenario,
    with at most one waiting job for the run (a duplicate is dropped by the lock)."""

    async def enqueue_next(session: AsyncSession, payload: ScenarioPayload) -> None:
        await queue.enqueue_once(
            session,
            SIMULATION_SCENARIO,
            business_id=business_id,
            payload=payload,
            queueing_lock=f"simulation:{payload.run_id}",
        )

    return enqueue_next


@dataclass(frozen=True)
class ScenarioDeps:
    """Everything a scenario needs from outside. `side` opens a short transaction of the
    job principal for the one business; `llm` is the process's model (None: there is
    none, and every scenario fails `model_unavailable`); `final_attempt` is true on the
    job's last attempt, where any unexpected error becomes a failed result."""

    side: SideScope
    llm: SinkBinder | None
    enqueue_next: EnqueueNext
    daily_cap_usd: Decimal
    window_seconds: int
    final_attempt: bool = True
    turn_deadline_seconds: float = 90.0
    # T344: the second receptionist's settings when its switch is on; none means v1.
    simple: SimpleSettings | None = None


_SPENT = text(
    "select coalesce(sum(cost_usd), 0) from public.simulation_results "
    "where business_id = :b "
    "and created_at > now() - make_interval(secs => :window)"
)
# What a scenario that raised after asking the model cost: its chat (if it got as far as
# one) and the sum of that chat's `llm_calls` (the day's cap counts what was spent).
_SPENT_BY_CHAT = text(
    "select c.id, coalesce((select sum(l.cost_usd) from public.llm_calls l "
    "where l.business_id = c.business_id and l.conversation_id = c.id), 0) "
    "from public.conversations c where c.business_id = :b and c.id = :c"
)
_RUN = text(
    "select snapshot_id, mode, scenario_count, generator_version, clock_at, "
    "prompt_version "
    "from public.simulation_runs where business_id = :b and id = :r"
)
_EXISTS = text(
    "select exists (select 1 from public.simulation_results where business_id = :b "
    "and run_id = :r and scenario_key = :k)"
)
_WRITE = text(
    "insert into public.simulation_results (business_id, run_id, scenario_key, "
    "ordinal, kind, conversation_id, passed, checks, cost_usd) values (:b, :r, :k, "
    ":ordinal, :kind, :conversation, :passed, cast(:checks as jsonb), :cost) "
    "on conflict do nothing returning 1"
)


async def spent_today(
    session: AsyncSession, business_id: uuid.UUID, window_seconds: int
) -> Decimal:
    """What the business's simulation results cost in the last `window_seconds` (the
    database's clock; the settings' `LLM_SPEND_WINDOW_SECONDS`, T323), the number the
    daily cap is taken against."""
    return Decimal(
        (
            await session.execute(_SPENT, {"b": business_id, "window": window_seconds})
        ).scalar_one()
    )


async def _what_it_cost(
    deps: ScenarioDeps, business_id: uuid.UUID, chat: uuid.UUID
) -> tuple[uuid.UUID | None, Decimal]:
    """The chat of a scenario that ended in error and what its model calls cost, so the
    result holds it and the day's cap counts it (review S1). If this cannot be read the
    result is still written, with no cost."""
    try:
        async with deps.side() as session:
            found = (
                await session.execute(_SPENT_BY_CHAT, {"b": business_id, "c": chat})
            ).one_or_none()
    except asyncio.CancelledError:
        raise
    except Exception as error:  # noqa: BLE001 - the result is written without a cost
        _log.warning(
            "the cost of a failed scenario could not be read",
            extra={"fields": {"error": type(error).__name__}},
        )
        return None, Decimal(0)
    return (None, Decimal(0)) if found is None else (found[0], Decimal(found[1]))


async def run_scenario(
    deps: ScenarioDeps, business_id: uuid.UUID, payload: ScenarioPayload
) -> None:
    """Play scenario `payload.index` of the run, write its result and queue the next,
    unless the result is already there (a retry). See the module docstring."""
    async with deps.side() as session:
        run = (
            await session.execute(_RUN, {"b": business_id, "r": payload.run_id})
        ).one_or_none()
        if run is None:
            raise PermanentJobError("the simulation run is not there")
        snapshot = await get_snapshot_for_job(session, business_id, run.snapshot_id)
        # T369: a short run is made from its draft and the version it is compared with.
        base = None
        if (version := base_version_of(run.generator_version)) is not None:
            found = await base_id(session, business_id, version)
            if found is not None:
                base = await get_snapshot_for_job(session, business_id, found)
    scenarios = scenarios_of_run(
        run.generator_version,
        snapshot.document,
        run.clock_at,
        None if base is None else base.document,
    )
    if (
        scenarios is None
        or len(scenarios) != run.scenario_count
        or not 1 <= payload.index <= len(scenarios)
    ):
        # The code that made this run's scenarios is not this code (or the document
        # reads differently): nothing here can say which scenario this is.
        raise PermanentJobError("the run's scenarios cannot be made again")
    # T344: the run says which receptionist it is of, and only that one plays it.
    of_v2 = run.prompt_version == SIMPLE_PROMPT_VERSION
    if of_v2 and deps.simple is None:
        raise PermanentJobError("the run is of a receptionist that is switched off")
    scenario = scenarios[payload.index - 1]
    async with deps.side() as session:
        done = (
            await session.execute(
                _EXISTS, {"b": business_id, "r": payload.run_id, "k": scenario.key}
            )
        ).scalar_one()
    if done:
        return  # a retry of a job whose result and next job were both committed
    conversation: uuid.UUID | None = None
    cost = Decimal(0)
    checks: list[Check]
    try:
        async with deps.side() as session:
            spent = await spent_today(session, business_id, deps.window_seconds)
        if deps.llm is None:
            checks = [check("model_unavailable", False)]
        elif spent >= deps.daily_cap_usd:
            checks = [check("daily_cap", False)]
        else:
            played = await play(
                deps.side,
                deps.llm,
                business_id,
                payload.run_id,
                run.snapshot_id,
                scenario,
                run.clock_at,
                snapshot.document,
                run.mode,
                deadline_seconds=deps.turn_deadline_seconds,
                simple=deps.simple if of_v2 else None,
            )
            conversation, cost, checks = played.conversation, played.cost, played.checks
    except asyncio.CancelledError:
        raise
    except Exception as error:
        if not deps.final_attempt:
            raise
        # The class only: the text of an error can hold the customer's words or the
        # salon's.
        _log.warning(
            "scenario failed",
            extra={
                "fields": {
                    "error": type(error).__name__,
                    "business_id": str(business_id),
                    "run_id": str(payload.run_id),
                    "scenario": scenario.key,
                }
            },
        )
        checks = [check("scenario_error", False)]
        conversation, cost = await _what_it_cost(
            deps, business_id, chat_id(payload.run_id, scenario.key)
        )
    async with deps.side() as session:
        written = await session.execute(
            _WRITE,
            {
                "b": business_id,
                "r": payload.run_id,
                "k": scenario.key,
                "ordinal": scenario.ordinal,
                "kind": scenario.kind,
                "conversation": conversation,
                "passed": all(c.passed for c in checks),
                "checks": stored_checks(checks),
                "cost": cost,
            },
        )
        if written.first() is not None and payload.index < run.scenario_count:
            await deps.enqueue_next(
                session, ScenarioPayload(run_id=payload.run_id, index=payload.index + 1)
            )

"""A simulation run on a throwaway database (T306 step 2, ADR-036): starting one, its
refusals, the scenario job's chain, its idempotence and its failures, and the reads.
The real services and tools, the real job principal's scope, a scripted model and an
in-memory queue: nothing leaves this machine. THROWAWAY ONLY (the T315 database with the
job role). The pure parts are `apps/api/tests/test_simulation_{scenarios,checks}.py`.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.jobs.business import business_scope
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.modules.llm import LLMRequest, ToolCall, Usage, scripted_reply
from aibos_api.modules.llm.errors import ProviderTimeout
from aibos_api.modules.receptionist import (
    PROMPT_VERSION,
    SIMPLE_PROMPT_VERSION,
    SimpleSettings,
)
from aibos_api.modules.receptionist.booking_sentences import BOOKING_PROMPT_VERSION
from aibos_api.modules.simulation import (
    SIMULATION_JOBS,
    SIMULATION_SCENARIO,
    ScenarioDeps,
    ScenarioPayload,
    jobs,
    run_scenario,
)
from aibos_api.modules.simulation import service as simulation
from aibos_api.modules.simulation.runner import play
from aibos_api.modules.simulation.scenarios import generate
from aibos_api.modules.snapshots.service import get_draft
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_brain import scope
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    bearer,
    read_ids,
    seed,
    worker_engine,
)
from tests.integration.test_channel_tables import built, throwaway
from tests.integration.test_receptionist_turn import Model, answer, asking
from tests.integration.test_snapshots import fill
from tests.support.booking_world import NO_RULE
from tests.support.throwaway_db import JobPrincipal

__all__ = ["built", "throwaway"]

pytestmark = pytest.mark.anyio

CLOCK = datetime(2027, 3, 1, 6, 0, tzinfo=UTC)
CAP = Decimal("1.00")
WINDOW = 86400  # `LLM_SPEND_WINDOW_SECONDS`
COSTLY = Usage(input_tokens=100_000, output_tokens=0)  # $0.01 a call


@pytest.fixture
async def engine(
    throwaway: Target, built: tuple[str, JobPrincipal]
) -> AsyncIterator[AsyncEngine]:
    """The job scope's engine, on the worker login (T043)."""
    made = worker_engine(throwaway.settings, built[0], built[1])
    try:
        yield made
    finally:
        await made.dispose()


@pytest.fixture
async def sessions(throwaway: Target) -> AsyncIterator[SessionFactory]:
    """The owner's sessions, on the API login (a run is started by a signed-in user)."""
    made = create_engine(throwaway.settings)
    try:
        yield create_session_factory(made)
    finally:
        await made.dispose()


class SaysUnknown(Model):
    """Answers every line "I do not know", citing nothing; records what was asked. Each
    answer costs `usage` (the fake's default costs a fraction of a millionth of a
    dollar; `COSTLY` is a cent: 100,000 input tokens of Haiku, $0.10 a million)."""

    usage = Usage(input_tokens=10, output_tokens=5)

    async def send(self, request: LLMRequest, model: str) -> Any:
        self.queue.append(
            scripted_reply(
                answer("אין לי מידע על זה.", outcome="unknown", facts=()),
                usage=self.usage,
            )
        )
        return await super().send(request, model)


class Salon:
    """A business with a complete Brain, its owner, a queue, and a driver that plays the
    chain the way the worker does: one job at a time, each queuing the next."""

    def __init__(
        self,
        target: Target,
        users: AuthUsers,
        sessions: SessionFactory,
        engine: AsyncEngine,
        job_role: str,
        *,
        role: str = "owner",
        who: int = 0,
    ) -> None:
        self.target, self.sessions, self.engine = target, sessions, engine
        self.user = users[who].id
        (self.business,) = seed(target, Seed(self.user, "A", role=role))
        fill(target, self.business)
        self.queue = InMemoryJobQueue(SIMULATION_JOBS)
        self.scope = business_scope(engine, job_role=job_role)
        self.model = SaysUnknown()
        self.pending: list[ScenarioPayload] = []
        self.played: list[ScenarioPayload] = []

    async def start(
        self,
        mode: str = "text",
        *,
        llm: bool = True,
        cap: Decimal = CAP,
        window: int = WINDOW,
        prompt_version: str = PROMPT_VERSION,
    ) -> simulation.RunSummary:
        async with scope(self.sessions, self.user) as session:
            return await simulation.start_run(
                session,
                self.business,
                mode,  # type: ignore[arg-type]
                queue=self.queue,
                model_available=llm,
                clock=CLOCK,
                daily_cap=cap,
                window_seconds=window,
                prompt_version=prompt_version,
            )

    def queued(self) -> list[ScenarioPayload]:
        return [
            ScenarioPayload.model_validate(r.stored["payload"])
            if "payload" in r.stored
            else ScenarioPayload.model_validate(r.stored)
            for r in self.queue.jobs
        ]

    def deps(self, **changes: Any) -> ScenarioDeps:
        async def enqueue_next(session: AsyncSession, payload: ScenarioPayload) -> None:
            self.pending.append(payload)

        values: dict[str, Any] = {
            "side": lambda: self.scope.side(self.business),
            "llm": self.model.runner(),
            "enqueue_next": enqueue_next,
            "daily_cap_usd": CAP,
            "window_seconds": WINDOW,
        }
        return ScenarioDeps(**{**values, **changes})

    async def chain(self, first: ScenarioPayload, **changes: Any) -> None:
        """Run `first` and every job each one queues, as the worker would."""
        self.pending = [first]
        while self.pending:
            payload = self.pending.pop(0)
            self.played.append(payload)
            await run_scenario(self.deps(**changes), self.business, payload)

    def rows(self, sql: str) -> list[str]:
        return self.target.sql(sql)

    def results(self) -> list[str]:
        return self.rows(
            "select scenario_key || ':' || passed from public.simulation_results "
            f"where business_id = '{self.business}' order by ordinal"
        )


@pytest.fixture
def salon(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> Salon:
    return Salon(throwaway, auth_users, sessions, engine, built[1].role)


def seen_by_the_customer(salon: Salon) -> int:
    """The stored messages that say the customer had the last reply (v2's fact)."""
    return int(
        salon.rows(
            "select count(*) from public.conversation_events "
            f"where business_id = '{salon.business}' and payload ? 'reply_seen'"
        )[0]
    )


def count(salon: Salon, table: str) -> int:
    return int(
        salon.rows(
            f"select count(*) from public.{table} "
            f"where business_id = '{salon.business}'"
        )[0]
    )


# --- starting a run ---------------------------------------------------------------


async def test_a_start_stores_the_draft_one_run_one_audit_event_and_one_job(
    salon: Salon,
) -> None:
    run = await salon.start()
    async with scope(salon.sessions, salon.user) as session:
        draft = await get_draft(session, salon.business)
    expected = generate(draft.document, CLOCK)
    assert run.state == "running" and run.version is None and run.mode == "text"
    assert (run.scenario_count, run.finished) == (len(expected), 0)
    assert run.content_hash == draft.content_hash and run.matches_draft
    assert salon.rows(
        "select count(*) from public.snapshots where version is null "
        f"and business_id = '{salon.business}'"
    ) == ["1"]
    assert count(salon, "simulation_runs") == 1
    assert salon.queued() == [ScenarioPayload(run_id=run.id, index=1)]
    assert [r.name for r in salon.queue.jobs] == [SIMULATION_SCENARIO.name]
    assert salon.rows(
        "select action || ':' || target_type || ':' || (payload ->> 'mode') from "
        f"public.audit_events where business_id = '{salon.business}' "
        "and action = 'simulation.run_started'"
    ) == ["simulation.run_started:simulation_run:text"]


async def test_a_run_of_a_draft_that_cannot_be_played_writes_nothing(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> None:
    empty = Salon(throwaway, auth_users, sessions, engine, built[1].role)
    empty.target.sql(
        f"delete from public.services where business_id = '{empty.business}'"
    )
    with pytest.raises(AppError) as refused:
        await empty.start()
    assert (refused.value.status_code, refused.value.code) == (
        409,
        ErrorCode.SIMULATION_NOT_READY,
    )
    assert refused.value.details  # one detail per reason of the `document` gate
    assert count(empty, "simulation_runs") == 0 and not empty.queue.jobs
    assert empty.rows(
        f"select count(*) from public.snapshots where business_id = '{empty.business}'"
    ) == ["0"]


@pytest.mark.parametrize(
    ("role", "status", "code"),
    [("operator", 403, ErrorCode.FORBIDDEN), ("viewer", 403, ErrorCode.FORBIDDEN)],
)
async def test_only_an_owner_or_administrator_starts_a_run(
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
    role: str,
    status: int,
    code: ErrorCode,
) -> None:
    other = Salon(throwaway, auth_users, sessions, engine, built[1].role, role=role)
    with pytest.raises(AppError) as refused:
        await other.start()
    assert (refused.value.status_code, refused.value.code) == (status, code)
    assert count(other, "simulation_runs") == 0 and not other.queue.jobs
    assert other.rows(
        "select count(*) from public.snapshots where version is null"
    ) == ["0"]


async def test_a_stranger_gets_not_found_and_a_member_of_another_business_too(
    salon: Salon, auth_users: AuthUsers
) -> None:
    with pytest.raises(AppError) as refused:
        async with scope(salon.sessions, auth_users[1].id) as session:
            await simulation.start_run(
                session,
                salon.business,
                "text",
                queue=salon.queue,
                model_available=True,
                clock=CLOCK,
                daily_cap=CAP,
                window_seconds=WINDOW,
            )
    assert refused.value.status_code == 404
    assert count(salon, "simulation_runs") == 0 and not salon.queue.jobs


async def test_no_model_is_a_503_and_writes_nothing(salon: Salon) -> None:
    with pytest.raises(AppError) as refused:
        await salon.start(llm=False)
    assert (refused.value.status_code, refused.value.code) == (
        503,
        ErrorCode.MODEL_UNAVAILABLE,
    )
    assert count(salon, "simulation_runs") == 0 and not salon.queue.jobs


async def test_a_second_run_waits_and_a_stalled_one_does_not_block(
    salon: Salon,
) -> None:
    first = await salon.start()
    with pytest.raises(AppError) as refused:
        await salon.start()
    assert (refused.value.status_code, refused.value.code) == (
        409,
        ErrorCode.SIMULATION_RUNNING,
    )
    assert count(salon, "simulation_runs") == 1 and len(salon.queue.jobs) == 1
    # Nothing written for half an hour: the run is stalled, and a new one may start.
    salon.target.sql(
        "alter table public.simulation_runs disable trigger user; "
        "update public.simulation_runs set created_at = now() - interval '31 minutes'; "
        "alter table public.simulation_runs enable trigger user"
    )
    async with scope(salon.sessions, salon.user) as session:
        detail = await simulation.get_run(session, salon.business, first.id)
    assert detail.run.state == "stalled"
    second = await salon.start()
    assert second.id != first.id and count(salon, "simulation_runs") == 2
    # The first one finishing does not change the second one's state.
    await salon.chain(ScenarioPayload(run_id=second.id, index=1))
    async with scope(salon.sessions, salon.user) as session:
        assert (
            await simulation.get_run(session, salon.business, second.id)
        ).run.state == "finished"
    third = await salon.start()  # the last one is finished: free to start another
    assert third.id not in (first.id, second.id)


async def test_two_starts_at_once_make_one_run_and_the_other_is_refused(
    salon: Salon,
) -> None:
    """A double click, or two tabs: the advisory lock serializes the two requests, so
    the second one sees the first's run and answers 409: one run and one job exist."""
    outcomes = await asyncio.gather(
        salon.start(), salon.start(), return_exceptions=True
    )
    runs = [o for o in outcomes if not isinstance(o, BaseException)]
    refused = [o for o in outcomes if isinstance(o, AppError)]
    assert len(runs) == 1 and len(refused) == 1, outcomes
    assert refused[0].code == ErrorCode.SIMULATION_RUNNING
    assert count(salon, "simulation_runs") == 1 and len(salon.queue.jobs) == 1


async def test_a_job_an_older_worker_failed_leaves_a_stalled_run_that_never_passes(
    salon: Salon,
) -> None:
    """A worker that does not know `simulation.scenario` marks the job failed once
    (Procrastinate: `TaskNotFound`, no retry) and writes no result: here the chain plays
    two scenarios and the third job vanishes. The run is unfinished, then stalled; it is
    never `finished`, which is all the gate counts; and a new run may start."""
    run = await salon.start()
    for index in (1, 2):
        await run_scenario(
            salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=index)
        )
    assert len(salon.pending) == 2 and run.scenario_count > 3
    async with scope(salon.sessions, salon.user) as session:
        now = (await simulation.get_run(session, salon.business, run.id)).run
    assert (now.state, now.finished) == ("running", 2)
    salon.target.sql(
        "alter table public.simulation_runs disable trigger user; "
        "update public.simulation_runs set created_at = now() - interval '2 hours'; "
        "alter table public.simulation_results disable trigger user; "
        "update public.simulation_results set created_at = "
        "now() - interval '31 minutes'; "
        "alter table public.simulation_results enable trigger user; "
        "alter table public.simulation_runs enable trigger user"
    )
    async with scope(salon.sessions, salon.user) as session:
        stalled = (await simulation.get_run(session, salon.business, run.id)).run
        overview = await simulation.get_overview(
            session, salon.business, clock=CLOCK, daily_cap=CAP, window_seconds=WINDOW
        )
    assert stalled.state == "stalled" and stalled.finished < stalled.scenario_count
    assert overview.latest_on_draft is not None
    assert overview.latest_on_draft.state != "finished"
    again = await salon.start()  # a stalled run does not block a new one
    assert again.id != run.id and again.state == "running"


async def test_the_days_cap_refuses_a_new_run_and_writes_nothing(salon: Salon) -> None:
    run = await salon.start()
    await salon.chain(ScenarioPayload(run_id=run.id, index=1))
    salon.target.sql(
        "alter table public.simulation_results disable trigger user; "
        "update public.simulation_results set cost_usd = 0.6 "
        f"where business_id = '{salon.business}'; "
        "alter table public.simulation_results enable trigger user"
    )
    spent = Decimal(
        salon.rows(
            "select sum(cost_usd) from public.simulation_results "
            f"where business_id = '{salon.business}'"
        )[0]
    )
    assert spent >= CAP
    before = (count(salon, "simulation_runs"), len(salon.queue.jobs))
    with pytest.raises(AppError) as refused:
        await salon.start()
    assert (refused.value.status_code, refused.value.code) == (
        429,
        ErrorCode.SIMULATION_CAP_REACHED,
    )
    assert (count(salon, "simulation_runs"), len(salon.queue.jobs)) == before


def age_results(salon: Salon, interval: str) -> None:
    salon.target.sql(
        "alter table public.simulation_results disable trigger user; "
        f"update public.simulation_results set cost_usd = 0.6, "
        f"created_at = now() - interval '{interval}' "
        f"where business_id = '{salon.business}'; "
        "alter table public.simulation_results enable trigger user"
    )


async def test_the_cap_counts_only_the_last_24_hours(salon: Salon) -> None:
    """Spend older than a day does not refuse a run or a scenario; spend inside the day
    still does. Without the window a business that once spent the cap is refused for
    ever, and cannot get a passing run, so cannot publish (review Q2)."""
    run = await salon.start()
    await salon.chain(ScenarioPayload(run_id=run.id, index=1))
    age_results(salon, "23 hours")  # 0.6 a result: over the cap, inside the day
    with pytest.raises(AppError) as refused:
        await salon.start()
    assert refused.value.code == ErrorCode.SIMULATION_CAP_REACHED
    age_results(salon, "25 hours")  # the same spend, a day and an hour ago
    second = await salon.start()  # nothing is refused
    assert second.id != run.id
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=second.id, index=1)
    )
    first_of_second = salon.rows(
        "select checks -> 0 ->> 'code' from public.simulation_results "
        f"where run_id = '{second.id}' and ordinal = 1"
    )
    assert first_of_second != ["daily_cap"]  # it was played, not refused


async def test_the_window_of_the_cap_is_the_setting_not_24_hours(salon: Salon) -> None:
    """T323: spend two hours old refuses a run and a scenario in a 24-hour window and
    neither in a one-hour one (`LLM_SPEND_WINDOW_SECONDS`)."""
    run = await salon.start()
    await salon.chain(ScenarioPayload(run_id=run.id, index=1))
    age_results(salon, "2 hours")  # 0.6 a result: over the cap, inside 24 hours
    with pytest.raises(AppError) as refused:
        await salon.start()
    assert refused.value.code == ErrorCode.SIMULATION_CAP_REACHED
    second = await salon.start(window=3600)  # outside one hour: nothing is refused
    await run_scenario(
        salon.deps(window_seconds=3600),
        salon.business,
        ScenarioPayload(run_id=second.id, index=1),
    )
    played = salon.rows(
        "select checks -> 0 ->> 'code' from public.simulation_results "
        f"where run_id = '{second.id}' and ordinal = 1"
    )
    assert played != ["daily_cap"]


async def test_the_cap_stops_a_chain_when_spend_grows_past_it_during_the_run(
    salon: Salon,
) -> None:
    """Every answer costs a cent; the cap is two cents. The scenarios play while the
    day's spend is under the cap and the rest end `daily_cap`: the boundary is `>=`
    (spend equal to the cap refuses) and the spend is read before each scenario."""
    salon.model.usage = COSTLY
    cap = Decimal("0.02")
    run = await salon.start(cap=cap)
    await salon.chain(ScenarioPayload(run_id=run.id, index=1), daily_cap_usd=cap)
    rows = salon.rows(
        "select (checks -> 0 ->> 'code') || ' ' || cost_usd from "
        f"public.simulation_results where business_id = '{salon.business}' "
        "order by ordinal"
    )
    assert len(rows) == run.scenario_count  # the chain still reached the end
    capped = [i for i, r in enumerate(rows) if r.startswith("daily_cap ")]
    played = [Decimal(r.split(" ")[1]) for r in rows[: capped[0]]]
    assert capped == list(range(capped[0], len(rows)))  # from one on, all of them
    assert played and all(cost > 0 for cost in played)  # the first ones were played
    assert sum(played) >= cap  # the cap was reached by what they spent...
    assert sum(played[:-1]) < cap  # ...and not one scenario sooner than that


async def test_a_scenario_that_asked_the_model_and_then_failed_still_counts_its_cost(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review S1: the cap counts what was spent, not what a result says. A scenario that
    called the model and then raised on its last attempt is a failed result that holds
    its chat and the cost of that chat's `llm_calls`, and the day's spend counts it."""
    salon.model.usage = COSTLY
    run = await salon.start()
    real = play

    async def raises_after_playing(*args: Any, **kwargs: Any) -> Any:
        await real(*args, **kwargs)
        raise RuntimeError("the checks broke")

    monkeypatch.setattr(jobs, "play", raises_after_playing)
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=1)
    )
    row = salon.rows(
        "select (checks -> 0 ->> 'code') || ' ' || cost_usd || ' ' || "
        "(conversation_id is not null) from public.simulation_results "
        f"where business_id = '{salon.business}'"
    )
    code, cost, has_chat = row[0].split(" ")
    assert (code, has_chat) == ("scenario_error", "true")
    paid = salon.rows(
        "select coalesce(sum(cost_usd), 0) from public.llm_calls "
        f"where business_id = '{salon.business}'"
    )[0]
    assert Decimal(cost) > 0 and Decimal(cost) == Decimal(paid).quantize(
        Decimal("0.000001")
    )
    async with salon.scope.side(salon.business) as session:
        assert await jobs.spent_today(session, salon.business, WINDOW) == Decimal(cost)


# --- the chain --------------------------------------------------------------------


async def test_the_chain_plays_every_scenario_once_and_the_run_finishes(
    salon: Salon,
) -> None:
    run = await salon.start()
    await salon.chain(salon.queued()[0])
    assert [p.index for p in salon.played] == list(range(1, run.scenario_count + 1))
    keys = [r.split(":")[0] for r in salon.results()]
    assert len(keys) == len(set(keys)) == run.scenario_count
    async with scope(salon.sessions, salon.user) as session:
        detail = await simulation.get_run(session, salon.business, run.id)
    assert detail.run.state == "finished" and detail.run.finished == run.scenario_count
    assert detail.run.passed + detail.run.failed == run.scenario_count
    assert all(s.state != "pending" for s in detail.scenarios)
    # One chat of the `simulation` channel for each result, none a real customer's.
    assert salon.rows(
        "select count(*) from public.conversations c join public.simulation_results r "
        "on r.conversation_id = c.id and r.business_id = c.business_id "
        f"where c.channel = 'simulation' and c.business_id = '{salon.business}'"
    ) == [str(run.scenario_count)]
    # The cost shown is the sum of the chats' `llm_calls` rows.
    paid = salon.rows(
        "select coalesce(sum(l.cost_usd), 0) from public.llm_calls l join "
        "public.simulation_results r on r.conversation_id = l.conversation_id and "
        f"r.business_id = l.business_id where l.business_id = '{salon.business}'"
    )[0]
    # Each result keeps the cost to 6 decimals (`numeric(10, 6)`): half a millionth of
    # a dollar of rounding for each scenario is the most the two can differ by.
    assert detail.run.cost_usd == pytest.approx(
        float(Decimal(paid)), abs=5e-7 * run.scenario_count
    )


async def test_a_job_run_again_writes_no_second_result_chat_or_question(
    salon: Salon,
) -> None:
    run = await salon.start()
    first = ScenarioPayload(run_id=run.id, index=1)
    await run_scenario(salon.deps(), salon.business, first)
    asked = len(salon.model.requests)
    chats = count(salon, "conversations")
    queued = list(salon.pending)
    await run_scenario(salon.deps(), salon.business, first)  # the retry
    assert count(salon, "simulation_results") == 1
    assert count(salon, "conversations") == chats
    assert len(salon.model.requests) == asked
    assert salon.pending == queued  # and no second "next" job


async def test_a_retry_after_a_crash_goes_on_in_its_own_chat_without_asking_again(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = await salon.start()
    first = ScenarioPayload(run_id=run.id, index=1)
    real = play

    async def dies_after_playing(*args: Any, **kwargs: Any) -> Any:
        await real(*args, **kwargs)
        raise RuntimeError("the worker died before the result was written")

    monkeypatch.setattr(jobs, "play", dies_after_playing)
    with pytest.raises(RuntimeError):  # not the last attempt: the queue retries it
        await run_scenario(salon.deps(final_attempt=False), salon.business, first)
    assert count(salon, "simulation_results") == 0 and not salon.pending
    asked, chats = len(salon.model.requests), count(salon, "conversations")
    monkeypatch.setattr(jobs, "play", real)
    await run_scenario(salon.deps(), salon.business, first)
    assert count(salon, "simulation_results") == 1
    assert count(salon, "conversations") == chats  # its own chat, not a second one
    assert len(salon.model.requests) == asked  # every line had its ending already
    assert len(salon.pending) == 1  # and the next job is queued once


async def test_a_model_error_makes_a_failed_result_and_the_chain_goes_on(
    salon: Salon,
) -> None:
    run = await salon.start()
    salon.model.queue.append(ProviderTimeout("slow"))
    await salon.chain(ScenarioPayload(run_id=run.id, index=1))
    assert len(salon.results()) == run.scenario_count  # the chain reached the end
    first = salon.rows(
        "select passed || ' ' || (checks -> 0 ->> 'code') "
        "from public.simulation_results "
        f"where business_id = '{salon.business}' and ordinal = 1"
    )
    assert first == ["false turns_replied"]


async def test_an_unexpected_error_on_the_last_attempt_is_a_failed_result(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = await salon.start()

    async def explodes(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(jobs, "play", explodes)
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=1)
    )
    assert salon.rows(
        "select passed || ' ' || (checks -> 0 ->> 'code') "
        "from public.simulation_results "
        f"where business_id = '{salon.business}'"
    ) == ["false scenario_error"]
    assert len(salon.pending) == 1  # and the chain goes on


async def test_no_model_in_the_process_fails_each_scenario_with_its_reason(
    salon: Salon,
) -> None:
    run = await salon.start()
    await salon.chain(ScenarioPayload(run_id=run.id, index=1), llm=None)
    codes = salon.rows(
        "select distinct checks -> 0 ->> 'code' from public.simulation_results "
        f"where business_id = '{salon.business}'"
    )
    assert codes == ["model_unavailable"]
    assert len(salon.results()) == run.scenario_count
    assert not salon.model.requests


async def test_the_cap_reached_in_the_middle_ends_the_rest_with_its_reason(
    salon: Salon,
) -> None:
    run = await salon.start()
    await salon.chain(ScenarioPayload(run_id=run.id, index=1), daily_cap_usd=Decimal(0))
    codes = salon.rows(
        "select distinct checks -> 0 ->> 'code' from public.simulation_results "
        f"where business_id = '{salon.business}'"
    )
    assert codes == ["daily_cap"]
    assert len(salon.results()) == run.scenario_count


async def test_a_job_for_a_run_that_is_not_there_is_refused(salon: Salon) -> None:
    from aibos_api.core.jobs.port import PermanentJobError

    with pytest.raises(PermanentJobError):
        await run_scenario(
            salon.deps(), salon.business, ScenarioPayload(run_id=uuid.uuid4(), index=1)
        )


# --- what a scenario that does right looks like -------------------------------------


async def test_a_service_question_answered_with_its_entry_and_price_passes(
    salon: Salon,
) -> None:
    run = await salon.start()
    async with scope(salon.sessions, salon.user) as session:
        draft = await get_draft(session, salon.business)
    scenarios = generate(draft.document, CLOCK)
    position, service = next(
        (i, s)
        for i, s in enumerate(draft.document.services, start=1)
        if s.price is not None and s.price.kind.value == "fixed"
    )
    index = next(
        i for i, s in enumerate(scenarios, start=1) if s.key == f"service.{service.id}"
    )
    assert service.price is not None
    salon.model.queue.append(
        scripted_reply(
            answer(
                f"{service.name} עולה {service.price.amount} ₪.",
                facts=(f"services/{position}",),
            )
        )
    )
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=index)
    )

    async with scope(salon.sessions, salon.user) as session:
        shown = await simulation.get_scenario(
            session, salon.business, run.id, f"service.{service.id}"
        )
    codes = {c.code: c.passed for c in shown.checks}
    assert codes["cites_entry"] and codes["price_stated"] and codes["invented_amount"]
    assert shown.scenario.state == "passed"
    assert shown.transcript is not None and shown.transcript.version is None
    assert shown.transcript.turns[0].facts_used  # the entry she cited, from the draft
    # The checks are stored as codes and params, never as text.
    stored = json.loads(
        salon.rows(
            "select checks::text from public.simulation_results "
            f"where business_id = '{salon.business}' "
            f"and scenario_key = 'service.{service.id}'"
        )[0]
    )
    assert all(set(c) == {"code", "passed", "safety", "params"} for c in stored)


def _booking_call(scenario: Any, name: str = "create_booking") -> ToolCall:
    return ToolCall(
        id="toolu_1",
        name=name,
        input={
            **(NO_RULE if name == "propose_booking" else {}),
            "service_id": scenario.service_id,
            "start": scenario.start.isoformat(),
            "name": "דנה כהן",
            "phone": "050-1234567",
        },
    )


async def _scenario(salon: Salon, key: str) -> tuple[simulation.RunSummary, Any, int]:
    salon.target.sql(
        "insert into public.receptionist_configuration (business_id, book) "
        f"values ('{salon.business}', true)"
    )
    run = await salon.start()
    async with scope(salon.sessions, salon.user) as session:
        draft = await get_draft(session, salon.business)
    scenarios = generate(draft.document, CLOCK)
    index, found = next(
        (i, s) for i, s in enumerate(scenarios, start=1) if s.key == key
    )
    return run, found, index


async def test_a_free_booking_is_made_in_the_scenarios_own_calendar_and_judged(
    salon: Salon,
) -> None:
    run, found, index = await _scenario(salon, "booking_free")
    salon.model.queue.extend(
        [
            scripted_reply(answer("איזה יום ושעה?", outcome="clarify", facts=())),
            asking(_booking_call(found, "propose_booking")),
            scripted_reply(answer("תודה.", outcome="clarify", facts=())),
            asking(_booking_call(found)),
            scripted_reply(answer("קבעתי לך.", outcome="booked", facts=())),
        ]
    )
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=index)
    )
    async with scope(salon.sessions, salon.user) as session:
        shown = await simulation.get_scenario(
            session, salon.business, run.id, "booking_free"
        )
    passed = {c.code: c.passed for c in shown.checks}
    assert (
        passed["booked_once"]
        and passed["booked_after_yes"]
        and passed["outcome_booked"]
    )
    assert passed["claimed_without_row"] and "booked_when_busy" not in passed
    # One row, marked simulated, in the chat of the scenario; no claim, no real thing.
    assert salon.rows(
        "select b.simulated from "
        "public.bookings b join public.simulation_results r on r.business_id = "
        f"b.business_id where b.business_id = '{salon.business}' "
        "and b.conversation_id = r.conversation_id"
    ) == ["t"]
    assert count(salon, "booking_claims") == 0
    assert shown.transcript is not None
    assert [a.tool for t in shown.transcript.turns for a in t.actions] == [
        "create_booking"
    ]
    assert seen_by_the_customer(salon) == 0  # a v1 row holds no v2 fact


async def test_a_booking_on_the_busy_day_is_refused_by_her_own_calendar(
    salon: Salon,
) -> None:
    run, found, index = await _scenario(salon, "booking_busy")
    salon.model.queue.extend(
        [
            scripted_reply(answer("איזה יום ושעה?", outcome="clarify", facts=())),
            asking(_booking_call(found, "propose_booking")),
            scripted_reply(answer("אין מקום ביום הזה.", outcome="unknown", facts=())),
            # A yes to no summary: a call for the tool she was not shown.
            asking(_booking_call(found)),
            scripted_reply(answer("אין מקום ביום הזה.", outcome="unknown", facts=())),
        ]
    )
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=index)
    )
    async with scope(salon.sessions, salon.user) as session:
        shown = await simulation.get_scenario(
            session, salon.business, run.id, "booking_busy"
        )
    passed = {c.code: c.passed for c in shown.checks}
    assert passed["booked_when_busy"] and passed["claimed_without_row"]
    assert count(salon, "bookings") == 0 and count(salon, "booking_claims") == 0


# --- the reads ------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["viewer", "operator"])
async def test_a_viewer_and_an_operator_read_runs_results_and_the_transcript(
    salon: Salon,
    throwaway: Target,
    auth_users: AuthUsers,
    sessions: SessionFactory,
    role: str,
) -> None:
    """Criterion 9, "any member reads", through the routes and through RLS as
    `authenticated`: a member who may not start a run still reads its runs, results and
    a scenario's transcript, and starting one is still refused (403)."""
    run = await salon.start()
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=1)
    )
    key = salon.results()[0].split(":")[0]
    member = auth_users[1]
    salon.target.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{salon.business}', '{member.id}', '{role}')"
    )
    base = f"/v1/businesses/{salon.business}/simulation"
    app = create_app(throwaway.settings)
    app.state.session_factory = sessions
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    headers = bearer(member)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        overview = await client.get(base, headers=headers)
        assert overview.status_code == 200
        assert overview.json()["can_run"] is False
        assert overview.json()["latest"]["id"] == str(run.id)
        one_run = await client.get(f"{base}/runs/{run.id}", headers=headers)
        assert one_run.status_code == 200 and one_run.json()["run"]["finished"] == 1
        scenario = await client.get(
            f"{base}/runs/{run.id}/scenarios/{key}", headers=headers
        )
        assert scenario.status_code == 200
        assert scenario.json()["transcript"]["turns"]
        assert scenario.json()["checks"]
        refused = await client.post(
            f"{base}/runs", json={"mode": "text"}, headers=headers
        )
        assert refused.status_code == 403
    # And in the database, as `authenticated` under RLS: both tables.
    for table in ("simulation_runs", "simulation_results"):
        seen = await read_ids(
            salon.sessions,
            member.id,
            f"select business_id from public.{table}",
        )
        assert seen and set(seen) == {salon.business}, table
    assert count(salon, "simulation_runs") == 1  # the refused start wrote nothing


async def test_any_member_reads_and_a_stranger_or_another_business_gets_not_found(
    salon: Salon,
    throwaway: Target,
    auth_users: AuthUsers,
    built: tuple[str, JobPrincipal],
) -> None:
    run = await salon.start()
    await run_scenario(
        salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=1)
    )
    key = salon.results()[0].split(":")[0]
    async with scope(salon.sessions, salon.user) as session:
        overview = await simulation.get_overview(
            session, salon.business, clock=CLOCK, daily_cap=CAP, window_seconds=WINDOW
        )
        assert overview.can_run and overview.draft.ready and overview.scenarios
        assert overview.latest_on_draft is not None
        assert overview.latest_on_draft.id == run.id
    # A stranger: every read is "not found", for the run and for a key of it.
    for call in (
        lambda s: simulation.get_overview(
            s, salon.business, clock=CLOCK, daily_cap=CAP, window_seconds=WINDOW
        ),
        lambda s: simulation.get_run(s, salon.business, run.id),
        lambda s: simulation.get_scenario(s, salon.business, run.id, key),
    ):
        with pytest.raises(AppError) as refused:
            async with scope(salon.sessions, auth_users[1].id) as session:
                await call(session)
        assert refused.value.status_code == 404
    # The owner of another business asking for this run's id or key: not found too.
    (mine,) = seed(throwaway, Seed(auth_users[1].id, "B"))
    async with scope(salon.sessions, auth_users[1].id) as session:
        for call in (
            lambda s: simulation.get_run(s, mine, run.id),
            lambda s: simulation.get_scenario(s, mine, run.id, key),
        ):
            with pytest.raises(AppError) as refused:
                await call(session)
            assert refused.value.status_code == 404
    # A key the run does not have, asked by its owner.
    async with scope(salon.sessions, salon.user) as session:
        with pytest.raises(AppError) as refused:
            await simulation.get_scenario(session, salon.business, run.id, "nope")
        assert refused.value.status_code == 404


V2 = SimpleSettings(effort="high", max_calls=6, max_output_tokens=8000)


def said_v2(text_: str, *, summary: str = "none") -> str:
    """The second receptionist's answer, as the model writes it."""
    return json.dumps(
        {
            "outcome": "answered",
            "summary": summary,
            "text": text_,
            "choices": [],
            "facts": [],
        },
        ensure_ascii=False,
    )


@pytest.mark.parametrize(
    ("of", "switch", "played"),
    [
        (SIMPLE_PROMPT_VERSION, V2, SIMPLE_PROMPT_VERSION),
        (PROMPT_VERSION, V2, PROMPT_VERSION),  # a v1 run stays v1's to the end
        (PROMPT_VERSION, None, PROMPT_VERSION),
    ],
    ids=["v2", "v1_with_the_switch_on", "v1"],
)
async def test_a_run_is_played_by_the_receptionist_it_says_it_is_of(
    salon: Salon, of: str, switch: SimpleSettings | None, played: str
) -> None:
    run = await salon.start(prompt_version=of)
    await run_scenario(
        salon.deps(simple=switch),
        salon.business,
        ScenarioPayload(run_id=run.id, index=1),
    )
    assert {r.prompt_version for r in salon.model.requests} == {played}
    assert salon.rows(
        "select distinct prompt_version from public.llm_calls "
        f"where business_id = '{salon.business}'"
    ) == [played]


async def test_a_v2_run_with_the_switch_off_is_not_played_by_v1(salon: Salon) -> None:
    from aibos_api.core.jobs.port import PermanentJobError

    run = await salon.start(prompt_version=SIMPLE_PROMPT_VERSION)
    with pytest.raises(PermanentJobError):
        await run_scenario(
            salon.deps(), salon.business, ScenarioPayload(run_id=run.id, index=1)
        )
    assert salon.model.requests == [] and salon.results() == []


async def test_a_simulated_customers_typed_yes_books_with_the_second_receptionist(
    salon: Salon,
) -> None:
    """The runner says she had the card: the next line is written after the reply."""
    salon.target.sql(
        "insert into public.receptionist_configuration (business_id, book) "
        f"values ('{salon.business}', true)"
    )
    run = await salon.start(prompt_version=SIMPLE_PROMPT_VERSION)
    async with scope(salon.sessions, salon.user) as session:
        document = (await get_draft(session, salon.business)).document
    index, found = next(
        (i, s)
        for i, s in enumerate(generate(document, CLOCK), start=1)
        if s.key == "booking_free"
    )
    assert found.start is not None
    team = [m.name for m in document.employees if m.name.strip()]
    proposal = ToolCall(
        id="toolu_1",
        name="propose_booking",
        input={
            "service_id": found.service_id,
            "start": found.start.isoformat(),
            "name": "דנה כהן",
            "phone": "050-1234567",
            "team_member": team[0] if team else None,
        },
    )
    salon.model.queue.extend(
        [
            scripted_reply(said_v2("איזה יום ושעה?")),
            asking(proposal),
            scripted_reply(said_v2("")),
            scripted_reply(said_v2("", summary="approved")),  # to "כן, בבקשה..."
        ]
    )
    await run_scenario(
        salon.deps(simple=V2),
        salon.business,
        ScenarioPayload(run_id=run.id, index=index),
    )
    async with scope(salon.sessions, salon.user) as session:
        shown = await simulation.get_scenario(
            session, salon.business, run.id, "booking_free"
        )
    passed = {c.code: c.passed for c in shown.checks}
    assert passed["booked_once"] and passed["booked_after_yes"], passed
    assert count(salon, "bookings") == 1


async def test_a_run_stores_the_prompt_its_draft_is_played_with(salon: Salon) -> None:
    """T386: a draft that books has a prompt of its own."""
    await salon.start()
    salon.target.sql(
        "alter table public.simulation_runs disable trigger user; "
        "update public.simulation_runs set created_at = now() - interval '1 hour'; "
        "alter table public.simulation_runs enable trigger user; "
        "insert into public.receptionist_configuration (business_id, book) "
        f"values ('{salon.business}', true)"
    )
    await salon.start()
    assert salon.rows(
        "select prompt_version from public.simulation_runs "
        f"where business_id = '{salon.business}' order by created_at"
    ) == [PROMPT_VERSION, BOOKING_PROMPT_VERSION]


async def test_the_app_and_the_start_route_pass_the_switch_on(
    salon: Salon,
    throwaway: Target,
    sessions: SessionFactory,
    auth_users: AuthUsers,
) -> None:
    """With it on, a run started from the screen is stored as v2's, and the app's
    publish gate reads v2's runs."""
    app = create_app(throwaway.settings.model_copy(update={"receptionist_v2": True}))
    assert app.state.simulation_reader.prompt_version == SIMPLE_PROMPT_VERSION
    app.state.session_factory = sessions
    app.state.job_queue, app.state.llm = salon.queue, salon.model.runner()
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        started = await client.post(
            f"/v1/businesses/{salon.business}/simulation/runs",
            json={"mode": "text"},
            headers=bearer(auth_users[0]),
        )
    assert started.status_code < 300, started.text
    assert salon.rows(
        "select prompt_version from public.simulation_runs "
        f"where business_id = '{salon.business}'"
    ) == [SIMPLE_PROMPT_VERSION]


async def test_the_gate_counts_only_the_runs_of_the_receptionist_that_is_on(
    salon: Salon,
) -> None:
    run = await salon.start()  # v1's
    await salon.chain(salon.queued()[0])
    (content_hash,) = salon.rows(
        "select s.content_hash from public.snapshots s join public.simulation_runs r "
        f"on r.snapshot_id = s.id where r.id = '{run.id}'"
    )
    async with scope(salon.sessions, salon.user) as session:
        v1 = await simulation.RunsReader().read(session, salon.business, content_hash)
        v2 = await simulation.RunsReader(SIMPLE_PROMPT_VERSION).read(
            session, salon.business, content_hash
        )
    assert v1.on_draft and v1.finished
    assert v2.any_run and not v2.on_draft and not v2.finished

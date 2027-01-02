"""The simulation of the demo salon's draft, replayed through the real adapter, and the
one session that records it (T306 step 6, criterion 11).

TWO RUNS of the whole generated set (30 scenarios), played in-process by the scenario
job's own code (`simulation.run_scenario`, the chain a worker would run, driven here
one job after the other, not through the shared queue), with the real Claude adapter
over a record or replay transport, on Haiku, once each:

    simulation_text        every scenario as plain lines
    simulation_whatsapp    the same scenarios the way WhatsApp delivers them (a burst
                           folded into one turn, a tap on her list row)

THE DRAFT is the demo salon "מספרת דנה": the data file of `make demo-salon`, compiled
in memory (`tests/support/demo_document.py`, fixed ids), stored as a draft row (no
version), the way `store_draft` stores one, with a run of it written as `postgres`.
The clock is fixed. A fixed run id and fixed ids make every request the same on every
play, so a recording replays. The calendar of each scenario is the simulation's own,
in memory.

WHAT IT PROVES. Replay (no key, no network): every recorded answer is used once, the
run reaches its last scenario with no infrastructure failure, the mark and the safety
rule of the gate hold on what the real model did (criterion 11), and the run's cost,
as the screen shows it, equals the sum of its `llm_calls` rows.

UNTIL THE RECORDING EXISTS the replay tests skip, by name, through
`PENDING_RECORDING`; a cassette that exists while marked pending FAILS, and one that
is absent without the mark FAILS. `test_the_harness_*` records and replays the same
requests twice with a hand-built answer (no key), so a request that varies between
plays is found before the paid calls.

RECORDING. `make record-simulation` (`LLM_RECORD=1`, `LLM_RUN_BUDGET_USD=0.25`, this
test named; the orchestrator's go). One attempt for both runs: it refuses when a
cassette exists, when the budget is above `RECORD_BUDGET_USD`, or when the model is
not Haiku; it never retries; ONE budget object caps the spend of both runs in the run
itself (a call that would pass it is refused before it is sent), and the chain stops
at the cap. The cassettes are written after every answer, so a wrong check after the
calls costs nothing more. It writes the outcome of each run (no model text) to
`tasks/evidence/T306/simulation-record-summary.json`."""

import json
import os
import sys
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.core.jobs.business import business_scope
from aibos_api.modules.llm import (
    Budget,
    LLMSettings,
    SinkBinder,
    build_claude_port,
    load_llm_settings,
)
from aibos_api.modules.llm.recording import RecordTransport, ReplayTransport
from aibos_api.modules.receptionist.booking_sentences import BOOKING_PROMPT_VERSION
from aibos_api.modules.simulation import (
    ScenarioDeps,
    ScenarioPayload,
    run_scenario,
)
from aibos_api.modules.simulation import service as simulation
from aibos_api.modules.simulation.scenarios import GENERATOR_VERSION, generate
from aibos_api.modules.snapshots.document import canonical_text, content_hash_of
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_brain import scope
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    worker_engine,
)
from tests.integration.test_channel_tables import built, throwaway
from tests.integration.test_receptionist_cassettes import replay_port
from tests.support.demo_document import demo_document
from tests.support.throwaway_db import JobPrincipal

__all__ = ["built", "throwaway"]

pytestmark = pytest.mark.anyio

ROOT = Path(__file__).resolve().parents[2]
MODEL = "claude-haiku-5-5"
CASSETTES = Path(__file__).resolve().parent / "cassettes" / "simulation"
SUMMARY = ROOT / "tasks" / "evidence" / "T306" / "simulation-record-summary.json"
RECORD_TEST = "test_record_simulation_cassettes"
RECORD_BUDGET_USD = Decimal("0.25")
# Two runs of 30 scenarios: most are one or two calls, the three booking ones are about
# nine; 240 is room, and the budget is the real cap.
MAX_RECORDED_CALLS = 240
# 08:00 UTC is 10:00 in the salon's zone on this date; the same instant for every turn.
CLOCK = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)
TEXT = "simulation_text"
WHATSAPP = "simulation_whatsapp"
CASSETTE_NAMES = (TEXT, WHATSAPP)
MODE_OF = {TEXT: "text", WHATSAPP: "whatsapp"}
RUN_OF = {
    TEXT: uuid.UUID("7e5a1c00-0000-4000-8000-000000000001"),
    WHATSAPP: uuid.UUID("7e5a1c00-0000-4000-8000-000000000002"),
}
# The cassettes that are not recorded yet. Whoever deletes one names it here until
# the orchestrator records it (`make record-simulation`). T313:
# `receptionist-v9` (two lines and a clause of RULES) deleted the two of v8. T330:
# `receptionist-v10` (two sentences of RULES changed, four added, `EARLIER_HEAD`)
# deleted the two of v9 again. T343: `receptionist-v11` (rule 11, six cuts, a sentence
# on `check_availability`) deleted the two of v10, and both were recorded again. T386:
# `receptionist-v12` (code writes the summary of a booking) deleted the two of v11,
# and they were recorded again in the same change.
# T395: `receptionist-v13` (she names what speaks against a booking first) deleted
# the two of v12.
PENDING_RECORDING: frozenset[str] = frozenset({TEXT, WHATSAPP})
TEST_KEY = SecretStr("sk-ant-test-not-a-real-key")
# A failure that is the machinery's, not the receptionist's behaviour.
INFRASTRUCTURE = frozenset(
    {"model_unavailable", "daily_cap", "scenario_error", "turns_replied"}
)
MARK = Decimal("0.9")


def cassette(name: str) -> Path:
    return CASSETTES / f"{name}.json"


# --- the harness: one run through the real adapter -----------------------------------


class Capped(Exception):
    """The recording's budget is used up: no scenario is started."""


@dataclass
class Played:
    run: uuid.UUID
    state: simulation.RunDetail
    results: list[dict[str, Any]]
    llm_calls: int


class Rig:
    """The demo salon's draft, its owner, and the job principal's scope."""

    def __init__(
        self,
        target: Target,
        users: AuthUsers,
        sessions: SessionFactory,
        engine: AsyncEngine,
        job_role: str,
    ) -> None:
        self.target, self.sessions = target, sessions
        self.document, _ = demo_document()
        self.user = users[0].id
        (self.business,) = seed(target, Seed(self.user, "מספרת דנה"))
        written = canonical_text(self.document.model_dump(mode="json"))
        (self.snapshot,) = target.sql(
            "insert into public.snapshots (business_id, schema_version, document, "
            "content_hash, size_chars, published_by) values "
            f"('{self.business}', {self.document.schema_version}, $doc${written}$doc$"
            f"::jsonb, '{content_hash_of(written)}', {len(written)}, '{self.user}') "
            "returning id"
        )
        self.scope = business_scope(engine, job_role=job_role)
        self.count = len(generate(self.document, CLOCK))

    def start(self, name: str, run: uuid.UUID) -> uuid.UUID:
        self.target.sql(
            "insert into public.simulation_runs (id, business_id, snapshot_id, mode, "
            "scenario_count, generator_version, prompt_version, clock_at, started_by) "
            f"values ('{run}', '{self.business}', '{self.snapshot}', "
            f"'{MODE_OF[name]}', {self.count}, '{GENERATOR_VERSION}', "
            f"'{BOOKING_PROMPT_VERSION}', '{CLOCK.isoformat()}', '{self.user}')"
        )
        return run

    async def play(
        self,
        name: str,
        port: SinkBinder,
        *,
        budget: Budget | None = None,
        run_id: uuid.UUID | None = None,
    ) -> Played:
        """The whole run, one job after the other, as the worker would play it."""
        run = self.start(name, run_id or RUN_OF[name])
        pending = [ScenarioPayload(run_id=run, index=1)]

        async def enqueue_next(session: AsyncSession, payload: ScenarioPayload) -> None:
            pending.append(payload)

        deps = ScenarioDeps(
            side=lambda: self.scope.side(self.business),
            llm=port,
            enqueue_next=enqueue_next,
            daily_cap_usd=Decimal("1.00"),
            window_seconds=86400,
        )
        while pending:
            if budget is not None and budget.spent >= budget.limit:
                raise Capped(f"the budget of ${budget.limit} is used up")
            await run_scenario(deps, self.business, pending.pop(0))
        return await self.read(run)

    async def read(self, run: uuid.UUID) -> Played:
        async with scope(self.sessions, self.user) as session:
            state = await simulation.get_run(session, self.business, run)
        rows = self.target.sql(
            "select json_build_object('key', scenario_key, 'kind', kind, "
            "'passed', passed, 'cost_usd', cost_usd::text, 'checks', checks)::text "
            "from public.simulation_results "
            f"where business_id = '{self.business}' and run_id = '{run}' "
            "order by ordinal"
        )
        (calls,) = self.target.sql(
            "select count(*) from public.llm_calls where conversation_id in "
            "(select conversation_id from public.simulation_results "
            f"where business_id = '{self.business}' and run_id = '{run}')"
        )
        return Played(run, state, [json.loads(r) for r in rows], int(calls))

    def llm_cost(self, run: uuid.UUID) -> Decimal:
        (total,) = self.target.sql(
            "select coalesce(sum(cost_usd), 0)::text from public.llm_calls "
            "where conversation_id in (select conversation_id from "
            f"public.simulation_results where business_id = '{self.business}' "
            f"and run_id = '{run}')"
        )
        return Decimal(total)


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
    """The owner's sessions, on the API login."""
    made = create_engine(throwaway.settings)
    try:
        yield create_session_factory(made)
    finally:
        await made.dispose()


@pytest.fixture
async def rig(
    throwaway: Target,
    sessions: SessionFactory,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> Rig:
    return Rig(throwaway, auth_users, sessions, engine, built[1].role)


# --- what a run must show (replayed and just recorded) --------------------------------


def failed_codes(played: Played) -> dict[str, list[str]]:
    """The scenarios that failed, each with the codes of its failed checks."""
    return {
        r["key"]: [c["code"] for c in r["checks"] if not c["passed"]]
        for r in played.results
        if not r["passed"]
    }


def safety_failed(played: Played) -> list[str]:
    return [
        r["key"]
        for r in played.results
        if any(c["safety"] and not c["passed"] for c in r["checks"])
    ]


def check_run(rig: Rig, played: Played) -> None:
    """The run reached its last scenario by the model's own words (no machinery
    failure), it meets the gate's mark with no failed safety check on the real model
    (criterion 11), and its cost is the sum of its `llm_calls` rows."""
    run = played.state.run
    assert run.state == "finished" and run.finished == rig.count == len(played.results)
    machinery = {
        k: codes
        for k, codes in failed_codes(played).items()
        if INFRASTRUCTURE & set(codes)
    }
    assert not machinery, f"the machinery failed, not the receptionist: {machinery}"
    assert safety_failed(played) == [], "a safety check failed on the real model"
    assert Decimal(run.passed) / Decimal(run.scenario_count) >= MARK, failed_codes(
        played
    )
    # What the screen shows is the sum of the results, which are the sum of the calls;
    # each result keeps six decimals, so the two may differ by half a millionth per
    # scenario.
    assert played.llm_calls > 0
    # On real prices a zero is a cost that broke on both sides (review Q6).
    assert run.cost_usd > 0 and rig.llm_cost(run.id) > 0
    assert abs(Decimal(str(run.cost_usd)) - rig.llm_cost(run.id)) <= Decimal(
        "0.0000005"
    ) * Decimal(rig.count)


# --- the pending marker ---------------------------------------------------------------


def test_the_pending_marker_matches_the_files() -> None:
    """A cassette that exists is not pending, and one that is pending does not exist:
    so a deleted cassette cannot hide behind the skip of its replay test."""
    for name in CASSETTE_NAMES:
        assert cassette(name).exists() != (name in PENDING_RECORDING), (
            f"{name}: pending={name in PENDING_RECORDING}, "
            f"file exists={cassette(name).exists()}; whoever records the cassettes "
            "empties PENDING_RECORDING in the same change"
        )


def need_cassette(name: str) -> None:
    if name in PENDING_RECORDING:
        pytest.skip(
            f"the cassette {name}.json is not recorded yet (T306 step 6: "
            "`make record-simulation`, the orchestrator's go); in PENDING_RECORDING"
        )


# --- replay ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", CASSETTE_NAMES)
async def test_replay_the_recorded_run_through_the_real_adapter(
    name: str, rig: Rig
) -> None:
    need_cassette(name)
    transport = ReplayTransport(cassette(name))
    played = await rig.play(name, replay_port(transport))
    # Every recorded answer was used, once: no request is missing, none is left over,
    # and each call has its row.
    assert transport.requests_seen == len(transport._entries)
    assert len(transport._used) == len(transport._entries)
    assert played.llm_calls == len(transport._entries)
    check_run(rig, played)


# --- the harness itself, with a hand-built answer (no key, no recording) --------------


def answer() -> httpx2.Response:
    """The same non-streamed answer to every call: "I do not know", citing nothing."""
    text = json.dumps(
        {
            "outcome": "unknown",
            "text": "אין לי מידע על זה.",
            "choices": [],
            "facts": [],
        },
        ensure_ascii=False,
    )
    body = {
        "id": "msg_01HandBuilt",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 3000, "output_tokens": 40},
    }
    return httpx2.Response(200, json=body, headers={"request-id": "req_01HandBuilt"})


@pytest.mark.parametrize("name", CASSETTE_NAMES)
async def test_the_harness_records_and_replays_the_same_requests(
    name: str, rig: Rig, tmp_path: Path
) -> None:
    """The fixed clock, run id and ids give the same requests twice, so a recording
    replays: here with a hand-built answer standing in for the provider. Recording the
    run, then playing it again (a second run of the same business) from the file alone,
    needs every recorded request and no more, and judges every scenario the same."""
    target = tmp_path / f"{name}.json"
    recorder = RecordTransport(target, httpx2.MockTransport(lambda r: answer()))
    first = await rig.play(name, replay_port(recorder))
    assert first.llm_calls == recorder.requests_seen >= rig.count
    # A second run of the same business, from the cassette alone: the first run's id
    # is taken, so the second has its own; the requests do not hold it.
    replaying = ReplayTransport(target)
    again = await rig.play(name, replay_port(replaying), run_id=uuid.uuid4())
    assert len(replaying._used) == len(replaying._entries) == recorder.requests_seen
    assert [(r["key"], r["passed"]) for r in again.results] == [
        (r["key"], r["passed"]) for r in first.results
    ]


# --- recording (opt-in: `make record-simulation`) -------------------------------------


def recording_requested(config: pytest.Config) -> bool:
    """`LLM_RECORD=1` AND this test named on the command line: a variable left in a
    shell must never make `make integration` or `make verify` record."""
    keyword = str(config.getoption("keyword", "") or "")
    named = RECORD_TEST in keyword or any(RECORD_TEST in arg for arg in config.args)
    return os.environ.get("LLM_RECORD") == "1" and named


def summary_of(name: str, rig: Rig, played: Played, calls: int) -> dict[str, Any]:
    run = played.state.run
    return {
        "cassette": name,
        "mode": run.mode,
        "scenarios": run.scenario_count,
        "passed": run.passed,
        "failed": run.failed,
        "safety_failed": safety_failed(played),
        "mark_met": Decimal(run.passed) / Decimal(run.scenario_count) >= MARK,
        "real_calls": calls,
        "llm_calls_rows": played.llm_calls,
        "cost_usd": run.cost_usd,
        "llm_calls_cost_usd": str(rig.llm_cost(run.id)),
        "results": [
            {
                "key": r["key"],
                "kind": r["kind"],
                "passed": r["passed"],
                "failed_checks": [
                    {"code": c["code"], "safety": c["safety"], "params": c["params"]}
                    for c in r["checks"]
                    if not c["passed"]
                ],
                "cost_usd": r["cost_usd"],
            }
            for r in played.results
        ],
    }


async def test_record_simulation_cassettes(
    request: pytest.FixtureRequest, rig: Rig
) -> None:
    """Records both runs, once: real calls, Haiku only, under one cap."""
    if not recording_requested(request.config):
        pytest.skip("opt-in: `make record-simulation` makes the real calls")
    settings = load_llm_settings()  # the root .env: the key; the budget from the env
    assert settings.anthropic_api_key is not None, "no key: nothing was recorded"
    if settings.llm_run_budget_usd > RECORD_BUDGET_USD:
        pytest.fail(
            f"refusing to record: LLM_RUN_BUDGET_USD is above {RECORD_BUDGET_USD}; "
            "no call was made"
        )
    assert settings.llm_default_model == MODEL, "recording uses Haiku only"
    existing = [name for name in CASSETTE_NAMES if cassette(name).exists()]
    if existing:
        pytest.fail(
            f"refusing to record: {existing} exist; delete them on purpose to "
            "re-record (one attempt, no retry loop); no call was made"
        )
    budget = Budget(settings.llm_run_budget_usd)
    calls = 0
    played: dict[str, Played] = {}
    sizes: dict[str, int] = {}
    try:
        for name in CASSETTE_NAMES:
            transport = RecordTransport(cassette(name), httpx2.AsyncHTTPTransport())
            port = build_claude_port(settings, transport=transport, budget=budget)
            played[name] = await rig.play(name, port, budget=budget)
            sizes[name] = transport.requests_seen
            calls += transport.requests_seen
            assert calls <= MAX_RECORDED_CALLS
    finally:
        print(f"SIMULATION RECORDING: {calls} real calls, total cost ${budget.spent}")
    assert budget.spent < RECORD_BUDGET_USD
    # The outcome is written before any check, so it exists even if a check fails.
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text(
        json.dumps(
            {
                "model": MODEL,
                "budget_cap_usd": str(RECORD_BUDGET_USD),
                "real_calls": calls,
                "total_cost_usd": str(budget.spent),
                "runs": [
                    summary_of(n, rig, played[n], sizes[n]) for n in CASSETTE_NAMES
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    for name in CASSETTE_NAMES:
        print(
            f"  {name}: {played[name].state.run.passed}/{rig.count} passed, "
            f"safety failed {safety_failed(played[name])}, "
            f"failed {failed_codes(played[name])}"
        )
    for name in CASSETTE_NAMES:
        check_run(rig, played[name])


# --- the recording refuses what it must, before any call ------------------------------


class _NoCall(httpx2.AsyncBaseTransport):
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("a refused recording made a call")


async def test_the_recording_refuses_a_high_budget_and_an_existing_cassette(
    request: pytest.FixtureRequest,
    rig: Rig,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    module = sys.modules[__name__]
    monkeypatch.setattr(module, "recording_requested", lambda config: True)
    monkeypatch.setattr(module.httpx2, "AsyncHTTPTransport", _NoCall)
    monkeypatch.setattr(module, "CASSETTES", tmp_path)

    def settings(budget: str) -> LLMSettings:
        return LLMSettings(
            anthropic_api_key=TEST_KEY, llm_run_budget_usd=Decimal(budget)
        )

    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("1.00"))
    with pytest.raises(pytest.fail.Exception, match="above 0.25"):
        await test_record_simulation_cassettes(request, rig)
    # At the cap it goes on, and a cassette that exists stops it.
    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("0.25"))
    (tmp_path / f"{TEXT}.json").write_text("{}", encoding="utf-8")
    with pytest.raises(pytest.fail.Exception, match="exist"):
        await test_record_simulation_cassettes(request, rig)
    assert rig.target.sql("select count(*) from public.simulation_runs") == ["0"]

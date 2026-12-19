"""The platform's spend cap over a real database (T323 step 4, ADR-039, gate G1).

The unit half is `apps/api/tests/llm/test_llm_platform_cap.py` (a fake reader); the
definer function is `tests/tenant-isolation/test_platform_spend.py`'s. Here the REAL
`DatabasePlatformSpend` reads `llm_calls` of a throwaway database through the API's
own login, behind the scripted model, and every paid path of the product is played
through its own door: the WhatsApp turn, the playground route, a document and a website
reading, the preferences suggestion, the setup turn (v1 and v2) and a simulation
scenario.

What is pinned: one business at its caps does not stop another (criterion 1); the
platform cap reached by rows of several businesses refuses every path with its own code,
before the provider, with a refusal row and one ERROR line, and the paths run again once
the rows leave the window, with no restart (5); two ports over one database see each
other's spend (4); the WhatsApp line goes once per chat per roll (6); two ports at once
pass the cap by at most what the other had in flight (7).

THROWAWAY ONLY: `t315_*` (the fixtures of `test_channel_tables.py`)."""

import asyncio
import dataclasses
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx
import pytest
from aibos_api.core.db import SessionFactory, create_engine
from aibos_api.core.jobs.business import business_scope
from aibos_api.modules.channels.turn import cap_line_told
from aibos_api.modules.llm import (
    DatabasePlatformSpend,
    LLMRequest,
    Message,
    PlatformCapReached,
    PlatformSpendGate,
    ScriptedLLM,
    SpendCheckFailed,
    persisting_sinks,
    scripted_reply,
)
from aibos_api.modules.llm.budget import request_reservation_usd
from aibos_api.modules.receptionist import whatsapp_texts as texts
from aibos_api.modules.simulation import ScenarioPayload, run_scenario
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration import test_extraction as docs
from tests.integration import test_website_job as sites
from tests.integration.test_brain import scope, sessions
from tests.integration.test_brain_routes import Salon as HttpSalon
from tests.integration.test_brain_routes import http
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    worker_engine,
)
from tests.integration.test_channel_tables import built, throwaway
from tests.integration.test_interview import PRICE, PRICE_FACT, asked, extracted
from tests.integration.test_interview import Rig as SetupRig
from tests.integration.test_interview_v2 import QUESTIONS, V2Rig, replied
from tests.integration.test_preferences import (
    CASUAL,
    GOOD,
    TOURISTS,
    answer,
    press,
    served,
)
from tests.integration.test_preferences import interview as preferences_interview
from tests.integration.test_receptionist_routes import Rig as ChatRig
from tests.integration.test_receptionist_routes import StreamingModel, names, parse
from tests.integration.test_receptionist_turn import answer as chat_answer
from tests.integration.test_receptionist_turn import asking
from tests.integration.test_simulation_runs import Salon as SimulationSalon
from tests.integration.test_whatsapp_turn import Chat, booking, read_back_and_yes, said
from tests.support.throwaway_db import JobPrincipal, run_psql

__all__ = ["built", "http", "sessions", "throwaway"]

pytestmark = pytest.mark.anyio

HAIKU = "claude-haiku-5-5"
WINDOW = 86400


@pytest.fixture
async def engine(
    throwaway: Target, built: tuple[str, JobPrincipal]
) -> AsyncIterator[AsyncEngine]:
    """The job scope's engine and the gates', on the worker login (T043)."""
    made = worker_engine(throwaway.settings, built[0], built[1])
    try:
        yield made
    finally:
        await made.dispose()


@pytest.fixture
async def api_engine(throwaway: Target) -> AsyncIterator[AsyncEngine]:
    """The routes' engine, on the API login (the playground serves an owner)."""
    made = create_engine(throwaway.settings)
    try:
        yield made
    finally:
        await made.dispose()


# --- the real gate over the database -----------------------------------------------


def gate_over(
    engine: AsyncEngine, cap: Decimal | str, window: int = WINDOW
) -> PlatformSpendGate:
    """A process's gate on the process's own login: what `build_platform_gate` makes."""
    return PlatformSpendGate(
        DatabasePlatformSpend(
            engine, per_business_ceiling_usd=Decimal(100), deadline_seconds=3.0
        ),
        cap_usd=Decimal(cap),
        window_seconds=window,
    )


_ROW = (
    "insert into public.llm_calls (business_id, provider, requested_model, "
    "prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens, "
    "cache_creation_tokens, cost_usd, latency_ms, outcome, created_at) values "
    "('{business}', 'scripted', 'claude-haiku-5-5', 'v', '{purpose}', 0, 0, 0, 0, "
    "{cost}, 1, 'ok', now() - interval '{age}')"
)


def spend(
    target: Target,
    business: uuid.UUID,
    cost: Decimal | str,
    purpose: str = "receptionist_turn",
    age: str = "1 minute",
) -> None:
    """One `llm_calls` row, written as the database owner."""
    target.sql(_ROW.format(business=business, purpose=purpose, cost=cost, age=age))


def platform_spend(env: "Env", businesses: int, total: Decimal | str) -> None:
    """The platform's spend spread over several businesses (of another user)."""
    each = Decimal(total) / businesses
    made = seed(
        env.target, *[Seed(env.users[1].id, f"s{n}") for n in range(businesses)]
    )
    for business in made:
        spend(env.target, business, each)


def age_everything(target: Target, hours: int) -> None:
    target.sql(
        "update public.llm_calls set created_at = created_at - "
        f"interval '{hours} hours'"
    )


# --- one door for each paid path ----------------------------------------------------


@dataclass
class Env:
    target: Target
    users: AuthUsers
    engine: AsyncEngine
    api_engine: AsyncEngine
    sessions: SessionFactory
    http: httpx.AsyncClient
    job_role: str


@dataclass
class Outcome:
    business: uuid.UUID
    reached: bool  # the provider (the scripted model) was asked
    code: str | None  # the path's own code when it ended refused, else None


Path = Callable[[Env, PlatformSpendGate], Awaitable[Outcome]]


def backed(model: Any, gate: PlatformSpendGate) -> Any:
    """The scripted backend of `model` behind the real platform gate."""
    from aibos_api.modules.llm.runner import CallRunner

    return CallRunner(model, default_model=HAIKU, platform=gate, sinks=())


async def whatsapp(env: Env, gate: PlatformSpendGate) -> Outcome:
    chat = Chat(
        env.target,
        env.users,
        env.engine,
        env.job_role,
        account=f"acc-{uuid.uuid4().hex[:8]}",
    )
    chat.inbound("שלום")
    chat.model.queue.append(said("שלום"))
    await chat.run(llm=backed(chat.model, gate))
    codes = chat.table(
        "select coalesce(payload ->> 'code', '') from public.conversation_events "
        f"where business_id = '{chat.business}' and kind = 'turn_failed'"
    )
    return Outcome(chat.business, chat.asked() > 0, codes[0] if codes else None)


async def playground(env: Env, gate: PlatformSpendGate) -> Outcome:
    model = StreamingModel()
    model.queue.append(scripted_reply(chat_answer()))
    rig = ChatRig(env.target, env.api_engine, env.users, model)
    rig.app.state.llm = backed(model, gate)
    try:
        conversation = await rig.start()
        found, _ = parse((await rig.send(conversation)).text)
    finally:
        await rig.client.aclose()
        await rig.app.state.turn_runner.shutdown(0.1)
    refused = names(found)[-1] == "failed"
    code = found[-1][1]["turn"]["failure_code"] if refused else None
    return Outcome(rig.a, bool(model.requests), code)


async def preferences(env: Env, gate: PlatformSpendGate) -> Outcome:
    llm = ScriptedLLM([answer(**GOOD)], platform=gate)
    async with served(env.target, llm) as client:
        salon = HttpSalon(client, env.target, env.users[0], "owner")
        preferences_interview(salon, CASUAL, TOURISTS)
        got = await press(salon, ok=None)
    code = None
    if got.status_code != 200:
        assert got.status_code == 502, got.text
        (detail,) = got.json()["error"]["details"]
        code = detail["type"]
    return Outcome(salon.id, bool(llm.requests), code)


async def setup_v1(env: Env, gate: PlatformSpendGate) -> Outcome:
    salon = HttpSalon(env.http, env.target, env.users[0], "owner")
    rig = SetupRig(salon, env.sessions)
    rig.model = ScriptedLLM(platform=gate)
    turn = await rig.turn(PRICE, extracted([PRICE_FACT]), asked())
    code = turn.failure_code if turn.state == "failed" else None
    return Outcome(salon.id, bool(rig.model.requests), code)


async def setup_v2(env: Env, gate: PlatformSpendGate) -> Outcome:
    salon = HttpSalon(env.http, env.target, env.users[0], "owner")
    rig = V2Rig(salon, env.sessions)
    rig.model = ScriptedLLM(platform=gate)
    turn = await rig.turn(PRICE, extracted([PRICE_FACT]), replied(QUESTIONS[0]))
    code = turn.failure_code if turn.state == "failed" else None
    return Outcome(salon.id, bool(rig.model.requests), code)


async def document(env: Env, gate: PlatformSpendGate) -> Outcome:
    (business,) = seed(env.target, Seed(env.users[0].id, "מסמך"))
    scope_ = business_scope(env.engine, job_role=env.job_role)
    salon = docs.Salon(env.target, business, env.users[0].id, scope_, env.engine)
    source = salon.add_source(pages=(docs.PAGE_1,))
    llm = ScriptedLLM([docs.reply(*docs.PRICE_LIST)], platform=gate)
    await salon.arun(source, llm)
    status = salon.source(source).split("|")
    return Outcome(business, bool(llm.requests), status[1] or None)


async def website(env: Env, gate: PlatformSpendGate) -> Outcome:
    (business,) = seed(env.target, Seed(env.users[0].id, "אתר"))
    scope_ = business_scope(env.engine, job_role=env.job_role)
    salon = sites.Salon(env.target, business, scope_, env.engine)
    source = salon.add_website()
    llm = ScriptedLLM([docs.reply(sites.PRICE_FACT)], platform=gate)
    await salon.arun(source, sites.salon_site(), llm)
    status = salon.source(source).split("|")
    return Outcome(business, bool(llm.requests), status[1] or None)


async def simulation(env: Env, gate: PlatformSpendGate) -> Outcome:
    salon = SimulationSalon(
        env.target, env.users, env.sessions, env.engine, env.job_role
    )
    run = await salon.start()
    model = salon.model
    await run_scenario(
        salon.deps(llm=backed(model, gate)),
        salon.business,
        ScenarioPayload(run_id=run.id, index=1),
    )
    (passed,) = salon.rows(
        "select passed from public.simulation_results "
        f"where business_id = '{salon.business}' and run_id = '{run.id}' "
        "and ordinal = 1"
    )
    refused = passed == "f" and not model.requests
    return Outcome(
        salon.business, bool(model.requests), "not_passed" if refused else None
    )


PATHS: dict[str, tuple[Path, str]] = {
    # path: (the door, the code its refusal ends with)
    "whatsapp": (whatsapp, "budget_exhausted"),
    "playground": (playground, "budget_exhausted"),
    "preferences": (preferences, "budget_exhausted"),
    "setup_v1": (setup_v1, "budget_exhausted"),
    "setup_v2": (setup_v2, "budget_exhausted"),
    "document": (document, "model_budget"),
    "website": (website, "model_budget"),
    "simulation": (simulation, "not_passed"),
}


@pytest.fixture
def env(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    api_engine: AsyncEngine,
    sessions: SessionFactory,
    http: httpx.AsyncClient,
    built: tuple[str, JobPrincipal],
) -> Env:
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    return Env(throwaway, auth_users, engine, api_engine, sessions, http, built[1].role)


def errors(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        r
        for r in caplog.records
        if r.levelno == logging.ERROR
        and r.getMessage() == "the platform cap refused a model call"
    ]


def refusal_rows(target: Target, business: uuid.UUID) -> list[str]:
    return target.sql(
        "select cost_usd::text from public.llm_calls where business_id = "
        f"'{business}' and outcome = 'budget_exceeded'"
    )


# --- criterion 1: one business at its caps does not stop another ---------------------


@pytest.mark.parametrize("path", list(PATHS))
async def test_one_business_at_all_its_caps_does_not_stop_another_on_any_path(
    env: Env, path: str
) -> None:
    door, _ = PATHS[path]
    # A is at the default cap of every path (0.50 + 0.50 + 0.10 + 0.50 + 1.00 + 1.00 =
    # 3.60), below the platform's 5.00: only the platform's sum could stop B.
    users = env.users
    (a,) = seed(env.target, Seed(users[1].id, "A"))
    for purpose, cost in (
        ("receptionist_turn", "1.50"),
        ("interview_ask", "0.50"),
        ("document_extract", "0.50"),
        ("preferences_suggest", "0.10"),
    ):
        spend(env.target, a, cost, purpose)
    gate = gate_over(env.engine, "5.00")
    result = await door(env, gate)
    assert result.reached and result.code is None, (path, result)
    assert gate.in_flight == 0  # the playground streams: nothing is held afterwards


# --- criterion 5: the platform cap, by rows of several businesses --------------------


@pytest.mark.parametrize("path", list(PATHS))
async def test_the_platform_cap_refuses_every_path_and_lifts_when_the_rows_leave(
    env: Env, caplog: pytest.LogCaptureFixture, path: str
) -> None:
    door, code = PATHS[path]
    platform_spend(env, 3, "1.20")  # three businesses, 1.20 in all
    caplog.set_level(logging.ERROR, logger="aibos_api.modules.llm")
    refused = await door(env, gate_over(env.engine, "1.20"))
    # No provider call, the path's own code, one refusal row at cost 0 and one ERROR
    # line, with ids only.
    assert not refused.reached and refused.code == code, (path, refused)
    rows = refusal_rows(env.target, refused.business)
    assert rows and set(rows) == {"0"}, (path, rows)
    lines = errors(caplog)
    assert len(lines) == len(rows), (path, len(lines), len(rows))
    for line in lines:
        assert set(line.fields) == {"reason", "business_id", "purpose"}  # type: ignore[attr-defined]
        assert line.fields["reason"] == "PlatformCapReached"  # type: ignore[attr-defined]
    # The rows leave the window (a short one is passed in, as the setting would): the
    # same door runs again, with no restart and the same objects.
    age_everything(env.target, 2)
    caplog.clear()
    ran = await door(env, gate_over(env.engine, "1.20", window=3600))
    assert ran.reached and ran.code is None, (path, ran)
    assert errors(caplog) == []


# --- criterion 8: a sum that cannot be read, on every path ---------------------------


class Unreadable:
    """A platform sum that cannot be read: the database is down."""

    async def spent(self, window_seconds: int) -> Decimal:
        raise ConnectionError("db down: postgresql://user:secret@host/db")


FAILS_CLOSED: dict[str, str] = {
    # path: the code it ends with when the platform's sum cannot be read: the path's
    # generic model failure (retryable for a source), never a success and never the
    # "limit reached" words (nothing says the cap was reached)
    "whatsapp": "model_error",
    "playground": "model_error",
    "preferences": "model_error",
    "setup_v1": "model_error",
    "setup_v2": "model_error",
    "document": "model_failed",
    "website": "model_failed",
    "simulation": "not_passed",
}


@pytest.mark.parametrize("path", list(PATHS))
async def test_a_platform_sum_that_cannot_be_read_ends_every_path_closed(
    env: Env, caplog: pytest.LogCaptureFixture, path: str
) -> None:
    door, _ = PATHS[path]
    gate = PlatformSpendGate(Unreadable(), cap_usd=Decimal(5), window_seconds=WINDOW)
    caplog.set_level(logging.ERROR, logger="aibos_api.modules.llm")
    result = await asyncio.wait_for(door(env, gate), timeout=60)  # never a hang
    assert not result.reached and result.code == FAILS_CLOSED[path], (path, result)
    assert gate.in_flight == 0
    rows = env.target.sql(
        "select outcome, cost_usd::text from public.llm_calls where business_id = "
        f"'{result.business}' and outcome <> 'ok'"
    )
    assert rows and {r.split("|")[0] for r in rows} == {"spend_check_failed"}, rows
    assert "secret" not in caplog.text


def real_gate(
    engine: AsyncEngine, *, deadline: float = 3.0, cap: str = "5.00"
) -> PlatformSpendGate:
    return PlatformSpendGate(
        DatabasePlatformSpend(
            engine, per_business_ceiling_usd=Decimal(5), deadline_seconds=deadline
        ),
        cap_usd=Decimal(cap),
        window_seconds=WINDOW,
    )


async def refused_before_the_provider(gate: PlatformSpendGate) -> None:
    model = ScriptedLLM([scripted_reply()], platform=gate)
    with pytest.raises(SpendCheckFailed):
        await model.complete(
            LLMRequest(
                max_tokens=100,
                messages=(Message(role="user", content="שלום"),),
                purpose="test",
                prompt_version="v",
            )
        )
    assert model.requests == [] and gate.in_flight == 0


async def test_the_real_reader_on_a_database_that_cannot_be_reached_fails_closed(
    env: Env,
) -> None:
    dead = env.target.settings.model_copy(
        update={"database_url": SecretStr("postgresql://u:p@127.0.0.1:1/x")}
    )
    engine = create_engine(dead)
    try:
        await asyncio.wait_for(refused_before_the_provider(real_gate(engine)), 30)
    finally:
        await engine.dispose()


async def test_the_real_reader_when_the_definer_is_gone_fails_closed(env: Env) -> None:
    signature = "private.platform_llm_spend(int, numeric)"
    env.target.sql(f"alter function {signature} rename to platform_llm_spend_away")
    try:
        await refused_before_the_provider(real_gate(env.engine))
    finally:
        env.target.sql(
            "alter function private.platform_llm_spend_away(int, numeric) "
            "rename to platform_llm_spend"
        )
    gate = real_gate(env.engine)  # back: the same reader reads again
    assert await gate.reached() is False


async def test_a_read_that_never_answers_ends_at_the_deadline_setting_not_never(
    env: Env,
) -> None:
    """The table is locked, so the definer's sum waits. With the read deadline removed
    this hangs (the outer 20 s fails it); with it, the call is refused at the deadline
    given in the setting."""
    locked = asyncio.create_task(
        asyncio.to_thread(
            run_psql,
            env.target.database,
            "begin; lock table public.llm_calls in access exclusive mode; "
            "select pg_sleep(8); commit;",
        )
    )
    try:
        for _ in range(100):  # until the lock is held
            held = env.target.sql(
                "select count(*) from pg_locks l join pg_class c on c.oid = l.relation "
                "where c.relname = 'llm_calls' and l.mode = 'AccessExclusiveLock' "
                "and l.granted"
            )
            if held == ["1"]:
                break
            await asyncio.sleep(0.1)
        else:
            raise AssertionError("the lock was never taken")
        started = time.perf_counter()
        await asyncio.wait_for(
            refused_before_the_provider(real_gate(env.engine, deadline=0.5)), 20
        )
        assert time.perf_counter() - started < 6
    finally:
        await locked


# --- criterion 4: no budget lives in a process ---------------------------------------


async def test_two_ports_over_one_database_see_what_the_other_spent(
    env: Env,
) -> None:
    """A restart or the API and the worker: a fresh port holds nothing, and still
    refuses what the other port's rows (in `llm_calls`) have used up."""
    (business,) = seed(env.target, Seed(env.users[0].id, "B"))
    request = LLMRequest(
        max_tokens=200,
        messages=(Message(role="user", content="שלום"),),
        purpose="test",
        prompt_version="v",
    )
    cap = request_reservation_usd(HAIKU, request) * 2 + Decimal("0.0001")
    first = ScriptedLLM([scripted_reply()], platform=gate_over(env.engine, cap))
    user_scope = lambda: scope(env.sessions, env.users[0].id)  # noqa: E731
    one = first.with_sinks(persisting_sinks(user_scope))
    await one.complete(request.model_copy(update={"business_id": business}))
    spent = Decimal(
        env.target.sql("select coalesce(sum(cost_usd), 0) from public.llm_calls")[0]
    )
    assert spent > 0
    other = ScriptedLLM(
        [scripted_reply(), scripted_reply()], platform=gate_over(env.engine, cap)
    )
    # What the first port spent is the other's to see: seed up to just under the line.
    spend(
        env.target,
        business,
        cap - spent - request_reservation_usd(HAIKU, request) + Decimal("0.0000001"),
    )
    with pytest.raises(PlatformCapReached):
        await other.complete(request.model_copy(update={"business_id": business}))
    assert other.requests == []
    age_everything(env.target, 2000)  # everything leaves the 24-hour window
    await other.complete(request.model_copy(update={"business_id": business}))
    assert len(other.requests) == 1


# --- criterion 6: the WhatsApp line, once per roll -----------------------------------


async def test_at_the_platform_cap_a_chat_is_told_once_per_roll_then_nothing(
    env: Env,
) -> None:
    platform_spend(env, 3, "1.20")
    gate = gate_over(env.engine, "1.20")
    chat = Chat(env.target, env.users, env.engine, env.job_role)
    run = {
        "llm": backed(chat.model, gate),
        "platform_reached": gate.reached,
        "limits": dataclasses.replace(
            chat.deps().limits, contact_spend_share=Decimal(1)
        ),
    }
    line = texts.CAP_REACHED["he"]
    chat.inbound("שלום")
    await chat.run(**run)
    assert chat.asked() == 0 and chat.bodies() == [line]
    for _ in range(2):  # then nothing, text or voice note, with no model call
        chat.inbound("ושוב")
        await chat.run(**run)
        chat.inbound(None, kind="audio")
        await chat.run(**run)
    assert chat.asked() == 0 and chat.bodies() == [line]
    # A new roll (the line is older than the roll): she is told again, once.
    chat.table(
        "update public.conversation_events set created_at = created_at - "
        "interval '25 hours' where payload ->> 'code' = 'budget_exhausted'"
    )
    chat.inbound("בוקר טוב")
    await chat.run(**run)
    chat.inbound("שוב")
    await chat.run(**run)
    assert chat.bodies() == [line, line]


async def test_the_line_counts_as_told_by_one_rule_for_the_claim_and_the_send(
    env: Env,
) -> None:
    """Review M2: `cap_line_told` is the one definition both the claim (a voice note,
    the business's cap) and the send (a typed message) ask. An ending held back
    (`notify: false`) or whose line failed to send does not count as told; one that was
    sent does."""
    platform_spend(env, 3, "1.20")
    gate = gate_over(env.engine, "1.20")
    chat = Chat(env.target, env.users, env.engine, env.job_role)
    chat.inbound("שלום")
    await chat.run(llm=backed(chat.model, gate), platform_reached=gate.reached)
    assert chat.bodies() == [texts.CAP_REACHED["he"]]

    async def told(turn: int | None = None) -> bool:
        (conversation,) = chat.table(
            f"select id from public.conversations where business_id = '{chat.business}'"
        )
        async with chat.deps().side() as session:
            return await cap_line_told(
                session, chat.business, uuid.UUID(conversation), 86400, turn
            )

    assert await told() is True  # sent, not held back
    assert await told(turn=1) is False  # (turn 1 itself is not an earlier turn)
    assert await told(turn=2) is True
    ending = "payload ->> 'code' = 'budget_exhausted'"
    chat.table(
        "update public.conversation_events set payload = payload || "
        f"'{{\"notify\": false}}' where {ending}"
    )
    assert await told() is False and await told(turn=2) is False  # held back
    chat.table(
        "update public.conversation_events set payload = payload || "
        f"'{{\"notify\": true}}' where {ending}"
    )
    chat.table(
        "update public.channel_messages set delivery_status = 'failed', "
        "delivery_error_code = 'x' where direction = 'outbound'"
    )
    assert await told() is False and await told(turn=2) is False  # never reached her
    chat.table(
        "update public.channel_messages set delivery_status = 'unknown' "
        "where direction = 'outbound'"
    )
    assert await told() is True and await told(turn=2) is True  # maybe reached her
    # the same state seen by both consumers: a voice note and a typed message agree
    chat.table(
        "update public.channel_messages set delivery_status = 'failed', "
        "delivery_error_code = 'x' where direction = 'outbound'"
    )
    sent = len(chat.bodies())
    chat.inbound(None, kind="audio")
    await chat.run(llm=backed(chat.model, gate), platform_reached=gate.reached)
    assert len(chat.bodies()) == sent + 1  # her first line failed: she is told again


async def test_a_voice_note_is_the_first_thing_told_the_line_at_the_platform_cap(
    env: Env,
) -> None:
    """A message with no text asks no model, so the claim asks the gate: at the cap it
    gets the line (once), not the fixed "I read written messages only"; under the cap it
    gets that fixed line as before."""
    platform_spend(env, 3, "1.20")
    chat = Chat(env.target, env.users, env.engine, env.job_role)
    over = gate_over(env.engine, "1.20")
    chat.inbound(None, kind="audio")
    await chat.run(llm=backed(chat.model, over), platform_reached=over.reached)
    assert chat.bodies() == [texts.CAP_REACHED["he"]] and chat.asked() == 0
    age_everything(env.target, 2000)
    under = gate_over(env.engine, "1.20")
    chat.inbound(None, kind="audio")
    await chat.run(llm=backed(chat.model, under), platform_reached=under.reached)
    assert chat.bodies()[-1] == texts.NON_TEXT["he"]

    # A read that fails is "not reached": the fixed line, never a hang or an error.
    async def fails() -> bool:
        raise RuntimeError("down")

    chat.inbound(None, kind="audio")
    await chat.run(llm=backed(chat.model, under), platform_reached=fails)
    assert chat.bodies()[-1] == texts.NON_TEXT["he"]


# --- M1: the platform cap refuses the call that opens a turn, never a later one ---


class OpensUnderThenAtTheCap:
    """The platform's sum as a reader: low for the first read, at the cap after it. A
    turn that is checked twice would meet the cap on its second call."""

    def __init__(self, cap: Decimal) -> None:
        self.cap, self.reads = cap, 0

    async def spent(self, window_seconds: int) -> Decimal:
        self.reads += 1
        return Decimal(0) if self.reads == 1 else self.cap


async def test_a_turn_that_booked_is_not_cut_off_by_the_platform_cap_on_its_next_call(
    env: Env,
) -> None:
    chat = Chat(env.target, env.users, env.engine, env.job_role)
    await read_back_and_yes(chat)  # (a read-back turn under no cap)
    reader = OpensUnderThenAtTheCap(Decimal("1.00"))
    gate = PlatformSpendGate(reader, cap_usd=Decimal("1.00"), window_seconds=WINDOW)
    chat.model.queue += [
        asking(booking("050-9999999")),  # the first call: the booking tool runs
        said("התור נקבע: שלישי 1.6 בשעה 10:00.", outcome="booked"),  # the second
    ]
    sent = len(chat.bodies())
    await chat.run(llm=backed(chat.model, gate), platform_reached=gate.reached)
    assert reader.reads == 1  # only the call that opened the turn was checked
    assert chat.asked() >= 3  # the read-back, the booking call and the answer
    assert chat.number("select count(*) from public.bookings") == 1
    new = chat.bodies()[sent:]
    assert len(new) == 1 and new[0].startswith("התור נקבע")
    assert texts.CAP_REACHED["he"] not in chat.bodies()
    assert gate.in_flight == 0


@pytest.mark.parametrize("path", ["setup_v1", "setup_v2"])
async def test_a_setup_turn_is_checked_once_on_its_extraction_not_on_its_reply(
    env: Env, path: str
) -> None:
    """The reply comes after the answer is recorded: it is a later call of the turn."""
    reader = OpensUnderThenAtTheCap(Decimal("1.00"))
    gate = PlatformSpendGate(reader, cap_usd=Decimal("1.00"), window_seconds=WINDOW)
    result = await PATHS[path][0](env, gate)
    assert result.reached and result.code is None, (path, result)
    assert reader.reads == 1 and gate.in_flight == 0


# --- criterion 7: two ports at once -------------------------------------------------


class Slow:
    """A backend that answers after a pause and bills what the request reserved."""

    provider = "slow"

    def __init__(self, request: LLMRequest, pause: float) -> None:
        from aibos_api.modules.llm.port import Capabilities, Usage

        self.capabilities = Capabilities(
            structured_output=True, tools=True, cache_hints=True, streaming=False
        )
        self.usage = Usage(input_tokens=0, output_tokens=request.max_tokens)
        self.pause = pause
        self.sent = 0

    async def send(self, request: LLMRequest, model: str) -> Any:
        self.sent += 1
        await asyncio.sleep(self.pause)
        return scripted_reply(text="ok", usage=self.usage)


async def test_two_ports_at_once_pass_the_cap_by_at_most_what_the_other_had_in_flight(
    env: Env,
) -> None:
    (business,) = seed(env.target, Seed(env.users[0].id, "C"))
    request = LLMRequest(
        max_tokens=1000,
        messages=(Message(role="user", content="שלום"),),
        purpose="test",
        prompt_version="v",
        business_id=business,
    )
    reserved = request_reservation_usd(HAIKU, request)
    room = 8  # reservations a port can hold at once under this cap
    cap = reserved * room
    user_scope = lambda: scope(env.sessions, env.users[0].id)  # noqa: E731
    from aibos_api.modules.llm.runner import CallRunner

    def port(backend: Slow) -> CallRunner:
        return CallRunner(
            backend,
            default_model=HAIKU,
            platform=gate_over(env.engine, cap),
            sinks=persisting_sinks(user_scope),
        )

    api, worker = Slow(request, 0.3), Slow(request, 0.3)
    one, two = port(api), port(worker)
    each = 10
    results = await asyncio.gather(
        *[one.complete(request) for _ in range(each)],
        *[two.complete(request) for _ in range(each)],
        return_exceptions=True,
    )
    granted = [r for r in results if not isinstance(r, BaseException)]
    refused = [r for r in results if isinstance(r, PlatformCapReached)]
    assert len(granted) + len(refused) == 2 * each
    assert granted and refused  # both happened: the cap is real and not too tight
    total = Decimal(
        env.target.sql("select coalesce(sum(cost_usd), 0) from public.llm_calls")[0]
    )
    # What one port could not see: the other's calls in flight when it read, at most
    # the 8 reservations its own cap lets it hold (not `each`: that would allow 18).
    assert total <= cap + room * reserved
    # After both settle, the database says the truth: the next call is refused exactly
    # when what was spent plus its own reservation passes the cap.
    gate = gate_over(env.engine, cap)
    last = ScriptedLLM([scripted_reply()], platform=gate)
    if total + reserved > cap:
        with pytest.raises(PlatformCapReached):
            await last.complete(request)
    else:
        await last.complete(request)

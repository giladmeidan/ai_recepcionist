"""The setup interview's recorded conversation, replayed through the real adapter, and
the one session that records it (T203 step 3, criterion 10).

ONE CONVERSATION, four turns of two calls each (eight real calls on Haiku, cap
`MAX_RECORDED_CALLS`), recorded once into `cassettes/interview/interview_first.json`:

    1. no website and no price list (a none; `has_sources` is the sources step's, false)
    2. the city and the phone (one location, said)
    3. two prices and the week, Saturday closed (services and one change of six days)
    -  the owner moves on to the policies chapter ("ממשיכים", T224)
    4. "אין מקדמה" (a deposit policy, never a none)

A fresh salon with an empty Brain on a throwaway database; the owner's scope; the real
`run_turn` with the real Claude adapter over a replay transport, the question streamed
to a sink as the route does. So each request (the two prompts, the Brain as the turns
before left it, the output schema) must be byte for byte what the recording saw; ids
never reach a prompt, so a replay on a new database sends the same bytes.

IF A CHECK FAILS AFTER THE CALLS, THE CASSETTE STAYS (`RecordTransport` writes it after
every answer): fix the check, empty `PENDING_RECORDING`, and the replay runs the checks
from the file with no key and no network.

REPLAY runs in `make integration` and fails on a request nobody recorded. UNTIL THE
RECORDING EXISTS it skips by name (`PENDING_RECORDING`); a cassette that exists while it
is marked pending FAILS, and one that is absent without the mark FAILS.
`test_the_harness_records_and_replays_the_same_requests` shows the harness works with
hand-built answers (no key).

RECORDING: `make record-interview` (`LLM_RECORD=1`, `LLM_RUN_BUDGET_USD=0.25`, this test
named). One attempt: it refuses when the cassette exists, when the budget is above
`RECORD_BUDGET_USD`, or when the model is not Haiku; it never retries. It reads the key
the way the adapter does (the root `.env`); nothing here prints it.
"""

import json
import os
import uuid
from collections.abc import AsyncIterator, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.modules.llm import (
    Budget,
    LLMSettings,
    SinkBinder,
    build_claude_port,
    load_llm_settings,
)
from aibos_api.modules.llm.recording import RecordTransport, ReplayTransport
from aibos_api.modules.onboarding.chapters import Chapter
from aibos_api.modules.onboarding.events import InterviewRecorded
from aibos_api.modules.onboarding.interview import run_turn
from aibos_api.modules.onboarding.messages import InterviewTurn
from aibos_api.modules.onboarding.said import claims_a_record
from aibos_api.modules.onboarding.sessions import (
    ChapterMove,
    SourcesAnswer,
    choose_sources,
    move_chapter,
    start_session,
)
from pydantic import SecretStr

from tests.integration.test_brain import scope
from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, throwaway
from tests.support.sse import streamed
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t203c_"
MODEL = "claude-haiku-5-5"
CASSETTES = Path(__file__).resolve().parent / "cassettes" / "interview"
RECORD_TEST = "test_record_interview_cassettes"
RECORD_BUDGET_USD = Decimal("0.25")
MAX_RECORDED_CALLS = 10  # eight expected
FIRST = "interview_first"
CASSETTE_NAMES = (FIRST,)
TURNS: dict[str, tuple[str, ...]] = {
    FIRST: (
        "היי! אין לנו אתר ואין מחירון, הכל בעל פה",
        "אנחנו בחיפה, הטלפון של הסלון 04-0000000",
        "תספורת נשים 120 ש״ח, פן החל מ-90. פתוחים א׳–ה׳ 9–19, ו׳ 9–13, בשבת סגור",
        "אין מקדמה",
    )
}
# The cassettes that are not recorded yet. Whoever records them empties it in the same
# change. T223 re-recorded the interview (sources first, `interview-ask-v7`,
# `interview-extract-v6`): 8 real Haiku calls, $0.0019, 2026-12-09. T224 changed the
# candidates the question is asked from (the session's chapter, and the script moves to
# `policies` before "אין מקדמה"): the cassette is deleted and pending until it is
# recorded again (`make record-interview`, the orchestrator's go). T225 changed both
# requests again (`interview-ask-v8`, `Asked.panel`, panel notes on the candidate
# lines): deleted and pending until the orchestrator records it after the fix pass.
# Recorded again (`make record-interview`) after the T225 fix pass: 8 real Haiku calls,
# $0.0022, 2026-12-10.
# T364 changed the extraction (`interview-extract-v10`: `dates` and `extras`): recorded
# again on the owner's Mac, 8 real Haiku calls, $0.0016, 2027-01-01.
PENDING_RECORDING: frozenset[str] = frozenset()
TEST_KEY = SecretStr("sk-ant-test-not-a-real-key")
TEST_BASE_URL = "https://configured.example"


def cassette(name: str) -> Path:
    return CASSETTES / f"{name}.json"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


class Heard:
    def __init__(self) -> None:
        self.texts: list[str] = []
        self.counts: list[InterviewRecorded] = []
        self.order: list[str] = []

    async def partial(self, text: str) -> None:
        self.texts.append(text)
        self.order.append("partial")

    async def recorded(self, counts: InterviewRecorded) -> None:
        self.counts.append(counts)
        self.order.append("recorded")


class Salon:
    """A new salon, empty, for one owner."""

    def __init__(self, target: Target, sessions: SessionFactory, users: AuthUsers):
        self.target = target
        self.user = users[0].id
        (self.business,) = seed(target, Seed(self.user, "סלון בדיקה"))
        self.scope = lambda: scope(sessions, self.user)
        self.sessions = sessions
        self.heard: list[Heard] = []

    async def play(self, name: str, port: SinkBinder) -> list[InterviewTurn]:
        # T223: the setup starts on the sources step; the owner answers it ("אין לי,
        # נמשיך") and the interview begins in discovery.
        async with scope(self.sessions, self.user) as session:
            await start_session(session, self.business)
            await choose_sources(
                session, self.business, SourcesAnswer(has_sources=False)
            )
        turns = []
        for position, text in enumerate(TURNS[name]):
            if position == len(TURNS[name]) - 1:
                # The deposit is the policies chapter's: the owner moves on to it.
                async with scope(self.sessions, self.user) as session:
                    await move_chapter(
                        session,
                        self.business,
                        ChapterMove(
                            from_chapter=Chapter.BUSINESS, to_chapter=Chapter.POLICIES
                        ),
                    )
            heard = Heard()
            self.heard.append(heard)
            turns.append(
                await run_turn(
                    self.scope,
                    port,
                    self.business,
                    uuid.uuid4(),
                    text,
                    sink=heard,
                    cap=None,
                )
            )
        return turns

    def rows(self, sql: str) -> list[str]:
        return self.target.sql(sql.replace(":b", f"'{self.business}'"))


@pytest.fixture
async def salon(throwaway: Target, auth_users: AuthUsers) -> AsyncIterator[Salon]:
    engine = create_engine(throwaway.settings)
    try:
        yield Salon(throwaway, create_session_factory(engine), auth_users)
    finally:
        await engine.dispose()


def replay_port(transport: httpx2.AsyncBaseTransport) -> SinkBinder:
    return build_claude_port(
        LLMSettings(anthropic_api_key=TEST_KEY),
        base_url=TEST_BASE_URL,
        transport=transport,
    )


# --- what the conversation must show (replayed and just recorded) -------------------


def check_first(salon: Salon, turns: list[InterviewTurn]) -> None:
    """Every turn replied with one question and no claim of a record; what each answer
    said is in the rows, as the owner's, with the owner's words."""
    assert [t.state for t in turns] == ["replied"] * 4, [t.failure_code for t in turns]
    for turn, heard in zip(turns, salon.heard[-4:], strict=True):
        assert turn.fallback is None, turn.fallback  # the question was shown
        assert turn.reply is not None and not claims_a_record(turn.reply), turn.reply
        assert heard.texts and heard.texts[-1] == turn.reply
        # T224: told once, first, with the ending's own count of Brain rows.
        assert heard.order[0] == "recorded" and heard.order.count("recorded") == 1
        assert heard.counts[0].changes == len(turn.changes)
    nothing, place, prices, deposit = turns
    assert salon.rows(
        "select kind || '.' || field from public.brain_nones where business_id = :b"
    ) == ["location.website"]
    assert salon.rows(
        "select has_sources from public.onboarding_sessions where business_id = :b"
    ) == ["f"]  # the sources step's answer; the turns never write it
    assert nothing.changes == []
    assert salon.rows(
        "select city || '|' || phone || '|' || source from public.business_locations "
        "where business_id = :b"
    ) == ["חיפה|04-0000000|owner"]
    assert salon.rows(
        "select name || '|' || price_kind || '|' || price_amount from public.services "
        "where business_id = :b order by name"
    ) == ["פן|from|90.00", "תספורת נשים|fixed|120.00"]
    assert salon.rows(
        "select weekday || ':' || is_closed || ':' || coalesce(opens_at::text, '') "
        "|| '-' || coalesce(closes_at::text, '') from public.business_hours "
        "where business_id = :b order by weekday"
    ) == [
        *[f"{d}:false:09:00:00-19:00:00" for d in range(5)],
        "5:false:09:00:00-13:00:00",
        "6:true:-",
    ]
    assert len({c.change_id for c in prices.changes if c.kind == "hours"}) == 1
    assert salon.rows("select topic from public.policies where business_id = :b") == [
        "deposit"
    ]
    assert deposit.nones == [] and place.suggestions == 0
    sources = salon.rows(
        "select distinct source from public.proposals where business_id = :b"
    )
    assert sources == ["owner"], sources


async def check(salon: Salon, name: str, turns: list[InterviewTurn]) -> None:
    check_first(salon, turns)


def check_recorded_panel(turns: list[InterviewTurn]) -> None:
    """T225: the recorded script asks about a policy with a detail (cancellation), so a
    model that never writes a panel there is a finding the replay must not hide. Not in
    `check_first`: the hand-built answers of the harness test carry no panel."""
    assert any(t.panel is not None for t in turns), "no recorded reply carries a panel"


# --- the pending marker ---------------------------------------------------------------


def test_the_pending_marker_matches_the_files() -> None:
    for name in CASSETTE_NAMES:
        assert cassette(name).exists() != (name in PENDING_RECORDING), (
            f"{name}: pending={name in PENDING_RECORDING}, "
            f"file exists={cassette(name).exists()}; whoever records the cassettes "
            "empties PENDING_RECORDING in the same change"
        )


# --- replay ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", CASSETTE_NAMES)
async def test_replay_the_recorded_interview_through_the_real_adapter(
    name: str, salon: Salon
) -> None:
    if name in PENDING_RECORDING:
        pytest.skip(
            f"the cassette {name}.json is not recorded yet (T203 step 3: "
            "`make record-interview`); marked in PENDING_RECORDING"
        )
    transport = ReplayTransport(cassette(name))
    turns = await salon.play(name, replay_port(transport))
    await check(salon, name, turns)
    check_recorded_panel(turns)
    assert transport.requests_seen == len(transport._entries)
    assert len(transport._used) == len(transport._entries)


# --- the harness, with hand-built answers (no key, no recording) ----------------------


def whole(data: dict[str, Any]) -> httpx2.Response:
    """A non-streamed Messages response whose text is `data` as JSON."""
    body = {
        "id": "msg_01HandBuilt",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {
            "input_tokens": 3000,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "output_tokens": 200,
        },
    }
    return httpx2.Response(
        200,
        content=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"content-type": "application/json", "request-id": "req_01Hand"},
    )


def fact(kind: str, quote: str, **fields: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "fields": [{"name": k, "value": v} for k, v in fields.items()],
        "quote": quote,
        "hedged": False,
    }


def question(asks: str, text: str) -> httpx2.Response:
    body = {"asks": asks, "text": text, "panel": None}
    return streamed(json.dumps(body, ensure_ascii=False))


def hand_built_answers() -> list[httpx2.Response]:
    """Answers shaped as the model's would be, in the order of the turns. Not
    recordings: the real `check_first` runs on what they produce."""
    nothing: dict[str, Any] = {
        "facts": [],
        "nones": [],
        "dates": [],
        "extras": [],
    }
    days = [
        fact("hours", "א׳–ה׳ 9–19", weekday=d, opens_at="09:00", closes_at="19:00")
        for d in ("sunday", "monday", "tuesday", "wednesday", "thursday")
    ]
    return [
        whole(
            {
                **nothing,
                "nones": [
                    {
                        "kind": "location",
                        "field": "website",
                        "entry_name": None,
                        "quote": "אין לנו אתר",
                        "hedged": False,
                    }
                ],
            }
        ),
        question("location.city", "תודה! באיזו עיר נמצא הסלון?"),
        whole(
            {
                **nothing,
                "facts": [
                    fact(
                        "location",
                        "אנחנו בחיפה, הטלפון של הסלון 04-0000000",
                        city="חיפה",
                        phone="04-0000000",
                    )
                ],
            }
        ),
        # A candidate after a location answer (its group first): a pick outside the
        # candidates falls back (`off_list`), and the check wants every question shown.
        question("location.street", "באיזה רחוב נמצא הסלון?"),
        whole(
            {
                **nothing,
                "facts": [
                    fact(
                        "service",
                        "תספורת נשים 120 ש״ח",
                        name="תספורת נשים",
                        price_kind="fixed",
                        price_amount="120",
                    ),
                    fact(
                        "service",
                        "פן החל מ-90",
                        name="פן",
                        price_kind="from",
                        price_amount="90",
                    ),
                    *days,
                    fact(
                        "hours",
                        "ו׳ 9–13",
                        weekday="friday",
                        opens_at="09:00",
                        closes_at="13:00",
                    ),
                    fact("hours", "בשבת סגור", weekday="saturday", is_closed="true"),
                ],
            }
        ),
        question("location.email", "מה כתובת האימייל של הסלון?"),
        whole(
            {
                **nothing,
                "facts": [
                    fact("policy", "אין מקדמה", topic="deposit", statement="אין מקדמה")
                ],
            }
        ),
        question("policies.no_show", "ומה קורה כשמישהו לא מגיע לתור?"),
    ]


async def test_the_harness_records_and_replays_the_same_requests(
    salon: Salon, tmp_path: Path
) -> None:
    served = iter(hand_built_answers())
    recorded_to = tmp_path / f"{FIRST}.json"
    transport = RecordTransport(
        recorded_to, httpx2.MockTransport(lambda request: next(served))
    )
    turns = await salon.play(FIRST, replay_port(transport))
    await check(salon, FIRST, turns)
    assert next(served, None) is None  # eight calls, no more and no fewer
    stored = recorded_to.read_text(encoding="utf-8")
    assert '"stream": true' in stored and '"json_schema"' in stored
    # Again on a new salon, from the file alone: the same requests, the same checks.
    salon.target.sql(f"delete from public.businesses where id = '{salon.business}'")
    (salon.business,) = seed(salon.target, Seed(salon.user, "סלון בדיקה"))
    replaying = ReplayTransport(recorded_to)
    again = await salon.play(FIRST, replay_port(replaying))
    assert len(replaying._used) == len(replaying._entries) == 8
    assert [t.reply for t in again] == [t.reply for t in turns]
    await check(salon, FIRST, again)


# --- recording (opt-in: `make record-interview`) -------------------------------------


def recording_requested(config: pytest.Config) -> bool:
    """`LLM_RECORD=1` AND this test named on the command line: a variable left in a
    shell must never make `make integration` record."""
    keyword = str(config.getoption("keyword", "") or "")
    named = RECORD_TEST in keyword or any(RECORD_TEST in arg for arg in config.args)
    return os.environ.get("LLM_RECORD") == "1" and named


async def test_record_interview_cassettes(
    request: pytest.FixtureRequest, salon: Salon
) -> None:
    """Records the conversation, once: real calls, Haiku only, under the cap."""
    if not recording_requested(request.config):
        pytest.skip("opt-in: `make record-interview` makes the real calls")
    settings = load_llm_settings()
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
    played: dict[str, list[InterviewTurn]] = {}
    calls = 0
    for name in CASSETTE_NAMES:
        transport = RecordTransport(cassette(name), httpx2.AsyncHTTPTransport())
        port = build_claude_port(
            settings, transport=transport, budget=budget, max_retries=0
        )
        played[name] = await salon.play(name, port)
        calls += transport.requests_seen
        assert calls <= MAX_RECORDED_CALLS
    print(f"INTERVIEW RECORDING: {calls} real calls, total cost ${budget.spent}")
    assert budget.spent < RECORD_BUDGET_USD
    for name in CASSETTE_NAMES:
        await check(salon, name, played[name])


class _NoCall(httpx2.AsyncBaseTransport):
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("a refused recording made a call")


async def test_the_recording_refuses_a_high_budget_and_an_existing_cassette(
    request: pytest.FixtureRequest,
    salon: Salon,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import sys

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
        await test_record_interview_cassettes(request, salon)
    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("0.25"))
    (tmp_path / f"{FIRST}.json").write_text("{}", encoding="utf-8")
    with pytest.raises(pytest.fail.Exception, match="exist"):
        await test_record_interview_cassettes(request, salon)
    assert salon.rows(
        "select count(*) from public.onboarding_messages where business_id = :b"
    ) == ["0"]

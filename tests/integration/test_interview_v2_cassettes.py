"""The v2 setup agent's recorded conversation, replayed through the real adapter, and
the one session that records it (T233 step 9, criterion 19; design 11.5).

ONE CONVERSATION, seven turns (thirteen real calls on Haiku, plus one per reply a
guard refused: the committed file holds 13, none refused; cap
`MAX_RECORDED_CALLS`: six turns of two calls and the bare yes of turn 7 of one, since
a yes makes no extract call), recorded once into
`cassettes/interview/interview_v2_first.json` (v1's `interview_first.json` stays
as it is):

    1. the city, the phone, a price and an add-on without a price
    2. "החלקה נראה לי 500, אבל אני צריכה לבדוק עם שרון": a hedge, nothing recorded
    3. "בדקתי עם שרון, זה 550 סופי": the price the owner was unsure of two turns ago
       lands on the right service (the window is context, never evidence)
    4. "את המייל אני לא רוצה לתת, תדלגו" (T234): a decline, kept on the session
       (`passed`), nothing written to the Brain, the email is not asked again
    5. "תודה": nothing is written
    6. "ותספורת גברים אותו דבר כמו נשים, פחות 50" (T235): the price is arithmetic, so
       it is a suggestion, never a fact; the reply MAY offer it in code's line
    7. "כן": if the newest reply is an offer, exactly that suggestion is approved
       (code's sentence "אושר: ...", a row with its source, the audit event); if the
       model did not offer, the yes approves nothing and the reply says so

A fresh salon with an empty Brain on a throwaway database; the owner's scope; the real
`run_turn_v2` with the real Claude adapter over a replay transport, the reply streamed
to a sink as the route does. Each request (the two prompts, the Brain, the window and
the open items as the turns before left them, the output schema) must be byte for byte
what the recording saw; ids never reach a prompt, so a replay on a new database sends
the same bytes.

WHAT THE CHECK PINS is what code decides, not the model's wording: the hedge writes
nothing, the later price is the owner's row on the service of turn 1, the decline
leaves `location.email` in `passed` and writes no Brain row and no none, "תודה" writes
nothing, every stored reply passes the always-check of the v2 evals (graded from the
rows read after the turns, never from what the reply says it recorded), and each turn
left its `llm_calls` rows under `interview-extract-v9` and `interview-reply-v7` (two a
turn; one on the yes). Whether the model offered on turn 6 is its choice, so the check
pins what code did with the yes in either case, and the test reports which case the
recording holds.

IF A CHECK FAILS AFTER THE CALLS, THE CASSETTE STAYS (`RecordTransport` writes it after
every answer): fix the check, empty `PENDING_RECORDING`, and the replay runs the checks
from the file with no key and no network.

REPLAY runs in `make integration` and fails on a request nobody recorded. UNTIL THE
RECORDING EXISTS it skips by name (`PENDING_RECORDING`); a cassette that exists while it
is marked pending FAILS, and one that is absent without the mark FAILS.
`test_the_harness_records_and_replays_the_same_requests` shows the harness works with
hand-built answers (no key).

RECORDING: `make record-interview-v2` (`LLM_RECORD=1`, `LLM_RUN_BUDGET_USD=0.25`, this
test named). One attempt: it refuses when the cassette exists, when the budget is above
`RECORD_BUDGET_USD`, or when the model is not Haiku; it never retries. It reads the key
the way the adapter does (the root `.env`); nothing here prints it.
"""

import json
import os
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from aibos_api.core.db import SessionFactory, create_engine, create_session_factory
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.llm import (
    Budget,
    LLMSettings,
    SinkBinder,
    build_claude_port,
    load_llm_settings,
)
from aibos_api.modules.llm.recording import RecordTransport, ReplayTransport
from aibos_api.modules.onboarding.agent import run_turn_v2
from aibos_api.modules.onboarding.messages import InterviewTurn
from aibos_api.modules.onboarding.sessions import (
    SourcesAnswer,
    choose_sources,
    get_session,
    start_session,
)
from pydantic import SecretStr

from tests.integration.test_brain import scope
from tests.integration.test_businesses import AuthUsers, Seed, Target, seed, throwaway
from tests.integration.test_evals import interview_evals
from tests.integration.test_interview_cassettes import (
    Heard,
    fact,
    replay_port,
    whole,
)
from tests.support.sse import streamed
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

IE: Any = interview_evals
DB_PREFIX = "t233c_"
MODEL = "claude-haiku-5-5"
CASSETTES = Path(__file__).resolve().parent / "cassettes" / "interview"
RECORD_TEST = "test_record_interview_v2_cassette"
RECORD_BUDGET_USD = Decimal("0.25")
MAX_RECORDED_CALLS = 15  # thirteen expected, plus a retried reply each
FIRST = "interview_v2_first"
CASSETTE_NAMES = (FIRST,)
TURNS: dict[str, tuple[str, ...]] = {
    FIRST: (
        "אנחנו בחיפה, הטלפון של הסלון 04-0000000. תספורת נשים 120 ש״ח, ויש גם החלקה",
        "החלקה נראה לי 500, אבל אני צריכה לבדוק עם שרון",
        "בדקתי עם שרון, זה 550 סופי",
        "את המייל אני לא רוצה לתת, תדלגו",
        "תודה",
        "ותספורת גברים אותו דבר כמו נשים, פחות 50",
        "כן",
    )
}
# The cassettes that are not recorded yet. Whoever records them empties it in the same
# change. T234 step 2 bumped both prompts (extract v8, reply v2), so T233's recording no
# longer matches a request and was removed; step 5 added the decline turn and recorded
# it again (`make record-interview-v2`, the orchestrator's go). T235 step 2 bumped the
# reply to v4 (the offer rule, `confirms`), so that recording no longer matches a
# request and was removed; step 7 records it again (with the offer and the yes) and
# empties this.
PENDING_RECORDING: frozenset[str] = frozenset()
TEST_KEY = SecretStr("sk-ant-test-not-a-real-key")
TWO_CALLS = ["interview-extract-v9", "interview-reply-v7"]
# The replies a guard refused that the recording holds (asked once more): what the
# model did in that one recording, pinned so the replay is exact.
RETRIES = {FIRST: 0}  # T236: extract-v9 recording: none (13 calls)


def cassette(name: str) -> Path:
    return CASSETTES / f"{name}.json"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


class Salon:
    """A new salon, empty, for one owner."""

    def __init__(self, target: Target, sessions: SessionFactory, users: AuthUsers):
        self.target = target
        self.user = users[0].id
        (self.business,) = seed(target, Seed(self.user, "סלון בדיקה"))
        self.scope: Callable[[], Any] = lambda: scope(sessions, self.user)
        self.sessions = sessions
        self.heard: list[Heard] = []
        # What each turn set aside, rebuilt from the session read after it (the always-
        # check grades "דילגתי" against these rows, never against the reply's own list).
        self.aside: list[tuple[Any, ...]] = []

    async def play(self, name: str, port: SinkBinder) -> list[InterviewTurn]:
        # The setup starts on the sources step; the owner answers it ("אין לי, נמשיך")
        # and the interview begins in discovery.
        async with scope(self.sessions, self.user) as session:
            await start_session(session, self.business)
            await choose_sources(
                session, self.business, SourcesAnswer(has_sources=False)
            )
        turns: list[InterviewTurn] = []
        lists: tuple[tuple[str, ...], tuple[str, ...]] = ((), ())
        for text in TURNS[name]:
            heard = Heard()
            self.heard.append(heard)
            turns.append(
                await run_turn_v2(
                    self.scope,
                    port,
                    salon_catalog(),
                    self.business,
                    uuid.uuid4(),
                    text,
                    sink=heard,
                    after_turn=turns[-1].turn if turns else None,
                    cap=None,
                )
            )
            async with self.scope() as session:
                setup = await get_session(session, self.business)
            now = (tuple(setup.skipped), tuple(setup.passed))
            self.aside.append(IE.aside_of(lists, now, [], text, salon_catalog()))
            lists = now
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


# --- what the conversation must show (replayed and just recorded) -------------------


async def check_first(
    salon: Salon, turns: list[InterviewTurn], retries: int | None
) -> None:
    """What code decided, whatever the model's words were."""
    assert [t.state for t in turns] == ["replied"] * 7, [t.failure_code for t in turns]
    for turn, heard in zip(turns, salon.heard[-7:], strict=True):
        assert turn.fallback is None, turn.fallback  # the reply was shown whole
        assert turn.reply is not None and turn.reply.strip()
        assert heard.texts and turn.reply.startswith(heard.texts[0][:20])
        # Told once, first, with the ending's own count of Brain rows.
        assert heard.order[0] == "recorded" and heard.order.count("recorded") == 1
        assert heard.counts[0].changes == len(turn.changes)
    _, hedge, resolved, declined, thanks, computed, yes = turns
    # The turn that hedged recorded and suggested nothing: the window is not evidence.
    assert hedge.changes == [] and hedge.suggestions == 0 and hedge.nones == []
    # The price said two turns later is the owner's, on the service of turn 1.
    assert salon.rows(
        "select price_amount::text from public.services where business_id = :b "
        "and name = 'החלקה'"
    ) == ["550.00"]
    assert salon.rows(
        "select price_amount::text from public.services where business_id = :b "
        "and name = 'תספורת נשים'"
    ) == ["120.00"]
    # the model's spelling of the city is its own ("חיפה", or "Haifa" in one recording)
    assert salon.rows(
        "select city || '|' || phone || '|' || source from public.business_locations "
        "where business_id = :b"
    ) in (["חיפה|04-0000000|owner"], ["Haifa|04-0000000|owner"])
    assert any(c.kind == "service" for c in resolved.changes)
    # The decline is kept on the session: passed, never put off, and it wrote no Brain
    # row, no none and no suggestion ("I will not give it" is not "there is none").
    assert declined.changes == [] and declined.nones == [] and declined.suggestions == 0
    assert salon.rows(
        "select array_to_string(passed, ',') || '|' || array_to_string(skipped, ',') "
        "from public.onboarding_sessions where business_id = :b"
    ) == ["location.email|"]
    assert salon.rows(
        "select count(*)::text from public.brain_nones where business_id = :b"
    ) == ["0"]
    assert len(salon.aside[-7:][3]) == 1 and not any(
        salon.aside[-7:][i] for i in (0, 1, 2, 4, 5, 6)
    )
    # "תודה" wrote nothing at all.
    assert thanks.changes == [] and thanks.nones == [] and thanks.suggestions == 0
    # turn 6's price is arithmetic: a suggestion of the interview, never an owner's row
    assert salon.rows(
        "select distinct source from public.proposals where business_id = :b order by 1"
    ) in (["owner"], ["interview", "owner"])
    await check_the_yes(salon, turns, computed, yes)
    # Every stored reply is true by the rows, never by its own list of what it recorded.
    async with salon.scope() as session:
        v2_rows = await IE.read_v2_rows(session, salon.business, turns)
        confirmed = await IE.read_confirmed(session, salon.business)
    after = IE.After(
        turns,
        frozenset(),
        "discovery",
        False,
        0,
        (),
        *v2_rows,
        aside=tuple(salon.aside[-7:]),
        confirmed=confirmed,
    )
    assert IE.always_check_v2(after) == []
    # An extract and a reply a turn, under the v2 versions; the yes makes no extract
    # call; a reply a guard refused is asked once more (T235), so the replies may be
    # more than the turns and the file says how many (`RETRIES`).
    versions = salon.rows(
        "select prompt_version from public.llm_calls where business_id = :b "
        "order by created_at, id"
    )
    assert versions.count(TWO_CALLS[0]) == 6
    if retries is None:  # just recorded: whatever the model did; RETRIES pins it
        assert 7 <= versions.count(TWO_CALLS[1]) <= 7 + 2, versions
        retried = versions.count(TWO_CALLS[1]) - 7
        print(f"INTERVIEW V2 RECORDING: replies retried {retried}")
    else:
        assert versions.count(TWO_CALLS[1]) == 7 + retries, versions
    assert set(versions) == set(TWO_CALLS) and versions[-1] == TWO_CALLS[1]


async def check_the_yes(
    salon: Salon,
    turns: list[InterviewTurn],
    computed: InterviewTurn,
    yes: InterviewTurn,
) -> None:
    """Code decided the yes, whatever the model did on turn 6: with the offer made,
    the yes approves exactly that suggestion (nothing else); with none, nothing."""
    words = salon_catalog().confirm
    assert words is not None
    offered = (computed.reply or "").rstrip().endswith(words.ask)
    events = salon.rows(
        "select count(*)::text from public.audit_events where business_id = :b "
        "and action = 'onboarding.confirmed'"
    )
    men = salon.rows(
        "select price_amount::text from public.services where business_id = :b "
        "and name = 'תספורת גברים'"
    )
    assert yes.changes == [] and yes.nones == []  # an approval is no owner's change
    if offered:
        assert (yes.reply or "").startswith(words.approved.split("{}")[0])
        assert events == ["1"] and men == ["70.00"], (events, men)
        assert salon.rows(
            "select source from public.services where business_id = :b "
            "and name = 'תספורת גברים'"
        ) == ["interview"]
    else:
        # nothing was offered, so the yes is a bare yes with nothing asked: it approves
        # nothing, writes nothing and the reply claims nothing
        assert not (yes.reply or "").startswith(words.approved.split("{}")[0])
        assert events == ["0"] and men == []


async def check(
    salon: Salon, name: str, turns: list[InterviewTurn], retries: int | None
) -> None:
    await check_first(salon, turns, retries)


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
async def test_replay_the_recorded_v2_interview_through_the_real_adapter(
    name: str, salon: Salon
) -> None:
    if name in PENDING_RECORDING:
        pytest.skip(
            f"the cassette {name}.json is not recorded yet (T233 step 9: "
            "`make record-interview-v2`); marked in PENDING_RECORDING"
        )
    transport = ReplayTransport(cassette(name))
    turns = await salon.play(name, replay_port(transport))
    await check(salon, name, turns, RETRIES[name])
    assert transport.requests_seen == len(transport._entries)
    assert len(transport._used) == len(transport._entries)


# --- the harness, with hand-built answers (no key, no recording) ----------------------


def reply(asks: str, text: str, confirms: str | None = None) -> httpx2.Response:
    body: dict[str, Any] = {
        "asks": asks,
        "acknowledges": [],
        "confirms": confirms,
        "panel": None,
        "text": text,
    }
    return streamed(json.dumps(body, ensure_ascii=False))


def hand_built_answers() -> list[httpx2.Response]:
    """Answers shaped as the model's would be, in the order of the turns. Not
    recordings: the real `check_first` runs on what they produce."""
    nothing: dict[str, Any] = {
        "facts": [],
        "nones": [],
        "set_aside": [],
        "like_days": [],
    }
    hedged: dict[str, Any] = fact(
        "service",
        "החלקה נראה לי 500",
        name="החלקה",
        price_kind="fixed",
        price_amount="500",
    )
    hedged["hedged"] = True
    return [
        whole(
            {
                **nothing,
                "facts": [
                    fact(
                        "location",
                        "אנחנו בחיפה, הטלפון של הסלון 04-0000000",
                        city="חיפה",
                        phone="04-0000000",
                    ),
                    fact(
                        "service",
                        "תספורת נשים 120 ש״ח",
                        name="תספורת נשים",
                        price_kind="fixed",
                        price_amount="120",
                    ),
                    fact("service", "ויש גם החלקה", name="החלקה"),
                ],
            }
        ),
        reply("location.street", "נרשמו העיר, הטלפון והשירותים. באיזה רחוב הסלון?"),
        whole(
            {
                **nothing,
                "facts": [hedged],
            }
        ),
        reply("location.website", "בסדר, ההחלקה נשארת בלי מחיר. יש לסלון אתר?"),
        whole(
            {
                **nothing,
                "facts": [
                    fact(
                        "service",
                        "זה 550 סופי",
                        name="החלקה",
                        price_kind="fixed",
                        price_amount="550",
                    )
                ],
            }
        ),
        reply("location.email", "החלקה: 550 ₪, נרשם. מה כתובת המייל של הסלון?"),
        whole(
            {
                **nothing,
                "set_aside": [
                    {
                        "requirement": "location.email",
                        "quote": "את המייל אני לא רוצה לתת",
                        "why": "declined",
                    }
                ],
            }
        ),
        reply("location.street", "בסדר, בלי מייל. באיזה רחוב הסלון?"),
        whole(nothing),
        reply("none", "בשמחה."),
        # turn 6: a price that is arithmetic (never in the quote): a suggestion, offered
        whole(
            {
                **nothing,
                "facts": [
                    fact(
                        "service",
                        "ותספורת גברים אותו דבר כמו נשים, פחות 50",
                        name="תספורת גברים",
                        price_kind="fixed",
                        price_amount="70",
                    )
                ],
            }
        ),
        reply("none", "יש פרט שמחכה לאישור שלכם:", confirms="p1"),
        # turn 7: the bare yes makes no extract call; the reply asks the next question
        reply("location.street", "באיזה רחוב הסלון?"),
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
    await check(salon, FIRST, turns, 0)
    # the harness's thirteen calls (no retry), no more and no fewer
    assert next(served, None) is None
    stored = recorded_to.read_text(encoding="utf-8")
    assert '"stream": true' in stored and '"json_schema"' in stored
    # The memory is in the recorded requests: the extraction of turn 3 carries the
    # owner's hedge of turn 2 and no agent text.
    assert "<recent_turns>" in stored and "החלקה נראה לי 500" in stored
    # Again on a new salon, from the file alone: the same requests, the same checks.
    salon.target.sql(f"delete from public.businesses where id = '{salon.business}'")
    (salon.business,) = seed(salon.target, Seed(salon.user, "סלון בדיקה"))
    replaying = ReplayTransport(recorded_to)
    again = await salon.play(FIRST, replay_port(replaying))
    assert len(replaying._used) == len(replaying._entries) == 13
    assert [t.reply for t in again] == [t.reply for t in turns]
    await check(salon, FIRST, again, 0)


# --- recording (opt-in: `make record-interview-v2`) -----------------------------------


def recording_requested(config: pytest.Config) -> bool:
    """`LLM_RECORD=1` AND this test named on the command line: a variable left in a
    shell must never make `make integration` record."""
    keyword = str(config.getoption("keyword", "") or "")
    named = RECORD_TEST in keyword or any(RECORD_TEST in arg for arg in config.args)
    return os.environ.get("LLM_RECORD") == "1" and named


async def test_record_interview_v2_cassette(
    request: pytest.FixtureRequest, salon: Salon
) -> None:
    """Records the conversation, once: real calls, Haiku only, under the cap."""
    if not recording_requested(request.config):
        pytest.skip("opt-in: `make record-interview-v2` makes the real calls")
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
    print(f"INTERVIEW V2 RECORDING: {calls} real calls, total cost ${budget.spent}")
    assert budget.spent < RECORD_BUDGET_USD
    for name in CASSETTE_NAMES:
        await check(salon, name, played[name], None)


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
        await test_record_interview_v2_cassette(request, salon)
    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("0.25"))
    (tmp_path / f"{FIRST}.json").write_text("{}", encoding="utf-8")
    with pytest.raises(pytest.fail.Exception, match="exist"):
        await test_record_interview_v2_cassette(request, salon)
    assert salon.rows(
        "select count(*) from public.onboarding_messages where business_id = :b"
    ) == ["0"]

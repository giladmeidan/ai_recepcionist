"""The receptionist's recorded conversations, replayed through the real adapter, and the
one session that records them (T105 step 3, criteria 9, 12 and 14).

TWO CONVERSATIONS, about four real calls on Haiku, recorded once:

    receptionist_price    a known price with its fact (a turn), then a second question
    in
                          the same chat, so the prompt cache is read (two calls)
    receptionist_message  a customer leaves a name and a phone: a tool call, then the
                          answer after it (two calls, a tool loop)

THE DEMO SALON is the data file of `make demo-salon`, compiled in memory
(`tests/support/demo_document.py`), published as `postgres` to a throwaway database; the
clock is fixed. Each turn runs the real `run_turn` with the real Claude adapter over a
replay transport, so the request (prompt, tools, thinking blocks, tool results) must be
byte for byte what the recording saw, and the stream, the tool loop and the rows are the
real ones. Only fictional customers: a name that says "example" and a number of zeros.

REPLAY. `test_replay_*` run in `make integration` and fail on a request nobody recorded.
UNTIL THE RECORDING EXISTS they skip, by name, through `PENDING_RECORDING`: a cassette
that is pending and absent skips (the reason is printed with `-rs`), a cassette that
exists while it is still marked pending FAILS
(`test_the_pending_marker_matches_the_files`), and one that is absent without the mark
FAILS. So a deleted cassette cannot hide behind a skip. Whoever records them empties
`PENDING_RECORDING` in the same change. `test_the_harness_*` shows the harness itself
works with hand-built answers (no key).

RECORDING. `make record-receptionist` (`LLM_RECORD=1`, `LLM_RUN_BUDGET_USD=0.25`, this
test named). One attempt: it refuses when a cassette exists, when the budget is above
`RECORD_BUDGET_USD`, or when the model is not Haiku; it never retries; the budget object
caps the spend in the run itself. It reads the key the way the adapter does (the root
`.env`); no test and no code of ours prints it.
"""

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.llm import (
    Budget,
    LLMSettings,
    SinkBinder,
    build_claude_port,
    load_llm_settings,
)
from aibos_api.modules.llm.recording import RecordTransport, ReplayTransport
from aibos_api.modules.receptionist import (
    Inbound,
    TurnView,
    run_turn,
    start_conversation,
)
from aibos_api.modules.receptionist.models import ActionRecord
from aibos_api.modules.receptionist.prompt import build_prompt, entry_index
from aibos_api.modules.snapshots.document import (
    SnapshotDocument,
    canonical_text,
    content_hash_of,
)
from pydantic import SecretStr

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed
from tests.integration.test_receptionist_turn import (
    engine,
    scope_for,
    sessions,
    throwaway,
    throwaway_db,
)
from tests.support.demo_document import demo_document
from tests.support.sse import streamed

__all__ = ["engine", "sessions", "throwaway", "throwaway_db"]

pytestmark = pytest.mark.anyio

MODEL = "claude-haiku-5-5"
CASSETTES = Path(__file__).resolve().parent / "cassettes" / "receptionist"
RECORD_TEST = "test_record_receptionist_cassettes"
RECORD_BUDGET_USD = Decimal("0.25")
MAX_RECORDED_CALLS = 6
# 08:00 UTC is 10:00 in the salon's zone on this date; the same instant for every turn.
CLOCK = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)

PRICE = "receptionist_price"
MESSAGE = "receptionist_message"
CASSETTE_NAMES = (PRICE, MESSAGE)
MESSAGE_PARTS = (
    "היי, אני נועה לדוגמה, הטלפון שלי 050-000-0000.",
    "תבקשו מדנה לחזור אליי בנוגע לתור.",
)
MESSAGE_TEXT = f"{MESSAGE_PARTS[0]} {MESSAGE_PARTS[1]}"
SCENARIOS: dict[str, tuple[str, ...]] = {
    PRICE: ("כמה עולה תספורת אישה?", "ותגידי, כמה עולה עיצוב גבות?"),
    MESSAGE: (MESSAGE_TEXT,),
}
# The cassettes that are not recorded yet. Empty this when they are.
PENDING_RECORDING = frozenset({PRICE, MESSAGE})
TEST_KEY = SecretStr("sk-ant-test-not-a-real-key")
TEST_BASE_URL = "https://configured.example"


def cassette(name: str) -> Path:
    return CASSETTES / f"{name}.json"


# --- the harness: one conversation through the real adapter
# -----------------------------


class Heard:
    """What a stream sink hears: the partial texts, and the actions."""

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.actions: list[ActionRecord] = []

    async def partial(self, text: str) -> None:
        self.texts.append(text)

    async def action(self, action: ActionRecord) -> None:
        self.actions.append(action)


class Played:
    def __init__(self, conversation: uuid.UUID) -> None:
        self.conversation = conversation
        self.turns: list[TurnView] = []
        self.heard: list[Heard] = []


class Salon:
    """The demo salon published to a throwaway database, for one user."""

    def __init__(
        self, target: Target, sessions: SessionFactory, users: AuthUsers
    ) -> None:
        self.target = target
        self.document, self.size_chars = demo_document()
        self.user = users[0].id
        (self.business,) = seed(target, Seed(self.user, "מספרת דנה"))
        written = canonical_text(self.document.model_dump(mode="json"))
        made = uuid.uuid4()
        target.sql(
            "insert into public.snapshots (id, business_id, version, schema_version, "
            "document, content_hash, size_chars, published_by) values "
            f"('{made}', '{self.business}', 1, 1, $doc${written}$doc$::jsonb, "
            f"'{content_hash_of(written)}', {len(written)}, '{self.user}'); "
            "insert into public.active_snapshots (business_id, snapshot_id) "
            f"values ('{self.business}', '{made}')"
        )
        self.scope = scope_for(sessions, self.user)

    async def play(self, name: str, port: SinkBinder) -> Played:
        async with self.scope() as session:
            started = await start_conversation(
                session, self.business, channel="playground"
            )
        played = Played(started.conversation_id)
        for text in SCENARIOS[name]:
            heard = Heard()
            inbound = Inbound(
                conversation_id=started.conversation_id,
                channel="playground",
                message_key=uuid.uuid4(),
                text=text,
            )
            view = await run_turn(
                self.scope,
                port,
                self.business,
                inbound,
                clock=lambda: CLOCK,
                sink=heard,
            )
            played.turns.append(view)
            played.heard.append(heard)
        return played

    def rows(self, sql: str) -> list[str]:
        return self.target.sql(sql)


def replay_port(transport: httpx2.AsyncBaseTransport) -> SinkBinder:
    """The real adapter on a replay or record transport; a made-up key that never
    leaves the process, and no retry."""
    return build_claude_port(
        LLMSettings(anthropic_api_key=TEST_KEY),
        base_url=TEST_BASE_URL,
        transport=transport,
    )


@pytest.fixture
async def salon(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> AsyncIterator[Salon]:
    yield Salon(throwaway, sessions, auth_users)


# --- what each conversation must show (replayed and just recorded) -------------------


def system_chars(document: SnapshotDocument) -> int:
    prompt = build_prompt(document, [], "x", now=CLOCK)
    return sum(len(block.text) for block in prompt.system)


def check_price(salon: Salon, played: Played) -> dict[str, Any]:
    """A price the salon knows, with its fact; the second turn reads the cache."""
    first, second = played.turns
    assert first.state == "replied" and first.reply is not None, first.failure_code
    assert first.reply.outcome == "answered"
    index = entry_index(salon.document)
    haircut = next(k for k, e in index.items() if ("name", "תספורת אישה") in e.fields)
    assert [f.key for f in first.reply.facts if f.key == haircut] == [haircut]
    assert any(f.fields["name"] == "תספורת אישה" for f in first.facts_used)
    text = "".join(p.text for p in first.reply.parts if p.type == "text")
    assert "120" in text
    # The text grew in more than one step and ended as the stored reply.
    heard = played.heard[0].texts
    assert len(heard) > 1 and heard[-1] == text
    assert second.state == "replied"
    calls = salon.rows(
        "select input_tokens || ',' || cache_creation_tokens || ',' || "
        "cache_read_tokens || ',' || output_tokens from public.llm_calls "
        f"where conversation_id = '{played.conversation}' order by created_at"
    )
    assert len(calls) == 2
    first_call = [int(n) for n in calls[0].split(",")]
    second_call = [int(n) for n in calls[1].split(",")]
    assert second_call[2] > 0, "the second turn did not read the cache"
    # Criterion 14: real tokens per character of the demo salon (the numbers ADR-009
    # will carry; written there after the recording).
    prompt_tokens = first_call[0] + first_call[1] + first_call[2]
    chars = system_chars(salon.document)
    per_system_char = prompt_tokens / chars
    numbers = {
        "prompt_tokens": prompt_tokens,
        "system_chars": chars,
        "snapshot_size_chars": salon.size_chars,
        "tokens_per_system_char": round(per_system_char, 3),
        "tokens_per_snapshot_char": round(prompt_tokens / salon.size_chars, 3),
        "second_call_cache_read_tokens": second_call[2],
    }
    print("RECEPTIONIST TOKENS PER CHARACTER:", numbers)
    assert prompt_tokens > 1000 and 0.05 < per_system_char < 3.0
    return numbers


def check_message(salon: Salon, played: Played) -> None:
    """A name and a phone left as a message: taken once, with a row, and said so."""
    (turn,) = played.turns
    assert turn.state == "replied" and turn.reply is not None, turn.failure_code
    assert turn.reply.outcome == "message_taken"
    (action,) = turn.actions
    assert (action.tool, action.result, action.repeat) == (
        "take_message",
        "message_taken",
        False,
    )
    assert salon.rows("select phone from public.messages_taken") == ["+972500000000"]
    # Nothing of the claim went out before the tool's row was there: the first text of
    # the stream is the answer after the call.
    heard = played.heard[0]
    assert [a.result_id for a in heard.actions] == [action.result_id]
    text = "".join(p.text for p in turn.reply.parts if p.type == "text")
    assert heard.texts and heard.texts[-1] == text
    calls = salon.rows(
        "select outcome from public.llm_calls "
        f"where conversation_id = '{played.conversation}' order by created_at"
    )
    assert calls == ["ok", "ok"]


async def check(salon: Salon, name: str, played: Played) -> None:
    if name == PRICE:
        check_price(salon, played)
    else:
        check_message(salon, played)


# --- the pending marker
# ----------------------------------------------------------------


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
            f"the cassette {name}.json is not recorded yet (T105 step 3: "
            "`make record-receptionist`); marked in PENDING_RECORDING"
        )


# --- replay -------------------------------------------------------------------------


@pytest.mark.parametrize("name", CASSETTE_NAMES)
async def test_replay_the_recorded_conversation_through_the_real_adapter(
    name: str, salon: Salon
) -> None:
    need_cassette(name)
    transport = ReplayTransport(cassette(name))
    played = await salon.play(name, replay_port(transport))
    await check(salon, name, played)
    # Every recorded answer was used, once: no request is missing, none is left over.
    assert transport.requests_seen == len(transport._entries)
    assert len(transport._used) == len(transport._entries)


# --- the harness itself, with hand-built answers (no key, no recording)
# -----------------


def hand_built_answers(salon: Salon) -> list[httpx2.Response]:
    """Answers shaped like what the model would say, in the order of the two
    conversations. Not recordings."""
    index = entry_index(salon.document)
    haircut = next(k for k, e in index.items() if ("name", "תספורת אישה") in e.fields)
    brows = next(k for k, e in index.items() if ("name", "עיצוב גבות") in e.fields)

    def reply(text: str, outcome: str, facts: list[str]) -> str:
        import json

        return json.dumps(
            {"outcome": outcome, "text": text, "choices": [], "facts": facts},
            ensure_ascii=False,
        )

    return [
        streamed(reply("תספורת אישה עולה 120 שקלים.", "answered", [haircut])),
        streamed(
            reply("עיצוב גבות עולה 50 שקלים.", "answered", [brows]), cache_read=2900
        ),
        streamed(
            thinking=("THINK-SENTINEL", "SIGNATURE-SENTINEL"),
            tool=(
                "toolu_01",
                "take_message",
                {
                    "name": "נועה לדוגמה",
                    "phone": "050-000-0000",
                    "message": "לחזור אליה בנוגע לתור",
                },
            ),
        ),
        streamed(reply("רשמתי את ההודעה, דנה תחזור אלייך.", "message_taken", [])),
    ]


async def test_the_harness_records_and_replays_the_same_requests(
    salon: Salon, tmp_path: Path
) -> None:
    """The fixed clock and the in-memory demo salon give the same requests twice, so a
    recording replays: here with hand-built answers standing in for the provider."""
    answers = hand_built_answers(salon)
    recorded_to = {name: tmp_path / f"{name}.json" for name in CASSETTE_NAMES}
    served = iter(answers)
    recorded: dict[str, Played] = {}
    for name in CASSETTE_NAMES:
        transport = RecordTransport(
            recorded_to[name], httpx2.MockTransport(lambda request: next(served))
        )
        recorded[name] = await salon.play(name, replay_port(transport))
    stored = "".join(p.read_text(encoding="utf-8") for p in recorded_to.values())
    assert "THINK-SENTINEL" not in stored and "SIGNATURE-SENTINEL" not in stored
    assert "scrubbed" in stored  # the tool loop's thinking, scrubbed in both directions
    assert '"stream": true' in stored
    # A second run, from the cassettes alone, needs every recorded request and no more.
    for name in CASSETTE_NAMES:
        replaying = ReplayTransport(recorded_to[name])
        again = await salon.play(name, replay_port(replaying))
        assert len(replaying._used) == len(replaying._entries)
        assert [t.reply for t in again.turns] == [t.reply for t in recorded[name].turns]
    # The tool loop on the harness: a row, an action, and a reply that follows it.
    assert salon.rows("select phone from public.messages_taken") == [
        "+972500000000",
        "+972500000000",
    ]
    again_message = recorded[MESSAGE]
    (turn,) = again_message.turns
    assert turn.reply is not None and turn.reply.outcome == "message_taken"
    assert [a.tool for a in again_message.heard[0].actions] == ["take_message"]


# --- recording (opt-in: `make record-receptionist`)
# ----------------------------------------


def recording_requested(config: pytest.Config) -> bool:
    """`LLM_RECORD=1` AND this test named on the command line: a variable left in a
    shell must never make `make integration` or `make verify` record."""
    keyword = str(config.getoption("keyword", "") or "")
    named = RECORD_TEST in keyword or any(RECORD_TEST in arg for arg in config.args)
    return os.environ.get("LLM_RECORD") == "1" and named


async def test_record_receptionist_cassettes(
    request: pytest.FixtureRequest, salon: Salon
) -> None:
    """Records both conversations, once: real calls, Haiku only, under the cap."""
    if not recording_requested(request.config):
        pytest.skip("opt-in: `make record-receptionist` makes the real calls")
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
    for name in CASSETTE_NAMES:
        transport = RecordTransport(cassette(name), httpx2.AsyncHTTPTransport())
        port = build_claude_port(settings, transport=transport, budget=budget)
        played[name] = await salon.play(name, port)
        calls += transport.requests_seen
        assert calls <= MAX_RECORDED_CALLS
    print(f"RECEPTIONIST RECORDING: {calls} real calls, total cost ${budget.spent}")
    assert budget.spent < RECORD_BUDGET_USD
    for name in CASSETTE_NAMES:
        await check(salon, name, played[name])


# --- the recording refuses what it must, before any call ------------------------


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
            anthropic_api_key=TEST_KEY,
            llm_run_budget_usd=Decimal(budget),
        )

    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("1.00"))
    with pytest.raises(pytest.fail.Exception, match="above 0.25"):
        await test_record_receptionist_cassettes(request, salon)
    # At the cap it goes on, and a cassette that exists stops it.
    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("0.25"))
    (tmp_path / f"{PRICE}.json").write_text("{}", encoding="utf-8")
    with pytest.raises(pytest.fail.Exception, match="exist"):
        await test_record_receptionist_cassettes(request, salon)
    assert salon.rows("select count(*) from public.conversations") == ["0"]

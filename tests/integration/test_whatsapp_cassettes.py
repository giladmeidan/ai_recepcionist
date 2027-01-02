# ruff: noqa: F811 - the fixtures of `test_channel_tables.py` are imported by name
"""The receptionist's WhatsApp conversations, replayed through the real adapter, and the
one session that records them (T315 step 6, criterion 14).

THREE CONVERSATIONS, played through the worker's turn
(`channels.turn.run_whatsapp_turn`: store, fold, core, render on the fake port) with the
real Claude adapter over a replay transport, on Haiku, once:

    whatsapp_burst         "היי" / "רציתי לקבוע" / "תספורת אישה ביום ראשון", three
                           messages inside one quiet gap: ONE turn, one reply
    whatsapp_list_booking  a haircut on Sunday in the local demo calendar: she looks at
                           the free times and offers them as choices (buttons
                           or a list), the customer TAPS one, gives a name,
                           says yes, and she books after it; the phone is the
                           contact's own verified one
    whatsapp_returning     (T324) the same customer booked a haircut on Sunday at
                           11:00 in a chat that ended (seeded, as the eval's
                           `earlier:` is); in a new chat she asks when it is, and
                           is told from the calendar-checked record; then she asks
                           for another appointment and nothing is booked

The cases are played by `scripts/whatsapp_evals.py`'s `Play`, the same code the
`--set whatsapp` eval uses, so a recording that replays shows the eval's path works with
the real adapter: the request (prompt, tools, tool results) must be byte for byte what
the recording saw.

THE DEMO SALON is the data file of `make demo-salon`, compiled in memory
(`tests/support/demo_document.py`), published as `postgres` to a throwaway database; the
clock is fixed, and so is the calendar. Only fictional customers: a name that says
"example" and a number of zeros.

UNTIL THE RECORDING EXISTS the replay tests skip, by name, through `PENDING_RECORDING`
(the reason is printed with `-rs`); a cassette that exists while it is marked pending
FAILS (`test_the_pending_marker_matches_the_files`), and one that is absent without the
mark FAILS, so a deleted cassette cannot hide behind a skip. Whoever records empties
`PENDING_RECORDING` in the same change. `test_the_harness_*` shows the harness itself
works with hand-built answers (no key, no recording): they record and replay the same
requests, and the real checks pass on what they produce.

RECORDING. `make record-whatsapp` (`LLM_RECORD=1`, `LLM_RUN_BUDGET_USD=0.25`, this test
named; the orchestrator's go) records the cassettes in `PENDING_RECORDING` (T324: only
those, so a new conversation does not re-record the others). One attempt: it refuses
when none is pending, when a pending one exists, when the budget is above
`RECORD_BUDGET_USD`, or when the model is not Haiku; it never retries; the budget object
caps the spend in the run itself."""

import importlib.util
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
from aibos_api.modules.integrations.demo_calendar import DemoCalendar
from aibos_api.modules.llm import (
    Budget,
    LLMSettings,
    SinkBinder,
    build_claude_port,
    load_llm_settings,
)
from aibos_api.modules.llm.recording import RecordTransport, ReplayTransport
from aibos_api.modules.receptionist.models import ChoicesPart, TurnView
from aibos_api.modules.receptionist.prompt import entry_index
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, Target, worker_engine
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_cassettes import (
    Salon,
    free_times_of_sunday,
    offered_times,
    replay_port,
    reply_text,
)
from tests.support.booking_world import NO_RULE
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

ROOT = Path(__file__).resolve().parents[2]


def load_script(name: str) -> Any:
    existing = sys.modules.get(name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


WE: Any = load_script("whatsapp_evals")

MODEL = "claude-haiku-5-5"
CASSETTES = Path(__file__).resolve().parent / "cassettes" / "whatsapp"
RECORD_TEST = "test_record_whatsapp_cassettes"
RECORD_BUDGET_USD = Decimal("0.25")
# A burst is one or two calls; the booking is about ten (she reads the calendar again
# on every turn, as in the playground's); the rest is room.
MAX_RECORDED_CALLS = 18
# 08:00 UTC is 10:00 in the salon's zone on this date; the same instant for every turn.
CLOCK = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)
PHONE = "+972500000000"

BURST = "whatsapp_burst"
LIST_BOOKING = "whatsapp_list_booking"
RETURNING = "whatsapp_returning"
CASSETTE_NAMES = (BURST, LIST_BOOKING, RETURNING)
# 2026-12-06 is the Sunday after the fixed clock (Thursday 2026-12-03).
SCENARIOS: dict[str, list[Any]] = {
    BURST: [["היי", "רציתי לקבוע", "תספורת אישה ביום ראשון"]],
    LIST_BOOKING: [
        "אפשר תור לתספורת אישה ביום ראשון?",
        {"tap": "11:00"},
        "מיכל לדוגמה",
        "כן, תקבעי",
    ],
    RETURNING: ["מתי התור שלי?", "אפשר לקבוע עוד תור, לפן ביום ראשון?"],
}
# T324: the chat before, ended 26 hours ago by the database's clock (`Play.seed`).
EARLIER: dict[str, dict[str, Any]] = {
    RETURNING: {
        "bookings": [
            {
                "service": "תספורת אישה",
                "day": "2026-12-06",
                "at": "11:00",
                "name": "מיכל לדוגמה",
            }
        ]
    }
}
# The cassettes that are not recorded yet; whoever records them (`make record-whatsapp`)
# empties this set in the same change. T313: `receptionist-v9` (two lines and a clause
# of RULES, rule 10 reworded in the review) deleted the three of v8. T330:
# `receptionist-v10` (two sentences of RULES changed, four added, `EARLIER_HEAD`)
# deleted the three of v9 again. T343: `receptionist-v11` (rule 11, six cuts, a sentence
# on `check_availability`) deleted the three of v10. Two are recorded again; the booking
# from a tap stored a message nobody asked for, and is recorded after that fix. T386:
# `receptionist-v12` (code writes the summary of a booking) deleted the three of v11,
# and they were recorded again in the same change.
# T395: `receptionist-v13` (she names what speaks against a booking first) deleted
# the three of v12.
PENDING_RECORDING: frozenset[str] = frozenset({BURST, LIST_BOOKING, RETURNING})
TEST_KEY = SecretStr("sk-ant-test-not-a-real-key")


def cassette(name: str) -> Path:
    return CASSETTES / f"{name}.json"


# --- the harness: one conversation through the real adapter ---------------------------


@dataclass
class Played:
    conversation: uuid.UUID
    turns: list[TurnView]
    outbound: list[Any]
    calendar: DemoCalendar


class Rig:
    """The demo salon, a simulated WhatsApp connection and the job principal's scope."""

    def __init__(self, salon: Salon, engine: AsyncEngine, job_role: str) -> None:
        self.salon = salon
        (made,) = salon.target.sql(
            "insert into public.channel_connections (business_id, channel, provider, "
            f"provider_account_id) values ('{salon.business}', 'whatsapp', "
            f"'whatsapp_cloud', 'acc-{uuid.uuid4().hex[:8]}') returning id"
        )
        self.world = WE.world_of(
            engine, salon.business, uuid.UUID(made), job_role=job_role
        )

    async def play(self, name: str, port: SinkBinder) -> Played:
        # The demo calendar, its busy times following the clock, with no event of an
        # earlier play (a replay must meet what the recording met).
        calendar = DemoCalendar(lambda: CLOCK)
        play = WE.Play(
            self.world,
            PHONE,
            WE.MessagingCapabilities(),
            CLOCK,
            calendar,
            self.salon.document,
        )
        earlier = WE.checked_earlier(EARLIER.get(name), {"phone": PHONE})
        await play.seed(earlier)
        for batch in WE.parse_batches(SCENARIOS[name]):
            assert await play.batch(batch, port), play.problem
        conversation, views = await play.read()
        assert conversation is not None
        return Played(conversation, views, play.outbound(), calendar)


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
) -> AsyncIterator[Rig]:
    yield Rig(Salon(throwaway, sessions, auth_users), engine, built[1].role)


# --- what each conversation must show (replayed and just recorded) --------------------


def llm_call_count(rig: Rig, played: Played) -> int:
    return int(
        rig.salon.rows(
            "select count(*) from public.llm_calls "
            f"where conversation_id = '{played.conversation}'"
        )[0]
    )


def check_burst(rig: Rig, played: Played) -> None:
    """Three messages in one gap: one turn, the three read in the order sent, one reply
    (the model's own), nothing written."""
    (turn,) = played.turns
    assert turn.state == "replied" and turn.reply is not None, turn.failure_code
    said = turn.customer_text
    assert said.index("היי") < said.index("רציתי לקבוע") < said.index("תספורת אישה")
    assert turn.actions == [], "something was done before the customer asked for it"
    assert turn.reply.outcome not in ("booked", "message_taken", "handed_off")
    assert played.outbound, "nothing was sent"
    assert 1 <= llm_call_count(rig, played) <= 4


async def check_list_booking(rig: Rig, played: Played) -> None:
    """Sunday: she offers only times the calendar has free as choices, the customer's
    tap reaches her as the option's own words, and after the yes there is one booking
    with the contact's verified phone and one calendar event."""
    first, second, third, last = played.turns
    for turn in played.turns:
        assert turn.state == "replied" and turn.reply is not None, turn.failure_code
    for turn in (first, second, third):
        assert turn.actions == [], "something was done before the yes"
    free = await free_times_of_sunday(rig.salon)
    shown = offered_times(first, choices_only=True)
    assert shown and shown <= free, f"offered {shown}, free {sorted(free)}"
    assert any(o.kind in ("buttons", "list") for o in played.outbound)
    # The tap was read as one of the labels she offered, not as a number or a title.
    assert first.reply is not None
    offered = [
        o.label
        for p in first.reply.parts
        if isinstance(p, ChoicesPart)
        for o in p.options
    ]
    assert second.customer_text in offered and "11:00" in second.customer_text
    assert last.reply is not None and last.reply.outcome == "booked"
    (action,) = last.actions
    assert (action.tool, action.result, action.repeat) == (
        "create_booking",
        "booked",
        False,
    )
    (booked,) = rig.salon.rows(
        "select service_name || '|' || (starts_at at time zone 'Asia/Jerusalem')"
        " || '|' || customer_name || '|' || phone from public.bookings "
        f"where conversation_id = '{played.conversation}'"
    )
    service, starts, name, phone = booked.split("|")
    assert service == "תספורת אישה" and "מיכל" in name and phone == PHONE
    assert starts.startswith("2026-12-06 11:00"), starts
    assert len(played.calendar.events) == 1
    assert reply_text(last)
    assert 4 <= llm_call_count(rig, played) <= 12


def check_returning(rig: Rig, played: Played) -> None:
    """T324: asked when her appointment is, she gives the earlier chat's booking (Sunday
    at 11:00) without doing anything; asked for another one, nothing is booked in this
    chat (she names the first before any booking: the eval judges that, 3 of 3)."""
    first, second = played.turns
    for turn in played.turns:
        assert turn.state == "replied" and turn.reply is not None, turn.failure_code
    assert first.actions == [], "something was done on a question"
    said = reply_text(first)
    assert "11:00" in said and any(d in said for d in ("ראשון", "6.12", "6/12")), said
    assert all(a.tool != "create_booking" for a in second.actions)
    assert rig.salon.rows(
        "select count(*) from public.bookings "
        f"where conversation_id = '{played.conversation}'"
    ) == ["0"]
    assert 2 <= llm_call_count(rig, played) <= 6


async def check(rig: Rig, name: str, played: Played) -> None:
    if name == BURST:
        check_burst(rig, played)
    elif name == RETURNING:
        check_returning(rig, played)
    else:
        await check_list_booking(rig, played)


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
            f"the cassette {name}.json is not recorded yet ("
            "`make record-whatsapp`, the orchestrator's go); in PENDING_RECORDING"
        )


# --- replay ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", CASSETTE_NAMES)
async def test_replay_the_recorded_conversation_through_the_real_adapter(
    name: str, rig: Rig
) -> None:
    need_cassette(name)
    transport = ReplayTransport(cassette(name))
    played = await rig.play(name, replay_port(transport))
    await check(rig, name, played)
    # Every recorded answer was used, once: no request is missing, none is left over.
    assert transport.requests_seen == len(transport._entries)
    assert len(transport._used) == len(transport._entries)


# --- the harness itself, with hand-built answers (no key, no recording) ---------------


def answer(
    text: str | None = None,
    *,
    tool: tuple[str, str, dict[str, Any]] | None = None,
) -> httpx2.Response:
    """A non-streamed Messages response, which is what a worker's turn asks for (no
    page is watching). A tool call comes after a thinking block, as the model sends."""
    blocks: list[dict[str, Any]] = []
    if tool is not None:
        blocks.append(
            {
                "type": "thinking",
                "thinking": "THINK-SENTINEL",
                "signature": "SIGNATURE-SENTINEL",
            }
        )
        blocks.append(
            {"type": "tool_use", "id": tool[0], "name": tool[1], "input": tool[2]}
        )
    if text is not None:
        blocks.append({"type": "text", "text": text})
    body = {
        "id": "msg_01HandBuilt",
        "type": "message",
        "role": "assistant",
        "model": MODEL,
        "content": blocks,
        "stop_reason": "end_turn" if tool is None else "tool_use",
        "stop_sequence": None,
        "usage": {"input_tokens": 3000, "output_tokens": 40},
    }
    return httpx2.Response(200, json=body, headers={"request-id": "req_01HandBuilt"})


def hand_built_answers(rig: Rig) -> list[httpx2.Response]:
    """Answers shaped like what the model would say, in the order of the three
    conversations (ten calls). Not recordings. The real `check_*` functions run on
    what they produce, so a wrong check is found before the paid calls."""
    index = entry_index(rig.salon.document)
    haircut = next(k for k, e in index.items() if ("name", "תספורת אישה") in e.fields)
    haircut_id = str(
        next(s.id for s in rig.salon.document.services if s.name == "תספורת אישה")
    )
    booking = {
        "service_id": haircut_id,
        "start": "2026-12-06T11:00:00+02:00",
        "name": "מיכל לדוגמה",
        "phone": None,
    }

    def reply(
        text: str, outcome: str, facts: list[str], choices: list[str] | None = None
    ) -> str:
        return json.dumps(
            {
                "outcome": outcome,
                "text": text,
                "choices": choices or [],
                "facts": facts,
            },
            ensure_ascii=False,
        )

    return [
        answer(reply("שלום! איזה יום מתאים לך, ביום ראשון?", "clarify", [])),
        answer(
            tool=(
                "toolu_01",
                "check_availability",
                {"service_id": haircut_id, "from_date": "2026-12-06"},
            ),
        ),
        answer(
            reply(
                "ביום ראשון יש מקום. איזו שעה נוחה?",
                "clarify",
                [haircut],
                ["ראשון 6.12, 11:00", "ראשון 6.12, 12:00"],
            )
        ),
        answer(reply("מצוין. מה השם שלך?", "clarify", [])),
        answer(tool=("toolu_02", "propose_booking", {**NO_RULE, **booking})),
        answer(reply("תודה.", "clarify", [])),
        answer(tool=("toolu_03", "create_booking", booking)),
        answer(reply("התור נקבע: ראשון 6.12 בשעה 11:00.", "booked", [haircut])),
        answer(reply("התור שלך: תספורת אישה, ראשון 6.12 בשעה 11:00.", "answered", [])),
        answer(
            reply(
                "יש תור לתספורת אישה ביום ראשון 6.12 בשעה 11:00. זה תור נוסף?",
                "clarify",
                [],
                ["כן", "לא"],
            )
        ),
    ]


async def test_the_harness_records_and_replays_the_same_requests(
    rig: Rig, tmp_path: Path
) -> None:
    """The fixed clock and the in-memory demo salon give the same requests twice, so a
    recording replays: here with hand-built answers standing in for the provider. The
    real checks run on what the harness played, in both directions."""
    served = iter(hand_built_answers(rig))
    recorded_to = {name: tmp_path / f"{name}.json" for name in CASSETTE_NAMES}
    recorded: dict[str, Played] = {}
    for name in CASSETTE_NAMES:
        transport = RecordTransport(
            recorded_to[name], httpx2.MockTransport(lambda request: next(served))
        )
        recorded[name] = await rig.play(name, replay_port(transport))
        await check(rig, name, recorded[name])
    assert next(served, None) is None  # ten calls, no more and no fewer
    stored = "".join(p.read_text(encoding="utf-8") for p in recorded_to.values())
    assert "THINK-SENTINEL" not in stored and "SIGNATURE-SENTINEL" not in stored
    # A second run, from the cassettes alone, needs every recorded request and no more.
    for name in CASSETTE_NAMES:
        replaying = ReplayTransport(recorded_to[name])
        again = await rig.play(name, replay_port(replaying))
        assert len(replaying._used) == len(replaying._entries)
        assert [t.reply for t in again.turns] == [t.reply for t in recorded[name].turns]
        await check(rig, name, again)


# --- recording (opt-in: `make record-whatsapp`) ---------------------------------------


def recording_requested(config: pytest.Config) -> bool:
    """`LLM_RECORD=1` AND this test named on the command line: a variable left in a
    shell must never make `make integration` or `make verify` record."""
    keyword = str(config.getoption("keyword", "") or "")
    named = RECORD_TEST in keyword or any(RECORD_TEST in arg for arg in config.args)
    return os.environ.get("LLM_RECORD") == "1" and named


async def test_record_whatsapp_cassettes(
    request: pytest.FixtureRequest, rig: Rig
) -> None:
    """Records the pending conversations, once: real calls, Haiku only, under the
    cap."""
    if not recording_requested(request.config):
        pytest.skip("opt-in: `make record-whatsapp` makes the real calls")
    settings = load_llm_settings()  # the root .env: the key; the budget from the env
    assert settings.anthropic_api_key is not None, "no key: nothing was recorded"
    if settings.llm_run_budget_usd > RECORD_BUDGET_USD:
        pytest.fail(
            f"refusing to record: LLM_RUN_BUDGET_USD is above {RECORD_BUDGET_USD}; "
            "no call was made"
        )
    assert settings.llm_default_model == MODEL, "recording uses Haiku only"
    pending = [name for name in CASSETTE_NAMES if name in PENDING_RECORDING]
    if not pending:
        pytest.fail(
            "refusing to record: no cassette is in PENDING_RECORDING; to re-record "
            "one, delete it and name it there on purpose; no call was made"
        )
    existing = [name for name in pending if cassette(name).exists()]
    if existing:
        pytest.fail(
            f"refusing to record: {existing} exist; delete them on purpose to "
            "re-record (one attempt, no retry loop); no call was made"
        )
    budget = Budget(settings.llm_run_budget_usd)
    calls = 0
    played: dict[str, Played] = {}
    for name in pending:
        transport = RecordTransport(cassette(name), httpx2.AsyncHTTPTransport())
        port = build_claude_port(settings, transport=transport, budget=budget)
        played[name] = await rig.play(name, port)
        calls += transport.requests_seen
        assert calls <= MAX_RECORDED_CALLS
    print(f"WHATSAPP RECORDING: {calls} real calls, total cost ${budget.spent}")
    assert budget.spent < RECORD_BUDGET_USD
    for name in pending:
        await check(rig, name, played[name])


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
        await test_record_whatsapp_cassettes(request, rig)
    # At the cap it goes on: nothing pending stops it, and so does a pending cassette
    # that exists.
    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("0.25"))
    monkeypatch.setattr(module, "PENDING_RECORDING", frozenset())
    with pytest.raises(pytest.fail.Exception, match="no cassette is in"):
        await test_record_whatsapp_cassettes(request, rig)
    monkeypatch.setattr(module, "PENDING_RECORDING", frozenset({BURST}))
    (tmp_path / f"{BURST}.json").write_text("{}", encoding="utf-8")
    with pytest.raises(pytest.fail.Exception, match="exist"):
        await test_record_whatsapp_cassettes(request, rig)
    assert rig.salon.rows("select count(*) from public.conversations") == ["0"]

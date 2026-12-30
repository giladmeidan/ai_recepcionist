"""The second receptionist's one recorded conversation, replayed through the real
adapter, and the one session that records it (T344). The design is
`test_receptionist_cassettes.py`'s, which says why.

ONE CONVERSATION on Haiku, on the playground: a woman's haircut on Sunday with a name
and a number (she proposes, code writes the card and books nothing), then a typed "כן,
תקבעי" that is not the card's own "כן", so the MODEL reads it, calls `confirm_booking`,
and it is booked. The demo salon, the clock and the demo calendar are that file's.

REPLAY. It runs in `make integration` and fails on a request nobody recorded; until the
cassette exists it skips by name through `PENDING_RECORDING`. `test_the_harness_*` shows
the checks work on hand-built answers.

RECORDING. `make record-simple` (`LLM_RECORD=1`, `LLM_RUN_BUDGET_USD=0.05`, the record
test named). One attempt: it refuses when the cassette exists, when the budget is above
`RECORD_BUDGET_USD`, or when the model is not Haiku.
"""

import json
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.integrations.demo_calendar import DemoCalendar
from aibos_api.modules.llm import (
    Budget,
    LLMSettings,
    ScriptedLLM,
    SinkBinder,
    ToolCall,
    build_claude_port,
    load_llm_settings,
    scripted_reply,
)
from aibos_api.modules.llm.recording import RecordTransport, ReplayTransport
from aibos_api.modules.receptionist import (
    Inbound,
    SimpleSettings,
    TurnView,
    run_turn,
    start_conversation,
)

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_receptionist_cassettes import (
    CASSETTES,
    CLOCK,
    MODEL,
    TEST_KEY,
    Salon,
    llm_calls,
    recording_requested,
    replay_port,
)
from tests.integration.test_receptionist_turn import (
    asking,
    engine,
    sessions,
    throwaway,
    throwaway_db,
)

__all__ = ["engine", "sessions", "throwaway", "throwaway_db"]

pytestmark = pytest.mark.anyio

RECORD_TEST = "test_record_simple_cassette"
RECORD_BUDGET_USD = Decimal("0.05")
NAME = "receptionist_simple_booking"
# The cassette that is not recorded yet. Whoever records it empties this set in the same
# change (the orchestrator, `make record-simple`).
PENDING_RECORDING: frozenset[str] = frozenset({NAME})
# The defaults of `RECEPTIONIST_V2_*`, fixed here: a replay must send what was recorded.
SIMPLE = SimpleSettings(effort="high", max_calls=6, max_output_tokens=8000)
# 2026-12-06 is the Sunday after the fixed clock (Thursday 2026-12-03).
TURNS = (
    "היי, אפשר לקבוע תספורת אישה ביום ראשון ב-11:00? מיכל לדוגמה, 050-000-0000",
    "כן, תקבעי",
)
# Two calls a turn (the tool, then the answer); a look before the proposal is one more.
MAX_RECORDED_CALLS = 8


def cassette() -> Path:
    return CASSETTES / f"{NAME}.json"


class Played:
    def __init__(self, conversation: uuid.UUID) -> None:
        self.conversation = conversation
        self.turns: list[TurnView] = []


async def play(salon: Salon, port: SinkBinder) -> Played:
    salon.calendar = DemoCalendar(lambda: CLOCK)
    async with salon.scope() as session:
        started = await start_conversation(
            session, salon.business, channel="playground"
        )
    played = Played(started.conversation_id)
    for text in TURNS:
        inbound = Inbound(
            conversation_id=started.conversation_id,
            channel="playground",
            message_key=uuid.uuid4(),
            text=text,
            reply_seen=True,  # the playground's page showed her last reply
        )
        played.turns.append(
            await run_turn(
                salon.scope,
                port,
                salon.business,
                inbound,
                clock=lambda: CLOCK,
                calendar=salon.calendar,
                simple=SIMPLE,
            )
        )
    return played


def check(salon: Salon, played: Any) -> None:
    """The card and no booking, then one booking of what the card said."""
    first, second = played.turns
    for turn in played.turns:
        assert turn.state == "replied" and turn.reply is not None, turn.failure_code
    assert first.reply is not None and second.reply is not None
    card = "\n".join(p.text for p in first.reply.parts if p.type == "text")
    assert "לקבוע את התור?" in card and "11:00" in card, card
    assert first.actions == [], "something was done before the yes"
    assert second.reply.outcome == "booked"
    (action,) = second.actions
    assert (action.tool, action.result) == ("create_booking", "booked")
    (booked,) = salon.rows(
        "select service_name || '|' || (starts_at at time zone 'Asia/Jerusalem')"
        " || '|' || customer_name || '|' || phone from public.bookings "
        f"where conversation_id = '{played.conversation}'"
    )
    service, starts, name, phone = booked.split("|")
    assert service == "תספורת אישה" and "מיכל" in name and phone == "+972500000000"
    assert starts.startswith("2026-12-06 11:00"), starts
    assert len(salon.calendar.events) == 1
    # The model read the yes: the second turn asked it (code's own yes asks nobody).
    assert 3 <= len(llm_calls(salon, played)) <= MAX_RECORDED_CALLS


@pytest.fixture
async def salon(
    throwaway: Target, sessions: SessionFactory, auth_users: AuthUsers
) -> Salon:
    return Salon(throwaway, sessions, auth_users)


def test_the_pending_marker_matches_the_file() -> None:
    assert cassette().exists() != (NAME in PENDING_RECORDING), (
        f"pending={NAME in PENDING_RECORDING}, file exists={cassette().exists()}; "
        "whoever records the cassette empties PENDING_RECORDING in the same change"
    )


async def test_replay_the_recorded_booking_through_the_real_adapter(
    salon: Salon,
) -> None:
    if NAME in PENDING_RECORDING:
        pytest.skip(f"{NAME}.json is not recorded yet: `make record-simple` (T344)")
    transport = ReplayTransport(cassette())
    check(salon, await play(salon, replay_port(transport)))
    assert transport.requests_seen == len(transport._entries)
    assert len(transport._used) == len(transport._entries)


async def test_the_harness_runs_the_checks_on_hand_built_answers(salon: Salon) -> None:
    haircut = next(s for s in salon.document.services if s.name == "תספורת אישה")

    def said(text: str) -> Any:
        return scripted_reply(
            json.dumps(
                {
                    "outcome": "answered",
                    "text": text,
                    "choices": [],
                    "summary_stands": False,
                    "facts": [],
                },
                ensure_ascii=False,
            )
        )

    proposal = {
        "service_id": str(haircut.id),
        "start": "2026-12-06T11:00:00+02:00",
        "name": "מיכל לדוגמה",
        "phone": "050-000-0000",
        "team_member": "דנה",
    }
    port = ScriptedLLM(
        [
            asking(ToolCall(id="toolu_1", name="propose_booking", input=proposal)),
            said("אלה הפרטים"),
            asking(ToolCall(id="toolu_2", name="confirm_booking", input={})),
            said("בשמחה"),
        ],
        default_model=MODEL,
    )
    check(salon, await play(salon, port))
    assert port.remaining == 0


async def test_record_simple_cassette(
    request: pytest.FixtureRequest, salon: Salon
) -> None:
    """Records the conversation, once: real calls, Haiku only, under the cap."""
    if not recording_requested(request.config, RECORD_TEST):
        pytest.skip("opt-in: `make record-simple` makes the real calls")
    settings = load_llm_settings()  # the root .env: the key; the budget from the env
    assert settings.anthropic_api_key is not None, "no key: nothing was recorded"
    if settings.llm_run_budget_usd > RECORD_BUDGET_USD:
        pytest.fail(
            f"refusing to record: LLM_RUN_BUDGET_USD is above {RECORD_BUDGET_USD}; "
            "no call was made"
        )
    assert settings.llm_default_model == MODEL, "recording uses Haiku only"
    if cassette().exists():
        pytest.fail(
            f"refusing to record: {NAME}.json exists; delete it on purpose to "
            "re-record (one attempt, no retry loop); no call was made"
        )
    budget = Budget(settings.llm_run_budget_usd)
    transport = RecordTransport(cassette(), httpx2.AsyncHTTPTransport())
    port = build_claude_port(settings, transport=transport, budget=budget)
    played = await play(salon, port)
    print(
        f"SIMPLE RECORDING: {transport.requests_seen} real calls, "
        f"total cost ${budget.spent}"
    )
    assert transport.requests_seen <= MAX_RECORDED_CALLS
    assert budget.spent < RECORD_BUDGET_USD
    check(salon, played)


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
    monkeypatch.setattr(module, "recording_requested", lambda *_: True)
    monkeypatch.setattr(module.httpx2, "AsyncHTTPTransport", _NoCall)
    monkeypatch.setattr(module, "CASSETTES", tmp_path)

    def settings(budget: str) -> LLMSettings:
        return LLMSettings(
            anthropic_api_key=TEST_KEY, llm_run_budget_usd=Decimal(budget)
        )

    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("0.25"))
    with pytest.raises(pytest.fail.Exception, match="above 0.05"):
        await test_record_simple_cassette(request, salon)
    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("0.05"))
    cassette().write_text("{}", encoding="utf-8")
    with pytest.raises(pytest.fail.Exception, match="exists"):
        await test_record_simple_cassette(request, salon)
    assert salon.rows("select count(*) from public.conversations") == ["0"]

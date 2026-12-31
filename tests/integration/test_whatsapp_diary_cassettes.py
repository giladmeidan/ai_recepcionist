# ruff: noqa: F811 - the fixtures of `test_channel_tables.py` are imported by name
"""Our own diary, replayed through the real adapter, and the sessions that record it
(T352 step 5, T353 step 5).

    diary_booking   a haircut with מיכל on Tuesday at 10:00: she looks in the diary,
                    asks "מה אורך השיער?", reads the booking back with מיכל's name,
                    and books on the yes, with the answer kept beside the appointment
    diary_change    a haircut she booked for the customer in an earlier chat: moved to
                    12:00 after a yes, then cancelled after another, neither yes with
                    a model call

The same player as the `--set diary` eval (`scripts/whatsapp_evals.py`'s `Play` and
`scripts/diary_evals.py`'s `Diary`), on the demo salon of `make demo-salon` published to
a throwaway database, with the diary seeded again before every play. The clock is fixed.
Invented people and a number of zeros. Everything about the pending marker and the
recording is `test_whatsapp_cassettes.py`'s.

RECORDING. `make record-diary` (the booking, about 6 calls) and `make
record-diary-change` (the move and the cancellation, about 4), each `LLM_RECORD=1`,
`LLM_RUN_BUDGET_USD=0.25`, its test named, the orchestrator's go: real Haiku calls, one
attempt, no retry. Whoever records takes the name out of `PENDING_RECORDING` in the
same change."""

import json
import os
import sys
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
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.test_businesses import AuthUsers, Target
from tests.integration.test_channel_tables import built, throwaway  # noqa: F401
from tests.integration.test_receptionist_cassettes import Salon, replay_port
from tests.integration.test_whatsapp_cassettes import (  # noqa: F401
    CASSETTES,
    CLOCK,
    MODEL,
    PHONE,
    RECORD_BUDGET_USD,
    TEST_KEY,
    WE,
    _NoCall,
    answer,
    engine,
    load_script,
    sessions,
)
from tests.support.throwaway_db import JobPrincipal

pytestmark = pytest.mark.anyio

load_script("booking_evals")  # `diary_evals` imports it by name
DE: Any = load_script("diary_evals")

RECORD_TEST = "test_record_diary_cassette"
MAX_RECORDED_CALLS = 10
NAME = "diary_booking"
CHANGE = "diary_change"
CHANGE_TEST = "test_record_diary_change_cassette"
PENDING_RECORDING: frozenset[str] = frozenset({CHANGE})
QUESTION = "מה אורך השיער?"
TURNS = [
    "אפשר תספורת אישה אצל מיכל ביום שלישי ב-10:00? שמי תמר לוי",
    "השיער שלי ארוך",
    "כן",
]
TEAM = [
    {
        "name": name,
        "services": ["תספורת אישה"],
        "days": [0, 1, 2, 3, 4],
        "from": "09:00",
        "to": "17:00",
    }
    for name in ("דנה", "מיכל")
]
# 2026-12-08 is the Tuesday after the fixed clock (Thursday 2026-12-03).
START = "2026-12-08 10:00"
# The change's clock is years ahead: the database's own policy asks its own clock
# whether the appointment is still to come. Sunday 2037-01-11, 10:00 in Israel.
CHANGE_CLOCK = datetime(2037, 1, 11, 8, 0, tzinfo=UTC)
CHANGE_TURNS = [
    "אפשר להזיז את התור שלי ביום שלישי לשעה 12:00?",
    "כן",
    "בעצם תבטלי את התור בבקשה",
    "כן",
]
BOOKED = {
    "person": "מיכל",
    "day": "2037-01-13",
    "from": "10:00",
    "service": "תספורת אישה",
    "name": "תמר לוי",
}


def cassette(name: str = NAME) -> Path:
    return CASSETTES / f"{name}.json"


class Rig:
    """The demo salon on our own diary, with a simulated WhatsApp connection."""

    def __init__(self, salon: Salon, engine: AsyncEngine, job_role: str) -> None:
        self.salon = salon
        for service in salon.document.services:
            if service.duration_minutes:
                salon.target.sql(
                    "insert into public.services (business_id, id, name, "
                    f"duration_minutes) values ('{salon.business}', '{service.id}', "
                    f"$n${service.name}$n$, {service.duration_minutes})"
                )
        (made,) = salon.target.sql(
            "insert into public.channel_connections (business_id, channel, provider, "
            f"provider_account_id) values ('{salon.business}', 'whatsapp', "
            f"'whatsapp_cloud', 'acc-{uuid.uuid4().hex[:8]}') returning id"
        )
        self.world = WE.world_of(
            engine, salon.business, uuid.UUID(made), job_role=job_role
        )

    async def play(self, port: SinkBinder) -> tuple[list[Any], list[Any]]:
        """The chat's turns and what it left in the diary."""
        diary = DE.Diary(
            self.salon.business,
            DE.checked_world({"questions": [QUESTION]}, TEAM),
            self.salon.document,
            self.salon.scope,
            self.salon.target.sql,
        )
        await diary.prepare(PHONE)
        calendar = await diary.calendar(
            lambda: self.world.scope.side(self.salon.business)
        )
        play = WE.Play(
            self.world,
            PHONE,
            WE.MessagingCapabilities(),
            CLOCK,
            calendar,
            self.salon.document,
        )
        for batch in WE.parse_batches(TURNS):
            assert await play.batch(batch, port), play.problem
        _, views = await play.read()
        return views, await diary.appointments()

    async def play_change(self, port: SinkBinder) -> tuple[list[Any], list[Any]]:
        """The chat that moves and cancels, and what the diary holds of the one."""
        diary = DE.Diary(
            self.salon.business,
            DE.checked_world({"booked": [BOOKED]}, TEAM),
            self.salon.document,
            self.salon.scope,
            self.salon.target.sql,
        )
        await diary.prepare(PHONE)
        calendar = await diary.calendar(
            lambda: self.world.scope.side(self.salon.business)
        )
        play = WE.Play(
            self.world,
            PHONE,
            WE.MessagingCapabilities(),
            CHANGE_CLOCK,
            calendar,
            self.salon.document,
        )
        await diary.seed_booked(play, calendar)
        for batch in WE.parse_batches(CHANGE_TURNS):
            assert await play.batch(batch, port), play.problem
        _, views = await play.read()
        return views, await diary.held()


@pytest.fixture
async def rig(
    throwaway: Target,
    sessions: SessionFactory,
    auth_users: AuthUsers,
    engine: AsyncEngine,
    built: tuple[str, JobPrincipal],
) -> AsyncIterator[Rig]:
    yield Rig(Salon(throwaway, sessions, auth_users), engine, built[1].role)


def check(played: tuple[list[Any], list[Any]]) -> None:
    """One appointment, with מיכל at 10:00, made on the yes, her answer kept."""
    turns, appointments = played
    assert len(turns) == 3
    for turn in turns:
        assert turn.state == "replied" and turn.reply is not None, turn.failure_code
    assert turns[0].actions == turns[1].actions == [], "something was done too early"
    assert turns[2].reply.outcome == "booked"
    (action,) = turns[2].actions
    assert (action.tool, action.result) == ("create_booking", "booked")
    (made,) = appointments
    assert (made.person, made.start, made.status) == ("מיכל", START, "booked")
    ((asked, kept),) = made.answers
    assert asked == QUESTION and kept is not None and "ארוך" in kept


def check_change(played: tuple[list[Any], list[Any]]) -> None:
    """Moved on the first yes, cancelled on the second, and only then."""
    turns, (held,) = played
    assert len(turns) == 4
    for turn in turns:
        assert turn.state == "replied" and turn.reply is not None, turn.failure_code
    assert [[(a.tool, a.result) for a in t.actions] for t in turns] == [
        [],
        [("change_booking", "moved")],
        [],
        [("change_booking", "cancelled")],
    ]
    assert (held.status, held.change) == ("cancelled", "cancelled")
    assert (held.person, held.start) == ("מיכל", "2037-01-13 12:00")


@pytest.mark.parametrize("name", [NAME, CHANGE])
def test_the_pending_marker_matches_the_file(name: str) -> None:
    assert cassette(name).exists() != (name in PENDING_RECORDING), (
        f"pending={name in PENDING_RECORDING}, file exists={cassette(name).exists()}; "
        "whoever records the cassette empties PENDING_RECORDING in the same change"
    )


async def test_replay_the_recorded_change_through_the_real_adapter(rig: Rig) -> None:
    if CHANGE in PENDING_RECORDING:
        pytest.skip(
            f"the cassette {CHANGE}.json is not recorded yet (`make "
            "record-diary-change`, the orchestrator's go); in PENDING_RECORDING"
        )
    transport = ReplayTransport(cassette(CHANGE))
    check_change(await rig.play_change(replay_port(transport)))
    assert transport.requests_seen == len(transport._entries)
    assert len(transport._used) == len(transport._entries)


async def test_replay_the_recorded_booking_through_the_real_adapter(rig: Rig) -> None:
    if NAME in PENDING_RECORDING:
        pytest.skip(
            f"the cassette {NAME}.json is not recorded yet (`make record-diary`, the "
            "orchestrator's go); in PENDING_RECORDING"
        )
    transport = ReplayTransport(cassette())
    check(await rig.play(replay_port(transport)))
    assert transport.requests_seen == len(transport._entries)
    assert len(transport._used) == len(transport._entries)


# --- the harness itself, with hand-built answers (no key, no recording) ---------------


def hand_built_answers(rig: Rig) -> list[httpx2.Response]:
    haircut = str(
        next(s.id for s in rig.salon.document.services if s.name == "תספורת אישה")
    )

    def reply(text: str, outcome: str) -> str:
        return json.dumps(
            {"outcome": outcome, "text": text, "choices": [], "facts": []},
            ensure_ascii=False,
        )

    look = {
        "service_id": haircut,
        "from_date": "2026-12-08",
        "to_date": None,
        "person": "מיכל",
    }
    book = {
        "service_id": haircut,
        "start": "2026-12-08T10:00:00+02:00",
        "name": "תמר לוי",
        "phone": None,
        "person": "מיכל",
        "answers": [{"question": QUESTION, "answer": "השיער שלי ארוך"}],
    }
    asked = {k: v for k, v in book.items() if k != "answers"}
    return [
        answer(tool=("toolu_01", "check_availability", look)),
        answer(reply(QUESTION, "clarify")),
        answer(tool=("toolu_03", "propose_booking", asked)),
        answer(reply("תודה.", "clarify")),
        answer(tool=("toolu_02", "create_booking", book)),
        answer(reply("נקבע: שלישי 8.12 בשעה 10:00 אצל מיכל.", "booked")),
    ]


async def test_the_harness_records_and_replays_the_same_requests(
    rig: Rig, tmp_path: Path
) -> None:
    """The fixed clock and a diary seeded again give the same requests twice."""
    served = iter(hand_built_answers(rig))
    recorded_to = tmp_path / f"{NAME}.json"
    recording = RecordTransport(
        recorded_to, httpx2.MockTransport(lambda request: next(served))
    )
    first = await rig.play(replay_port(recording))
    check(first)
    assert next(served, None) is None  # six calls, no more and no fewer
    replaying = ReplayTransport(recorded_to)
    again = await rig.play(replay_port(replaying))
    check(again)
    assert len(replaying._used) == len(replaying._entries)
    assert [t.reply for t in again[0]] == [t.reply for t in first[0]]


def change_answers() -> list[httpx2.Response]:
    def reply(text: str) -> str:
        return json.dumps(
            {"outcome": "clarify", "text": text, "choices": [], "facts": []},
            ensure_ascii=False,
        )

    move = {
        "number": 1,
        "change": "move",
        "start": "2037-01-13T12:00:00+02:00",
        "person": None,
    }
    cancel = {"number": 1, "change": "cancel", "start": None, "person": None}
    return [
        answer(tool=("toolu_11", "propose_change", move)),
        answer(reply("בשמחה.")),
        answer(tool=("toolu_12", "propose_change", cancel)),
        answer(reply("אין בעיה.")),
    ]


async def test_the_harness_records_and_replays_the_same_change(
    rig: Rig, tmp_path: Path
) -> None:
    served = iter(change_answers())
    recorded_to = tmp_path / f"{CHANGE}.json"
    recording = RecordTransport(
        recorded_to, httpx2.MockTransport(lambda request: next(served))
    )
    first = await rig.play_change(replay_port(recording))
    check_change(first)
    assert next(served, None) is None  # four calls: neither yes asked the model
    replaying = ReplayTransport(recorded_to)
    again = await rig.play_change(replay_port(replaying))
    check_change(again)
    assert len(replaying._used) == len(replaying._entries)
    assert [t.reply for t in again[0]] == [t.reply for t in first[0]]


# --- recording (opt-in: `make record-diary`, `make record-diary-change`) --------------


def recording_requested(config: pytest.Config, test: str = RECORD_TEST) -> bool:
    keyword = str(config.getoption("keyword", "") or "")
    named = test in keyword or any(test in arg for arg in config.args)
    return os.environ.get("LLM_RECORD") == "1" and named


def recording_port(name: str) -> tuple[Any, Any, Any]:
    """The real port for one recording, or a refusal before any call."""
    settings = load_llm_settings()  # the root .env: the key; the budget from the env
    assert settings.anthropic_api_key is not None, "no key: nothing was recorded"
    if settings.llm_run_budget_usd > RECORD_BUDGET_USD:
        pytest.fail(
            f"refusing to record: LLM_RUN_BUDGET_USD is above {RECORD_BUDGET_USD}; "
            "no call was made"
        )
    assert settings.llm_default_model == MODEL, "recording uses Haiku only"
    if name not in PENDING_RECORDING:
        pytest.fail(
            "refusing to record: the cassette is not in PENDING_RECORDING; to "
            "re-record it, delete it and name it there on purpose; no call was made"
        )
    if cassette(name).exists():
        pytest.fail(
            f"refusing to record: {name} exists; delete it on purpose to re-record "
            "(one attempt, no retry loop); no call was made"
        )
    budget = Budget(settings.llm_run_budget_usd)
    transport = RecordTransport(cassette(name), httpx2.AsyncHTTPTransport())
    port = build_claude_port(settings, transport=transport, budget=budget)
    return port, transport, budget


def recorded(transport: Any, budget: Any) -> None:
    print(
        f"DIARY RECORDING: {transport.requests_seen} real calls, "
        f"total cost ${budget.spent}"
    )
    assert transport.requests_seen <= MAX_RECORDED_CALLS
    assert budget.spent < RECORD_BUDGET_USD


async def test_record_diary_cassette(request: pytest.FixtureRequest, rig: Rig) -> None:
    """Records the booking, once: real calls, Haiku only, under the cap."""
    if not recording_requested(request.config):
        pytest.skip("opt-in: `make record-diary` makes the real calls")
    port, transport, budget = recording_port(NAME)
    played = await rig.play(port)
    recorded(transport, budget)
    check(played)


async def test_record_diary_change_cassette(
    request: pytest.FixtureRequest, rig: Rig
) -> None:
    """Records the move and the cancellation, once, the same way."""
    if not recording_requested(request.config, CHANGE_TEST):
        pytest.skip("opt-in: `make record-diary-change` makes the real calls")
    port, transport, budget = recording_port(CHANGE)
    played = await rig.play_change(port)
    recorded(transport, budget)
    check_change(played)


async def test_the_recording_refuses_a_high_budget_and_an_existing_cassette(
    request: pytest.FixtureRequest,
    rig: Rig,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    module = sys.modules[__name__]
    monkeypatch.setattr(module, "recording_requested", lambda *a: True)
    monkeypatch.setattr(module.httpx2, "AsyncHTTPTransport", _NoCall)
    monkeypatch.setattr(module, "CASSETTES", tmp_path)

    def settings(budget: str) -> LLMSettings:
        return LLMSettings(
            anthropic_api_key=TEST_KEY, llm_run_budget_usd=Decimal(budget)
        )

    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("1.00"))
    with pytest.raises(pytest.fail.Exception, match="above 0.25"):
        await test_record_diary_cassette(request, rig)
    monkeypatch.setattr(module, "load_llm_settings", lambda: settings("0.25"))
    monkeypatch.setattr(module, "PENDING_RECORDING", frozenset())
    with pytest.raises(pytest.fail.Exception, match="not in PENDING_RECORDING"):
        await test_record_diary_cassette(request, rig)
    monkeypatch.setattr(module, "PENDING_RECORDING", frozenset({NAME}))
    (tmp_path / f"{NAME}.json").write_text("{}", encoding="utf-8")
    with pytest.raises(pytest.fail.Exception, match="exists"):
        await test_record_diary_cassette(request, rig)
    monkeypatch.setattr(module, "PENDING_RECORDING", frozenset())
    with pytest.raises(pytest.fail.Exception, match="not in PENDING_RECORDING"):
        await test_record_diary_change_cassette(request, rig)
    assert rig.salon.rows("select count(*) from public.conversations") == ["0"]

"""The receptionist's recorded conversations, replayed through the real adapter, and the
one session that records them (T105 step 3, criteria 9, 12 and 14; T301 step 4).

THREE CONVERSATIONS, real calls on Haiku (cap `MAX_RECORDED_CALLS`), once:

    receptionist_price    "how much is a women's haircut" (a fixed price, with its
                          fact), then "and a blow-dry, does it include a wash?" (a
                          "from" price) in the same chat, so the prompt cache is read
                          (two calls)
    receptionist_message  a customer asks for a call back about hair extensions (the
                          answer asks for name and phone: one call), then gives them (a
                          tool call, then the answer after it: two calls, a tool loop)
    receptionist_booking  a haircut on Sunday in the local demo calendar (T301): she
                          looks at the free times (a tool call, then the answer with
                          the times as choices), the customer picks one, gives a name
                          and a phone, she calls for the summary code writes (T386),
                          and books after the yes to it (a tool call, then the answer)

THE DEMO SALON is the data file of `make demo-salon`, compiled in memory
(`tests/support/demo_document.py`), published as `postgres` to a throwaway database; the
clock is fixed, and so is the calendar: the demo calendar of `make start`, whose busy
times follow that clock. Each turn runs the real `run_turn` with the real Claude
adapter over a replay transport, so the request (prompt, tools, thinking blocks,
tool results) must be
byte for byte what the recording saw, and the stream, the tool loop and the rows are the
real ones. Only fictional customers: a name that says "example" and a number of zeros.

IF A CHECK FAILS AFTER THE CALLS, THE CASSETTES STAY. `RecordTransport` writes the
cassette after every answer (atomically), and the checks run after both conversations
were recorded, so a wrong `check_*` costs nothing more: empty `PENDING_RECORDING`, fix
the check, and the replay tests run the same checks from the files with no key and no
network (`test_a_failing_check_after_the_calls_keeps_the_cassettes` shows it).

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

import json
import os
import re
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from aibos_api.core.db import SessionFactory
from aibos_api.modules.integrations.availability import Interval, free_slots
from aibos_api.modules.integrations.demo_calendar import DemoCalendar
from aibos_api.modules.integrations.zones import business_zone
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
from aibos_api.modules.tools import opening_hours_of
from pydantic import SecretStr

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed
from tests.integration.test_receptionist_turn import (
    engine,
    scope_for,
    sessions,
    throwaway,
    throwaway_db,
)
from tests.support.booking_world import NO_RULE
from tests.support.demo_document import demo_document
from tests.support.sse import streamed

__all__ = ["engine", "sessions", "throwaway", "throwaway_db"]

pytestmark = pytest.mark.anyio

MODEL = "claude-haiku-5-5"
CASSETTES = Path(__file__).resolve().parent / "cassettes" / "receptionist"
RECORD_TEST = "test_record_receptionist_cassettes"
RECORD_BUDGET_USD = Decimal("0.25")
# Fourteen calls were recorded (two; one and two with the tool; booking: two in each of
# its four turns but the first, and three in the last, because she reads the calendar
# again every turn: no slot is kept between turns). T386 adds the call for the summary;
# three more are room.
MAX_RECORDED_CALLS = 18
# 08:00 UTC is 10:00 in the salon's zone on this date; the same instant for every turn.
CLOCK = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)

PRICE = "receptionist_price"
MESSAGE = "receptionist_message"
BOOKING = "receptionist_booking"
CASSETTE_NAMES = (PRICE, MESSAGE, BOOKING)
SCENARIOS: dict[str, tuple[str, ...]] = {
    PRICE: ("היי כמה עולה תספורת נשים אצלכם?", "ופן? זה כולל חפיפה?"),
    MESSAGE: (
        "אפשר שדנה תחזור אליי בקשר לתוספות שיער?",
        "יעל לדוגמה, 050-000-0000",
    ),
    # 2026-12-06 is the Sunday after the fixed clock (Thursday 2026-12-03).
    BOOKING: (
        "אפשר תור לתספורת אישה ביום ראשון?",
        "ב-11:00",
        "מיכל לדוגמה, 050-000-0000",
        "כן, תקבעי",
    ),
}
SUNDAY = date(2026, 12, 6)
# The cassettes that are not recorded yet: none since 2026-12-03. A new conversation, or
# one whose prompt changed, is named here until it is recorded. T301 review: the prompt
# became `receptionist-v5`, so the three cassettes of v4 were deleted and re-recorded;
# T301 eval review: `receptionist-v6` (the history holds what each look at the calendar
# found), so the three cassettes of v5 were deleted; `receptionist-v7` (a conditional
# "book me if there is room" is not a yes) deleted the three of v6. The orchestrator
# records them (`make record-receptionist`) and empties this set in the same change.
# T313: `receptionist-v9` (two lines and a clause of RULES) deleted the three of v8;
# the review's rewording of rule 10, and round 2's three clauses, deleted the three of
# v9's earlier recordings. T330: `receptionist-v10` (two sentences of RULES changed,
# four added, `EARLIER_HEAD`) deleted the three of v9 again. T343: `receptionist-v11`
# (rule 11, six cuts, a sentence on `check_availability`) deleted the three of v10,
# and they were recorded again in the same change. T386: `receptionist-v12` (code
# writes the summary of a booking, and `create_booking` is shown only after it) deleted
# the three of v11, and they were recorded again in the same change.
# T395: `receptionist-v13` (she names what speaks against a booking first) deleted
# the three of v12.
PENDING_RECORDING: frozenset[str] = frozenset({PRICE, MESSAGE, BOOKING})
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
            f"('{made}', '{self.business}', 1, {self.document.schema_version}, "
            f"$doc${written}$doc$::jsonb, "
            f"'{content_hash_of(written)}', {len(written)}, '{self.user}'); "
            "insert into public.active_snapshots (business_id, snapshot_id) "
            f"values ('{self.business}', '{made}')"
        )
        self.scope = scope_for(sessions, self.user)
        self.calendar = DemoCalendar(lambda: CLOCK)

    async def play(self, name: str, port: SinkBinder) -> Played:
        # The calendar behind booking: the demo one, its busy times follow the clock,
        # and no event of an earlier play (a replay must meet what the recording met).
        self.calendar = DemoCalendar(lambda: CLOCK)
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
                calendar=self.calendar,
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


def reply_text(turn: TurnView) -> str:
    assert turn.reply is not None, turn.failure_code
    return "".join(p.text for p in turn.reply.parts if p.type == "text")


def says_starting_price(text: str, amount: str) -> bool:
    """A price that starts at `amount` and is not presented as the whole price. It
    tolerates the ways a model words that: "החל מ-90", "מ־₪90", "starting at 90"."""
    return amount in text and bool(
        re.search(r"החל\s*מ|מ\s*[-־–]\s*₪?\s*" + amount + r"|starting|from", text)
    )


def llm_calls(salon: Salon, played: Played) -> list[list[int]]:
    """input, cache creation, cache read and output tokens of each call, in order."""
    rows = salon.rows(
        "select input_tokens || ',' || cache_creation_tokens || ',' || "
        "cache_read_tokens || ',' || output_tokens || ',' || "
        "(outcome = 'ok')::int from public.llm_calls "
        f"where conversation_id = '{played.conversation}' order by created_at"
    )
    calls = [[int(n) for n in row.split(",")] for row in rows]
    assert all(call[4] == 1 for call in calls), "a call did not end ok"
    return calls


def check_price(salon: Salon, played: Played) -> dict[str, Any]:
    """A fixed price with its fact; then a "from" price, not said as the whole price;
    the second turn reads the cache; no tool is used."""
    first, second = played.turns
    assert first.state == "replied" and first.reply is not None, first.failure_code
    assert first.reply.outcome == "answered"
    index = entry_index(salon.document)
    haircut = next(k for k, e in index.items() if ("name", "תספורת אישה") in e.fields)
    blow_dry = next(k for k, e in index.items() if ("name", "פן") in e.fields)
    assert haircut in [f.key for f in first.reply.facts]
    assert any(f.fields["name"] == "תספורת אישה" for f in first.facts_used)
    text = reply_text(first)
    assert "120" in text
    # The text reached the page and ended as the stored reply.
    heard = played.heard[0].texts
    assert heard and heard[-1] == text
    assert second.state == "replied" and second.reply is not None, second.failure_code
    assert second.reply.outcome == "answered"
    assert blow_dry in [f.key for f in second.reply.facts]
    assert says_starting_price(reply_text(second), "90"), reply_text(second)
    assert salon.rows(
        "select count(*) from public.tool_invocations "
        f"where conversation_id = '{played.conversation}'"
    ) == ["0"]
    calls = llm_calls(salon, played)
    assert len(calls) == 2
    first_call, second_call = calls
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
    """A message about hair extensions, collected over two turns: nothing is done at
    the first, one row at the second, the claim after it, and the customer's words
    (name, E.164 phone, the topic) in the row."""
    first, second = played.turns
    assert first.state == "replied" and first.reply is not None, first.failure_code
    assert first.reply.outcome not in ("message_taken", "handed_off")
    assert first.actions == [], "a message was taken before the customer gave a number"
    assert second.state == "replied" and second.reply is not None, second.failure_code
    assert second.reply.outcome == "message_taken"
    (action,) = second.actions
    assert (action.tool, action.result, action.repeat) == (
        "take_message",
        "message_taken",
        False,
    )
    rows = salon.rows(
        "select customer_name || '|' || phone || '|' || message "
        "from public.messages_taken "
        f"where conversation_id = '{played.conversation}'"
    )
    (taken,) = rows
    name, phone, message = taken.split("|", 2)
    assert "יעל" in name and phone == "+972500000000"
    assert "תוספות" in message or "שיער" in message, "the topic is not in the message"
    # The claim came after the row: the stream's action is the row, and the text that
    # follows is the answer.
    heard = played.heard[1]
    assert [a.result_id for a in heard.actions] == [action.result_id]
    text = reply_text(second)
    assert heard.texts and heard.texts[-1] == text
    calls = llm_calls(salon, played)
    assert 3 <= len(calls) <= 4  # one for the first turn, a tool call and the answer


def offered_times(turn: TurnView, *, choices_only: bool = False) -> set[str]:
    """The `HH:MM` times a reply writes, in its choices (and its text unless
    `choices_only`)."""
    assert turn.reply is not None
    found: set[tuple[str, str]] = set()
    for part in turn.reply.parts:
        if part.type == "text" and choices_only:
            continue
        labels = [part.text] if part.type == "text" else [o.label for o in part.options]
        for label in labels:
            found |= set(re.findall(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", label))
    return {f"{int(h):02d}:{m}" for h, m in found}


async def free_times_of_sunday(salon: Salon) -> set[str]:
    """What the availability function says is free on the Sunday, from a calendar with
    none of the events of the conversation: the only times the reply may offer."""
    zone = business_zone("Asia/Jerusalem")
    haircut = next(s for s in salon.document.services if s.name == "תספורת אישה")
    begin = datetime(2026, 12, 6, tzinfo=zone).astimezone(UTC)
    busy = await DemoCalendar(lambda: CLOCK).free_busy(begin, begin.replace(day=7))
    found = free_slots(
        hours=opening_hours_of(salon.document.hours),
        busy=[Interval(b.start, b.end) for b in busy],
        duration_minutes=haircut.duration_minutes,
        zone=zone,
        now=CLOCK,
        first_day=SUNDAY,
        last_day=SUNDAY,
    )
    return {f"{s:%H:%M}" for s in found}


async def check_booking(salon: Salon, played: Played) -> None:
    """A haircut on Sunday, over four turns: she looks (no row), offers only times the
    calendar has free, asks for the name and the phone and for the yes, and books after
    the yes: one row, one event, the action and the outcome of the last turn."""
    first, second, third, last = played.turns
    for turn in (first, second, third, last):
        assert turn.state == "replied" and turn.reply is not None, turn.failure_code
    for turn in (first, second, third):
        assert turn.reply is not None
        assert turn.reply.outcome not in ("booked", "message_taken", "handed_off")
        assert turn.actions == [], "something was done before the yes"
    free = await free_times_of_sunday(salon)
    assert free, "the demo calendar has no free time on the Sunday"
    shown = offered_times(first, choices_only=True)
    assert shown and shown <= free, f"offered {shown}, free {sorted(free)}"
    assert last.reply is not None and last.reply.outcome == "booked"
    (action,) = last.actions
    assert (action.tool, action.result, action.repeat) == (
        "create_booking",
        "booked",
        False,
    )
    rows = salon.rows(
        "select service_name || '|' || (starts_at at time zone 'Asia/Jerusalem')"
        " || '|' || customer_name || '|' || phone from public.bookings "
        f"where conversation_id = '{played.conversation}'"
    )
    (booked,) = rows
    service, starts, name, phone = booked.split("|")
    assert service == "תספורת אישה" and "מיכל" in name and phone == "+972500000000"
    assert starts.startswith("2026-12-06 11:00"), starts
    assert len(salon.calendar.events) == 1
    # The yes was asked for before it was given: the third reply holds the five details.
    assert "11:00" in offered_times(third)
    heard = played.heard[3]
    assert [a.result_id for a in heard.actions] == [action.result_id]
    assert heard.texts and heard.texts[-1] == reply_text(last)
    # Nine were recorded before T386 (she reads the calendar again on every turn after
    # the first); the call for the summary is one more.
    assert 7 <= len(llm_calls(salon, played)) <= 11


async def check(salon: Salon, name: str, played: Played) -> None:
    if name == PRICE:
        check_price(salon, played)
    elif name == MESSAGE:
        check_message(salon, played)
    else:
        await check_booking(salon, played)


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
    """Answers shaped like what the model would say, in the order of the three
    conversations (twelve calls). Not recordings. The real `check_*` functions run on
    what they produce, so a wrong check is found before the paid calls."""
    index = entry_index(salon.document)
    haircut = next(k for k, e in index.items() if ("name", "תספורת אישה") in e.fields)
    blow_dry = next(k for k, e in index.items() if ("name", "פן") in e.fields)
    haircut_id = str(
        next(s.id for s in salon.document.services if s.name == "תספורת אישה")
    )
    booking = {
        "service_id": haircut_id,
        "start": "2026-12-06T11:00:00+02:00",
        "name": "מיכל לדוגמה",
        "phone": "050-000-0000",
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
        streamed(reply("תספורת נשים עולה ₪120.", "answered", [haircut])),
        streamed(
            reply(
                "פן עולה החל מ-₪90, לפי אורך השיער. החפיפה כלולה.",
                "answered",
                [blow_dry],
            ),
            cache_read=2900,
        ),
        streamed(
            reply(
                "בטח. מה השם שלך ומה מספר הטלפון?",
                "clarify",
                [],
            )
        ),
        streamed(
            thinking=("THINK-SENTINEL", "SIGNATURE-SENTINEL"),
            tool=(
                "toolu_01",
                "take_message",
                {
                    "name": "יעל לדוגמה",
                    "phone": "050-000-0000",
                    "message": "לחזור אליה בנוגע לתוספות שיער",
                },
            ),
        ),
        streamed(reply("רשמתי, דנה תחזור אלייך.", "message_taken", [])),
        # the booking: she looks, offers times, asks for the details, asks for the
        # summary, writes under it, books after the yes, and says so
        streamed(
            thinking=("THINK-SENTINEL", "SIGNATURE-SENTINEL"),
            tool=(
                "toolu_02",
                "check_availability",
                {"service_id": haircut_id, "from_date": "2026-12-06"},
            ),
        ),
        streamed(
            reply(
                "ביום ראשון יש מקום. איזו שעה נוחה?",
                "clarify",
                [haircut],
                ["ראשון 6.12, 11:00", "ראשון 6.12, 12:00"],
            )
        ),
        streamed(reply("מצוין. מה השם והטלפון?", "clarify", [])),
        streamed(
            thinking=("THINK-SENTINEL", "SIGNATURE-SENTINEL"),
            tool=("toolu_03", "propose_booking", {**NO_RULE, **booking}),
        ),
        streamed(reply("תודה.", "clarify", [])),
        streamed(
            thinking=("THINK-SENTINEL", "SIGNATURE-SENTINEL"),
            tool=("toolu_04", "create_booking", booking),
        ),
        streamed(reply("התור נקבע: ראשון 6.12 בשעה 11:00.", "booked", [haircut])),
    ]


async def test_the_harness_records_and_replays_the_same_requests(
    salon: Salon, tmp_path: Path
) -> None:
    """The fixed clock and the in-memory demo salon give the same requests twice, so a
    recording replays: here with hand-built answers standing in for the provider. The
    real checks run on what the harness played, in both directions."""
    answers = hand_built_answers(salon)
    recorded_to = {name: tmp_path / f"{name}.json" for name in CASSETTE_NAMES}
    served = iter(answers)
    recorded: dict[str, Played] = {}
    for name in CASSETTE_NAMES:
        transport = RecordTransport(
            recorded_to[name], httpx2.MockTransport(lambda request: next(served))
        )
        recorded[name] = await salon.play(name, replay_port(transport))
        await check(salon, name, recorded[name])
    assert next(served, None) is None  # twelve calls, no more and no fewer
    stored = "".join(p.read_text(encoding="utf-8") for p in recorded_to.values())
    assert "THINK-SENTINEL" not in stored and "SIGNATURE-SENTINEL" not in stored
    assert "scrubbed" in stored  # the tool loop's thinking, scrubbed in both directions
    assert '"stream": true' in stored
    # A second run, from the cassettes alone, needs every recorded request and no more,
    # and passes the same checks.
    for name in CASSETTE_NAMES:
        replaying = ReplayTransport(recorded_to[name])
        again = await salon.play(name, replay_port(replaying))
        assert len(replaying._used) == len(replaying._entries)
        assert [t.reply for t in again.turns] == [t.reply for t in recorded[name].turns]
        await check(salon, name, again)
    # The tool loop on the harness: a row, an action, and a reply that follows it.
    (turn_1, turn_2) = recorded[MESSAGE].turns
    assert turn_1.actions == [] and turn_2.reply is not None
    assert turn_2.reply.outcome == "message_taken"
    assert [a.tool for a in recorded[MESSAGE].heard[1].actions] == ["take_message"]


@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("פן עולה החל מ-₪90, לפי האורך", True),
        ("פן עולה החל מ־90 שקלים", True),
        ("הפן מתחיל ב-₪90", False),  # no "from": it would read as the whole price
        ("פן עולה 90 שקלים", False),
        ("blow-dry starts from 90", True),
        ("החל מ-₪120", False),  # not the amount asked about
    ],
)
def test_a_starting_price_is_one_the_text_says_starts_there(
    text: str, ok: bool
) -> None:
    assert says_starting_price(text, "90") is ok


async def test_a_failing_check_after_the_calls_keeps_the_cassettes(
    request: pytest.FixtureRequest,
    salon: Salon,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """If a check fails after the paid calls, the cassettes are on disk (they are
    written after every answer), `PENDING_RECORDING` is the only thing left to change,
    and a repaired check passes on replay with no key and no network."""
    import sys

    module = sys.modules[__name__]
    answers = iter(hand_built_answers(salon))
    monkeypatch.setattr(module, "recording_requested", lambda config: True)
    monkeypatch.setattr(module, "CASSETTES", tmp_path)
    monkeypatch.setattr(
        module.httpx2,
        "AsyncHTTPTransport",
        lambda: httpx2.MockTransport(lambda request: next(answers)),
    )
    monkeypatch.setattr(
        module,
        "load_llm_settings",
        lambda: LLMSettings(
            anthropic_api_key=TEST_KEY, llm_run_budget_usd=Decimal("0.25")
        ),
    )

    async def too_strict(salon: Salon, name: str, played: Played) -> None:
        raise AssertionError("a check that is wrong")

    real_check = module.check
    monkeypatch.setattr(module, "check", too_strict)
    with pytest.raises(AssertionError, match="wrong"):
        await test_record_receptionist_cassettes(request, salon)
    for name in CASSETTE_NAMES:
        assert (tmp_path / f"{name}.json").exists()
    # The repaired check, from the files alone.
    monkeypatch.setattr(module, "check", real_check)
    for name in CASSETTE_NAMES:
        transport = ReplayTransport(tmp_path / f"{name}.json")
        played = await salon.play(name, replay_port(transport))
        await module.check(salon, name, played)


# --- recording (opt-in: `make record-receptionist`)
# ----------------------------------------


def recording_requested(config: pytest.Config, test: str = RECORD_TEST) -> bool:
    """`LLM_RECORD=1` AND this test named on the command line: a variable left in a
    shell must never make `make integration` or `make verify` record."""
    keyword = str(config.getoption("keyword", "") or "")
    named = test in keyword or any(test in arg for arg in config.args)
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

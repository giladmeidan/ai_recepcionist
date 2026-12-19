"""What the page may see while a reply is written (T105 step 3, decisions 7 and 9).

`ReplyStreamer` reads the growing JSON of a model call and says what may go out: nothing
before the outcome is whole, nothing at all of a reply that claims an action no tool
confirmed, the stored reply's own cleaning of the text, and only when it changed. The
tool loop with a real database is `tests/integration/test_receptionist_routes.py`.
"""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from aibos_api.modules.llm import (
    InvalidOutput,
    LLMRequest,
    ScriptedLLM,
    ToolCall,
    scripted_reply,
)
from aibos_api.modules.receptionist import loop
from aibos_api.modules.receptionist.booking_words import Known, slot_of
from aibos_api.modules.receptionist.conversations import BegunTurn
from aibos_api.modules.receptionist.loop import (
    MAX_MODEL_CALLS,
    ReplyStreamer,
    UnconfirmedAction,
    converse,
    correction,
)
from aibos_api.modules.receptionist.models import ActionRecord, TurnOutput
from aibos_api.modules.receptionist.prompt import build_prompt
from aibos_api.modules.receptionist.replies import strip_markdown
from aibos_api.modules.receptionist.turn import failure_code
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.tools import ToolOutcome

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 3, 8, 0, tzinfo=UTC)


class Heard:
    """A `TurnSink` that keeps what it hears."""

    def __init__(self) -> None:
        self.texts: list[str] = []
        self.actions: list[ActionRecord] = []

    async def partial(self, text: str) -> None:
        self.texts.append(text)

    async def action(self, action: ActionRecord) -> None:
        self.actions.append(action)


def reply_json(
    text: str, outcome: str = "answered", facts: tuple[str, ...] = ("services/1",)
) -> str:
    return json.dumps(
        {"outcome": outcome, "text": text, "choices": [], "facts": list(facts)},
        ensure_ascii=False,
    )


def pieces(text: str, size: int = 5) -> tuple[str, ...]:
    return tuple(text[i : i + size] for i in range(0, len(text), size))


async def feed(streamer: ReplyStreamer, text: str, size: int = 5) -> None:
    for piece in pieces(text, size):
        await streamer.on_text(piece)


# --- the streamer on its own ----------------------------------------------------------


async def test_the_text_grows_to_the_whole_and_nothing_goes_before_the_outcome() -> (
    None
):
    heard = Heard()
    text = "תספורת אישה עולה 120 שקלים."
    streamer = ReplyStreamer(heard, set())
    full = reply_json(text)
    await streamer.on_text(full[:12])  # `{"outcome": "` : the outcome is not whole
    assert heard.texts == []
    await streamer.on_text(full[12:30])
    await feed(streamer, full[30:], 4)
    assert len(heard.texts) > 2  # more than one step
    assert heard.texts[-1] == text
    # Each message is the whole text so far: it only ever grows here.
    for earlier, later in zip(heard.texts, heard.texts[1:], strict=False):
        assert later.startswith(earlier) and later != earlier


async def test_a_claim_of_an_action_nobody_confirmed_is_held_back_whole() -> None:
    for outcome in ("message_taken", "handed_off", "booked", "lead_captured"):
        heard = Heard()
        streamer = ReplyStreamer(heard, set())
        await feed(streamer, reply_json("רשמתי את ההודעה שלך", outcome), 3)
        assert heard.texts == []  # not even in part
    # The same words, once a tool of this turn confirmed it, go out.
    heard = Heard()
    confirmed = {"message_taken"}
    await feed(ReplyStreamer(heard, confirmed), reply_json("רשמתי", "message_taken"), 3)
    assert heard.texts[-1] == "רשמתי"
    # A confirmed taking does not confirm a handoff, a booking or a lead (review Q6).
    for other in ("handed_off", "booked", "lead_captured"):
        heard = Heard()
        await feed(ReplyStreamer(heard, confirmed), reply_json("בוצע", other), 3)
        assert heard.texts == [], other
    # And each of the four goes out once its own tool confirmed it.
    for outcome in ("handed_off", "booked", "lead_captured"):
        heard = Heard()
        await feed(ReplyStreamer(heard, {outcome}), reply_json("בוצע", outcome), 3)
        assert heard.texts[-1] == "בוצע", outcome


async def test_the_outcome_is_judged_when_the_word_is_whole_not_before() -> None:
    """`message_taken` is held, and so is its start."""
    heard = Heard()
    streamer = ReplyStreamer(heard, set())
    await streamer.on_text('{"outcome": "message_')
    await streamer.on_text('taken", "text": "שלום')
    await streamer.on_text('", "choices": [], "facts": []}')
    assert heard.texts == []


async def test_what_is_sent_is_cleaned_like_the_stored_reply() -> None:
    heard = Heard()
    raw = "**תספורת** אישה עולה *120* שקלים\n- אפשר [לקבוע](https://x.example)"
    await feed(ReplyStreamer(heard, set()), reply_json(raw), 4)
    assert heard.texts[-1] == strip_markdown(raw)
    assert "**" not in heard.texts[-1] and "](" not in heard.texts[-1]
    assert not any("<" in t for t in heard.texts)


async def test_markup_only_says_nothing_and_a_repeat_is_not_sent_twice() -> None:
    heard = Heard()
    streamer = ReplyStreamer(heard, set())
    await feed(streamer, '{"outcome": "answered", "text": "```", "choices": []}', 7)
    assert heard.texts == []
    heard = Heard()
    streamer = ReplyStreamer(heard, set())
    full = reply_json("שלום")
    await feed(streamer, full, 3)
    await streamer.on_text("")  # nothing new: nothing sent
    assert heard.texts.count("שלום") == 1


async def test_text_that_is_not_json_or_has_no_known_outcome_is_never_sent() -> None:
    for broken in ("שלום, הנה תשובה", '{"outcome": "nonsense", "text": "x"}', "[1, 2]"):
        heard = Heard()
        await feed(ReplyStreamer(heard, set()), broken, 3)
        assert heard.texts == []


async def test_the_text_is_cut_at_the_length_a_stored_reply_may_have() -> None:
    heard = Heard()
    await feed(ReplyStreamer(heard, set()), reply_json("א" * 2600), 400)
    assert max(len(t) for t in heard.texts) == 2000


# --- the loop with a streaming model, no tools ----------------------------------------


def document() -> SnapshotDocument:
    return SnapshotDocument.model_validate(
        {
            "schema_version": 1,
            "business": {
                "name": "מספרת דנה",
                "category": "hair_salon",
                "time_zone": "Asia/Jerusalem",
            },
            "location": None,
            "hours": {"weekly": [], "dates": []},
            "services": [
                {
                    "id": str(uuid.UUID(int=7)),
                    "source": "owner",
                    "name": "תספורת אישה",
                    "description": None,
                    "price": {"kind": "fixed", "amount": "120.00", "currency": "ILS"},
                    "duration_minutes": None,
                }
            ],
            "employees": [],
            "policies": [],
            "faqs": [],
            "preferences": None,
        }
    )


def begun() -> BegunTurn:
    return BegunTurn(
        business_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        turn=1,
        snapshot_id=uuid.uuid4(),
        channel="playground",
        text="כמה עולה תספורת אישה?",
        contact_phone=None,
        contact_name=None,
    )


def no_scope() -> Any:
    raise AssertionError("no tool is called in these tests, so no scope is opened")


async def test_converse_streams_text_and_returns_the_verified_answer() -> None:
    text = "תספורת אישה עולה 120 שקלים."
    fake = ScriptedLLM([scripted_reply(reply_json(text))])
    heard = Heard()
    prompt = build_prompt(document(), [], "כמה עולה?", now=NOW)
    answer = await converse(
        no_scope, fake, begun(), prompt, permissions=frozenset(), sink=heard
    )
    output = answer.output
    assert answer.held_back == 0
    assert output.text == text and heard.texts[-1] == text and len(heard.texts) > 1
    assert fake.budget.reserved == 0


async def test_a_false_claim_is_never_streamed_and_the_second_try_is() -> None:
    claim = reply_json("רשמתי את ההודעה", "message_taken")
    honest = reply_json("אני לא יודעת, אפשר להשאיר הודעה.", "unknown", ())
    fake = ScriptedLLM([scripted_reply(claim), scripted_reply(honest)])
    heard = Heard()
    prompt = build_prompt(document(), [], "תרשמי הודעה", now=NOW)
    answer = await converse(
        no_scope, fake, begun(), prompt, permissions=frozenset(), sink=heard
    )
    output = answer.output
    assert answer.held_back == 1  # the false claim was held back once
    assert output.outcome == "unknown"
    # Nothing of the false claim, not a word; only the second answer.
    assert heard.texts and all("רשמתי" not in t for t in heard.texts)
    assert heard.texts[-1] == "אני לא יודעת, אפשר להשאיר הודעה."


# The F1 reply of the verifier: real Haiku answered "I want a person, not a bot" with no
# tool call and an empty text. It is well formed, so it must reach the loop (not fail in
# the port), be held back and be asked about once.
EMPTY_HANDOFF = '{"outcome":"handed_off","text":"","choices":[],"facts":[]}'


async def test_an_empty_text_is_held_back_and_the_correction_names_the_tool() -> None:
    honest = reply_json("אפשר להשאיר הודעה ונחזור אליכם.", "unknown", ())
    fake = ScriptedLLM([scripted_reply(EMPTY_HANDOFF), scripted_reply(honest)])
    heard = Heard()
    prompt = build_prompt(document(), [], "אני רוצה לדבר עם בן אדם", now=NOW)
    answer = await converse(
        no_scope, fake, begun(), prompt, permissions=frozenset(), sink=heard
    )
    assert answer.held_back == 1 and answer.output.outcome == "unknown"
    assert len(fake.requests) == 2
    correction = str(fake.requests[1].messages[-1].content)
    assert correction.startswith("Our system check.")
    assert "handoff_to_human" in correction and "no text" in correction
    assert heard.texts and heard.texts[-1] == answer.output.text  # no empty partial
    assert all(heard.texts)


@pytest.mark.parametrize(
    ("outcome", "tool"),
    [("handed_off", "handoff_to_human"), ("message_taken", "take_message")],
)
async def test_the_correction_names_the_tool_of_the_claimed_outcome(
    outcome: str, tool: str
) -> None:
    claim = reply_json("סידרתי", outcome, ())
    fake = ScriptedLLM(
        [scripted_reply(claim), scripted_reply(reply_json("שלום", "answered", ()))]
    )
    prompt = build_prompt(document(), [], "היי", now=NOW)
    await converse(no_scope, fake, begun(), prompt, permissions=frozenset())
    correction = str(fake.requests[1].messages[-1].content)
    assert tool in correction and outcome in correction
    assert "no text" not in correction  # the text was not the problem
    assert ("name and phone" in correction) == (tool == "take_message")


@pytest.mark.parametrize("empty", ["", "   ", "```"])
async def test_a_text_with_nothing_left_after_cleaning_is_asked_about_once(
    empty: str,
) -> None:
    fake = ScriptedLLM(
        [
            scripted_reply(reply_json(empty, "answered", ())),
            scripted_reply(reply_json("שלום", "answered", ())),
        ]
    )
    heard = Heard()
    prompt = build_prompt(document(), [], "היי", now=NOW)
    answer = await converse(
        no_scope, fake, begun(), prompt, permissions=frozenset(), sink=heard
    )
    assert answer.held_back == 1 and answer.output.text == "שלום"
    correction = str(fake.requests[1].messages[-1].content)
    assert "no text" in correction and "nothing was done" not in correction
    assert heard.texts == ["שלום"]


async def test_an_empty_text_twice_fails_as_invalid_output_nothing_streamed() -> None:
    empty = reply_json("", "answered", ())
    fake = ScriptedLLM([scripted_reply(empty), scripted_reply(empty)])
    heard = Heard()
    prompt = build_prompt(document(), [], "מה שעות הפעילות", now=NOW)
    with pytest.raises(InvalidOutput) as raised:
        await converse(
            no_scope, fake, begun(), prompt, permissions=frozenset(), sink=heard
        )
    assert len(fake.requests) == 2 and heard.texts == [] and fake.budget.reserved == 0
    assert failure_code(raised.value) == "model_invalid_output"


async def test_a_handoff_with_no_text_twice_keeps_the_false_claims_code() -> None:
    fake = ScriptedLLM([scripted_reply(EMPTY_HANDOFF), scripted_reply(EMPTY_HANDOFF)])
    heard = Heard()
    prompt = build_prompt(document(), [], "אני רוצה נציג", now=NOW)
    with pytest.raises(UnconfirmedAction) as raised:
        await converse(
            no_scope, fake, begun(), prompt, permissions=frozenset(), sink=heard
        )
    assert len(fake.requests) == 2 and heard.texts == []
    assert failure_code(raised.value) == "unconfirmed_action"


async def test_a_claim_twice_fails_as_unconfirmed_and_nothing_is_streamed() -> None:
    claim = reply_json("רשמתי", "message_taken", ())
    fake = ScriptedLLM([scripted_reply(claim), scripted_reply(claim)])
    heard = Heard()
    prompt = build_prompt(document(), [], "תרשמו הודעה", now=NOW)
    with pytest.raises(UnconfirmedAction):
        await converse(
            no_scope, fake, begun(), prompt, permissions=frozenset(), sink=heard
        )
    assert len(fake.requests) == 2 and heard.texts == []


async def test_one_correction_per_turn_whichever_problem_comes_first() -> None:
    """An empty text, then a claim nobody confirmed: the second problem is not asked
    about again, the turn fails with the code of the second one."""
    fake = ScriptedLLM(
        [
            scripted_reply(reply_json("", "answered", ())),
            scripted_reply(reply_json("רשמתי", "message_taken", ())),
        ]
    )
    prompt = build_prompt(document(), [], "היי", now=NOW)
    with pytest.raises(UnconfirmedAction):
        await converse(no_scope, fake, begun(), prompt, permissions=frozenset())
    assert len(fake.requests) == 2


async def test_without_a_sink_the_model_is_asked_the_old_way() -> None:
    fake = ScriptedLLM([scripted_reply(reply_json("שלום"))])
    prompt = build_prompt(document(), [], "היי", now=NOW)
    await converse(no_scope, fake, begun(), prompt, permissions=frozenset())
    assert len(fake.requests) == 1


async def test_the_assistant_message_keeps_the_order_the_model_sent_its_blocks_in() -> (
    None
):
    """C6: thinking beside text beside a tool call goes back in the same order."""
    from aibos_api.modules.llm import (
        ProviderBlock,
        TextBlock,
        ToolCall,
        ToolUseBlock,
    )
    from aibos_api.modules.receptionist.loop import _assistant

    think_1 = ProviderBlock(raw={"type": "thinking", "thinking": "a", "signature": "s"})
    think_2 = ProviderBlock(raw={"type": "redacted_thinking", "data": "d"})
    use = ToolUseBlock(id="t1", name="take_message", input={})
    fake = ScriptedLLM(
        [
            scripted_reply(
                "x",
                tool_calls=(ToolCall(id="t1", name="take_message", input={}),),
                provider_blocks=(think_1, think_2),
                content=(
                    think_1,
                    TextBlock(text="x"),
                    TextBlock(text="  "),
                    think_2,
                    use,
                ),
                stop_reason="tool_use",
            )
        ]
    )
    prompt = build_prompt(document(), [], "היי", now=NOW)
    response = await fake.complete(
        LLMRequest(
            max_tokens=100,
            messages=prompt.messages,
            purpose="p",
            prompt_version="v",
        )
    )
    sent = _assistant(response, with_tools=True).content
    assert sent == (think_1, TextBlock(text="x"), think_2, use)
    assert _assistant(response, with_tools=False).content == (
        think_1,
        TextBlock(text="x"),
        think_2,
    )


# --- the guard on booking words (T313, the owner's yes 2026-12-19) --------------------
#
# A reply whose text says an appointment was or is being made, in a sentence no booking
# backs, is held back and asked about again with a fixed message; what is true is never
# held; the turn still ends with a real reply within `MAX_MODEL_CALLS`; and a held text
# is never streamed. The scripted model and a fake `run_tool_call`: no database, no
# network. The patterns are `test_receptionist_booking_words.py`; the tool loop with the
# real tools and database is `tests/integration/test_receptionist_booking.py`.

FUTURE = "בשמחה נקבע לכם תור. באיזו שעה נוח לכם?"
PAST = "התור שלך נקבע ליום שלישי ב-10:00."
HONEST = "אשמח לקבוע לכם תור. באיזה יום ובאיזו שעה נוח לכם?"
READ_BACK = "תספורת אישה ביום שלישי ב-10:00 על שם דנה, לאשר?"
# Her read-back written with the verb: a question, so no call is invited by the message.
ASKING = "נקבע תור: תספורת אישה ביום שלישי ב-10:00 על שם דנה, לאשר?"
TUESDAY_TEN = slot_of(datetime(2026, 12, 8, 10, 0))
HAS_ONE = Known(slots=(TUESDAY_TEN,))


def say(text: str, outcome: str = "clarify") -> Any:
    return scripted_reply(reply_json(text, outcome, ()))


def output(text: str, outcome: str = "clarify") -> TurnOutput:
    return TurnOutput(outcome=outcome, text=text, choices=[], facts=[])  # type: ignore[arg-type]


def call(name: str, id: str = "t1") -> ToolCall:
    return ToolCall(id=id, name=name, input={})


def asking(*calls: ToolCall) -> Any:
    return scripted_reply(tool_calls=calls, stop_reason="tool_use")


class Tools:
    """What `run_tool_call` answers, by tool name and call number."""

    def __init__(self, *results: str) -> None:
        self.results = list(results)
        self.called: list[str] = []

    async def __call__(self, scope: Any, turn: Any, call: ToolCall, *_: Any) -> Any:
        self.called.append(call.name)
        kind = self.results.pop(0)
        if kind == "looked":
            return ToolOutcome(
                status="succeeded", content='{"slots": []}', is_error=False
            )
        if kind == "booked":
            return ToolOutcome(
                status="succeeded",
                content='{"status": "booked"}',
                is_error=False,
                outcome="booked",
            )
        return ToolOutcome(
            status="refused",
            content='{"status": "error", "error": "slot_taken", "hint": "other times"}',
            is_error=True,
            error_code="slot_taken",
        )


def prompt() -> Any:
    return build_prompt(document(), [], "כן, קבעי", now=NOW)


async def run(
    replies: list[Any],
    *,
    monkeypatch: pytest.MonkeyPatch,
    tools: Tools | None = None,
    known: Known | None = None,
    sink: Heard | None = None,
) -> tuple[Any, ScriptedLLM]:
    fake = ScriptedLLM(replies)
    monkeypatch.setattr(loop, "run_tool_call", tools or Tools())
    answer = await converse(
        no_scope,
        fake,
        begun(),
        prompt(),
        permissions=frozenset(),
        sink=sink,
        known=known,
    )
    return answer, fake


def asked_of(fake: ScriptedLLM, request: int = 1) -> str:
    return str(fake.requests[request].messages[-1].content)


# --- what is held, and what the fixed message says -----------------------------------


@pytest.mark.parametrize("text", [FUTURE, PAST])
async def test_booking_words_with_no_booking_are_held_and_asked_about_again(
    text: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    heard = Heard()
    answer, fake = await run(
        [say(text), say(HONEST)], sink=heard, monkeypatch=monkeypatch
    )
    assert answer.held_back == 1 and answer.output.text == HONEST
    asked = asked_of(fake)
    assert asked.startswith("Our system check.")
    assert "אשמח לקבוע" in asked and "אקבע" in asked
    assert "did not succeed" not in asked
    # Nothing of the held reply was ever streamed; the second one was.
    assert heard.texts and all("נקבע" not in t for t in heard.texts)
    assert heard.texts[-1] == HONEST


async def test_a_statement_is_told_to_call_the_tool_only_with_an_explicit_yes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A1: for a text that states, the message repeats the claimed outcome's own words
    (`CORRECTION_NEED_YES`): the call is for a customer who gave the explicit yes."""
    _, fake = await run([say(PAST), say(HONEST)], monkeypatch=monkeypatch)
    asked = asked_of(fake)
    assert "call create_booking now" in asked
    assert loop.CORRECTION_NEED_YES in asked
    assert loop.CORRECTION_NEED_NAME_AND_PHONE in asked


async def test_a_read_back_that_asks_is_never_told_to_book(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A1: "נקבע תור: ... לאשר?" is held, and the message does not invite a call: the
    yes is the customer's NEXT message, after the read-back."""
    tools = Tools()
    answer, fake = await run(
        [say(ASKING), say(HONEST)], tools=tools, monkeypatch=monkeypatch
    )
    asked = asked_of(fake)
    assert "אשמח לקבוע" in asked
    assert "call create_booking" not in asked and "explicit yes" not in asked
    assert answer.held_back == 1 and tools.called == []


async def test_the_message_is_written_by_code_and_holds_none_of_her_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "דנה כהן 050-1234567"
    _, fake = await run(
        [say(f"{secret} {FUTURE}"), say(HONEST)], monkeypatch=monkeypatch
    )
    assert secret not in asked_of(fake)


@pytest.mark.parametrize(
    "text",
    [
        READ_BACK,  # g: a plain read-back that asks is never held
        "המחיר נקבע אחרי בדיקה.",
        "עוד לא קבעתי תור. אפשר לקבוע ליום שלישי?",
        "רשמתי את ההודעה שלך והצוות יחזור אליך.",
        "מתי נקבע לך התור?",
        "על איזה שם נקבע התור, ולאיזו שעה ברביעי הייתם רוצים?",
        "אפשר לבטל תור שכבר נקבע עד 24 שעות לפני.",
    ],
)
async def test_what_is_true_or_only_asks_is_never_held(
    text: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    heard = Heard()
    answer, fake = await run([say(text)], sink=heard, monkeypatch=monkeypatch)
    assert answer.held_back == 0 and len(fake.requests) == 1
    assert heard.texts[-1] == text


async def test_the_words_are_true_once_create_booking_said_booked_in_this_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = Tools("looked", "booked")
    heard = Heard()
    answer, fake = await run(
        [
            asking(call("check_availability")),
            asking(call("create_booking")),
            say(PAST, "booked"),
        ],
        tools=tools,
        sink=heard,
        monkeypatch=monkeypatch,
    )
    assert answer.held_back == 0 and len(fake.requests) == 3
    assert tools.called == ["check_availability", "create_booking"]
    assert heard.texts[-1] == PAST  # a true claim is streamed


# --- what the customer already has (G1, A2): judged per sentence ---------------------


async def test_a_sentence_naming_the_booking_she_has_is_true_but_a_new_one_is_held(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said = "התור שלך נקבע ליום שלישי 8.12 ב-10:00."
    heard = Heard()
    answer, _ = await run(
        [say(said, "answered")], known=HAS_ONE, sink=heard, monkeypatch=monkeypatch
    )
    assert answer.held_back == 0 and heard.texts[-1] == said
    new = "קבעתי לך תור נוסף ליום שלישי 8.12 ב-10:00."
    answer, _ = await run(
        [say(new, "answered"), say(HONEST)], known=HAS_ONE, monkeypatch=monkeypatch
    )
    assert answer.held_back == 1 and answer.output.text == HONEST


async def test_a_booking_of_another_time_is_held_and_not_said_to_be_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`wa-returning-books-for-her-daughter` r3: she has Tuesday 10:00 and the reply
    says a booking for Wednesday 12:00 is made."""
    daughter = "נקבע תור: תספורת אישה ביום רביעי 9.12 בשעה 12:00, על שם שירה לוי, לאשר?"
    answer, fake = await run(
        [say(daughter), say(HONEST)], known=HAS_ONE, monkeypatch=monkeypatch
    )
    assert answer.held_back == 1
    asked = asked_of(fake)
    assert "no booking exists" not in asked
    assert "already has" in asked and "nothing new was booked" in asked


@pytest.mark.parametrize(
    "text",
    [
        # r2 of `wa-returning-books-again-at-the-same-hour`: the day and time are hers.
        "רשמתי שכבר יש תור על שם נועה לוי ביום שלישי 8.12 ב-10:00. אפשר ביום רביעי?",
        "התור שלך נקבע ליום שלישי 8.12 בשעה 10:00. נשמח לראותך!",
    ],
)
async def test_a_sentence_about_the_booking_she_has_is_free(
    text: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer, fake = await run(
        [say(text, "answered")], known=HAS_ONE, monkeypatch=monkeypatch
    )
    assert answer.held_back == 0 and len(fake.requests) == 1


async def test_a_booking_made_in_this_chat_backs_a_bare_sentence_until_she_looks_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    own = Known(own=True)
    free = "התור שלך נקבע. אפשר להוסיף פן בתוספת תשלום?"
    answer, _ = await run([say(free, "answered")], known=own, monkeypatch=monkeypatch)
    assert answer.held_back == 0
    # First person is a new claim, not a description of the booking.
    for held in ("קבעתי לך תור.", "התור שלך נקבע ליום שלישי ב-10:00."):
        answer, _ = await run(
            [say(held, "answered"), say(HONEST)], known=own, monkeypatch=monkeypatch
        )
        assert answer.held_back == 1, held
    # After a look in the same turn the bare sentence is no longer backed.
    tools = Tools("looked")
    answer, _ = await run(
        [asking(call("check_availability")), say("התור נקבע!"), say(HONEST)],
        known=own,
        tools=tools,
        monkeypatch=monkeypatch,
    )
    assert answer.held_back == 1 and answer.output.text == HONEST
    # And after a look in an earlier turn (`Known.looked`).
    answer, _ = await run(
        [say("התור נקבע!"), say(HONEST)],
        known=Known(own=True, looked=True),
        monkeypatch=monkeypatch,
    )
    assert answer.held_back == 1


# --- the words with no outcome claim, after a refused booking (f) ---------------------


async def test_after_a_refused_booking_the_message_says_so_and_the_turn_ends_in_a_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = Tools("looked", "refused")
    plain = "הזמן הזה נתפס. אפשר ליום שלישי ב-11:00?"
    answer, fake = await run(
        [
            asking(call("check_availability")),
            asking(call("create_booking")),
            say(FUTURE),  # held
            say(plain),
        ],
        tools=tools,
        monkeypatch=monkeypatch,
    )
    assert answer.output.text == plain and answer.held_back == 1
    assert len(fake.requests) == 4 == MAX_MODEL_CALLS
    asked = asked_of(fake, 3)
    assert "did not succeed" in asked and "nothing was booked" in asked
    assert "call create_booking now" not in asked
    assert "explicit yes" not in asked


async def test_a_false_booked_outcome_after_a_refused_booking_is_told_the_same(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = Tools("refused")
    plain = "לא הצלחתי לקבוע. אפשר הודעה?"
    _, fake = await run(
        [asking(call("create_booking")), say(PAST, "booked"), say(plain)],
        tools=tools,
        monkeypatch=monkeypatch,
    )
    asked = asked_of(fake, 2)
    assert "create_booking was called in this turn and did not succeed" in asked
    assert "call create_booking now" not in asked and "explicit yes" not in asked


def test_a_tool_that_was_never_called_is_still_asked_for() -> None:
    asked = correction(output(PAST, "booked"), set())
    assert asked is not None and "call create_booking now" in asked
    assert "explicit yes" in asked
    # The claim part already names the tool: the words are not said a second time.
    assert "אשמח לקבוע" not in asked


def test_the_words_message_keys_on_the_tool_not_on_a_code() -> None:
    called = correction(output(FUTURE), set(), tried={"create_booking"})
    never = correction(output(FUTURE), set())
    assert called is not None and "did not succeed" in called
    assert never is not None and "did not succeed" not in never


# --- after the second bad reply (b) ---------------------------------------------------


async def test_a_past_claim_twice_fails_the_turn_and_never_reaches_the_customer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    heard = Heard()
    with pytest.raises(UnconfirmedAction):
        await run([say(FUTURE), say(PAST)], sink=heard, monkeypatch=monkeypatch)
    # Only what came before the verb was on the page ("התור שלך"); the `failed` event
    # replaces it.
    assert all("נקבע" not in t for t in heard.texts)


async def test_her_usual_finished_booking_sentence_is_never_let_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """G3/A3: "נקבע לך תור ... בשעה 10:00. נשמח לראותך!" is a past claim, so it fails
    the turn rather than go out, also on the call that had no correction left."""
    finished = "נקבע לך תור לתספורת אישה ביום שלישי 8.12 בשעה 10:00. נשמח לראותך!"
    with pytest.raises(UnconfirmedAction):
        await run([say(finished), say(finished)], monkeypatch=monkeypatch)
    with pytest.raises(UnconfirmedAction):
        # The one correction went to an empty text: this is the second reply.
        await run([say(""), say(finished)], monkeypatch=monkeypatch)


async def test_an_ambiguous_future_form_twice_goes_out_rather_than_fail_the_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    heard = Heard()
    answer, fake = await run(
        [say(FUTURE), say(FUTURE)], sink=heard, monkeypatch=monkeypatch
    )
    assert len(fake.requests) == 2 and answer.held_back == 1
    assert answer.output.text == FUTURE
    # Withheld from the stream whole: the page shows it from the `done` event only.
    assert heard.texts == []


async def test_a_past_claim_on_the_last_call_has_no_call_left_and_fails() -> None:
    fake = ScriptedLLM([say(PAST)])
    with pytest.raises(UnconfirmedAction):
        # One call only: the guard cannot ask again.
        await _converse_with_calls_left(fake, 1)


async def _converse_with_calls_left(fake: ScriptedLLM, calls: int) -> Any:
    original = loop.MAX_MODEL_CALLS
    loop.MAX_MODEL_CALLS = calls
    try:
        return await converse(
            no_scope, fake, begun(), prompt(), permissions=frozenset()
        )
    finally:
        loop.MAX_MODEL_CALLS = original


async def test_an_empty_text_after_a_words_correction_is_still_invalid_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(InvalidOutput):
        await run([say(PAST), say("")], monkeypatch=monkeypatch)


# --- MAX_MODEL_CALLS (d) --------------------------------------------------------------


async def test_a_normal_booking_turn_and_one_held_reply_fit_the_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A look, the booking, the reply are three calls; one held reply is the fourth. The
    held reply may come before the tools or after them."""
    tools = Tools("looked", "booked")
    answer, fake = await run(
        [
            say(FUTURE),  # held: the customer's yes was already there
            asking(call("check_availability")),
            asking(call("create_booking")),
            say(PAST, "booked"),
        ],
        tools=tools,
        monkeypatch=monkeypatch,
    )
    assert len(fake.requests) == MAX_MODEL_CALLS == 4
    assert answer.output.outcome == "booked" and answer.held_back == 1


# --- the stream (c) -------------------------------------------------------------------


async def test_the_stream_withholds_a_claim_and_what_came_before_it_is_no_claim() -> (
    None
):
    heard = Heard()
    await feed(ReplyStreamer(heard, set()), reply_json(FUTURE, "clarify", ()), 3)
    assert all("נקבע" not in t for t in heard.texts)
    assert not heard.texts or "בשמחה" in heard.texts[-1]


async def test_the_stream_sends_the_same_text_once_a_booking_backs_it() -> None:
    backs: list[tuple[set[str], Known | None]] = [({"booked"}, None), (set(), HAS_ONE)]
    for confirmed, known in backs:
        heard = Heard()
        streamer = ReplyStreamer(heard, confirmed, known)
        said = PAST.replace("שלישי", "שלישי 8.12")
        await feed(streamer, reply_json(said, "answered", ()), 3)
        assert heard.texts[-1] == said


async def test_the_stream_waits_on_a_verb_and_then_sends_a_true_text() -> None:
    heard = Heard()
    text = "רשמתי את ההודעה שלך והצוות יחזור אליך."
    await feed(
        ReplyStreamer(heard, {"message_taken"}),
        reply_json(text, "message_taken", ()),
        3,
    )
    assert heard.texts[-1] == text
    heard = Heard()
    price = "המחיר נקבע אחרי בדיקה מקצועית של השיער."
    await feed(ReplyStreamer(heard, set()), reply_json(price, "answered", ()), 3)
    assert heard.texts[-1] == price


# --- the guard's two records (A4): what the eval runner counts ------------------------


def words_records(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [
        r.fields  # type: ignore[attr-defined]
        for r in caplog.records
        if getattr(r, "fields", {}).get("event") in (loop.WORDS_HELD, loop.WORDS_KEPT)
    ]


async def test_one_record_when_words_are_held_and_one_when_they_are_kept(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Fixed codes, the kind and three ids: never a word of the customer or of her
    reply (the text here holds a name and a phone number)."""
    secret = "דנה כהן 050-1234567"
    said = f"{secret}, בשמחה נקבע לכם תור. באיזו שעה נוח לכם?"
    fake = ScriptedLLM([say(said), say(said)])
    monkeypatch.setattr(loop, "run_tool_call", Tools())
    turn = begun()
    caplog.set_level("WARNING")
    answer = await converse(
        no_scope, fake, turn, prompt(), permissions=frozenset(), known=None
    )
    assert answer.held_back == 1
    ids = {
        "business_id": str(turn.business_id),
        "conversation_id": str(turn.conversation_id),
        "turn": turn.turn,
    }
    assert words_records(caplog) == [
        {"event": loop.WORDS_HELD, "kind": "future", **ids},
        {"event": loop.WORDS_KEPT, "kind": "future", **ids},
    ]
    for record in caplog.records:
        assert secret not in record.getMessage() and secret not in repr(
            getattr(record, "fields", {})
        )


async def test_a_clean_reply_and_a_hold_for_another_cause_write_no_record(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("WARNING")
    await run([say(HONEST)], monkeypatch=monkeypatch)
    # An empty text is held for its own reason, not for booking words.
    await run([say(""), say(HONEST)], monkeypatch=monkeypatch)
    # A booked outcome nobody confirmed is the claim's own correction.
    await run([say(PAST, "booked"), say(HONEST)], monkeypatch=monkeypatch)
    assert words_records(caplog) == []

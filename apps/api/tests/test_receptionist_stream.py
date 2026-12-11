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
from aibos_api.modules.llm import InvalidOutput, LLMRequest, ScriptedLLM, scripted_reply
from aibos_api.modules.receptionist.conversations import BegunTurn
from aibos_api.modules.receptionist.loop import (
    ReplyStreamer,
    UnconfirmedAction,
    converse,
)
from aibos_api.modules.receptionist.models import ActionRecord
from aibos_api.modules.receptionist.prompt import build_prompt
from aibos_api.modules.receptionist.replies import strip_markdown
from aibos_api.modules.receptionist.turn import failure_code
from aibos_api.modules.snapshots.document import SnapshotDocument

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

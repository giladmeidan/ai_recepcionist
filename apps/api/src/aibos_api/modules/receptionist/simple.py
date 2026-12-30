"""The second receptionist (T344, ADR-045), behind `RECEPTIONIST_V2`, off by default.

The same turn as v1 (`turn.py`: claim, snapshot, deadline, ending, usage, the same
tables and `PURPOSE`); what differs is what happens between the claim and the reply.

THE LOOP. The short prompt (`simple_prompt`), at most `max_calls` model calls with the
tools this chat was shown and no others, and the answer as `SimpleOutput`. No claim
guard reads the text: "booked", "not booked yet", "not confirmed" and the card are
code's own lines, from what is stored.

CODE'S YES. When her last reply carries a card and the message is exactly the card's
"yes" (a tap, or typed), code runs `confirm_booking` itself and asks no model. When the
tool refuses, the model is told why and answers.

A QUESTION WHILE A CARD WAITS. The customer can approve only the card in her last reply.
When they ask something first, the model says that the summary still stands and code
shows the same card again, unless this turn tried to book or propose, or the message is
the card's "no". The slot is read again when it is booked.

ONE FUNCTION WRITES THE REPLY (`_reply`). It reads the chat's stored events: a proposal
made in this turn gets its card, under the model's words, with the marker `card` (the
proposal's `seq`) that `confirm_booking` later asks for; a card that cannot be written
fails the turn. So a proposal can be confirmed only after a stored reply that holds its
card. When a model call fails, times out or runs out of calls after a card, a booking
or an unknown result, the same function writes code's lines alone; with none of those,
the turn fails as v1's does.
"""

import asyncio
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from aibos_api.core.settings import Settings
from aibos_api.modules.llm import (
    Effort,
    InvalidOutput,
    LLMRequest,
    Message,
    SinkBinder,
    ToolCall,
    ToolResultBlock,
)
from aibos_api.modules.receptionist import simple_texts
from aibos_api.modules.receptionist import whatsapp_texts as texts
from aibos_api.modules.receptionist.conversations import (
    PROPOSAL,
    BegunTurn,
    EventRow,
    SessionScope,
    read_events,
)
from aibos_api.modules.receptionist.earlier import Earlier
from aibos_api.modules.receptionist.events import TurnSink
from aibos_api.modules.receptionist.loop import (
    CORRECTION_EMPTY,
    CORRECTION_END,
    PURPOSE,
    UNCONFIRMED,
    Surroundings,
    TooManySteps,
    TurnClosed,
    _assistant,
    _run_tools,
    last_reply,
    newest_proposal,
)
from aibos_api.modules.receptionist.models import (
    MAX_CHOICE_CHARS,
    MAX_CHOICES,
    ChoiceOption,
    ChoicesPart,
    FactRef,
    FactView,
    Outcome,
    ReplyPart,
    StoredReply,
    TextPart,
    TurnOutput,
    TurnView,
)
from aibos_api.modules.receptionist.prompt import WEEKDAYS, Entry, Prompt
from aibos_api.modules.receptionist.replies import build_reply, shown_text
from aibos_api.modules.receptionist.simple_prompt import (
    SIMPLE_PROMPT_VERSION,
    appointments_line,
    build_simple_prompt,
)
from aibos_api.modules.tools import CARD_ANSWERS, HINTS, Proposal

_log = logging.getLogger("aibos_api.modules.receptionist")

# Kept back from the turn's deadline, so that code's lines are still written when a
# model call is what runs out of it.
_RESERVE_SECONDS: Final = 5.0
_YES: Final = frozenset(yes for yes, _ in CARD_ANSWERS.values())
_NO: Final = frozenset(no for _, no in CARD_ANSWERS.values())
# A turn that called one of these has acted on the card: it is not shown again as is.
_ON_THE_CARD: Final = frozenset({"confirm_booking", "propose_booking"})
_UNKNOWN_TOOL: Final = json.dumps(
    {"status": "error", "error": "unknown_tool", "hint": HINTS["unknown_tool"]}
)


@dataclass(frozen=True)
class SimpleSettings:
    """v2's bounded settings (`RECEPTIONIST_V2_*`), carried by each turn it answers."""

    effort: Effort
    max_calls: int
    max_output_tokens: int


def simple_settings(settings: Settings) -> SimpleSettings | None:
    """v2's settings when `RECEPTIONIST_V2` is on, else None: the turn is v1's."""
    if not settings.receptionist_v2:
        return None
    return SimpleSettings(
        effort=settings.receptionist_v2_effort,
        max_calls=settings.receptionist_v2_max_calls,
        max_output_tokens=settings.receptionist_v2_max_output_tokens,
    )


class SimpleOutput(BaseModel):
    """What the model returns for one turn. What an action did is not its to say."""

    # The model is asked for every field; an answer without `summary_stands` is read as
    # false, and no card is shown again.
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        hide_input_in_errors=True,
        json_schema_extra=lambda schema: schema.update(
            required=list(schema["properties"])
        ),
    )

    outcome: Literal["answered", "unknown", "clarify", "declined"] = Field(
        description="What this reply is."
    )
    text: str = Field(
        description="The reply to the customer, as plain text with no Markdown."
    )
    choices: list[str] = Field(
        description=(
            f"Short answers the customer can tap: at most {MAX_CHOICES}, each at most "
            f"{MAX_CHOICE_CHARS} characters; an empty list when none help."
        )
    )
    summary_stands: bool = Field(
        default=False,
        description=(
            "true when a summary is waiting for the customer's yes and this reply "
            "answers something else they asked: the system shows it again under your "
            "reply. false when none is waiting, or they declined it, changed it or "
            "want to think."
        ),
    )
    facts: list[str] = Field(
        description=(
            "The keys, copied exactly, of the salon_data entries the reply states; an "
            "empty list when it states none."
        )
    )


def _card_before(rows: Sequence[EventRow], turn: int) -> Proposal | None:
    """The appointment her last reply before `turn` showed: what an approval in that
    turn approved."""
    replied = last_reply(rows, turn)
    marker = None if replied is None else replied.payload.get("card")
    for row in rows:
        if row.seq == marker:
            read = newest_proposal([row])
            return None if read is None else read.proposal
    return None


def _booked(rows: Sequence[EventRow]) -> dict[tuple[int, str], Proposal | None]:
    """Each booking the stored events tell of, by (turn, booking): what was approved.
    None where her last reply showed no card (a booking made by v1)."""
    return {
        (row.turn, str(row.payload.get("result_id"))): _card_before(rows, row.turn)
        for row in rows
        if row.kind == "action"
        and row.payload.get("tool") == "create_booking"
        and row.payload.get("result") == "booked"
    }


def _named(proposal: Proposal | None) -> str:
    if proposal is None:
        return "an appointment"
    start = proposal.start
    return f"{proposal.service}, {WEEKDAYS[start.weekday()]} {start:%Y-%m-%d %H:%M}"


def _appointments(rows: Sequence[EventRow], turn: int) -> str:
    """The prompt's line on this chat's appointments: each booking once, as it was
    first told, and the card her last reply shows."""
    made: dict[str, Proposal | None] = {}
    for (_, booking), proposal in _booked(rows).items():
        made.setdefault(booking, proposal)
    shown = _card_before(rows, turn)
    return appointments_line(
        [_named(proposal) for proposal in made.values()],
        None if shown is None else _named(shown),
    )


async def _tool_round(
    scope: SessionScope,
    turn: BegunTurn,
    calls: Sequence[ToolCall],
    shown: frozenset[str],
    permissions: frozenset[str],
    confirmed: set[str],
    tried: set[str],
    called: set[str],
    sink: TurnSink | None,
    world: Surroundings,
) -> Message:
    """v1's tool round with v2's tools, for the tools this chat was shown only."""
    called.update(c.name for c in calls)
    ran = await _run_tools(
        scope,
        turn,
        [c for c in calls if c.name in shown],
        permissions,
        confirmed,
        sink,
        world,
        tried,
        simple=True,
    )
    unknown = tuple(
        ToolResultBlock(tool_use_id=c.id, content=_UNKNOWN_TOOL, is_error=True)
        for c in calls
        if c.name not in shown
    )
    assert not isinstance(ran.content, str)
    return Message(role="user", content=(*ran.content, *unknown))


async def _converse(
    scope: SessionScope,
    port: SinkBinder,
    turn: BegunTurn,
    prompt: Prompt,
    *,
    settings: SimpleSettings,
    permissions: frozenset[str],
    confirmed: set[str],
    tried: set[str],
    called: set[str],
    sink: TurnSink | None,
    world: Surroundings,
    until: float,
) -> SimpleOutput:
    """Ask the model and run its tools until it answers. Never streamed: the reply
    arrives whole."""
    messages = list(prompt.messages)
    shown = frozenset(t.name for t in prompt.tools)
    asked_again = False
    for number in range(1, settings.max_calls + 1):
        request = LLMRequest(
            max_tokens=settings.max_output_tokens,
            effort=settings.effort,
            system=prompt.system,
            messages=tuple(messages),
            tools=prompt.tools,
            output_model=SimpleOutput,
            purpose=PURPOSE,
            prompt_version=SIMPLE_PROMPT_VERSION,
            business_id=turn.business_id,
            conversation_id=turn.conversation_id,
            opens_turn=number == 1,
        )
        async with asyncio.timeout_at(until):
            response = await port.complete(request)
        if response.tool_calls:
            if number == settings.max_calls:
                raise TooManySteps
            messages.append(_assistant(response, with_tools=True))
            messages.append(
                await _tool_round(
                    scope,
                    turn,
                    response.tool_calls,
                    shown,
                    permissions,
                    confirmed,
                    tried,
                    called,
                    sink,
                    world,
                )
            )
            continue
        output = response.parsed
        if not isinstance(output, SimpleOutput):
            raise InvalidOutput("the model returned no structured answer")
        if shown_text(output.text) or asked_again or number == settings.max_calls:
            return output
        asked_again = True
        messages.append(_assistant(response, with_tools=False))
        messages.append(Message(role="user", content=CORRECTION_EMPTY + CORRECTION_END))
    raise TooManySteps  # unreachable: the last call returns or raises


async def _reply(
    scope: SessionScope,
    turn: BegunTurn,
    answer: SimpleOutput | None,
    *,
    confirmed: set[str],
    unconfirmed: bool,
    card_was_up: int | None,
    called: set[str],
    language: str,
    extra_text: str | None,
    index: Mapping[str, Entry],
) -> tuple[dict[str, object], list[FactView]] | None:
    """The one writer of a v2 reply (module docstring): the payload of the `reply`
    event and the entries its facts point at, or None when there is nothing to say (no
    words of the model's, and nothing code must tell)."""
    async with scope() as session:
        rows = await read_events(session, turn.business_id, turn.conversation_id)
    card = None
    if any(r.turn == turn.turn and PROPOSAL in r.payload for r in rows):
        card = newest_proposal(rows)
        if card is None:
            raise RuntimeError("the card of this turn's proposal cannot be written")
    elif (
        answer is not None
        and answer.summary_stands
        and card_was_up is not None
        and not called & _ON_THE_CARD
        and turn.text.strip() not in _NO
    ):
        newest = newest_proposal(rows)
        if newest is not None and newest.seq == card_was_up:
            card = newest  # the same card again, under the answer
    # What was booked (or found booked) on the card she had shown.
    booked = [
        proposal
        for (number, _), proposal in _booked(rows).items()
        if number == turn.turn and proposal is not None
    ]

    words = "" if answer is None else shown_text(answer.text)
    if card is not None:  # the only question beside a card is the card's
        words = simple_texts.before_a_question(words)
    choices: list[ReplyPart] = []
    facts: list[FactRef] = []
    dropped = 0
    found: list[FactView] = []
    if answer is not None and words:
        built, found = build_reply(
            TurnOutput(
                outcome=answer.outcome,
                text=answer.text,
                choices=answer.choices,
                facts=answer.facts,
            ),
            index,
        )
        choices = [p for p in built.parts if isinstance(p, ChoicesPart)]
        facts, dropped = built.facts, built.dropped_facts
    elif card is None and not booked and not unconfirmed:
        return None

    lines = [simple_texts.booked_line(proposal, language) for proposal in booked]
    if unconfirmed:
        lines.append(simple_texts.unknown_line(language))
    lines += [line for line in (words, extra_text) if line]
    if card_was_up is not None and card is None and not booked and not unconfirmed:
        lines.append(simple_texts.not_yet_line(language))
    if card is not None:
        lines.append(simple_texts.card_text(card.proposal, language))
        choices = [
            ChoicesPart(
                options=[
                    ChoiceOption(id=f"c{number}", label=label)
                    for number, label in enumerate(CARD_ANSWERS[language], start=1)
                ]
            )
        ]

    # What was done is said by the tools, never by the model.
    outcome: Outcome = "answered" if answer is None else answer.outcome
    if card is not None:
        outcome = "clarify"
    for done in ("lead_captured", "message_taken", "handed_off"):
        if done in confirmed:
            outcome = done
    if booked:
        outcome = "booked"
    reply = StoredReply(
        outcome=outcome,
        parts=[*(TextPart(text=line) for line in lines), *choices],
        facts=facts,
        dropped_facts=dropped,
        card=None if card is None else card.seq,
    )
    return reply.model_dump(mode="json"), found


async def answer_simply(
    scope: SessionScope,
    port: SinkBinder,
    turn: BegunTurn,
    history: Sequence[TurnView],
    earlier: Earlier,
    *,
    now: datetime,
    permissions: frozenset[str],
    sink: TurnSink | None,
    world: Surroundings,
    settings: SimpleSettings,
    extra_text: str | None,
    deadline_seconds: float,
) -> tuple[dict[str, object], list[FactView]]:
    """Everything between the claim and the ending of a v2 turn (`turn._ask`)."""
    until = (
        asyncio.get_running_loop().time()
        + deadline_seconds
        - min(_RESERVE_SECONDS, deadline_seconds / 10)
    )
    async with scope() as session:
        rows = await read_events(session, turn.business_id, turn.conversation_id)
    replied = last_reply(rows, turn.turn)
    card = None if replied is None else replied.payload.get("card")
    markers = (texts.NON_TEXT_MARKER, texts.WINDOW_CLOSED_MARKER)
    language = texts.language_of(
        [t.customer_text for t in history if t.customer_text not in markers]
        + [turn.text]
    )
    prompt = build_simple_prompt(
        world.document,
        history,
        turn.text,
        now=now,
        calendar=world.calendar,
        phone_known=turn.contact_phone is not None,
        earlier=earlier.bookings,
        more_earlier=earlier.more,
        appointments=_appointments(rows, turn.turn),
    )
    confirmed: set[str] = set()
    tried: set[str] = set()
    called: set[str] = set()

    async def written(
        answer: SimpleOutput | None,
    ) -> tuple[dict[str, object], list[FactView]] | None:
        return await _reply(
            scope,
            turn,
            answer,
            confirmed=confirmed,
            unconfirmed=UNCONFIRMED in tried,
            card_was_up=card,
            called=called,
            language=language,
            extra_text=extra_text,
            index=prompt.index,
        )

    if card is not None and turn.text.strip() in _YES:
        call = ToolCall(id="code_yes", name="confirm_booking", input={})
        ran = await _tool_round(
            scope,
            turn,
            [call],
            frozenset({call.name}),
            permissions,
            confirmed,
            tried,
            called,
            sink,
            world,
        )
        if "booked" in confirmed or UNCONFIRMED in tried:
            done = await written(None)
            assert done is not None  # there is a booking or an unknown result to say
            return done
        result = ran.content[0]
        assert isinstance(result, ToolResultBlock)
        *before, last = prompt.messages
        refused = (
            "<confirm_result>On this message code tried to book the summary, and it "
            f"was refused: {result.content}</confirm_result>"
        )
        told = Message(role="user", content=f"{refused}\n{last.content}")
        prompt = replace(prompt, messages=(*before, told))

    try:
        answer = await _converse(
            scope,
            port,
            turn,
            prompt,
            settings=settings,
            permissions=permissions,
            confirmed=confirmed,
            tried=tried,
            called=called,
            sink=sink,
            world=world,
            until=until,
        )
    except TurnClosed:
        raise
    except Exception as error:
        done = await written(None)
        if done is None:
            raise
        # The class only, as `turn.finish_turn` logs a failure.
        _log.warning(
            "turn ended with code's lines only",
            extra={
                "fields": {
                    "error": type(error).__name__,
                    "business_id": str(turn.business_id),
                    "conversation_id": str(turn.conversation_id),
                    "turn": turn.turn,
                }
            },
        )
        return done
    done = await written(answer)
    if done is None:
        raise InvalidOutput("the model returned no text for the customer")
    return done


__all__ = [
    "SimpleOutput",
    "SimpleSettings",
    "answer_simply",
    "simple_settings",
]

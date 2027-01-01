"""The second receptionist (T344, ADR-045), behind `RECEPTIONIST_V2`, off by default.

The same turn as v1 (`turn.py`: claim, snapshot, deadline, ending, usage, the same
tables and `PURPOSE`); what differs is what happens between the claim and the reply.

THE LOOP. The short prompt (`simple_prompt`), at most `max_calls` model calls with the
tools this chat was shown and no others, and the answer as `SimpleOutput`. No claim
guard reads the text: "booked", "not booked yet", "not confirmed" and the card are
code's own lines, from what is stored.

THE APPROVAL. The customer approves the card in her last reply. By its exact "yes" (a
tap, or typed): code runs `confirm_booking` itself and asks no model. In any other
words: the model reads them and says `summary: "approved"`, and code runs
`confirm_booking`, under the same conditions. Booked: code's booked line. Refused or
unknown: the model is told why and answers again. One approval a turn is tried.

THE CARD. A proposal made in this turn gets its card, always. The card in her last reply
is shown again when the answer says `summary: "show"` and nothing speaks against it
(`_State.card_again`). `show` with nothing to show goes back to the model once.

A BOOKING IS NEVER "WAITING". What the chat has booked is read from its booking rows. A
card that is booked, or whose booking has no known result, is not open, also when the
turn that booked it never replied: the next reply says so in code's words.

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
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Final, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator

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
    FAILED,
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
    CORRECTION_START,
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
from aibos_api.modules.tools import (
    CARD_ANSWERS,
    HINTS,
    Proposal,
    Proposed,
    card_declined,
    chat_bookings,
    numbers_off_card,
)

_log = logging.getLogger("aibos_api.modules.receptionist")

_YES: Final = frozenset(yes for yes, _ in CARD_ANSWERS.values())
_CONFIRM: Final = "confirm_booking"  # code's own step: no model is shown it
_PROPOSE: Final = "propose_booking"
# The refusals of an approval that leave the card she showed as it was.
_STILL_STANDS: Final = frozenset(
    {None, "card_not_shown", "card_not_answered", "card_stale_tap", "message_unread"}
)
_TRAILING: Final = re.compile(r"[ .!,\u2026]+$", re.MULTILINE)
NOTHING_TO_SHOW: Final = (
    "There is no summary to show: call propose_booking with the details, or answer "
    'with summary "none". '
)
_UNKNOWN_TOOL: Final = json.dumps(
    {"status": "error", "error": "unknown_tool", "hint": HINTS["unknown_tool"]}
)


@dataclass(frozen=True)
class SimpleSettings:
    """v2's bounded settings (`RECEPTIONIST_V2_*`), carried by each turn it answers."""

    effort: Effort
    max_calls: int
    max_output_tokens: int
    # Kept back from the turn's deadline (a tenth of it at most), so that code's lines
    # are still written when a model call is what runs out of it.
    reserve_seconds: float = 5.0


def simple_settings(settings: Settings) -> SimpleSettings | None:
    """v2's settings when `RECEPTIONIST_V2` is on, else None: the turn is v1's."""
    if not settings.receptionist_v2:
        return None
    return SimpleSettings(
        effort=settings.receptionist_v2_effort,
        max_calls=settings.receptionist_v2_max_calls,
        max_output_tokens=settings.receptionist_v2_max_output_tokens,
        reserve_seconds=settings.receptionist_v2_reserve_seconds,
    )


class SimpleOutput(BaseModel):
    """What the model returns for one turn. What an action did is not its to say."""

    # The model is asked for every field; a `summary` that is missing or unknown is
    # read as "none": nothing is booked and no card is shown again.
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
    summary: Literal["none", "show", "approved"] = Field(
        default="none",
        description=(
            'The appointment summary the customer approves. "show": put it, with yes '
            "and no buttons, under this reply (you proposed one in this message, or "
            'the waiting one still stands after their question). "approved": their '
            "latest message agrees to the waiting summary as it is; the system books "
            'it. "none": neither, also when they declined it, want a change or want '
            "to think."
        ),
    )
    text: str = Field(
        description=(
            "The reply to the customer, as plain text with no Markdown. The system "
            "writes the summary and the booked line itself: do not repeat their "
            "details, and leave this empty when those say everything. Otherwise it "
            "is never empty."
        )
    )
    choices: list[str] = Field(
        description=(
            f"Short answers the customer can tap: at most {MAX_CHOICES}, each at most "
            f"{MAX_CHOICE_CHARS} characters; an empty list when none help."
        )
    )
    facts: list[str] = Field(
        description=(
            "The keys, copied exactly, of the salon_data entries the reply states; an "
            "empty list when it states none."
        )
    )

    @field_validator("summary", mode="before")
    @classmethod
    def _unknown_is_none(cls, value: object) -> object:
        return value if value in ("show", "approved") else "none"


def _named(service: str, start: datetime) -> str:
    return f"{service}, {WEEKDAYS[start.weekday()]} {start:%Y-%m-%d %H:%M}"


@dataclass
class _State:
    """One v2 turn, as its tool rounds, its loop and the reply's writer read it."""

    scope: SessionScope
    turn: BegunTurn
    permissions: frozenset[str]
    sink: TurnSink | None
    world: Surroundings
    marker: int | None  # the card her last reply showed: its proposal's `seq`
    shown: Proposed | None  # that card's proposal, when it can be read
    newest: bool  # and no later proposal exists
    booked_before: bool  # it is booked, and the turn that booked it never replied
    lost_unknown: bool  # the same, for a booking with no known result
    confirmed: set[str] = field(default_factory=set)
    tried: set[str] = field(default_factory=set)
    proposed: bool = False  # this turn made a proposal
    approval_tried: bool = False
    refusal: str | None = None  # why the approval booked nothing

    @property
    def booked(self) -> Proposal | None:
        """The card's appointment, when it is booked: said in code's words. An approval
        books the card she showed and no other (`card_not_shown`)."""
        done = self.booked_before or "booked" in self.confirmed
        return self.shown.proposal if done and self.shown is not None else None

    @property
    def unknown(self) -> bool:
        lost = self.lost_unknown or UNCONFIRMED in self.tried
        return lost and self.booked is None

    @property
    def waiting(self) -> Proposed | None:
        """The card that can still be approved."""
        closed = self.booked is not None or self.unknown
        return self.shown if self.newest and not closed else None

    def card_again(self) -> Proposed | None:
        """The waiting card, when `show` may put it under this reply: nothing was
        proposed, the calendar refused nothing, and the message holds neither the
        card's "no" nor a number off the card."""
        card = self.waiting
        if (
            card is None
            or _PROPOSE in self.tried
            or self.refusal not in _STILL_STANDS
            # "לא." and "no!" too: stricter than the approval's own check
            or card_declined(_TRAILING.sub("", self.turn.text))
            or numbers_off_card(self.turn.text, card.proposal)
        ):
            return None
        return card

    def speaks(self, answer: SimpleOutput) -> bool:
        """Has code a card or a line of its own, so the answer may hold no words?"""
        return (
            self.proposed
            or self.booked is not None
            or self.unknown
            or (answer.summary == "show" and self.card_again() is not None)
        )

    async def run(self, calls: Sequence[ToolCall], names: frozenset[str]) -> Message:
        """v1's tool round with v2's tools, for the tools named only."""
        known = [c for c in calls if c.name in names]
        ran = await _run_tools(
            self.scope,
            self.turn,
            known,
            self.permissions,
            self.confirmed,
            self.sink,
            self.world,
            self.tried,
            simple=True,
        )
        assert not isinstance(ran.content, str)
        self.proposed = self.proposed or any(
            call.name == _PROPOSE
            and isinstance(result, ToolResultBlock)
            and not result.is_error
            for call, result in zip(known, ran.content, strict=True)
        )
        unknown = tuple(
            ToolResultBlock(tool_use_id=c.id, content=_UNKNOWN_TOOL, is_error=True)
            for c in calls
            if c.name not in names
        )
        return Message(role="user", content=(*ran.content, *unknown))

    async def approve(self) -> str:
        """Run `confirm_booking`, under all its conditions. Returns what the model is
        told, where code has no line of its own for the result."""
        self.approval_tried = True
        call = ToolCall(id="code_confirm", name=_CONFIRM, input={})
        ran = await self.run([call], frozenset({_CONFIRM}))
        result = ran.content[0]
        assert isinstance(result, ToolResultBlock)
        if "booked" not in self.confirmed:
            self.refusal = json.loads(result.content).get("error")
        return (
            "<confirm_result>On this message code tried to book the summary. The "
            f"result: {result.content}</confirm_result>"
        )


async def _converse(
    state: _State,
    port: SinkBinder,
    prompt: Prompt,
    *,
    settings: SimpleSettings,
    until: float,
) -> SimpleOutput:
    """Ask the model and run its tools until it answers. Never streamed: the reply
    arrives whole."""
    messages = list(prompt.messages)
    shown = frozenset(t.name for t in prompt.tools)
    corrected = False
    for number in range(1, settings.max_calls + 1):
        last = number == settings.max_calls
        request = LLMRequest(
            max_tokens=settings.max_output_tokens,
            effort=settings.effort,
            system=prompt.system,
            messages=tuple(messages),
            tools=prompt.tools,
            output_model=SimpleOutput,
            purpose=PURPOSE,
            prompt_version=SIMPLE_PROMPT_VERSION,
            business_id=state.turn.business_id,
            conversation_id=state.turn.conversation_id,
            opens_turn=number == 1,
        )
        async with asyncio.timeout_at(until):
            response = await port.complete(request)
        if response.tool_calls:
            if last:
                raise TooManySteps
            messages.append(_assistant(response, with_tools=True))
            messages.append(await state.run(response.tool_calls, shown))
            continue
        answer = response.parsed
        if not isinstance(answer, SimpleOutput):
            raise InvalidOutput("the model returned no structured answer")
        # A card made in this turn is not approved yet, whatever the answer says.
        if answer.summary == "approved" and not (
            state.approval_tried
            or state.proposed
            or state.booked_before
            or state.lost_unknown
        ):
            told = await state.approve()
            # A card she showed, now booked: code's line says it. Anything else the
            # model is told, and answers.
            if state.booked is not None or last:
                return answer
            correction = f"{told}\n"
        elif (
            answer.summary == "show"
            and not (corrected or last or state.proposed)
            and state.card_again() is None
        ):
            corrected = True
            correction = CORRECTION_START + NOTHING_TO_SHOW
        elif not (shown_text(answer.text) or state.speaks(answer) or corrected or last):
            corrected = True
            correction = CORRECTION_EMPTY
        else:
            return answer
        messages.append(_assistant(response, with_tools=False))
        messages.append(Message(role="user", content=correction + CORRECTION_END))
    raise TooManySteps  # unreachable: the last call returns or raises


async def _reply(
    state: _State,
    answer: SimpleOutput | None,
    *,
    language: str,
    extra_text: str | None,
    index: Mapping[str, Entry],
) -> tuple[dict[str, object], list[FactView]] | None:
    """The one writer of a v2 reply (module docstring): the payload of the `reply`
    event and the entries its facts point at, or None when there is nothing to say (no
    words of the model's, and nothing code must tell)."""
    turn = state.turn
    async with state.scope() as session:
        rows = await read_events(session, turn.business_id, turn.conversation_id)
    card = None
    if any(r.turn == turn.turn and PROPOSAL in r.payload for r in rows):
        card = newest_proposal(rows)
        if card is None:
            raise RuntimeError("the card of this turn's proposal cannot be written")
    elif answer is not None and answer.summary == "show":
        card = state.card_again()  # the same card again, under the answer
    booked, unknown = state.booked, state.unknown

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
    elif card is None and booked is None and not unknown:
        return None

    lines = []
    if booked is not None:
        lines.append(simple_texts.booked_line(booked, language))
    if unknown:
        lines.append(simple_texts.unknown_line(language))
    lines += [line for line in (words, extra_text) if line]
    if state.marker is not None and card is None and booked is None and not unknown:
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
        if done in state.confirmed:
            outcome = done
    if booked is not None:
        outcome = "booked"
    reply = StoredReply(
        outcome=outcome,
        parts=[*(TextPart(text=line) for line in lines), *choices],
        facts=facts,
        dropped_facts=dropped,
        card=None if card is None else card.seq,
    )
    return reply.model_dump(mode="json"), found


def _lost_unknown(rows: Sequence[EventRow], replied: EventRow, turn: int) -> bool:
    """Did a turn after her last reply, that never replied, end with a booking whose
    result nobody knows?"""
    return any(
        replied.turn < r.turn < turn
        and r.kind == "action"
        and r.payload.get(FAILED, {}).get("error") == UNCONFIRMED
        for r in rows
    )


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
        - min(settings.reserve_seconds, deadline_seconds / 10)
    )
    async with scope() as session:
        rows = await read_events(session, turn.business_id, turn.conversation_id)
        made = await chat_bookings(session, turn.business_id, turn.conversation_id)
    replied = last_reply(rows, turn.turn)
    marker = None if replied is None else replied.payload.get("card")
    shown = next((newest_proposal([r]) for r in rows if r.seq == marker), None)
    newest = newest_proposal(rows)
    state = _State(
        scope,
        turn,
        permissions,
        sink,
        world,
        marker=marker,
        shown=shown,
        newest=newest is not None and newest.seq == marker,
        booked_before=shown is not None
        and any(
            (b.service_id, b.starts_at)
            == (shown.proposal.service_id, shown.proposal.start)
            for b in made
        ),
        lost_unknown=replied is not None and _lost_unknown(rows, replied, turn.turn),
    )
    markers = (texts.NON_TEXT_MARKER, texts.WINDOW_CLOSED_MARKER)
    language = texts.simple_language_of(
        [t.customer_text for t in history if t.customer_text not in markers]
        + [turn.text]
    )
    zone = ZoneInfo(world.document.business.time_zone)
    waiting = state.waiting
    prompt = build_simple_prompt(
        world.document,
        history,
        turn.text,
        now=now,
        calendar=world.calendar,
        phone_known=turn.contact_phone is not None,
        earlier=earlier.bookings,
        more_earlier=earlier.more,
        appointments=appointments_line(
            [_named(b.service_name, b.starts_at.astimezone(zone)) for b in made],
            None
            if waiting is None
            else _named(waiting.proposal.service, waiting.proposal.start),
        ),
    )

    async def written(
        answer: SimpleOutput | None,
    ) -> tuple[dict[str, object], list[FactView]] | None:
        return await _reply(
            state,
            answer,
            language=language,
            extra_text=extra_text,
            index=prompt.index,
        )

    if marker is not None and turn.text.strip() in _YES:
        told = await state.approve()
        if "booked" in state.confirmed or UNCONFIRMED in state.tried:
            done = await written(None)
            assert done is not None  # there is a booking or an unknown result to say
            return done
        *before, last = prompt.messages
        content = f"{told}\n{last.content}"
        prompt = replace(
            prompt, messages=(*before, Message(role="user", content=content))
        )

    try:
        answer = await _converse(state, port, prompt, settings=settings, until=until)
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

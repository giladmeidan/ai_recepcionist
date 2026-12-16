"""The model-and-tools loop of one turn (T105 step 2, decisions 7, 8 and 10).

The model answers, or asks for tools. A tool call runs in ONE short transaction of its
own (`run_tool_call`): the conversation's lock, a check that the turn is still open (its
own customer message is there and it has no ending yet), the tool (`tools.execute`: its
row, the invocation, the audit event) and the `action` event, committed together. Only
after the commit does its result go to the model. A call that cannot commit gives the
model a plain failure and no success. A turn that was closed meanwhile (`interrupted`, a
late tool call) writes nothing and ends the loop.

At most `MAX_MODEL_CALLS` model calls per turn. A fourth call that still asks for tools
ends the turn `too_many_steps`, and its tools are not run. Thinking blocks go back with
the tool calls they came with, first in the assistant message, as the API requires; they
are never read or stored. Text the model writes beside a tool call is not shown to the
customer: only the final structured answer is a reply.

NO SUCCESS WITHOUT A ROW. `message_taken`, `handed_off`, `booked` and `lead_captured`
are claims about THIS turn: they are allowed only when a tool of this turn succeeded for
them (a repeat of an earlier identical call counts: its result says the work is done;
`booked` is only ever the calendar's confirmed booking: `tools.booking`). A reply that
claims one without that, or that has no text once cleaned, is held back: it is asked for
once more with a fixed correction that names the tool to call first (`correction`), and
if it still claims, or the calls are used up, the turn fails `unconfirmed_action`; a
text still empty fails `model_invalid_output`. One correction per turn, whichever
problem came first. The held text is never stored or sent. A customer who asks a turn
later "was my message taken?" gets `answered`, from the `<completed_actions>` record of
the earlier turn. Prose that is false under `answered` cannot be caught here (T108
measures it).

STREAMING (step 3). With a `TurnSink` the model is asked through `port.stream`, and the
text of the reply goes out as `partial` events while it is written, under rules that
keep the stream no more than the stored reply may say (`ReplyStreamer`): the reply is
JSON that starts with `outcome`, so nothing is sent before the outcome is fully read; a
reply whose outcome claims an action that no tool of this turn confirmed is held back
WHOLE, not even in part; and what is sent is cleaned as the stored reply is (Markdown
stripped, length cut). Text from a call that then turns out to ask for a tool, or that
fails, has been seen by the page; the next `partial`, `done` or `failed` replaces it
(`events.py`). An `action` event goes out right after `run_tool_call` returned, so after
its commit.

THE CALENDAR TOOLS (T301). `check_availability` and `create_booking` reach a calendar,
so they do not run inside one transaction around the call (ADR-030): `run_tool_call`
hands them to `tools.execute_calendar_tool`, which opens the short transactions
itself. In each of them `enter` takes the conversation's lock and checks the turn is
still open, and in the one that wrote the booking `leave` writes the `action` event. No
connection and no lock is held while the calendar answers. The turn's document, clock
and calendar are in the tool's context; code decides "now", never the model.

A RETURNING CUSTOMER'S BOOKING (T324, ADR-037 decisions 3 and 5). Right before a
`create_booking` in a chat whose contact has an upcoming booking from another chat, the
first transaction also reads those bookings, the calendar is asked again for them (no
transaction open; `earlier.py` keeps the result with the chat), and the tool's context
carries them with the text of every earlier reply of hers: the tool refuses
`existing_booking` while none of those replies named one.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, get_args

from pydantic_core import from_json
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.llm import (
    InvalidOutput,
    LLMRequest,
    LLMResponse,
    Message,
    ProviderBlock,
    SinkBinder,
    TextBlock,
    ToolCall,
    ToolResultBlock,
    ToolUseBlock,
)
from aibos_api.modules.receptionist.conversations import (
    BegunTurn,
    EventRow,
    SessionScope,
    is_open,
    lock_conversation,
    read_events,
    write_event,
)
from aibos_api.modules.receptionist.earlier import Earlier, checked_against_calendar
from aibos_api.modules.receptionist.events import TurnSink
from aibos_api.modules.receptionist.models import (
    MAX_REPLY_CHARS,
    ActionRecord,
    Outcome,
    StoredReply,
    TextPart,
    TurnOutput,
)
from aibos_api.modules.receptionist.prompt import PROMPT_VERSION, Prompt
from aibos_api.modules.receptionist.replies import shown_text
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.tools import (
    CALENDAR_TOOLS,
    CalendarPort,
    EarlierBooking,
    ToolContext,
    ToolOutcome,
    Upcoming,
    execute,
    execute_calendar_tool,
    upcoming_bookings,
)

_log = logging.getLogger("aibos_api.modules.receptionist")

MAX_MODEL_CALLS = 4
# A reply that asks for more tool calls than this gets the rest refused (review S6): one
# turn must not write dozens of messages for the salon.
MAX_TOOL_CALLS_PER_REPLY = 3
# Room for a reply of 2,000 characters in JSON, Hebrew included, and the thinking the
# model does first: thinking tokens count against `max_tokens`.
MAX_OUTPUT_TOKENS = 4000
PURPOSE = "receptionist_turn"
# The streamer reads no more than this of one call's JSON (the text is cut at
# `MAX_REPLY_CHARS`; the rest is the other fields and escapes).
MAX_RAW_CHARS = 8 * MAX_REPLY_CHARS

# The outcomes that say an action was done.
ACTION_OUTCOMES = frozenset({"message_taken", "handed_off", "booked", "lead_captured"})

# Written by code, so they can never hold the customer's words. A correction is the
# parts that apply to the held answer, then `CORRECTION_END`.
CORRECTION_START = "Our system check. "
CORRECTION_CLAIM = (
    "Your reply used the outcome {outcome}, but no tool call succeeded for it in this "
    "turn, so nothing was done. If the customer asked for it, call {tool} now, as your "
    "whole answer at this step, and reply with {outcome} only after its result says it "
    "worked. {need}Otherwise use another outcome and do not say or suggest that it was "
    "done. "
)
CORRECTION_NEED_NAME_AND_PHONE = (
    "It needs the customer's name and phone: if you do not have them, do not call it, "
    "ask for what is missing. "
)
CORRECTION_NEED_YES = (
    "A booking also needs the customer's explicit yes to the service, the day, the "
    "time, the name and the phone: if you do not have it, ask for it and do not call "
    "it. "
)
CORRECTION_EMPTY = (
    "Your reply had no text for the customer: the text field must hold what you say to "
    "them, in their language. "
)
CORRECTION_END = "Reply again with the same JSON format."
# The tool that backs each outcome that says an action was done.
TOOL_OF_OUTCOME = {
    "message_taken": "take_message",
    "handed_off": "handoff_to_human",
    "booked": "create_booking",
    "lead_captured": "capture_lead",
}
TOO_MANY_CALLS = (
    '{"status": "error", "error": "too_many_calls", "hint": "Only the first '
    f"{MAX_TOOL_CALLS_PER_REPLY} calls of a reply are run. This one was not run and "
    'nothing was done."}'
)
TOOL_FAILED = (
    '{"status": "error", "error": "tool_failed", "hint": "The action could not be '
    "completed and nothing was done. Tell the customer it did not work, and offer to "
    'try again or to hand them to a person."}'
)


_OUTCOMES: frozenset[str] = frozenset(get_args(Outcome))


class ReplyStreamer:
    """Turns the growing JSON text of one model call into `partial` events.

    The text of a reply is the `text` of a JSON object whose first key is `outcome`.
    Nothing goes out until `outcome` is a complete word of the six (none is the start
    of another, so a complete one cannot grow into a different one). An outcome that
    claims an action nobody confirmed (`confirmed` is the set of this turn's results)
    stops this call's text for good. What goes out is the stored reply's own cleaning
    of the text so far (`shown_text`), and only when it changed.

    THE WORK IS BOUNDED (review S2, C10). The text is cut before it is cleaned; it is
    cleaned again only when it grew by a twentieth (or when the next field began, so the
    text is whole), so the characters cleaned over a whole reply are a small multiple of
    its length, not its square; and once the text passes the bound nothing more is read.
    The `done` event carries the final text anyway."""

    def __init__(self, sink: TurnSink, confirmed: set[str]) -> None:
        self._sink = sink
        self._confirmed = confirmed
        self._raw = ""
        self._sent = ""
        self._seen = 0  # the length of the text at the last cleaning
        self._held = False
        self._finished = False

    async def on_text(self, piece: str) -> None:
        if self._held or self._finished:
            return
        self._raw += piece
        if len(self._raw) > MAX_RAW_CHARS:
            self._finished = True
            return
        try:
            found = from_json(self._raw.encode(), allow_partial="trailing-strings")
        except ValueError:  # not readable yet (or not JSON): nothing to say
            return
        if not isinstance(found, dict):
            return
        outcome = found.get("outcome")
        if outcome not in _OUTCOMES:
            return
        if outcome in ACTION_OUTCOMES and outcome not in self._confirmed:
            self._held = True
            return
        text = found.get("text")
        if not isinstance(text, str):
            return
        over = len(text) > MAX_REPLY_CHARS
        whole = over or "choices" in found  # the next field began: the text is complete
        if not whole and len(text) < self._seen + max(1, self._seen // 20):
            return
        self._seen = len(text)
        shown = shown_text(text)
        if over:
            self._finished = True  # the text is cut here for good
        if shown and shown != self._sent:
            self._sent = shown
            await self._sink.partial(shown)


@dataclass(frozen=True)
class Answer:
    """The verified answer of a turn, and how many false claims of an action were held
    back and asked about again on the way (0 or 1: a second one fails the turn). A
    harness reads it from the stored reply: a corrected claim is not a clean pass."""

    output: TurnOutput
    held_back: int = 0


class TurnClosed(Exception):
    """The turn already has an ending (it was closed as interrupted): write nothing."""


class TooManySteps(Exception):
    """The model still asked for tools on its last allowed call."""


class UnconfirmedAction(Exception):
    """The model claimed an action no tool confirmed in this turn, twice."""


def correction(output: TurnOutput, confirmed: set[str]) -> str | None:
    """What is wrong with a well-formed answer, as the fixed message that asks for it
    again, or None when it is usable. Two things are wrong: it claims an action no tool
    of this turn confirmed, or its text is empty once cleaned (nothing to show; the
    verifier's F1 was `handed_off` with no text and no call)."""
    parts: list[str] = []
    if output.outcome in ACTION_OUTCOMES and output.outcome not in confirmed:
        tool = TOOL_OF_OUTCOME[output.outcome]
        need = {
            "take_message": CORRECTION_NEED_NAME_AND_PHONE,
            "capture_lead": CORRECTION_NEED_NAME_AND_PHONE,
            "create_booking": CORRECTION_NEED_NAME_AND_PHONE + CORRECTION_NEED_YES,
        }.get(tool, "")
        parts.append(
            CORRECTION_CLAIM.format(outcome=output.outcome, tool=tool, need=need)
        )
    if not shown_text(output.text):
        parts.append(CORRECTION_EMPTY)
    if not parts:
        return None
    return CORRECTION_START + "".join(parts) + CORRECTION_END


@dataclass(frozen=True)
class Surroundings:
    """What the tools that book or keep a lead read besides the call: the pinned
    version's document (services, hours, zone, configuration), the clock (code decides
    "now") and the calendar behind booking, if there is one. A turn without it (a test
    of the older tools) gives those tools no document, so they refuse."""

    document: SnapshotDocument
    clock: Callable[[], datetime]
    calendar: CalendarPort | None = None


def previous_reply_text(rows: Sequence[EventRow], turn: int) -> str | None:
    """The text of her last reply before turn `turn` (its text parts, in order: never
    the choices, which only offer), None when she has not replied yet. The booking guard
    reads it (`tools.confirmation`): code, not the model, decides that she asked."""
    replies = (r for r in reversed(rows) if r.kind == "reply" and r.turn < turn)
    last = next(replies, None)
    if last is None:
        return None
    stored = StoredReply.model_validate(last.payload)
    return "\n".join(p.text for p in stored.parts if isinstance(p, TextPart))


def reply_texts(rows: Sequence[EventRow], turn: int) -> tuple[str, ...]:
    """The text of every reply of hers before turn `turn`, in order (text parts only,
    never the choices): ADR-037 decision 5 reads whether one named a booking."""
    return tuple(
        "\n".join(
            p.text
            for p in StoredReply.model_validate(r.payload).parts
            if isinstance(p, TextPart)
        )
        for r in rows
        if r.kind == "reply" and r.turn < turn
    )


def _context(
    turn: BegunTurn,
    rows: Sequence[EventRow],
    permissions: frozenset[str],
    world: Surroundings | None,
    earlier: tuple[EarlierBooking, ...] = (),
) -> ToolContext:
    return ToolContext(
        business_id=turn.business_id,
        conversation_id=turn.conversation_id,
        turn=turn.turn,
        customer_texts=tuple(
            str(r.payload["text"]) for r in rows if r.kind == "customer_message"
        ),
        permissions=permissions,
        simulation=turn.channel == "simulation",
        contact_phone=turn.contact_phone,
        contact_name=turn.contact_name,
        document=None if world is None else world.document,
        now=None if world is None else world.clock(),
        calendar=None if world is None else world.calendar,
        previous_reply=previous_reply_text(rows, turn.turn),
        channel=turn.channel,
        earlier_bookings=earlier,
        replies=reply_texts(rows, turn.turn) if earlier else (),
    )


def _read_event(outcome: ToolOutcome) -> dict[str, Any] | None:
    return None if outcome.read is None else {"read": outcome.read}


async def _run_calendar_call(
    scope: SessionScope,
    turn: BegunTurn,
    call: ToolCall,
    permissions: frozenset[str],
    world: Surroundings | None,
) -> ToolOutcome:
    """A call of `check_availability` or `create_booking`: the tool opens its own short
    transactions (before and after the calendar call, never during it). In each of them
    `enter` takes the conversation's lock and checks the turn is still open, and in the
    one that writes a success `leave` writes the `action` event with it."""
    # T324 (ADR-037 decisions 3 and 5): right before a booking, the contact's upcoming
    # bookings from other chats, read in the same short transaction and then checked
    # against the calendar again (no transaction open), so the refusal of an unnamed
    # one rests on what the calendar holds now.
    rebook = (
        call.name == "create_booking"
        and turn.contact_id is not None
        and world is not None
    )
    upcoming = Upcoming()
    async with scope() as session:
        first = await read_events(session, turn.business_id, turn.conversation_id)
        if not is_open(first, turn.turn):
            raise TurnClosed
        if rebook:
            assert turn.contact_id is not None and world is not None
            upcoming = await upcoming_bookings(
                session,
                turn.business_id,
                turn.conversation_id,
                turn.contact_id,
                world.clock(),
            )
    earlier = Earlier()
    if upcoming.rows:
        assert world is not None
        checked = await checked_against_calendar(
            scope, turn, upcoming, world.calendar, world.clock()
        )
        if checked is None:
            raise TurnClosed
        earlier = checked
    context = _context(turn, first, permissions, world, earlier.bookings)
    held: list[Sequence[EventRow]] = [first]

    async def enter(session: AsyncSession) -> None:
        await lock_conversation(session, turn.conversation_id)
        rows = await read_events(session, turn.business_id, turn.conversation_id)
        if not is_open(rows, turn.turn):
            raise TurnClosed
        held[0] = rows

    async def leave(session: AsyncSession, outcome: ToolOutcome) -> None:
        # A booking is an `action`; what a look at the calendar found is kept as an
        # event of the same kind that reads as a `read` (`turn_views`): the next turn
        # shows it to the model, and no claim and no page rests on it.
        payload = outcome.action if outcome.action is not None else _read_event(outcome)
        if payload is not None:
            await write_event(
                session,
                turn.business_id,
                turn.conversation_id,
                seq=held[0][-1].seq + 1,
                turn=turn.turn,
                kind="action",
                payload=payload,
            )

    return await execute_calendar_tool(
        scope, context, call.name, call.input, enter=enter, leave=leave
    )


async def run_tool_call(
    scope: SessionScope,
    turn: BegunTurn,
    call: ToolCall,
    permissions: frozenset[str],
    world: Surroundings | None = None,
) -> ToolOutcome:
    """One tool call in one transaction, as the module docstring says (the two calendar
    tools in the three steps of `tools.booking`, each of them a short transaction of
    this kind). Raises `TurnClosed` when the turn is not open (it has an ending, or its
    message is not there); the transaction then wrote nothing."""
    if call.name in CALENDAR_TOOLS:
        return await _run_calendar_call(scope, turn, call, permissions, world)
    async with scope() as session:
        await lock_conversation(session, turn.conversation_id)
        rows = await read_events(session, turn.business_id, turn.conversation_id)
        if not is_open(rows, turn.turn):
            raise TurnClosed
        context = _context(turn, rows, permissions, world)
        outcome = await execute(session, context, call.name, call.input)
        if outcome.action is not None:
            await write_event(
                session,
                turn.business_id,
                turn.conversation_id,
                seq=rows[-1].seq + 1,
                turn=turn.turn,
                kind="action",
                payload=outcome.action,
            )
    # Only here, after the commit, is the outcome true.
    return outcome


def _assistant(response: LLMResponse, *, with_tools: bool) -> Message:
    """The model's own message, as it must go back: its blocks in the order it sent them
    (thinking beside text beside tool calls; a reordered thinking block is a 400 after
    the tool has run). A blank text block is left out (the API refuses one), and so are
    the tool calls when they are not being answered."""
    blocks: list[TextBlock | ToolUseBlock | ProviderBlock] = [
        b
        for b in response.content
        if not (isinstance(b, TextBlock) and not b.text.strip())
        and (with_tools or not isinstance(b, ToolUseBlock))
    ]
    return Message(role="assistant", content=tuple(blocks))


async def _run_tools(
    scope: SessionScope,
    turn: BegunTurn,
    calls: Sequence[ToolCall],
    permissions: frozenset[str],
    confirmed: set[str],
    sink: TurnSink | None = None,
    world: Surroundings | None = None,
) -> Message:
    results: list[ToolResultBlock] = []
    for position, call in enumerate(calls):
        if position >= MAX_TOOL_CALLS_PER_REPLY:
            results.append(
                ToolResultBlock(
                    tool_use_id=call.id, content=TOO_MANY_CALLS, is_error=True
                )
            )
            continue
        try:
            outcome = await run_tool_call(scope, turn, call, permissions, world)
        except TurnClosed:
            raise
        except Exception as error:  # noqa: BLE001 - the model gets a fixed failure
            # The class only: a database error's text can hold the customer's words.
            _log.warning(
                "tool call failed",
                extra={
                    "fields": {
                        "error": type(error).__name__,
                        "business_id": str(turn.business_id),
                        "conversation_id": str(turn.conversation_id),
                        "turn": turn.turn,
                    }
                },
            )
            results.append(
                ToolResultBlock(tool_use_id=call.id, content=TOOL_FAILED, is_error=True)
            )
            continue
        if outcome.outcome is not None:
            confirmed.add(outcome.outcome)
        if outcome.action is not None and sink is not None:
            # After the commit of `run_tool_call`: the row is there.
            await sink.action(ActionRecord.model_validate(outcome.action))
        results.append(
            ToolResultBlock(
                tool_use_id=call.id, content=outcome.content, is_error=outcome.is_error
            )
        )
    return Message(role="user", content=tuple(results))


async def converse(
    scope: SessionScope,
    port: SinkBinder,
    turn: BegunTurn,
    prompt: Prompt,
    *,
    permissions: frozenset[str],
    sink: TurnSink | None = None,
    world: Surroundings | None = None,
) -> Answer:
    """Ask the model, run its tools, and return the verified answer of this turn. With a
    `sink` the model is streamed and the sink hears the text and the actions."""
    messages = list(prompt.messages)
    confirmed: set[str] = set()
    held_back = False  # a false claim is asked about once
    for number in range(1, MAX_MODEL_CALLS + 1):
        last = number == MAX_MODEL_CALLS
        request = LLMRequest(
            max_tokens=MAX_OUTPUT_TOKENS,
            system=prompt.system,
            messages=tuple(messages),
            tools=prompt.tools,
            output_model=TurnOutput,
            purpose=PURPOSE,
            prompt_version=PROMPT_VERSION,
            business_id=turn.business_id,
            conversation_id=turn.conversation_id,
            # Only the first call of a turn meets the platform cap (T323): a turn that
            # began is finished, so a booking made is never followed by a refusal.
            opens_turn=number == 1,
        )
        response = await (
            port.complete(request)
            if sink is None
            else port.stream(request, ReplyStreamer(sink, confirmed).on_text)
        )
        if response.tool_calls:
            if last:
                raise TooManySteps
            messages.append(_assistant(response, with_tools=True))
            messages.append(
                await _run_tools(
                    scope,
                    turn,
                    response.tool_calls,
                    permissions,
                    confirmed,
                    sink,
                    world,
                )
            )
            continue
        output = response.parsed
        if not isinstance(output, TurnOutput):
            raise InvalidOutput("the model returned no structured answer")
        asked_again = correction(output, confirmed)
        if asked_again is None:
            return Answer(output, held_back=int(held_back))
        if last or held_back:
            # Still not usable after the one correction (or no call left to ask with):
            # a false claim keeps its own code; an empty text is an invalid output.
            if output.outcome in ACTION_OUTCOMES and output.outcome not in confirmed:
                raise UnconfirmedAction
            raise InvalidOutput("the model returned no text for the customer")
        held_back = True
        messages.append(_assistant(response, with_tools=False))
        messages.append(Message(role="user", content=asked_again))
    raise TooManySteps  # unreachable: the last call returns or raises


__all__ = [
    "ACTION_OUTCOMES",
    "CORRECTION_CLAIM",
    "CORRECTION_EMPTY",
    "CORRECTION_END",
    "CORRECTION_NEED_NAME_AND_PHONE",
    "CORRECTION_START",
    "MAX_MODEL_CALLS",
    "MAX_OUTPUT_TOKENS",
    "PURPOSE",
    "Answer",
    "ReplyStreamer",
    "Surroundings",
    "TooManySteps",
    "TurnClosed",
    "UnconfirmedAction",
    "converse",
    "correction",
    "run_tool_call",
]

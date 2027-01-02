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
the earlier turn.

THE LANGUAGE CODE CHOSE (T386). A finished reply in another language than the one the
prompt names is never sent, nor streamed: it is asked for again in the same one
correction, and after that (or with no call or time left) code's own line goes out, the
news of what the turn did or that there is no answer (`language_lines.py`).

NO BOOKING WORDS WITHOUT A BOOKING (T313, the owner's yes 2026-12-19). Prose that says
an appointment was or is being made ("נקבע", "קבעתי", "רשמתי": `booking_words`) under
ANY outcome is held back and asked about again, the same one correction, unless a
booking backs that sentence: `create_booking` said booked in this turn, or the sentence
names the day and time of a booking the customer already has, or (a sentence with no
day, no time, not first person) a booking made in this chat and no look at the calendar
since (`Known`; wired in `turn.py`). The fixed message tells her to write "אשמח לקבוע" /
"אקבע"; it never invites a booking for a text that asks a question, and for the rest it
repeats `CORRECTION_NEED_YES`. For a customer who has a booking it does not say that
none exists, and when `create_booking` was called this turn and did not succeed it tells
her to say so plainly (it keys on the tool having been tried, never on a code; but a
booking whose result is unknown has its own text, `CORRECTION_UNKNOWN`, T330). If the
second reply still has the words, a `past` claim fails the turn `unconfirmed_action` and
is never sent; a `future` one ("בשמחה נקבע לכם תור": "we will set") goes out, since a
failed turn is worse than an ambiguous word, and is logged. A held text is never
streamed whole: the streamer withholds the reply (`ReplyStreamer`), and what it sent
before the words came is replaced by the next `partial`, `done` or `failed`. A normal
booking turn is at most three calls (a look at the calendar, `create_booking`, the
reply), so one held reply still fits `MAX_MODEL_CALLS`.

STREAMING (step 3). With a `TurnSink` the model is asked through `port.stream`, and
the text of the reply goes out as `partial` events while it is written, under rules
that keep the stream no more than the stored reply may say (`ReplyStreamer`): the
reply is JSON that starts with `outcome`, so nothing is sent before the outcome is
fully read; a reply whose outcome claims an action that no tool of this turn confirmed
is held back WHOLE, not even in part; and what is sent is cleaned as the stored reply
is (Markdown stripped, length cut). Text from a call that then turns out to ask for a
tool, or that fails, has been seen by the page; the next `partial`, `done` or `failed`
replaces it (`events.py`). An `action` event goes out right after `run_tool_call`
returned, so after its commit.

THE CALENDAR TOOLS (T301). `check_availability` and `create_booking` reach a calendar,
so they do not run inside one transaction around the call (ADR-030): `run_tool_call`
hands them to `tools.execute_calendar_tool`, which opens the short transactions
itself. In each of them `enter` takes the conversation's lock and checks the turn is
still open, and in the one that wrote the booking `leave` writes the `action` event.
No connection and no lock is held while the calendar answers. The turn's document,
clock and calendar are in the tool's context; code decides "now", never the model.

A RETURNING CUSTOMER'S BOOKING (T324, ADR-037 decisions 3 and 5). Right before a
`create_booking` in a chat whose contact has an upcoming booking from another chat,
the first transaction also reads those bookings, the calendar is asked again for them
(no transaction open; `earlier.py` keeps the result with the chat), and the tool's
context carries them with the text of every earlier reply of hers: the tool refuses
`existing_booking` while none of those replies named one.

A MOVE OR A CANCELLATION ON OUR OWN DIARY (T353). Where the customer has an appointment
ahead, the turn shows `propose_change` (`Surroundings.appointments` is the list it was
shown): the tool changes nothing, and code writes the summary under her words
(`diary_reply.change_reply`), one summary a message across booking and change. The yes
is read and the change made before any model is asked (`confirm_pending_change`). Words
that say something was moved or cancelled (`change_words`) with nothing behind them are
sent back once, then fail the turn, as booking words do, on every turn of our diary.

THE SUMMARY ON EVERY OTHER CALENDAR (T386). v1's booking calls there run as
`tools.execute_summed_tool`: `propose_booking` keeps the proposal with the chat, code
writes the summary under her words, and the yes books the stored values. `SummaryTurn`
(`summary_turn.py`) holds what this loop asks of such a turn.

THE SECOND RECEPTIONIST'S BOOKING (T344, ADR-045). `run_tool_call(..., simple=True)`
runs v2's calendar tools (`tools.SIMPLE_CALENDAR_TOOLS`: `propose_booking` and
`confirm_booking`, never `create_booking`); without it they are unknown tools. An
accepted proposal is kept with the chat like a look at the calendar, and a v2 call's
context carries the newest one, the proposal whose card her last reply names (`card` in
the stored reply, written by `simple.py`) and what the channel said of the customer
having it (`_card_context`).
"""

import asyncio
import json
import logging
import re
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
from typing import Any, get_args
from zoneinfo import ZoneInfo

from pydantic import ValidationError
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
from aibos_api.modules.receptionist.booking_sentences import NO_BOOKING_YET
from aibos_api.modules.receptionist.booking_words import (
    BookingClaim,
    Known,
    Slot,
    asks_a_question,
    may_become_claim,
    starts_then,
    unbacked_claim,
)
from aibos_api.modules.receptionist.change_sentences import (
    CALL_PROPOSE_CHANGE,
    CORRECTION_CHANGE_WORDS,
    DIARY_CHANGE_PROMPT_VERSION,
    NOT_FOR_A_CHANGE,
    ONE_OF_EACH,
    REPEATED_CHANGE,
)
from aibos_api.modules.receptionist.change_words import (
    NO_CHANGES,
    Changes,
    asks_to_change,
    unbacked_change,
    without_unbacked_change,
)
from aibos_api.modules.receptionist.conversations import (
    FAILED,
    PROPOSAL,
    BegunTurn,
    EventRow,
    SessionScope,
    is_open,
    is_record,
    lock_conversation,
    message_of,
    read_events,
    without_retried,
    write_event,
)
from aibos_api.modules.receptionist.diary_reply import (
    change_reply,
    no_change_reply,
    says_saved,
    summary_reply,
    with_questions,
)
from aibos_api.modules.receptionist.diary_sentences import (
    BOOK_IT_NOW,
    CALL_PROPOSE,
    DIARY_PROMPT_VERSION,
    NO_MORE_LOOKS,
    NOT_LOOKED_FOR,
    NOTHING_SAVED,
    ONE_SUMMARY,
    REPEATED_LOOK,
    SHOW_IT_AGAIN,
)
from aibos_api.modules.receptionist.earlier import Earlier, checked_against_calendar
from aibos_api.modules.receptionist.events import TurnSink
from aibos_api.modules.receptionist.language_check import Tongue
from aibos_api.modules.receptionist.language_lines import Speech
from aibos_api.modules.receptionist.models import (
    ACTION_OUTCOMES,
    MAX_REPLY_CHARS,
    ActionRecord,
    FailedBooking,
    Outcome,
    StoredReply,
    TextPart,
    TurnOutput,
)
from aibos_api.modules.receptionist.prompt import (
    FAILED_BOOKINGS,
    Prompt,
)
from aibos_api.modules.receptionist.replies import shown_text
from aibos_api.modules.receptionist.summary_turn import SummaryTurn
from aibos_api.modules.receptionist.whatsapp_texts import language_of
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.tools import (
    ATTEMPT,
    CALENDAR_TOOLS,
    CHANGE,
    DIARY_PROPOSE_BOOKING,
    DIARY_PROPOSE_CHANGE,
    HINTS,
    SIMPLE_CALENDAR_TOOLS,
    SUMMED_TOOLS,
    BookingSummary,
    CalendarError,
    CalendarPort,
    Change,
    ChangeAnswer,
    EarlierBooking,
    Enter,
    Leave,
    LookedTime,
    PresentAppointment,
    PresentAppointments,
    Proposal,
    Proposed,
    ToolContext,
    ToolOutcome,
    ToolRefusal,
    Upcoming,
    agreed_summary,
    as_data,
    asks_for_change,
    asks_to_book,
    confirm_change,
    execute,
    execute_calendar_tool,
    execute_change_proposal,
    execute_diary_proposal,
    execute_simple_tool,
    execute_summed_tool,
    hold_handoff,
    hold_message,
    knows_people,
    leaves_it_open,
    left_text,
    looked_times,
    named_choices,
    person_wished,
    present_appointments,
    reads_back,
    unchanged_text,
    unlooked_time,
    upcoming_bookings,
)
from aibos_api.modules.tools.confirmation import times_named

_log = logging.getLogger("aibos_api.modules.receptionist")

MAX_MODEL_CALLS = 4
# Past this much of a turn a read-back is not sent back for the name: half the turn's
# deadline (`turn.TURN_DEADLINE_SECONDS`), and what follows gets less than the rest of
# it, so that the reply in hand still goes out.
# A reply must be there this long after the turn began, a little before its deadline:
# a summary that is ready, or a reply in hand, still goes out.
REPLY_BY_SECONDS = 80.0
ASK_AGAIN_SECONDS = 45.0
NAME_ROUND_SECONDS = 35.0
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
# The same for a booking where code writes the summary and nobody said yes to one: she
# has no `create_booking` then, or it would be refused (T386).
CORRECTION_CLAIM_NO_YES = (
    "Your reply used the outcome booked, but nothing was booked in this turn. "
    f"{NO_BOOKING_YET}Use another outcome and do not say or suggest that it was done. "
)
# The same, when that tool WAS called in this turn and did not succeed (it was refused
# or it failed, whatever the code): calling it again is not what she should do first.
CORRECTION_CLAIM_REFUSED = (
    "Your reply used the outcome {outcome}, but {tool} was called in this turn and did "
    "not succeed, so nothing was done. Tell the customer plainly that it was not done, "
    "and follow the hint in the tool's result or ask the customer what they want to "
    "do. Use another outcome and do not say or suggest that it was done. "
)
# Her text says an appointment was or is being made and nothing backs it
# (`booking_words`).
CORRECTION_WORDS = (
    'Your reply says an appointment was or is being made (words like "נקבע", "קבעתי", '
    '"רשמתי"), but no booking exists: create_booking has not said booked in this turn. '
    'Do not use those words before it does. To offer, write "אשמח לקבוע" or "אקבע". '
)
# For a customer who has a booking: the sentence may be about that one.
CORRECTION_WORDS_KNOWN = (
    'Your reply says an appointment was or is being made (words like "נקבע", "קבעתי", '
    '"רשמתי"), but nothing new was booked in this turn: create_booking has not said '
    "booked. If you mean the appointment the customer already has, name its day and "
    "time as they are in your data and nothing else about it. To offer a new one, "
    'write "אשמח לקבוע" or "אקבע". '
)
# Only for a text that makes a statement, never for one that asks: the yes comes after
# the read-back, in the customer's next message.
CORRECTION_WORDS_INVITE = (
    "If the customer asked you to book, call create_booking now as your whole answer "
    "at this step. "
)
CORRECTION_WORDS_REFUSED = (
    "Your reply says an appointment was or is being made, but create_booking was "
    "called in this turn and did not succeed, so nothing was booked. Tell the customer "
    "plainly that it was not booked, and follow the hint in the tool's result or ask "
    'the customer what they want to do. Do not use "נקבע", "קבעתי" or "רשמתי". '
)
# T330: a booking was tried, in this turn or before, and nobody knows whether it was
# made (`booking_unconfirmed`). It replaces each text above that says "not booked".
CORRECTION_UNKNOWN = (
    "Your reply says, in its words or its outcome, that an appointment was or is being "
    "made, but it is not known whether create_booking made it: the calendar did not "
    "answer. Say neither that it is booked nor that it is not: say plainly that you "
    "could not confirm it, and offer to take a message so that the team checks it. "
    'Use another outcome than booked, and not the words "נקבע", "קבעתי" or "רשמתי". '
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


# An exception around `create_booking` (T330): the calendar may have the event, so
# "nothing was done" may be false. In `tried` it stands for an unknown result.
UNCONFIRMED = "booking_unconfirmed"
# T352: the salon cancelled or changed the appointment this booking made. Nothing she
# "already has" backs a booking word in that turn.
CHANGED = "booking_changed"
BOOKING_FAILED = json.dumps(
    {"status": "error", "error": UNCONFIRMED, "hint": HINTS[UNCONFIRMED]}
)

_OUTCOMES: frozenset[str] = frozenset(get_args(Outcome))


class ReplyStreamer:
    """Turns the growing JSON text of one model call into `partial` events.

    The text of a reply is the `text` of a JSON object whose first key is `outcome`.
    Nothing goes out until `outcome` is a complete word of the six (none is the start
    of another, so a complete one cannot grow into a different one). An outcome that
    claims an action nobody confirmed (`confirmed` is the set of this turn's results)
    stops this call's text for good. So does a text that says an appointment was or is
    being made (`booking_words`) in a sentence nothing backs (`known`: what the customer
    already has; `create_booking` confirmed in this turn backs all): it is withheld
    while it is written and, once whole, for good; only the `done` or `failed` of the
    turn, or the next call's text, can show anything. While the text so far ends within
    three words of one of those verbs, or in the start of one, it waits
    (the next words may make it a claim). What goes out is the stored reply's own
    cleaning of the text so far (`shown_text`), and only when it changed.

    THE WORK IS BOUNDED (review S2, C10). The text is cut before it is cleaned; it is
    cleaned again only when it grew by a twentieth (or when the next field began, so the
    text is whole), so the characters cleaned over a whole reply are a small multiple of
    its length, not its square; and once the text passes the bound nothing more is read.
    The `done` event carries the final text anyway."""

    def __init__(
        self,
        sink: TurnSink,
        confirmed: set[str],
        known: Known | None = None,
        tried: set[str] | None = None,
        claims_change: Callable[[str], bool] | None = None,
        tongue: Tongue | None = None,
    ) -> None:
        self._sink = sink
        self._tongue = tongue
        self._claims_change = claims_change
        self._confirmed = confirmed
        self._known = known
        self._tried = set() if tried is None else tried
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
        if self._tongue is not None:
            # No word of another language goes out (T386): one that may still become a
            # name waits, and a text that is whole is read as the stored reply is.
            if whole and self._tongue.is_wrong(shown):
                self._held = True
                return
            if not whole and self._tongue.not_yet(shown):
                return
        if self._claims_change is not None and self._claims_change(shown):
            self._held = whole
            return
        if "booked" not in self._confirmed:
            looked = "check_availability" in self._tried
            known = None if CHANGED in self._tried else self._known
            claim = unbacked_claim(shown, known, looked=looked) is not None
            if claim or (not whole and may_become_claim(shown)):
                # The words so far may still change (a "?" can end the clause): only
                # a text that is whole is held for good.
                self._held = whole
                return
        if over:
            self._finished = True  # the text is cut here for good
        if shown and shown != self._sent:
            self._sent = shown
            await self._sink.partial(shown)


@dataclass(frozen=True)
class Answer:
    """The verified answer of a turn, and how many false claims of an action were held
    back and asked about again on the way (0 or 1: a second one fails the turn), and one
    more for each reply sent back on our own diary (`DiaryLooks.wrong_with`, T352). A
    harness reads it from the stored reply: a corrected claim is not a clean pass."""

    output: TurnOutput
    held_back: int = 0
    # It ends with a summary whose yes is read only while it does: a change's (T353), a
    # booking's on a calendar that knows no people (T386).
    ends_with_summary: bool = False


# T381: the tools that write, and what a turn whose model failed must know of them. A
# call of one that was cut (the turn's deadline) or raised leaves no row to say what it
# did: the turn is then never tried again. One list per turn, set by `finish_turn`.
_WRITING_TOOLS = frozenset(
    {
        "create_booking",
        "confirm_booking",
        "take_message",
        "capture_lead",
        "handoff_to_human",
    }
)
DOUBTFUL_WRITES: ContextVar[list[str] | None] = ContextVar(
    "doubtful_writes", default=None
)


def wrote_something(rows: Sequence[EventRow], turn: int) -> bool:
    """Do the chat's rows of `turn` show a write, or one that may have happened: an
    action, a booking whose result nobody knows, a change the diary was asked for
    (T381)? A look, a proposal and a refused booking wrote nothing."""
    return any(
        ATTEMPT in r.payload
        or (FAILED in r.payload and r.payload[FAILED]["error"] == UNCONFIRMED)
        or ("tool" in r.payload and not is_record(r.payload))
        for r in rows
        if r.turn == turn and r.kind == "action"
    )


class TurnClosed(Exception):
    """The turn already has an ending (it was closed as interrupted): write nothing."""


class TooManySteps(Exception):
    """The model still asked for tools on its last allowed call."""


class UnconfirmedAction(Exception):
    """The model claimed an action, or a made booking in its words, that nothing of this
    turn confirmed, twice (or once with no call left to ask again)."""


_OUTCOME_OF_TOOL = {tool: outcome for outcome, tool in TOOL_OF_OUTCOME.items()}
_HANDOFF_TOOL = TOOL_OF_OUTCOME["handed_off"]


def unbacked_words(
    output: TurnOutput,
    confirmed: set[str],
    known: Known | None,
    tried: set[str],
) -> BookingClaim | None:
    """What her text claims of a made booking that nothing backs: nothing, once
    `create_booking` said booked in this turn."""
    if "booked" in confirmed:
        return None
    if CHANGED in tried:
        known = None
    looked = "check_availability" in tried
    return unbacked_claim(shown_text(output.text), known, looked=looked)


# The guard's two records (T313 A4): the eval runner counts them per attempt. Fixed
# codes and ids only, never a word of the customer or of her reply.
WORDS_HELD = "booking_words_held"
WORDS_KEPT = "booking_words_kept"
# T386: code's line went out in place of a reply in another language.
WRONG_LANGUAGE = "reply_language_replaced"


def _words_record(event: str, turn: BegunTurn, claim: BookingClaim) -> None:
    _log.warning(
        "booking words held"
        if event == WORDS_HELD
        else "booking words kept after one correction",
        extra={
            "fields": {
                "event": event,
                "kind": claim.kind,
                "business_id": str(turn.business_id),
                "conversation_id": str(turn.conversation_id),
                "turn": turn.turn,
            }
        },
    )


def failed_tools(tried: set[str], confirmed: set[str]) -> frozenset[str]:
    """The tools that ran in this turn and did not succeed (no outcome of theirs)."""
    return frozenset(
        t
        for t in tried
        if t in _OUTCOME_OF_TOOL and _OUTCOME_OF_TOOL[t] not in confirmed
    )


def _words_message(
    output: TurnOutput,
    known: Known | None,
    failed: frozenset[str],
    no_yes: bool = False,
) -> str:
    """The fixed message for words that claim a booking nothing backs. A tool that was
    tried and did not succeed: say so. A customer who has a booking: do not say that
    none exists. The call is invited only for a text that does not ask a question (the
    yes is the customer's NEXT message after a read-back), and then with the same
    words as a claimed outcome."""
    if "create_booking" in failed:
        return CORRECTION_WORDS_REFUSED
    base = CORRECTION_WORDS_KNOWN if known and known.has_booking else CORRECTION_WORDS
    if asks_a_question(shown_text(output.text)):
        return base
    if no_yes:
        return base + NO_BOOKING_YET.removeprefix("No booking exists. ")
    return (
        base
        + CORRECTION_WORDS_INVITE
        + CORRECTION_NEED_NAME_AND_PHONE
        + CORRECTION_NEED_YES
    )


def correction(
    output: TurnOutput,
    confirmed: set[str],
    *,
    known: Known | None = None,
    tried: set[str] | None = None,
    changes: Changes | None = None,
    language: str | None = None,
    no_yes: bool = False,
) -> str | None:
    """What is wrong with a well-formed answer, as the fixed message that asks for it
    again, or None when it is usable. Three things are wrong: it claims an action no
    tool of this turn confirmed, its text says an appointment was or is being made in
    a sentence nothing backs (`unbacked_words`), or its text is empty once cleaned
    (nothing to show; the verifier's F1 was `handed_off` with no text and no call).
    `tried` are the tools that ran in this turn: one that did not succeed is told so,
    and she is not told to call it again. A booking whose result is unknown (`tried`
    holds `UNCONFIRMED`, or `known.unknown`) is never told as "nothing was booked".
    `changes` (our own diary only): what backs words that say something was moved or
    cancelled (T353). `language`: what to say of a reply in another language, when it is
    in one (T386, `language_lines`). `no_yes`: code writes the summary here and the
    customer's message is a yes to none, so she is never told to call
    `create_booking`."""
    tried = set() if tried is None else tried
    failed = failed_tools(tried, confirmed)
    unknown = UNCONFIRMED in tried or (known is not None and known.unknown)
    parts: list[str] = []
    claimed_booked = False
    if output.outcome in ACTION_OUTCOMES and output.outcome not in confirmed:
        tool = TOOL_OF_OUTCOME[output.outcome]
        claimed_booked = output.outcome == "booked"
        if claimed_booked and unknown:
            parts.append(CORRECTION_UNKNOWN)
        elif tool in failed:
            parts.append(
                CORRECTION_CLAIM_REFUSED.format(outcome=output.outcome, tool=tool)
            )
        elif claimed_booked and no_yes:
            parts.append(CORRECTION_CLAIM_NO_YES)
        else:
            need = {
                "take_message": CORRECTION_NEED_NAME_AND_PHONE,
                "capture_lead": CORRECTION_NEED_NAME_AND_PHONE,
                "create_booking": CORRECTION_NEED_NAME_AND_PHONE + CORRECTION_NEED_YES,
            }.get(tool, "")
            parts.append(
                CORRECTION_CLAIM.format(outcome=output.outcome, tool=tool, need=need)
            )
    if not claimed_booked and unbacked_words(output, confirmed, known, tried):
        parts.append(
            CORRECTION_UNKNOWN
            if unknown
            else _words_message(output, known, failed, no_yes)
        )
    if changes is not None and unbacked_change(shown_text(output.text), changes):
        parts.append(CORRECTION_CHANGE_WORDS)
    if not shown_text(output.text):
        parts.append(CORRECTION_EMPTY)
    if language is not None:
        parts.append(language)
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
    # T352: a tool of this turn said the salon approves the booking itself.
    salon_approves: bool = False
    # T386: the booking the customer said yes to was refused in this turn.
    yes_refused: bool = False
    # T395: what she named a salon's line against in this turn (`ToolContext`).
    ruled_out: frozenset[tuple[uuid.UUID, datetime]] = frozenset()
    rule_asked: bool = False
    # T353: the customer's appointments this turn's list showed, which `propose_change`
    # names by number; empty where the tool is not shown.
    appointments: tuple[PresentAppointment, ...] = ()
    # T353: the names of the salon's people now; None where they could not be read.
    team: tuple[str, ...] | None = None
    # T353: a `handoff_to_human` now waits once (`DiaryLooks.holds_handoff`).
    hold_handoff: bool = False
    # T353: there, a message for the team waits until the chat spoke of one
    # (`tools.hold_message`).
    hold_message: bool = False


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


def unanswered_texts(rows: Sequence[EventRow], turn: int) -> tuple[str, ...]:
    """The customer's messages of the turns after her last reply and before turn `turn`,
    in order: a turn that ended with no reply (failed, paused, limited) leaves its
    message unanswered. The booking guard reads them beside the current message
    (`tools.confirmation`): a "no, on Wednesday" the customer never got an answer to
    still changes what her next "yes" agrees to."""
    answered = max(
        (r.turn for r in rows if r.kind == "reply" and r.turn < turn), default=0
    )
    return tuple(
        str(r.payload["text"])
        for r in rows
        if r.kind == "customer_message" and answered < r.turn < turn
    )


def stale_tap(
    rows: Sequence[EventRow], turn: int, same: frozenset[int] = frozenset()
) -> bool:
    """Does a tap in the messages the customer wrote after her last reply (this turn's
    included) answer anything but that reply? A tap's "כן" belongs to the reply it was
    made on (`tapped_turns` of the turn's first event, stored by the channel: the turn
    of that reply, 0 for an id or a title that is not this chat's): a "כן" on an older
    read-back is no yes to the newest one (T330 review S3). What the model is shown is
    the same as before; only the booking guard reads this. `same` are v2's earlier
    turns whose reply carried the same card: their choices are the card's too."""
    answered = max(
        (r.turn for r in rows if r.kind == "reply" and r.turn < turn), default=0
    )
    return any(
        not isinstance(t, int) or t < 1 or (t != answered and t not in same)
        for r in rows
        if r.kind == "customer_message" and answered < r.turn <= turn
        for t in r.payload.get("tapped_turns", ())
    )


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


def newest_proposal(rows: Sequence[EventRow]) -> Proposed | None:
    """The chat's newest stored proposal and the turn that made it (T344). One that
    cannot be read (written by other code) is none, never an older one."""
    for row in reversed(without_retried(rows)):
        if row.kind == "action" and PROPOSAL in row.payload:
            try:
                proposal = Proposal.model_validate(row.payload[PROPOSAL])
            except ValidationError:
                return None
            return Proposed(row.turn, proposal, row.seq)
    return None


def last_reply(rows: Sequence[EventRow], turn: int) -> EventRow | None:
    """Her last reply before turn `turn`, None when she has not replied."""
    return next(
        (r for r in reversed(rows) if r.kind == "reply" and r.turn < turn), None
    )


def _without_retaken(rows: Sequence[EventRow], turn: int) -> list[EventRow]:
    """The rows without the turns that ended `interrupted` and whose messages turn
    `turn` took again, and without the failed tries that were repeated (T381): the same
    words, not a message still unanswered."""
    rows = without_retried(rows)
    now = message_of(list(rows), turn)
    taken = set() if now is None else set(now.payload.get("sources", ()))
    again = {
        r.turn
        for r in rows
        if r.kind == "turn_failed"
        and r.payload.get("code") == "interrupted"
        and (sent := (message_of(list(rows), r.turn) or r).payload.get("sources"))
        and set(sent) <= taken
    }
    return [r for r in rows if r.turn not in again]


def _sums_up_here(world: Surroundings | None) -> bool:
    """May v1 book here, on a calendar that knows no people (T386)?"""
    return (
        world is not None
        and world.calendar is not None
        and not knows_people(world.calendar)
    )


def _shown_summary(rows: Sequence[EventRow], turn: BegunTurn) -> dict[str, Any]:
    """What v1's booking there reads of the chat (`tools.booking_summary`). Only on
    WhatsApp can a message be older than the reply before it: everywhere else the
    customer writes after she answered."""
    replied = last_reply(rows, turn.turn)
    seen, unread = _sent_and_read(rows, turn.turn)
    return {
        "proposed": newest_proposal(rows),
        "shown_card": None if replied is None else replied.payload.get("card"),
        "reply_seen": seen or turn.channel != "whatsapp",
        "unread": unread,
    }


def _card_context(rows: Sequence[EventRow], turn: int) -> dict[str, Any]:
    """What v2's booking reads of the chat (`tools.booking_proposal`)."""
    replied = last_reply(rows, turn)
    message = message_of(list(rows), turn)
    said = {} if message is None else message.payload
    taps = said.get("tapped_turns", ())
    proposed = newest_proposal(rows)
    shown = None if replied is None else replied.payload.get("card")
    # The replies that hold the card of the last one: the same proposal's, when the
    # card was shown again after a question.
    copies = frozenset(
        r.turn
        for r in rows
        if proposed is not None
        and shown == proposed.seq
        and r.kind == "reply"
        and r.turn < turn
        and r.payload.get("card") == shown
    )
    # A tap on the card proves by itself that the customer had it.
    tapped = bool(taps) and set(taps) <= copies
    return {
        "proposed": proposed,
        "shown_card": shown,
        "reply_seen": bool(said.get("reply_seen")) or tapped,
        "unread": bool(said.get("unread")),
        "stale_tap": stale_tap(rows, turn, copies),
    }


def _sent_and_read(rows: Sequence[EventRow], turn: int) -> tuple[bool, bool]:
    """For a yes to a change (T353) or to a booking's summary (T386): had the customer
    been sent her last reply when they wrote (the channel says so, or they tapped on
    it), and is there nothing since that reply that was not read (a voice note, a
    picture)?"""
    rows = without_retried(rows)
    replied = last_reply(rows, turn)
    since = 0 if replied is None else replied.turn
    message = message_of(list(rows), turn)
    said = {} if message is None else message.payload
    taps = said.get("tapped_turns", ())
    seen = bool(said.get("reply_seen")) or (bool(taps) and set(taps) == {since})
    unread = any(
        r.payload.get("unread")
        for r in rows
        if r.kind == "customer_message" and since < r.turn <= turn
    )
    return seen, unread


def _context(
    turn: BegunTurn,
    rows: Sequence[EventRow],
    permissions: frozenset[str],
    world: Surroundings | None,
    earlier: tuple[EarlierBooking, ...] = (),
    *,
    simple: bool = False,
) -> ToolContext:
    """`simple` is a v2 turn's: it reads the chat's proposals and card. v1 reads the
    summary it showed, where code writes one (`_sums_up_here`)."""
    rows = without_retried(rows)  # T381: a try that is repeated never happened
    context = ToolContext(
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
        # T352: the starts and people the chat's looks returned (none of another
        # calendar's).
        looked=looked_times(
            r.payload["read"]
            for r in rows
            if r.kind == "action" and "read" in r.payload
        ),
        unanswered_texts=unanswered_texts(rows, turn.turn),
        stale_tap=stale_tap(rows, turn.turn),
        unconfirmed=unconfirmed_keys(rows),
        channel=turn.channel,
        earlier_bookings=earlier,
        replies=reply_texts(rows, turn.turn) if earlier else (),
        replies_after=replies_after(rows, turn.turn)
        if world is not None and knows_people(world.calendar)
        else (),
        salon_approves=world is not None and world.salon_approves,
        yes_refused=world is not None and world.yes_refused,
        ruled_out=frozenset() if world is None else world.ruled_out,
        rule_asked=world is not None and world.rule_asked,
    )
    if not simple:
        if _sums_up_here(world):
            return replace(context, **_shown_summary(rows, turn))
        return context
    return replace(
        context,
        unanswered_texts=unanswered_texts(_without_retaken(rows, turn.turn), turn.turn),
        **_card_context(rows, turn.turn),
    )


def replies_after(rows: Sequence[EventRow], turn: int) -> tuple[tuple[int, str], ...]:
    """The text of every reply of hers before turn `turn`, each with the number of the
    customer's messages written before it (`ToolContext.replies_after`)."""
    said = 0
    out: list[tuple[int, str]] = []
    for row in rows:
        if row.kind == "customer_message":
            said += 1
        elif row.kind == "reply" and row.turn < turn:
            parts = StoredReply.model_validate(row.payload).parts
            text = "\n".join(p.text for p in parts if isinstance(p, TextPart))
            out.append((said, text))
    return tuple(out)


def _record(outcome: ToolOutcome) -> dict[str, Any] | None:
    """What the chat keeps of a calendar call that is no action: a look, a booking
    the calendar did not let through, or a proposal of v2's. A refusal that offered
    other times (our own diary, T352) keeps them as a look too, so that a yes to one of
    them can be booked."""
    if outcome.read is not None:
        return {"read": outcome.read}
    if outcome.proposal is not None:
        return {PROPOSAL: outcome.proposal}
    if outcome.change is not None:
        return {CHANGE: outcome.change}
    if outcome.attempt is not None:
        return {ATTEMPT: outcome.attempt}
    kept: dict[str, Any] = {}
    if outcome.booking_key is not None and outcome.error_code in FAILED_BOOKINGS:
        failed = FailedBooking(
            tool=outcome.tool or "create_booking",
            version=outcome.version or 0,
            error=outcome.error_code,
            booking_key=outcome.booking_key,
        )
        kept[FAILED] = failed.model_dump(mode="json")
    if outcome.offered is not None:
        kept["read"] = outcome.offered
    return kept or None


def unconfirmed_keys(rows: Sequence[EventRow]) -> frozenset[str]:
    """The keys of this chat's bookings whose result nobody knows (T330)."""
    return frozenset(
        str(r.payload[FAILED]["booking_key"])
        for r in rows
        if r.kind == "action"
        and FAILED in r.payload
        and r.payload[FAILED]["error"] == UNCONFIRMED
    )


# The calls before which a returning customer's earlier bookings are read again.
_BOOKING_CALLS = frozenset({"create_booking", "propose_booking", "confirm_booking"})


def _in_turn(turn: BegunTurn, first: Sequence[EventRow]) -> tuple[Enter, Leave]:
    """`enter` and `leave` of a tool that opens its own transactions: `enter` takes the
    conversation's lock and checks the turn is still open, `leave` writes what the chat
    keeps of the call, in the transaction that wrote it. `first`: the chat's rows."""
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
        # A booking that did not go through is kept the same way (T330), in the
        # transaction of its refusal (`prompt.failed_block`).
        if outcome.proposal is not None and any(
            r.turn == turn.turn and PROPOSAL in r.payload for r in held[0]
        ):
            raise ToolRefusal("already_proposed")
        payload = outcome.action if outcome.action is not None else _record(outcome)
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

    return enter, leave


async def _open_rows(scope: SessionScope, turn: BegunTurn) -> list[EventRow]:
    async with scope() as session:
        rows = await read_events(session, turn.business_id, turn.conversation_id)
    if not is_open(rows, turn.turn):
        raise TurnClosed
    return rows


async def listed_appointments(
    scope: SessionScope,
    turn: BegunTurn,
    permissions: frozenset[str],
    world: Surroundings,
) -> PresentAppointments | None:
    """The chat's contact's appointments as our own diary has them now (T353), for the
    turn's list. None where the diary cannot say. Raises `TurnClosed`."""
    rows = await _open_rows(scope, turn)
    enter, _ = _in_turn(turn, rows)
    try:
        return await present_appointments(
            scope, _context(turn, rows, permissions, world), enter=enter
        )
    except CalendarError:
        return None


async def confirm_pending_change(
    scope: SessionScope,
    turn: BegunTurn,
    permissions: frozenset[str],
    world: Surroundings,
) -> ChangeAnswer | None:
    """Is the customer's message a yes to the move or cancellation her last reply asked
    about? Then code makes it and words the reply, and no model is asked (T353 point 6).
    None: the message is the model's. Raises `TurnClosed`."""
    rows = await _open_rows(scope, turn)
    enter, leave = _in_turn(turn, rows)
    seen, unread = _sent_and_read(rows, turn.turn)
    context = replace(
        _context(turn, rows, permissions, world), reply_seen=seen, unread=unread
    )
    return await confirm_change(scope, context, enter=enter, leave=leave)


def summary_agreed(
    turn: BegunTurn,
    rows: Sequence[EventRow],
    permissions: frozenset[str],
    world: Surroundings,
) -> Proposal | None:
    """The summary the customer's message says yes to (T386, `tools.agreed_summary`).
    None where a turn after that reply booked already, and failed before it said so."""
    replied = last_reply(without_retried(rows), turn.turn)
    if replied is None or any(
        r.turn > replied.turn and r.payload.get("tool") == "create_booking"
        for r in rows
        if r.kind == "action"
    ):
        return None
    return agreed_summary(_context(turn, rows, permissions, world))


async def _run_calendar_call(
    scope: SessionScope,
    turn: BegunTurn,
    call: ToolCall,
    permissions: frozenset[str],
    world: Surroundings | None,
    simple: bool,
) -> ToolOutcome:
    """A call of a calendar tool (v1's or, with `simple`, v2's): the tool opens its own
    short transactions (before and after the calendar call, never during it). In each of
    them `enter` takes the conversation's lock and checks the turn is still open, and
    in the one that writes a success `leave` writes the `action` event with it."""
    # T324 (ADR-037 decisions 3 and 5): right before a booking, the contact's upcoming
    # bookings from other chats, read in the same short transaction and then checked
    # against the calendar again (no transaction open), so the refusal of an unnamed
    # one rests on what the calendar holds now.
    rebook = (
        call.name in _BOOKING_CALLS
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
    context = _context(turn, first, permissions, world, earlier.bookings, simple=simple)
    enter, leave = _in_turn(turn, first)

    if call.name == DIARY_PROPOSE_CHANGE.name:
        assert world is not None
        return await execute_change_proposal(
            scope, context, call.input, world.appointments, enter=enter, leave=leave
        )
    if not simple and _sums_up_here(world):
        return await execute_summed_tool(
            scope, context, call.name, call.input, enter=enter, leave=leave
        )
    if not simple and call.name == DIARY_PROPOSE_BOOKING.name:
        return await execute_diary_proposal(scope, context, call.input, enter=enter)
    run = execute_simple_tool if simple else execute_calendar_tool
    return await run(scope, context, call.name, call.input, enter=enter, leave=leave)


async def run_tool_call(
    scope: SessionScope,
    turn: BegunTurn,
    call: ToolCall,
    permissions: frozenset[str],
    world: Surroundings | None = None,
    *,
    simple: bool = False,
) -> ToolOutcome:
    """One tool call in one transaction, as the module docstring says (the calendar
    tools in the steps of `tools.booking`, each of them a short transaction of this
    kind). `simple` is a v2 turn's: its own calendar tools. Raises `TurnClosed` when
    the turn is not open (it has an ending, or its message is not there); the
    transaction then wrote nothing."""
    try:
        return await _call_tool(scope, turn, call, permissions, world, simple=simple)
    except TurnClosed:
        raise
    except BaseException:  # a cancellation too: the deadline may cut a write
        doubtful = DOUBTFUL_WRITES.get()
        if doubtful is not None and call.name in _WRITING_TOOLS:
            doubtful.append(call.name)
        raise


async def _call_tool(
    scope: SessionScope,
    turn: BegunTurn,
    call: ToolCall,
    permissions: frozenset[str],
    world: Surroundings | None,
    *,
    simple: bool,
) -> ToolOutcome:
    summed_up = (  # on our own diary only: elsewhere v1 has no such tool
        not simple
        and world is not None
        and knows_people(world.calendar)
        and (
            call.name == DIARY_PROPOSE_BOOKING.name
            # Only where the turn showed it, with its list (T353).
            or (call.name == DIARY_PROPOSE_CHANGE.name and bool(world.appointments))
        )
    )
    tools = SUMMED_TOOLS if _sums_up_here(world) else CALENDAR_TOOLS
    if summed_up or call.name in (SIMPLE_CALENDAR_TOOLS if simple else tools):
        return await _run_calendar_call(scope, turn, call, permissions, world, simple)
    async with scope() as session:
        await lock_conversation(session, turn.conversation_id)
        rows = await read_events(session, turn.business_id, turn.conversation_id)
        if not is_open(rows, turn.turn):
            raise TurnClosed
        context = _context(turn, rows, permissions, world, simple=simple)
        if (
            call.name == _HANDOFF_TOOL
            and world is not None
            and world.hold_handoff
            and call.input.get("reason") != "complaint"
            and not person_wished(context.customer_texts)
        ):
            outcome = await hold_handoff(session, context)
        else:
            held = None
            if (
                call.name in _SAVES_FOR_TEAM
                and world is not None
                and world.hold_message
            ):
                held = await hold_message(session, context, call.name)
            outcome = held or await execute(session, context, call.name, call.input)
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


# The guard's refusals of `create_booking`: the customer has not agreed to it yet.
_NO_YES = frozenset({"not_confirmed", "not_a_yes", "read_back_incomplete"})
_SAVES_FOR_TEAM = frozenset({"take_message", "capture_lead"})
# A tool of `_SAVES_FOR_TEAM` or a hand-over that code held, and nothing ran.
_HELD_CALLS = frozenset({"message_not_asked", "handoff_not_asked"})
_SAYS_NO = re.compile(r"\W*(?:(?:לא|אל)(?![א-ת])|(?:no|don.?t)\b)", re.IGNORECASE)


def says_no(text: str) -> bool:
    """Does a message of the customer's start with a "no"?"""
    return _SAYS_NO.match(text) is not None


# Tools that change nothing.
_LOOK_ONLY = frozenset(
    {"check_availability", DIARY_PROPOSE_BOOKING.name, DIARY_PROPOSE_CHANGE.name}
)
# Each sums something up under the reply, and changes nothing.
_SUMS_UP = frozenset({DIARY_PROPOSE_BOOKING.name, DIARY_PROPOSE_CHANGE.name})

# A reply about the appointment the customer has ("the appointment", "to cancel").
_OF_HERS = re.compile(
    r"תור|לבטל|להזיז|להעביר|\b(?:appointment|cancel|move)\b", re.IGNORECASE
)


def of_the_appointment_had(text: str, booked: tuple[Slot, ...]) -> bool:
    """Does `text` speak of the appointment the customer has: it names it or its
    change, and every time it writes is one of `booked`? Then no booking's summary is
    due."""
    times = times_named(text)
    return bool(
        _OF_HERS.search(text) and times and times <= {slot.time for slot in booked}
    )


@dataclass
class DiaryLooks:
    """What code knows of a turn on our own diary (T352): what its looks returned, so
    that the same answer is not sent twice, who each time is with, and what the reply
    has wrong before a customer sees it (`wrong_with`). `summary`: the booking she
    asked the system to sum up in this turn; `to_ask`: the salon's questions that had to
    be asked first."""

    world: Surroundings
    looked: list[LookedTime]
    agreed: LookedTime | None = None  # the time the customer has just said yes to
    saved: bool = False  # an earlier turn of this chat saved something
    customer_texts: tuple[str, ...] = ()  # the customer's messages, the newest too
    phone_known: bool = True  # the channel gives the number
    booked: tuple[Slot, ...] = ()  # when the customer's bookings are
    answers: set[str] = field(default_factory=set)
    asked: set[str] = field(default_factory=set)  # what she was asked to put right
    rounds: int = 0  # how many replies were sent back
    held: Answer | None = None  # the last of them
    acted: bool = False  # after that she used a tool that does something
    open_summary: bool = False  # her last reply asked, and this message is no yes
    unread: bool = False  # the guard refused a booking of this turn: no yes to it
    summary: BookingSummary | None = None
    to_ask: tuple[str, ...] = ()
    approval: bool = False  # a tool of this turn said the salon approves it itself
    change: Change | None = None  # the move or cancellation to sum up (T353)
    changes: Changes = NO_CHANGES  # what backs words of a change made
    can_change: bool = False  # this turn shows `propose_change`
    speaks: str | None = None  # the language code chose for the turn (T386)
    change_refused: bool = False  # a `propose_change` of this turn was
    refused_calls: set[str] = field(default_factory=set)  # each with its input
    held_calls: set[str] = field(default_factory=set)  # held by code: none of them ran
    handoff_seen: bool = False  # this turn has called `handoff_to_human`
    began: float = field(default_factory=time.monotonic)
    looked_before: int = field(init=False)  # of `looked`, those of earlier turns

    def __post_init__(self) -> None:
        self.looked_before = len(self.looked)

    @property
    def language(self) -> str:
        """`he` or `en`, for what code writes into the reply."""
        return self.speaks or language_of(self.customer_texts)

    def round_ends(self) -> float:
        """When the model's next answer is waited for no longer (the loop's clock)."""
        left = self.began + REPLY_BY_SECONDS - time.monotonic()
        return asyncio.get_running_loop().time() + min(NAME_ROUND_SECONDS, left)

    def holds_handoff(self) -> bool:
        """Of the turn's FIRST `handoff_to_human` (T353): it waits once where what the
        customer asks to change cannot be changed here. Whether a person was
        asked for is read from the chat, where the call is run."""
        first, self.handoff_seen = not self.handoff_seen, True
        return first and self.cannot_change()

    def nothing_ran(self, tried: set[str]) -> bool:
        """Did this turn only look, sum up, or call what code held?"""
        return tried - self.held_calls <= _LOOK_ONLY

    def declined(self) -> bool:
        """Is the newest message no request for a change: a no to her summary, or
        something else? Words of a change made are then of nothing that was asked. Not
        where this chat made one."""
        newest = self.customer_texts[-1] if self.customer_texts else ""
        return (
            self.can_change
            and not self.changes.made
            and (says_no(newest) or not asks_for_change([newest]))
        )

    def nothing_changed(self) -> Answer:
        """In place of words of a change nothing made that she wrote twice: that
        nothing was changed, and how their one appointment stands, as the diary has
        it."""
        of = self.world.appointments
        one = (of[0].start, of[0].person) if len(of) == 1 else None
        text = unchanged_text(one, self.language)
        said = TurnOutput(outcome="answered", text=text, choices=[], facts=[])
        return Answer(said, held_back=self.rounds + 1)

    def cannot_change(self) -> bool:
        """Is there an appointment of theirs that cannot be changed here, or do they
        ask to change one while none is listed (the salon wrote it in itself, or it is
        somebody else's)?"""
        if not self.can_change:
            return asks_for_change(self.customer_texts[-2:])
        return self.change_refused or not all(
            a.changeable for a in self.world.appointments
        )

    def content_of(self, outcome: ToolOutcome, given: object = None) -> str:
        """The tool result she gets for `outcome`; `given`: the call's input."""
        self.approval = self.approval or outcome.error_code == "approval_needed"
        if outcome.change is not None:
            self.change = Change.model_validate(outcome.change)
        if outcome.tool == DIARY_PROPOSE_BOOKING.name:
            if outcome.summary is not None:
                if self.change is not None:
                    return ONE_OF_EACH
                if self.summary is not None:
                    return ONE_SUMMARY
                self.summary, self.to_ask = outcome.summary, ()
            # A later refusal for something else does not make the question asked.
            self.to_ask = outcome.to_ask or self.to_ask
        elif outcome.error_code in _NO_YES:
            self.unread = True
        self.looked += looked_times(r for r in (outcome.read, outcome.offered) if r)
        if outcome.tool == DIARY_PROPOSE_CHANGE.name and outcome.is_error:
            self.change_refused = True
            call = json.dumps(given, sort_keys=True, default=str) + outcome.content
            if call in self.refused_calls:
                return REPEATED_CHANGE
            self.refused_calls.add(call)
        if outcome.read is None or outcome.is_error:
            return outcome.content
        repeated = outcome.content in self.answers
        self.answers.add(outcome.content)
        return REPEATED_LOOK if repeated else outcome.content

    def changes_now(self, tried: set[str], confirmed: set[str]) -> Changes:
        """`changes`, and what this turn learnt: a booking of this chat that the salon
        cancelled or changed (`booking_changed`), and what it saved. A booking made in
        it, or one not known, is at a time the list of appointments does not hold."""
        changes = self.changes
        if CHANGED in tried:
            changes = replace(changes, gone=True, moved=True)
        if not changes.wide:
            return changes
        if "booked" in confirmed or UNCONFIRMED in tried:
            changes = replace(changes, placed=())
        return replace(changes, acted=changes.acted or bool(confirmed))

    def summed_up(
        self, said: TurnOutput | None, confirmed: set[str], tried: set[str], held: int
    ) -> Answer | None:
        """The reply with the summary code writes, when she asked for one in this turn:
        a change's, also after a booking made in it; a booking's when nothing was
        booked, or may have been, since."""
        if self.change is not None and UNCONFIRMED not in tried:
            return self._with_change(self.change, said, confirmed, tried, held)
        if self.summary is None or "booked" in confirmed or UNCONFIRMED in tried:
            return None
        saved = self.saved or bool(confirmed)

        def claims(sentence: str) -> bool:
            return (
                unbacked_claim(sentence, None, looked=True) is not None
                or unbacked_change(sentence, self.changes_now(tried, confirmed))
                or (not saved and says_saved(sentence))
            )

        done = said is not None and said.outcome in confirmed
        if said is not None and said.outcome in ACTION_OUTCOMES and not done:
            said = None  # what she says beside a false claim is not trusted either
        output = summary_reply(said, self.summary, self.language, claims=claims)
        if said is not None and done:
            output = output.model_copy(update={"outcome": said.outcome})
        return Answer(output, held_back=held)

    def _with_change(
        self,
        change: Change,
        said: TurnOutput | None,
        confirmed: set[str],
        tried: set[str],
        held: int,
    ) -> Answer:
        booked = "booked" in confirmed
        saved = self.saved or bool(confirmed)

        def claims(sentence: str) -> bool:
            return (
                unbacked_change(sentence, self.changes_now(tried, confirmed))
                or (
                    not booked
                    and unbacked_claim(sentence, None, looked=True) is not None
                )
                or (not saved and says_saved(sentence))
            )

        done = said is not None and said.outcome in confirmed
        # What she says beside a false claim is not trusted either.
        if said is not None and said.outcome in ACTION_OUTCOMES and not done:
            said = None
        output = change_reply(
            said,
            change,
            self.language,
            claims=claims,
            booked=booked,
        )
        if said is not None and done:
            output = output.model_copy(update={"outcome": said.outcome})
        return Answer(output, held_back=held, ends_with_summary=True)

    def only_questions(self) -> Answer | None:
        """The salon's questions that had to be asked, when she gave no reply."""
        if not self.to_ask:
            return None
        none = TurnOutput(outcome="clarify", text="", choices=[], facts=[])
        return Answer(with_questions(none, self.to_ask), held_back=self.rounds)

    def _left_about(
        self, said: TurnOutput, confirmed: set[str], tried: set[str]
    ) -> PresentAppointment | None:
        """Their one appointment, where the customer asked for a change that cannot be
        made here and all this turn did was to leave the team a message."""
        if (
            not self.can_change
            or confirmed != {"message_taken"}
            or said.outcome != "message_taken"
            or tried & {UNCONFIRMED, CHANGED}
            or self.changes.made
            or len(self.world.appointments) != 1
            or self.world.appointments[0].changeable
            # The message it was left for, and the one before.
            or not asks_for_change(self.customer_texts[-2:])
        ):
            return None
        return self.world.appointments[0]

    def message_left(
        self, said: TurnOutput, confirmed: set[str], tried: set[str]
    ) -> Answer | None:
        """The reply code writes after such a message (T353, paid run 2d: her own words
        could be read as a cancellation). Only when hers tells nothing else of the salon
        than a policy; else hers is checked as any, and `stands_still` ends it."""
        one = self._left_about(said, confirmed, tried)
        if one is None or any(not key.startswith("policies/") for key in said.facts):
            return None
        text = left_text(one.start, one.person, one.name, self.language)
        return Answer(said.model_copy(update={"text": text, "choices": []}))

    def stands_still(
        self, answer: Answer, confirmed: set[str], tried: set[str]
    ) -> Answer:
        """Her own reply after such a message, ended by code with how the appointment
        stands (paid run 2f: "it will not take place")."""
        one = self._left_about(answer.output, confirmed, tried)
        if one is None:
            return answer
        stands = unchanged_text((one.start, one.person), self.language)
        text = f"{answer.output.text}\n\n{stands}"
        return replace(answer, output=answer.output.model_copy(update={"text": text}))

    def _maybe_free(self) -> list[LookedTime]:
        """The times of this chat's looks that a choice could offer: not one of an
        earlier turn that the customer has since booked, with that same person."""
        hers = {(a.person_id, a.start) for a in self.world.appointments}
        return [
            t
            for i, t in enumerate(self.looked)
            if i >= self.looked_before or (t.person_id, t.start) not in hers
        ]

    def complete(self, answer: Answer) -> Answer:
        """`answer`, with the salon's questions that had to be asked and it left out.
        Choices that name the customer's appointments say whose each is (T353)."""
        team = self.world.team
        if self.can_change and team is not None and answer.output.choices:
            zone = ZoneInfo(self.world.document.business.time_zone)
            choices = named_choices(
                answer.output.choices,
                self.world.appointments,
                zone,
                asks=shown_text(answer.output.text),
                team=[*team, *(a.person for a in self.world.appointments)],
                looked=self._maybe_free(),
                today=self.world.clock().astimezone(zone).date(),
            )
            output = answer.output.model_copy(update={"choices": choices})
            answer = replace(answer, output=output)
        if not self.to_ask:
            return answer
        return replace(answer, output=with_questions(answer.output, self.to_ask))

    def wrong_with(
        self, answer: Answer, confirmed: set[str], tried: set[str]
    ) -> str | None:
        """What to tell her of a well-formed reply before it is sent: it says something
        was saved and nothing was; it asks again about the booking the customer said
        yes to; it reads a booking back or asks whether to book in her own words, where
        code writes that message; it asks in her own words whether to move or cancel
        (a turn that shows `propose_change`); it offers a time no look returned; the
        customer answered the summary with no yes, and it is not shown again. Each is
        told once.
        None when it is fine; when this turn did something (she may be offering another
        booking after it: that reply must reach the customer); and when too little of
        the turn's time is left."""
        if confirmed or time.monotonic() - self.began > ASK_AGAIN_SECONDS:
            return None
        text = shown_text(answer.output.text)
        document = self.world.document
        zone = ZoneInfo(document.business.time_zone)
        names = {s.id: s.name for s in document.services}
        # A time the customer has already is spoken of, not asked for.
        looked = [
            t
            for t in self.looked
            if not starts_then(self.booked, t.start.astimezone(zone))
        ]
        found: dict[str, str] = {}
        if not self.saved and says_saved(text):
            found["saved"] = NOTHING_SAVED
        # Told alone: it asks for a booking, not for a reply to rewrite.
        told_to_book = "agreed" in self.asked
        if self.agreed and not told_to_book and "create_booking" not in tried:
            own = (*names.values(), document.business.name, self.agreed.person)
            if asks_to_book(text, self.agreed.start, own):
                found.pop("saved", None)
                found["agreed"] = book_it_now(self.agreed, names)
        today = self.world.clock().astimezone(zone).date()
        if "agreed" not in found:
            choices = answer.output.choices
            salon = (*names.values(), document.business.name)
            hers = told_to_book or UNCONFIRMED in tried
            # Neither asked for the summary nor made a try that ended otherwise.
            silent = not tried & _SUMS_UP and (
                "create_booking" not in tried or self.unread
            )
            if not hers and reads_back(text, choices, looked, today=today, own=salon):
                found["summary"] = CALL_PROPOSE
            elif self.open_summary and silent:
                found["open"] = SHOW_IT_AGAIN
            elif (
                silent
                and not (hers or self.approval or self.saved)
                # T353: a true line about the appointment waits for no summary.
                and not (self.can_change and of_the_appointment_had(text, self.booked))
                and leaves_it_open(text, choices, looked)
            ):
                found["summary"] = CALL_PROPOSE
            if not self.approval:
                unlooked = unlooked_time(
                    text,
                    choices,
                    self.looked,
                    today=today,
                    booked=[slot.time for slot in self.booked],
                    own=salon,
                )
                if unlooked is not None:
                    found["look"] = NOT_LOOKED_FOR.format(time=unlooked)
        if self.can_change and "summary" in found:
            found["summary"] += NOT_FOR_A_CHANGE
        # T353: she asks whether to move or cancel, where code writes that question.
        # It takes the place of what a booking's reply is sent back for: the tool
        # checks the time itself, and the same reply again goes out.
        if (
            self.can_change
            and DIARY_PROPOSE_CHANGE.name not in tried
            and asks_to_change(text)
        ):
            for kind in ("summary", "open", "look"):
                found.pop(kind, None)
            found["change"] = CALL_PROPOSE_CHANGE
        told = [t for kind, t in found.items() if kind not in self.asked]
        if not told:
            return None
        self.asked |= set(found)
        self.rounds += 1
        self.held = replace(answer, held_back=answer.held_back + 1)
        self.acted = False  # this reply already knows of what she tried before it
        return "\n".join(told)


def book_it_now(agreed: LookedTime, services: Mapping[uuid.UUID, str]) -> str:
    """`BOOK_IT_NOW` for the time the customer said yes to."""
    return BOOK_IT_NOW.format(
        service=as_data(services.get(agreed.service_id, "")),
        start=agreed.start.isoformat(),
        name=as_data(agreed.person),
    )


def _not_run(calls: Sequence[ToolCall]) -> Message:
    """The answer to looks that were not run: no step is left to use them in."""
    return Message(
        role="user",
        content=tuple(
            ToolResultBlock(tool_use_id=c.id, content=NO_MORE_LOOKS, is_error=True)
            for c in calls
        ),
    )


async def _run_tools(
    scope: SessionScope,
    turn: BegunTurn,
    calls: Sequence[ToolCall],
    permissions: frozenset[str],
    confirmed: set[str],
    sink: TurnSink | None = None,
    world: Surroundings | None = None,
    tried: set[str] | None = None,
    *,
    simple: bool = False,
    looks: "DiaryLooks | None" = None,
    speech: Speech | None = None,
    sums: SummaryTurn | None = None,
) -> Message:
    """`looks` (our own diary only): an answer she already has in this turn is not sent
    again (`REPEATED_LOOK`). `speech` and `sums` hear what was done (T386)."""
    results: list[ToolResultBlock] = []
    tried = set() if tried is None else tried
    for position, call in enumerate(calls):
        if position >= MAX_TOOL_CALLS_PER_REPLY:
            results.append(
                ToolResultBlock(
                    tool_use_id=call.id, content=TOO_MANY_CALLS, is_error=True
                )
            )
            continue
        if (
            call.name == DIARY_PROPOSE_CHANGE.name
            and looks is not None
            and looks.summary is not None
        ):
            results.append(
                ToolResultBlock(tool_use_id=call.id, content=ONE_OF_EACH, is_error=True)
            )
            continue
        tried.add(call.name)
        # v1's call stays exactly what it was.
        run = partial(run_tool_call, simple=True) if simple else run_tool_call
        try:
            around = world
            if looks is not None and looks.approval:
                around = replace(looks.world, salon_approves=True)
            if sums is not None and world is not None:
                around = replace(
                    world,
                    yes_refused=sums.refused,
                    ruled_out=frozenset(sums.ruled_out),
                    rule_asked=sums.rule_asked,
                )
            if (
                call.name == _HANDOFF_TOOL
                and looks is not None
                and looks.holds_handoff()
            ):
                around = replace(around or looks.world, hold_handoff=True)
            if (
                call.name in _SAVES_FOR_TEAM
                and looks is not None
                and looks.cannot_change()
            ):
                around = replace(around or looks.world, hold_message=True)
            if looks is not None:
                looks.held_calls.discard(call.name)
            outcome = await run(scope, turn, call, permissions, around)
            if looks is not None and outcome.error_code in _HELD_CALLS:
                looks.held_calls.add(call.name)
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
            booking = call.name == ("confirm_booking" if simple else "create_booking")
            if booking:
                tried.add(UNCONFIRMED)
            results.append(
                ToolResultBlock(
                    tool_use_id=call.id,
                    content=BOOKING_FAILED if booking else TOOL_FAILED,
                    is_error=True,
                )
            )
            continue
        if outcome.error_code in (UNCONFIRMED, CHANGED):
            tried.add(outcome.error_code)
        if outcome.outcome is not None:
            confirmed.add(outcome.outcome)
        if speech is not None:
            speech.heard(outcome)
        if sums is not None:
            sums.heard(outcome)
        if outcome.action is not None and sink is not None:
            # After the commit of `run_tool_call`: the row is there.
            await sink.action(ActionRecord.model_validate(outcome.action))
        content = outcome.content
        if looks is not None:
            content = looks.content_of(outcome, call.input)
        results.append(
            ToolResultBlock(
                tool_use_id=call.id, content=content, is_error=outcome.is_error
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
    known: Known | None = None,
    looked: Sequence[LookedTime] = (),
    agreed: LookedTime | None = None,
    saved: bool = False,
    customer_texts: Sequence[str] = (),
    open_summary: bool = False,
    changes: Changes = NO_CHANGES,
    speech: Speech | None = None,
    sums: SummaryTurn | None = None,
) -> Answer:
    """Ask the model, run its tools, and return the verified answer of this turn. With a
    `sink` the model is streamed and the sink hears the text and the actions.
    `known`: the bookings the customer already has (`booking_words.Known`), so that
    words about one are true. `looked`: what the looks of the earlier turns returned on
    our own diary; there too, `agreed`: the time the customer has just said yes to, and
    `saved`: whether an earlier turn saved something, `customer_texts`: the customer's
    messages, the newest included; `open_summary`: whether her last reply ended with
    the summary and the newest message is no yes to it; `changes`: what backs words that
    say an appointment was moved or cancelled (T353). `speech`: the language of the
    turn, which every reply of hers is read for (T386; none: not read). `sums`: the
    turn's summary, on a calendar that knows no people (T386)."""
    looks = (
        DiaryLooks(
            world,
            list(looked),
            agreed,
            saved,
            tuple(customer_texts),
            turn.contact_phone is not None,
            known.slots if known else (),
            open_summary=open_summary,
            changes=changes,
            can_change=bool(world.appointments),
            # A customer of another language still gets code's summary as before.
            speaks=speech.tongue.code
            if speech is not None and speech.tongue.name in ("Hebrew", "English")
            else None,
        )
        if world is not None
        and prompt.version in (DIARY_PROMPT_VERSION, DIARY_CHANGE_PROMPT_VERSION)
        else None
    )
    confirmed: set[str] = set()
    tried: set[str] = set()
    try:
        async with asyncio.timeout(None) as limit:
            return await _converse(
                scope,
                port,
                turn,
                prompt,
                permissions,
                sink,
                world,
                known,
                looks,
                confirmed,
                tried,
                limit,
                speech,
                sums,
            )
    except TurnClosed:
        raise
    except Exception as error:
        # A summary that is ready needs no words of hers.
        ready = looks and looks.summed_up(None, confirmed, tried, looks.rounds)
        if sums is not None:
            ready = _with_summary(sums, None, speech, confirmed, tried, 0)
        if ready:
            return ready
        # A change refused until no step was left: code says nothing was changed.
        if (
            isinstance(error, TooManySteps)
            and looks
            and (looks.change_refused or looks.held_calls)
            and looks.held is None
            and looks.nothing_ran(tried)
        ):
            said = no_change_reply(looks.language)
            return looks.complete(Answer(said, held_back=looks.rounds))
        # Nor do the salon's questions, where nothing may have happened since.
        if looks and looks.held is None and tried <= _LOOK_ONLY:
            asks = looks.only_questions()
            if asks:
                return asks
        # Asking for the name again must not cost the customer a reply that was good
        # enough to send: that one goes out, and the guard judges the yes to it. Not
        # after she tried to book or to take a message: it may have happened.
        if sums is not None and sums.held is not None and not sums.acted:
            return Answer(sums.held, held_back=sums.rounds)
        if looks is None or looks.held is None or looks.acted:
            # She was writing a reply again in the right language (T386): what failed
            # then, a slow or missing model too, is no reason for silence. A false claim
            # fails the turn as ever.
            if (
                speech is not None
                and speech.held
                and not isinstance(error, UnconfirmedAction)
            ):
                return _in_code_s_words(speech, confirmed, tried, looks, sums, 1)
            raise
        _log.warning(
            "read-back sent as it was first written",
            extra={
                "fields": {
                    "error": type(error).__name__,
                    "business_id": str(turn.business_id),
                    "conversation_id": str(turn.conversation_id),
                    "turn": turn.turn,
                }
            },
        )
        return looks.complete(looks.held)


def _with_summary(
    sums: SummaryTurn,
    said: TurnOutput | None,
    speech: Speech | None,
    confirmed: set[str],
    tried: set[str],
    held_back: int,
) -> Answer | None:
    """The reply that ends with the booking summary code writes (T386)."""
    language = "he" if speech is None else speech.tongue.code
    if said is not None and speech is not None:
        said = speech.right_part(said, confirmed)
    output = sums.reply(
        said,
        language,
        confirmed,
        unknown=UNCONFIRMED in tried,
        news=str if speech is None else partial(speech.news, confirmed),
    )
    if output is None:
        return None
    return Answer(
        output,
        held_back=held_back + sums.rounds,
        ends_with_summary=output.outcome != "handed_off",
    )


def _in_code_s_words(
    speech: Speech,
    confirmed: set[str],
    tried: set[str],
    looks: DiaryLooks | None,
    sums: SummaryTurn | None,
    held_back: int,
) -> Answer:
    """The fixed reply in place of hers (T386), with the salon's questions that had to
    be asked in this turn."""
    _log.warning(
        "a reply in another language was replaced",
        extra={"fields": {"event": WRONG_LANGUAGE, "language": speech.tongue.name}},
    )
    said = speech.fixed(confirmed, tried, unknown=UNCONFIRMED in tried)
    rounds = (looks.rounds if looks else 0) + (sums.rounds if sums else 0)
    answer = Answer(said, held_back=held_back + rounds)
    return answer if looks is None else looks.complete(answer)


async def _converse(
    scope: SessionScope,
    port: SinkBinder,
    turn: BegunTurn,
    prompt: Prompt,
    permissions: frozenset[str],
    sink: TurnSink | None,
    world: Surroundings | None,
    known: Known | None,
    looks: DiaryLooks | None,
    confirmed: set[str],
    tried: set[str],
    limit: asyncio.Timeout,
    speech: Speech | None = None,
    sums: SummaryTurn | None = None,
) -> Answer:
    """`converse`, call by call. `limit`: set only while she puts a reply right."""

    messages = list(prompt.messages)
    held_back = False  # a false claim is asked about once
    # On our own diary one more call, which only answers: a look asked for in the one
    # before it is not run (`NO_MORE_LOOKS`). Not elsewhere: ADR-047 counts on it.
    calls = MAX_MODEL_CALLS + (looks is not None)
    for number in range(1, calls + 1):
        last = number == calls
        request = LLMRequest(
            max_tokens=MAX_OUTPUT_TOKENS,
            system=prompt.system,
            messages=tuple(messages),
            tools=prompt.tools,
            output_model=TurnOutput,
            purpose=PURPOSE,
            prompt_version=prompt.version,
            business_id=turn.business_id,
            conversation_id=turn.conversation_id,
            # Only the first call of a turn meets the platform cap (T323): a turn that
            # began is finished, so a booking made is never followed by a refusal.
            opens_turn=number == 1,
        )
        claims_change = None
        if looks is not None:

            def claims_change(text: str, looks: DiaryLooks = looks) -> bool:
                return unbacked_change(text, looks.changes_now(tried, confirmed))

        response = await (
            port.complete(request)
            if sink is None
            else port.stream(
                request,
                ReplyStreamer(
                    sink,
                    confirmed,
                    known,
                    tried,
                    claims_change,
                    None if speech is None else speech.tongue,
                ).on_text,
            )
        )
        if response.tool_calls:
            sums_up = (looks is not None or sums is not None) and all(
                c.name in _SUMS_UP for c in response.tool_calls
            )
            if last and not sums_up:
                raise TooManySteps
            acts = any(c.name != "check_availability" for c in response.tool_calls)
            if acts and not sums_up and looks is not None:
                looks.acted = looks.held is not None
                limit.reschedule(None)  # an action is never cut short
            if acts and not sums_up and sums is not None:
                sums.acted = sums.held is not None
                limit.reschedule(None)
            if acts and speech is not None and speech.held:
                limit.reschedule(None)
            messages.append(_assistant(response, with_tools=True))
            if number == MAX_MODEL_CALLS and not acts:
                messages.append(_not_run(response.tool_calls))
                continue
            messages.append(
                await _run_tools(
                    scope,
                    turn,
                    response.tool_calls,
                    permissions,
                    confirmed,
                    sink,
                    world,
                    tried,
                    looks=looks,
                    speech=speech,
                    sums=sums,
                )
            )
            if speech is not None and speech.held:
                limit.reschedule(speech.rewrite_ends())
            if looks is not None and (looks.summary or looks.change):
                if last:  # no step is left for words of hers
                    raise TooManySteps
                limit.reschedule(looks.round_ends())
            if sums is not None and sums.summary is not None:
                if last:  # no step is left for words of hers
                    written = _with_summary(
                        sums, None, speech, confirmed, tried, held_back
                    )
                    if written is None:
                        raise TooManySteps
                    return written
                limit.reschedule(sums.round_ends())
            continue
        output = response.parsed
        if sums is not None:
            words = output if isinstance(output, TurnOutput) else None
            written = _with_summary(sums, words, speech, confirmed, tried, held_back)
            if written is not None:
                return written
        if looks is not None:
            words = output if isinstance(output, TurnOutput) else None
            if words is not None and speech is not None:
                words = speech.right_part(words, confirmed)
            ready = looks.summed_up(words, confirmed, tried, held_back + looks.rounds)
            if ready is not None:
                return ready
        if not isinstance(output, TurnOutput):
            raise InvalidOutput("the model returned no structured answer")
        if looks is not None:
            left = looks.message_left(output, confirmed, tried)
            if left is not None:
                return replace(left, held_back=held_back + looks.rounds)
        about = partial(
            correction,
            output,
            confirmed,
            known=known,
            tried=tried,
            changes=None if looks is None else looks.changes_now(tried, confirmed),
            no_yes=sums is not None and sums.agreed is None,
        )
        asked_again = about()
        # T386: in another language than the one code chose. It is asked about in the
        # same one correction; where that is spent, code answers in its place.
        foreign = speech is not None and speech.is_wrong(output)
        if speech is not None and foreign:
            if asked_again is None and (last or held_back or not speech.may_ask()):
                return _in_code_s_words(
                    speech, confirmed, tried, looks, sums, held_back + 1
                )
            if not (last or held_back):
                asked_again = about(language=speech.correction())
                speech.held = True
                limit.reschedule(speech.rewrite_ends())
        if asked_again is None:
            rounds = 0 if looks is None else looks.rounds
            answer = Answer(output, held_back=held_back + rounds)
            if sums is not None:
                undone = None if last else sums.wrong_with(output, confirmed, tried)
                if undone is None:
                    return replace(answer, held_back=answer.held_back + sums.rounds)
                messages.append(_assistant(response, with_tools=False))
                messages.append(Message(role="user", content=undone))
                limit.reschedule(sums.round_ends())
                continue
            if looks is None:
                return answer
            wrong = None if last else looks.wrong_with(answer, confirmed, tried)
            if wrong is None:
                return looks.stands_still(looks.complete(answer), confirmed, tried)
            # Once: what comes back is sent, and the guard judges the yes to it.
            messages.append(_assistant(response, with_tools=False))
            messages.append(Message(role="user", content=wrong))
            limit.reschedule(looks.round_ends())
            continue
        if last or held_back:
            # Still not usable after the one correction (or no call left to ask with):
            # a false claim keeps its own code; an empty text is an invalid output.
            if output.outcome in ACTION_OUTCOMES and output.outcome not in confirmed:
                raise UnconfirmedAction
            if not shown_text(output.text):
                raise InvalidOutput("the model returned no text for the customer")
            # Words of a change nothing made never reach the customer (T353).
            dropped = False
            if looks is not None and unbacked_change(
                shown_text(output.text), looks.changes_now(tried, confirmed)
            ):
                # After an action of this turn, an apology would hide it: the
                # sentences that claim the change are dropped and the rest goes out.
                rest = without_unbacked_change(
                    shown_text(output.text), looks.changes_now(tried, confirmed)
                )
                if not (confirmed and rest):
                    if looks.nothing_ran(tried) and looks.declined():
                        return looks.nothing_changed()
                    raise UnconfirmedAction
                output = output.model_copy(update={"text": rest})
                dropped = True
            # Only booking words are left. A past claim never reaches the customer; the
            # ambiguous future form ("נקבע לכם תור") is let through, a failed turn being
            # worse than that word.
            claim = unbacked_words(output, confirmed, known, tried)
            if claim is None and not dropped:
                raise UnconfirmedAction
            if claim is not None:
                if claim.kind == "past":
                    raise UnconfirmedAction
                _words_record(WORDS_KEPT, turn, claim)
            if speech is not None and foreign:
                return _in_code_s_words(
                    speech, confirmed, tried, looks, sums, held_back + 1
                )
            rounds = (looks.rounds if looks else 0) + (sums.rounds if sums else 0)
            answer = Answer(output, held_back=held_back + rounds)
            if looks is None:
                return answer
            return looks.stands_still(looks.complete(answer), confirmed, tried)
        held_back = True
        claim = unbacked_words(output, confirmed, known, tried)
        if claim is not None and not (
            output.outcome == "booked" and "booked" not in confirmed
        ):
            _words_record(WORDS_HELD, turn, claim)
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
    "CORRECTION_UNKNOWN",
    "CORRECTION_WORDS",
    "CORRECTION_WORDS_REFUSED",
    "MAX_MODEL_CALLS",
    "MAX_OUTPUT_TOKENS",
    "PURPOSE",
    "WORDS_HELD",
    "WORDS_KEPT",
    "Answer",
    "ReplyStreamer",
    "Surroundings",
    "TooManySteps",
    "TurnClosed",
    "UnconfirmedAction",
    "confirm_pending_change",
    "converse",
    "correction",
    "listed_appointments",
    "run_tool_call",
    "says_no",
    "summary_agreed",
]

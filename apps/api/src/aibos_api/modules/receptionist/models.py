"""The receptionist's types: what the model returns, what a customer sends, what is
stored.

The model returns `TurnOutput` (decision 6 of T105): `outcome`, `text`, `choices`,
`facts`, all required, in that order. Code, not the model, makes the option ids, strips
Markdown and turns the fact keys into a section and an id (`prompt.resolve_facts`).
What is stored for a turn is `StoredReply`: ordered plain-text parts and choice lists
(ADR-021 decision 3) that a channel adapter renders. No Markdown or HTML ever reaches a
channel.
"""

import unicodedata
import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)
from pydantic.json_schema import SkipJsonSchema

from aibos_api.modules.tools import is_unsafe_character, strip_invisible

Channel = Literal["playground", "simulation", "whatsapp"]
Outcome = Literal[
    "answered",
    "unknown",
    "clarify",
    "declined",
    "message_taken",
    "handed_off",
    "booked",
    "lead_captured",
]
# The outcomes that say an action was done.
ACTION_OUTCOMES = frozenset({"message_taken", "handed_off", "booked", "lead_captured"})

MAX_TEXT_CHARS = 2000
MAX_TURNS = 40
# The most turns a chat's log holds (the table's check). A PAUSED WhatsApp chat is not
# closed by `MAX_TURNS`: its silent records go on up to this (T309, ADR-042).
MAX_LOGGED_TURNS = 1000
MAX_CHOICES = 4
MAX_CHOICE_CHARS = 40
# Room for the whole price list of a salon (the demo has 15 services) and what else a
# reply states. Facts beyond it are cut by code, never a failed turn.
MAX_FACTS = 40
# The most characters of one reply. The prompt tells the model the same number, and code
# cuts a longer text (the API does not enforce lengths).
MAX_REPLY_CHARS = 2000

# What a turn that did not get a reply ends with. Stable codes the web app translates;
# never an exception's text.
FailureCode = Literal[
    "model_overloaded",
    "model_timeout",
    "model_rate_limited",
    "model_refused",
    "model_truncated",
    "model_invalid_output",
    "model_unavailable",
    "budget_exhausted",
    # T320: a WhatsApp customer's own limits (the model spend, the outbound parts, the
    # replies in a day) and the same text sent again; never in a web chat.
    "contact_budget",
    "contact_parts",
    "contact_cap",
    "duplicate",
    # T309 (ADR-042): a WhatsApp chat paused by a handoff; the customer's messages are
    # taken as silent records until the owner gives the chat back or it goes quiet.
    "paused",
    "model_error",
    "turn_timeout",
    "too_many_steps",
    "unconfirmed_action",
    "interrupted",
    "internal_error",
]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class TurnOutput(_Frozen):
    """What the model returns for one turn. Field order is the order the API keeps.

    Only `outcome` is strict. The API does not enforce lengths (the SDK moves them into
    the description), so a reply with a fifth button, a long label, a long list of
    facts or a long text is not a failed turn: `replies.build_reply` trims it. An EMPTY
    text is well formed too (the model answered `handed_off` with none, T105 F1): the
    loop holds it back and asks once more (`loop.correction`), so the port must not
    fail it first. The prompt says the same numbers."""

    outcome: Outcome = Field(
        description=(
            "What this reply is: answered, unknown, clarify or declined; "
            "message_taken, handed_off, booked or lead_captured only after "
            "take_message, handoff_to_human, create_booking or capture_lead "
            "succeeded in this turn (call the tool first; this field does not do it)."
        )
    )
    text: str = Field(
        description=(
            "The reply to the customer, as plain text with no Markdown. Never empty."
        ),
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


def clean_customer_text(value: str) -> str:
    """The customer's text as it is stored and sent on: line endings `\\n`, trimmed, the
    invisible characters and the bidirectional overrides taken out quietly (one rule for
    every channel, T315: `tools.strip_invisible`). Refused (a `ValueError`, so 422 at
    the edge): blank, over 2,000 characters, or any control character other than a line
    break, or a lone surrogate (half an emoji, which the database could not store)."""
    text = strip_invisible(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise ValueError("the message is blank")
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError(f"the message is longer than {MAX_TEXT_CHARS} characters")
    if any(c != "\n" and unicodedata.category(c) in ("Cc", "Cs") for c in text):
        raise ValueError("the message holds a control character")
    return text


def sanitize_customer_text(value: str) -> str:
    """What a channel that cannot refuse a message keeps of it (WhatsApp: the customer
    already sent it): line endings `\\n`, a tab as a space, and every character a person
    could not safely read taken out (control, lone surrogates, bidirectional overrides,
    tag letters, zero-width spaces: `tools.is_unsafe_character`), line breaks kept.
    May be empty."""
    text = value.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    return "".join(c for c in text if c == "\n" or not is_unsafe_character(c)).strip()


CustomerText = Annotated[str, AfterValidator(clean_customer_text)]


class Contact(_Frozen):
    """Who the channel says is writing. Empty on the playground; a WhatsApp contact
    (ADR-021) has a verified phone that tools take instead of the model's."""

    phone: Annotated[str, StringConstraints(pattern=r"^\+[1-9][0-9]{6,14}$")] | None = (
        None
    )
    name: Annotated[str, StringConstraints(min_length=1, max_length=100)] | None = None


class Inbound(_Frozen):
    """One customer message into the core (ADR-021 decision 3). `channel` is set by the
    caller's own code, never by a request body; `message_key` is the caller's
    idempotency key: a retry with the same key never asks the model again."""

    conversation_id: uuid.UUID
    channel: Channel
    message_key: uuid.UUID
    text: CustomerText
    contact: Contact | None = None
    # The channel's own ids of the messages this turn answers (WhatsApp: the provider
    # message ids it folded into `text`). Stored in the turn's first event, so a channel
    # can tell which of its messages a turn has taken. Never shown to the model.
    sources: Annotated[
        tuple[Annotated[str, StringConstraints(min_length=1, max_length=256)], ...],
        Field(max_length=100),
    ] = ()
    # T330 (review S3): one entry per tap among those messages, the turn of the reply
    # the tap was made on (0: not one of this chat's). Stored beside `sources`, only
    # when there is a tap; the booking guard reads a tap on an older reply as no yes.
    # Never shown to the model.
    tapped_turns: Annotated[
        tuple[Annotated[int, Field(ge=0, le=1_000_000)], ...], Field(max_length=100)
    ] = ()
    # The salon's greeting, when this turn's reply is to open with it (WhatsApp, T313:
    # no screen shows it there). Stored in the turn's first event beside `sources`,
    # apart from the reply the model wrote. Never shown to the model.
    greeting: str | None = None
    # T344 (v2 only), stored beside `tapped_turns` only when true. `reply_seen`: the
    # customer had been sent the chat's last reply when they wrote all of this; the
    # booking card is approved only then. `unread`: something beside the words (a voice
    # note, a picture) was not read. Never shown to the model.
    reply_seen: bool = False
    unread: bool = False


class TextPart(_Frozen):
    type: Literal["text"] = "text"
    text: str


class ChoiceOption(_Frozen):
    id: str
    label: str


class ChoicesPart(_Frozen):
    type: Literal["choices"] = "choices"
    options: list[ChoiceOption]


ReplyPart = Annotated[TextPart | ChoicesPart, Field(discriminator="type")]


class FactRef(_Frozen):
    """A fact a reply used: the key the model wrote, the section it is in and the id of
    the entry (none for the one-row sections). The entry itself is read from the pinned
    snapshot, so it is never copied into a turn."""

    key: str
    section: str
    id: uuid.UUID | None = None


class StoredReply(_Frozen):
    outcome: Outcome
    parts: list[ReplyPart]
    facts: list[FactRef]
    # Fact keys the model wrote that the pinned version does not have: dropped, counted.
    dropped_facts: int = 0
    # How many times this turn's reply claimed an action no tool had confirmed and was
    # asked again (0 or 1), plus one for each reply put right on our diary
    # (T352).
    # A harness reads it: a corrected claim is not a clean pass.
    held_back: int = 0
    # The `seq` of the proposal whose booking card (T344, v2) or summary (T386, v1 on a
    # calendar that knows no people) this reply carries: only the one the last reply
    # names can be booked. Absent where there is none; code's own, not in the API
    # schema.
    card: SkipJsonSchema[int | None] = Field(
        default=None, exclude_if=lambda value: value is None
    )


class ActionRecord(_Frozen):
    """What a tool call did, as stored in its `action` event, written by code after the
    transaction that made the row committed. Never a name, a phone or a text."""

    tool: str
    version: int
    result: str
    result_id: uuid.UUID
    repeat: bool = False


class ReadPerson(_Frozen):
    """Who a free start was offered with, on our own diary (T352). The id is for code
    (`tools.looked_times`); only the name is ever shown to the model."""

    id: uuid.UUID
    name: str


class AvailabilityRead(_Frozen):
    """What one successful `check_availability` found, as kept in the chat's events (an
    `action` event whose payload is `{"read": ...}`): the service and the days asked
    about, and the free starts it returned (the salon's own times with their offset).
    Code wrote it from the tool's result, never the model. Shown to the model in later
    turns (`prompt.checks_block`), never to a page."""

    tool: str
    version: int
    service_id: uuid.UUID
    service: str
    first_day: date
    last_day: date
    slots: list[str]
    more: bool = False
    # One for each slot, in order, where the calendar knows people; else none.
    people: list[ReadPerson] | None = None
    # There too: the days of which only some of the free starts are in `slots`.
    partial_days: list[date] | None = None


class FailedBooking(_Frozen):
    """A `create_booking` the calendar did not let through, as kept in the chat's events
    (an `action` event whose payload is `{"failed": ...}`, T330): the tool, the
    refusal's code and the booking's key (for code only). Shown to the model in later
    turns (`prompt.failed_block`), so that she does not take back a failure she told
    the customer about; never to a page."""

    tool: str
    version: int
    error: str
    booking_key: str


class FactView(_Frozen):
    """A fact a reply used, as the page shows it: the entry read from the pinned
    snapshot (never copied into a turn), with its fields in the order of the prompt.
    A value is text, a number, a yes or no, a list of text, or None (not known)."""

    key: str
    section: str
    id: uuid.UUID | None = None
    fields: dict[str, str | int | float | bool | list[str] | None]


class TurnView(_Frozen):
    """One turn as a page or a test reads it. `actions` are the stored `action` events
    in order (tool calls with their committed result). `facts_used` are the entries the
    reply's facts point at, read from the pinned snapshot; empty where the reader has no
    snapshot at hand (a plain read of the events)."""

    turn: int
    customer_text: str
    state: Literal["running", "replied", "failed"]
    reply: StoredReply | None = None
    failure_code: FailureCode | None = None
    actions: list[ActionRecord] = Field(default_factory=list)
    # The calendar looks of the turn (not actions: they back no claim). Kept for the
    # model's next turns; never sent to a page.
    reads: list[AvailabilityRead] = Field(default_factory=list, exclude=True)
    # The bookings the calendar did not let through (T330), kept for the same reader.
    failed: list[FailedBooking] = Field(default_factory=list, exclude=True)
    facts_used: list[FactView] = Field(default_factory=list)


class ConversationStart(_Frozen):
    """`version` None: the chat is on a stored draft (T368)."""

    conversation_id: uuid.UUID
    version: int | None
    greeting: str
    channel: Channel


class ConversationView(_Frozen):
    conversation_id: uuid.UUID
    channel: Channel
    version: int | None  # None: a stored draft (T368)
    greeting: str
    started_at: datetime
    turns: list[TurnView]
    running: bool


class SimulationTranscript(_Frozen):
    """A simulated chat as the simulation screen reads it: the turns (with the entries
    their facts point at and their actions), the version it ran on (None: a stored
    draft) and the pinned document's hash."""

    conversation_id: uuid.UUID
    version: int | None
    content_hash: str
    greeting: str
    turns: list[TurnView]

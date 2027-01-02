"""The contract of a tool: its input and output, who may call it, how it is repeated,
what it audits (T105 decision 8, `.claude/rules/ai.md`).

A `ToolDefinition` is data. The registry (`service.py`) holds the definitions; the model
sees only `describe_tools()` (a name, a description and the input schema); the caller
grants permissions and says whether the chat is a simulation, in a `ToolContext`.
There is no channel in a contract: a tool does the same on every channel.

Every text the model gives is trimmed, bounded and free of control characters, and the
models forbid extra keys. Their validation errors never repeat the input
(`hide_input_in_errors`).
"""

import datetime
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field

from aibos_api.modules.audit.service import AuditAction, AuditTarget, AuditValue
from aibos_api.modules.integrations.calendar_port import CalendarPort
from aibos_api.modules.snapshots.document import SnapshotDocument
from aibos_api.modules.tools.contact_bookings import EarlierBooking
from aibos_api.modules.tools.message_wish import message_wished
from aibos_api.modules.tools.validation import clean_text

MAX_NAME_CHARS = 100
MAX_MESSAGE_CHARS = 1000
MAX_SUMMARY_CHARS = 500

MAX_NOTE_CHARS = 500
# As the Brain holds an employee's name (`employees_name_check`).
MAX_TEAM_MEMBER_CHARS = 120

PERMISSION_TAKE_MESSAGE = "messages.take"
PERMISSION_REQUEST_HANDOFF = "handoffs.request"
# T301: the two a chat is given only when its pinned configuration allows them (and, for
# booking, a calendar is there): `tools.pinned.booking_permissions`. The tools check the
# same rule themselves, so the caller's set is never the only gate.
PERMISSION_BOOK = "bookings.book"
PERMISSION_CAPTURE_LEAD = "leads.capture"

# What a tool that `service.execute` runs lets the reply claim once it succeeded
# (`ToolDefinition.outcome`). `booked` is the calendar tool's (`booking.py`).
type ToolResultCode = Literal["message_taken", "handed_off", "lead_captured"]

Text = Annotated[str, AfterValidator(clean_text)]


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class TakeMessageInput(_Strict):
    """The input of `take_message`. Its field descriptions are prompt text."""

    name: Annotated[
        Text,
        Field(
            min_length=1,
            max_length=MAX_NAME_CHARS,
            description="The customer's name, as they gave it in this chat.",
        ),
    ]
    phone: (
        Annotated[
            str,
            Field(
                min_length=1,
                max_length=40,
                description=(
                    "The phone number exactly as the customer wrote it in this chat; "
                    "ask for it first. null only if you were told the number is "
                    "already known."
                ),
            ),
        ]
        | None
    )
    message: Annotated[
        Text,
        Field(
            min_length=1,
            max_length=MAX_MESSAGE_CHARS,
            description=(
                "The message to leave, in a few clear words in Hebrew, for the "
                "salon's team: a short noun phrase about the request, with no "
                "customer as its subject and no verb or pronoun about them, such as "
                '"בקשה לחזרה טלפונית בנושא הקדמת תור". Do not assume the '
                "customer's gender."
            ),
        ),
    ]


HandoffReason = Literal["customer_requested", "complaint", "cannot_answer", "other"]


class HandoffInput(_Strict):
    """The input of `handoff_to_human`. Its field descriptions are prompt text."""

    reason: Annotated[
        HandoffReason, Field(description="Why a person is needed: a code.")
    ]
    summary: Annotated[
        Text,
        Field(
            min_length=1,
            max_length=MAX_SUMMARY_CHARS,
            description=(
                "A short noun phrase in Hebrew for the person who will read it, "
                "about the request, with no customer as its subject and no verb or "
                'pronoun about them, such as "תלונה על תוצאת החלקה": do not assume '
                "the customer's gender, never "
                '"הלקוחה", "הלקוח" or "הלקוח/ה".'
            ),
        ),
    ]


_PHONE_DESCRIPTION = (
    "The phone number exactly as the customer wrote it in this chat; ask for it first. "
    "null only if you were told the number is already known."
)
_SERVICE_ID_DESCRIPTION = (
    "The id of a service, copied from the list of services you were given."
)


class CheckAvailabilityInput(_Strict):
    """The input of `check_availability`. Its field descriptions are prompt text."""

    service_id: Annotated[uuid.UUID, Field(description=_SERVICE_ID_DESCRIPTION)]
    from_date: Annotated[
        datetime.date,
        Field(
            description=(
                "The first day to look at, as YYYY-MM-DD, a date of the salon's own "
                "calendar."
            )
        ),
    ]
    to_date: Annotated[
        datetime.date | None,
        Field(
            description=(
                "The last day to look at, as YYYY-MM-DD, at most 14 days from "
                "from_date; null to look at from_date only."
            )
        ),
    ] = None


class CreateBookingInput(_Strict):
    """The input of `create_booking`. Its field descriptions are prompt text."""

    service_id: Annotated[uuid.UUID, Field(description=_SERVICE_ID_DESCRIPTION)]
    start: Annotated[
        AwareDatetime,
        Field(
            description=(
                "The start of the time the customer chose, exactly as "
                "check_availability gave it, with its offset. A line of "
                "<calendar_checks> gives it in parts: 'Wednesday 2026-12-09 (+02:00) "
                "10:00' is 2026-12-09T10:00:00+02:00."
            )
        ),
    ]
    name: Annotated[
        Text,
        Field(
            min_length=1,
            max_length=MAX_NAME_CHARS,
            description="The customer's name, as they gave it in this chat.",
        ),
    ]
    phone: (
        Annotated[
            str, Field(min_length=1, max_length=40, description=_PHONE_DESCRIPTION)
        ]
        | None
    )


class ProposeBookingInput(_Strict):
    """The input of `propose_booking`, v2's (T344). Its field descriptions are prompt
    text."""

    service_id: Annotated[uuid.UUID, Field(description=_SERVICE_ID_DESCRIPTION)]
    start: Annotated[
        AwareDatetime,
        Field(
            description=(
                "The start of the time the customer chose, exactly as "
                "check_availability gave it, with its offset."
            )
        ),
    ]
    name: Annotated[
        Text,
        Field(
            min_length=1,
            max_length=MAX_NAME_CHARS,
            description="The customer's name, as they gave it in this chat.",
        ),
    ]
    phone: (
        Annotated[
            str, Field(min_length=1, max_length=40, description=_PHONE_DESCRIPTION)
        ]
        | None
    )
    team_member: (
        Annotated[
            Text,
            Field(
                min_length=1,
                max_length=MAX_TEAM_MEMBER_CHARS,
                description=(
                    "Who will do it: a name from the team, exactly as written there. "
                    "Choose someone who does this treatment, works that day and hour "
                    "and is not away. null only if there is no team. The customer is "
                    "not shown it and is promised nobody."
                ),
            ),
        ]
        | None
    )


class ConfirmBookingInput(_Strict):
    """The input of `confirm_booking`, v2's: nothing. What it books is the stored
    proposal."""


class EarlierOnCard(_Strict):
    """A booking the customer already has, that the card names beside the new one: of an
    earlier chat, or (`this_chat`) made in this one."""

    booking_id: uuid.UUID
    service: str
    start: AwareDatetime
    this_chat: bool = False


class Proposal(_Strict):
    """A booking `propose_booking` accepted, as the chat's events keep it (an `action`
    event `{"proposal": ...}`): what code writes the card from, and all that
    `confirm_booking` books. The times are the salon's own, with their offset. The
    phone is the one the tools accepted; `phone_verified` when it is the channel's
    own ("the number you write from"). `team_member` is kept here only: not on the
    card, not booked, not promised."""

    service_id: uuid.UUID
    service: str
    start: AwareDatetime
    end: AwareDatetime
    name: str
    phone: str
    phone_verified: bool = False
    team_member: str | None = None
    earlier: tuple[EarlierOnCard, ...] = ()


@dataclass(frozen=True)
class Proposed:
    """The chat's newest proposal, the turn that made it and its event's `seq`."""

    turn: int
    proposal: Proposal
    seq: int


class Change(_Strict):
    """A move or a cancellation that `propose_change` accepted on our own diary (T353),
    as the chat's events keep it: what code writes the summary from, and all that a yes
    to it changes. `start`, `person_id` and `person` are where the appointment stood
    (the salon's own times); the `new_` ones are a move's. `name` is the customer's, as
    booked."""

    action: Literal["move", "cancel"]
    event_id: str
    service_id: uuid.UUID
    service: str
    name: str
    start: AwareDatetime
    end: AwareDatetime
    person_id: uuid.UUID
    person: str
    new_start: AwareDatetime | None = None
    new_person_id: uuid.UUID | None = None
    new_person: str | None = None


class CaptureLeadInput(_Strict):
    """The input of `capture_lead`. Its field descriptions are prompt text."""

    name: Annotated[
        Text,
        Field(
            min_length=1,
            max_length=MAX_NAME_CHARS,
            description="The customer's name, as they gave it in this chat.",
        ),
    ]
    phone: (
        Annotated[
            str, Field(min_length=1, max_length=40, description=_PHONE_DESCRIPTION)
        ]
        | None
    )
    service_id: Annotated[
        uuid.UUID | None,
        Field(
            description=(
                "The id of the service the customer wants, copied from the list of "
                "services; null if they did not name one."
            )
        ),
    ]
    note: Annotated[
        Text,
        Field(
            min_length=1,
            max_length=MAX_NOTE_CHARS,
            description=(
                "What the customer wants and why they did not book, in a few clear "
                "words in Hebrew, for the salon's team: a short noun phrase with no "
                "customer as its subject. Do not assume the customer's gender."
            ),
        ),
    ]


class ToolResult(_Strict):
    """What the model is told when a tool succeeded. Fixed words, never the input."""

    status: Literal["ok"] = "ok"
    result: ToolResultCode
    already_done: bool = False
    # Our own sentence, when a result needs one (a handoff in a chat with no phone to
    # call back): written by code from fixed text, absent otherwise, so no other result
    # changes by a byte.
    note: str | None = None


class BookedResult(_Strict):
    """What the model is told when `create_booking` succeeded: the calendar confirmed
    it. The times are the salon's own, with their offset."""

    status: Literal["ok"] = "ok"
    result: Literal["booked"] = "booked"
    already_done: bool = False
    service_id: uuid.UUID
    start: str
    end: str


class AvailabilityResult(_Strict):
    """What the model is told when `check_availability` succeeded: the free starts,
    earliest first, as the salon's own times with their offset. `more` is true when
    later days were left out (a day is never cut inside). `not_checked` and `team`
    (T343: the pinned version's employees, the owner's text) are of this result only:
    the chat keeps neither."""

    status: Literal["ok"] = "ok"
    service_id: uuid.UUID
    time_zone: str
    slots: list[str]
    # The weekday of each date the slots are on, so the model never computes one.
    weekdays: dict[str, str] = Field(default_factory=dict)
    more: bool = False
    not_checked: str
    team: list[str] | None = None


class ToolRefusal(Exception):
    """A tool's own check said no. `code` is one of `service.HINTS` (or, on a diary,
    of `diary_booking.DIARY_HINTS`). `extra` is more for the model's refusal (codes,
    times and the salon's own names, never the input)."""

    def __init__(self, code: str, extra: Mapping[str, Any] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.extra = extra


@dataclass(frozen=True)
class LookedTime:
    """A start and the person it is with, as a `check_availability` of this chat
    returned it on a calendar that knows people (T352). Code's own record."""

    service_id: uuid.UUID
    start: datetime.datetime
    person_id: uuid.UUID
    person: str


@dataclass(frozen=True)
class ToolContext:
    """What the caller says about the call. `customer_texts` are the customer's own
    messages of this conversation, in order (the claimed one included): a phone is
    accepted only if it is in them. `contact_phone` is a verified number the channel
    knows, which wins over the model's. `permissions` are granted by the caller's code,
    never by the model or the customer."""

    business_id: uuid.UUID
    conversation_id: uuid.UUID
    turn: int
    customer_texts: tuple[str, ...]
    permissions: frozenset[str]
    simulation: bool = False
    contact_phone: str | None = None
    contact_name: str | None = None
    # T301, for the tools that book or capture a lead (None for the others): the pinned
    # version's document (its services, hours, zone and configuration), the clock of
    # this turn (aware; code decides "now", never the model) and the calendar behind
    # booking, if any.
    document: SnapshotDocument | None = None
    now: datetime.datetime | None = None
    calendar: CalendarPort | None = None
    # T301: the text of her reply to the customer's PREVIOUS message in this chat (the
    # last reply before the current turn; its text parts, never its choices), None on
    # the first turn. The guard (`confirmation.py`) refuses `create_booking` unless it
    # reads all five parts back and the customer's message is a yes.
    previous_reply: str | None = None
    # T330: the customer's messages written after that reply and before the current one,
    # in order: turns that ended with no reply (failed, paused, limited) leave them
    # unanswered, and the guard reads them with the yes so that an earlier "לא, ביום
    # רביעי" is not lost under a later "כן". Empty when there are none.
    unanswered_texts: tuple[str, ...] = ()
    # T330 (review S3): the current message holds a tap on a choice of an OLDER reply of
    # hers than `previous_reply`. Its "כן" answered that one, so it is no yes to this.
    stale_tap: bool = False
    # T330: the keys of this chat's bookings that were tried with an unknown result
    # (`booking_unconfirmed`). A later try of one that fails is still unknown.
    unconfirmed: frozenset[str] = frozenset()
    # T315: where the chat is (`playground`, `simulation`, `whatsapp`), for the few
    # results that say something only some channels need.
    channel: str | None = None
    # T324 (ADR-037 decision 5): the bookings of the chat's contact made in its other
    # chats, as the calendar was read right before this call, and the text of every
    # reply of hers in this chat before this turn (text parts only). `create_booking` is
    # refused while one of those bookings is named by none of them. Empty for a chat
    # with no contact.
    earlier_bookings: tuple[EarlierBooking, ...] = ()
    replies: tuple[str, ...] = ()
    # T344, v2 (`booking_proposal.require_card_yes`; `reply_seen` and `unread` also a
    # change's yes, T353): the chat's newest proposal;
    # the proposal whose card her last reply carries (its event's `seq`); whether the
    # customer had been sent that reply when they wrote; and whether something beside
    # their words (a voice note, a picture) was not read. Each default refuses.
    # T386, v1 on a calendar that knows no people: all four, of the summary code writes
    # there (`booking_summary`).
    proposed: Proposed | None = None
    shown_card: int | None = None
    reply_seen: bool = False
    unread: bool = False
    # T352, on a calendar that knows people: every start and person a look of this chat
    # returned, oldest first (`diary_booking.looked_times` of its stored reads).
    # `create_booking` takes only one of them.
    looked: tuple[LookedTime, ...] = ()
    # T352, there too: each reply of hers in this chat before this turn, with how many
    # of `customer_texts` were written before it. An answer to one of the salon's
    # questions is matched to the message that answered the reply that asked it.
    replies_after: tuple[tuple[int, str], ...] = ()
    # T352, there too: a tool of this turn said that the salon approves the booking
    # itself. A message or a lead is then saved only where this chat spoke of one
    # (`message_wish`).
    salon_approves: bool = False
    # T386: `create_booking` was refused in this turn after the customer's yes. It is
    # spent, and another summary may be shown.
    yes_refused: bool = False
    # T395: the bookings (service, start) she named a salon's line against in this turn,
    # and whether she named one the salon did not write.
    ruled_out: frozenset[tuple[uuid.UUID, datetime.datetime]] = frozenset()
    rule_asked: bool = False

    @property
    def message_wished(self) -> bool:
        return message_wished(self.customer_texts, (r for _, r in self.replies_after))


@dataclass(frozen=True)
class Checked:
    """A tool call that passed its own checks: the idempotency key and the values of
    the row it writes (named parameters of the definition's insert)."""

    key: str
    values: Mapping[str, Any]
    audit: Mapping[str, AuditValue] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    version: int
    description: str  # for the model: part of the prompt
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    permission: str
    # "input": the same validated input is the same call; "conversation": once per chat.
    idempotency: Literal["input", "conversation"]
    audit_action: AuditAction
    audit_target: AuditTarget
    runs_in_simulation: bool
    # The reply outcome this tool backs: the one the model may claim after it succeeded.
    outcome: ToolResultCode
    check: Callable[[Any, ToolContext], Checked]
    insert_sql: str
    # At most this many new successes of this tool in one chat, then the refusal code
    # (a retry of the same call is not new). None: no limit.
    per_chat_limit: int | None = None
    limit_code: str = ""


@dataclass(frozen=True)
class ToolDescription:
    """The part of a definition the model sees."""

    name: str
    description: str
    input_schema: dict[str, Any]


def schema_for_model(model: type[BaseModel]) -> dict[str, Any]:
    """The input schema as the model should read it: no class name, no docstring and no
    titles (Python's words, not its)."""
    schema = model.model_json_schema()
    schema.pop("title", None)
    schema.pop("description", None)
    for field_schema in schema.get("properties", {}).values():
        field_schema.pop("title", None)
    return schema


@dataclass(frozen=True)
class CalendarTool:
    """A tool that reaches a calendar. Not a `ToolDefinition`: it has no single insert
    around which `service.execute` could work."""

    name: str
    version: int
    description: str  # for the model: part of the prompt
    input_model: type[BaseModel]
    permission: str
    runs_in_simulation: bool
    # The tool writes to the calendar. In a simulation it runs only on a calendar the
    # simulation made (`CalendarCapabilities.simulated`, T306 D8, ADR-030 decision 10).
    writes: bool = False

    def described(self) -> ToolDescription:
        return ToolDescription(
            self.name, self.description, schema_for_model(self.input_model)
        )


@dataclass(frozen=True)
class BookingSummary:
    """What an accepted `propose_booking` of v1 found (our own diary: T352,
    `diary_summary`; any other calendar: T386, `booking_summary`): the values the
    summary is written from, and the guard's own word on a text (`accepts`)."""

    service: str
    start: datetime.datetime  # at the salon's own clock
    person: str  # "": the calendar knows no people, so the summary names none
    name: str
    phone: str | None  # as the owner dials it; None: the number the chat is with
    earlier: tuple[tuple[str, datetime.datetime], ...]
    accepts: Callable[[str], bool]


@dataclass(frozen=True)
class ToolOutcome:
    """What a call came to. `content` is the text of the tool result for the model.
    `action` is the payload of the `action` event the caller stores in the same
    transaction (None for a refusal). `outcome` is set for a success. `read` is what a
    successful look at a calendar found, for the caller to keep as an `action` event of
    its own kind (the chat shows it to the model in later turns): a read backs no claim
    and is never an `action`. `booking_key` is set for a booking the calendar did not
    let through, which the caller keeps with the chat (T330): code's own, not shown.
    `proposal` is what `propose_booking` accepted (T344), kept the same way."""

    status: Literal["succeeded", "refused"]
    content: str
    is_error: bool
    tool: str | None = None
    version: int | None = None
    error_code: str | None = None
    result_id: uuid.UUID | None = None
    outcome: str | None = None
    repeat: bool = False
    action: dict[str, Any] | None = None
    read: dict[str, Any] | None = None
    booking_key: str | None = None
    proposal: dict[str, Any] | None = None
    # T352: the other times, each with a person, that a refusal offered, shaped as a
    # `read`: the caller keeps them as a look of the chat beside what it keeps of the
    # refusal, so that a yes to one of them can be booked.
    offered: dict[str, Any] | None = None
    # T352, v1's `propose_booking`, both for this turn only: what the
    # summary is written from, and the salon's questions this chat has not asked yet.
    summary: BookingSummary | None = None
    to_ask: tuple[str, ...] = ()
    # T395, for this turn only: the booking a line of the salon's speaks against.
    ruled_out: tuple[uuid.UUID, datetime.datetime] | None = None
    # T353: what `propose_change` accepted (a `Change`), for the caller to keep with the
    # chat as it keeps a proposal. Code's own, not shown to the model.
    change: dict[str, Any] | None = None
    # T353: the summary's number whose write is about to start, for the caller to keep
    # BEFORE the diary is asked: a later turn that finds it only reads.
    attempt: int | None = None

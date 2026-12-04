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

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from aibos_api.modules.audit.service import AuditAction, AuditTarget, AuditValue
from aibos_api.modules.tools.validation import clean_text

MAX_NAME_CHARS = 100
MAX_MESSAGE_CHARS = 1000
MAX_SUMMARY_CHARS = 500

PERMISSION_TAKE_MESSAGE = "messages.take"
PERMISSION_REQUEST_HANDOFF = "handoffs.request"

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


class ToolResult(_Strict):
    """What the model is told when a tool succeeded. Fixed words, never the input."""

    status: Literal["ok"] = "ok"
    result: Literal["message_taken", "handed_off"]
    already_done: bool = False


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
    outcome: Literal["message_taken", "handed_off"]
    check: Callable[[Any, ToolContext], Checked]
    insert_sql: str


@dataclass(frozen=True)
class ToolDescription:
    """The part of a definition the model sees."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolOutcome:
    """What a call came to. `content` is the text of the tool result for the model.
    `action` is the payload of the `action` event the caller stores in the same
    transaction (None for a refusal). `outcome` is set for a success."""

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

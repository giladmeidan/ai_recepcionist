"""`LLMPort`: the one door to a language model (ADR-007, ADR-008).

One async method, `complete`. The request and response are frozen Pydantic models. There
is no field for `temperature`, `top_p`, `top_k` or `tool_choice`: the current Claude
models reject them (a 400), so a request that carries one fails at construction.

The port validates; it does not decide. A structured output is parsed against the model
the caller asked for, and a response that was refused, cut off or does not validate is
a typed error (`aibos_api.modules.llm.errors`), never a half-filled object. Tool inputs
are returned as plain dicts: the tool layer validates them (T106).

Nothing in a request or response is logged or recorded by the port (see `calls.py`).

THINKING. The current models think before they answer, and inside a tool loop the API
requires their thinking blocks to go back unchanged beside the `tool_use` they came
with. The port carries them as `ProviderBlock`s: opaque, never read by us, never in a
dump, a repr, a log line or a call record. A caller copies `LLMResponse.provider_blocks`
first into the assistant message it sends back, and drops them when the turn is over
(outside a tool loop they are optional, and we keep none).
"""

from decimal import Decimal
from typing import Annotated, Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SystemBlock(_Frozen):
    """One system prompt block. `cache=True` puts a cache breakpoint after it."""

    text: str = Field(min_length=1)
    cache: bool = False


class TextBlock(_Frozen):
    type: Literal["text"] = "text"
    text: str


class ToolUseBlock(_Frozen):
    """A tool call the model made (an earlier assistant turn, sent back to it)."""

    type: Literal["tool_use"] = "tool_use"
    id: str
    name: str
    input: dict[str, Any]


class ToolResultBlock(_Frozen):
    """The answer to one `tool_use`, in the next user turn."""

    type: Literal["tool_result"] = "tool_result"
    tool_use_id: str
    content: str
    is_error: bool = False


class ProviderBlock(_Frozen):
    """A thinking or redacted-thinking block, exactly as the provider sent it.

    `raw` is never read, logged, dumped or shown in a repr (`exclude` and `repr` are
    off), and is sent back byte for byte. Only those two block types are accepted, so no
    other content can be smuggled through this door.
    """

    type: Literal["provider_block"] = "provider_block"
    raw: dict[str, Any] = Field(exclude=True, repr=False)

    @field_validator("raw")
    @classmethod
    def _only_thinking(cls, raw: dict[str, Any]) -> dict[str, Any]:
        if raw.get("type") not in ("thinking", "redacted_thinking"):
            raise ValueError("only thinking blocks can be passed through")
        return raw


ContentBlock = Annotated[
    TextBlock | ToolUseBlock | ToolResultBlock | ProviderBlock,
    Field(discriminator="type"),
]


class Message(_Frozen):
    role: Literal["user", "assistant"]
    content: str | tuple[ContentBlock, ...]


class ToolSpec(_Frozen):
    """A tool the model may call. Sent `strict: true`; the schema is JSON Schema."""

    name: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")
    description: str = Field(min_length=1)
    input_schema: dict[str, Any]


class LLMRequest(_Frozen):
    """One model call.

    `model` None means the port's default (`LLM_DEFAULT_MODEL`). `purpose`,
    `prompt_version`, `business_id` and `conversation_id` go to the call record, not to
    the model.
    """

    model: str | None = Field(default=None, min_length=1, max_length=128)
    max_tokens: int = Field(ge=1)
    system: tuple[SystemBlock, ...] = ()
    messages: tuple[Message, ...] = Field(min_length=1)
    tools: tuple[ToolSpec, ...] = ()
    output_model: type[BaseModel] | None = None
    # Bounded like the `llm_calls` columns, so a request the port accepts is a row the
    # database accepts.
    purpose: str = Field(min_length=1, max_length=128)
    prompt_version: str = Field(min_length=1, max_length=128)
    business_id: UUID | None = None
    conversation_id: UUID | None = None


class Usage(_Frozen):
    """Token counts as the provider reports them.

    `input_tokens` is the uncached input only (after the last cache breakpoint); the
    prompt length is the sum of the three input fields.
    """

    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cache_read_tokens: int = Field(default=0, ge=0)
    cache_creation_tokens: int = Field(default=0, ge=0)

    @property
    def prompt_tokens(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.cache_creation_tokens


class ToolCall(_Frozen):
    id: str
    name: str
    input: dict[str, Any]


StopReason = Literal["end_turn", "tool_use", "stop_sequence"]


class LLMResponse(_Frozen):
    """A completed call, with what a caller (the eval harness, T108) needs per call.

    `parsed` is the validated `output_model` instance. It is set when `output_model`
    was requested and the reply holds no tool call; a reply that calls a tool is not a
    structured answer, so `parsed` is None then and nothing is validated.
    `latency_ms` is the time to the provider's answer; `prompt_version` is the
    request's. `provider_blocks` are the thinking blocks of the reply, to be sent back
    first when the answer to a tool call is.
    """

    text: str
    parsed: BaseModel | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    provider_blocks: tuple[ProviderBlock, ...] = Field(default=(), repr=False)
    stop_reason: StopReason
    usage: Usage
    model: str
    request_id: str | None = None
    cost_usd: Decimal
    latency_ms: int = Field(ge=0)
    prompt_version: str


class Capabilities(_Frozen):
    """What an adapter supports; code does not assume every provider has everything."""

    structured_output: bool
    tools: bool
    cache_hints: bool
    streaming: bool


class LLMPort(Protocol):
    capabilities: Capabilities

    async def complete(self, request: LLMRequest) -> LLMResponse:
        """Run one call, or raise an `LLMError` (the call is recorded either way)."""
        ...

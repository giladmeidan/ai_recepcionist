"""The Claude adapter: the only module that imports `anthropic` (ADR-008).

It translates an `LLMRequest` into a Messages API call and the reply into a `Reply`; the
shared `CallRunner` does the rest (price, budget, cost, validation, the call record).

Request rules, from `docs/references/claude-api.md` and the installed SDK:
* no `temperature`, `top_p`, `top_k` (400 on API 2026-10-21) and no `tool_choice` (the
  default is `auto`; forced choice is a 400 on several current models);
* tools always carry `strict: true`; schemas go through `anthropic.transform_schema`
  (`additionalProperties: false`, unsupported keywords moved into the description);
* structured output is `output_config.format` (json_schema), validated by the runner;
* `output_config.effort` only when the request names one (T344); no beta header;
* `cache_control` only on system blocks flagged `cache`;
* `stream()` uses the SDK's stream helper (`messages.stream`), which accumulates the
  message, thinking blocks and tool inputs the same way `create` returns them. Text is
  handed on until the first tool call of the reply; thinking and tool JSON never are.
  An `error` event inside the stream arrives with HTTP status 200, so it is mapped by
  its own `type` (`translate_error`), not by status.

The client is built with `api_key`, `base_url` and `max_retries` passed explicitly, so
the SDK never reads `ANTHROPIC_API_KEY` or `ANTHROPIC_BASE_URL` from the process
environment.
"""

import logging
from collections.abc import Sequence
from typing import Any, cast

import anthropic
import httpx2
from pydantic import SecretStr

from aibos_api.modules.llm.budget import Budget, SpendGate
from aibos_api.modules.llm.calls import CallSink
from aibos_api.modules.llm.errors import (
    AuthenticationFailed,
    LLMConfigurationError,
    LLMError,
    ProviderOverloaded,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
    RequestRejected,
    SpendLimitReached,
)
from aibos_api.modules.llm.port import (
    Capabilities,
    ContentBlock,
    LLMRequest,
    Message,
    ProviderBlock,
    TextBlock,
    ToolCall,
    ToolResultBlock,
    ToolUseBlock,
    Usage,
)
from aibos_api.modules.llm.recording import RecordTransport, ReplayTransport
from aibos_api.modules.llm.runner import CallRunner, Reply, SinkFailure, StreamSink
from aibos_api.modules.llm.settings import LLMSettings, load_llm_settings

logger = logging.getLogger("aibos_api.modules.llm")

DEFAULT_BASE_URL = "https://api.anthropic.com"
DEFAULT_TIMEOUT_SECONDS = 120.0
DEFAULT_MAX_RETRIES = 2
_SPEND_LIMIT_CODE = "enforced_spend_limit_reached"
# A limit the owner set in the Console answers 400 with a message that starts like this.
_OWN_SPEND_LIMIT_PREFIX = "You have reached your specified"
_CAUSE_DEPTH = 8


class ClaudeBackend:
    provider = "anthropic"
    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=True
    )

    def __init__(
        self,
        *,
        api_key: SecretStr | str,
        base_url: str = DEFAULT_BASE_URL,
        max_retries: int = DEFAULT_MAX_RETRIES,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        key = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
        if isinstance(transport, ReplayTransport | RecordTransport):
            # A recorded error or a missing recording must cost exactly one entry: an
            # SDK retry would consume the next ones.
            max_retries = 0
        http_client = (
            anthropic.DefaultAsyncHttpxClient(transport=transport)
            if transport is not None
            else None
        )
        self._client = anthropic.AsyncAnthropic(
            api_key=key,
            base_url=base_url,
            max_retries=max_retries,
            timeout=timeout_seconds,
            http_client=http_client,
            # No tracing: a content mode set in the environment would put prompts in
            # spans (no switch for content, by design).
            open_telemetry=False,
        )

    async def aclose(self) -> None:
        await self._client.close()

    async def send(self, request: LLMRequest, model: str) -> Reply:
        # Built before the `try`: a bug here is ours (the runner records
        # `internal_error`), not a provider failure.
        params = build_params(request, model)
        translated: LLMError | None = None
        try:
            message = await self._client.messages.create(**params)
        except Exception as error:  # noqa: BLE001 - every SDK failure is translated
            translated = translate_error(error)
        if translated is not None:
            # Raised outside the `except`, so neither `__cause__` nor `__context__`
            # reaches the SDK's error: its text holds the raw provider body and its
            # `.response.request` holds the Authorization header.
            raise translated
        return _to_reply(message)

    async def stream(self, request: LLMRequest, model: str, sink: StreamSink) -> Reply:
        params = build_params(request, model)
        translated: LLMError | None = None
        message: anthropic.types.Message | None = None
        request_id: str | None = None
        try:
            async with self._client.messages.stream(**params) as answer:
                sink.begun()
                request_id = answer.request_id
                tools_started = False
                async for event in answer:
                    if event.type == "content_block_start":
                        if event.content_block.type == "tool_use":
                            tools_started = True
                    elif event.type == "text" and not tools_started:
                        await sink.text(event.text)
                message = await answer.get_final_message()
        except SinkFailure:
            raise  # the caller's own error: not a provider failure
        except Exception as error:  # noqa: BLE001 - every SDK failure is translated
            translated = translate_error(error)
        if translated is not None:
            # Raised outside the `except`: see `send`.
            raise translated
        assert message is not None
        return _to_reply(message, request_id)


def build_params(request: LLMRequest, model: str) -> dict[str, Any]:
    params: dict[str, Any] = {
        "model": model,
        "max_tokens": request.max_tokens,
        "messages": [_message(m) for m in request.messages],
    }
    if request.system:
        params["system"] = [
            {"type": "text", "text": b.text}
            | ({"cache_control": {"type": "ephemeral"}} if b.cache else {})
            for b in request.system
        ]
    if request.tools:
        params["tools"] = [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": _transformed(t.input_schema),
                "strict": True,
            }
            for t in request.tools
        ]
    output: dict[str, Any] = {}
    if request.effort is not None:
        output["effort"] = request.effort
    if request.output_model is not None:
        schema = request.output_model.model_json_schema()
        output["format"] = {"type": "json_schema", "schema": _transformed(schema)}
    if output:
        params["output_config"] = output
    return params


def _transformed(schema: dict[str, Any]) -> dict[str, Any]:
    """The schema as the provider takes it: the SDK's transform (`additionalProperties:
    false`, unsupported keywords moved into the description), then `"type": "string"`
    put back on every `enum`, which the transform leaves without one."""
    typed: dict[str, Any] = _typed_enums(anthropic.transform_schema(schema))
    return typed


def _typed_enums(node: Any) -> Any:
    if isinstance(node, dict):
        typed = {key: _typed_enums(value) for key, value in node.items()}
        values = typed.get("enum")
        if (
            isinstance(values, list)
            and "type" not in typed
            and all(isinstance(v, str) for v in values)
        ):
            typed["type"] = "string"
        return typed
    if isinstance(node, list):
        return [_typed_enums(item) for item in node]
    return node


def _message(message: Message) -> dict[str, Any]:
    if isinstance(message.content, str):
        return {"role": message.role, "content": message.content}
    return {"role": message.role, "content": [_block(b) for b in message.content]}


def _block(block: ContentBlock) -> dict[str, Any]:
    if isinstance(block, ProviderBlock):
        return block.raw
    if isinstance(block, ToolUseBlock):
        return {
            "type": "tool_use",
            "id": block.id,
            "name": block.name,
            "input": block.input,
        }
    if isinstance(block, ToolResultBlock):
        return {
            "type": "tool_result",
            "tool_use_id": block.tool_use_id,
            "content": block.content,
            "is_error": block.is_error,
        }
    return {"type": "text", "text": block.text}


def _to_reply(message: anthropic.types.Message, request_id: str | None = None) -> Reply:
    text = "".join(b.text for b in message.content if b.type == "text")
    calls = tuple(
        ToolCall(id=b.id, name=b.name, input=cast(dict[str, Any], b.input))
        for b in message.content
        if b.type == "tool_use"
    )
    # Thinking and redacted thinking, kept as the SDK read them and never looked into.
    blocks = tuple(
        ProviderBlock(raw=b.to_dict())
        for b in message.content
        if b.type in ("thinking", "redacted_thinking")
    )
    # The same blocks in the order the provider sent them (review C6).
    ordered: list[TextBlock | ToolUseBlock | ProviderBlock] = []
    for b in message.content:
        if b.type in ("thinking", "redacted_thinking"):
            ordered.append(ProviderBlock(raw=b.to_dict()))
        elif b.type == "text":
            ordered.append(TextBlock(text=b.text))
        elif b.type == "tool_use":
            ordered.append(
                ToolUseBlock(id=b.id, name=b.name, input=cast(dict[str, Any], b.input))
            )
    usage = message.usage
    details = message.stop_details
    _warn_if_not_priced(message)
    return Reply(
        text=text,
        tool_calls=calls,
        provider_blocks=blocks,
        content=tuple(ordered),
        stop_reason=message.stop_reason or "unknown",
        usage=Usage(
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_input_tokens or 0,
            cache_creation_tokens=usage.cache_creation_input_tokens or 0,
        ),
        model=str(message.model),
        # A streamed message has no `_request_id` (the header is read from the stream).
        request_id=getattr(message, "_request_id", None) or request_id,
        refusal_category=details.category if details is not None else None,
    )


def _warn_if_not_priced(message: anthropic.types.Message) -> None:
    """Cost is exact for what this adapter asks for (standard tier, 5-minute cache). If
    the provider reports anything else, the price table would under-charge: say so (the
    names of the fields only, never content)."""
    usage = message.usage
    unpriced: list[str] = []
    if usage.service_tier not in (None, "standard"):
        unpriced.append("service_tier")
    if usage.speed not in (None, "standard"):
        unpriced.append("speed")
    if usage.inference_geo not in (None, "global", "not_available"):
        unpriced.append("inference_geo")
    if (
        usage.cache_creation is not None
        and usage.cache_creation.ephemeral_1h_input_tokens
    ):
        unpriced.append("ephemeral_1h_input_tokens")
    if unpriced:
        logger.warning(
            "llm usage is not priced",
            extra={
                "fields": {
                    "model": str(message.model),
                    "provider_request_id": getattr(message, "_request_id", None),
                    "unpriced": unpriced,
                }
            },
        )


def translate_error(error: BaseException) -> LLMError:
    """The typed port error for anything the SDK raised. Never holds a body or a key."""
    chained: BaseException | None = error
    for _ in range(_CAUSE_DEPTH):
        if chained is None:
            break
        if isinstance(chained, LLMError):  # e.g. replay's `RecordingMissing`
            return chained
        chained = chained.__cause__ or chained.__context__
    if isinstance(error, anthropic.APITimeoutError | httpx2.TimeoutException):
        # The second is what a stream that stalls after it began raises: the SDK wraps
        # only the connecting part of a request.
        return ProviderTimeout("the request to the model timed out")
    if isinstance(error, anthropic.APIConnectionError):
        return ProviderUnavailable("could not connect to the model provider")
    if isinstance(error, anthropic.APIStatusError):
        return _from_status(error)
    return ProviderUnavailable(f"model call failed ({type(error).__name__})")


# The `type` of an `error` event inside a stream, which comes with HTTP status 200.
_STREAM_ERRORS: dict[str, tuple[type[LLMError], str]] = {
    "overloaded_error": (ProviderOverloaded, "the provider is overloaded"),
    "rate_limit_error": (RateLimited, "rate limited"),
    "timeout_error": (ProviderTimeout, "the provider timed out"),
    "authentication_error": (
        AuthenticationFailed,
        "the provider refused our credentials",
    ),
    "permission_error": (AuthenticationFailed, "the provider refused our credentials"),
    "invalid_request_error": (RequestRejected, "the provider rejected the request"),
}


def _from_stream_error(error: anthropic.APIStatusError) -> LLMError:
    """An `error` event that arrived inside a 200 stream. The body is never copied."""
    body = error.body
    kind = ""
    if isinstance(body, dict):
        inner = body.get("error")
        found = inner.get("type") if isinstance(inner, dict) else body.get("type")
        kind = found if isinstance(found, str) else ""
    mapped, what = _STREAM_ERRORS.get(
        kind, (ProviderUnavailable, "the provider failed while answering")
    )
    return mapped(
        f"{what} (error event in the stream, request {error.request_id})",
        provider_request_id=error.request_id,
    )


def _from_status(error: anthropic.APIStatusError) -> LLMError:
    status = error.status_code
    if status < 400:  # an error event inside a stream that was answered with 200
        return _from_stream_error(error)
    kind: type[LLMError]
    if status == 429 and error.error_code == _SPEND_LIMIT_CODE:
        kind, what = SpendLimitReached, "the account's spend limit is reached"
    elif status == 429:
        kind, what = RateLimited, "rate limited"
    elif status in (401, 403):
        kind, what = AuthenticationFailed, "the provider refused our credentials"
    elif status == 400 and _is_own_spend_limit(error):
        kind, what = SpendLimitReached, "a spend limit set for the account is reached"
    elif status == 529:
        kind, what = ProviderOverloaded, "the provider is overloaded"
    elif status >= 500:
        kind, what = ProviderUnavailable, "the provider failed"
    else:
        kind, what = RequestRejected, "the provider rejected the request"
    return kind(
        f"{what} (status {status}, request {error.request_id})",
        status_code=status,
        provider_request_id=error.request_id,
        retry_after_seconds=_retry_after(error) if status == 429 else None,
    )


def _is_own_spend_limit(error: anthropic.APIStatusError) -> bool:
    return (error.api_message or "").startswith(_OWN_SPEND_LIMIT_PREFIX)


def _retry_after(error: anthropic.APIStatusError) -> float | None:
    raw = error.response.headers.get("retry-after")
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None


def build_claude_port(
    settings: LLMSettings | None = None,
    *,
    base_url: str = DEFAULT_BASE_URL,
    max_retries: int = DEFAULT_MAX_RETRIES,
    transport: httpx2.AsyncBaseTransport | None = None,
    sinks: Sequence[CallSink] | None = None,
    budget: Budget | None = None,
    platform: SpendGate | None = None,
) -> CallRunner:
    """The real `LLMPort`, from settings (the root `.env` by default).

    A real process (the API, the worker) passes its `platform` gate (T323): its cap is
    the platform's, read from the database, and the port holds no budget. A script run
    (a recording, `make eval`, a test) passes none: every call of this factory then
    makes one new `Budget` of `LLM_RUN_BUDGET_USD`, or uses the `budget` it is given.
    """
    settings = settings if settings is not None else load_llm_settings()
    if settings.anthropic_api_key is None:
        raise LLMConfigurationError(
            "ANTHROPIC_API_KEY is required to build the Claude adapter; "
            "set it in the root .env (see .env.example)."
        )
    backend = ClaudeBackend(
        api_key=settings.anthropic_api_key,
        base_url=base_url,
        max_retries=max_retries,
        transport=transport,
    )
    return CallRunner(
        backend,
        default_model=settings.llm_default_model,
        budget=(
            budget
            if budget is not None or platform is not None
            else Budget(settings.llm_run_budget_usd)
        ),
        platform=platform,
        sinks=sinks,
    )

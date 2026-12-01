"""The one code path every adapter shares: budget check, call, cost, record.

`CallRunner` is the `LLMPort` of this package. It owns everything that must not differ
between the fake, the Claude adapter and the replay adapter (like `core/jobs` shares
`validate_enqueue` and `execute_job` between its fake and its adapter): the price check,
the budget reservation, the cost, the interpretation of the provider's stop reason, the
structured-output validation, the typed errors and the single call record. A `Backend`
only turns a request into a provider call and a `Reply`, or raises an `LLMError`.
"""

import asyncio
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

from pydantic import ValidationError

from aibos_api.modules.llm.budget import (
    Budget,
    Reservation,
    cost_usd,
    price_for,
    reservation_usd,
)
from aibos_api.modules.llm.calls import CallSink, LLMCallRecord, LogCallSink
from aibos_api.modules.llm.errors import (
    InvalidOutput,
    LLMError,
    ModelRefused,
    Outcome,
    OutputTruncated,
)
from aibos_api.modules.llm.port import (
    Capabilities,
    LLMRequest,
    LLMResponse,
    StopReason,
    ToolCall,
    Usage,
)

logger = logging.getLogger("aibos_api.modules.llm")

_ANSWERS: tuple[StopReason, ...] = ("end_turn", "tool_use", "stop_sequence")
_CUT_OFF = ("max_tokens", "model_context_window_exceeded")


@dataclass(frozen=True)
class Reply:
    """What a provider call produced, before the port interprets it.

    `stop_reason` is the provider's own word (`refusal` and `max_tokens` included).
    `model` None means "the model that was asked for".
    """

    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    stop_reason: str = "end_turn"
    usage: Usage = field(
        default_factory=lambda: Usage(input_tokens=10, output_tokens=5)
    )
    model: str | None = None
    request_id: str | None = None
    refusal_category: str | None = None


class Backend(Protocol):
    provider: str
    capabilities: Capabilities

    async def send(self, request: LLMRequest, model: str) -> Reply:
        """Make the call. Raises an `LLMError` for anything that is not a reply."""
        ...


@dataclass
class _Attempt:
    reservation: Reservation | None = None
    reply: Reply | None = None
    cost: Decimal = Decimal(0)


class CallRunner:
    def __init__(
        self,
        backend: Backend,
        *,
        default_model: str,
        budget: Budget,
        sinks: Sequence[CallSink] | None = None,
    ) -> None:
        self._backend = backend
        self._default_model = default_model
        self._budget = budget
        self._sinks: tuple[CallSink, ...] = (
            tuple(sinks) if sinks is not None else (LogCallSink(),)
        )
        self.capabilities = backend.capabilities

    @property
    def budget(self) -> Budget:
        return self._budget

    async def complete(self, request: LLMRequest) -> LLMResponse:
        model = request.model or self._default_model
        started = time.perf_counter()
        attempt = _Attempt()
        try:
            response = await self._attempt(request, model, attempt)
        except LLMError as error:
            await self._finish(request, model, attempt, started, error.outcome, error)
            raise
        except asyncio.CancelledError:
            self._settle(attempt)
            raise
        except Exception:
            await self._finish(request, model, attempt, started, "internal_error", None)
            raise
        await self._finish(request, model, attempt, started, "ok", None, response)
        return response

    async def _attempt(
        self, request: LLMRequest, model: str, attempt: _Attempt
    ) -> LLMResponse:
        price_for(model)  # unknown model: refused before anything else happens
        attempt.reservation = self._budget.reserve(
            reservation_usd(model, request.max_tokens)
        )
        reply = await self._backend.send(request, model)
        attempt.reply = reply
        attempt.cost = cost_usd(model, reply.usage)
        return _interpret(request, model, reply, attempt.cost)

    def _settle(self, attempt: _Attempt) -> None:
        if attempt.reservation is not None:
            self._budget.settle(attempt.reservation, attempt.cost)

    async def _finish(
        self,
        request: LLMRequest,
        model: str,
        attempt: _Attempt,
        started: float,
        outcome: Outcome,
        error: LLMError | None,
        response: LLMResponse | None = None,
    ) -> None:
        self._settle(attempt)
        reply = attempt.reply
        usage = (
            reply.usage if reply is not None else Usage(input_tokens=0, output_tokens=0)
        )
        record = LLMCallRecord(
            provider=self._backend.provider,
            requested_model=model,
            reported_model=(reply.model or model) if reply is not None else None,
            prompt_version=request.prompt_version,
            purpose=request.purpose,
            business_id=request.business_id,
            conversation_id=request.conversation_id,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_creation_tokens=usage.cache_creation_tokens,
            cost_usd=attempt.cost,
            latency_ms=round((time.perf_counter() - started) * 1000),
            outcome=outcome,
            stop_reason=reply.stop_reason if reply is not None else None,
            provider_request_id=(
                reply.request_id
                if reply is not None
                else (error.provider_request_id if error is not None else None)
            ),
        )
        for sink in self._sinks:
            try:
                await sink.record(record)
            except Exception as sink_error:  # noqa: BLE001 - never hide the call
                logger.error(
                    "llm call sink failed",
                    extra={
                        "fields": {
                            **record.log_fields(),
                            "sink": type(sink).__name__,
                            "sink_error": type(sink_error).__name__,
                        }
                    },
                )


def _interpret(
    request: LLMRequest, model: str, reply: Reply, cost: Decimal
) -> LLMResponse:
    """Turn a provider reply into a response, or into the typed error it deserves."""
    stop = reply.stop_reason
    if stop == "refusal":
        raise ModelRefused(
            "the model refused the request",
            category=reply.refusal_category,
            provider_request_id=reply.request_id,
        )
    if stop in _CUT_OFF:
        raise OutputTruncated(
            "the output was cut off before it was complete",
            provider_request_id=reply.request_id,
        )
    if stop not in _ANSWERS:
        raise InvalidOutput(
            f"unexpected stop reason {stop!r}", provider_request_id=reply.request_id
        )
    parsed = None
    if request.output_model is not None and not reply.tool_calls:
        try:
            parsed = request.output_model.model_validate_json(reply.text)
        except ValidationError:
            # The message never carries the text: it is customer or business data.
            raise InvalidOutput(
                "the structured output did not validate against "
                f"{request.output_model.__name__}",
                provider_request_id=reply.request_id,
            ) from None
    return LLMResponse(
        text=reply.text,
        parsed=parsed,
        tool_calls=reply.tool_calls,
        stop_reason=stop,
        usage=reply.usage,
        model=reply.model or model,
        request_id=reply.request_id,
        cost_usd=cost,
    )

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
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol, cast

from pydantic import ValidationError

from aibos_api.modules.llm.budget import (
    Budget,
    Reservation,
    SpendGate,
    cost_usd,
    price_for,
    request_reservation_usd,
)
from aibos_api.modules.llm.calls import CallSink, LLMCallRecord, LogCallSink
from aibos_api.modules.llm.errors import (
    InvalidOutput,
    LLMError,
    ModelRefused,
    Outcome,
    OutputTruncated,
    PlatformCapReached,
    SpendCheckFailed,
)
from aibos_api.modules.llm.port import (
    Capabilities,
    LLMRequest,
    LLMResponse,
    ProviderBlock,
    StopReason,
    TextBlock,
    TextCallback,
    ToolCall,
    ToolUseBlock,
    Usage,
)

logger = logging.getLogger("aibos_api.modules.llm")

# The writes of call records that are running: a strong reference, so a write that its
# caller stopped waiting for is not collected half way.
_WRITES: set["asyncio.Future[None]"] = set()

_ANSWERS: tuple[StopReason, ...] = ("end_turn", "tool_use", "stop_sequence")
_CUT_OFF = ("max_tokens", "model_context_window_exceeded")


@dataclass(frozen=True, kw_only=True)
class Reply:
    """What a provider call produced, before the port interprets it.

    `stop_reason` is the provider's own word (`refusal` and `max_tokens` included).
    `model` None means "the model that was asked for". `usage` is required: a backend
    that cannot say what a call used must fail, not report a made-up cost.
    """

    usage: Usage
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    provider_blocks: tuple[ProviderBlock, ...] = ()
    # The blocks in the order the provider sent them. Empty means thinking first, then
    # the text, then the tool calls.
    content: tuple[TextBlock | ToolUseBlock | ProviderBlock, ...] = ()
    stop_reason: str = "end_turn"
    model: str | None = None
    request_id: str | None = None
    refusal_category: str | None = None
    # Only the scripted fake reads this: the pieces its `stream()` sends the text in.
    chunks: tuple[str, ...] = ()


class SinkBinder(Protocol):
    """An `LLMPort` that can hand out a copy of itself with other call sinks."""

    capabilities: Capabilities

    async def complete(self, request: LLMRequest) -> LLMResponse: ...

    async def stream(
        self, request: LLMRequest, on_text: TextCallback
    ) -> LLMResponse: ...

    def with_sinks(self, sinks: Sequence[CallSink]) -> "SinkBinder": ...


class SinkFailure(Exception):
    """`on_text` raised. Carries the original, so a backend can let it through untouched
    (a backend turns every other exception into a provider error) and the runner can
    raise the original again."""

    def __init__(self, original: Exception) -> None:
        super().__init__(type(original).__name__)
        self.original = original


class StreamSink:
    """What a backend gets for a streamed call: `begun()` once the provider has
    accepted the request and started to answer, and `text()` for each piece of text."""

    def __init__(self, on_text: TextCallback, attempt: "_Attempt") -> None:
        self._on_text = on_text
        self._attempt = attempt

    def begun(self) -> None:
        self._attempt.begun = True

    async def text(self, piece: str) -> None:
        if not piece:
            return
        try:
            await self._on_text(piece)
        except Exception as error:  # noqa: BLE001 - re-raised by the runner as it is
            raise SinkFailure(error) from None


class Backend(Protocol):
    provider: str
    capabilities: Capabilities

    async def send(self, request: LLMRequest, model: str) -> Reply:
        """Make the call. Raises an `LLMError` for anything that is not a reply."""
        ...


class StreamingBackend(Backend, Protocol):
    """A backend that can also stream (`capabilities.streaming` is true)."""

    async def stream(self, request: LLMRequest, model: str, sink: StreamSink) -> Reply:
        """Make the call and hand its text to `sink`. Must let a `SinkFailure` through
        unchanged."""
        ...


@dataclass
class _Attempt:
    reservation: Reservation | None = None
    reply: Reply | None = None
    cost: Decimal = Decimal(0)
    latency_ms: int | None = None
    # A streamed call whose answer started: what it used is unknown until it ends.
    begun: bool = False


type _Call = Callable[[LLMRequest, str, _Attempt], Awaitable[Reply]]


def _clip(value: str | None, limit: int) -> str | None:
    """A provider-reported string cut to the `llm_calls` column bound; empty is None."""
    return value[:limit] if value else None


class CallRunner:
    """The `LLMPort` of this package.

    Cancellation: the only `await` between the reservation and the answer is the
    backend call, so a cancellation after the reservation always lands while a request
    may be in flight. Its usage is unknown, so the reservation is settled as spent in
    full (the safe upper bound), one record with outcome `cancelled` carries that
    amount, and the cancellation is re-raised. A request cut at its deadline or by a
    client disconnect is the normal way this happens, so it must count against the cap
    and be logged. The platform cap's gate awaits one database read BEFORE it hands the
    reservation over (T323): a cancel there means nothing was reserved and nothing was
    sent, so nothing is spent and no record is written; the cancellation is re-raised.

    The reservation is released only once the call's `llm_calls` row is written, or its
    write failed (`_deliver`), so a call that finished is never counted nowhere.

    A streamed call is settled the same way whenever it fails after the provider began
    to answer (`StreamSink.begun`): an error event in the stream, a broken connection,
    an error raised by `on_text`. Its usage is unknown, so the full reservation is
    spent; one settlement and one record, whichever of these happens.
    """

    def __init__(
        self,
        backend: Backend,
        *,
        default_model: str,
        budget: Budget | None = None,
        platform: SpendGate | None = None,
        sinks: Sequence[CallSink] | None = None,
    ) -> None:
        """Exactly one of `budget` (a script run: a lifetime total in memory) and
        `platform` (a real process: the platform cap, read from the database)."""
        if (budget is None) == (platform is None):
            raise ValueError("a port needs exactly one of a budget and a platform cap")
        self._backend = backend
        self._default_model = default_model
        self._budget = budget
        self._gate: SpendGate = (
            budget if budget is not None else cast(SpendGate, platform)
        )
        self._platform = platform
        self._sinks: tuple[CallSink, ...] = (
            tuple(sinks) if sinks is not None else (LogCallSink(),)
        )
        self.capabilities = backend.capabilities

    @property
    def budget(self) -> Budget:
        """The script run's budget. A port of a real process holds none (its cap is the
        platform's, in `platform`)."""
        if self._budget is None:
            raise LookupError("this port is bounded by the platform cap, not a budget")
        return self._budget

    @property
    def platform(self) -> SpendGate | None:
        return self._platform

    def with_sinks(self, sinks: Sequence[CallSink]) -> "CallRunner":
        """The same backend and the same cap, with other sinks: one port and one cap
        per process, one sink per turn (T105). The sinks carry the caller's session
        scope, which only the caller has, so they cannot be set at start-up. Spending
        through the copy counts against this runner's budget or platform gate."""
        return CallRunner(
            self._backend,
            default_model=self._default_model,
            budget=self._budget,
            platform=self._platform,
            sinks=sinks,
        )

    async def complete(self, request: LLMRequest) -> LLMResponse:
        return await self._run(request, self._send)

    async def stream(self, request: LLMRequest, on_text: TextCallback) -> LLMResponse:
        """`complete`, handing the reply's text to `on_text` as it is written. A backend
        that cannot stream answers whole and hands the text over once."""
        if not self._backend.capabilities.streaming:
            return await self._run(request, self._send_whole(on_text))
        return await self._run(request, self._stream_to(on_text))

    async def _send(self, request: LLMRequest, model: str, attempt: _Attempt) -> Reply:
        return await self._backend.send(request, model)

    def _stream_to(self, on_text: TextCallback) -> _Call:
        async def streamed(request: LLMRequest, model: str, attempt: _Attempt) -> Reply:
            backend = cast(StreamingBackend, self._backend)
            return await backend.stream(request, model, StreamSink(on_text, attempt))

        return streamed

    def _send_whole(self, on_text: TextCallback) -> _Call:
        async def whole(request: LLMRequest, model: str, attempt: _Attempt) -> Reply:
            reply = await self._backend.send(request, model)
            sink = StreamSink(on_text, attempt)
            sink.begun()
            await sink.text(reply.text)
            return reply

        return whole

    async def _run(self, request: LLMRequest, call: _Call) -> LLMResponse:
        model = request.model or self._default_model
        started = time.perf_counter()
        attempt = _Attempt()
        try:
            response = await self._attempt(request, model, attempt, started, call)
        except LLMError as error:
            self._spend_in_full_if_begun(attempt)
            await self._finish(request, model, attempt, started, error.outcome, error)
            raise
        except asyncio.CancelledError:
            if attempt.reservation is None:
                raise  # nothing reserved, nothing sent: nothing spent, nothing recorded
            # Usage unknown: the reservation is spent. Sinks must not hide the cancel.
            attempt.cost = (
                attempt.reservation.amount if attempt.reservation else Decimal(0)
            )
            await self._finish(request, model, attempt, started, "cancelled", None)
            raise
        except SinkFailure as failure:
            # The caller's `on_text` failed while the provider was answering.
            self._spend_in_full_if_begun(attempt)
            await self._finish(request, model, attempt, started, "internal_error", None)
            raise failure.original from None
        except Exception:
            # A bug of ours (a backend that raised something that is not an `LLMError`).
            # Before the provider began to answer nothing was sent as far as we know, so
            # nothing is spent; after it, what was generated is unknown: in full.
            self._spend_in_full_if_begun(attempt)
            await self._finish(request, model, attempt, started, "internal_error", None)
            raise
        await self._finish(request, model, attempt, started, "ok", None, response)
        return response

    @staticmethod
    def _spend_in_full_if_begun(attempt: _Attempt) -> None:
        """A stream that failed after it began used an unknown amount: the whole
        reservation is spent (the safe upper bound), like a cancelled call. A call that
        got its reply keeps the cost its usage gave."""
        if attempt.begun and attempt.reply is None and attempt.reservation is not None:
            attempt.cost = attempt.reservation.amount

    async def _attempt(
        self,
        request: LLMRequest,
        model: str,
        attempt: _Attempt,
        started: float,
        call: _Call,
    ) -> LLMResponse:
        price_for(model)  # unknown model: refused before anything else happens
        try:
            attempt.reservation = await self._gate.acquire(
                request_reservation_usd(model, request),
                opens_turn=request.opens_turn,
            )
        except (PlatformCapReached, SpendCheckFailed) as refused:
            # Ids only: never a message, a phone number or a name.
            logger.error(
                "the platform cap refused a model call",
                extra={
                    "fields": {
                        "reason": type(refused).__name__,
                        "business_id": str(request.business_id)
                        if request.business_id
                        else None,
                        "purpose": request.purpose,
                    }
                },
            )
            raise
        reply = await call(request, model, attempt)
        attempt.reply = reply
        attempt.cost = cost_usd(model, reply.usage)
        attempt.latency_ms = _elapsed_ms(started)
        problem: LLMError | None = None
        try:
            return _interpret(request, model, reply, attempt.cost, attempt.latency_ms)
        except LLMError as error:
            problem = error
        # Raised outside the `except`: no `__context__` (a pydantic error could hold the
        # model's text).
        problem.usage = reply.usage
        problem.cost_usd = attempt.cost
        raise problem

    def _release(self, attempt: _Attempt) -> None:
        if attempt.reservation is not None:
            self._gate.release(attempt.reservation, attempt.cost)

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
        reply = attempt.reply
        usage = (
            reply.usage if reply is not None else Usage(input_tokens=0, output_tokens=0)
        )
        latency = (
            attempt.latency_ms
            if attempt.latency_ms is not None
            else _elapsed_ms(started)
        )
        record = LLMCallRecord(
            provider=self._backend.provider,
            requested_model=model,
            reported_model=_clip(reply.model or model, 128) if reply else None,
            prompt_version=request.prompt_version,
            purpose=request.purpose,
            business_id=request.business_id,
            conversation_id=request.conversation_id,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            cache_creation_tokens=usage.cache_creation_tokens,
            cost_usd=attempt.cost,
            latency_ms=latency,
            outcome=outcome,
            stop_reason=_clip(reply.stop_reason, 64) if reply else None,
            provider_request_id=_clip(
                reply.request_id
                if reply is not None
                else (error.provider_request_id if error is not None else None),
                128,
            ),
        )
        await self._write(record, attempt, already_cancelled=outcome == "cancelled")

    async def _write(
        self, record: LLMCallRecord, attempt: _Attempt, *, already_cancelled: bool
    ) -> None:
        """Give the record to every sink in a task of its own, shielded: a cancel that
        lands during the write (a shutdown, the turn's deadline) does not lose the row.
        The write is waited for, then the cancel goes on. A call that was cancelled
        already, whose cancel is being re-raised, does not wait again: a second cancel
        ends the wait and the write finishes in the background."""
        writing = asyncio.ensure_future(self._deliver(record, attempt))
        _WRITES.add(writing)
        writing.add_done_callback(_WRITES.discard)
        try:
            await asyncio.shield(writing)
        except asyncio.CancelledError:
            if not already_cancelled:
                try:
                    await asyncio.shield(writing)
                except asyncio.CancelledError:
                    pass  # a second cancel: stop waiting, the write goes on
            raise

    async def _deliver(self, record: LLMCallRecord, attempt: _Attempt) -> None:
        """Every sink gets the record; then, written or failed, the reservation is
        released (T323: a call that finished is never counted nowhere)."""
        try:
            for sink in self._sinks:
                try:
                    await sink.record(record)
                except Exception as sink_error:  # noqa: BLE001
                    # A sink must never hide the call, and a failing sink must not
                    # starve the ones after it.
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
        finally:
            self._release(attempt)


def _elapsed_ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def _default_order(
    reply: Reply,
) -> tuple[TextBlock | ToolUseBlock | ProviderBlock, ...]:
    blocks: list[TextBlock | ToolUseBlock | ProviderBlock] = list(reply.provider_blocks)
    if reply.text:
        blocks.append(TextBlock(text=reply.text))
    blocks.extend(
        ToolUseBlock(id=c.id, name=c.name, input=c.input) for c in reply.tool_calls
    )
    return tuple(blocks)


def _interpret(
    request: LLMRequest, model: str, reply: Reply, cost: Decimal, latency_ms: int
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
            f"unexpected stop reason {stop[:64]!r}",
            provider_request_id=reply.request_id,
        )
    parsed = None
    if request.output_model is not None and not reply.tool_calls:
        failed = False
        try:
            parsed = request.output_model.model_validate_json(reply.text)
        except ValidationError:
            failed = True
        if failed:
            # Outside the `except`, and the message never carries the text: it is
            # customer or business data.
            raise InvalidOutput(
                "the structured output did not validate against "
                f"{request.output_model.__name__}",
                provider_request_id=reply.request_id,
            )
    return LLMResponse(
        text=reply.text,
        parsed=parsed,
        tool_calls=reply.tool_calls,
        provider_blocks=reply.provider_blocks,
        content=reply.content or _default_order(reply),
        stop_reason=stop,
        usage=reply.usage,
        model=reply.model or model,
        request_id=reply.request_id,
        cost_usd=cost,
        latency_ms=latency_ms,
        prompt_version=request.prompt_version,
    )

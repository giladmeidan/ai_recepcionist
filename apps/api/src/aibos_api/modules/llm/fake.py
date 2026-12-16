"""`ScriptedLLM`: the `LLMPort` for tests (overview section 4, ADR-013 layer 1).

It returns the replies a test queued and raises the errors it queued, in order, and
keeps every request it received. It goes through the same `CallRunner` as the real
adapter, so price, budget, cost and the call record cannot differ between test and real.

STREAMING. `stream()` hands the text of the next reply to `on_text` in pieces: the
`chunks` the test gave `scripted_reply`, or else the text cut into pieces of
`DEFAULT_CHUNK_CHARS`, so a test sees text grow in more than one step. A `Broken` item
streams some text and then fails, as a provider that drops the answer half way does.
"""

from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from aibos_api.modules.llm.budget import Budget, SpendGate
from aibos_api.modules.llm.calls import CallSink
from aibos_api.modules.llm.errors import LLMError, ScriptExhausted
from aibos_api.modules.llm.port import (
    Capabilities,
    LLMRequest,
    ProviderBlock,
    TextBlock,
    ToolCall,
    ToolUseBlock,
    Usage,
)
from aibos_api.modules.llm.runner import CallRunner, Reply, StreamSink

DEFAULT_TEST_MODEL = "claude-haiku-5-5"
DEFAULT_CHUNK_CHARS = 8


@dataclass(frozen=True)
class Broken:
    """A streamed answer that fails after `text` was sent: `error` is raised once the
    provider had begun to answer, so the call is settled in full."""

    text: str
    error: LLMError


type ScriptItem = Reply | LLMError | Broken

DEFAULT_TEST_USAGE = Usage(input_tokens=10, output_tokens=5)


def scripted_reply(
    text: str = "",
    *,
    usage: Usage = DEFAULT_TEST_USAGE,
    tool_calls: tuple[ToolCall, ...] = (),
    provider_blocks: tuple[ProviderBlock, ...] = (),
    content: tuple[TextBlock | ToolUseBlock | ProviderBlock, ...] = (),
    stop_reason: str = "end_turn",
    model: str | None = None,
    request_id: str | None = None,
    refusal_category: str | None = None,
    chunks: tuple[str, ...] = (),
) -> Reply:
    """A `Reply` for a test, with small made-up usage. Only the fake has this default:
    a real backend must report what a call used. `chunks` are the pieces `stream()`
    sends the text in (they must add up to `text`)."""
    if chunks and "".join(chunks) != text:
        raise ValueError("the chunks of a scripted reply must add up to its text")
    return Reply(
        text=text,
        usage=usage,
        tool_calls=tool_calls,
        provider_blocks=provider_blocks,
        content=content,
        stop_reason=stop_reason,
        model=model,
        request_id=request_id,
        refusal_category=refusal_category,
        chunks=chunks,
    )


class _ScriptBackend:
    provider = "scripted"
    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=True
    )

    def __init__(self, items: Iterable[ScriptItem]) -> None:
        self.queue: deque[ScriptItem] = deque(items)
        self.requests: list[LLMRequest] = []

    async def send(self, request: LLMRequest, model: str) -> Reply:
        self.requests.append(request)
        if not self.queue:
            raise ScriptExhausted(
                "the scripted fake has no reply left: queue one with `.add(...)`"
            )
        item = self.queue.popleft()
        if isinstance(item, LLMError):
            raise item
        if isinstance(item, Broken):
            raise item.error
        return item

    async def stream(self, request: LLMRequest, model: str, sink: StreamSink) -> Reply:
        self.requests.append(request)
        if not self.queue:
            raise ScriptExhausted(
                "the scripted fake has no reply left: queue one with `.add(...)`"
            )
        item = self.queue.popleft()
        if isinstance(item, LLMError):
            raise item  # the provider refused before it began
        sink.begun()
        if isinstance(item, Broken):
            for piece in _pieces(item.text, ()):
                await sink.text(piece)
            raise item.error
        for piece in _pieces(item.text, item.chunks):
            await sink.text(piece)
        return item


def _pieces(text: str, chunks: tuple[str, ...]) -> tuple[str, ...]:
    if chunks:
        return chunks
    return tuple(
        text[i : i + DEFAULT_CHUNK_CHARS]
        for i in range(0, len(text), DEFAULT_CHUNK_CHARS)
    )


class ScriptedLLM(CallRunner):
    def __init__(
        self,
        script: Iterable[ScriptItem] = (),
        *,
        default_model: str = DEFAULT_TEST_MODEL,
        budget: Budget | None = None,
        platform: SpendGate | None = None,
        sinks: Sequence[CallSink] | None = None,
    ) -> None:
        """A scripted port. With no `budget` and no `platform` it has a $1 budget; a
        test of the platform cap passes its `platform` gate (and no budget)."""
        self._script = _ScriptBackend(script)
        super().__init__(
            self._script,
            default_model=default_model,
            budget=(
                budget
                if budget is not None or platform is not None
                else Budget(Decimal("1.00"))
            ),
            platform=platform,
            sinks=sinks,
        )

    def add(self, item: ScriptItem) -> None:
        """Queue one more reply, or an error to raise."""
        self._script.queue.append(item)

    @property
    def requests(self) -> list[LLMRequest]:
        """Every request the fake received, in order (also the ones it failed)."""
        return list(self._script.requests)

    @property
    def remaining(self) -> int:
        return len(self._script.queue)

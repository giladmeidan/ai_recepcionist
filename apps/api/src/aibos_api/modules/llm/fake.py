"""`ScriptedLLM`: the `LLMPort` for tests (overview section 4, ADR-013 layer 1).

It returns the replies a test queued and raises the errors it queued, in order, and
keeps every request it received. It goes through the same `CallRunner` as the real
adapter, so price, budget, cost and the call record cannot differ between test and real.
"""

from collections import deque
from collections.abc import Iterable, Sequence
from decimal import Decimal

from aibos_api.modules.llm.budget import Budget
from aibos_api.modules.llm.calls import CallSink
from aibos_api.modules.llm.errors import LLMError, ScriptExhausted
from aibos_api.modules.llm.port import (
    Capabilities,
    LLMRequest,
    ProviderBlock,
    ToolCall,
    Usage,
)
from aibos_api.modules.llm.runner import CallRunner, Reply

DEFAULT_TEST_MODEL = "claude-haiku-5-5"

type ScriptItem = Reply | LLMError

DEFAULT_TEST_USAGE = Usage(input_tokens=10, output_tokens=5)


def scripted_reply(
    text: str = "",
    *,
    usage: Usage = DEFAULT_TEST_USAGE,
    tool_calls: tuple[ToolCall, ...] = (),
    provider_blocks: tuple[ProviderBlock, ...] = (),
    stop_reason: str = "end_turn",
    model: str | None = None,
    request_id: str | None = None,
    refusal_category: str | None = None,
) -> Reply:
    """A `Reply` for a test, with small made-up usage. Only the fake has this default:
    a real backend must report what a call used."""
    return Reply(
        text=text,
        usage=usage,
        tool_calls=tool_calls,
        provider_blocks=provider_blocks,
        stop_reason=stop_reason,
        model=model,
        request_id=request_id,
        refusal_category=refusal_category,
    )


class _ScriptBackend:
    provider = "scripted"
    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=False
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
        return item


class ScriptedLLM(CallRunner):
    def __init__(
        self,
        script: Iterable[ScriptItem] = (),
        *,
        default_model: str = DEFAULT_TEST_MODEL,
        budget: Budget | None = None,
        sinks: Sequence[CallSink] | None = None,
    ) -> None:
        self._script = _ScriptBackend(script)
        super().__init__(
            self._script,
            default_model=default_model,
            budget=budget if budget is not None else Budget(Decimal("1.00")),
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

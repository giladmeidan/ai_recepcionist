"""One record per model call, and where it goes (`CallSink`).

`LLMCallRecord` holds what ADR-008 asks `llm_calls` to hold, and nothing else: no system
text, message, tool description, tool input or result, response text, parsed output,
thinking block, header or provider error body. There is no switch to turn content on.

Stage 1 ships `LogCallSink`: one JSON line on the logger `aibos_api.modules.llm`,
message `llm call`. The correlation `request_id` is added by the log formatter when a
request is being handled. A later sink (the `llm_calls` table) plugs in without changing
the port.
"""

import logging
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from aibos_api.modules.llm.errors import Outcome

logger = logging.getLogger("aibos_api.modules.llm")


class LLMCallRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: str
    requested_model: str
    reported_model: str | None
    prompt_version: str
    purpose: str
    business_id: UUID | None
    conversation_id: UUID | None
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_creation_tokens: int
    cost_usd: Decimal
    latency_ms: int
    outcome: Outcome
    stop_reason: str | None
    provider_request_id: str | None

    def log_fields(self) -> dict[str, object]:
        """The record as JSON-able fields (a `Decimal` becomes a string)."""
        return self.model_dump(mode="json")


class CallSink(Protocol):
    async def record(self, record: LLMCallRecord) -> None:
        """Take one record. May raise; the port isolates the caller from it."""
        ...


class LogCallSink:
    """One JSON line per call. `persisting` says a database sink is wired next to this
    one, so `persisted` is true exactly for a call that has a business (it only says a
    row is written for it; a failed write is its own ERROR line)."""

    def __init__(self, *, persisting: bool = False) -> None:
        self._persisting = persisting

    async def record(self, record: LLMCallRecord) -> None:
        level = logging.INFO if record.outcome == "ok" else logging.WARNING
        persisted = self._persisting and record.business_id is not None
        logger.log(
            level,
            "llm call",
            extra={"fields": {**record.log_fields(), "persisted": persisted}},
        )

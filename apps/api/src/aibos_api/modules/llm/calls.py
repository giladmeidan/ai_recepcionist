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

from pydantic import BaseModel, ConfigDict, Field

from aibos_api.modules.llm.errors import Outcome

logger = logging.getLogger("aibos_api.modules.llm")


class LLMCallRecord(BaseModel):
    """Bounds match the `llm_calls` checks (`20261201165423_llm_calls.sql`), so a record
    the port builds is a row the database accepts."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: str = Field(min_length=1, max_length=64)
    requested_model: str = Field(min_length=1, max_length=128)
    reported_model: str | None = Field(min_length=1, max_length=128)
    prompt_version: str = Field(min_length=1, max_length=128)
    purpose: str = Field(min_length=1, max_length=128)
    business_id: UUID | None
    conversation_id: UUID | None
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cache_read_tokens: int = Field(ge=0)
    cache_creation_tokens: int = Field(ge=0)
    cost_usd: Decimal = Field(ge=0)
    latency_ms: int = Field(ge=0)
    outcome: Outcome
    stop_reason: str | None = Field(min_length=1, max_length=64)
    provider_request_id: str | None = Field(min_length=1, max_length=128)

    def log_fields(self) -> dict[str, object]:
        """The record as JSON-able fields (a `Decimal` becomes a string)."""
        return self.model_dump(mode="json")


class CallSink(Protocol):
    async def record(self, record: LLMCallRecord) -> None:
        """Take one record. May raise; the port isolates the caller from it."""
        ...


class LogCallSink:
    """One JSON line per call. `persisted` says whether a database row was written for
    it; this sink alone never writes one, so its line says false."""

    async def record(self, record: LLMCallRecord) -> None:
        self.log(record, persisted=False)

    @staticmethod
    def log(record: LLMCallRecord, *, persisted: bool) -> None:
        level = logging.INFO if record.outcome == "ok" else logging.WARNING
        logger.log(
            level,
            "llm call",
            extra={"fields": {**record.log_fields(), "persisted": persisted}},
        )


class CollectingSink:
    """Keeps every record it gets, in order: for tests and for the eval harness (T108),
    which maps a record to its case by `purpose` (its convention, not built here)."""

    def __init__(self) -> None:
        self.records: list[LLMCallRecord] = []

    async def record(self, record: LLMCallRecord) -> None:
        self.records.append(record)

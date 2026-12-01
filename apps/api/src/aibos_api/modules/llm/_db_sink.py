"""`DatabaseCallSink`: one `public.llm_calls` row per call that has a business.

The table is `supabase/migrations/20261201165423_llm_calls.sql`. The sink never opens a
connection of its own and never chooses a role: it is given a `scope`, a function that
returns a fresh async context manager yielding a session in its OWN short transaction,
committed when the block ends. The caller builds it from the user's session scope
(`identity.user_session_scope` bound to the user, so Row-Level Security applies and
the row can only name a business the user is a member of); never from the service role.
This module imports no other module (overview section 3), so it cannot name that
function.

Because the transaction is its own, a caller whose transaction later rolls back keeps
the cost row: the money was spent. A call with no `business_id` (a recording session, a
future system call) writes no row; its log line says `persisted: false`.

If the write fails, this raises; `CallRunner` logs it at ERROR with the record's fields
and still returns the model's result (or raises the call's own error). The JSON log line
is kept either way.
"""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.llm.calls import CallSink, LLMCallRecord, LogCallSink

type SessionScope = Callable[[], AbstractAsyncContextManager[AsyncSession]]

# Every column `authenticated` may insert (the server makes `id` and `created_at`).
_INSERT = text(
    "insert into public.llm_calls (business_id, conversation_id, provider, "
    "requested_model, reported_model, prompt_version, purpose, input_tokens, "
    "output_tokens, cache_read_tokens, cache_creation_tokens, cost_usd, latency_ms, "
    "outcome, stop_reason, provider_request_id) values (:business_id, "
    ":conversation_id, :provider, :requested_model, :reported_model, :prompt_version, "
    ":purpose, :input_tokens, :output_tokens, :cache_read_tokens, "
    ":cache_creation_tokens, :cost_usd, :latency_ms, :outcome, :stop_reason, "
    ":provider_request_id)"
)


class DatabaseCallSink:
    def __init__(self, scope: SessionScope) -> None:
        self._scope = scope

    async def record(self, record: LLMCallRecord) -> None:
        if record.business_id is None:
            return
        async with self._scope() as session:
            await session.execute(_INSERT, record.model_dump())


def persisting_sinks(scope: SessionScope) -> tuple[CallSink, ...]:
    """The log line (saying it is persisted) and the database row, in that order."""
    return (LogCallSink(persisting=True), DatabaseCallSink(scope))

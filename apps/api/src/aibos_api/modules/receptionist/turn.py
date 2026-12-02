"""One turn, end to end: `finish_turn` and `run_turn` (T105 decisions 1, 4 and 5).

A turn is short transactions with NO model call inside one: (a) claim and store the
customer message (`begin_turn`); (b) one per tool call (step 2); (c) the ending,
written by
`append_ending`. In between, the model works while no connection is checked out: the
context is read in one short scope, the call goes through `LLMPort`, and the cost row is
written by the port's own sink, in its own scope, even if this task is cancelled.

The core takes a SCOPE, not a user: a function that returns a fresh async session in its
own transaction (`llm.SessionScope`). A route builds it from the caller's verified user
(`identity`), a test from a test user; the core never sees a token. No code here uses
the
service role.

What is stored is what is true. Whatever happens (a provider error, a refusal, invalid
output, the deadline, a bug), the turn ends with a `turn_failed` event holding a stable
code, the customer's message and any completed action stay, and the chat is free again.
An exception's text is never stored, streamed or logged: only its class name.

STEP 2 slots in here: the tool loop replaces the single `complete` call in `_ask` (at
most
4 model calls, thinking blocks handed back inside the loop), and the reply that claims
`message_taken` or `handed_off` is held back until an action row exists for the turn.
STEP 3 adds `stream()` on the port and calls it from the same place, with `on_text`.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from aibos_api.modules.llm import (
    AuthenticationFailed,
    BudgetExceeded,
    InvalidOutput,
    LLMError,
    LLMRequest,
    ModelRefused,
    OutputTruncated,
    ProviderOverloaded,
    ProviderTimeout,
    RateLimited,
    SinkBinder,
    SpendLimitReached,
    persisting_sinks,
)
from aibos_api.modules.receptionist.conversations import (
    BegunTurn,
    SessionScope,
    append_ending,
    begin_turn,
    read_events,
    turn_views,
)
from aibos_api.modules.receptionist.models import (
    FailureCode,
    Inbound,
    TurnOutput,
    TurnView,
)
from aibos_api.modules.receptionist.prompt import PROMPT_VERSION, build_prompt
from aibos_api.modules.receptionist.replies import build_reply
from aibos_api.modules.snapshots.service import Snapshot, get_snapshot

_log = logging.getLogger("aibos_api.modules.receptionist")

# The whole turn after the claim, model included (decision 4). Beyond it the turn ends
# `turn_timeout`.
TURN_DEADLINE_SECONDS = 90.0
# Room for a reply of 2,000 characters in JSON, Hebrew included.
MAX_OUTPUT_TOKENS = 2000
PURPOSE = "receptionist_turn"

type Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


def failure_code(error: BaseException) -> FailureCode:
    """The stable code a failure ends a turn with. Never the error's text."""
    if isinstance(error, ProviderOverloaded):
        return "model_overloaded"
    if isinstance(error, ProviderTimeout):
        return "model_timeout"
    if isinstance(error, RateLimited):
        return "model_rate_limited"
    if isinstance(error, ModelRefused):
        return "model_refused"
    if isinstance(error, OutputTruncated):
        return "model_truncated"
    if isinstance(error, InvalidOutput):
        return "model_invalid_output"
    if isinstance(error, BudgetExceeded | SpendLimitReached):
        return "budget_exhausted"
    if isinstance(error, AuthenticationFailed):
        return "model_unavailable"
    if isinstance(error, LLMError):
        # Unavailable, rejected, a missing recording, an empty script: the provider
        # side.
        return "model_error"
    if isinstance(error, TimeoutError):
        return "turn_timeout"
    return "internal_error"


async def read_context(
    scope: SessionScope, turn: BegunTurn
) -> tuple[Snapshot, list[TurnView]]:
    """The pinned snapshot and the turns before this one, in one short transaction."""
    async with scope() as session:
        snapshot = await get_snapshot(session, turn.business_id, turn.snapshot_id)
        rows = await read_events(session, turn.business_id, turn.conversation_id)
    return snapshot, [v for v in turn_views(rows) if v.turn < turn.turn]


async def _ask(
    scope: SessionScope, llm: SinkBinder, turn: BegunTurn, clock: Clock
) -> dict[str, object]:
    """Everything between the claim and the ending: read, prompt, model, reply. Returns
    the payload of a `reply` event. Raises whatever fails."""
    snapshot, history = await read_context(scope, turn)
    prompt = build_prompt(snapshot.document, history, turn.text, now=clock())
    port = llm.with_sinks(persisting_sinks(scope))
    response = await port.complete(
        LLMRequest(
            max_tokens=MAX_OUTPUT_TOKENS,
            system=prompt.system,
            messages=prompt.messages,
            output_model=TurnOutput,
            purpose=PURPOSE,
            prompt_version=PROMPT_VERSION,
            business_id=turn.business_id,
            conversation_id=turn.conversation_id,
        )
    )
    output = response.parsed
    if not isinstance(output, TurnOutput):
        raise InvalidOutput("the model returned no structured answer")
    reply, _entries = build_reply(output, prompt.index)
    return reply.model_dump(mode="json")


async def finish_turn(
    scope: SessionScope,
    llm: SinkBinder,
    turn: BegunTurn,
    *,
    clock: Clock = utc_now,
    deadline_seconds: float = TURN_DEADLINE_SECONDS,
) -> TurnView:
    """Answer a claimed turn and store its ending. Returns the turn as stored.

    Never raises for a failure of the model or of our own code: the turn ends
    `turn_failed` with a code. A cancellation (shutdown) closes the turn as
    `interrupted`
    and is re-raised. A turn that was closed as `interrupted` while the model worked
    keeps
    that ending: the late reply writes nothing."""
    try:
        async with asyncio.timeout(deadline_seconds):
            payload = await _ask(scope, llm, turn, clock)
    except asyncio.CancelledError:
        await asyncio.shield(
            append_ending(scope, turn, "turn_failed", {"code": "interrupted"})
        )
        raise
    except Exception as error:  # noqa: BLE001 - every failure becomes a code
        code = failure_code(error)
        # The class name only: the text of a provider or database error can hold the
        # customer's words or the salon's.
        _log.warning(
            "turn failed",
            extra={
                "fields": {
                    "code": code,
                    "error": type(error).__name__,
                    "business_id": str(turn.business_id),
                    "conversation_id": str(turn.conversation_id),
                    "turn": turn.turn,
                }
            },
        )
        return await append_ending(scope, turn, "turn_failed", {"code": code})
    return await append_ending(scope, turn, "reply", payload)


async def run_turn(
    scope: SessionScope,
    llm: SinkBinder,
    business_id: uuid.UUID,
    inbound: Inbound,
    *,
    clock: Clock = utc_now,
    deadline_seconds: float = TURN_DEADLINE_SECONDS,
) -> TurnView:
    """Claim and answer one inbound message with no HTTP in between: the call T108's
    simulation and the tests make. The claim's refusals (`turn_in_progress`,
    `conversation_full`, `not_found`) are raised as `AppError`s."""
    async with scope() as session:
        begun = await begin_turn(session, business_id, inbound)
    if begun.stored is not None:
        return begun.stored
    return await finish_turn(
        scope, llm, begun, clock=clock, deadline_seconds=deadline_seconds
    )

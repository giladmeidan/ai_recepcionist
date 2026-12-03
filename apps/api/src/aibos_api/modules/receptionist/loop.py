"""The model-and-tools loop of one turn (T105 step 2, decisions 7, 8 and 10).

The model answers, or asks for tools. A tool call runs in ONE short transaction of its
own (`run_tool_call`): the conversation's lock, a check that the turn has no ending yet,
the tool (`tools.execute`: its row, the invocation, the audit event) and the `action`
event, committed together. Only after the commit does its result go to the model. A call
that cannot commit gives the model a plain failure and no success. A turn that was
closed meanwhile (`interrupted`, a late tool call) writes nothing and ends the loop.

At most `MAX_MODEL_CALLS` model calls per turn. A fourth call that still asks for tools
ends the turn `too_many_steps`, and its tools are not run. Thinking blocks go back with
the tool calls they came with, first in the assistant message, as the API requires; they
are never read or stored. Text the model writes beside a tool call is not shown to the
customer: only the final structured answer is a reply.

NO SUCCESS WITHOUT A ROW. `message_taken` and `handed_off` are claims about THIS
turn: they are allowed only when a tool of this turn succeeded for them (a repeat of an
earlier identical call counts: its result says the work is done). A reply that claims
one without that is held back: it is asked for once more with a fixed correction, and
if it claims again, or the calls are used up, the turn fails `unconfirmed_action`. The
held text is never stored or sent. A customer who asks a turn later "was my message
taken?" gets `answered`, from the `<completed_actions>` record of the earlier turn.
Prose that is false under `answered` cannot be caught here (T108 measures it).
"""

import logging
from collections.abc import Sequence

from aibos_api.modules.llm import (
    InvalidOutput,
    LLMRequest,
    LLMResponse,
    Message,
    ProviderBlock,
    SinkBinder,
    TextBlock,
    ToolCall,
    ToolResultBlock,
    ToolUseBlock,
)
from aibos_api.modules.receptionist.conversations import (
    BegunTurn,
    SessionScope,
    ending_of,
    lock_conversation,
    read_events,
    write_event,
)
from aibos_api.modules.receptionist.models import TurnOutput
from aibos_api.modules.receptionist.prompt import PROMPT_VERSION, Prompt
from aibos_api.modules.tools import ToolContext, ToolOutcome, execute

_log = logging.getLogger("aibos_api.modules.receptionist")

MAX_MODEL_CALLS = 4
# Room for a reply of 2,000 characters in JSON, Hebrew included, and the thinking the
# model does first: thinking tokens count against `max_tokens`.
MAX_OUTPUT_TOKENS = 4000
PURPOSE = "receptionist_turn"

# The two outcomes that say an action was done.
ACTION_OUTCOMES = frozenset({"message_taken", "handed_off"})

# Written by code, so it can never hold the customer's words.
CORRECTION = (
    "Our system check: your reply used the outcome {outcome}, but no tool call "
    "succeeded for it in this turn, so nothing was done. Reply again with the same "
    "JSON format. Either call the tool first, or use another outcome and do not say "
    "or suggest that it was done."
)
TOOL_FAILED = (
    '{"status": "error", "error": "tool_failed", "hint": "The action could not be '
    "completed and nothing was done. Tell the customer it did not work, and offer to "
    'try again or to hand them to a person."}'
)


class TurnClosed(Exception):
    """The turn already has an ending (it was closed as interrupted): write nothing."""


class TooManySteps(Exception):
    """The model still asked for tools on its last allowed call."""


class UnconfirmedAction(Exception):
    """The model claimed an action no tool confirmed in this turn, twice."""


async def run_tool_call(
    scope: SessionScope,
    turn: BegunTurn,
    call: ToolCall,
    permissions: frozenset[str],
) -> ToolOutcome:
    """One tool call in one transaction, as the module docstring says. Raises
    `TurnClosed` when the turn has an ending; the transaction then wrote nothing."""
    async with scope() as session:
        await lock_conversation(session, turn.conversation_id)
        rows = await read_events(session, turn.business_id, turn.conversation_id)
        if ending_of(rows, turn.turn) is not None:
            raise TurnClosed
        context = ToolContext(
            business_id=turn.business_id,
            conversation_id=turn.conversation_id,
            turn=turn.turn,
            customer_texts=tuple(
                str(r.payload["text"]) for r in rows if r.kind == "customer_message"
            ),
            permissions=permissions,
            simulation=turn.channel == "simulation",
            contact_phone=turn.contact_phone,
            contact_name=turn.contact_name,
        )
        outcome = await execute(session, context, call.name, call.input)
        if outcome.action is not None:
            await write_event(
                session,
                turn.business_id,
                turn.conversation_id,
                seq=rows[-1].seq + 1,
                turn=turn.turn,
                kind="action",
                payload=outcome.action,
            )
    # Only here, after the commit, is the outcome true.
    return outcome


def _assistant(response: LLMResponse, *, with_tools: bool) -> Message:
    """The model's own message, as it must go back: thinking first, then its text, then
    its tool calls."""
    blocks: list[TextBlock | ToolUseBlock | ProviderBlock] = list(
        response.provider_blocks
    )
    if response.text.strip():
        blocks.append(TextBlock(text=response.text))
    if with_tools:
        blocks.extend(
            ToolUseBlock(id=c.id, name=c.name, input=c.input)
            for c in response.tool_calls
        )
    return Message(role="assistant", content=tuple(blocks))


async def _run_tools(
    scope: SessionScope,
    turn: BegunTurn,
    calls: Sequence[ToolCall],
    permissions: frozenset[str],
    confirmed: set[str],
) -> Message:
    results: list[ToolResultBlock] = []
    for call in calls:
        try:
            outcome = await run_tool_call(scope, turn, call, permissions)
        except TurnClosed:
            raise
        except Exception as error:  # noqa: BLE001 - the model gets a fixed failure
            # The class only: a database error's text can hold the customer's words.
            _log.warning(
                "tool call failed",
                extra={
                    "fields": {
                        "error": type(error).__name__,
                        "business_id": str(turn.business_id),
                        "conversation_id": str(turn.conversation_id),
                        "turn": turn.turn,
                    }
                },
            )
            results.append(
                ToolResultBlock(tool_use_id=call.id, content=TOOL_FAILED, is_error=True)
            )
            continue
        if outcome.outcome is not None:
            confirmed.add(outcome.outcome)
        results.append(
            ToolResultBlock(
                tool_use_id=call.id, content=outcome.content, is_error=outcome.is_error
            )
        )
    return Message(role="user", content=tuple(results))


async def converse(
    scope: SessionScope,
    port: SinkBinder,
    turn: BegunTurn,
    prompt: Prompt,
    *,
    permissions: frozenset[str],
) -> TurnOutput:
    """Ask the model, run its tools, and return the verified answer of this turn."""
    messages = list(prompt.messages)
    confirmed: set[str] = set()
    held_back = False  # a false claim is asked about once
    for number in range(1, MAX_MODEL_CALLS + 1):
        last = number == MAX_MODEL_CALLS
        response = await port.complete(
            LLMRequest(
                max_tokens=MAX_OUTPUT_TOKENS,
                system=prompt.system,
                messages=tuple(messages),
                tools=prompt.tools,
                output_model=TurnOutput,
                purpose=PURPOSE,
                prompt_version=PROMPT_VERSION,
                business_id=turn.business_id,
                conversation_id=turn.conversation_id,
            )
        )
        if response.tool_calls:
            if last:
                raise TooManySteps
            messages.append(_assistant(response, with_tools=True))
            messages.append(
                await _run_tools(
                    scope, turn, response.tool_calls, permissions, confirmed
                )
            )
            continue
        output = response.parsed
        if not isinstance(output, TurnOutput):
            raise InvalidOutput("the model returned no structured answer")
        if output.outcome not in ACTION_OUTCOMES or output.outcome in confirmed:
            return output
        if last or held_back:
            raise UnconfirmedAction
        held_back = True
        messages.append(_assistant(response, with_tools=False))
        messages.append(
            Message(role="user", content=CORRECTION.format(outcome=output.outcome))
        )
    raise TooManySteps  # unreachable: the last call returns or raises


__all__ = [
    "ACTION_OUTCOMES",
    "MAX_MODEL_CALLS",
    "MAX_OUTPUT_TOKENS",
    "PURPOSE",
    "TooManySteps",
    "TurnClosed",
    "UnconfirmedAction",
    "converse",
    "run_tool_call",
]

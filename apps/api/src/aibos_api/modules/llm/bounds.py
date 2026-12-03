"""An upper bound on the input of a request, for the budget's reservation (review S1).

The budget reserves before a call, and the call's input is not known until the provider
reports it. A reservation of the output alone let many calls in flight pass the cap by
their input cost (100 calls of a long prompt: nine times the limit). So the reservation
includes a bound that is true for any tokenizer: the UTF-8 BYTES of everything the
request carries (system text, messages, tool calls and results, thinking blocks, tool
descriptions and schemas, the output schema), plus `INPUT_OVERHEAD_TOKENS`.

Why bytes bound tokens: a token stands for at least one byte of the text it encodes
(the tokenizer reads bytes), so a text never has more tokens than bytes. Hebrew is two
bytes a letter, so the bound is about two times too high for it, which is the safe side.
The framing the provider adds (roles, the tool-use prompt, the structured-output
grammar) is the constant. The bound is not an estimate of the cost: the call is still
settled at its real cost, one settlement.
"""

import json
from typing import Any

from aibos_api.modules.llm.port import (
    LLMRequest,
    ProviderBlock,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
)

# Roles, message framing, the provider's own tool-use prompt, the grammar of a
# structured output: well above what the API adds.
INPUT_OVERHEAD_TOKENS = 1_024


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, default=str).encode("utf-8"))


def input_token_bound(request: LLMRequest) -> int:
    """More tokens than the request can have as input, whatever the model."""
    total = INPUT_OVERHEAD_TOKENS
    total += sum(len(block.text.encode("utf-8")) for block in request.system)
    for message in request.messages:
        if isinstance(message.content, str):
            total += len(message.content.encode("utf-8"))
            continue
        for block in message.content:
            if isinstance(block, TextBlock):
                total += len(block.text.encode("utf-8"))
            elif isinstance(block, ToolUseBlock):
                total += _size([block.id, block.name, block.input])
            elif isinstance(block, ToolResultBlock):
                total += _size([block.tool_use_id, block.content])
            elif isinstance(block, ProviderBlock):
                total += _size(block.raw)
    for tool in request.tools:
        total += _size([tool.name, tool.description, tool.input_schema])
    if request.output_model is not None:
        total += _size(request.output_model.model_json_schema())
    return total

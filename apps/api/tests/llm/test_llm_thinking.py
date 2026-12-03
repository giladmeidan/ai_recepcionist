"""Thinking blocks on the port (T105 step 2, decision 10).

The model's thinking comes back opaque and goes back unchanged inside a tool loop.
The port never reads it: it is not in `text`, not in a dump or a repr, not in a log
line, not in a call record, and not in a cassette. No network and no key.
"""

import json
from pathlib import Path
from typing import Any

import httpx2
import pytest
from aibos_api.modules.llm import (
    CollectingSink,
    Message,
    ProviderBlock,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    scripted_reply,
)
from aibos_api.modules.llm._claude import build_params
from aibos_api.modules.llm.recording import (
    RecordTransport,
    ReplayTransport,
    request_key,
)
from pydantic import ValidationError

from .handbuilt import json_response, message_body, tool_use_block
from .support import Booking, make_request
from .wire import Wire, claude_port

pytestmark = pytest.mark.anyio

THINK = "THINK-SENTINEL-DO-NOT-LEAK"
SIGNATURE = "SIGNATURE-SENTINEL-DO-NOT-LEAK"
REDACTED = "REDACTED-SENTINEL-DO-NOT-LEAK"

THINKING = {"type": "thinking", "thinking": THINK, "signature": SIGNATURE}
REDACTED_BLOCK = {"type": "redacted_thinking", "data": REDACTED}


def tool_turn() -> dict[str, Any]:
    return message_body(
        stop_reason="tool_use",
        content=[
            THINKING,
            REDACTED_BLOCK,
            {"type": "text", "text": "one moment"},
            tool_use_block("toolu_1", "take_message", {"name": "דנה"}),
        ],
    )


async def test_thinking_comes_back_as_opaque_provider_blocks_in_order() -> None:
    port = claude_port(Wire(json_response(tool_turn())).transport)
    response = await port.complete(make_request())
    assert [b.raw["type"] for b in response.provider_blocks] == [
        "thinking",
        "redacted_thinking",
    ]
    assert response.text == "one moment"
    assert [c.name for c in response.tool_calls] == ["take_message"]


def interleaved_turn() -> dict[str, Any]:
    return message_body(
        stop_reason="tool_use",
        content=[
            THINKING,
            {"type": "text", "text": "first"},
            REDACTED_BLOCK,
            tool_use_block("toolu_1", "take_message", {"name": "דנה"}),
        ],
    )


async def test_the_order_of_the_blocks_is_kept_for_the_way_back() -> None:
    """C6: [thinking, text, thinking, tool_use] comes back in that order, so the next
    request can send it unchanged (a reordered one is a 400 after the tool has run)."""
    port = claude_port(Wire(json_response(interleaved_turn())).transport)
    response = await port.complete(make_request())
    assert [b.type for b in response.content] == [
        "provider_block",
        "text",
        "provider_block",
        "tool_use",
    ]
    assert response.content[0].raw == THINKING  # type: ignore[union-attr]
    assert response.content[2].raw == REDACTED_BLOCK  # type: ignore[union-attr]
    assert response.text == "first" and len(response.provider_blocks) == 2


async def test_a_reply_without_an_order_has_thinking_then_text_then_tools() -> None:
    from aibos_api.modules.llm import ScriptedLLM, ToolCall

    fake = ScriptedLLM(
        [
            scripted_reply(
                text="t",
                tool_calls=(ToolCall(id="x", name="n", input={}),),
                provider_blocks=(ProviderBlock(raw=dict(THINKING)),),
                stop_reason="tool_use",
            )
        ]
    )
    response = await fake.complete(make_request())
    assert [b.type for b in response.content] == [
        "provider_block",
        "text",
        "tool_use",
    ]


async def test_the_blocks_go_back_on_the_wire_unchanged_and_first() -> None:
    wire = Wire(json_response(tool_turn()), json_response(message_body()))
    port = claude_port(wire.transport)
    first = await port.complete(make_request())
    call = first.tool_calls[0]
    await port.complete(
        make_request(
            messages=(
                Message(role="user", content="שלום"),
                Message(
                    role="assistant",
                    content=(
                        *first.provider_blocks,
                        TextBlock(text=first.text),
                        ToolUseBlock(id=call.id, name=call.name, input=call.input),
                    ),
                ),
                Message(
                    role="user",
                    content=(ToolResultBlock(tool_use_id=call.id, content="ok"),),
                ),
            )
        )
    )
    sent = json.loads(wire.requests[1].content)["messages"][1]["content"]
    assert [b["type"] for b in sent] == [
        "thinking",
        "redacted_thinking",
        "text",
        "tool_use",
    ]
    assert sent[0] == THINKING and sent[1] == REDACTED_BLOCK  # byte for byte


async def test_nothing_of_the_thinking_is_in_a_dump_a_repr_a_record_or_a_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("DEBUG")
    sink = CollectingSink()
    port = claude_port(Wire(json_response(tool_turn())).transport, sinks=[sink])
    response = await port.complete(make_request())
    everything = "\n".join(
        [
            response.model_dump_json(),
            repr(response),
            str(response.provider_blocks),
            *(r.model_dump_json() for r in sink.records),
            caplog.text,
        ]
    )
    for sentinel in (THINK, SIGNATURE, REDACTED):
        assert sentinel not in everything


def test_only_thinking_blocks_can_be_passed_through() -> None:
    ProviderBlock(raw=THINKING)
    ProviderBlock(raw=REDACTED_BLOCK)
    for other in (
        {"type": "text", "text": "x"},
        {"type": "tool_use", "id": "t", "name": "n", "input": {}},
        {"thinking": "no type"},
    ):
        with pytest.raises(ValidationError):
            ProviderBlock(raw=other)


def test_the_fake_carries_blocks_like_the_adapter() -> None:
    reply = scripted_reply("x", provider_blocks=(ProviderBlock(raw=THINKING),))
    assert reply.provider_blocks[0].raw == THINKING


def test_a_request_without_thinking_is_built_as_before() -> None:
    params = build_params(make_request(), "claude-haiku-5-5")
    assert "thinking" not in params  # the model's own default stays: on, adaptive


# --- cassettes ------------------------------------------------------------------------


async def test_a_cassette_holds_no_thinking_text_signature_or_redacted_data(
    tmp_path: Path,
) -> None:
    """Recording scrubs the three opaque fields in the request and the response, and
    replay still matches, because both sides are scrubbed the same way."""
    cassette = tmp_path / "loop.json"
    answers = [json_response(tool_turn()), json_response(message_body())]
    live = Wire(*answers)
    recorder = RecordTransport(cassette, live.transport)
    port = claude_port(recorder)
    first = await port.complete(make_request())
    call = first.tool_calls[0]
    second = make_request(
        messages=(
            Message(role="user", content="שלום"),
            Message(
                role="assistant",
                content=(
                    *first.provider_blocks,
                    ToolUseBlock(id=call.id, name=call.name, input=call.input),
                ),
            ),
            Message(
                role="user",
                content=(ToolResultBlock(tool_use_id=call.id, content="ok"),),
            ),
        )
    )
    await port.complete(second)
    stored = cassette.read_text(encoding="utf-8")
    for sentinel in (THINK, SIGNATURE, REDACTED):
        assert sentinel not in stored
    # The live API did get the real blocks.
    assert json.loads(live.requests[1].content)["messages"][1]["content"][0] == THINKING

    replay = claude_port(ReplayTransport(cassette))
    again = await replay.complete(make_request())
    assert len(again.provider_blocks) == 2
    await replay.complete(
        make_request(
            messages=(
                Message(role="user", content="שלום"),
                Message(
                    role="assistant",
                    content=(
                        *again.provider_blocks,
                        ToolUseBlock(id=call.id, name=call.name, input=call.input),
                    ),
                ),
                Message(
                    role="user",
                    content=(ToolResultBlock(tool_use_id=call.id, content="ok"),),
                ),
            )
        )
    )


def test_the_request_key_of_a_thinking_block_is_scrubbed() -> None:
    body = {
        "messages": [
            {"role": "assistant", "content": [THINKING, REDACTED_BLOCK]},
        ]
    }
    request = httpx2.Request(
        "POST", "https://configured.example/v1/messages", json=body
    )
    key = request_key(request)
    assert THINK not in json.dumps(key) and SIGNATURE not in json.dumps(key)


async def test_structured_output_still_parses_beside_thinking() -> None:
    body = message_body(
        text=None,
        content=[
            THINKING,
            {"type": "text", "text": json.dumps({"name": "דנה", "party_size": 4})},
        ],
    )
    port = claude_port(Wire(json_response(body)).transport)
    response = await port.complete(make_request(output_model=Booking))
    assert response.parsed == Booking(name="דנה", party_size=4)

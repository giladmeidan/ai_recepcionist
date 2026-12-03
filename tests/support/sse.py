"""Hand-built streamed answers (server-sent events) for the cassette harness test.

NOT recordings: they stand in for the provider so the harness can be shown to record and
replay the same requests without a key. Shaped as the streaming docs show them.
"""

import json
from typing import Any

import httpx2


def _event(name: str, data: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def streamed(
    text: str = "",
    *,
    tool: tuple[str, str, dict[str, Any]] | None = None,
    thinking: tuple[str, str] | None = None,
    input_tokens: int = 3000,
    cache_read: int = 0,
    output_tokens: int = 40,
) -> httpx2.Response:
    """A streamed Messages response: optional thinking, optional text (in pieces),
    optional tool call (id, name, input)."""
    usage = {
        "input_tokens": input_tokens,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": cache_read,
        "output_tokens": 1,
    }
    parts = [
        _event(
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": "msg_01HandBuilt",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-haiku-5-5",
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": usage,
                },
            },
        )
    ]
    blocks: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    if thinking is not None:
        blocks.append(
            (
                {"type": "thinking", "thinking": "", "signature": ""},
                [
                    {"type": "thinking_delta", "thinking": thinking[0]},
                    {"type": "signature_delta", "signature": thinking[1]},
                ],
            )
        )
    if text:
        pieces = [text[i : i + 7] for i in range(0, len(text), 7)]
        blocks.append(
            (
                {"type": "text", "text": ""},
                [{"type": "text_delta", "text": piece} for piece in pieces],
            )
        )
    if tool is not None:
        encoded = json.dumps(tool[2], ensure_ascii=False)
        half = len(encoded) // 2
        blocks.append(
            (
                {"type": "tool_use", "id": tool[0], "name": tool[1], "input": {}},
                [
                    {"type": "input_json_delta", "partial_json": encoded[:half]},
                    {"type": "input_json_delta", "partial_json": encoded[half:]},
                ],
            )
        )
    for index, (opening, deltas) in enumerate(blocks):
        parts.append(
            _event(
                "content_block_start",
                {
                    "type": "content_block_start",
                    "index": index,
                    "content_block": opening,
                },
            )
        )
        for delta in deltas:
            parts.append(
                _event(
                    "content_block_delta",
                    {"type": "content_block_delta", "index": index, "delta": delta},
                )
            )
        parts.append(
            _event("content_block_stop", {"type": "content_block_stop", "index": index})
        )
    parts.append(
        _event(
            "message_delta",
            {
                "type": "message_delta",
                "delta": {
                    "stop_reason": "tool_use" if tool is not None else "end_turn",
                    "stop_sequence": None,
                },
                "usage": {
                    "input_tokens": input_tokens,
                    "cache_creation_input_tokens": 0,
                    "cache_read_input_tokens": cache_read,
                    "output_tokens": output_tokens,
                },
            },
        )
    )
    parts.append(_event("message_stop", {"type": "message_stop"}))
    return httpx2.Response(
        200,
        content="".join(parts).encode("utf-8"),
        headers={"content-type": "text/event-stream", "request-id": "req_01HandBuilt"},
    )

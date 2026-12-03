"""Hand-built provider response bodies, shaped as the API docs show them.

These are NOT recordings. They are written by hand to drive the adapter through paths a
real call would cost money (or could not reach) to hit: errors, refusals, truncation,
parallel tool calls. The name of this file says so on purpose.
"""

import json
from typing import Any

import httpx2

MODEL = "claude-haiku-5-5"


def message_body(
    *,
    text: str | None = "שלום, איך אפשר לעזור?",
    stop_reason: str = "end_turn",
    content: list[dict[str, Any]] | None = None,
    usage: dict[str, Any] | None = None,
    stop_details: dict[str, Any] | None = None,
    model: str = MODEL,
) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = (
        content
        if content is not None
        else ([{"type": "text", "text": text}] if text is not None else [])
    )
    return {
        "id": "msg_01HandBuilt",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": blocks,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "stop_details": stop_details,
        "usage": usage or {"input_tokens": 120, "output_tokens": 30},
    }


def tool_use_block(id: str, name: str, input: dict[str, Any]) -> dict[str, Any]:
    return {"type": "tool_use", "id": id, "name": name, "input": input}


def error_body(
    kind: str, message: str = "handbuilt error", error_code: str | None = None
) -> dict[str, Any]:
    error: dict[str, Any] = {"type": kind, "message": message}
    if error_code is not None:
        error["details"] = {"error_code": error_code}
    return {"type": "error", "error": error, "request_id": "req_01HandBuilt"}


def json_response(
    body: dict[str, Any],
    status: int = 200,
    headers: dict[str, str] | None = None,
) -> httpx2.Response:
    merged = {"request-id": "req_01HandBuilt", **(headers or {})}
    return httpx2.Response(status, json=body, headers=merged)


def sse_body(
    text_chunks: list[str], *, input_tokens: int = 40, output_tokens: int = 9
) -> str:
    """A streamed Messages response (server-sent events) that says `text_chunks`."""

    def event(name: str, data: dict[str, Any]) -> str:
        return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    start = message_body(
        text=None, usage={"input_tokens": input_tokens, "output_tokens": 1}
    )
    start["stop_reason"] = None
    parts = [
        event("message_start", {"type": "message_start", "message": start}),
        event(
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        ),
    ]
    for chunk in text_chunks:
        parts.append(
            event(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": chunk},
                },
            )
        )
    parts += [
        event("content_block_stop", {"type": "content_block_stop", "index": 0}),
        event(
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": output_tokens},
            },
        ),
        event("message_stop", {"type": "message_stop"}),
    ]
    return "".join(parts)


def sse_response(body: str) -> httpx2.Response:
    return httpx2.Response(
        200,
        content=body.encode("utf-8"),
        headers={"content-type": "text/event-stream", "request-id": "req_01HandBuilt"},
    )


def handbuilt_answers() -> dict[str, httpx2.Response]:
    """Stand-in answers for the replay cases, used to make the `handbuilt` cassettes."""
    from .cases import PLAIN, STREAM, STRUCTURED, TOOL_USE

    return {
        PLAIN: json_response(
            message_body(text="אנחנו פתוחים בימים א׳ עד ה׳ בין 9:00 ל-19:00.")
        ),
        STRUCTURED: json_response(
            message_body(text='{"name": "דנה", "party_size": 4, "time": "18:30"}')
        ),
        TOOL_USE: json_response(
            message_body(
                text=None,
                stop_reason="tool_use",
                content=[
                    tool_use_block(
                        "toolu_01HandBuilt",
                        "create_booking",
                        {"time": "10:00", "people": 3},
                    )
                ],
            )
        ),
        STREAM: sse_response(sse_body(["שלו", "ם!"])),
    }


def stream_events(
    blocks: list[dict[str, Any]],
    *,
    stop_reason: str = "end_turn",
    input_tokens: int = 40,
    output_tokens: int = 9,
    then: list[tuple[str, dict[str, Any]]] | None = None,
) -> str:
    """A streamed Messages response, shaped as the streaming docs show it. Each block is
    one of `{"text": [pieces]}`, `{"thinking": text, "signature": text}`,
    `{"redacted": data}` and `{"tool": id, "name": name, "input": {..}}`. `then` are
    events sent instead of the closing ones (an `error` event, say)."""

    def event(name: str, data: dict[str, Any]) -> str:
        return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

    start = message_body(
        text=None, usage={"input_tokens": input_tokens, "output_tokens": 1}
    )
    start["stop_reason"] = None
    parts = [event("message_start", {"type": "message_start", "message": start})]
    for index, block in enumerate(blocks):
        if "text" in block:
            opening: dict[str, Any] = {"type": "text", "text": ""}
            deltas = [{"type": "text_delta", "text": piece} for piece in block["text"]]
        elif "thinking" in block:
            opening = {"type": "thinking", "thinking": "", "signature": ""}
            deltas = [
                {"type": "thinking_delta", "thinking": block["thinking"]},
                {"type": "signature_delta", "signature": block["signature"]},
            ]
        elif "redacted" in block:
            opening = {"type": "redacted_thinking", "data": block["redacted"]}
            deltas = []
        else:
            opening = {
                "type": "tool_use",
                "id": block["tool"],
                "name": block["name"],
                "input": {},
            }
            encoded = json.dumps(block["input"], ensure_ascii=False)
            middle = len(encoded) // 2
            deltas = [
                {"type": "input_json_delta", "partial_json": encoded[:middle]},
                {"type": "input_json_delta", "partial_json": encoded[middle:]},
            ]
        parts.append(
            event(
                "content_block_start",
                {
                    "type": "content_block_start",
                    "index": index,
                    "content_block": opening,
                },
            )
        )
        parts.append(event("ping", {"type": "ping"}))
        for delta in deltas:
            parts.append(
                event(
                    "content_block_delta",
                    {"type": "content_block_delta", "index": index, "delta": delta},
                )
            )
        parts.append(
            event("content_block_stop", {"type": "content_block_stop", "index": index})
        )
    if then is not None:
        parts += [event(name, data) for name, data in then]
        return "".join(parts)
    parts += [
        event(
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                "usage": {"output_tokens": output_tokens},
            },
        ),
        event("message_stop", {"type": "message_stop"}),
    ]
    return "".join(parts)


class BrokenBody(httpx2.AsyncByteStream):
    """A response body that sends `sent` and then loses the connection."""

    def __init__(self, sent: str) -> None:
        self._sent = sent

    async def __aiter__(self) -> Any:
        yield self._sent.encode("utf-8")
        raise httpx2.ReadError("connection lost")


def broken_response(sent: str) -> httpx2.Response:
    return httpx2.Response(
        200,
        headers={"content-type": "text/event-stream", "request-id": "req_01HandBuilt"},
        stream=BrokenBody(sent),
    )

"""`stream()` on the port (T105 step 3, criterion 9): text grows in steps and ends equal
to the answer; one reservation and one record for success, failure, cancel and an error
in `on_text`; a streamed tool call; an error event in mid-stream (it has status 200, so
it is mapped by its type); a streamed 4xx and 5xx.

The provider side is hand-built (`handbuilt.stream_events`, shaped as the streaming docs
show it): not a recording. The one recorded stream (`stream_probe.json`) is replayed
through `stream()` in `test_llm_replay.py`. No network and no key.
"""

import asyncio
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from aibos_api.modules.llm import (
    AuthenticationFailed,
    Broken,
    CollectingSink,
    InvalidOutput,
    ModelRefused,
    OutputTruncated,
    ProviderOverloaded,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
    RequestRejected,
    ScriptedLLM,
    scripted_reply,
)
from aibos_api.modules.llm.budget import request_reservation_usd
from aibos_api.modules.llm.recording import RecordTransport, ReplayTransport

from .handbuilt import (
    broken_response,
    error_body,
    json_response,
    sse_response,
    stream_events,
)
from .support import Booking, make_request
from .wire import Wire, claude_port

pytestmark = pytest.mark.anyio

MODEL = "claude-haiku-5-5"
PIECES = ["שלום", " וברכה", " לך", "!"]


class Collector:
    def __init__(self) -> None:
        self.pieces: list[str] = []

    async def __call__(self, piece: str) -> None:
        self.pieces.append(piece)


def reserved_for(max_tokens: int = 200) -> Decimal:
    """What `make_request()` reserves: its output and the bound on its input."""
    return request_reservation_usd(MODEL, make_request(max_tokens=max_tokens))


def one_text(pieces: list[str] = PIECES) -> httpx2.Response:
    return sse_response(stream_events([{"text": pieces}]))


# --- success: text grows, then equals the answer
# ---------------------------------------


async def test_text_arrives_in_pieces_and_the_answer_is_their_sum() -> None:
    wire, sink = Wire(one_text()), CollectingSink()
    port = claude_port(wire.transport, sinks=[sink])
    got = Collector()
    response = await port.stream(make_request(), got)
    assert got.pieces == PIECES  # more than one step
    assert response.text == "".join(PIECES) == "".join(got.pieces)
    assert response.stop_reason == "end_turn" and response.usage.output_tokens == 9
    # The request asks for a stream, and nothing else about it changed.
    sent = json.loads(wire.requests[0].content)
    assert sent["stream"] is True and sent["model"] == MODEL
    # One reservation settled to the real cost, one record.
    (record,) = sink.records
    assert record.outcome == "ok" and record.cost_usd == response.cost_usd > 0
    assert port.budget.spent == record.cost_usd and port.budget.reserved == 0
    assert record.provider_request_id == "req_01HandBuilt"
    assert response.request_id == "req_01HandBuilt"


async def test_the_port_says_it_streams() -> None:
    assert claude_port(Wire().transport).capabilities.streaming is True
    assert ScriptedLLM().capabilities.streaming is True


async def test_a_structured_answer_is_validated_like_a_complete_one() -> None:
    text = '{"name": "דנה", "party_size": 4}'
    wire = Wire(one_text([text[:10], text[10:]]))
    got = Collector()
    response = await claude_port(wire.transport).stream(
        make_request(output_model=Booking), got
    )
    assert isinstance(response.parsed, Booking) and response.parsed.party_size == 4
    assert "".join(got.pieces) == text


async def test_an_invalid_structured_answer_is_an_error_but_still_costs() -> None:
    sink = CollectingSink()
    port = claude_port(Wire(one_text(["not json"])).transport, sinks=[sink])
    with pytest.raises(InvalidOutput):
        await port.stream(make_request(output_model=Booking), Collector())
    (record,) = sink.records
    assert record.outcome == "invalid_output" and record.cost_usd > 0
    assert port.budget.spent == record.cost_usd and port.budget.reserved == 0


@pytest.mark.parametrize(
    ("stop", "error", "outcome"),
    [
        ("refusal", ModelRefused, "refused"),
        ("max_tokens", OutputTruncated, "truncated"),
    ],
)
async def test_a_refusal_and_a_cut_off_stream_are_typed_errors(
    stop: str, error: type[Exception], outcome: str
) -> None:
    sink = CollectingSink()
    answer = sse_response(stream_events([{"text": ["חלק"]}], stop_reason=stop))
    port = claude_port(Wire(answer).transport, sinks=[sink])
    with pytest.raises(error):
        await port.stream(make_request(), Collector())
    assert [r.outcome for r in sink.records] == [outcome]
    assert port.budget.reserved == 0


# --- thinking and tools
# -----------------------------------------------------------------

THINK = "THINK-SENTINEL-DO-NOT-LEAK"
SIGNATURE = "SIGNATURE-SENTINEL-DO-NOT-LEAK"


async def test_thinking_is_kept_opaque_and_never_handed_to_on_text() -> None:
    blocks: list[dict[str, Any]] = [
        {"thinking": THINK, "signature": SIGNATURE},
        {"redacted": "REDACTED-SENTINEL"},
        {"text": ["שלום"]},
    ]
    port = claude_port(Wire(sse_response(stream_events(blocks))).transport)
    got = Collector()
    response = await port.stream(make_request(), got)
    assert got.pieces == ["שלום"] and response.text == "שלום"
    assert [b.raw["type"] for b in response.provider_blocks] == [
        "thinking",
        "redacted_thinking",
    ]
    assert response.provider_blocks[0].raw["signature"] == SIGNATURE  # byte for byte
    assert THINK not in repr(response) and SIGNATURE not in repr(response)


async def test_a_streamed_tool_call_is_whole_and_text_after_it_is_not_sent() -> None:
    blocks: list[dict[str, Any]] = [
        {"text": ["רגע, ", "אני רושמת"]},
        {"tool": "toolu_1", "name": "take_message", "input": {"name": "דנה"}},
        {"text": ["טקסט אחרי הכלי"]},
    ]
    answer = sse_response(stream_events(blocks, stop_reason="tool_use"))
    got = Collector()
    response = await claude_port(Wire(answer).transport).stream(make_request(), got)
    assert got.pieces == ["רגע, ", "אני רושמת"]  # nothing after the first tool call
    assert response.stop_reason == "tool_use"
    (call,) = response.tool_calls
    assert (call.id, call.name, call.input) == (
        "toolu_1",
        "take_message",
        {"name": "דנה"},
    )
    assert response.text.endswith("טקסט אחרי הכלי")  # the response is still whole


# --- failures: one settlement, one record
# -----------------------------------------------


@pytest.mark.parametrize(
    ("status", "error", "outcome"),
    [
        (529, ProviderOverloaded, "overloaded"),
        (429, RateLimited, "rate_limited"),
        (500, ProviderUnavailable, "unavailable"),
        (401, AuthenticationFailed, "auth_error"),
        (400, RequestRejected, "rejected"),
        (413, RequestRejected, "rejected"),
    ],
)
async def test_a_refusal_before_the_answer_began_costs_nothing(
    status: int, error: type[Exception], outcome: str
) -> None:
    kind = {429: "rate_limit_error", 529: "overloaded_error"}.get(status, "api_error")
    refused = json_response(error_body(kind), status)
    sink, got = CollectingSink(), Collector()
    port = claude_port(Wire(refused).transport, sinks=[sink])
    with pytest.raises(error):
        await port.stream(make_request(), got)
    assert got.pieces == []
    (record,) = sink.records
    assert record.outcome == outcome and record.cost_usd == 0
    assert port.budget.spent == 0 and port.budget.reserved == 0


@pytest.mark.parametrize(
    ("kind", "error", "outcome"),
    [
        ("overloaded_error", ProviderOverloaded, "overloaded"),
        ("rate_limit_error", RateLimited, "rate_limited"),
        ("api_error", ProviderUnavailable, "unavailable"),
        ("timeout_error", ProviderTimeout, "timeout"),
        ("authentication_error", AuthenticationFailed, "auth_error"),
        ("something_new_error", ProviderUnavailable, "unavailable"),
    ],
)
async def test_an_error_event_in_mid_stream_is_mapped_by_its_type_and_spent_in_full(
    kind: str, error: type[Exception], outcome: str
) -> None:
    """The event comes with HTTP status 200: `_from_status` would file it as
    `RequestRejected`. It is a failure after the answer began, so the whole reservation
    counts (what was generated before is unknown)."""
    body = stream_events(
        [{"text": ["חלק ראשון"]}],
        then=[
            ("error", {"type": "error", "error": {"type": kind, "message": "SECRET"}})
        ],
    )
    sink, got = CollectingSink(), Collector()
    port = claude_port(Wire(sse_response(body)).transport, sinks=[sink])
    with pytest.raises(error) as raised:
        await port.stream(make_request(), got)
    assert got.pieces == ["חלק ראשון"]
    assert "SECRET" not in str(raised.value)  # the body is never copied
    (record,) = sink.records
    assert record.outcome == outcome
    assert record.cost_usd == reserved_for() == port.budget.spent
    assert port.budget.reserved == 0


async def test_a_connection_lost_mid_stream_is_unavailable_and_spent_in_full() -> None:
    sent = stream_events([{"text": ["חלק"]}], then=[])
    sink = CollectingSink()
    port = claude_port(Wire(broken_response(sent)).transport, sinks=[sink])
    with pytest.raises(ProviderUnavailable):
        await port.stream(make_request(), Collector())
    (record,) = sink.records
    assert record.outcome == "unavailable" and record.cost_usd == reserved_for()
    assert port.budget.spent == reserved_for() and port.budget.reserved == 0


async def test_cancelling_a_stream_settles_in_full_with_one_record() -> None:
    started, never = asyncio.Event(), asyncio.Event()

    async def stuck(piece: str) -> None:
        started.set()
        await never.wait()

    sink = CollectingSink()
    port = claude_port(Wire(one_text()).transport, sinks=[sink])
    task = asyncio.ensure_future(port.stream(make_request(), stuck))
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    (record,) = sink.records
    assert record.outcome == "cancelled" and record.cost_usd == reserved_for()
    assert port.budget.spent == reserved_for() and port.budget.reserved == 0


async def test_an_error_in_on_text_is_raised_with_one_settlement_and_one_record() -> (
    None
):
    class Boom(Exception):
        pass

    async def explode(piece: str) -> None:
        raise Boom

    sink = CollectingSink()
    port = claude_port(Wire(one_text()).transport, sinks=[sink])
    with pytest.raises(Boom):
        await port.stream(make_request(), explode)
    (record,) = sink.records
    assert record.outcome == "internal_error" and record.cost_usd == reserved_for()
    assert port.budget.spent == reserved_for() and port.budget.reserved == 0


# --- the fake and the whole-answer fallback
# ---------------------------------------------


async def test_the_fake_streams_pieces_and_ends_equal_to_the_answer() -> None:
    text = "תספורת אישה עולה 120 שקלים."
    fake = ScriptedLLM([scripted_reply(text)])
    got = Collector()
    response = await fake.stream(make_request(), got)
    assert len(got.pieces) > 1 and "".join(got.pieces) == response.text == text
    fake.add(scripted_reply("אבג", chunks=("א", "בג")))
    got = Collector()
    await fake.stream(make_request(), got)
    assert got.pieces == ["א", "בג"]
    with pytest.raises(ValueError, match="add up"):
        scripted_reply("אבג", chunks=("א", "ב"))


async def test_the_fake_can_break_after_some_text_and_settles_in_full() -> None:
    sink = CollectingSink()
    fake = ScriptedLLM(
        [Broken("חלק מהתשובה", ProviderUnavailable("dropped"))], sinks=[sink]
    )
    got = Collector()
    with pytest.raises(ProviderUnavailable):
        await fake.stream(make_request(), got)
    assert "".join(got.pieces) == "חלק מהתשובה"
    (record,) = sink.records
    assert record.cost_usd == reserved_for() == fake.budget.spent
    # An error the provider raises before it begins costs nothing.
    fake.add(RateLimited("slow down"))
    with pytest.raises(RateLimited):
        await fake.stream(make_request(), Collector())
    assert fake.budget.spent == reserved_for()


async def test_a_backend_that_cannot_stream_answers_whole_and_hands_the_text_once() -> (
    None
):
    from aibos_api.modules.llm import Budget, Capabilities, Usage
    from aibos_api.modules.llm.runner import CallRunner, Reply

    class Whole:
        provider = "whole"
        capabilities = Capabilities(
            structured_output=True, tools=True, cache_hints=True, streaming=False
        )

        async def send(self, request: Any, model: str) -> Reply:
            return Reply(text="כולה", usage=Usage(input_tokens=1, output_tokens=1))

    runner = CallRunner(
        Whole(), default_model=MODEL, budget=Budget(Decimal(1)), sinks=()
    )
    got = Collector()
    response = await runner.stream(make_request(), got)
    assert got.pieces == ["כולה"] == [response.text]


# --- recording: no thinking is stored, and a replay still matches
# -----------------------


async def test_a_recorded_tool_loop_stores_no_thinking_and_replays_to_the_same_requests(
    tmp_path: Path,
) -> None:
    """Two streamed calls: the second carries the first one's thinking back. The
    cassette holds neither, and a replay (which only has the scrubbed words) still
    builds the second request the recording matched."""
    from aibos_api.modules.llm import Message, ToolResultBlock, ToolUseBlock

    first_answer = sse_response(
        stream_events(
            [
                {"thinking": THINK, "signature": SIGNATURE},
                {"tool": "toolu_1", "name": "take_message", "input": {"name": "דנה"}},
            ],
            stop_reason="tool_use",
        )
    )
    answers = [first_answer, one_text()]
    target = tmp_path / "loop.json"
    port = claude_port(
        RecordTransport(target, httpx2.MockTransport(lambda request: answers.pop(0)))
    )

    def second(blocks: tuple[Any, ...]) -> Any:
        return make_request(
            messages=(
                Message(role="user", content="שלום"),
                Message(
                    role="assistant",
                    content=(
                        *blocks,
                        ToolUseBlock(
                            id="toolu_1", name="take_message", input={"name": "דנה"}
                        ),
                    ),
                ),
                Message(
                    role="user",
                    content=(ToolResultBlock(tool_use_id="toolu_1", content="{}"),),
                ),
            )
        )

    recorded = await port.stream(make_request(), Collector())
    await port.stream(second(recorded.provider_blocks), Collector())
    stored = target.read_text(encoding="utf-8")
    assert THINK not in stored and SIGNATURE not in stored and "scrubbed" in stored
    assert "דנה" in stored and "\\u05" not in stored  # Hebrew stored literally

    replay = ReplayTransport(target)
    again = claude_port(replay)
    replayed = await again.stream(make_request(), Collector())
    assert replayed.tool_calls == recorded.tool_calls
    await again.stream(second(replayed.provider_blocks), Collector())  # no miss
    assert replay.requests_seen == 2


async def test_a_stream_without_thinking_is_stored_byte_for_byte(
    tmp_path: Path,
) -> None:
    from aibos_api.modules.llm.recording import scrub_event_stream

    body = stream_events([{"text": PIECES}])
    assert scrub_event_stream(body) == body

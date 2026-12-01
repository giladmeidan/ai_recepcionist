"""Replay: recorded provider responses through the real adapter (`make llm-replay`).

Each cassette is replayed through the real Claude adapter, so request building, response
parsing, cost and the call record are exercised, with no key and no network (the
autouse guard in `conftest.py` fails any test that opens an outside socket).

`test_record_cassettes` is the one opt-in recording session (`LLM_RECORD=1`): the only
place a test makes a real call. It is skipped everywhere else, `make verify` and CI
included.
"""

import json
import os
from decimal import Decimal
from pathlib import Path

import anthropic
import httpx2
import pytest
from aibos_api.core.logs import configure_logging
from aibos_api.modules.llm import (
    Budget,
    LogCallSink,
    Message,
    RecordingMissing,
    Usage,
    build_claude_port,
    cost_usd,
    load_llm_settings,
)
from aibos_api.modules.llm.recording import RecordTransport, ReplayTransport, short_hash
from aibos_api.modules.llm.runner import CallRunner

from .cases import (
    CASSETTE_NAMES,
    CHECKS,
    HEBREW,
    PLAIN,
    REQUESTS,
    STREAM,
    STREAM_MAX_TOKENS,
    STREAM_PROMPT,
)
from .handbuilt import handbuilt_answers
from .support import CASSETTES, TEST_BASE_URL, TEST_KEY, ListSink, make_request
from .wire import claude_port

pytestmark = pytest.mark.anyio

RECORD = os.environ.get("LLM_RECORD") == "1"
MODEL = "claude-haiku-5-5"


def cassette(name: str) -> Path:
    return CASSETTES / f"{name}.json"


async def stream_probe(
    transport: httpx2.AsyncBaseTransport,
    api_key: str = TEST_KEY,
    base_url: str = TEST_BASE_URL,
) -> tuple[str, anthropic.types.Message]:
    """The streamed case, through the SDK's own stream helper (the port has none)."""
    client = anthropic.AsyncAnthropic(
        api_key=api_key,
        base_url=base_url,
        max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=transport),
    )
    async with client.messages.stream(
        model=MODEL,
        max_tokens=STREAM_MAX_TOKENS,
        messages=[{"role": "user", "content": STREAM_PROMPT}],
    ) as stream:
        chunks = [text async for text in stream.text_stream]
        final = await stream.get_final_message()
    return "".join(chunks), final


# --- the cassettes exist and are not vacuous -----------------------------------------


def test_every_replay_case_has_a_cassette_with_entries() -> None:
    for name in CASSETTE_NAMES:
        document = json.loads(cassette(name).read_text(encoding="utf-8"))
        assert document["version"] == 1 and document["entries"], name
    extra = {p.stem for p in CASSETTES.glob("*.json")} - set(CASSETTE_NAMES)
    assert extra == set(), "a cassette no test replays is stale"


# --- AC 16: each cassette replays through the real adapter ---------------------------


@pytest.mark.parametrize("name", [n for n in CASSETTE_NAMES if n != STREAM])
async def test_replay_case_through_the_real_adapter(name: str) -> None:
    transport = ReplayTransport(cassette(name))
    sink = ListSink()
    port = claude_port(transport, sinks=[sink])
    response = await port.complete(REQUESTS[name])
    CHECKS[name](response)
    assert transport.requests_seen == 1
    (record,) = sink.records
    assert record.outcome == "ok" and record.provider == "anthropic"
    assert record.requested_model == MODEL and record.reported_model is not None
    assert record.cost_usd == cost_usd(MODEL, response.usage) > 0
    assert record.provider_request_id and record.provider_request_id.startswith("req_")
    assert port.budget.spent == record.cost_usd


async def test_replay_streamed_probe_reaches_the_same_final_text() -> None:
    transport = ReplayTransport(cassette(STREAM))
    text, final = await stream_probe(transport)
    final_text = "".join(b.text for b in final.content if b.type == "text")
    assert text == final_text and text
    assert HEBREW.search(text)
    assert final.stop_reason == "end_turn"
    assert final.usage.output_tokens > 0


async def test_replay_makes_no_request_without_a_key_in_the_environment() -> None:
    assert "ANTHROPIC_API_KEY" not in os.environ
    assert "ANTHROPIC_BASE_URL" not in os.environ
    assert "LLM_RECORD" not in os.environ or RECORD
    port = claude_port(ReplayTransport(cassette(PLAIN)))
    await port.complete(REQUESTS[PLAIN])


# --- a request nobody recorded -------------------------------------------------------


async def test_a_changed_request_is_recording_missing_and_names_the_cassette() -> None:
    sink = ListSink()
    port = claude_port(ReplayTransport(cassette(PLAIN)), sinks=[sink])
    changed = REQUESTS[PLAIN].model_copy(
        update={"messages": (Message(role="user", content="SECRET-QUESTION-TEXT"),)}
    )
    with pytest.raises(RecordingMissing) as raised:
        await port.complete(changed)
    text = str(raised.value)
    assert "plain_hebrew.json" in text and "POST /v1/messages" in text
    assert "SECRET-QUESTION-TEXT" not in text  # never the body
    assert [r.outcome for r in sink.records] == ["recording_missing"]
    assert port.budget.spent == 0


async def test_a_missing_cassette_file_is_recording_missing(tmp_path: Path) -> None:
    port = claude_port(ReplayTransport(tmp_path / "moved_away.json"))
    with pytest.raises(RecordingMissing, match="moved_away.json"):
        await port.complete(REQUESTS[PLAIN])


async def test_a_second_identical_request_needs_a_second_recording() -> None:
    port = claude_port(ReplayTransport(cassette(PLAIN)))
    await port.complete(REQUESTS[PLAIN])
    with pytest.raises(RecordingMissing):
        await port.complete(REQUESTS[PLAIN])


async def test_the_missing_recording_hash_is_stable_for_the_same_request() -> None:
    hashes = set()
    for _ in range(2):
        port = claude_port(ReplayTransport(cassette(PLAIN)))
        with pytest.raises(RecordingMissing) as raised:
            await port.complete(make_request(purpose="other"))
        hashes.add(str(raised.value).rsplit("key ", 1)[1])
    assert len(hashes) == 1 and len(next(iter(hashes)).rstrip(")")) == 8


# --- AC 13: recording writes no header and no key ------------------------------------


async def test_record_transport_stores_no_request_header_and_no_key(
    tmp_path: Path,
) -> None:
    answers = handbuilt_answers()
    inner = httpx2.MockTransport(lambda request: answers[PLAIN])
    target = tmp_path / "rec.json"
    sink_key = "sk-ant-RECORDING-SENTINEL-KEY"
    port = claude_port(RecordTransport(target, inner), key=sink_key)
    await port.complete(REQUESTS[PLAIN])

    text = target.read_text(encoding="utf-8")
    assert sink_key not in text and "RECORDING-SENTINEL" not in text
    document = json.loads(text)
    (entry,) = document["entries"]
    assert set(entry["request"]) == {"method", "path", "body"}
    assert set(entry["response"]["headers"]) <= {"content-type", "request-id"}
    assert "authorization" not in text.lower() and "x-api-key" not in text.lower()
    assert document["source"] == "recorded"
    # Hebrew is stored literally, not as \uXXXX escapes
    assert "אנחנו פתוחים" in text and "\\u05" not in text
    # and what was recorded replays
    replayed = await claude_port(ReplayTransport(target)).complete(REQUESTS[PLAIN])
    assert replayed.text == "אנחנו פתוחים בימים א׳ עד ה׳ בין 9:00 ל-19:00."


async def test_an_error_status_is_recorded_and_replays_as_the_same_typed_error(
    tmp_path: Path,
) -> None:
    from aibos_api.modules.llm import RateLimited

    from .handbuilt import error_body, json_response

    limited = json_response(
        error_body("rate_limit_error"), 429, headers={"retry-after": "3"}
    )
    target = tmp_path / "limited.json"
    inner = httpx2.MockTransport(lambda request: limited)
    with pytest.raises(RateLimited):
        await claude_port(RecordTransport(target, inner)).complete(REQUESTS[PLAIN])
    document = json.loads(target.read_text(encoding="utf-8"))
    assert document["entries"][0]["response"]["status"] == 429
    with pytest.raises(RateLimited) as replayed:
        await claude_port(ReplayTransport(target)).complete(REQUESTS[PLAIN])
    assert replayed.value.status_code == 429


def test_cassette_key_ignores_json_key_order(tmp_path: Path) -> None:
    from aibos_api.modules.llm.recording import request_key

    first = httpx2.Request("POST", "https://x/v1/messages", content=b'{"a":1,"b":2}')
    second = httpx2.Request("POST", "https://x/v1/messages", content=b'{"b":2, "a":1}')
    assert short_hash(request_key(first)) == short_hash(request_key(second))


# --- the one real-call session (opt-in) ----------------------------------------------


@pytest.mark.skipif(not RECORD, reason="opt-in: LLM_RECORD=1 makes real Claude calls")
async def test_record_cassettes() -> None:
    """Records every cassette once: real calls, Haiku only, under the run budget."""
    configure_logging("INFO")
    settings = load_llm_settings()  # the root .env: the key and LLM_RUN_BUDGET_USD
    assert settings.anthropic_api_key is not None
    assert settings.llm_default_model == MODEL, "recording uses Haiku only"
    budget = Budget(settings.llm_run_budget_usd)
    calls = 0

    for name, request in REQUESTS.items():
        transport = RecordTransport(cassette(name), httpx2.AsyncHTTPTransport())
        port: CallRunner = build_claude_port(
            settings,
            transport=transport,
            budget=budget,
            max_retries=0,
            sinks=[LogCallSink()],
        )
        CHECKS[name](await port.complete(request))
        calls += transport.requests_seen

    # The streamed probe bypasses the port (it has no stream), so settle its cost here.
    transport = RecordTransport(cassette(STREAM), httpx2.AsyncHTTPTransport())
    reservation = budget.reserve(
        Decimal(STREAM_MAX_TOKENS) * Decimal("2.5") / 1_000_000
    )
    text, final = await stream_probe(
        transport,
        settings.anthropic_api_key.get_secret_value(),
        "https://api.anthropic.com",
    )
    usage = Usage(
        input_tokens=final.usage.input_tokens,
        output_tokens=final.usage.output_tokens,
        cache_read_tokens=final.usage.cache_read_input_tokens or 0,
        cache_creation_tokens=final.usage.cache_creation_input_tokens or 0,
    )
    budget.settle(reservation, cost_usd(MODEL, usage))
    assert text and HEBREW.search(text)
    calls += transport.requests_seen

    print(f"RECORDING SESSION: {calls} real calls, total cost ${budget.spent}")
    assert calls == len(CASSETTE_NAMES)
    assert budget.spent < Decimal("0.10")

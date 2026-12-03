"""Replay: recorded provider responses through the real adapter (`make llm-replay`).

Each cassette is replayed through the real Claude adapter, so request building, response
parsing, cost and the call record are exercised, with no key and no network (the
autouse guard in `conftest.py` fails any test that opens an outside socket).

`test_record_cassettes` is the one opt-in recording session (`LLM_RECORD=1`): the only
place a test makes a real call. It is skipped everywhere else, `make verify` and CI
included.
"""

import contextlib
import json
import os
import re
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path

import anthropic
import httpx2
import pytest
from aibos_api.core.logs import configure_logging
from aibos_api.modules.llm import (
    Budget,
    CollectingSink,
    LLMCallRecord,
    LLMSettings,
    LogCallSink,
    Message,
    RateLimited,
    RecordingMissing,
    Usage,
    build_claude_port,
    cost_usd,
    load_llm_settings,
)
from aibos_api.modules.llm.budget import reservation_usd
from aibos_api.modules.llm.recording import (
    ALLOWED_RESPONSE_HEADERS,
    RecordTransport,
    ReplayTransport,
    short_hash,
)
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
from .support import CASSETTES, TEST_BASE_URL, TEST_KEY, make_request
from .wire import claude_port

pytestmark = pytest.mark.anyio

MODEL = "claude-haiku-5-5"


def cassette(name: str) -> Path:
    return CASSETTES / f"{name}.json"


async def stream_probe(
    transport: httpx2.AsyncBaseTransport,
    api_key: str = TEST_KEY,
    base_url: str = TEST_BASE_URL,
) -> tuple[str, anthropic.types.Message, str | None]:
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
        request_id = stream.response.headers.get("request-id")
    return "".join(chunks), final, request_id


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
    sink = CollectingSink()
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
    text, final, _ = await stream_probe(transport)
    final_text = "".join(b.text for b in final.content if b.type == "text")
    assert text == final_text and text
    assert HEBREW.search(text)
    assert final.stop_reason == "end_turn"
    assert final.usage.output_tokens > 0


async def test_replay_the_recorded_stream_through_the_ports_own_stream() -> None:
    """T105 step 3: the same recording, now through `LLMPort.stream` (the request the
    port builds equals the one the SDK helper made), so text arrives in pieces, ends
    equal to the answer, and the call is accounted like any other."""
    transport = ReplayTransport(cassette(STREAM))
    sink = CollectingSink()
    port = claude_port(transport, sinks=[sink])
    pieces: list[str] = []

    async def on_text(piece: str) -> None:
        pieces.append(piece)

    request = make_request(
        max_tokens=STREAM_MAX_TOKENS,
        messages=(Message(role="user", content=STREAM_PROMPT),),
        purpose="replay-stream",
        prompt_version="replay-v1",
    )
    response = await port.stream(request, on_text)
    assert len(pieces) > 1 and "".join(pieces) == response.text
    assert HEBREW.search(response.text) and response.stop_reason == "end_turn"
    (record,) = sink.records
    assert (
        record.outcome == "ok"
        and record.cost_usd == cost_usd(MODEL, response.usage) > 0
    )
    assert record.provider_request_id and record.provider_request_id.startswith("req_")
    assert port.budget.spent == record.cost_usd and port.budget.reserved == 0


def test_the_stages_strip_the_variables_themselves() -> None:
    """The conftest clears them for every test, so a test cannot see whether a stage
    does; read the make targets instead (and that settings see no key here)."""
    rows = (CASSETTES.parents[4] / "Makefile").read_text(encoding="utf-8").splitlines()

    replay = rows[
        next(i for i, r in enumerate(rows) if r.startswith("llm-replay:")) + 1
    ]
    for name in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_BASE_URL",
        "ANTHROPIC_LOG",
        "LLM_RECORD",
    ):
        assert f"-u {name}" in replay
    # `make test` runs every pytest path, the recording test among them: it must not
    # be able to record whatever the shell holds.
    test_stage = rows[next(i for i, r in enumerate(rows) if r.startswith("test:")) + 2]
    assert "env -u LLM_RECORD" in test_stage and "pytest" in test_stage
    assert LLMSettings().anthropic_api_key is None


# --- a request nobody recorded -------------------------------------------------------


async def test_a_changed_request_is_recording_missing_and_names_the_cassette() -> None:
    sink = CollectingSink()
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
        hashes.add(re.search(r"\(key ([0-9a-f]{8})", str(raised.value)).group(1))  # type: ignore[union-attr]
    assert len(hashes) == 1 and len(next(iter(hashes)).rstrip(")")) == 8


# --- AC 13: recording writes no header and no key ------------------------------------


async def test_record_transport_stores_no_request_header_and_no_key(
    tmp_path: Path,
) -> None:
    answers = handbuilt_answers()
    seen: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return answers[PLAIN]

    target = tmp_path / "rec.json"
    sink_key = "sk-ant-RECORDING-SENTINEL-KEY"
    port = claude_port(
        RecordTransport(target, httpx2.MockTransport(answer)), key=sink_key
    )
    await port.complete(REQUESTS[PLAIN])
    # The control: the key really was on the wire, so its absence below means something.
    assert seen[0].headers["authorization"] == f"Bearer {sink_key}"

    text = target.read_text(encoding="utf-8")
    assert sink_key not in text and "RECORDING-SENTINEL" not in text
    document = json.loads(text)
    (entry,) = document["entries"]
    assert set(entry["request"]) == {"method", "path", "body"}
    assert set(entry["response"]["headers"]) <= set(ALLOWED_RESPONSE_HEADERS)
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
    assert replayed.value.retry_after_seconds == 3.0  # as live (E5)


def test_cassette_key_ignores_json_key_order(tmp_path: Path) -> None:
    from aibos_api.modules.llm.recording import request_key

    first = httpx2.Request("POST", "https://x/v1/messages", content=b'{"a":1,"b":2}')
    second = httpx2.Request("POST", "https://x/v1/messages", content=b'{"b":2, "a":1}')
    assert short_hash(request_key(first)) == short_hash(request_key(second))


# --- the one real-call session (opt-in) ----------------------------------------------


def settle_stream_probe(
    budget: Budget,
    final: anthropic.types.Message,
    request_id: str | None,
    started: float,
) -> LLMCallRecord:
    """The streamed probe bypasses the port (it has no stream), so do by hand what the
    port does: reserve at the model's own rate, settle to the real cost, and write the
    same record and `llm call` line."""
    reservation = budget.reserve(reservation_usd(MODEL, STREAM_MAX_TOKENS))
    usage = Usage(
        input_tokens=final.usage.input_tokens,
        output_tokens=final.usage.output_tokens,
        cache_read_tokens=final.usage.cache_read_input_tokens or 0,
        cache_creation_tokens=final.usage.cache_creation_input_tokens or 0,
    )
    cost = cost_usd(MODEL, usage)
    budget.settle(reservation, cost)
    record = LLMCallRecord(
        provider="anthropic",
        requested_model=MODEL,
        reported_model=str(final.model),
        prompt_version="replay-v1",
        purpose="replay-stream",
        business_id=None,
        conversation_id=None,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cache_creation_tokens=usage.cache_creation_tokens,
        cost_usd=cost,
        latency_ms=round((time.perf_counter() - started) * 1000),
        outcome="ok",
        stop_reason=final.stop_reason,
        provider_request_id=request_id,
    )
    LogCallSink.log(record, persisted=False)
    return record


async def test_the_streamed_probe_is_accounted_like_a_port_call(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("INFO")
    _, final, request_id = await stream_probe(ReplayTransport(cassette(STREAM)))
    budget = Budget(Decimal(1))
    record = settle_stream_probe(budget, final, request_id, time.perf_counter())
    assert (
        record.cost_usd
        == cost_usd(
            MODEL,
            Usage(
                input_tokens=final.usage.input_tokens,
                output_tokens=final.usage.output_tokens,
            ),
        )
        > 0
    )
    assert budget.spent == record.cost_usd and budget.reserved == 0
    (line,) = [x for x in logged() if x["message"] == "llm call"]
    assert line["purpose"] == "replay-stream" and line["outcome"] == "ok"
    assert str(line["provider_request_id"]).startswith("req_")


async def test_replay_never_lets_the_sdk_retry_a_recorded_error(tmp_path: Path) -> None:
    """E1: the module forces no retries on a replay or record transport, so a recorded
    429 uses exactly one entry, and a missing recording is one lookup, not three."""
    from .handbuilt import error_body, json_response

    target = tmp_path / "two.json"
    answers = iter(
        [json_response(error_body("rate_limit_error"), 429), handbuilt_answers()[PLAIN]]
    )
    recorder = RecordTransport(target, httpx2.MockTransport(lambda r: next(answers)))
    for _ in range(2):  # two recordings of the same request: a 429, then an answer
        recording = claude_port(recorder, max_retries=0)
        with contextlib.suppress(RateLimited):
            await recording.complete(REQUESTS[PLAIN])
    settings = LLMSettings(anthropic_api_key=TEST_KEY)  # type: ignore[arg-type]
    replay = ReplayTransport(target)
    port = build_claude_port(settings, transport=replay)  # the default 2 retries asked
    with pytest.raises(RateLimited):
        await port.complete(REQUESTS[PLAIN])
    assert replay.requests_seen == 1  # not 3, and the 200 entry is still unused
    assert (await port.complete(REQUESTS[PLAIN])).text  # it is the next call's

    missing = ReplayTransport(cassette(PLAIN))
    port = build_claude_port(settings, transport=missing)
    with pytest.raises(RecordingMissing):
        await port.complete(make_request())
    assert missing.requests_seen == 1


async def test_the_miss_message_names_the_fields_that_differ_never_their_values() -> (
    None
):
    changed = REQUESTS[PLAIN].model_copy(
        update={
            "messages": (Message(role="user", content="SECRET-QUESTION-TEXT"),),
            "max_tokens": 77,
        }
    )
    port = claude_port(ReplayTransport(cassette(PLAIN)))
    with pytest.raises(RecordingMissing) as raised:
        await port.complete(changed)
    text = str(raised.value)
    assert "differs from the closest recording in: max_tokens, messages" in text
    assert "SECRET-QUESTION-TEXT" not in text and "77" not in text.split("key")[0]


@pytest.mark.skipif(
    os.environ.get("LLM_RECORD") != "1", reason="opt-in: LLM_RECORD=1 makes real calls"
)
async def test_record_cassettes() -> None:
    """Records every cassette once: real calls, Haiku only, under the run budget.

    Runs only for `LLM_RECORD=1` AND this test named on the command line: the conftest
    clears `LLM_RECORD` for every other run, so a stray variable cannot record."""
    if (
        os.environ.get("LLM_RECORD") != "1"
    ):  # cleared by the conftest: not asked for by name
        pytest.skip("the recording test was not selected by name")
    configure_logging("INFO")
    settings = load_llm_settings()  # the root .env: the key; the budget from the env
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
            sinks=[LogCallSink()],
        )
        CHECKS[name](await port.complete(request))
        calls += transport.requests_seen

    transport = RecordTransport(cassette(STREAM), httpx2.AsyncHTTPTransport())
    started = time.perf_counter()
    text, final, request_id = await stream_probe(
        transport,
        settings.anthropic_api_key.get_secret_value(),
        "https://api.anthropic.com",
    )
    settle_stream_probe(budget, final, request_id, started)
    assert text and HEBREW.search(text)
    calls += transport.requests_seen

    print(f"RECORDING SESSION: {calls} real calls, total cost ${budget.spent}")
    assert calls == len(CASSETTE_NAMES)
    assert budget.spent < Decimal("0.10")

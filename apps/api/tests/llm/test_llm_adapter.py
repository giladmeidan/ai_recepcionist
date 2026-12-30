"""The Claude adapter against hand-built responses (an `httpx2.MockTransport`).

No network, no key. Each test inspects what the adapter really put on the wire or
what it made of a response shaped as the API docs show it.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from decimal import Decimal

import httpx2
import pytest
from aibos_api.core.correlation import bind_request_id
from aibos_api.core.logs import configure_logging
from aibos_api.modules.llm import (
    AuthenticationFailed,
    Budget,
    BudgetExceeded,
    CollectingSink,
    InvalidOutput,
    LLMConfigurationError,
    LLMError,
    LLMSettings,
    LogCallSink,
    Message,
    ModelRefused,
    OutputTruncated,
    ProviderOverloaded,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
    RequestRejected,
    SpendLimitReached,
    SystemBlock,
    TextBlock,
    ToolResultBlock,
    ToolSpec,
    ToolUseBlock,
    UnknownModelPrice,
    build_claude_port,
)
from aibos_api.modules.llm._claude import DEFAULT_MAX_RETRIES, DEFAULT_TIMEOUT_SECONDS
from pydantic import BaseModel

from .handbuilt import error_body, json_response, message_body, tool_use_block
from .support import TEST_BASE_URL, TEST_KEY, Booking, make_request
from .wire import Wire, claude_port

pytestmark = pytest.mark.anyio

BOOK_TOOL = ToolSpec(
    name="create_booking",
    description="Books a slot.",
    input_schema={
        "type": "object",
        "properties": {"slot": {"type": "string"}, "people": {"type": "integer"}},
        "required": ["slot", "people"],
    },
)


# --- AC 3: what goes on the wire -----------------------------------------------------


async def test_adapter_sends_the_documented_request_and_never_sampling_or_tool_choice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-ENV-MUST-NOT-BE-USED")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://env.invalid")
    wire = Wire(json_response(message_body(text='{"name": "דנה", "party_size": 2}')))
    port = claude_port(wire.transport)
    await port.complete(
        make_request(
            max_tokens=321,
            system=(
                SystemBlock(text="stable part", cache=True),
                SystemBlock(text="volatile part"),
            ),
            tools=(BOOK_TOOL,),
            output_model=Booking,
        )
    )
    (sent,) = wire.requests
    body = json.loads(sent.content)

    assert (sent.method, sent.url.host, sent.url.path) == (
        "POST",
        "configured.example",
        "/v1/messages",
    )
    assert str(sent.url).startswith(TEST_BASE_URL)
    # The installed SDK (2.15) sends the key as a Bearer token, not as x-api-key.
    assert sent.headers["authorization"] == f"Bearer {TEST_KEY}"
    assert "x-api-key" not in sent.headers
    assert "ENV-MUST-NOT" not in json.dumps(dict(sent.headers))

    assert body["model"] == "claude-haiku-5-5" and body["max_tokens"] == 321
    assert body["system"] == [
        {"type": "text", "text": "stable part", "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": "volatile part"},
    ]
    (tool,) = body["tools"]
    assert tool["strict"] is True and tool["name"] == "create_booking"
    assert tool["input_schema"]["additionalProperties"] is False
    schema = body["output_config"]["format"]
    assert schema["type"] == "json_schema"
    assert schema["schema"]["additionalProperties"] is False
    assert set(schema["schema"]["required"]) == {"name", "party_size"}
    for forbidden in ("temperature", "top_p", "top_k", "tool_choice"):
        assert forbidden not in body


async def test_adapter_sends_no_cache_control_when_nothing_is_flagged() -> None:
    wire = Wire(json_response(message_body()))
    await claude_port(wire.transport).complete(
        make_request(system=(SystemBlock(text="plain"),))
    )
    assert "cache_control" not in wire.requests[0].content.decode()


@pytest.mark.parametrize("output_model", [None, Booking])
async def test_adapter_sends_effort_in_output_config_and_nothing_without_one(
    output_model: type[BaseModel] | None,
) -> None:
    """T344: `output_config.effort`, beside `format` when there is a schema. A request
    with no effort is the same bytes as before the field existed."""
    answer = json_response(message_body(text='{"name": "דנה", "party_size": 2}'))
    wire = Wire(answer, answer, answer)
    port = claude_port(wire.transport)
    await port.complete(make_request(output_model=output_model))
    await port.complete(make_request(output_model=output_model, effort=None))
    await port.complete(make_request(output_model=output_model, effort="high"))
    unset, none, high = (r.content for r in wire.requests)
    assert unset == none and b"effort" not in unset
    body, before = json.loads(high), json.loads(unset)
    assert body["output_config"].pop("effort") == "high"
    if output_model is None:
        assert body.pop("output_config") == {}
        assert "output_config" not in before
    assert body == before


async def test_adapter_sends_tool_use_and_tool_result_turns() -> None:
    wire = Wire(json_response(message_body(text="done")))
    await claude_port(wire.transport).complete(
        make_request(
            messages=(
                Message(role="user", content="book me"),
                Message(
                    role="assistant",
                    content=(
                        TextBlock(text="booking"),
                        ToolUseBlock(
                            id="toolu_1", name="create_booking", input={"slot": "10"}
                        ),
                    ),
                ),
                Message(
                    role="user",
                    content=(ToolResultBlock(tool_use_id="toolu_1", content="ok"),),
                ),
            ),
            tools=(BOOK_TOOL,),
        )
    )
    messages = json.loads(wire.requests[0].content)["messages"]
    assert messages[1]["content"][1] == {
        "type": "tool_use",
        "id": "toolu_1",
        "name": "create_booking",
        "input": {"slot": "10"},
    }
    assert messages[2]["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "toolu_1",
        "content": "ok",
        "is_error": False,
    }


# --- AC 4: what comes back -----------------------------------------------------------


async def test_adapter_maps_a_text_response() -> None:
    wire = Wire(
        json_response(
            message_body(
                usage={
                    "input_tokens": 100,
                    "output_tokens": 20,
                    "cache_read_input_tokens": 400,
                    "cache_creation_input_tokens": 50,
                }
            ),
            headers={"request-id": "req_xyz"},
        )
    )
    response = await claude_port(wire.transport).complete(make_request())
    assert response.text == "שלום, איך אפשר לעזור?"
    assert response.stop_reason == "end_turn" and response.parsed is None
    assert (response.model, response.request_id) == ("claude-haiku-5-5", "req_xyz")
    assert (
        response.usage.input_tokens,
        response.usage.output_tokens,
        response.usage.cache_read_tokens,
        response.usage.cache_creation_tokens,
    ) == (100, 20, 400, 50)
    # (100*0.10 + 50*0.125 + 400*0.01 + 20*0.50) / 1e6
    assert response.cost_usd == Decimal("0.00003025")


async def test_adapter_maps_one_and_two_parallel_tool_calls() -> None:
    one = message_body(
        text=None,
        stop_reason="tool_use",
        content=[
            tool_use_block("toolu_1", "create_booking", {"slot": "10", "people": 2})
        ],
    )
    two = message_body(
        stop_reason="tool_use",
        content=[
            {"type": "text", "text": "checking"},
            tool_use_block("toolu_a", "create_booking", {"slot": "10", "people": 1}),
            tool_use_block("toolu_b", "create_booking", {"slot": "11", "people": 3}),
        ],
    )
    wire = Wire(json_response(one), json_response(two))
    port = claude_port(wire.transport)
    first = await port.complete(make_request(tools=(BOOK_TOOL,)))
    second = await port.complete(make_request(tools=(BOOK_TOOL,)))
    assert first.stop_reason == "tool_use" and first.text == ""
    assert [(c.id, c.name, c.input) for c in first.tool_calls] == [
        ("toolu_1", "create_booking", {"slot": "10", "people": 2})
    ]
    assert [c.id for c in second.tool_calls] == ["toolu_a", "toolu_b"]
    assert second.text == "checking"


async def test_adapter_maps_structured_output_to_an_instance_of_the_model() -> None:
    wire = Wire(json_response(message_body(text='{"name": "דנה", "party_size": 4}')))
    response = await claude_port(wire.transport).complete(
        make_request(output_model=Booking)
    )
    assert isinstance(response.parsed, Booking)
    assert response.parsed == Booking(name="דנה", party_size=4)


async def test_adapter_keeps_thinking_out_of_the_text_and_the_dump() -> None:
    body = message_body(
        content=[
            {"type": "thinking", "thinking": "THINK-SENTINEL", "signature": "sig"},
            {"type": "redacted_thinking", "data": "REDACTED-SENTINEL"},
            {"type": "text", "text": "answer"},
        ]
    )
    response = await claude_port(Wire(json_response(body)).transport).complete(
        make_request()
    )
    assert response.text == "answer"
    dumped = response.model_dump_json()
    assert "THINK-SENTINEL" not in dumped and "REDACTED-SENTINEL" not in dumped


# --- AC 5: unhappy paths -------------------------------------------------------------

REFUSAL = message_body(
    text=None,
    stop_reason="refusal",
    stop_details={"type": "refusal", "category": "cyber", "explanation": None},
)
TRUNCATED = message_body(text='{"name": "da', stop_reason="max_tokens")
BAD_JSON = message_body(text='{"name": "דנה"}')  # party_size missing

type Answer = httpx2.Response | Exception

ERROR_CASES: list[tuple[str, Callable[[], Answer], type[LLMError], str, bool]] = [
    # id, what the wire does, error, outcome, whether the call cost tokens
    (
        "invalid-structured-output",
        lambda: json_response(BAD_JSON),
        InvalidOutput,
        "invalid_output",
        True,
    ),
    ("refusal", lambda: json_response(REFUSAL), ModelRefused, "refused", True),
    (
        "max-tokens",
        lambda: json_response(TRUNCATED),
        OutputTruncated,
        "truncated",
        True,
    ),
    (
        "400",
        lambda: json_response(error_body("invalid_request_error"), 400),
        RequestRejected,
        "rejected",
        False,
    ),
    (
        "413",
        lambda: json_response(error_body("request_too_large"), 413),
        RequestRejected,
        "rejected",
        False,
    ),
    (
        "401",
        lambda: json_response(
            error_body("authentication_error", f"invalid key {TEST_KEY}"), 401
        ),
        AuthenticationFailed,
        "auth_error",
        False,
    ),
    (
        "429-rate-limit",
        lambda: json_response(
            error_body("rate_limit_error"), 429, headers={"retry-after": "7"}
        ),
        RateLimited,
        "rate_limited",
        False,
    ),
    (
        "429-spend-limit",
        lambda: json_response(
            error_body("rate_limit_error", error_code="enforced_spend_limit_reached"),
            429,
        ),
        SpendLimitReached,
        "spend_limit",
        False,
    ),
    (
        "403",
        lambda: json_response(error_body("permission_error"), 403),
        AuthenticationFailed,
        "auth_error",
        False,
    ),
    (
        "502",
        lambda: json_response(error_body("api_error"), 502),
        ProviderUnavailable,
        "unavailable",
        False,
    ),
    (
        "503",
        lambda: json_response(error_body("api_error"), 503),
        ProviderUnavailable,
        "unavailable",
        False,
    ),
    (
        "504",
        lambda: json_response(error_body("timeout_error"), 504),
        ProviderUnavailable,
        "unavailable",
        False,
    ),
    (
        "529",
        lambda: json_response(error_body("overloaded_error"), 529),
        ProviderOverloaded,
        "overloaded",
        False,
    ),
    (
        "500",
        lambda: json_response(error_body("api_error"), 500),
        ProviderUnavailable,
        "unavailable",
        False,
    ),
    (
        "connection-error",
        lambda: httpx2.ConnectError("refused"),
        ProviderUnavailable,
        "unavailable",
        False,
    ),
    (
        "timeout",
        lambda: httpx2.ReadTimeout("slow"),
        ProviderTimeout,
        "timeout",
        False,
    ),
]


@pytest.mark.parametrize(
    ("answer", "error_type", "outcome", "costs_tokens"),
    [pytest.param(*case[1:], id=case[0]) for case in ERROR_CASES],
)
async def test_error_is_typed_recorded_once_and_sent_once(
    answer: Callable[[], Answer],
    error_type: type[LLMError],
    outcome: str,
    costs_tokens: bool,
) -> None:
    wire = Wire(answer())
    sink = CollectingSink()
    port = claude_port(wire.transport, sinks=[sink], max_retries=0)
    with pytest.raises(error_type) as raised:
        await port.complete(make_request(output_model=Booking))
    assert len(wire.requests) == 1  # max_retries=0: one HTTP request, no more
    (record,) = sink.records
    assert record.outcome == outcome == raised.value.outcome
    assert (record.cost_usd > 0) is costs_tokens
    assert port.budget.spent == record.cost_usd
    assert port.budget.reserved == 0
    # The key is never in an error or in a record, even if the provider echoed it.
    assert "KEY-SENTINEL" not in str(raised.value) + record.model_dump_json()
    # Nothing the SDK raised hangs off the error: its text holds the provider's body and
    # its request holds the Authorization header (S2).
    assert raised.value.__cause__ is None and raised.value.__context__ is None


async def test_error_details_status_retry_after_and_refusal_category() -> None:
    wire = Wire(
        json_response(
            error_body("rate_limit_error"), 429, headers={"retry-after": "7"}
        ),
        json_response(REFUSAL),
        json_response(error_body("api_error"), 500, headers={"request-id": "req_500"}),
    )
    port = claude_port(wire.transport)
    with pytest.raises(RateLimited) as limited:
        await port.complete(make_request())
    assert (limited.value.status_code, limited.value.retry_after_seconds) == (429, 7.0)
    with pytest.raises(ModelRefused) as refused:
        await port.complete(make_request())
    assert refused.value.category == "cyber"
    with pytest.raises(ProviderUnavailable) as failed:
        await port.complete(make_request())
    assert failed.value.provider_request_id == "req_500"


async def test_error_a_spend_limit_the_owner_set_is_a_spend_limit() -> None:
    body = error_body(
        "invalid_request_error", "You have reached your specified API usage limits."
    )
    port = claude_port(Wire(json_response(body, 400)).transport)
    with pytest.raises(SpendLimitReached):
        await port.complete(make_request())


async def test_error_an_unexpected_stop_reason_is_not_an_answer() -> None:
    body = message_body(stop_reason="pause_turn")
    port = claude_port(Wire(json_response(body)).transport)
    with pytest.raises(InvalidOutput, match="pause_turn"):
        await port.complete(make_request())


async def test_error_unknown_model_sends_nothing() -> None:
    wire = Wire()
    port = claude_port(wire.transport)
    with pytest.raises(UnknownModelPrice):
        await port.complete(make_request(model="claude-opus-5-5"))
    assert wire.requests == []


# --- AC 10: one JSON log line per call -----------------------------------------------

LINE_KEYS = {
    "provider",
    "requested_model",
    "reported_model",
    "prompt_version",
    "purpose",
    "business_id",
    "conversation_id",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_creation_tokens",
    "cost_usd",
    "latency_ms",
    "outcome",
    "stop_reason",
    "provider_request_id",
    "request_id",
}


async def test_every_call_writes_exactly_one_llm_call_line(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("INFO")
    expected: list[str] = []

    for case in ERROR_CASES:
        port = claude_port(Wire(case[1]()).transport)
        with bind_request_id("req-correlation-1"), pytest.raises(LLMError):
            await port.complete(make_request(output_model=Booking))
        expected.append(case[3])
    with bind_request_id("req-correlation-1"):
        await claude_port(Wire(json_response(message_body())).transport).complete(
            make_request()
        )
    expected.append("ok")
    with bind_request_id("req-correlation-1"), pytest.raises(UnknownModelPrice):
        await claude_port(Wire().transport).complete(make_request(model="other-model"))
    expected.append("unknown_model_price")
    broke = claude_port(Wire().transport, budget=Budget(Decimal("0.000001")))
    with bind_request_id("req-correlation-1"), pytest.raises(LLMError):
        await broke.complete(make_request())
    expected.append("budget_exceeded")

    lines = [x for x in logged() if x["message"] == "llm call"]
    assert [x["outcome"] for x in lines] == expected
    for line in lines:
        assert LINE_KEYS <= set(line)
        assert line["provider"] == "anthropic"
        assert line["request_id"] == "req-correlation-1"
        assert line["purpose"] == "test" and line["prompt_version"] == "test-v1"
    ok = next(x for x in lines if x["outcome"] == "ok")
    assert (ok["input_tokens"], ok["output_tokens"]) == (120, 30)
    assert (
        ok["reported_model"] == "claude-haiku-5-5" and ok["stop_reason"] == "end_turn"
    )
    assert ok["provider_request_id"] == "req_01HandBuilt"
    assert Decimal(str(ok["cost_usd"])) == Decimal("0.000027")
    assert isinstance(ok["latency_ms"], int)


# --- AC 11: nothing private reaches a log or a record --------------------------------

SENTINELS = {
    "system": "SYSTEM-TEXT-SENTINEL",
    "message": "MESSAGE-SENTINEL-דנה",
    "tool_description": "TOOL-DESCRIPTION-SENTINEL",
    "tool_input": "TOOL-INPUT-SENTINEL",
    "response": "RESPONSE-TEXT-SENTINEL",
    "structured": "STRUCTURED-SENTINEL",
    "key": "KEY-SENTINEL",
}


class _Answer(BaseModel):
    name: str
    party_size: int


async def test_no_sentinel_reaches_any_log_line_or_call_record_at_debug(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("DEBUG")
    sink = CollectingSink()
    tool = ToolSpec(
        name="lookup",
        description=SENTINELS["tool_description"],
        input_schema={"type": "object", "properties": {"q": {"type": "string"}}},
    )
    request = make_request(
        system=(SystemBlock(text=SENTINELS["system"]),),
        messages=(
            Message(role="user", content=SENTINELS["message"]),
            Message(
                role="assistant",
                content=(
                    ToolUseBlock(
                        id="t1", name="lookup", input={"q": SENTINELS["tool_input"]}
                    ),
                ),
            ),
            Message(
                role="user",
                content=(
                    ToolResultBlock(tool_use_id="t1", content=SENTINELS["tool_input"]),
                ),
            ),
        ),
        tools=(tool,),
    )
    answers: list[Answer] = [
        json_response(message_body(text=SENTINELS["response"])),
        json_response(
            message_body(
                text=json.dumps({"name": SENTINELS["structured"], "party_size": 2})
            )
        ),
        json_response(
            message_body(
                text=None,
                stop_reason="tool_use",
                content=[
                    tool_use_block("t2", "lookup", {"q": SENTINELS["tool_input"]})
                ],
            )
        ),
        json_response(
            error_body(
                "authentication_error", f"bad key {TEST_KEY} {SENTINELS['response']}"
            ),
            401,
        ),
        json_response(
            message_body(text=SENTINELS["response"], stop_reason="max_tokens")
        ),
        httpx2.ConnectError(SENTINELS["message"]),
    ]
    wire = Wire(*answers)
    port = claude_port(wire.transport, sinks=[LogCallSink(), sink])
    for index in range(len(answers)):
        try:
            await port.complete(
                request.model_copy(
                    update={"output_model": _Answer if index == 1 else None}
                )
            )
        except LLMError as error:
            assert not any(s in str(error) for s in SENTINELS.values())

    output = capsys.readouterr().out
    assert '"llm call"' in output  # the capture works
    leaked = {name: s for name, s in SENTINELS.items() if s in output}
    assert leaked == {}, "the SDK or httpx2 logs request or response content"
    records = "".join(r.model_dump_json() for r in sink.records)
    assert not any(s in records for s in SENTINELS.values())


# --- AC 6: the real port needs its key; one budget per factory call ------------------
def test_settings_real_port_without_a_key_names_the_variable_and_no_value() -> None:
    with pytest.raises(LLMConfigurationError) as raised:
        build_claude_port(LLMSettings())
    assert "ANTHROPIC_API_KEY" in str(raised.value)


def test_settings_blank_key_counts_as_no_key() -> None:
    with pytest.raises(LLMConfigurationError):
        build_claude_port(LLMSettings(anthropic_api_key="   "))  # type: ignore[arg-type]


def test_settings_factory_makes_one_budget_per_call() -> None:
    settings = LLMSettings(anthropic_api_key="sk-ant-x", llm_run_budget_usd="0.3")  # type: ignore[arg-type]
    first, second = build_claude_port(settings), build_claude_port(settings)
    assert first.budget is not second.budget
    assert first.budget.limit == Decimal("0.3")


# --- the cap through the adapter (Q1), retries and timeout (Q6), local bugs (R6) -----


async def test_the_adapter_budget_counts_settled_spend() -> None:
    answer = message_body(usage={"input_tokens": 1000, "output_tokens": 1000})
    wire = Wire(*[json_response(answer) for _ in range(3)])
    port = claude_port(wire.transport, budget=Budget(Decimal("0.0034")))
    await port.complete(make_request(max_tokens=1000))
    await port.complete(make_request(max_tokens=1000))
    with pytest.raises(BudgetExceeded):
        await port.complete(make_request(max_tokens=1000))
    assert len(wire.requests) == 2  # the third was refused before any request


async def test_the_real_defaults_are_two_sdk_retries_and_a_two_minute_timeout() -> None:
    # `retry-after-ms` keeps the SDK's wait to a millisecond.
    busy = json_response(error_body("api_error"), 500, headers={"retry-after-ms": "1"})
    wire = Wire(busy, busy, busy)
    settings = LLMSettings(anthropic_api_key=TEST_KEY)  # type: ignore[arg-type]
    port = build_claude_port(settings, transport=wire.transport)  # no max_retries given
    with pytest.raises(ProviderUnavailable):
        await port.complete(make_request())
    assert len(wire.requests) == 3  # the first try and two retries
    assert DEFAULT_MAX_RETRIES == 2 and DEFAULT_TIMEOUT_SECONDS == 120.0


async def test_a_bug_building_the_request_is_internal_not_unavailable() -> None:
    wire = Wire()
    sink = CollectingSink()
    bad_tool = ToolSpec(
        name="broken", description="x", input_schema={"type": "not-a-json-type"}
    )
    port = claude_port(wire.transport, sinks=[sink])
    with pytest.raises(
        AssertionError
    ):  # transform_schema's own failure, not an LLMError
        await port.complete(make_request(tools=(bad_tool,)))
    assert wire.requests == []  # nothing was sent
    assert [r.outcome for r in sink.records] == ["internal_error"]


# --- E8: usage the price table cannot charge exactly ---------------------------------


@pytest.mark.parametrize(
    ("usage", "flag"),
    [
        ({"service_tier": "priority"}, "service_tier"),
        ({"speed": "fast"}, "speed"),
        ({"inference_geo": "us"}, "inference_geo"),
        (
            {
                "cache_creation": {
                    "ephemeral_5m_input_tokens": 0,
                    "ephemeral_1h_input_tokens": 9,
                }
            },
            "ephemeral_1h_input_tokens",
        ),
    ],
)
async def test_usage_that_would_be_under_charged_is_warned_about(
    usage: dict[str, object],
    flag: str,
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("INFO")
    body = message_body(usage={"input_tokens": 10, "output_tokens": 5, **usage})
    await claude_port(Wire(json_response(body)).transport).complete(make_request())
    (warning,) = [x for x in logged() if x["message"] == "llm usage is not priced"]
    assert warning["level"] == "WARNING" and warning["unpriced"] == [flag]
    assert "שלום" not in json.dumps(warning, ensure_ascii=False)  # names only


async def test_ordinary_usage_is_not_warned_about(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("INFO")
    body = message_body(
        usage={
            "input_tokens": 10,
            "output_tokens": 5,
            "service_tier": "standard",
            "speed": "standard",
            "inference_geo": "global",
        }
    )
    await claude_port(Wire(json_response(body)).transport).complete(make_request())
    assert not [x for x in logged() if x["message"] == "llm usage is not priced"]


# --- S1: a prompt never reaches a log, even with ANTHROPIC_LOG=debug -----------------

_SCRIPT = """
import asyncio, os, sys
from aibos_api.core.logs import configure_logging
if os.environ["ORDER"] == "configure-first":
    configure_logging("DEBUG")
import httpx2
from pydantic import SecretStr
from aibos_api.modules.llm import (
    LLMRequest, LLMSettings, Message, SystemBlock, build_claude_port)
if os.environ["ORDER"] == "import-first":
    configure_logging("DEBUG")

def handler(request):
    body = {
        "id": "m", "type": "message", "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": "RESPONSE-SENTINEL"}],
        "stop_reason": "end_turn", "stop_sequence": None,
        "usage": {"input_tokens": 3, "output_tokens": 2},
    }
    return httpx2.Response(200, json=body, headers={"request-id": "req_x"})

port = build_claude_port(
    LLMSettings(anthropic_api_key=SecretStr("sk-ant-KEY-SENTINEL")),
    transport=httpx2.MockTransport(handler), max_retries=0)
asyncio.run(port.complete(LLMRequest(
    max_tokens=10, purpose="p", prompt_version="v",
    system=(SystemBlock(text="SYSTEM-SENTINEL"),),
    messages=(Message(role="user", content="MESSAGE-SENTINEL"),))))
"""


@pytest.mark.parametrize("order", ["configure-first", "import-first"])
def test_no_prompt_reaches_stdout_or_stderr_with_the_sdk_debug_switch_on(
    order: str,
) -> None:
    env = {**os.environ, "ANTHROPIC_LOG": "debug", "ORDER": order}
    done = subprocess.run(
        [sys.executable, "-c", _SCRIPT],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-500:]
    everything = done.stdout + done.stderr
    assert '"llm call"' in done.stdout  # logging works, so the absence below means it
    for sentinel in (
        "SYSTEM-SENTINEL",
        "MESSAGE-SENTINEL",
        "RESPONSE-SENTINEL",
        "KEY-SENTINEL",
    ):
        assert sentinel not in everything, sentinel

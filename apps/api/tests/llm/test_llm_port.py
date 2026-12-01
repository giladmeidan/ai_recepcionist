"""LLMPort: request validation, the scripted fake, cost, the budget, settings, the sink.

None of this reaches a network or needs a key: the fake and `Budget` are enough.
"""

import asyncio
import json
import logging
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from aibos_api.core.logs import configure_logging
from aibos_api.modules.llm import (
    Budget,
    BudgetExceeded,
    Capabilities,
    InvalidOutput,
    LLMError,
    LLMPort,
    LLMRequest,
    LLMSettings,
    ModelRefused,
    OutputTruncated,
    ProviderUnavailable,
    Reply,
    ScriptedLLM,
    ScriptExhausted,
    ToolCall,
    UnknownModelPrice,
    Usage,
    cost_usd,
    load_llm_settings,
)
from aibos_api.modules.llm.budget import Reservation
from aibos_api.modules.llm.runner import CallRunner
from pydantic import SecretStr, ValidationError

from .support import Booking, ListSink, make_request

pytestmark = pytest.mark.anyio

HAIKU = "claude-haiku-5-5"


# --- AC 1: the request ---------------------------------------------------------------


def test_request_port_has_exactly_one_method() -> None:
    methods = [
        n
        for n in dir(LLMPort)
        if not n.startswith("_") and callable(getattr(LLMPort, n))
    ]
    assert methods == ["complete"]


@pytest.mark.parametrize(
    "extra",
    [
        {"temperature": 0.2},
        {"top_p": 0.9},
        {"top_k": 5},
        {"tool_choice": {"type": "any"}},
    ],
)
def test_request_refuses_sampling_and_forced_tool_choice(extra: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        make_request(**extra)


def test_request_refuses_empty_messages_and_zero_max_tokens() -> None:
    with pytest.raises(ValidationError):
        make_request(messages=())
    with pytest.raises(ValidationError):
        make_request(max_tokens=0)


def test_request_is_frozen_and_needs_purpose_and_prompt_version() -> None:
    request = make_request()
    with pytest.raises(ValidationError):
        request.max_tokens = 5  # type: ignore[misc]
    with pytest.raises(ValidationError):
        make_request(purpose="")
    with pytest.raises(ValidationError):
        make_request(prompt_version="")


# --- AC 2: the scripted fake ---------------------------------------------------------


async def test_fake_returns_queued_replies_in_order_and_keeps_requests() -> None:
    fake = ScriptedLLM([Reply(text="one"), Reply(text="two")])
    first = make_request(purpose="a")
    second = make_request(purpose="b")
    assert (await fake.complete(first)).text == "one"
    assert (await fake.complete(second)).text == "two"
    assert fake.requests == [first, second]
    assert fake.remaining == 0


async def test_fake_raises_queued_errors_in_order_then_exhausts() -> None:
    sink = ListSink()
    fake = ScriptedLLM([ProviderUnavailable("down"), Reply(text="back")], sinks=[sink])
    with pytest.raises(ProviderUnavailable):
        await fake.complete(make_request())
    assert (await fake.complete(make_request())).text == "back"
    with pytest.raises(ScriptExhausted, match="no reply left"):
        await fake.complete(make_request())
    assert [r.outcome for r in sink.records] == [
        "unavailable",
        "ok",
        "script_exhausted",
    ]
    assert len(fake.requests) == 3


async def test_fake_goes_through_the_same_cost_and_record_path() -> None:
    sink = ListSink()
    business, conversation = uuid4(), uuid4()
    fake = ScriptedLLM(
        [
            Reply(
                text="x",
                usage=Usage(input_tokens=1000, output_tokens=200),
                request_id="r1",
            )
        ],
        sinks=[sink],
    )
    response = await fake.complete(
        make_request(
            purpose="greet",
            prompt_version="greet-v3",
            business_id=business,
            conversation_id=conversation,
        )
    )
    assert response.cost_usd == Decimal("0.0002")  # (1000 * 0.10 + 200 * 0.50) / 1e6
    (record,) = sink.records
    assert record.cost_usd == Decimal("0.0002")
    assert (record.provider, record.requested_model, record.reported_model) == (
        "scripted",
        HAIKU,
        HAIKU,
    )
    assert (record.purpose, record.prompt_version) == ("greet", "greet-v3")
    assert (record.business_id, record.conversation_id) == (business, conversation)
    assert (record.input_tokens, record.output_tokens) == (1000, 200)
    assert (record.outcome, record.stop_reason, record.provider_request_id) == (
        "ok",
        "end_turn",
        "r1",
    )
    assert record.latency_ms >= 0


async def test_fake_validates_structured_output_and_maps_stop_reasons() -> None:
    fake = ScriptedLLM(
        [
            Reply(text='{"name": "דנה", "party_size": 4}'),
            Reply(text='{"name": "דנה"}'),
            Reply(text="cut", stop_reason="max_tokens"),
            Reply(stop_reason="refusal", refusal_category="cyber"),
            Reply(
                tool_calls=(ToolCall(id="t1", name="book", input={"a": 1}),),
                stop_reason="tool_use",
            ),
        ]
    )
    ok = await fake.complete(make_request(output_model=Booking))
    assert ok.parsed == Booking(name="דנה", party_size=4)
    with pytest.raises(InvalidOutput) as invalid:
        await fake.complete(make_request(output_model=Booking))
    assert "דנה" not in str(invalid.value)  # business text never reaches an error
    with pytest.raises(OutputTruncated):
        await fake.complete(make_request())
    with pytest.raises(ModelRefused) as refused:
        await fake.complete(make_request())
    assert refused.value.category == "cyber"
    calls = await fake.complete(make_request(output_model=Booking))
    assert calls.parsed is None
    assert calls.tool_calls[0].input == {"a": 1}


# --- AC 7: cost ----------------------------------------------------------------------


def test_cost_plain_input_and_output() -> None:
    # (1000 * 0.10 + 200 * 0.50) / 1e6
    assert cost_usd(HAIKU, Usage(input_tokens=1000, output_tokens=200)) == Decimal(
        "0.0002"
    )


def test_cost_with_cache_read_and_cache_creation() -> None:
    usage = Usage(
        input_tokens=500,
        output_tokens=100,
        cache_creation_tokens=2000,
        cache_read_tokens=10_000,
    )
    # (500 * 0.10 + 2000 * 0.125 + 10000 * 0.01 + 100 * 0.50) / 1e6 = 450 / 1e6
    assert cost_usd(HAIKU, usage) == Decimal("0.00045")


def test_cost_long_prompt_tier_counts_cache_reads_and_prices_the_whole_request() -> (
    None
):
    usage = Usage(input_tokens=60_000, cache_read_tokens=50_000, output_tokens=1000)
    # prompt = 110000 > 100000: (60000 * 0.50 + 50000 * 0.05 + 1000 * 2.50) / 1e6
    assert cost_usd(HAIKU, usage) == Decimal("0.035")


def test_cost_exactly_100k_prompt_tokens_is_still_the_standard_tier() -> None:
    assert cost_usd(HAIKU, Usage(input_tokens=100_000, output_tokens=0)) == Decimal(
        "0.01"
    )


# --- AC 8: unknown model -------------------------------------------------------------


async def test_unknown_model_price_is_refused_before_anything_is_sent() -> None:
    sink = ListSink()
    fake = ScriptedLLM([Reply(text="never sent")], sinks=[sink])
    with pytest.raises(UnknownModelPrice):
        await fake.complete(make_request(model="claude-sonnet-5-5"))
    assert fake.requests == [] and fake.remaining == 1  # the backend was not reached
    (record,) = sink.records
    assert (record.outcome, record.requested_model) == (
        "unknown_model_price",
        "claude-sonnet-5-5",
    )
    assert record.cost_usd == 0 and fake.budget.spent == 0


# --- AC 9: the budget ----------------------------------------------------------------

# One call asking for 1000 output tokens reserves 1000 * $2.50 / 1e6 = $0.0025 (the
# highest output rate: a long prompt is billed at it).


async def test_budget_refuses_a_call_that_would_pass_the_limit_and_sends_nothing() -> (
    None
):
    sink = ListSink()
    budget = Budget(Decimal("0.005"))
    fake = ScriptedLLM([Reply(text="ok")], budget=budget, sinks=[sink])
    with pytest.raises(BudgetExceeded):
        await fake.complete(make_request(max_tokens=3000))  # reserves $0.0075
    assert fake.requests == []
    assert [r.outcome for r in sink.records] == ["budget_exceeded"]
    assert budget.spent == 0 and budget.reserved == 0


async def test_budget_spent_equals_the_sum_of_costs() -> None:
    budget = Budget(Decimal("1.00"))
    usages = [
        Usage(input_tokens=1000, output_tokens=200),
        Usage(input_tokens=5, output_tokens=7),
    ]
    fake = ScriptedLLM([Reply(usage=u) for u in usages], budget=budget)
    responses = [await fake.complete(make_request()) for _ in usages]
    assert budget.spent == sum((r.cost_usd for r in responses), Decimal(0))
    assert budget.spent == Decimal("0.0002") + Decimal("0.0000040")
    assert budget.reserved == 0


async def test_budget_a_failed_call_settles_to_zero() -> None:
    budget = Budget(Decimal("1.00"))
    fake = ScriptedLLM([ProviderUnavailable("down")], budget=budget)
    with pytest.raises(ProviderUnavailable):
        await fake.complete(make_request(max_tokens=1000))
    assert budget.spent == 0 and budget.reserved == 0


async def test_budget_a_refused_reply_still_costs_what_it_used() -> None:
    budget = Budget(Decimal("1.00"))
    fake = ScriptedLLM(
        [
            Reply(
                stop_reason="max_tokens",
                usage=Usage(input_tokens=1000, output_tokens=200),
            )
        ],
        budget=budget,
    )
    with pytest.raises(OutputTruncated):
        await fake.complete(make_request())
    assert budget.spent == Decimal("0.0002")


class _SlowBackend:
    """Answers after a pause so concurrent calls overlap; counts what it is sent."""

    provider = "slow"
    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=False
    )

    def __init__(self) -> None:
        self.sent = 0

    async def send(self, request: LLMRequest, model: str) -> Reply:
        self.sent += 1
        await asyncio.sleep(0.02)
        return Reply(text="ok")


class _WatchedBudget(Budget):
    """Remembers the most that was ever spent plus reserved."""

    def __init__(self, limit: Decimal) -> None:
        super().__init__(limit)
        self.high_water = Decimal(0)

    def reserve(self, amount: Decimal) -> Reservation:
        try:
            return super().reserve(amount)
        finally:
            self.high_water = max(self.high_water, self.spent + self.reserved)


async def test_budget_ten_concurrent_calls_never_hold_more_than_the_limit() -> None:
    backend = _SlowBackend()
    budget = _WatchedBudget(Decimal("0.0075"))  # room for three $0.0025 reservations
    sink = ListSink()
    port = CallRunner(backend, default_model=HAIKU, budget=budget, sinks=[sink])

    results = await asyncio.gather(
        *(port.complete(make_request(max_tokens=1000)) for _ in range(10)),
        return_exceptions=True,
    )
    refused = [r for r in results if isinstance(r, BudgetExceeded)]
    done = [r for r in results if not isinstance(r, BaseException)]
    assert len(done) == 3 and len(refused) == 7
    assert backend.sent == 3  # the refused ones sent nothing
    assert budget.high_water <= budget.limit
    assert budget.reserved == 0
    assert budget.spent == sum((r.cost_usd for r in done), Decimal(0))
    assert (
        sorted(r.outcome for r in sink.records) == ["budget_exceeded"] * 7 + ["ok"] * 3
    )


def test_budget_refuses_a_non_positive_limit() -> None:
    for bad in (Decimal(0), Decimal(-1), Decimal("NaN")):
        with pytest.raises(ValueError):
            Budget(bad)


# --- AC 6: settings ------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["0", "-1", "abc", "nan", "inf"])
def test_settings_budget_refused_at_load(
    bad: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_RUN_BUDGET_USD", bad)
    with pytest.raises(ValidationError) as raised:
        LLMSettings()
    assert "LLM_RUN_BUDGET_USD".lower() in str(raised.value).lower()


def test_settings_budget_unset_means_one_dollar() -> None:
    assert LLMSettings().llm_run_budget_usd == Decimal("1.00")
    assert LLMSettings().llm_default_model == HAIKU


def test_settings_read_the_env_file_and_the_environment_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "ANTHROPIC_API_KEY=sk-ant-from-file\nLLM_RUN_BUDGET_USD=0.25\nOTHER_APP_KEY=x\n"
    )
    loaded = load_llm_settings(env_file)
    assert loaded.anthropic_api_key is not None
    assert loaded.anthropic_api_key.get_secret_value() == "sk-ant-from-file"
    assert loaded.llm_run_budget_usd == Decimal("0.25")
    assert "sk-ant-from-file" not in repr(loaded)
    monkeypatch.setenv("LLM_RUN_BUDGET_USD", "0.5")
    assert load_llm_settings(env_file).llm_run_budget_usd == Decimal("0.5")


def test_settings_the_key_is_a_secret_with_no_value_of_its_own(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    field = LLMSettings.model_fields["anthropic_api_key"]
    assert field.default is None  # nothing is ever baked in; the key comes from .env
    assert LLMSettings().anthropic_api_key is None
    settings = LLMSettings(anthropic_api_key=SecretStr("sk-ant-SECRET-xyz"))
    assert isinstance(settings.anthropic_api_key, SecretStr)
    configure_logging("DEBUG")
    logging.getLogger("t104").info(
        "settings %r", settings, extra={"fields": settings.model_dump()}
    )
    shown = " ".join(
        [
            repr(settings),
            str(settings),
            str(settings.model_dump()),
            settings.model_dump_json(),
            json.dumps(logged()),
        ]
    )
    assert "SECRET-xyz" not in shown and "sk-ant-" not in shown


# --- AC 12: the sink seam ------------------------------------------------------------


async def test_sink_gets_the_record_the_log_line_shows(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    from aibos_api.modules.llm import LogCallSink

    configure_logging("INFO")
    sink = ListSink()
    fake = ScriptedLLM([Reply(text="x")], sinks=[LogCallSink(), sink])
    await fake.complete(make_request(business_id=uuid4()))
    (line,) = [x for x in logged() if x["message"] == "llm call"]
    (record,) = sink.records
    assert json.loads(json.dumps(record.log_fields())) == {
        k: v for k, v in line.items() if k in record.log_fields()
    }


async def test_log_line_says_whether_a_row_is_persisted(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    from aibos_api.modules.llm import LogCallSink

    configure_logging("INFO")
    fake = ScriptedLLM(
        [Reply(text="a"), Reply(text="b"), Reply(text="c")],
        sinks=[LogCallSink(persisting=True)],
    )
    await fake.complete(make_request(business_id=uuid4()))
    await fake.complete(make_request())  # no business: no row
    plain = ScriptedLLM([Reply(text="d")])  # the default sink: nothing is persisted
    await plain.complete(make_request(business_id=uuid4()))
    lines = [x for x in logged() if x["message"] == "llm call"]
    assert [x["persisted"] for x in lines] == [True, False, False]


class _BrokenSink:
    async def record(self, record: object) -> None:
        raise RuntimeError("database is gone")


async def test_a_failing_sink_hides_neither_the_result_nor_the_error(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("INFO")
    fake = ScriptedLLM(
        [Reply(text="SECRET-REPLY"), ProviderUnavailable("down")],
        sinks=[_BrokenSink()],
    )
    result = await fake.complete(make_request(purpose="p1", prompt_version="v9"))
    assert result.text == "SECRET-REPLY"
    with pytest.raises(ProviderUnavailable):
        await fake.complete(make_request())
    lines = [x for x in logged() if x["message"] == "llm call sink failed"]
    assert len(lines) == 2
    assert lines[0]["level"] == "ERROR"
    assert lines[0]["purpose"] == "p1" and lines[0]["prompt_version"] == "v9"
    assert (
        lines[0]["sink"] == "_BrokenSink" and lines[0]["sink_error"] == "RuntimeError"
    )
    assert "SECRET-REPLY" not in json.dumps(lines)


async def test_llm_error_is_the_base_of_every_call_error() -> None:
    assert issubclass(BudgetExceeded, LLMError) and issubclass(
        ScriptExhausted, LLMError
    )

"""LLMPort: request validation, the scripted fake, cost, the budget, settings, the sink.

None of this reaches a network or needs a key: the fake and `Budget` are enough.
"""

import asyncio
import json
import logging
import re
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any, cast, get_args
from uuid import uuid4

import pytest
from aibos_api.core.logs import configure_logging
from aibos_api.modules.llm import (
    Budget,
    BudgetExceeded,
    Capabilities,
    CollectingSink,
    InvalidOutput,
    LLMError,
    LLMPort,
    LLMRequest,
    LLMSettings,
    Message,
    ModelRefused,
    Outcome,
    OutputTruncated,
    ProviderUnavailable,
    Reply,
    ScriptedLLM,
    ScriptExhausted,
    SessionScope,
    ToolCall,
    UnknownModelPrice,
    Usage,
    cost_usd,
    load_llm_settings,
    persisting_sinks,
    scripted_reply,
)
from aibos_api.modules.llm.budget import (
    Reservation,
    request_reservation_usd,
    reservation_usd,
)
from aibos_api.modules.llm.runner import CallRunner
from pydantic import SecretStr, ValidationError

from .support import Booking, make_request

pytestmark = pytest.mark.anyio

HAIKU = "claude-haiku-5-5"


# --- AC 1: the request ---------------------------------------------------------------


def test_request_port_has_exactly_two_methods_complete_and_stream() -> None:
    methods = [
        n
        for n in dir(LLMPort)
        if not n.startswith("_") and callable(getattr(LLMPort, n))
    ]
    assert methods == ["complete", "stream"]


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
    fake = ScriptedLLM([scripted_reply(text="one"), scripted_reply(text="two")])
    first = make_request(purpose="a")
    second = make_request(purpose="b")
    assert (await fake.complete(first)).text == "one"
    assert (await fake.complete(second)).text == "two"
    assert fake.requests == [first, second]
    assert fake.remaining == 0


async def test_fake_raises_queued_errors_in_order_then_exhausts() -> None:
    sink = CollectingSink()
    fake = ScriptedLLM(
        [ProviderUnavailable("down"), scripted_reply(text="back")], sinks=[sink]
    )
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
    sink = CollectingSink()
    business, conversation = uuid4(), uuid4()
    fake = ScriptedLLM(
        [
            scripted_reply(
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
            scripted_reply(text='{"name": "דנה", "party_size": 4}'),
            scripted_reply(text='{"name": "דנה"}'),
            scripted_reply(text="cut", stop_reason="max_tokens"),
            scripted_reply(stop_reason="refusal", refusal_category="cyber"),
            scripted_reply(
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
    sink = CollectingSink()
    fake = ScriptedLLM([scripted_reply(text="never sent")], sinks=[sink])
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
# highest output rate: a long prompt is billed at it) and the bound on its input
# (`bounds.input_token_bound`: its bytes and a constant, at the dearest input rate).


def per_call(max_tokens: int = 1000) -> Decimal:
    return request_reservation_usd(HAIKU, make_request(max_tokens=max_tokens))


async def test_budget_refuses_a_call_that_would_pass_the_limit_and_sends_nothing() -> (
    None
):
    sink = CollectingSink()
    budget = Budget(Decimal("0.005"))
    fake = ScriptedLLM([scripted_reply(text="ok")], budget=budget, sinks=[sink])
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
    fake = ScriptedLLM([scripted_reply(usage=u) for u in usages], budget=budget)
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
            scripted_reply(
                stop_reason="max_tokens",
                usage=Usage(input_tokens=1000, output_tokens=200),
            )
        ],
        budget=budget,
    )
    with pytest.raises(OutputTruncated):
        await fake.complete(make_request())
    assert budget.spent == Decimal("0.0002")


class _GatedBackend:
    """Holds every call until a test opens the gate, so calls overlap by order, not by
    wall clock; counts what it is sent."""

    provider = "gated"
    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=False
    )

    def __init__(self) -> None:
        self.sent = 0
        self.gate = asyncio.Event()

    async def send(self, request: LLMRequest, model: str) -> Reply:
        self.sent += 1
        await self.gate.wait()
        return scripted_reply(text="ok")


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
    backend = _GatedBackend()
    budget = _WatchedBudget(3 * per_call())  # room for three reservations
    sink = CollectingSink()
    port = CallRunner(backend, default_model=HAIKU, budget=budget, sinks=[sink])

    tasks = [
        asyncio.create_task(port.complete(make_request(max_tokens=1000)))
        for _ in range(10)
    ]
    # Every task runs to its first suspension: three reserve and wait at the gate, the
    # other seven are refused. Only then does the gate open.
    while backend.sent < 3 or sum(t.done() for t in tasks) < 7:
        await asyncio.sleep(0)
    assert budget.reserved == 3 * per_call()
    backend.gate.set()
    results = await asyncio.gather(*tasks, return_exceptions=True)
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


async def test_the_cap_holds_for_many_calls_in_flight_with_a_long_input() -> None:
    """S1: before the bound on the input was reserved, 100 parallel calls of a long
    prompt (150,000 tokens each, cache writes at the long-prompt rate) spent nine times
    a limit of $1. Now what is reserved plus what is spent never passes the limit, and
    what is spent at the end does not either."""
    big = "ש" * 80_000  # 160,000 bytes: more tokens than the provider will report
    usage = Usage(input_tokens=0, output_tokens=100, cache_creation_tokens=150_000)

    class Held:
        provider = "held"
        capabilities = Capabilities(
            structured_output=True, tools=True, cache_hints=True, streaming=False
        )

        def __init__(self) -> None:
            self.sent = 0
            self.gate = asyncio.Event()

        async def send(self, request: LLMRequest, model: str) -> Reply:
            self.sent += 1
            await self.gate.wait()
            return scripted_reply(text="ok", usage=usage)

    backend, budget = Held(), _WatchedBudget(Decimal("1.00"))
    port = CallRunner(backend, default_model=HAIKU, budget=budget, sinks=[])
    request = make_request(messages=(Message(role="user", content=big),))
    tasks = [asyncio.create_task(port.complete(request)) for _ in range(100)]
    for _ in range(50):
        await asyncio.sleep(0)
    in_flight = backend.sent
    assert 0 < in_flight < 100  # the cap refused the rest while these were held
    assert budget.reserved <= budget.limit
    backend.gate.set()
    results = await asyncio.gather(*tasks, return_exceptions=True)
    assert sum(not isinstance(r, BaseException) for r in results) == in_flight
    assert all(
        isinstance(r, BudgetExceeded) for r in results if isinstance(r, BaseException)
    )
    assert budget.high_water <= budget.limit and budget.spent <= budget.limit
    assert budget.reserved == 0


def test_the_bound_on_the_input_counts_every_part_of_a_request_in_bytes() -> None:
    from aibos_api.modules.llm import (
        ProviderBlock,
        SystemBlock,
        TextBlock,
        ToolResultBlock,
        ToolSpec,
        ToolUseBlock,
    )
    from aibos_api.modules.llm.bounds import INPUT_OVERHEAD_TOKENS, input_token_bound

    bare = input_token_bound(
        make_request(messages=(Message(role="user", content="x"),))
    )
    assert bare == INPUT_OVERHEAD_TOKENS + 1
    # Hebrew is two bytes a letter: the bound counts bytes, not characters.
    assert input_token_bound(make_request()) == INPUT_OVERHEAD_TOKENS + len(
        "שלום".encode()
    )
    parts: dict[str, dict[str, Any]] = {
        "system": {"system": (SystemBlock(text="s" * 1000),)},
        "message": {"messages": (Message(role="user", content="m" * 1000),)},
        "blocks": {
            "messages": (
                Message(
                    role="assistant",
                    content=(
                        TextBlock(text="t" * 300),
                        ToolUseBlock(id="i", name="n", input={"k": "u" * 300}),
                        ProviderBlock(raw={"type": "thinking", "thinking": "p" * 300}),
                    ),
                ),
                Message(
                    role="user",
                    content=(ToolResultBlock(tool_use_id="i", content="r" * 300),),
                ),
            )
        },
        "tools": {
            "tools": (
                ToolSpec(
                    name="n", description="d" * 500, input_schema={"x": "q" * 500}
                ),
            )
        },
        "schema": {"output_model": Booking},
    }
    for name, given in parts.items():
        base = {"messages": (Message(role="user", content="x"),), **given}
        assert input_token_bound(make_request(**base)) > bare + 20, name
    # Text in a block counts as much as the same text in a message.
    assert (
        input_token_bound(make_request(**parts["blocks"]))
        >= INPUT_OVERHEAD_TOKENS + 1200
    )


def test_a_bound_over_the_long_prompt_threshold_reserves_at_the_long_rates() -> None:
    short = reservation_usd(HAIKU, 1000, 50_000)
    long = reservation_usd(HAIKU, 1000, 100_001)
    # 0.0025 for the output either way; the whole input at the cache-write rate of its
    # tier ($0.125 or $0.625 per million).
    assert short == Decimal("0.0025") + Decimal(50_000) * Decimal("0.125") / 1_000_000
    assert long == Decimal("0.0025") + Decimal(100_001) * Decimal("0.625") / 1_000_000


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
    sink = CollectingSink()
    fake = ScriptedLLM([scripted_reply(text="x")], sinks=[LogCallSink(), sink])
    await fake.complete(make_request(business_id=uuid4()))
    (line,) = [x for x in logged() if x["message"] == "llm call"]
    (record,) = sink.records
    assert json.loads(json.dumps(record.log_fields())) == {
        k: v for k, v in line.items() if k in record.log_fields()
    }


async def test_the_log_sink_alone_says_nothing_is_persisted(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("INFO")
    await ScriptedLLM([scripted_reply(text="a")]).complete(
        make_request(business_id=uuid4())
    )
    (line,) = [x for x in logged() if x["message"] == "llm call"]
    assert line["persisted"] is False


class _FakeSession:
    def __init__(self, scope: "_FakeScope") -> None:
        self._scope = scope

    async def execute(self, statement: object, params: dict[str, Any]) -> None:
        if self._scope.fail:
            raise RuntimeError("database is gone")
        self._scope.rows.append(params)


class _FakeScope:
    """A session scope that counts how often it is opened and what is written."""

    def __init__(self, *, fail: bool = False) -> None:
        self.opened = 0
        self.rows: list[dict[str, Any]] = []
        self.fail = fail

    def __call__(self) -> "_FakeScope":
        return self

    async def __aenter__(self) -> _FakeSession:
        self.opened += 1
        return _FakeSession(self)

    async def __aexit__(self, *exc: object) -> None:
        return None


async def test_the_database_sink_opens_nothing_for_a_call_without_a_business(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("INFO")
    scope = _FakeScope()
    port = ScriptedLLM(
        [scripted_reply(text="a"), scripted_reply(text="b")],
        sinks=persisting_sinks(cast(SessionScope, scope)),
    )
    await port.complete(make_request())  # no business
    assert scope.opened == 0 and scope.rows == []  # not even opened
    await port.complete(make_request(business_id=uuid4()))
    assert scope.opened == 1 and len(scope.rows) == 1
    lines = [x for x in logged() if x["message"] == "llm call"]
    assert [x["persisted"] for x in lines] == [False, True]
    assert not [x for x in logged() if x["message"] == "llm call sink failed"]


async def test_a_failed_write_logs_persisted_false_and_the_error(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("INFO")
    broken = cast(SessionScope, _FakeScope(fail=True))
    port = ScriptedLLM([scripted_reply(text="RESULT")], sinks=persisting_sinks(broken))
    response = await port.complete(make_request(business_id=uuid4()))
    assert response.text == "RESULT"
    lines = logged()
    (line,) = [x for x in lines if x["message"] == "llm call"]
    assert line["persisted"] is False
    (error,) = [x for x in lines if x["message"] == "llm call sink failed"]
    assert error["level"] == "ERROR" and error["sink"] == "PersistingCallSink"


class _BrokenSink:
    async def record(self, record: object) -> None:
        raise RuntimeError("database is gone")


async def test_a_failing_sink_hides_neither_the_result_nor_the_error(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("INFO")
    fake = ScriptedLLM(
        [scripted_reply(text="SECRET-REPLY"), ProviderUnavailable("down")],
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


# --- Q1: the cap counts what was already spent ---------------------------------------


async def test_budget_counts_settled_spend_against_the_limit() -> None:
    # Each call reserves $0.0025 (1000 tokens) and really costs $0.0006 (1000 in, 1000
    # out). After two calls $0.0012 is spent; a third reservation alone ($0.0025) fits
    # in $0.0034, but spent plus reservation ($0.0037) does not.
    usage = Usage(input_tokens=1000, output_tokens=1000)
    fake = ScriptedLLM(
        [scripted_reply(usage=usage) for _ in range(3)],
        budget=Budget(Decimal("0.0034")),
    )
    await fake.complete(make_request(max_tokens=1000))
    await fake.complete(make_request(max_tokens=1000))
    assert fake.budget.spent == Decimal("0.0012") and fake.budget.reserved == 0
    with pytest.raises(BudgetExceeded):
        await fake.complete(make_request(max_tokens=1000))
    assert len(fake.requests) == 2 and fake.remaining == 1  # the third sent nothing


# --- R1: a cancelled call is recorded and counts as spent ----------------------------


async def test_cancelled_calls_each_leave_a_record_and_stop_at_the_cap() -> None:
    backend = _GatedBackend()  # never opened: every call is cut off mid-flight
    budget = Budget(4 * per_call())  # room for four reservations
    sink = CollectingSink()
    port = CallRunner(backend, default_model=HAIKU, budget=budget, sinks=[sink])

    cut_off = refused = 0
    for _ in range(20):
        try:
            await asyncio.wait_for(port.complete(make_request(max_tokens=1000)), 0.001)
        except TimeoutError:
            cut_off += 1
        except BudgetExceeded:
            refused += 1
    assert (cut_off, refused) == (4, 16)  # the cap stops what cancellation used to free
    assert backend.sent == 4
    assert budget.spent == 4 * per_call() and budget.reserved == 0
    assert (
        sorted(r.outcome for r in sink.records)
        == ["budget_exceeded"] * 16 + ["cancelled"] * 4
    )
    cancelled = [r for r in sink.records if r.outcome == "cancelled"]
    assert all(r.cost_usd == per_call() for r in cancelled)  # the upper bound


async def test_a_cancelled_task_is_still_cancelled_and_logged(
    logged: Callable[[], list[dict[str, object]]],
) -> None:
    configure_logging("INFO")
    backend = _GatedBackend()
    port = CallRunner(backend, default_model=HAIKU, budget=Budget(Decimal(1)))
    task = asyncio.create_task(port.complete(make_request()))
    while backend.sent == 0:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.cancelled()
    (line,) = [x for x in logged() if x["message"] == "llm call"]
    assert line["outcome"] == "cancelled" and line["input_tokens"] == 0
    assert port.budget.reserved == 0 and port.budget.spent > 0


async def test_a_cancel_while_a_sink_waits_still_ends_cancelled() -> None:
    class SlowSink:
        async def record(self, record: object) -> None:
            await asyncio.sleep(10)

    backend = _GatedBackend()
    port = CallRunner(
        backend, default_model=HAIKU, budget=Budget(Decimal(1)), sinks=[SlowSink()]
    )
    task = asyncio.create_task(port.complete(make_request()))
    while backend.sent == 0:
        await asyncio.sleep(0)
    task.cancel()
    await asyncio.sleep(0)
    task.cancel()  # a second cancel lands inside the sink: no hang, still cancelled
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 1)


async def test_a_cancel_while_the_cost_row_is_written_waits_for_it_then_cancels() -> (
    None
):
    """C7: the write of the record is shielded and the cancel is re-raised after it.
    Before, the cancel was swallowed inside the sink loop: the row was lost, the turn
    carried on and a second model call was paid."""
    started, written = asyncio.Event(), asyncio.Event()

    class SlowSink:
        async def record(self, record: object) -> None:
            started.set()
            await asyncio.sleep(0.2)
            written.set()

    port = ScriptedLLM([scripted_reply(text="ok")], sinks=[SlowSink()])
    task = asyncio.create_task(port.complete(make_request()))
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.cancelled()
    assert written.is_set()  # the row was written before the cancel went on
    assert port.budget.reserved == 0


# --- Q7: a backend bug is recorded as internal_error ---------------------------------


class _BrokenBackend:
    provider = "broken"
    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=False
    )

    async def send(self, request: LLMRequest, model: str) -> Reply:
        raise RuntimeError("a bug in the adapter")


async def test_a_backend_bug_is_an_internal_error_and_frees_the_reservation() -> None:
    sink = CollectingSink()
    port = CallRunner(
        _BrokenBackend(), default_model=HAIKU, budget=Budget(Decimal(1)), sinks=[sink]
    )
    with pytest.raises(RuntimeError, match="a bug"):
        await port.complete(make_request())
    (record,) = sink.records
    assert record.outcome == "internal_error" and record.cost_usd == 0
    assert port.budget.reserved == 0 and port.budget.spent == 0


# --- Q8: a failing sink does not starve the next one ---------------------------------


async def test_a_failing_first_sink_still_lets_the_later_sinks_see_the_record() -> None:
    kept = CollectingSink()
    fake = ScriptedLLM(
        [scripted_reply(text="x")], sinks=[_BrokenSink(), _BrokenSink(), kept]
    )
    await fake.complete(make_request())
    assert [r.outcome for r in kept.records] == ["ok"]


# --- E2: what a caller (T108) can read without a sink --------------------------------


async def test_the_response_and_the_errors_carry_latency_usage_and_cost() -> None:
    usage = Usage(input_tokens=1000, output_tokens=200)
    fake = ScriptedLLM(
        [
            scripted_reply(text="ok", usage=usage),
            scripted_reply(stop_reason="refusal", usage=usage),
            scripted_reply(stop_reason="max_tokens", usage=usage),
            scripted_reply(text="not json", usage=usage),
        ]
    )
    response = await fake.complete(make_request(prompt_version="p-7"))
    assert response.prompt_version == "p-7"
    assert isinstance(response.latency_ms, int) and response.latency_ms >= 0
    for error_type in (ModelRefused, OutputTruncated):
        with pytest.raises(error_type) as raised:
            await fake.complete(make_request())
        assert raised.value.usage == usage
        assert raised.value.cost_usd == Decimal("0.0002")
    with pytest.raises(InvalidOutput) as invalid:
        await fake.complete(make_request(output_model=Booking))
    assert invalid.value.usage == usage and invalid.value.cost_usd == Decimal("0.0002")
    assert invalid.value.__cause__ is None and invalid.value.__context__ is None
    # an error that came before any answer has no usage and costs nothing
    assert ProviderUnavailable("x").usage is None
    assert ProviderUnavailable("x").cost_usd == 0


async def test_the_collecting_sink_is_in_the_module_and_keeps_order() -> None:
    sink = CollectingSink()
    fake = ScriptedLLM(
        [scripted_reply(text="a"), ProviderUnavailable("down")], sinks=[sink]
    )
    await fake.complete(make_request(purpose="eval:case-1"))
    with pytest.raises(ProviderUnavailable):
        await fake.complete(make_request(purpose="eval:case-2"))
    assert [(r.purpose, r.outcome) for r in sink.records] == [
        ("eval:case-1", "ok"),
        ("eval:case-2", "unavailable"),
    ]


def test_a_reply_without_usage_is_an_error_not_an_invented_cost() -> None:
    with pytest.raises(TypeError):
        Reply(text="x")  # type: ignore[call-arg]


# --- S4: what the port accepts is what the table accepts -----------------------------


def test_request_bounds_match_the_llm_calls_columns() -> None:
    make_request(purpose="p" * 128, prompt_version="v" * 128, model="m" * 128)
    for field in ("purpose", "prompt_version", "model"):
        with pytest.raises(ValidationError):
            make_request(**{field: "x" * 129})


def test_every_outcome_satisfies_the_tables_outcome_check() -> None:
    migration = (
        Path(__file__).resolve().parents[4]
        / "supabase/migrations/20261201165423_llm_calls.sql"
    ).read_text(encoding="utf-8")
    assert (
        "outcome ~ '^[a-z][a-z_]*$'" in migration
        and "char_length(outcome) <= 64" in migration
    )
    pattern = re.compile(r"^[a-z][a-z_]*$")
    outcomes = get_args(Outcome)
    assert "cancelled" in outcomes and "ok" in outcomes
    assert all(pattern.fullmatch(o) and len(o) <= 64 for o in outcomes)


async def test_provider_strings_are_cut_to_the_column_bounds() -> None:
    sink = CollectingSink()
    fake = ScriptedLLM(
        [scripted_reply(model="m" * 500, request_id="r" * 500, stop_reason="s" * 500)],
        sinks=[sink],
    )
    with pytest.raises(InvalidOutput):  # an unknown stop reason is not an answer
        await fake.complete(make_request())
    (record,) = sink.records
    assert len(record.reported_model or "") == 128
    assert len(record.provider_request_id or "") == 128
    assert len(record.stop_reason or "") == 64


# --- T105: one port and one budget per process, one sink per turn ------------------


async def test_a_copy_with_other_sinks_shares_the_script_and_the_budget() -> None:
    first, second = CollectingSink(), CollectingSink()
    port = ScriptedLLM([scripted_reply("a"), scripted_reply("b")], sinks=[first])
    copy = port.with_sinks([second])
    await port.complete(make_request())
    await copy.complete(make_request())
    # Each call reached only its own port's sink; the script and the requests it saw
    # are one; what the copy spent is on the original's budget.
    assert [r.purpose for r in first.records] == ["test"]
    assert [r.purpose for r in second.records] == ["test"]
    assert len(port.requests) == 2 and port.remaining == 0
    records = first.records + second.records
    assert port.budget.spent == sum(r.cost_usd for r in records)
    assert copy.budget is port.budget


async def test_a_bug_after_a_stream_began_settles_the_full_reservation() -> None:
    """The port's promise for a stream that fails after the provider began to answer
    holds for any exception, not only an `LLMError`: what was generated is unknown."""

    class BuggyStream:
        provider = "buggy"
        capabilities = Capabilities(
            structured_output=True, tools=True, cache_hints=True, streaming=True
        )

        async def send(self, request: LLMRequest, model: str) -> Reply:
            raise AssertionError

        async def stream(self, request: LLMRequest, model: str, sink: Any) -> Reply:
            sink.begun()
            raise RuntimeError("a bug after the first byte")

    sink = CollectingSink()
    port = CallRunner(
        BuggyStream(), default_model=HAIKU, budget=Budget(Decimal(1)), sinks=[sink]
    )

    async def ignore(piece: str) -> None:
        return None

    with pytest.raises(RuntimeError):
        await port.stream(make_request(), ignore)
    (record,) = sink.records
    assert record.outcome == "internal_error"
    assert record.cost_usd == per_call(200)
    assert port.budget.spent == per_call(200)

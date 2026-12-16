"""The platform cap in `LLMPort` (T323, ADR-039): spend is read, not remembered.

A fake reader stands for `private.platform_llm_spend`: a ledger the sinks write to, as
`llm_calls` is written. The database function itself is proved in
`tests/tenant-isolation/test_platform_spend.py`, the cap over a real database in
`tests/integration/test_spend_caps.py`.
"""

import asyncio
import logging
import uuid
from decimal import Decimal

import pytest
from aibos_api.modules.llm import (
    Budget,
    BudgetExceeded,
    CollectingSink,
    LLMCallRecord,
    LLMError,
    LLMRequest,
    PlatformCapReached,
    PlatformSpendGate,
    ProviderUnavailable,
    Reply,
    ScriptedLLM,
    SpendCheckFailed,
    build_claude_port,
    cost_usd,
    scripted_reply,
)
from aibos_api.modules.llm.budget import request_reservation_usd
from aibos_api.modules.llm.port import Capabilities
from aibos_api.modules.llm.runner import CallRunner, StreamSink
from aibos_api.modules.llm.settings import LLMSettings
from pydantic import SecretStr

from .support import make_request

pytestmark = pytest.mark.anyio

HAIKU = "claude-haiku-5-5"
WINDOW = 86400


class Ledger:
    """What `llm_calls` holds: it is the reader, and its sink is the database sink."""

    def __init__(self) -> None:
        self.rows: list[LLMCallRecord] = []
        self.reads: list[int] = []
        self.fail: Exception | None = None
        self.hold: asyncio.Event | None = None
        self.snapshot_then_wait = False

    def total(self) -> Decimal:
        return sum((r.cost_usd for r in self.rows), Decimal(0))

    async def spent(self, window_seconds: int) -> Decimal:
        self.reads.append(window_seconds)
        if self.fail is not None:
            raise self.fail
        value = self.total()
        if self.hold is not None:
            await self.hold.wait()
        return value

    async def record(self, record: LLMCallRecord) -> None:
        self.rows.append(record)

    def seed(self, cost: Decimal) -> LLMCallRecord:
        """A row of another business, as `postgres` would write it."""
        row = LLMCallRecord(
            provider="x",
            requested_model=HAIKU,
            reported_model=None,
            prompt_version="v",
            purpose="seed",
            business_id=uuid.uuid4(),
            conversation_id=None,
            input_tokens=0,
            output_tokens=0,
            cache_read_tokens=0,
            cache_creation_tokens=0,
            cost_usd=cost,
            latency_ms=0,
            outcome="ok",
            stop_reason=None,
            provider_request_id=None,
        )
        self.rows.append(row)
        return row


def reservation(**overrides: object) -> Decimal:
    return request_reservation_usd(HAIKU, make_request(**overrides))


def gate_for(ledger: Ledger, cap: Decimal) -> PlatformSpendGate:
    return PlatformSpendGate(ledger, cap_usd=cap, window_seconds=WINDOW)


def port_for(
    ledger: Ledger, cap: Decimal, *replies: Reply | LLMError
) -> tuple[ScriptedLLM, PlatformSpendGate, CollectingSink]:
    gate = gate_for(ledger, cap)
    sink = CollectingSink()
    port = ScriptedLLM(list(replies), platform=gate, sinks=[ledger, sink])
    return port, gate, sink


class Slow:
    """A backend that answers after `gate` opens, counting what it was sent."""

    provider = "slow"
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


async def test_a_call_under_the_cap_runs_and_reads_the_window_it_was_given() -> None:
    ledger = Ledger()
    port, gate, _ = port_for(ledger, Decimal("1.00"), scripted_reply(text="hej"))
    assert (await port.complete(make_request())).text == "hej"
    assert ledger.reads == [WINDOW]
    assert gate.in_flight == 0


async def test_a_call_that_would_pass_the_cap_is_refused_before_the_provider() -> None:
    ledger = Ledger()
    ledger.seed(Decimal("0.9999"))
    port, gate, sink = port_for(ledger, Decimal("1.00"), scripted_reply(text="never"))
    with pytest.raises(PlatformCapReached):
        await port.complete(make_request(business_id=uuid.uuid4()))
    assert port.requests == [] and port.remaining == 1  # nothing was sent
    assert [r.outcome for r in sink.records] == ["budget_exceeded"]
    assert sink.records[0].cost_usd == 0
    assert gate.in_flight == 0
    # A platform refusal is a `BudgetExceeded`: every path that ends a refused call
    # `budget_exhausted` ends this one the same way.
    assert issubclass(PlatformCapReached, BudgetExceeded)


async def test_a_later_call_of_a_turn_passes_the_cap_but_is_reserved_and_counted() -> (
    None
):
    """M1: only the call that opens a turn is refused; a turn that began is finished."""
    ledger = Ledger()
    ledger.seed(Decimal("0.9999"))
    port, gate, sink = port_for(
        ledger, Decimal("1.00"), scripted_reply(text="late"), scripted_reply()
    )
    reads = len(ledger.reads)
    assert (await port.complete(make_request(opens_turn=False))).text == "late"
    assert len(ledger.reads) == reads  # no read for a later call
    assert [r.outcome for r in sink.records] == ["ok"] and gate.in_flight == 0
    with pytest.raises(PlatformCapReached):  # the next turn's opener meets the cap
        await port.complete(make_request())
    assert port.remaining == 1


async def test_a_later_call_in_flight_counts_against_the_next_opener() -> None:
    ledger = Ledger()
    backend = Slow()
    gate = gate_for(ledger, reservation() * 2 - Decimal("0.0000001"))
    port = CallRunner(backend, default_model=HAIKU, platform=gate, sinks=[ledger])
    later = asyncio.create_task(port.complete(make_request(opens_turn=False)))
    while backend.sent < 1:
        await asyncio.sleep(0)
    assert gate.in_flight == reservation()
    with pytest.raises(PlatformCapReached):
        await port.complete(make_request())
    backend.gate.set()
    await later
    assert gate.in_flight == 0


async def test_the_refusal_logs_one_error_line_with_ids_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ledger = Ledger()
    ledger.seed(Decimal("2.00"))
    port, _, _ = port_for(ledger, Decimal("1.00"))
    business = uuid.uuid4()
    with (
        caplog.at_level(logging.ERROR, logger="aibos_api.modules.llm"),
        pytest.raises(PlatformCapReached),
    ):
        await port.complete(
            make_request(business_id=business, purpose="receptionist_turn")
        )
    lines = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(lines) == 1
    fields = lines[0].fields  # type: ignore[attr-defined]
    assert fields == {
        "reason": "PlatformCapReached",
        "business_id": str(business),
        "purpose": "receptionist_turn",
    }
    assert "שלום" not in repr(lines[0].__dict__)


async def test_the_cap_counts_this_calls_reservation() -> None:
    ledger = Ledger()
    one = reservation()
    ledger.seed(Decimal(1) - one + Decimal("0.0000001"))
    port, _, _ = port_for(ledger, Decimal(1), scripted_reply())
    with pytest.raises(PlatformCapReached):
        await port.complete(make_request())
    ledger.rows.clear()
    ledger.seed(Decimal(1) - one)  # exactly room for the reservation
    assert (await port.complete(make_request())).text == ""


async def test_a_zero_cap_refuses_every_call() -> None:
    port, _, _ = port_for(Ledger(), Decimal(0), scripted_reply())
    with pytest.raises(PlatformCapReached):
        await port.complete(make_request())


async def test_calls_in_flight_count_until_their_row_is_written() -> None:
    """The reservation is held until the `llm_calls` row exists (a slow sink), so a call
    that finished is counted in the database or in flight, never in neither."""
    ledger = Ledger()
    backend = Slow()
    row_may_land = asyncio.Event()

    class SlowSink:
        async def record(self, record: LLMCallRecord) -> None:
            await row_may_land.wait()
            await ledger.record(record)

    gate = gate_for(ledger, Decimal("1.00"))
    port = CallRunner(backend, default_model=HAIKU, platform=gate, sinks=[SlowSink()])
    task = asyncio.create_task(port.complete(make_request()))
    while backend.sent < 1:
        await asyncio.sleep(0)
    assert gate.in_flight == reservation()  # in flight: the provider is working
    backend.gate.set()
    for _ in range(20):
        await asyncio.sleep(0)
    assert not task.done()  # the call is answered, its row is not written
    assert gate.in_flight == reservation() and ledger.total() == 0
    row_may_land.set()
    await task
    assert gate.in_flight == 0 and ledger.total() > 0


async def test_a_failing_sink_still_releases_the_reservation() -> None:
    class Broken:
        async def record(self, record: LLMCallRecord) -> None:
            raise RuntimeError("the write failed")

    gate = gate_for(Ledger(), Decimal("1.00"))
    port = ScriptedLLM([scripted_reply()], platform=gate, sinks=[Broken()])
    await port.complete(make_request())
    assert gate.in_flight == 0


async def test_a_call_that_ended_while_the_sum_was_read_is_not_missed() -> None:
    """The sum is read (the first call's row is not in it), the first call ends and
    writes its row, and the reservation check follows: that call is counted again from
    its reservation, so the cap is never passed by what the read missed. Without it the
    second call would see only its own reservation and run, and the platform would have
    spent the first call's cost beyond the cap."""
    ledger = Ledger()
    backend = Slow()
    first_cost = cost_usd(HAIKU, scripted_reply().usage)
    gate = gate_for(ledger, reservation() + first_cost / 2)
    first = CallRunner(backend, default_model=HAIKU, platform=gate, sinks=[ledger])
    one = asyncio.create_task(first.complete(make_request()))
    while backend.sent < 1:
        await asyncio.sleep(0)
    ledger.hold = asyncio.Event()
    second = ScriptedLLM([scripted_reply()], platform=gate, sinks=[ledger])
    two = asyncio.create_task(second.complete(make_request()))
    for _ in range(5):
        await asyncio.sleep(0)
    assert len(ledger.reads) == 2  # the second call is held inside its read
    backend.gate.set()
    await one
    ledger.hold.set()
    with pytest.raises(PlatformCapReached):
        await two
    assert gate.in_flight == 0


async def test_forty_concurrent_calls_of_ten_businesses_never_pass_the_cap() -> None:
    ledger = Ledger()
    backend = Slow()
    room = 12
    gate = gate_for(ledger, reservation() * room)
    high_water = Decimal(0)

    class Watching:
        """Spent plus reserved at the moment a row lands."""

        async def record(self, record: LLMCallRecord) -> None:
            nonlocal high_water
            # Before the row lands: spent plus reserved, this call's reservation still
            # held (it is released once the row is written).
            high_water = max(high_water, ledger.total() + gate.in_flight)
            await ledger.record(record)

    port = CallRunner(backend, default_model=HAIKU, platform=gate, sinks=[Watching()])
    businesses = [uuid.uuid4() for _ in range(10)]
    tasks = [
        asyncio.create_task(port.complete(make_request(business_id=businesses[n % 10])))
        for n in range(40)
    ]
    async with asyncio.timeout(5):  # a regression fails here, not at the job's limit
        while backend.sent < room or sum(t.done() for t in tasks) < 40 - room:
            await asyncio.sleep(0)
    assert gate.in_flight == reservation() * room and gate.in_flight <= gate.cap
    backend.gate.set()
    results = await asyncio.gather(*tasks, return_exceptions=True)
    assert sum(not isinstance(r, BaseException) for r in results) == room
    assert all(
        isinstance(r, PlatformCapReached)
        for r in results
        if isinstance(r, BaseException)
    )
    assert backend.sent == room
    assert high_water <= gate.cap and ledger.total() <= gate.cap
    assert gate.in_flight == 0


async def test_two_ports_over_one_database_see_what_the_other_spent() -> None:
    """A restart, or the API and the worker: nothing is remembered in the process."""
    ledger = Ledger()
    cap = reservation() * 2 + Decimal("0.0001")
    api, _, _ = port_for(ledger, cap, scripted_reply(), scripted_reply())
    await api.complete(make_request())
    spent_by_api = ledger.total()
    assert 0 < spent_by_api < reservation()
    worker, _, _ = port_for(ledger, cap, scripted_reply(), scripted_reply())
    seeded = ledger.seed(cap - spent_by_api - reservation() + Decimal("0.0000001"))
    with pytest.raises(PlatformCapReached):  # the worker sees the API's row
        await worker.complete(make_request())
    ledger.rows.remove(seeded)  # (the seeded row leaves the window)
    await worker.complete(make_request())  # a "restart" needs no memory to run again


async def test_a_sum_that_cannot_be_read_refuses_the_call_before_the_provider(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ledger = Ledger()
    ledger.fail = ConnectionError("db down: postgresql://user:secret@host/db")
    port, gate, sink = port_for(ledger, Decimal("1.00"), scripted_reply())
    with (
        caplog.at_level(logging.ERROR, logger="aibos_api.modules.llm"),
        pytest.raises(SpendCheckFailed) as refused,
    ):
        await port.complete(make_request(business_id=uuid.uuid4()))
    assert port.requests == [] and port.remaining == 1
    assert not issubclass(
        SpendCheckFailed, BudgetExceeded
    )  # a failure, not "no budget"
    assert [r.outcome for r in sink.records] == ["spend_check_failed"]
    assert sink.records[0].cost_usd == 0 and gate.in_flight == 0
    assert "secret" not in str(refused.value) and refused.value.__cause__ is None
    assert "secret" not in repr([r.__dict__ for r in caplog.records])
    ledger.fail = None  # the database is back: the next call runs, no restart
    assert (await port.complete(make_request())).text == ""


async def test_a_sum_that_never_answers_is_the_readers_own_deadline_not_a_hang() -> (
    None
):
    class Dead:
        async def spent(self, window_seconds: int) -> Decimal:
            raise TimeoutError

    gate = PlatformSpendGate(Dead(), cap_usd=Decimal(1), window_seconds=WINDOW)
    port = ScriptedLLM([scripted_reply()], platform=gate)
    with pytest.raises(SpendCheckFailed):
        await port.complete(make_request())


async def test_a_cancel_while_the_sum_is_read_spends_and_records_nothing() -> None:
    ledger = Ledger()
    ledger.hold = asyncio.Event()
    port, gate, sink = port_for(ledger, Decimal("1.00"), scripted_reply())
    task = asyncio.create_task(port.complete(make_request()))
    for _ in range(5):
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert sink.records == [] and ledger.rows == []
    assert gate.in_flight == 0 and port.requests == []


async def test_a_cancel_after_the_reservation_spends_it_in_full_and_releases_it() -> (
    None
):
    ledger = Ledger()
    backend = Slow()
    gate = gate_for(ledger, Decimal("1.00"))
    sink = CollectingSink()
    port = CallRunner(backend, default_model=HAIKU, platform=gate, sinks=[ledger, sink])
    task = asyncio.create_task(port.complete(make_request()))
    while backend.sent < 1:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert [r.outcome for r in sink.records] == ["cancelled"]
    assert ledger.total() == reservation() and gate.in_flight == 0


async def test_a_copy_of_the_port_shares_the_gate() -> None:
    ledger = Ledger()
    port, gate, _ = port_for(ledger, Decimal("1.00"))
    copy = port.with_sinks([ledger])
    assert isinstance(copy, CallRunner) and copy.platform is gate


async def test_a_failed_call_spends_nothing_and_releases() -> None:
    ledger = Ledger()
    port, gate, _ = port_for(ledger, Decimal("1.00"), ProviderUnavailable("down"))
    with pytest.raises(ProviderUnavailable):
        await port.complete(make_request())
    assert gate.in_flight == 0 and ledger.total() == 0


def test_a_real_process_port_holds_no_lifetime_budget() -> None:
    gate = gate_for(Ledger(), Decimal(1))
    port = build_claude_port(
        LLMSettings(anthropic_api_key=SecretStr("sk-ant-test-not-real")), platform=gate
    )
    assert port.platform is gate
    with pytest.raises(LookupError):
        _ = port.budget
    # A script run (recording, eval, test) still has its own.
    script = build_claude_port(
        LLMSettings(anthropic_api_key=SecretStr("sk-ant-test-not-real"))
    )
    assert isinstance(script.budget, Budget) and script.platform is None


def test_a_port_needs_exactly_one_of_a_budget_and_a_platform_cap() -> None:
    backend = Slow()
    with pytest.raises(ValueError):
        CallRunner(backend, default_model=HAIKU)
    with pytest.raises(ValueError):
        CallRunner(
            backend,
            default_model=HAIKU,
            budget=Budget(Decimal(1)),
            platform=gate_for(Ledger(), Decimal(1)),
        )
    with pytest.raises(ValueError):
        gate_for(Ledger(), Decimal(-1))


class Streams:
    """A streaming backend with one scripted way to end."""

    provider = "streams"
    capabilities = Capabilities(
        structured_output=True, tools=True, cache_hints=True, streaming=True
    )

    def __init__(self, ending: str) -> None:
        self.ending = ending

    async def send(self, request: LLMRequest, model: str) -> Reply:
        if self.ending == "crash":
            raise RuntimeError("a bug of ours")
        return scripted_reply(text="ok")

    async def stream(self, request: LLMRequest, model: str, sink: StreamSink) -> Reply:
        if self.ending == "crash":
            raise RuntimeError("a bug of ours")
        if self.ending == "before":
            raise ProviderUnavailable("down before the answer began")
        sink.begun()
        await sink.text("hej")
        if self.ending == "broken":
            raise ProviderUnavailable("the connection broke mid-answer")
        return scripted_reply(text="hej")


@pytest.mark.parametrize(
    ("ending", "raises"),
    [
        ("whole", None),
        ("before", ProviderUnavailable),
        ("broken", ProviderUnavailable),
        ("crash", RuntimeError),
        ("on_text", ValueError),
    ],
)
async def test_no_ending_of_a_streamed_call_leaves_a_reservation_held(
    ending: str, raises: type[Exception] | None
) -> None:
    """T323 review Q5: a leaked reservation shrinks the platform cap for every business
    until a restart, so every way a call can end gives its reservation back, after its
    row is written."""
    ledger = Ledger()
    gate = gate_for(ledger, Decimal("1.00"))
    sink = CollectingSink()
    port = CallRunner(
        Streams(ending), default_model=HAIKU, platform=gate, sinks=[ledger, sink]
    )

    async def on_text(piece: str) -> None:
        if ending == "on_text":
            raise ValueError("the caller's callback failed")

    if raises is None:
        assert (await port.stream(make_request(), on_text)).text == "hej"
    else:
        with pytest.raises(raises):
            await port.stream(make_request(), on_text)
    assert gate.in_flight == 0 and len(sink.records) == 1  # one row, nothing held
    # a call that failed AFTER the provider began is spent in full; before it, nothing
    full = reservation()
    if ending in ("broken", "on_text"):
        assert ledger.total() == full
    elif ending == "whole":
        assert 0 < ledger.total() < full
    else:
        assert ledger.total() == 0

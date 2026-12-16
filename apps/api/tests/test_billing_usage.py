"""The usage ledger's writer, without a database (T453): what it refuses before any
SQL, and that a customer's conversation is the only kind that reaches the insert. The
rows, the transactions and the three call sites are
`tests/integration/test_billing_usage.py`."""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from aibos_api.modules.billing.catalog import load_catalog
from aibos_api.modules.billing.usage import (
    BOOKING_CONFIRMED,
    MAX_QUANTITY,
    OWNER_CHANNELS,
    RECEPTIONIST_TURN,
    SOURCE_BOOKING,
    SOURCE_CHANNEL_MESSAGE,
    SOURCE_CONVERSATION_TURN,
    WHATSAPP_OUTBOUND_PART,
    UnknownMetric,
    UsageRefused,
    record_chat_usage,
    record_chat_usage_kept,
    record_usage,
    usage_totals,
)

BUSINESS = uuid.uuid4()
CHAT = uuid.uuid4()


class _Session:
    """Answers the conversation's channel and counts the inserts."""

    def __init__(self, channel: str | None, rowcount: int = 1) -> None:
        self.channel, self.rowcount = channel, rowcount
        self.inserts: list[dict[str, Any]] = []

    async def execute(self, statement: Any, params: dict[str, Any]) -> Any:
        if "from public.conversations" in str(statement):
            return SimpleNamespace(scalar_one_or_none=lambda: self.channel)
        self.inserts.append(params)
        return SimpleNamespace(rowcount=self.rowcount)


def test_the_three_metrics_the_call_sites_record_are_catalog_metrics() -> None:
    codes = {m.code for m in load_catalog().metrics}
    assert {WHATSAPP_OUTBOUND_PART, RECEPTIONIST_TURN, BOOKING_CONFIRMED} <= codes
    assert OWNER_CHANNELS == {"playground", "simulation"}


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("metric", "quantity", "kind", "source", "error"),
    [
        ("not.a.metric", 1, "booking", "k", UnknownMetric),  # not in the catalog
        (BOOKING_CONFIRMED, 0, "booking", "k", UsageRefused),  # a unit is at least one
        (BOOKING_CONFIRMED, -1, "booking", "k", UsageRefused),
        (BOOKING_CONFIRMED, MAX_QUANTITY + 1, "booking", "k", UsageRefused),
        (BOOKING_CONFIRMED, True, "booking", "k", UsageRefused),  # a bool is no count
        (BOOKING_CONFIRMED, 1.0, "booking", "k", UsageRefused),
        (BOOKING_CONFIRMED, 1, "Booking", "k", UsageRefused),  # a lower-case word
        (BOOKING_CONFIRMED, 1, "booking", "", UsageRefused),  # a source is named
        (BOOKING_CONFIRMED, 1, "booking", "k" * 129, UsageRefused),
    ],
)
async def test_what_the_ledger_would_not_hold_is_refused_before_any_sql(
    metric: str, quantity: Any, kind: str, source: str, error: type[Exception]
) -> None:
    session = _Session("whatsapp")
    with pytest.raises(error):
        await record_usage(session, BUSINESS, metric, quantity, kind, source)  # type: ignore[arg-type]
    with pytest.raises(error):
        await record_chat_usage(
            session,  # type: ignore[arg-type]
            BUSINESS,
            CHAT,
            metric,
            quantity,
            kind,
            source,
        )
    assert session.inserts == []


@pytest.mark.anyio
async def test_the_writer_says_whether_it_wrote_or_found_the_source_already_there() -> (
    None
):
    first, again = _Session("whatsapp", 1), _Session("whatsapp", 0)
    args = (BUSINESS, BOOKING_CONFIRMED, 1, SOURCE_BOOKING, "key")
    assert await record_usage(first, *args) is True  # type: ignore[arg-type]
    assert await record_usage(again, *args) is False  # type: ignore[arg-type]
    assert first.inserts == [
        {
            "b": BUSINESS,
            "metric": BOOKING_CONFIRMED,
            "quantity": 1,
            "kind": SOURCE_BOOKING,
            "source": "key",
        }
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("channel", ["playground", "simulation", None])
async def test_the_owners_tools_and_a_missing_conversation_issue_no_insert(
    channel: str | None,
) -> None:
    """The owner's session may not insert at all, so the statement is not even sent."""
    session = _Session(channel)
    wrote = await record_chat_usage(
        session,  # type: ignore[arg-type]
        BUSINESS,
        CHAT,
        RECEPTIONIST_TURN,
        1,
        SOURCE_CONVERSATION_TURN,
        f"{CHAT}:1",
    )
    assert wrote is False and session.inserts == []


@pytest.mark.anyio
async def test_a_customers_conversation_reaches_the_insert() -> None:
    session = _Session("whatsapp")
    assert await record_chat_usage(
        session,  # type: ignore[arg-type]
        BUSINESS,
        CHAT,
        WHATSAPP_OUTBOUND_PART,
        1,
        SOURCE_CHANNEL_MESSAGE,
        "row",
    )
    assert [i["source"] for i in session.inserts] == ["row"]


@pytest.mark.anyio
async def test_a_period_is_two_aware_instants() -> None:
    naive = datetime(2027, 1, 1)
    aware = datetime(2027, 2, 1, tzinfo=UTC)
    for start, end in ((naive, aware), (aware, naive)):
        with pytest.raises(UsageRefused):
            await usage_totals(_Session(None), BUSINESS, start, end)  # type: ignore[arg-type]


class _Savepointed(_Session):
    """A session that keeps count of the savepoints it opened and rolled back."""

    def __init__(self, channel: str | None, fail: bool = False) -> None:
        super().__init__(channel)
        self.fail, self.opened, self.rolled_back = fail, 0, 0

    @asynccontextmanager
    async def begin_nested(self) -> AsyncIterator[None]:
        self.opened += 1
        try:
            yield
        except BaseException:
            self.rolled_back += 1
            raise

    async def execute(self, statement: Any, params: dict[str, Any]) -> Any:
        if self.fail and "usage_events" in str(statement):
            raise RuntimeError("permission denied for table usage_events")
        return await super().execute(statement, params)


@pytest.mark.anyio
async def test_a_kept_write_is_in_a_savepoint_and_a_fault_is_logged_not_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ok = _Savepointed("whatsapp")
    assert await record_chat_usage_kept(
        ok,  # type: ignore[arg-type]
        BUSINESS,
        CHAT,
        BOOKING_CONFIRMED,
        1,
        SOURCE_BOOKING,
        "k",
    )
    assert (ok.opened, ok.rolled_back, len(ok.inserts)) == (1, 0, 1)
    broken = _Savepointed("whatsapp", fail=True)
    with caplog.at_level("ERROR"):
        written = await record_chat_usage_kept(
            broken,  # type: ignore[arg-type]
            BUSINESS,
            CHAT,
            BOOKING_CONFIRMED,
            1,
            SOURCE_BOOKING,
            "k",
        )
    assert written is False and (broken.opened, broken.rolled_back) == (1, 1)
    (record,) = caplog.records
    fields = record.fields  # type: ignore[attr-defined]
    assert fields["error"] == "RuntimeError" and fields["business_id"] == str(BUSINESS)
    # An argument the ledger would refuse is a fault too, never an exception here.
    assert not await record_chat_usage_kept(
        _Savepointed("whatsapp"),  # type: ignore[arg-type]
        BUSINESS,
        CHAT,
        "not.a.metric",
        1,
        SOURCE_BOOKING,
        "k",
    )

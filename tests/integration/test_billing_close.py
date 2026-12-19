"""The period close, the adjustments and the preview's inputs on a throwaway database
(T455, ADR-040). The close runs as the job principal (`business_scope`), with the clock
passed in, so no test depends on the wall clock. THROWAWAY ONLY. The grants of the job
role are the tenant-isolation suite's; the lookup's contract is too.
"""

import asyncio
import json
import logging
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
import pytest
from aibos_api.core.db import create_session_factory
from aibos_api.core.jobs.port import JobId, execute_job
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.modules.billing import statements as statements_module
from aibos_api.modules.billing.adjustments import (
    AdjustmentRefused,
    add_adjustment,
    pending_adjustments,
)
from aibos_api.modules.billing.catalog import Catalog, load_catalog
from aibos_api.modules.billing.periods import Cycle, period_number
from aibos_api.modules.billing.rating import Adjustment, PinnedItem, Trial, rate
from aibos_api.modules.billing.statements import (
    CloseResult,
    PeriodSources,
    close_period,
    close_period_now,
    list_statements,
    preview,
)
from aibos_api.modules.billing.subscriptions import Status, start_trial, transition
from aibos_workers import worker
from aibos_workers.billing import BILLING_CLOSE
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_billing_subscription import (
    Api,
    Billing,
    api,
    api_engine,
    billing,
    engine,
)
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    worker_engine,
)
from tests.integration.test_channel_tables import built, throwaway
from tests.support.throwaway_db import JobPrincipal, login_connection

__all__ = ["api", "api_engine", "billing", "built", "engine", "throwaway"]

pytestmark = pytest.mark.anyio

PLAN = "plan.placeholder.monthly.ils.v1"
ADDON = "addon.placeholder-booking.monthly.ils.v1"
ANCHOR = date(2027, 1, 10)
# Asia/Jerusalem is UTC+2 until the end of March 2027. The trial is 14 days: it ends at
# local midnight of 24 January, and period 0 ends at local midnight of 10 February.
TRIAL_END = datetime(2027, 1, 23, 22, 0, tzinfo=UTC)
END_0 = datetime(2027, 2, 9, 22, 0, tzinfo=UTC)
END_1 = datetime(2027, 3, 9, 22, 0, tzinfo=UTC)
AFTER_0 = END_0 + timedelta(hours=5)
AFTER_1 = END_1 + timedelta(hours=5)
PARTS = "whatsapp.outbound_part"
TURNS = "receptionist.turn"
BOOKINGS = "booking.confirmed"


def put_usage(
    b: Billing, metric: str, quantity: int, at: datetime, source: str, kind: str = "t"
) -> None:
    """A ledger row at an exact instant (the database's clock would be the test's)."""
    b.target.sql(
        "insert into public.usage_events (business_id, metric, quantity, source_kind, "
        f"source_id, recorded_at) values ('{b.business}', '{metric}', {quantity}, "
        f"'{kind}', '{source}', '{at.isoformat()}')"
    )


async def close(b: Billing, now: datetime, sources: Any = None) -> CloseResult:
    async with b.scope(b.business) as session:
        return await close_period(session, b.business, now, sources=sources)


def statements(b: Billing) -> list[list[str]]:
    rows = b.target.sql(
        "select period_number, net_minor, vat_minor, gross_minor, carry_forward_minor, "
        "fingerprint from public.billing_statements "
        f"where business_id = '{b.business}' "
        "order by period_number"
    )
    return [r.split("|") for r in rows]


def next_close(b: Billing) -> str:
    (value,) = b.target.sql(
        "select coalesce(to_char(next_close_at at time zone 'UTC', "
        "'YYYY-MM-DD\"T\"HH24:MI'), 'null') from public.billing_subscriptions "
        f"where business_id = '{b.business}' and status <> 'canceled'"
    )
    return value


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M")


async def started(b: Billing, prices: list[str] | None = None) -> None:
    await b.start(prices, today=ANCHOR)


def expected(
    usage: dict[str, int],
    trial_usage: dict[str, int],
    adjustments: Sequence[Adjustment] = (),
    catalog: Catalog | None = None,
) -> Any:
    """`rate()` on what the close should have read, built by hand."""
    return rate(
        catalog or load_catalog(),
        period_number(ANCHOR, Cycle.MONTHLY, 0, ZoneInfo("Asia/Jerusalem")),
        [PinnedItem(PLAN, 1, ANCHOR)],
        usage,
        adjustments,
        Trial(date(2027, 1, 24), trial_usage),
    )


# --- the close -------------------------------------------------------------------


async def test_a_close_writes_one_statement_equal_to_rate_and_a_repeat_writes_nothing(
    billing: Billing,
) -> None:
    await started(billing)
    put_usage(billing, PARTS, 7, TRIAL_END - timedelta(hours=1), "p1")  # in the trial
    put_usage(billing, PARTS, 1100, TRIAL_END + timedelta(days=1), "p2")  # 100 over
    result = await close(billing, AFTER_0)
    assert result.outcome == "closed" and result.period_number == 0
    want = expected({PARTS: 1100}, {PARTS: 7})
    (row,) = statements(billing)
    assert row == [
        "0",
        str(want.net.minor),
        str(want.vat.minor),
        str(want.gross.minor),
        "0",
        want.fingerprint,
    ]
    assert want.net.minor > 0 and any(
        line.kind.value == "overage" for line in want.lines
    )
    # the lines on file are the draft's lines, in order
    lines = billing.target.sql(
        "select position, kind, amount_minor from public.billing_statement_lines "
        f"where business_id = '{billing.business}' order by position"
    )
    assert lines == [
        f"{i}|{line.kind.value}|{line.amount.minor}"
        for i, line in enumerate(want.lines, start=1)
    ]
    assert next_close(billing) == stamp(END_1)
    closed = [p for a, p in billing.audit() if a == "billing_period.closed"]
    assert closed == [
        {
            "period": 0,
            "currency": "ILS",
            "gross_minor": want.gross.minor,
            "carry_minor": 0,
            "adjustments": 0,
            "missing_bookings": 0,
            "missing_parts": 0,
            "reconciled": False,
        }
    ]
    # the same run again, and a duplicate job at the same instant: nothing more
    assert (await close(billing, AFTER_0)).outcome == "waiting"
    assert (await close(billing, AFTER_0 + timedelta(minutes=1))).outcome == "waiting"
    assert len(statements(billing)) == 1
    assert [a for a, _ in billing.audit()].count("billing_period.closed") == 1


async def test_two_runs_at_once_write_one_statement(billing: Billing) -> None:
    await started(billing)
    results = await asyncio.gather(
        close(billing, AFTER_0), close(billing, AFTER_0), close(billing, AFTER_0)
    )
    assert sorted(r.outcome for r in results) == ["closed", "waiting", "waiting"]
    assert len(statements(billing)) == 1


async def test_usage_at_the_end_of_a_period_belongs_to_the_next_one(
    billing: Billing,
) -> None:
    await started(billing)
    put_usage(billing, TURNS, 4, END_0 - timedelta(seconds=1), "before")
    put_usage(billing, TURNS, 9, END_0, "at-the-end")
    await close(billing, AFTER_0)
    (usage,) = billing.target.sql(
        f"select usage::text from public.billing_statements "
        f"where business_id = '{billing.business}'"
    )
    assert json.loads(usage) == {TURNS: 4}
    # a row recorded after the close never changes the closed statement ...
    put_usage(billing, TURNS, 50, AFTER_0, "late")
    (again,) = billing.target.sql(
        f"select usage::text from public.billing_statements "
        f"where business_id = '{billing.business}'"
    )
    assert json.loads(again) == {TURNS: 4}
    # ... it, and the row at the end, are the next period's
    await close(billing, AFTER_1)
    (second,) = billing.target.sql(
        f"select usage::text from public.billing_statements "
        f"where business_id = '{billing.business}' and period_number = 1"
    )
    assert json.loads(second) == {TURNS: 59}


async def test_a_period_still_running_writes_only_when_it_is_next_due(
    billing: Billing,
) -> None:
    await started(billing)
    now = END_0 - timedelta(days=3)
    assert (await close(billing, now)).outcome == "not_ended"
    assert statements(billing) == [] and next_close(billing) == stamp(END_0)
    assert (await close(billing, now + timedelta(days=1))).outcome == "waiting"
    assert (await close(billing, END_0)).outcome == "closed"  # due at the very end


async def test_a_canceled_subscription_is_never_due_or_closed(
    billing: Billing,
) -> None:
    subscription = await billing.start(today=ANCHOR)
    assert str(billing.business) in billing.target.sql(
        "select business_id from private.billing_due_businesses(1000)"
    )
    async with billing.scope(billing.business) as session:
        await transition(session, subscription, Status.CANCELED, "owner_request")
    assert str(billing.business) not in billing.target.sql(
        "select business_id from private.billing_due_businesses(1000)"
    )
    assert (await close(billing, AFTER_1)).outcome == "no_subscription"
    assert statements(billing) == []


async def test_a_period_that_cannot_be_rated_waits_an_hour_and_says_so_once(
    billing: Billing,
) -> None:
    await started(billing)
    async with billing.scope(billing.business) as session:
        await add_adjustment(
            session,
            billing.business,
            reason="goodwill",
            credit_minor=500,
            currency="ILS",
        )
    billing.target.sql(
        "update public.billing_subscription_items set price_id = "
        f"'plan.gone.monthly.ils.v1' where business_id = '{billing.business}'"
    )
    assert (await close(billing, AFTER_0)).outcome == "failed"
    assert statements(billing) == []
    # the credit is still pending and unconsumed, and nothing was carried
    async with billing.scope(billing.business) as session:
        assert [
            p.source for p in await pending_adjustments(session, billing.business)
        ] == ["operator"]
    assert billing.target.sql("select count(*) from public.billing_adjustments") == [
        "1"
    ]
    assert next_close(billing) == stamp(AFTER_0 + timedelta(hours=1))
    failed = [(a, p) for a, p in billing.audit() if a == "billing_period.close_failed"]
    assert failed == [
        ("billing_period.close_failed", {"period": 0, "reason": "not_rateable"})
    ]
    # inside the hour a repeat is not due; after it, one more attempt, one more event
    assert (await close(billing, AFTER_0 + timedelta(minutes=30))).outcome == "waiting"
    assert (await close(billing, AFTER_0 + timedelta(hours=1))).outcome == "failed"
    assert (
        len([a for a, _ in billing.audit() if a == "billing_period.close_failed"]) == 2
    )


async def test_a_credit_above_the_net_is_carried_and_consumed_once(
    billing: Billing,
) -> None:
    await started(billing)
    async with billing.scope(billing.business) as session:
        await add_adjustment(
            session,
            billing.business,
            reason="goodwill",
            credit_minor=20000,
            currency="ILS",
        )
    first = await close(billing, AFTER_0)
    (zero,) = statements(billing)
    want0 = expected({}, {})
    # the net is the prorated plan: 17 of 31 days of 19900
    assert want0.net.minor == 10913 and zero[1] == "0" and zero[3] == "0"
    assert zero[4] == str(20000 - 10913)  # the carry-forward
    assert first.outcome == "closed"
    async with billing.scope(billing.business) as session:
        pending = await pending_adjustments(session, billing.business)
    assert [(p.source, p.adjustment.amount_minor) for p in pending] == [
        ("carry_forward", 9087)
    ]
    await close(billing, AFTER_1)
    one = statements(billing)[1]
    assert one[0] == "1" and one[1] == str(19900 - 9087)
    assert one[4] == "0"
    async with billing.scope(billing.business) as session:
        assert await pending_adjustments(session, billing.business) == []
    # every adjustment is listed by exactly one statement
    listed = billing.target.sql(
        "select count(*) from public.billing_adjustments a where a.business_id = "
        f"'{billing.business}' and (select count(*) from public.billing_statements s "
        "where s.business_id = a.business_id and a.id = any(s.adjustment_ids)) = 1"
    )
    assert listed == ["2"]


async def test_a_percent_and_a_credit_come_out_as_lines_with_their_reasons(
    billing: Billing,
) -> None:
    await started(billing)
    async with billing.scope(billing.business) as session:
        await add_adjustment(
            session, billing.business, reason="launch", percent_bp=1000
        )
        await add_adjustment(
            session,
            billing.business,
            reason="apology",
            credit_minor=500,
            currency="ILS",
        )
    await close(billing, AFTER_0)
    reasons = billing.target.sql(
        "select reason from public.billing_statement_lines where business_id = "
        f"'{billing.business}' and kind = 'adjustment' order by position"
    )
    assert reasons == ["launch", "apology"]
    audit = [p for a, p in billing.audit() if a == "billing_adjustment.added"]
    assert audit == [
        {
            "kind": "percent",
            "amount_minor": None,
            "basis_points": 1000,
            "currency": None,
            "source": "operator",
        },
        {
            "kind": "credit",
            "amount_minor": 500,
            "basis_points": None,
            "currency": "ILS",
            "source": "operator",
        },
    ]
    assert "launch" not in json.dumps(audit)


# --- the trial -------------------------------------------------------------------


def trial_catalog(threshold: int | None) -> Catalog:
    data = load_catalog().model_dump(mode="json")
    for price in data["prices"]:
        if price["id"] == PLAN:
            for allowance in price["allowances"]:
                if allowance["metric"] == PARTS:
                    allowance["trial_included"] = threshold
    return Catalog.model_validate(data)


async def test_the_trial_is_free_unless_the_catalog_gives_it_a_threshold(
    billing: Billing, monkeypatch: pytest.MonkeyPatch
) -> None:
    await started(billing)
    put_usage(billing, PARTS, 5000, TRIAL_END - timedelta(hours=1), "trial-heavy")
    monkeypatch.setattr(statements_module, "load_catalog", lambda: trial_catalog(None))
    await close(billing, AFTER_0)
    kinds = billing.target.sql(
        "select kind from public.billing_statement_lines where business_id = "
        f"'{billing.business}' order by position"
    )
    assert kinds == ["proration"]  # no trial_overage, no overage: the usage was free
    (usage, trial_usage) = billing.target.sql(
        "select usage::text || '#' || trial_usage::text from "
        f"public.billing_statements where business_id = '{billing.business}'"
    )[0].split("#")
    assert json.loads(usage) == {} and json.loads(trial_usage) == {PARTS: 5000}


@pytest.mark.parametrize(("used", "blocks"), [(1000, 0), (1001, 1), (1101, 2)])
async def test_a_trial_threshold_bills_only_the_use_above_it_at_the_block_price(
    billing: Billing, monkeypatch: pytest.MonkeyPatch, used: int, blocks: int
) -> None:
    await started(billing)
    catalog = trial_catalog(1000)
    monkeypatch.setattr(statements_module, "load_catalog", lambda: catalog)
    put_usage(billing, PARTS, used, TRIAL_END - timedelta(hours=2), "trial")
    await close(billing, AFTER_0)
    lines = billing.target.sql(
        "select kind, quantity, amount_minor from public.billing_statement_lines "
        f"where business_id = '{billing.business}' order by position"
    )
    # the prorated plan is always there, and no second plan fee for the trial's use
    assert lines[0] == "proration|1|10913"
    assert lines[1:] == ([f"trial_overage|{blocks}|{1500 * blocks}"] if blocks else [])
    want = expected({}, {PARTS: used}, catalog=catalog)
    (row,) = statements(billing)
    assert row[5] == want.fingerprint


# --- reconciliation --------------------------------------------------------------


def reader(bookings: list[str], parts: list[str]) -> Any:
    async def read(
        session: AsyncSession, business_id: UUID, start: datetime, end: datetime
    ) -> PeriodSources:
        return PeriodSources(bookings, parts)

    return read


async def test_a_booking_whose_usage_row_was_lost_is_counted_missing(
    billing: Billing, caplog: pytest.LogCaptureFixture
) -> None:
    await started(billing, [PLAN, ADDON])
    put_usage(billing, BOOKINGS, 1, END_0 - timedelta(hours=1), "bk-1", kind="booking")
    put_usage(
        billing, PARTS, 1, END_0 - timedelta(hours=1), "part-1", kind="channel_message"
    )
    with caplog.at_level(logging.WARNING):
        result = await close(
            billing,
            AFTER_0,
            reader(["bk-1", "bk-lost"], ["part-1", "part-2", "part-3"]),
        )
    assert (result.missing_bookings, result.missing_parts) == (1, 2)
    assert result.reconciled
    closed = next(p for a, p in billing.audit() if a == "billing_period.closed")
    assert closed["missing_bookings"] == 1 and closed["missing_parts"] == 2
    assert any("missing from the ledger" in r.getMessage() for r in caplog.records)
    # nothing was written to the ledger for the miss
    assert billing.target.sql(
        "select count(*) from public.usage_events "
        f"where business_id = '{billing.business}'"
    ) == ["2"]


async def test_a_clean_period_has_no_misses_and_a_failing_reader_keeps_the_close(
    billing: Billing,
) -> None:
    await started(billing, [PLAN, ADDON])
    put_usage(billing, BOOKINGS, 1, END_0 - timedelta(hours=1), "bk-1", kind="booking")
    clean = await close(billing, AFTER_0, reader(["bk-1"], []))
    assert (clean.missing_bookings, clean.missing_parts, clean.reconciled) == (
        0,
        0,
        True,
    )

    async def broken(*_: Any) -> PeriodSources:
        raise RuntimeError("the read failed")

    again = await close(billing, AFTER_1, broken)
    assert again.outcome == "closed" and not again.reconciled
    assert len(statements(billing)) == 2


# --- the adjustments -------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        (
            {"reason": "ok", "credit_minor": 5000, "currency": "USD"},
            "currency_mismatch",
        ),
        ({"reason": "ok", "credit_minor": 5000}, "currency_mismatch"),
        ({"reason": "ok", "credit_minor": 0, "currency": "ILS"}, "bad_amount"),
        ({"reason": "ok", "credit_minor": 10**12 + 1, "currency": "ILS"}, "bad_amount"),
        ({"reason": "ok", "credit_minor": True, "currency": "ILS"}, "bad_amount"),
        ({"reason": "ok", "percent_bp": 10001}, "bad_amount"),
        ({"reason": "ok"}, "bad_kind"),
        (
            {"reason": "ok", "credit_minor": 5, "percent_bp": 5, "currency": "ILS"},
            "bad_kind",
        ),
        ({"reason": "   ", "percent_bp": 5}, "bad_reason"),
        ({"reason": "x" * 201, "percent_bp": 5}, "bad_reason"),
        ({"reason": "a\nb", "percent_bp": 5}, "bad_reason"),
        ({"reason": "a\n", "percent_bp": 5}, "bad_reason"),  # not stripped quietly
        ({"reason": "a\x00b", "percent_bp": 5}, "bad_reason"),
        (
            {"reason": "a" + chr(0x202E) + "b", "percent_bp": 5},
            "bad_reason",
        ),  # a bidi override
        ({"reason": "a b", "percent_bp": 5}, "bad_reason"),
    ],
)
async def test_an_adjustment_that_is_refused_writes_nothing(
    billing: Billing, kwargs: dict[str, Any], code: str
) -> None:
    await started(billing)
    with pytest.raises(AdjustmentRefused) as refused:
        async with billing.scope(billing.business) as session:
            await add_adjustment(session, billing.business, **kwargs)
    assert refused.value.code == code
    assert billing.target.sql("select count(*) from public.billing_adjustments") == [
        "0"
    ]
    assert not [a for a, _ in billing.audit() if a == "billing_adjustment.added"]


async def test_an_adjustment_needs_a_live_subscription(billing: Billing) -> None:
    with pytest.raises(AdjustmentRefused) as refused:
        async with billing.scope(billing.business) as session:
            await add_adjustment(session, billing.business, reason="ok", percent_bp=5)
    assert refused.value.code == "no_subscription"


# --- the preview and the lists ---------------------------------------------------


async def test_the_preview_is_the_close_before_it_happens_and_writes_nothing(
    billing: Billing,
) -> None:
    assert await _preview(billing, AFTER_0) is None
    await started(billing)
    put_usage(billing, PARTS, 1100, TRIAL_END + timedelta(days=2), "p")
    before = billing.target.sql("select count(*) from public.billing_adjustments")
    seen = await _preview(billing, END_0 - timedelta(days=1))
    assert seen is not None
    # the same inputs the close reads
    assert seen.draft.fingerprint == expected({PARTS: 1100}, {}).fingerprint
    assert seen.period.number == 0 and seen.draft.net.minor > 0
    assert statements(billing) == []
    assert (
        billing.target.sql("select count(*) from public.billing_adjustments") == before
    )
    assert next_close(billing) == "null"


async def _preview(b: Billing, now: datetime) -> Any:
    async with b.scope(b.business) as session:
        return await preview(session, b.business, now)


async def test_the_statements_are_listed_newest_first_with_their_lines(
    billing: Billing,
) -> None:
    await started(billing)
    await close(billing, AFTER_0)
    await close(billing, AFTER_1)
    async with billing.scope(billing.business) as session:
        listed = await list_statements(session, billing.business)
    assert [s.period_number for s in listed] == [1, 0]
    assert [line.kind for line in listed[0].lines] == ["base"]
    assert [line.kind for line in listed[1].lines] == ["proration"]
    assert listed[0].gross_minor == listed[0].net_minor + listed[0].vat_minor


async def test_a_business_many_periods_behind_closes_one_per_run_oldest_first(
    billing: Billing,
) -> None:
    await started(billing)
    late = END_1 + timedelta(days=60)
    assert (await close(billing, late)).period_number == 0
    assert (await close(billing, late)).period_number == 1
    assert (await close(billing, late)).period_number == 2
    assert [r[0] for r in statements(billing)] == ["0", "1", "2"]


async def test_the_due_businesses_are_found_by_the_lookup_then_not(
    billing: Billing,
) -> None:
    await started(billing)

    def ids() -> list[str]:
        return billing.target.sql(
            "select business_id from private.billing_due_businesses(1000)"
        )

    assert str(billing.business) in ids()  # never closed: next_close_at is null
    await close(billing, END_0 - timedelta(days=3))
    # The close set it to the period's end (a date in 2027, which the clock reaches);
    # to test the lookup on the database's own clock, put the due time well ahead of it.
    assert next_close(billing) == stamp(END_0)
    billing.target.sql(
        "update public.billing_subscriptions "
        "set next_close_at = now() + interval '30 days'"
        f" where business_id = '{billing.business}'"
    )
    assert str(billing.business) not in ids()  # its period is still running
    billing.target.sql(
        "update public.billing_subscriptions "
        "set next_close_at = now() - interval '1 minute'"
        f" where business_id = '{billing.business}'"
    )
    assert str(billing.business) in ids()
    # `due_businesses` is the same call from the API's connection


async def test_the_lookup_gives_the_oldest_due_first_at_most_max_and_not_a_future_one(
    billing: Billing, auth_users: AuthUsers
) -> None:
    """Three businesses: A due longest ago, B due since, C not due. `max` cuts the
    list after the oldest; a business with a future due time is never in it."""
    second, third = (
        seed(billing.target, Seed(auth_users[0].id, name)) for name in ("B", "C")
    )
    await started(billing)
    for other in (second[0], third[0]):
        async with billing.scope(other) as session:
            await start_trial(session, other, [PLAN], ANCHOR)
    for business, due in (
        (billing.business, "now() - interval '200 years'"),
        (second[0], "now() - interval '190 years'"),
        (third[0], "now() + interval '1 day'"),
    ):
        billing.target.sql(
            f"update public.billing_subscriptions set next_close_at = {due} "
            f"where business_id = '{business}'"
        )

    def lookup(limit: int) -> list[str]:
        mine = {str(billing.business), str(second[0]), str(third[0])}
        found = billing.target.sql(
            f"select business_id from private.billing_due_businesses({limit})"
        )
        return [b for b in found if b in mine] if limit > 2 else found

    assert lookup(1) == [str(billing.business)]
    assert lookup(2)[:2] == [str(billing.business), str(second[0])]
    assert lookup(1000) == [str(billing.business), str(second[0])]


class WaitingQueue:
    """The queue's `enqueue_once` as the real one answers it: None while a job holding
    the lock waits. (The real adapter's lock is `test_job_queue`'s.)"""

    def __init__(self) -> None:
        self.waiting: set[tuple[UUID, str]] = set()
        self.queued: list[UUID] = []

    async def enqueue_once(
        self, session: AsyncSession, job: Any, *, business_id: UUID, **kwargs: Any
    ) -> int | None:
        key = (business_id, kwargs["queueing_lock"])
        if key in self.waiting:
            return None
        self.waiting.add(key)
        self.queued.append(business_id)
        return len(self.queued)


async def test_a_tick_queues_one_close_for_a_due_business_and_none_when_it_waits(
    billing: Billing, engine: Any
) -> None:
    # A period that began today: it ends in a month, whatever day the suite runs on.
    await billing.start(today=billing.local_today())
    queue = WaitingQueue()
    factory = create_session_factory(engine)
    first = await worker.billing_tick(factory, queue, billing.scope)  # type: ignore[arg-type]
    again = await worker.billing_tick(factory, queue, billing.scope)  # type: ignore[arg-type]
    assert first.queued == 1 and first.failed == 0 and again.queued == 0
    assert queue.queued.count(billing.business) == 1
    # the job runs (the handler's own call), the business is no longer due
    async with billing.scope(billing.business) as session:
        outcome = await close_period_now(session, billing.business)
    assert outcome.outcome == "not_ended"
    assert str(billing.business) not in billing.target.sql(
        "select business_id from private.billing_due_businesses(1000)"
    )


async def test_the_tick_queues_a_real_job_the_worker_runs_and_one_statement_is_written(
    billing: Billing, engine: Any, throwaway: Target
) -> None:
    """The production path, each step real: the lookup, `enqueue_once` on the real
    queue (its lock, the empty payload, the job role's right to enqueue), the stored job
    run through `execute_job` with the worker's own binding (what `run_worker` does for
    each job), `close_period_now` at the database's clock with the worker's own
    reconciliation readers. A period that began 40 days ago has ended (a month is at
    most 31 days) and the next has not."""
    anchor = billing.local_today() - timedelta(days=40)
    await billing.start(today=anchor)
    queue = ProcrastinateJobQueue(throwaway.settings, [BILLING_CLOSE])
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    factory = create_session_factory(engine)
    try:
        first = await worker.billing_tick(factory, queue, billing.scope)
        again = await worker.billing_tick(factory, queue, billing.scope)
        assert first.queued >= 1 and first.failed == 0
        assert again.queued == 0  # the queueing lock: one waits, none more
        (row,) = throwaway.sql(
            "select id || '|' || args::text from procrastinate.procrastinate_jobs "
            f"where task_name = 'billing.close_period' and args ->> 'business_id' = "
            f"'{billing.business}'"
        )
        job_id, args = row.split("|", 1)
        (binding,) = [b for b in worker.HANDLERS if b.definition == BILLING_CLOSE]
        await execute_job(
            binding,
            billing.scope,
            json.loads(args),
            job_id=JobId(int(job_id)),
            attempt=1,
        )
    finally:
        await queue.close()
        throwaway.sql("delete from procrastinate.procrastinate_jobs")
    (statement,) = statements(billing)
    assert statement[0] == "0"
    closed = next(p for a, p in billing.audit() if a == "billing_period.closed")
    assert closed["period"] == 0 and closed["reconciled"] is True
    assert closed["missing_bookings"] == 0 and closed["missing_parts"] == 0
    # the next period is queued by a later tick only when it is due: not yet
    assert str(billing.business) not in billing.target.sql(
        "select business_id from private.billing_due_businesses(1000)"
    )


# --- the routes ------------------------------------------------------------------


async def test_the_preview_route_equals_rate_on_the_same_inputs_and_writes_nothing(
    billing: Billing, api: Api
) -> None:
    assert (await api.get("/preview")).json() == {"preview": None}
    anchor = billing.local_today() - timedelta(days=45)  # period 1, the trial is over
    await billing.start(today=anchor)
    billing.target.sql(
        "insert into public.usage_events (business_id, metric, quantity, source_kind, "
        f"source_id) values ('{billing.business}', '{PARTS}', 1100, 't', 'now')"
    )
    async with billing.scope(billing.business) as session:
        await add_adjustment(
            session,
            billing.business,
            reason="goodwill",
            credit_minor=500,
            currency="ILS",
        )
    body = (await api.get("/preview")).json()["preview"]
    period = period_number(anchor, Cycle.MONTHLY, 1, ZoneInfo("Asia/Jerusalem"))
    want = rate(
        load_catalog(),
        period,
        [PinnedItem(PLAN, 1, anchor)],
        {PARTS: 1100},
        [Adjustment.credit(500, "goodwill")],
    )
    assert body["period"]["first_day"] == period.first_day.isoformat()
    assert body["trial_end_day"] is None and body["trial_usage"] == []
    assert [(x["kind"], x["amount_minor"], x["reason"]) for x in body["lines"]] == [
        (line.kind.value, line.amount.minor, line.reason) for line in want.lines
    ]
    assert [x["kind"] for x in body["lines"]] == ["base", "overage", "adjustment"]
    assert (body["net_minor"], body["vat_minor"], body["gross_minor"]) == (
        want.net.minor,
        want.vat.minor,
        want.gross.minor,
    )
    assert body["vat_basis_points"] == 1800 and body["placeholder_prices"] is True
    usage = {u["metric"]: (u["used"], u["included"]) for u in body["usage"]}
    assert usage[PARTS] == (1100, 1000) and usage[TURNS] == (0, 300)
    assert body["as_of"]
    # nothing was written: no statement, no new adjustment, the credit still pending
    assert statements(billing) == [] and next_close(billing) == "null"
    assert billing.target.sql("select count(*) from public.billing_adjustments") == [
        "1"
    ]


@pytest.mark.parametrize("role", ["viewer", "operator"])
async def test_an_operator_or_viewer_reads_no_money(
    billing: Billing, throwaway: Target, role: str
) -> None:
    member = billing.users[1]
    throwaway.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{billing.business}', '{member.id}', '{role}')"
    )
    await started(billing)
    await close(billing, AFTER_0)
    other = Api(billing, throwaway, member)
    try:
        assert (await other.get("/preview")).status_code == 403
        assert (await other.get("/statements")).status_code == 403
    finally:
        await other.client.aclose()


async def test_a_stranger_gets_not_found_on_the_money_routes(
    billing: Billing, throwaway: Target
) -> None:
    other = Api(billing, throwaway, billing.users[1])
    try:
        assert (await other.get("/preview")).status_code == 404
        assert (await other.get("/statements")).status_code == 404
    finally:
        await other.client.aclose()


async def test_a_lost_price_is_the_stable_code_not_a_server_error(
    billing: Billing, api: Api
) -> None:
    await billing.start(today=billing.local_today() - timedelta(days=45))
    billing.target.sql(
        "update public.billing_subscription_items set price_id = "
        f"'plan.gone.monthly.ils.v1' where business_id = '{billing.business}'"
    )
    refused = await api.get("/preview")
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "billing_not_rateable"
    assert "gone" not in refused.text


async def test_the_statements_route_lists_closed_periods_newest_first_with_lines(
    billing: Billing, api: Api
) -> None:
    empty = await api.get("/statements")
    assert empty.status_code == 200 and empty.json()["statements"] == []
    await started(billing)
    await close(billing, AFTER_0)
    await close(billing, AFTER_1)
    body = (await api.get("/statements")).json()
    assert [x["period_number"] for x in body["statements"]] == [1, 0]
    first = body["statements"][1]
    assert [x["kind"] for x in first["lines"]] == ["proration"]
    assert first["trial_end_day"] == "2027-01-24" and first["currency"] == "ILS"
    assert first["gross_minor"] == first["net_minor"] + first["vat_minor"]
    assert first["period"]["first_day"] == "2027-01-10"


# --- the lookup (ADR-040 decision 4) ---------------------------------------------


async def test_the_lookup_returns_business_ids_only_and_refuses_a_bad_bound(
    billing: Billing, throwaway: Target, built: tuple[str, JobPrincipal]
) -> None:
    await started(billing)
    engine = worker_engine(throwaway.settings, built[0], built[1])  # T043
    try:
        async with AsyncSession(engine) as session:
            made = await session.execute(
                text("select * from private.billing_due_businesses(1)")
            )
            assert list(made.keys()) == ["business_id"]
            assert [row[0] for row in made] == [billing.business]
            for bad in (0, -1, 1001):
                with pytest.raises(DBAPIError) as refused:
                    await session.execute(
                        text("select * from private.billing_due_businesses(:n)"),
                        {"n": bad},
                    )
                assert getattr(refused.value.orig, "sqlstate", "") == "22023"
                await session.rollback()
            with pytest.raises(DBAPIError):  # null is no bound either
                await session.execute(
                    text("select * from private.billing_due_businesses(null)")
                )
    finally:
        await engine.dispose()


async def test_the_lookup_is_not_fooled_by_a_type_or_table_planted_in_pg_temp(
    billing: Billing, throwaway: Target, built: tuple[str, JobPrincipal]
) -> None:
    """Rule T019/T008: every name in the body is qualified, so a planted `pg_temp.int4`,
    `pg_temp.uuid` or `pg_temp.billing_subscriptions` changes nothing."""
    await started(billing)
    engine = worker_engine(throwaway.settings, built[0], built[1])  # T043
    try:
        async with AsyncSession(engine) as session:
            await session.execute(text("create type pg_temp.int4 as enum ('x')"))
            await session.execute(text("create type pg_temp.uuid as enum ('x')"))
            await session.execute(
                text("create temp table billing_subscriptions (status int)")
            )
            rows = await session.execute(
                text("select business_id from private.billing_due_businesses(1000)")
            )
            assert billing.business in [row[0] for row in rows]
    finally:
        await engine.dispose()


async def test_only_the_worker_login_may_execute_the_lookup(
    billing: Billing, built: tuple[str, JobPrincipal]
) -> None:
    database, principal = built

    def can_execute(role: str) -> bool:
        with login_connection(database, principal) as connection:
            try:
                connection.execute(f"set local role {role}")
                connection.execute("select * from private.billing_due_businesses(1)")
                return True
            except psycopg.errors.InsufficientPrivilege:
                return False
            finally:
                connection.rollback()

    assert can_execute(principal.login)
    assert not can_execute("authenticated")
    assert not can_execute(
        principal.role
    )  # the job principal cannot see other businesses
    owners = billing.target.sql(
        "select string_agg(grantee::regrole::text, ',' "
        "order by grantee::regrole::text) "
        "from aclexplode((select proacl from pg_proc where oid = "
        "'private.billing_due_businesses(int4)'::regprocedure))"
    )
    assert set(owners[0].split(",")) == {"postgres", principal.login}


# --- the pending adjustments -----------------------------------------------------


async def pending_percents(b: Billing) -> list[int]:
    async with b.scope(b.business) as session:
        return [
            p.adjustment.basis_points or 0
            for p in await pending_adjustments(session, b.business)
        ]


async def test_percents_over_one_hundred_are_refused_and_exactly_one_hundred_is_not(
    billing: Billing,
) -> None:
    """T455 review R1: the sum of the pending percents is what `rate()` accepts, so a
    pile above it never reaches a statement."""
    await started(billing)
    for bp in (6000, 4000):
        async with billing.scope(billing.business) as session:
            await add_adjustment(session, billing.business, reason="a", percent_bp=bp)
    with pytest.raises(AdjustmentRefused) as refused:
        async with billing.scope(billing.business) as session:
            await add_adjustment(session, billing.business, reason="b", percent_bp=1)
    assert refused.value.code == "percent_over_100"
    assert await pending_percents(billing) == [6000, 4000]
    # 100% is a valid statement: nothing to pay, the preview still rates
    async with billing.scope(billing.business) as session:
        assert (
            await preview(session, billing.business, AFTER_0 - timedelta(days=1))
        ) is not None
    assert (await close(billing, AFTER_0)).outcome == "closed"
    (zero,) = statements(billing)
    assert zero[1] == "0"
    # the close consumed them: the sum starts again
    async with billing.scope(billing.business) as session:
        await add_adjustment(session, billing.business, reason="c", percent_bp=7000)
    assert await pending_percents(billing) == [7000]


async def test_two_percents_added_at_once_cannot_both_pass_one_hundred(
    billing: Billing,
) -> None:
    await started(billing)

    async def add(reason: str) -> str:
        try:
            async with billing.scope(billing.business) as session:
                await add_adjustment(
                    session, billing.business, reason=reason, percent_bp=6000
                )
        except AdjustmentRefused as refused:
            return refused.code
        return "added"

    results = sorted(await asyncio.gather(add("a"), add("b")))
    assert results == ["added", "percent_over_100"]
    assert await pending_percents(billing) == [6000]


async def test_a_pending_credit_in_another_currency_fails_the_close_and_stays_pending(
    billing: Billing,
) -> None:
    await started(billing)
    billing.target.sql(
        "insert into public.billing_adjustments (business_id, kind, amount_minor, "
        f"currency, reason, source) values ('{billing.business}', 'credit', 500, "
        "'USD', 'planted', 'operator')"
    )
    assert (await close(billing, AFTER_0)).outcome == "failed"
    assert statements(billing) == []
    assert len(await pending_percents(billing)) == 1  # still pending, not consumed
    failed = [p for a, p in billing.audit() if a == "billing_period.close_failed"]
    assert [p["reason"] for p in failed] == ["not_rateable"]


async def test_an_adjustment_added_during_a_close_is_listed_by_exactly_one_statement(
    billing: Billing,
) -> None:
    await started(billing)

    async def add() -> None:
        async with billing.scope(billing.business) as session:
            await add_adjustment(
                session,
                billing.business,
                reason="late",
                credit_minor=700,
                currency="ILS",
            )

    await asyncio.gather(close(billing, AFTER_0), add())
    await close(billing, AFTER_1)
    listed = billing.target.sql(
        "select count(*) from public.billing_adjustments a where a.business_id = "
        f"'{billing.business}' and a.source = 'operator' and "
        "(select count(*) from public.billing_statements s "
        "where s.business_id = a.business_id and a.id = any(s.adjustment_ids)) = 1"
    )
    assert listed == ["1"]  # now or next, never twice and never lost


# --- a failure of the close itself -----------------------------------------------


async def test_any_error_of_the_close_is_one_event_and_an_hour_and_nothing_half_written(
    billing: Billing, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T455 review (security): a database error of the store (here a row the table
    refuses) is rolled back to a savepoint, said once, and waited out like an unratable
    period; the credit stays pending and no statement is left."""
    await started(billing)
    async with billing.scope(billing.business) as session:
        await add_adjustment(
            session,
            billing.business,
            reason="goodwill",
            credit_minor=500,
            currency="ILS",
        )
    real_store = statements_module._store

    async def broken(session: AsyncSession, computed: Any) -> Any:
        await real_store(session, computed)  # the statement is written, then...
        await session.execute(
            text("insert into public.billing_statements (business_id) values (null)")
        )

    monkeypatch.setattr(statements_module, "_store", broken)
    assert (await close(billing, AFTER_0)).outcome == "failed"
    assert statements(billing) == []  # the half statement was rolled back too
    assert next_close(billing) == stamp(AFTER_0 + timedelta(hours=1))
    failed = [p for a, p in billing.audit() if a == "billing_period.close_failed"]
    assert failed == [{"period": 0, "reason": "error"}]
    assert len(await pending_percents(billing)) == 1
    # inside the hour nothing runs again; after it, with the fault gone, it closes
    assert (await close(billing, AFTER_0 + timedelta(minutes=30))).outcome == "waiting"
    monkeypatch.setattr(statements_module, "_store", real_store)
    assert (await close(billing, AFTER_0 + timedelta(hours=1))).outcome == "closed"
    assert len(statements(billing)) == 1


# --- the trial's edges -----------------------------------------------------------


async def test_a_row_one_second_before_the_trial_ends_is_the_trials_and_at_it_is_billed(
    billing: Billing,
) -> None:
    await started(billing)
    put_usage(billing, TURNS, 3, TRIAL_END - timedelta(seconds=1), "last-of-trial")
    put_usage(billing, TURNS, 5, TRIAL_END, "first-paid")
    await close(billing, AFTER_0)
    (row,) = billing.target.sql(
        "select usage::text || '|' || trial_usage::text from public.billing_statements "
        f"where business_id = '{billing.business}'"
    )
    paid, trial = row.split("|")
    assert json.loads(paid) == {TURNS: 5} and json.loads(trial) == {TURNS: 3}


async def test_a_trial_that_does_not_end_at_a_local_midnight_cannot_be_rated(
    billing: Billing, api: Api
) -> None:
    """The e2e's first fault: a trial ending at UTC midnight is 02:00 or 03:00 in the
    salon. The close says so once an hour and the preview is the stable 409, not a
    500 and not an empty card."""
    await billing.start(today=billing.local_today() - timedelta(days=3))
    billing.target.sql(
        "update public.billing_subscriptions set trial_ends_at = "
        "date_trunc('day', trial_ends_at at time zone 'UTC') at time zone 'UTC' "
        f"where business_id = '{billing.business}'"
    )
    refused = await api.get("/preview")
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "billing_not_rateable"


# --- the period's shape at the close ---------------------------------------------


@pytest.mark.parametrize("anchor", [date(2027, 1, 31), date(2027, 3, 1)])
async def test_consecutive_statements_meet_exactly_at_a_month_end_and_across_the_clocks(
    billing: Billing, anchor: date
) -> None:
    """Anchored on the 31st (February is 28 days) and on 1 March (the clocks go forward
    on 26 March, so the period is 743 hours): each statement starts where the one before
    ended, `next_close_at` is the end of the next period, and the periods are the
    arithmetic's own."""
    zone = ZoneInfo("Asia/Jerusalem")
    await billing.start(today=anchor)
    late = datetime(2028, 1, 1, tzinfo=UTC)
    await close(billing, late)
    first_end = period_number(anchor, Cycle.MONTHLY, 1, zone).end
    assert next_close(billing) == stamp(first_end.astimezone(UTC))
    await close(billing, late)
    await close(billing, late)
    rows = billing.target.sql(
        "select period_number || '|' || to_char(period_start at time zone 'UTC', "
        "'YYYY-MM-DD\"T\"HH24:MI') || '|' || to_char(period_end at time zone 'UTC', "
        "'YYYY-MM-DD\"T\"HH24:MI') from public.billing_statements "
        f"where business_id = '{billing.business}' order by period_number"
    )
    spans = [r.split("|") for r in rows]
    assert [r[0] for r in spans] == ["0", "1", "2"]
    for n, (_, start, end) in enumerate(spans):
        want = period_number(anchor, Cycle.MONTHLY, n, zone)
        assert (start, end) == (
            stamp(want.start.astimezone(UTC)),
            stamp(want.end.astimezone(UTC)),
        )
    assert (
        spans[0][2] == spans[1][1] and spans[1][2] == spans[2][1]
    )  # no gap, no overlap


# --- the routes, once more -------------------------------------------------------


async def test_an_administrator_reads_both_money_routes(
    throwaway: Target,
    auth_users: AuthUsers,
    engine: Any,
    api_engine: Any,
    built: tuple[str, JobPrincipal],
) -> None:
    admin = Billing(
        throwaway,
        auth_users,
        engine,
        built[1].role,
        role="administrator",
        api_engine=api_engine,
    )
    await admin.start(today=ANCHOR)
    await close(admin, AFTER_0)
    reader = Api(admin, throwaway, auth_users[0])
    try:
        assert (await reader.get("/preview")).status_code == 200
        body = (await reader.get("/statements")).json()
        assert [x["period_number"] for x in body["statements"]] == [0]
    finally:
        await reader.client.aclose()


async def test_the_statements_route_shows_the_24_newest_and_no_more(
    billing: Billing, api: Api
) -> None:
    await started(billing)
    late = END_1 + timedelta(days=365 * 3)
    for _ in range(26):
        await close(billing, late)
    body = (await api.get("/statements")).json()["statements"]
    assert [x["period_number"] for x in body] == list(range(25, 1, -1))

"""The subscription state machine's table, written out a second time on purpose (T452):
a change of an allowed edge is a reviewed edit of this file. The database cases that use
it are `tests/integration/test_billing_subscription.py`."""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from aibos_api.modules.billing.router import AccountUpdate
from aibos_api.modules.billing.subscriptions import (
    EDGES,
    Status,
    SubscriptionExists,
    start_trial,
)
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError


def test_the_allowed_moves_are_exactly_the_briefs_table() -> None:
    assert {s.value: sorted(t.value for t in to) for s, to in EDGES.items()} == {
        "trialing": ["active", "canceled"],
        "active": ["canceled", "past_due"],
        "past_due": ["active", "canceled", "suspended"],
        "suspended": ["active", "canceled"],
        "canceled": [],  # final
    }
    assert set(EDGES) == set(Status)


# --- the unique-index race, and the trial's end across a clock change (T452) ---

PLAN = "plan.placeholder.monthly.ils.v1"


class _Driver(Exception):
    def __init__(self, sqlstate: str, constraint: str | None) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate
        self.diag = SimpleNamespace(constraint_name=constraint)


class _Result:
    def __init__(self, row: Any = None) -> None:
        self._row = row

    def first(self) -> Any:
        return self._row

    def scalar_one_or_none(self) -> Any:
        return self._row


class _Session:
    """Answers the zone and the "no live row" reads, then fails the insert as told."""

    def __init__(self, fail: IntegrityError | None, row: Any = None) -> None:
        self.fail = fail
        self.row = row
        self.inserts: list[dict[str, Any]] = []

    async def execute(
        self, statement: Any, params: dict[str, Any] | None = None
    ) -> Any:
        sql = str(statement)
        if "select time_zone" in sql:
            return _Result("Asia/Jerusalem")
        if "select 1" in sql:
            return _Result(None)
        if self.fail is not None:
            raise self.fail
        self.inserts.append(params or {})
        return SimpleNamespace(one=lambda: self.row)

    @asynccontextmanager
    async def begin_nested(self) -> AsyncIterator[None]:
        yield


def _violation(sqlstate: str, constraint: str | None) -> IntegrityError:
    return IntegrityError("insert", {}, _Driver(sqlstate, constraint))


@pytest.mark.anyio
async def test_losing_the_race_to_the_one_live_index_is_subscription_exists() -> None:
    session = _Session(_violation("23505", "billing_subscriptions_one_live"))
    with pytest.raises(SubscriptionExists):
        await start_trial(session, uuid.uuid4(), [PLAN], date(2027, 3, 1))  # type: ignore[arg-type]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("sqlstate", "constraint"),
    [
        ("23505", "billing_subscription_items_one_open"),  # a bug of ours, not a race
        ("23514", "billing_subscriptions_one_live"),  # a check, not the index
        ("23503", None),  # a foreign key
    ],
)
async def test_any_other_integrity_error_is_not_called_a_second_subscription(
    sqlstate: str, constraint: str | None
) -> None:
    session = _Session(_violation(sqlstate, constraint))
    with pytest.raises(IntegrityError):
        await start_trial(session, uuid.uuid4(), [PLAN], date(2027, 3, 1))  # type: ignore[arg-type]


@pytest.mark.anyio
async def test_the_trial_ends_at_local_midnight_even_across_the_clock_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Jerusalem moves its clocks on the last Friday of March 2027 (the 26th): a trial
    started on the 20th ends on 3 April at 00:00 local, which is 21:00 UTC (UTC+3), not
    22:00 UTC as it would be if the offset of the start day were reused."""
    row = (
        uuid.uuid4(),
        uuid.uuid4(),
        "trialing",
        "monthly",
        date(2027, 3, 20),
        1,
        None,
        None,
    )

    async def no_audit(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr("aibos_api.modules.billing.subscriptions.record", no_audit)
    session = _Session(None, row)
    await start_trial(session, uuid.uuid4(), [PLAN], date(2027, 3, 20))  # type: ignore[arg-type]
    subscription_insert = session.inserts[0]
    assert subscription_insert["ends"] == datetime(2027, 4, 2, 21, 0, tzinfo=UTC)


def test_a_lone_surrogate_in_a_detail_is_refused_by_the_model() -> None:
    """The wire cannot carry one in a test client, so the model is asked directly."""
    with pytest.raises(ValidationError):
        AccountUpdate(legal_name="Dana\ud800Ltd")

"""Billing periods (B1, ADR-038): local midnight in the business's zone, half open,
the anchor's day clamped to short months and restored after."""

import itertools
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.billing.periods import (
    Cycle,
    overlap_days,
    period_at,
    period_number,
)

JERUSALEM = ZoneInfo("Asia/Jerusalem")


def test_an_anchor_on_the_31st_clamps_and_comes_back() -> None:
    days = [
        period_number(date(2027, 1, 31), Cycle.MONTHLY, n, JERUSALEM).first_day
        for n in range(4)
    ]
    assert days == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
        date(2027, 4, 30),
    ]


def test_a_leap_year_february() -> None:
    period = period_number(date(2028, 1, 30), Cycle.MONTHLY, 1, JERUSALEM)
    assert (period.first_day, period.end_day, period.days) == (
        date(2028, 2, 29),
        date(2028, 3, 30),
        30,
    )
    yearly = period_number(date(2028, 2, 29), Cycle.YEARLY, 1, JERUSALEM)
    assert (yearly.first_day, yearly.days) == (date(2029, 2, 28), 365)
    first = period_number(date(2028, 2, 29), Cycle.YEARLY, 0, JERUSALEM)
    assert (first.end_day, first.days) == (date(2029, 2, 28), 365)
    assert period_number(date(2027, 3, 1), Cycle.YEARLY, 0, JERUSALEM).days == 366


def test_a_period_starts_at_local_midnight_across_daylight_saving() -> None:
    period = period_number(date(2027, 3, 1), Cycle.MONTHLY, 0, JERUSALEM)
    assert period.start == datetime(2027, 2, 28, 22, tzinfo=UTC)  # winter, +02
    assert period.end == datetime(2027, 3, 31, 21, tzinfo=UTC)  # summer, +03


def test_consecutive_periods_touch_and_never_overlap() -> None:
    anchor = date(2026, 12, 31)
    periods = [period_number(anchor, Cycle.MONTHLY, n, JERUSALEM) for n in range(40)]
    for before, after in itertools.pairwise(periods):
        assert before.end == after.start and before.end_day == after.first_day


def test_every_instant_falls_in_exactly_one_period() -> None:
    anchor = date(2027, 1, 31)
    moment = datetime(2027, 1, 30, 22, tzinfo=UTC)
    while moment < datetime(2029, 1, 1, tzinfo=UTC):
        period = period_at(anchor, Cycle.MONTHLY, moment, JERUSALEM)
        assert period.contains(moment)
        assert not period_number(
            anchor, Cycle.MONTHLY, period.number + 1, JERUSALEM
        ).contains(moment)
        moment += timedelta(hours=7, minutes=13)


def test_the_last_instant_belongs_to_the_period_and_the_end_to_the_next() -> None:
    anchor = date(2027, 5, 1)
    first = period_number(anchor, Cycle.MONTHLY, 0, JERUSALEM)
    assert (
        period_at(
            anchor, Cycle.MONTHLY, first.end - timedelta(microseconds=1), JERUSALEM
        )
        == first
    )
    assert period_at(anchor, Cycle.MONTHLY, first.end, JERUSALEM).number == 1


def test_a_naive_or_early_instant_is_refused() -> None:
    with pytest.raises(ValueError):
        period_at(date(2027, 1, 1), Cycle.MONTHLY, datetime(2027, 2, 1), JERUSALEM)
    with pytest.raises(ValueError):
        period_at(
            date(2027, 1, 1),
            Cycle.MONTHLY,
            datetime(2026, 12, 31, 21, tzinfo=UTC),
            JERUSALEM,
        )


def test_overlap_days_is_the_proration_numerator() -> None:
    period = period_number(date(2027, 4, 1), Cycle.MONTHLY, 0, JERUSALEM)  # 30 days
    assert overlap_days(period, date(2027, 4, 16), None) == 15
    assert overlap_days(period, date(2027, 1, 1), date(2027, 4, 11)) == 10
    assert overlap_days(period, date(2027, 5, 2), None) == 0
    assert overlap_days(period, date(2026, 1, 1), None) == period.days

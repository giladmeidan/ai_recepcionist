"""Billing periods in the business's own time zone (ADR-038). Pure: no clock, no I/O.

A subscription has a cycle (monthly or yearly) and an anchor, the local date its first
period starts. Period n starts at local midnight of the anchor date moved n months (12n
for yearly); a day of month the target month lacks is clamped to its last day, and the
next month goes back to the anchor's day (anchor 31 January: 28 or 29 February, then 31
March). A period is half open, [start, end), and both ends are aware UTC instants, so
the ledger's `recorded_at` (the database clock) falls in exactly one period. The zone is
passed in by the caller (it holds the business's `tzdata` zone); this module never asks
the machine for one.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from enum import StrEnum
from zoneinfo import ZoneInfo

__all__ = ["Cycle", "Period", "overlap_days", "period_at", "period_number"]


class Cycle(StrEnum):
    MONTHLY = "monthly"
    YEARLY = "yearly"

    @property
    def months(self) -> int:
        return 1 if self is Cycle.MONTHLY else 12


def _shift(anchor: date, months: int) -> date:
    total = anchor.year * 12 + (anchor.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _midnight(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, time(0), tzinfo=zone).astimezone(UTC)


@dataclass(frozen=True, slots=True)
class Period:
    """Period `number` of a subscription: local dates [first_day, end_day), instants
    [start, end) in UTC."""

    number: int
    first_day: date
    end_day: date
    start: datetime
    end: datetime

    @property
    def days(self) -> int:
        return (self.end_day - self.first_day).days

    def contains(self, instant: datetime) -> bool:
        return self.start <= _aware(instant) < self.end


def _aware(instant: datetime) -> datetime:
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("a naive datetime has no instant: pass an aware one")
    return instant.astimezone(UTC)


def period_number(anchor: date, cycle: Cycle, number: int, zone: ZoneInfo) -> Period:
    """Period `number` (0 is the first) from `anchor`."""
    if number < 0:
        raise ValueError("a period number is not negative")
    first = _shift(anchor, number * cycle.months)
    end = _shift(anchor, (number + 1) * cycle.months)
    return Period(number, first, end, _midnight(first, zone), _midnight(end, zone))


def period_at(anchor: date, cycle: Cycle, instant: datetime, zone: ZoneInfo) -> Period:
    """The period that holds `instant`. Refuses an instant before the first period."""
    moment = _aware(instant)
    local = moment.astimezone(zone).date()
    months = (local.year - anchor.year) * 12 + (local.month - anchor.month)
    guess = max(0, months // cycle.months)
    for number in (guess - 1, guess, guess + 1):
        if number < 0:
            continue
        period = period_number(anchor, cycle, number, zone)
        if period.contains(moment):
            return period
    raise ValueError("the instant is before the subscription's first period")


def overlap_days(period: Period, active_from: date, active_to: date | None) -> int:
    """Local days of `period` inside [active_from, active_to); None is open-ended.
    The numerator of a proration whose denominator is `period.days`."""
    start = max(period.first_day, active_from)
    end = period.end_day if active_to is None else min(period.end_day, active_to)
    return max(0, (end - start).days)

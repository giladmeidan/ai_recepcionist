"""The rating engine: what a subscription owes for one period (B4, ADR-038).

`rate()` is pure. It reads no database and no clock and does no I/O: it takes what the
subscription pinned (items, each a catalog price id), the period, the usage totals per
metric and the adjustments, and returns a `StatementDraft`. The owner's preview and the
period close (B5) call this same function; the close's inputs are the period's end.

Rules, in the order the lines come out:

1. Per item, a `base` line when it is active for the whole period, a `proration`
   line (`prorate(price x quantity, overlap days, period days)`) when for part of
   it, none when not at all. An item is active over local dates
   [active_from, active_to).
2. Allowances are summed per metric over the active items (an addon adds to the
   plan's), each times its quantity and prorated by its active days
   (`round_half_up(included x quantity x days, period days)`, units, once per item;
   the owner's decision of 2026-12-16). Past the
   sum, an `overage` line per metric: `ceil((used - included) / block) x price`,
   with the block and price of the item that sells it (a plan before an addon, then
   the one active longest in the period, then the later start, then the price id).
   If no active item sells overage for a metric, there is no line and the metric is
   listed in `limits_exceeded`.
3. A TRIAL (T455, ADR-038 note; `Trial`): in the period that holds it, items and usage
   start at the trial's last day's end, so the trial's days and units are not billed.
   The units it recorded are free up to the sum of the items' `trial_included` (each
   times its quantity, whole, not prorated); past it, a `trial_overage` line per metric,
   `ceil((used - included) / block) x price` at that allowance's block price, with no
   plan fee. A metric no item gives a `trial_included` has no line: an unset threshold
   means a trial's use is free. A period wholly inside the trial has no base lines and,
   at most, those lines.
4. `percent` adjustments apply, each, to the sum of the lines above (so they add up
   and together cannot pass 100%). `credit` adjustments come last, in the order
   given, each only as far as the net still allows; what is left over is
   `carry_forward`. So the net is never negative and always equals the sum of the
   lines.
5. VAT once on the net, at the rate in force on the period's first day.
   Gross = net + VAT.

All prices of a draft share one currency. Anything that cannot be rated raises
`RatingError`; nothing is guessed.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Literal, NamedTuple

from aibos_api.modules.billing.catalog import Catalog, Price
from aibos_api.modules.billing.money import (
    BASIS_POINTS,
    Money,
    prorate,
    round_half_up,
    vat_on,
)
from aibos_api.modules.billing.periods import Period, overlap_days

__all__ = [
    "Adjustment",
    "Line",
    "LineKind",
    "PinnedItem",
    "RatingError",
    "StatementDraft",
    "Trial",
    "included_units",
    "rate",
    "trial_free_units",
]


class RatingError(ValueError):
    """The inputs cannot be rated."""


class LineKind(StrEnum):
    BASE = "base"
    PRORATION = "proration"
    OVERAGE = "overage"
    TRIAL_OVERAGE = "trial_overage"
    ADJUSTMENT = "adjustment"


def _whole(value: object, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise RatingError(f"{what} must be a whole number, not {value!r}")
    return value


@dataclass(frozen=True, slots=True)
class PinnedItem:
    """A catalog price the subscription holds, `quantity` times, over local dates
    [active_from, active_to); `active_to` None is open-ended."""

    price_id: str
    quantity: int
    active_from: date
    active_to: date | None = None


@dataclass(frozen=True, slots=True)
class Trial:
    """The subscription's free trial inside the period being rated: `end_day` is the
    first local day that is billed (the trial covers [period.first_day, end_day), so it
    is after the first day and at most the period's end), and `usage` is what the ledger
    recorded per metric in the trial's own window. The `usage` passed to `rate` is then
    only what was recorded from `end_day` on."""

    end_day: date
    usage: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class Adjustment:
    """A discount: a `credit` of `amount_minor`, or a `percent` of `basis_points`."""

    kind: Literal["credit", "percent"]
    reason: str
    amount_minor: int | None = None
    basis_points: int | None = None

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise RatingError("an adjustment needs a reason")
        if self.kind == "credit":
            if (
                self.basis_points is not None
                or _whole(self.amount_minor, "a credit") <= 0
            ):
                raise RatingError("a credit is a positive amount in minor units")
        elif self.kind == "percent":
            if self.amount_minor is not None:
                raise RatingError(
                    "a percent adjustment has basis points, not an amount"
                )
            if not 0 < _whole(self.basis_points, "a percent") <= BASIS_POINTS:
                raise RatingError("a percent is between 1 and 10000 basis points")
        else:
            raise RatingError(f"unknown adjustment kind {self.kind!r}")

    @classmethod
    def credit(cls, amount_minor: int, reason: str) -> Adjustment:
        return cls("credit", reason, amount_minor=amount_minor)

    @classmethod
    def percent(cls, basis_points: int, reason: str) -> Adjustment:
        return cls("percent", reason, basis_points=basis_points)


@dataclass(frozen=True, slots=True)
class Line:
    kind: LineKind
    price_id: str | None  # an adjustment has none
    metric: str | None  # only an overage has one
    quantity: int  # items, blocks of overage, or 1 for an adjustment
    amount: Money  # negative for an adjustment
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class StatementDraft:
    lines: tuple[Line, ...]
    net: Money
    vat: Money
    gross: Money
    vat_basis_points: int
    carry_forward: Money  # credit that did not fit under the net, for the next period
    limits_exceeded: tuple[
        str, ...
    ]  # metrics used past an allowance no one sells overage for
    fingerprint: str  # sha256 of the canonical lines and totals


@dataclass(frozen=True, slots=True)
class _Active:
    item: PinnedItem
    price: Price
    days: int  # local days of the period the item is active


def _active_items(
    catalog: Catalog,
    period: Period,
    items: Sequence[PinnedItem],
    floor: date | None = None,
) -> tuple[str, list[_Active]]:
    """The items active in `period` (from `floor` on, when a trial covers the start of
    it), sorted. Every item is validated, active or not."""
    if not items:
        raise RatingError("the subscription has no items")
    prices: list[Price] = []
    for item in items:
        try:
            prices.append(catalog.price(item.price_id))
        except KeyError:
            raise RatingError(f"price {item.price_id} is not in the catalog") from None
        if _whole(item.quantity, "quantity") < 1:
            raise RatingError(f"{item.price_id}: quantity must be at least 1")
        if item.active_to is not None and item.active_to <= item.active_from:
            raise RatingError(f"{item.price_id}: the active range is empty")
    currencies = {p.currency for p in prices}
    if len(currencies) > 1:
        raise RatingError(f"items in more than one currency: {sorted(currencies)}")
    active = [
        _Active(
            item,
            price,
            overlap_days(
                period,
                item.active_from if floor is None else max(item.active_from, floor),
                item.active_to,
            ),
        )
        for item, price in zip(items, prices, strict=True)
    ]
    months = (period.end_day.year - period.first_day.year) * 12 + (
        period.end_day.month - period.first_day.month
    )
    rated = [a for a in active if a.days > 0]
    for entry in rated:
        if entry.price.cycle.months != months:
            raise RatingError(
                f"{entry.price.id}: its cycle is {entry.price.cycle.value}, "
                f"the period is {months} month(s)"
            )
    # the same subscription gives the same lines, whatever order the caller read it in
    rated.sort(
        key=lambda a: (
            a.price.kind != "plan",
            a.price.id,
            a.item.active_from,
            a.item.active_to or date.max,
            a.item.quantity,
        )
    )
    return prices[0].currency, rated


def _check_usage(catalog: Catalog, usage: Mapping[str, int]) -> None:
    known = {m.code for m in catalog.metrics}
    for metric, used in usage.items():
        if metric not in known:
            raise RatingError(f"{metric} is not a metric of the catalog")
        if _whole(used, f"usage of {metric}") < 0:
            raise RatingError(f"usage of {metric} is negative")


def _included(active: list[_Active], period_days: int) -> dict[str, int]:
    """Units each metric includes over the active items: each item's allowance times its
    quantity, prorated by its active days and rounded half up once per item."""
    included: dict[str, int] = defaultdict(int)
    for entry in active:
        for allowance in entry.price.allowances:
            included[allowance.metric] += round_half_up(
                allowance.included * entry.item.quantity * entry.days, period_days
            )
    return dict(included)


def included_units(
    catalog: Catalog,
    period: Period,
    items: Sequence[PinnedItem],
    floor: date | None = None,
) -> dict[str, int]:
    """The allowance of each metric the subscription's items include in `period`, in
    units (the same arithmetic `rate` uses for the overage). `floor` is a trial's end
    day: the items count from it on, as in `rate`. Pure. A metric no active item
    includes is absent. Raises `RatingError` for what cannot be rated."""
    _, active = _active_items(catalog, period, items, floor)
    return _included(active, period.days)


def _overage_lines(
    active: list[_Active], usage: Mapping[str, int], currency: str, period_days: int
) -> tuple[list[Line], tuple[str, ...]]:
    included = _included(active, period_days)
    sellers: dict[str, list[tuple[_Active, int, int]]] = defaultdict(list)
    for entry in active:
        for allowance in entry.price.allowances:
            if allowance.overage is not None:
                sellers[allowance.metric].append(
                    (entry, allowance.overage.block, allowance.overage.price_minor)
                )
    lines: list[Line] = []
    limits: list[str] = []
    for metric in sorted(usage):
        extra = usage[metric] - included.get(metric, 0)
        if extra <= 0:
            continue
        if not sellers[metric]:
            limits.append(metric)
            continue
        entry, block, price_minor = max(
            sellers[metric],
            key=lambda s: (
                s[0].price.kind == "plan",
                s[0].days,
                s[0].item.active_from,
                s[0].price.id,
            ),
        )
        blocks = -(-extra // block)
        lines.append(
            Line(
                LineKind.OVERAGE,
                entry.price.id,
                metric,
                blocks,
                Money(price_minor, currency).times(blocks),
            )
        )
    return lines, tuple(limits)


class _TrialHolder(NamedTuple):
    """One allowance that gives a metric free trial units: its price, the units it gives
    (`trial_included` x the item's quantity) and the block and price of its overage."""

    price: Price
    units: int
    block: int
    price_minor: int


def _trial_holders(
    catalog: Catalog, period: Period, items: Sequence[PinnedItem], trial: Trial
) -> dict[str, list[_TrialHolder]]:
    """Per metric, the allowances of the items that are part of the subscription during
    the trial and set a `trial_included`. The one place that decides which items count
    and what each gives: `trial_free_units` (what is left of a trial) and the
    `trial_overage` lines (what is billed past it) both read it, so they cannot
    disagree."""
    if not period.first_day < trial.end_day <= period.end_day:
        raise RatingError("the trial does not fit in the period it is rated in")
    holders: dict[str, list[_TrialHolder]] = defaultdict(list)
    for item in items:
        if item.active_from >= trial.end_day or (
            item.active_to is not None and item.active_to <= period.first_day
        ):
            continue  # not part of the subscription during the trial
        try:
            price = catalog.price(item.price_id)
        except KeyError:
            raise RatingError(f"price {item.price_id} is not in the catalog") from None
        for allowance in price.allowances:
            if allowance.trial_included is None:
                continue
            assert allowance.overage is not None  # the catalog refuses one without
            holders[allowance.metric].append(
                _TrialHolder(
                    price,
                    allowance.trial_included * item.quantity,
                    allowance.overage.block,
                    allowance.overage.price_minor,
                )
            )
    return holders


def trial_free_units(
    catalog: Catalog, period: Period, items: Sequence[PinnedItem], trial: Trial
) -> dict[str, int]:
    """The units of each metric a trial includes free: the sum over the items that are
    part of the subscription during it of `trial_included x quantity`, whole, not
    prorated. A metric not in the result has no threshold: its trial use is free
    without limit. Pure; `trial.usage` is not read."""
    return {
        metric: sum(h.units for h in held)
        for metric, held in _trial_holders(catalog, period, items, trial).items()
    }


def _trial_lines(
    catalog: Catalog,
    period: Period,
    items: Sequence[PinnedItem],
    trial: Trial,
    currency: str,
) -> list[Line]:
    """The `trial_overage` lines: per metric, the trial's units past the free threshold
    the items give it, at the block price of the allowance that gives it. A metric with
    no threshold has none."""
    holders = _trial_holders(catalog, period, items, trial)
    _check_usage(catalog, trial.usage)
    lines: list[Line] = []
    for metric in sorted(trial.usage):
        if metric not in holders:
            continue
        included = sum(h.units for h in holders[metric])
        extra = trial.usage[metric] - included
        if extra <= 0:
            continue
        sells = max(holders[metric], key=lambda h: (h.price.kind == "plan", h.price.id))
        blocks = -(-extra // sells.block)
        lines.append(
            Line(
                LineKind.TRIAL_OVERAGE,
                sells.price.id,
                metric,
                blocks,
                Money(sells.price_minor, currency).times(blocks),
            )
        )
    return lines


def _fingerprint(draft: StatementDraft) -> str:
    canonical = {
        "lines": [
            [
                line.kind.value,
                line.price_id,
                line.metric,
                line.quantity,
                line.amount.minor,
                line.amount.currency,
                line.reason,
            ]
            for line in draft.lines
        ],
        "net": draft.net.minor,
        "vat": draft.vat.minor,
        "gross": draft.gross.minor,
        "currency": draft.net.currency,
        "vat_basis_points": draft.vat_basis_points,
        "carry_forward": draft.carry_forward.minor,
        "limits_exceeded": list(draft.limits_exceeded),
    }
    text = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def rate(
    catalog: Catalog,
    period: Period,
    items: Sequence[PinnedItem],
    usage: Mapping[str, int],
    adjustments: Sequence[Adjustment] = (),
    trial: Trial | None = None,
) -> StatementDraft:
    """The statement draft for `period`. Pure: the same inputs give the same draft.

    With a `trial` (T455) the items start at its end, `usage` is what was recorded from
    its end on, and the trial's own units can only add `trial_overage` lines."""
    currency, active = _active_items(
        catalog, period, items, None if trial is None else trial.end_day
    )
    _check_usage(catalog, usage)

    lines: list[Line] = []
    for entry in active:
        amount = entry.price.amount.times(entry.item.quantity)
        if entry.days == period.days:
            lines.append(
                Line(LineKind.BASE, entry.price.id, None, entry.item.quantity, amount)
            )
        else:
            lines.append(
                Line(
                    LineKind.PRORATION,
                    entry.price.id,
                    None,
                    entry.item.quantity,
                    prorate(amount, entry.days, period.days),
                )
            )
    overage, limits = _overage_lines(active, usage, currency, period.days)
    lines += overage
    if trial is not None:
        lines += _trial_lines(catalog, period, items, trial, currency)

    charged = sum((line.amount.minor for line in lines), 0)
    percents = [a for a in adjustments if a.kind == "percent"]
    if sum(a.basis_points or 0 for a in percents) > BASIS_POINTS:
        raise RatingError("percent adjustments together pass 100%")
    # Rounded once on the sum, then split over the lines: the shares are floors and
    # the last line takes the rest, so they add up to the total, which is at most
    # `charged` (the basis points add up to at most 100%): the net cannot go below 0.
    total_bp = sum(a.basis_points or 0 for a in percents)
    off_total = round_half_up(charged * total_bp, BASIS_POINTS)
    shares = (
        [off_total * (a.basis_points or 0) // total_bp for a in percents]
        if percents
        else []
    )
    if shares:
        shares[-1] += off_total - sum(shares)
    for adjustment, off in zip(percents, shares, strict=True):
        if off:
            lines.append(
                Line(
                    LineKind.ADJUSTMENT,
                    None,
                    None,
                    1,
                    Money(-off, currency),
                    adjustment.reason,
                )
            )
    remaining = max(0, charged - off_total)
    carry = 0
    for adjustment in (a for a in adjustments if a.kind == "credit"):
        asked = adjustment.amount_minor or 0
        applied = min(asked, remaining)
        carry += asked - applied
        remaining -= applied
        if applied:
            lines.append(
                Line(
                    LineKind.ADJUSTMENT,
                    None,
                    None,
                    1,
                    Money(-applied, currency),
                    adjustment.reason,
                )
            )

    net = Money(remaining, currency)
    vat_bp = catalog.vat_basis_points(period.first_day)
    vat = vat_on(net, vat_bp)
    unsigned = StatementDraft(
        tuple(lines), net, vat, net + vat, vat_bp, Money(carry, currency), limits, ""
    )
    return StatementDraft(
        unsigned.lines,
        net,
        vat,
        unsigned.gross,
        vat_bp,
        unsigned.carry_forward,
        limits,
        _fingerprint(unsigned),
    )

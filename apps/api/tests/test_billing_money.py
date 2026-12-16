"""Money (B1, ADR-038): whole minor units, one currency, one rounding rule."""

import random
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import pytest
from aibos_api.modules.billing.money import (
    CurrencyMismatch,
    Money,
    prorate,
    round_half_up,
    vat_on,
)


@pytest.mark.parametrize("minor", [1.0, 1.5, True, Decimal(1), "100", None])
def test_an_amount_that_is_not_an_int_is_refused(minor: Any) -> None:
    with pytest.raises(TypeError):
        Money(minor, "ILS")


@pytest.mark.parametrize("currency", ["ils", "JPY", "", "ILSX"])
def test_an_unsupported_currency_is_refused(currency: str) -> None:
    with pytest.raises(ValueError):
        Money(100, currency)


def test_amounts_of_two_currencies_never_combine() -> None:
    with pytest.raises(CurrencyMismatch):
        _ = Money(1, "ILS") + Money(1, "USD")
    with pytest.raises(CurrencyMismatch):
        _ = Money(1, "ILS") < Money(1, "USD")
    with pytest.raises(TypeError):
        _ = Money(1, "ILS") + 1  # type: ignore[operator]


def test_arithmetic_stays_in_minor_units() -> None:
    a, b = Money(19900, "ILS"), Money(2900, "ILS")
    assert a + b == Money(22800, "ILS")
    assert b - a == Money(-17000, "ILS")
    assert (b - a).is_negative and -(b - a) == Money(17000, "ILS")
    assert b.times(3) == Money(8700, "ILS")
    assert Money.zero("ILS") < b <= Money(2900, "ILS")
    with pytest.raises(TypeError):
        b.times(1.5)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("numerator", "denominator", "expected"),
    [
        (5, 10, 1),
        (4, 10, 0),
        (15, 10, 2),
        (-5, 10, -1),
        (-15, 10, -2),
        (0, 7, 0),
        (1, 3, 0),
        (2, 3, 1),
    ],
)
def test_half_rounds_away_from_zero(
    numerator: int, denominator: int, expected: int
) -> None:
    assert round_half_up(numerator, denominator) == expected


def test_rounding_agrees_with_decimal_half_up_on_many_ratios() -> None:
    rng = random.Random(38)
    for _ in range(5000):
        n, d = rng.randint(-(10**9), 10**9), rng.randint(1, 10**6)
        exact = (Decimal(n) / Decimal(d)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
        assert round_half_up(n, d) == int(exact), (n, d)


def test_vat_is_computed_once_on_the_total() -> None:
    net = Money(19900 + 4900, "ILS")
    assert vat_on(net, 1800) == Money(4464, "ILS")  # 24800 * 0.18 = 4464
    assert vat_on(Money(1, "ILS"), 1800) == Money(0, "ILS")
    assert vat_on(Money(3, "ILS"), 1800) == Money(1, "ILS")  # 0.54 rounds up
    with pytest.raises(ValueError):
        vat_on(net, 10001)


def test_a_split_period_prorates_to_the_whole_within_one_agora_per_split() -> None:
    rng = random.Random(1)
    for _ in range(2000):
        amount = Money(rng.randint(0, 10**7), "ILS")
        whole = rng.choice([28, 29, 30, 31, 365, 366])
        cut = rng.randint(0, whole)
        parts = prorate(amount, cut, whole) + prorate(amount, whole - cut, whole)
        assert abs(parts.minor - amount.minor) <= 1
    assert prorate(Money(19900, "ILS"), 15, 30) == Money(9950, "ILS")
    with pytest.raises(ValueError):
        prorate(Money(100, "ILS"), 31, 30)

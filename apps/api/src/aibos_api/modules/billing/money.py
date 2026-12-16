"""Money as whole minor units with a currency (ADR-038).

Every amount the billing engine handles is an `int` of minor units (agorot for ILS)
and its ISO 4217 code, together. There is no float anywhere: a float, a bool or a
`Decimal` is refused where an amount is expected. Arithmetic across currencies is
refused. Rounding happens in exactly one way, `round_half_up` on an exact ratio of
integers (half away from zero), and only where a ratio is taken: VAT on a total and a
prorated share. Prices are stored before VAT; VAT is computed once, on a total.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

__all__ = [
    "BASIS_POINTS",
    "CURRENCIES",
    "CurrencyMismatch",
    "Money",
    "prorate",
    "round_half_up",
    "vat_on",
]

# Currencies the engine accepts, all with two decimal places. Adding one with another
# exponent (JPY has none) needs the exponent in this table first.
CURRENCIES: Final = frozenset({"ILS", "USD", "EUR"})
BASIS_POINTS: Final = 10_000  # a rate of 18% is 1800 basis points


class CurrencyMismatch(ValueError):
    """Two amounts of different currencies were combined."""


def _whole(value: object, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{what} must be an int, not {type(value).__name__}")
    return value


def round_half_up(numerator: int, denominator: int) -> int:
    """`numerator / denominator` rounded to the nearest int, a half away from zero.

    Exact: integer arithmetic only, so 0.5 is never 0.49999.
    """
    _whole(numerator, "numerator")
    if _whole(denominator, "denominator") <= 0:
        raise ValueError("the denominator must be positive")
    sign = -1 if numerator < 0 else 1
    quotient, remainder = divmod(abs(numerator), denominator)
    if 2 * remainder >= denominator:
        quotient += 1
    return sign * quotient


@dataclass(frozen=True, slots=True, order=False)
class Money:
    """`minor` units of `currency`. Immutable; compare only within one currency."""

    minor: int
    currency: str

    def __post_init__(self) -> None:
        _whole(self.minor, "minor")
        if self.currency not in CURRENCIES:
            raise ValueError(f"unsupported currency {self.currency!r}")

    @classmethod
    def zero(cls, currency: str) -> Money:
        return cls(0, currency)

    def _same(self, other: object) -> Money:
        if not isinstance(other, Money):
            raise TypeError(f"cannot combine Money with {type(other).__name__}")
        if other.currency != self.currency:
            raise CurrencyMismatch(f"{self.currency} and {other.currency}")
        return other

    def __add__(self, other: Money) -> Money:
        return Money(self.minor + self._same(other).minor, self.currency)

    def __sub__(self, other: Money) -> Money:
        return Money(self.minor - self._same(other).minor, self.currency)

    def __neg__(self) -> Money:
        return Money(-self.minor, self.currency)

    def times(self, quantity: int) -> Money:
        """This amount `quantity` times (a whole number of units or blocks)."""
        return Money(self.minor * _whole(quantity, "quantity"), self.currency)

    def __lt__(self, other: Money) -> bool:
        return self.minor < self._same(other).minor

    def __le__(self, other: Money) -> bool:
        return self.minor <= self._same(other).minor

    def __gt__(self, other: Money) -> bool:
        return self.minor > self._same(other).minor

    def __ge__(self, other: Money) -> bool:
        return self.minor >= self._same(other).minor

    @property
    def is_negative(self) -> bool:
        return self.minor < 0


def vat_on(net: Money, rate_basis_points: int) -> Money:
    """The VAT on a net total at `rate_basis_points` (1800 is 18%), rounded once."""
    if not 0 <= _whole(rate_basis_points, "rate") <= BASIS_POINTS:
        raise ValueError("a VAT rate is between 0 and 10000 basis points")
    return Money(
        round_half_up(net.minor * rate_basis_points, BASIS_POINTS), net.currency
    )


def prorate(amount: Money, used: int, whole: int) -> Money:
    """`used / whole` of `amount` (days of a period), rounded once."""
    if _whole(whole, "whole") <= 0 or not 0 <= _whole(used, "used") <= whole:
        raise ValueError("used must be between 0 and a positive whole")
    return Money(round_half_up(amount.minor * used, whole), amount.currency)

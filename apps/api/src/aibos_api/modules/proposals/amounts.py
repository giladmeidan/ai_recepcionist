"""An amount in a service's description that is not its price (T209, retro P2): "כולל פן
בתוספת 50 ש״ח" under a price of 80. Pure code. It only WARNS on the review screen
("כדאי לבדוק"); it never blocks an approval and is stored nowhere. An amount is a number
next to ₪, ש״ח, ש"ח, שקל or שקלים; a number without one (45 minutes) is not money."""

import re
from dataclasses import dataclass
from decimal import Decimal

_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_WORD = r"ש\"ח|ש״ח|ש''ח|שקלים|שקל"
_AMOUNT = re.compile(
    rf"(?<![\d.,])(?:₪\s*(?P<after>{_NUMBER})|(?P<before>{_NUMBER})\s*(?:₪|{_WORD}))"
)
_WITH_AMOUNT = ("fixed", "from")


@dataclass(frozen=True)
class AmountMismatch:
    """What the description states, and the price it does not agree with."""

    described: Decimal
    price: Decimal


def amounts_in(text: str) -> list[Decimal]:
    """The amounts a text states, in the order it states them."""
    return [
        Decimal((found["after"] or found["before"]).replace(",", ""))
        for found in _AMOUNT.finditer(text)
    ]


def price_mismatch(
    description: str | None, price_kind: str | None, price_amount: Decimal | None
) -> AmountMismatch | None:
    """The first amount the description states that is not the price, when the service
    has a price (fixed, or "from"). None for no description, no price, or "on
    consultation"."""
    if not description or price_kind not in _WITH_AMOUNT or price_amount is None:
        return None
    for described in amounts_in(description):
        if described != price_amount:
            return AmountMismatch(described, price_amount)
    return None

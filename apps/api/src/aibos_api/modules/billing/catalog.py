"""The price catalog: a checked-in, versioned data file validated here (ADR-038).

`packages/domain-schemas/billing-catalog.v1.json` lists the billable metrics, the
features a price grants, the prices and the VAT rates. It is not a table: the schema
self-check knows only tenant and queue relations, and the house style for platform data
is a file read by code (`salon-template.json`, `simulation-lines.v1.json`).

A price id means one price forever. `billing-catalog.lock.json` holds a fingerprint of
every id ever published; a test fails if an id disappears or its fingerprint changes.
A new price is a new id, added to the lock on purpose (`make billing-catalog
ARGS=--write-lock`, which only ever adds). Prices are before VAT, in minor units.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from functools import cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aibos_api.modules.billing.money import CURRENCIES, Money
from aibos_api.modules.billing.periods import Cycle

__all__ = [
    "CATALOG_PATH",
    "LOCK_PATH",
    "Allowance",
    "Catalog",
    "Metric",
    "Overage",
    "Price",
    "VatRate",
    "fingerprints",
    "load_catalog",
    "lock_problems",
]

_ROOT = Path(__file__).resolve().parents[6]
CATALOG_PATH = _ROOT / "packages/domain-schemas/billing-catalog.v1.json"
LOCK_PATH = _ROOT / "packages/domain-schemas/billing-catalog.lock.json"

Code = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_-]*)+$")]
PriceId = Annotated[
    str, Field(pattern=r"^(plan|addon)\.[a-z0-9-]+\.(monthly|yearly)\.[a-z]{3}\.v\d+$")
]
Minor = Annotated[int, Field(ge=0, strict=True)]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Metric(_Frozen):
    code: Code
    unit: Annotated[str, Field(pattern=r"^[a-z_]+$")]


class Overage(_Frozen):
    """`price_minor` for each started `block` of units past the allowance."""

    block: Annotated[int, Field(gt=0, strict=True)]
    price_minor: Minor


class Allowance(_Frozen):
    metric: Code
    included: Minor
    overage: (
        Overage | None
    )  # None: no overage is sold, use past the allowance is a limit
    # T455 (ADR-038 note, the owner's answer of 2026-12-16): units a TRIAL includes free
    # over the whole trial (not prorated); use past it is billed as a `trial_overage`
    # line at this metric's block price, with no plan fee. Unset (the default), a
    # trial's usage is free and unlimited. It needs an `overage` (a price for the
    # block). A fair-use foundation, not a pricing decision: the placeholder catalog
    # leaves it unset.
    trial_included: Minor | None = None

    @model_validator(mode="after")
    def _trial_has_a_price(self) -> Allowance:
        if self.trial_included is not None and self.overage is None:
            raise ValueError(
                f"{self.metric}: trial_included needs an overage to price the units "
                "past it"
            )
        return self


class Price(_Frozen):
    id: PriceId
    kind: Literal["plan", "addon"]
    cycle: Cycle
    currency: str
    amount_minor: Minor
    features: tuple[Code, ...]
    allowances: tuple[Allowance, ...]

    @model_validator(mode="after")
    def _consistent(self) -> Price:
        if self.currency not in CURRENCIES:
            raise ValueError(f"{self.id}: unsupported currency {self.currency}")
        _, _, cycle, currency, _ = self.id.split(".")
        if self.kind != self.id.split(".")[0] or cycle != self.cycle.value:
            raise ValueError(f"{self.id}: the id does not match its kind or cycle")
        if currency != self.currency.lower():
            raise ValueError(f"{self.id}: the id does not match its currency")
        metrics = [a.metric for a in self.allowances]
        if len(metrics) != len(set(metrics)):
            raise ValueError(f"{self.id}: two allowances for one metric")
        return self

    @property
    def amount(self) -> Money:
        return Money(self.amount_minor, self.currency)


class VatRate(_Frozen):
    country: Literal["IL"]
    basis_points: Annotated[int, Field(ge=0, le=10_000, strict=True)]
    effective_from: date


class Catalog(_Frozen):
    version: Annotated[int, Field(ge=1)]
    placeholder: bool
    note: str = ""
    metrics: tuple[Metric, ...]
    features: tuple[Code, ...]
    prices: tuple[Price, ...]
    vat_rates: tuple[VatRate, ...]

    @model_validator(mode="after")
    def _references(self) -> Catalog:
        for name, items in (
            ("metric", [m.code for m in self.metrics]),
            ("feature", list(self.features)),
            ("price", [p.id for p in self.prices]),
        ):
            if len(items) != len(set(items)):
                raise ValueError(f"a {name} is listed twice")
        metrics = {m.code for m in self.metrics}
        features = set(self.features)
        for price in self.prices:
            if unknown := set(price.features) - features:
                raise ValueError(f"{price.id}: unknown features {sorted(unknown)}")
            if unknown := {a.metric for a in price.allowances} - metrics:
                raise ValueError(f"{price.id}: unknown metrics {sorted(unknown)}")
        days = [r.effective_from for r in self.vat_rates]
        if not days or days != sorted(set(days)):
            raise ValueError("VAT rates must be listed by date, one per date")
        return self

    def price(self, price_id: str) -> Price:
        for price in self.prices:
            if price.id == price_id:
                return price
        raise KeyError(price_id)

    def vat_basis_points(self, on: date) -> int:
        """The rate in force on local date `on`."""
        rates = [r for r in self.vat_rates if r.effective_from <= on]
        if not rates:
            raise ValueError(f"no VAT rate in force on {on.isoformat()}")
        return rates[-1].basis_points


@cache
def load_catalog(path: Path = CATALOG_PATH) -> Catalog:
    return Catalog.model_validate_json(path.read_text("utf-8"))


def _canonical(price: Price) -> dict[str, Any]:
    """The price as JSON for its fingerprint. `trial_included` (T455) is left out while
    it is unset, so the fingerprint of every price locked before the field existed is
    the one it always was (an unset `overage` is still `null` in it); setting it on a
    locked id changes the fingerprint and the lock refuses, so it needs a new id."""
    data = price.model_dump(mode="json")
    for allowance in data["allowances"]:
        if allowance["trial_included"] is None:
            del allowance["trial_included"]
    return data


def fingerprints(catalog: Catalog) -> dict[str, str]:
    """sha256 of each price's canonical JSON: what the id is bound to forever."""
    return {
        price.id: hashlib.sha256(
            json.dumps(
                _canonical(price), sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest()
        for price in catalog.prices
    }


def lock_problems(catalog: Catalog, lock: dict[str, str]) -> list[str]:
    """What breaks the rule "an id means one price forever", and new ids not locked."""
    current = fingerprints(catalog)
    problems = [f"{i}: removed" for i in sorted(lock.keys() - current.keys())]
    problems += [
        f"{i}: changed after it was locked"
        for i in sorted(lock.keys() & current.keys())
        if lock[i] != current[i]
    ]
    problems += [f"{i}: not in the lock" for i in sorted(current.keys() - lock.keys())]
    return problems

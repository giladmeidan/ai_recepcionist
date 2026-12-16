"""The billing catalog (B1, ADR-038): the checked-in file loads, its references hold,
and a price id means one price forever (the lock)."""

import copy
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from aibos_api.modules.billing.catalog import (
    CATALOG_PATH,
    LOCK_PATH,
    Catalog,
    fingerprints,
    load_catalog,
    lock_problems,
)
from aibos_api.modules.billing.money import Money
from pydantic import ValidationError


def raw() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(CATALOG_PATH.read_text("utf-8"))
    return data


def lock() -> dict[str, str]:
    data: dict[str, str] = json.loads(LOCK_PATH.read_text("utf-8"))
    return data


def test_the_committed_catalog_loads_and_is_marked_placeholder() -> None:
    catalog = load_catalog()
    assert catalog.placeholder
    assert catalog.price("plan.placeholder.monthly.ils.v1").amount == Money(
        19900, "ILS"
    )


def test_every_price_id_is_locked_and_none_changed() -> None:
    """Fails when a locked price is edited or removed. A new price id needs
    `make billing-catalog ARGS=--write-lock` on purpose."""
    assert lock_problems(load_catalog(), lock()) == []


def test_editing_a_locked_price_is_caught() -> None:
    data = raw()
    data["prices"][0]["amount_minor"] += 100
    edited = Catalog.model_validate(data)
    assert lock_problems(edited, lock()) == [
        "plan.placeholder.monthly.ils.v1: changed after it was locked"
    ]
    data["prices"] = data["prices"][1:]
    assert "plan.placeholder.monthly.ils.v1: removed" in lock_problems(
        Catalog.model_validate(data), lock()
    )


def test_fingerprints_do_not_depend_on_key_order(tmp_path: Path) -> None:
    data = raw()
    shuffled = {k: data[k] for k in reversed(list(data))}
    shuffled["prices"] = [{k: p[k] for k in reversed(list(p))} for p in data["prices"]]
    path = tmp_path / "c.json"
    path.write_text(json.dumps(shuffled), "utf-8")
    assert fingerprints(load_catalog(path)) == fingerprints(load_catalog())


def test_vat_follows_its_effective_date() -> None:
    catalog = load_catalog()
    assert catalog.vat_basis_points(date(2024, 12, 31)) == 1700
    assert catalog.vat_basis_points(date(2025, 1, 1)) == 1800
    with pytest.raises(ValueError):
        catalog.vat_basis_points(date(2010, 1, 1))


def _broken(change: str) -> dict[str, Any]:
    data = copy.deepcopy(raw())
    price = data["prices"][0]
    if change == "float amount":
        price["amount_minor"] = 199.5
    elif change == "unknown metric":
        price["allowances"][0]["metric"] = "voice.minute"
    elif change == "unknown feature":
        price["features"] = ["voice.calls"]
    elif change == "duplicate id":
        data["prices"].append(copy.deepcopy(price))
    elif change == "id and cycle disagree":
        price["cycle"] = "yearly"
    elif change == "id and currency disagree":
        price["currency"] = "USD"
    elif change == "two allowances for a metric":
        price["allowances"].append(copy.deepcopy(price["allowances"][0]))
    elif change == "zero block":
        price["allowances"][0]["overage"]["block"] = 0
    elif change == "VAT out of order":
        data["vat_rates"].reverse()
    elif change == "extra field":
        price["discount"] = 10
    return data


@pytest.mark.parametrize(
    "change",
    [
        "float amount",
        "unknown metric",
        "unknown feature",
        "duplicate id",
        "id and cycle disagree",
        "id and currency disagree",
        "two allowances for a metric",
        "zero block",
        "VAT out of order",
        "extra field",
    ],
)
def test_a_broken_catalog_is_refused(change: str) -> None:
    with pytest.raises(ValidationError):
        Catalog.model_validate_json(json.dumps(_broken(change)))

"""A trial in the rating engine and the catalog (T455 D5, ADR-038 note): its days and
units are not billed; an optional `Allowance.trial_included` is a fair-use foundation
whose units past it become `trial_overage` lines; the lock never moves for it."""

import copy
import hashlib
import json
from datetime import date
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.billing.catalog import (
    CATALOG_PATH,
    LOCK_PATH,
    Catalog,
    fingerprints,
    load_catalog,
    lock_problems,
)
from aibos_api.modules.billing.periods import Cycle, Period, period_number
from aibos_api.modules.billing.rating import (
    Adjustment,
    LineKind,
    PinnedItem,
    RatingError,
    StatementDraft,
    Trial,
    rate,
)
from pydantic import ValidationError

JERUSALEM = ZoneInfo("Asia/Jerusalem")
BASIC = "plan.placeholder.monthly.ils.v1"
BOOKING = "addon.placeholder-booking.monthly.ils.v1"
FAIR = "plan.fair.monthly.ils.v1"  # a plan with a trial threshold, for these tests only
EXTRA = "addon.extra-turns.monthly.ils.v1"
TURN = "receptionist.turn"
PARTS = "whatsapp.outbound_part"
MARCH = period_number(date(2027, 3, 1), Cycle.MONTHLY, 0, JERUSALEM)  # 31 days
TRIAL_END = date(2027, 3, 15)  # 14 days of trial, 17 billed


def raw() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(CATALOG_PATH.read_text("utf-8"))
    return data


def _price(
    price_id: str, amount: int, allowances: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "id": price_id,
        "kind": price_id.split(".")[0],
        "cycle": "monthly",
        "currency": "ILS",
        "amount_minor": amount,
        "features": [],
        "allowances": allowances,
    }


def with_threshold(turns: int | None = 100, extra: int | None = None) -> Catalog:
    """The committed catalog plus a plan whose turn allowance is free for `turns` units
    over a trial (block of 100 turns at 2500) and an add-on with `extra` more."""
    data = raw()
    data["prices"] += [
        _price(
            FAIR,
            39900,
            [
                {
                    "metric": TURN,
                    "included": 1000,
                    "overage": {"block": 100, "price_minor": 2500},
                    "trial_included": turns,
                }
            ],
        ),
        _price(
            EXTRA,
            3000,
            [
                {
                    "metric": TURN,
                    "included": 200,
                    "overage": {"block": 50, "price_minor": 900},
                    "trial_included": extra,
                }
            ],
        ),
    ]
    return Catalog.model_validate(data)


def item(price_id: str, active_from: date = date(2027, 3, 1), **kw: Any) -> PinnedItem:
    return PinnedItem(price_id, 1, active_from, kw.get("active_to"))


def run(
    catalog: Catalog,
    items: list[PinnedItem],
    usage: dict[str, int] | None = None,
    trial_usage: dict[str, int] | None = None,
    end_day: date = TRIAL_END,
    adjustments: list[Adjustment] | None = None,
    period: Period = MARCH,
) -> StatementDraft:
    return rate(
        catalog,
        period,
        items,
        usage or {},
        adjustments or [],
        trial=Trial(end_day, trial_usage or {}),
    )


def kinds(draft: StatementDraft) -> list[tuple[str, int]]:
    return [(line.kind.value, line.amount.minor) for line in draft.lines]


# --- the trial's days and units are not billed (the threshold unset) -----------------


def test_a_trial_bills_the_days_after_it_and_not_its_units_with_no_threshold() -> None:
    catalog = load_catalog()  # the placeholder catalog sets no threshold
    draft = run(
        catalog,
        [item(BASIC)],
        usage={TURN: 100},
        trial_usage={TURN: 50_000, PARTS: 80_000},
    )
    # 17 of 31 days at 19900, and the trial's 130 000 units are not on the statement.
    assert kinds(draft) == [("proration", 10913)]  # 19900 * 17 / 31 = 10912.9
    assert draft.limits_exceeded == ()
    assert draft.net.minor == 10913


def test_the_allowance_of_the_billed_days_is_prorated_by_those_days_only() -> None:
    catalog = load_catalog()
    # 300 turns x 17/31 = 164.5 -> 165 included in the 17 billed days.
    assert kinds(run(catalog, [item(BASIC)], usage={TURN: 165})) == [
        ("proration", 10913)
    ]
    over = run(catalog, [item(BASIC)], usage={TURN: 166})
    assert [ln.kind for ln in over.lines] == [LineKind.PRORATION, LineKind.OVERAGE]


def test_a_period_wholly_in_the_trial_is_a_zero_statement() -> None:
    catalog = load_catalog()
    draft = run(
        catalog,
        [item(BASIC)],
        trial_usage={TURN: 999},
        end_day=MARCH.end_day,  # the trial ends with the period
    )
    assert draft.lines == () and draft.net.minor == 0 and draft.gross.minor == 0


# --- the optional threshold ----------------------------------------------------------


def test_units_past_the_threshold_are_a_trial_overage_at_the_block_price() -> None:
    catalog = with_threshold(100)
    at = run(catalog, [item(FAIR)], trial_usage={TURN: 100})
    assert [ln.kind for ln in at.lines] == [
        LineKind.PRORATION
    ]  # exactly at it: no line
    one_over = run(catalog, [item(FAIR)], trial_usage={TURN: 101})
    line = one_over.lines[-1]
    assert line.kind is LineKind.TRIAL_OVERAGE
    assert (line.price_id, line.metric, line.quantity) == (FAIR, TURN, 1)
    assert line.amount.minor == 2500
    two_blocks = run(catalog, [item(FAIR)], trial_usage={TURN: 201})
    assert (
        two_blocks.lines[-1].quantity == 2 and two_blocks.lines[-1].amount.minor == 5000
    )
    # No plan fee for the trial's days: only the 17 billed days are on the base line.
    assert one_over.lines[0].kind is LineKind.PRORATION
    assert one_over.lines[0].amount.minor == 21881  # 39900 * 17 / 31 = 21880.6 -> 21881


def test_a_metric_with_no_threshold_has_no_line_whatever_it_used() -> None:
    catalog = with_threshold(100)
    draft = run(catalog, [item(FAIR)], trial_usage={PARTS: 1_000_000})
    assert [ln.kind for ln in draft.lines] == [LineKind.PRORATION]
    assert draft.limits_exceeded == ()


def test_a_period_wholly_in_the_trial_has_only_the_trial_overage() -> None:
    catalog = with_threshold(100)
    draft = run(catalog, [item(FAIR)], trial_usage={TURN: 160}, end_day=MARCH.end_day)
    assert kinds(draft) == [("trial_overage", 2500)]
    assert draft.net.minor == 2500 and draft.vat.minor == 450


def test_thresholds_of_the_items_in_the_trial_add_up_and_the_plan_sets_the_price() -> (
    None
):
    catalog = with_threshold(100, extra=40)
    both = [item(FAIR), item(EXTRA)]
    assert [ln.kind for ln in run(catalog, both, trial_usage={TURN: 140}).lines].count(
        LineKind.TRIAL_OVERAGE
    ) == 0
    line = run(catalog, both, trial_usage={TURN: 141}).lines[-1]
    assert (line.kind, line.price_id, line.amount.minor) == (
        LineKind.TRIAL_OVERAGE,
        FAIR,  # a plan before an add-on, as the paid overage chooses
        2500,
    )


def test_an_item_that_began_after_the_trial_gives_it_no_threshold() -> None:
    catalog = with_threshold(100, extra=1000)
    later = [item(FAIR), item(EXTRA, active_from=TRIAL_END)]
    assert run(catalog, later, trial_usage={TURN: 101}).lines[-1].kind is (
        LineKind.TRIAL_OVERAGE
    )
    # The add-on, if it had been there from the first day, would have covered it.
    from_day_one = [item(FAIR), item(EXTRA)]
    assert LineKind.TRIAL_OVERAGE not in {
        ln.kind for ln in run(catalog, from_day_one, trial_usage={TURN: 101}).lines
    }


def test_a_percent_adjustment_applies_to_the_trial_overage_too() -> None:
    catalog = with_threshold(100)
    draft = run(
        catalog,
        [item(FAIR)],
        trial_usage={TURN: 101},
        end_day=MARCH.end_day,
        adjustments=[Adjustment.percent(1000, "ten")],
    )
    assert kinds(draft) == [("trial_overage", 2500), ("adjustment", -250)]
    assert draft.net.minor == 2250


def test_the_trial_must_fit_in_the_period_it_is_rated_in() -> None:
    catalog = load_catalog()
    for end_day in (MARCH.first_day, date(2027, 4, 2)):
        with pytest.raises(RatingError, match="does not fit"):
            run(catalog, [item(BASIC)], end_day=end_day)
    with pytest.raises(RatingError, match="not a metric"):
        run(catalog, [item(BASIC)], trial_usage={"x.y": 1})


def test_the_same_trial_gives_the_same_draft_and_fingerprint() -> None:
    catalog = with_threshold(100)
    one = run(catalog, [item(FAIR)], usage={TURN: 5}, trial_usage={TURN: 130})
    two = run(catalog, [item(FAIR)], usage={TURN: 5}, trial_usage={TURN: 130})
    assert one == two and one.fingerprint == two.fingerprint
    other = run(catalog, [item(FAIR)], usage={TURN: 5}, trial_usage={TURN: 131})
    assert other.fingerprint == one.fingerprint  # 130 and 131 are the same one block
    assert (
        run(catalog, [item(FAIR)], trial_usage={TURN: 230}).fingerprint
        != one.fingerprint
    )


# --- the field and the lock ----------------------------------------------------------


def test_a_threshold_needs_an_overage_to_price_the_units_past_it() -> None:
    data = raw()
    data["prices"][2]["allowances"][0]["trial_included"] = (
        10  # the add-on: overage null
    )
    with pytest.raises(ValidationError, match="needs an overage"):
        Catalog.model_validate(data)


def test_the_committed_lock_passes_unchanged_and_the_field_is_not_in_it() -> None:
    catalog = load_catalog()
    lock = json.loads(LOCK_PATH.read_text("utf-8"))
    assert lock_problems(catalog, lock) == []
    # Unset, the fingerprint is what it was before the field existed: it is the lock's.
    assert fingerprints(catalog) == {
        price_id: lock[price_id] for price_id in fingerprints(catalog)
    }


def test_setting_a_threshold_on_a_locked_id_fails_the_lock() -> None:
    data = copy.deepcopy(raw())
    data["prices"][0]["allowances"][0]["trial_included"] = 10
    edited = Catalog.model_validate(data)
    assert lock_problems(edited, json.loads(LOCK_PATH.read_text("utf-8"))) == [
        f"{BASIC}: changed after it was locked"
    ]


def test_a_new_id_with_a_threshold_is_only_unlocked_not_changed() -> None:
    catalog = with_threshold(100)
    lock = json.loads(LOCK_PATH.read_text("utf-8"))
    assert lock_problems(catalog, lock) == [
        f"{EXTRA}: not in the lock",
        f"{FAIR}: not in the lock",
    ]


def test_an_unset_overage_stays_in_the_fingerprint_as_null() -> None:
    """The fingerprint of a price is the hash of its JSON as the file wrote it (an
    add-on's `"overage": null` included), with no `trial_included` in it while unset."""
    written = next(p for p in raw()["prices"] if p["id"] == BOOKING)
    assert written["allowances"][0]["overage"] is None
    assert "trial_included" not in written["allowances"][0]
    expected = hashlib.sha256(
        json.dumps(written, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert fingerprints(load_catalog())[BOOKING] == expected

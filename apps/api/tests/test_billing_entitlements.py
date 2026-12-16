"""What the plan would limit (T458, `billing/entitlements.py`): the pure decision on
`Facts` (no database, no clock). Each reason and their order, what is NOT a limit (a
status that is only late, overage that is sold, a trial), the one rule shared with
`rate()` (the limit holds exactly when `rate` lists the metric), `counted`, `left`, and
the shape of the record. The read and the rest: `integration/test_billing_shadow.py`."""

import copy
import json
import random
import uuid
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.audit.service import _compact
from aibos_api.modules.billing.catalog import CATALOG_PATH, Catalog
from aibos_api.modules.billing.entitlements import (
    FEATURE_BOOKING,
    FEATURE_WHATSAPP,
    PAYLOAD_KEYS,
    Facts,
    Reason,
    Verdict,
    decide,
    left,
    payload_of,
)
from aibos_api.modules.billing.periods import Cycle, period_number
from aibos_api.modules.billing.rating import (
    LineKind,
    PinnedItem,
    RatingError,
    Trial,
    included_units,
    rate,
)
from aibos_api.modules.billing.statements import Windows
from aibos_api.modules.billing.subscriptions import NoSubscription, Status

JERUSALEM = ZoneInfo("Asia/Jerusalem")
PLAN = "plan.placeholder.monthly.ils.v1"
ADDON = "addon.placeholder-booking.monthly.ils.v1"
TURN = "receptionist.turn"
BOOKING = "booking.confirmed"
MARCH = period_number(date(2027, 3, 1), Cycle.MONTHLY, 0, JERUSALEM)  # 31 days
TODAY = date(2027, 3, 10)
TRIAL_END = date(2027, 3, 15)


def catalog(*, booking_included: int = 2, trial_turns: int | None = None) -> Catalog:
    """The committed catalog, with the booking add-on's allowance (no overage) set to
    `booking_included` and, when given, a trial threshold of `trial_turns` on the plan's
    turns (it has an overage price, which a threshold needs)."""
    data: dict[str, Any] = copy.deepcopy(json.loads(CATALOG_PATH.read_text("utf-8")))
    for price in data["prices"]:
        for allowance in price["allowances"]:
            if allowance["metric"] == BOOKING:
                allowance["included"] = booking_included
            if allowance["metric"] == TURN and trial_turns is not None:
                allowance["trial_included"] = trial_turns
    return Catalog.model_validate(data)


def facts(
    cat: Catalog,
    *,
    status: Status | None = Status.ACTIVE,
    prices: tuple[str, ...] = (PLAN, ADDON),
    usage: dict[str, int] | None = None,
    trial_usage: dict[str, int] | None = None,
    in_trial: bool = False,
    active_to: date | None = None,
) -> Facts:
    if status is None:
        return Facts(None, None, None, (), None, False)
    items = tuple(
        PinnedItem(p, 1, date(2027, 3, 1), active_to if p == ADDON else None)
        for p in prices
    )
    trial = Trial(TRIAL_END, trial_usage or {}) if in_trial else None
    windows = Windows(
        usage or {},
        trial_usage or {},
        TRIAL_END if in_trial else None,
        trial,
        included_units(cat, MARCH, items, TRIAL_END if in_trial else None),
    )
    return Facts(status, MARCH, TODAY, items, windows, in_trial)


def ask(
    cat: Catalog, f: Facts, metric: str = BOOKING, **options: Any
) -> Verdict | None:
    feature = FEATURE_BOOKING if metric == BOOKING else FEATURE_WHATSAPP
    return decide(f, cat, feature=feature, metric=metric, **options)


# --- each reason, and their order -----------------------------------------------------


def test_no_subscription_is_the_first_reason_and_has_no_period_or_count() -> None:
    cat = catalog()
    verdict = ask(cat, facts(cat, status=None))
    assert verdict == Verdict(Reason.NO_SUBSCRIPTION, BOOKING, "none", None, None, None)


def test_suspended_limits_whatever_else_is_true() -> None:
    cat = catalog()
    # No booking add-on and the allowance used: still `suspended`, status first.
    f = facts(cat, status=Status.SUSPENDED, prices=(PLAN,), usage={BOOKING: 9})
    verdict = ask(cat, f)
    assert verdict is not None and verdict.reason is Reason.SUSPENDED
    assert (verdict.status, verdict.period, verdict.included) == ("suspended", 0, None)


def test_a_missing_feature_beats_a_used_allowance() -> None:
    cat = catalog()
    f = facts(cat, prices=(PLAN,), usage={BOOKING: 9})
    verdict = ask(cat, f)
    assert verdict is not None and verdict.reason is Reason.FEATURE_NOT_INCLUDED
    assert verdict.included is None and verdict.used == 9


def test_an_item_that_ended_before_today_does_not_give_its_feature() -> None:
    cat = catalog()
    ended = facts(cat, active_to=date(2027, 3, 10))  # [1 March, 10 March): not today
    verdict = ask(cat, ended)
    assert verdict is not None and verdict.reason is Reason.FEATURE_NOT_INCLUDED
    on_its_last_day = facts(cat, active_to=date(2027, 3, 11))
    assert ask(cat, on_its_last_day) is None


def test_a_turn_needs_the_plans_feature_and_not_the_booking_addon() -> None:
    cat = catalog()
    assert ask(cat, facts(cat, prices=(PLAN,)), TURN) is None


def test_a_used_allowance_with_no_overage_price_is_the_last_reason() -> None:
    cat = catalog(booking_included=2)
    assert ask(cat, facts(cat, usage={BOOKING: 1})) is None
    assert ask(cat, facts(cat, usage={BOOKING: 2})) is None  # exactly the allowance
    verdict = ask(cat, facts(cat, usage={BOOKING: 3}))
    assert verdict == Verdict(Reason.ALLOWANCE_USED, BOOKING, "active", 3, 2, 0)


# --- what is not a limit --------------------------------------------------------------


@pytest.mark.parametrize("status", [Status.TRIALING, Status.ACTIVE, Status.PAST_DUE])
def test_a_trial_an_active_and_a_late_subscription_are_not_limited_by_status(
    status: Status,
) -> None:
    cat = catalog()
    assert ask(cat, facts(cat, status=status, usage={BOOKING: 1})) is None


def test_use_past_an_allowance_that_sells_overage_is_billed_not_limited() -> None:
    cat = catalog()
    plan_turns = included_units(cat, MARCH, facts(cat).items)[TURN]
    f = facts(cat, usage={TURN: plan_turns + 5000})
    assert ask(cat, f, TURN) is None
    draft = rate(cat, MARCH, list(f.items), {TURN: plan_turns + 5000})
    assert TURN not in draft.limits_exceeded
    assert any(line.metric == TURN for line in draft.lines)


def test_a_trial_past_its_threshold_is_billed_and_one_with_none_set_is_free() -> None:
    capped = catalog(trial_turns=100)
    for used in (99, 100, 101, 5000):
        f = facts(capped, in_trial=True, trial_usage={TURN: used})
        assert ask(capped, f, TURN) is None
    # no threshold at all: a trial's use is free, even of a metric with no overage
    free = catalog()
    f = facts(free, in_trial=True, trial_usage={BOOKING: 50})
    assert ask(free, f) is None


def test_a_trial_that_is_over_is_limited_like_any_active_subscription() -> None:
    cat = catalog(booking_included=2)
    # period 0, after the trial: the paid window's use against the prorated allowance
    f = facts(cat, status=Status.TRIALING, usage={BOOKING: 3})
    f = Facts(
        f.status,
        f.period,
        f.today,
        f.items,
        Windows(
            {BOOKING: 3},
            {BOOKING: 40},
            TRIAL_END,
            Trial(TRIAL_END, {BOOKING: 40}),
            included_units(cat, MARCH, f.items, TRIAL_END),
        ),
        False,
    )
    verdict = ask(cat, f)
    assert verdict is not None and verdict.reason is Reason.ALLOWANCE_USED
    assert verdict.used == 3  # the paid window's, not the trial's 40


# --- one rule with `rate`, and `counted` ----------------------------------------------


def test_the_limit_holds_exactly_when_rate_lists_the_metric_on_the_same_inputs() -> (
    None
):
    rng = random.Random(458)
    for _ in range(200):
        cat = catalog(booking_included=rng.randint(0, 6))
        prices = rng.choice([(PLAN, ADDON), (PLAN, ADDON), (PLAN,)])
        used = rng.randint(0, 9)
        f = facts(cat, prices=prices, usage={BOOKING: used} if used else {})
        verdict = ask(cat, f)
        feature_given = ADDON in prices
        if not feature_given:
            assert verdict is not None and verdict.reason is Reason.FEATURE_NOT_INCLUDED
            continue
        listed = (
            BOOKING
            in rate(
                cat, MARCH, list(f.items), {BOOKING: used} if used else {}
            ).limits_exceeded
        )
        assert (verdict is not None) is listed
        if verdict is not None:
            assert verdict.reason is Reason.ALLOWANCE_USED


def test_counted_false_differs_from_counted_true_by_the_quantity() -> None:
    cat = catalog(booking_included=2)
    f = facts(cat, usage={BOOKING: 2})
    assert ask(cat, f, counted=True) is None
    asked_first = ask(cat, f, counted=False)
    assert asked_first is not None and asked_first.used == 3
    # the same verdict as if that event were already in the ledger
    already = facts(cat, usage={BOOKING: 3})
    assert ask(cat, already, counted=True) == asked_first
    assert ask(cat, f, counted=False, quantity=0) == ask(cat, f, counted=True)


def test_counted_false_in_a_trial_adds_to_the_trials_own_use_not_the_paid_windows() -> (
    None
):
    cat = catalog(trial_turns=100)
    # No booking add-on: the verdict is a missing feature and says what the count was.
    f = facts(
        cat,
        prices=(PLAN,),
        in_trial=True,
        trial_usage={BOOKING: 4},
        usage={BOOKING: 70},
    )
    verdict = ask(cat, f, counted=False)
    assert verdict is not None and verdict.reason is Reason.FEATURE_NOT_INCLUDED
    assert verdict.used == 5  # the trial's 4 and the event, not the paid window's 70
    assert ask(cat, f, counted=True) is not None
    assert ask(cat, f, counted=True).used == 4  # type: ignore[union-attr]
    # Past a trial threshold is billed as a trial overage, never a limit.
    over = facts(cat, in_trial=True, trial_usage={TURN: 100})
    assert ask(cat, over, TURN, counted=False) is None


def test_later_units_are_taken_off_so_the_kth_of_a_turns_bookings_is_judged_alone() -> (
    None
):
    cat = catalog(booking_included=2)
    f = facts(cat, usage={BOOKING: 3})  # one before, two in the turn: all in the ledger
    first = ask(cat, f, later=1)
    second = ask(cat, f, later=0)
    assert first is None  # the count at the first of them was 2 of 2
    assert second is not None and second.reason is Reason.ALLOWANCE_USED
    assert (second.used, second.included) == (3, 2)
    # More later units than the ledger holds (a failed usage write): never negative.
    assert ask(cat, f, later=9) is None
    shown = ask(cat, facts(cat, prices=(PLAN,), usage={BOOKING: 3}), later=9)
    assert shown is not None and shown.used == 0


def test_a_price_the_catalog_lost_is_a_rating_error_not_a_guess() -> None:
    cat = catalog()
    f = facts(cat)
    lost = Facts(
        f.status,
        f.period,
        f.today,
        (PinnedItem("plan.gone.monthly.ils.v1", 1, date(2027, 3, 1)),),
        f.windows,
        False,
    )
    with pytest.raises(RatingError):
        ask(cat, lost)


# --- left -----------------------------------------------------------------------------


def test_what_is_left_is_the_allowance_less_the_use_and_goes_below_zero_past_it() -> (
    None
):
    cat = catalog(booking_included=2)
    assert left(facts(cat, usage={BOOKING: 1}), cat, BOOKING) == 1
    assert left(facts(cat, usage={BOOKING: 5}), cat, BOOKING) == -3
    assert left(facts(cat), cat, BOOKING) == 2
    assert left(facts(cat, prices=(PLAN,)), cat, BOOKING) == 0  # none included


def test_in_a_trial_what_is_left_is_the_free_threshold_or_none_when_unset() -> None:
    capped = catalog(trial_turns=100)
    f = facts(capped, in_trial=True, trial_usage={TURN: 30})
    assert left(f, capped, TURN) == 70
    # the threshold agrees with `rate`: at it no trial_overage line, one past it a line
    for used, line in ((100, False), (101, True)):
        draft = rate(
            capped,
            MARCH,
            list(f.items),
            {},
            (),
            Trial(TRIAL_END, {TURN: used}),
        )
        assert any(x.metric == TURN for x in draft.lines) is line
    free = catalog()
    assert left(facts(free, in_trial=True), free, TURN) is None


def billed(cat: Catalog, items: list[PinnedItem], metric: str, used: int) -> bool:
    """Whether `rate` bills a trial that used `used` units of `metric` anything."""
    draft = rate(cat, MARCH, items, {}, (), Trial(TRIAL_END, {metric: used}))
    return any(
        x.kind is LineKind.TRIAL_OVERAGE and x.metric == metric for x in draft.lines
    )


def test_what_is_left_in_a_trial_is_the_threshold_rate_bills_by_for_any_items() -> None:
    """Seeded: random trial thresholds, quantities, several items, items that start
    after the trial or ended before the period. `left` at no use is the largest use
    `rate` bills nothing for: at it no trial_overage line, one past it one."""
    rng = random.Random(458)
    seen: set[int | None] = set()
    for _ in range(300):
        data: dict[str, Any] = copy.deepcopy(
            json.loads(CATALOG_PATH.read_text("utf-8"))
        )
        for price in data["prices"]:
            for allowance in price["allowances"]:
                if rng.random() < 0.7:
                    allowance["trial_included"] = rng.randint(0, 40)
                    allowance["overage"] = allowance["overage"] or {
                        "block": rng.randint(1, 5),
                        "price_minor": 100,
                    }
        cat = Catalog.model_validate(data)
        items: list[PinnedItem] = []
        for price in rng.sample([PLAN, ADDON], rng.randint(1, 2)):
            start = date(2027, 3, 1) + timedelta(days=rng.randint(-20, 28))
            end = None
            if rng.random() < 0.4:
                end = start + timedelta(days=rng.randint(1, 40))
            items.append(PinnedItem(price, rng.randint(1, 3), start, end))
        trial = Trial(TRIAL_END, {})
        f = Facts(
            Status.TRIALING,
            MARCH,
            TODAY,
            tuple(items),
            Windows(
                {}, {}, TRIAL_END, trial, included_units(cat, MARCH, items, TRIAL_END)
            ),
            True,
        )
        for metric in (TURN, BOOKING):
            free = left(f, cat, metric)
            seen.add(free)

            if free is None:
                assert not billed(cat, items, metric, 10_000)
            else:
                assert not billed(cat, items, metric, free)
                assert billed(cat, items, metric, free + 1)
    assert len(seen) > 10  # the cases are not all one number


def test_left_with_no_subscription_is_refused_not_unlimited() -> None:
    cat = catalog()
    with pytest.raises(NoSubscription):
        left(facts(cat, status=None), cat, TURN)


# --- the record -----------------------------------------------------------------------


def test_the_payload_has_exactly_the_agreed_keys_and_passes_the_audit_format() -> None:
    chat = uuid.uuid4()
    for verdict in (
        Verdict(Reason.ALLOWANCE_USED, BOOKING, "active", 3, 2, 0),
        Verdict(Reason.NO_SUBSCRIPTION, TURN, "none", None, None, None),
        Verdict(Reason.SUSPENDED, TURN, "suspended", None, None, 4),
    ):
        payload = payload_of(verdict, "booking", chat)
        assert tuple(payload) == PAYLOAD_KEYS
        assert payload["conversation_id"] == str(chat)
        _compact(payload)  # the audit rule refuses a bad key, value or size

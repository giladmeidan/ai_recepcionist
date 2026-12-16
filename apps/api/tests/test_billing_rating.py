"""The rating engine (B4, ADR-038): pure, integer minor units, one rounding rule."""

import random
from datetime import date, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aibos_api.modules.billing.catalog import CATALOG_PATH, Catalog
from aibos_api.modules.billing.money import Money, vat_on
from aibos_api.modules.billing.periods import Cycle, Period, period_number
from aibos_api.modules.billing.rating import (
    Adjustment,
    LineKind,
    PinnedItem,
    RatingError,
    StatementDraft,
    included_units,
    rate,
)

JERUSALEM = ZoneInfo("Asia/Jerusalem")
BASIC = "plan.placeholder.monthly.ils.v1"
YEARLY = "plan.placeholder.yearly.ils.v1"
BOOKING = "addon.placeholder-booking.monthly.ils.v1"
PRO = "plan.pro.monthly.ils.v1"
MORE_TURNS = "addon.more-turns.monthly.ils.v1"
USD_PLAN = "plan.placeholder.monthly.usd.v1"


def _price(
    price_id: str,
    cycle: str,
    currency: str,
    amount: int,
    allowances: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "id": price_id,
        "kind": price_id.split(".")[0],
        "cycle": cycle,
        "currency": currency,
        "amount_minor": amount,
        "features": [],
        "allowances": allowances,
    }


def _catalog() -> Catalog:
    """The committed placeholder catalog plus three prices only these tests need."""
    data = Catalog.model_validate_json(CATALOG_PATH.read_text("utf-8")).model_dump(
        mode="json"
    )
    data["prices"] += [
        _price(
            PRO,
            "monthly",
            "ILS",
            39900,
            [
                {
                    "metric": "receptionist.turn",
                    "included": 1000,
                    "overage": {"block": 100, "price_minor": 2500},
                }
            ],
        ),
        _price(
            MORE_TURNS,
            "monthly",
            "ILS",
            3000,
            [{"metric": "receptionist.turn", "included": 200, "overage": None}],
        ),
        _price(USD_PLAN, "monthly", "USD", 5000, []),
    ]
    return Catalog.model_validate(data)


CATALOG = _catalog()
JAN = period_number(date(2027, 1, 1), Cycle.MONTHLY, 0, JERUSALEM)  # 31 days
TURN = "receptionist.turn"
PARTS = "whatsapp.outbound_part"


def item(
    price_id: str = BASIC,
    quantity: int = 1,
    active_from: date = date(2020, 1, 1),
    active_to: date | None = None,
) -> PinnedItem:
    return PinnedItem(price_id, quantity, active_from, active_to)


def run(
    items: list[PinnedItem],
    usage: dict[str, int] | None = None,
    adjustments: list[Adjustment] | None = None,
    period: Period = JAN,
) -> StatementDraft:
    return rate(CATALOG, period, items, usage or {}, adjustments or [])


def amounts(draft: StatementDraft) -> list[tuple[str, int]]:
    return [(line.kind.value, line.amount.minor) for line in draft.lines]


def test_a_full_month() -> None:
    draft = run([item()])
    assert amounts(draft) == [("base", 19900)]
    assert draft.lines[0].price_id == BASIC and draft.lines[0].quantity == 1
    assert (draft.net.minor, draft.vat.minor, draft.gross.minor) == (19900, 3582, 23482)
    assert draft.vat_basis_points == 1800
    assert draft.carry_forward == Money.zero("ILS") and draft.limits_exceeded == ()


def test_the_vat_rate_is_the_one_in_force_on_the_periods_first_day() -> None:
    december_2024 = period_number(date(2024, 12, 1), Cycle.MONTHLY, 0, JERUSALEM)
    draft = run([item()], period=december_2024)
    assert draft.vat_basis_points == 1700 and draft.vat.minor == 3383  # 3383.0


def test_a_start_in_mid_month_is_a_proration() -> None:
    draft = run([item(active_from=date(2027, 1, 16))])  # 16 of 31 days
    assert amounts(draft) == [("proration", 10271)]  # 19900 * 16 / 31 = 10270.97


def test_an_item_that_ended_inside_or_before_the_period() -> None:
    assert amounts(run([item(active_to=date(2027, 1, 11))])) == [("proration", 6419)]
    assert run([item(active_to=date(2027, 1, 1))]).lines == ()
    assert run([item(active_from=date(2027, 2, 1))]).net.minor == 0


def test_a_switch_of_plan_on_the_same_day() -> None:
    draft = run(
        [
            item(BASIC, active_to=date(2027, 1, 16)),  # 15 days
            item(PRO, active_from=date(2027, 1, 16)),  # 16 days
        ]
    )
    assert amounts(draft) == [("proration", 9629), ("proration", 20594)]
    assert [line.price_id for line in draft.lines] == [BASIC, PRO]
    assert draft.net.minor == 30223


def test_quantity_multiplies_the_price_and_the_allowance() -> None:
    assert run([item(quantity=2)]).net.minor == 39800
    assert run([item(quantity=2)], {TURN: 600}).net.minor == 39800  # 2 x 300 included
    assert run([item(quantity=2)], {TURN: 601}).net.minor == 39800 + 2900


def test_zero_usage_and_usage_exactly_at_the_allowance_charge_no_overage() -> None:
    assert run([item()], {TURN: 0, PARTS: 0}).net.minor == 19900
    assert run([item()], {TURN: 300, PARTS: 1000}).net.minor == 19900


def test_one_over_charges_one_block() -> None:
    draft = run([item()], {TURN: 301})
    assert amounts(draft) == [("base", 19900), ("overage", 2900)]
    line = draft.lines[1]
    assert (line.price_id, line.metric, line.quantity) == (BASIC, TURN, 1)
    assert run([item()], {TURN: 400}).net.minor == 19900 + 2900
    assert run([item()], {TURN: 401}).net.minor == 19900 + 5800


def test_overage_is_charged_per_metric() -> None:
    draft = run([item()], {TURN: 350, PARTS: 1101})
    assert amounts(draft) == [("base", 19900), ("overage", 2900), ("overage", 3000)]
    assert [line.metric for line in draft.lines[1:]] == [TURN, PARTS]
    assert draft.lines[2].quantity == 2


def test_an_addon_raises_the_allowance_of_the_plan() -> None:
    assert run([item(), item(MORE_TURNS)], {TURN: 500}).net.minor == 22900
    draft = run([item(), item(MORE_TURNS)], {TURN: 501})
    assert amounts(draft) == [("base", 19900), ("base", 3000), ("overage", 2900)]
    assert draft.lines[2].price_id == BASIC  # the addon sells no overage


def test_a_part_period_item_brings_only_its_share_of_the_allowance() -> None:
    """The owner's decision, 2026-12-16: allowances are prorated by days, like prices,
    rounded half up once per item (T454 review finding 5)."""
    last_day = item(MORE_TURNS, active_from=date(2027, 1, 31))  # 1 of 31 days
    # 200 x 1/31 = 6.45 -> 6 more turns: 300 + 6 = 306 included
    assert run([item(), last_day], {TURN: 306}).net.minor == 19900 + 97
    draft = run([item(), last_day], {TURN: 500})  # 194 over: 2 blocks
    assert amounts(draft) == [("base", 19900), ("proration", 97), ("overage", 5800)]


def test_a_switch_of_plan_gives_each_plans_share_of_its_allowance() -> None:
    items = [
        item(BASIC, active_to=date(2027, 1, 16)),  # 15/31 of 300 = 145.16 -> 145
        item(PRO, active_from=date(2027, 1, 16)),  # 16/31 of 1000 = 516.13 -> 516
    ]
    assert run(items, {TURN: 661}).net.minor == 30223
    draft = run(items, {TURN: 662})  # one over, sold by PRO (held longer)
    assert amounts(draft)[-1] == ("overage", 2500)


def test_included_units_are_the_allowance_rate_uses_and_nothing_else() -> None:
    """T453: the billing screen shows this allowance; `rate` charges overage past it, so
    one more unit than `included_units` says is the first overage block."""
    items = [item(), item(MORE_TURNS, active_from=date(2027, 1, 31))]  # + 6 of 31 days
    included = included_units(CATALOG, JAN, items)
    assert included == {TURN: 306, PARTS: 1000}
    assert run(items, {TURN: included[TURN]}).net.minor == 19900 + 97
    assert run(items, {TURN: included[TURN] + 1}).net.minor == 19900 + 97 + 2900
    # A metric no active item includes is absent, not zero; an addon adds to the plan's.
    assert "booking.confirmed" not in included
    assert (
        included_units(CATALOG, JAN, [item(), item(BOOKING)])["booking.confirmed"]
        == 200
    )
    assert included_units(CATALOG, JAN, [item(quantity=2)]) == {TURN: 600, PARTS: 2000}


def test_included_units_refuse_what_rate_refuses() -> None:
    with pytest.raises(RatingError):
        included_units(CATALOG, JAN, [])
    with pytest.raises(RatingError):
        included_units(CATALOG, JAN, [item("plan.nope.monthly.ils.v1")])


def test_use_past_an_allowance_nobody_sells_overage_for_is_a_limit() -> None:
    draft = run([item(), item(BOOKING)], {"booking.confirmed": 201})
    assert amounts(draft) == [("base", 19900), ("base", 4900)]
    assert draft.limits_exceeded == ("booking.confirmed",)
    assert (
        run([item(), item(BOOKING)], {"booking.confirmed": 200}).limits_exceeded == ()
    )
    # no allowance at all for a metric that has use
    assert run([item()], {"booking.confirmed": 1}).limits_exceeded == (
        "booking.confirmed",
    )


def test_the_plan_that_sells_overage_is_used_not_the_addon_without_one() -> None:
    draft = run([item(MORE_TURNS), item(PRO)], {TURN: 1201})
    assert [line.price_id for line in draft.lines if line.kind is LineKind.OVERAGE] == [
        PRO
    ]
    assert draft.net.minor == 3000 + 39900 + 2500


def test_a_credit_comes_last_and_a_credit_larger_than_the_net_carries_forward() -> None:
    draft = run([item()], adjustments=[Adjustment.credit(5000, "goodwill")])
    assert amounts(draft) == [("base", 19900), ("adjustment", -5000)]
    assert draft.lines[1].reason == "goodwill"
    assert draft.net.minor == 14900 and draft.carry_forward.minor == 0

    big = run([item()], adjustments=[Adjustment.credit(30000, "refund")])
    assert amounts(big) == [("base", 19900), ("adjustment", -19900)]
    assert (big.net.minor, big.vat.minor, big.gross.minor) == (0, 0, 0)
    assert big.carry_forward == Money(10100, "ILS")


def test_credits_are_applied_in_order_and_an_unused_one_leaves_no_line() -> None:
    draft = run(
        [item()],
        adjustments=[Adjustment.credit(19000, "a"), Adjustment.credit(5000, "b")],
    )
    assert amounts(draft) == [
        ("base", 19900),
        ("adjustment", -19000),
        ("adjustment", -900),
    ]
    assert draft.carry_forward.minor == 4100
    full = run(
        [item()],
        adjustments=[Adjustment.credit(19900, "a"), Adjustment.credit(500, "b")],
    )
    assert amounts(full) == [("base", 19900), ("adjustment", -19900)]
    assert full.carry_forward.minor == 500


def test_a_percent_discount_applies_to_the_net_before_credits() -> None:
    draft = run(
        [item()],
        {TURN: 301},
        [Adjustment.credit(1000, "c"), Adjustment.percent(1000, "ten percent")],
    )
    # 10% of 19900 + 2900 = 2280 (the credit is listed first and still applied last)
    assert amounts(draft) == [
        ("base", 19900),
        ("overage", 2900),
        ("adjustment", -2280),
        ("adjustment", -1000),
    ]
    assert draft.net.minor == 19520
    assert draft.vat.minor == 3514  # 19520 * 0.18 = 3513.6


def test_percent_discounts_add_up_and_cannot_pass_a_hundred() -> None:
    draft = run(
        [item()],
        adjustments=[Adjustment.percent(2500, "a"), Adjustment.percent(2500, "b")],
    )
    assert draft.net.minor == 9950
    assert run([item()], adjustments=[Adjustment.percent(10000, "free")]).net.minor == 0
    with pytest.raises(RatingError, match="100%"):
        run(
            [item()],
            adjustments=[Adjustment.percent(6000, "a"), Adjustment.percent(6000, "b")],
        )


def test_a_leap_year_february_has_29_days() -> None:
    feb = period_number(date(2028, 2, 1), Cycle.MONTHLY, 0, JERUSALEM)
    assert feb.days == 29
    draft = run([item(active_from=date(2028, 2, 15))], period=feb)  # 15 of 29
    assert amounts(draft) == [("proration", 10293)]  # 19900 * 15 / 29 = 10293.1


def test_a_yearly_item_in_a_yearly_period() -> None:
    year = period_number(date(2027, 1, 1), Cycle.YEARLY, 0, JERUSALEM)
    assert amounts(run([item(YEARLY)], {TURN: 3600}, period=year)) == [("base", 199000)]
    draft = run([item(YEARLY)], {TURN: 3700}, period=year)
    assert amounts(draft) == [("base", 199000), ("overage", 2900)]
    half = run([item(YEARLY, active_from=date(2027, 7, 3))], period=year)  # 182 of 365
    assert amounts(half) == [("proration", 99227)]  # 199000 * 182 / 365 = 99227.4


def test_the_draft_is_immutable_and_lines_are_ordered_and_typed() -> None:
    draft = run([item(), item(BOOKING)], {TURN: 301}, [Adjustment.credit(1, "x")])
    assert [line.kind for line in draft.lines] == [
        LineKind.BASE,
        LineKind.BASE,
        LineKind.OVERAGE,
        LineKind.ADJUSTMENT,
    ]
    assert draft.lines[0].metric is None
    with pytest.raises(AttributeError):
        draft.net = Money(0, "ILS")  # type: ignore[misc]


def test_the_fingerprint_is_stable_and_changes_with_any_line_or_total() -> None:
    first = run([item()], {TURN: 301})
    assert first.fingerprint == run([item()], {TURN: 301}).fingerprint
    assert len(first.fingerprint) == 64
    assert first.fingerprint != run([item()], {TURN: 401}).fingerprint
    assert (
        first.fingerprint
        != run([item()], {TURN: 301}, [Adjustment.credit(1, "x")]).fingerprint
    )
    assert (
        run([item()], adjustments=[Adjustment.credit(1, "x")]).fingerprint
        != run([item()], adjustments=[Adjustment.credit(1, "y")]).fingerprint
    )


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"items": [item("plan.nope.monthly.ils.v1")]}, "not in the catalog"),
        ({"items": [item(), item(USD_PLAN)]}, "currency"),
        ({"items": [item()], "usage": {TURN: -1}}, "negative"),
        ({"items": [item()], "usage": {TURN: True}}, "whole number"),
        ({"items": [item()], "usage": {TURN: 1.5}}, "whole number"),
        ({"items": [item()], "usage": {"no.such_metric": 1}}, "metric"),
        ({"items": []}, "no items"),
        ({"items": [item(quantity=0)]}, "quantity"),
        (
            {"items": [item(active_from=date(2027, 1, 5), active_to=date(2027, 1, 5))]},
            "empty",
        ),
    ],
)
def test_bad_input_is_refused_with_a_clear_error(
    kwargs: dict[str, Any], message: str
) -> None:
    with pytest.raises(RatingError, match=message):
        run(kwargs["items"], kwargs.get("usage"))


@pytest.mark.parametrize(
    ("kind", "minor", "basis_points", "reason"),
    [
        ("credit", 0, None, "x"),
        ("credit", -5, None, "x"),
        ("credit", 5, None, " "),
        ("credit", None, 5, "x"),
        ("percent", None, 10001, "x"),
        ("percent", None, 0, "x"),
        ("percent", 5, 100, "x"),
        ("rebate", 5, None, "x"),
    ],
)
def test_an_adjustment_must_say_what_it_is(
    kind: Any, minor: int | None, basis_points: int | None, reason: str
) -> None:
    with pytest.raises(RatingError):
        Adjustment(kind, reason, minor, basis_points)


def test_percents_round_once_on_their_sum_and_never_take_more_than_charged() -> None:
    started = [item(active_from=date(2027, 1, 9))]  # 23 of 31 days: 14765
    halves = [Adjustment.percent(5000, "a"), Adjustment.percent(5000, "b")]
    draft = run(started, adjustments=halves)
    assert amounts(draft) == [
        ("proration", 14765),
        ("adjustment", -7382),
        ("adjustment", -7383),
    ]
    assert draft.net.minor == 0 and draft.gross.minor == 0
    with_credit = run(started, adjustments=[*halves, Adjustment.credit(500, "c")])
    assert all(
        line.amount.minor < 0
        for line in with_credit.lines
        if line.kind is LineKind.ADJUSTMENT
    )
    assert with_credit.net.minor == 0
    assert with_credit.carry_forward.minor == 500  # nothing of the credit was used


def test_a_price_of_another_cycle_than_the_period_is_refused() -> None:
    with pytest.raises(RatingError, match="cycle"):
        run([item(YEARLY)])  # a yearly price on a monthly period
    year = period_number(date(2027, 1, 1), Cycle.YEARLY, 0, JERUSALEM)
    with pytest.raises(RatingError, match="cycle"):
        run([item(BASIC)], period=year)
    # an item that is not active in the period is not rated, so its cycle is not checked
    assert run([item(), item(YEARLY, active_to=date(2026, 6, 1))]).net.minor == 19900


def test_the_order_the_items_are_given_in_does_not_change_the_draft() -> None:
    one = run([item(BASIC), item(MORE_TURNS), item(PRO, active_from=date(2027, 1, 9))])
    two = run([item(PRO, active_from=date(2027, 1, 9)), item(MORE_TURNS), item(BASIC)])
    assert one == two and one.fingerprint == two.fingerprint
    # credits keep the order they were given: the first is used first
    credits = [Adjustment.credit(19000, "a"), Adjustment.credit(5000, "b")]
    assert (
        run([item()], adjustments=credits).fingerprint
        != run([item()], adjustments=credits[::-1]).fingerprint
    )


# ---- properties, with a seeded generator (no hypothesis) ---------------------------


def _random_case(
    rng: random.Random,
) -> tuple[Period, list[PinnedItem], dict[str, int], list[Adjustment]]:
    cycle = rng.choice([Cycle.MONTHLY, Cycle.YEARLY])
    anchor = date(2024, 1, 1) + timedelta(days=rng.randrange(0, 1500))
    period = period_number(anchor, cycle, rng.randrange(0, 30), JERUSALEM)
    ids = [YEARLY] if cycle is Cycle.YEARLY else [BASIC, BOOKING, PRO, MORE_TURNS]
    items = []
    for _ in range(rng.randrange(1, 5)):
        start = period.first_day + timedelta(days=rng.randrange(-40, period.days + 20))
        end = (
            None
            if rng.random() < 0.4
            else start + timedelta(days=rng.randrange(1, 400))
        )
        items.append(item(rng.choice(ids), rng.randrange(1, 4), start, end))
    usage = {
        m: rng.randrange(0, 5000)
        for m in (TURN, PARTS, "booking.confirmed")
        if rng.random() < 0.8
    }
    adjustments = []
    percent_left = 10000
    for _ in range(rng.randrange(0, 4)):
        if rng.random() < 0.5:
            basis = rng.randrange(1, percent_left + 1) if percent_left else 0
            if basis:
                percent_left -= basis
                adjustments.append(Adjustment.percent(basis, "p"))
        else:
            adjustments.append(Adjustment.credit(rng.randrange(1, 400_000), "c"))
    return period, items, usage, adjustments


def test_properties_over_random_cases() -> None:
    rng = random.Random(454)
    for _ in range(400):
        period, items, usage, adjustments = _random_case(rng)
        draft = rate(CATALOG, period, items, usage, adjustments)
        again = rate(CATALOG, period, list(items), dict(usage), list(adjustments))
        assert draft == again and draft.fingerprint == again.fingerprint
        assert sum(line.amount.minor for line in draft.lines) == draft.net.minor
        assert draft.gross.minor == draft.net.minor + draft.vat.minor
        assert draft.vat == vat_on(draft.net, draft.vat_basis_points)
        assert draft.net.minor >= 0 and draft.carry_forward.minor >= 0
        assert draft.vat.minor >= 0
        credited = sum(-ln.amount.minor for ln in draft.lines if ln.amount.minor < 0)
        asked = sum(a.amount_minor or 0 for a in adjustments if a.kind == "credit")
        percent = sum(-ln.amount.minor for ln in draft.lines if ln.reason == "p")
        assert draft.carry_forward.minor == asked - (credited - percent)


def test_splitting_an_item_at_any_day_keeps_the_total_within_one_agora() -> None:
    rng = random.Random(7)
    for _ in range(300):
        cycle = rng.choice([Cycle.MONTHLY, Cycle.YEARLY])
        anchor = date(2024, 1, 1) + timedelta(days=rng.randrange(0, 1500))
        period = period_number(anchor, cycle, rng.randrange(0, 20), JERUSALEM)
        ids = [YEARLY] if cycle is Cycle.YEARLY else [BASIC, PRO]
        price_id, quantity = rng.choice(ids), rng.randrange(1, 5)
        whole = rate(CATALOG, period, [item(price_id, quantity)], {}, [])
        assert whole.lines[0].kind is LineKind.BASE
        cut = period.first_day + timedelta(days=rng.randrange(1, period.days))
        parts = rate(
            CATALOG,
            period,
            [
                item(price_id, quantity, active_to=cut),
                item(price_id, quantity, active_from=cut),
            ],
            {},
            [],
        )
        assert [ln.kind for ln in parts.lines] == [LineKind.PRORATION] * 2
        assert abs(parts.net.minor - whole.net.minor) <= 1

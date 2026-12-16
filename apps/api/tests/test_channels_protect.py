"""`protect`, the per-contact decision of T320 (protection plan section 3), hermetic:
counts and times in, a decision out. Each check is tried at its limit minus one, at
the limit and above it; the order of the checks; the wait's seconds; the repeated-text
rules (owner's Q2); and that no limit lives in the function: every test passes its
own `ProtectionLimits`, and a second set of non-default values moves each boundary.
"""

from collections.abc import Callable
from dataclasses import MISSING, fields, replace
from decimal import Decimal

import pytest
from aibos_api.core.settings import Settings
from aibos_api.modules.channels.protect import (
    Allow,
    ContactCounts,
    Duplicate,
    ProtectionLimits,
    Stop,
    Wait,
    limits_from_settings,
    protect,
)

LIMITS = ProtectionLimits(
    business_cap_usd=Decimal("1.00"),
    contact_spend_share=Decimal("0.25"),
    parts_per_day=60,
    replies_per_day=40,
    turns_per_window=12,
    window_seconds=600.0,
    day_seconds=86400.0,
    reply_max_parts=4,
    duplicate_window_seconds=600.0,
    duplicate_min_chars=20,
    duplicate_repeats=2,
)
# Non-default values for every field: a limit that is a constant in the code would not
# move with them.
OTHER = ProtectionLimits(
    business_cap_usd=Decimal("2.00"),
    contact_spend_share=Decimal("0.10"),
    parts_per_day=20,
    replies_per_day=7,
    turns_per_window=3,
    window_seconds=90.0,
    day_seconds=3600.0,
    reply_max_parts=2,
    duplicate_window_seconds=30.0,
    duplicate_min_chars=5,
    duplicate_repeats=3,
)
LONG = "מה השעות שלכם ביום שישי"  # more than 20 characters


def counts(**changes: object) -> ContactCounts:
    base = ContactCounts(
        business_spent_usd=Decimal(0),
        cap_told=False,
        contact_spent_usd=Decimal(0),
        parts=0,
        replies=0,
        turns_in_window=0,
        oldest_turn_age_seconds=None,
        contact_line_told=False,
        typed_text=None,
        last_reply_texts=(),
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def test_nothing_counted_is_allowed() -> None:
    assert protect(counts(), LIMITS) == Allow()


# --- check 2: the business's cap (it exists; T315) ---------------------------------


def test_the_business_cap_stops_at_the_cap_and_tells_once_per_chat() -> None:
    assert protect(counts(business_spent_usd=Decimal("0.99")), LIMITS) == Allow()
    stop = protect(counts(business_spent_usd=Decimal("1.00")), LIMITS)
    assert stop == Stop("budget_exhausted", notify=True)
    told = protect(counts(business_spent_usd=Decimal(1), cap_told=True), LIMITS)
    assert told == Stop("budget_exhausted", notify=False)


def test_a_cap_of_zero_switches_the_model_off() -> None:
    cap_zero = replace(LIMITS, business_cap_usd=Decimal(0))
    assert protect(counts(), cap_zero) == Stop("budget_exhausted", notify=True)


def test_the_cap_line_is_one_part_that_must_fit_under_the_parts_limit() -> None:
    """Criterion 14: a fixed line never takes the contact past max_parts (+1 for the
    contact line only)."""
    at_cap = {"business_spent_usd": Decimal(1)}
    assert protect(counts(parts=59, **at_cap), LIMITS) == Stop("budget_exhausted", True)
    assert protect(counts(parts=60, **at_cap), LIMITS) == Stop(
        "budget_exhausted", False
    )


def test_the_business_cap_comes_before_every_contact_check() -> None:
    worst = counts(
        business_spent_usd=Decimal(1),
        contact_spent_usd=Decimal(1),
        parts=60,
        replies=40,
        turns_in_window=12,
    )
    assert protect(worst, LIMITS) == Stop("budget_exhausted", notify=False)


# --- check 3: the contact's share of the cap ---------------------------------------


def test_the_contact_spend_share_is_a_fraction_of_the_cap() -> None:
    assert protect(counts(contact_spent_usd=Decimal("0.2499")), LIMITS) == Allow()
    stop = protect(counts(contact_spent_usd=Decimal("0.25")), LIMITS)
    assert stop == Stop("contact_budget", notify=True)
    # The share moves with the business cap and the share, not with a constant.
    assert protect(counts(contact_spent_usd=Decimal("0.19")), OTHER) == Allow()
    assert protect(counts(contact_spent_usd=Decimal("0.20")), OTHER) == Stop(
        "contact_budget", True
    )


def test_the_contact_line_is_told_once() -> None:
    told = counts(contact_spent_usd=Decimal(1), contact_line_told=True)
    assert protect(told, LIMITS) == Stop("contact_budget", notify=False)


# --- check 4: outbound parts, with the largest reply as headroom -------------------


def test_parts_stop_when_the_next_reply_could_pass_the_limit() -> None:
    assert protect(counts(parts=56), LIMITS) == Allow()  # 56 + 4 = 60: fits
    assert protect(counts(parts=57), LIMITS) == Stop("contact_parts", True)
    assert protect(counts(parts=61), LIMITS) == Stop("contact_parts", True)
    # Other limits: 20 parts, ceiling 2.
    assert protect(counts(parts=18), OTHER) == Allow()
    assert protect(counts(parts=19), OTHER) == Stop("contact_parts", True)


def test_parts_come_before_replies() -> None:
    both = counts(parts=57, replies=40)
    assert protect(both, LIMITS) == Stop("contact_parts", True)


# --- check 5: replies ----------------------------------------------------------------


def test_replies_stop_at_the_limit() -> None:
    assert protect(counts(replies=39), LIMITS) == Allow()
    assert protect(counts(replies=40), LIMITS) == Stop("contact_cap", True)
    assert protect(counts(replies=6), OTHER) == Allow()
    assert protect(counts(replies=7), OTHER) == Stop("contact_cap", True)
    told = protect(counts(replies=40, contact_line_told=True), LIMITS)
    assert told == Stop("contact_cap", notify=False)


# --- check 6: the short window is a wait, never a stop -----------------------------


def test_turns_in_the_window_wait_at_the_limit() -> None:
    at = counts(turns_in_window=11, oldest_turn_age_seconds=100.0)
    assert protect(at, LIMITS) == Allow()
    over = counts(turns_in_window=12, oldest_turn_age_seconds=100.0)
    assert protect(over, LIMITS) == Wait(500.0)
    # Other limits: 3 turns, a 90 second window.
    assert protect(counts(turns_in_window=2, oldest_turn_age_seconds=10), OTHER) == (
        Allow()
    )
    assert protect(counts(turns_in_window=3, oldest_turn_age_seconds=10), OTHER) == (
        Wait(80.0)
    )


def test_the_wait_is_until_the_oldest_turn_leaves_and_at_least_a_second() -> None:
    assert protect(counts(turns_in_window=12, oldest_turn_age_seconds=0), LIMITS) == (
        Wait(600.0)
    )
    # Left already (or leaving this instant): a second, never zero or negative.
    for age in (599.5, 600.0, 650.0):
        decision = protect(
            counts(turns_in_window=12, oldest_turn_age_seconds=age), LIMITS
        )
        assert decision == Wait(1.0)


def test_a_stop_is_checked_before_the_wait() -> None:
    both = counts(replies=40, turns_in_window=12, oldest_turn_age_seconds=1.0)
    assert protect(both, LIMITS) == Stop("contact_cap", True)


# --- check 7: repeated text (owner's Q2) ------------------------------------------


def test_the_first_repeat_is_answered_and_the_third_in_a_row_is_not() -> None:
    """Owner's ruling (E1): a customer whose answer did not help is answered once more;
    it is silence only when each of the last two sent replies answered those words."""
    assert protect(counts(typed_text=LONG), LIMITS) == Allow()
    first_repeat = counts(typed_text=LONG, last_reply_texts=(LONG,))
    assert protect(first_repeat, LIMITS) == Allow()
    third = counts(typed_text=LONG, last_reply_texts=(LONG, LONG))
    assert protect(third, LIMITS) == Duplicate()
    # A different text between them breaks the run.
    broken = counts(typed_text=LONG, last_reply_texts=(LONG, "משהו אחר לגמרי כאן"))
    assert protect(broken, LIMITS) == Allow()


def test_the_number_of_repeats_is_a_limit_not_a_constant() -> None:
    """`OTHER` silences only after three: two earlier sent replies are not enough."""
    same = "קבעו לי תור"  # 11 chars, over OTHER's minimum of 5
    assert protect(counts(typed_text=same, last_reply_texts=(same,) * 2), OTHER) == (
        Allow()
    )
    assert protect(counts(typed_text=same, last_reply_texts=(same,) * 3), OTHER) == (
        Duplicate()
    )
    one = replace(LIMITS, duplicate_repeats=1)
    assert protect(counts(typed_text=LONG, last_reply_texts=(LONG,)), one) == (
        Duplicate()
    )


def test_the_duplicate_length_is_a_limit_not_a_constant() -> None:
    same = "קבעו לי תור"  # 11 chars
    texts = (same,) * 3
    assert protect(counts(typed_text=same, last_reply_texts=texts), LIMITS) == Allow()
    assert protect(counts(typed_text=same, last_reply_texts=texts), OTHER) == (
        Duplicate()
    )


def test_a_short_text_is_never_a_duplicate() -> None:
    """Two yes/no questions answered כן twice must both be answered (Q2)."""
    one_short = counts(typed_text="כן", last_reply_texts=("כן", "כן"))
    assert protect(one_short, LIMITS) == Allow()
    nineteen = "א" * 19
    edge = counts(typed_text=nineteen, last_reply_texts=(nineteen, nineteen))
    assert protect(edge, LIMITS) == Allow()
    twenty = "א" * 20
    edge = counts(typed_text=twenty, last_reply_texts=(twenty, twenty))
    assert protect(edge, LIMITS) == Duplicate()


def test_a_tap_or_a_number_is_not_typed_text() -> None:
    """The claim passes `typed_text=None` for a tap, a bare number and a non-text
    message; a repeated tap is answered both times."""
    tap = counts(typed_text=None, last_reply_texts=("1:c1", "1:c1"))
    assert protect(tap, LIMITS) == Allow()


def test_a_different_text_or_no_sent_reply_is_not_a_duplicate() -> None:
    other = counts(typed_text=LONG, last_reply_texts=(LONG + "?", LONG + "?"))
    assert protect(other, LIMITS) == Allow()
    assert protect(counts(typed_text=LONG, last_reply_texts=()), LIMITS) == Allow()


def test_spacing_and_line_breaks_do_not_hide_a_duplicate() -> None:
    first = "מה השעות שלכם\nביום שישי"
    second = "מה  השעות שלכם ביום שישי "
    again = counts(typed_text=second, last_reply_texts=(first, first))
    assert protect(again, LIMITS) == Duplicate()


def test_a_duplicate_costs_nothing_so_it_comes_before_the_wait() -> None:
    both = counts(
        typed_text=LONG,
        last_reply_texts=(LONG, LONG),
        turns_in_window=12,
        oldest_turn_age_seconds=5.0,
    )
    assert protect(both, LIMITS) == Duplicate()


def test_a_stop_is_checked_before_a_duplicate() -> None:
    both = counts(typed_text=LONG, last_reply_texts=(LONG, LONG), replies=40)
    assert protect(both, LIMITS) == Stop("contact_cap", True)


# --- the limits come from settings ------------------------------------------------


def test_the_limits_are_built_from_the_settings(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(
        whatsapp_daily_cap_usd=2.0,
        whatsapp_contact_spend_share=0.1,
        whatsapp_contact_parts_per_day=20,
        whatsapp_contact_replies_per_day=7,
        whatsapp_contact_turns_per_window=3,
        whatsapp_contact_window_seconds=90,
        whatsapp_contact_day_seconds=3600,
        whatsapp_reply_max_parts=2,
        whatsapp_duplicate_window_seconds=30,
        whatsapp_duplicate_min_chars=5,
        whatsapp_duplicate_repeats=3,
    )
    assert limits_from_settings(settings) == OTHER


def test_the_defaults_are_the_approved_ones(
    make_settings: Callable[..., Settings],
) -> None:
    """O5 (plan section 5): 25 % of the cap, 60 parts, 40 replies, 12 turns in 10
    minutes, a 4-part ceiling; the roll is 24 hours; a repeat counts within 10 minutes
    from 20 characters."""
    assert limits_from_settings(make_settings()) == LIMITS


@pytest.mark.parametrize("name", [f.name for f in fields(ProtectionLimits)])
def test_a_limit_has_no_default_inside_protect(name: str) -> None:
    """The owner's rule: none a constant in code, so none has a default value."""
    spec = ProtectionLimits.__dataclass_fields__[name]
    assert spec.default is MISSING and spec.default_factory is MISSING

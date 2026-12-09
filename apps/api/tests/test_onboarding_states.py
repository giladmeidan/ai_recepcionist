"""T203 criterion 4, the rule itself: one step forward or any step back (decision 7).
The route and the race are `tests/integration/test_onboarding.py`."""

from itertools import product

from aibos_api.modules.brain.catalog import AskedIn
from aibos_api.modules.onboarding.states import FIRST, ORDER, OnboardingState, may_move

S = OnboardingState


def test_the_states_are_the_plan_s_in_its_order_and_hold_the_catalog_s() -> None:
    assert [s.value for s in ORDER] == [
        "created",
        "sources",
        "discovery",
        "review",
        "ready",
    ]
    assert FIRST == S.SOURCES
    # `settings` is a screen, not a state; every other place a requirement is filled is.
    assert {a.value for a in AskedIn} - {"settings"} <= {s.value for s in S}
    assert "settings" not in {s.value for s in S}


def test_exactly_one_step_forward_and_every_step_back_are_allowed() -> None:
    allowed = {(a, b) for a, b in product(S, S) if may_move(a, b)}
    assert allowed == {
        (S.SOURCES, S.DISCOVERY),
        (S.DISCOVERY, S.REVIEW),
        (S.REVIEW, S.READY),
        (S.DISCOVERY, S.SOURCES),
        (S.REVIEW, S.SOURCES),
        (S.REVIEW, S.DISCOVERY),
        (S.READY, S.SOURCES),
        (S.READY, S.DISCOVERY),
        (S.READY, S.REVIEW),
    }

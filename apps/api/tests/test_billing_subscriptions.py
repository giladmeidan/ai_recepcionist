"""The subscription state machine's table, written out a second time on purpose (T452):
a change of an allowed edge is a reviewed edit of this file. The database cases that use
it are `tests/integration/test_billing_subscription.py`."""

from aibos_api.modules.billing.subscriptions import EDGES, Status


def test_the_allowed_moves_are_exactly_the_briefs_table() -> None:
    assert {s.value: sorted(t.value for t in to) for s, to in EDGES.items()} == {
        "trialing": ["active", "canceled"],
        "active": ["canceled", "past_due"],
        "past_due": ["active", "canceled", "suspended"],
        "suspended": ["active", "canceled"],
        "canceled": [],  # final
    }
    assert set(EDGES) == set(Status)

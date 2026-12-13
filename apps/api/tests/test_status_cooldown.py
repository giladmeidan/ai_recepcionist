"""The v2 cooldown (T234 step 4, design 4.3 item 5): `status.cooled`, pure. A question
one of the latest two replies asked is left out of the candidates unless the message was
about its group or a move opened it on purpose; the list is never emptied; the cut to
three comes after. v1's `candidates_of` is not touched (its tests stay as they are)."""

from aibos_api.modules.onboarding.prompts import Candidate
from aibos_api.modules.onboarding.status import MAX_CANDIDATES, cooled

SUNDAY, MONDAY, TUESDAY, WEDNESDAY = (
    f"hours.{d}" for d in ("sunday", "monday", "tuesday", "wednesday")
)


def picks(*ids: str) -> list[Candidate]:
    return [Candidate(i, True) for i in ids]


def ids(found: list[Candidate]) -> list[str]:
    return [c.id for c in found]


def test_a_recent_question_is_left_out() -> None:
    found = cooled(picks(SUNDAY, MONDAY, TUESDAY), [SUNDAY])
    assert ids(found) == [MONDAY, TUESDAY]


def test_nothing_recent_changes_nothing_but_the_cut() -> None:
    all_four = picks(SUNDAY, MONDAY, TUESDAY, WEDNESDAY)
    assert ids(cooled(all_four, [])) == [SUNDAY, MONDAY, TUESDAY]
    assert MAX_CANDIDATES == 3


def test_a_message_about_its_group_does_not_cool_it() -> None:
    found = cooled(picks(SUNDAY, MONDAY), [SUNDAY], touched={"hours"})
    assert ids(found) == [SUNDAY, MONDAY]
    # another group's question is still cooled when only hours was touched
    found = cooled(picks("services.any", MONDAY), ["services.any"], touched={"hours"})
    assert ids(found) == [MONDAY]


def test_the_focus_of_a_move_is_never_cooled() -> None:
    found = cooled(picks(SUNDAY, MONDAY), [SUNDAY, MONDAY], focus=SUNDAY)
    assert ids(found) == [SUNDAY]


def test_the_cooldown_never_empties_the_list() -> None:
    found = cooled(picks(SUNDAY, MONDAY), [SUNDAY, MONDAY])
    assert ids(found) == [SUNDAY, MONDAY]  # still ranked: an empty list is "done"
    assert cooled([], [SUNDAY]) == []


def test_the_cut_comes_after_the_cooldown() -> None:
    four = picks(SUNDAY, MONDAY, TUESDAY, WEDNESDAY)
    assert ids(cooled(four, [SUNDAY])) == [MONDAY, TUESDAY, WEDNESDAY]
    assert ids(cooled(four, [SUNDAY], limit=None)) == [MONDAY, TUESDAY, WEDNESDAY]


def test_a_question_asked_in_both_of_the_last_two_replies_stays_cooled() -> None:
    """E2: staying on the group is no reason to ask the same thing a third time. Asked
    once, the group exemption holds; asked twice, only `focus` exempts it."""
    once = cooled(picks(SUNDAY, MONDAY), [SUNDAY, TUESDAY], touched={"hours"})
    assert ids(once) == [SUNDAY, MONDAY]
    twice = cooled(picks(SUNDAY, MONDAY), [SUNDAY, SUNDAY], touched={"hours"})
    assert ids(twice) == [MONDAY]
    focused = cooled(picks(SUNDAY, MONDAY), [SUNDAY, SUNDAY], focus=SUNDAY)
    assert ids(focused) == [SUNDAY, MONDAY]
    # never empties the list
    only = cooled(picks(SUNDAY), [SUNDAY, SUNDAY], touched={"hours"})
    assert ids(only) == [SUNDAY]

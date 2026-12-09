"""T223 criterion 4: what the setup agent may ask. `candidates_of` is pure; the route
and the status are `tests/integration/test_onboarding.py`.

Only `discovery` asks. A `settings` requirement (`preferences.*`, filled on the
receptionist's settings screen) is never a candidate, nor is the old question about
sources (`setup.sources`), in any state; coverage still counts the settings ones; and
the hold-back of what a source usually answers follows the owner's answer on the
sources step."""

import uuid

import pytest
from aibos_api.modules.brain.catalog import AskedIn, salon_catalog
from aibos_api.modules.brain.coverage import coverage
from aibos_api.modules.brain.models import Brain
from aibos_api.modules.onboarding.prompts import TOPICS
from aibos_api.modules.onboarding.states import OnboardingState
from aibos_api.modules.onboarding.status import candidates_of

CATALOG = salon_catalog()
SETTINGS = [r.id for r in CATALOG.requirements if r.state == AskedIn.SETTINGS]


def empty() -> Brain:
    return Brain(business_id=uuid.uuid4())


def test_the_catalog_has_the_three_preferences_as_settings_and_counts_them() -> None:
    assert SETTINGS == [
        "preferences.handoff_rules",
        "preferences.greeting",
        "preferences.tone",
    ]
    assert all(
        r.id.startswith("preferences.")
        for r in CATALOG.requirements
        if r.state == AskedIn.SETTINGS
    )
    found = coverage(empty(), (), (), CATALOG)
    assert found.total == 34  # coverage counts them, though nothing asks them
    assert set(SETTINGS) <= {r.id for r in found.requirements}
    assert set(SETTINGS) <= set(found.candidates)  # coverage ranks them; the step cuts


@pytest.mark.parametrize("state", list(OnboardingState), ids=str)
def test_a_settings_requirement_and_setup_sources_are_never_a_candidate(
    state: OnboardingState,
) -> None:
    ranked = [*SETTINGS, "location.city", "hours.sunday"]
    picked = [c.id for c in candidates_of(ranked, state, None)]
    assert not set(picked) & {*SETTINGS, "setup.sources"}  # no state asks them
    assert picked == (
        ["location.city", "hours.sunday"] if state == OnboardingState.DISCOVERY else []
    )


def test_discovery_asks_everything_ranked_and_nothing_else_for_every_state() -> None:
    found = coverage(empty(), (), (), CATALOG)
    asked = [
        c.id for c in candidates_of(found.candidates, OnboardingState.DISCOVERY, None)
    ]
    assert asked == [r for r in found.candidates if r not in SETTINGS]
    assert len(asked) == len(found.candidates) - len(SETTINGS)
    for state in OnboardingState:
        if state != OnboardingState.DISCOVERY:
            assert candidates_of(found.candidates, state, None) == []


def test_the_cut_to_three_and_the_criticals_are_kept() -> None:
    found = coverage(empty(), (), (), CATALOG)
    top = candidates_of(found.candidates, OnboardingState.DISCOVERY)
    assert len(top) == 3
    assert all(c.critical for c in top)


def test_the_hold_back_follows_the_owner_s_answer_on_the_sources_step() -> None:
    plain = coverage(empty(), (), (), CATALOG)
    held = coverage(empty(), (), (), CATALOG, holds_back_sources=True)
    sourced = [r.id for r in CATALOG.requirements if r.source_usually_answers]
    assert sourced
    kept_back = [
        c.id for c in candidates_of(held.candidates, OnboardingState.DISCOVERY, None)
    ]
    first_plain = [
        c.id for c in candidates_of(plain.candidates, OnboardingState.DISCOVERY, None)
    ]
    assert kept_back != first_plain
    assert kept_back[-1] in sourced  # what a source usually answers comes last
    assert not set(first_plain[:3]) <= set(kept_back[:3])


def test_every_requirement_has_a_topic_and_setup_sources_has_none() -> None:
    assert {r.id for r in CATALOG.requirements} == set(TOPICS)
    assert "setup.sources" not in TOPICS

"""T224 criterion 4 and the chapter rules (`onboarding/chapters.py`), pure. The
twin in the web app (`setup/chapters.ts`) has its own test against the same catalog and
the same literal list. The moves and the migration are
`tests/integration/test_onboarding_chapters.py`."""

from itertools import product

import pytest
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.onboarding.chapters import (
    CHAPTER_GROUPS,
    DISCOVERY,
    ORDER,
    ORDER_WITH_SOURCES,
    Chapter,
    chapter_of,
    is_asking,
    may_move,
    next_chapter,
    previous_chapter,
    sequence,
    state_of,
)
from aibos_api.modules.onboarding.states import OnboardingState

C = Chapter
# The same literal as `chapters.test.ts`: the keys and the groups, in order.
EXPECTED = [
    ("business", ["business"]),
    ("hours", ["hours"]),
    ("services", ["services", "staff"]),
    ("policies", ["policies"]),
]


def test_every_catalog_group_but_preferences_is_in_exactly_one_chapter() -> None:
    held = [g for groups in CHAPTER_GROUPS.values() for g in groups]
    assert sorted(held) == sorted(
        g.id for g in salon_catalog().groups if g.id != "preferences"
    )
    assert len(held) == len(set(held))
    assert [(c.value, list(g)) for c, g in CHAPTER_GROUPS.items()] == EXPECTED


def test_with_a_source_the_chapters_it_usually_answers_move_last() -> None:
    """R3 (review): `source_usually_answers` is what ORDER_WITH_SOURCES says, not a
    second list: the chapters holding such a requirement come after the others and
    keep their relative order."""
    flagged = {
        chapter
        for requirement in salon_catalog().requirements
        if requirement.source_usually_answers
        and (chapter := chapter_of(requirement.id)) is not None
    }
    assert flagged == {C.HOURS, C.SERVICES}
    assert ORDER_WITH_SOURCES == (
        *(c for c in ORDER if c not in flagged),
        *(c for c in ORDER if c in flagged),
    )


def test_every_requirement_the_interview_asks_has_a_chapter_and_settings_has_none() -> (
    None
):
    for requirement in salon_catalog().requirements:
        chapter = chapter_of(requirement.id)
        if requirement.group == "preferences":
            assert chapter is None
        else:
            assert chapter is not None and requirement.group in CHAPTER_GROUPS[chapter]
    assert chapter_of("not.a_requirement") is None


def test_the_chapters_are_the_states_and_five_ask() -> None:
    assert [c.value for c in C] == [
        "sources",
        "business",
        "hours",
        "services",
        "policies",
        "later",
        "review",
        "ready",
    ]
    assert {c: state_of(c) for c in C} == {
        C.SOURCES: OnboardingState.SOURCES,
        C.REVIEW: OnboardingState.REVIEW,
        C.READY: OnboardingState.READY,
        **{c: OnboardingState.DISCOVERY for c in DISCOVERY},
    }
    assert [c for c in C if is_asking(c)] == list(DISCOVERY)


def test_the_session_s_sequence_has_later_only_when_asked_to() -> None:
    assert sequence(False, with_later=False) == (
        C.SOURCES, C.BUSINESS, C.HOURS, C.SERVICES, C.POLICIES, C.REVIEW, C.READY,
    )  # fmt: skip
    assert sequence(True, with_later=True) == (
        C.SOURCES, C.BUSINESS, C.POLICIES, C.HOURS, C.SERVICES, C.LATER, C.REVIEW,
        C.READY,
    )  # fmt: skip


def test_next_is_the_next_chapter_with_something_to_ask() -> None:
    left = {C.BUSINESS: 0, C.HOURS: 0, C.SERVICES: 3, C.POLICIES: 5, C.LATER: 0}
    assert next_chapter(C.BUSINESS, False, left) == C.SERVICES  # hours is done
    assert next_chapter(C.SERVICES, False, left) == C.POLICIES
    # with a source, policies come before hours and services
    assert next_chapter(C.BUSINESS, True, left) == C.POLICIES
    assert next_chapter(C.POLICIES, True, left) == C.SERVICES
    assert next_chapter(C.SOURCES, False, left) == C.SERVICES
    # nothing left after: review, and `later` only while a put-off one is missing
    assert next_chapter(C.POLICIES, False, left) == C.REVIEW
    assert next_chapter(C.POLICIES, False, {**left, C.LATER: 2}) == C.LATER
    assert next_chapter(C.LATER, False, {**left, C.LATER: 2}) == C.REVIEW
    assert next_chapter(C.REVIEW, False, left) == C.READY
    assert next_chapter(C.READY, False, left) is None


def test_previous_is_one_back_and_never_skips_a_done_chapter() -> None:
    none = dict.fromkeys(DISCOVERY, 0)
    assert previous_chapter(C.SOURCES, False, none) is None
    assert previous_chapter(C.BUSINESS, False, none) == C.SOURCES
    assert previous_chapter(C.HOURS, False, none) == C.BUSINESS
    assert previous_chapter(C.POLICIES, True, none) == C.BUSINESS
    assert previous_chapter(C.REVIEW, False, none) == C.POLICIES
    assert previous_chapter(C.REVIEW, False, {**none, C.LATER: 1}) == C.LATER
    assert previous_chapter(C.LATER, False, none) == C.POLICIES
    assert previous_chapter(C.READY, False, none) == C.REVIEW


def test_a_move_is_one_state_step_forward_any_step_back_or_inside_discovery() -> None:
    allowed = {(a, b) for a, b in product(C, C) if may_move(a, b)}
    for a, b in product(DISCOVERY, DISCOVERY):
        assert ((a, b) in allowed) == (a != b)  # inside discovery: any other chapter
    assert (C.SOURCES, C.BUSINESS) in allowed
    assert (C.POLICIES, C.REVIEW) in allowed and (C.LATER, C.REVIEW) in allowed
    assert (C.REVIEW, C.READY) in allowed
    assert (C.REVIEW, C.HOURS) in allowed and (C.READY, C.SOURCES) in allowed
    for a, b in [
        (C.SOURCES, C.REVIEW),
        (C.SOURCES, C.READY),
        (C.BUSINESS, C.READY),
        (C.SOURCES, C.SOURCES),
        (C.REVIEW, C.REVIEW),
        (C.READY, C.READY),
    ]:
        assert (a, b) not in allowed, (a, b)


@pytest.mark.parametrize("chapter", list(C), ids=str)
def test_the_same_chapter_is_a_move_only_to_open_a_requirement_in_discovery(
    chapter: Chapter,
) -> None:
    assert may_move(chapter, chapter, with_requirement=True) == (chapter in DISCOVERY)

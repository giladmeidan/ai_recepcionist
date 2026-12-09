"""What the setup agent may ask. `candidates_of` is pure; the route and the status are
`tests/integration/test_onboarding.py`.

T223: only the asking chapters ask. A `settings` requirement (`preferences.*`, filled
on the receptionist's settings screen) is never a candidate, nor is the old question
about sources (`setup.sources`); coverage still counts the settings ones.

T224 criterion 5: every candidate is from the session's chapter, so one left gives one;
a passed requirement is never one; a put-off one only in `later`, which holds exactly
those, in chapter order; `focus` (the requirement a move opened) comes first; with
`has_sources` the chapters are ordered business, policies, hours, services."""

import uuid

import pytest
from aibos_api.modules.brain.catalog import AskedIn, salon_catalog
from aibos_api.modules.brain.coverage import coverage
from aibos_api.modules.brain.models import Brain
from aibos_api.modules.onboarding.chapters import Chapter, chapter_of
from aibos_api.modules.onboarding.prompts import TOPICS
from aibos_api.modules.onboarding.sessions import OnboardingSession
from aibos_api.modules.onboarding.status import candidates_of, to_ask_by_chapter

CATALOG = salon_catalog()
SETTINGS = [r.id for r in CATALOG.requirements if r.state == AskedIn.SETTINGS]


def empty() -> Brain:
    return Brain(business_id=uuid.uuid4())


def session_in(
    chapter: Chapter,
    *,
    has_sources: bool | None = None,
    skipped: tuple[str, ...] = (),
    passed: tuple[str, ...] = (),
) -> OnboardingSession:
    from aibos_api.modules.onboarding.chapters import state_of

    return OnboardingSession(
        state=state_of(chapter),
        chapter=chapter,
        started_at=None,
        has_sources=has_sources,
        skipped=list(skipped),
        passed=list(passed),
    )


def ids(picks: list) -> list[str]:  # type: ignore[type-arg]
    return [p.id for p in picks]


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


@pytest.mark.parametrize("chapter", list(Chapter), ids=str)
def test_a_settings_requirement_and_setup_sources_are_never_a_candidate(
    chapter: Chapter,
) -> None:
    ranked = [*SETTINGS, "location.city", "hours.sunday"]
    picked = ids(candidates_of(ranked, session_in(chapter), None))
    assert not set(picked) & {*SETTINGS, "setup.sources"}
    assert picked == (["location.city"] if chapter == Chapter.BUSINESS else []) + (
        ["hours.sunday"] if chapter == Chapter.HOURS else []
    )


def test_only_the_asking_chapters_have_candidates() -> None:
    found = coverage(empty(), (), (), CATALOG)
    for chapter in (Chapter.SOURCES, Chapter.REVIEW, Chapter.READY):
        assert candidates_of(found.candidates, session_in(chapter), None) == []
    for chapter in (
        Chapter.BUSINESS,
        Chapter.HOURS,
        Chapter.SERVICES,
        Chapter.POLICIES,
    ):
        assert candidates_of(found.candidates, session_in(chapter), None)


def test_every_candidate_is_from_the_sessions_chapter_and_the_chapters_cover_all() -> (
    None
):
    found = coverage(empty(), (), (), CATALOG)
    seen: list[str] = []
    for chapter in (
        Chapter.BUSINESS,
        Chapter.HOURS,
        Chapter.SERVICES,
        Chapter.POLICIES,
    ):
        picked = ids(candidates_of(found.candidates, session_in(chapter), None))
        assert picked and {chapter_of(r) for r in picked} == {chapter}
        seen += picked
    # Everything the interview asks and is not blocked: nothing lost, nothing twice.
    assert sorted(seen) == sorted(r for r in found.candidates if r not in SETTINGS)


def test_the_cut_to_three_and_the_criticals_are_kept() -> None:
    found = coverage(empty(), (), (), CATALOG)
    top = candidates_of(found.candidates, session_in(Chapter.BUSINESS))
    assert len(top) == 3
    assert [c.critical for c in top] == [True, True, False]  # city, phone, street


def test_one_left_in_a_chapter_gives_one_candidate() -> None:
    """A chapter keeps to itself even when fewer than three are left (the model could
    otherwise pick another chapter's question)."""
    ranked = ["location.arrival_notes", "hours.sunday", "policies.cancellation"]
    picked = candidates_of(ranked, session_in(Chapter.BUSINESS))
    assert ids(picked) == ["location.arrival_notes"]


def test_services_any_ranks_before_staff_any_in_the_services_chapter() -> None:
    found = coverage(empty(), (), (), CATALOG)
    for has_sources in (None, True):
        picked = ids(
            candidates_of(
                found.candidates, session_in(Chapter.SERVICES, has_sources=has_sources)
            )
        )
        assert picked.index("services.any") < picked.index("staff.any")


def test_a_passed_requirement_is_never_a_candidate_not_even_in_later() -> None:
    found = coverage(empty(), (), (), CATALOG)
    passed = ("policies.pets", "location.email")
    for chapter in (Chapter.BUSINESS, Chapter.POLICIES, Chapter.LATER):
        picked = ids(
            candidates_of(
                found.candidates,
                session_in(chapter, passed=passed, skipped=("hours.monday",)),
                None,
            )
        )
        assert not set(picked) & set(passed)


def test_a_put_off_requirement_is_a_candidate_only_in_later_in_chapter_order() -> None:
    found = coverage(
        empty(),
        (),
        (),
        CATALOG,
        skipped=frozenset({"policies.pets", "hours.monday", "location.email"}),
    )
    off = ("policies.pets", "hours.monday", "location.email")
    plain = session_in(Chapter.POLICIES, skipped=off)
    assert "policies.pets" not in ids(candidates_of(found.candidates, plain, None))
    later = ids(
        candidates_of(found.candidates, session_in(Chapter.LATER, skipped=off), None)
    )
    assert later == ["location.email", "hours.monday", "policies.pets"]
    swapped = ids(
        candidates_of(
            found.candidates,
            session_in(Chapter.LATER, skipped=off, has_sources=True),
            None,
        )
    )
    assert swapped == ["location.email", "policies.pets", "hours.monday"]


def test_the_chapters_order_follows_the_owner_s_answer_on_the_sources_step() -> None:
    from aibos_api.modules.onboarding.chapters import order

    assert (
        order(None)
        == order(False)
        == (
            Chapter.BUSINESS,
            Chapter.HOURS,
            Chapter.SERVICES,
            Chapter.POLICIES,
        )
    )
    assert order(True) == (
        Chapter.BUSINESS,
        Chapter.POLICIES,
        Chapter.HOURS,
        Chapter.SERVICES,
    )
    # What a source usually answers is what moves behind policies: hours and services.
    held = {r.group for r in CATALOG.requirements if r.source_usually_answers}
    assert held == {"hours", "services"}


def test_the_requirement_a_move_opened_comes_first_while_it_is_a_candidate() -> None:
    found = coverage(empty(), (), (), CATALOG)
    session = session_in(Chapter.POLICIES)
    picked = ids(candidates_of(found.candidates, session, None, focus="policies.pets"))
    assert picked[0] == "policies.pets"
    assert picked[1:] == [
        r
        for r in ids(candidates_of(found.candidates, session, None))
        if r != "policies.pets"
    ]
    # one that is not the chapter's (or not missing) changes nothing
    other = ids(candidates_of(found.candidates, session, None, focus="hours.monday"))
    assert other == ids(candidates_of(found.candidates, session, None))


def test_the_counts_of_each_chapter_are_what_it_would_pick() -> None:
    found = coverage(empty(), (), (), CATALOG)
    session = session_in(Chapter.BUSINESS, passed=("location.email",))
    counts = to_ask_by_chapter(found.candidates, session)
    assert counts[Chapter.BUSINESS] == (5, 2)  # one passed; city and phone are critical
    assert counts[Chapter.HOURS] == (7, 7)
    assert counts[Chapter.POLICIES][1] == 5
    assert counts[Chapter.LATER] == (0, 0)


def test_every_requirement_has_a_topic_and_setup_sources_has_none() -> None:
    assert {r.id for r in CATALOG.requirements} == set(TOPICS)
    assert "setup.sources" not in TOPICS

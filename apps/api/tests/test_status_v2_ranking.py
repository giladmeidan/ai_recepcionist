"""The v2 ranking (T237 step 1, design 4.6 rule 2): `status.rank_v2` and
`candidates_v2`, pure. The chapters stay on the screen but do not limit what the reply
may be offered: the focus, the follow-up groups' requirements (any chapter), the
chapter's own, then at most three from the other chapters. v1's `candidates_of` is not
touched (`test_onboarding_candidates.py` stays as it is)."""

import uuid

from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.brain.coverage import coverage
from aibos_api.modules.brain.models import Brain
from aibos_api.modules.onboarding.chapters import Chapter, chapter_of, state_of
from aibos_api.modules.onboarding.prompts import Candidate
from aibos_api.modules.onboarding.sessions import OnboardingSession
from aibos_api.modules.onboarding.status import (
    MAX_CANDIDATES_V2,
    candidates_of,
    candidates_v2,
    rank_v2,
)

CATALOG = salon_catalog()


def session_in(
    chapter: Chapter,
    *,
    has_sources: bool | None = None,
    skipped: tuple[str, ...] = (),
    passed: tuple[str, ...] = (),
) -> OnboardingSession:
    return OnboardingSession(
        state=state_of(chapter),
        chapter=chapter,
        started_at=None,
        has_sources=has_sources,
        skipped=list(skipped),
        passed=list(passed),
    )


def ids(picks: list[Candidate]) -> list[str]:
    return [p.id for p in picks]


def test_a_follow_up_group_comes_first_even_from_another_chapter() -> None:
    ranked = ["location.city", "hours.sunday", "policies.cancellation"]
    session = session_in(Chapter.BUSINESS)
    assert ids(rank_v2(ranked, session)) == [
        "location.city",
        "hours.sunday",
        "policies.cancellation",
    ]
    assert ids(rank_v2(ranked, session, touched={"hours"})) == [
        "hours.sunday",
        "location.city",
        "policies.cancellation",
    ]


def test_the_chapters_own_come_before_the_others_and_the_others_are_three() -> None:
    ranked = [
        "hours.sunday",
        "hours.monday",
        "location.city",
        "location.phone",
        "location.street",
        "policies.cancellation",
    ]
    picked = ids(rank_v2(ranked, session_in(Chapter.POLICIES)))
    assert picked == [
        "policies.cancellation",
        "hours.sunday",
        "hours.monday",
        "location.city",
    ]  # the chapter's, then three others in coverage order, the rest cut


def test_the_others_are_critical_first_then_catalog_order() -> None:
    found = coverage(Brain(business_id=uuid.uuid4()), (), (), CATALOG)
    picked = ids(rank_v2(found.candidates, session_in(Chapter.POLICIES)))
    own = [r for r in found.candidates if chapter_of(r) == Chapter.POLICIES]
    assert picked[: len(own)] == own
    assert picked[len(own) :] == ["location.city", "location.phone", "hours.sunday"]


def test_focus_is_first() -> None:
    ranked = ["policies.cancellation", "policies.pets", "hours.sunday"]
    session = session_in(Chapter.POLICIES)
    assert ids(rank_v2(ranked, session, focus="policies.pets"))[0] == "policies.pets"
    # a focus that is no candidate (passed) changes nothing
    gone = session_in(Chapter.POLICIES, passed=("policies.pets",))
    assert "policies.pets" not in ids(rank_v2(ranked, gone, focus="policies.pets"))


def test_passed_never_asked_and_blocked_are_never_listed() -> None:
    found = coverage(Brain(business_id=uuid.uuid4()), (), (), CATALOG)
    # blocked until services are known: coverage does not rank them
    assert "services.prices" not in found.candidates
    ranked = ["preferences.tone", "location.city", "hours.sunday", *found.candidates]
    session = session_in(Chapter.HOURS, passed=("hours.sunday",))
    picked = ids(rank_v2(ranked, session, touched={"business"}))
    assert "hours.sunday" not in picked  # passed
    assert not any(p.startswith("preferences.") for p in picked)  # never asked
    assert "services.prices" not in picked  # blocked


def test_a_put_off_requirement_is_listed_only_in_later() -> None:
    ranked = ["hours.sunday", "hours.monday", "location.city"]
    off = ("hours.sunday",)
    outside = session_in(Chapter.HOURS, skipped=off)
    assert ids(rank_v2(ranked, outside, touched={"hours"})) == [
        "hours.monday",
        "location.city",
    ]
    in_later = session_in(Chapter.LATER, skipped=off)
    assert ids(rank_v2(ranked, in_later)) == [
        "hours.sunday",
        "hours.monday",
        "location.city",
    ]  # the put-off ones are the chapter's; the others follow


def test_a_chapter_that_never_asks_has_no_list() -> None:
    for chapter in (Chapter.SOURCES, Chapter.REVIEW, Chapter.READY):
        assert rank_v2(["hours.sunday"], session_in(chapter)) == []


def test_an_empty_chapter_with_others_missing_has_an_empty_chapter_list() -> None:
    ranked = ["hours.sunday", "policies.cancellation"]
    session = session_in(Chapter.BUSINESS)
    assert candidates_of(ranked, session, None) == []  # the chapter's end (v1's rule)
    assert ids(rank_v2(ranked, session)) == ["hours.sunday", "policies.cancellation"]


def test_the_cooldown_comes_before_the_cut_and_the_cut_is_six() -> None:
    ranked = [f"hours.{d}" for d in ("sunday", "monday", "tuesday", "wednesday")]
    ranked += ["policies.cancellation", "policies.late_arrival", "policies.no_show"]
    session = session_in(Chapter.HOURS)
    assert MAX_CANDIDATES_V2 == 6
    assert len(candidates_v2(ranked, session)) == 6
    cooled = ids(candidates_v2(ranked, session, ["hours.sunday"]))
    assert "hours.sunday" not in cooled and len(cooled) == 6
    # the follow-up exempts a cooled question, the focus as well
    kept = ids(candidates_v2(ranked, session, ["hours.sunday"], touched={"hours"}))
    assert "hours.sunday" in kept
    # never empties the list
    every = candidates_v2(["hours.sunday"], session, ["hours.sunday"])
    assert ids(every) == ["hours.sunday"]


def test_a_requirement_outside_the_chapter_is_marked_as_another_part() -> None:
    ranked = ["policies.cancellation", "hours.sunday", "hours.monday"]
    session = session_in(Chapter.POLICIES)
    marks = {c.id: c.other for c in rank_v2(ranked, session)}
    assert marks == {
        "policies.cancellation": False,
        "hours.sunday": True,
        "hours.monday": True,
    }
    # a follow-up inside the chapter is still this part
    inside = {c.id: c.other for c in rank_v2(ranked, session, touched={"policies"})}
    assert inside["policies.cancellation"] is False


def test_lead_marks_only_another_parts_follow_up_or_focus() -> None:
    """reply-v7: `lead` is set for what the owner has just spoken of (a follow-up group
    or the focus) when it belongs to another part, and for nothing else."""
    ranked = ["policies.cancellation", "policies.pets", "hours.sunday", "location.city"]
    session = session_in(Chapter.POLICIES)
    plain = {c.id: c.lead for c in rank_v2(ranked, session)}
    assert not any(plain.values())  # others listed only because there is room
    led = {c.id: c.lead for c in rank_v2(ranked, session, touched={"hours"})}
    assert led == {
        "hours.sunday": True,
        "policies.cancellation": False,
        "policies.pets": False,
        "location.city": False,
    }
    # a follow-up of THIS part is not "another part, just spoken of"
    here = {c.id: c.lead for c in rank_v2(ranked, session, touched={"policies"})}
    assert not any(here.values())
    # the focus of another part leads; the focus of this part does not
    away = {c.id: c.lead for c in rank_v2(ranked, session, focus="location.city")}
    assert away["location.city"] is True and away["hours.sunday"] is False
    near = {c.id: c.lead for c in rank_v2(ranked, session, focus="policies.pets")}
    assert not any(near.values())


def test_the_follow_up_of_another_part_counts_toward_the_three_and_leaves_room() -> (
    None
):
    week = [f"hours.{d}" for d in ("sunday", "monday", "tuesday", "wednesday")]
    ranked = [*week, "policies.cancellation", "policies.pets", "location.city"]
    session = session_in(Chapter.POLICIES)
    picked = ids(rank_v2(ranked, session, touched={"hours"}))
    assert picked == [
        "hours.sunday",
        "hours.monday",
        "hours.tuesday",
        "policies.cancellation",
        "policies.pets",
    ]  # three of another part in all, then the chapter's; the rest is out


def test_the_cooldown_keeps_a_parts_last_question_beside_the_others() -> None:
    ranked = ["hours.sunday", "location.city", "policies.cancellation"]
    session = session_in(Chapter.HOURS)
    both = ids(candidates_v2(ranked, session, ["hours.sunday", "hours.sunday"]))
    assert both[0] == "hours.sunday"  # the part's own question stays first
    assert set(both) == set(ranked)
    # with another of this part left, the cooled one is out as before
    two = ["hours.sunday", "hours.monday", "location.city"]
    assert ids(candidates_v2(two, session, ["hours.sunday"])) == [
        "hours.monday",
        "location.city",
    ]

"""The setup's chapters (T224, `docs/plan/setup-ux-plan.md` section 2). Pure.

The setup runs as short chapters, each with a clean chat. The chapter is STORED
(`onboarding_sessions.chapter`), never guessed: every move writes it. A chapter belongs
to one state (`discovery` holds five of them), and the stored state and chapter always
agree (a check in the database).

    sources   -> state sources     the website and files
    business  -> state discovery   catalog group `business`
    hours     -> state discovery   group `hours`
    services  -> state discovery   groups `services` and `staff`
    policies  -> state discovery   group `policies`
    later     -> state discovery   what the owner put off with "לא עכשיו"
    review    -> state review
    ready     -> state ready

`CHAPTER_GROUPS` and its twin in the web app (`setup/chapters.ts`) hold every catalog
group once, except `preferences`, which the receptionist's settings screen fills and
the setup never asks; a test on each side checks it against the catalog.

THE ORDER of the asking chapters is business, hours, services, policies; with a website
or files (`has_sources`) the ones a source usually answers move behind policies:
business, policies, hours, services (ADR-025 decision 2; the hold-back moved from the
ranking to the chapters). `later` follows them, and is shown only while something put
off is still missing.

The model never moves the chapter. Code does, on the owner's move.
"""

from collections.abc import Mapping, Sequence
from enum import StrEnum

from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.onboarding.states import OnboardingState
from aibos_api.modules.onboarding.states import may_move as may_move_state


class Chapter(StrEnum):
    SOURCES = "sources"
    BUSINESS = "business"
    HOURS = "hours"
    SERVICES = "services"
    POLICIES = "policies"
    LATER = "later"
    REVIEW = "review"
    READY = "ready"


# The catalog groups each asking chapter holds, in the order the chapter asks them.
CHAPTER_GROUPS: dict[Chapter, tuple[str, ...]] = {
    Chapter.BUSINESS: ("business",),
    Chapter.HOURS: ("hours",),
    Chapter.SERVICES: ("services", "staff"),
    Chapter.POLICIES: ("policies",),
}

# The asking chapters in the owner's order, and with a source.
ORDER = (Chapter.BUSINESS, Chapter.HOURS, Chapter.SERVICES, Chapter.POLICIES)
ORDER_WITH_SOURCES = (
    Chapter.BUSINESS,
    Chapter.POLICIES,
    Chapter.HOURS,
    Chapter.SERVICES,
)

# The chapters of the state `discovery`: the ones that ask.
DISCOVERY = (*ORDER, Chapter.LATER)

_STATE_OF: dict[Chapter, OnboardingState] = {
    Chapter.SOURCES: OnboardingState.SOURCES,
    **{chapter: OnboardingState.DISCOVERY for chapter in DISCOVERY},
    Chapter.REVIEW: OnboardingState.REVIEW,
    Chapter.READY: OnboardingState.READY,
}


def state_of(chapter: Chapter) -> OnboardingState:
    """The state the chapter belongs to."""
    return _STATE_OF[chapter]


def is_asking(chapter: Chapter) -> bool:
    """Does the setup ask questions in this chapter? Only `discovery`'s chapters do."""
    return chapter in DISCOVERY


def order(has_sources: bool | None) -> tuple[Chapter, ...]:
    """The asking chapters in this session's order (`later` not included)."""
    return ORDER_WITH_SOURCES if has_sources else ORDER


def sequence(has_sources: bool | None, *, with_later: bool) -> tuple[Chapter, ...]:
    """Every chapter of the session in order; `later` only when `with_later`."""
    return (
        Chapter.SOURCES,
        *order(has_sources),
        *((Chapter.LATER,) if with_later else ()),
        Chapter.REVIEW,
        Chapter.READY,
    )


def chapter_of(requirement: str) -> Chapter | None:
    """The chapter that asks a requirement; None for one the setup never asks (the
    `preferences` group, filled on the settings screen) and for an unknown id."""
    found = next((r for r in salon_catalog().requirements if r.id == requirement), None)
    if found is None:
        return None
    group = found.group
    for chapter, groups in CHAPTER_GROUPS.items():
        if group in groups:
            return chapter
    return None


def next_chapter(
    current: Chapter,
    has_sources: bool | None,
    to_ask: Mapping[Chapter, int],
) -> Chapter | None:
    """The chapter "ממשיכים" goes to: the next one after `current` with something to
    ask; `later` only while something put off is still missing (`to_ask[later]`); then
    review, then ready. None after ready. `to_ask`: how many questions each asking
    chapter still has."""
    if current == Chapter.READY:
        return None
    if current == Chapter.REVIEW:
        return Chapter.READY
    if current == Chapter.LATER:
        return Chapter.REVIEW
    chapters = order(has_sources)
    after = chapters[chapters.index(current) + 1 :] if current in chapters else chapters
    for chapter in after:
        if to_ask.get(chapter, 0) > 0:
            return chapter
    if to_ask.get(Chapter.LATER, 0) > 0:
        return Chapter.LATER
    return Chapter.REVIEW


def previous_chapter(
    current: Chapter, has_sources: bool | None, to_ask: Mapping[Chapter, int]
) -> Chapter | None:
    """The chapter "לפרק הקודם" goes to: the one before `current` in the session's
    order (`later` counts while it has something to ask). None for the first."""
    chapters: Sequence[Chapter] = sequence(
        has_sources,
        with_later=current == Chapter.LATER or to_ask.get(Chapter.LATER, 0) > 0,
    )
    here = chapters.index(current)
    return chapters[here - 1] if here > 0 else None


def may_move(
    current: Chapter, target: Chapter, *, with_requirement: bool = False
) -> bool:
    """A move is allowed when the states it implies pass the state rule (one step
    forward, or any step back), or both chapters are discovery's (any of them; the same
    one only to open a requirement, `with_requirement`)."""
    if current in DISCOVERY and target in DISCOVERY:
        return current != target or with_requirement
    return may_move_state(state_of(current), state_of(target))

"""How ready the Brain is, for the setup screen and the publish warning (T203 criterion
6, decision 10). Computed every time from the Brain, the owner's nones, the waiting
suggestions and the session, by `brain.coverage`; nothing is stored.

`missing` lists the requirements that apply and are neither answered nor none, in
catalog order: `missing` ones (asked by the interview; `blocked_by` names what must be
known first) and `waiting` ones (a suggestion would answer it; the screen links them to
"מוח עסקי", decision 6). `missing_critical` is what the publish warning lists, and
`critical_by_none` the critical ones done only because the owner said there is none
("you said there is none"; they count toward readiness, decision 10). `candidates` is
everything the setup agent may ask in the session's CHAPTER, ranked (`candidates_of`
without its cut to three, and without the turn's follow-up): a stored question stands
while what it asked is still one of them and was not put off; elsewhere (before the
first answer, after "לא עכשיו", after a move) the screen shows the first one's
catalog hint. `chapters` says, for each chapter in the session's order, how many
questions it still has (`to_ask`, and the critical ones among them), and
`next_chapter` and `previous_chapter` are where "ממשיכים" and "לפרק הקודם" go (T224).
"""

import uuid
from collections.abc import Collection, Sequence
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.audit.service import read_state_moves
from aibos_api.modules.brain.catalog import AskedIn, Tier, salon_catalog
from aibos_api.modules.brain.coverage import Coverage, Status, coverage
from aibos_api.modules.brain.nones import read_nones
from aibos_api.modules.brain.service import read_brain
from aibos_api.modules.onboarding import chapters
from aibos_api.modules.onboarding.chapters import Chapter
from aibos_api.modules.onboarding.prompts import Candidate
from aibos_api.modules.onboarding.sessions import OnboardingSession, get_session
from aibos_api.modules.proposals.reads import open_suggestions


class GroupReadiness(BaseModel):
    group: str
    done: int
    total: int


class MissingRequirement(BaseModel):
    id: str
    tier: Tier
    group: str
    status: Literal["missing", "waiting"]
    blocked_by: list[str]


class ChapterStatus(BaseModel):
    """One chapter of the session: the questions it still has to ask (`to_ask`: missing,
    not blocked, not put off or passed; in `later`, the put-off ones) and the critical
    ones among them."""

    chapter: Chapter
    to_ask: int
    to_ask_critical: int


class OnboardingStatus(BaseModel):
    """`percent` is rounded down: 100 means every requirement that applies is done."""

    percent: int
    done: int
    total: int
    groups: list[GroupReadiness]
    missing: list[MissingRequirement]
    missing_critical: list[str]
    critical_by_none: list[str]
    candidates: list[str]
    # Every chapter of the session in its order (`later` included), then where
    # "ממשיכים" and "לפרק הקודם" go (null: nowhere).
    chapters: list[ChapterStatus]
    next_chapter: Chapter | None
    previous_chapter: Chapter | None
    # The requirement a move opened ("להשלמה", D2) while it is still the first question
    # of the session's chapter; null otherwise. The screen never offers to pass it.
    focus: str | None


MAX_CANDIDATES = 3
MAX_CANDIDATES_V2 = 6  # T237: the reply's list, the chapter's and a few more
MAX_OTHER_CHAPTERS = 3  # of them, at most this many from the chapters it is not in
COOLDOWN_REPLIES = 2  # T234: how many of the latest replies a question stays cooled


def _asks(requirement_id: str) -> bool:
    """Does the interview ever ask it? A `settings` requirement (how the receptionist
    speaks) is filled on its own screen and is never a candidate, and neither is the
    question about sources: the owner answers that on the sources step (T223)."""
    requirement = salon_catalog().requirement(requirement_id)
    return requirement.state == AskedIn.DISCOVERY


def candidates_of(
    ranked: Sequence[str],
    setup: OnboardingSession,
    limit: int | None = MAX_CANDIDATES,
    *,
    focus: str | None = None,
) -> list[Candidate]:
    """What the question may be about: the coverage's candidates that the session's
    CHAPTER asks (T224), at most `limit`; one left gives one. Only the asking chapters
    have any. A requirement the owner passed is never one. One put off ("לא עכשיו") is
    one only in `later`, which holds exactly those, in chapter order. `focus`, the
    requirement a move opened ("להשלמה"), comes first while it is one of them. `ranked`
    is coverage's order: the turn's follow-up, then critical before useful, then the
    catalog's order."""
    if not chapters.is_asking(setup.chapter):
        return []
    catalog = salon_catalog()
    askable = [rid for rid in ranked if _asks(rid) and rid not in setup.passed]
    if setup.chapter == Chapter.LATER:
        sequence = chapters.order(setup.has_sources)
        later = [rid for rid in askable if rid in setup.skipped]
        picked = sorted(
            later,
            key=lambda rid: sequence.index(_chapter(rid)),  # stable: keeps rank
        )
    else:
        picked = [
            rid
            for rid in askable
            if rid not in setup.skipped and _chapter(rid) == setup.chapter
        ]
    if focus in picked:
        picked = [focus, *(rid for rid in picked if rid != focus)]
    return [
        Candidate(rid, catalog.requirement(rid).tier == Tier.CRITICAL) for rid in picked
    ][:limit]


def askable_v2(ranked: Sequence[str], setup: OnboardingSession) -> list[str]:
    """T237 (v2 only): the requirements any v2 reply may be offered while the session is
    in this chapter, in `ranked`'s order and with no cut: the ones the interview asks,
    not passed, and put off ("לא עכשיו") only in `later` (R1). Empty in a chapter that
    never asks. A question the reply asked stands while it is one of these, in whatever
    chapter (`question.py`)."""
    if not chapters.is_asking(setup.chapter):
        return []
    in_later = setup.chapter == Chapter.LATER
    return [
        rid
        for rid in ranked
        if _asks(rid)
        and rid not in setup.passed
        and (in_later or rid not in setup.skipped)
    ]


def rank_v2(
    ranked: Sequence[str],
    setup: OnboardingSession,
    *,
    touched: Collection[str] = (),
    focus: str | None = None,
) -> list[Candidate]:
    """T237 (v2 only), design 4.6 rule 2: what the reply may ask when the chapters are
    on the screen but the server does not hold the agent to them. In order: `focus`
    (the requirement a move opened); the requirements of the groups THIS message
    touched, from any chapter (a follow-up); the session's chapter's; then more from
    the other asking chapters, so that at most three requirements of other parts are
    listed in all (the follow-up's of another part count: a whole week of hours must
    not crowd this part out). Inside each part `ranked` keeps its
    order (coverage's: critical before useful, then the catalog's). Never a requirement
    the owner passed, one the interview never asks or one that is blocked (coverage
    does not rank a blocked one). A put-off one ("לא עכשיו") is one only in `later`,
    which holds exactly those (R1: it is never a candidate elsewhere, so a chapter that
    has only put-off items left ends, as in v1). The cooldown and the cut come after
    (`candidates_v2`); the chapter's own end is `candidates_of`'s business, not this
    list's: with nothing left in the chapter this may still list other chapters'. A
    chapter that never asks (sources, review, ready) has none. v1's `candidates_of` is
    not touched."""
    usable = askable_v2(ranked, setup)
    if not usable:
        return []
    catalog = salon_catalog()
    in_later = setup.chapter == Chapter.LATER

    def current(rid: str) -> bool:
        if in_later:
            return rid in setup.skipped
        return _chapter(rid) == setup.chapter

    followed = [rid for rid in usable if catalog.requirement(rid).group in touched]
    # the follow-up's requirements of other parts count toward the three: a whole group
    # of another part (a week of hours) must not crowd this part out of the list
    away = [rid for rid in followed if not current(rid)][:MAX_OTHER_CHAPTERS]
    followed = [rid for rid in followed if current(rid) or rid in away]
    here = [rid for rid in usable if rid not in followed and current(rid)]
    if in_later:
        sequence = chapters.order(setup.has_sources)
        here.sort(key=lambda rid: sequence.index(_chapter(rid)))  # stable: keeps rank
    elsewhere = [
        rid
        for rid in usable
        if rid not in followed
        and rid not in here
        and catalog.requirement(rid).group not in touched
    ][: MAX_OTHER_CHAPTERS - len(away)]
    picked = [*followed, *here, *elsewhere]
    if focus in picked:
        picked = [focus, *(rid for rid in picked if rid != focus)]
    # `lead` (reply-v7): another part's requirement the owner has just spoken of
    led = {*followed, *([focus] if focus else [])}
    return [
        Candidate(
            rid,
            catalog.requirement(rid).tier == Tier.CRITICAL,
            other=not current(rid),
            lead=not current(rid) and rid in led,
        )
        for rid in picked
    ]


def candidates_v2(
    ranked: Sequence[str],
    setup: OnboardingSession,
    recent: Collection[str] = (),
    *,
    touched: Collection[str] = (),
    focus: str | None = None,
) -> list[Candidate]:
    """`rank_v2`, then the cooldown (`cooled`), then the cut to `MAX_CANDIDATES_V2`:
    what the v2 reply is offered. The cooldown never leaves this part with nothing to
    ask while it has something: when every question of this part is cooled they stay
    (in rank, beside what is kept of the other parts), so a part's last unanswered
    question is not swapped for another part's by the cooldown alone."""
    picks = rank_v2(ranked, setup, touched=touched, focus=focus)
    kept = cooled(picks, recent, touched, focus=focus, limit=None)
    if any(not c.other for c in picks) and all(c.other for c in kept):
        stay = {c.id for c in kept}
        kept = [c for c in picks if not c.other or c.id in stay]
    return kept[:MAX_CANDIDATES_V2]


def cooled(
    picks: Sequence[Candidate],
    recent: Collection[str],
    touched: Collection[str] = (),
    *,
    focus: str | None = None,
    limit: int | None = MAX_CANDIDATES,
) -> list[Candidate]:
    """T234 (v2 only), design 4.3 item 5: the cooldown, then the cut to `limit`.
    `picks` is `candidates_of(..., limit=None)`; `recent` the requirements the latest
    two stored replies asked (a fallback's included), one entry per reply. One of them
    that is still among the picks is left out, so the owner is not asked the same thing
    three turns in a row, unless this message was about its group (`touched`: the owner
    is on that topic and a follow-up is natural) or it is `focus` (a move opened it on
    purpose). A requirement asked in BOTH of the latest two replies is cooled whatever
    `touched` says (only `focus` exempts it): staying on a topic is no reason to ask
    the same thing a third time (T234 fix pass, E2). Never
    empties the list: if every pick is cooled they all stay, in rank, because an empty
    list means the chapter is done. v1's `candidates_of` does not call this."""
    catalog = salon_catalog()
    twice = [r for r in recent if list(recent).count(r) >= COOLDOWN_REPLIES]
    kept = [
        c
        for c in picks
        if c.id not in recent
        or c.id == focus
        or (c.id not in twice and catalog.requirement(c.id).group in touched)
    ]
    return list(kept or picks)[:limit]


def _chapter(requirement_id: str) -> Chapter:
    chapter = chapters.chapter_of(requirement_id)
    assert chapter is not None  # only requirements the interview asks get here
    return chapter


def to_ask_by_chapter(
    ranked: Sequence[str], setup: OnboardingSession
) -> dict[Chapter, tuple[int, int]]:
    """For each asking chapter: how many questions it has and how many are critical,
    counted as `candidates_of` would pick them while the session were in it."""
    counts: dict[Chapter, tuple[int, int]] = {}
    for chapter in chapters.DISCOVERY:
        probe = setup.model_copy(update={"chapter": chapter})
        picks = candidates_of(ranked, probe, None)
        counts[chapter] = (len(picks), sum(1 for p in picks if p.critical))
    return counts


def status_of(
    found: Coverage, setup: OnboardingSession, focus: str | None = None
) -> OnboardingStatus:
    picks = candidates_of(found.candidates, setup, None, focus=focus)
    counts = to_ask_by_chapter(found.candidates, setup)
    to_ask = {chapter: n for chapter, (n, _) in counts.items()}
    return OnboardingStatus(
        percent=found.percent,
        done=found.done,
        total=found.total,
        groups=[
            GroupReadiness(group=g.group, done=g.done, total=g.total)
            for g in found.groups
        ],
        missing=[
            MissingRequirement(
                id=r.id,
                tier=r.tier,
                group=r.group,
                status="waiting" if r.status == Status.WAITING else "missing",
                blocked_by=list(r.blocked_by),
            )
            for r in found.requirements
            if r.status in (Status.MISSING, Status.WAITING)
        ],
        missing_critical=list(found.missing_critical),
        critical_by_none=list(found.critical_by_none),
        candidates=[pick.id for pick in picks],
        chapters=[
            ChapterStatus(
                chapter=chapter,
                to_ask=counts.get(chapter, (0, 0))[0],
                to_ask_critical=counts.get(chapter, (0, 0))[1],
            )
            for chapter in chapters.sequence(setup.has_sources, with_later=True)
        ],
        next_chapter=chapters.next_chapter(setup.chapter, setup.has_sources, to_ask),
        previous_chapter=chapters.previous_chapter(
            setup.chapter, setup.has_sources, to_ask
        ),
        focus=picks[0].id
        if focus is not None and picks and picks[0].id == focus
        else None,
    )


async def read_coverage(
    session: AsyncSession,
    business_id: uuid.UUID,
    follow_up: frozenset[str] = frozenset(),
) -> Coverage:
    """Coverage of the business's Brain now. Any member; a stranger gets `not_found`
    from the first read. `follow_up`: the groups the interview's turn just touched."""
    brain = await read_brain(session, business_id)
    nones = await read_nones(session, business_id)
    waiting = await open_suggestions(session, business_id)
    setup = await get_session(session, business_id)
    return coverage(
        brain,
        [none.for_coverage() for none in nones],
        waiting,
        salon_catalog(),
        skipped=frozenset(setup.skipped),
        follow_up=follow_up,
    )


async def read_focus(
    session: AsyncSession, business_id: uuid.UUID, setup: OnboardingSession
) -> str | None:
    """The requirement the last move opened ("להשלמה", D2), while the session is still
    in the chapter that move went to: it is asked first there. None otherwise, and when
    the requirement was put off or passed since."""
    moves = await read_state_moves(session, business_id)
    last = moves[-1] if moves else None
    if (
        last is None
        or last.requirement is None
        or last.chapter != setup.chapter.value
        or last.requirement in setup.skipped
        or last.requirement in setup.passed
    ):
        return None
    return last.requirement


async def read_status(
    session: AsyncSession, business_id: uuid.UUID
) -> OnboardingStatus:
    found = await read_coverage(session, business_id)
    setup = await get_session(session, business_id)
    return status_of(found, setup, await read_focus(session, business_id, setup))

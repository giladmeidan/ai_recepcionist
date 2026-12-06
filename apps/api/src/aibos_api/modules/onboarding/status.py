"""How ready the Brain is, for the setup screen and the publish warning (T203 criterion
6, decision 10). Computed every time from the Brain, the owner's nones, the waiting
suggestions and the session, by `brain.coverage`; nothing is stored.

`missing` lists the requirements that apply and are neither answered nor none, in
catalog order: `missing` ones (asked by the interview; `blocked_by` names what must be
known first) and `waiting` ones (a suggestion would answer it; the screen links them to
"מוח עסקי", decision 6). `missing_critical` is what the publish warning lists, and
`critical_by_none` the critical ones done only because the owner said there is none
("you said there is none"; they count toward readiness, decision 10). `candidates` is
everything the setup agent may ask in the session's step, ranked (`candidates_of`
without its cut to three, and without the turn's follow-up): a stored question stands
while what it asked is still one of them and was not put off; elsewhere (before the
first answer, after "לא עכשיו", after a move) the screen shows the first one's
catalog hint.
"""

import uuid
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.brain.catalog import Tier, salon_catalog
from aibos_api.modules.brain.coverage import Coverage, Status, coverage
from aibos_api.modules.brain.nones import read_nones
from aibos_api.modules.brain.service import read_brain
from aibos_api.modules.onboarding.prompts import SOURCES_QUESTION, Candidate
from aibos_api.modules.onboarding.sessions import OnboardingSession, get_session
from aibos_api.modules.onboarding.states import OnboardingState
from aibos_api.modules.proposals.review import open_suggestions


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


MAX_CANDIDATES = 3


def candidates_of(
    ranked: Sequence[str],
    state: OnboardingState,
    has_sources: bool | None,
    limit: int | None = MAX_CANDIDATES,
) -> list[Candidate]:
    """What the question may be about: the coverage's candidates that the session's
    state asks (decision 7), at most `limit`. In discovery, until the owner says
    whether they have a website or business documents, that question comes first
    (decision 5)."""
    catalog = salon_catalog()
    found = [
        Candidate(rid, catalog.requirement(rid).tier == Tier.CRITICAL)
        for rid in ranked
        if catalog.requirement(rid).state.value == state.value
    ]
    if state == OnboardingState.DISCOVERY and has_sources is None:
        found.insert(0, Candidate(SOURCES_QUESTION, False))
    return found[:limit]


def status_of(found: Coverage, setup: OnboardingSession) -> OnboardingStatus:
    picks = candidates_of(found.candidates, setup.state, setup.has_sources, None)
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
        holds_back_sources=bool(setup.has_sources),
        follow_up=follow_up,
    )


async def read_status(
    session: AsyncSession, business_id: uuid.UUID
) -> OnboardingStatus:
    found = await read_coverage(session, business_id)
    return status_of(found, await get_session(session, business_id))

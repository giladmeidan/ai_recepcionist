"""The setup agent's session: one per business (T203, product plan 8.1).

Every function takes the user's session (`UserSessionDep`) and never opens or commits
one, so Row-Level Security applies. Owner and administrator start and move it; any
member reads it; a stranger gets `not_found` (decision 9).

STARTING IS IDEMPOTENT. The first start makes the row in `sources` (T223) and writes
`onboarding.started`; any later start, and two at once, return that same row and write
nothing.

A MOVE IS BETWEEN CHAPTERS (T224) AND NAMES WHERE IT IS MADE FROM (`ChapterMove.
from_chapter`), so it is a compare-and-set: the row is locked and read in that chapter
first. Of two moves at once the second waits for the first's row lock, then finds
another chapter and is refused. Refused moves write nothing. A move writes
`onboarding.state_moved` with the two state codes and the chapter it went to (and the
requirement it opened, if any), and carries what rides on it: the optional questions
passed (`passing`, one `onboarding.passed` each) and the requirement opened
(`requirement`, taken out of `skipped` and `passed`). The chapter and the state always
agree (a check in the database).

THE SOURCES STEP'S ONE ACTION (`choose_sources`, T223) is the only writer of
`has_sources`: it sets the owner's answer and moves `sources -> discovery` in one
transaction, with the same compare-and-set as a move (it applies only from `sources`).
The interview's turn never writes it.
"""

import datetime
import uuid
from collections.abc import Awaitable, Callable, Mapping
from enum import StrEnum
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail
from aibos_api.modules.audit.service import (
    AuditAction,
    AuditTarget,
    AuditValue,
    record,
)
from aibos_api.modules.brain.catalog import Tier, salon_catalog
from aibos_api.modules.brain.service import READERS, WRITERS
from aibos_api.modules.identity.businesses import require_role
from aibos_api.modules.onboarding import chapters
from aibos_api.modules.onboarding.chapters import Chapter
from aibos_api.modules.onboarding.states import FIRST, OnboardingState


class OnboardingSession(BaseModel):
    """The session as the screen reads it. A business with no session is `created`,
    with no start time."""

    state: OnboardingState
    # The chapter the owner is in (T224); always one of `state`'s. `sources` before the
    # setup starts.
    chapter: Chapter
    started_at: datetime.datetime | None
    # Whether the owner has a website or business documents; None until asked.
    has_sources: bool | None
    # The requirement ids the owner put off ("לא עכשיו"), in the order put off.
    skipped: list[str]
    # The optional requirements the owner passed on purpose with "ממשיכים" (T224): never
    # asked, still missing; never also in `skipped`.
    passed: list[str]


class SourcesAnswer(BaseModel):
    """The owner's answer on the sources step: whether they gave a website or files
    ("ממשיכים" with a source: true; "אין לי, נמשיך": false)."""

    model_config = ConfigDict(extra="forbid")

    has_sources: StrictBool


def _catalog_id(value: str) -> str:
    """Only a requirement of the catalog can be put off."""
    if value not in {r.id for r in salon_catalog().requirements}:
        raise ValueError("not a requirement of the catalog")
    return value


class Skip(BaseModel):
    """The requirement the owner puts off ("לא עכשיו")."""

    model_config = ConfigDict(extra="forbid")

    requirement: Annotated[str, AfterValidator(_catalog_id)]


class ChapterMove(BaseModel):
    """`from_chapter` is the chapter the caller saw; the move applies only from there.
    `requirement`: open this requirement first in `to_chapter` (the chapter that asks
    it; "להשלמה"). `passing`: the optional requirements of `from_chapter` the owner goes
    past ("ממשיכים"); each must be `useful` and asked by `from_chapter`."""

    model_config = ConfigDict(extra="forbid")

    from_chapter: Chapter
    to_chapter: Chapter
    requirement: Annotated[str, AfterValidator(_catalog_id)] | None = None
    passing: list[Annotated[str, AfterValidator(_catalog_id)]] = Field(
        default_factory=list, max_length=50
    )


class MoveRefusal(StrEnum):
    """Why a move was refused (the `type` of the refusal's one detail)."""

    NOT_STARTED = "not_started"  # there is no session to move
    STALE = "stale"  # the chapter is not `from_chapter` any more
    NOT_ALLOWED = "not_allowed"  # not a move the chapters allow


_MESSAGES = {
    MoveRefusal.NOT_STARTED: "The setup has not started.",
    MoveRefusal.STALE: "The setup is in another chapter now.",
    MoveRefusal.NOT_ALLOWED: "That move is not allowed.",
}


class StateMoveRefused(AppError):
    """409; nothing was written."""

    def __init__(self, reason: MoveRefusal) -> None:
        message = _MESSAGES[reason]
        super().__init__(
            ErrorCode.STATE_MOVE_REFUSED,
            409,
            message,
            details=[ErrorDetail(loc=[], msg=message, type=reason.value)],
        )
        self.reason = reason


_COLUMNS = "state, chapter, created_at as started_at, has_sources, skipped, passed"
NOT_STARTED = OnboardingSession(
    state=OnboardingState.CREATED,
    chapter=Chapter.SOURCES,
    started_at=None,
    has_sources=None,
    skipped=[],
    passed=[],
)


def _session_of(row: Any) -> OnboardingSession:
    return OnboardingSession.model_validate(dict(row))


async def _read(
    session: AsyncSession, business_id: uuid.UUID
) -> OnboardingSession | None:
    found = await session.execute(
        text(
            f"select {_COLUMNS} from public.onboarding_sessions "
            "where business_id = :business_id"
        ),
        {"business_id": business_id},
    )
    row = found.mappings().one_or_none()
    return None if row is None else _session_of(row)


async def get_session(
    session: AsyncSession, business_id: uuid.UUID
) -> OnboardingSession:
    """The business's session, or `created` when the setup has not started."""
    await require_role(session, business_id, READERS)
    return await _read(session, business_id) or NOT_STARTED


async def changed_at(
    session: AsyncSession, business_id: uuid.UUID
) -> datetime.datetime | None:
    """When the session last changed (a move, a skip, the answer about sources); None
    before it starts. The open question of the interview reads it."""
    found: datetime.datetime | None = await session.scalar(
        text(
            "select updated_at from public.onboarding_sessions "
            "where business_id = :business_id"
        ),
        {"business_id": business_id},
    )
    return found


async def start_session(
    session: AsyncSession, business_id: uuid.UUID
) -> OnboardingSession:
    """Start the setup, or return the session that is already there."""
    await require_role(session, business_id, WRITERS)
    made = await session.execute(
        text(
            "insert into public.onboarding_sessions (business_id, state) "
            "values (:business_id, :state) on conflict (business_id) do nothing "
            f"returning {_COLUMNS}"
        ),
        {"business_id": business_id, "state": FIRST.value},
    )
    row = made.mappings().one_or_none()
    if row is None:
        existing = await _read(session, business_id)
        if existing is None:  # the row a concurrent start made is always there
            raise RuntimeError("the session was neither made nor found")
        return existing
    await record(
        session,
        business_id=business_id,
        action=AuditAction.ONBOARDING_STARTED,
        target_type=AuditTarget.ONBOARDING_SESSION,
        target_id=business_id,
        payload={"state": FIRST.value},
    )
    return _session_of(row)


def _unprocessable(message: str) -> AppError:
    return AppError(ErrorCode.VALIDATION_ERROR, 422, message)


def _check_riders(move: ChapterMove) -> None:
    """What rides on a move must belong to it, or the whole move is a 422 (nothing
    written): the requirement is asked by the chapter moved to, and every requirement
    passed is optional and asked by the chapter moved from. A `settings` requirement
    (how the receptionist speaks) belongs to no chapter."""
    catalog = salon_catalog()
    if move.requirement is not None and (
        chapters.chapter_of(move.requirement) != move.to_chapter
    ):
        raise _unprocessable("The requirement is not asked in that chapter.")
    for passed in move.passing:
        if (
            chapters.chapter_of(passed) != move.from_chapter
            or catalog.requirement(passed).tier == Tier.CRITICAL
        ):
            raise _unprocessable(
                "Only an optional question of the chapter can be passed."
            )


async def _locked(
    session: AsyncSession, business_id: uuid.UUID, chapter: Chapter
) -> Any:
    """The row, locked, if it is in `chapter`; else the refusal (`not_started` or
    `stale`)."""
    found = await session.execute(
        text(
            f"select {_COLUMNS} from public.onboarding_sessions "
            "where business_id = :business_id and chapter = :chapter for update"
        ),
        {"business_id": business_id, "chapter": chapter.value},
    )
    row = found.mappings().one_or_none()
    if row is None:
        started = await _read(session, business_id) is not None
        raise StateMoveRefused(
            MoveRefusal.STALE if started else MoveRefusal.NOT_STARTED
        )
    return row


# What the chapter still asks, read after the row is locked: the caller (the route)
# builds it from the coverage, which `sessions` may not import.
ToAsk = Callable[[OnboardingSession], Awaitable[frozenset[str]]]


async def move_chapter(
    session: AsyncSession,
    business_id: uuid.UUID,
    move: ChapterMove,
    to_ask: ToAsk | None = None,
) -> OnboardingSession:
    """Move the session from `move.from_chapter` to `move.to_chapter`, or refuse
    (`StateMoveRefused` 409, a `requirement` or `passing` outside the chapter 422;
    nothing written). `passing` rides only on a move forward ("ממשיכים"): on a move
    back or one that stays, a 422; and with `to_ask` it keeps only the ids the chapter
    still asks (one answered meanwhile is left out). The move changes the state too
    when the chapters are in different ones. One transaction: the chapter, the state,
    what was passed
    (`onboarding.passed` for each, new ones only) and the requirement opened (out of
    `skipped` and `passed`), then `onboarding.state_moved`. Owner and administrator."""
    await require_role(session, business_id, WRITERS)
    if not chapters.may_move(
        move.from_chapter,
        move.to_chapter,
        with_requirement=move.requirement is not None,
    ):
        raise StateMoveRefused(MoveRefusal.NOT_ALLOWED)
    _check_riders(move)
    before = await _locked(session, business_id, move.from_chapter)
    passing = list(dict.fromkeys(move.passing))
    if passing:
        path = chapters.sequence(before["has_sources"], with_later=True)
        if path.index(move.to_chapter) <= path.index(move.from_chapter):
            raise _unprocessable("Questions are passed only on a move forward.")
        if to_ask is not None:
            asked = await to_ask(_session_of(before))
            passing = [p for p in passing if p in asked]
    gone = {*passing, *([move.requirement] if move.requirement else [])}
    passed = [p for p in before["passed"] if p != move.requirement]
    added = [p for p in passing if p not in passed]
    moved = await session.execute(
        text(
            "update public.onboarding_sessions set chapter = :chapter, "
            "state = :state, skipped = :skipped, passed = :passed, "
            "updated_by = (select auth.uid()), updated_at = clock_timestamp() "
            f"where business_id = :business_id returning {_COLUMNS}"
        ),
        {
            "business_id": business_id,
            "chapter": move.to_chapter.value,
            "state": chapters.state_of(move.to_chapter).value,
            "skipped": [item for item in before["skipped"] if item not in gone],
            "passed": [*passed, *added],
        },
    )
    row = moved.mappings().one()
    payload: dict[str, str] = {
        "from": before["state"],
        "to": chapters.state_of(move.to_chapter).value,
        "chapter": move.to_chapter.value,
    }
    if move.requirement is not None:
        payload["requirement"] = move.requirement
    for requirement in added:
        await record(
            session,
            business_id=business_id,
            action=AuditAction.ONBOARDING_PASSED,
            target_type=AuditTarget.ONBOARDING_SESSION,
            target_id=business_id,
            payload={"requirement": requirement},
        )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.ONBOARDING_STATE_MOVED,
        target_type=AuditTarget.ONBOARDING_SESSION,
        target_id=business_id,
        payload=payload,
    )
    return _session_of(row)


async def say_sources(
    session: AsyncSession, business_id: uuid.UUID, has_sources: bool
) -> bool:
    """Keep what the owner said about having a website or business documents (decision
    5): then what a source usually answers is asked last. Writes
    `onboarding.sources_said` when it changes, and returns whether it did. Owner and
    administrator; the session must have started. Its one caller is `choose_sources`."""
    await require_role(session, business_id, WRITERS)
    changed = await session.execute(
        text(
            "update public.onboarding_sessions set has_sources = :has_sources, "
            "updated_by = (select auth.uid()), updated_at = clock_timestamp() "
            "where business_id = :business_id "
            "and has_sources is distinct from :has_sources returning business_id"
        ),
        {"business_id": business_id, "has_sources": has_sources},
    )
    if changed.one_or_none() is None:
        return False
    await record(
        session,
        business_id=business_id,
        action=AuditAction.ONBOARDING_SOURCES_SAID,
        target_type=AuditTarget.ONBOARDING_SESSION,
        target_id=business_id,
        payload={"has_sources": has_sources},
    )
    return True


async def choose_sources(
    session: AsyncSession, business_id: uuid.UUID, answer: SourcesAnswer
) -> OnboardingSession:
    """The sources step's action: keep the owner's answer (`say_sources`, which writes
    `onboarding.sources_said` when it changes) and move `sources -> discovery`, into
    the `business` chapter (`onboarding.state_moved`), in the caller's one transaction.
    Applies only while the state is `sources`: the row is locked and read in that
    state first, so of two at once the second finds `discovery` and is refused.
    Refused (`StateMoveRefused`, nothing written): `not_started`, or `stale` in any
    other state. Owner and administrator."""
    await require_role(session, business_id, WRITERS)
    locked = await session.execute(
        text(
            "select state from public.onboarding_sessions "
            "where business_id = :business_id and state = :from_state for update"
        ),
        {"business_id": business_id, "from_state": OnboardingState.SOURCES.value},
    )
    if locked.one_or_none() is None:
        started = await _read(session, business_id) is not None
        raise StateMoveRefused(
            MoveRefusal.STALE if started else MoveRefusal.NOT_STARTED
        )
    await say_sources(session, business_id, answer.has_sources)
    moved = await session.execute(
        text(
            "update public.onboarding_sessions set state = :to_state, "
            "chapter = :chapter, "
            "updated_by = (select auth.uid()), updated_at = clock_timestamp() "
            "where business_id = :business_id and state = :from_state "
            f"returning {_COLUMNS}"
        ),
        {
            "business_id": business_id,
            "from_state": OnboardingState.SOURCES.value,
            "to_state": OnboardingState.DISCOVERY.value,
            "chapter": Chapter.BUSINESS.value,
        },
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.ONBOARDING_STATE_MOVED,
        target_type=AuditTarget.ONBOARDING_SESSION,
        target_id=business_id,
        payload={
            "from": OnboardingState.SOURCES.value,
            "to": OnboardingState.DISCOVERY.value,
            "chapter": Chapter.BUSINESS.value,
        },
    )
    return _session_of(moved.mappings().one())


async def skip(
    session: AsyncSession,
    business_id: uuid.UUID,
    data: Skip,
    *,
    origin: Mapping[str, AuditValue] | None = None,
) -> OnboardingSession:
    """Put a requirement off ("לא עכשיו", decision 5): it is kept on the session, stays
    missing, and is asked last. Starts the setup if it had not started. Safe to repeat:
    a requirement already put off, or passed, writes nothing. Writes
    `onboarding.skipped` with the requirement's id, and `origin` when the caller says
    where it came from (a chat turn: `{"source": "interview_turn", "turn": n}`; the
    owner's click leaves it out). Owner and administrator."""
    await start_session(session, business_id)
    added = await session.execute(
        text(
            "update public.onboarding_sessions "
            "set skipped = array_append(skipped, :requirement), "
            "updated_by = (select auth.uid()), updated_at = clock_timestamp() "
            "where business_id = :business_id "
            "and not (:requirement = any(skipped)) "
            "and not (:requirement = any(passed)) "
            f"returning {_COLUMNS}"
        ),
        {"business_id": business_id, "requirement": data.requirement},
    )
    row = added.mappings().one_or_none()
    if row is None:
        return await _read(session, business_id) or NOT_STARTED
    await record(
        session,
        business_id=business_id,
        action=AuditAction.ONBOARDING_SKIPPED,
        target_type=AuditTarget.ONBOARDING_SESSION,
        target_id=business_id,
        payload={"requirement": data.requirement, **(origin or {})},
    )
    return _session_of(row)


async def pass_requirement(
    session: AsyncSession,
    business_id: uuid.UUID,
    data: Skip,
    *,
    origin: Mapping[str, AuditValue] | None = None,
) -> OnboardingSession:
    """Pass an optional question on purpose ("את המייל לא רוצה לתת", T234): it is kept
    in `passed`, stays missing and is never asked again. In ONE statement it is added to
    `passed` and taken out of `skipped`, so the two never overlap (a check in the
    database) and the owner's turn is never lost to a violation. A critical requirement,
    or one the setup never asks, is a 422 (nothing written): a critical one is put off
    with `skip` and stays on the publish warning. Safe to repeat: one already passed
    writes nothing. Writes `onboarding.passed` only when it changed (with `origin`, as
    `skip` does). Starts the setup if it had not started. Owner and administrator."""
    await start_session(session, business_id)
    if (
        salon_catalog().requirement(data.requirement).tier == Tier.CRITICAL
        or chapters.chapter_of(data.requirement) is None
    ):
        raise _unprocessable("Only an optional question of the setup can be passed.")
    added = await session.execute(
        text(
            "update public.onboarding_sessions "
            "set passed = array_append(passed, :requirement), "
            "skipped = array_remove(skipped, :requirement), "
            "updated_by = (select auth.uid()), updated_at = clock_timestamp() "
            "where business_id = :business_id "
            "and not (:requirement = any(passed)) "
            f"returning {_COLUMNS}"
        ),
        {"business_id": business_id, "requirement": data.requirement},
    )
    row = added.mappings().one_or_none()
    if row is None:
        return await _read(session, business_id) or NOT_STARTED
    await record(
        session,
        business_id=business_id,
        action=AuditAction.ONBOARDING_PASSED,
        target_type=AuditTarget.ONBOARDING_SESSION,
        target_id=business_id,
        payload={"requirement": data.requirement, **(origin or {})},
    )
    return _session_of(row)

"""The setup agent's session: one per business (T203, product plan 8.1).

Every function takes the user's session (`UserSessionDep`) and never opens or commits
one, so Row-Level Security applies. Owner and administrator start and move it; any
member reads it; a stranger gets `not_found` (decision 9).

STARTING IS IDEMPOTENT. The first start makes the row in `sources` (T223) and writes
`onboarding.started`; any later start, and two at once, return that same row and write
nothing.

A MOVE NAMES WHERE IT IS MADE FROM (`StateMove.from_state`), so it is a compare-and-set:
the UPDATE applies only while the state is still that one. Of two moves at once the
second waits for the first's row lock, then finds another state and is refused. Refused
moves write nothing. A move writes `onboarding.state_moved` with the two state codes.

THE SOURCES STEP'S ONE ACTION (`choose_sources`, T223) is the only writer of
`has_sources`: it sets the owner's answer and moves `sources -> discovery` in one
transaction, with the same compare-and-set as a move (it applies only from `sources`).
The interview's turn never writes it.
"""

import datetime
import uuid
from enum import StrEnum
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, StrictBool
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.brain.catalog import salon_catalog
from aibos_api.modules.brain.service import READERS, WRITERS
from aibos_api.modules.identity.businesses import require_role
from aibos_api.modules.onboarding.states import FIRST, OnboardingState, may_move


class OnboardingSession(BaseModel):
    """The session as the screen reads it. A business with no session is `created`,
    with no start time."""

    state: OnboardingState
    started_at: datetime.datetime | None
    # Whether the owner has a website or business documents; None until asked.
    has_sources: bool | None
    # The requirement ids the owner put off ("לא עכשיו"), in the order put off.
    skipped: list[str]


class StateMove(BaseModel):
    """`from_state` is the state the caller saw; the move applies only from there."""

    model_config = ConfigDict(extra="forbid")

    from_state: OnboardingState
    to_state: OnboardingState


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


class MoveRefusal(StrEnum):
    """Why a move was refused (the `type` of the refusal's one detail)."""

    NOT_STARTED = "not_started"  # there is no session to move
    STALE = "stale"  # the state is not `from_state` any more
    NOT_ALLOWED = "not_allowed"  # not one step forward or a step back


_MESSAGES = {
    MoveRefusal.NOT_STARTED: "The setup has not started.",
    MoveRefusal.STALE: "The setup is in another step now.",
    MoveRefusal.NOT_ALLOWED: "Only one step forward or a step back is allowed.",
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


_COLUMNS = "state, created_at as started_at, has_sources, skipped"
NOT_STARTED = OnboardingSession(
    state=OnboardingState.CREATED, started_at=None, has_sources=None, skipped=[]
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


async def move_state(
    session: AsyncSession, business_id: uuid.UUID, move: StateMove
) -> OnboardingSession:
    """Move the session from `move.from_state` to `move.to_state`, or refuse
    (`StateMoveRefused`, nothing written)."""
    await require_role(session, business_id, WRITERS)
    if not may_move(move.from_state, move.to_state):
        raise StateMoveRefused(MoveRefusal.NOT_ALLOWED)
    moved = await session.execute(
        text(
            "update public.onboarding_sessions set state = :to_state, "
            "updated_by = (select auth.uid()), updated_at = clock_timestamp() "
            "where business_id = :business_id and state = :from_state "
            f"returning {_COLUMNS}"
        ),
        {
            "business_id": business_id,
            "from_state": move.from_state.value,
            "to_state": move.to_state.value,
        },
    )
    row = moved.mappings().one_or_none()
    if row is None:
        started = await _read(session, business_id) is not None
        raise StateMoveRefused(
            MoveRefusal.STALE if started else MoveRefusal.NOT_STARTED
        )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.ONBOARDING_STATE_MOVED,
        target_type=AuditTarget.ONBOARDING_SESSION,
        target_id=business_id,
        payload={"from": move.from_state.value, "to": move.to_state.value},
    )
    return _session_of(row)


async def say_sources(
    session: AsyncSession, business_id: uuid.UUID, has_sources: bool
) -> bool:
    """Keep what the owner said about having a website or business documents (decision
    5): then what a source usually answers is asked last. Writes
    `onboarding.sources_said` when it changes, and returns whether it did. Owner and
    administrator; the session must have started. Its one caller is `choose_sources`
    (and the eval harness, which seeds a session the same way)."""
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
    `onboarding.sources_said` when it changes) and move `sources -> discovery`
    (`onboarding.state_moved`), in the caller's one transaction. Applies only while the
    state is `sources`: the row is locked and read in that state first, so of two at
    once the second finds `discovery` and is refused. Refused (`StateMoveRefused`,
    nothing written): `not_started`, or `stale` in any other state. Owner and
    administrator."""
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
            "updated_by = (select auth.uid()), updated_at = clock_timestamp() "
            "where business_id = :business_id and state = :from_state "
            f"returning {_COLUMNS}"
        ),
        {
            "business_id": business_id,
            "from_state": OnboardingState.SOURCES.value,
            "to_state": OnboardingState.DISCOVERY.value,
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
        },
    )
    return _session_of(moved.mappings().one())


async def skip(
    session: AsyncSession, business_id: uuid.UUID, data: Skip
) -> OnboardingSession:
    """Put a requirement off ("לא עכשיו", decision 5): it is kept on the session, stays
    missing, and is asked last. Starts the setup if it had not started. Safe to repeat:
    a requirement already put off writes nothing. Writes `onboarding.skipped` with the
    requirement's id. Owner and administrator."""
    await start_session(session, business_id)
    added = await session.execute(
        text(
            "update public.onboarding_sessions "
            "set skipped = array_append(skipped, :requirement), "
            "updated_by = (select auth.uid()), updated_at = clock_timestamp() "
            "where business_id = :business_id "
            "and not (:requirement = any(skipped)) "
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
        payload={"requirement": data.requirement},
    )
    return _session_of(row)

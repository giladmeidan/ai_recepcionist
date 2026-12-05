"""onboarding's HTTP edge (T203). Only `app.py` imports this. Thin: the rules, refusals
and audit events are in `sessions` and `status`.

Owner and administrator start the setup and move it; operator and viewer read; a
stranger gets 404 and a caller who is signed out 401 (decision 9)."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter

from aibos_api.core.errors import ErrorEnvelope
from aibos_api.core.openapi import BUSINESS_RESPONSES, ROLE_RESPONSES
from aibos_api.modules.identity.service import UserSessionDep
from aibos_api.modules.onboarding import sessions, status
from aibos_api.modules.onboarding.sessions import OnboardingSession, StateMove
from aibos_api.modules.onboarding.status import OnboardingStatus

router = APIRouter(prefix="/v1/businesses/{business_id}", tags=["onboarding"])

_WRITE: dict[int | str, dict[str, Any]] = {**BUSINESS_RESPONSES, **ROLE_RESPONSES}


@router.get("/onboarding/session", responses=BUSINESS_RESPONSES)
async def get_onboarding_session(
    business_id: UUID, session: UserSessionDep
) -> OnboardingSession:
    """The setup's session: its state (`created` before it starts), whether the owner
    has a website or a price list, and what they put off."""
    return await sessions.get_session(session, business_id)


@router.post("/onboarding/session", responses=_WRITE)
async def start_onboarding(
    business_id: UUID, session: UserSessionDep
) -> OnboardingSession:
    """Start the setup in `discovery`, or return the session that is already there.
    Safe to repeat."""
    return await sessions.start_session(session, business_id)


@router.post(
    "/onboarding/session/state",
    responses={
        **_WRITE,
        409: {
            "model": ErrorEnvelope,
            "description": (
                "state_move_refused, and nothing was written; the detail's type says "
                "why: not_started, stale (the state is not from_state any more) or "
                "not_allowed (only one step forward or a step back)."
            ),
        },
    },
)
async def move_onboarding_state(
    business_id: UUID, data: StateMove, session: UserSessionDep
) -> OnboardingSession:
    """Move the setup one step forward or any step back, from the state the caller
    saw."""
    return await sessions.move_state(session, business_id, data)


@router.get("/onboarding-status", responses=BUSINESS_RESPONSES)
async def get_onboarding_status(
    business_id: UUID, session: UserSessionDep
) -> OnboardingStatus:
    """How ready the Brain is: the percent, per group, and what is still missing (the
    critical ones apart, for the publish warning)."""
    return await status.read_status(session, business_id)

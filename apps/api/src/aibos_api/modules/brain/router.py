"""brain's HTTP edge: reading. Only `app.py` imports this.

The routes that change the Brain are in `proposals.router` (T201): only that module may
write the Brain.
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request

from aibos_api.core.openapi import BUSINESS_RESPONSES
from aibos_api.modules.brain import service
from aibos_api.modules.brain.models import BrainView
from aibos_api.modules.identity.service import UserSessionDep

router = APIRouter(prefix="/v1/businesses/{business_id}/brain", tags=["brain"])


@router.get("", responses=BUSINESS_RESPONSES)
async def get_brain(
    business_id: UUID, session: UserSessionDep, request: Request
) -> BrainView:
    """Everything the business has told us. A null is "not known". `calendar` says
    which calendar is behind booking: `google` (connected), `needs_reconnect`, `demo`,
    `diary` (our own) or `none`."""
    brain = await service.read_brain(session, business_id)
    # What `app.py` wired (the business's Google connection, read in the caller's own
    # session, else the demo calendar's provider): brain imports no calendar type.
    calendars = getattr(request.app.state, "calendars", None)
    provider: Any = (
        "none"
        if calendars is None
        else await calendars.provider_of(session, business_id)
    )
    return BrainView(**dict(brain), calendar=provider)

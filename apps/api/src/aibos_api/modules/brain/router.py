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
    which calendar is behind booking: its provider (`demo`; `google` from T303) or
    `none`."""
    brain = await service.read_brain(session, business_id)
    # What `app.py` wired from the settings, by the port's own capability metadata
    # (IN-2): brain imports no calendar type. The calendar is this business's own.
    calendars = getattr(request.app.state, "calendars", None)
    calendar = None if calendars is None else calendars.calendar_for(business_id)
    provider: Any = "none" if calendar is None else calendar.capabilities.provider
    return BrainView(**dict(brain), calendar=provider)

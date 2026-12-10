"""brain's HTTP edge: reading. Only `app.py` imports this.

The routes that change the Brain are in `proposals.router` (T201): only that module may
write the Brain.
"""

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
    whether a calendar is behind booking (`demo`) or not (`none`)."""
    brain = await service.read_brain(session, business_id)
    # Read from what `app.py` wired from the settings; brain imports no calendar type.
    has_calendar = getattr(request.app.state, "calendar", None) is not None
    return BrainView(**dict(brain), calendar="demo" if has_calendar else "none")

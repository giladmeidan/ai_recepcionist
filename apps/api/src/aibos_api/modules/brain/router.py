"""brain's HTTP edge: reading. Only `app.py` imports this.

The routes that change the Brain are in `proposals.router` (T201): only that module may
write the Brain.
"""

from uuid import UUID

from fastapi import APIRouter

from aibos_api.core.openapi import BUSINESS_RESPONSES
from aibos_api.modules.brain import service
from aibos_api.modules.brain.models import Brain
from aibos_api.modules.identity.service import UserSessionDep

router = APIRouter(prefix="/v1/businesses/{business_id}/brain", tags=["brain"])


@router.get("", responses=BUSINESS_RESPONSES)
async def get_brain(business_id: UUID, session: UserSessionDep) -> Brain:
    """Everything the business has told us. A null is "not known"."""
    return await service.read_brain(session, business_id)

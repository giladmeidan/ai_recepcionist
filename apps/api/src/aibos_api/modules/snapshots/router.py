"""snapshots' HTTP edge. Only `app.py` imports this."""

from uuid import UUID

from fastapi import APIRouter

from aibos_api.core.errors import ErrorEnvelope
from aibos_api.core.openapi import BUSINESS_RESPONSES, ROLE_RESPONSES
from aibos_api.modules.identity.service import UserSessionDep
from aibos_api.modules.snapshots import service
from aibos_api.modules.snapshots.service import LiveSnapshot, PublishResult

router = APIRouter(prefix="/v1/businesses/{business_id}/snapshots", tags=["snapshots"])


@router.get("/live", responses=BUSINESS_RESPONSES)
async def get_live_snapshot(business_id: UUID, session: UserSessionDep) -> LiveSnapshot:
    """The version the receptionist answers from, or null before the first publish."""
    return await service.get_live_summary(session, business_id)


@router.post(
    "",
    responses={
        **BUSINESS_RESPONSES,
        **ROLE_RESPONSES,
        409: {
            "model": ErrorEnvelope,
            "description": "publish_refused: one detail per reason, its type the code.",
        },
    },
)
async def publish_snapshot(business_id: UUID, session: UserSessionDep) -> PublishResult:
    """Publish the Brain. `created` is false when nothing changed since the live
    version."""
    return await service.publish(session, business_id)

"""identity's HTTP edge. Only `app.py` imports this."""

from fastapi import APIRouter
from sqlalchemy import text

from aibos_api.core.openapi import AUTH_RESPONSES
from aibos_api.modules.identity.schemas import MeResponse
from aibos_api.modules.identity.service import UserSessionDep

router = APIRouter(prefix="/v1", tags=["identity"])


@router.get("/me", responses=AUTH_RESPONSES)
async def get_me(session: UserSessionDep) -> MeResponse:
    """The caller, as the database sees them inside the user's transaction."""
    row = (
        await session.execute(text("select auth.uid(), auth.jwt() ->> 'email'"))
    ).one()
    return MeResponse(id=row[0], email=row[1])

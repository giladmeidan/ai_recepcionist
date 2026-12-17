"""identity's HTTP edge. Only `app.py` imports this."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text

from aibos_api.core.errors import ErrorEnvelope
from aibos_api.core.openapi import AUTH_RESPONSES
from aibos_api.modules.identity import businesses
from aibos_api.modules.identity.businesses import BusinessView, CreateBusinessRequest
from aibos_api.modules.identity.schemas import BusinessList, MeResponse
from aibos_api.modules.identity.service import (
    UserContext,
    UserSessionDep,
    get_current_user,
)

router = APIRouter(prefix="/v1", tags=["identity"])

_VALIDATION: dict[int | str, dict[str, Any]] = {
    422: {"model": ErrorEnvelope, "description": "The input is not valid."}
}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {
        "model": ErrorEnvelope,
        "description": "No such business, or it is not the caller's (the same answer).",
    }
}


@router.get("/me", responses=AUTH_RESPONSES)
async def get_me(session: UserSessionDep) -> MeResponse:
    """The caller, as the database sees them inside the user's transaction."""
    row = (
        await session.execute(text("select auth.uid(), auth.jwt() ->> 'email'"))
    ).one()
    return MeResponse(id=row[0], email=row[1])


@router.post(
    "/businesses",
    status_code=201,
    responses={
        **AUTH_RESPONSES,
        **_VALIDATION,
        409: {
            "model": ErrorEnvelope,
            "description": (
                "business_limit_reached: the account has created the most businesses "
                "it may (MAX_BUSINESSES_PER_ACCOUNT, 10). Nothing was written."
            ),
        },
    },
)
async def create_business(
    data: CreateBusinessRequest,
    request: Request,
    user: Annotated[UserContext, Depends(get_current_user)],
    session: UserSessionDep,
) -> BusinessView:
    """Create a business workspace; the caller becomes its `owner`."""
    await businesses.require_room_for_one_more(
        session, user, request.app.state.settings.max_businesses_per_account
    )
    return await businesses.create_business(session, user, data)


@router.get("/businesses", responses=AUTH_RESPONSES)
async def list_businesses(session: UserSessionDep) -> BusinessList:
    """The businesses the caller belongs to."""
    return BusinessList(businesses=await businesses.list_businesses(session))


@router.get(
    "/businesses/{business_id}",
    responses={**AUTH_RESPONSES, **_NOT_FOUND, **_VALIDATION},
)
async def get_business(business_id: UUID, session: UserSessionDep) -> BusinessView:
    """One business the caller belongs to."""
    return await businesses.get_business(session, business_id)

"""The waiting list's HTTP edge (T394, ADR-046). Only `app.py` imports this. Thin: the
rules are in `waitlist.py`.

Any member reads; owner, administrator and operator add, mark a phone call and remove;
owner and administrator turn the list on and off. Off, on Google or while the diary is
paused, a read is empty and a write is a 409."""

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Request

from aibos_api.core.errors import ErrorEnvelope
from aibos_api.core.openapi import (
    BUSINESS_RESPONSES,
    RATE_LIMIT_RESPONSES,
    ROLE_RESPONSES,
)
from aibos_api.core.settings import Settings
from aibos_api.modules.diary import waitlist
from aibos_api.modules.diary.models import DiarySettings
from aibos_api.modules.diary.waitlist_gate import LOOK_RESPONSES, OneWaitlistLook
from aibos_api.modules.diary.waitlist_models import (
    WaitlistAdded,
    WaitlistCallRequest,
    WaitlistCount,
    WaitlistRequest,
    WaitlistRow,
    WaitlistSwitchRequest,
    WaitlistView,
)
from aibos_api.modules.identity.limits import diary_write_limit
from aibos_api.modules.identity.service import UserSessionDep

router = APIRouter(prefix="/v1/businesses/{business_id}/diary/waitlist", tags=["diary"])
_LIMITED = [Depends(diary_write_limit)]


def _write(also: str) -> dict[int | str, dict[str, Any]]:
    return {
        **BUSINESS_RESPONSES,
        **ROLE_RESPONSES,
        **RATE_LIMIT_RESPONSES,
        409: {
            "model": ErrorEnvelope,
            "description": f"diary_off, diary_paused{also}. Nothing was written.",
        },
    }


def _now(request: Request) -> datetime:
    now: datetime = request.app.state.clock()
    return now


@router.get("", responses=LOOK_RESPONSES)
async def list_diary_waitlist(
    business_id: uuid.UUID,
    request: Request,
    place: OneWaitlistLook,  # before the session: it waits without a connection
    session: UserSessionDep,
) -> WaitlistView:
    """Who waits, compared with the free times as they are now. Any member."""
    return await waitlist.read_waitlist(session, business_id, _now(request))


@router.get("/count", responses=LOOK_RESPONSES)
async def count_diary_waitlist(
    business_id: uuid.UUID,
    request: Request,
    place: OneWaitlistLook,
    session: UserSessionDep,
) -> WaitlistCount:
    """How many wait, and how many of them fit a free time nobody phoned them about.
    Any member."""
    return await waitlist.count_waitlist(session, business_id, _now(request))


@router.post(
    "",
    dependencies=_LIMITED,
    status_code=201,
    responses=_write(", waitlist_off or entry_limit_reached"),
)
async def add_to_diary_waitlist(
    business_id: uuid.UUID,
    body: WaitlistRequest,
    request: Request,
    session: UserSessionDep,
) -> WaitlistAdded:
    """Add a customer. The same number and treatment again replaces the first request.
    A 422 says in `type` what is wrong: `past`, `too_far`, `nobody_works` (on the
    days), `unknown`, `no_length`, `staff_inactive` or `service_not_offered`."""
    settings: Settings = request.app.state.settings
    return await waitlist.add_request(
        session, business_id, body, _now(request), settings=settings
    )


@router.put("/switch", dependencies=_LIMITED, responses=_write(""))
async def switch_diary_waitlist(
    business_id: uuid.UUID, body: WaitlistSwitchRequest, session: UserSessionDep
) -> DiarySettings:
    """Turn the list on or off; the open requests stay. Owner or administrator only."""
    return await waitlist.switch_waitlist(session, business_id, body.on)


@router.post(
    "/{waitlist_id}/called",
    dependencies=_LIMITED,
    responses=_write(" or waitlist_off"),
)
async def mark_diary_waitlist_called(
    business_id: uuid.UUID,
    waitlist_id: uuid.UUID,
    body: WaitlistCallRequest,
    request: Request,
    session: UserSessionDep,
) -> WaitlistRow:
    """Mark the free stretch of the shown time as phoned about, or take it back. Never
    refused because the time has gone."""
    return await waitlist.mark_called(
        session, business_id, waitlist_id, body, _now(request)
    )


@router.delete(
    "/{waitlist_id}",
    dependencies=_LIMITED,
    status_code=204,
    responses=_write(" or waitlist_off"),
)
async def remove_from_diary_waitlist(
    business_id: uuid.UUID, waitlist_id: uuid.UUID, session: UserSessionDep
) -> None:
    """Take a customer off the list. The request is deleted."""
    await waitlist.remove_request(session, business_id, waitlist_id)

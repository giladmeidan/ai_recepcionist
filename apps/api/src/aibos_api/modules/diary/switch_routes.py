"""The HTTP edge of a switch between Google and our own diary (T354, ADR-046). Only
`app.py` imports this. Thin: the rules are in `switch.py` (to our diary) and
`switch_back.py` (back to Google).

Owner and administrator only, the reads too: they name customers. Every route may ask
Google many times, so each is counted with the diary's other writes.

NO TRANSACTION IS OPEN DURING A GOOGLE CALL (ADR-030 decision 6): the work runs in a
dependency BEFORE `UserSessionDep` opens, through `UserScopeDep`, as in
`integrations/router.py`. The route's own session is the rule of every user route and
writes nothing.

A refusal is a 409 `diary_switch_refused` whose details all have the `SwitchReason` as
`type`, and where it is about certain rows, one detail for each, by its id alone:
`["body", "appointments", <id>]` for one of the list, `["diary", "appointments", <id>]`
for one that is in our diary and not in the list. "Something changed" and "not all of it
is there" are answers, told apart by `outcome`, not errors."""

import logging
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from aibos_api.core.db import is_database_unavailable
from aibos_api.core.errors import AppError, ErrorCode, ErrorDetail, ErrorEnvelope
from aibos_api.core.openapi import (
    BUSINESS_RESPONSES,
    RATE_LIMIT_RESPONSES,
    ROLE_RESPONSES,
)
from aibos_api.core.settings import Settings
from aibos_api.modules.diary import switch, switch_back
from aibos_api.modules.diary.models import DiarySettings
from aibos_api.modules.diary.switch import SwitchReason, SwitchRefused
from aibos_api.modules.diary.switch_models import (
    BackAnswer,
    BackCopyRequest,
    BackFinishRequest,
    BackIncomplete,
    BackLeaveRequest,
    BackStay,
    BackStep,
    BackView,
    SwitchAnswer,
    SwitchChanged,
    SwitchDone,
    SwitchList,
    SwitchPress,
)
from aibos_api.modules.identity.limits import diary_write_limit
from aibos_api.modules.identity.service import UserScopeDep, UserSessionDep
from aibos_api.modules.integrations.connections import GoogleCalendars
from aibos_api.modules.integrations.own_bookings import OwnBookings

_log = logging.getLogger("aibos_api.modules.diary")

router = APIRouter(
    prefix="/v1/businesses/{business_id}/diary/switch",
    tags=["diary"],
    dependencies=[Depends(diary_write_limit)],
)


def _responses(refusals: str) -> dict[int | str, dict[str, Any]]:
    return {
        **BUSINESS_RESPONSES,
        **ROLE_RESPONSES,
        **RATE_LIMIT_RESPONSES,
        409: {
            "model": ErrorEnvelope,
            "description": (
                f"diary_switch_refused, `type` is the reason: {refusals}. Nothing was "
                "written."
            ),
        },
    }


_READY = (
    "already_ours, no_team, google_unreadable, too_many_events, booking_in_progress"
)
_ELSE = (
    ". Or diary_mode_refused (`own` is for the local setup only), or "
    "diary_draft_unchecked (one detail per item to check)"
)


def _now(request: Request) -> datetime:
    now: datetime = request.app.state.clock()
    return now


def _google(request: Request) -> GoogleCalendars:
    google: GoogleCalendars = request.app.state.google
    return google


def _bookings(request: Request) -> OwnBookings:
    bookings: OwnBookings = request.app.state.own_bookings
    return bookings


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _refusal(error: SwitchRefused) -> AppError:
    reason = error.reason
    if reason is SwitchReason.NOT_ALLOWED:
        return AppError(
            ErrorCode.DIARY_MODE_REFUSED,
            409,
            "Our diary cannot be switched on here yet.",
        )
    rows = [("body", one) for one in error.bookings]
    rows += [("diary", one) for one in error.appointments]
    places: list[list[str | int]] = [
        [where, "appointments", str(one)] for where, one in rows
    ]
    message = "The switch was refused."
    return AppError(
        ErrorCode.DIARY_SWITCH_REFUSED,
        409,
        message,
        details=[
            ErrorDetail(loc=loc, msg=message, type=reason.value)
            for loc in places or [["body"]]
        ],
    )


@contextmanager
def _edge() -> Iterator[None]:
    """A refusal as its code, and a database that cannot be used as the user routes
    answer it (503 `database_unavailable`)."""
    try:
        yield
    except SwitchRefused as error:
        raise _refusal(error) from None
    except Exception as error:
        if not is_database_unavailable(error):
            raise
        _log.warning(
            "database unavailable", extra={"fields": {"error": type(error).__name__}}
        )
        raise AppError(
            ErrorCode.DATABASE_UNAVAILABLE, 503, "The database is unavailable."
        ) from None


# --- to our diary ---


async def read_list(
    business_id: uuid.UUID, request: Request, scope: UserScopeDep
) -> SwitchList:
    with _edge():
        return await switch.switch_list(
            scope,
            business_id,
            _now(request),
            google=_google(request),
            bookings=_bookings(request),
            settings=_settings(request),
        )


@router.get("", responses=_responses(f"{_READY}{_ELSE}"))
async def get_diary_switch(
    seen: Annotated[SwitchList, Depends(read_list, scope="function")],
    _session: UserSessionDep,
) -> SwitchList:
    """What is ahead in Google, for the owner to decide on. Google is read now, which
    can take a while. Nothing is written. Owner or administrator only."""
    return seen


async def press_switch(
    business_id: uuid.UUID, body: SwitchPress, request: Request, scope: UserScopeDep
) -> SwitchDone | SwitchChanged:
    with _edge():
        done = await switch.switch_to_own(
            scope,
            business_id,
            body,
            _now(request),
            google=_google(request),
            bookings=_bookings(request),
            settings=_settings(request),
        )
    if isinstance(done, SwitchList):
        return SwitchChanged(seen=done)
    return SwitchDone(settings=done)


@router.post(
    "",
    responses=_responses(
        f"{_READY}, unknown_choice, person_missing, person_not_active, "
        f"event_too_long, same_hour{_ELSE}"
    ),
)
async def switch_to_own_diary(
    answer: Annotated[
        SwitchDone | SwitchChanged, Depends(press_switch, scope="function")
    ],
    _session: UserSessionDep,
) -> SwitchAnswer:
    """Move to our diary as the owner decided: appointments, blocks and mode together,
    or nothing. `outcome` is `switched`, or `changed` with the new list when anything is
    different from what was pressed on. Again after it moved: `switched`. Owner or
    administrator only."""
    return answer


# --- back to Google ---


async def read_back(
    business_id: uuid.UUID, request: Request, scope: UserScopeDep
) -> BackView:
    with _edge():
        return await switch_back.back_view(
            scope,
            business_id,
            _now(request),
            google=_google(request),
            bookings=_bookings(request),
            settings=_settings(request),
        )


@router.get("/back", responses=_responses("already_google"))
async def get_diary_switch_back(
    view: Annotated[BackView, Depends(read_back, scope="function")],
    _session: UserSessionDep,
) -> BackView:
    """What going back to Google will do, or how far it is (`paused_at`). Google that
    cannot be read is said in `google`. Nothing is written. Owner or administrator
    only."""
    return view


async def press_start(
    business_id: uuid.UUID, request: Request, scope: UserScopeDep
) -> BackView:
    with _edge():
        return await switch_back.start_back(
            scope,
            business_id,
            _now(request),
            google=_google(request),
            bookings=_bookings(request),
            settings=_settings(request),
        )


@router.post(
    "/back/start",
    responses=_responses("already_google, no_google, google_unreadable"),
)
async def start_diary_switch_back(
    view: Annotated[BackView, Depends(press_start, scope="function")],
    _session: UserSessionDep,
) -> BackView:
    """Pause the diary, so that what is copied stands still. Again: where it stands.
    Owner or administrator only."""
    return view


async def press_copy(
    business_id: uuid.UUID, body: BackCopyRequest, request: Request, scope: UserScopeDep
) -> BackStep:
    with _edge():
        return await switch_back.copy_next(
            scope,
            business_id,
            _now(request),
            google=_google(request),
            bookings=_bookings(request),
            settings=_settings(request),
            after=body.after,
            choices=body.choices,
        )


@router.post(
    "/back/copy",
    responses=_responses("already_google, not_paused, no_google, google_unreadable"),
)
async def copy_diary_to_google(
    step: Annotated[BackStep, Depends(press_copy, scope="function")],
    _session: UserSessionDep,
) -> BackStep:
    """Copy the next few appointments, which can take a while. Call it with the `after`
    it answered until that is null. Safe to call again. Owner or administrator only."""
    return step


async def press_finish(
    business_id: uuid.UUID,
    body: BackFinishRequest,
    request: Request,
    scope: UserScopeDep,
) -> SwitchDone | BackIncomplete:
    with _edge():
        done = await switch_back.switch_to_google(
            scope,
            business_id,
            _now(request),
            google=_google(request),
            bookings=_bookings(request),
            settings=_settings(request),
            choices=body.choices,
            removals=body.removals,
        )
    if isinstance(done, BackView):
        return BackIncomplete(view=done)
    return SwitchDone(settings=done)


@router.post(
    "/back/finish",
    responses=_responses("not_paused, no_google, google_unreadable"),
)
async def finish_diary_switch_back(
    answer: Annotated[
        SwitchDone | BackIncomplete, Depends(press_finish, scope="function")
    ],
    _session: UserSessionDep,
) -> BackAnswer:
    """Book in Google from now on. Google is read first: `outcome` is `switched`, or
    `incomplete` with what is still missing there, or would be removed there and is not
    in `removals`, and then the pause goes on. Again after it changed: `switched`. Owner
    or administrator only."""
    return answer


async def press_stay(
    business_id: uuid.UUID, request: Request, scope: UserScopeDep
) -> BackStay:
    with _edge():
        return await switch_back.stay_here(
            scope, business_id, google=_google(request), settings=_settings(request)
        )


@router.post("/back/stay", responses=_responses("already_google"))
async def stay_on_own_diary(
    stayed: Annotated[BackStay, Depends(press_stay, scope="function")],
    _session: UserSessionDep,
) -> BackStay:
    """End the pause at once, and then take this attempt's copies out of Google; what is
    not gone is named, and the same call tries it again. Owner or administrator only."""
    return stayed


async def press_leave(
    business_id: uuid.UUID,
    body: BackLeaveRequest,
    scope: UserScopeDep,
) -> DiarySettings:
    with _edge():
        return await switch_back.leave_without_google(
            scope, business_id, confirmed=body.confirmed
        )


@router.post("/back/leave", responses=_responses("not_confirmed, google_connected"))
async def leave_own_diary(
    settings: Annotated[DiarySettings, Depends(press_leave, scope="function")],
    _session: UserSessionDep,
) -> DiarySettings:
    """Back to Google with nothing copied, on the owner's own confirmation. Refused
    while a working connection is there (`can_leave`). Owner or administrator only."""
    return settings

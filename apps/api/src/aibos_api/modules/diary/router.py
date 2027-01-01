"""diary's HTTP edge (T347, T350, ADR-046). Only `app.py` imports this.

Any member reads. Owner, administrator and operator change appointments; owner and
administrator change the rules, the mode, staff and time off. Appointments are written
only while the business's mode is `own`. Times are instants with an offset; days are the
business's local dates.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from aibos_api.core.errors import ErrorEnvelope
from aibos_api.core.openapi import (
    AUTH_RESPONSES,
    BUSINESS_RESPONSES,
    RATE_LIMIT_RESPONSES,
    ROLE_RESPONSES,
)
from aibos_api.core.settings import Settings
from aibos_api.modules.diary import appointments, draft, gift_desk, staff
from aibos_api.modules.diary.draft_models import (
    DraftConfirmed,
    DraftPersonRequest,
    DraftRequest,
    DraftStatus,
    DraftView,
    ItemAnswer,
)
from aibos_api.modules.diary.models import (
    AppointmentList,
    AppointmentRequest,
    AppointmentView,
    Day,
    DiarySettings,
    FreeTimes,
    GiftPressRequest,
    GiftRuleRequest,
    GiftRuleView,
    GiftSuggestionAnswer,
    GiftSuggestRequest,
    GiftTermsView,
    GiftWindow,
    Instant,
    ModeRequest,
    MoveRequest,
    NoShowRequest,
    Rules,
    StaffList,
    StaffRequest,
    StaffView,
    TimeOffAdded,
    TimeOffList,
    TimeOffRequest,
)
from aibos_api.modules.diary.store import invalid
from aibos_api.modules.diary.templates import TemplateList, load_templates
from aibos_api.modules.identity.limits import diary_write_limit
from aibos_api.modules.identity.service import UserScopeDep, UserSessionDep

router = APIRouter(prefix="/v1/businesses/{business_id}/diary", tags=["diary"])
# What names no business: fixed data for any signed-in user.
shared_router = APIRouter(prefix="/v1/diary", tags=["diary"])

_WRITE: dict[int | str, dict[str, Any]] = {
    **BUSINESS_RESPONSES,
    **ROLE_RESPONSES,
    **RATE_LIMIT_RESPONSES,
}
_LIMITED = [Depends(diary_write_limit)]
_APPOINTMENT: dict[int | str, dict[str, Any]] = {
    **_WRITE,
    409: {
        "model": ErrorEnvelope,
        "description": (
            "diary_off, time_taken (another appointment holds it), time_not_free (one "
            "detail per broken rule, `type` is the rule) or appointment_state (`type` "
            "is the state, or `key_used`: the key made another booking). Nothing was "
            "written."
        ),
    },
}
From = Annotated[Instant, Query(alias="from")]
To = Annotated[Instant, Query(alias="to")]


def _now(request: Request) -> datetime:
    now: datetime = request.app.state.clock()
    return now


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _range(request: Request, start: datetime, end: datetime) -> None:
    most = _settings(request).diary_range_days
    if not start < end or (end - start).days > most:
        raise invalid("to", "range", f"must be 1 to {most} days after from")


@shared_router.get("/templates", responses=AUTH_RESPONSES)
async def list_booking_templates(session: UserSessionDep) -> TemplateList:
    """The ready booking templates and the default rules (T350). It reads nothing of a
    business."""
    return TemplateList(templates=load_templates().templates, defaults=Rules())


@router.get("/settings", responses=BUSINESS_RESPONSES)
async def get_diary_settings(
    business_id: uuid.UUID, session: UserSessionDep
) -> DiarySettings:
    """The mode (`google` until it is changed) and the booking rules. Any member."""
    return await staff.get_settings(session, business_id)


@router.put("/settings", dependencies=_LIMITED, responses=_WRITE)
async def save_diary_rules(
    business_id: uuid.UUID, body: Rules, session: UserSessionDep
) -> DiarySettings:
    """Replace the booking rules; the mode stays. Owner or administrator only."""
    return await staff.save_rules(session, business_id, body)


@router.put(
    "/mode",
    dependencies=_LIMITED,
    responses={
        **_WRITE,
        409: {
            "model": ErrorEnvelope,
            "description": (
                "diary_mode_refused: `own` is for the local setup only. "
                "diary_draft_unchecked: the draft has items to check, one detail "
                "each."
            ),
        },
    },
)
async def set_diary_mode(
    business_id: uuid.UUID, body: ModeRequest, request: Request, session: UserSessionDep
) -> DiarySettings:
    """Book through Google or in our diary. No appointment is moved, copied or
    cancelled. Owner or administrator only."""
    return await staff.set_mode(
        session, business_id, body.mode, settings=_settings(request)
    )


@router.get("/staff", responses=BUSINESS_RESPONSES)
async def list_diary_staff(
    business_id: uuid.UUID, request: Request, session: UserSessionDep
) -> StaffList:
    """Everyone, active first, with treatments, weekly hours and the count of booked
    appointments that have not ended. Any member."""
    return StaffList(staff=await staff.read_staff(session, business_id, _now(request)))


@router.post(
    "/staff",
    dependencies=_LIMITED,
    status_code=201,
    responses={
        **_WRITE,
        409: {"model": ErrorEnvelope, "description": "entry_limit_reached."},
    },
)
async def create_diary_staff(
    business_id: uuid.UUID,
    body: StaffRequest,
    request: Request,
    session: UserSessionDep,
) -> StaffView:
    """Add a person with their treatments and hours. Owner or administrator only."""
    return await staff.save_staff(
        session,
        business_id,
        None,
        body,
        _now(request),
        limit=_settings(request).diary_staff_limit,
    )


@router.put("/staff/{staff_id}", dependencies=_LIMITED, responses=_WRITE)
async def save_diary_staff(
    business_id: uuid.UUID,
    staff_id: uuid.UUID,
    body: StaffRequest,
    request: Request,
    session: UserSessionDep,
) -> StaffView:
    """Replace a person, their treatments and their hours. Booked appointments stay,
    also when the person becomes inactive. Owner or administrator only."""
    return await staff.save_staff(
        session,
        business_id,
        staff_id,
        body,
        _now(request),
        limit=_settings(request).diary_staff_limit,
    )


@router.get("/time-off", responses=BUSINESS_RESPONSES)
async def list_diary_time_off(
    business_id: uuid.UUID,
    start: From,
    end: To,
    request: Request,
    session: UserSessionDep,
) -> TimeOffList:
    """The time off that overlaps the range (at most 62 days). Any member."""
    _range(request, start, end)
    return TimeOffList(
        time_off=await staff.read_time_off(session, business_id, start, end)
    )


@router.post(
    "/time-off",
    dependencies=_LIMITED,
    status_code=201,
    responses={
        **_WRITE,
        409: {"model": ErrorEnvelope, "description": "entry_limit_reached."},
    },
)
async def add_diary_time_off(
    business_id: uuid.UUID,
    body: TimeOffRequest,
    request: Request,
    session: UserSessionDep,
) -> TimeOffAdded:
    """Block time for one person or, with no `staff_id`, for everyone. Answers with the
    booked appointments inside it, which stay as they are. The same person and times
    again: the first one. Owner or administrator only."""
    return await staff.add_time_off(
        session,
        business_id,
        body,
        _now(request),
        limit=_settings(request).diary_time_off_limit,
    )


@router.delete(
    "/time-off/{time_off_id}", dependencies=_LIMITED, status_code=204, responses=_WRITE
)
async def remove_diary_time_off(
    business_id: uuid.UUID, time_off_id: uuid.UUID, session: UserSessionDep
) -> None:
    """Give the time back. Owner or administrator only."""
    await staff.remove_time_off(session, business_id, time_off_id)


@router.get("/free-times", responses=BUSINESS_RESPONSES)
async def list_diary_free_times(
    business_id: uuid.UUID,
    service_id: uuid.UUID,
    first_day: Day,
    last_day: Day,
    request: Request,
    session: UserSessionDep,
    staff_id: uuid.UUID | None = None,
    for_customer: Annotated[
        bool,
        Query(
            description=(
                "True: the shortest notice and the last bookable day hold, as for a "
                "customer. False: for the desk, only the past is left out."
            )
        ),
    ] = True,
    moving: Annotated[
        uuid.UUID | None,
        Query(
            description=(
                "The appointment being moved: its own time counts as free, and the "
                "times are for its own length."
            )
        ),
    ] = None,
) -> FreeTimes:
    """The free starts of every active person who does the treatment, for at most 14
    local days. Empty for a treatment with no length, unless an appointment is being
    moved. Any member."""
    most = _settings(request).diary_free_days
    if not 0 <= (last_day - first_day).days < most:
        raise invalid("last_day", "range", f"must be 1 to {most} days")
    return await appointments.free_times(
        session,
        business_id,
        service_id,
        first_day,
        last_day,
        _now(request),
        staff_id=staff_id,
        for_customer=for_customer,
        moving=moving,
    )


@router.get("/appointments", responses=BUSINESS_RESPONSES)
async def list_diary_appointments(
    business_id: uuid.UUID,
    start: From,
    end: To,
    request: Request,
    session: UserSessionDep,
    staff_id: uuid.UUID | None = None,
) -> AppointmentList:
    """Every appointment that overlaps the range (at most 62 days), cancelled ones and
    no-shows too, and the gift's marks beside them. Any member."""
    _range(request, start, end)
    listed = await appointments.list_appointments(
        session, business_id, start, end, staff_id=staff_id
    )
    return AppointmentList(
        appointments=listed,
        gift=await gift_desk.day_marks(session, business_id, listed, _now(request)),
    )


@router.post(
    "/appointments",
    dependencies=_LIMITED,
    status_code=201,
    responses={
        **_APPOINTMENT,
        200: {
            "model": AppointmentView,
            "description": "The same `request_key` again: the appointment it made.",
        },
    },
)
async def add_diary_appointment(
    business_id: uuid.UUID,
    body: AppointmentRequest,
    request: Request,
    response: Response,
    session: UserSessionDep,
) -> AppointmentView:
    """Book a customer by hand. The customer is not told. Owner, administrator or
    operator."""
    made, new = await appointments.add_appointment(
        session, business_id, body, _now(request), settings=_settings(request)
    )
    if not new:
        response.status_code = 200
    return made


@router.get("/appointments/{appointment_id}", responses=BUSINESS_RESPONSES)
async def get_diary_appointment(
    business_id: uuid.UUID, appointment_id: uuid.UUID, session: UserSessionDep
) -> AppointmentView:
    """One appointment. Any member."""
    return await appointments.get_appointment(session, business_id, appointment_id)


@router.post(
    "/appointments/{appointment_id}/move", dependencies=_LIMITED, responses=_APPOINTMENT
)
async def move_diary_appointment(
    business_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: MoveRequest,
    request: Request,
    session: UserSessionDep,
) -> AppointmentView:
    """Another time or person, in one step: a refused move changes nothing. The customer
    is not told. Owner, administrator or operator."""
    return await appointments.move_appointment(
        session,
        business_id,
        appointment_id,
        body,
        _now(request),
        settings=_settings(request),
    )


@router.post(
    "/appointments/{appointment_id}/cancel",
    dependencies=_LIMITED,
    responses=_APPOINTMENT,
)
async def cancel_diary_appointment(
    business_id: uuid.UUID, appointment_id: uuid.UUID, session: UserSessionDep
) -> AppointmentView:
    """Cancel it and free the time; it stays in the list. Again: the same answer. The
    customer is not told. Owner, administrator or operator."""
    return await appointments.cancel_appointment(session, business_id, appointment_id)


@router.post(
    "/appointments/{appointment_id}/no-show",
    dependencies=_LIMITED,
    responses=_APPOINTMENT,
)
async def mark_diary_no_show(
    business_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: NoShowRequest,
    request: Request,
    session: UserSessionDep,
) -> AppointmentView:
    """Mark that the customer did not come, once the time has started, or take the mark
    back. Owner, administrator or operator."""
    return await appointments.mark_no_show(
        session, business_id, appointment_id, body.no_show, _now(request)
    )


# T373: a small gift for a regular customer.

_GIFT_OWN: dict[int | str, dict[str, Any]] = {
    409: {"model": ErrorEnvelope, "description": "diary_off."}
}


@router.post(
    "/appointments/{appointment_id}/gift",
    dependencies=_LIMITED,
    responses={
        **_WRITE,
        409: {
            "model": ErrorEnvelope,
            "description": (
                "appointment_state, `type` is gift_off (off, or not our diary), "
                "gift_not_due or not_started. Nothing was written."
            ),
        },
    },
)
async def mark_diary_gift(
    business_id: uuid.UUID,
    appointment_id: uuid.UUID,
    body: GiftPressRequest,
    request: Request,
    session: UserSessionDep,
) -> GiftWindow:
    """The desk gave the gift, from the start of the appointment's day, or takes that
    back. Again: the same answer. Owner, administrator or operator."""
    return await gift_desk.press_gift(
        session, business_id, appointment_id, body.given, _now(request)
    )


@router.get("/gift", responses=BUSINESS_RESPONSES)
async def get_diary_gift(
    business_id: uuid.UUID, request: Request, session: UserSessionDep
) -> GiftRuleView:
    """The gift as set, and how many customers are in the middle. Any member."""
    return await gift_desk.read_rule(session, business_id, _now(request))


@router.put("/gift", dependencies=_LIMITED, responses={**_WRITE, **_GIFT_OWN})
async def save_diary_gift(
    business_id: uuid.UUID,
    body: GiftRuleRequest,
    request: Request,
    session: UserSessionDep,
) -> GiftRuleView:
    """Set the number, the words, and on or off. Owner or administrator only."""
    return await gift_desk.save_rule(session, business_id, body, _now(request))


@router.get("/gift/terms", responses={**BUSINESS_RESPONSES, **_GIFT_OWN})
async def get_diary_gift_terms(
    business_id: uuid.UUID, request: Request, session: UserSessionDep
) -> GiftTermsView:
    """The number of visits code suggests from the last year, and what each number
    would have given. No model is asked. Any member."""
    return await gift_desk.read_terms(session, business_id, _now(request))


async def ask_gift_terms(
    business_id: uuid.UUID,
    body: GiftSuggestRequest,
    request: Request,
    scope: UserScopeDep,
) -> GiftSuggestionAnswer:
    """The model's call, a dependency that runs BEFORE `UserSessionDep`: no
    transaction is open while the model works."""
    llm = getattr(request.app.state, "llm", None)
    return await gift_desk.ai_terms(
        scope,
        llm,
        business_id,
        body.language,
        _now(request),
        settings=_settings(request),
    )


@router.post(
    "/gift/terms/suggest", dependencies=_LIMITED, responses={**_WRITE, **_GIFT_OWN}
)
async def suggest_diary_gift_terms(
    business_id: uuid.UUID,
    answer: Annotated[GiftSuggestionAnswer, Depends(ask_gift_terms, scope="function")],
    session: UserSessionDep,
) -> GiftSuggestionAnswer:
    """The AI's suggestion, on a press: one call at most, nothing saved; none with
    little data. Owner or administrator only."""
    return answer


# T351: the draft of our diary that the setup offers. Owner or administrator only.


@router.get("/draft", responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES})
async def get_diary_draft(
    business_id: uuid.UUID, request: Request, session: UserSessionDep
) -> DraftStatus:
    """Whether to offer our diary now, and the draft if one is open or confirmed."""
    return await draft.status(session, business_id, settings=_settings(request))


async def read_draft_notes(
    business_id: uuid.UUID,
    body: DraftRequest,
    request: Request,
    scope: UserScopeDep,
) -> AsyncIterator[draft.Read]:
    """The model's reading, a dependency that runs BEFORE `UserSessionDep`: no
    transaction is open while the model works."""
    llm = getattr(request.app.state, "llm", None)
    async with draft.reading(
        scope, llm, business_id, body, settings=_settings(request)
    ) as read:
        yield read


@router.post(
    "/draft",
    dependencies=_LIMITED,
    status_code=201,
    responses={
        **_WRITE,
        200: {
            "model": DraftView,
            "description": "There is an open or a confirmed draft: it, unchanged.",
        },
        409: {"model": ErrorEnvelope, "description": "diary_mode_refused."},
    },
)
async def make_diary_draft(
    business_id: uuid.UUID,
    read: Annotated[draft.Read, Depends(read_draft_notes, scope="function")],
    request: Request,
    response: Response,
    session: UserSessionDep,
) -> DraftView:
    """A draft from what is known and from one reading of the team's notes and the
    cancellation policy. What was read is to check beside its words; every unknown item
    is empty and to check. Nothing of the diary changes."""
    made, new = await draft.make(
        session, business_id, read, settings=_settings(request)
    )
    if not new:
        response.status_code = 200
    return made


@router.put("/draft/items/{item_id}", dependencies=_LIMITED, responses=_WRITE)
async def answer_diary_draft_item(
    business_id: uuid.UUID,
    item_id: Annotated[str, Path(max_length=60)],
    body: ItemAnswer,
    session: UserSessionDep,
) -> DraftView:
    """The owner's whole value for one item: it is checked from now on."""
    return await draft.answer(session, business_id, item_id, body)


@router.put("/draft/people/{employee_id}", dependencies=_LIMITED, responses=_WRITE)
async def include_diary_draft_person(
    business_id: uuid.UUID,
    employee_id: uuid.UUID,
    body: DraftPersonRequest,
    session: UserSessionDep,
) -> DraftView:
    """Leave a person out of the draft, or take them back."""
    return await draft.set_person(session, business_id, employee_id, body.included)


@router.post("/draft/decline", dependencies=_LIMITED, status_code=204, responses=_WRITE)
async def decline_diary_draft(business_id: uuid.UUID, session: UserSessionDep) -> None:
    """Stay with Google: the offer does not return by itself. While a draft is open
    this does nothing; discard throws a draft away."""
    await draft.decline(session, business_id)


@router.post("/draft/discard", dependencies=_LIMITED, status_code=204, responses=_WRITE)
async def discard_diary_draft(business_id: uuid.UUID, session: UserSessionDep) -> None:
    """Throw the open draft away. The switch no longer waits for it."""
    await draft.discard(session, business_id)


@router.post(
    "/draft/confirm",
    dependencies=_LIMITED,
    responses={
        **_WRITE,
        409: {
            "model": ErrorEnvelope,
            "description": (
                "diary_draft_unchecked (one detail per item to check), "
                "diary_mode_refused or entry_limit_reached. Nothing was written."
            ),
        },
    },
)
async def confirm_diary_draft(
    business_id: uuid.UUID, request: Request, session: UserSessionDep
) -> DraftConfirmed:
    """Write the team, their treatments and hours and the rules, in one step. The mode
    does not change."""
    return await draft.confirm(
        session, business_id, _now(request), settings=_settings(request)
    )

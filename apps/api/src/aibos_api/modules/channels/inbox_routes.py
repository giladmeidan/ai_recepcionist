"""The HTTP edge of "שיחות" (T309 step 3, ADR-042). Only `app.py` imports this. The
routes
that queue the channel's job live here, in `channels`, because `receptionist` imports no
channel code.

Any member reads the list and a chat (`inbox_reads`); an owner or an administrator
writes to a customer, gives a chat back and takes one over (`staff`). The business is a
path value the database's membership checks, never trusted: another business's id, a
playground's or a simulation's chat, and a non-member are all 404."""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, Response

from aibos_api.core.errors import ErrorEnvelope
from aibos_api.core.jobs.port import JobQueuePort
from aibos_api.core.openapi import BUSINESS_RESPONSES, ROLE_RESPONSES
from aibos_api.modules.channels import inbox_reads, staff
from aibos_api.modules.channels.inbox_reads import (
    InboxDetail,
    InboxFilter,
    InboxPage,
    StaffReplyView,
)
from aibos_api.modules.channels.staff import ReplyRequest, ResumeView, TakeOverView
from aibos_api.modules.identity.service import UserSessionDep

router = APIRouter(prefix="/v1/businesses/{business_id}", tags=["conversations"])

_CONFLICT_NOT_PAUSED: dict[int | str, dict[str, Any]] = {
    409: {
        "model": ErrorEnvelope,
        "description": (
            "not_paused: the chat is not paused; window_closed: the customer's last "
            "message is over 24 hours old."
        ),
    }
}


@router.get("/conversations", responses=BUSINESS_RESPONSES)
async def list_conversations(
    business_id: uuid.UUID,
    request: Request,
    session: UserSessionDep,
    filter: Annotated[
        InboxFilter, Query(description="`paused`, `unanswered` or `all`.")
    ] = "all",
    cursor: Annotated[str | None, Query(max_length=300)] = None,
) -> InboxPage:
    """The customers who wrote on WhatsApp, one row each: paused first, then the newest
    message. A page is `INBOX_PAGE_SIZE` rows; `next_cursor` asks for the next one.
    Playground chats and simulations are never listed. Any member."""
    return await inbox_reads.read_page(
        session,
        business_id,
        page_size=request.app.state.settings.inbox_page_size,
        filter_=filter,
        cursor=cursor,
    )


@router.get("/conversations/{conversation_id}/inbox", responses=BUSINESS_RESPONSES)
async def get_conversation_inbox(
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    request: Request,
    session: UserSessionDep,
) -> InboxDetail:
    """One WhatsApp chat as the owner reads it: its turns (a `paused` ending is a silent
    record), what staff wrote and how far its delivery is, the handoff, the messages
    taken, the leads, the customer's bookings, her other chats and the chat's model
    cost.
    Any member."""
    settings = request.app.state.settings
    return await inbox_reads.read_detail(
        session,
        business_id,
        conversation_id,
        list_limit=settings.inbox_detail_limit,
        bookings_limit=settings.inbox_bookings_limit,
    )


@router.post(
    "/conversations/{conversation_id}/replies",
    status_code=201,
    responses={
        **BUSINESS_RESPONSES,
        **ROLE_RESPONSES,
        **_CONFLICT_NOT_PAUSED,
        200: {
            "model": StaffReplyView,
            "description": (
                "The same client key again: the reply stored the first time."
            ),
        },
    },
)
async def create_staff_reply(
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    body: ReplyRequest,
    request: Request,
    response: Response,
    session: UserSessionDep,
) -> StaffReplyView:
    """Write to the customer of a PAUSED chat whose last message is under 24 hours old.
    201 with the stored reply (`delivery_status` `queued`: the worker sends it); the
    same
    `client_key` again is 200 with the same reply and sends nothing more. 409
    `not_paused` or `window_closed`; 503 `unavailable` when the job queue is down.
    Owner or administrator only."""
    queue: JobQueuePort | None = getattr(request.app.state, "job_queue", None)
    reply, stored = await staff.create_reply(
        session, business_id, conversation_id, body, queue=queue
    )
    if not stored:
        response.status_code = 200
    return reply


@router.post(
    "/conversations/{conversation_id}/resume",
    responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES, **_CONFLICT_NOT_PAUSED},
)
async def resume_conversation(
    business_id: uuid.UUID, conversation_id: uuid.UUID, session: UserSessionDep
) -> ResumeView:
    """Give a paused chat back to the receptionist; the customer's next message starts a
    new chat. Again: 200 with `repeat` true and nothing changed. 409 `not_paused`.
    Owner or administrator only."""
    return await staff.resume_chat(session, business_id, conversation_id)


@router.post(
    "/conversations/{conversation_id}/take-over",
    status_code=201,
    responses={
        **BUSINESS_RESPONSES,
        **ROLE_RESPONSES,
        409: {
            "model": ErrorEnvelope,
            "description": (
                "already_paused, chat_over (not her live chat) or window_closed."
            ),
        },
    },
)
async def take_over_conversation(
    business_id: uuid.UUID, conversation_id: uuid.UUID, session: UserSessionDep
) -> TakeOverView:
    """Pause the receptionist on a chat whose window is open (a handoff with the reason
    `owner_took_over`); a turn already running finishes and is sent. Owner or
    administrator only."""
    return await staff.take_over_chat(session, business_id, conversation_id)

"""The HTTP edge of "שיחות" (T309 step 3, ADR-042). Only `app.py` imports this. The
routes that queue the channel's job live here, in `channels`, because `receptionist`
imports no channel code.

Any member reads the list, a chat and how many wait (T380), searches them
(`inbox_reads`) and reads the dashboard's numbers (`overview_reads`, T366); an owner or
an administrator opens a customer's full number (`phone_reveal`, T367), writes to a
customer, gives a chat back and takes one over (`staff`), blocks a contact and lifts the
block (`block_actions`, T321). The business is a path value the database's membership
checks, never trusted: another business's id, a playground's or a simulation's chat, and
a non-member are all 404."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Request, Response

from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope
from aibos_api.core.jobs.port import JobQueuePort
from aibos_api.core.openapi import BUSINESS_RESPONSES, ROLE_RESPONSES
from aibos_api.modules.channels import (
    block_actions,
    inbox_reads,
    overview_reads,
    phone_reveal,
    staff,
)
from aibos_api.modules.channels.block_actions import BlockRequest, BlockResult
from aibos_api.modules.channels.inbox_gate import LIST_RESPONSES, OneListRead
from aibos_api.modules.channels.inbox_reads import (
    InboxDetail,
    InboxFilter,
    InboxPage,
    SearchRequest,
    StaffReplyView,
    WaitingChats,
)
from aibos_api.modules.channels.overview_reads import OverviewView
from aibos_api.modules.channels.phone_reveal import PhoneView
from aibos_api.modules.channels.staff import ReplyRequest, ResumeView, TakeOverView
from aibos_api.modules.identity.service import UserSessionDep

router = APIRouter(prefix="/v1/businesses/{business_id}", tags=["conversations"])

_CONFLICT_NOT_PAUSED: dict[int | str, dict[str, Any]] = {
    409: {
        "model": ErrorEnvelope,
        "description": (
            "not_paused: the chat is not paused; window_closed: the customer's last "
            "message is over 24 hours old; contact_blocked: the customer is blocked "
            "(a reply only)."
        ),
    }
}


@router.get("/overview", responses=BUSINESS_RESPONSES)
async def get_overview(
    # A string that the contract still calls a UUID: here an id that is none is the same
    # 404 as a stranger's, not a 422 (T366).
    business_id: Annotated[str, Path(json_schema_extra={"format": "uuid"})],
    request: Request,
    session: UserSessionDep,
) -> OverviewView:
    """The owner's dashboard in one read: the last 7 local days with today last, the
    same stretch a week earlier, and the bookings of today and tomorrow, by the
    business's clock. WhatsApp chats only. No phone number and no message text. Any
    member."""
    try:
        business = uuid.UUID(business_id)
    except ValueError:
        raise AppError(ErrorCode.NOT_FOUND, 404, "Not found.") from None
    now: datetime = request.app.state.clock()
    return await overview_reads.read_overview(session, business, now=now)


@router.get("/conversations", responses=LIST_RESPONSES)
async def list_conversations(
    business_id: uuid.UUID,
    request: Request,
    place: OneListRead,  # before the session: it waits without a connection
    session: UserSessionDep,
    filter: Annotated[
        InboxFilter,
        Query(
            description=(
                "`paused`, `unanswered`, `blocked` or `all`. A blocked contact is "
                "listed under `blocked` only."
            )
        ),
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


@router.get("/conversations/waiting/count", responses=BUSINESS_RESPONSES)
async def count_waiting_conversations(
    business_id: uuid.UUID, session: UserSessionDep
) -> WaitingChats:
    """How many customers wait for a person: the list's `totals.waiting`, and nothing
    else. Any member."""
    return await inbox_reads.count_waiting(session, business_id)


@router.post("/conversations/search", responses=LIST_RESPONSES)
async def search_conversations(
    business_id: uuid.UUID,
    body: SearchRequest,
    request: Request,
    place: OneListRead,
    session: UserSessionDep,
) -> InboxPage:
    """The customers of the list that `query` matches, in the list's order, pages and
    filters; `totals` are the unfiltered ones. It matches a name she gave (part of a
    word, any case), the words of her last message, and, when it is only digits,
    spaces and `+ - ( )`, her WhatsApp number or a number she left: any run of digits
    for an owner or an administrator (`050...`, `+972...` or `972...`), at most four
    digits against the last four for anyone else. `%` and `_` mean themselves. A POST,
    so that the words reach no address and no log. Any member."""
    return await inbox_reads.read_page(
        session,
        business_id,
        page_size=request.app.state.settings.inbox_page_size,
        filter_=body.filter,
        cursor=body.cursor,
        query=body.query,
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
    "/conversations/{conversation_id}/phone",
    responses={
        **BUSINESS_RESPONSES,
        **ROLE_RESPONSES,
        404: {
            "model": ErrorEnvelope,
            "description": (
                "not_found: no such WhatsApp chat of this business for the caller; "
                "no_phone: the customer has no phone number."
            ),
        },
    },
)
async def reveal_customer_phone(
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    response: Response,
    session: UserSessionDep,
) -> PhoneView:
    """The full WhatsApp number of this chat's customer. Each number answered is
    recorded (`contact.phone_viewed`, ids only) in the same transaction. Owner or
    administrator only."""
    view = await phone_reveal.reveal_phone(session, business_id, conversation_id)
    response.headers["Cache-Control"] = "no-store"
    return view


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
                "already_paused, chat_over (not her live chat), window_closed or "
                "contact_blocked (the customer is blocked)."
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


@router.post(
    "/conversations/{conversation_id}/block",
    responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES},
)
async def block_contact(
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    session: UserSessionDep,
    body: BlockRequest | None = None,
) -> BlockResult:
    """Block the customer of this WhatsApp chat: her messages are still stored and
    readable, but nothing answers her and nothing is sent to her until the block is
    lifted. The optional `reason` is one of `spam`, `abuse`, `not_a_customer`, `other`.
    Blocked already: 200 with `repeat` true and nothing changed. Owner or administrator
    only."""
    return await block_actions.block_contact(
        session, business_id, conversation_id, body or BlockRequest()
    )


@router.post(
    "/conversations/{conversation_id}/unblock",
    responses={**BUSINESS_RESPONSES, **ROLE_RESPONSES},
)
async def unblock_contact(
    business_id: uuid.UUID, conversation_id: uuid.UUID, session: UserSessionDep
) -> BlockResult:
    """Lift the block of this chat's customer. What she wrote while blocked is never
    answered; her next message is. Not blocked: 200 with `repeat` true and nothing
    changed. Owner or administrator only."""
    return await block_actions.unblock_contact(session, business_id, conversation_id)

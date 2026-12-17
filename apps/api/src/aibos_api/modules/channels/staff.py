"""What an owner or administrator does to a WhatsApp chat from "שיחות" (T309 step 3,
ADR-042): write to the customer, give a paused chat back to her, and take a chat over.
Every function takes the caller's session (`UserSessionDep`), so Row-Level Security
applies and the caller's transaction is the unit of work. Only an owner or an
administrator (the owner's Q1): the service checks the role and the insert policies of
`staff_replies` and `conversation_resumes` check it again at the database.

EACH WRITE takes the CONTACT's advisory lock first (the key the turn job and the webhook
take), then reads the chat's state (`chat_state`), so every customer message is either
taken silently before the write or answered by her after it, never lost and never taken
twice. A route that is refused writes nothing.

A REPLY is a request to send, not a send (ADR-042 decision 4): this stores a
`staff_replies` row, audits its id, and queues the contact's `channels.whatsapp_turn`
job in the same transaction; the worker (step 4) sends it under the same lock, once. The
text is the owner's own and is never logged or audited (the audit event holds ids). The
same client key again is the same reply: it is returned and nothing is stored or
queued. It needs the chat to be paused (409 `not_paused`) and the customer's last
message to be under 24 hours old by the database's clock (409 `window_closed`). A
BLOCKED contact (T321) is refused first: 409 `contact_blocked`, nothing written (a retry
of a reply stored before the block is still that reply).

A RESUME gives the chat back (409 `not_paused` when it is not paused); the customer's
next message starts a new chat on the live version. A second resume changes nothing.

A TAKE-OVER (the owner's Q5) is a handoff written by code (reason `owner_took_over`, a
fixed summary): it pauses her on the chat exactly as any handoff does. Refused when the
chat is paused already (409 `already_paused`), is not her live chat (409 `chat_over`) or
the window is closed (409 `window_closed`), or the contact is blocked (409
`contact_blocked`, checked first)."""

import unicodedata
import uuid
from datetime import datetime
from typing import Annotated, Final

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.jobs.port import JobQueuePort, JobQueueUnavailable
from aibos_api.core.jobs.user import enqueue_from_user_transaction
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.channels.blocks import is_blocked
from aibos_api.modules.channels.chat_state import (
    ChatState,
    lock_contact,
    read_chat_state,
)
from aibos_api.modules.channels.inbox_reads import DeliveryState, StaffReplyView
from aibos_api.modules.channels.jobs import WHATSAPP_TURN, WhatsappTurnPayload
from aibos_api.modules.channels.port import MessagingCapabilities
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.tools import record_code_handoff

__all__ = [
    "OWNER_TOOK_OVER_SUMMARY",
    "ReplyRequest",
    "ResumeView",
    "TakeOverView",
    "clean_reply_text",
    "create_reply",
    "resume_chat",
    "take_over_chat",
]

WRITERS: Final = frozenset({Role.OWNER, Role.ADMINISTRATOR})
MAX_REPLY_CHARS: Final = MessagingCapabilities().text_chars
# The summary of the handoff a take-over writes: fixed, from code (draft wording; the
# owner words it).
OWNER_TOOK_OVER_SUMMARY: Final = (
    "הצוות השתלט על השיחה, והמזכירה הפסיקה לענות בה עד שתוחזר אליה."
)


def clean_reply_text(raw: str) -> str:
    """What the owner wrote, ready to store: Windows line breaks folded into `\\n`, the
    edges trimmed. `ValueError` for an empty text, one over the provider's limit, one
    with a lone surrogate (not valid text), or one with a control character other than
    the line break (a tab or a lone carriage return included). The message never holds
    the text."""
    try:
        raw.encode("utf-8")
    except (
        UnicodeEncodeError
    ):  # a lone surrogate: not text a database or a provider holds
        raise ValueError("the reply is not valid text") from None
    folded = raw.replace("\r\n", "\n").strip()
    if not folded:
        raise ValueError("the reply is empty")
    if len(folded) > MAX_REPLY_CHARS:
        raise ValueError(f"the reply is longer than {MAX_REPLY_CHARS} characters")
    if any(c != "\n" and unicodedata.category(c) == "Cc" for c in folded):
        raise ValueError("the reply has a control character")
    return folded


ReplyText = Annotated[str, AfterValidator(clean_reply_text)]
ClientKey = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class ReplyRequest(BaseModel):
    """`client_key` is the caller's idempotency key (1 to 64 letters, digits, `_` or
    `-`,
    one per chat). A browser makes one per reply it sends and uses it again for a
    retry."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    text: ReplyText
    client_key: ClientKey


class ResumeView(BaseModel):
    """`repeat`: the chat had been given back already; nothing changed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    conversation_id: uuid.UUID
    repeat: bool


class TakeOverView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    conversation_id: uuid.UUID
    handoff_id: uuid.UUID


def _not_found() -> AppError:
    return AppError(ErrorCode.NOT_FOUND, 404, "Not found.")


def _unavailable() -> AppError:
    return AppError(
        ErrorCode.UNAVAILABLE, 503, "The job queue is not available right now."
    )


async def _locked_state(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> ChatState:
    """The role is checked by the caller. 404 for a chat that is not a WhatsApp chat of
    this business; otherwise the contact's lock is held and the state is read under
    it."""
    if not await lock_contact(session, business_id, conversation_id):
        raise _not_found()
    state = await read_chat_state(session, business_id, conversation_id)
    if state is None:
        raise _not_found()
    return state


async def _refuse_blocked(
    session: AsyncSession, business_id: uuid.UUID, state: ChatState
) -> None:
    """409 `contact_blocked` (T321, ADR-043): nobody writes to a blocked customer, and a
    take-over would pause a chat she is held out of. Read under the contact's lock, the
    one the block's own write takes. The first refusal, whatever else is true. A resume
    is not refused: giving a chat back sends nothing."""
    if await is_blocked(session, business_id, state.contact_id):
        raise AppError(ErrorCode.CONTACT_BLOCKED, 409, "The contact is blocked.")


_EXISTING = text(
    "select r.id, r.created_at, r.body, r.author_id, m.delivery_status, "
    "m.delivery_status_at, m.delivery_error_code "
    "from public.staff_replies r left join public.channel_messages m "
    "on m.business_id = r.business_id and m.staff_reply_id = r.id "
    "where r.business_id = :b and r.conversation_id = :c and r.client_key = :k"
)
_INSERT = text(
    "insert into public.staff_replies (business_id, conversation_id, body, client_key) "
    "values (:b, :c, :body, :k) returning id, created_at, author_id"
)


def _view(
    conversation_id: uuid.UUID,
    reply_id: uuid.UUID,
    created_at: datetime,
    body: str,
    author_id: uuid.UUID,
    status: DeliveryState | None,
    status_at: datetime | None,
    error_code: str | None,
) -> StaffReplyView:
    return StaffReplyView(
        id=reply_id,
        conversation_id=conversation_id,
        created_at=created_at,
        text=body,
        author_id=author_id,
        delivery_status=status or "queued",
        delivery_status_at=status_at,
        delivery_error_code=error_code,
    )


async def create_reply(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    request: ReplyRequest,
    *,
    queue: JobQueuePort | None,
) -> tuple[StaffReplyView, bool]:
    """(the reply, whether it was stored by this call). The same client key again is the
    stored reply and `False`, with nothing written or queued, whatever the chat's state
    has become since."""
    await require_role(session, business_id, WRITERS)
    state = await _locked_state(session, business_id, conversation_id)
    found = (
        await session.execute(
            _EXISTING, {"b": business_id, "c": conversation_id, "k": request.client_key}
        )
    ).one_or_none()
    if found is not None:
        return (
            _view(
                conversation_id,
                found.id,
                found.created_at,
                found.body,
                found.author_id,
                found.delivery_status,
                found.delivery_status_at,
                found.delivery_error_code,
            ),
            False,
        )
    await _refuse_blocked(session, business_id, state)
    if not state.paused:
        raise AppError(ErrorCode.NOT_PAUSED, 409, "The chat is not paused.")
    if not state.window_open or state.connection_id is None:
        raise AppError(
            ErrorCode.WINDOW_CLOSED,
            409,
            "The customer's last message is over 24 hours old.",
        )
    if queue is None:
        raise _unavailable()
    made = (
        await session.execute(
            _INSERT,
            {
                "b": business_id,
                "c": conversation_id,
                "body": request.text,
                "k": request.client_key,
            },
        )
    ).one()
    await record(
        session,
        business_id=business_id,
        action=AuditAction.STAFF_REPLY_CREATED,
        target_type=AuditTarget.STAFF_REPLY,
        target_id=made.id,
        payload={"conversation_id": str(conversation_id)},
    )
    try:
        await enqueue_from_user_transaction(
            queue,
            session,
            WHATSAPP_TURN,
            business_id=business_id,
            payload=WhatsappTurnPayload(
                contact_id=state.contact_id, connection_id=state.connection_id
            ),
        )
    except JobQueueUnavailable:
        raise _unavailable() from None
    return (
        _view(
            conversation_id,
            made.id,
            made.created_at,
            request.text,
            made.author_id,
            None,
            None,
            None,
        ),
        True,
    )


async def resume_chat(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> ResumeView:
    await require_role(session, business_id, WRITERS)
    state = await _locked_state(session, business_id, conversation_id)
    if state.resumed:
        return ResumeView(conversation_id=conversation_id, repeat=True)
    if not state.paused:
        raise AppError(ErrorCode.NOT_PAUSED, 409, "The chat is not paused.")
    await session.execute(
        text(
            "insert into public.conversation_resumes (business_id, conversation_id) "
            "values (:b, :c)"
        ),
        {"b": business_id, "c": conversation_id},
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.CONVERSATION_RESUMED,
        target_type=AuditTarget.CONVERSATION,
        target_id=conversation_id,
        payload={"conversation_id": str(conversation_id)},
    )
    return ResumeView(conversation_id=conversation_id, repeat=False)


async def take_over_chat(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> TakeOverView:
    await require_role(session, business_id, WRITERS)
    state = await _locked_state(session, business_id, conversation_id)
    await _refuse_blocked(session, business_id, state)
    if state.paused:
        raise AppError(ErrorCode.ALREADY_PAUSED, 409, "The chat is paused already.")
    if not state.live:
        raise AppError(ErrorCode.CHAT_OVER, 409, "The chat is over.")
    if not state.window_open:
        raise AppError(
            ErrorCode.WINDOW_CLOSED,
            409,
            "The customer's last message is over 24 hours old.",
        )
    handoff = await record_code_handoff(
        session,
        business_id,
        conversation_id,
        reason="owner_took_over",
        summary=OWNER_TOOK_OVER_SUMMARY,
    )
    return TakeOverView(conversation_id=conversation_id, handoff_id=handoff)

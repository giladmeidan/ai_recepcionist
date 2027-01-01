"""A customer's full WhatsApp number, opened one at a time (T367, T367-1): the list, the
search and the chat mask it (`inbox_reads`); this is the one read that does not.

Owner and administrator only, checked before anything about the chat is read. It runs in
the caller's own session, so Row-Level Security decides too. Each number answered writes
one `contact.phone_viewed` audit event in the same transaction, committed before the
answer is sent: ids only, never a digit of the number. Nothing here logs."""

import uuid

from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.channels.chat_state import read_chat_state
from aibos_api.modules.channels.inbox_reads import MANAGERS
from aibos_api.modules.identity.businesses import require_role

__all__ = ["PhoneView", "reveal_phone"]


class PhoneView(BaseModel):
    """The customer's WhatsApp number, E.164."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    phone: str


_PHONE = text("select phone from public.contacts where business_id = :b and id = :c")


async def reveal_phone(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> PhoneView:
    """The number of this WhatsApp chat's customer. 403 for an operator or a viewer;
    404 for a non-member and for a chat that is not a WhatsApp chat of this business;
    404 `no_phone` for a customer with no number."""
    await require_role(session, business_id, MANAGERS)
    state = await read_chat_state(session, business_id, conversation_id)
    if state is None:
        raise AppError(ErrorCode.NOT_FOUND, 404, "Not found.")
    phone = (
        await session.execute(_PHONE, {"b": business_id, "c": state.contact_id})
    ).scalar_one()
    if phone is None:
        raise AppError(ErrorCode.NO_PHONE, 404, "This customer has no phone number.")
    await record(
        session,
        business_id=business_id,
        action=AuditAction.CONTACT_PHONE_VIEWED,
        target_type=AuditTarget.CONVERSATION,
        target_id=conversation_id,
        payload={"contact_id": str(state.contact_id)},
    )
    return PhoneView(phone=phone)

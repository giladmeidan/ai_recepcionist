"""What an owner or administrator does to a contact's block from "שיחות" (T321 step 3,
ADR-043): place it, lift it. The reads that hold a blocked contact's messages (the
webhook, the claim, the staff round) are `blocks.py`; this file is the two writes.

Every function takes the caller's session (`UserSessionDep`), so Row-Level Security
applies and the caller's transaction is the unit of work. Only an owner or an
administrator: the service checks the role and the `contact_blocks` policies check it
again at the database (an operator's or a viewer's INSERT or UPDATE is refused there).

EACH WRITE takes the CONTACT's advisory lock first (the key the webhook and the turn job
take), then reads the open block, so a customer's message is either answered before the
block or held after it, never both and never lost. A block is on the contact, never a
phone (plan section 2.2): the chat names her, and a chat that is not a WhatsApp chat of
this business (another business's, a playground's, a simulation's, nothing) is 404.

A REPEAT changes nothing: blocking a blocked contact or unblocking one that is not
blocked answers 200 with `repeat` true, writes no row and no audit event (no idempotency
key is needed, the state is the key). Each real change writes ONE audit event in the
same transaction: the block's id as the target, and the contact's id, the chat's id and
the reason's code as the payload. The reason is a fixed list or nothing: no free text,
so no word of hers or the owner's reaches the table, the audit or a log.

A block is not a handoff and cancels nothing: a booking stays, a handoff stays, a paused
chat stays paused after an unblock (the owner's Q6)."""

import uuid
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.channels.chat_state import lock_contact, read_chat_state
from aibos_api.modules.identity.businesses import Role, require_role

__all__ = [
    "BlockReason",
    "BlockRequest",
    "BlockResult",
    "block_contact",
    "unblock_contact",
]

WRITERS: Final = frozenset({Role.OWNER, Role.ADMINISTRATOR})
BlockReason = Literal["spam", "abuse", "not_a_customer", "other"]


class BlockRequest(BaseModel):
    """The reason is optional and one of four codes (the screen words them)."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    reason: BlockReason | None = None


class BlockResult(BaseModel):
    """`repeat`: nothing changed. `block_id` is the block placed or lifted, or, for a
    repeat of a block, the one already open; None for an unblock of a contact that was
    not blocked."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    conversation_id: uuid.UUID
    contact_id: uuid.UUID
    block_id: uuid.UUID | None
    repeat: bool


_OPEN = text(
    "select id, reason from public.contact_blocks "
    "where business_id = :b and contact_id = :c and unblocked_at is null"
)
_INSERT = text(
    "insert into public.contact_blocks (business_id, contact_id, reason) "
    "values (:b, :c, :reason) returning id"
)
# The unblock is stamped by the CLOCK, in the statement that runs AFTER the contact's
# lock is held, not by the transaction's start (R1/S1 of T321's review): the webhook
# stamps a message with the start of its own transaction, which can come after this
# request began and before it got the lock, and a message it held then must count as
# before the unblock. It is also never before the block's own time (that block committed
# before this lock was taken), so the order check cannot fail.
_LIFT = text(
    "update public.contact_blocks set unblocked_at = clock_timestamp(), "
    "unblocked_by = auth.uid() "
    "where business_id = :b and id = :id and unblocked_at is null returning id"
)


async def _locked_contact(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> uuid.UUID:
    """The chat's contact, with her lock held until the transaction ends. The role is
    checked by the caller. 404 for a chat that is not a WhatsApp chat of this business
    as far as the caller may see."""
    if not await lock_contact(session, business_id, conversation_id):
        raise AppError(ErrorCode.NOT_FOUND, 404, "Not found.")
    state = await read_chat_state(session, business_id, conversation_id)
    if state is None:
        raise AppError(ErrorCode.NOT_FOUND, 404, "Not found.")
    return state.contact_id


async def block_contact(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    request: BlockRequest,
) -> BlockResult:
    await require_role(session, business_id, WRITERS)
    contact = await _locked_contact(session, business_id, conversation_id)
    found = (
        await session.execute(_OPEN, {"b": business_id, "c": contact})
    ).one_or_none()
    if found is not None:  # blocked already: the first reason stays
        return BlockResult(
            conversation_id=conversation_id,
            contact_id=contact,
            block_id=found.id,
            repeat=True,
        )
    made = (
        await session.execute(
            _INSERT, {"b": business_id, "c": contact, "reason": request.reason}
        )
    ).scalar_one()
    await _audit(
        session,
        business_id,
        AuditAction.CONTACT_BLOCKED,
        made,
        contact,
        conversation_id,
        request.reason,
    )
    return BlockResult(
        conversation_id=conversation_id,
        contact_id=contact,
        block_id=made,
        repeat=False,
    )


async def unblock_contact(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> BlockResult:
    await require_role(session, business_id, WRITERS)
    contact = await _locked_contact(session, business_id, conversation_id)
    found = (
        await session.execute(_OPEN, {"b": business_id, "c": contact})
    ).one_or_none()
    if found is None:
        return BlockResult(
            conversation_id=conversation_id,
            contact_id=contact,
            block_id=None,
            repeat=True,
        )
    lifted = (
        await session.execute(_LIFT, {"b": business_id, "id": found.id})
    ).scalar_one()
    await _audit(
        session,
        business_id,
        AuditAction.CONTACT_UNBLOCKED,
        lifted,
        contact,
        conversation_id,
        found.reason,
    )
    return BlockResult(
        conversation_id=conversation_id,
        contact_id=contact,
        block_id=lifted,
        repeat=False,
    )


async def _audit(
    session: AsyncSession,
    business_id: uuid.UUID,
    action: AuditAction,
    block_id: uuid.UUID,
    contact_id: uuid.UUID,
    conversation_id: uuid.UUID,
    reason: str | None,
) -> None:
    await record(
        session,
        business_id=business_id,
        action=action,
        target_type=AuditTarget.CONTACT_BLOCK,
        target_id=block_id,
        payload={
            "contact_id": str(contact_id),
            "conversation_id": str(conversation_id),
            "reason": reason,
        },
    )

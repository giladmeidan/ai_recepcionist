"""A blocked contact (T321, ADR-043): what the webhook, the worker's claim and the
staff round read to hold a contact's messages without answering them.

A block is a row of `contact_blocks` (one row per block period; a closed one is deleted
only with its contact, T384): OPEN while `unblocked_at` is null. The owner places and
lifts it from "שיחות" (the service is in `block_actions.py`: it needs `chat_state`,
which imports the claim's readers, so it cannot live here); the webhook and the worker
are the job role and only READ it.

THE HOLD RULE, one place per reader, all through this file's reads:
- the webhook stores every message of a blocked contact and queues no job (it asks under
  the contact's advisory lock, the one the block's own write takes, so a message racing
  a block is answered before it or held, never both);
- the worker's claim asks first, under the same lock, before the open-turn wait, the
  pause, the protection decision and the non-text line, and answers nothing;
- the staff round never sends to a blocked contact: the reply's row is written `failed`
  with `contact_blocked_at_send`.

HELD MESSAGES ARE NEVER ANSWERED LATE, and nothing is written to `channel_messages` to
say so (ADR-032 decision 3): a derived rule instead, `received_after_unblock_sql`. What
she wrote before her latest unblock was written while she was blocked, or was waiting
when the block was placed; the unanswered read (`inbox.read_unanswered`) leaves it out,
so an unblock, a retry of the job and `recover` all skip it, and her next message is
answered alone. The owner still reads every one of them: the rows are untouched."""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

__all__ = [
    "CONTACT_BLOCKED",
    "CONTACT_BLOCKED_AT_SEND",
    "held_sql",
    "is_blocked",
    "open_block_sql",
    "received_after_unblock_sql",
]

# The audit reason of a claim that answered nothing because the contact is blocked.
CONTACT_BLOCKED = "contact_blocked"
# The error code of a staff reply that was not sent because the contact was blocked when
# the worker came to send it (its row is `failed`).
CONTACT_BLOCKED_AT_SEND = "contact_blocked_at_send"


def open_block_sql(business: str, contact: str) -> str:
    """`exists (...)`: the contact has an OPEN block. `business` and `contact` are SQL
    expressions (a column or a bind name)."""
    return (
        "exists (select 1 from public.contact_blocks k "
        f"where k.business_id = {business} and k.contact_id = {contact} "
        "and k.unblocked_at is null)"
    )


def received_after_unblock_sql(received: str, business: str, contact: str) -> str:
    """A boolean expression: `received` (a timestamptz expression) is after the
    contact's latest unblock, or she never had one. What arrived before it was held."""
    return (
        f"{received} > coalesce((select max(k.unblocked_at) "
        "from public.contact_blocks k "
        f"where k.business_id = {business} and k.contact_id = {contact}), "
        "'-infinity'::timestamptz)"
    )


def held_sql(received: str, business: str, contact: str) -> str:
    """A boolean expression: a message received at `received` that no turn took is HELD
    (the owner's detail lists it): the contact is blocked now, or it arrived before her
    latest unblock. The same two facts as the claim's rule, read the other way round."""
    return (
        f"({open_block_sql(business, contact)} "
        f"or not {received_after_unblock_sql(received, business, contact)})"
    )


async def is_blocked(
    session: AsyncSession, business_id: uuid.UUID, contact_id: uuid.UUID
) -> bool:
    """Whether the contact has an open block. Call it under the contact's advisory lock
    (the key `channels.contact`), which the block's own write takes too."""
    return bool(
        (
            await session.execute(
                text(f"select {open_block_sql(':b', ':c')}"),
                {"b": business_id, "c": contact_id},
            )
        ).scalar_one()
    )

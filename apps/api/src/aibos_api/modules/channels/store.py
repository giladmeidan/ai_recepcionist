"""What the webhook writes, in ONE job-principal transaction of one business (T315 step
3, ADR-032 decisions 2 and 3).

Both functions take the session of the job scope (`door.py`): `aibos_job` with
the business set, so a row of another business is invisible and unwritable whatever the
body says (Row-Level Security, and every statement here also names the business).

`store_message`: a message is stored ONCE, by the provider's id (unique per business). A
duplicate (a retry, the 7-day redelivery, a replay) finds the row and writes nothing,
not even the contact. A new message resolves its contact by the BSUID (the phone is
stored and marked verified only when WhatsApp sent it, `receptionist.contacts`) and
inserts the row with its text; `on conflict do nothing` is the backstop for two webhooks
that race.

`apply_status`: a status moves a message we sent FORWARD only, by `STATUS_RANK`, in one
`update` that checks the rank in its own `where`, so two statuses that race cannot move
it back and a repeated one is a no-op (deduped by (id, status) for free). A status for
an id we do not hold (another business's, or one that was never sent) matches no row and
is ignored. Nothing here logs."""

import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.channels.updates import InboundMessage, StatusUpdate
from aibos_api.modules.receptionist import resolve_contact

__all__ = ["CHANNEL", "STATUS_RANK", "Stored", "apply_status", "store_message"]

CHANNEL = "whatsapp"

# Forward only. `failed` outranks `sent` (a late `sent` never replaces a `failed`, the
# reference) and `delivered` and `read` outrank both (what reached the customer is the
# truth). `unknown` is our own mark after a send whose result we never saw.
STATUS_RANK: dict[str, int] = {
    "pending": 0,
    "unknown": 1,
    "sent": 2,
    "failed": 3,
    "delivered": 4,
    "read": 5,
}
# The rank as SQL, built from the table above so the two cannot drift apart.
_RANK_CASE = (
    "case {column} "
    + " ".join(f"when '{name}' then {rank}" for name, rank in STATUS_RANK.items())
    + " else -1 end"
)


@dataclass(frozen=True)
class Stored:
    """A message that was new: the contact it belongs to."""

    contact_id: uuid.UUID
    handled_as: str


async def store_message(
    session: AsyncSession,
    business_id: uuid.UUID,
    connection_id: uuid.UUID,
    message: InboundMessage,
) -> Stored | None:
    """Store `message` once. None when it was already there (nothing was written)."""
    existing = (
        await session.execute(
            text(
                "select 1 from public.channel_messages "
                "where business_id = :business and provider_message_id = :id"
            ),
            {"business": business_id, "id": message.provider_message_id},
        )
    ).first()
    if existing is not None:
        return None
    contact = await resolve_contact(
        session, business_id, CHANNEL, message.user_id, message.phone
    )
    inserted = (
        await session.execute(
            text(
                "insert into public.channel_messages (business_id, connection_id, "
                "contact_id, direction, provider_message_id, kind, handled_as, body, "
                "reply_id, provider_timestamp) values (:business, :connection, "
                ":contact, 'inbound', :id, :kind, :handled, :body, :reply, :at) "
                "on conflict (business_id, provider_message_id) "
                "where provider_message_id is not null do nothing returning id"
            ),
            {
                "business": business_id,
                "connection": connection_id,
                "contact": contact.id,
                "id": message.provider_message_id,
                "kind": message.kind,
                "handled": message.handled_as,
                "body": message.body,
                "reply": message.reply_id,
                "at": message.at,
            },
        )
    ).first()
    if inserted is None:
        return None
    return Stored(contact.id, message.handled_as)


async def apply_status(
    session: AsyncSession, business_id: uuid.UUID, status: StatusUpdate
) -> bool:
    """Move the message `status` names forward. False when nothing moved: an unknown
    id, a status already reached, or one that is behind."""
    rank_now = _RANK_CASE.format(column="delivery_status")
    rank_new = _RANK_CASE.format(column=":status")
    moved = await session.execute(
        text(
            "update public.channel_messages set delivery_status = :status, "
            "delivery_status_at = :at, delivery_error_code = :code "
            "where business_id = :business and direction = 'outbound' "
            "and provider_message_id = :id "
            f"and ({rank_new.replace(':status', 'cast(:status as text)')}) "
            f"> ({rank_now}) returning id"
        ),
        {
            "business": business_id,
            "id": status.provider_message_id,
            "status": status.status,
            "at": status.at,
            "code": status.error_code,
        },
    )
    return moved.first() is not None

"""What the period close reconciles the usage ledger against: the parts sent (T455).

`sent_part_ids` lists the ids of the outbound `channel_messages` rows the provider took
in `[start, end)` (by `created_at`; `sent`, or `delivered` / `read` after it), the same
ids `channels/outbox.py` records as the source of a `whatsapp.outbound_part` usage row.
A part of the owner's own tools' conversations is left out, as the ledger leaves it out.
`unknown` and `failed` are not parts the ledger counts. A part whose chat was deleted as
old is missed here while the ledger has it (T384): where chats are kept for less than
the billing period and the time until its close, that much of the comparison is blind
(`docs/runbooks/keeping-data.md`). The bill is made from the ledger and does not change.
Read only.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.billing.usage import OWNER_CHANNELS

__all__ = ["sent_part_ids"]


async def sent_part_ids(
    session: AsyncSession, business_id: uuid.UUID, start: datetime, end: datetime
) -> list[str]:
    """The ids (as text) of the parts sent in `[start, end)` in a customer's chat."""
    rows = (
        await session.execute(
            text(
                "select m.id::text from public.channel_messages m "
                "join public.conversations c on c.business_id = m.business_id "
                "and c.id = m.conversation_id "
                "where m.business_id = :b and m.direction = 'outbound' "
                "and m.delivery_status in ('sent', 'delivered', 'read') "
                "and m.created_at >= :start and m.created_at < :end "
                "and c.channel <> all(:owners) order by m.id"
            ),
            {
                "b": business_id,
                "start": start,
                "end": end,
                "owners": sorted(OWNER_CHANNELS),
            },
        )
    ).scalars()
    return list(rows)

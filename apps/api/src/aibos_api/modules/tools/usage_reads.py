"""What the period close reconciles the usage ledger against: the bookings (T455).

`confirmed_booking_keys` lists the keys of the bookings a customer made in `[start,
end)` (by `created_at`: the row is written once the calendar confirmed the event), the
same keys `tools/booking.py` records as the source of a `booking.confirmed` usage row. A
booking of the owner's own tools (the playground, a simulation) is left out, as the
ledger leaves it out, and so is one that was deleted as old or whose chat was (T384): a
booking or a chat kept for less than the billing period and the time until its close is
then missed here while the ledger has it, so that part of the comparison is blind
(`docs/runbooks/keeping-data.md`). The bill is made from the ledger and does not change.
Read only; the billing close compares these with the ledger and writes nothing here.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.billing.usage import OWNER_CHANNELS

__all__ = ["confirmed_booking_keys"]


async def confirmed_booking_keys(
    session: AsyncSession, business_id: uuid.UUID, start: datetime, end: datetime
) -> list[str]:
    """The booking keys created in `[start, end)` in a customer's conversation."""
    rows = (
        await session.execute(
            text(
                "select b.booking_key from public.bookings b "
                "join public.conversations c on c.business_id = b.business_id "
                "and c.id = b.conversation_id "
                "where b.business_id = :b and b.created_at >= :start "
                "and b.created_at < :end and c.channel <> all(:owners) "
                "order by b.booking_key"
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

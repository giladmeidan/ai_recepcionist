"""What a business's playground chats have cost (T323, ADR-039).

The playground's cap counts the `receptionist_turn` calls of THIS business's
`playground` chats only: a simulation's scenarios (their own cap, `simulation_results`)
and a WhatsApp customer's turns (their own, `channels`) write the same purpose and are
not counted. The sum runs in the caller's session, so Row-Level Security applies, and by
the database's clock, as the other caps' sums.
"""

import uuid
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.llm import SpendCap

_PLAYGROUND_SPENT = text(
    "select coalesce(sum(l.cost_usd), 0) from public.llm_calls l "
    "join public.conversations v on v.business_id = l.business_id "
    "and v.id = l.conversation_id "
    "where l.business_id = :b and v.channel = 'playground' "
    "and l.purpose = 'receptionist_turn' "
    "and l.created_at > now() - make_interval(secs => :window)"
)


async def playground_cap_reached(
    session: AsyncSession, business_id: uuid.UUID, cap: SpendCap
) -> bool:
    """True when the business's playground turns have spent `cap` in its window."""
    spent = Decimal(
        (
            await session.execute(
                _PLAYGROUND_SPENT, {"b": business_id, "window": cap.window_seconds}
            )
        ).scalar_one()
    )
    return cap.reached(spent)

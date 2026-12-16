"""What a business spent on model calls lately, read from its `llm_calls` rows (T230).

`llm_calls` is this module's table; a caller that wants a per-business cap (the setup
interview, T230) asks here and never reads it itself. The sum runs in the CALLER'S
session, so Row-Level Security applies: it can only add up rows of a business the
caller is a member of. Time is the database's clock (`now()`), as the WhatsApp cap's
(T315), so no application clock can drift from `created_at`.

What it counts is every row of the given purposes, whatever the outcome: a call that
failed after it was billed, and a call that was cancelled (booked at its reservation,
the safe upper bound), cost money too. A row that could not be written (the sink logs
and swallows that) is not counted.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import Interval, Text


@dataclass(frozen=True)
class SpendCap:
    """One business's cap on one path (T323, ADR-038): at most `limit_usd` in the
    rolling `window_seconds`, both the settings' (`LLM_SPEND_WINDOW_SECONDS`), passed
    in by the caller that owns the path, never a default here. A path that takes
    `SpendCap | None` takes no cap for None: a script run (an eval, a recording)."""

    limit_usd: Decimal
    window_seconds: int

    @classmethod
    def of(cls, limit_usd: float, window_seconds: int) -> "SpendCap":
        """From the settings' two numbers (a float setting is read through `str`)."""
        return cls(Decimal(str(limit_usd)), window_seconds)

    @property
    def window(self) -> timedelta:
        return timedelta(seconds=self.window_seconds)

    def reached(self, spent: Decimal) -> bool:
        """True when the path has spent its cap (the boundary counts: `>=`, as setup's
        and the simulation's always did; 0 refuses every call)."""
        return spent >= self.limit_usd


_SPENT = text(
    "select coalesce(sum(cost_usd), 0) from public.llm_calls "
    "where business_id = :business_id and purpose = any(:purposes) "
    "and created_at > now() - :since"
).bindparams(
    bindparam("purposes", type_=ARRAY(Text)),
    bindparam("since", type_=Interval),
)


async def spent_since(
    session: AsyncSession,
    business_id: uuid.UUID,
    purposes: Sequence[str],
    since_interval: timedelta,
) -> Decimal:
    """USD the business spent on calls of these `purposes` in the last
    `since_interval` (rolling), in one query."""
    result = await session.execute(
        _SPENT,
        {
            "business_id": business_id,
            "purposes": list(purposes),
            "since": since_interval,
        },
    )
    return Decimal(result.scalar_one())

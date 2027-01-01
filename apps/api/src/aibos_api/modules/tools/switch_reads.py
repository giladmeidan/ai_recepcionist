"""The receptionist's own bookings as a switch of diaries asks for them (T354), behind
`integrations.own_bookings.OwnBookings`. Read only.

`in_progress` counts a claim nobody settled yet, for as long as the work behind it can
still go on: a booking's calendar call and its row are bounded by `BOOKING_SECONDS` from
when its claim was committed, and the rest is margin. After that its process is gone,
and if it is not (a machine that slept), its finish asks the calendar's choice again
(`booking._stands`) and says nothing was confirmed."""

import uuid
from collections.abc import Collection
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.integrations.own_bookings import OwnBooking
from aibos_api.modules.tools.booking import (
    BOOKING_SECONDS,
    event_description,
    event_summary,
    lock_claims,
)

__all__ = ["SwitchBookings"]

# Past `BOOKING_SECONDS`: the transactions before and after the bounded work.
_MARGIN_SECONDS = 30.0


class SwitchBookings:
    async def hold(self, session: AsyncSession, business_id: uuid.UUID) -> None:
        await lock_claims(session, business_id)

    async def in_progress(self, session: AsyncSession, business_id: uuid.UUID) -> bool:
        return bool(
            await session.scalar(
                text(
                    "select exists (select from public.booking_claims "
                    "where business_id = :b and outcome is null and created_at > "
                    "now() - make_interval(secs => :seconds))"
                ),
                {"b": business_id, "seconds": BOOKING_SECONDS + _MARGIN_SECONDS},
            )
        )

    async def ahead(
        self,
        session: AsyncSession,
        business_id: uuid.UUID,
        since: datetime,
        *,
        event_ids: Collection[str] = (),
        limit: int,
    ) -> list[OwnBooking]:
        rows = await session.execute(
            text(
                "select id, event_id, calendar_provider as provider, service_id, "
                "service_name, starts_at, ends_at, customer_name, phone "
                "from public.bookings where business_id = :b and not simulated "
                "and calendar_provider <> 'diary' "
                "and (ends_at > :since or event_id = any(:ids)) "
                "order by starts_at, id limit :limit"
            ),
            {"b": business_id, "since": since, "ids": list(event_ids), "limit": limit},
        )
        return [OwnBooking(**row) for row in rows.mappings()]

    async def made_in_diary(
        self, session: AsyncSession, business_id: uuid.UUID, since: datetime
    ) -> list[str]:
        rows = await session.scalars(
            text(
                "select event_id from public.bookings where business_id = :b "
                "and not simulated and calendar_provider = 'diary' "
                "and created_at >= :since"
            ),
            {"b": business_id, "since": since},
        )
        return list(rows)

    def event_text(
        self, service_name: str, customer_name: str, phone: str, person: str
    ) -> tuple[str, str | None]:
        return (
            event_summary(service_name, customer_name, person),
            event_description(phone),
        )

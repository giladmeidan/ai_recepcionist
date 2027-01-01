"""What a switch between Google and our own diary asks of the
receptionist's own bookings (T354).

Here, beside `team_hours.py`, because `diary` may not import `tools`, which keeps the
`bookings` rows and the booking claims: `tools/switch_reads.py` implements the port and
whoever runs a switch hands it over. Every call is inside the caller's transaction and
Row-Level Security; the caller has checked the role."""

import uuid
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

__all__ = ["OwnBooking", "OwnBookings"]


@dataclass(frozen=True)
class OwnBooking:
    """One booking she made, as its row says: the calendar may say another time."""

    id: uuid.UUID
    event_id: str
    provider: str
    service_id: uuid.UUID
    service_name: str
    starts_at: datetime
    ends_at: datetime
    customer_name: str = field(repr=False)
    phone: str = field(repr=False)


class OwnBookings(Protocol):
    async def hold(self, session: AsyncSession, business_id: uuid.UUID) -> None:
        """Let no booking of this business start or finish until the transaction ends.
        Taken AFTER the diary's write lock, never before it."""
        ...

    async def in_progress(self, session: AsyncSession, business_id: uuid.UUID) -> bool:
        """Is a booking being written to the calendar right now?"""
        ...

    async def ahead(
        self,
        session: AsyncSession,
        business_id: uuid.UUID,
        since: datetime,
        *,
        event_ids: Collection[str] = (),
        limit: int,
    ) -> list[OwnBooking]:
        """The bookings in an outside calendar that end after `since` by their row, and
        those of `event_ids` whatever their row says, earliest first, at most
        `limit`."""
        ...

    async def made_in_diary(
        self, session: AsyncSession, business_id: uuid.UUID, since: datetime
    ) -> list[str]:
        """The event ids of the bookings made in our own diary whose rows were written
        at `since` or later. No such id was ever in an outside calendar."""
        ...

    def event_text(
        self, service_name: str, customer_name: str, phone: str, person: str
    ) -> tuple[str, str | None]:
        """The title and the description of an appointment's event in an outside
        calendar: a booking's own, with the person's name."""
        ...

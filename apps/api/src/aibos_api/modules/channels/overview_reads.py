"""What the owner's dashboard "סקירה" reads (T366): the last 7 days in numbers, the same
stretch a week earlier, and the bookings of today and tomorrow. Read only. Any member;
every statement runs in the caller's own session, so Row-Level Security decides, and
every one is filtered by the business as well. No phone number and no message text is
read.

THE DAYS are the business's own, by its time zone and the caller's clock. The WEEK is
today and the 6 days before it, from a local midnight to the end of today (nothing is
dated later than now). THE WEEK BEFORE is the same stretch of the wall clock 7 local
days earlier, so it ends at the same time of day; it is None until the business's first
WhatsApp chat is at least as old as its start. A day the clocks change is 23 or 25 hours
long, and counts as one day.

WHAT IS COUNTED (WhatsApp chats only, so the playground and simulations count nothing):
`customers`, the distinct contacts with an inbound message she answers (`handled_as`
`turn` or `fixed_reply`), by when it was received; `bookings`, those made in the period;
`handoffs`, the chats handed to a person, the owner's own take-over left out;
`unanswered`, the replies whose outcome is `unknown`. A contact with an open block
(T321) counts in none of them but `bookings`, and stays in today's and tomorrow's
bookings: the appointment is still on the calendar."""

import uuid
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from typing import Final
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.identity.businesses import business_zone, get_business
from aibos_api.modules.tools import (
    count_whatsapp_bookings_made,
    count_whatsapp_bookings_starting,
    count_whatsapp_handoff_chats,
    read_whatsapp_bookings_starting,
)

__all__ = ["OverviewView", "read_overview"]

_DAYS: Final = 7
TODAY_LIMIT: Final = 50


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class OverviewCounts(_Model):
    """The four numbers of one period."""

    customers: int = Field(
        description="Distinct customers who wrote on WhatsApp. Blocked ones left out."
    )
    bookings: int = Field(
        description=(
            "Bookings made in the period in WhatsApp chats, by when they were made and "
            "not when they start. Simulated ones left out; blocked customers' kept."
        )
    )
    handoffs: int = Field(
        description=(
            "Chats handed to a person, each once. The owner's own take-over and "
            "blocked customers' chats left out."
        )
    )
    unanswered: int = Field(
        description=(
            "Replies that said she does not know the answer. Blocked customers' left "
            "out."
        )
    )


class OverviewDay(_Model):
    day: date = Field(description="A local day of the business.")
    customers: int = Field(description="Distinct customers who wrote that day.")


class OverviewWeek(OverviewCounts):
    """The last 7 local days, today included."""

    days: list[OverviewDay] = Field(
        description=(
            "Always 7, oldest first, today last, zeros included. A customer who wrote "
            "on two days is in both, and once in `customers`."
        )
    )


class OverviewBooking(_Model):
    id: uuid.UUID
    conversation_id: uuid.UUID = Field(description="The chat it was booked in.")
    starts_at: datetime = Field(description="Shown in the business's time zone.")
    service_name: str
    customer_name: str = Field(description="The name the booking was made under.")


class OverviewToday(_Model):
    items: list[OverviewBooking] = Field(
        description="Earliest first, at most 50 of them."
    )
    total: int = Field(description="How many there are, listed or not.")


class OverviewView(_Model):
    today_date: date = Field(description="Today by the business's clock.")
    has_chats: bool = Field(
        description="A WhatsApp chat ever existed; false: draw no zeros."
    )
    week: OverviewWeek
    previous: OverviewCounts | None = Field(
        description=(
            "The same stretch 7 local days earlier, ending at the same time of day. "
            "Null while the first WhatsApp chat is later than that stretch's start."
        )
    )
    today: OverviewToday = Field(
        description=(
            "Bookings made in WhatsApp chats that start today, by the business's clock."
        )
    )
    tomorrow: int = Field(description="How many such bookings start tomorrow.")


_BLOCKED = text(
    "select contact_id from public.contact_blocks "
    "where business_id = :b and unblocked_at is null"
)
# Per bucket of `edges` (1 is the first) and, on the row whose `day` is null, over all.
_CUSTOMERS = text(
    "select s.day, count(distinct s.contact_id)::int as customers from ("
    "select width_bucket(m.received_at, cast(:edges as timestamptz[])) as day, "
    "m.contact_id from public.channel_messages m "
    "where m.business_id = :b and m.direction = 'inbound' "
    "and m.handled_as in ('turn', 'fixed_reply') "
    "and m.received_at >= :since and m.received_at < :until "
    "and m.contact_id <> all(cast(:blocked as uuid[]))) s "
    "group by grouping sets ((s.day), ())"
)
_UNANSWERED = text(
    "select count(*)::int from public.conversation_events e "
    "join public.conversations c "
    "on c.business_id = e.business_id and c.id = e.conversation_id "
    "where e.business_id = :b and c.channel = 'whatsapp' "
    "and e.kind = 'reply' and e.payload ->> 'outcome' = 'unknown' "
    "and e.created_at >= :since and e.created_at < :until "
    "and c.contact_id <> all(cast(:blocked as uuid[]))"
)
_FIRST_CHAT = text(
    "select min(created_at) from public.conversations "
    "where business_id = :b and channel = 'whatsapp' and contact_id is not null"
)


def _midnight(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=zone)


async def _period(
    session: AsyncSession,
    business_id: uuid.UUID,
    edges: Sequence[datetime],
    blocked: Sequence[uuid.UUID],
) -> tuple[OverviewCounts, dict[int, int]]:
    """The counts from the first edge to the last, and the customers of each step
    between two edges."""
    since, until = edges[0], edges[-1]
    customers = {
        r.day: r.customers
        for r in await session.execute(
            _CUSTOMERS,
            {
                "b": business_id,
                "edges": list(edges),
                "since": since,
                "until": until,
                "blocked": list(blocked),
            },
        )
    }
    unanswered = await session.execute(
        _UNANSWERED,
        {"b": business_id, "since": since, "until": until, "blocked": list(blocked)},
    )
    counts = OverviewCounts(
        customers=customers.pop(None),
        bookings=await count_whatsapp_bookings_made(session, business_id, since, until),
        handoffs=await count_whatsapp_handoff_chats(
            session, business_id, since, until, blocked
        ),
        unanswered=unanswered.scalar_one(),
    )
    return counts, customers


async def read_overview(
    session: AsyncSession, business_id: uuid.UUID, *, now: datetime
) -> OverviewView:
    """The dashboard's numbers at `now` (aware), as the module docstring says. Any
    member; a stranger or another business's id is 404."""
    zone = business_zone((await get_business(session, business_id)).time_zone)
    local = now.astimezone(zone)
    today = local.date()
    first_day = today - timedelta(days=_DAYS - 1)
    days = [first_day + timedelta(days=i) for i in range(_DAYS)]
    blocked = [
        r.contact_id for r in await session.execute(_BLOCKED, {"b": business_id})
    ]

    week, per_day = await _period(
        session,
        business_id,
        [_midnight(d, zone) for d in [*days, today + timedelta(days=1)]],
        blocked,
    )

    # The wall clock 7 days back, not 7 times 24 hours.
    earlier = [
        _midnight(first_day - timedelta(days=_DAYS), zone),
        datetime.combine(today - timedelta(days=_DAYS), local.time(), tzinfo=zone),
    ]
    first_chat = (
        await session.execute(_FIRST_CHAT, {"b": business_id})
    ).scalar_one_or_none()
    previous = None
    if first_chat is not None and first_chat <= earlier[0]:
        previous, _ = await _period(session, business_id, earlier, blocked)

    # Today's and tomorrow's appointments.
    midnights = [_midnight(today + timedelta(days=i), zone) for i in range(3)]
    listed = await read_whatsapp_bookings_starting(
        session, business_id, midnights[0], midnights[1], TODAY_LIMIT
    )
    return OverviewView(
        today_date=today,
        has_chats=first_chat is not None,
        week=OverviewWeek(
            days=[
                OverviewDay(day=day, customers=per_day.get(number, 0))
                for number, day in enumerate(days, start=1)
            ],
            **week.model_dump(),
        ),
        previous=previous,
        today=OverviewToday(
            items=[
                OverviewBooking(
                    id=b.id,
                    conversation_id=b.conversation_id,
                    starts_at=b.starts_at,
                    service_name=b.service_name,
                    customer_name=b.customer_name,
                )
                for b in listed
                if b.conversation_id is not None  # never: found through its chat
            ],
            total=await count_whatsapp_bookings_starting(
                session, business_id, midnights[0], midnights[1]
            ),
        ),
        tomorrow=await count_whatsapp_bookings_starting(
            session, business_id, midnights[1], midnights[2]
        ),
    )

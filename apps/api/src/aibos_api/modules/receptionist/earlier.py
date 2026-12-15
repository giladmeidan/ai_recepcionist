"""A returning customer's earlier bookings, as a turn of the core sees them (T324,
ADR-037 decisions 2 to 5).

THE CORE READS BY CONVERSATION. A turn whose conversation names a contact (a WhatsApp
chat: `BegunTurn.contact_id`, read from the conversation row in the claim, never from
the channel's `Inbound`) reads, in its own short transaction (`turn.read_context`), that
contact's upcoming bookings made in its other chats (`tools.upcoming_bookings`). A
playground or simulation chat has no contact: no read and no calendar call.

ONCE PER CHAT (decision 3, the owner's amendment). The calendar is read back
(`tools.read_back`, no transaction open, bounded) on the chat's first turn that lists
bookings, and again only when the listed bookings change: a booking the stored result
does not cover. Other turns reuse the result stored with the chat: an `action` event
whose payload is `{"bookings_read": {"checks": [...]}}` (the booking ids, held, gone or
unconfirmed, and a held event's times; never a name), written in a short transaction of
its own under the conversation's lock, beside T301's `read` events. No new table. It
backs no claim and is shown neither to a page nor, as such, to the model
(`conversations.turn_views` leaves it out): the model sees only the block a turn makes
from it (`prompt.earlier_block`). With no calendar nothing is stored: there
was nothing to read, and the next turn costs nothing to try again. Right before a
`create_booking` while the contact has an upcoming booking, the calendar is read again
(`loop.py`), and that result is stored the same way.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from aibos_api.modules.receptionist.conversations import (
    BOOKINGS_READ,
    BegunTurn,
    EventRow,
    SessionScope,
    is_open,
    lock_conversation,
    read_events,
    write_event,
)
from aibos_api.modules.tools import (
    BookingCheck,
    CalendarPort,
    EarlierBooking,
    Upcoming,
    listed_bookings,
    read_back,
)


@dataclass(frozen=True)
class Earlier:
    """What a turn's block lists: the bookings, nearest first, and whether more exist
    than the bound lets it list."""

    bookings: tuple[EarlierBooking, ...] = ()
    more: bool = False


def stored_checks(rows: Sequence[EventRow]) -> dict[uuid.UUID, BookingCheck] | None:
    """The chat's latest stored read-back, by booking id; None when it has none."""
    kept = [r for r in rows if r.kind == "action" and BOOKINGS_READ in r.payload]
    if not kept:
        return None
    checks = kept[-1].payload[BOOKINGS_READ]["checks"]
    return {c.booking_id: c for c in map(BookingCheck.from_json, checks)}


async def keep_checks(
    scope: SessionScope, turn: BegunTurn, checks: Iterable[BookingCheck]
) -> bool:
    """Store a read-back with the chat, in a short transaction of its own under the
    conversation's lock. False (and nothing written) when the turn is no longer open."""
    async with scope() as session:
        await lock_conversation(session, turn.conversation_id)
        rows = await read_events(session, turn.business_id, turn.conversation_id)
        if not is_open(rows, turn.turn):
            return False
        await write_event(
            session,
            turn.business_id,
            turn.conversation_id,
            seq=rows[-1].seq + 1,
            turn=turn.turn,
            kind="action",
            payload={BOOKINGS_READ: {"checks": [c.as_json() for c in checks]}},
        )
    return True


async def checked_against_calendar(
    scope: SessionScope,
    turn: BegunTurn,
    upcoming: Upcoming,
    calendar: CalendarPort | None,
    now: datetime,
    stored: dict[uuid.UUID, BookingCheck] | None = None,
) -> Earlier | None:
    """The bookings a turn lists: `stored` when it covers every one read (the chat's
    earlier result), else a new read-back, stored (with a calendar). None when the turn
    was closed meanwhile (the caller ends it); no rows, nothing to list, no call."""
    if not upcoming.rows:
        return Earlier()
    if stored is not None and all(r.booking_id in stored for r in upcoming.rows):
        checks = stored
    else:
        found = await read_back(calendar, upcoming.rows, now)
        if calendar is not None and not await keep_checks(scope, turn, found):
            return None
        checks = {c.booking_id: c for c in found}
    return Earlier(listed_bookings(upcoming.rows, checks), upcoming.more)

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

IN OUR OWN DIARY (T354) every turn reads it again: it is our own database, and what the
desk changed must be said at once, also of an appointment that came from Google. What is
stored there is written only when it changed, and is used by no later turn: not while
the diary is paused and there is no calendar, nor after a switch back.

Nor is what GOOGLE said used again after such a switch. So before a stored result is
used, our diary is asked what it has of the listed bookings (`tools.diary_has`, one
short read, no Google call): one that has any of them, is in use, or does not answer
means asking the calendar again. A business that was never on our diary has none, and
there Google is read once per chat, as decided.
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
    DiaryRecord,
    EarlierBooking,
    Upcoming,
    diary_has,
    knows_people,
    listed_bookings,
    read_back,
)


@dataclass(frozen=True)
class Earlier:
    """What a turn's block lists: the bookings, nearest first, and whether more exist
    than the bound lets it list. `gone`: the bookings that no longer stand."""

    bookings: tuple[EarlierBooking, ...] = ()
    more: bool = False
    gone: frozenset[uuid.UUID] = frozenset()


def stored_checks(rows: Sequence[EventRow]) -> dict[uuid.UUID, BookingCheck] | None:
    """The chat's latest stored read-back, by booking id; None when it has none."""
    kept = [r for r in rows if r.kind == "action" and BOOKINGS_READ in r.payload]
    if not kept:
        return None
    checks = kept[-1].payload[BOOKINGS_READ]["checks"]
    return {c.booking_id: c for c in map(BookingCheck.from_json, checks)}


def heard_of(rows: Sequence[EventRow]) -> frozenset[uuid.UUID]:
    """The bookings that some read-back of this chat found standing, or not confirmed:
    she may have spoken of them."""
    return frozenset(
        check.booking_id
        for row in rows
        if row.kind == "action" and BOOKINGS_READ in row.payload
        for check in map(BookingCheck.from_json, row.payload[BOOKINGS_READ]["checks"])
        if check.state != "gone"
    )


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
    record: DiaryRecord | None = None,
) -> Earlier | None:
    """The bookings a turn lists: `stored` when it covers every one read (the chat's
    earlier result) and our own diary has no part in it, then or now, else a new
    read-back, stored (with a calendar). `record` is that diary, for a turn whose
    calendar does not bring it. None when the turn was closed meanwhile (the caller ends
    it); no rows, nothing to list, no call."""
    if not upcoming.rows:
        return Earlier()
    kept = stored or {}
    has = await diary_has(calendar, record, upcoming.rows)
    never_ours = has is not None and not has.in_use and not has.bookings
    if (
        never_ours
        and not knows_people(calendar)
        and all(
            r.booking_id in kept and not kept[r.booking_id].by_diary
            for r in upcoming.rows
        )
    ):
        checks = kept
    else:
        found = await read_back(calendar, upcoming.rows, now, has)
        checks = {c.booking_id: c for c in found}
        new = stored is None or any(kept.get(c.booking_id) != c for c in found)
        if calendar is not None and new and not await keep_checks(scope, turn, found):
            return None
    return Earlier(
        listed_bookings(upcoming.rows, checks),
        upcoming.more,
        frozenset(
            r.booking_id for r in upcoming.rows if checks[r.booking_id].state == "gone"
        ),
    )

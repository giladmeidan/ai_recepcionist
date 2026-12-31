"""Where one WhatsApp chat stands, read in one statement by the database's clock (T309,
ADR-042): the ONE definition the routes use for "paused", "the window is open" and
"her live chat", so a refusal and a screen never disagree.

PAUSED is the turn job's rule (`turn._claim`), written the same way: the chat has a
`handoffs` row, no `conversation_resumes` row, is the contact's newest WhatsApp chat
and has had an event within `IDLE_SECONDS` (a chat idle for a day is over, Q3: her next
message starts a new one and the old handoff stays listed).

THE WINDOW is open while the contact's newest message that a turn answers (typed text,
a tap, a voice note or a picture: `handled_as` `turn` or `fixed_reply`; a reaction we
ignore opens nothing we rely on) was sent at most `window_hours` ago, by the database's
clock. `window_closes_at` is that message's time plus the window.

ANSWERED (T360) says whether a person of the business has answered her in a chat: a
staff reply of that chat, written after her newest message that a turn answers was
received, whose delivery did not fail (one still queued is an answer). A paused chat
that is not answered WAITS for a person (`inbox_reads`).

A route that WRITES takes the contact's advisory lock first (`lock_contact`, the same
key the turn job and the webhook take), then reads the state, so a customer's message is
either taken silently before the write or answered after it."""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.channels.inbox import newest_answerable_sql
from aibos_api.modules.channels.port import MessagingCapabilities
from aibos_api.modules.channels.turn import IDLE_SECONDS
from aibos_api.modules.tools import handed_off_sql

__all__ = ["ChatState", "lock_contact", "read_chat_state", "staff_answered_sql"]

WINDOW_HOURS = MessagingCapabilities().window_hours

_CONTACT_OF = text(
    "select c.contact_id from public.conversations c "
    "where c.business_id = :b and c.id = :c and c.channel = 'whatsapp' "
    "and c.contact_id is not null"
)
_LOCK = text(
    "select pg_advisory_xact_lock(hashtext('channels.contact'), hashtext(:contact))"
)


def staff_answered_sql(business: str, conversation: str, contact: str) -> str:
    """`exists (...)`: ANSWERED, as above. The three are SQL expressions (a column or a
    bind name) of the chat and its contact."""
    return (
        "exists (select 1 from public.staff_replies s "
        f"where s.business_id = {business} and s.conversation_id = {conversation} "
        "and s.created_at > coalesce((select max(i.received_at) "
        "from public.channel_messages i "
        f"where i.business_id = {business} and i.contact_id = {contact} "
        "and i.direction = 'inbound' "
        "and i.handled_as in ('turn', 'fixed_reply')), '-infinity') "
        "and not exists (select 1 from public.channel_messages o "
        "where o.business_id = s.business_id and o.staff_reply_id = s.id "
        "and o.delivery_status = 'failed'))"
    )


_STATE = text(
    "select c.contact_id, "
    "not exists (select 1 from public.conversations n "
    "where n.business_id = c.business_id and n.contact_id = c.contact_id "
    "and n.channel = 'whatsapp' and (n.created_at, n.id) > (c.created_at, c.id)) "
    "as is_newest, "
    "extract(epoch from (now() - coalesce((select max(e.created_at) "
    "from public.conversation_events e where e.business_id = c.business_id "
    "and e.conversation_id = c.id), c.created_at)))::float8 as idle, "
    f"{handed_off_sql('c.business_id', 'c.id')} as handed, "
    "exists (select 1 from public.conversation_resumes r "
    "where r.business_id = c.business_id and r.conversation_id = c.id) as resumed, "
    "l.sent_at, l.connection_id, "
    f"{staff_answered_sql('c.business_id', 'c.id', 'c.contact_id')} as answered, "
    "coalesce(now() - l.sent_at <= make_interval(hours => :hours), false) "
    "as window_open "
    "from public.conversations c "
    f"left join lateral {newest_answerable_sql('c.business_id', 'c.contact_id')} "
    "l on true "
    "where c.business_id = :b and c.id = :c and c.channel = 'whatsapp' "
    "and c.contact_id is not null"
)


@dataclass(frozen=True)
class ChatState:
    conversation_id: uuid.UUID
    contact_id: uuid.UUID
    is_newest: bool
    idle_seconds: float
    handed: bool
    resumed: bool
    answered: bool  # a person of the business answered her last message
    window_open: bool
    window_opened_at: datetime | None  # when her newest message was sent
    connection_id: uuid.UUID | None  # the connection that received it

    @property
    def live(self) -> bool:
        """The contact's newest chat, not given back and not gone quiet for a day: the
        one her next message goes into."""
        return self.is_newest and not self.resumed and self.idle_seconds <= IDLE_SECONDS

    @property
    def paused(self) -> bool:
        return self.handed and self.live


async def lock_contact(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> bool:
    """Take the lock of the chat's contact (until the transaction ends). False: there
    is no such WhatsApp chat in this business, as far as the caller may see."""
    contact = (
        await session.execute(_CONTACT_OF, {"b": business_id, "c": conversation_id})
    ).scalar_one_or_none()
    if contact is None:
        return False
    await session.execute(_LOCK, {"contact": str(contact)})
    return True


async def read_chat_state(
    session: AsyncSession, business_id: uuid.UUID, conversation_id: uuid.UUID
) -> ChatState | None:
    """The chat's state, or None when it is not a WhatsApp chat of this business that
    the
    caller may see (another business's, a playground's or a simulation's, or
    nothing)."""
    row = (
        await session.execute(
            _STATE,
            {"b": business_id, "c": conversation_id, "hours": WINDOW_HOURS},
        )
    ).one_or_none()
    if row is None:
        return None
    return ChatState(
        conversation_id=conversation_id,
        contact_id=row.contact_id,
        is_newest=bool(row.is_newest),
        idle_seconds=row.idle,
        handed=bool(row.handed),
        resumed=bool(row.resumed),
        answered=bool(row.answered),
        window_open=bool(row.window_open),
        window_opened_at=row.sent_at,
        connection_id=row.connection_id,
    )

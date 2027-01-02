"""What the owner's inbox "שיחות" reads of the tools' own tables (T309 review M2,
ADR-042): `handoffs`, `bookings`, `leads`, `messages_taken` and `tool_invocations` stay
private to `tools`, and `channels` reads them only through this file.

Two kinds of read. The READ FUNCTIONS (`read_chat_handoffs`, ...) are one statement
each, run in the caller's session (so Row-Level Security still decides), filtered by the
business, bounded by a `limit` the caller takes from a setting, oldest first (the
contact's bookings: the latest start first). The NAMED SQL FRAGMENTS are for the one
aggregate query of the customers' list, which counts them per chat inside a larger
statement and cannot be split without a round trip per chat: `handed_off_sql` (a chat
has a handoff) and `chat_tool_counts_sql` (the five counts of a chat). Both are text
built from fixed pieces and an alias the caller names (never a request value); the
values (`:b`, `:c`) stay bind parameters. A simulated booking is never counted or listed
(`not simulated`, a second line behind the fact that a simulation's chat is no WhatsApp
chat).

The names she gave and the numbers she left (T367) are three more fragments, for the
list, the chat and the search: `customer_name_sql`, `given_matches_sql` and
`number_matches_sql`. The search's typed values are the binds `:q` (the words),
`:full`, `:local` and `:tail` (digits; see `number_matches_sql`), each null when it asks
for nothing.

The owner's dashboard "סקירה" (T366) reads here too, through `channels`: four read
functions over WhatsApp chats only, between two instants (`since` included, `until`
not)."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

__all__ = [
    "BookingRecord",
    "HandoffRecord",
    "LeadRecord",
    "MessageTakenRecord",
    "chat_tool_counts_sql",
    "count_whatsapp_bookings_made",
    "count_whatsapp_bookings_starting",
    "count_whatsapp_handoff_chats",
    "customer_name_sql",
    "given_matches_sql",
    "handed_off_sql",
    "number_matches_sql",
    "read_chat_handoffs",
    "read_chat_leads",
    "read_chat_messages_taken",
    "read_contact_bookings",
    "read_whatsapp_bookings_starting",
]

_IDENT: Final = frozenset("abcdefghijklmnopqrstuvwxyz_.0123456789")


def _ident(name: str) -> str:
    """A column or alias a caller names in code (`c.business_id`, `:b`): never a request
    value. Refused when it holds anything else."""
    if not name or not set(name.lower().replace(":", "")) <= _IDENT:
        raise ValueError("not a plain identifier")
    return name


def handed_off_sql(business: str, conversation: str) -> str:
    """`exists (...)`: the chat has a handoff (the model's, the contact-limit line's or
    the owner's take-over), for the SQL of the turn job and of the chat's state."""
    b, c = _ident(business), _ident(conversation)
    return (
        "exists (select 1 from public.handoffs h "
        f"where h.business_id = {b} and h.conversation_id = {c})"
    )


_REFUSED: Final = " and x.status = 'refused'"


def _count(table: str, chat: str, extra: str = "") -> str:
    return (
        f"(select count(*) from public.{table} x "
        f"where x.business_id = {chat}.business_id "
        f"and x.conversation_id = {chat}.id{extra})"
    )


def chat_tool_counts_sql(chat: str = "c") -> str:
    """Five select-list items, per chat `chat` (an alias of `public.conversations`):
    `handoffs`, `bookings` (never a simulated one), `messages` (taken), `leads` and
    `refused_tools` (a tool call the code refused)."""
    c = _ident(chat)
    return ", ".join(
        (
            f"{_count('handoffs', c)} as handoffs",
            f"{_count('bookings', c, ' and not x.simulated')} as bookings",
            f"{_count('messages_taken', c)} as messages",
            f"{_count('leads', c)} as leads",
            f"{_count('tool_invocations', c, _REFUSED)} as refused_tools",
        )
    )


def number_matches_sql(phone: str) -> str:
    """A condition: the E.164 number `phone` (a column) holds what was typed: `:full`
    anywhere in its digits, `:local` at their start, or `:tail` in its last four. A
    null bind, or a null number, matches nothing."""
    p = _ident(phone)
    return (
        f"(strpos(substr({p}, 2), cast(:full as text)) > 0 "
        f"or strpos(substr({p}, 2), cast(:local as text)) = 1 "
        f"or strpos(right({p}, 4), cast(:tail as text)) > 0)"
    )


def _given_sql(business: str, contact: str) -> str:
    """What the contact gave, over her WhatsApp chats: `customer_name`, `phone` (the
    number she left in a message or a lead; none for a booking), `created_at`, `source`
    and `id`. Bookings (never a simulated one), messages taken and leads."""
    b, c = _ident(business), _ident(contact)
    parts = (
        ("bookings", "null::text", 1, " and not x.simulated"),
        ("messages_taken", "x.phone", 2, ""),
        ("leads", "x.phone", 3, ""),
    )
    return " union all ".join(
        f"select x.customer_name, {phone} as phone, x.created_at, {source} as source, "
        f"x.id from public.{table} x join public.conversations v "
        "on v.business_id = x.business_id and v.id = x.conversation_id "
        f"where x.business_id = {b} and v.contact_id = {c} "
        f"and v.channel = 'whatsapp'{extra}"
        for table, phone, source, extra in parts
    )


def customer_name_sql(business: str, contact: str) -> str:
    """A scalar subquery: the newest name the contact gave, null when she gave none.
    Her words, not a verified name. Of two at the same instant, a booking's is taken,
    then a message's."""
    return (
        f"(select g.customer_name from ({_given_sql(business, contact)}) g "
        "order by g.created_at desc, g.source, g.id desc limit 1)"
    )


def given_matches_sql(business: str, contact: str) -> str:
    """`exists (...)`: a name she gave, any of them, holds `:q` (case-insensitive,
    plain text), or a number she left matches (`number_matches_sql`)."""
    return (
        f"exists (select 1 from ({_given_sql(business, contact)}) g "
        "where strpos(lower(g.customer_name), lower(cast(:q as text))) > 0 "
        f"or {number_matches_sql('g.phone')})"
    )


@dataclass(frozen=True)
class HandoffRecord:
    id: uuid.UUID
    reason: str
    summary: str
    created_at: datetime


@dataclass(frozen=True)
class MessageTakenRecord:
    id: uuid.UUID
    customer_name: str
    phone: str
    message: str
    created_at: datetime


@dataclass(frozen=True)
class LeadRecord:
    id: uuid.UUID
    customer_name: str
    phone: str
    service_name: str | None
    note: str
    created_at: datetime


@dataclass(frozen=True)
class BookingRecord:
    id: uuid.UUID
    conversation_id: uuid.UUID | None  # None: that chat was deleted as old (T384)
    service_name: str
    starts_at: datetime
    ends_at: datetime
    customer_name: str
    created_at: datetime


_HANDOFFS = text(
    "select id, reason, summary, created_at from public.handoffs "
    "where business_id = :b and conversation_id = :c order by created_at, id limit :n"
)
_TAKEN = text(
    "select id, customer_name, phone, message, created_at from public.messages_taken "
    "where business_id = :b and conversation_id = :c order by created_at, id limit :n"
)
_LEADS = text(
    "select id, customer_name, phone, service_name, note, created_at "
    "from public.leads where business_id = :b and conversation_id = :c "
    "order by created_at, id limit :n"
)
# The contact's own bookings, in any of its chats (T324): from the rows, never the
# calendar; a simulated one has no contact and is also left out by its flag.
_BOOKINGS = text(
    "select id, conversation_id, service_name, starts_at, ends_at, customer_name, "
    "created_at from public.bookings where business_id = :b and contact_id = :contact "
    "and not simulated order by starts_at desc, id limit :n"
)

# The dashboard's: a booking or a handoff of a WhatsApp chat only.
_WHATSAPP_BOOKINGS = (
    "from public.bookings b join public.conversations c "
    "on c.business_id = b.business_id and c.id = b.conversation_id "
    "where b.business_id = :b and c.channel = 'whatsapp' and not b.simulated"
)
_STARTING = " and b.starts_at >= :since and b.starts_at < :until"
_BOOKINGS_MADE = text(
    f"select count(*) {_WHATSAPP_BOOKINGS} "
    "and b.created_at >= :since and b.created_at < :until"
)
_BOOKINGS_STARTING = text(f"select count(*) {_WHATSAPP_BOOKINGS}{_STARTING}")
_BOOKINGS_LIST = text(
    "select b.id, b.conversation_id, b.service_name, b.starts_at, b.ends_at, "
    f"b.customer_name, b.created_at {_WHATSAPP_BOOKINGS}{_STARTING} "
    "order by b.starts_at, b.id limit :n"
)
# The owner's own take-over is not a customer the receptionist handed to a person.
_HANDOFF_CHATS = text(
    "select count(distinct h.conversation_id) from public.handoffs h "
    "join public.conversations c "
    "on c.business_id = h.business_id and c.id = h.conversation_id "
    "where h.business_id = :b and c.channel = 'whatsapp' "
    "and h.reason <> 'owner_took_over' "
    "and h.created_at >= :since and h.created_at < :until "
    "and c.contact_id <> all(cast(:excluded as uuid[]))"
)


async def count_whatsapp_handoff_chats(
    session: AsyncSession,
    business_id: uuid.UUID,
    since: datetime,
    until: datetime,
    excluded_contacts: Sequence[uuid.UUID],
) -> int:
    """The WhatsApp chats handed to a person in the period, each once; the chats of
    `excluded_contacts` are left out."""
    found = await session.execute(
        _HANDOFF_CHATS,
        {
            "b": business_id,
            "since": since,
            "until": until,
            "excluded": list(excluded_contacts),
        },
    )
    return int(found.scalar_one())


async def count_whatsapp_bookings_made(
    session: AsyncSession, business_id: uuid.UUID, since: datetime, until: datetime
) -> int:
    """The bookings MADE in the period in WhatsApp chats, never a simulated one."""
    found = await session.execute(
        _BOOKINGS_MADE, {"b": business_id, "since": since, "until": until}
    )
    return int(found.scalar_one())


async def count_whatsapp_bookings_starting(
    session: AsyncSession, business_id: uuid.UUID, since: datetime, until: datetime
) -> int:
    """The WhatsApp bookings that START in the period, never a simulated one."""
    found = await session.execute(
        _BOOKINGS_STARTING, {"b": business_id, "since": since, "until": until}
    )
    return int(found.scalar_one())


async def read_whatsapp_bookings_starting(
    session: AsyncSession,
    business_id: uuid.UUID,
    since: datetime,
    until: datetime,
    limit: int,
) -> list[BookingRecord]:
    """The WhatsApp bookings that start in the period, earliest first."""
    rows = await session.execute(
        _BOOKINGS_LIST,
        {"b": business_id, "since": since, "until": until, "n": limit},
    )
    return [
        BookingRecord(
            r.id,
            r.conversation_id,
            r.service_name,
            r.starts_at,
            r.ends_at,
            r.customer_name,
            r.created_at,
        )
        for r in rows
    ]


async def read_chat_handoffs(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    limit: int,
) -> list[HandoffRecord]:
    rows = await session.execute(
        _HANDOFFS, {"b": business_id, "c": conversation_id, "n": limit}
    )
    return [HandoffRecord(r.id, r.reason, r.summary, r.created_at) for r in rows]


async def read_chat_messages_taken(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    limit: int,
) -> list[MessageTakenRecord]:
    rows = await session.execute(
        _TAKEN, {"b": business_id, "c": conversation_id, "n": limit}
    )
    return [
        MessageTakenRecord(r.id, r.customer_name, r.phone, r.message, r.created_at)
        for r in rows
    ]


async def read_chat_leads(
    session: AsyncSession,
    business_id: uuid.UUID,
    conversation_id: uuid.UUID,
    limit: int,
) -> list[LeadRecord]:
    rows = await session.execute(
        _LEADS, {"b": business_id, "c": conversation_id, "n": limit}
    )
    return [
        LeadRecord(r.id, r.customer_name, r.phone, r.service_name, r.note, r.created_at)
        for r in rows
    ]


async def read_contact_bookings(
    session: AsyncSession, business_id: uuid.UUID, contact_id: uuid.UUID, limit: int
) -> list[BookingRecord]:
    rows = await session.execute(
        _BOOKINGS, {"b": business_id, "contact": contact_id, "n": limit}
    )
    return [
        BookingRecord(
            r.id,
            r.conversation_id,
            r.service_name,
            r.starts_at,
            r.ends_at,
            r.customer_name,
            r.created_at,
        )
        for r in rows
    ]

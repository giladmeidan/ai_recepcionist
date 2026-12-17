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
chat)."""

import uuid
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
    "handed_off_sql",
    "read_chat_handoffs",
    "read_chat_leads",
    "read_chat_messages_taken",
    "read_contact_bookings",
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
    conversation_id: uuid.UUID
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

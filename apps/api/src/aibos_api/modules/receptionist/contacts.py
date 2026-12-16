"""Contacts: one customer of one business, found by the id their channel gave (T315,
ADR-021 decision 5, ADR-031 decision 3).

A contact has channel identities (a WhatsApp user id, the one value the provider always
sends) and, when known, an E.164 phone. THE PHONE IS VERIFIED ONLY WHEN THE CHANNEL SENT
IT: a number a customer typed into a message is never stored here (the receptionist's
tools take it as an argument, and the model's own is not trusted). `contact_for_core`
hands the conversation core a phone only when it is verified, which is the phone the
booking tools take instead of the model's (ADR-021).

These functions run in a JOB session of the contact's business (`business_scope`,
ADR-032): the webhook and the worker are the only writers, as `aibos_job`, which holds
INSERT on `contacts` and `contact_identities` and UPDATE of the phone and its verified
flag only. Nothing here deletes or merges: a user id that changes makes a second
contact, a known case for the pilot (ADR-031 decision 3).

One transaction resolves one identity at a time: the identity's advisory lock is taken
first, so two webhooks for a new customer make one contact, not two."""

import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.receptionist.models import Contact

__all__ = [
    "ContactRecord",
    "contact_for_core",
    "new_contacts_by_day",
    "normalize_phone",
    "resolve_contact",
]

_E164 = re.compile(r"^\+[1-9][0-9]{6,14}$")
_DIGITS = re.compile(r"^[0-9]{7,15}$")


@dataclass(frozen=True)
class ContactRecord:
    id: uuid.UUID
    phone: str | None
    phone_verified: bool


def normalize_phone(raw: str | None) -> str | None:
    """A provider's phone as E.164, or None. WhatsApp sends digits with no `+`
    (`972501234567`); anything that is not 7 to 15 digits, with or without the `+`, is
    not a phone and is dropped, never repaired."""
    if raw is None:
        return None
    candidate = raw.strip()
    if _DIGITS.match(candidate):
        candidate = "+" + candidate
    return candidate if _E164.match(candidate) else None


async def resolve_contact(
    session: AsyncSession,
    business_id: uuid.UUID,
    channel: str,
    provider_user_id: str,
    phone: str | None = None,
) -> ContactRecord:
    """The contact of this identity, made when there is none. `phone`, when the channel
    sent one that is E.164 once normalized, is stored as verified: on a new contact,
    or on an existing one that had none or another (a customer who changed number is
    the same contact, ADR-032's follow-up)."""
    verified = normalize_phone(phone)
    # The lock is per identity, so a contact is made once however many webhooks race.
    await session.execute(
        text(
            "select pg_advisory_xact_lock("
            "hashtext('contacts.identity'), hashtext(:key))"
        ),
        {"key": f"{business_id}:{channel}:{provider_user_id}"},
    )
    row = (
        await session.execute(
            text(
                "select c.id, c.phone, c.phone_verified "
                "from public.contact_identities i "
                "join public.contacts c "
                "on c.business_id = i.business_id and c.id = i.contact_id "
                "where i.business_id = :business and i.channel = :channel "
                "and i.provider_user_id = :user"
            ),
            {"business": business_id, "channel": channel, "user": provider_user_id},
        )
    ).first()
    if row is None:
        made = (
            await session.execute(
                text(
                    "insert into public.contacts (business_id, phone, phone_verified) "
                    "values (:business, :phone, :verified) returning id"
                ),
                {
                    "business": business_id,
                    "phone": verified,
                    "verified": verified is not None,
                },
            )
        ).scalar_one()
        await session.execute(
            text(
                "insert into public.contact_identities "
                "(business_id, channel, provider_user_id, contact_id) "
                "values (:business, :channel, :user, :contact)"
            ),
            {
                "business": business_id,
                "channel": channel,
                "user": provider_user_id,
                "contact": made,
            },
        )
        return ContactRecord(made, verified, verified is not None)
    if verified is not None and (row.phone != verified or not row.phone_verified):
        await session.execute(
            text(
                "update public.contacts set phone = :phone, phone_verified = true "
                "where business_id = :business and id = :id"
            ),
            {"phone": verified, "business": business_id, "id": row.id},
        )
        return ContactRecord(row.id, verified, True)
    return ContactRecord(row.id, row.phone, row.phone_verified)


def contact_for_core(record: ContactRecord) -> Contact:
    """What the core is told: the phone, only when the channel verified it."""
    return Contact(phone=record.phone if record.phone_verified else None)


async def new_contacts_by_day(
    session: AsyncSession,
    business_id: uuid.UUID,
    start: datetime,
    end: datetime,
    time_zone: str,
) -> dict[date, int]:
    """How many contacts were made in `[start, end)` (aware instants) on each local day
    of `time_zone` (an IANA name), days with none absent (T458: the new-contacts signal
    of `make billing-shadow`; only the WhatsApp door makes a contact). COUNTS ONLY: no
    id, phone or name leaves. Any session that may read the table (a member's)."""
    rows = await session.execute(
        text(
            "select (created_at at time zone :zone)::date, count(*) "
            "from public.contacts where business_id = :b "
            "and created_at >= :start and created_at < :end group by 1"
        ),
        {"b": business_id, "zone": time_zone, "start": start, "end": end},
    )
    return {day: int(count) for day, count in rows.all()}

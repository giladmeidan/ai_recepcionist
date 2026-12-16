"""The billing account: the buyer's legal details for a tax invoice (T452, ADR-038).

One row per business, every field empty until an owner or administrator fills it. The
database lets only those two roles read or write it; the checks here are the form's
(the same shapes the table's checks hold, so a refusal is a clean 422 and not a 23514).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.audit.service import AuditAction, AuditTarget, record

__all__ = [
    "ADDRESS_MAX",
    "EMAIL",
    "EMAIL_MAX",
    "LEGAL_NAME_MAX",
    "TAX_NUMBER",
    "Account",
    "AccountDetails",
    "read_account",
    "save_account",
]

LEGAL_NAME_MAX = 200
ADDRESS_MAX = 300
EMAIL_MAX = 320
TAX_NUMBER = re.compile(r"[0-9]{8,9}")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


@dataclass(frozen=True, slots=True)
class AccountDetails:
    """What the owner types; None is empty."""

    legal_name: str | None = None
    tax_number: str | None = None
    address: str | None = None
    billing_email: str | None = None


@dataclass(frozen=True, slots=True)
class Account(AccountDetails):
    currency: str = "ILS"


_SELECT = (
    "select legal_name, tax_number, address, billing_email, currency "
    "from public.billing_accounts where business_id = :b"
)
_UPSERT = (
    "insert into public.billing_accounts (business_id, legal_name, tax_number, "
    "address, billing_email) values (:b, :legal_name, :tax_number, :address, "
    ":billing_email) "
    "on conflict (business_id) do update set legal_name = excluded.legal_name, "
    "tax_number = excluded.tax_number, address = excluded.address, "
    "billing_email = excluded.billing_email, updated_at = now() "
    "returning legal_name, tax_number, address, billing_email, currency"
)


async def read_account(session: AsyncSession, business_id: uuid.UUID) -> Account:
    """The account, or an empty one (default currency) when none was saved. The caller
    is an owner or administrator; for any other role the database returns no row."""
    row = (await session.execute(text(_SELECT), {"b": business_id})).one_or_none()
    return Account() if row is None else Account(*tuple(row))


async def save_account(
    session: AsyncSession, business_id: uuid.UUID, details: AccountDetails
) -> Account:
    """Replace the four details (None clears one) and write `billing_account.updated`
    with the count of fields now filled: never a value."""
    row = (
        await session.execute(
            text(_UPSERT),
            {
                "b": business_id,
                "legal_name": details.legal_name,
                "tax_number": details.tax_number,
                "address": details.address,
                "billing_email": details.billing_email,
            },
        )
    ).one()
    account = Account(*tuple(row))
    filled = sum(
        v is not None
        for v in (
            account.legal_name,
            account.tax_number,
            account.address,
            account.billing_email,
        )
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.BILLING_ACCOUNT_UPDATED,
        target_type=AuditTarget.BILLING_ACCOUNT,
        target_id=business_id,
        payload={"filled": filled},
    )
    return account

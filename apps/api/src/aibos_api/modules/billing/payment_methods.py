"""The card on file (T457, ADR-041; the token is sealed as ADR-033 says).

One ACTIVE card per business. What is stored: the provider, the last four digits and the
expiry (what the owner sees) and the provider's token SEALED by `core/credentials.py`,
bound to `<business>|<method id>|billing.card_token`: a row copied to another business
or method does not open. No token, nonce or ciphertext reaches a route, a log line, an
audit payload or a job payload; `CardSummary` has none of them.

WHO WRITES. The job principal (`save_card`): the job `billing.save_card` after an
owner's card setup (T460, `card_setup.py`), and the local script
`scripts/billing_card.py`. Saving a card replaces the active one (it is marked
`replaced`, never deleted or revived) and makes collection due at once, so a card that
declined is tried again without waiting for the schedule. Two saves for one business
run one after the other (an advisory lock), and a save that names its row's id saves it
once: a second one finds the row, active or replaced, and writes nothing. A save that
names when its setup started is refused if a card was saved since (`CardSuperseded`).

WHEN IT CANNOT BE OPENED. No key on this machine: `CredentialsNotConfigured`, nothing is
written, and a charge is neither tried nor counted against the customer. A key or a row
that does not open: `CredentialUnreadable`; the charge job records the attempt as
`payment_method_unreadable` (a failed attempt, no provider call).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.credentials import (
    CredentialBinding,
    CredentialKeyring,
    SealedCredential,
)
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.billing.payment_port import CardToken, PaymentMethodInfo

__all__ = [
    "CARD_PURPOSE",
    "ActiveCard",
    "CardSummary",
    "CardSuperseded",
    "card_saved_since",
    "open_token",
    "read_active_card",
    "read_card",
    "read_card_summary",
    "save_card",
]

CARD_PURPOSE = "billing.card_token"


@dataclass(frozen=True, slots=True)
class CardSummary:
    """What the owner sees of the card on file. Nothing of the token."""

    id: uuid.UUID
    provider: str
    last_four: str
    expiry_month: int
    expiry_year: int
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ActiveCard:
    """The active card with its sealed token, for the charge job only. `repr` shows
    neither the nonce nor the ciphertext (the sealed value's own repr)."""

    summary: CardSummary
    sealed: SealedCredential


class CardSuperseded(Exception):
    """A card was saved after this setup started: it must not take its place."""


def _binding(business_id: uuid.UUID, method_id: uuid.UUID) -> CredentialBinding:
    return CredentialBinding(business_id, method_id, CARD_PURPOSE)


def _summary(row: tuple[object, ...]) -> CardSummary:
    id_, provider, last_four, month, year, created = row
    assert isinstance(id_, uuid.UUID) and isinstance(created, datetime)
    return CardSummary(
        id_, str(provider), str(last_four), int(str(month)), int(str(year)), created
    )


_SUMMARY_COLUMNS = "id, provider, last_four, expiry_month, expiry_year, created_at"


async def read_card_summary(
    session: AsyncSession, business_id: uuid.UUID
) -> CardSummary | None:
    """The active card without its sealed columns (an owner's or an administrator's
    session sees it through RLS; any other role gets none)."""
    row = (
        await session.execute(
            text(
                f"select {_SUMMARY_COLUMNS} from public.billing_payment_methods "
                "where business_id = :b and status = 'active'"
            ),
            {"b": business_id},
        )
    ).one_or_none()
    return None if row is None else _summary(tuple(row))


async def read_card(
    session: AsyncSession, business_id: uuid.UUID, method_id: uuid.UUID
) -> CardSummary | None:
    """This card of the business, active or replaced, without its sealed columns."""
    row = (
        await session.execute(
            text(
                f"select {_SUMMARY_COLUMNS} from public.billing_payment_methods "
                "where business_id = :b and id = :id"
            ),
            {"b": business_id, "id": method_id},
        )
    ).one_or_none()
    return None if row is None else _summary(tuple(row))


async def card_saved_since(
    session: AsyncSession, business_id: uuid.UUID, since: datetime
) -> bool:
    """Whether a card of the business, active or replaced, was saved after `since`."""
    found = await session.execute(
        text(
            "select exists (select 1 from public.billing_payment_methods "
            "where business_id = :b and created_at > :since)"
        ),
        {"b": business_id, "since": since},
    )
    return bool(found.scalar_one())


async def read_active_card(
    session: AsyncSession, business_id: uuid.UUID
) -> ActiveCard | None:
    """The active card with its sealed token. The job principal's session."""
    row = (
        await session.execute(
            text(
                f"select {_SUMMARY_COLUMNS}, key_id, nonce, ciphertext "
                "from public.billing_payment_methods "
                "where business_id = :b and status = 'active'"
            ),
            {"b": business_id},
        )
    ).one_or_none()
    if row is None:
        return None
    values = tuple(row)
    key_id, nonce, ciphertext = values[-3:]
    return ActiveCard(
        _summary(values[:-3]),
        SealedCredential(str(key_id), bytes(nonce), bytes(ciphertext)),
    )


def open_token(
    keyring: CredentialKeyring, business_id: uuid.UUID, card: ActiveCard
) -> CardToken:
    """The card's token. Raises `CredentialsNotConfigured` (no key on this machine) or
    `CredentialUnreadable` (a key or a row that does not open): codes only."""
    secret = keyring.open(_binding(business_id, card.summary.id), card.sealed)
    return CardToken(secret.get_secret_value())


async def save_card(
    session: AsyncSession,
    business_id: uuid.UUID,
    info: PaymentMethodInfo,
    provider: str,
    keyring: CredentialKeyring,
    *,
    method_id: uuid.UUID | None = None,
    started_at: datetime | None = None,
) -> CardSummary:
    """Seal the token and make the card the business's active one, replacing the one on
    file, and make collection due now. The job principal's session, one transaction.
    With `method_id`, a card already saved under it is answered as it is and nothing is
    written (even when a newer card replaced it since). With `started_at`, a card saved
    after it raises `CardSuperseded`. Raises `CredentialsNotConfigured` before anything
    is written when this machine has no key."""
    # One save at a time per business: without it, two saves of one id could mark the
    # first's new row `replaced` and leave no active card.
    await session.execute(
        text("select pg_advisory_xact_lock(hashtext('billing.card'), hashtext(:b))"),
        {"b": str(business_id)},
    )
    if method_id is None:
        method_id = uuid.uuid4()
    else:
        saved = await read_card(session, business_id, method_id)
        if saved is not None:
            return saved
    if started_at is not None and await card_saved_since(
        session, business_id, started_at
    ):
        raise CardSuperseded
    sealed = keyring.seal(_binding(business_id, method_id), info.token.reveal())
    replaced = (
        await session.execute(
            text(
                "update public.billing_payment_methods set status = 'replaced', "
                "replaced_at = now() where business_id = :b and status = 'active' "
                "returning id"
            ),
            {"b": business_id},
        )
    ).first()
    await session.execute(
        text(
            "insert into public.billing_payment_methods (id, business_id, provider, "
            "key_id, nonce, ciphertext, last_four, expiry_month, expiry_year) values "
            "(:id, :b, :provider, :key_id, :nonce, :ciphertext, :last_four, :month, "
            ":year)"
        ),
        {
            "id": method_id,
            "b": business_id,
            "provider": provider,
            "key_id": sealed.key_id,
            "nonce": sealed.nonce,
            "ciphertext": sealed.ciphertext,
            "last_four": info.last_four,
            "month": info.expiry_month,
            "year": info.expiry_year,
        },
    )
    # Due now: a card that declined is tried again at once, not at its schedule.
    await session.execute(
        text(
            "update public.billing_subscriptions set next_collect_at = now() "
            "where business_id = :b and status <> 'canceled' "
            "and (next_collect_at is null or next_collect_at > now())"
        ),
        {"b": business_id},
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.BILLING_PAYMENT_METHOD_SAVED,
        target_type=AuditTarget.BILLING_PAYMENT_METHOD,
        target_id=method_id,
        payload={"provider": provider, "replaced": replaced is not None},
    )
    card = await read_card_summary(session, business_id)
    assert card is not None
    return card

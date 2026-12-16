"""Adjustments: what an operator gives a business, and what a close carries forward
(T455, ADR-040).

An adjustment is a `credit` (an amount and its currency) or a `percent` (basis points),
with a reason and a source (`operator`, `carry_forward`). The table is append-only: a
row is never changed. It is PENDING until a statement lists its id in `adjustment_ids`;
the next close consumes every pending one (`statements.close_period`), so a row is
consumed once and a credit that did not fit under a net is carried by a new
`carry_forward` row.

WHO WRITES. Only the job principal (the migration's column grant), from the operator's
local script (`scripts/billing_adjust.py`) and from the close. The reason is free text
an operator wrote: it is shown on a statement line, but the audit event carries only the
kind and the amount, never the reason (an audit payload holds codes, ids and counts).

THE REASON'S CHARACTERS are checked BEFORE it is trimmed: a control, format, surrogate
or line/paragraph separator character is refused (a trailing newline is not stripped
quietly, and a NUL would be a database error, not a refusal).
"""

from __future__ import annotations

import unicodedata
import uuid
from dataclasses import dataclass
from typing import Final

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.billing.catalog import load_catalog
from aibos_api.modules.billing.rating import Adjustment
from aibos_api.modules.billing.subscriptions import lock_live, read_live

__all__ = [
    "CARRY_FORWARD_REASON",
    "REASON_MAX",
    "AdjustmentRefused",
    "Pending",
    "add_adjustment",
    "carry_forward",
    "clean_reason",
    "pending_adjustments",
]

REASON_MAX: Final = 200
# The reason of a carried-forward credit: a code, which the screen shows in the owner's
# language. An operator may write the same word; it then reads the same.
CARRY_FORWARD_REASON: Final = "carry_forward"
_MAX_CREDIT: Final = 1_000_000_000_000
_REFUSED = frozenset({"Cc", "Cs", "Cf", "Zl", "Zp"})


class AdjustmentRefused(ValueError):
    """The adjustment cannot be added. `code` is a stable word for a caller to show."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Pending:
    """An adjustment no statement has consumed yet."""

    id: uuid.UUID
    adjustment: Adjustment
    currency: str | None  # a credit's; a percent has none
    source: str


def clean_reason(value: str) -> str:
    """The reason as it will be stored (trimmed), or `AdjustmentRefused`."""
    if any(unicodedata.category(char) in _REFUSED for char in value):
        raise AdjustmentRefused(
            "bad_reason", "a reason has no control or invisible characters"
        )
    value = value.strip()
    if not 1 <= len(value) <= REASON_MAX:
        raise AdjustmentRefused(
            "bad_reason", f"a reason is 1 to {REASON_MAX} characters"
        )
    return value


async def _insert(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    kind: str,
    amount_minor: int | None,
    currency: str | None,
    basis_points: int | None,
    reason: str,
    source: str,
) -> uuid.UUID:
    row = (
        await session.execute(
            text(
                "insert into public.billing_adjustments (business_id, kind, "
                "amount_minor, currency, basis_points, reason, source) "
                "values (:b, :kind, :amount, :currency, :bp, :reason, :source) "
                "returning id"
            ),
            {
                "b": business_id,
                "kind": kind,
                "amount": amount_minor,
                "currency": currency,
                "bp": basis_points,
                "reason": reason,
                "source": source,
            },
        )
    ).scalar_one()
    assert isinstance(row, uuid.UUID)
    return row


async def add_adjustment(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    reason: str,
    credit_minor: int | None = None,
    percent_bp: int | None = None,
    currency: str | None = None,
) -> uuid.UUID:
    """Add one operator adjustment to the business's pending ones: exactly one of
    `credit_minor` (with the `currency` it is in) or `percent_bp`. A credit must be in
    the currency of the live subscription's prices, so a close never meets a credit it
    cannot apply. Writes one `billing_adjustment.added` audit event (no reason text).
    Raises `AdjustmentRefused`; nothing is written then."""
    if (credit_minor is None) == (percent_bp is None):
        raise AdjustmentRefused("bad_kind", "give a credit or a percent, not both")
    reason = clean_reason(reason)
    # The subscription's row is locked until this transaction ends, so two writes (and a
    # close, which takes the same lock) are one after the other: the sum of the pending
    # percents below is the sum this one is added to.
    if await lock_live(session, business_id) is None:
        raise AdjustmentRefused("no_subscription", "the business has no subscription")
    live = await read_live(session, business_id)
    assert live is not None
    if credit_minor is not None:
        if (
            isinstance(credit_minor, bool)
            or not isinstance(credit_minor, int)
            or not 1 <= credit_minor <= _MAX_CREDIT
        ):
            raise AdjustmentRefused("bad_amount", "a credit is a whole positive amount")
        _, items = live
        catalog = load_catalog()
        currencies: set[str] = set()
        for item in items:
            try:
                currencies.add(catalog.price(item.price_id).currency)
            except KeyError:
                continue  # a price the catalog lost says nothing about the currency
        if len(currencies) != 1 or (currency or "").upper() not in currencies:
            raise AdjustmentRefused(
                "currency_mismatch", "the credit is not in the subscription's currency"
            )
        currency = (currency or "").upper()
        kind, amount, basis = "credit", credit_minor, None
    else:
        if (
            isinstance(percent_bp, bool)
            or not isinstance(percent_bp, int)
            or not 1 <= percent_bp <= 10_000
        ):
            raise AdjustmentRefused(
                "bad_amount", "a percent is 1 to 10000 basis points"
            )
        # `rate()` refuses percents that add up to more than 100%, so such a pile would
        # stop the business's billing for good (nothing is ever reversed): refuse it
        # here, where the operator can still see why.
        already = sum(
            pending.adjustment.basis_points or 0
            for pending in await pending_adjustments(session, business_id)
            if pending.adjustment.kind == "percent"
        )
        if already + percent_bp > 10_000:
            raise AdjustmentRefused(
                "percent_over_100",
                "the pending percents would add up to more than 100%",
            )
        kind, amount, basis, currency = "percent", None, percent_bp, None
    adjustment_id = await _insert(
        session,
        business_id,
        kind=kind,
        amount_minor=amount,
        currency=currency,
        basis_points=basis,
        reason=reason,
        source="operator",
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.BILLING_ADJUSTMENT_ADDED,
        target_type=AuditTarget.BILLING_ADJUSTMENT,
        target_id=adjustment_id,
        payload={
            "kind": kind,
            "amount_minor": amount,
            "basis_points": basis,
            "currency": currency,
            "source": "operator",
        },
    )
    return adjustment_id


async def carry_forward(
    session: AsyncSession, business_id: uuid.UUID, amount_minor: int, currency: str
) -> uuid.UUID:
    """The credit a close could not apply, as a new pending adjustment of source
    `carry_forward` (the close's own call; no audit event, the close's event says
    it)."""
    return await _insert(
        session,
        business_id,
        kind="credit",
        amount_minor=amount_minor,
        currency=currency,
        basis_points=None,
        reason=CARRY_FORWARD_REASON,
        source="carry_forward",
    )


async def pending_adjustments(
    session: AsyncSession, business_id: uuid.UUID
) -> list[Pending]:
    """The adjustments no statement lists yet, oldest first (a user's session sees them
    only as an owner or administrator; the job's sees its business's)."""
    rows = (
        await session.execute(
            text(
                "select a.id, a.kind, a.amount_minor, a.currency, a.basis_points, "
                "a.reason, a.source from public.billing_adjustments a "
                "where a.business_id = :b and not exists ("
                "select 1 from public.billing_statements s "
                "where s.business_id = a.business_id and a.id = any(s.adjustment_ids)) "
                "order by a.created_at, a.id"
            ),
            {"b": business_id},
        )
    ).all()
    pending: list[Pending] = []
    for id_, kind, amount, currency, basis, reason, source in rows:
        adjustment = (
            Adjustment.credit(amount, reason)
            if kind == "credit"
            else Adjustment.percent(basis, reason)
        )
        pending.append(Pending(id_, adjustment, currency, source))
    return pending

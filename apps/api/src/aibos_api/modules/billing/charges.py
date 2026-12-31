"""Charging the closed statements, dunning and the unusual bill held (T457, ADR-041).

WHAT RUNS. `collect(business)` is the body of the job `billing.collect`. It reads the
business's unpaid statements and their charges, decides for each one what is next
(`assess`, a pure function), does it, brings the subscription's status in line with
what is owed (`reconcile`) and writes when the business is next due (`next_collect_at`).
Everything is written through the job principal's short side transactions: nothing is
held open across a provider call.

THE CHARGE RULES (ADR-030, ADR-031, written once here):

1. The row comes first. An attempt is a row `pending`, inserted and COMMITTED before the
   provider is called; its idempotency key is `<statement id>:<attempt>`. The call runs
   with no transaction open and no lock held. The result is written in another
   transaction, and it is written before anything else is done with it (the audit
   event and the status of the subscription come after, each in a place where a
   failure cannot take the result back): a provider's answer is never lost.
2. A result that is not an answer (`UNKNOWN`, an exception from the port, a key the
   provider says it holds for another amount) is never a failure and never a second
   charge. The row becomes `unknown` and is looked up under the SAME key: 1 minute, 5
   minutes, 30 minutes, 2 hours, 6 hours after the previous look, then daily: the looks
   fall 1 m, 6 m, 36 m, 2 h 36 m, 8 h 36 m and 32 h 36 m after the call. The sixth
   look that still has no answer (32 h 36 m after the call) writes one
   `billing_charge.unresolved` event for a person; the lookups go on daily. A row left
   `pending` (the worker died between the commit and the call) is looked up the same
   way.
3. "Paid" is a row `succeeded`, written only from a provider's `SUCCEEDED`. Nothing else
   marks a statement paid; a settled row never changes (the job's UPDATE policy reaches
   `pending` and `unknown` rows only).
4. Two collections at once make one attempt: the claim is `insert ... on conflict do
   nothing` on the unique `(business, statement, attempt)`, and only the one that got
   the row calls the provider.

THE HOLD (decision 3, the owner's go of 2026-12-16): a statement is HELD when its
overage lines (`overage`, `trial_overage`) add up to more than its base and proration
lines, and it has no charge row yet. It is derived, not stored: nothing is charged, no
retry is scheduled, one `billing_statement.held` event is written by the close. An
operator releases it with `scripts/billing_collect.py --release`, which writes a
control row (`failed`, reason `released`) that does not count as a payment failure;
the next attempt is then made at once. The cap is an invented number, to be set with
the owner before the pilot (BEFORE_PILOT).

DUNNING. Payment failures are a provider's decline (`declined`, `insufficient_funds`,
`expired_card`, `invalid_token`) and the three attempts that never reached a provider
(`no_payment_method`, `billing_details_missing`, `payment_method_unreadable`). The
retries are 1, 3, 7 and 14 days after the FIRST failure (never closer than a day to the
last one), so the fifth failure is the last: the subscription is `suspended` and nothing
is tried again until a new card is saved or the statement is released. NEVER CANCELED:
a person decides that. A request the port refuses before any call (`PaymentError`:
a bad amount, an unlisted currency, a document that does not match) is not a payment
failure: the row is `failed` with the code, nothing is retried, the subscription's
status does not move and `billing_charge.refused` is written for a person.

THE SUBSCRIPTION'S STATUS follows the statements, derived and idempotent
(`reconcile`): a statement out of retries is `suspended`; a payment failure with retries
left is `past_due`; every owed statement paid (or held) puts it back to `active`.
A new card is tried at once, not at the schedule.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.credentials import (
    CredentialKeyring,
    CredentialsNotConfigured,
    CredentialUnreadable,
)
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.billing.accounts import Account, read_account
from aibos_api.modules.billing.money import Money
from aibos_api.modules.billing.payment_methods import (
    ActiveCard,
    open_token,
    read_active_card,
)
from aibos_api.modules.billing.payment_port import (
    CardToken,
    ChargeResult,
    DocumentKind,
    DocumentLine,
    PaymentError,
    PaymentPort,
    PaymentStatus,
    TaxDocumentRequest,
)
from aibos_api.modules.billing.subscriptions import (
    Status,
    Subscription,
    TransitionRefused,
    lock_live,
    transition,
)

__all__ = [
    "LOOKUP_DELAYS",
    "MAX_ATTEMPTS",
    "MAX_FAILURES",
    "NO_CALL_REASONS",
    "PROVIDER_REASONS",
    "REFUSED_REASONS",
    "RELEASED",
    "RETRY_DAYS",
    "UNRESOLVED_AFTER_LOOKUPS",
    "Assessment",
    "Charge",
    "CollectResult",
    "PayState",
    "PaymentSummary",
    "StatementDue",
    "assess",
    "build_document",
    "collect",
    "collect_due_businesses",
    "db_clock",
    "held_by_amounts",
    "lookup_delay",
    "payment_summaries",
    "release_statement",
    "retry_at_after",
]

_log = logging.getLogger(__name__)

# 1, 3, 7 and 14 days after the first payment failure; a fifth failure ends the retries.
RETRY_DAYS: Final = (1, 3, 7, 14)
MAX_FAILURES: Final = len(RETRY_DAYS) + 1
# The row's own bound (a check): attempts, payment failures and control rows together.
MAX_ATTEMPTS: Final = 10
# The wait before the k-th look at an unknown result (k from 1); daily after the sixth.
LOOKUP_DELAYS: Final = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=30),
    timedelta(hours=2),
    timedelta(hours=6),
    timedelta(days=1),
)
# The look at which the result has been unknown for more than a day: the first look is
# 1 m after the call and each next one waits the next delay, so the sixth is at 1 m +
# 5 m + 30 m + 2 h + 6 h + 24 h = 32 h 36 m (the fifth, at 8 h 36 m, is inside a day).
UNRESOLVED_AFTER_LOOKUPS: Final = 6

# Reasons a provider gives for a decline.
PROVIDER_REASONS: Final = frozenset(
    {"declined", "insufficient_funds", "expired_card", "invalid_token"}
)
# Attempts that never reached a provider: failed attempts all the same.
NO_CALL_REASONS: Final = frozenset(
    {"no_payment_method", "billing_details_missing", "payment_method_unreadable"}
)
# What the port refuses before any call (`PaymentError`).
REFUSED_REASONS: Final = frozenset(
    {
        "invalid_amount",
        "unsupported_currency",
        "document_mismatch",
        "bad_request",
        "not_found",
        "refund_exceeds_charge",
    }
)
# The control row an operator writes to release a held statement.
RELEASED: Final = "released"
_NOT_PAYMENT_FAILURES: Final = sorted(REFUSED_REASONS | {RELEASED})

_LOOKUP_FIRST: Final = timedelta(minutes=1)
_NO_KEY_WAIT: Final = timedelta(hours=1)

type Clock = Callable[[AsyncSession], Awaitable[datetime]]
type Side = Callable[[], AbstractAsyncContextManager[AsyncSession]]


async def db_clock(session: AsyncSession) -> datetime:
    """The database's clock (the transaction's start): production's only clock."""
    now: datetime = (await session.execute(text("select now()"))).scalar_one()
    return now


def held_by_amounts(overage_minor: int, base_minor: int) -> bool:
    """The hold rule: usage charges above the plan's own (base and proration)."""
    return overage_minor > base_minor


def lookup_delay(k: int) -> timedelta:
    """The wait before the k-th look (k from 1)."""
    return LOOKUP_DELAYS[min(k, len(LOOKUP_DELAYS)) - 1]


def retry_at_after(
    failure_number: int, first_failure_at: datetime, now: datetime
) -> datetime | None:
    """When the next try is due after the `failure_number`-th payment failure (from 1),
    or None when the retries are used up. Counted from the first failure, never closer
    than a day to now."""
    if not 1 <= failure_number <= len(RETRY_DAYS):
        return None
    return max(
        first_failure_at + timedelta(days=RETRY_DAYS[failure_number - 1]),
        now + timedelta(days=1),
    )


# --- what the rows say ---


class PayState(StrEnum):
    PAID = "paid"
    CHECKING = "checking"  # a charge whose answer is not known yet
    RETRYING = "retrying"  # failed, a next try is set
    EXHAUSTED = "exhausted"  # failed, no try left
    REFUSED = "refused"  # the port refused the request: for a person
    HELD = "held"  # an unusual bill, for a person to release
    READY = "ready"  # nothing tried yet, or released


@dataclass(frozen=True, slots=True)
class Charge:
    id: uuid.UUID
    statement_id: uuid.UUID
    attempt: int
    payment_method_id: uuid.UUID | None
    status: Literal["pending", "succeeded", "failed", "unknown"]
    reason: str | None
    provider_reference: str | None
    document_number: str | None
    retry_at: datetime | None
    lookups: int
    next_lookup_at: datetime | None
    settled_at: datetime | None
    created_at: datetime

    @property
    def key(self) -> str:
        return f"{self.statement_id}:{self.attempt}"

    @property
    def open(self) -> bool:
        return self.status in ("pending", "unknown")

    @property
    def payment_failure(self) -> bool:
        return (
            self.status == "failed"
            and self.reason is not None
            and self.reason != RELEASED
            and self.reason not in REFUSED_REASONS
        )


_CHARGE_COLUMNS = (
    "id, statement_id, attempt, payment_method_id, status, reason, provider_reference, "
    "document_number, retry_at, lookups, next_lookup_at, settled_at, created_at"
)


def _charge(row: Sequence[object]) -> Charge:
    values = tuple(row)
    return Charge(*values)  # type: ignore[arg-type]


@dataclass(frozen=True, slots=True)
class Assessment:
    """What a statement's charges say now. `action`: `attempt` (make attempt number
    `attempt` now), `lookup` (ask the provider about `charge`), `mark` (an open row
    with no look scheduled: schedule one), `wait` (nothing until `at`), `none`. `at` is
    when the next thing is due (None: nothing is)."""

    state: PayState
    action: Literal["attempt", "lookup", "mark", "wait", "none"]
    at: datetime | None = None
    charge: Charge | None = None
    attempt: int = 0

    def due_at(self, now: datetime) -> datetime | None:
        """When the collection should next run for this statement."""
        if self.action in ("attempt", "lookup", "mark"):
            return now
        return self.at if self.action == "wait" else None


def assess(
    *,
    held_rule: bool,
    charges: Sequence[Charge],
    active_method_id: uuid.UUID | None,
    now: datetime,
) -> Assessment:
    """The pure decision for one statement with an amount (see the module docstring)."""
    rows = sorted(charges, key=lambda c: c.attempt)
    paid = next((c for c in rows if c.status == "succeeded"), None)
    if paid is not None:
        return Assessment(PayState.PAID, "none", charge=paid)
    open_rows = [c for c in rows if c.open]
    if open_rows:
        row = open_rows[-1]
        if row.next_lookup_at is None:
            return Assessment(PayState.CHECKING, "mark", charge=row)
        if row.next_lookup_at <= now:
            return Assessment(PayState.CHECKING, "lookup", charge=row)
        return Assessment(PayState.CHECKING, "wait", at=row.next_lookup_at, charge=row)
    if not rows:
        if held_rule:
            return Assessment(PayState.HELD, "none")
        return Assessment(PayState.READY, "attempt", attempt=1)
    last = rows[-1]
    if last.attempt >= MAX_ATTEMPTS:
        return Assessment(PayState.EXHAUSTED, "none", charge=last)
    if last.reason == RELEASED:
        return Assessment(PayState.READY, "attempt", attempt=last.attempt + 1)
    if last.reason in REFUSED_REASONS:
        return Assessment(PayState.REFUSED, "none", charge=last)
    # A card saved after the failure is tried at once, even when the retries are used
    # up: the customer has done what the reminders asked.
    replaced = (
        active_method_id is not None and last.payment_method_id != active_method_id
    )
    if sum(1 for c in rows if c.payment_failure) >= MAX_FAILURES and not replaced:
        return Assessment(PayState.EXHAUSTED, "none", charge=last)
    due = now if replaced else last.retry_at
    if due is None or due <= now:
        return Assessment(
            PayState.RETRYING, "attempt", charge=last, attempt=last.attempt + 1
        )
    return Assessment(PayState.RETRYING, "wait", at=due, charge=last)


# --- the document ---


class DetailsMissing(Exception):
    """The billing account lacks what a tax document needs."""


@dataclass(frozen=True, slots=True)
class StatementDue:
    """One unpaid statement with an amount, as the collection reads it."""

    id: uuid.UUID
    period_number: int
    currency: str
    gross_minor: int
    vat_basis_points: int
    held_rule: bool


def build_document(
    account: Account,
    statement: StatementDue,
    lines: Sequence[tuple[str, int]],
) -> TaxDocumentRequest:
    """The tax document of a statement: the buyer's details, each non-zero statement
    line once (`lines` are `(description, amount_minor)`), the statement's VAT rate. The
    lines add up to the statement's net and the VAT is computed once on it, so the
    document's gross is the statement's gross. Raises `DetailsMissing`."""
    if not (account.legal_name and account.tax_number and account.billing_email):
        raise DetailsMissing
    try:
        return TaxDocumentRequest(
            kind=DocumentKind.TAX_INVOICE_RECEIPT,
            buyer_legal_name=account.legal_name,
            buyer_tax_id=account.tax_number,
            buyer_email=account.billing_email,
            lines=tuple(
                DocumentLine(description, 1, Money(amount, statement.currency))
                for description, amount in lines
                if amount != 0
            ),
            vat_basis_points=statement.vat_basis_points,
        )
    except ValueError as error:
        raise DetailsMissing from error


def _describe(kind: str, price_id: str | None, metric: str | None) -> str:
    """The document's wording. A PLACEHOLDER: English codes, not the Hebrew a real
    tax document needs (BEFORE_PILOT: the real adapter's wording)."""
    if kind == "overage" or kind == "trial_overage":
        return f"{kind}:{metric}"
    if kind == "adjustment":
        return "adjustment"
    return price_id or kind


# --- reading ---


@dataclass(frozen=True, slots=True)
class _Snapshot:
    subscription: Subscription
    statements: list[StatementDue]
    charges: dict[uuid.UUID, list[Charge]]
    method_id: uuid.UUID | None

    def assess(self, statement: StatementDue, now: datetime) -> Assessment:
        return assess(
            held_rule=statement.held_rule,
            charges=self.charges.get(statement.id, []),
            active_method_id=self.method_id,
            now=now,
        )


_UNPAID = (
    "select s.id, s.period_number, s.currency, s.gross_minor, s.vat_basis_points, "
    "coalesce(sum(l.amount_minor) filter (where l.kind in ('overage', "
    "'trial_overage')), 0), "
    "coalesce(sum(l.amount_minor) filter (where l.kind in ('base', 'proration')), 0) "
    "from public.billing_statements s "
    "left join public.billing_statement_lines l "
    "on l.business_id = s.business_id and l.statement_id = s.id "
    "where s.business_id = :b and s.gross_minor > 0 "
    "and not exists (select 1 from public.billing_charges c "
    "where c.business_id = s.business_id and c.statement_id = s.id "
    "and c.status = 'succeeded') "
    "group by s.business_id, s.id order by s.period_number"
)


async def _snapshot(session: AsyncSession, subscription: Subscription) -> _Snapshot:
    business_id = subscription.business_id
    statements = [
        StatementDue(
            r[0], r[1], r[2], int(r[3]), r[4], held_by_amounts(int(r[5]), int(r[6]))
        )
        for r in (await session.execute(text(_UNPAID), {"b": business_id})).all()
    ]
    charges: dict[uuid.UUID, list[Charge]] = {}
    if statements:
        rows = await session.execute(
            text(
                f"select {_CHARGE_COLUMNS} from public.billing_charges "
                "where business_id = :b and statement_id = any(:ids) order by attempt"
            ),
            {"b": business_id, "ids": [s.id for s in statements]},
        )
        for row in rows.all():
            charge = _charge(row)
            charges.setdefault(charge.statement_id, []).append(charge)
    method = (
        await session.execute(
            text(
                "select id from public.billing_payment_methods "
                "where business_id = :b and status = 'active'"
            ),
            {"b": business_id},
        )
    ).scalar_one_or_none()
    return _Snapshot(subscription, statements, charges, method)


async def collect_due_businesses(
    session: AsyncSession, limit: int = 1000
) -> list[uuid.UUID]:
    """The ids of the businesses due for collection: `private.billing_collect_due`,
    which only the worker's login (`aibos_worker`) executes (T043). Ids and nothing
    else."""
    rows = (
        await session.execute(
            text("select business_id from private.billing_collect_due(:max)"),
            {"max": limit},
        )
    ).scalars()
    return list(rows)


# --- writing ---


@dataclass(frozen=True, slots=True)
class _Settled:
    """A result to write on a row: `status` `succeeded`, `failed`, or `unknown`."""

    status: Literal["succeeded", "failed", "unknown"]
    reason: str | None = None
    provider_reference: str | None = None
    document_number: str | None = None
    allocation_number: str | None = None


async def _safe_audit(
    session: AsyncSession,
    business_id: uuid.UUID,
    action: AuditAction,
    charge_id: uuid.UUID,
    payload: dict[str, str | int | bool | None],
) -> None:
    """The event of a charge. It is written after the result and in a savepoint: its
    failure is one log line, never the loss of what the provider said."""
    try:
        async with session.begin_nested():
            await record(
                session,
                business_id=business_id,
                action=action,
                target_type=AuditTarget.BILLING_CHARGE,
                target_id=charge_id,
                payload=payload,
            )
    except Exception as error:  # noqa: BLE001 - the result is already written
        _log.warning(
            "a billing charge event could not be written",
            extra={"fields": {"error": type(error).__name__}},
        )


async def _write_result(
    session: AsyncSession,
    business_id: uuid.UUID,
    charge: Charge,
    result: _Settled,
    now: datetime,
) -> bool:
    """Write the result on a row still `pending` or `unknown`; False when the row was
    already settled (another collection got there first)."""
    where = {"b": business_id, "id": charge.id}
    if result.status == "succeeded":
        updated = await session.execute(
            text(
                "update public.billing_charges set status = 'succeeded', "
                "provider_reference = :ref, document_number = :doc, "
                "allocation_number = :alloc, settled_at = :now, next_lookup_at = null, "
                "retry_at = null where business_id = :b and id = :id "
                "and status in ('pending', 'unknown') returning id"
            ),
            {
                **where,
                "ref": result.provider_reference,
                "doc": result.document_number,
                "alloc": result.allocation_number,
                "now": now,
            },
        )
        if updated.first() is None:
            return False
        await _safe_audit(
            session,
            business_id,
            AuditAction.BILLING_CHARGE_SUCCEEDED,
            charge.id,
            {"statement": str(charge.statement_id), "attempt": charge.attempt},
        )
        return True
    if result.status == "unknown":
        updated = await session.execute(
            text(
                "update public.billing_charges set status = 'unknown', "
                "next_lookup_at = :at where business_id = :b and id = :id "
                "and status in ('pending', 'unknown') returning id"
            ),
            {**where, "at": now + _LOOKUP_FIRST},
        )
        return updated.first() is not None
    assert result.reason is not None
    refused = result.reason in REFUSED_REASONS
    retry_at: datetime | None = None
    failure_number = 0
    if not refused:
        before = (
            await session.execute(
                text(
                    "select count(*), min(settled_at) from public.billing_charges "
                    "where business_id = :b and statement_id = :s "
                    "and status = 'failed' "
                    "and reason <> all(:control)"
                ),
                {
                    "b": business_id,
                    "s": charge.statement_id,
                    "control": _NOT_PAYMENT_FAILURES,
                },
            )
        ).one()
        failure_number = int(before[0]) + 1
        retry_at = retry_at_after(failure_number, before[1] or now, now)
    updated = await session.execute(
        text(
            "update public.billing_charges set status = 'failed', reason = :reason, "
            "retry_at = :retry, settled_at = :now, next_lookup_at = null "
            "where business_id = :b and id = :id and status in ('pending', 'unknown') "
            "returning id"
        ),
        {**where, "reason": result.reason, "retry": retry_at, "now": now},
    )
    if updated.first() is None:
        return False
    await _safe_audit(
        session,
        business_id,
        AuditAction.BILLING_CHARGE_REFUSED
        if refused
        else AuditAction.BILLING_CHARGE_FAILED,
        charge.id,
        {
            "statement": str(charge.statement_id),
            "attempt": charge.attempt,
            "reason": result.reason,
            "failure": failure_number,
        },
    )
    return True


def _settled_of(result: ChargeResult) -> _Settled:
    if result.status is PaymentStatus.SUCCEEDED:
        return _Settled(
            "succeeded",
            provider_reference=result.provider_reference,
            document_number=result.document_number,
            allocation_number=result.allocation_number,
        )
    if result.status is PaymentStatus.FAILED:
        assert result.reason is not None
        return _Settled("failed", reason=result.reason.value)
    return _Settled("unknown")


# --- the work ---


@dataclass(slots=True)
class CollectResult:
    """What one collection did, for the log and the tests."""

    attempted: int = 0
    paid: int = 0
    failed: int = 0
    unknown: int = 0
    looked_up: int = 0
    errors: int = 0
    skipped: str | None = None


async def _lines_of(
    session: AsyncSession, business_id: uuid.UUID, statement_id: uuid.UUID
) -> list[tuple[str, int]]:
    rows = await session.execute(
        text(
            "select kind, price_id, metric, amount_minor "
            "from public.billing_statement_lines where business_id = :b "
            "and statement_id = :s order by position"
        ),
        {"b": business_id, "s": statement_id},
    )
    return [(_describe(r[0], r[1], r[2]), int(r[3])) for r in rows.all()]


async def _claim(
    session: AsyncSession,
    business_id: uuid.UUID,
    statement: StatementDue,
    attempt: int,
    method_id: uuid.UUID | None,
) -> Charge | None:
    """Insert the attempt's row `pending`; None when another collection has it."""
    row = (
        await session.execute(
            text(
                "insert into public.billing_charges (business_id, statement_id, "
                "attempt, idempotency_key, payment_method_id, amount_minor, currency, "
                "status) values (:b, :s, :n, :key, :method, :amount, :currency, "
                "'pending') on conflict do nothing "
                f"returning {_CHARGE_COLUMNS}"
            ),
            {
                "b": business_id,
                "s": statement.id,
                "n": attempt,
                "key": f"{statement.id}:{attempt}",
                "method": method_id,
                "amount": statement.gross_minor,
                "currency": statement.currency,
            },
        )
    ).first()
    return None if row is None else _charge(row)


async def _attempt(
    business_id: uuid.UUID,
    statement: StatementDue,
    attempt: int,
    *,
    side: Side,
    port: PaymentPort,
    keyring: CredentialKeyring,
    clock: Clock,
    out: CollectResult,
) -> None:
    token: CardToken | None = None
    document: TaxDocumentRequest | None = None
    async with side() as session:
        now = await clock(session)
        card: ActiveCard | None = await read_active_card(session, business_id)
        charge = await _claim(
            session,
            business_id,
            statement,
            attempt,
            None if card is None else card.summary.id,
        )
        if charge is None:
            return
        reason: str | None = None
        if card is None:
            reason = "no_payment_method"
        else:
            try:
                document = build_document(
                    await read_account(session, business_id),
                    statement,
                    await _lines_of(session, business_id, statement.id),
                )
            except DetailsMissing:
                reason = "billing_details_missing"
            else:
                try:
                    token = open_token(keyring, business_id, card)
                except (CredentialUnreadable, CredentialsNotConfigured):
                    reason = "payment_method_unreadable"
        if reason is not None:
            await _write_result(
                session, business_id, charge, _Settled("failed", reason=reason), now
            )
            out.attempted += 1
            out.failed += 1
            return
    # The row is committed; no transaction and no lock is open across the call.
    assert token is not None and document is not None
    out.attempted += 1
    settled: _Settled
    try:
        result = await port.charge(
            token,
            Money(statement.gross_minor, statement.currency),
            charge.key,
            document,
        )
        settled = _settled_of(result)
    except PaymentError as error:
        settled = _Settled("failed", reason=error.code.value)
    except Exception as error:  # noqa: BLE001 - an unclear result is looked up, never retried
        _log.warning(
            "a billing charge gave no answer",
            extra={"fields": {"error": type(error).__name__}},
        )
        settled = _Settled("unknown")
    try:
        async with side() as session:
            await _write_result(
                session, business_id, charge, settled, await clock(session)
            )
    except Exception as error:  # noqa: BLE001 - the row stays pending: a lookup resolves it
        out.errors += 1
        _log.error(
            "a billing charge's result could not be written",
            extra={"fields": {"error": type(error).__name__}},
        )
        return
    if settled.status == "succeeded":
        out.paid += 1
    elif settled.status == "failed":
        out.failed += 1
    else:
        out.unknown += 1


async def _look(
    business_id: uuid.UUID,
    charge: Charge,
    *,
    side: Side,
    port: PaymentPort,
    clock: Clock,
    out: CollectResult,
) -> None:
    """Ask the provider about an open row, under its own key."""
    answer: ChargeResult | None
    try:
        answer = await port.find_charge(charge.key)
    except Exception as error:  # noqa: BLE001 - a lookup that fails is looked at again
        _log.warning(
            "a billing lookup failed",
            extra={"fields": {"error": type(error).__name__}},
        )
        answer = None
    out.looked_up += 1
    async with side() as session:
        now = await clock(session)
        if answer is not None and answer.status is not PaymentStatus.UNKNOWN:
            written = await _write_result(
                session, business_id, charge, _settled_of(answer), now
            )
            if written and answer.status is PaymentStatus.SUCCEEDED:
                out.paid += 1
            elif written:
                out.failed += 1
            return
        looks = charge.lookups + 1
        updated = await session.execute(
            text(
                "update public.billing_charges set status = 'unknown', lookups = :n, "
                "next_lookup_at = :at where business_id = :b and id = :id "
                "and status in ('pending', 'unknown') returning id"
            ),
            {
                "n": looks,
                "at": now + lookup_delay(looks + 1),  # the wait before the NEXT look
                "b": business_id,
                "id": charge.id,
            },
        )
        if updated.first() is not None and looks == UNRESOLVED_AFTER_LOOKUPS:
            await _safe_audit(
                session,
                business_id,
                AuditAction.BILLING_CHARGE_UNRESOLVED,
                charge.id,
                {"statement": str(charge.statement_id), "lookups": looks},
            )


async def _mark(
    business_id: uuid.UUID, charge: Charge, side: Side, clock: Clock
) -> None:
    async with side() as session:
        now = await clock(session)
        await session.execute(
            text(
                "update public.billing_charges set next_lookup_at = :at "
                "where business_id = :b and id = :id and status in ('pending', "
                "'unknown') and next_lookup_at is null"
            ),
            {"at": now + _LOOKUP_FIRST, "b": business_id, "id": charge.id},
        )


async def _reconcile(session: AsyncSession, snapshot: _Snapshot, now: datetime) -> None:
    """Bring the subscription's status in line with what is owed (module docstring)."""
    states = [snapshot.assess(s, now).state for s in snapshot.statements]
    failing = False
    exhausted = PayState.EXHAUSTED in states
    for statement in snapshot.statements:
        if any(c.payment_failure for c in snapshot.charges.get(statement.id, [])):
            failing = True
    owed = [s for s in states if s not in (PayState.HELD, PayState.PAID)]
    subscription = snapshot.subscription
    moves: list[tuple[Status, str]] = []
    status = subscription.status
    if exhausted:
        if status is Status.ACTIVE:
            moves.append((Status.PAST_DUE, "payment_failed"))
        if status in (Status.ACTIVE, Status.PAST_DUE):
            moves.append((Status.SUSPENDED, "dunning_exhausted"))
    elif failing:
        if status is Status.ACTIVE:
            moves.append((Status.PAST_DUE, "payment_failed"))
    elif not owed and status in (Status.PAST_DUE, Status.SUSPENDED):
        moves.append((Status.ACTIVE, "payment_succeeded"))
    for to, why in moves:
        try:
            await transition(session, subscription, to, why)
        except TransitionRefused:
            return


def _earliest(values: Sequence[datetime | None]) -> datetime | None:
    present = [v for v in values if v is not None]
    return min(present) if present else None


async def _finish(
    business_id: uuid.UUID,
    *,
    side: Side,
    clock: Clock,
    key_missing: bool = False,
) -> None:
    """Under the subscription's row lock (the close takes the same one, so a statement
    it stores cannot be missed): read fresh, bring the status in line, write when the
    business is next due. With no credentials key an attempt cannot be made, so it
    waits an hour (`_NO_KEY_WAIT`); a lookup needs no key and keeps its own time, and a
    business with nothing owed is not due at all."""
    async with side() as session:
        now = await clock(session)
        locked = await lock_live(session, business_id)
        if locked is None:
            return
        snapshot = await _snapshot(session, locked[0])
        await _reconcile(session, snapshot, now)
        waits: list[datetime | None] = []
        for statement in snapshot.statements:
            decision = snapshot.assess(statement, now)
            if key_missing and decision.action == "attempt":
                waits.append(now + _NO_KEY_WAIT)
            else:
                waits.append(decision.due_at(now))
        due = _earliest(waits)
        await session.execute(
            text(
                "update public.billing_subscriptions set next_collect_at = :at "
                "where business_id = :b and id = :id"
            ),
            {"at": due, "b": business_id, "id": locked[0].id},
        )


async def collect(
    business_id: uuid.UUID,
    *,
    side: Side,
    port: PaymentPort,
    keyring: CredentialKeyring,
    clock: Clock = db_clock,
) -> CollectResult:
    """One collection for one business (module docstring). `side` opens the business's
    short job-principal transactions; `clock` reads the database's clock in one."""
    out = CollectResult()
    async with side() as session:
        now = await clock(session)
        locked = await lock_live(session, business_id)
        if locked is None:
            return out
        snapshot = await _snapshot(session, locked[0])
    for statement in snapshot.statements:
        decision = snapshot.assess(statement, now)
        try:
            if decision.action == "mark" and decision.charge is not None:
                await _mark(business_id, decision.charge, side, clock)
            elif decision.action == "lookup" and decision.charge is not None:
                await _look(
                    business_id,
                    decision.charge,
                    side=side,
                    port=port,
                    clock=clock,
                    out=out,
                )
            elif decision.action == "attempt" and not keyring.configured:
                if out.skipped is None:
                    _log.warning(
                        "a billing attempt waits: no credentials key on this machine",
                        extra={"fields": {"business_id": str(business_id)}},
                    )
                out.skipped = "no_key"
            elif decision.action == "attempt":
                await _attempt(
                    business_id,
                    statement,
                    decision.attempt,
                    side=side,
                    port=port,
                    keyring=keyring,
                    clock=clock,
                    out=out,
                )
        except Exception as error:  # noqa: BLE001 - one statement never stops the next
            out.errors += 1
            _log.error(
                "a billing statement could not be collected",
                extra={
                    "fields": {
                        "business_id": str(business_id),
                        "error": type(error).__name__,
                    }
                },
            )
    await _finish(
        business_id, side=side, clock=clock, key_missing=not keyring.configured
    )
    return out


async def release_statement(
    session: AsyncSession, business_id: uuid.UUID, statement_id: uuid.UUID
) -> bool:
    """Release a held statement: write the control row and make collection due now.
    The job principal's session. False when the statement is not held (it has a charge
    row already, or does not exist or has no amount)."""
    row = (
        await session.execute(
            text(
                "select s.gross_minor, s.currency from public.billing_statements s "
                "where s.business_id = :b and s.id = :s and s.gross_minor > 0 "
                "and not exists (select 1 from public.billing_charges c "
                "where c.business_id = s.business_id and c.statement_id = s.id)"
            ),
            {"b": business_id, "s": statement_id},
        )
    ).first()
    if row is None:
        return False
    inserted = (
        await session.execute(
            text(
                "insert into public.billing_charges (business_id, statement_id, "
                "attempt, idempotency_key, amount_minor, currency, status, reason) "
                "values (:b, :s, 1, :key, :amount, :currency, 'failed', 'released') "
                "on conflict do nothing returning id"
            ),
            {
                "b": business_id,
                "s": statement_id,
                "key": f"{statement_id}:1",
                "amount": row[0],
                "currency": row[1],
            },
        )
    ).first()
    if inserted is None:
        return False
    await session.execute(
        text(
            "update public.billing_subscriptions set next_collect_at = now() "
            "where business_id = :b and status <> 'canceled'"
        ),
        {"b": business_id},
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.BILLING_STATEMENT_RELEASED,
        target_type=AuditTarget.BILLING_STATEMENT,
        target_id=statement_id,
        payload={"by": "operator"},
    )
    return True


@dataclass(frozen=True, slots=True)
class PaymentSummary:
    """What the owner is told about one statement's payment. `state` is a `PayState`
    value, `waiting` (nothing tried yet) or `nothing_to_charge` (no amount). `reason`
    is the last failure's code; `next_try_at` is None when a try is due now or never.
    `no_tries_left`: the statement used all `MAX_ATTEMPTS`, so no new card is charged
    for it. `new_card`: the last failure was not on the card now on file, which is tried
    next."""

    state: str
    reason: str | None = None
    next_try_at: datetime | None = None
    paid_at: datetime | None = None
    document_number: str | None = None
    attempts: int = 0
    no_tries_left: bool = False
    new_card: bool = False


async def payment_summaries(
    session: AsyncSession,
    business_id: uuid.UUID,
    statements: Sequence[tuple[uuid.UUID, int, bool]],
    now: datetime,
    active_method_id: uuid.UUID | None,
) -> dict[uuid.UUID, PaymentSummary]:
    """The payment state of each statement `(id, gross_minor, held_rule)`, read from its
    charges (an owner's or administrator's session sees them; any other role sees none,
    and the route does not call this for one)."""
    ids = [s[0] for s in statements]
    charges: dict[uuid.UUID, list[Charge]] = {}
    if ids:
        rows = await session.execute(
            text(
                f"select {_CHARGE_COLUMNS} from public.billing_charges "
                "where business_id = :b and statement_id = any(:ids) order by attempt"
            ),
            {"b": business_id, "ids": ids},
        )
        for row in rows.all():
            charge = _charge(row)
            charges.setdefault(charge.statement_id, []).append(charge)
    out: dict[uuid.UUID, PaymentSummary] = {}
    for statement_id, gross, held_rule in statements:
        if gross <= 0:
            out[statement_id] = PaymentSummary("nothing_to_charge")
            continue
        rows_of = charges.get(statement_id, [])
        found = assess(
            held_rule=held_rule,
            charges=rows_of,
            active_method_id=active_method_id,
            now=now,
        )
        state = found.state.value
        if found.state is PayState.READY and not rows_of:
            state = "waiting"
        last = found.charge
        out[statement_id] = PaymentSummary(
            state,
            reason=last.reason if last is not None else None,
            next_try_at=found.at if found.action == "wait" else None,
            paid_at=last.settled_at if found.state is PayState.PAID and last else None,
            document_number=last.document_number
            if found.state is PayState.PAID and last
            else None,
            attempts=len([c for c in rows_of if c.status != "pending"]),
            no_tries_left=found.state is PayState.EXHAUSTED
            and last is not None
            and last.attempt >= MAX_ATTEMPTS,
            new_card=found.state is PayState.RETRYING
            and active_method_id is not None
            and last is not None
            and last.payment_method_id != active_method_id,
        )
    return out

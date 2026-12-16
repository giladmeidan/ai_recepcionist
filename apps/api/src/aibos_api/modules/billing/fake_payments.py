"""The fake `PaymentPort` (overview section 4): an in-memory gateway that plays every
outcome that matters for money, so no test reaches a provider. Scripted per call, in
order; a charge with nothing scripted is approved."""

from __future__ import annotations

from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

from aibos_api.modules.billing.money import Money
from aibos_api.modules.billing.payment_port import (
    CardSetup,
    CardToken,
    ChargeResult,
    DocumentKind,
    IdempotencyConflict,
    PaymentCapabilities,
    PaymentCode,
    PaymentError,
    PaymentMethodInfo,
    PaymentStatus,
    RefundResult,
    TaxDocumentRequest,
    check_payment_request,
)

__all__ = ["FakePayments"]

Hook = Callable[[str], Awaitable[None]]


class _Kind(StrEnum):
    APPROVE = "approve"
    DECLINE = "decline"
    TIMEOUT_AFTER_CHARGE = "timeout_after_charge"  # charged, the answer was lost
    TIMEOUT_BEFORE_CHARGE = "timeout_before_charge"  # nothing charged, no answer
    TIMEOUT_LATE_LANDING = "timeout_late_landing"  # charged, but not visible yet


@dataclass(frozen=True)
class _Outcome:
    kind: _Kind
    reason: PaymentCode = PaymentCode.DECLINED
    hidden_lookups: int = 0


@dataclass
class _Charge:
    """What the provider holds under one idempotency key."""

    fingerprint: tuple[CardToken, Money]  # token and amount decide a key's identity
    result: ChargeResult
    amount: Money
    hidden_lookups: int = 0  # find_charge answers `None` this many times first
    refunded: Money = field(init=False)

    def __post_init__(self) -> None:
        self.refunded = Money.zero(self.amount.currency)


class FakePayments:
    """`charges` is what the provider holds, by idempotency key: a charge appears here
    only when the provider took (or declined) it, never for a timeout before charging.
    `refunds` lists the refunds it made. `calls` is the name of every operation started,
    in order (no tokens, no buyer details). `before_call`, when given, is awaited at the
    start of every operation with its name, to look at the world while a call is in
    flight (for instance, that no transaction is open)."""

    def __init__(
        self,
        *,
        capabilities: PaymentCapabilities | None = None,
        issues_allocation_numbers: bool = True,
        before_call: Hook | None = None,
    ) -> None:
        self._capabilities = capabilities or PaymentCapabilities(provider="fake")
        self._allocations = issues_allocation_numbers
        self.before_call = before_call
        self.calls: list[str] = []
        self.charges: dict[str, _Charge] = {}
        self.refunds: list[tuple[str, Money]] = []
        self._setups: dict[str, PaymentMethodInfo] = {}
        self._tokens: set[str] = set()
        self._scripted: deque[_Outcome] = deque()
        self._failed_lookups = 0
        self._scripted_refunds: deque[PaymentCode | None] = deque()
        self._sequence = 0

    @property
    def capabilities(self) -> PaymentCapabilities:
        return self._capabilities

    # --- scripting ---

    def approve(self, *, times: int = 1) -> None:
        """The next `times` new charges are approved (the default)."""
        self._scripted.extend([_Outcome(_Kind.APPROVE)] * times)

    def decline(
        self, reason: PaymentCode = PaymentCode.DECLINED, *, times: int = 1
    ) -> None:
        """The next `times` new charges fail with `reason`: nothing is charged."""
        if reason not in _PROVIDER_REASONS:
            raise ValueError("a decline reason is one a provider gives")
        self._scripted.extend([_Outcome(_Kind.DECLINE, reason)] * times)

    def timeout_after_charge(self, *, times: int = 1) -> None:
        """The next new charge is taken and its document issued, then the answer is
        lost: the caller sees `UNKNOWN`, `find_charge` finds it."""
        self._scripted.extend([_Outcome(_Kind.TIMEOUT_AFTER_CHARGE)] * times)

    def timeout_before_charge(self, *, times: int = 1) -> None:
        """The next new charge times out before the provider took it: `UNKNOWN`, and
        `find_charge` finds nothing."""
        self._scripted.extend([_Outcome(_Kind.TIMEOUT_BEFORE_CHARGE)] * times)

    def timeout_late_landing(self, *, lookups: int = 1, times: int = 1) -> None:
        """The next new charge is taken but the provider does not show it yet: the
        caller sees `UNKNOWN`, and the first `lookups` calls of `find_charge` answer
        `None`, then it is found. A retry of `charge` under the same key gets the
        first result."""
        if lookups < 1:
            raise ValueError("lookups is at least 1")
        self._scripted.extend(
            [_Outcome(_Kind.TIMEOUT_LATE_LANDING, hidden_lookups=lookups)] * times
        )

    def fail_lookup(self, *, times: int = 1) -> None:
        """The next `times` calls of `find_charge` cannot tell: `UNKNOWN`."""
        self._failed_lookups += times

    def hold_charge(
        self,
        idempotency_key: str,
        token: CardToken,
        amount: Money,
        result: ChargeResult,
    ) -> None:
        """The provider already holds `idempotency_key` for this token and amount (the
        caller's charge, with another token or amount, is a conflict; a lookup finds
        it)."""
        self.charges[idempotency_key] = _Charge((token, amount), result, amount)

    def decline_next_refund(self, reason: PaymentCode = PaymentCode.DECLINED) -> None:
        if reason not in _PROVIDER_REASONS:
            raise ValueError("a decline reason is one a provider gives")
        self._scripted_refunds.append(reason)

    # --- the port ---

    async def start_card_setup(self, business_id: UUID, return_url: str) -> CardSetup:
        await self._begin("start_card_setup")
        if not isinstance(business_id, UUID) or not return_url.startswith(
            ("https://", "http://")
        ):
            raise PaymentError(PaymentCode.BAD_REQUEST)
        reference = f"fake-setup-{self._next()}"
        self._setups[reference] = PaymentMethodInfo(
            token=CardToken(f"fake-token-{self._next()}"),
            last_four="4242",
            expiry_month=12,
            expiry_year=2030,
        )
        return CardSetup(reference, f"https://pay.fake.invalid/setup/{reference}")

    async def complete_card_setup(self, provider_reference: str) -> PaymentMethodInfo:
        await self._begin("complete_card_setup")
        info = self._setups.get(provider_reference)
        if info is None:
            raise PaymentError(PaymentCode.NOT_FOUND)
        self._tokens.add(info.token.reveal())
        return info

    async def charge(
        self,
        token: CardToken,
        amount: Money,
        idempotency_key: str,
        document: TaxDocumentRequest,
    ) -> ChargeResult:
        await self._begin("charge")
        check_payment_request(
            self._capabilities, amount, document, DocumentKind.TAX_INVOICE_RECEIPT
        )
        if not idempotency_key:
            raise PaymentError(PaymentCode.BAD_REQUEST)
        fingerprint = (token, amount)
        held = self.charges.get(idempotency_key)
        if held is not None:
            if held.fingerprint != fingerprint:
                raise IdempotencyConflict
            return held.result  # the first result, never a second charge
        outcome = (
            self._scripted.popleft() if self._scripted else _Outcome(_Kind.APPROVE)
        )
        if outcome.kind is _Kind.TIMEOUT_BEFORE_CHARGE:
            return ChargeResult.unknown()
        if outcome.kind is _Kind.DECLINE:
            result = ChargeResult.failed(outcome.reason)
        elif token.reveal() not in self._tokens:
            result = ChargeResult.failed(PaymentCode.INVALID_TOKEN)
        else:
            number = self._next()
            result = ChargeResult.succeeded(
                f"fake-charge-{number}",
                f"fake-doc-{number}",
                f"fake-alloc-{number}" if self._allocations else None,
            )
        self.charges[idempotency_key] = _Charge(
            fingerprint, result, amount, outcome.hidden_lookups
        )
        if outcome.kind in (_Kind.TIMEOUT_AFTER_CHARGE, _Kind.TIMEOUT_LATE_LANDING):
            return ChargeResult.unknown()
        return result

    async def find_charge(self, idempotency_key: str) -> ChargeResult | None:
        await self._begin("find_charge")
        if self._failed_lookups:
            self._failed_lookups -= 1
            return ChargeResult.unknown()
        held = self.charges.get(idempotency_key)
        if held is None:
            return None
        if held.hidden_lookups:
            held.hidden_lookups -= 1
            return None
        return held.result

    async def refund(
        self, charge_reference: str, amount: Money, document: TaxDocumentRequest
    ) -> RefundResult:
        await self._begin("refund")
        check_payment_request(
            self._capabilities, amount, document, DocumentKind.CREDIT_NOTE
        )
        held = next(
            (
                c
                for c in self.charges.values()
                if c.result.status is PaymentStatus.SUCCEEDED
                and c.result.provider_reference == charge_reference
            ),
            None,
        )
        if held is None:
            raise PaymentError(PaymentCode.NOT_FOUND)
        if amount.currency != held.amount.currency:
            raise PaymentError(PaymentCode.UNSUPPORTED_CURRENCY)
        if amount > held.amount - held.refunded:
            raise PaymentError(PaymentCode.REFUND_EXCEEDS_CHARGE)
        if self._scripted_refunds:
            declined = self._scripted_refunds.popleft()
            if declined is not None:
                return RefundResult.failed(declined)
        held.refunded = held.refunded + amount
        self.refunds.append((charge_reference, amount))
        number = self._next()
        return RefundResult.succeeded(f"fake-refund-{number}", f"fake-credit-{number}")

    # --- inside ---

    def _next(self) -> int:
        self._sequence += 1
        return self._sequence

    async def _begin(self, operation: str) -> None:
        self.calls.append(operation)
        if self.before_call is not None:
            await self.before_call(operation)


_PROVIDER_REASONS = frozenset(
    {
        PaymentCode.DECLINED,
        PaymentCode.INSUFFICIENT_FUNDS,
        PaymentCode.EXPIRED_CARD,
        PaymentCode.INVALID_TOKEN,
    }
)

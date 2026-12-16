"""`PaymentPort`: how the billing engine reaches a payment gateway (B6, ADR-038,
docs/plan/payment-provider-assessment.md section 5 to 7).

The app computes every amount; the gateway holds the card token, charges an exact amount
and, in the SAME call, issues the Israeli tax document (Cardcom and Grow do this
atomically, so the document request travels inside `charge` and `refund`). The port is
shaped for gateways. A merchant of record (Paddle) owns the subscription and the
invoice: that is not an adapter swap and is not designed for here.

THE IDEMPOTENCY KEY IS THE CHARGE'S IDENTITY. The caller builds it from the
statement and the attempt (never from model text) and writes its own charge row
first. A repeated key never charges twice: the provider answers with the first
result (two requests in flight at once are not deduplicated by every gateway, so the
caller's own row lock still comes first).

AN UNKNOWN RESULT IS NEVER SUCCESS AND NEVER A REASON TO CHARGE AGAIN (ADR-031).
`charge` returns `ChargeResult(status=UNKNOWN)` when the answer was lost; the
caller then calls `find_charge` with the same key. `find_charge` answers with the
charge, with `UNKNOWN` (the lookup itself failed: could not tell, look again later)
or with `None`. `None` is not final: a request that timed out can still land. It
allows only a retry of the LOOKUP under the SAME key after a delay, never a new
attempt key. A customer or an owner is told "paid" only after a `SUCCEEDED`.

A REFUSED REQUEST RAISES. A zero or negative amount, a currency the adapter does not
list, a document that does not match the amount, a refund above what is left:
nothing was sent to the provider, and `PaymentError` carries a code only (no name,
no tax id). `check_payment_request` holds these rules once; every adapter calls it.
A provider's own "no" is a `FAILED` result with a stable reason code.

A KEY USED FOR ANOTHER REQUEST IS NOT A REFUSAL. `IdempotencyConflict` is a different
exception on purpose: a charge MAY EXIST under the key. Resolve it with `find_charge`;
never mark the attempt failed and never start a new key because of it. Only the token
and the amount decide a conflict; an edit of the buyer's details does not.

NO TOKEN VALUE IN A LOG. `CardToken` hides its value from `repr` and `str`;
`reveal()` is the one way to read it, for the adapter's own request.

NO TRANSACTION IS OPEN DURING A CALL (ADR-030): a port call can take seconds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from aibos_api.modules.billing.money import BASIS_POINTS, Money, vat_on

__all__ = [
    "CardSetup",
    "CardToken",
    "ChargeResult",
    "DocumentKind",
    "DocumentLine",
    "IdempotencyConflict",
    "PaymentCapabilities",
    "PaymentCode",
    "PaymentError",
    "PaymentMethodInfo",
    "PaymentPort",
    "PaymentStatus",
    "RefundResult",
    "TaxDocumentRequest",
    "check_payment_request",
]


class PaymentCode(StrEnum):
    # A provider's "no" (a FAILED result): nothing was charged or refunded.
    DECLINED = "declined"
    INSUFFICIENT_FUNDS = "insufficient_funds"
    EXPIRED_CARD = "expired_card"
    INVALID_TOKEN = "invalid_token"
    # A request the port refuses before any provider call (PaymentError).
    INVALID_AMOUNT = "invalid_amount"
    UNSUPPORTED_CURRENCY = "unsupported_currency"
    DOCUMENT_MISMATCH = "document_mismatch"
    REFUND_EXCEEDS_CHARGE = "refund_exceeds_charge"
    NOT_FOUND = "not_found"
    BAD_REQUEST = "bad_request"


class PaymentError(Exception):
    """What a port raises on purpose for a refused request. The message is the code."""

    def __init__(self, code: PaymentCode) -> None:
        super().__init__(code.value)
        self.code = code


class IdempotencyConflict(Exception):
    """The key was already used with another token or amount. NOT a refusal: a charge
    may exist under this key. Call `find_charge`; never mark the attempt failed."""

    def __init__(self) -> None:
        super().__init__("idempotency_conflict")


class PaymentStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"  # the provider said no: nothing was charged
    UNKNOWN = "unknown"  # no answer: the charge may or may not exist, ask `find_charge`


class DocumentKind(StrEnum):
    TAX_INVOICE_RECEIPT = "tax_invoice_receipt"  # חשבונית מס קבלה, with a charge
    CREDIT_NOTE = "credit_note"  # חשבונית זיכוי, with a refund


class CardToken:
    """A provider's saved-card token. `repr` and `str` never show the value."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not isinstance(value, str) or not value:
            raise ValueError("a card token is a non-empty string")
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "CardToken(<hidden>)"

    __str__ = __repr__

    def __eq__(self, other: object) -> bool:
        return isinstance(other, CardToken) and other._value == self._value

    def __hash__(self) -> int:
        return hash(self._value)


@dataclass(frozen=True, slots=True)
class DocumentLine:
    """One line of the tax document: `quantity` units at `unit_price`, before VAT."""

    description: str
    quantity: int
    unit_price: Money

    def __post_init__(self) -> None:
        if not self.description.strip():
            raise ValueError("a document line needs a description")
        if isinstance(self.quantity, bool) or self.quantity < 1:
            raise ValueError("a document line quantity is a whole number of at least 1")

    @property
    def net(self) -> Money:
        return self.unit_price.times(self.quantity)


@dataclass(frozen=True, slots=True)
class TaxDocumentRequest:
    """What the gateway needs to issue the tax document with the charge or the refund.

    Prices are before VAT; VAT is computed once on the net total (ADR-038), so
    `gross` is exactly the amount the caller charges (or refunds). The buyer's
    details stay out of `repr`.
    """

    kind: DocumentKind
    buyer_legal_name: str = field(repr=False)
    buyer_tax_id: str = field(repr=False)
    buyer_email: str = field(repr=False)
    lines: tuple[DocumentLine, ...]
    vat_basis_points: int

    def __post_init__(self) -> None:
        if not (
            self.buyer_legal_name.strip()
            and self.buyer_tax_id.strip()
            and "@" in self.buyer_email
        ):
            raise ValueError("a tax document needs the buyer's name, tax id and email")
        if not self.lines:
            raise ValueError("a tax document needs at least one line")
        if isinstance(self.vat_basis_points, bool) or not (
            0 <= self.vat_basis_points <= BASIS_POINTS
        ):
            raise ValueError("a VAT rate is between 0 and 10000 basis points")
        if len({line.unit_price.currency for line in self.lines}) != 1:
            raise ValueError("every line of a document is in one currency")
        if self.net.minor <= 0:
            raise ValueError("a tax document's net total is positive")

    @property
    def currency(self) -> str:
        return self.lines[0].unit_price.currency

    @property
    def net(self) -> Money:
        total = Money.zero(self.currency)
        for line in self.lines:
            total = total + line.net
        return total

    @property
    def vat(self) -> Money:
        return vat_on(self.net, self.vat_basis_points)

    @property
    def gross(self) -> Money:
        return self.net + self.vat


@dataclass(frozen=True, slots=True)
class PaymentCapabilities:
    """What an adapter does."""

    provider: str
    issues_tax_document: bool = True  # the charge issues the document in the same call
    signed_notifications: bool = False  # Cardcom and Grow do not sign: a hint only
    currencies: frozenset[str] = frozenset({"ILS", "USD"})


@dataclass(frozen=True, slots=True)
class CardSetup:
    """A hosted page where the customer enters the card. We never see card data."""

    provider_reference: str
    redirect_url: str


@dataclass(frozen=True, slots=True)
class PaymentMethodInfo:
    token: CardToken
    last_four: str
    expiry_month: int
    expiry_year: int

    def __post_init__(self) -> None:
        if not (len(self.last_four) == 4 and self.last_four.isdigit()):
            raise ValueError("last_four is four digits")
        if not 1 <= self.expiry_month <= 12:
            raise ValueError("expiry_month is 1 to 12")


@dataclass(frozen=True, slots=True)
class ChargeResult:
    """`SUCCEEDED` carries the provider's reference and the document number (and an
    allocation number when the document needed one); `FAILED` carries a stable reason;
    `UNKNOWN` carries nothing: ask `find_charge`."""

    status: PaymentStatus
    provider_reference: str | None = None
    document_number: str | None = None
    allocation_number: str | None = None
    reason: PaymentCode | None = None

    def __post_init__(self) -> None:
        if self.status is PaymentStatus.SUCCEEDED:
            ok = (
                bool(self.provider_reference and self.document_number)
                and not self.reason
            )
        elif self.status is PaymentStatus.FAILED:
            ok = self.reason is not None and not (
                self.provider_reference
                or self.document_number
                or self.allocation_number
            )
        else:
            ok = not (
                self.provider_reference
                or self.document_number
                or self.allocation_number
                or self.reason
            )
        if not ok:
            raise ValueError(f"a {self.status.value} result carries the wrong fields")

    @classmethod
    def succeeded(
        cls,
        provider_reference: str,
        document_number: str,
        allocation_number: str | None = None,
    ) -> ChargeResult:
        return cls(
            PaymentStatus.SUCCEEDED,
            provider_reference,
            document_number,
            allocation_number,
        )

    @classmethod
    def failed(cls, reason: PaymentCode) -> ChargeResult:
        return cls(PaymentStatus.FAILED, reason=reason)

    @classmethod
    def unknown(cls) -> ChargeResult:
        return cls(PaymentStatus.UNKNOWN)


@dataclass(frozen=True, slots=True)
class RefundResult:
    """The same shape as a charge's: a credit document number when it succeeded."""

    status: PaymentStatus
    provider_reference: str | None = None
    document_number: str | None = None
    reason: PaymentCode | None = None

    def __post_init__(self) -> None:
        if self.status is PaymentStatus.SUCCEEDED:
            ok = (
                bool(self.provider_reference and self.document_number)
                and not self.reason
            )
        elif self.status is PaymentStatus.FAILED:
            ok = self.reason is not None and not (
                self.provider_reference or self.document_number
            )
        else:
            ok = not (self.provider_reference or self.document_number or self.reason)
        if not ok:
            raise ValueError(f"a {self.status.value} result carries the wrong fields")

    @classmethod
    def succeeded(cls, provider_reference: str, document_number: str) -> RefundResult:
        return cls(PaymentStatus.SUCCEEDED, provider_reference, document_number)

    @classmethod
    def failed(cls, reason: PaymentCode) -> RefundResult:
        return cls(PaymentStatus.FAILED, reason=reason)

    @classmethod
    def unknown(cls) -> RefundResult:
        return cls(PaymentStatus.UNKNOWN)


class PaymentPort(Protocol):
    @property
    def capabilities(self) -> PaymentCapabilities: ...

    async def start_card_setup(self, business_id: UUID, return_url: str) -> CardSetup:
        """A hosted page for the customer's card. Raises `PaymentError` (`BAD_REQUEST`)
        for a return address the port refuses."""
        ...

    async def complete_card_setup(self, provider_reference: str) -> PaymentMethodInfo:
        """After the customer returns: look the setup up at the provider (never trust
        the return address alone) and give the token. `PaymentError`
        `NOT_FOUND` when the provider knows no such setup."""
        ...

    async def charge(
        self,
        token: CardToken,
        amount: Money,
        idempotency_key: str,
        document: TaxDocumentRequest,
    ) -> ChargeResult:
        """Charge `amount` and issue `document` in the same call. Raises `PaymentError`
        before any provider call for: an amount that is zero or negative
        (`INVALID_AMOUNT`), a currency the adapter does not list
        (`UNSUPPORTED_CURRENCY`), a document that is not a tax invoice receipt for
        exactly `amount` (`DOCUMENT_MISMATCH`). Raises `IdempotencyConflict` (not a
        `PaymentError`: a charge may exist) for a key used with another token or
        amount. A repeated key returns the first result. After an `UNKNOWN` result,
        never call `charge` again: call `find_charge`."""
        ...

    async def find_charge(self, idempotency_key: str) -> ChargeResult | None:
        """What the provider holds under this key. `ChargeResult.unknown()` means the
        lookup itself could not tell: look again later, assume nothing. `None` means
        the provider holds nothing right now: a charge can still land late, so the
        only allowed next step is the same lookup after a delay, with the SAME key
        and never a new attempt key. Only a `FAILED` or `SUCCEEDED` result settles
        the attempt."""
        ...

    async def refund(
        self, charge_reference: str, amount: Money, document: TaxDocumentRequest
    ) -> RefundResult:
        """Refund part or all of a succeeded charge, with a credit document for exactly
        `amount`. Raises `PaymentError`: `NOT_FOUND`, `INVALID_AMOUNT`,
        `UNSUPPORTED_CURRENCY`, `DOCUMENT_MISMATCH`, `REFUND_EXCEEDS_CHARGE` (above what
        is left after earlier refunds). NOT safe to retry: it needs an idempotency key
        and a lookup (`find_refund`) before its first real caller."""
        ...


def check_payment_request(
    capabilities: PaymentCapabilities,
    amount: Money,
    document: TaxDocumentRequest,
    kind: DocumentKind,
) -> None:
    """The refusals every adapter makes before any provider call: a positive amount, a
    currency the adapter lists, and a document of `kind` whose gross is exactly
    `amount`. Raises `PaymentError`."""
    if amount.minor <= 0:
        raise PaymentError(PaymentCode.INVALID_AMOUNT)
    if amount.currency not in capabilities.currencies:
        raise PaymentError(PaymentCode.UNSUPPORTED_CURRENCY)
    if document.kind is not kind or document.gross != amount:
        raise PaymentError(PaymentCode.DOCUMENT_MISMATCH)

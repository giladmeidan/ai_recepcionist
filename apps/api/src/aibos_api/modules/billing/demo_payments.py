"""The demo payment gateway for the local stack (T457, ADR-041): the fake, driven by the
demo card.

`make billing-card ARGS='--card <outcome>'` saves a card whose token is
`demo-<outcome>`; this gateway reads the outcome from the token it is asked to charge,
so what happens to the next charge is a property of the card the owner is trying,
with no state shared between the script and the worker. The outcomes: `approve`,
`decline` (the provider says no), `insufficient` (no funds), `timeout-after` (charged,
the answer lost), `timeout-before` (no answer, nothing charged) and `late` (charged,
not visible on the first look).

THE CARD PAGE (T460). `start_card_setup` answers the app's own test page (a path, not
an address of a provider) and a reference that is not a card: looked up as it is, the
gateway knows nothing (`NOT_FOUND`), as a provider does for a setup nobody finished. The
owner's choice on the test page gives the reference of one demo card (`demo_card`),
which any process can read with no state shared.

The fake lives in the worker's memory: a restart forgets its charges, so a charge left
unknown across a restart stays unknown (looked up and never found; safe, nothing is
charged twice). Only a local stack builds it (`PAYMENTS_DEMO`, which the settings refuse
without an explicit `APP_ENV=local`).
"""

from __future__ import annotations

from typing import Final
from uuid import UUID, uuid4

from aibos_api.modules.billing.fake_payments import FakePayments
from aibos_api.modules.billing.money import Money
from aibos_api.modules.billing.payment_port import (
    CardSetup,
    CardToken,
    ChargeResult,
    DocumentKind,
    PaymentCapabilities,
    PaymentCode,
    PaymentError,
    PaymentMethodInfo,
    TaxDocumentRequest,
    check_payment_request,
)

__all__ = ["CARD_OUTCOMES", "DemoPayments", "card_page_path", "demo_card"]

TOKEN_PREFIX: Final = "demo-"
SETUP_PREFIX: Final = "demo-setup-"
CARD_OUTCOMES: Final = (
    "approve",
    "decline",
    "insufficient",
    "timeout-after",
    "timeout-before",
    "late",
)


def demo_card(outcome: str) -> str:
    """The setup reference that gives the card of `outcome`."""
    if outcome not in CARD_OUTCOMES:
        raise ValueError("an unknown demo card")
    return f"{SETUP_PREFIX}{outcome}"


# A different number for a card that declines, so a replacement shows on the screen.
_LAST_FOUR: Final = {"decline": "0002", "insufficient": "9995"}


def card_page_path(business_id: UUID) -> str:
    """The web app's test card page for a business, with no locale: the web knows the
    same path (`testCardPath`) and follows no other one."""
    return f"/businesses/{business_id}/billing/test-card"


class DemoPayments(FakePayments):
    """`FakePayments` that scripts each new charge from its card's token."""

    def __init__(self) -> None:
        super().__init__(capabilities=PaymentCapabilities(provider="demo"))

    async def start_card_setup(self, business_id: UUID, return_url: str) -> CardSetup:
        await self._begin("start_card_setup")
        if not return_url.startswith(("https://", "http://")):
            raise PaymentError(PaymentCode.BAD_REQUEST)
        return CardSetup(
            f"{SETUP_PREFIX}pending-{uuid4().hex}", card_page_path(business_id)
        )

    async def complete_card_setup(self, provider_reference: str) -> PaymentMethodInfo:
        if provider_reference.startswith(SETUP_PREFIX):
            outcome = provider_reference.removeprefix(SETUP_PREFIX)
            if outcome in CARD_OUTCOMES:
                await self._begin("complete_card_setup")
                token = f"{TOKEN_PREFIX}{outcome}"
                self._tokens.add(token)
                last_four = _LAST_FOUR.get(outcome, "4242")
                return PaymentMethodInfo(CardToken(token), last_four, 12, 2030)
        return await super().complete_card_setup(provider_reference)

    async def charge(
        self,
        token: CardToken,
        amount: Money,
        idempotency_key: str,
        document: TaxDocumentRequest,
    ) -> ChargeResult:
        # The refusals first: a request the port refuses must not leave an outcome
        # scripted for the next charge.
        check_payment_request(
            self._capabilities, amount, document, DocumentKind.TAX_INVOICE_RECEIPT
        )
        outcome = token.reveal().removeprefix(TOKEN_PREFIX)
        if (
            token.reveal().startswith(TOKEN_PREFIX)
            and idempotency_key not in self.charges
        ):
            self._tokens.add(token.reveal())
            if outcome == "decline":
                self.decline()
            elif outcome == "insufficient":
                self.decline(PaymentCode.INSUFFICIENT_FUNDS)
            elif outcome == "timeout-after":
                self.timeout_after_charge()
            elif outcome == "timeout-before":
                self.timeout_before_charge()
            elif outcome == "late":
                self.timeout_late_landing()
            elif outcome != "approve":
                raise PaymentError(PaymentCode.INVALID_TOKEN)
        return await super().charge(token, amount, idempotency_key, document)

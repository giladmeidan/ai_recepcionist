"""PaymentPort and its fake (B6, ADR-038, ADR-031): every outcome that matters for
money, and the rules that keep a charge from happening twice and a token from a log."""

from uuid import uuid4

import pytest
from aibos_api.modules.billing.fake_payments import FakePayments
from aibos_api.modules.billing.money import Money
from aibos_api.modules.billing.payment_port import (
    CardToken,
    ChargeResult,
    DocumentKind,
    DocumentLine,
    IdempotencyConflict,
    PaymentCapabilities,
    PaymentCode,
    PaymentError,
    PaymentMethodInfo,
    PaymentPort,
    PaymentStatus,
    TaxDocumentRequest,
    check_payment_request,
)

pytestmark = pytest.mark.anyio

URL = "https://app.example/billing/return"


def document(
    net: int = 10_000,
    *,
    kind: DocumentKind = DocumentKind.TAX_INVOICE_RECEIPT,
    currency: str = "ILS",
) -> TaxDocumentRequest:
    return TaxDocumentRequest(
        kind=kind,
        buyer_legal_name="מספרת דנה בע״מ",
        buyer_tax_id="515151515",
        buyer_email="dana@example.com",
        lines=(DocumentLine("Plan", 1, Money(net, currency)),),
        vat_basis_points=1800,
    )


def gross(net: int = 10_000, currency: str = "ILS") -> Money:
    return document(net, currency=currency).gross


async def card(fake: FakePayments) -> CardToken:
    setup = await fake.start_card_setup(uuid4(), URL)
    return (await fake.complete_card_setup(setup.provider_reference)).token


def test_the_fake_satisfies_the_port() -> None:
    port: PaymentPort = FakePayments()
    assert port.capabilities.provider == "fake"
    assert port.capabilities.issues_tax_document


async def test_card_setup_gives_a_token_last_four_and_expiry() -> None:
    fake = FakePayments()
    setup = await fake.start_card_setup(uuid4(), URL)
    info = await fake.complete_card_setup(setup.provider_reference)
    assert (info.last_four, info.expiry_month, info.expiry_year) == ("4242", 12, 2030)
    with pytest.raises(PaymentError) as unknown:
        await fake.complete_card_setup("nope")
    assert unknown.value.code is PaymentCode.NOT_FOUND
    with pytest.raises(PaymentError) as bad:
        await fake.start_card_setup(uuid4(), "javascript:alert(1)")
    assert bad.value.code is PaymentCode.BAD_REQUEST


async def test_an_approved_charge_carries_the_references_and_the_document() -> None:
    fake = FakePayments()
    result = await fake.charge(await card(fake), gross(), "stmt-1:1", document())
    assert result.status is PaymentStatus.SUCCEEDED
    assert (
        result.provider_reference
        and result.document_number
        and result.allocation_number
    )
    assert await fake.find_charge("stmt-1:1") == result


async def test_an_adapter_without_allocation_numbers_gives_none() -> None:
    fake = FakePayments(issues_allocation_numbers=False)
    result = await fake.charge(await card(fake), gross(), "k", document())
    assert result.status is PaymentStatus.SUCCEEDED and result.allocation_number is None


@pytest.mark.parametrize(
    "reason",
    [PaymentCode.DECLINED, PaymentCode.INSUFFICIENT_FUNDS, PaymentCode.EXPIRED_CARD],
)
async def test_a_decline_is_a_failed_result_with_a_stable_reason(
    reason: PaymentCode,
) -> None:
    fake = FakePayments()
    token = await card(fake)
    fake.decline(reason)
    result = await fake.charge(token, gross(), "k", document())
    assert result == ChargeResult.failed(reason)
    # The key is spent: a repeat gives the same answer, it does not try again.
    assert await fake.charge(token, gross(), "k", document()) == result
    assert await fake.find_charge("k") == result


async def test_a_token_the_provider_does_not_know_fails_invalid_token() -> None:
    fake = FakePayments()
    result = await fake.charge(CardToken("stranger"), gross(), "k", document())
    assert result == ChargeResult.failed(PaymentCode.INVALID_TOKEN)


async def test_charged_then_timed_out_is_unknown_and_find_charge_resolves_it() -> None:
    fake = FakePayments()
    token = await card(fake)
    fake.timeout_after_charge()
    first = await fake.charge(token, gross(), "k", document())
    assert first == ChargeResult.unknown()
    found = await fake.find_charge("k")
    assert found is not None and found.status is PaymentStatus.SUCCEEDED
    assert found.document_number
    # Asking again with the key gives what the provider holds: still one charge.
    assert await fake.charge(token, gross(), "k", document()) == found
    assert len(fake.charges) == 1


async def test_timed_out_before_charging_is_unknown_and_nothing_is_found() -> None:
    fake = FakePayments()
    token = await card(fake)
    fake.timeout_before_charge()
    assert await fake.charge(token, gross(), "k", document()) == ChargeResult.unknown()
    assert await fake.find_charge("k") is None
    assert fake.charges == {}


async def test_a_repeated_key_returns_the_first_result_and_never_charges_twice() -> (
    None
):
    fake = FakePayments()
    token = await card(fake)
    first = await fake.charge(token, gross(), "k", document())
    again = await fake.charge(token, gross(), "k", document())
    assert again == first
    assert len(fake.charges) == 1 and fake.calls.count("charge") == 2
    # A second key is a second charge, with its own references.
    other = await fake.charge(token, gross(), "k2", document())
    assert other.provider_reference != first.provider_reference


async def test_a_key_reused_for_another_amount_is_a_conflict_not_a_refusal() -> None:
    fake = FakePayments()
    token = await card(fake)
    fake.timeout_after_charge()
    assert await fake.charge(token, gross(), "k", document()) == ChargeResult.unknown()
    with pytest.raises(IdempotencyConflict) as error:
        await fake.charge(token, gross(20_000), "k", document(20_000))
    # A conflict is not "nothing was sent": a charge exists under the key.
    assert not isinstance(error.value, PaymentError)
    found = await fake.find_charge("k")
    assert found is not None and found.status is PaymentStatus.SUCCEEDED
    assert len(fake.charges) == 1


async def test_editing_the_buyer_between_attempts_is_not_a_conflict() -> None:
    fake = FakePayments()
    token = await card(fake)
    fake.timeout_after_charge()
    await fake.charge(token, gross(), "k", document())
    edited = TaxDocumentRequest(
        kind=DocumentKind.TAX_INVOICE_RECEIPT,
        buyer_legal_name="Renamed Ltd",
        buyer_tax_id="515151515",
        buyer_email="new@example.com",
        lines=document().lines,
        vat_basis_points=1800,
    )
    again = await fake.charge(token, gross(), "k", edited)
    assert again == await fake.find_charge("k")
    assert again.status is PaymentStatus.SUCCEEDED
    assert len(fake.charges) == 1


async def test_a_lookup_that_cannot_tell_says_unknown_not_none() -> None:
    fake = FakePayments()
    token = await card(fake)
    fake.timeout_after_charge()
    await fake.charge(token, gross(), "k", document())
    fake.fail_lookup()
    assert await fake.find_charge("k") == ChargeResult.unknown()
    found = await fake.find_charge("k")  # the next lookup answers
    assert found is not None and found.status is PaymentStatus.SUCCEEDED


async def test_a_charge_that_lands_late_is_not_found_first_then_found() -> None:
    fake = FakePayments()
    token = await card(fake)
    fake.timeout_late_landing()
    assert await fake.charge(token, gross(), "k", document()) == ChargeResult.unknown()
    assert await fake.find_charge("k") is None  # not there yet: retry the SAME key
    found = await fake.find_charge("k")
    assert found is not None and found.status is PaymentStatus.SUCCEEDED
    assert len(fake.charges) == 1


@pytest.mark.parametrize(
    ("amount", "doc", "kind", "code"),
    [
        (
            Money(0, "ILS"),
            document(),
            DocumentKind.TAX_INVOICE_RECEIPT,
            "invalid_amount",
        ),
        (
            Money(-5, "ILS"),
            document(),
            DocumentKind.TAX_INVOICE_RECEIPT,
            "invalid_amount",
        ),
        (
            gross(10_000, "EUR"),
            document(currency="EUR"),
            DocumentKind.TAX_INVOICE_RECEIPT,
            "unsupported_currency",
        ),
        (
            gross() + Money(1, "ILS"),
            document(),
            DocumentKind.TAX_INVOICE_RECEIPT,
            "document_mismatch",
        ),
        (gross(), document(), DocumentKind.CREDIT_NOTE, "document_mismatch"),
    ],
)
def test_the_shared_validator_refuses_what_every_adapter_must_refuse(
    amount: Money, doc: TaxDocumentRequest, kind: DocumentKind, code: str
) -> None:
    capabilities = PaymentCapabilities(
        provider="x", currencies=frozenset({"ILS", "USD"})
    )
    with pytest.raises(PaymentError) as error:
        check_payment_request(capabilities, amount, doc, kind)
    assert error.value.code.value == code


def test_the_shared_validator_accepts_a_matching_request() -> None:
    check_payment_request(
        PaymentCapabilities(provider="x"),
        gross(),
        document(),
        DocumentKind.TAX_INVOICE_RECEIPT,
    )


async def test_the_script_is_used_in_order_one_per_new_charge() -> None:
    fake = FakePayments()
    token = await card(fake)
    fake.decline()
    fake.approve()
    statuses = [
        (await fake.charge(token, gross(), key, document())).status
        for key in ("a", "b", "c")
    ]
    assert statuses == [
        PaymentStatus.FAILED,
        PaymentStatus.SUCCEEDED,
        PaymentStatus.SUCCEEDED,
    ]


@pytest.mark.parametrize("minor", [0, -100])
async def test_a_charge_of_zero_or_less_is_refused_before_the_provider(
    minor: int,
) -> None:
    fake = FakePayments()
    token = await card(fake)
    with pytest.raises(PaymentError) as error:
        await fake.charge(token, Money(minor, "ILS"), "k", document())
    assert error.value.code is PaymentCode.INVALID_AMOUNT
    assert fake.charges == {}


async def test_a_currency_the_capabilities_do_not_list_is_refused() -> None:
    fake = FakePayments(
        capabilities=PaymentCapabilities(provider="fake", currencies=frozenset({"ILS"}))
    )
    token = await card(fake)
    with pytest.raises(PaymentError) as error:
        await fake.charge(token, gross(currency="USD"), "k", document(currency="USD"))
    assert error.value.code is PaymentCode.UNSUPPORTED_CURRENCY
    assert fake.charges == {}


@pytest.mark.parametrize(
    "bad",
    [document(9_999), document(kind=DocumentKind.CREDIT_NOTE)],
    ids=["amount differs from the document", "wrong document kind"],
)
async def test_a_document_that_does_not_match_the_charge_is_refused(
    bad: TaxDocumentRequest,
) -> None:
    fake = FakePayments()
    token = await card(fake)
    with pytest.raises(PaymentError) as error:
        await fake.charge(token, gross(), "k", bad)
    assert error.value.code is PaymentCode.DOCUMENT_MISMATCH


async def test_refunds_are_bounded_by_what_is_left_of_the_charge() -> None:
    fake = FakePayments()
    token = await card(fake)
    charged = await fake.charge(token, gross(), "k", document())
    ref = charged.provider_reference
    assert ref is not None
    total = gross()  # 11_800

    def credit(net: int) -> TaxDocumentRequest:
        return document(net, kind=DocumentKind.CREDIT_NOTE)

    first = await fake.refund(ref, credit(5_000).gross, credit(5_000))  # 5_900
    assert first.status is PaymentStatus.SUCCEEDED and first.document_number
    left = total - credit(5_000).gross
    assert left == Money(5_900, "ILS")
    with pytest.raises(PaymentError) as over:
        await fake.refund(ref, credit(5_001).gross, credit(5_001))
    assert over.value.code is PaymentCode.REFUND_EXCEEDS_CHARGE
    assert (
        await fake.refund(ref, left, credit(5_000))
    ).status is PaymentStatus.SUCCEEDED
    with pytest.raises(PaymentError) as spent:
        await fake.refund(ref, Money(118, "ILS"), credit(100))
    assert spent.value.code is PaymentCode.REFUND_EXCEEDS_CHARGE
    assert sum(m.minor for _, m in fake.refunds) == total.minor


async def test_a_refund_needs_a_succeeded_charge_a_positive_amount_a_credit_note() -> (
    None
):
    fake = FakePayments()
    token = await card(fake)
    fake.decline()
    declined = await fake.charge(token, gross(), "d", document())
    assert declined.provider_reference is None
    credit = document(kind=DocumentKind.CREDIT_NOTE)
    with pytest.raises(PaymentError) as missing:
        await fake.refund("no-such-charge", credit.gross, credit)
    assert missing.value.code is PaymentCode.NOT_FOUND
    ok = await fake.charge(token, gross(), "k", document())
    assert ok.provider_reference is not None
    with pytest.raises(PaymentError) as zero:
        await fake.refund(ok.provider_reference, Money(0, "ILS"), credit)
    assert zero.value.code is PaymentCode.INVALID_AMOUNT
    with pytest.raises(PaymentError) as kind:
        await fake.refund(ok.provider_reference, gross(), document())
    assert kind.value.code is PaymentCode.DOCUMENT_MISMATCH


async def test_a_declined_refund_changes_nothing() -> None:
    fake = FakePayments()
    token = await card(fake)
    charged = await fake.charge(token, gross(), "k", document())
    assert charged.provider_reference is not None
    credit = document(kind=DocumentKind.CREDIT_NOTE)
    fake.decline_next_refund(PaymentCode.DECLINED)
    refused = await fake.refund(charged.provider_reference, credit.gross, credit)
    assert (
        refused.status is PaymentStatus.FAILED
        and refused.reason is PaymentCode.DECLINED
    )
    assert fake.refunds == []
    ok = await fake.refund(charged.provider_reference, credit.gross, credit)
    assert ok.status is PaymentStatus.SUCCEEDED


async def test_calls_are_recorded_by_name_and_the_hook_sees_each() -> None:
    seen: list[str] = []

    async def hook(name: str) -> None:
        seen.append(name)

    fake = FakePayments(before_call=hook)
    token = await card(fake)
    await fake.charge(token, gross(), "k", document())
    await fake.find_charge("k")
    expected = [
        "start_card_setup",
        "complete_card_setup",
        "charge",
        "find_charge",
    ]
    assert fake.calls == seen == expected


async def test_no_token_value_appears_in_a_repr_or_str() -> None:
    fake = FakePayments()
    setup = await fake.start_card_setup(uuid4(), URL)
    info = await fake.complete_card_setup(setup.provider_reference)
    secret = info.token.reveal()
    assert secret
    charged = await fake.charge(info.token, gross(), "k", document())
    credit = document(kind=DocumentKind.CREDIT_NOTE)
    refund = await fake.refund(charged.provider_reference or "", credit.gross, credit)
    held = fake.charges["k"]
    for thing in (
        info.token,
        info,
        setup,
        charged,
        refund,
        held,
        document(),
        fake.capabilities,
        PaymentMethodInfo(info.token, "1234", 1, 2031),
    ):
        assert secret not in repr(thing) and secret not in str(thing)


def test_a_document_keeps_the_buyer_out_of_its_repr() -> None:
    doc = TaxDocumentRequest(
        kind=DocumentKind.TAX_INVOICE_RECEIPT,
        buyer_legal_name="Secret Ltd",
        buyer_tax_id="515151515",
        buyer_email="x@example.com",
        lines=(DocumentLine("A", 1, Money(100, "ILS")),),
        vat_basis_points=1800,
    )
    for hidden in ("Secret Ltd", "515151515", "x@example.com"):
        assert hidden not in repr(doc)


def test_vat_is_computed_once_on_the_net_not_per_line() -> None:
    # Three lines of 1 agora at 18%: once on the net 3 it is round(0.54) = 1;
    # per line it would be round(0.18) = 0 three times.
    doc = TaxDocumentRequest(
        kind=DocumentKind.TAX_INVOICE_RECEIPT,
        buyer_legal_name="X",
        buyer_tax_id="1",
        buyer_email="x@example.com",
        lines=tuple(DocumentLine(f"L{i}", 1, Money(1, "ILS")) for i in range(3)),
        vat_basis_points=1800,
    )
    assert doc.net == Money(3, "ILS")
    assert doc.vat == Money(1, "ILS") and doc.gross == Money(4, "ILS")


@pytest.mark.parametrize(
    "what", ["no lines", "mixed currency", "zero net", "no buyer", "bad vat"]
)
def test_an_invalid_document_is_refused(what: str) -> None:
    line = DocumentLine("A", 1, Money(100, "ILS"))
    base = {
        "kind": DocumentKind.TAX_INVOICE_RECEIPT,
        "buyer_legal_name": "X",
        "buyer_tax_id": "1",
        "buyer_email": "x@example.com",
        "lines": (line,),
        "vat_basis_points": 1800,
    }
    change: dict[str, object] = {
        "no lines": {"lines": ()},
        "mixed currency": {"lines": (line, DocumentLine("B", 1, Money(100, "USD")))},
        "zero net": {"lines": (DocumentLine("A", 1, Money(0, "ILS")),)},
        "no buyer": {"buyer_tax_id": " "},
        "bad vat": {"vat_basis_points": 10_001},
    }[what]  # type: ignore[assignment]
    with pytest.raises(ValueError):
        TaxDocumentRequest(**{**base, **change})  # type: ignore[arg-type]


def test_a_result_carries_only_the_fields_of_its_status() -> None:
    with pytest.raises(ValueError):
        ChargeResult(PaymentStatus.SUCCEEDED, provider_reference="x")
    with pytest.raises(ValueError):
        ChargeResult(PaymentStatus.FAILED)
    with pytest.raises(ValueError):
        ChargeResult(PaymentStatus.UNKNOWN, reason=PaymentCode.DECLINED)

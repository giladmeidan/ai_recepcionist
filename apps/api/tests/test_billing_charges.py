"""The charge rules that need no database (T457, ADR-041): the dunning dates, the lookup
delays, the hold, the decision for a statement, the tax document and the demo card.
Every time is passed in: no test reads a clock. The charge on a database is
`tests/integration/test_billing_charges.py`."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from aibos_api.modules.billing.accounts import Account
from aibos_api.modules.billing.charges import (
    LOOKUP_DELAYS,
    MAX_ATTEMPTS,
    MAX_FAILURES,
    UNRESOLVED_AFTER_LOOKUPS,
    Charge,
    DetailsMissing,
    PayState,
    StatementDue,
    assess,
    build_document,
    held_by_amounts,
    lookup_delay,
    retry_at_after,
)
from aibos_api.modules.billing.demo_payments import (
    CARD_OUTCOMES,
    DemoPayments,
    demo_card,
)
from aibos_api.modules.billing.money import Money, vat_on
from aibos_api.modules.billing.payment_port import (
    CardToken,
    ChargeResult,
    DocumentKind,
    DocumentLine,
    PaymentCode,
    PaymentError,
    PaymentStatus,
    TaxDocumentRequest,
)

pytestmark = pytest.mark.anyio

T0 = datetime(2027, 2, 10, 3, 0, tzinfo=UTC)
STATEMENT = uuid.uuid4()


def day(n: float) -> timedelta:
    return timedelta(days=n)


def charge(attempt: int, status: str, **kw: object) -> Charge:
    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "statement_id": STATEMENT,
        "attempt": attempt,
        "payment_method_id": None,
        "status": status,
        "reason": "declined" if status == "failed" else None,
        "provider_reference": "ref" if status == "succeeded" else None,
        "document_number": "doc" if status == "succeeded" else None,
        "retry_at": None,
        "lookups": 0,
        "next_lookup_at": None,
        "settled_at": T0,
        "created_at": T0,
    }
    values.update(kw)
    return Charge(**values)  # type: ignore[arg-type]


def decide(rows: list[Charge], now: datetime, *, held: bool = False, method=None):  # type: ignore[no-untyped-def]
    return assess(held_rule=held, charges=rows, active_method_id=method, now=now)


# --- dunning ---------------------------------------------------------------------


def test_the_retries_are_1_3_7_and_14_days_after_the_first_failure() -> None:
    first = T0
    due = [retry_at_after(1, first, first)]
    # each later failure happens when the previous retry fell due
    for n in (2, 3, 4):
        assert due[-1] is not None
        due.append(retry_at_after(n, first, due[-1]))
    assert due == [first + day(d) for d in (1, 3, 7, 14)]
    assert retry_at_after(5, first, first + day(14)) is None  # the fifth is the last
    assert MAX_FAILURES == 5


def test_a_late_tick_never_sets_the_next_try_less_than_a_day_away() -> None:
    late = T0 + day(20)  # the worker was down: the first failure is told at day 20
    assert retry_at_after(2, T0, late) == late + day(1)


def test_the_looks_fall_1_6_36_minutes_2h36_8h36_and_32h36_after_the_call() -> None:
    """The times the code really sets: the first look is `_LOOKUP_FIRST` after the
    call, and after look k the row waits the delay of look k + 1."""
    assert [lookup_delay(k) for k in range(1, 9)] == [
        *LOOKUP_DELAYS,
        day(1),
        day(1),
    ]
    at = timedelta(minutes=1)  # set when the row becomes `unknown`
    falls = [at]
    for looks in range(1, UNRESOLVED_AFTER_LOOKUPS):
        at += lookup_delay(looks + 1)  # what `_look` writes after look `looks`
        falls.append(at)
    assert falls == [
        timedelta(minutes=1),
        timedelta(minutes=6),
        timedelta(minutes=36),
        timedelta(hours=2, minutes=36),
        timedelta(hours=8, minutes=36),
        timedelta(hours=32, minutes=36),
    ]
    assert (
        falls[UNRESOLVED_AFTER_LOOKUPS - 2] < day(1) <= falls[-1]
    )  # none before a day


def test_the_row_bound_ends_the_attempts_even_for_a_new_card() -> None:
    """The tenth row (control rows and failures together) is the last the table allows:
    nothing more is attempted, whatever the card, whatever the retry date."""
    rows = [charge(n, "failed", reason="released") for n in range(1, 10)]
    rows.append(charge(MAX_ATTEMPTS, "failed", retry_at=T0 - day(1)))
    due = decide(rows, T0, method=uuid.uuid4())
    assert (due.state, due.action) == (PayState.EXHAUSTED, "none")


# --- the hold --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("over", "base", "held"),
    [(0, 5000, False), (5000, 5000, False), (5001, 5000, True), (1, 0, True)],
)
def test_the_hold_is_usage_charges_above_the_plans_own(
    over: int, base: int, held: bool
) -> None:
    assert held_by_amounts(over, base) is held


# --- the decision ----------------------------------------------------------------


def test_nothing_tried_yet_is_an_attempt_one_unless_held() -> None:
    assert decide([], T0).action == "attempt" and decide([], T0).attempt == 1
    held = decide([], T0, held=True)
    assert (held.state, held.action) == (PayState.HELD, "none")


def test_a_paid_statement_is_left_alone() -> None:
    paid = decide([charge(1, "failed"), charge(2, "succeeded")], T0)
    assert (paid.state, paid.action) == (PayState.PAID, "none")


def test_a_failed_statement_waits_for_its_retry_then_attempts_the_next_number() -> None:
    row = charge(1, "failed", retry_at=T0 + day(1))
    waiting = decide([row], T0 + day(0.5))
    assert (waiting.state, waiting.action, waiting.at) == (
        PayState.RETRYING,
        "wait",
        T0 + day(1),
    )
    due = decide([row], T0 + day(1))
    assert (due.action, due.attempt) == ("attempt", 2)


def test_five_payment_failures_are_the_end_and_nothing_is_tried_again() -> None:
    rows = [charge(n, "failed", retry_at=None if n == 5 else T0) for n in range(1, 6)]
    done = decide(rows, T0 + day(60))
    assert (done.state, done.action) == (PayState.EXHAUSTED, "none")


def test_a_new_card_is_tried_at_once_and_an_open_charge_is_never_retried() -> None:
    old, new = uuid.uuid4(), uuid.uuid4()
    row = charge(1, "failed", payment_method_id=old, retry_at=T0 + day(5))
    assert decide([row], T0, method=old).action == "wait"
    assert decide([row], T0, method=new).action == "attempt"
    # a charge still open blocks a new attempt, card or no card
    open_row = charge(2, "unknown", next_lookup_at=T0 + timedelta(minutes=1))
    soon = decide([row, open_row], T0, method=new)
    assert (soon.state, soon.action) == (PayState.CHECKING, "wait")
    assert (
        decide([row, open_row], T0 + timedelta(minutes=1), method=new).action
        == "lookup"
    )
    assert decide([charge(1, "pending")], T0).action == "mark"


def test_a_refusal_and_a_release_are_not_payment_failures() -> None:
    refused = decide([charge(1, "failed", reason="invalid_amount")], T0 + day(99))
    assert (refused.state, refused.action) == (PayState.REFUSED, "none")
    released = decide([charge(1, "failed", reason="released")], T0)
    assert (released.action, released.attempt) == ("attempt", 2)
    # four failures and a release in between still leave one try
    rows = [charge(n, "failed", retry_at=T0) for n in range(1, 5)]
    assert decide(rows, T0).action == "attempt"


# --- the document ----------------------------------------------------------------

ACCOUNT = Account("Dana Ltd", "123456789", "Haifa", "dana@example.com")


@pytest.mark.parametrize("vat_bp", [0, 1700, 1800])
@pytest.mark.parametrize(
    "amounts",
    [[10000], [9900, 5, -3], [3333, 3333, 3333], [1, 1, 1, 1, 1], [100000, -4999, 77]],
)
def test_the_document_gross_is_exactly_the_statements_gross(
    amounts: list[int], vat_bp: int
) -> None:
    net = sum(amounts)
    gross = net + vat_on(Money(net, "ILS"), vat_bp).minor
    statement = StatementDue(uuid.uuid4(), 0, "ILS", gross, vat_bp, False)
    lines = [(f"line {i}", a) for i, a in enumerate(amounts)] + [("zero", 0)]
    document = build_document(ACCOUNT, statement, lines)
    assert document.kind is DocumentKind.TAX_INVOICE_RECEIPT
    assert document.gross == Money(gross, "ILS")
    assert len(document.lines) == len(amounts)  # the zero line is left out


@pytest.mark.parametrize(
    "account",
    [
        Account(None, "123456789", None, "a@b.co"),
        Account("N", None, None, "a@b.co"),
        Account("N", "123456789", None, None),
        Account(),
    ],
)
def test_a_document_without_the_buyers_details_is_refused(account: Account) -> None:
    statement = StatementDue(uuid.uuid4(), 0, "ILS", 118, 1800, False)
    with pytest.raises(DetailsMissing):
        build_document(account, statement, [("x", 100)])


# --- the demo card ---------------------------------------------------------------


def request(gross: int = 118) -> tuple[Money, TaxDocumentRequest]:
    return Money(gross, "ILS"), TaxDocumentRequest(
        DocumentKind.TAX_INVOICE_RECEIPT,
        "N",
        "123456789",
        "a@b.co",
        (DocumentLine("x", 1, Money(100, "ILS")),),
        1800,
    )


async def test_the_demo_gateway_plays_the_outcome_its_card_names() -> None:
    port = DemoPayments()
    seen: dict[str, ChargeResult] = {}
    for outcome in CARD_OUTCOMES:
        info = await port.complete_card_setup(demo_card(outcome))
        amount, document = request()
        result = await port.charge(info.token, amount, f"k-{outcome}", document)
        seen[outcome] = result
    assert seen["approve"].status is PaymentStatus.SUCCEEDED
    assert seen["decline"].reason is PaymentCode.DECLINED
    assert seen["insufficient"].reason is PaymentCode.INSUFFICIENT_FUNDS
    assert seen["timeout-after"].status is PaymentStatus.UNKNOWN
    assert seen["timeout-before"].status is PaymentStatus.UNKNOWN
    assert seen["late"].status is PaymentStatus.UNKNOWN
    # the answers that were lost are found, or not, as their card says
    assert (await port.find_charge("k-timeout-after")) is not None
    assert (await port.find_charge("k-timeout-before")) is None
    assert (await port.find_charge("k-late")) is None
    assert (await port.find_charge("k-late")) is not None


async def test_the_demo_gateway_knows_no_other_card_and_a_refusal_scripts_nothing() -> (
    None
):
    port = DemoPayments()
    with pytest.raises(ValueError):
        demo_card("nope")
    amount, document = request()
    with pytest.raises(PaymentError):
        await port.charge(CardToken("demo-decline"), Money(1, "ILS"), "k1", document)
    info = await port.complete_card_setup(demo_card("approve"))
    # the refused request did not leave a decline waiting for this charge
    assert (await port.charge(info.token, amount, "k2", document)).status is (
        PaymentStatus.SUCCEEDED
    )

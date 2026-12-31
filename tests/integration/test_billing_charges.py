"""Charging the closed statements, dunning and the hold on a throwaway database (T457,
ADR-041). The collection runs as the job principal (`business_scope`), the payment
gateway is the fake, and the clock is passed in, so no test depends on the wall clock;
the lookup of the businesses due is the one thing that reads the database's own clock
and its due times are set relative to it, far from any edge. THROWAWAY ONLY. The grants
of the job role and the lookup's contract are the tenant-isolation suite's.
"""

import asyncio
import json
import logging
import os
import traceback
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import psycopg
import pytest
from aibos_api.core.credentials import (
    CredentialBinding,
    CredentialKeyring,
    CredentialsNotConfigured,
    CredentialUnreadable,
)
from aibos_api.core.db import create_session_factory
from aibos_api.core.jobs.port import JobId, execute_job
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.modules.billing import statements as statements_module
from aibos_api.modules.billing.adjustments import add_adjustment
from aibos_api.modules.billing.catalog import Catalog, load_catalog
from aibos_api.modules.billing.charges import (
    REFUSED_REASONS,
    CollectResult,
    collect,
    release_statement,
)
from aibos_api.modules.billing.fake_payments import FakePayments
from aibos_api.modules.billing.money import Money
from aibos_api.modules.billing.payment_methods import (
    CARD_PURPOSE,
    ActiveCard,
    CardSummary,
    open_token,
    read_active_card,
    read_card_summary,
    save_card,
)
from aibos_api.modules.billing.payment_port import (
    CardToken,
    ChargeResult,
    PaymentCode,
    PaymentError,
    TaxDocumentRequest,
)
from aibos_api.modules.billing.subscriptions import (
    Status,
    TransitionRefused,
    read_live,
    start_trial,
    transition,
)
from aibos_workers import worker
from aibos_workers.billing import BILLING_COLLECT, CollectPayload, configure_payments
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.test_billing_close import (
    AFTER_0,
    ANCHOR,
    PARTS,
    PLAN,
    TRIAL_END,
    WaitingQueue,
    api,
    api_engine,
    billing,
    built,
    close,
    engine,
    put_usage,
    started,
    throwaway,
)
from tests.integration.test_billing_subscription import Api, Billing
from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    worker_engine,
)
from tests.support.throwaway_db import JobPrincipal, login_connection

__all__ = ["api", "api_engine", "billing", "built", "engine", "throwaway"]

pytestmark = pytest.mark.anyio

T0 = AFTER_0
KEYRING = CredentialKeyring((("t1", os.urandom(32)),))
MINUTE = timedelta(minutes=1)


class Pay:
    """A business with a closed statement, details, a card and a fake gateway."""

    def __init__(self, b: Billing, port: FakePayments | None = None) -> None:
        self.b = b
        self.port = port or FakePayments()
        self.now = T0
        self.keyring = KEYRING

    async def clock(self, _session: Any) -> datetime:
        return self.now

    async def collect(
        self, at: datetime | None = None, port: Any = None, side: Any = None
    ) -> CollectResult:
        if at is not None:
            self.now = at
        return await collect(
            self.b.business,
            side=side or (lambda: self.b.scope(self.b.business)),
            port=port or self.port,
            keyring=self.keyring,
            clock=self.clock,
        )

    def details(self) -> None:
        self.b.target.sql(
            "insert into public.billing_accounts (business_id, legal_name, tax_number, "
            f"address, billing_email) values ('{self.b.business}', 'Dana Ltd', "
            "'123456789', 'Haifa', 'dana@example.com')"
        )

    async def card(self, port: FakePayments | None = None) -> CardSummary:
        gateway = port or self.port
        setup = await gateway.start_card_setup(self.b.business, "https://x.example/r")
        info = await gateway.complete_card_setup(setup.provider_reference)
        async with self.b.scope(self.b.business) as session:
            return await save_card(session, self.b.business, info, "fake", self.keyring)

    def rows(self) -> list[list[str]]:
        """attempt, status, reason, retry_at (UTC minutes) of every charge, in order."""
        return [
            r.split("|")
            for r in self.b.target.sql(
                "select attempt, status, coalesce(reason, ''), coalesce(to_char("
                "retry_at at time zone 'UTC', 'MM-DD HH24:MI'), ''), lookups "
                f"from public.billing_charges where business_id = '{self.b.business}' "
                "order by attempt"
            )
        ]

    def status(self) -> str:
        return self.b.status()[0]

    def events(self, prefix: str) -> list[dict[str, Any]]:
        return [p for a, p in self.b.audit() if a.startswith(prefix)]

    def next_lookup(self) -> str:
        """The `next_lookup_at` of the open charge, as `next_collect` is formatted."""
        (value,) = self.b.target.sql(
            "select coalesce(to_char(max(next_lookup_at) at time zone 'UTC', "
            "'YYYY-MM-DD HH24:MI'), 'null') from public.billing_charges "
            f"where business_id = '{self.b.business}'"
        )
        return value

    def next_lookup_at(self) -> datetime:
        (value,) = self.b.target.sql(
            "select to_char(max(next_lookup_at) at time zone 'UTC', "
            "'YYYY-MM-DD\"T\"HH24:MI:SS') from public.billing_charges "
            f"where business_id = '{self.b.business}'"
        )
        return datetime.fromisoformat(value).replace(tzinfo=T0.tzinfo)

    def next_collect(self) -> str:
        (value,) = self.b.target.sql(
            "select coalesce(to_char(next_collect_at at time zone 'UTC', "
            "'YYYY-MM-DD HH24:MI'), 'null') from public.billing_subscriptions "
            f"where business_id = '{self.b.business}'"
        )
        return value


async def ready(
    b: Billing, port: FakePayments | None = None, *, card: bool = True
) -> Pay:
    """A closed period 0 with an amount, the buyer's details and (by default) a card."""
    await started(b)
    await close(b, AFTER_0)
    pay = Pay(b, port)
    pay.details()
    if card:
        await pay.card()
    return pay


# --- the close's part ------------------------------------------------------------


async def test_the_end_of_period_zero_ends_the_trial_and_makes_the_business_due(
    billing: Billing,
) -> None:
    await started(billing)
    assert billing.status() == ["trialing"]
    await close(billing, AFTER_0)
    assert billing.status() == ["active"]
    moved = [p for a, p in billing.audit() if a == "billing_subscription.moved"]
    assert moved == [{"from": "trialing", "to": "active", "reason": "trial_ended"}]
    pay = Pay(billing)
    assert pay.next_collect() == "2027-02-10 03:00"  # the close's own instant


# --- the charge ------------------------------------------------------------------


async def test_a_statement_is_charged_once_with_the_row_committed_before_the_call(
    billing: Billing, throwaway: Target
) -> None:
    seen: list[Any] = []

    async def before(operation: str) -> None:
        if operation != "charge":
            return
        # The row is on the shared database (committed), `pending`, and no row lock of
        # the collection is held: a second connection takes both at once (nowait).
        seen.append(
            throwaway.sql(
                "select status || ':' || idempotency_key from public.billing_charges "
                f"where business_id = '{billing.business}'"
            )
        )
        seen.append(
            throwaway.sqlstates(
                {
                    "charges": "select 1 from public.billing_charges for update nowait",
                    "subscription": "select 1 from public.billing_subscriptions "
                    "for update nowait",
                }
            )
        )

    pay = await ready(billing, FakePayments(before_call=before))
    (statement,) = throwaway.sql(
        "select id || '|' || gross_minor from public.billing_statements "
        f"where business_id = '{billing.business}'"
    )
    statement_id, gross = statement.split("|")
    result = await pay.collect()
    assert (result.attempted, result.paid) == (1, 1)
    assert seen == [
        [f"pending:{statement_id}:1"],
        {"charges": None, "subscription": None},
    ]
    assert pay.rows() == [["1", "succeeded", "", "", "0"]]
    assert list(pay.port.charges) == [f"{statement_id}:1"]
    assert pay.port.charges[f"{statement_id}:1"].amount == Money(int(gross), "ILS")
    (paid,) = throwaway.sql(
        "select provider_reference || '|' || document_number || '|' || amount_minor "
        f"from public.billing_charges where business_id = '{billing.business}'"
    )
    assert paid.startswith("fake-charge-") and paid.endswith(f"|{gross}")
    assert [p["attempt"] for p in pay.events("billing_charge.succeeded")] == [1]
    assert pay.status() == "active" and pay.next_collect() == "null"
    # a second collection, and a duplicate one at once, charge nothing more
    again = await asyncio.gather(pay.collect(), pay.collect())
    assert all(r.attempted == 0 for r in again)
    assert pay.port.calls.count("charge") == 1 and len(pay.rows()) == 1


async def test_two_collections_at_once_make_one_attempt_and_one_charge(
    billing: Billing,
) -> None:
    pay = await ready(billing)
    results = await asyncio.gather(pay.collect(), pay.collect(), pay.collect())
    assert sum(r.attempted for r in results) == 1
    assert pay.port.calls.count("charge") == 1
    assert pay.rows() == [["1", "succeeded", "", "", "0"]]


async def test_a_card_that_declines_is_retried_on_the_schedule_and_then_suspended(
    billing: Billing,
) -> None:
    pay = await ready(billing)
    pay.port.decline(times=5)
    await pay.collect(T0)
    assert pay.rows() == [["1", "failed", "declined", "02-11 03:00", "0"]]
    assert pay.status() == "past_due"
    assert pay.next_collect() == "2027-02-11 03:00"
    # nothing before the retry is due: no call
    await pay.collect(T0 + timedelta(hours=12))
    assert pay.port.calls.count("charge") == 1
    for days, attempt, next_try in (
        (1, 2, "02-13 03:00"),
        (3, 3, "02-17 03:00"),
        (7, 4, "02-24 03:00"),
    ):
        await pay.collect(T0 + timedelta(days=days))
        assert pay.rows()[-1][:4] == [str(attempt), "failed", "declined", next_try]
        assert pay.status() == "past_due"
    await pay.collect(T0 + timedelta(days=14))
    assert pay.rows()[-1][:4] == ["5", "failed", "declined", ""]
    assert pay.status() == "suspended"
    assert pay.next_collect() == "null"
    # the retries are used up: nothing is tried again, and it is never canceled
    await pay.collect(T0 + timedelta(days=60))
    assert pay.port.calls.count("charge") == 5
    moves = [
        (p["from"], p["to"], p["reason"])
        for p in pay.events("billing_subscription.moved")
    ][1:]
    assert moves == [
        ("active", "past_due", "payment_failed"),
        ("past_due", "suspended", "dunning_exhausted"),
    ]
    assert [p["failure"] for p in pay.events("billing_charge.failed")] == [
        1,
        2,
        3,
        4,
        5,
    ]
    # a new card is tried at once, pays, and the business is active again
    await pay.card()
    await pay.collect(T0 + timedelta(days=61))
    assert pay.rows()[-1][:3] == ["6", "succeeded", ""] and pay.status() == "active"
    assert pay.events("billing_charge.succeeded")[-1]["attempt"] == 6
    assert [p["reason"] for p in pay.events("billing_subscription.moved")][-1] == (
        "payment_succeeded"
    )


async def test_a_replaced_card_is_tried_at_once_and_a_paid_retry_ends_past_due(
    billing: Billing,
) -> None:
    pay = await ready(billing)
    pay.port.decline(PaymentCode.INSUFFICIENT_FUNDS)
    await pay.collect(T0)
    assert pay.status() == "past_due"
    await pay.card()  # the old one is replaced, never revived
    assert pay.b.target.sql(
        "select status from public.billing_payment_methods "
        f"where business_id = '{billing.business}' order by created_at"
    ) == ["replaced", "active"]
    await pay.collect(T0 + MINUTE)
    assert [r[:3] for r in pay.rows()] == [
        ["1", "failed", "insufficient_funds"],
        ["2", "succeeded", ""],
    ]
    assert pay.status() == "active"


async def test_no_card_details_or_readable_card_is_a_failed_attempt_with_no_call(
    billing: Billing,
) -> None:
    pay = await ready(billing, card=False)
    await pay.collect(T0)
    assert pay.rows()[-1][:3] == ["1", "failed", "no_payment_method"]
    # the card arrives without the buyer's details
    pay.b.target.sql(
        f"delete from public.billing_accounts where business_id = '{billing.business}'"
    )
    await pay.card()
    await pay.collect(T0 + MINUTE)
    assert pay.rows()[-1][:3] == ["2", "failed", "billing_details_missing"]
    pay.details()
    await pay.card()
    pay.keyring = CredentialKeyring((("t2", os.urandom(32)),))  # cannot open the token
    await pay.collect(T0 + 2 * MINUTE)
    assert pay.rows()[-1][:3] == ["3", "failed", "payment_method_unreadable"]
    assert pay.port.calls.count("charge") == 0
    assert pay.status() == "past_due"  # each counted against the customer
    # the right key and a card that opens pays
    pay.keyring = KEYRING
    await pay.card()
    await pay.collect(T0 + 3 * MINUTE)
    assert pay.rows()[-1][:3] == ["4", "succeeded", ""]


# --- results that are not an answer ----------------------------------------------


async def test_a_lost_answer_is_looked_up_under_the_same_key_and_never_charged_twice(
    billing: Billing,
) -> None:
    pay = await ready(billing)
    pay.port.timeout_after_charge()
    result = await pay.collect(T0)
    assert result.unknown == 1 and pay.rows() == [["1", "unknown", "", "", "0"]]
    assert pay.status() == "active"  # not a failure
    await pay.collect(T0 + timedelta(seconds=30))  # not due: no lookup
    assert "find_charge" not in pay.port.calls
    await pay.collect(T0 + MINUTE)
    assert pay.rows() == [["1", "succeeded", "", "", "0"]]
    assert pay.port.calls == [
        "start_card_setup",
        "complete_card_setup",
        "charge",
        "find_charge",
    ]


async def test_nothing_found_is_looked_up_again_and_flagged_after_a_day_never_recharged(
    billing: Billing,
) -> None:
    pay = await ready(billing)
    pay.port.timeout_before_charge()
    await pay.collect(T0)
    assert pay.next_lookup() == pay.next_collect() == "2027-02-10 03:01"
    fell: list[timedelta] = []
    for _ in range(5):  # each time, at the row's OWN next_lookup_at
        at = pay.next_lookup_at()
        await pay.collect(at)
        fell.append(at - T0)
        assert pay.events("billing_charge.unresolved") == []
        assert pay.next_collect() == pay.next_lookup()  # the tick will come back
    assert fell == [
        timedelta(minutes=1),
        timedelta(minutes=6),
        timedelta(minutes=36),
        timedelta(hours=2, minutes=36),
        timedelta(hours=8, minutes=36),
    ]
    assert pay.rows()[0][1] == "unknown" and pay.rows()[0][4] == "5"
    sixth = pay.next_lookup_at()
    assert sixth - T0 == timedelta(hours=32, minutes=36)  # the first past a day
    await pay.collect(sixth)
    (flag,) = pay.events("billing_charge.unresolved")
    assert flag["lookups"] == 6
    assert pay.next_lookup_at() == sixth + timedelta(days=1)
    await pay.collect(pay.next_lookup_at())  # daily, flagged once
    assert len(pay.events("billing_charge.unresolved")) == 1
    assert pay.port.calls.count("charge") == 1  # one charge call, ever
    assert pay.port.calls.count("find_charge") == 7
    assert len(pay.rows()) == 1


async def test_a_charge_that_lands_late_and_a_lookup_that_cannot_tell_settle_when_found(
    billing: Billing,
) -> None:
    pay = await ready(billing)
    pay.port.timeout_late_landing(lookups=1)
    pay.port.fail_lookup()
    await pay.collect(T0)
    await pay.collect(T0 + MINUTE)  # cannot tell
    await pay.collect(T0 + 6 * MINUTE)  # nothing yet
    assert pay.rows()[0][1] == "unknown" and pay.rows()[0][4] == "2"
    await pay.collect(T0 + 36 * MINUTE)  # found
    assert pay.rows() == [["1", "succeeded", "", "", "2"]]
    assert pay.port.calls.count("charge") == 1


class Broken:
    """A gateway wrapper: `charge` goes wrong after (or instead of) the real one."""

    def __init__(
        self,
        port: FakePayments,
        how: str,
        code: PaymentCode = PaymentCode.INVALID_AMOUNT,
    ) -> None:
        self.port, self.how, self.code = port, how, code

    def __getattr__(self, name: str) -> Any:
        return getattr(self.port, name)

    async def charge(
        self,
        token: CardToken,
        amount: Money,
        idempotency_key: str,
        document: TaxDocumentRequest,
    ) -> ChargeResult:
        if self.how == "refuse":
            raise PaymentError(self.code)
        result = await self.port.charge(token, amount, idempotency_key, document)
        if self.how == "boom":
            raise RuntimeError("the connection dropped")
        if self.how == "crash":
            raise asyncio.CancelledError  # the worker died after the provider took it
        return result


@pytest.mark.parametrize("how", ["boom", "conflict", "lost"])
async def test_an_exception_from_the_gateway_is_an_unknown_result_never_a_failure(
    billing: Billing, how: str
) -> None:
    """Three ways the answer does not arrive. `conflict` is the provider's own: it
    already holds the key for another token and amount, so the real fake refuses the
    charge with `IdempotencyConflict`; the lookup under the same key finds it."""
    pay = await ready(billing)
    port: Any = pay.port
    if how == "boom":
        port = Broken(pay.port, "boom")
    elif how == "lost":
        pay.port.timeout_after_charge()
    else:
        (statement,) = billing.target.sql(
            "select id from public.billing_statements "
            f"where business_id = '{billing.business}'"
        )
        pay.port.hold_charge(
            f"{statement}:1",
            CardToken("another-token"),
            Money(1, "ILS"),
            ChargeResult.succeeded("held-ref", "held-doc", None),
        )
    await pay.collect(T0, port=port)
    assert pay.rows() == [["1", "unknown", "", "", "0"]]
    assert pay.status() == "active" and pay.events("billing_charge.failed") == []
    assert pay.next_lookup() == pay.next_collect() == "2027-02-10 03:01"
    await pay.collect(T0 + MINUTE, port=port)
    assert pay.rows() == [["1", "succeeded", "", "", "0"]]  # one row, no second attempt
    assert pay.status() == "active" and pay.next_collect() == "null"
    assert pay.port.calls.count("charge") == 1
    assert len(pay.port.charges) == 1


async def test_a_row_left_pending_by_a_crash_is_found_by_its_lookup(
    billing: Billing,
) -> None:
    pay = await ready(billing)
    with pytest.raises(asyncio.CancelledError):
        await pay.collect(T0, port=Broken(pay.port, "crash"))
    assert pay.rows() == [["1", "pending", "", "", "0"]]
    await pay.collect(T0 + 10 * MINUTE)  # a pending row is first given a lookup date
    assert pay.rows()[0][1] == "pending"
    assert pay.next_lookup() == pay.next_collect() == "2027-02-10 03:11"
    await pay.collect(T0 + 12 * MINUTE)
    assert pay.rows() == [["1", "succeeded", "", "", "0"]]
    assert pay.next_collect() == "null"
    assert pay.port.calls.count("charge") == 1 and len(pay.rows()) == 1


@pytest.mark.parametrize("code", sorted(REFUSED_REASONS))
async def test_a_request_the_gateway_refuses_is_for_a_person_not_a_retry(
    billing: Billing, code: str
) -> None:
    pay = await ready(billing)
    refusing = Broken(pay.port, "refuse", PaymentCode(code))
    await pay.collect(T0, port=refusing)
    assert pay.rows() == [["1", "failed", code, "", "0"]]
    assert pay.status() == "active"  # not the customer's failure
    assert len(pay.events("billing_charge.refused")) == 1
    await pay.collect(T0 + timedelta(days=30), port=refusing)
    assert len(pay.rows()) == 1 and pay.next_collect() == "null"


@pytest.mark.parametrize("code", [PaymentCode.EXPIRED_CARD, PaymentCode.INVALID_TOKEN])
async def test_every_decline_the_provider_gives_is_a_payment_failure_with_a_retry(
    billing: Billing, code: PaymentCode
) -> None:
    pay = await ready(billing)
    pay.port.decline(code)
    await pay.collect(T0)
    assert pay.rows() == [["1", "failed", code.value, "02-11 03:00", "0"]]
    assert pay.status() == "past_due"
    await pay.collect(T0 + timedelta(days=1))
    assert pay.rows()[-1][:3] == ["2", "succeeded", ""] and pay.status() == "active"


# --- the hold --------------------------------------------------------------------


async def test_an_unusual_bill_is_held_until_released_and_then_charged(
    billing: Billing,
) -> None:
    await started(billing)
    # far more messages than the plan includes: the overage is above the plan's own
    put_usage(billing, PARTS, 100_000, TRIAL_END + timedelta(days=1), "big")
    await close(billing, AFTER_0)
    pay = Pay(billing)
    (held,) = pay.events("billing_statement.held")
    assert held["overage_minor"] > held["base_minor"] > 0
    assert pay.next_collect() == "null"  # the close makes it due only if not held
    pay.details()
    await pay.card()  # a new card makes the business due; it finds nothing to charge
    result = await pay.collect(T0 + MINUTE)
    assert result.attempted == 0 and pay.port.calls.count("charge") == 0
    assert pay.rows() == [] and pay.status() == "active"
    (statement,) = billing.target.sql(
        f"select id from public.billing_statements "
        f"where business_id = '{billing.business}'"
    )
    async with billing.scope(billing.business) as session:
        assert await release_statement(session, billing.business, UUID(statement))
        assert not await release_statement(session, billing.business, UUID(statement))
    assert len(pay.events("billing_statement.released")) == 1
    await pay.collect(T0 + 2 * MINUTE)
    assert [r[:3] for r in pay.rows()] == [
        ["1", "failed", "released"],
        ["2", "succeeded", ""],
    ]
    assert pay.status() == "active"  # a release is not a payment failure


# --- the card --------------------------------------------------------------------


async def test_the_card_is_sealed_bound_to_its_business_and_never_shown(
    billing: Billing, throwaway: Target
) -> None:
    pay = await ready(billing)
    token = next(iter(pay.port._tokens))
    (row,) = throwaway.sql(
        "select encode(ciphertext, 'hex') || encode(nonce, 'hex') || key_id "
        f"from public.billing_payment_methods where business_id = '{billing.business}'"
    )
    assert token not in row and token.encode().hex() not in row
    async with billing.scope(billing.business) as session:
        card = await read_active_card(session, billing.business)
        summary = await read_card_summary(session, billing.business)
    assert isinstance(card, ActiveCard) and summary is not None
    assert open_token(KEYRING, billing.business, card).reveal() == token
    assert token not in repr(card) and token not in repr(summary)
    # a row copied to another business or method does not open
    other = CredentialBinding(billing.business, summary.id, CARD_PURPOSE)
    assert KEYRING.open(other, card.sealed).get_secret_value() == token
    with pytest.raises(CredentialUnreadable):
        KEYRING.open(
            CredentialBinding(billing.users[1].id, summary.id, CARD_PURPOSE),
            card.sealed,
        )
    assert (summary.last_four, summary.provider) == ("4242", "fake")


# --- the lookup, the tick and the production path --------------------------------


def lookup(target: Target, limit: int = 1000) -> list[str]:
    return target.sql(f"select business_id from private.billing_collect_due({limit})")


async def test_the_lookup_gives_the_businesses_due_and_never_a_canceled_one(
    billing: Billing, throwaway: Target
) -> None:
    await ready(billing)
    where = f"where business_id = '{billing.business}'"
    for value, expected_in in (
        ("now() - interval '1 minute'", True),
        ("now() + interval '30 days'", False),
        ("null", False),
    ):
        throwaway.sql(
            f"update public.billing_subscriptions set next_collect_at = {value} {where}"
        )
        assert (str(billing.business) in lookup(throwaway)) is expected_in
    throwaway.sql(
        "update public.billing_subscriptions "
        "set next_collect_at = now() - interval '1 minute' "
        f"{where}"
    )
    for bad in ("0", "-1", "1001", "null"):
        assert throwaway.sqlstates(
            {"bad": f"select * from private.billing_collect_due({bad})"}
        ) == {"bad": "22023"}
    throwaway.sql(
        "update public.billing_subscriptions "
        "set status = 'canceled', canceled_at = now() "
        f"{where}"
    )
    assert str(billing.business) not in lookup(throwaway)


async def test_the_lookup_gives_the_oldest_due_first_and_at_most_max(
    billing: Billing, auth_users: AuthUsers, throwaway: Target
) -> None:
    """Three businesses: A due longest ago, B due since, C not due."""
    second, third = (
        seed(throwaway, Seed(auth_users[0].id, name)) for name in ("B", "C")
    )
    await started(billing)
    for other in (second[0], third[0]):
        async with billing.scope(other) as session:
            await start_trial(session, other, [PLAN], ANCHOR)
    for business, due in (
        (billing.business, "now() - interval '200 years'"),
        (second[0], "now() - interval '190 years'"),
        (third[0], "now() + interval '1 day'"),
    ):
        throwaway.sql(
            f"update public.billing_subscriptions set next_collect_at = {due} "
            f"where business_id = '{business}'"
        )
    mine = {str(billing.business), str(second[0]), str(third[0])}
    assert lookup(throwaway, 1) == [str(billing.business)]
    assert lookup(throwaway, 2)[:2] == [str(billing.business), str(second[0])]
    assert [b for b in lookup(throwaway) if b in mine] == [
        str(billing.business),
        str(second[0]),
    ]


async def test_the_lookup_is_not_fooled_by_a_type_or_table_planted_in_pg_temp(
    billing: Billing, throwaway: Target, built: tuple[str, JobPrincipal]
) -> None:
    await ready(billing)
    throwaway.sql(
        "update public.billing_subscriptions "
        "set next_collect_at = now() - interval '1 minute' "
        f"where business_id = '{billing.business}'"
    )
    engine = worker_engine(throwaway.settings, built[0], built[1])  # T043
    try:
        async with AsyncSession(engine) as session:
            await session.execute(text("create type pg_temp.int4 as enum ('x')"))
            await session.execute(text("create type pg_temp.uuid as enum ('x')"))
            await session.execute(
                text("create temp table billing_subscriptions (status int)")
            )
            rows = await session.execute(
                text("select business_id from private.billing_collect_due(1000)")
            )
            assert billing.business in [row[0] for row in rows]
    finally:
        await engine.dispose()


async def test_only_the_worker_login_may_execute_the_collection_lookup(
    billing: Billing, built: tuple[str, JobPrincipal]
) -> None:
    database, principal = built

    def can_execute(role: str) -> bool:
        with login_connection(database, principal) as connection:
            try:
                connection.execute(f"set local role {role}")
                connection.execute("select * from private.billing_collect_due(1)")
                return True
            except psycopg.errors.InsufficientPrivilege:
                return False
            finally:
                connection.rollback()

    assert can_execute(principal.login)
    assert not can_execute("authenticated")
    assert not can_execute(principal.role)  # the job principal sees no other business


async def test_a_tick_queues_one_collection_per_due_business_and_none_while_it_waits(
    billing: Billing, engine: AsyncEngine, throwaway: Target
) -> None:
    await ready(billing)
    throwaway.sql(
        "update public.billing_subscriptions "
        "set next_collect_at = now() - interval '1 minute' "
        f"where business_id = '{billing.business}'"
    )
    queue = WaitingQueue()
    factory = create_session_factory(engine)
    first = await worker.collect_tick(factory, queue, billing.scope)  # type: ignore[arg-type]
    again = await worker.collect_tick(factory, queue, billing.scope)  # type: ignore[arg-type]
    assert first.queued >= 1 and first.failed == 0 and again.queued == 0
    assert queue.queued.count(billing.business) == 1


async def test_the_tick_queues_a_real_job_the_worker_runs_and_the_statement_is_paid(
    billing: Billing, engine: AsyncEngine, throwaway: Target
) -> None:
    """The production path, each step real but the gateway: the lookup, `enqueue_once`
    on the real queue (its lock, the job role's right to enqueue), the stored job run
    through `execute_job` with the worker's own binding, `collect` at the database's
    clock in the job's
    side transactions, the fake gateway, the rows."""
    pay = await ready(billing)
    throwaway.sql(
        "update public.billing_subscriptions "
        "set next_collect_at = now() - interval '1 minute' "
        f"where business_id = '{billing.business}'"
    )
    configure_payments(pay.port, KEYRING)
    queue = ProcrastinateJobQueue(throwaway.settings, [BILLING_COLLECT])
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    factory = create_session_factory(engine)
    try:
        first = await worker.collect_tick(factory, queue, billing.scope)
        again = await worker.collect_tick(factory, queue, billing.scope)
        assert first.queued >= 1 and first.failed == 0 and again.queued == 0
        (row,) = throwaway.sql(
            "select id || '|' || args::text from procrastinate.procrastinate_jobs "
            f"where task_name = 'billing.collect' and args ->> 'business_id' = "
            f"'{billing.business}'"
        )
        job_id, args = row.split("|", 1)
        (binding,) = [b for b in worker.HANDLERS if b.definition == BILLING_COLLECT]
        await execute_job(
            binding,
            billing.scope,
            json.loads(args),
            job_id=JobId(int(job_id)),
            attempt=1,
        )
    finally:
        configure_payments(None, KEYRING)
        await queue.close()
        throwaway.sql("delete from procrastinate.procrastinate_jobs")
    assert pay.rows() == [["1", "succeeded", "", "", "0"]]
    assert pay.port.calls.count("charge") == 1
    assert str(billing.business) not in lookup(throwaway)


# --- the routes ------------------------------------------------------------------


async def test_the_statements_say_where_each_payment_stands_and_the_card_has_no_token(
    billing: Billing, api: Api
) -> None:
    assert (await api.get("/card")).json() == {"card": None, "adding": "unavailable"}
    pay = await ready(billing, card=False)
    first = (await api.get("/statements")).json()["statements"][0]["payment"]
    assert first["state"] == "waiting" and first["attempts"] == 0
    pay.port.decline()
    await pay.card()
    await pay.collect(T0)
    card = (await api.get("/card")).json()["card"]
    assert set(card) == {
        "provider",
        "last_four",
        "expiry_month",
        "expiry_year",
        "added_at",
    }
    assert card["last_four"] == "4242"
    payment = (await api.get("/statements")).json()["statements"][0]["payment"]
    assert payment["state"] == "retrying" and payment["reason"] == "declined"
    assert payment["attempts"] == 1 and payment["next_try_at"].startswith(
        "2027-02-11T03:00"
    )
    await pay.collect(T0 + timedelta(days=1))
    payment = (await api.get("/statements")).json()["statements"][0]["payment"]
    assert payment["state"] == "paid" and payment["document_number"].startswith(
        "fake-doc-"
    )
    assert (
        payment["paid_at"].startswith("2027-02-11T03:00") and payment["reason"] is None
    )


@pytest.mark.parametrize("role", ["operator", "viewer", None])
async def test_the_card_and_the_payment_are_for_the_owner_and_administrator_only(
    billing: Billing, throwaway: Target, role: str | None
) -> None:
    member = billing.users[1]
    if role is not None:
        throwaway.sql(
            "insert into public.business_members (business_id, user_id, role) values "
            f"('{billing.business}', '{member.id}', '{role}')"
        )
    await ready(billing)
    other = Api(billing, throwaway, member)
    try:
        want = 404 if role is None else 403  # a stranger is told nothing exists
        assert (await other.get("/card")).status_code == want
        assert (await other.get("/statements")).status_code == want
    finally:
        await other.client.aclose()


async def test_two_trials_started_at_once_leave_one_live_subscription(
    billing: Billing,
) -> None:
    from aibos_api.modules.billing.subscriptions import SubscriptionExists

    async def start() -> str:
        try:
            await billing.start()
            return "started"
        except SubscriptionExists:
            return "exists"

    assert sorted(await asyncio.gather(start(), start())) == ["exists", "started"]
    assert billing.status() == ["trialing"]


# --- what makes a business due, and the key ---------------------------------------


def due_now(pay: Pay) -> bool:
    (value,) = pay.b.target.sql(
        "select coalesce(next_collect_at <= now(), false) "
        f"from public.billing_subscriptions where business_id = '{pay.b.business}'"
    )
    return value == "t"


async def test_a_new_card_makes_a_waiting_and_a_suspended_business_due_and_it_pays(
    billing: Billing, throwaway: Target
) -> None:
    pay = await ready(billing, card=False)
    await pay.collect(T0)  # no card: a failed attempt, the next try a day away
    assert pay.next_collect() == "2027-02-11 03:00" and not due_now(pay)
    await pay.card()
    assert due_now(pay) and str(billing.business) in lookup(throwaway)
    await pay.collect(T0 + MINUTE)
    assert pay.rows()[-1][:3] == ["2", "succeeded", ""] and pay.status() == "active"


async def test_a_new_card_after_the_fifth_failure_makes_a_suspended_business_due(
    billing: Billing, throwaway: Target
) -> None:
    pay = await ready(billing)
    pay.port.decline(times=5)
    for days in (0, 1, 3, 7, 14):
        await pay.collect(T0 + timedelta(days=days))
    assert pay.status() == "suspended" and pay.next_collect() == "null"
    assert not due_now(pay) and str(billing.business) not in lookup(throwaway)
    await pay.card()
    assert due_now(pay) and str(billing.business) in lookup(throwaway)
    await pay.collect(T0 + timedelta(days=15))
    assert pay.rows()[-1][:3] == ["6", "succeeded", ""] and pay.status() == "active"


async def test_releasing_a_held_bill_makes_the_business_due_and_it_is_collected(
    billing: Billing, throwaway: Target
) -> None:
    await started(billing)
    put_usage(billing, PARTS, 100_000, TRIAL_END + timedelta(days=1), "big")
    await close(billing, AFTER_0)
    pay = Pay(billing)
    pay.details()
    await pay.card()
    await pay.collect(T0 + MINUTE)  # held: nothing to charge, nothing due
    assert pay.next_collect() == "null" and not due_now(pay)
    (statement,) = throwaway.sql(
        "select id from public.billing_statements "
        f"where business_id = '{billing.business}'"
    )
    async with billing.scope(billing.business) as session:
        assert await release_statement(session, billing.business, UUID(statement))
    assert due_now(pay) and str(billing.business) in lookup(throwaway)
    await pay.collect(T0 + 2 * MINUTE)
    assert pay.rows()[-1][:3] == ["2", "succeeded", ""]


async def test_with_no_key_an_attempt_waits_an_hour_but_a_lookup_still_runs(
    billing: Billing,
) -> None:
    pay = await ready(billing)
    pay.keyring = CredentialKeyring(())
    skipped = await pay.collect(T0)
    assert (skipped.skipped, skipped.attempted) == ("no_key", 0)
    assert pay.rows() == [] and pay.port.calls.count("charge") == 0
    assert pay.next_collect() == "2027-02-10 04:00"  # an hour, only because it is owed
    # a charge that is already out is looked up without a key, and then nothing is owed
    pay.keyring = KEYRING
    pay.port.timeout_after_charge()
    await pay.collect(T0 + 2 * MINUTE)
    assert pay.rows()[0][1] == "unknown"
    pay.keyring = CredentialKeyring(())
    found = await pay.collect(T0 + 3 * MINUTE)
    assert found.skipped is None and found.paid == 1
    assert pay.rows() == [["1", "succeeded", "", "", "0"]]
    assert pay.next_collect() == "null"  # not an hourly wake-up forever


async def test_no_key_means_the_card_is_not_saved_and_nothing_is_written(
    billing: Billing,
) -> None:
    pay = await ready(billing, card=False)
    setup = await pay.port.start_card_setup(billing.business, "https://x.example/r")
    info = await pay.port.complete_card_setup(setup.provider_reference)
    before = pay.next_collect()
    with pytest.raises(CredentialsNotConfigured):
        async with billing.scope(billing.business) as session:
            await save_card(
                session, billing.business, info, "fake", CredentialKeyring(())
            )
    assert billing.target.sql(
        "select count(*) from public.billing_payment_methods"
    ) == ["0"]
    assert pay.events("billing_payment_method") == [] and pay.next_collect() == before


# --- the token is nowhere it should not be ----------------------------------------


async def test_the_card_token_reaches_no_audit_log_route_job_or_error(
    billing: Billing, api: Api, throwaway: Target, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    pay = await ready(billing)
    token = next(iter(pay.port._tokens))
    pay.keyring = CredentialKeyring((("t2", os.urandom(32)),))  # cannot open it
    await pay.collect(T0)  # the unreadable-token path
    pay.keyring = KEYRING
    await pay.collect(T0 + timedelta(days=1), port=Broken(pay.port, "boom"))
    await pay.collect(T0 + timedelta(days=1, minutes=1))  # the lookup finds it
    assert pay.rows()[-1][1] == "succeeded"
    # every log record of those collections, fields included
    logged = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert token not in logged
    # the audit trail, the money rows, the routes
    assert token not in json.dumps([p for _a, p in billing.audit()])
    assert pay.events("billing_payment_method.saved")
    for table in ("billing_charges", "billing_statements", "billing_subscriptions"):
        assert token not in " ".join(
            throwaway.sql(f"select row_to_json(t)::text from public.{table} t")
        )
    for path in ("/statements", "/card"):
        assert token not in (await api.get(path)).text
    # the job's payload has no field to carry it, and the token and the error that
    # opening it raises do not show it
    assert CollectPayload.model_fields == {}
    assert token not in repr(CardToken(token)) + str(CardToken(token))
    async with billing.scope(billing.business) as session:
        card = await read_active_card(session, billing.business)
    assert card is not None
    with pytest.raises(CredentialUnreadable) as raised:
        open_token(CredentialKeyring((("t2", os.urandom(32)),)), billing.business, card)
    assert token not in repr(raised.value) + str(raised.value)
    assert token not in "".join(traceback.format_exception(raised.value))


async def test_a_card_row_with_another_method_id_does_not_open_and_is_a_failed_attempt(
    billing: Billing, throwaway: Target
) -> None:
    pay = await ready(billing)
    # the same sealed bytes under another method id: the binding no longer matches
    throwaway.sql(
        "update public.billing_payment_methods set id = gen_random_uuid() "
        f"where business_id = '{billing.business}'"
    )
    await pay.collect(T0)
    assert pay.rows()[-1][:3] == ["1", "failed", "payment_method_unreadable"]
    assert pay.port.calls.count("charge") == 0


# --- amounts: nothing to charge, and the hold at its edge ---------------------------


async def test_a_statement_of_nothing_is_never_charged(billing: Billing) -> None:
    await started(billing)
    async with billing.scope(billing.business) as session:
        await add_adjustment(
            session, billing.business, reason="free month", percent_bp=10000
        )
    await close(billing, AFTER_0)
    assert billing.target.sql(
        f"select gross_minor from public.billing_statements "
        f"where business_id = '{billing.business}'"
    ) == ["0"]
    pay = Pay(billing)
    pay.details()
    await pay.card()
    result = await pay.collect(T0 + MINUTE)
    assert result.attempted == 0 and pay.rows() == []
    assert pay.port.calls.count("charge") == 0
    assert pay.status() == "active" and pay.next_collect() == "null"


def priced(price_minor: int) -> Catalog:
    """The catalog with a trial threshold and one block of messages at `price_minor`."""
    data = load_catalog().model_dump(mode="json")
    for price in data["prices"]:
        if price["id"] == PLAN:
            for allowance in price["allowances"]:
                if allowance["metric"] == PARTS:
                    allowance["trial_included"] = 1000
                    allowance["overage"]["price_minor"] = price_minor
    return Catalog.model_validate(data)


@pytest.mark.parametrize(
    ("block_price", "credit", "held"),
    [
        (10912, 0, False),  # the use above the trial's threshold, a minor unit below
        (10913, 0, False),  # exactly the prorated plan: not above it
        (10914, 0, True),  # a minor unit above
        (10912, 500, False),  # a credit is not a usage charge: it changes nothing
        (10914, 500, True),
    ],
)
async def test_the_hold_through_the_whole_path_at_below_and_above_the_plans_own_charge(
    billing: Billing,
    monkeypatch: pytest.MonkeyPatch,
    block_price: int,
    credit: int,
    held: bool,
) -> None:
    """The prorated plan of period 0 is 10 913; the trial's use is one block above its
    threshold (a `trial_overage` line alone, which the hold counts in period 0)."""
    await started(billing)
    catalog = priced(block_price)
    monkeypatch.setattr(statements_module, "load_catalog", lambda: catalog)
    put_usage(billing, PARTS, 1001, TRIAL_END - timedelta(hours=2), "trial")
    if credit:
        async with billing.scope(billing.business) as session:
            await add_adjustment(
                session,
                billing.business,
                reason="sorry",
                credit_minor=credit,
                currency="ILS",
            )
    await close(billing, AFTER_0)
    pay = Pay(billing)
    pay.details()
    await pay.card()
    result = await pay.collect(T0 + MINUTE)
    assert len(pay.events("billing_statement.held")) == int(held)
    if held:
        assert result.attempted == 0 and pay.rows() == []
    else:
        assert pay.rows() == [["1", "succeeded", "", "", "0"]]


# --- two real overlaps ------------------------------------------------------------


async def test_two_lookups_of_one_unknown_row_at_once_settle_it_once(
    billing: Billing,
) -> None:
    barrier = asyncio.Barrier(2)

    async def meet(operation: str) -> None:
        if operation == "find_charge":
            await barrier.wait()  # both are inside the provider's lookup

    pay = await ready(billing, FakePayments(before_call=meet))
    pay.port.timeout_after_charge()
    await pay.collect(T0)
    results = await asyncio.gather(pay.collect(T0 + MINUTE), pay.collect(T0 + MINUTE))
    assert sum(r.paid for r in results) == 1 and sum(r.errors for r in results) == 0
    assert pay.rows() == [["1", "succeeded", "", "", "0"]]
    assert len(pay.events("billing_charge.succeeded")) == 1
    assert pay.port.calls.count("charge") == 1


async def test_a_collection_during_the_provider_call_neither_calls_nor_disturbs_it(
    billing: Billing,
) -> None:
    in_call, release = asyncio.Event(), asyncio.Event()
    armed = False

    async def hold(operation: str) -> None:
        if operation == "charge" and armed:
            in_call.set()
            await release.wait()

    pay = await ready(billing, FakePayments(before_call=hold))
    pay.port.decline()
    await pay.collect(T0)  # attempt 1 fails; the retry is a day away
    armed = True
    first = asyncio.ensure_future(pay.collect(T0 + timedelta(days=1)))
    await in_call.wait()  # attempt 2 is `pending` and out at the provider
    other = await pay.collect(T0 + timedelta(days=1))
    assert (other.attempted, other.errors) == (0, 0)
    release.set()
    result = await first
    assert (result.attempted, result.paid, result.errors) == (1, 1, 0)
    assert [r[:3] for r in pay.rows()] == [
        ["1", "failed", "declined"],
        ["2", "succeeded", ""],
    ]
    assert pay.port.calls.count("charge") == 2


async def test_a_result_that_cannot_be_written_leaves_the_row_pending_then_found(
    billing: Billing,
) -> None:
    taken = False

    async def mark(operation: str) -> None:
        nonlocal taken
        if operation == "charge":
            taken = True

    pay = await ready(billing, FakePayments(before_call=mark))

    @asynccontextmanager
    async def dying() -> AsyncIterator[Any]:
        nonlocal taken
        if taken:  # the provider took the charge: the result's write cannot happen
            taken = False
            raise ConnectionError("the database went away")
        async with billing.scope(billing.business) as session:
            yield session

    result = await pay.collect(T0, side=dying)
    assert result.errors == 1
    assert pay.rows() == [["1", "pending", "", "", "0"]]  # not lost, not a failure
    assert pay.status() == "active" and pay.port.calls.count("charge") == 1
    await pay.collect(T0 + 10 * MINUTE)  # given a lookup date
    await pay.collect(T0 + 12 * MINUTE)  # and found, never charged again
    assert pay.rows() == [["1", "succeeded", "", "", "0"]]
    assert pay.port.calls.count("charge") == 1


async def test_a_second_session_waits_for_the_first_ones_move_and_is_then_refused(
    billing: Billing, throwaway: Target
) -> None:
    """Forced overlap, not luck: the first session holds the subscription's row lock
    (its move is not committed); the second is seen waiting on it in the database; the
    first commits; the second finds the move made and is refused."""
    await ready(billing, card=False)
    async with billing.scope(billing.business) as session:
        live = await read_live(session, billing.business)
    assert live is not None
    refused = False
    async with billing.scope(billing.business) as first:
        await transition(first, live[0], Status.PAST_DUE, "payment_failed")

        async def second() -> None:
            nonlocal refused
            try:
                async with billing.scope(billing.business) as session:
                    await transition(
                        session, live[0], Status.PAST_DUE, "payment_failed"
                    )
            except TransitionRefused:
                refused = True

        waiting = asyncio.ensure_future(second())
        for _ in range(500):  # until the database shows a session waiting on a lock
            (blocked,) = throwaway.sql(
                "select count(*) from pg_stat_activity where wait_event_type = 'Lock'"
            )
            if blocked != "0":
                break
            await asyncio.sleep(0.02)
        assert blocked != "0"
    await asyncio.wait_for(waiting, 10)
    assert refused and billing.status() == ["past_due"]
    moves = [p for a, p in billing.audit() if a == "billing_subscription.moved"]
    assert [m["to"] for m in moves].count("past_due") == 1


async def test_a_card_that_a_charge_names_cannot_be_deleted(
    billing: Billing, throwaway: Target
) -> None:
    pay = await ready(billing)
    await pay.collect(T0)
    assert throwaway.sqlstates(
        {
            "delete": "delete from public.billing_payment_methods "
            f"where business_id = '{billing.business}'"
        }
    ) == {"delete": "23503"}
    assert pay.rows() == [["1", "succeeded", "", "", "0"]]
    # the business itself still goes, taking its card and its charges with it
    assert throwaway.sqlstates(
        {"business": f"delete from public.businesses where id = '{billing.business}'"}
    ) == {"business": None}
    assert throwaway.sql("select count(*) from public.billing_charges") == ["0"]

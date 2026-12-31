"""The card setup's pieces that need no database (T460): the sealed attempt, the demo
gateway's card page, and when a card can be added at all. The routes, the job and the
audit events are `tests/integration/test_billing_card_setup.py`."""

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from aibos_api.core.credentials import CredentialKeyring
from aibos_api.core.settings import Settings
from aibos_api.modules.billing.card_setup import (
    Attempt,
    AttemptRefused,
    CardSetups,
    open_attempt,
    seal_attempt,
)
from aibos_api.modules.billing.demo_payments import DemoPayments
from aibos_api.modules.billing.fake_payments import FakePayments
from aibos_api.modules.billing.payment_port import PaymentCode, PaymentError
from pydantic import ValidationError

NOW = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)
KEYRING = CredentialKeyring((("t1", os.urandom(32)),))
BUSINESS, USER, OTHER = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
RETURN = "http://127.0.0.1:3000/auth/billing-card"


def attempt() -> Attempt:
    return Attempt(
        uuid.uuid4(),
        BUSINESS,
        USER,
        "ref-secret-1",
        NOW,
        NOW + timedelta(minutes=30),
    )


def opened(value: str, **over: object) -> Attempt:
    at = {"business_id": BUSINESS, "user_id": USER, "now": NOW} | over
    return open_attempt(KEYRING, value, **at)  # type: ignore[arg-type]


def test_an_attempt_opens_for_its_business_and_user_and_shows_no_reference() -> None:
    made = attempt()
    sealed = seal_attempt(KEYRING, made)
    assert "ref-secret-1" not in sealed and str(USER) not in sealed
    assert opened(sealed) == made
    assert "ref-secret-1" not in repr(made)


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"business_id": OTHER}, "invalid"),
        ({"user_id": OTHER}, "invalid"),
        ({"now": NOW + timedelta(minutes=30)}, "expired"),
    ],
)
def test_an_attempt_of_another_or_a_late_one_is_refused(
    over: dict[str, object], code: str
) -> None:
    with pytest.raises(AttemptRefused) as refused:
        opened(seal_attempt(KEYRING, attempt()), **over)
    assert refused.value.code == code


def test_an_altered_attempt_is_refused() -> None:
    sealed = seal_attempt(KEYRING, attempt())
    head, key_id, nonce, ciphertext = sealed.split(".")
    flipped = ("A" if ciphertext[0] != "A" else "B") + ciphertext[1:]
    for altered in (
        f"{head}.{key_id}.{nonce}.{flipped}",
        f"{uuid.uuid4().hex}.{key_id}.{nonce}.{ciphertext}",
        f"{head}.other.{nonce}.{ciphertext}",
        f"{head}.{key_id}.{nonce}",
        "not an attempt",
        "a.b.c.d",
    ):
        with pytest.raises(AttemptRefused) as refused:
            opened(altered)
        assert refused.value.code == "invalid", altered


@pytest.mark.parametrize(
    ("port", "keyring", "mode"),
    [
        (None, KEYRING, "unavailable"),
        (FakePayments(), CredentialKeyring(()), "unavailable"),
        (FakePayments(), KEYRING, "provider"),
        (DemoPayments(), KEYRING, "test"),
    ],
)
def test_a_card_can_be_added_only_with_a_gateway_and_a_key(
    port: FakePayments | None, keyring: CredentialKeyring, mode: str
) -> None:
    assert CardSetups(port, keyring, RETURN, lambda: NOW).mode == mode


@pytest.mark.anyio
async def test_the_demo_card_page_is_ours_and_an_unfinished_setup_is_unknown() -> None:
    port = DemoPayments()
    setup = await port.start_card_setup(BUSINESS, RETURN)
    assert setup.redirect_url == f"/businesses/{BUSINESS}/billing/test-card"
    with pytest.raises(PaymentError) as refused:
        await port.complete_card_setup(setup.provider_reference)
    assert refused.value.code is PaymentCode.NOT_FOUND


def settings(**over: str) -> Settings:
    return Settings(
        database_url="postgresql://u:p@127.0.0.1:1/none",  # type: ignore[arg-type]
        supabase_url="http://127.0.0.1:54321",
        **over,  # type: ignore[arg-type]
    )


def test_the_return_address_has_a_local_default_and_is_a_plain_address() -> None:
    assert settings().billing_card_return_url == RETURN
    for bad in ("javascript:alert(1)", "https://u@host/x", "https://host/x?a=1", ""):
        with pytest.raises(ValidationError):
            settings(billing_card_return_url=bad)

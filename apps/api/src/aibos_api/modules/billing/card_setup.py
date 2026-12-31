"""The owner adds or replaces the card (T460, ADR-041 note): the way to the provider's
page and back.

THE STEPS. `start` asks `PaymentPort` for the provider's page, records the owner's
agreement to be charged (an audit event with the wording's version) and answers the
page's address and a SEALED attempt. The browser goes to the page and comes back.
`finish` opens the attempt, marks it returned (`mark_returned`: ONE job per attempt,
however often the browser comes back) and queues the job (`billing.save_card`,
`complete_setup`), which asks the provider for the result and saves the card with
`save_card`. THE RETURN ADDRESS PROVES NOTHING: only the provider's answer to
our own lookup makes a card.

THE ATTEMPT is sealed by `core/credentials.py`, bound to the business and the attempt's
id (which becomes the card's row id), and holds the user, the provider's reference, when
it started (the database's clock) and an expiry. No table holds it: the web keeps it in
an httpOnly cookie. It is opened only for the same business and the same user, before it
expires. THE ATTEMPT ID IS THE CARD'S ID, so a second return saves nothing, even after a
newer card replaced that one.

AN ATTEMPT CAN END WITHOUT ITS CARD. A card saved after it started wins: it saves
nothing (`superseded`). Its job also refuses once `ATTEMPT_MINUTES` and `LATE_MINUTES`
have passed, so that after that the screen may truthfully say the card was not saved.

ITS STATE, as the screen asks for it: `saved` (its row is the active card),
`superseded` (a newer card was saved, whether or not its own was before), `failed` (an
audit event about that id, or too old to save) or `saving`.

NO TRANSACTION IS OPEN DURING A PROVIDER CALL (ADR-030). No token, reference or attempt
goes to a log line, an audit payload or an exception's text.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final, Literal, get_args

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.credentials import (
    CredentialBinding,
    CredentialKeyring,
    CredentialsError,
    CredentialsNotConfigured,
    SealedCredential,
)
from aibos_api.modules.audit.service import (
    AuditAction,
    AuditTarget,
    event_time,
    record,
)
from aibos_api.modules.billing.demo_payments import DemoPayments, demo_card
from aibos_api.modules.billing.jobs import REFERENCE_MAX
from aibos_api.modules.billing.payment_methods import (
    CardSuperseded,
    card_saved_since,
    read_card,
    read_card_summary,
    save_card,
)
from aibos_api.modules.billing.payment_port import PaymentError, PaymentPort
from aibos_api.modules.identity.businesses import Role, require_role

__all__ = [
    "ATTEMPT_MINUTES",
    "ATTEMPT_PURPOSE",
    "CARD_ROLES",
    "LATE_MINUTES",
    "Attempt",
    "AttemptRefused",
    "CardConsent",
    "CardSetupUnanswered",
    "CardSetupUnavailable",
    "CardSetups",
    "Mode",
    "Started",
    "attempt_state",
    "complete_setup",
    "mark_returned",
    "open_attempt",
    "seal_attempt",
]

_log = logging.getLogger("aibos_api.modules.billing")

# The wording of the consent the owner ticks, by version: THE ONE PLACE it is named. The
# API accepts no other value, and the web's constant has this type (`api-contracts`), so
# a new wording is a new value here and `make typecheck` asks for the web's.
CardConsent = Literal["2026-12-31"]
CARD_CONSENT_VERSION: Final = get_args(CardConsent)[0]

ATTEMPT_MINUTES: Final = 30
# A return in the attempt's last moment still has its job's tries, and no more.
LATE_MINUTES: Final = 10
# The screen waits a little longer than the job may save, for a save in its last moment.
_STATE_MARGIN: Final = timedelta(minutes=1)
ATTEMPT_PURPOSE: Final = "billing.card_setup"
CARD_ROLES: Final = frozenset({Role.OWNER, Role.ADMINISTRATOR})

Mode = Literal["unavailable", "provider", "test"]
AttemptState = Literal["saved", "superseded", "failed", "saving"]
Scope = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class CardSetupUnavailable(Exception):
    """No gateway or key here, or the provider did not answer. Nothing was written."""


class AttemptRefused(Exception):
    """An attempt that does not open for this caller: `invalid` (altered, another
    business's or another user's) or `expired`."""

    def __init__(self, code: Literal["invalid", "expired"]) -> None:
        super().__init__(code)
        self.code: Literal["invalid", "expired"] = code


class CardSetupUnanswered(Exception):
    """The provider's lookup gave no answer: the job is tried again. It carries no
    text of the provider's."""

    def __init__(self) -> None:
        super().__init__("card_setup_unanswered")


@dataclass(frozen=True, slots=True)
class Attempt:
    id: uuid.UUID
    business_id: uuid.UUID
    user_id: uuid.UUID
    reference: str = field(repr=False)
    started_at: datetime
    expires_at: datetime


def _binding(business_id: uuid.UUID, attempt_id: uuid.UUID) -> CredentialBinding:
    return CredentialBinding(business_id, attempt_id, ATTEMPT_PURPOSE)


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def seal_attempt(keyring: CredentialKeyring, attempt: Attempt) -> str:
    """`<attempt id>.<key id>.<nonce>.<ciphertext>`. Raises `CredentialsNotConfigured`
    with no key."""
    plain = json.dumps(
        {
            "u": str(attempt.user_id),
            "r": attempt.reference,
            "s": attempt.started_at.isoformat(),
            "x": int(attempt.expires_at.timestamp()),
        }
    )
    sealed = keyring.seal(_binding(attempt.business_id, attempt.id), plain)
    return ".".join(
        (
            attempt.id.hex,
            sealed.key_id,
            _encode(sealed.nonce),
            _encode(sealed.ciphertext),
        )
    )


def open_attempt(
    keyring: CredentialKeyring,
    value: str,
    *,
    business_id: uuid.UUID,
    user_id: uuid.UUID,
    now: datetime,
) -> Attempt:
    """The attempt `value` seals, for this business and user, not expired. Raises
    `AttemptRefused`."""
    try:
        attempt_hex, key_id, nonce, ciphertext = value.split(".")
        attempt_id = uuid.UUID(hex=attempt_hex)
        opened = keyring.open(
            _binding(business_id, attempt_id),
            SealedCredential(key_id, _decode(nonce), _decode(ciphertext)),
        )
        data = json.loads(opened.get_secret_value())
        owner = uuid.UUID(data["u"])
        reference = data["r"]
        started_at = datetime.fromisoformat(data["s"])
        expires_at = datetime.fromtimestamp(data["x"], UTC)
    except (CredentialsError, ValueError, KeyError, TypeError, binascii.Error):
        raise AttemptRefused("invalid") from None
    if owner != user_id:
        raise AttemptRefused("invalid")
    if now >= expires_at:
        raise AttemptRefused("expired")
    if not isinstance(reference, str) or not 0 < len(reference) <= REFERENCE_MAX:
        raise AttemptRefused("invalid")
    return Attempt(attempt_id, business_id, user_id, reference, started_at, expires_at)


@dataclass(frozen=True, slots=True)
class Started:
    """Where the browser goes, and the sealed attempt it comes back with."""

    redirect_url: str
    attempt: str
    test_page: bool


class CardSetups:
    """The API's side, one per process: the gateway (None: cards cannot be added here),
    the key that seals an attempt, the return address (configuration) and the clock."""

    def __init__(
        self,
        port: PaymentPort | None,
        keyring: CredentialKeyring,
        return_url: str,
        clock: Callable[[], datetime],
    ) -> None:
        self._port = port
        self._keyring = keyring
        self._return_url = return_url
        self._clock = clock

    @property
    def mode(self) -> Mode:
        """`unavailable`: no gateway or no key. `test`: the demo gateway, whose card
        page is the app's own marked test page. `provider`: any other gateway."""
        if self._port is None or not self._keyring.configured:
            return "unavailable"
        return "test" if isinstance(self._port, DemoPayments) else "provider"

    async def start(
        self, scope: Scope, business_id: uuid.UUID, consent: CardConsent
    ) -> Started:
        """Start a setup for an owner or an administrator who agreed. Raises
        `require_role`'s 404 or 403, or `CardSetupUnavailable`. `scope` opens the
        caller's short transactions; none is open while the provider is asked."""
        async with scope() as session:
            await require_role(session, business_id, CARD_ROLES)
        if self._port is None or not self._keyring.configured:
            raise CardSetupUnavailable
        try:
            setup = await self._port.start_card_setup(business_id, self._return_url)
        except Exception as error:  # noqa: BLE001 - only the class goes in the log
            _log.warning(
                "a card setup could not be started",
                extra={"fields": {"error": type(error).__name__}},
            )
            raise CardSetupUnavailable from None
        attempt_id = uuid.uuid4()
        async with scope() as session:
            member = await require_role(session, business_id, CARD_ROLES)
            await record(
                session,
                business_id=business_id,
                action=AuditAction.BILLING_CARD_CONSENTED,
                target_type=AuditTarget.BILLING_PAYMENT_METHOD,
                target_id=attempt_id,
                payload={"version": consent},
            )
            # The database's clock, the same as the event's and a saved card's.
            started_at = (await session.execute(text("select now()"))).scalar_one()
        sealed = seal_attempt(
            self._keyring,
            Attempt(
                attempt_id,
                business_id,
                member.user_id,
                setup.provider_reference,
                started_at,
                self._clock() + timedelta(minutes=ATTEMPT_MINUTES),
            ),
        )
        return Started(setup.redirect_url, sealed, self.mode == "test")

    def now(self) -> datetime:
        return self._clock()

    def open(
        self, value: str, *, business_id: uuid.UUID, user_id: uuid.UUID
    ) -> Attempt:
        """`open_attempt` with this process's key and clock. Raises
        `CardSetupUnavailable` or `AttemptRefused`."""
        if self.mode == "unavailable":
            raise CardSetupUnavailable
        return open_attempt(
            self._keyring,
            value,
            business_id=business_id,
            user_id=user_id,
            now=self._clock(),
        )

    def choose_test_card(self, attempt: Attempt, outcome: str) -> str:
        """The same attempt, its id and expiry kept, with the reference of a demo card.
        Only where the gateway is the demo's."""
        if self.mode != "test":
            raise CardSetupUnavailable
        return seal_attempt(
            self._keyring,
            Attempt(
                attempt.id,
                attempt.business_id,
                attempt.user_id,
                demo_card(outcome),
                attempt.started_at,
                attempt.expires_at,
            ),
        )


async def mark_returned(
    session: AsyncSession, business_id: uuid.UUID, attempt_id: uuid.UUID
) -> bool:
    """True the first time an attempt comes back, and then its job is to be queued, in
    this transaction. The caller has checked the role."""
    # One at a time: two returns at once must not both find no event.
    await session.execute(
        text(
            "select pg_advisory_xact_lock(hashtext('billing.card.return'), "
            "hashtext(:attempt))"
        ),
        {"attempt": str(attempt_id)},
    )
    returned = AuditAction.BILLING_CARD_RETURNED
    if await event_time(session, business_id, returned, attempt_id) is not None:
        return False
    await record(
        session,
        business_id=business_id,
        action=returned,
        target_type=AuditTarget.BILLING_PAYMENT_METHOD,
        target_id=attempt_id,
        payload={},
    )
    return True


async def attempt_state(
    session: AsyncSession,
    business_id: uuid.UUID,
    attempt_id: uuid.UUID,
    now: datetime,
) -> AttemptState:
    """Where an attempt stands, as the caller's session sees it."""
    if await read_card(session, business_id, attempt_id) is not None:
        active = await read_card_summary(session, business_id)
        return (
            "saved" if active is not None and active.id == attempt_id else "superseded"
        )
    consented = AuditAction.BILLING_CARD_CONSENTED
    started_at = await event_time(session, business_id, consented, attempt_id)
    if started_at is None:
        return "saving"
    if await card_saved_since(session, business_id, started_at):
        return "superseded"
    failed = AuditAction.BILLING_CARD_SETUP_FAILED
    if (
        await event_time(session, business_id, failed, attempt_id) is not None
        or now >= _save_by(started_at) + _STATE_MARGIN
    ):
        return "failed"
    return "saving"


def _save_by(started_at: datetime) -> datetime:
    return started_at + timedelta(minutes=ATTEMPT_MINUTES + LATE_MINUTES)


async def complete_setup(
    business_id: uuid.UUID,
    attempt_id: uuid.UUID,
    reference: str,
    started_at: datetime,
    *,
    side: Scope,
    port: PaymentPort | None,
    keyring: CredentialKeyring,
    last_attempt: bool,
) -> str:
    """The job `billing.save_card`: look the setup up at the provider and save its card
    under `attempt_id`. Answers `saved`, `already` (that card is there) or the code the
    attempt ended with (written as an audit event): `too_late` past `LATE_MINUTES`,
    `superseded` when a card was saved since `started_at`. Raises `CardSetupUnanswered`
    when there was no answer and the job has a try left. `side` opens the business's
    short job-principal transactions; none is open while the provider is asked."""

    async def refusal(session: AsyncSession) -> str | None:
        now: datetime = (await session.execute(text("select now()"))).scalar_one()
        if now >= _save_by(started_at):
            return "too_late"
        if await card_saved_since(session, business_id, started_at):
            return "superseded"
        return None

    async def failed(code: str) -> str:
        async with side() as session:
            await record(
                session,
                business_id=business_id,
                action=AuditAction.BILLING_CARD_SETUP_FAILED,
                target_type=AuditTarget.BILLING_PAYMENT_METHOD,
                target_id=attempt_id,
                payload={"code": code},
            )
        return code

    async with side() as session:
        # In this order: a run beside this one that saves between the two is `already`.
        refused = await refusal(session)
        if await read_card(session, business_id, attempt_id) is not None:
            return "already"
    if refused is not None:
        return await failed(refused)
    if port is None:
        return await failed("unavailable")
    try:
        info = await port.complete_card_setup(reference)
        async with side() as session:
            # Asked again here, after the provider: `save_card` looks under its lock.
            late = await refusal(session) == "too_late"
            if not late:
                await save_card(
                    session,
                    business_id,
                    info,
                    port.capabilities.provider,
                    keyring,
                    method_id=attempt_id,
                    started_at=started_at,
                )
        if late:
            return await failed("too_late")
    except CardSuperseded:
        return await failed("superseded")
    except PaymentError as error:
        return await failed(error.code.value)
    except CredentialsNotConfigured:
        return await failed("not_configured")
    except Exception as error:  # noqa: BLE001 - its text may hold what must not be kept
        _log.warning(
            "a card setup gave no result",
            extra={"fields": {"error": type(error).__name__}},
        )
        if not last_attempt:
            raise CardSetupUnanswered from None
        return await failed("no_answer")
    return "saved"

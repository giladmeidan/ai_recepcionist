"""A business's own WhatsApp number: connect, reconnect, check and disconnect (T318 step
4, ADR-031, ADR-032, ADR-033). The routes (`connect_routes.py`) call
`WhatsappConnections`; nothing else writes the connection or its sealed token.

EVERY CALL RUNS UNDER ITS CALLER'S OWN PRINCIPAL. `scope` opens a short transaction as
the signed-in user; RLS decides what it sees. Connecting, checking and disconnecting
need an owner or an administrator (`require_role`: 404 for a stranger, 403 for another
role), and the tables' policies say the same (T318 step 2): an operator or a viewer
cannot even read the sealed row. Any member reads the card (`read`).

NO TRANSACTION IS OPEN DURING A CALL TO META (ADR-030 decision 6, as T303's service):
each method reads in one short transaction, commits, asks Meta, then writes in another.

THE PROOF. A number and a token are written only when Meta answered for them: `GET
/<version>/<number id>` with the token, a 200 whose `id` is the number asked for
(`graph.read_number`). Its `display_phone_number` and `verified_name` are what the card
shows. Nothing of the token is derived or kept but its sealed copy (AES-256-GCM, bound
to the business, the connection and the purpose `whatsapp.access_token`; ADR-033).

CONNECT (`connect`) refuses with a code and writes nothing (`ConnectRefused`):
`not_set_up` (no credentials key on this machine), `token_refused` (190, 10, 200-299),
`number_not_found` (100, or another id), `unavailable` (Meta did not answer or answered
what cannot be read), `second_number` (this business already has another active real
number: checked before Meta is asked, and by the database's partial unique index when
two connects race) and `number_taken` (another business has this account id ACTIVE: the
database's partial unique index on the provider and the account id; a number another
business disconnected is free, and Meta's proof is still needed). The same number
again, with a new token, is a RECONNECT: the sealed row is replaced and the card
columns refreshed. The same number after "ניתוק" (a `disabled` row of this business) is
made `active` again; no second row.

CHECK (`check`) reads the number again with the stored token and stores what it found,
with the time: `ok` (the card columns are refreshed), `token_refused`,
`number_not_found`, or `unreadable` (the sealed token does not open here: no Meta
call). Meta not answering is `unavailable`: nothing is stored, the status is unchanged.
A check that finds a healthy connection unhealthy audits `channel.needs_reconnect`
once, with the code.

DISCONNECT (`disconnect`): the sealed row is deleted and the connection `disabled`, so
the webhook's lookup stops routing the number (`active` only) and a signed message for
it answers 200 and stores nothing. The token is not revoked at Meta (there is no such
call); the owner removes it in Meta's dashboard.

AUDIT carries ids and codes only: never the token, the number as the owner typed it, the
display number or the verified name. NOTHING HERE LOGS A TOKEN OR AN ADDRESS."""

import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final, Literal

import httpx
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.credentials import (
    CredentialBinding,
    CredentialKeyring,
    CredentialsError,
    SealedCredential,
)
from aibos_api.core.settings import Settings
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.channels.connections import SIMULATED_PROVIDER
from aibos_api.modules.channels.graph import (
    NumberError,
    NumberProof,
    NumberRefused,
    read_number,
)
from aibos_api.modules.channels.token import WHATSAPP_TOKEN_PURPOSE
from aibos_api.modules.identity.businesses import Role, require_role

__all__ = [
    "NEEDS_RECONNECT_CODES",
    "CheckCode",
    "Checked",
    "ConnectCode",
    "ConnectRefused",
    "Connected",
    "NotConnected",
    "WhatsappCard",
    "WhatsappConnections",
    "WhatsappGateReader",
    "audit_needs_reconnect",
    "check_number",
]

_log = logging.getLogger("aibos_api.modules.channels")

type Scope = Callable[[], AbstractAsyncContextManager[AsyncSession]]

WRITERS: Final = frozenset({Role.OWNER, Role.ADMINISTRATOR})
# The two indexes a connect can run into (T315's and T318's migrations).
_TAKEN_INDEX: Final = "channel_connections_provider_account_key"
_SECOND_INDEX: Final = "channel_connections_one_active_real_key"


class ConnectCode(StrEnum):
    """Why a connect was refused; nothing was written."""

    NOT_SET_UP = "not_set_up"
    TOKEN_REFUSED = "token_refused"
    NUMBER_NOT_FOUND = "number_not_found"
    UNAVAILABLE = "unavailable"
    NUMBER_TAKEN = "number_taken"
    SECOND_NUMBER = "second_number"


class CheckCode(StrEnum):
    OK = "ok"
    TOKEN_REFUSED = "token_refused"
    NUMBER_NOT_FOUND = "number_not_found"
    UNREADABLE = "unreadable"  # the sealed token does not open here
    UNAVAILABLE = "unavailable"  # Meta did not answer: nothing is stored


# A connection whose last check says one of these needs a new token (the card's "needs
# reconnect", and step 5's publish gate). `status` stays `active`.
NEEDS_RECONNECT_CODES: Final = frozenset(
    {
        CheckCode.TOKEN_REFUSED.value,
        CheckCode.NUMBER_NOT_FOUND.value,
        CheckCode.UNREADABLE.value,
    }
)


async def check_number(
    http: httpx.AsyncClient,
    *,
    version: str,
    number_id: str,
    token: SecretStr | None,
    deadline_seconds: float,
    connect_seconds: float,
) -> tuple[CheckCode, NumberProof | None]:
    """The free read of the number with the stored token: what "בדיקת חיבור" asks, and
    what the worker asks when a send was refused (T381, `reconnect.py`). `token` None is
    a sealed token that does not open here: no call. No transaction may be open."""
    if token is None:
        return CheckCode.UNREADABLE, None
    try:
        proof = await read_number(
            http,
            version=version,
            number_id=number_id,
            token=token,
            deadline_seconds=deadline_seconds,
            connect_seconds=connect_seconds,
        )
    except NumberError as error:
        return CheckCode(error.code.value), None
    return CheckCode.OK, proof


async def audit_needs_reconnect(
    session: AsyncSession,
    business_id: uuid.UUID,
    connection_id: uuid.UUID,
    code: CheckCode,
    before: str | None,
) -> bool:
    """`channel.needs_reconnect`, once: when a check (`code`) finds a connection whose
    stored result (`before`) said it was healthy unhealthy. True when it was written."""
    if code.value not in NEEDS_RECONNECT_CODES or before in NEEDS_RECONNECT_CODES:
        return False
    await record(
        session,
        business_id=business_id,
        action=AuditAction.CHANNEL_NEEDS_RECONNECT,
        target_type=AuditTarget.CHANNEL_CONNECTION,
        target_id=connection_id,
        payload={"channel": "whatsapp", "code": code.value},
    )
    return True


class ConnectRefused(Exception):
    """A connect or a check that could not go ahead and wrote nothing."""

    def __init__(self, code: ConnectCode) -> None:
        super().__init__(code.value)
        self.code = code


class NotConnected(Exception):
    """The business has no active WhatsApp number of its own."""

    code = "not_connected"

    def __init__(self) -> None:
        super().__init__(self.code)


@dataclass(frozen=True)
class WhatsappCard:
    """What the card shows. No secret: the row holds none. `simulator`: the business
    also has the simulator's connection (local only)."""

    id: uuid.UUID
    phone_number_id: str
    display_phone_number: str | None
    verified_name: str | None
    last_checked_at: datetime | None
    last_check_code: str | None

    @property
    def status(self) -> Literal["connected", "needs_reconnect"]:
        if self.last_check_code in NEEDS_RECONNECT_CODES:
            return "needs_reconnect"
        return "connected"


@dataclass(frozen=True)
class Connected:
    card: WhatsappCard
    reconnected: bool


@dataclass(frozen=True)
class Checked:
    code: CheckCode
    card: WhatsappCard


_COLUMNS = (
    "c.id, c.provider_account_id, c.display_phone_number, c.verified_name, "
    "c.last_checked_at, c.last_check_code"
)
# The business's own real connections: this one kind, never the simulator's.
_REAL = "c.business_id = :b and c.channel = 'whatsapp' and not c.simulated"


def _card(row: object) -> WhatsappCard:
    return WhatsappCard(
        id=row.id,  # type: ignore[attr-defined]
        phone_number_id=row.provider_account_id,  # type: ignore[attr-defined]
        display_phone_number=row.display_phone_number,  # type: ignore[attr-defined]
        verified_name=row.verified_name,  # type: ignore[attr-defined]
        last_checked_at=row.last_checked_at,  # type: ignore[attr-defined]
        last_check_code=row.last_check_code,  # type: ignore[attr-defined]
    )


class WhatsappGateReader:
    """What the publish gate `whatsapp` asks (`snapshots.gates.WhatsappReader`, a
    Protocol that `snapshots` defines, so it never imports this module), read in the
    caller's session: any member reads. `needs_reconnect` only when the business's
    active REAL number's last check says so (`NEEDS_RECONNECT_CODES`); the simulator's
    connection never counts, and no number at all is None. No secret, no Meta call."""

    async def read(
        self, session: AsyncSession, business_id: uuid.UUID
    ) -> Literal["connected", "needs_reconnect"] | None:
        row = (
            await session.execute(
                text(
                    "select c.last_check_code from public.channel_connections c "
                    f"where {_REAL} and c.status = 'active'"
                ),
                {"b": business_id},
            )
        ).first()
        if row is None:
            return None
        return (
            "needs_reconnect"
            if row.last_check_code in NEEDS_RECONNECT_CODES
            else "connected"
        )


class WhatsappConnections:
    """The business's WhatsApp number as the owner manages it. One per process, on
    `app.state.whatsapp`: the HTTP client to Meta (no proxy, `trust_env=False`), the
    machine's credentials keys and the settings' version and deadlines."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        keyring: CredentialKeyring,
        version: str,
        deadline_seconds: float,
        connect_seconds: float,
    ) -> None:
        if http.trust_env:
            raise ValueError("the Graph client must be built with trust_env=False")
        self._http = http
        self._keyring = keyring
        self._version = version
        self._deadline = deadline_seconds
        self._connect = connect_seconds

    @classmethod
    def from_settings(
        cls, settings: Settings, http: httpx.AsyncClient
    ) -> "WhatsappConnections":
        return cls(
            http,
            keyring=CredentialKeyring.from_setting(settings.connection_credentials_key),
            version=settings.whatsapp_graph_version,
            deadline_seconds=settings.whatsapp_graph_send_seconds,
            connect_seconds=settings.whatsapp_graph_connect_seconds,
        )

    @property
    def configured(self) -> bool:
        """This machine has a credentials key: a token can be kept, connecting works."""
        return self._keyring.configured

    # --- the card (any member) ---

    async def read(
        self, session: AsyncSession, business_id: uuid.UUID
    ) -> tuple[WhatsappCard | None, bool]:
        """The business's active real connection as the caller's session sees it, and
        whether it also has the simulator's (the card hides nothing about it)."""
        row = (
            await session.execute(
                text(
                    f"select {_COLUMNS} from public.channel_connections c "
                    f"where {_REAL} and c.status = 'active'"
                ),
                {"b": business_id},
            )
        ).first()
        simulator = bool(
            (
                await session.execute(
                    text(
                        "select exists (select 1 from public.channel_connections c "
                        "where c.business_id = :b and c.channel = 'whatsapp' "
                        "and c.simulated and c.status = 'active')"
                    ),
                    {"b": business_id},
                )
            ).scalar_one()
        )
        return (None if row is None else _card(row)), simulator

    # --- connect and reconnect ---

    async def connect(
        self,
        scope: Scope,
        business_id: uuid.UUID,
        number_id: str,
        token: SecretStr,
    ) -> Connected:
        """Prove the number and the token with Meta, then write the connection and the
        sealed token in one short transaction. Raises `ConnectRefused` (nothing was
        written) or `AppError` 404/403."""
        async with scope() as session:
            await require_role(session, business_id, WRITERS)
            if not self._keyring.configured:
                raise ConnectRefused(ConnectCode.NOT_SET_UP)
            rows = (
                await session.execute(
                    text(
                        f"select {_COLUMNS}, c.status "
                        "from public.channel_connections c "
                        f"where {_REAL}"
                    ),
                    {"b": business_id},
                )
            ).all()
        same = next((r for r in rows if r.provider_account_id == number_id), None)
        if any(r.status == "active" and r is not same for r in rows):
            raise ConnectRefused(ConnectCode.SECOND_NUMBER)
        try:
            proof = await read_number(
                self._http,
                version=self._version,
                number_id=number_id,
                token=token,
                deadline_seconds=self._deadline,
                connect_seconds=self._connect,
            )
        except NumberError as error:
            raise ConnectRefused(ConnectCode(error.code.value)) from None
        try:
            async with scope() as session:
                await require_role(session, business_id, WRITERS)
                connection_id = same.id if same is not None else uuid.uuid4()
                sealed = self._keyring.seal(
                    CredentialBinding(
                        business_id, connection_id, WHATSAPP_TOKEN_PURPOSE
                    ),
                    token.get_secret_value(),
                )
                reconnect = same is not None and same.status == "active"
                if same is None:
                    await session.execute(
                        text(
                            "insert into public.channel_connections (id, business_id, "
                            "channel, provider, provider_account_id, "
                            "display_phone_number, verified_name, last_checked_at, "
                            "last_check_code) values (:id, :b, 'whatsapp', :provider, "
                            ":account, :display, :name, now(), 'ok')"
                        ),
                        {
                            "id": connection_id,
                            "b": business_id,
                            "provider": SIMULATED_PROVIDER,
                            "account": number_id,
                            "display": proof.display_phone_number,
                            "name": proof.verified_name,
                        },
                    )
                else:
                    await session.execute(
                        text(
                            "update public.channel_connections set status = 'active', "
                            "display_phone_number = :display, verified_name = :name, "
                            "last_checked_at = now(), last_check_code = 'ok', "
                            "updated_at = now() where business_id = :b and id = :id"
                        ),
                        {
                            "display": proof.display_phone_number,
                            "name": proof.verified_name,
                            "b": business_id,
                            "id": connection_id,
                        },
                    )
                await session.execute(
                    text(
                        "insert into public.channel_credentials (business_id, "
                        "connection_id, purpose, key_id, nonce, ciphertext) values "
                        "(:b, :id, :purpose, :key_id, :nonce, :ciphertext) "
                        "on conflict (business_id, connection_id, purpose) do update "
                        "set key_id = excluded.key_id, nonce = excluded.nonce, "
                        "ciphertext = excluded.ciphertext, updated_at = now()"
                    ),
                    _sealed_params(business_id, connection_id, sealed),
                )
                await record(
                    session,
                    business_id=business_id,
                    action=AuditAction.CHANNEL_CONNECTED,
                    target_type=AuditTarget.CHANNEL_CONNECTION,
                    target_id=connection_id,
                    payload={
                        "channel": "whatsapp",
                        "simulated": False,
                        "reconnect": reconnect,
                    },
                )
                card = (
                    await session.execute(
                        text(
                            f"select {_COLUMNS} from public.channel_connections c "
                            "where c.business_id = :b and c.id = :id"
                        ),
                        {"b": business_id, "id": connection_id},
                    )
                ).one()
        except IntegrityError as error:
            raise ConnectRefused(_which_index(error)) from None
        return Connected(_card(card), reconnected=reconnect)

    # --- check ---

    async def check(self, scope: Scope, business_id: uuid.UUID) -> Checked:
        """ "בדיקת חיבור": read the number again with the stored token and store what
        was found. Raises `ConnectRefused(NOT_SET_UP)`, `NotConnected` or `AppError`."""
        async with scope() as session:
            await require_role(session, business_id, WRITERS)
            if not self._keyring.configured:
                raise ConnectRefused(ConnectCode.NOT_SET_UP)
            row = (
                await session.execute(
                    text(
                        f"select {_COLUMNS}, k.key_id, k.nonce, k.ciphertext "
                        "from public.channel_connections c left join "
                        "public.channel_credentials k on k.business_id = c.business_id "
                        "and k.connection_id = c.id and k.purpose = :purpose "
                        f"where {_REAL} and c.status = 'active'"
                    ),
                    {"b": business_id, "purpose": WHATSAPP_TOKEN_PURPOSE},
                )
            ).first()
        if row is None:
            raise NotConnected
        token = self._open(business_id, row)
        code, proof = await check_number(
            self._http,
            version=self._version,
            number_id=row.provider_account_id,
            token=token,
            deadline_seconds=self._deadline,
            connect_seconds=self._connect,
        )
        del token
        async with scope() as session:
            await require_role(session, business_id, WRITERS)
            before = (
                await session.execute(
                    text(
                        "select last_check_code from public.channel_connections c "
                        "where c.business_id = :b and c.id = :id "
                        "and c.status = 'active' for update"
                    ),
                    {"b": business_id, "id": row.id},
                )
            ).first()
            if before is None:
                raise NotConnected  # disconnected meanwhile
            if code is not CheckCode.UNAVAILABLE:
                await session.execute(
                    text(
                        "update public.channel_connections set "
                        "display_phone_number = coalesce(:display, "
                        "display_phone_number), verified_name = coalesce(:name, "
                        "verified_name), last_checked_at = now(), "
                        "last_check_code = :code, updated_at = now() "
                        "where business_id = :b and id = :id"
                    ),
                    {
                        "display": None
                        if proof is None
                        else proof.display_phone_number,
                        "name": None if proof is None else proof.verified_name,
                        "code": code.value,
                        "b": business_id,
                        "id": row.id,
                    },
                )
            marked = await audit_needs_reconnect(
                session, business_id, row.id, code, before.last_check_code
            )
            now = (
                await session.execute(
                    text(
                        f"select {_COLUMNS} from public.channel_connections c "
                        "where c.business_id = :b and c.id = :id"
                    ),
                    {"b": business_id, "id": row.id},
                )
            ).one()
        if marked:
            _log.warning(
                "whatsapp connection needs reconnect",
                extra={
                    "fields": {
                        "business_id": str(business_id),
                        "connection_id": str(row.id),
                        "code": code.value,
                    }
                },
            )
        return Checked(code, _card(now))

    # --- disconnect ---

    async def disconnect(self, scope: Scope, business_id: uuid.UUID) -> None:
        """ "ניתוק": the sealed token deleted and the connection `disabled`. Raises
        `NotConnected` or `AppError` 404/403."""
        async with scope() as session:
            await require_role(session, business_id, WRITERS)
            found = (
                await session.execute(
                    text(
                        "select c.id from public.channel_connections c "
                        f"where {_REAL} and c.status = 'active' for update"
                    ),
                    {"b": business_id},
                )
            ).first()
            if found is None:
                raise NotConnected
            await session.execute(
                text(
                    "delete from public.channel_credentials "
                    "where business_id = :b and connection_id = :id"
                ),
                {"b": business_id, "id": found.id},
            )
            await session.execute(
                text(
                    "update public.channel_connections set status = 'disabled', "
                    "last_checked_at = null, last_check_code = null, "
                    "updated_at = now() where business_id = :b and id = :id"
                ),
                {"b": business_id, "id": found.id},
            )
            await record(
                session,
                business_id=business_id,
                action=AuditAction.CHANNEL_DISCONNECTED,
                target_type=AuditTarget.CHANNEL_CONNECTION,
                target_id=found.id,
                payload={"channel": "whatsapp"},
            )

    # --- inside ---

    def _open(self, business_id: uuid.UUID, row: object) -> SecretStr | None:
        """The stored token opened in memory, or None (no row, no key here, a wrong key
        or a moved or altered row)."""
        if row.key_id is None:  # type: ignore[attr-defined]
            return None
        try:
            return self._keyring.open(
                CredentialBinding(
                    business_id,
                    row.id,  # type: ignore[attr-defined]
                    WHATSAPP_TOKEN_PURPOSE,
                ),
                SealedCredential(
                    row.key_id,  # type: ignore[attr-defined]
                    bytes(row.nonce),  # type: ignore[attr-defined]
                    bytes(row.ciphertext),  # type: ignore[attr-defined]
                ),
            )
        except CredentialsError:
            return None


def _sealed_params(
    business_id: uuid.UUID, connection_id: uuid.UUID, sealed: SealedCredential
) -> dict[str, object]:
    return {
        "b": business_id,
        "id": connection_id,
        "purpose": WHATSAPP_TOKEN_PURPOSE,
        "key_id": sealed.key_id,
        "nonce": sealed.nonce,
        "ciphertext": sealed.ciphertext,
    }


def _which_index(error: IntegrityError) -> ConnectCode:
    """The refusal for a unique violation: the index's name (psycopg's diagnostics)."""
    diag = getattr(error.orig, "diag", None)
    name = getattr(diag, "constraint_name", None)
    if name == _SECOND_INDEX:
        return ConnectCode.SECOND_NUMBER
    if name == _TAKEN_INDEX:
        return ConnectCode.NUMBER_TAKEN
    raise error


# `NumberRefused` is the read's vocabulary; `ConnectCode` and `CheckCode` repeat its
# three values on purpose (a test pins that they agree).
assert {c.value for c in NumberRefused} <= {c.value for c in ConnectCode}
assert {c.value for c in NumberRefused} <= {c.value for c in CheckCode}

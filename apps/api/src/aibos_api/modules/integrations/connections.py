"""A business's Google Calendar connection (T303, ADR-033, ADR-034): connect, check,
disconnect, and the calendar a turn books in. The routes (step 4) and the calendar
directory (`calendars.py`) call `GoogleCalendars`; nothing else touches the tables.

EVERY CALL RUNS UNDER ITS CALLER'S OWN PRINCIPAL. `scope` opens a short transaction as
the signed-in user (`identity.UserScope`) or as the job role (`JobContext.side_
transaction`); RLS decides what it sees. Connecting, checking and disconnecting need an
owner or an administrator (`require_role`: 404 for a stranger, 403 for another role),
and the tables' policies say the same.

NO TRANSACTION IS OPEN DURING A GOOGLE CALL (ADR-030 decision 6): every method reads in
one short transaction, commits, calls Google, then writes in another. An attempt is
marked used and committed BEFORE the code is exchanged, so a state is single use.

THE CONNECT (`start_connect`, `finish_connect`). The start stores one attempt per
business (a new start replaces the earlier one): the SHA-256 of a random `state`, the
PKCE verifier sealed (ADR-033, the attempt's id in the binding), the user, the return
locale and an expiry 10 minutes on. The finish finds the attempt by the state's hash in
the caller's own scope and refuses, storing nothing (`ConnectRefused`, a code from
`ConnectCode`): an unknown state, another user's, a used or expired one, a caller who is
no longer an owner or an administrator, Google's `error` (`access_denied` is
`cancelled`), a token endpoint failure, a grant without both calendar scopes, no
refresh token. Else it writes the connection (a reconnect replaces the earlier one and
its secret, under a new id), the sealed refresh token and `integration.connected`, with
ids and codes only. A reconnect never revokes the earlier token: Google's revoke drops
every grant of the project, the new one too (ADR-034 decision 10).

THE CALENDAR OF A TURN (`lookup`). A `connected` connection, read with the business's
zone; for a caller who may write to it (`writer`) the sealed token is read and opened in
memory and the adapter is made. A key that is missing on this machine, or a client that
is not configured: `not_set_up` (no booking, nothing marked). A secret that does not
open: the connection is marked `needs_reconnect`. `invalid_grant` from Google, seen by
the adapter: marked the same way, in a transaction of its own, by whichever process saw
it (`integration.needs_reconnect`). Nothing about a connection is cached across turns
except the access token, which `AccessTokens` keys by connection and credential.
"""

import asyncio
import hashlib
import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Literal

import httpx
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.credentials import (
    CredentialBinding,
    CredentialKeyring,
    CredentialsError,
    SealedCredential,
)
from aibos_api.core.errors import AppError
from aibos_api.core.settings import Settings
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.integrations.calendar_choice import StillChosen
from aibos_api.modules.integrations.calendar_port import CalendarError
from aibos_api.modules.integrations.google_calendar import (
    BACKOFF_SECONDS,
    AccessTokens,
    GoogleCalendar,
    GoogleConnection,
    Sleep,
)
from aibos_api.modules.integrations.google_oauth import (
    CALENDAR_SCOPES,
    GoogleOAuth,
    GoogleOAuthError,
    OAuthClient,
    code_challenge,
    new_state,
    new_verifier,
    state_hash,
)

__all__ = [
    "ATTEMPT_MINUTES",
    "CAPABILITIES",
    "PROVIDER",
    "REFRESH_PURPOSE",
    "VERIFIER_PURPOSE",
    "CheckCode",
    "Checked",
    "ConnectCode",
    "ConnectRefused",
    "Connected",
    "ConnectionView",
    "GoogleCalendars",
    "Lookup",
    "NotConnected",
    "Scope",
    "connection_status",
    "google_account",
]

_log = logging.getLogger(__name__)

type Scope = Callable[[], AbstractAsyncContextManager[AsyncSession]]

PROVIDER = "google_calendar"
REFRESH_PURPOSE = "google_calendar.refresh_token"
VERIFIER_PURPOSE = "google_calendar.pkce_verifier"
ATTEMPT_MINUTES = 10
# What she can do with it (IN-2, BB-7); cancel and move are not supported.
CAPABILITIES = ("check_availability", "create_booking")
LOCALES = frozenset({"he", "en"})
WRITERS = frozenset({Role.OWNER, Role.ADMINISTRATOR})
MAX_SCOPES = 16
CHECK_DAYS = 1
FAKE_CLIENT_ID = "fake-google-client"
FAKE_CLIENT_SECRET = "fake-google-client-secret"


class ConnectCode(StrEnum):
    """Why a connect was refused; nothing was stored. The web turns it into a notice."""

    NOT_SET_UP = "not_set_up"  # no Google client or no credentials key here
    UNKNOWN_STATE = "unknown_state"  # no attempt with this state the caller can see
    OTHER_USER = "other_user"  # another user's attempt (a forged link)
    USED = "used"
    EXPIRED = "expired"
    NOT_ALLOWED = "not_allowed"  # no longer an owner or an administrator
    CANCELLED = "cancelled"  # Google's `error=access_denied`
    GOOGLE_ERROR = "google_error"  # another `error`, or no code at all
    TOKEN_FAILED = "token_failed"  # the token endpoint refused or failed
    MISSING_SCOPE = "missing_scope"  # a calendar scope was unticked
    NO_REFRESH_TOKEN = "no_refresh_token"


class ConnectRefused(Exception):
    """A connect that stored nothing. `business_id` and `locale` are the attempt's,
    when one was found, so the web lands on the right card."""

    def __init__(
        self,
        code: ConnectCode,
        *,
        business_id: uuid.UUID | None = None,
        locale: str | None = None,
    ) -> None:
        super().__init__(code.value)
        self.code = code
        self.business_id = business_id
        self.locale = locale


class NotConnected(Exception):
    """The business has no Google Calendar connection."""

    code = "not_connected"

    def __init__(self) -> None:
        super().__init__(self.code)


class CheckCode(StrEnum):
    OK = "ok"
    INVALID_GRANT = "invalid_grant"  # expired or revoked: needs reconnect
    UNREADABLE = "unreadable"  # the stored secret does not open: needs reconnect
    UNAVAILABLE = "unavailable"  # Google did not answer: nothing marked


Status = Literal["connected", "needs_reconnect"]


@dataclass(frozen=True)
class ConnectionView:
    """The card's facts. No secret: there is none in the row."""

    id: uuid.UUID
    status: Status
    scopes: tuple[str, ...]
    capabilities: tuple[str, ...]
    account_email: str | None
    connected_at: datetime
    last_checked_at: datetime | None
    last_check_code: str | None


@dataclass(frozen=True)
class Connected:
    business_id: uuid.UUID
    locale: str
    connection: ConnectionView
    reconnected: bool


@dataclass(frozen=True)
class Checked:
    status: Status
    code: CheckCode


@dataclass(frozen=True)
class Lookup:
    """The Google calendar of a turn. `kind`: `connected` (with `calendar` for a
    writer), `needs_reconnect`, `not_set_up` (a connection this machine cannot use) or
    `none` (no connection)."""

    kind: Literal["connected", "needs_reconnect", "not_set_up", "none"]
    calendar: GoogleCalendar | None = None


_CONNECTION_COLUMNS = (
    "i.id, i.status, i.scopes, i.capabilities, i.account_email, i.connected_at, "
    "i.last_checked_at, i.last_check_code"
)


class GoogleCalendars:
    """What a process needs to reach Google for any business: the Web client, the
    machine's credentials key, one HTTP client and the access tokens in memory."""

    def __init__(
        self,
        *,
        http: httpx.AsyncClient,
        oauth_client: OAuthClient | None,
        keyring: CredentialKeyring,
        clock: Callable[[], datetime],
        sleep: Sleep = asyncio.sleep,
        backoff: tuple[float, ...] = BACKOFF_SECONDS,
    ) -> None:
        self._http = http
        self._clock = clock
        self._keyring = keyring
        self._sleep = sleep
        self._backoff = backoff
        self.oauth = (
            None
            if oauth_client is None
            else GoogleOAuth(http, oauth_client, clock=clock)
        )
        self.tokens = AccessTokens(clock)

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        http: httpx.AsyncClient,
        clock: Callable[[], datetime],
    ) -> "GoogleCalendars":
        client = None
        secret = settings.google_oauth_client_secret
        if (
            settings.google_oauth_client_id.strip()
            and secret.get_secret_value().strip()
        ):
            client = OAuthClient(
                client_id=settings.google_oauth_client_id.strip(),
                client_secret=secret,
                redirect_uri=settings.google_calendar_redirect_uri,
            )
        elif settings.google_calendar_fake:
            # The fake Google (local only, `Settings` refuses it elsewhere) needs no
            # real client: these two words are not secrets and reach no Google.
            client = OAuthClient(
                client_id=FAKE_CLIENT_ID,
                client_secret=SecretStr(FAKE_CLIENT_SECRET),
                redirect_uri=settings.google_calendar_redirect_uri,
            )
        return cls(
            http=http,
            oauth_client=client,
            keyring=CredentialKeyring.from_setting(settings.connection_credentials_key),
            clock=clock,
        )

    @property
    def configured(self) -> bool:
        """A Google client and a credentials key on this machine: connecting works."""
        return self.oauth is not None and self._keyring.configured

    # --- the card ---

    async def read(
        self, session: AsyncSession, business_id: uuid.UUID
    ) -> ConnectionView | None:
        """The business's connection as the caller's session sees it (any member)."""
        row = (
            await session.execute(
                text(
                    f"select {_CONNECTION_COLUMNS} from public.integrations i "
                    "where i.business_id = :b and i.provider = :p"
                ),
                {"b": business_id, "p": PROVIDER},
            )
        ).one_or_none()
        return None if row is None else _view(row)

    async def status(
        self, session: AsyncSession, business_id: uuid.UUID
    ) -> Status | None:
        view = await self.read(session, business_id)
        return None if view is None else view.status

    # --- connect ---

    async def start_connect(
        self, scope: Scope, business_id: uuid.UUID, *, locale: str
    ) -> str:
        """Store a new attempt and answer Google's authorization address. Raises
        `ConnectRefused(NOT_SET_UP)`, or `AppError` 404/403 from `require_role`."""
        if locale not in LOCALES:
            raise ValueError("locale is he or en")
        if self.oauth is None or not self._keyring.configured:
            raise ConnectRefused(ConnectCode.NOT_SET_UP)
        state, verifier = new_state(), new_verifier()
        attempt = uuid.uuid4()
        sealed = self._keyring.seal(
            CredentialBinding(business_id, attempt, VERIFIER_PURPOSE), verifier
        )
        async with scope() as session:
            await require_role(session, business_id, WRITERS)
            await session.execute(
                text(
                    "delete from public.integration_connect_attempts "
                    "where business_id = :b and provider = :p"
                ),
                {"b": business_id, "p": PROVIDER},
            )
            await session.execute(
                text(
                    "insert into public.integration_connect_attempts (id, business_id, "
                    "provider, state_hash, verifier_key_id, verifier_nonce, "
                    "verifier_ciphertext, return_locale, expires_at) values (:id, :b, "
                    ":p, :hash, :key_id, :nonce, :ciphertext, :locale, now() + "
                    f"interval '{ATTEMPT_MINUTES} minutes')"
                ),
                {
                    "id": attempt,
                    "b": business_id,
                    "p": PROVIDER,
                    "hash": state_hash(state),
                    "key_id": sealed.key_id,
                    "nonce": sealed.nonce,
                    "ciphertext": sealed.ciphertext,
                    "locale": locale,
                },
            )
        return self.oauth.authorization_url(
            state=state, challenge=code_challenge(verifier)
        )

    async def finish_connect(
        self,
        scope: Scope,
        *,
        state: str,
        code: str | None = None,
        error: str | None = None,
    ) -> Connected:
        """Google sent the browser back with `code` (or `error`) and `state`. Raises
        `ConnectRefused` with nothing stored (see the module docstring)."""
        if self.oauth is None or not self._keyring.configured:
            raise ConnectRefused(ConnectCode.NOT_SET_UP)
        attempt = await self._use_attempt(scope, state)
        business_id, locale = attempt["business_id"], attempt["locale"]

        def refused(why: ConnectCode) -> ConnectRefused:
            return ConnectRefused(why, business_id=business_id, locale=locale)

        if error is not None:
            raise refused(
                ConnectCode.CANCELLED
                if error == "access_denied"
                else ConnectCode.GOOGLE_ERROR
            )
        if not code:
            raise refused(ConnectCode.GOOGLE_ERROR)
        try:
            verifier = self._keyring.open(
                CredentialBinding(business_id, attempt["id"], VERIFIER_PURPOSE),
                attempt["sealed"],
            )
            grant = await self.oauth.exchange(code, verifier.get_secret_value())
        except (CredentialsError, GoogleOAuthError):
            raise refused(ConnectCode.TOKEN_FAILED) from None
        if not CALENDAR_SCOPES <= grant.scopes:
            raise refused(ConnectCode.MISSING_SCOPE)
        if grant.refresh_token is None:
            raise refused(ConnectCode.NO_REFRESH_TOKEN)
        connection_id = uuid.uuid4()
        sealed = self._keyring.seal(
            CredentialBinding(business_id, connection_id, REFRESH_PURPOSE),
            grant.refresh_token.get_secret_value(),
        )
        try:
            async with scope() as session:
                await require_role(session, business_id, WRITERS)
                earlier = await self._replace(
                    session,
                    business_id,
                    connection_id,
                    sorted(grant.scopes)[:MAX_SCOPES],
                    grant.email,
                    sealed,
                    attempt["id"],
                )
                view = await self.read(session, business_id)
        except AppError:
            raise refused(ConnectCode.NOT_ALLOWED) from None
        assert view is not None
        for gone in earlier:
            self.tokens.drop(gone)
        self.tokens.put(
            GoogleConnection(
                business_id,
                connection_id,
                _identity(sealed),
                grant.refresh_token,
                "UTC",
            ),
            grant.access,
        )
        return Connected(business_id, locale, view, reconnected=bool(earlier))

    async def _use_attempt(self, scope: Scope, state: str) -> dict[str, Any]:
        """Find the attempt by the state's hash, check it, mark it used and COMMIT."""
        async with scope() as session:
            row = (
                await session.execute(
                    text(
                        "select a.id, a.business_id, a.return_locale, "
                        "a.verifier_key_id, "
                        "a.verifier_nonce, a.verifier_ciphertext, "
                        "a.user_id = (select auth.uid()) as mine, "
                        "a.used_at is not null as used, "
                        "a.expires_at <= now() as expired "
                        "from public.integration_connect_attempts a "
                        "where a.state_hash = :hash and a.provider = :p"
                    ),
                    {"hash": state_hash(state), "p": PROVIDER},
                )
            ).one_or_none()
            if row is None:
                raise ConnectRefused(ConnectCode.UNKNOWN_STATE)

            def refused(why: ConnectCode) -> ConnectRefused:
                return ConnectRefused(
                    why, business_id=row.business_id, locale=row.return_locale
                )

            if not row.mine:
                raise refused(ConnectCode.OTHER_USER)
            try:
                await require_role(session, row.business_id, WRITERS)
            except AppError:
                raise refused(ConnectCode.NOT_ALLOWED) from None
            if row.used:
                raise refused(ConnectCode.USED)
            if row.expired:
                raise refused(ConnectCode.EXPIRED)
            # Single use is this one statement (review S2): of two callbacks that both
            # read the attempt as unused, the second waits for the first's row lock,
            # then matches nothing and is refused before it reaches Google.
            taken = (
                await session.execute(
                    text(
                        "update public.integration_connect_attempts "
                        "set used_at = now() where business_id = :b and id = :id "
                        "and used_at is null "
                        "and expires_at > now() returning id"
                    ),
                    {"b": row.business_id, "id": row.id},
                )
            ).scalar_one_or_none()
            if taken is None:
                raise refused(ConnectCode.USED)
        return {
            "id": row.id,
            "business_id": row.business_id,
            "locale": row.return_locale,
            "sealed": SealedCredential(
                row.verifier_key_id,
                bytes(row.verifier_nonce),
                bytes(row.verifier_ciphertext),
            ),
        }

    async def _replace(
        self,
        session: AsyncSession,
        business_id: uuid.UUID,
        connection_id: uuid.UUID,
        scopes: list[str],
        email: str | None,
        sealed: SealedCredential,
        attempt_id: uuid.UUID,
    ) -> list[uuid.UUID]:
        """The new connection and its secret in place of any earlier one (whose secret
        goes with it). Returns the earlier connection's id, if there was one."""
        earlier = (
            (
                await session.execute(
                    text(
                        "delete from public.integrations where business_id = :b "
                        "and provider = :p returning id"
                    ),
                    {"b": business_id, "p": PROVIDER},
                )
            )
            .scalars()
            .all()
        )
        await session.execute(
            text(
                "insert into public.integrations (id, business_id, provider, status, "
                "scopes, capabilities, account_email) values (:id, :b, :p, "
                "'connected', :scopes, :capabilities, :email)"
            ),
            {
                "id": connection_id,
                "b": business_id,
                "p": PROVIDER,
                "scopes": scopes,
                "capabilities": list(CAPABILITIES),
                "email": email,
            },
        )
        await session.execute(
            text(
                "insert into public.integration_credentials (business_id, "
                "integration_id, purpose, key_id, nonce, ciphertext) values (:b, :id, "
                ":purpose, :key_id, :nonce, :ciphertext)"
            ),
            {
                "b": business_id,
                "id": connection_id,
                "purpose": REFRESH_PURPOSE,
                "key_id": sealed.key_id,
                "nonce": sealed.nonce,
                "ciphertext": sealed.ciphertext,
            },
        )
        await session.execute(
            text(
                "delete from public.integration_connect_attempts "
                "where business_id = :b and id = :id"
            ),
            {"b": business_id, "id": attempt_id},
        )
        await record(
            session,
            business_id=business_id,
            action=AuditAction.INTEGRATION_CONNECTED,
            target_type=AuditTarget.INTEGRATION,
            target_id=connection_id,
            payload={"provider": PROVIDER, "reconnect": bool(earlier)},
        )
        return list(earlier)

    # --- check and disconnect ---

    async def check(self, scope: Scope, business_id: uuid.UUID) -> Checked:
        """The check ("בדיקת חיבור"): a live refresh and a one-day free/busy. Healthy:
        the last check is updated (and a connection marked earlier is connected again);
        `invalid_grant` or a secret that does not open: `needs_reconnect`; Google down:
        nothing marked, the answer is `unavailable`. Raises `NotConnected`,
        `ConnectRefused(NOT_SET_UP)`, or `AppError` 404/403."""
        if self.oauth is None or not self._keyring.configured:
            raise ConnectRefused(ConnectCode.NOT_SET_UP)
        async with scope() as session:
            await require_role(session, business_id, WRITERS)
            found = await self._stored(session, business_id)
        if found is None:
            raise NotConnected
        connection_id = found["id"]
        opened = self._open(business_id, found)
        code = CheckCode.UNREADABLE
        if opened is not None:
            refused: list[bool] = []

            async def note() -> None:
                refused.append(True)

            self.tokens.drop(connection_id)  # a live refresh, not a cached token
            calendar = self._adapter(opened, note)
            now = self._clock()
            try:
                await calendar.free_busy(now, now + timedelta(days=CHECK_DAYS))
                code = CheckCode.OK
            except CalendarError:
                code = CheckCode.INVALID_GRANT if refused else CheckCode.UNAVAILABLE
        reconnect = code in (CheckCode.INVALID_GRANT, CheckCode.UNREADABLE)
        status: Status
        async with scope() as session:
            before = (
                await session.execute(
                    text(
                        "select status from public.integrations "
                        "where business_id = :b and id = :id for update"
                    ),
                    {"b": business_id, "id": connection_id},
                )
            ).scalar_one_or_none()
            if before is None:
                raise NotConnected  # disconnected meanwhile
            status = (
                "needs_reconnect"
                if reconnect
                else "connected"
                if code is CheckCode.OK
                else before
            )
            await session.execute(
                text(
                    "update public.integrations set last_checked_at = now(), "
                    "last_check_code = :code, updated_at = now(), status = :status "
                    "where business_id = :b and id = :id"
                ),
                {
                    "code": code.value,
                    "status": status,
                    "b": business_id,
                    "id": connection_id,
                },
            )
            marked = reconnect and before == "connected"
            if marked:
                await _audit_reconnect(session, business_id, connection_id, code)
        if reconnect:
            self.tokens.drop(connection_id)
        if marked:
            _log_reconnect(business_id, connection_id, code)
        return Checked(status=status, code=code)

    async def disconnect(self, scope: Scope, business_id: uuid.UUID) -> bool:
        """ "ניתוק": the connection and its secret deleted, `integration.disconnected`,
        the access token dropped, then the refresh token revoked at Google, best effort
        and outside any transaction. Returns whether the revoke was confirmed. Raises
        `NotConnected` or `AppError` 404/403."""
        async with scope() as session:
            await require_role(session, business_id, WRITERS)
            found = await self._stored(session, business_id)
            if found is None:
                raise NotConnected
            await session.execute(
                text(
                    "delete from public.integrations "
                    "where business_id = :b and id = :id"
                ),
                {"b": business_id, "id": found["id"]},
            )
            await record(
                session,
                business_id=business_id,
                action=AuditAction.INTEGRATION_DISCONNECTED,
                target_type=AuditTarget.INTEGRATION,
                target_id=found["id"],
                payload={"provider": PROVIDER},
            )
        self.tokens.drop(found["id"])
        opened = self._open(business_id, found)
        if opened is None or self.oauth is None:
            return False
        return await self.oauth.revoke(opened.refresh_token)

    # --- the calendar of a turn ---

    async def lookup(
        self,
        scope: Scope,
        business_id: uuid.UUID,
        *,
        writer: bool,
        chosen: StillChosen | None = None,
    ) -> Lookup:
        """The business's Google calendar for one turn, read under `scope`. The secret
        is read only for a `writer` (an owner or an administrator in the playground, the
        job in the worker): the credentials table refuses anyone else anyway. `chosen`
        is what the calendar answers when asked whether the business still books in it
        (T354)."""
        async with scope() as session:
            row = (
                await session.execute(
                    text(
                        "select i.id, i.status from public.integrations i "
                        "where i.business_id = :b and i.provider = :p"
                    ),
                    {"b": business_id, "p": PROVIDER},
                )
            ).one_or_none()
            if row is None:
                return Lookup("none")
            if row.status != "connected":
                return Lookup("needs_reconnect")
            if not writer:
                return Lookup("connected")
            if not self.configured:
                return Lookup("not_set_up")
            found = await self._stored(session, business_id)
        if found is None:
            return Lookup("none")  # disconnected between the two reads
        opened = self._open(business_id, found)
        if opened is None:
            await self.mark_needs_reconnect(
                scope, business_id, found["id"], CheckCode.UNREADABLE
            )
            return Lookup("needs_reconnect")

        async def mark() -> None:
            await self.mark_needs_reconnect(
                scope, business_id, opened.connection_id, CheckCode.INVALID_GRANT
            )

        return Lookup("connected", self._adapter(opened, mark, chosen))

    async def mark_needs_reconnect(
        self,
        scope: Scope,
        business_id: uuid.UUID,
        connection_id: uuid.UUID,
        code: CheckCode,
    ) -> bool:
        """Mark the connection `needs_reconnect` in a short transaction of its own,
        under the caller's principal, with `integration.needs_reconnect` (codes only).
        True when this call changed it. The access token is dropped either way."""
        self.tokens.drop(connection_id)
        async with scope() as session:
            changed = (
                await session.execute(
                    text(
                        "update public.integrations set status = 'needs_reconnect', "
                        "updated_at = now() where business_id = :b and id = :id and "
                        "status = 'connected' returning id"
                    ),
                    {"b": business_id, "id": connection_id},
                )
            ).scalar_one_or_none()
            if changed is not None:
                await _audit_reconnect(session, business_id, connection_id, code)
        if changed is not None:
            _log_reconnect(business_id, connection_id, code)
        return changed is not None

    # --- inside ---

    async def _stored(
        self, session: AsyncSession, business_id: uuid.UUID
    ) -> dict[str, Any] | None:
        """The connection's id, its business's zone and its sealed refresh token (None
        for the token when the row is missing)."""
        row = (
            await session.execute(
                text(
                    "select i.id, b.time_zone, c.key_id, c.nonce, c.ciphertext "
                    "from public.integrations i "
                    "join public.businesses b on b.id = i.business_id "
                    "left join public.integration_credentials c on "
                    "c.business_id = i.business_id and c.integration_id = i.id "
                    "and c.purpose = :purpose "
                    "where i.business_id = :b and i.provider = :p"
                ),
                {"b": business_id, "p": PROVIDER, "purpose": REFRESH_PURPOSE},
            )
        ).one_or_none()
        if row is None:
            return None
        sealed = (
            None
            if row.key_id is None
            else SealedCredential(row.key_id, bytes(row.nonce), bytes(row.ciphertext))
        )
        return {"id": row.id, "time_zone": row.time_zone, "sealed": sealed}

    def _open(
        self, business_id: uuid.UUID, found: dict[str, Any]
    ) -> GoogleConnection | None:
        """The refresh token opened in memory, or None when it cannot be (no row, no
        key here, a wrong key or a moved row)."""
        sealed: SealedCredential | None = found["sealed"]
        if sealed is None:
            return None
        try:
            token = self._keyring.open(
                CredentialBinding(business_id, found["id"], REFRESH_PURPOSE), sealed
            )
        except CredentialsError:
            return None
        return GoogleConnection(
            business_id, found["id"], _identity(sealed), token, found["time_zone"]
        )

    def _adapter(
        self,
        connection: GoogleConnection,
        mark: Any,
        chosen: StillChosen | None = None,
    ) -> GoogleCalendar:
        assert self.oauth is not None
        return GoogleCalendar(
            self._http,
            self.oauth,
            self.tokens,
            connection,
            on_invalid_grant=mark,
            sleep=self._sleep,
            backoff=self._backoff,
            chosen=chosen,
        )


async def google_account(session: AsyncSession, business_id: uuid.UUID) -> str | None:
    """Which Google account is connected, whether or not it can be read now: a digest of
    its address and the business, the same after a reconnect of that account (T354).
    Never the address itself. None without a connection. A connection whose address
    Google did not give is known by its own id: no later one is taken for it."""
    row = (
        await session.execute(
            text(
                "select id, account_email from public.integrations "
                "where business_id = :b and provider = :p"
            ),
            {"b": business_id, "p": PROVIDER},
        )
    ).one_or_none()
    if row is None:
        return None
    who = str(row.id) if row.account_email is None else row.account_email
    named = f"google_account|{business_id}|{who.strip().casefold()}"
    return hashlib.sha256(named.encode()).hexdigest()


async def connection_status(
    session: AsyncSession, business_id: uuid.UUID
) -> Status | None:
    """The business's Google Calendar connection's status as the caller's session sees
    it, or None: what the publish gate `calendar` reads (T303, Q3). No secret, no
    Google call."""
    status: Status | None = (
        await session.execute(
            text(
                "select status from public.integrations "
                "where business_id = :b and provider = :p"
            ),
            {"b": business_id, "p": PROVIDER},
        )
    ).scalar_one_or_none()
    return status


def _identity(sealed: SealedCredential) -> bytes:
    return sealed.key_id.encode() + b"|" + sealed.nonce


def _view(row: Any) -> ConnectionView:
    return ConnectionView(
        id=row.id,
        status=row.status,
        scopes=tuple(row.scopes),
        capabilities=tuple(row.capabilities),
        account_email=row.account_email,
        connected_at=row.connected_at,
        last_checked_at=row.last_checked_at,
        last_check_code=row.last_check_code,
    )


def _log_reconnect(
    business_id: uuid.UUID, connection_id: uuid.UUID, code: CheckCode
) -> None:
    """The warning an operator sees when a connection was marked: ids, a code."""
    _log.warning(
        "calendar connection needs reconnect",
        extra={
            "fields": {
                "business_id": str(business_id),
                "connection_id": str(connection_id),
                "code": code.value,
            }
        },
    )


async def _audit_reconnect(
    session: AsyncSession,
    business_id: uuid.UUID,
    connection_id: uuid.UUID,
    code: CheckCode,
) -> None:
    await record(
        session,
        business_id=business_id,
        action=AuditAction.INTEGRATION_NEEDS_RECONNECT,
        target_type=AuditTarget.INTEGRATION,
        target_id=connection_id,
        payload={"provider": PROVIDER, "code": code.value},
    )

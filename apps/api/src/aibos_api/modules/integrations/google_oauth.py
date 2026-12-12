"""Google's OAuth for the calendar connection (T303, ADR-034): the authorization
address, the code exchange, the refresh and the revoke. Plain HTTP through an
injected `httpx.AsyncClient`, so the fake Google (`fake_google.py`) serves every test
and no test reaches Google. Facts: `docs/references/google-calendar.md` (verified
2026-12-12).

WHAT IS ASKED. The two calendar scopes (`calendar.events.freebusy` for free/busy,
`calendar.events.owned` for insert and get: neither covers both calls) and `openid
email` for the connected address (owner's Q2). `access_type=offline` and
`prompt=consent`, so every connect returns a refresh token; a random `state` (only its
SHA-256 is stored); PKCE S256 sent together with the client secret (ADR-034 decision 4).
No `include_granted_scopes`, so the sign-in grants never mix in.

WHAT IS TRUSTED. The token answer's `scope` says what the owner granted (granular
consent lets her untick one); the caller checks it. The address is the ID token's
`email` claim, read without a signature check because the token came straight from
Google's token endpoint over TLS with our secret (OpenID Connect page); the ID token is
not kept or passed on.

NOTHING SECRET IS SHOWN. Tokens, codes, verifiers and the client secret travel in
request BODIES only (never a URL, which a library may log), come back as `SecretStr`,
and an error carries its code only (`GoogleOAuthError`), never Google's text.
"""

import base64
import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from pydantic import SecretStr

__all__ = [
    "AUTHORIZATION_ENDPOINT",
    "CALENDAR_SCOPES",
    "REQUESTED_SCOPES",
    "REVOKE_ENDPOINT",
    "SCOPE_EVENTS_OWNED",
    "SCOPE_FREEBUSY",
    "TOKEN_ENDPOINT",
    "AccessToken",
    "GoogleOAuth",
    "GoogleOAuthError",
    "OAuthClient",
    "OAuthCode",
    "TokenGrant",
    "code_challenge",
    "new_state",
    "new_verifier",
    "state_hash",
]

AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
SCOPE_FREEBUSY = "https://www.googleapis.com/auth/calendar.events.freebusy"
SCOPE_EVENTS_OWNED = "https://www.googleapis.com/auth/calendar.events.owned"
# Both are needed: a grant that lacks one is refused (granular consent).
CALENDAR_SCOPES = frozenset({SCOPE_FREEBUSY, SCOPE_EVENTS_OWNED})
REQUESTED_SCOPES = (SCOPE_FREEBUSY, SCOPE_EVENTS_OWNED, "openid", "email")
# An access token is used until this long before Google said it expires.
EXPIRY_MARGIN = timedelta(seconds=60)
MAX_EMAIL = 320


class OAuthCode(StrEnum):
    INVALID_GRANT = "invalid_grant"  # a refresh token expired or revoked; a bad code
    REFUSED = "refused"  # another 4xx: a wrong client, a redirect mismatch
    UNAVAILABLE = "unavailable"  # no answer, a 5xx, a timeout, an answer we cannot read


class GoogleOAuthError(Exception):
    """What this module raises. The message is the code, never Google's text."""

    def __init__(self, code: OAuthCode) -> None:
        super().__init__(code.value)
        self.code = code


@dataclass(frozen=True)
class OAuthClient:
    """The calendar's own Web client (ADR-034 decision 1)."""

    client_id: str
    client_secret: SecretStr = field(repr=False)
    redirect_uri: str


@dataclass(frozen=True)
class AccessToken:
    token: SecretStr = field(repr=False)
    expires_at: datetime


@dataclass(frozen=True)
class TokenGrant:
    """Google's answer to the code exchange. `scopes` are what it says was granted."""

    access: AccessToken
    refresh_token: SecretStr | None = field(repr=False)
    scopes: frozenset[str]
    email: str | None


def new_state() -> str:
    """A random `state`: 32 bytes, base64url. Only its hash is stored."""
    return secrets.token_urlsafe(32)


def state_hash(state: str) -> bytes:
    return hashlib.sha256(state.encode()).digest()


def new_verifier() -> str:
    """A PKCE verifier: 64 unreserved characters (43 to 128 allowed)."""
    return secrets.token_urlsafe(48)


def code_challenge(verifier: str) -> str:
    """S256: base64url of the verifier's SHA-256, no padding."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


class GoogleOAuth:
    """The four OAuth calls of the connection, for one Web client."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        client: OAuthClient,
        *,
        clock: Callable[[], datetime],
    ) -> None:
        self._http = http
        self._client = client
        self._clock = clock

    @property
    def redirect_uri(self) -> str:
        return self._client.redirect_uri

    def authorization_url(self, *, state: str, challenge: str) -> str:
        query = {
            "client_id": self._client.client_id,
            "redirect_uri": self._client.redirect_uri,
            "response_type": "code",
            "scope": " ".join(REQUESTED_SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return f"{AUTHORIZATION_ENDPOINT}?{urlencode(query)}"

    async def exchange(self, code: str, verifier: str) -> TokenGrant:
        """The code for tokens, server-side. Raises `GoogleOAuthError`."""
        body = await self._token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": self._client.redirect_uri,
            }
        )
        access = self._access(body)
        refresh = body.get("refresh_token")
        scope = body.get("scope")
        return TokenGrant(
            access=access,
            refresh_token=SecretStr(refresh)
            if isinstance(refresh, str) and refresh
            else None,
            scopes=frozenset(scope.split()) if isinstance(scope, str) else frozenset(),
            email=_email(body.get("id_token")),
        )

    async def refresh(self, refresh_token: SecretStr) -> AccessToken:
        """A new access token. The answer holds no new refresh token: the stored one
        stays. Raises `GoogleOAuthError` (`INVALID_GRANT`: expired or revoked)."""
        body = await self._token(
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token.get_secret_value(),
            }
        )
        return self._access(body)

    async def revoke(self, token: SecretStr) -> bool:
        """Best effort: True when Google answered 200. Never raises."""
        try:
            answer = await self._http.post(
                REVOKE_ENDPOINT, data={"token": token.get_secret_value()}
            )
        except httpx.HTTPError:
            return False
        return answer.status_code == 200

    # --- inside ---

    async def _token(self, form: dict[str, str]) -> dict[str, Any]:
        data = {
            "client_id": self._client.client_id,
            "client_secret": self._client.client_secret.get_secret_value(),
            **form,
        }
        try:
            answer = await self._http.post(TOKEN_ENDPOINT, data=data)
        except httpx.HTTPError:
            raise GoogleOAuthError(OAuthCode.UNAVAILABLE) from None
        body = _json(answer)
        if answer.status_code == 200 and body is not None:
            return body
        if 400 <= answer.status_code < 500:
            error = None if body is None else body.get("error")
            if error == "invalid_grant":
                raise GoogleOAuthError(OAuthCode.INVALID_GRANT)
            raise GoogleOAuthError(OAuthCode.REFUSED)
        raise GoogleOAuthError(OAuthCode.UNAVAILABLE)

    def _access(self, body: dict[str, Any]) -> AccessToken:
        token, lifetime = body.get("access_token"), body.get("expires_in")
        if not isinstance(token, str) or not token:
            raise GoogleOAuthError(OAuthCode.UNAVAILABLE)
        seconds = lifetime if isinstance(lifetime, int) and lifetime > 0 else 0
        expires = self._clock() + timedelta(seconds=seconds) - EXPIRY_MARGIN
        return AccessToken(SecretStr(token), expires)


def _json(answer: httpx.Response) -> dict[str, Any] | None:
    try:
        body = answer.json()
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def _email(id_token: object) -> str | None:
    """The `email` claim of an ID token that came straight from the token endpoint (no
    signature check: OpenID Connect allows it there). Anything odd is no address."""
    if not isinstance(id_token, str):
        return None
    try:
        claims = jwt.decode(id_token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return None
    email = claims.get("email")
    if isinstance(email, str) and 3 <= len(email) <= MAX_EMAIL and "@" in email:
        return email
    return None

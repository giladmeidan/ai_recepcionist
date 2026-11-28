"""The access-token check: private to identity. Nothing here touches the database.

A Supabase access token is accepted only if every check below passes; the first failure
raises `TokenInvalid`, and the service turns every `TokenInvalid` into the same 401.

- Only `ES256` is accepted, and the list is ours, never the token's. An HS256 token (the
  local `ANON_KEY` is one, signed with a shared secret anyone on the stack knows) and
  `alg: none` are refused on the header, before any key is looked up.
- The public key comes from the `kid` in the header, out of the keys Auth publishes
  (`KeySource`). An unknown `kid` is refused; it cannot make us fetch more than once per
  cooldown.
- Signature, `exp`, `iat` and `nbf` (with a small leeway), `aud`, `iss` and the presence
  of `exp`, `iat`, `sub`, `aud` and `iss` are checked by PyJWT.
- Then `role` must be `authenticated`, `is_anonymous` must not be true and `sub` must be
  a UUID.

The result carries only an allowlist of the verified claims. `user_metadata` is never
among them: the user can edit it, so no policy may read it through `auth.jwt()`.

`KeySource.signing_key` blocks (it may fetch over the network), so the service calls the
whole check in a thread.
"""

import re
import time
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

import jwt
from jwt import PyJWKClient

ALGORITHM = "ES256"
AUDIENCE = "authenticated"
# How far a clock may differ and the token still counts. The Docker Desktop VM's clock
# and the host's can be a few seconds apart, so a token issued a moment ago can look as
# if it was issued in the future (PyJWT checks `iat`). Short, so an expired token is not
# usable for long.
LEEWAY_SECONDS = 10
# A real token is about 1 to 2 KB. Anything larger is refused before any other work.
MAX_TOKEN_CHARS = 16 * 1024
MAX_KID_CHARS = 128
# Verified claims that may reach the database context (and nothing else).
CLAIM_ALLOWLIST = (
    "aud",
    "exp",
    "iat",
    "iss",
    "role",
    "email",
    "phone",
    "session_id",
    "aal",
    "amr",
    "is_anonymous",
    "app_metadata",
)
_REQUIRED_CLAIMS = ["exp", "iat", "sub", "aud", "iss"]
_TOKEN_SHAPE = re.compile(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")

JWKS_TIMEOUT_SECONDS = 3.0
# An unknown `kid` makes the client fetch the key set again, but only once per this
# many seconds, however many forged `kid`s arrive.
REFETCH_COOLDOWN_SECONDS = 30.0
# After a failed fetch, no new fetch for this long: with Auth down, requests fail fast
# instead of each waiting for a timeout in a thread.
FAILED_FETCH_BACKOFF_SECONDS = 5.0


class TokenInvalid(Exception):
    """The token must not be trusted. `reason` is a class-like name that is safe to log
    (never part of the token, never the exception text)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class KeysUnavailable(Exception):
    """The keys that check tokens could not be fetched, so nothing can be said about
    the token. Not the caller's fault: the service answers 503, not 401."""


class KeySource(Protocol):
    """Where public keys come from. Blocking. Raises `TokenInvalid` for an unknown `kid`
    and `KeysUnavailable` when the keys cannot be fetched."""

    def signing_key(self, kid: str) -> Any: ...


class _Client(PyJWKClient):
    """`PyJWKClient` that remembers a failed fetch and then refuses to try again for a
    few seconds."""

    failed_at: float | None = None

    def fetch_data(self) -> Any:
        failed = self.failed_at
        if (
            failed is not None
            and time.monotonic() - failed < FAILED_FETCH_BACKOFF_SECONDS
        ):
            raise jwt.PyJWKClientConnectionError("recent fetch failed")
        try:
            data = super().fetch_data()
        except jwt.PyJWKClientConnectionError:
            self.failed_at = time.monotonic()
            raise
        self.failed_at = None
        return data


class JwksKeySource:
    """The real key source: the JWKS URL of Supabase Auth, through PyJWT's client.

    The key set is cached for `lifespan_seconds`. A `kid` that is not in it makes the
    client fetch again, but only once per `cooldown_seconds` (PyJWT 2.15's
    `cooldown_duration`). The fetch has a timeout and follows no redirect.
    """

    cooldown_seconds = REFETCH_COOLDOWN_SECONDS

    def __init__(self, jwks_url: str, *, lifespan_seconds: float = 300.0) -> None:
        self._client = _Client(
            jwks_url,
            cache_jwk_set=True,
            lifespan=lifespan_seconds,
            timeout=JWKS_TIMEOUT_SECONDS,
            cooldown_duration=self.cooldown_seconds,
        )

    def signing_key(self, kid: str) -> Any:
        try:
            return self._client.get_signing_key(kid).key
        except (jwt.PyJWKClientConnectionError, jwt.PyJWKSetError):
            raise KeysUnavailable from None
        except jwt.PyJWKClientError:
            raise TokenInvalid("UnknownKeyId") from None


@dataclass(frozen=True)
class VerifiedToken:
    user_id: UUID
    claims: dict[str, Any]


@dataclass(frozen=True)
class TokenVerifier:
    issuer: str
    keys: KeySource

    def verify(self, token: str) -> VerifiedToken:
        """Check `token` completely, or raise `TokenInvalid` or `KeysUnavailable`."""
        if (
            len(token) > MAX_TOKEN_CHARS
            or not token.isascii()
            or not _TOKEN_SHAPE.fullmatch(token)
        ):
            raise TokenInvalid("MalformedToken")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise TokenInvalid(type(exc).__name__) from None
        if header.get("alg") != ALGORITHM:
            raise TokenInvalid("WrongAlgorithm")
        kid = header.get("kid")
        if not isinstance(kid, str) or not 0 < len(kid) <= MAX_KID_CHARS:
            raise TokenInvalid("MissingKeyId")
        key = self.keys.signing_key(kid)
        try:
            payload = jwt.decode(
                token,
                key,
                algorithms=[ALGORITHM],  # ours, never the token's
                audience=AUDIENCE,
                issuer=self.issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": _REQUIRED_CLAIMS, "strict_aud": True},
            )
        except jwt.PyJWTError as exc:
            raise TokenInvalid(type(exc).__name__) from None
        if payload.get("role") != AUDIENCE:
            raise TokenInvalid("WrongRole")
        if payload.get("is_anonymous") not in (None, False):
            raise TokenInvalid("AnonymousUser")
        sub = payload["sub"]
        try:
            user_id = UUID(sub)
        except (ValueError, TypeError, AttributeError):
            raise TokenInvalid("BadSubject") from None
        if (
            len(sub) != 36
        ):  # `UUID` also accepts braces, a `urn:uuid:` prefix, no dashes
            raise TokenInvalid("BadSubject")
        claims = {name: payload[name] for name in CLAIM_ALLOWLIST if name in payload}
        return VerifiedToken(user_id=user_id, claims=claims)

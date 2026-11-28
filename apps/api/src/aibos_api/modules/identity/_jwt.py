"""The access-token check: private to identity. Nothing here touches the database.

A Supabase access token is accepted only if every check below passes; the first failure
raises `TokenInvalid`, and the service turns every `TokenInvalid` into the same 401.

- Only `ES256` is accepted, and the list is ours, never the token's. An HS256 token (the
  local `ANON_KEY` is one, signed with a shared secret anyone on the stack knows) and
  `alg: none` are refused on the header, before any key is looked up.
- The public key comes from the `kid` in the header, out of the keys Auth publishes
  (`KeySource`). An unknown `kid` is refused; it cannot make us fetch more than once per
  cooldown.
  While Auth is down a known `kid` is served from our copy for up to
  `KEY_MAX_STALE_SECONDS`, then refused (503) until Auth is back. To make the API stop
  trusting its copy at once, restart it; lookups then fail closed until Auth answers.
- Signature, `exp`, `iat` and `nbf` (with a small leeway), `aud`, `iss` and the presence
  of `exp`, `iat`, `sub`, `aud` and `iss` are checked by PyJWT.
- Then `role` must be `authenticated`, `is_anonymous` must not be true and `sub` must be
  a UUID.

The result carries only an allowlist of the verified claims. `user_metadata` is never
among them: the user can edit it, so no policy may read it through `auth.jwt()`.

`KeySource.signing_key` blocks (it may fetch over the network), so the service calls the
whole check in a thread.
"""

import json
import logging
import re
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

import jwt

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

# One socket operation (connect, or waiting for the next bytes) may take this long.
JWKS_TIMEOUT_SECONDS = 2.0
# The whole fetch, however slowly the bytes arrive, ends within this (plus at most one
# socket operation). A real key set is under 1 KB.
JWKS_FETCH_DEADLINE_SECONDS = 3.0
MAX_JWKS_BYTES = 64 * 1024
# How long fetched keys are served without asking again.
KEY_LIFETIME_SECONDS = 300.0
# While Auth cannot be reached, a known key is still served from the copy, but only
# until the copy is this old. One token lifetime (`jwt_expiry`, 3600 s locally): every
# token minted before the outage has expired by then, so a longer cap buys nothing and
# only widens the window in which a revoked key is still trusted. See `JwksKeySource`.
KEY_MAX_STALE_SECONDS = 3600.0
# An unknown `kid` makes us fetch the key set again, but only once per this many
# seconds, however many forged `kid`s arrive.
REFETCH_COOLDOWN_SECONDS = 30.0
# After a failed fetch (any failure), no new fetch for this long: with Auth down or
# broken, requests fail fast instead of each waiting in a thread.
FAILED_FETCH_BACKOFF_SECONDS = 5.0

_log = logging.getLogger("aibos_api.identity")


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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


@dataclass(frozen=True)
class _KeySet:
    keys: dict[str, Any]
    fetched_at: float  # the monotonic clock: lifetime, cooldown and back-off use it
    fetched_wall: float  # the wall clock: only the cap also looks at it


class _NoUsableKeys(Exception):
    """Auth answered with a well-formed key set that holds no usable ES256 key. That is
    Auth's answer, not an outage: an old copy must not outlive it."""


class JwksKeySource:
    """The real key source: the JWKS URL of Supabase Auth.

    - Known `kid`s are answered from our own copy of the key set, without waiting on
      anything, for `KEY_LIFETIME_SECONDS`.
    - Past that, with Auth down, a known `kid` is still served from the copy until the
      copy is `KEY_MAX_STALE_SECONDS` old (stale-if-error); see "Stale keys" below.
    - An unknown `kid` may make one refetch per `REFETCH_COOLDOWN_SECONDS`; at most one
      fetch runs at a time, and a caller that finds one running does not wait (503).
    - Any failure (refused, timed out, reset, not JSON, not an object, no usable ES256
      key, too large) is the same `KeysUnavailable`, and no new fetch starts for
      `FAILED_FETCH_BACKOFF_SECONDS`. Failure text is never kept: PyJWT's and urllib's
      messages carry the URL.
    - The fetch has a per-operation timeout, a total deadline, a size cap and follows no
      redirect.

    Stale keys (T030). Once the copy is older than `KEY_LIFETIME_SECONDS`, the first
    caller with a known `kid` that finds no fetch running and no back-off active tries
    to refresh. If that works, the copy is replaced whole (a key Auth no longer
    publishes stops working on the next lookup). If it fails, or a fetch is running, or
    the back-off is active, the caller is served from the stale copy at once and one
    warning is logged (the copy's age in whole seconds; no URL, `kid` or token). An
    unknown `kid` is never served from a stale copy, and a copy older than
    `KEY_MAX_STALE_SECONDS` is never served: both take the refresh path, and a failure
    there is `KeysUnavailable`.

    "Auth is down" means a failed transport, a timeout, a too-large or garbled body (not
    JSON, not an object, no `keys` list). An answer that is a well-formed key set with
    no usable ES256 key is Auth's own answer: a stale copy is then dropped, not served,
    and the lookup is a 503 with the back-off, never a 401.

    The cap is measured by the larger of the monotonic age and the wall-clock age of the
    copy, because the monotonic clock stops while the host sleeps. A lookup that is
    turned away because a fetch is running re-reads the copy first, so if that fetch
    has already replaced it, the answer comes from the new copy; lookups that come in
    while that fetch is still running can still get the old copy.

    Why serving them is safe enough. Rotating a key is not the threat: Supabase keeps a
    rotated key in the "previously used" state and still trusts it, so tokens signed
    with it stay valid until they expire. Only revoking a key removes it from the JWKS,
    and the advice is to revoke after the tokens have expired, or sooner in an
    emergency. The real threat is a compromised key that is revoked while our API cannot
    reach Auth: the attacker can mint a token with any `iat` and `exp`, so only the cap
    bounds it, and the revocation can take up to `KEY_MAX_STALE_SECONDS` to reach us.
    Whoever holds a stolen key has a reason to cause that outage on purpose, not only
    to wait for it by chance.
    The cap is one token lifetime (`jwt_expiry`, 3600 s locally). With Auth down nobody
    can sign in or refresh, and every token that exists was minted before the outage, so
    a longer cap buys nothing and a shorter one fails users whose tokens are still
    valid. Before Phase 5 Auth and the API run on one laptop, so the exposure is small.
    The cap must be re-checked, and re-decided, when the hosted JWKS arrives (the path
    to Auth then crosses a network).

    The operator's lever: restarting the API drops the in-memory copy, so every key
    lookup fails closed (503) until Auth is reachable again.

    Known cost, accepted: there is no background refresh. The one caller per back-off
    cycle that refreshes does the fetch itself, so when Auth is stalled (slow, not
    refusing) that caller can run into the 4 s verify deadline and get 503.

    `fetch` (returns the response body), `clock` and `wall_clock` are for tests.
    """

    def __init__(
        self,
        jwks_url: str,
        *,
        fetch: Callable[[], bytes] | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self._url = jwks_url
        self._fetch = fetch or self._fetch_over_http
        self._clock = clock
        self._wall_clock = wall_clock
        self._keys: _KeySet | None = None  # replaced whole, never edited
        self._failed_at: float | None = None
        self._flight = threading.Lock()  # held while a fetch runs

    def signing_key(self, kid: str) -> Any:
        now = self._clock()
        current = self._keys
        if current is not None:
            age = now - current.fetched_at
            if age < KEY_LIFETIME_SECONDS:
                key = current.keys.get(kid)
                if key is not None:
                    return key
                if age < REFETCH_COOLDOWN_SECONDS:
                    raise TokenInvalid("UnknownKeyId")
                return self._refresh(kid, wait=False)
            if self._stale_age(current, now) < KEY_MAX_STALE_SECONDS and (
                kid in current.keys
            ):
                return self._refresh_or_serve_stale(kid, current)
        return self._refresh(kid, wait=True)

    def _stale_age(self, copy: _KeySet, now: float) -> float:
        """The age the cap is measured by: the larger of the monotonic age and the wall
        clock age. The monotonic clock stops while the host sleeps (macOS, Linux), which
        would stretch the cap; a wall clock that jumps forward only shortens it, and one
        that runs backwards changes nothing."""
        return max(now - copy.fetched_at, self._wall_clock() - copy.fetched_wall)

    def _refresh_or_serve_stale(self, kid: str, stale: _KeySet) -> Any:
        """A known key in a copy past its lifetime and under the cap. This caller tries
        to refresh, but never waits: if a fetch is running, the back-off is active or
        the fetch fails, it is served from the stale copy at once. A fetch that works
        replaces the copy whole, so the answer then comes from the new copy only (a key
        Auth no longer publishes is refused with `TokenInvalid`)."""
        try:
            return self._refresh(kid, wait=False)
        except KeysUnavailable:
            latest = self._keys
            if latest is None:  # Auth said "no usable key": nothing is served
                raise
            if latest is not stale:
                # A fetch finished while this caller was turned away: answer from that
                # copy only, as if this caller had come a moment later.
                key = latest.keys.get(kid)
                if key is None:
                    raise TokenInvalid("UnknownKeyId") from None
                return key
            age = self._stale_age(stale, self._clock())
            key = stale.keys.get(kid)
            if key is None or age >= KEY_MAX_STALE_SECONDS:  # the fetch took us past it
                raise
            _log.warning(
                "token keys served stale", extra={"fields": {"age_seconds": int(age)}}
            )
            return key

    def _refresh(self, kid: str, *, wait: bool) -> Any:
        if not self._flight.acquire(
            blocking=wait,
            timeout=JWKS_FETCH_DEADLINE_SECONDS + JWKS_TIMEOUT_SECONDS if wait else -1,
        ):
            raise KeysUnavailable  # a fetch is running; do not queue behind it
        try:
            now = self._clock()
            current = self._keys  # another caller may have fetched while we waited
            if current is not None and now - current.fetched_at < KEY_LIFETIME_SECONDS:
                key = current.keys.get(kid)
                if key is not None:
                    return key
                if now - current.fetched_at < REFETCH_COOLDOWN_SECONDS:
                    raise TokenInvalid("UnknownKeyId")
            failed = self._failed_at
            if failed is not None and now - failed < FAILED_FETCH_BACKOFF_SECONDS:
                raise KeysUnavailable
            try:
                keys = _parse_key_set(self._fetch())
            except Exception as exc:  # noqa: BLE001 - all failures are one 503
                self._failed_at = self._clock()
                kept = self._keys
                if (
                    isinstance(exc, _NoUsableKeys)
                    and kept is not None
                    and self._clock() - kept.fetched_at >= KEY_LIFETIME_SECONDS
                ):
                    self._keys = None  # Auth answered: the old copy is not served
                _log.warning(
                    "token keys fetch failed",
                    extra={"fields": {"error": type(exc).__name__}},
                )
                raise KeysUnavailable from None
            self._failed_at = None
            self._keys = _KeySet(keys, self._clock(), self._wall_clock())
            key = keys.get(kid)
            if key is None:
                raise TokenInvalid("UnknownKeyId")
            return key
        finally:
            self._flight.release()

    def _fetch_over_http(self) -> bytes:
        deadline = time.monotonic() + JWKS_FETCH_DEADLINE_SECONDS
        opener = urllib.request.build_opener(_NoRedirect)
        request = urllib.request.Request(
            self._url, headers={"Accept": "application/json"}
        )
        body = bytearray()
        with opener.open(request, timeout=JWKS_TIMEOUT_SECONDS) as response:
            while chunk := response.read1(4096):  # one socket read at a time
                body += chunk
                if len(body) > MAX_JWKS_BYTES:
                    raise ValueError("key set too large")
                if time.monotonic() > deadline:
                    raise TimeoutError("key set fetch took too long")
        return bytes(body)


def _parse_key_set(body: bytes) -> dict[str, Any]:
    """`kid` to public key for the usable ES256 keys. Raises `_NoUsableKeys` for a key
    set that is well-formed but holds none, and anything else for a body that is not
    a key set (not JSON, not an object, no `keys` list)."""
    document = json.loads(body)
    if not isinstance(document, dict):
        raise TypeError("not a JSON object")
    members = document.get("keys")
    if not isinstance(members, list):
        raise TypeError("no keys list")
    if not members:
        raise _NoUsableKeys
    try:
        jwk_set = jwt.PyJWKSet.from_dict(document)
    except jwt.PyJWKSetError:  # members, but none that PyJWT can use
        raise _NoUsableKeys from None
    keys: dict[str, Any] = {}
    for jwk in jwk_set.keys:
        if (
            isinstance(jwk.key_id, str)
            and jwk.public_key_use in (None, "sig")
            and jwk.algorithm_name == ALGORITHM
        ):
            keys[jwk.key_id] = jwk.key
    if not keys:
        raise _NoUsableKeys
    return keys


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
        # The shape allows only ASCII, so a non-ASCII token is refused here too.
        if len(token) > MAX_TOKEN_CHARS or not _TOKEN_SHAPE.fullmatch(token):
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
        # Absent or exactly `false`. `true`, a number (`0 == False` in Python) or any
        # other value is refused.
        if payload.get("is_anonymous", False) is not False:
            raise TokenInvalid("AnonymousUser")
        sub = payload["sub"]
        try:
            user_id = UUID(sub)
        except (ValueError, TypeError, AttributeError):
            raise TokenInvalid("BadSubject") from None
        if str(user_id) != sub:  # only the canonical lower-case form Auth emits
            raise TokenInvalid("BadSubject")
        claims = {name: payload[name] for name in CLAIM_ALLOWLIST if name in payload}
        return VerifiedToken(user_id=user_id, claims=claims)

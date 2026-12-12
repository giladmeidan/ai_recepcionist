"""The webhook's two secrets, checked in constant time (ADR-031 decision 2, ADR-032
decision 7).

The platform's Meta app has one app secret and one verify token. Both are settings,
never database rows. A POST is trusted only when `X-Hub-Signature-256` is `sha256=` and
the hex HMAC-SHA256 of the RAW request bytes under the app secret, checked before the
body is parsed: parsing first would let a forged body choose what is read. A GET
handshake is trusted only when the token matches. Neither function raises on a bad
input: a missing, malformed or wrong value is `False`."""

import hashlib
import hmac

__all__ = ["sign", "verify_signature", "verify_token_matches"]

_PREFIX = "sha256="


def sign(app_secret: str, body: bytes) -> str:
    """The header value Meta sends for `body`. The simulator and the tests use it."""
    digest = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return _PREFIX + digest


def verify_signature(app_secret: str, body: bytes, header: str | None) -> bool:
    """True only for the exact signature of `body`. An empty secret verifies nothing: a
    process with no secret refuses every POST instead of accepting every one."""
    if not app_secret or not header:
        return False
    return hmac.compare_digest(header.encode(), sign(app_secret, body).encode())


def verify_token_matches(expected: str, given: str | None) -> bool:
    """The GET handshake's `hub.verify_token`. An empty token matches nothing."""
    if not expected or given is None:
        return False
    return hmac.compare_digest(given.encode(), expected.encode())

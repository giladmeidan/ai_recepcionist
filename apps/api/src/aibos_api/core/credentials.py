"""Connection credentials at rest (ADR-033): AES-256-GCM, bound to their row.

A secret that belongs to one business's connection (a Google refresh token, a PKCE
verifier; T318's WhatsApp token) is sealed here and kept by its caller as three values:
the key id, the 12-byte nonce and the ciphertext with its 16-byte tag. The associated
data is `aibos-credential/v1|<business_id>|<connection_id>|<purpose>`, so a ciphertext
copied to another business, connection or purpose fails its tag and does not open.

The key is the setting `CONNECTION_CREDENTIALS_KEY`: one or two entries
`<key_id>:<32 bytes, base64url>`, comma-separated. The first seals and opens; the
second, the previous key after a rotation, only opens. `make up` makes one per machine.

What a caller gets back:

- `CredentialsNotConfigured` (`not_configured`): this machine has no key. Connecting is
  "not set up on this machine".
- `CredentialUnreadable` (`unreadable`): no configured key and binding opens it (a key
  id that is not configured, a wrong key, a moved or altered row). The caller marks the
  connection `needs_reconnect` and goes on; never a crash, never a retry.

Nothing secret is ever in an exception's text, a repr or a log line: errors carry their
code only, a sealed value shows its key id only, and an opened one is a `SecretStr`.

`core` imports no module (contract "core imports no module"); the caller owns the table.
"""

import base64
import binascii
import re
import secrets
import uuid
from dataclasses import dataclass, field

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr

AAD_VERSION = "aibos-credential/v1"
KEY_BYTES = 32
NONCE_BYTES = 12
TAG_BYTES = 16
# At most the current key and the previous one (ADR-033 decision 5).
MAX_KEYS = 2
# A key id is written into every row (`key_id`), so it is short and plain.
_KEY_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")
# 32 bytes in base64url: 43 characters, with or without the one `=` of padding.
_KEY_MATERIAL = re.compile(r"[A-Za-z0-9_-]{43}=?")
# A fixed name such as `google_calendar.refresh_token`: `<owner>.<what>`.
_PURPOSE = re.compile(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*")
MAX_PURPOSE = 64


class CredentialsError(Exception):
    """A credentials failure, carrying a stable code and nothing else."""

    code = "credentials_error"

    def __init__(self) -> None:
        super().__init__(self.code)

    def __str__(self) -> str:
        return self.code

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.code!r})"


class CredentialsNotConfigured(CredentialsError):
    """This machine has no `CONNECTION_CREDENTIALS_KEY`."""

    code = "not_configured"


class CredentialUnreadable(CredentialsError):
    """No configured key and binding opens this ciphertext."""

    code = "unreadable"


class InvalidCredentialsKey(CredentialsError, ValueError):
    """`CONNECTION_CREDENTIALS_KEY` does not parse. Never holds the value."""

    code = "invalid_key"


@dataclass(frozen=True)
class CredentialBinding:
    """Where a secret belongs: its business, its connection (for a connect attempt, the
    attempt's id) and its purpose. Its text is the associated data."""

    business_id: uuid.UUID
    connection_id: uuid.UUID
    purpose: str

    def __post_init__(self) -> None:
        if len(self.purpose) > MAX_PURPOSE or not _PURPOSE.fullmatch(self.purpose):
            raise ValueError("purpose must be a fixed name such as owner.what")

    def associated_data(self) -> bytes:
        return (
            f"{AAD_VERSION}|{str(self.business_id).lower()}|"
            f"{str(self.connection_id).lower()}|{self.purpose}"
        ).encode()


@dataclass(frozen=True)
class SealedCredential:
    """What a row stores: the key id, the nonce, the ciphertext with its tag. Its repr
    shows the key id only (no bytes, no length)."""

    key_id: str
    nonce: bytes = field(repr=False)
    ciphertext: bytes = field(repr=False)


@dataclass(frozen=True)
class _Key:
    key_id: str
    aead: AESGCM = field(repr=False)


def parse_credentials_key(value: str) -> tuple[tuple[str, bytes], ...]:
    """The `(key_id, key)` entries of a `CONNECTION_CREDENTIALS_KEY` value, current
    first. An empty value is no key. Raises `InvalidCredentialsKey` (no value in it)."""
    text = value.strip()
    if not text:
        return ()
    parts = text.split(",")
    if len(parts) > MAX_KEYS:
        raise InvalidCredentialsKey
    entries: list[tuple[str, bytes]] = []
    for part in parts:
        key_id, colon, material = part.strip().partition(":")
        if not colon or not _KEY_ID.fullmatch(key_id):
            raise InvalidCredentialsKey
        if not _KEY_MATERIAL.fullmatch(material):
            raise InvalidCredentialsKey
        try:
            key = base64.urlsafe_b64decode(material.rstrip("=") + "=")
        except (binascii.Error, ValueError):
            raise InvalidCredentialsKey from None
        if len(key) != KEY_BYTES:
            raise InvalidCredentialsKey
        entries.append((key_id, key))
    if len({key_id for key_id, _ in entries}) != len(entries):
        raise InvalidCredentialsKey
    return tuple(entries)


class CredentialKeyring:
    """The machine's keys. Seals with the current key; opens with whichever key the
    sealed value names, if it is configured."""

    def __init__(self, entries: tuple[tuple[str, bytes], ...]) -> None:
        self._keys = tuple(_Key(key_id, AESGCM(key)) for key_id, key in entries)

    @classmethod
    def from_setting(cls, value: SecretStr) -> "CredentialKeyring":
        return cls(parse_credentials_key(value.get_secret_value()))

    @property
    def configured(self) -> bool:
        return bool(self._keys)

    def seal(self, binding: CredentialBinding, secret: str) -> SealedCredential:
        if not self._keys:
            raise CredentialsNotConfigured
        if not secret:
            raise ValueError("there is no secret to seal")
        current = self._keys[0]
        nonce = secrets.token_bytes(NONCE_BYTES)
        ciphertext = current.aead.encrypt(
            nonce, secret.encode(), binding.associated_data()
        )
        return SealedCredential(current.key_id, nonce, ciphertext)

    def open(self, binding: CredentialBinding, sealed: SealedCredential) -> SecretStr:
        if not self._keys:
            raise CredentialsNotConfigured
        key = next((k for k in self._keys if k.key_id == sealed.key_id), None)
        if key is None or len(sealed.nonce) != NONCE_BYTES:
            raise CredentialUnreadable
        try:
            plain = key.aead.decrypt(
                sealed.nonce, sealed.ciphertext, binding.associated_data()
            )
            return SecretStr(plain.decode())
        except (InvalidTag, UnicodeDecodeError, ValueError):
            raise CredentialUnreadable from None

    def __repr__(self) -> str:
        ids = ", ".join(key.key_id for key in self._keys)
        return f"CredentialKeyring([{ids}])"

    __str__ = __repr__

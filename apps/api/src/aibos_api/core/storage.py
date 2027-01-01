"""Where uploaded files are kept.

**`StoragePort` (T378, ADR-049)** is the general base: private file storage of any
server that speaks the S3 protocol. The browser sends a document to it with an address
the port signs for one path, type and exact size, valid `UPLOAD_SECONDS`; the worker
asks for its size, reads it in pieces and deletes it. No method makes an address for
reading. The adapter is `core/storage_s3.py`; `FakeStorage` is the fake, its browser
side `FakeStorage.request`.

**`RelayStoragePort` (T206, ADR-026)** is the old way in, kept until the screen uploads
straight to storage: the API relays the bytes to Supabase Storage, only WITH THE
CALLER'S OWN TOKEN (invariant 3), so the policies on `storage.objects` decide, exactly
as Row-Level Security decides for a table. No service key exists in this process, and
the adapter refuses a token whose `role` claim is not `authenticated` before any request
is made.
"""

import logging
import secrets
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol
from urllib.parse import quote

import httpx
import jwt

_log = logging.getLogger("aibos_api.storage")

# How long a signed address takes an upload.
UPLOAD_SECONDS = 600
# The largest piece `read` yields: what a reader may be past its own limit by.
PIECE_BYTES = 64 * 1024

# Storage's own bound for one object is the bucket's (10 MiB); this is the wait for the
# whole request, connect included being shorter.
REQUEST_TIMEOUT_SECONDS = 20.0
CONNECT_TIMEOUT_SECONDS = 3.0
_STORAGE_PATH = "/storage/v1/object"
# A token of the signed-in user: nothing else is ever sent to Storage.
_USER_ROLE = "authenticated"


class StorageError(Exception):
    """Base of what the port raises on purpose. No message holds a token, a path's
    owner or a file's name."""


class StorageUnavailable(StorageError):
    """Storage did not do it: unreachable, too slow, or an error of its own (a server
    that answers 403 for a file that is not there included). The caller may try
    again."""


class StorageMissing(StorageError):
    """There is no file at that path."""


class StorageRefused(StorageError):
    """Storage refused the file for this caller: the policy said no, the object is there
    already, or the token is not a user's. The API checks the role first, so reaching
    this
    is a bug or a race, never a normal answer."""


@dataclass(frozen=True)
class SignedUpload:
    """What the browser needs to send one file straight to storage: `PUT` the bytes to
    `url` with exactly `headers`, before `expires_at`. The browser sets the length
    itself. `url` is a secret while it lives: never logged, so not in the repr."""

    url: str = field(repr=False)
    headers: Mapping[str, str]
    expires_at: datetime


class StoragePort(Protocol):
    """A path is the caller's own, made by the server (`<business>/<source>`), never
    from a file's name."""

    async def sign_upload(
        self, *, path: str, content_type: str, size: int
    ) -> SignedUpload:
        """An upload of exactly `size` bytes of `content_type` to `path`, once, for
        `UPLOAD_SECONDS`. No request is made, and the server enforces what it enforces:
        the reader measures what arrived."""
        ...

    async def size(self, path: str) -> int:
        """The stored size in bytes. Raises `StorageMissing` or `StorageUnavailable`."""
        ...

    def read(self, path: str) -> AbstractAsyncContextManager[AsyncIterator[bytes]]:
        """`async with storage.read(path) as pieces: async for piece in pieces`: the
        file in pieces of at most `PIECE_BYTES`. A reader that has enough stops; leaving
        the block lets the connection go. Raises `StorageMissing` on entry, and
        `StorageUnavailable` on entry or between pieces."""
        ...

    async def delete(self, path: str) -> None:
        """Delete it. Nothing there is not an error. Raises `StorageUnavailable`."""
        ...


def upload_headers(content_type: str) -> dict[str, str]:
    """The headers an upload is signed with. `If-None-Match: *` asks the server to
    refuse a second write; not every server does."""
    return {"Content-Type": content_type, "If-None-Match": "*"}


class RelayStoragePort(Protocol):
    async def put(
        self,
        *,
        bucket: str,
        path: str,
        content: bytes,
        content_type: str,
        user_token: str,
    ) -> None:
        """Store `content` at `bucket`/`path`, as the user `user_token` belongs to.
        Never
        overwrites. Raises `StorageUnavailable` or `StorageRefused`."""
        ...


def _check_token(user_token: str) -> None:
    """Refuse anything but a signed-in user's token, before a request is made. The
    signature was checked when the request arrived; this is the second net for a code
    path that would hand over a key of the stack."""
    try:
        claims = jwt.decode(user_token, options={"verify_signature": False})
    except jwt.PyJWTError:
        raise StorageRefused("the token is not a user's access token") from None
    if claims.get("role") != _USER_ROLE:
        raise StorageRefused("the token is not a user's access token")


def token_expired(user_token: str, now: datetime) -> bool:
    """Whether the token's own `exp` is before `now` (the signature is not looked at: it
    was checked when the request arrived). A refusal from Storage for a token that has
    run out meanwhile is the caller's to sign in again, not a bug of ours."""
    try:
        exp = jwt.decode(user_token, options={"verify_signature": False}).get("exp")
    except jwt.PyJWTError:
        return False
    return isinstance(exp, int | float) and exp <= now.timestamp()


class SupabaseStorage:
    """The adapter: one POST to the Storage API under the stack's address."""

    def __init__(
        self,
        base_url: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base = base_url.rstrip("/") + _STORAGE_PATH
        # Only tests pass a transport; the real one is httpx's own.
        self._transport = transport

    async def put(
        self,
        *,
        bucket: str,
        path: str,
        content: bytes,
        content_type: str,
        user_token: str,
    ) -> None:
        _check_token(user_token)
        url = f"{self._base}/{quote(bucket, safe='')}/{quote(path, safe='/')}"
        headers = {
            "Authorization": f"Bearer {user_token}",
            "Content-Type": content_type,
            "x-upsert": "false",
        }
        failure: str | None = None
        status = 0
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=httpx.Timeout(
                    REQUEST_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS
                ),
                follow_redirects=False,
            ) as client:
                response = await client.post(url, content=content, headers=headers)
            status = response.status_code
            refused = _refused(response)
        except httpx.HTTPError as error:
            # The class only: an httpx message can hold the address.
            failure = type(error).__name__
            refused = False
        if failure is not None:
            _log.warning("storage unreachable", extra={"fields": {"error": failure}})
            raise StorageUnavailable("Storage could not be reached") from None
        if 200 <= status < 300:
            return
        if refused:
            raise StorageRefused("Storage refused the file for this caller")
        _log.warning("storage error", extra={"fields": {"status": status}})
        raise StorageUnavailable("Storage could not take the file")


def _refused(response: httpx.Response) -> bool:
    """A refusal, not an outage: 401 and 403, a 409 (the object is there), and Storage's
    own 400 whose body says 403 or 409 (it answers a policy refusal that way)."""
    if response.status_code in (401, 403, 409):
        return True
    if response.status_code != 400:
        return False
    try:
        body = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and str(body.get("statusCode")) in (
        "401",
        "403",
        "409",
    )


@dataclass(frozen=True)
class _Grant:
    path: str
    content_type: str
    size: int
    expires_at: datetime


@dataclass
class FakeStorage:
    """Storage in memory, for tests, for both ports. `objects` maps `(bucket, path)` to
    the bytes; `StoragePort` uses `bucket`. `operations` records `(operation, path)` of
    every `StoragePort` call, a failed one too; `calls` records `(user_token, bucket,
    path, size)` of every relayed `put`. `failure` is raised by every later `put`,
    `size`, `read` and `delete` until it is cleared (signing asks the server nothing).
    `request` is what a browser does with a signed address."""

    objects: dict[tuple[str, str], bytes] = field(default_factory=dict)
    calls: list[tuple[str, str, str, int]] = field(default_factory=list)
    failure: StorageError | None = None
    bucket: str = "documents"
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    piece_bytes: int = PIECE_BYTES
    operations: list[tuple[str, str]] = field(default_factory=list)
    _grants: dict[str, _Grant] = field(default_factory=dict, repr=False)

    async def sign_upload(
        self, *, path: str, content_type: str, size: int
    ) -> SignedUpload:
        self.operations.append(("sign", path))
        expires_at = self.clock() + timedelta(seconds=UPLOAD_SECONDS)
        url = (
            f"https://storage.invalid/{self.bucket}/{quote(path, safe='/')}"
            f"?signature={secrets.token_hex(16)}"
        )
        self._grants[url] = _Grant(path, content_type, size, expires_at)
        return SignedUpload(url, upload_headers(content_type), expires_at)

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes = b"",
    ) -> int:
        """The status a server answers: 200 stored, 403 refused, 412 already there."""
        grant = self._grants.get(url)
        if method != "PUT" or grant is None or self.clock() >= grant.expires_at:
            return 403
        sent = {name.lower(): value for name, value in (headers or {}).items()}
        signed = upload_headers(grant.content_type)
        if any(sent.get(name.lower()) != value for name, value in signed.items()):
            return 403
        if len(content) != grant.size:
            return 403
        if (self.bucket, grant.path) in self.objects:
            return 412
        self.objects[(self.bucket, grant.path)] = content
        return 200

    def _stored(self, operation: str, path: str) -> bytes:
        self.operations.append((operation, path))
        if self.failure is not None:
            raise self.failure
        content = self.objects.get((self.bucket, path))
        if content is None:
            raise StorageMissing("there is no such file")
        return content

    async def size(self, path: str) -> int:
        return len(self._stored("size", path))

    @asynccontextmanager
    async def read(self, path: str) -> AsyncIterator[AsyncIterator[bytes]]:
        content = self._stored("read", path)
        yield self._pieces(content)

    async def _pieces(self, content: bytes) -> AsyncIterator[bytes]:
        for start in range(0, len(content), self.piece_bytes):
            yield content[start : start + self.piece_bytes]

    async def delete(self, path: str) -> None:
        self.operations.append(("delete", path))
        if self.failure is not None:
            raise self.failure
        self.objects.pop((self.bucket, path), None)

    async def put(
        self,
        *,
        bucket: str,
        path: str,
        content: bytes,
        content_type: str,
        user_token: str,
    ) -> None:
        self.calls.append((user_token, bucket, path, len(content)))
        if self.failure is not None:
            raise self.failure
        if (bucket, path) in self.objects:
            raise StorageRefused("Storage refused the file for this caller")
        self.objects[(bucket, path)] = content

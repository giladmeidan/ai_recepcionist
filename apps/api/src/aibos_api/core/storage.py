"""Where uploaded files are kept.

**`StoragePort` (T378, ADR-049)** is private file storage of any server that speaks the
S3 protocol. The browser sends a document to it with an address the port signs for one
path, type and size, valid `UPLOAD_SECONDS`; the worker asks for its size, reads it in
pieces and deletes it. No method makes an address for reading. The adapter is
`core/storage_s3.py`; `FakeStorage` is the fake, its browser side
`FakeStorage.request`.

**The signed size is not a size limit to rely on.** A server refuses a plainly sent body
of another length, but not every server holds every request to it. Whoever reads the
file measures it and stops at its own limit.
"""

import secrets
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol
from urllib.parse import quote

# How long a signed address takes an upload.
UPLOAD_SECONDS = 600
# The largest piece `read` yields: what a reader may be past its own limit by.
PIECE_BYTES = 64 * 1024


class StorageError(Exception):
    """Base of what the port raises on purpose. No message holds a key, an address or a
    file's name."""


class StorageUnavailable(StorageError):
    """Storage did not do it: unreachable, too slow, or an error of its own (a server
    that answers 403 for a file that is not there included). The caller may try
    again."""


class StorageMissing(StorageError):
    """There is no file at that path."""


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
        """An upload of `size` bytes of `content_type` to `path`, signed for once, for
        `UPLOAD_SECONDS`. No request is made, and the server enforces what it enforces
        (see the module docstring): the reader measures what arrived."""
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


@dataclass(frozen=True)
class _Grant:
    path: str
    content_type: str
    size: int
    expires_at: datetime


@dataclass
class FakeStorage:
    """Storage in memory, for tests. `objects` maps `(bucket, path)` to the bytes.
    `operations` records `(operation, path)` of every call, a failed one too. `failure`
    is raised by every later `size`, `read` and `delete` until it is cleared (signing
    asks the server nothing). `request` is what a browser does with a signed address."""

    objects: dict[tuple[str, str], bytes] = field(default_factory=dict)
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

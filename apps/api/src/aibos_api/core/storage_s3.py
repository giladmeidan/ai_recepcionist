"""The one adapter of `StoragePort`, for any server that speaks the S3 protocol (T378).

The only file that imports the signing library (botocore, Apache 2.0). It signs an
upload with no request to anything, and signs the three requests this
process makes itself, to ask for a file's size, read it and delete it, with the
process's own key. No address for reading is made. Path-style addresses and version 4
signatures, which every such server takes; no checksum the caller did not ask for.

**Nothing comes from the machine.** The library would otherwise read a vendor's
configuration files and environment variables of whoever runs the process (another
address, region or key, a profile that does not exist). The session here reads neither.

**The library signs and `httpx` sends, on the event loop** (review C1). Giving a request
up, by its time limit or a cancel, ends it at once: no thread stays inside a read and
nothing waits for a body to be closed, so a server that stalls, or sends a byte at a
time, holds neither the loop, the limit nor the process's exit.

A signed address is a secret while it lives, and the library logs addresses, signatures
and key ids at DEBUG: `core/logs.py` drops its records below WARNING. Our own lines and
exceptions hold an operation, a status and an exception's class, never an address.
"""

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import botocore.session  # type: ignore[import-untyped]
import httpx
from botocore.auth import S3SigV4Auth  # type: ignore[import-untyped]
from botocore.awsrequest import AWSRequest  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]
from botocore.configprovider import (  # type: ignore[import-untyped]
    BOTOCORE_DEFAUT_SESSION_VARIABLES,
    ConfigValueStore,
    ConstantProvider,
)
from botocore.credentials import Credentials  # type: ignore[import-untyped]
from botocore.loaders import Loader  # type: ignore[import-untyped]
from pydantic import SecretStr

from aibos_api.core.storage import (
    PIECE_BYTES,
    UPLOAD_SECONDS,
    SignedUpload,
    StorageError,
    StorageMissing,
    StorageUnavailable,
    upload_headers,
)
from aibos_api.core.storage_settings import (
    ReadStorageSettings,
    StorageNotConfigured,
    UploadStorageSettings,
    is_loopback,
)

_log = logging.getLogger("aibos_api.storage")

# One operation (a read with all its pieces), the connect, and the longest silence.
TOTAL_SECONDS = 60.0
CONNECT_SECONDS = 3.0
SILENCE_SECONDS = 20.0
# The most of an error's body that is looked at.
_ERROR_BYTES = 16 * 1024


def _signer(endpoint_url: str, region: str, key_id: str, key_secret: SecretStr) -> Any:
    """The library's client, used to sign an upload's address. It sends nothing."""
    session = botocore.session.Session()
    # Every setting of the library is its own default (the module's docstring): no
    # environment variable is looked at, and its two files are empty ones.
    defaults = {
        name: ConstantProvider(default)
        for name, (_, _, default, _) in BOTOCORE_DEFAUT_SESSION_VARIABLES.items()
    }
    for name in ("config_file", "credentials_file"):
        defaults[name] = ConstantProvider(os.devnull)
    session.register_component("config_store", ConfigValueStore(mapping=defaults))
    session.register_component(
        "data_loader",
        Loader(
            extra_search_paths=[Loader.BUILTIN_DATA_PATH],
            include_default_search_paths=False,
        ),
    )
    return session.create_client(
        "s3",
        region_name=region,
        endpoint_url=endpoint_url,
        aws_access_key_id=key_id,
        aws_secret_access_key=key_secret.get_secret_value(),
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            request_checksum_calculation="when_required",
        ),
    )


class S3Storage:
    def __init__(
        self,
        *,
        endpoint_url: str,
        region: str,
        bucket: str,
        key_id: str,
        key_secret: SecretStr,
        # Only tests pass the rest.
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        total_seconds: float = TOTAL_SECONDS,
        connect_seconds: float = CONNECT_SECONDS,
        silence_seconds: float = SILENCE_SECONDS,
    ) -> None:
        self._bucket = bucket
        self._clock = clock
        self._total_seconds = total_seconds
        self._client = _signer(endpoint_url, region, key_id, key_secret)
        self._region = region
        self._credentials = Credentials(key_id, key_secret.get_secret_value())
        self._base = f"{endpoint_url.rstrip('/')}/{quote(bucket)}"
        self._timeout = httpx.Timeout(silence_seconds, connect=connect_seconds)
        self._tls = httpx.create_ssl_context(trust_env=False)
        # A proxy of the machine must not stand between it and itself.
        self._proxies_of_machine = not is_loopback(endpoint_url)

    def check(self) -> None:
        """Sign once, for nothing (no request is made): the library looks at some of
        the settings only when it signs."""
        self._client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self._bucket, "Key": "check"},
            ExpiresIn=1,
        )

    async def sign_upload(
        self, *, path: str, content_type: str, size: int
    ) -> SignedUpload:
        expires_at = self._clock() + timedelta(seconds=UPLOAD_SECONDS)
        # Arithmetic only, no request. The headers of `upload_headers` and the length
        # are signed: a server refuses a plainly sent request that differs in them.
        # The length is no sure limit on every server (`core/storage.py`).
        url = self._client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self._bucket,
                "Key": path,
                "ContentType": content_type,
                "ContentLength": size,
                "IfNoneMatch": "*",
            },
            ExpiresIn=UPLOAD_SECONDS,
            HttpMethod="PUT",
        )
        return SignedUpload(url, upload_headers(content_type), expires_at)

    async def size(self, path: str) -> int:
        async with self._answer("size", "HEAD", path, self._deadline()) as answer:
            with _translated("size"):
                return int(answer.headers["content-length"])

    @asynccontextmanager
    async def read(self, path: str) -> AsyncIterator[AsyncIterator[bytes]]:
        deadline = self._deadline()
        async with self._answer("read", "GET", path, deadline) as answer:
            yield self._pieces(answer, deadline)

    async def _pieces(
        self, answer: httpx.Response, deadline: float
    ) -> AsyncIterator[bytes]:
        # The bytes as stored: nothing is decompressed, whatever the file says of
        # itself.
        pieces = answer.aiter_raw(PIECE_BYTES)
        while True:
            with _translated("read"):
                async with asyncio.timeout_at(deadline):
                    piece = await anext(pieces, b"")
            if not piece:
                return
            yield piece

    async def delete(self, path: str) -> None:
        try:
            async with self._answer("delete", "DELETE", path, self._deadline()):
                return
        except StorageMissing:
            return

    def _deadline(self) -> float:
        return asyncio.get_running_loop().time() + self._total_seconds

    @asynccontextmanager
    async def _answer(
        self, operation: str, method: str, path: str, deadline: float
    ) -> AsyncIterator[httpx.Response]:
        """A successful answer to one request, its body not yet read. Raises
        `StorageMissing` or `StorageUnavailable`."""
        url = f"{self._base}/{quote(path)}"
        signed = AWSRequest(method=method, url=url)
        # A client of its own: nothing of it outlives the request or its event loop.
        async with httpx.AsyncClient(
            timeout=self._timeout,
            verify=self._tls,
            trust_env=self._proxies_of_machine,
        ) as client:
            with _translated(operation):
                S3SigV4Auth(self._credentials, "s3", self._region).add_auth(signed)
                # Added after the signature: a proxy or a provider may rewrite this
                # header, and a signed one would then refuse every request. Without
                # it `httpx` asks for a compressed answer.
                headers = dict(signed.headers.items())
                headers["Accept-Encoding"] = "identity"
                request = client.build_request(method, url, headers=headers)
                async with asyncio.timeout_at(deadline):
                    answer = await client.send(request, stream=True)
            try:
                if not answer.is_success:
                    await _refused(operation, answer, deadline)
                yield answer
            finally:
                await answer.aclose()


async def _refused(operation: str, answer: httpx.Response, deadline: float) -> None:
    """What an answer that is no success says. A missing file is 404, and so is a
    missing bucket, which only a body can tell apart (a `HEAD` answer has none)."""
    body = b""
    with _translated(operation):
        async with asyncio.timeout_at(deadline):
            async for piece in answer.aiter_raw():
                body += piece
                if len(body) >= _ERROR_BYTES:
                    break
    if answer.status_code == 404 and b"<Code>NoSuchBucket</Code>" not in body:
        raise StorageMissing("there is no such file")
    _log_failure(operation, "refused", answer.status_code)
    raise StorageUnavailable("storage did not do it")


@contextmanager
def _translated(operation: str) -> Iterator[None]:
    """Any failure of a request is `StorageUnavailable`. A cancel goes on."""
    try:
        yield
    except StorageError:
        raise
    except Exception as error:  # noqa: BLE001 - every failure is translated
        # The class only: the message of a library's error can hold the address.
        _log_failure(operation, type(error).__name__, None)
        raise StorageUnavailable("storage did not do it") from None


def _log_failure(operation: str, failure: str, status: int | None) -> None:
    _log.warning(
        "storage did not answer as asked",
        extra={"fields": {"operation": operation, "error": failure, "status": status}},
    )


def s3_storage(settings: UploadStorageSettings | ReadStorageSettings) -> S3Storage:
    """The adapter for one side's settings (`core/storage_settings.py`). Raises
    `StorageNotConfigured` where the library will not take them, so a wrong setting is
    a storage that is not there (503 on an upload, `storage_unavailable` in the
    worker), never a process that does not start or a request that breaks."""
    try:
        storage = S3Storage(
            endpoint_url=settings.storage_endpoint_url,
            region=settings.storage_region,
            bucket=settings.storage_bucket,
            key_id=settings.key_id,
            key_secret=settings.key_secret,
        )
        storage.check()
    except Exception as error:  # noqa: BLE001 - whatever the library raises
        # The class only: its message holds the value.
        raise StorageNotConfigured(
            "STORAGE_ENDPOINT_URL, STORAGE_REGION or STORAGE_BUCKET is not one the "
            f"storage library takes ({type(error).__name__})."
        ) from None
    return storage

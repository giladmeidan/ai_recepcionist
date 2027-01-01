"""The one adapter of `StoragePort`, for any server that speaks the S3 protocol (T378).

The only file that imports the signing library (botocore, Apache 2.0). It signs an
upload with no request to anything, and asks for a file's size, reads it and deletes it
with the process's own key. Path-style addresses and version 4 signatures, which every
such server takes; no checksum the caller did not ask for.

**Nothing comes from the machine.** The library would otherwise read a vendor's
configuration files and environment variables of whoever runs the process (another
address, region or key, a profile that does not exist). The session here reads neither.

A signed address is a secret while it lives, and the library logs addresses, signatures
and key ids at DEBUG: `core/logs.py` drops its records below WARNING. Our own lines and
exceptions hold an operation, a status and an exception's class, never an address.
Its calls block, so each runs in a thread, under one time limit for the whole operation;
a thread given up on ends by the socket's own timeout.
"""

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import botocore.session  # type: ignore[import-untyped]
from botocore.config import Config  # type: ignore[import-untyped]
from botocore.configprovider import (  # type: ignore[import-untyped]
    BOTOCORE_DEFAUT_SESSION_VARIABLES,
    ConfigValueStore,
    ConstantProvider,
)
from botocore.exceptions import ClientError  # type: ignore[import-untyped]
from botocore.loaders import Loader  # type: ignore[import-untyped]
from pydantic import SecretStr

from aibos_api.core.storage import (
    PIECE_BYTES,
    UPLOAD_SECONDS,
    SignedUpload,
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


def _client(
    endpoint_url: str,
    region: str,
    key_id: str,
    key_secret: SecretStr,
    connect_seconds: float,
    silence_seconds: float,
) -> Any:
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
            response_checksum_validation="when_required",
            connect_timeout=connect_seconds,
            read_timeout=silence_seconds,
            # The job that asked is the one that tries again.
            retries={"total_max_attempts": 1, "mode": "standard"},
            # A proxy of the machine must not stand between it and itself.
            proxies={} if is_loopback(endpoint_url) else None,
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
        self._client = _client(
            endpoint_url,
            region,
            key_id,
            key_secret,
            connect_seconds,
            silence_seconds,
        )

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
        answer = await self._call(
            "size",
            self._deadline(),
            self._client.head_object,
            Bucket=self._bucket,
            Key=path,
        )
        return int(answer["ContentLength"])

    @asynccontextmanager
    async def read(self, path: str) -> AsyncIterator[AsyncIterator[bytes]]:
        deadline = self._deadline()
        answer = await self._call(
            "read",
            deadline,
            self._client.get_object,
            Bucket=self._bucket,
            Key=path,
        )
        body = answer["Body"]
        try:
            yield self._pieces(body, deadline)
        finally:
            body.close()

    async def _pieces(self, body: Any, deadline: float) -> AsyncIterator[bytes]:
        while piece := await self._call("read", deadline, body.read, amt=PIECE_BYTES):
            yield piece

    async def delete(self, path: str) -> None:
        try:
            await self._call(
                "delete",
                self._deadline(),
                self._client.delete_object,
                Bucket=self._bucket,
                Key=path,
            )
        except StorageMissing:
            return

    def _deadline(self) -> float:
        return asyncio.get_running_loop().time() + self._total_seconds

    async def _call(
        self,
        operation: str,
        deadline: float,
        function: Callable[..., Any],
        **arguments: object,
    ) -> Any:
        status: int | None = None
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(function, **arguments),
                deadline - asyncio.get_running_loop().time(),
            )
        except ClientError as error:
            status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            code = error.response.get("Error", {}).get("Code")
            if status == 404 and code != "NoSuchBucket":
                raise StorageMissing("there is no such file") from None
            failure = type(error).__name__
        except Exception as error:  # noqa: BLE001 - every failure is translated
            # The class only: the message of a library's error can hold the address.
            failure = type(error).__name__
        _log.warning(
            "storage did not answer as asked",
            extra={
                "fields": {"operation": operation, "error": failure, "status": status}
            },
        )
        raise StorageUnavailable("storage did not do it")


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

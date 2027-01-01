"""The `StoragePort` contract (T378): the common base every server must give, run on the
fake, on Versity and on Garage, with nothing changed but the settings.

What is not in the common base is not asserted for all: a second write is refused where
the server honours `If-None-Match` (Garage ignores it), and one key only writing while
the other only reads and deletes is the local server's set-up.

The signed size is in the common base only for a plainly sent request, one that states
the body's length as a browser's upload of a file does. Not every server holds every
request to it (seen with Garage), so nothing here shows that a server limits the size:
the only sure limit is the worker's own measuring (`sources/intake.py`).

Another server: set `CONTRACT_STORAGE_ENDPOINT_URL`, `..._REGION`, `..._BUCKET`,
`..._UPLOAD_KEY_ID`, `..._UPLOAD_KEY_SECRET`, `..._READ_KEY_ID` and
`..._READ_KEY_SECRET` (the names the app reads, with `CONTRACT_` in front) and run
`uv run pytest tests/integration/test_storage_contract.py -k external`. It writes and
deletes files under `contract/` there.

Starts containers; needs Docker. Without it, or without the images, these fail.
"""

import os
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import botocore.auth  # type: ignore[import-untyped]
import httpx
import pytest
from aibos_api.core.storage import (
    PIECE_BYTES,
    FakeStorage,
    SignedUpload,
    StorageMissing,
    StoragePort,
    StorageUnavailable,
)
from aibos_api.core.storage_s3 import s3_storage
from aibos_api.core.storage_settings import ReadStorageSettings, UploadStorageSettings
from pydantic import SecretStr

from tests.support.s3_servers import S3Server, S3ServerUnavailable, garage, versity

pytestmark = pytest.mark.anyio

PDF = "application/pdf"
CONTENT = bytes(range(256)) * 1024  # 256 KB: several pieces
_EXTERNAL = ["external"] if os.environ.get("CONTRACT_STORAGE_ENDPOINT_URL") else []


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _served(
    start: Callable[[], AbstractContextManager[S3Server]],
) -> Iterator[S3Server]:
    try:
        with start() as server:
            yield server
    except S3ServerUnavailable as error:
        pytest.fail(str(error), pytrace=False)


@pytest.fixture(scope="module")
def versity_server() -> Iterator[S3Server]:
    yield from _served(versity)


@pytest.fixture(scope="module")
def garage_server() -> Iterator[S3Server]:
    yield from _served(garage)


@dataclass
class Target:
    """One server as the application sees it, and as a browser does."""

    upload: StoragePort  # the API's side: signs
    read: StoragePort  # the worker's side
    fake: FakeStorage | None = None

    def send(
        self,
        method: str,
        url: str,
        headers: dict[str, str] | None = None,
        content: bytes = b"",
    ) -> int:
        if self.fake is not None:
            return self.fake.request(method, url, headers=headers, content=content)
        answer = httpx.request(
            method, url, headers=headers, content=content, timeout=30, trust_env=False
        )
        return answer.status_code

    def put(self, signed: SignedUpload, content: bytes, **headers: str | None) -> int:
        sent = {**signed.headers}
        for name, value in headers.items():
            header = name.replace("_", "-")
            if value is None:
                del sent[header]
            else:
                sent[header] = value
        return self.send("PUT", signed.url, sent, content)

    async def sign(
        self,
        path: str,
        size: int,
        monkeypatch: pytest.MonkeyPatch,
        *,
        age: timedelta,
    ) -> SignedUpload:
        """An address signed `age` ago: waiting ten minutes is not a test."""
        then = datetime.now(UTC) - age
        with monkeypatch.context() as patch:
            if self.fake is not None:
                patch.setattr(self.fake, "clock", lambda: then)
            else:
                patch.setattr(
                    botocore.auth,
                    "get_current_datetime",
                    lambda remove_tzinfo=True: then.replace(tzinfo=None),
                )
            return await self.upload.sign_upload(path=path, content_type=PDF, size=size)


def _real(upload: UploadStorageSettings, read: ReadStorageSettings) -> Target:
    return Target(upload=s3_storage(upload), read=s3_storage(read))


def _of(server: S3Server) -> Target:
    common: dict[str, Any] = {
        "storage_endpoint_url": server.endpoint_url,
        "storage_region": server.region,
        "storage_bucket": server.bucket,
    }
    return _real(
        UploadStorageSettings(
            **common,
            storage_upload_key_id=SecretStr(server.upload_key_id),
            storage_upload_key_secret=SecretStr(server.upload_key_secret),
        ),
        ReadStorageSettings(
            **common,
            storage_read_key_id=SecretStr(server.read_key_id),
            storage_read_key_secret=SecretStr(server.read_key_secret),
        ),
    )


def _target(name: str, request: pytest.FixtureRequest) -> Target:
    if name == "fake":
        fake = FakeStorage()
        return Target(upload=fake, read=fake, fake=fake)
    if name == "external":
        return _real(
            UploadStorageSettings(_env_prefix="CONTRACT_"),
            ReadStorageSettings(_env_prefix="CONTRACT_"),
        )
    return _of(request.getfixturevalue(f"{name}_server"))


@pytest.fixture(params=["fake", "versity", "garage", *_EXTERNAL])
def target(request: pytest.FixtureRequest) -> Target:
    return _target(request.param, request)


def new_path() -> str:
    return f"contract/{uuid.uuid4()}/{uuid.uuid4()}"


async def _read(storage: StoragePort, path: str) -> list[bytes]:
    async with storage.read(path) as pieces:
        return [piece async for piece in pieces]


async def _nothing_there(storage: StoragePort, path: str) -> None:
    with pytest.raises(StorageMissing):
        await storage.size(path)
    with pytest.raises(StorageMissing):
        await _read(storage, path)


async def test_a_file_goes_up_by_the_address_and_is_read_and_deleted(
    target: Target,
) -> None:
    path = new_path()
    await _nothing_there(target.read, path)
    signed = await target.upload.sign_upload(
        path=path, content_type=PDF, size=len(CONTENT)
    )
    assert target.put(signed, CONTENT) == 200
    assert await target.read.size(path) == len(CONTENT)
    pieces = await _read(target.read, path)
    assert b"".join(pieces) == CONTENT
    assert len(pieces) > 1 and max(map(len, pieces)) <= PIECE_BYTES
    # A reader that has enough stops, and the next read is whole again.
    async with target.read.read(path) as some:
        assert CONTENT.startswith(await anext(some))
    assert b"".join(await _read(target.read, path)) == CONTENT
    # The address gives nothing back, and no request without a signature does.
    plain = signed.url.split("?")[0]
    for url in (signed.url, plain):
        for method in ("GET", "HEAD"):
            assert 400 <= target.send(method, url) < 500, (method, url == plain)
    await target.read.delete(path)
    await _nothing_there(target.read, path)
    await target.read.delete(path)  # nothing there is not an error


async def test_the_address_refuses_a_plain_request_that_differs_from_the_signed(
    target: Target,
) -> None:
    path, other = new_path(), new_path()
    body = b"%PDF-1.7 " + b"x" * 100
    signed = await target.upload.sign_upload(
        path=path, content_type=PDF, size=len(body)
    )
    refused = {
        "another path": target.send(
            "PUT", signed.url.replace(path, other), dict(signed.headers), body
        ),
        "another type": target.put(signed, body, Content_Type="text/plain"),
        "a header left out": target.put(signed, body, If_None_Match=None),
        "a shorter body": target.put(signed, body[:-1]),
        "a longer body": target.put(signed, body + b"x"),
        "no signature": target.send(
            "PUT", signed.url.split("?")[0], dict(signed.headers), body
        ),
        "GET": target.send("GET", signed.url),
        "HEAD": target.send("HEAD", signed.url),
    }
    assert {case: s for case, s in refused.items() if not 400 <= s < 500} == {}
    await _nothing_there(target.read, path)
    await _nothing_there(target.read, other)
    # The control: the address was good all along.
    assert target.put(signed, body) == 200
    await target.read.delete(path)


async def test_the_address_ends_after_ten_minutes(
    target: Target, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = b"x" * 10
    late, in_time = new_path(), new_path()
    ended = await target.sign(late, len(body), monkeypatch, age=timedelta(minutes=11))
    assert 400 <= target.put(ended, body) < 500
    await _nothing_there(target.read, late)
    live = await target.sign(in_time, len(body), monkeypatch, age=timedelta(minutes=9))
    assert target.put(live, body) == 200
    await target.read.delete(in_time)


@pytest.mark.parametrize("name", ["fake", "versity"])
async def test_a_second_write_is_refused_where_the_server_can(
    name: str, request: pytest.FixtureRequest
) -> None:
    target, path = _target(name, request), new_path()
    signed = await target.upload.sign_upload(path=path, content_type=PDF, size=5)
    assert target.put(signed, b"first") == 200
    assert target.put(signed, b"other") == 412
    assert await _read(target.read, path) == [b"first"]
    await target.read.delete(path)


async def test_on_the_local_server_each_key_does_its_own_part_only(
    versity_server: S3Server,
) -> None:
    target, path = _of(versity_server), new_path()
    signed = await target.upload.sign_upload(path=path, content_type=PDF, size=5)
    assert target.put(signed, b"bytes") == 200
    # The API's key writes, and neither reads nor deletes.
    for attempt in (
        target.upload.size(path),
        _read(target.upload, path),
        target.upload.delete(path),
    ):
        with pytest.raises(StorageUnavailable):
            await attempt
    assert await target.read.size(path) == 5
    # The worker's reads and deletes, and does not write.
    forged = new_path()
    written = await target.read.sign_upload(path=forged, content_type=PDF, size=5)
    assert target.put(written, b"bytes") == 403
    await _nothing_there(target.read, forged)
    await target.read.delete(path)


async def test_a_key_the_server_does_not_know_is_unavailable(
    versity_server: S3Server,
) -> None:
    stranger = s3_storage(
        ReadStorageSettings(
            storage_endpoint_url=versity_server.endpoint_url,
            storage_region=versity_server.region,
            storage_bucket=versity_server.bucket,
            storage_read_key_id=SecretStr("no-such-key"),
            storage_read_key_secret=SecretStr("no-such-secret"),
        )
    )
    with pytest.raises(StorageUnavailable):
        await stranger.size(new_path())

"""The storage port (T378): settings, signing and the fake. The adapter against real
servers is `tests/integration/test_storage_contract.py`."""

import asyncio
import contextlib
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Self
from urllib.parse import parse_qsl, urlsplit

import pytest
from aibos_api.core.logs import configure_logging
from aibos_api.core.storage import (
    FakeStorage,
    StorageMissing,
    StorageUnavailable,
)
from aibos_api.core.storage_s3 import S3Storage, s3_storage
from aibos_api.core.storage_settings import (
    StorageNotConfigured,
    load_read_storage_settings,
    load_upload_storage_settings,
)
from pydantic import SecretStr

pytestmark = pytest.mark.anyio

PATH = "11111111-1111-4111-8111-111111111111/22222222-2222-4222-8222-222222222222"


# --- settings, signing, the fake, and no vendor in the code ---

MARKER_ID = "MARKERKEYID378"
MARKER_SECRET = "marker-secret-378-never-printed"
ENDPOINT = "http://127.0.0.1:1"
NOW = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)

_COMMON = {
    "STORAGE_ENDPOINT_URL": ENDPOINT,
    "STORAGE_REGION": "us-east-1",
    "STORAGE_BUCKET": "documents",
}
_UPLOAD = {"STORAGE_UPLOAD_KEY_ID": "up-id", "STORAGE_UPLOAD_KEY_SECRET": "up-secret"}
_READ = {"STORAGE_READ_KEY_ID": "read-id", "STORAGE_READ_KEY_SECRET": "read-secret"}


@pytest.fixture
def no_storage_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in (*_COMMON, *_UPLOAD, *_READ):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def set_env(monkeypatch: pytest.MonkeyPatch, *groups: dict[str, str]) -> None:
    for group in groups:
        for name, value in group.items():
            monkeypatch.setenv(name, value)


def s3(**overrides: object) -> S3Storage:
    values: dict[str, object] = {
        "endpoint_url": ENDPOINT,
        "region": "us-east-1",
        "bucket": "documents",
        "key_id": MARKER_ID,
        "key_secret": SecretStr(MARKER_SECRET),
    }
    values.update(overrides)
    return S3Storage(**values)  # type: ignore[arg-type]


def test_each_side_loads_its_own_key_pair_only(
    no_storage_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "".join(
            f"{name}={value}\n"
            for name, value in {**_COMMON, **_UPLOAD, **_READ}.items()
        )
    )
    upload = load_upload_storage_settings(env_file=env_file)
    read = load_read_storage_settings(env_file=env_file)
    assert (upload.key_id, upload.key_secret.get_secret_value()) == (
        "up-id",
        "up-secret",
    )
    assert (read.key_id, read.key_secret.get_secret_value()) == (
        "read-id",
        "read-secret",
    )
    # Not "loaded and unused": the other side's pair has no field to be loaded into.
    common = {"storage_endpoint_url", "storage_region", "storage_bucket"}
    assert set(type(upload).model_fields) == common | {
        "storage_upload_key_id",
        "storage_upload_key_secret",
    }
    assert set(type(read).model_fields) == common | {
        "storage_read_key_id",
        "storage_read_key_secret",
    }
    assert "up-secret" not in repr(upload) and "read-secret" not in repr(read)


@pytest.mark.parametrize("missing", [*_COMMON, *_UPLOAD])
def test_a_missing_setting_is_named_and_no_value_is_printed(
    no_storage_env: pytest.MonkeyPatch, missing: str
) -> None:
    set_env(no_storage_env, _COMMON, _UPLOAD)
    no_storage_env.setenv(missing, "  ")
    with pytest.raises(StorageNotConfigured) as caught:
        load_upload_storage_settings(env_file=None)
    assert missing in str(caught.value)
    assert "up-secret" not in str(caught.value) and caught.value.__cause__ is None


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://127.0.0.1:54328",
        "http://localhost:54328",
        "http://[::1]:54328",
        "https://objects.example.test",
        "https://objects.example.test/base/path",
    ],
)
def test_an_endpoint_is_https_or_loopback(
    no_storage_env: pytest.MonkeyPatch, endpoint: str
) -> None:
    set_env(no_storage_env, _COMMON, _READ)
    no_storage_env.setenv("STORAGE_ENDPOINT_URL", endpoint)
    assert load_read_storage_settings(env_file=None).storage_endpoint_url == endpoint


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://objects.example.test",
        "http://127.0.0.1.example.test",
        "http://10.0.0.5:9000",
        "ftp://127.0.0.1",
        "127.0.0.1:54328",
        "https://user:pw-marker@objects.example.test",
        "https://objects.example.test/?x=1",
        "https://objects.example.test:port",
    ],
)
def test_any_other_endpoint_is_refused(
    no_storage_env: pytest.MonkeyPatch, endpoint: str
) -> None:
    set_env(no_storage_env, _COMMON, _READ)
    no_storage_env.setenv("STORAGE_ENDPOINT_URL", endpoint)
    with pytest.raises(StorageNotConfigured) as caught:
        load_read_storage_settings(env_file=None)
    assert "STORAGE_ENDPOINT_URL" in str(caught.value)
    assert "pw-marker" not in str(caught.value)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("STORAGE_REGION", "not a region"),
        ("STORAGE_BUCKET", "Not A Bucket"),
        ("STORAGE_ENDPOINT_URL", "https://not a host"),
    ],
)
def test_a_setting_the_library_rejects_is_no_storage_and_says_no_value(
    no_storage_env: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """Review S1: the API starts and answers 503 on an upload, and the worker fails the
    source `storage_unavailable`: both catch `StorageNotConfigured`."""
    set_env(no_storage_env, _COMMON, _UPLOAD, {name: value})
    settings = load_upload_storage_settings(env_file=None)
    with pytest.raises(StorageNotConfigured) as caught:
        s3_storage(settings)
    assert "STORAGE_" in str(caught.value) and value not in str(caught.value)


async def test_the_signed_upload_names_one_path_type_size_and_ten_minutes() -> None:
    storage = s3(clock=lambda: NOW)
    signed = await storage.sign_upload(
        path="business/source", content_type="application/pdf", size=1234
    )
    url = urlsplit(signed.url)
    query = dict(parse_qsl(url.query))
    assert (url.scheme, url.netloc) == ("http", "127.0.0.1:1")
    assert url.path == "/documents/business/source"  # path style: any server takes it
    assert query["X-Amz-Algorithm"] == "AWS4-HMAC-SHA256"
    assert query["X-Amz-Expires"] == "600"
    assert query["X-Amz-SignedHeaders"].split(";") == [
        "content-length",
        "content-type",
        "host",
        "if-none-match",
    ]
    assert signed.headers == {
        "Content-Type": "application/pdf",
        "If-None-Match": "*",
    }
    assert signed.expires_at == NOW + timedelta(minutes=10)
    assert MARKER_SECRET not in signed.url
    assert signed.url not in repr(signed)  # the address is a secret while it lives


async def test_nothing_of_the_machines_own_vendor_configuration_is_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = tmp_path / "config"
    config.write_text("[default]\nregion = elsewhere\ns3 =\n  addressing_style = x\n")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(config))
    monkeypatch.setenv("AWS_PROFILE", "a-profile-that-does-not-exist")
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://elsewhere.example.test")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "the-machines-key")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "the-machines-token")
    monkeypatch.setenv("AWS_CA_BUNDLE", str(tmp_path / "no-such-bundle"))
    monkeypatch.setenv("AWS_USE_FIPS_ENDPOINT", "true")
    monkeypatch.setenv("AWS_USE_DUALSTACK_ENDPOINT", "true")
    signed = await s3().sign_upload(path="a/b", content_type="text/plain", size=1)
    assert signed.url.startswith(f"{ENDPOINT}/documents/a/b?")
    assert "us-east-1" in signed.url
    assert "the-machines" not in signed.url
    assert "X-Amz-Security-Token" not in signed.url


async def test_an_unreachable_server_is_unavailable_and_nothing_secret_is_logged(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("DEBUG")
    storage = s3()
    signed = await storage.sign_upload(path="a/b", content_type="text/plain", size=1)
    with pytest.raises(StorageUnavailable) as caught:
        await storage.size("a/b")
    assert "127.0.0.1" not in str(caught.value) and caught.value.__cause__ is None
    with pytest.raises(StorageUnavailable):
        async with storage.read("a/b"):
            raise AssertionError("nothing was opened")
    with pytest.raises(StorageUnavailable):
        await storage.delete("a/b")
    logged = capsys.readouterr().out
    assert "storage" in logged  # the adapter's own line is there
    signature = dict(parse_qsl(urlsplit(signed.url).query))["X-Amz-Signature"]
    for secret in (MARKER_ID, MARKER_SECRET, signature, "X-Amz-", "Signature"):
        assert secret not in logged


async def test_a_server_that_says_nothing_ends_in_the_time_limit() -> None:
    # It accepts the connection and never answers; the adapter's limit ends the wait.
    listener = socket.create_server(("127.0.0.1", 0))
    try:
        storage = s3(
            endpoint_url=f"http://127.0.0.1:{listener.getsockname()[1]}",
            total_seconds=0.5,
            silence_seconds=2.0,
        )
        started = time.monotonic()
        with pytest.raises(StorageUnavailable):
            await storage.size("a/b")
        assert time.monotonic() - started < 1.5
    finally:
        listener.close()


# --- review C1: a server that stalls or drips inside an answer ---

# How long such a server goes on before it gives up itself, so that a failing test ends.
SERVER_SECONDS = 8.0
# A header line that never ends, and a body shorter than it says.
IN_THE_HEADERS = b"HTTP/1.1 200 OK\r\nX-Slow: "
IN_THE_BODY = b"HTTP/1.1 200 OK\r\nContent-Length: 1000000\r\n\r\nfirst"


@contextlib.contextmanager
def slow_server(start: bytes, *, drip: bool) -> Iterator[str]:
    """Answers any request with `start`, then says nothing more (or one byte at a time).
    It runs in threads of its own, so a test can see the loop stand still."""
    stop = threading.Event()
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(0.05)

    def answer(connection: socket.socket) -> None:
        with connection, contextlib.suppress(OSError):
            connection.recv(65536)
            connection.sendall(start)
            end = time.monotonic() + SERVER_SECONDS
            while not stop.wait(0.1) and time.monotonic() < end:
                if drip:
                    connection.sendall(b"x")

    def serve() -> None:
        while not stop.is_set():
            with contextlib.suppress(TimeoutError, OSError):
                connection, _ = listener.accept()
                threading.Thread(target=answer, args=(connection,), daemon=True).start()

    serving = threading.Thread(target=serve, daemon=True)
    serving.start()
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        stop.set()
        serving.join()
        listener.close()


class Heartbeat:
    """The longest the event loop went without turning."""

    def __init__(self) -> None:
        self.longest = 0.0

    async def __aenter__(self) -> Self:
        self._beating = asyncio.ensure_future(self._beat())
        await asyncio.sleep(0)
        return self

    async def __aexit__(self, *_: object) -> None:
        await asyncio.sleep(0.05)  # one more beat, which sees the last gap
        self._beating.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._beating

    async def _beat(self) -> None:
        last = time.monotonic()
        while True:
            await asyncio.sleep(0.02)
            now = time.monotonic()
            self.longest, last = max(self.longest, now - last), now


async def _read_all(storage: S3Storage, got: list[bytes]) -> None:
    async with storage.read("a/b") as pieces:
        async for piece in pieces:
            got.append(piece)


@pytest.mark.parametrize("drip", [False, True], ids=["stalls", "drips"])
@pytest.mark.parametrize("given_up", ["by the limit", "by a cancel"])
async def test_giving_up_a_body_keeps_the_loop_running_and_the_limit(
    given_up: str, drip: bool
) -> None:
    limit = 1.0 if given_up == "by the limit" else 60.0
    with slow_server(IN_THE_BODY, drip=drip) as endpoint:
        storage = s3(endpoint_url=endpoint, total_seconds=limit, silence_seconds=4.0)
        async with Heartbeat() as heart:
            started = time.monotonic()
            reading = asyncio.ensure_future(_read_all(storage, []))
            if given_up == "by a cancel":
                await asyncio.sleep(1.0)
                reading.cancel()
            ends = (
                StorageUnavailable
                if given_up == "by the limit"
                else asyncio.CancelledError
            )
            with pytest.raises(ends):
                await reading
            seconds = time.monotonic() - started
    assert seconds < 2.5, seconds
    assert heart.longest < 0.5, heart.longest


@pytest.mark.parametrize("call", ["size", "read", "delete"])
def test_a_server_that_drips_holds_no_thread_and_no_process_exit(call: str) -> None:
    """A process that gave the request up ends at once: nothing is still reading."""
    asks = {
        "size": "await storage.size('a/b')",
        "read": "async with storage.read('a/b'):\n            pass",
        "delete": "await storage.delete('a/b')",
    }[call]
    script = f"""
import asyncio, sys
from pydantic import SecretStr
from aibos_api.core.storage import StorageUnavailable
from aibos_api.core.storage_s3 import S3Storage

async def main():
    storage = S3Storage(
        endpoint_url=sys.argv[1], region="us-east-1", bucket="documents",
        key_id="id", key_secret=SecretStr("secret"),
        total_seconds=0.5, silence_seconds=4.0,
    )
    try:
        {asks}
    except StorageUnavailable:
        print("unavailable")

asyncio.run(main())
"""
    with slow_server(IN_THE_HEADERS, drip=True) as endpoint:
        started = time.monotonic()
        done = subprocess.run(
            [sys.executable, "-c", script, endpoint],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        seconds = time.monotonic() - started
    assert "unavailable" in done.stdout
    assert seconds < 6, seconds  # the server goes on for 8 s


async def test_a_file_is_read_as_it_is_stored_whatever_it_says_of_itself() -> None:
    """Whoever uploads chooses the file's headers, and the size limit counts what is
    stored: nothing is decompressed on the way."""
    stored = b"\x1f\x8b not opened here"
    head = (
        b"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\n"
        b"Content-Length: %d\r\n\r\n" % len(stored)
    )
    got: list[bytes] = []
    with slow_server(head + stored, drip=False) as endpoint:
        await _read_all(s3(endpoint_url=endpoint), got)
    assert b"".join(got) == stored


async def test_the_fakes_address_takes_one_exact_upload_until_it_ends() -> None:
    now = [NOW]
    fake = FakeStorage(clock=lambda: now[0])
    signed = await fake.sign_upload(path="a/b", content_type="text/plain", size=5)
    other = await fake.sign_upload(path="a/c", content_type="text/plain", size=5)
    headers = dict(signed.headers)

    def send(method: str, url: str, sent: dict[str, str], content: bytes) -> int:
        return fake.request(method, url, headers=sent, content=content)

    assert send("GET", signed.url, headers, b"") == 403
    assert send("HEAD", signed.url, headers, b"") == 403
    assert send("PUT", signed.url.replace("/a/b", "/a/x"), headers, b"12345") == 403
    assert send("PUT", signed.url, headers, b"1234") == 403
    assert send("PUT", signed.url, headers, b"123456") == 403
    wrong_type = {**headers, "Content-Type": "application/pdf"}
    assert send("PUT", signed.url, wrong_type, b"12345") == 403
    assert send("PUT", signed.url, {"Content-Type": "text/plain"}, b"12345") == 403
    assert fake.objects == {}
    lower = {name.lower(): value for name, value in headers.items()}
    assert send("PUT", signed.url, lower, b"12345") == 200
    assert send("PUT", signed.url, headers, b"67890") == 412  # one write only
    assert fake.objects == {("documents", "a/b"): b"12345"}
    now[0] = NOW + timedelta(seconds=600)
    assert send("PUT", other.url, dict(other.headers), b"12345") == 403


async def test_the_fake_reads_in_pieces_records_and_fails_on_demand() -> None:
    fake = FakeStorage(piece_bytes=2)
    fake.objects[(fake.bucket, "a/b")] = b"12345"
    assert await fake.size("a/b") == 5
    async with fake.read("a/b") as pieces:
        assert [piece async for piece in pieces] == [b"12", b"34", b"5"]
    await fake.delete("a/b")
    await fake.delete("a/b")  # nothing there is fine
    with pytest.raises(StorageMissing):
        await fake.size("a/b")
    with pytest.raises(StorageMissing):
        async with fake.read("a/b"):
            pass
    assert fake.operations == [
        ("size", "a/b"),
        ("read", "a/b"),
        ("delete", "a/b"),
        ("delete", "a/b"),
        ("size", "a/b"),
        ("read", "a/b"),
    ]
    fake.failure = StorageUnavailable("down")
    for call in (fake.size("a/b"), fake.delete("a/b")):
        with pytest.raises(StorageUnavailable):
            await call


# Criterion 4: the code speaks the protocol and names no vendor. The one excepted line
# is the old comment about the WhatsApp tunnel.
# Word starts matter: "university" and "dominion" are not vendors.
_VENDOR = re.compile(
    r"amazon|\baws\b|cloudflare|\br2\.(dev|cloudflarestorage)|\bminio\b|backblaze"
    r"|\bwasabi|digitalocean|\bversity|dxflrs|garagehq|\bboto3\b|storage\.googleapis"
    r"|\bazure\b|x-amz-",
    re.IGNORECASE,
)
_SDK_IMPORT = re.compile(
    r"^\s*(from|import)\s+(botocore|boto3|s3transfer)\b|import_module\(.*boto",
    re.MULTILINE,
)
_EXCEPTED = {("apps/api/src/aibos_api/core/webhook_only.py", "Cloudflare")}
_SDK_FILE = "apps/api/src/aibos_api/core/storage_s3.py"


def test_no_vendor_is_named_and_the_signing_library_has_one_file() -> None:
    root = Path(__file__).resolve().parents[3]
    named: list[str] = []
    importers: set[str] = set()
    sources = [
        path
        for src in root.glob("apps/*/src")
        for path in src.rglob("*")
        if path.suffix in {".py", ".ts", ".tsx", ".js", ".json", ".css"}
        and not {"node_modules", "__pycache__"} & set(path.parts)
        and ".test." not in path.name
    ]
    assert len(sources) > 100  # the walk found the code
    for path in sources:
        name = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        if _SDK_IMPORT.search(text):
            importers.add(name)
        for number, line in enumerate(text.splitlines(), 1):
            found = _VENDOR.search(line)
            if found and (name, found.group(0)) not in _EXCEPTED:
                named.append(f"{name}:{number}: {found.group(0)}")
    assert named == []
    assert importers == {_SDK_FILE}

"""The storage ports: the old relay adapter (T206) with a recording transport (no
network; its policies are proved against the real Storage in
`tests/tenant-isolation/test_storage_policies.py`), and the S3 base (T378): settings,
signing and the fake. The adapter against real servers is
`tests/integration/test_storage_contract.py`."""

import re
import socket
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import httpx
import jwt
import pytest
from aibos_api.core.logs import configure_logging
from aibos_api.core.storage import (
    FakeStorage,
    StorageMissing,
    StorageRefused,
    StorageUnavailable,
    SupabaseStorage,
)
from aibos_api.core.storage_s3 import S3Storage
from aibos_api.core.storage_settings import (
    StorageNotConfigured,
    load_read_storage_settings,
    load_upload_storage_settings,
)
from pydantic import SecretStr

pytestmark = pytest.mark.anyio

PATH = "11111111-1111-4111-8111-111111111111/22222222-2222-4222-8222-222222222222"


def token(role: str = "authenticated") -> str:
    return jwt.encode({"sub": "u", "role": role}, "k" * 32, algorithm="HS256")


class Recorder:
    """A transport that answers what it is told and keeps every request it saw."""

    def __init__(self, answer: httpx.Response | Exception) -> None:
        self.answer = answer
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def adapter(recorder: Recorder) -> SupabaseStorage:
    return SupabaseStorage(
        "http://stack:54321", transport=httpx.MockTransport(recorder)
    )


async def put(storage: SupabaseStorage, user_token: str) -> None:
    await storage.put(
        bucket="documents",
        path=PATH,
        content=b"bytes",
        content_type="text/plain",
        user_token=user_token,
    )


async def test_the_request_carries_the_callers_own_token_and_nothing_else() -> None:
    recorder = Recorder(httpx.Response(200, json={"Key": PATH}))
    user = token()
    await put(adapter(recorder), user)
    (request,) = recorder.requests
    assert request.method == "POST"
    assert str(request.url) == f"http://stack:54321/storage/v1/object/documents/{PATH}"
    assert request.headers["authorization"] == f"Bearer {user}"
    assert request.headers["x-upsert"] == "false"
    assert request.headers["content-type"] == "text/plain"
    assert "apikey" not in request.headers  # no key of the stack, only the user's token
    assert request.content == b"bytes"


@pytest.mark.parametrize("role", ["service_role", "anon", "supabase_admin", ""])
async def test_a_token_that_is_not_a_users_is_refused_before_any_request(
    role: str,
) -> None:
    recorder = Recorder(httpx.Response(200))
    with pytest.raises(StorageRefused):
        await put(adapter(recorder), token(role))
    assert recorder.requests == []


async def test_a_token_that_is_not_a_token_is_refused_before_any_request() -> None:
    recorder = Recorder(httpx.Response(200))
    with pytest.raises(StorageRefused):
        await put(adapter(recorder), "not-a-token")
    assert recorder.requests == []


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(403, json={"message": "no"}),
        httpx.Response(401),
        httpx.Response(409),
        # Storage answers a policy refusal with a 400 whose body says 403.
        httpx.Response(400, json={"statusCode": "403", "message": "violates policy"}),
        httpx.Response(400, json={"statusCode": 409}),
    ],
)
async def test_a_refusal_is_a_refusal(answer: httpx.Response) -> None:
    with pytest.raises(StorageRefused):
        await put(adapter(Recorder(answer)), token())


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(500),
        httpx.Response(502),
        httpx.Response(503, text="down"),
        httpx.Response(400, json={"statusCode": "400", "message": "bad"}),
        httpx.Response(400, text="not json"),
        httpx.ConnectError("refused"),
        httpx.ReadTimeout("slow"),
    ],
)
async def test_an_outage_is_unavailable(answer: httpx.Response | Exception) -> None:
    with pytest.raises(StorageUnavailable) as caught:
        await put(adapter(Recorder(answer)), token())
    assert "stack" not in str(caught.value)  # no address in the message


async def test_the_fake_keeps_what_it_is_given_and_records_the_token() -> None:
    fake = FakeStorage()
    user = token()
    await fake.put(
        bucket="documents",
        path=PATH,
        content=b"x",
        content_type="text/plain",
        user_token=user,
    )
    assert fake.objects == {("documents", PATH): b"x"}
    assert fake.calls == [(user, "documents", PATH, 1)]
    with pytest.raises(StorageRefused):  # never overwrites
        await fake.put(
            bucket="documents",
            path=PATH,
            content=b"y",
            content_type="text/plain",
            user_token=user,
        )
    fake.failure = StorageUnavailable("down")
    with pytest.raises(StorageUnavailable):
        await fake.put(
            bucket="documents",
            path="other",
            content=b"z",
            content_type="text/plain",
            user_token=user,
        )
    assert len(fake.objects) == 1 and len(fake.calls) == 3


# --- The S3 base (T378): settings, signing, the fake, and no vendor in the code ---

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

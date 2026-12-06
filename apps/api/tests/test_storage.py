"""`StoragePort` (T206): the adapter's requests and the answers it maps, with a
recording transport (no network), and the fake. The policies themselves are proved over
HTTP against the real Storage in `tests/tenant-isolation/test_storage_policies.py`."""

import httpx
import jwt
import pytest
from aibos_api.core.storage import (
    FakeStorage,
    StorageRefused,
    StorageUnavailable,
    SupabaseStorage,
)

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

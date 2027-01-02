"""T051: request limits. The body cap (step 1) and, in later steps, the per-account
rate limits and the business cap's refusals."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Iterator, MutableMapping
from contextlib import ExitStack, asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
from aibos_api.app import create_app
from aibos_api.core import rate_limit
from aibos_api.core.body_limit import EXEMPT, BodyLimitMiddleware, is_exempt
from aibos_api.core.db import UnsafeDatabaseRole
from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.core.rate_limit import DatabaseLimits, RequestLimits, SlidingWindow
from aibos_api.core.rate_limit_fake import MemoryLimits
from aibos_api.core.settings import ENV_FILE, Settings
from aibos_api.core.turns import TurnRunner
from aibos_api.modules.identity.businesses import require_room_for_one_more
from aibos_api.modules.identity.limits import (
    brain_write_limit,
    diary_write_limit,
    publish_limit,
)
from aibos_api.modules.identity.service import (
    UserContext,
    get_current_user,
    get_user_scope,
    get_user_session,
)
from aibos_api.modules.onboarding import messages as setup_chat
from aibos_api.modules.receptionist import conversations as practice_chat
from fastapi import FastAPI, Request
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from pydantic import ValidationError

CAP = 262144
BUSINESS = uuid4()
POLICIES = f"/v1/businesses/{BUSINESS}/brain/policies"
WEBHOOK = "/v1/webhooks/whatsapp"

Message = MutableMapping[str, Any]


def _json_of_size(size: int) -> bytes:
    """A JSON object of exactly `size` bytes."""
    overhead = len(b'{"x":""}')
    return b'{"x":"' + b"a" * (size - overhead) + b'"}'


def test_body_a_body_one_byte_over_the_cap_is_413_with_no_token_and_no_database(
    app: FastAPI,
) -> None:
    """The database URL is unreachable and no token is sent: no handler ran."""
    client = TestClient(app)
    for method, path in (("PUT", POLICIES), ("POST", "/v1/businesses")):
        response = client.request(
            method,
            path,
            content=_json_of_size(CAP + 1),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 413, path
        error = response.json()["error"]
        assert error["code"] == "request_too_large"
        assert error["request_id"] == response.headers["x-request-id"]
        assert "details" not in error


def test_body_exactly_the_cap_passes_the_middleware(app: FastAPI) -> None:
    response = TestClient(app).put(
        POLICIES,
        content=_json_of_size(CAP),
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 401  # got as far as sign-in


def test_body_the_cap_is_a_setting(make_app: Callable[..., FastAPI]) -> None:
    client = TestClient(make_app(request_body_max_bytes=1024))
    headers = {"content-type": "application/json"}
    assert (
        client.put(POLICIES, content=_json_of_size(1025), headers=headers).status_code
        == 413
    )
    assert (
        client.put(POLICIES, content=_json_of_size(1024), headers=headers).status_code
        == 401
    )


def test_body_a_client_request_id_is_kept_on_a_413(app: FastAPI) -> None:
    response = TestClient(app).put(
        POLICIES, content=b"x" * (CAP + 1), headers={"X-Request-ID": "mine-123"}
    )
    assert response.status_code == 413
    assert response.headers["x-request-id"] == "mine-123"
    assert response.json()["error"]["request_id"] == "mine-123"


# --- the middleware itself, over raw ASGI: what is pulled --------------------


class _Inner:
    """An application that reads the whole body, as FastAPI does, and answers 200."""

    def __init__(self) -> None:
        self.called = False
        self.read = 0

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        self.called = True
        more = True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                break
            self.read += len(message.get("body", b""))
            more = message.get("more_body", False)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


def _scope(path: str, headers: list[tuple[bytes, bytes]], method: str = "POST") -> Any:
    return {
        "type": "http",
        "method": method,
        "path": path,
        "headers": headers,
        "state": {"request_id": "rid"},
    }


async def _run(
    inner: Any, scope: Any, chunks: Callable[[], Message]
) -> tuple[list[Message], int]:
    sent: list[Message] = []
    pulled = 0

    async def receive() -> Message:
        nonlocal pulled
        pulled += 1
        return chunks()

    async def send(message: Message) -> None:
        sent.append(message)

    await BodyLimitMiddleware(inner, max_bytes=CAP)(scope, receive, send)
    return sent, pulled


def _status(sent: list[Message]) -> int:
    return int(next(m["status"] for m in sent if m["type"] == "http.response.start"))


@pytest.mark.anyio
async def test_body_a_declared_length_over_the_cap_pulls_no_byte() -> None:
    inner = _Inner()

    def never() -> Message:
        raise AssertionError("a body byte was pulled")

    sent, pulled = await _run(
        inner,
        _scope("/v1/businesses", [(b"content-length", str(CAP + 1).encode())]),
        never,
    )
    assert _status(sent) == 413
    assert pulled == 0 and not inner.called


@pytest.mark.anyio
async def test_body_a_chunked_body_stops_being_pulled_past_the_cap() -> None:
    inner = _Inner()
    chunk = 65536

    def endless() -> Message:  # 30 MB would be 480 of these, and never ends here
        return {"type": "http.request", "body": b"x" * chunk, "more_body": True}

    sent, pulled = await _run(inner, _scope(POLICIES, []), endless)
    assert _status(sent) == 413
    assert (
        json.loads(next(m["body"] for m in sent if m["type"] == "http.response.body"))[
            "error"
        ]["code"]
        == ErrorCode.REQUEST_TOO_LARGE
    )
    assert pulled * chunk <= CAP + chunk
    # What the application says after it was refused is dropped: one answer only.
    assert sum(m["type"] == "http.response.start" for m in sent) == 1


@pytest.mark.anyio
async def test_body_a_chunked_body_of_exactly_the_cap_passes() -> None:
    inner = _Inner()
    half = CAP // 2
    parts = [
        {"type": "http.request", "body": b"x" * half, "more_body": True},
        {"type": "http.request", "body": b"x" * half, "more_body": False},
    ]

    def two() -> Message:
        return parts.pop(0)

    sent, _ = await _run(inner, _scope(POLICIES, []), two)
    assert _status(sent) == 200 and inner.read == CAP


def _always(message: Message) -> Callable[[], Message]:
    return lambda: message


@pytest.mark.anyio
async def test_body_the_exempt_route_is_not_capped() -> None:
    for method, path in (("POST", WEBHOOK),):
        inner = _Inner()
        big = 3 * CAP
        body: Message = {"type": "http.request", "body": b"x" * big, "more_body": False}
        sent, _ = await _run(
            inner,
            _scope(path, [(b"content-length", str(big).encode())], method),
            _always(body),
        )
        assert _status(sent) == 200, path
        assert inner.read == big


# --- the route table ----------------------------------------------


def _concrete(path: str) -> str:
    out = path
    while "{" in out:
        start = out.index("{")
        out = out[:start] + str(uuid4()) + out[out.index("}") + 1 :]
    return out


def test_body_every_route_is_capped_but_the_exempt_one(app: FastAPI) -> None:
    exempt_seen: set[tuple[str, str]] = set()
    with_body = 0
    for route in iter_route_contexts(app.routes):
        original = route.original_route
        assert isinstance(original, APIRoute) and route.path is not None
        for method in sorted(route.methods or ()):
            concrete = _concrete(route.path)
            if is_exempt(method, concrete):
                exempt_seen.add((method, route.path))
                continue
            if original.body_field is not None:
                with_body += 1
    # A literal, not `set(EXEMPT)`: a second entry must fail here (T051 review R2).
    assert exempt_seen == {("POST", WEBHOOK)}
    assert set(EXEMPT) == exempt_seen
    assert with_body > 20  # the walk found the body routes


def test_body_a_route_with_a_body_outside_the_exempt_one_is_capped(
    app: FastAPI,
) -> None:
    """The exemption compares the whole path and the method, not a prefix."""
    assert is_exempt("POST", WEBHOOK)
    for method, path in (
        ("POST", f"/v1/businesses/{BUSINESS}/sources/uploads"),
        ("POST", f"/v1/businesses/{BUSINESS}/sources/website"),
        ("POST", WEBHOOK + "/x"),
        ("PUT", WEBHOOK),
        ("POST", "/v1/businesses"),
    ):
        assert not is_exempt(method, path), (method, path)


# --- the settings ----------------------------------------------

_LIMIT_SETTINGS = (
    ("request_body_max_bytes", 262144, 1024, 4194304),
    ("error_details_max_items", 50, 1, 500),
    ("error_details_max_chars", 200, 20, 2000),
    ("brain_write_rate_limit", 120, 1, 100000),
    ("brain_write_rate_window_seconds", 60, 1, 86400),
    ("publish_rate_limit", 20, 1, 100000),
    ("publish_rate_window_seconds", 600, 1, 86400),
    ("draft_start_rate_limit", 30, 1, 100000),
    ("draft_start_rate_window_seconds", 600, 1, 86400),
    ("max_businesses_per_account", 10, 1, 1000),
)


def test_settings_each_request_limit_has_its_default_and_its_bounds(
    make_settings: Callable[..., Settings],
) -> None:
    example = (ENV_FILE.parent / ".env.example").read_text(encoding="utf-8")
    for name, default, low, high in _LIMIT_SETTINGS:
        assert getattr(make_settings(), name) == default, name
        for good in (low, high):
            assert getattr(make_settings(**{name: good}), name) == good, name
        for bad in (low - 1, high + 1):
            with pytest.raises(ValidationError, match=name):
                make_settings(**{name: bad})
        assert f"# {name.upper()}=" in example, name


# --- the rate limits (step 2) ---------------------------------------------------------

BRAIN = f"/v1/businesses/{BUSINESS}/brain"
PUBLISH = f"/v1/businesses/{BUSINESS}/snapshots"
ROLLBACK = f"{PUBLISH}/rollback"
USER_A = str(uuid4())
USER_B = str(uuid4())


class Clock:
    """A clock a test moves."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def move(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def test_limiter_counts_a_window_and_says_when_a_slot_frees() -> None:
    now = [100.0]
    window = SlidingWindow(limit=3, window_seconds=60, clock=lambda: now[0])
    for second in (100.0, 101.0, 102.0):
        now[0] = second
        assert window.take("a") is None
    now[0] = 110.0
    assert window.take("a") == 50  # the first hit leaves at 160
    now[0] = 159.5
    assert window.take("a") == 1  # at least one second, rounded up
    now[0] = 160.0
    assert window.take("a") is None  # the first left; the refusals did not count
    assert window.take("a") == 1  # the second leaves at 161


def test_limiter_keys_do_not_share_a_window() -> None:
    window = SlidingWindow(limit=1, window_seconds=60, clock=lambda: 0.0)
    assert window.take("a") is None
    assert window.take("a") == 60
    assert window.take("b") is None


def test_limiter_drops_the_key_of_an_empty_window() -> None:
    now = [0.0]
    window = SlidingWindow(limit=2, window_seconds=10, clock=lambda: now[0])
    for key in ("a", "b", "c"):
        window.take(key)
    assert window.keys() == 3
    now[0] = 25.0
    window.take("d")  # a hit after a whole window sweeps the keys nobody used
    assert window.keys() == 1


@pytest.fixture
def limited(
    make_settings: Callable[..., Settings],
) -> Iterator[Callable[..., TestClient]]:
    """A client of an app whose sign-in is the `x-user` header (no header: the real
    401), the database unreachable, and a clock the test moves: a request that gets
    past a limit reaches the database and is 503, one the limit refuses is 429."""
    with ExitStack() as stack:

        def build(clock: Clock | None = None, **values: object) -> TestClient:
            def now() -> float:
                return (clock() if clock else datetime.now(UTC)).timestamp()

            app = create_app(
                make_settings(**values), clock=clock, limits=MemoryLimits(now)
            )

            async def header_user(request: Request) -> UserContext:
                if "x-user" not in request.headers:
                    raise AppError(
                        ErrorCode.UNAUTHENTICATED, 401, "Authentication is required."
                    )
                return UserContext(user_id=UUID(request.headers["x-user"]))

            app.dependency_overrides[get_current_user] = header_user
            return stack.enter_context(TestClient(app))  # runs the lifespan

        yield build


def _write(client: TestClient, user: str, business: UUID = BUSINESS) -> int:
    return client.put(
        f"/v1/businesses/{business}/brain/policies",
        json={},
        headers={"x-user": user},
    ).status_code


def test_rate_after_the_limit_is_429_with_retry_after_and_no_database_use(
    limited: Callable[..., TestClient],
) -> None:
    clock = Clock()
    client = limited(clock, brain_write_rate_limit=3)
    assert [_write(client, USER_A) for _ in range(3)] == [503, 503, 503]
    clock.move(10)
    response = client.put(f"{BRAIN}/policies", json={}, headers={"x-user": USER_A})
    assert response.status_code == 429
    assert response.headers["retry-after"] == "50"
    error = response.json()["error"]
    assert error["code"] == "rate_limited"
    assert error["request_id"] == response.headers["x-request-id"]
    clock.move(50)  # the first three are out of the window
    assert _write(client, USER_A) == 503


def test_rate_one_account_at_its_limit_does_not_limit_another(
    limited: Callable[..., TestClient],
) -> None:
    client = limited(Clock(), brain_write_rate_limit=1)
    other_business = uuid4()
    assert _write(client, USER_B) == 503
    assert _write(client, USER_B) == 429
    # A, on the same business and on another, has its own count.
    assert _write(client, USER_A) == 503
    assert _write(client, USER_A, other_business) == 429
    assert _write(client, str(uuid4()), other_business) == 503


def test_rate_no_token_is_401_and_never_429(limited: Callable[..., TestClient]) -> None:
    client = limited(Clock(), brain_write_rate_limit=1, publish_rate_limit=1)
    for _ in range(4):
        for method, path in (
            ("PUT", f"{BRAIN}/policies"),
            ("POST", PUBLISH),
            ("POST", ROLLBACK),
        ):
            assert client.request(method, path, json={}).status_code == 401


def test_rate_publish_and_rollback_share_one_counter_and_brain_writes_another(
    limited: Callable[..., TestClient],
) -> None:
    clock = Clock()
    client = limited(clock, publish_rate_limit=2, publish_rate_window_seconds=600)
    headers = {"x-user": USER_A}
    assert (
        client.post(
            PUBLISH, json={"approved_hash": "x" * 64}, headers=headers
        ).status_code
        != 429
    )
    assert (
        client.post(ROLLBACK, json={"version": 1}, headers=headers).status_code != 429
    )
    third = client.post(PUBLISH, json={"approved_hash": "x" * 64}, headers=headers)
    assert third.status_code == 429 and third.headers["retry-after"] == "600"
    assert (
        client.post(ROLLBACK, json={"version": 1}, headers=headers).status_code == 429
    )
    assert _write(client, USER_A) == 503  # Brain writes count apart
    clock.move(600)
    assert (
        client.post(ROLLBACK, json={"version": 1}, headers=headers).status_code != 429
    )


def test_rate_the_publish_window_is_a_setting(
    limited: Callable[..., TestClient],
) -> None:
    """A window of 30 s, not the default 600: Retry-After is 30, then it frees."""
    clock = Clock()
    client = limited(clock, publish_rate_limit=1, publish_rate_window_seconds=30)
    headers = {"x-user": USER_A}
    assert (
        client.post(
            PUBLISH, json={"approved_hash": "x" * 64}, headers=headers
        ).status_code
        != 429
    )
    refused = client.post(PUBLISH, json={"approved_hash": "x" * 64}, headers=headers)
    assert refused.status_code == 429 and refused.headers["retry-after"] == "30"
    clock.move(29)
    assert (
        client.post(ROLLBACK, json={"version": 1}, headers=headers).status_code == 429
    )
    clock.move(1)
    assert (
        client.post(ROLLBACK, json={"version": 1}, headers=headers).status_code != 429
    )


@pytest.mark.anyio
async def test_rate_the_draft_starts_are_settings(
    make_settings: Callable[..., Settings],
) -> None:
    """T368: 2 in 30 s, not the defaults. That the route counts a start on the draft,
    and only that, needs the database: `test_receptionist_routes.py`."""
    now = [0.0]
    settings = make_settings(
        draft_start_rate_limit=2, draft_start_rate_window_seconds=30
    )
    limits = RequestLimits.from_settings(settings, MemoryLimits(lambda: now[0]))
    user = UUID(USER_A)

    async def take() -> int:
        return await limits.take(_no_scope, user, limits.draft_starts)

    assert [await take() for _ in range(3)] == [0, 0, 30]
    now[0] = 30.0
    assert await take() == 0


def _no_scope() -> Any:
    raise AssertionError("the count kept in memory opens no session")


def test_rate_the_limits_are_settings(limited: Callable[..., TestClient]) -> None:
    clock = Clock()
    client = limited(clock, brain_write_rate_limit=2, brain_write_rate_window_seconds=5)
    assert [_write(client, USER_A) for _ in range(3)] == [503, 503, 429]
    clock.move(5)
    assert _write(client, USER_A) == 503


def _calls_of(route: Any) -> set[object]:
    def walk(dependant: Dependant) -> set[object]:
        found: set[object] = {dependant.call}
        for sub in dependant.dependencies:
            found |= walk(sub)
        return found

    return walk(route.dependant)


def test_rate_route_table_limits_every_write_of_the_brain_and_no_read(
    app: FastAPI,
) -> None:
    """Brain writes: every route of the Brain's write router and every decision on a
    suggestion (approve, in each of its forms, reject, link, bulk). Publish: the two
    POSTs. Nothing else, and no GET."""
    brain_writes: set[tuple[str, str]] = set()
    publishes: set[tuple[str, str]] = set()
    diary_writes: set[tuple[str, str]] = set()
    for route in iter_route_contexts(app.routes):
        assert route.path is not None
        calls = _calls_of(route)
        for method in route.methods or ():
            if brain_write_limit in calls:
                assert method != "GET", route.path
                brain_writes.add((method, route.path))
            if diary_write_limit in calls:
                diary_writes.add((method, route.path))
            if publish_limit in calls:
                assert method != "GET", route.path
                publishes.add((method, route.path))
    prefix = "/v1/businesses/{business_id}"
    # T354: the two reads of the switch count too: each of them reads Google.
    switch_reads = {
        ("GET", f"{prefix}/diary/switch"),
        ("GET", f"{prefix}/diary/switch/back"),
    }
    assert switch_reads <= diary_writes
    # T347: every write of the diary, and nothing but the diary.
    diary_writes -= switch_reads
    assert diary_writes == {
        (method, route.path)
        for route in iter_route_contexts(app.routes)
        for method in route.methods or ()
        if (route.path or "").startswith(f"{prefix}/diary/") and method != "GET"
    }
    # Nine of T347, six of T351, three of T373, six of T354, four of T394.
    assert len(diary_writes) == 28
    assert publishes == {
        ("POST", "/v1/businesses/{business_id}/snapshots"),
        ("POST", "/v1/businesses/{business_id}/snapshots/rollback"),
    }
    assert {p for _, p in brain_writes if p.startswith(f"{prefix}/brain/")} >= {
        f"{prefix}/brain/policies",
        f"{prefix}/brain/location",
        f"{prefix}/brain/services",
        f"{prefix}/brain/services/{{entry_id}}",
        f"{prefix}/brain/changes/{{change_id}}/undo",
        f"{prefix}/brain/nones/{{none_id}}/undo",
    }
    decisions = {p for _, p in brain_writes if "/proposals/" in p}
    assert {
        f"{prefix}/proposals/bulk-approve",
        f"{prefix}/proposals/{{proposal_id}}/approve",
        f"{prefix}/proposals/{{proposal_id}}/reject",
        f"{prefix}/proposals/{{proposal_id}}/link",
    } <= decisions
    assert all(
        p.startswith((f"{prefix}/brain/", f"{prefix}/proposals/"))
        for _, p in brain_writes
    )


# --- the count in the database (T383) -------------------------------------------------


def test_rate_the_real_app_counts_in_the_database(
    make_settings: Callable[..., Settings],
) -> None:
    """Never the fake unless a test hands one over."""
    app = create_app(make_settings())
    assert isinstance(app.state.limits.store, DatabaseLimits)


class Answering:
    """A user scope whose session answers every statement with `answer`, or raises it
    when it is an exception; `events` records the order."""

    def __init__(self, answer: object, events: list[str] | None = None) -> None:
        self.answer, self.events = answer, [] if events is None else events

    def __call__(self) -> Any:
        @asynccontextmanager
        async def scope() -> AsyncIterator["Answering"]:
            yield self

        return scope()

    async def execute(
        self, statement: Any, params: dict[str, Any] | None = None
    ) -> Any:
        self.events.append("count")
        if isinstance(self.answer, Exception):
            raise self.answer
        return SimpleNamespace(scalar_one=lambda: self.answer)


def _counted_app(make_settings: Callable[..., Settings], count: Answering) -> FastAPI:
    """The real app with the database's count answered by `count`, signed in as A. The
    route's own session records that it was opened, and any use of it is a 404, so a
    404 says the handler ran."""
    app = create_app(make_settings())

    async def header_user(request: Request) -> UserContext:
        return UserContext(user_id=UUID(USER_A))

    async def scope() -> Answering:
        return count

    async def session() -> AsyncIterator[Any]:
        count.events.append("session")

        async def used(*args: object, **kwargs: object) -> None:
            raise AppError(ErrorCode.NOT_FOUND, 404, "The handler used its session.")

        yield SimpleNamespace(execute=used)

    app.dependency_overrides[get_current_user] = header_user
    app.dependency_overrides[get_user_scope] = scope
    app.dependency_overrides[get_user_session] = session
    return app


@pytest.mark.parametrize(
    "answer",
    [
        RuntimeError("PRIVATE-DRIVER-TEXT"),
        TimeoutError(),
        None,
        -1,
        "0",
        True,
        1.5,
    ],
    ids=repr,
)
def test_rate_a_count_that_cannot_be_read_is_503_and_the_handler_never_runs(
    make_settings: Callable[..., Settings],
    logged: Callable[[], list[dict[str, object]]],
    answer: object,
) -> None:
    count = Answering(answer)
    with TestClient(_counted_app(make_settings, count)) as client:
        responses = [
            client.put(f"{BRAIN}/policies", json={}),
            client.post(PUBLISH, json={"approved_hash": "x" * 64}),
            client.post(f"/v1/businesses/{BUSINESS}/conversations", json=DRAFT),
        ]
    for response in responses:
        assert response.status_code == 503, response.text
        assert response.json()["error"]["code"] == "database_unavailable"
    assert count.events == ["count"] * 3  # no session was opened after it
    lines = logged()
    (line, *_) = [x for x in lines if x["message"] == "limit not counted"]
    if isinstance(answer, Exception):
        assert line["error"] == type(answer).__name__
    assert "PRIVATE-DRIVER-TEXT" not in json.dumps(lines)


DRAFT = {"draft": True}


def test_rate_a_draft_start_is_counted_before_the_session_and_only_for_the_draft(
    make_settings: Callable[..., Settings],
) -> None:
    """A body that is not valid counts nothing, a chat on a version counts nothing,
    and the draft's count comes before the request's own session opens."""
    count = Answering(0)
    url = f"/v1/businesses/{BUSINESS}/conversations"
    with TestClient(_counted_app(make_settings, count)) as client:
        for body in ({"draft": True, "version": 1}, {"draft": "maybe"}, {"x": 1}):
            assert client.post(url, json=body).status_code == 422, body
        bad = "/v1/businesses/not-an-id/conversations"
        assert client.post(bad, json=DRAFT).status_code == 422
        assert "count" not in count.events
        count.events.clear()
        for live in ({}, {"version": 1}, None):  # no draft: nothing to count
            assert client.post(url, json=live).status_code == 404, live
        assert count.events == ["session"] * 3
        count.events.clear()
        assert client.post(url, json=DRAFT).status_code == 404
        assert count.events == ["count", "session"]
        count.answer = 25
        refused = client.post(url, json=DRAFT)
    assert refused.status_code == 429 and refused.headers["retry-after"] == "25"
    assert count.events == ["count", "session", "count"]


@pytest.mark.anyio
async def test_rate_a_place_that_cannot_be_read_is_503_and_giving_one_back_never_raises(
    caplog: pytest.LogCaptureFixture,
) -> None:
    store = DatabaseLimits()
    business, place = uuid4(), uuid4()

    async def take(count: Answering) -> UUID | None:
        return await store.take_place(
            count, "turn", business, limit=5, lease_seconds=120
        )

    assert await take(Answering(place)) == place
    assert await take(Answering(None)) is None  # all are taken
    for bad in (RuntimeError(), "taken", 0):
        with pytest.raises(AppError) as refused:
            await take(Answering(bad))
        assert refused.value.code == ErrorCode.DATABASE_UNAVAILABLE, bad
    await store.leave_place(Answering(RuntimeError()), place)
    assert "place not given back" in [r.getMessage() for r in caplog.records]

    # A login that can bypass RLS is no outage: the same 503, but logged as an error.
    with pytest.raises(AppError) as unsafe:
        await take(Answering(UnsafeDatabaseRole("the login can bypass RLS")))
    assert unsafe.value.status_code == 503
    assert [
        (r.levelname, r.getMessage()) for r in caplog.records if r.levelname == "ERROR"
    ] == [("ERROR", "database login can bypass RLS; connection refused")]


@pytest.mark.anyio
async def test_limiter_the_fake_holds_places_for_their_lease() -> None:
    now = [0.0]
    store, business = MemoryLimits(lambda: now[0]), uuid4()

    async def take(kind: str = "turn") -> UUID | None:
        return await store.take_place(
            _no_scope, kind, business, limit=2, lease_seconds=10
        )

    first, second = await take(), await take()
    assert first and second and await take() is None
    assert await take("preferences_suggest")  # another kind has its own places
    await store.leave_place(_no_scope, first)
    await store.leave_place(_no_scope, first)
    assert await take() and await take() is None
    now[0] = 10.0  # every lease is over
    assert await take() and await take()


# --- the business cap (step 3) --------------------------------------------------------


# --- a salon's places and the answers that hold them (T383) ---------------------------


def test_limiter_a_place_lasts_as_long_as_both_chats_call_an_answer_running() -> None:
    assert (
        rate_limit.PLACE_LEASE_SECONDS
        == practice_chat.STALE_TURN_SECONDS
        == setup_chat.STALE_TURN_SECONDS
        == 120
    )


class Held(MemoryLimits):
    """A store whose take, or give-back, counts and then does not answer until `go`:
    a commit that is still on its way."""

    def __init__(self, what: str) -> None:
        super().__init__(clock=lambda: 0.0)
        self.what = what
        self.reached, self.go = asyncio.Event(), asyncio.Event()

    async def _hold(self, what: str) -> None:
        if what == self.what:
            self.reached.set()
            await self.go.wait()

    async def take_place(self, *args: Any, **kwargs: Any) -> UUID | None:
        place = await super().take_place(*args, **kwargs)
        await self._hold("take")
        return place

    async def leave_place(self, *args: Any) -> None:
        await self._hold("leave")
        await super().leave_place(*args)


async def _until(done: Callable[[], bool]) -> None:
    async with asyncio.timeout(2):
        while not done():
            await asyncio.sleep(0)


async def _answer() -> None:
    return None


def _held_by(store: MemoryLimits) -> int:
    return len(store._places)


@pytest.mark.anyio
async def test_limiter_a_refused_or_failed_place_gives_the_copys_own_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner, store = TurnRunner(), MemoryLimits(clock=lambda: 0.0)
    slots = [await runner.reserve(store, _no_scope, BUSINESS) for _ in range(5)]
    with pytest.raises(AppError) as refused:
        await runner.reserve(store, _no_scope, BUSINESS)
    assert (refused.value.code, refused.value.status_code) == (
        ErrorCode.RECEPTIONIST_BUSY,
        429,
    )
    assert refused.value.headers == {"Retry-After": "5"}
    assert runner._held == 5

    async def broken(*args: Any, **kwargs: Any) -> UUID | None:
        raise AppError(ErrorCode.DATABASE_UNAVAILABLE, 503, "no")

    monkeypatch.setattr(store, "take_place", broken)
    with pytest.raises(AppError) as unread:
        await runner.reserve(store, _no_scope, BUSINESS)
    assert unread.value.status_code == 503 and runner._held == 5

    # The copy's own limit is read first: a full copy asks the store for nothing.
    monkeypatch.setattr("aibos_api.core.turns.MAX_RUNNING_TURNS", 5)
    with pytest.raises(AppError) as full:
        await runner.reserve(store, _no_scope, uuid4())
    assert full.value.status_code == 429

    for slot in slots:
        await slot.release()
        await slot.release()  # twice is once
    assert runner._held == 0 and _held_by(store) == 0


@pytest.mark.anyio
async def test_limiter_a_caller_cancelled_while_it_takes_a_place_leaks_nothing() -> (
    None
):
    runner, store = TurnRunner(), Held("take")
    asking = asyncio.create_task(runner.reserve(store, _no_scope, BUSINESS))
    await store.reached.wait()
    assert _held_by(store) == 1
    asking.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asking
    assert runner._held == 0
    store.go.set()
    await _until(lambda: _held_by(store) == 0)


@pytest.mark.anyio
async def test_limiter_an_answer_cancelled_before_it_starts_gives_its_place_back() -> (
    None
):
    runner, store = TurnRunner(), MemoryLimits(clock=lambda: 0.0)
    slot = await runner.reserve(store, _no_scope, BUSINESS)
    task = runner.start(_answer(), slot)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await _until(lambda: _held_by(store) == 0)
    assert runner._held == 0 and runner.running == 0


@pytest.mark.anyio
async def test_limiter_an_answer_is_running_until_its_place_is_given_back() -> None:
    runner, store = TurnRunner(), Held("leave")
    runner.start(_answer(), await runner.reserve(store, _no_scope, BUSINESS))
    await store.reached.wait()
    assert (runner.running, _held_by(store)) == (1, 1)
    store.go.set()
    await _until(lambda: runner.running == 0)
    assert _held_by(store) == 0


@pytest.mark.anyio
async def test_limiter_a_give_back_that_hangs_holds_nobody_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It goes on by itself, and the lease frees the place if it never ends: so a stop
    waits for it no longer than `LEAVE_SECONDS`."""
    monkeypatch.setattr(rate_limit, "LEAVE_SECONDS", 0.05)
    runner, store = TurnRunner(), Held("leave")
    slot = await runner.reserve(store, _no_scope, BUSINESS)
    await asyncio.wait_for(slot.release(), 1)
    assert runner._held == 0 and _held_by(store) == 1
    store.go.set()
    await _until(lambda: _held_by(store) == 0)


@pytest.mark.anyio
async def test_limiter_a_stop_does_not_wait_for_ever_for_a_place(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rate_limit, "LEAVE_SECONDS", 0.05)
    store = MemoryLimits(clock=lambda: 0.0)
    place = await rate_limit.hold_place(
        store, _no_scope, "preferences_suggest", BUSINESS, limit=1
    )
    assert place is not None
    await asyncio.wait_for(rate_limit.settle(store), 1)  # still held: gives up
    assert _held_by(store) == 1
    await place.release()


class CountingSession:
    """Answers the count of what the caller created; records each statement."""

    def __init__(self, created: int) -> None:
        self.created = created
        self.statements: list[tuple[str, dict[str, Any]]] = []

    async def execute(
        self, statement: Any, params: dict[str, Any] | None = None
    ) -> Any:
        self.statements.append((str(statement).lower(), dict(params or {})))
        return SimpleNamespace(scalar_one=lambda: self.created)


@pytest.mark.anyio
async def test_cap_takes_the_users_lock_then_counts_what_they_created() -> None:
    user = UserContext(user_id=UUID(USER_A))
    session = CountingSession(created=9)
    await require_room_for_one_more(session, user, 10)  # type: ignore[arg-type]
    lock, count = session.statements
    assert "pg_advisory_xact_lock" in lock[0] and lock[1] == {"user_id": USER_A}
    # The caller's own rows, by creator: membership of another's is not counted.
    assert "from public.businesses" in count[0]
    assert "created_by = (select auth.uid())" in count[0]
    assert "business_members" not in count[0]


@pytest.mark.anyio
async def test_cap_at_the_limit_is_409_business_limit_reached() -> None:
    user = UserContext(user_id=UUID(USER_A))
    for most, created, refused in (
        (10, 10, True),
        (10, 11, True),
        (10, 9, False),
        (2, 2, True),
        (2, 1, False),
    ):
        session = CountingSession(created)
        if refused:
            with pytest.raises(AppError) as caught:
                await require_room_for_one_more(session, user, most)  # type: ignore[arg-type]
            assert caught.value.status_code == 409
            assert caught.value.code == ErrorCode.BUSINESS_LIMIT_REACHED
        else:
            await require_room_for_one_more(session, user, most)  # type: ignore[arg-type]


def test_cap_the_route_reads_the_setting(
    make_settings: Callable[..., Settings],
) -> None:
    """Through the app: the account has created 2 and the setting says 2, so the
    route is 409 `business_limit_reached`. A hardcoded 10 would let it through to
    the insert."""
    from aibos_api.modules.identity.service import get_user_session

    app = create_app(make_settings(max_businesses_per_account=2))

    async def header_user(request: Request) -> UserContext:
        return UserContext(user_id=UUID(USER_A))

    async def counting_session() -> AsyncIterator[CountingSession]:
        yield CountingSession(created=2)

    app.dependency_overrides[get_current_user] = header_user
    app.dependency_overrides[get_user_session] = counting_session
    with TestClient(app) as client:
        response = client.post(
            "/v1/businesses",
            json={"name": "Salon", "time_zone": "Asia/Jerusalem", "category": "other"},
        )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "business_limit_reached"

"""The document routes (T206 step 2, criteria 6 and 7), through HTTP on a throwaway
database: the real app, a real token, the real policies and the real queue function,
with the fake Storage (the policies on Storage itself are `test_storage_policies.py`'s).

What the tables and the policies refuse alone is the tenant-isolation suite's. Here:
what a caller of each route gets, and what is in the tables, in Storage and in the queue
afterwards. "Nothing stored" means the source, its pages, the audit event, the original
and the job, all of them."""

import asyncio
import hashlib
import importlib.util
import io
import json
import os
import threading
import time
import uuid
import zipfile
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory, session_scope
from aibos_api.core.jobs.port import JobQueueUnavailable, JobRejected
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.jobs.user import enqueue_from_user_transaction
from aibos_api.core.settings import Settings
from aibos_api.core.storage import (
    FakeStorage,
    StorageRefused,
    StorageUnavailable,
    SupabaseStorage,
)
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.sources import parsing, service
from aibos_api.modules.sources.jobs import EXTRACT, ExtractPayload
from aibos_api.modules.sources.parsing import ParseGate, parse_document
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
    throwaway,
)
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t206_"
ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "apps/api/tests/fixtures/documents"
TXT = (FIXTURES / "salon_utf8.txt").read_bytes()
PDF = (FIXTURES / "salon_chrome.pdf").read_bytes()
MAX_BYTES = 10 * 1024 * 1024


def _hostile() -> Any:
    """The step-1 builders of odd files (a scan, a locked PDF), loaded by path: the
    module sits in another test directory."""
    path = ROOT / "apps/api/tests/documents/support.py"
    spec = importlib.util.spec_from_file_location("t206_hostile_files", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


files = _hostile()


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t206_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


class Stack:
    """The app on the throwaway database with the fake Storage and the real queue."""

    def __init__(
        self, http: httpx.AsyncClient, storage: FakeStorage, target: Target
    ) -> None:
        self.http, self.storage, self.target = http, storage, target

    def jobs(self) -> list[str]:
        return self.target.sql(
            "select task_name || '|' || (args ->> 'business_id') || '|' || "
            "(args -> 'payload' ->> 'source_id') from procrastinate.procrastinate_jobs "
            "order by id"
        )

    def count(self, table: str, business: uuid.UUID) -> int:
        (n,) = self.target.sql(
            f"select count(*) from public.{table} where business_id = '{business}'"
        )
        return int(n)

    def events(self, business: uuid.UUID) -> list[str]:
        return self.target.sql(
            "select action || '|' || payload::text from public.audit_events "
            f"where business_id = '{business}' and action like 'knowledge_source.%' "
            "order by created_at, id"
        )

    def nothing_kept(self, business: uuid.UUID) -> None:
        assert self.count("knowledge_sources", business) == 0
        assert self.count("documents", business) == 0
        assert self.events(business) == []
        assert self.jobs() == []

    async def upload(
        self,
        business: uuid.UUID,
        user: AuthUser,
        data: bytes,
        name: str = "מחירון.txt",
        **headers: str,
    ) -> httpx.Response:
        return await self.http.post(
            f"/v1/businesses/{business}/sources/files",
            params={"name": name},
            content=data,
            headers={**bearer(user), **headers},
        )

    async def listing(self, business: uuid.UUID, user: AuthUser) -> httpx.Response:
        return await self.http.get(
            f"/v1/businesses/{business}/sources", headers=bearer(user)
        )


@asynccontextmanager
async def serving(
    target: Target,
    *,
    storage: FakeStorage | None = None,
    jobs: Any = None,
    clock: Callable[[], datetime] | None = None,
    settings: Settings | None = None,
) -> AsyncIterator[Stack]:
    """The app on `target`'s database with a fake Storage (or the one given), the real
    queue (or the one given) and, where a test says, its own clock or settings."""
    storage = storage if storage is not None else FakeStorage()
    queue = jobs or ProcrastinateJobQueue(target.settings, [EXTRACT])
    config = settings or target.settings
    app = create_app(config, storage=storage, jobs=queue, clock=clock)
    engine = create_engine(config)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    target.sql("delete from procrastinate.procrastinate_jobs")
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://t"
        ) as client:
            yield Stack(client, storage, target)
    finally:
        await engine.dispose()
        target.sql("delete from procrastinate.procrastinate_jobs")


@pytest.fixture
async def stack(throwaway: Target) -> AsyncIterator[Stack]:
    async with serving(throwaway) as made:
        yield made


@pytest.fixture
def owner(auth_users: AuthUsers) -> AuthUser:
    return auth_users[0]


@pytest.fixture
def salon(throwaway: Target, owner: AuthUser) -> uuid.UUID:
    (business,) = seed(throwaway, Seed(owner.id))
    return business


# --- criterion 6: the upload ----------------------------------------------------------


async def test_an_owner_uploads_a_document_and_everything_is_there(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    response = await stack.upload(salon, owner, TXT, name="תוכנית/מחירון.txt")
    assert response.status_code == 201, response.text
    body = response.json()
    source = body["source"]
    assert body["duplicate"] is False
    assert (source["status"], source["file_type"], source["kind"]) == (
        "queued",
        "txt",
        "file",
    )
    # The name is cleaned (no path), the size and the pages are the file's.
    assert source["name"] == "מחירון.txt"
    assert source["size_bytes"] == len(TXT) and source["pages"] == 1
    assert source["characters"] > 0 and source["failure_code"] is None
    source_id = source["id"]
    # The original, at `<business>/<source>`, written with the caller's own token.
    assert stack.storage.objects == {("documents", f"{salon}/{source_id}"): TXT}
    assert [(call[0], call[1], call[2]) for call in stack.storage.calls] == [
        (owner.token, "documents", f"{salon}/{source_id}")
    ]
    # Its text per page, the audit event (codes and counts only), one job.
    assert stack.target.sql(
        "select position || '|' || page_number || '|' || char_length(text) "
        f"from public.documents where business_id = '{salon}' "
        f"and source_id = '{source_id}'"
    ) == [f"1|1|{source['characters']}"]
    (event,) = stack.events(salon)
    action, payload = event.split("|", 1)
    assert action == "knowledge_source.added"
    assert json.loads(payload) == {
        "file_type": "txt",
        "pages": 1,
        "size_bytes": len(TXT),
    }
    assert stack.jobs() == [f"sources.extract|{salon}|{source_id}"]
    assert stack.target.sql(
        f"select created_by = '{owner.id}' from public.knowledge_sources "
        f"where id = '{source_id}'"
    ) == ["t"]


async def test_a_user_route_enqueues_with_no_queue_or_job_role_for_the_api_login(
    stack: Stack, throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    """T043 criterion 7 (ADR-044): the upload route enqueues the extraction through
    `aibos_enqueue_v1` with the API's login holding no membership of the queue role
    or the job role. In CI (mode A) the login is the real `aibos_api`; before the
    window, the fixture's stand-in of it. The same login, on its own connection, is
    refused `SET ROLE` for both roles and may become no role but `authenticated`."""
    response = await stack.upload(salon, owner, TXT)
    assert response.status_code == 201, response.text
    assert stack.jobs() == [
        f"sources.extract|{salon}|{response.json()['source']['id']}"
    ]
    engine = create_engine(throwaway.settings)
    factory = create_session_factory(engine)
    try:
        async with session_scope(factory) as session:
            reachable = (
                await session.execute(
                    text(
                        "select coalesce(string_agg(rolname::text, ',' order by "
                        "rolname), '') from pg_roles where rolname <> current_user "
                        "and rolname <> 'authenticated' "
                        "and pg_has_role(current_user, oid, 'SET')"
                    )
                )
            ).scalar_one()
        assert reachable == ""
        for role in ("aibos_queue", "aibos_job"):
            with pytest.raises(DBAPIError) as refused:
                async with session_scope(factory) as session:
                    await session.execute(text(f"set local role {role}"))
            assert getattr(refused.value.orig, "sqlstate", None) == "42501", role
    finally:
        await engine.dispose()


async def test_the_audit_event_holds_codes_and_counts_only(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    await stack.upload(salon, owner, PDF, name="x.pdf")
    (event,) = stack.target.sql(
        "select payload::text from public.audit_events "
        f"where business_id = '{salon}' and action = 'knowledge_source.added'"
    )
    payload = json.loads(event)
    assert set(payload) == {"file_type", "pages", "size_bytes"}
    assert payload["file_type"] == "pdf" and payload["size_bytes"] == len(PDF)
    assert "x.pdf" not in event  # the name is no part of an audit payload


@pytest.mark.parametrize("role", ["owner", "administrator"])
async def test_owner_and_administrator_may_upload(
    stack: Stack, throwaway: Target, auth_users: AuthUsers, role: str
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id, role=role))
    response = await stack.upload(business, auth_users[0], PDF, name="a.pdf")
    assert response.status_code == 201, response.text
    assert response.json()["source"]["file_type"] == "pdf"
    assert len(stack.jobs()) == 1


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_operator_and_viewer_are_refused_before_a_byte_is_read(
    stack: Stack, throwaway: Target, auth_users: AuthUsers, role: str
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id, role=role))
    # Too large as well: the role answers first, so the refusal is the role's.
    response = await stack.upload(business, auth_users[0], b"x" * (MAX_BYTES + 1))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    assert stack.storage.calls == []
    stack.nothing_kept(business)


async def test_a_stranger_gets_not_found_and_a_signed_out_caller_401(
    stack: Stack, salon: uuid.UUID, auth_users: AuthUsers
) -> None:
    stranger = await stack.upload(salon, auth_users[1], TXT)
    missing = await stack.upload(uuid.uuid4(), auth_users[1], TXT)
    assert stranger.status_code == 404
    assert stranger.json()["error"]["code"] == "not_found"
    assert (stranger.json()["error"]["message"], stranger.status_code) == (
        missing.json()["error"]["message"],
        missing.status_code,
    )
    out = await stack.http.post(f"/v1/businesses/{salon}/sources/files", content=TXT)
    assert out.status_code == 401
    assert stack.storage.calls == []
    stack.nothing_kept(salon)


async def test_the_same_bytes_are_one_source_and_queue_no_second_job(
    stack: Stack, salon: uuid.UUID, owner: AuthUser, throwaway: Target
) -> None:
    first = await stack.upload(salon, owner, TXT)
    again = await stack.upload(salon, owner, TXT, name="another name.txt")
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["duplicate"] is True
    assert again.json()["source"]["id"] == first.json()["source"]["id"]
    assert again.json()["source"]["name"] == first.json()["source"]["name"]
    assert len(stack.storage.calls) == 1  # nothing was parsed or stored the second time
    assert len(stack.jobs()) == 1 and stack.count("knowledge_sources", salon) == 1
    assert len(stack.events(salon)) == 1
    # Another business may upload the same bytes: the key starts with `business_id`.
    (other,) = seed(throwaway, Seed(owner.id, "Other"))
    third = await stack.upload(other, owner, TXT)
    assert third.status_code == 201 and third.json()["duplicate"] is False


async def test_a_failed_source_is_queued_again_by_the_same_bytes(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    source = (await stack.upload(salon, owner, TXT)).json()["source"]["id"]
    stack.target.sql(
        "update public.knowledge_sources set status = 'failed', "
        f"failure_code = 'model_unavailable' where id = '{source}'"
    )
    again = await stack.upload(salon, owner, TXT)
    assert again.status_code == 200
    body = again.json()
    assert (body["duplicate"], body["source"]["status"]) == (True, "queued")
    assert body["source"]["failure_code"] is None
    assert stack.jobs() == [f"sources.extract|{salon}|{source}"] * 2
    actions = [event.split("|")[0] for event in stack.events(salon)]
    assert actions == ["knowledge_source.added", "knowledge_source.queued_again"]
    assert len(stack.storage.calls) == 1


@pytest.mark.parametrize(
    ("status", "age", "queued"),
    [
        ("queued", "20 minutes", True),
        ("reading", "20 minutes", True),
        ("queued", "5 minutes", False),
        ("reading", "5 minutes", False),
        ("done", "20 minutes", False),
    ],
)
async def test_a_stalled_source_is_queued_again_and_a_live_one_is_not(
    stack: Stack,
    salon: uuid.UUID,
    owner: AuthUser,
    status: str,
    age: str,
    queued: bool,
) -> None:
    await stack.upload(salon, owner, TXT)
    stack.target.sql(
        f"update public.knowledge_sources set status = '{status}', "
        f"updated_at = now() - interval '{age}' where business_id = '{salon}'"
    )
    again = await stack.upload(salon, owner, TXT)
    assert again.status_code == 200 and again.json()["duplicate"] is True
    assert len(stack.jobs()) == (2 if queued else 1)
    assert again.json()["source"]["status"] == ("queued" if queued else status)


class DownQueue:
    """A queue that cannot take a job, as when the database stalls in `enqueue`."""

    async def enqueue(self, *args: Any, **kwargs: Any) -> int:
        raise JobQueueUnavailable("the job queue could not take the job")


async def test_queue_down_is_503_and_nothing_is_kept(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    storage = FakeStorage()
    app = create_app(throwaway.settings, storage=storage, jobs=DownQueue())  # type: ignore[arg-type]
    engine = create_engine(throwaway.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            stack = Stack(http, storage, throwaway)
            response = await stack.upload(salon, owner, TXT)
    finally:
        await engine.dispose()
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "unavailable"
    # The original may be orphaned (KA-9); the database holds nothing.
    stack.nothing_kept(salon)


async def test_storage_down_is_503_and_nothing_is_kept(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    stack.storage.failure = StorageUnavailable("down")
    response = await stack.upload(salon, owner, TXT)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "unavailable"
    assert stack.storage.objects == {}
    stack.nothing_kept(salon)


async def test_no_storage_or_no_queue_in_the_app_is_503_not_a_crash(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    app = create_app(throwaway.settings)  # a process without them, as in other tests
    engine = create_engine(throwaway.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            response = await Stack(http, FakeStorage(), throwaway).upload(
                salon, owner, TXT
            )
    finally:
        await engine.dispose()
    assert (response.status_code, response.json()["error"]["code"]) == (
        503,
        "unavailable",
    )


REFUSALS = {
    "file_empty": (b"", 422),
    "file_too_large": (b"x" * (MAX_BYTES + 1), 413),
    "file_too_long": ("א".encode() * 60_001, 422),
    "file_is_image": (files.JPEG, 415),
    "file_no_text": (files.scanned_pdf(1), 422),
    "file_encrypted": (files.locked_pdf(["secret page"], "pw"), 422),
    "file_type_unsupported": (files.EXE, 415),
    "file_unreadable": (b"%PDF-1.4\nthis is not a pdf", 422),
}


@pytest.mark.parametrize("code", sorted(REFUSALS))
async def test_each_refusal_has_its_code_and_stores_nothing(
    stack: Stack, salon: uuid.UUID, owner: AuthUser, code: str
) -> None:
    data, status = REFUSALS[code]
    response = await stack.upload(salon, owner, data)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    assert stack.storage.calls == [] and stack.storage.objects == {}
    stack.nothing_kept(salon)


async def test_a_form_instead_of_the_file_is_refused(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    response = await stack.upload(
        salon, owner, TXT, **{"content-type": "multipart/form-data; boundary=x"}
    )
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "file_type_unsupported"
    stack.nothing_kept(salon)


async def test_a_declared_length_over_the_limit_is_refused_without_reading_the_body(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    async def body() -> AsyncIterator[bytes]:
        yield b"x"
        raise AssertionError("the body was read after its declared length refused it")

    response = await stack.http.post(
        f"/v1/businesses/{salon}/sources/files",
        content=body(),
        headers={**bearer(owner), "content-length": str(MAX_BYTES + 1)},
    )
    assert response.status_code == 413
    stack.nothing_kept(salon)


async def test_the_original_is_sent_as_the_owner_with_no_key_of_the_stack(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    """The real adapter against a recording transport: the one request carries the
    owner's own token (role `authenticated`) and no `apikey`."""
    import jwt

    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"Key": "k"})

    storage = SupabaseStorage(
        "http://stack:54321", transport=httpx.MockTransport(answer)
    )
    app = create_app(
        throwaway.settings,
        storage=storage,
        jobs=ProcrastinateJobQueue(throwaway.settings, [EXTRACT]),
    )
    engine = create_engine(throwaway.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            response = await Stack(http, FakeStorage(), throwaway).upload(
                salon, owner, TXT
            )
    finally:
        await engine.dispose()
        throwaway.sql("delete from procrastinate.procrastinate_jobs")
    assert response.status_code == 201, response.text
    (request,) = seen
    assert request.headers["authorization"] == f"Bearer {owner.token}"
    claims = jwt.decode(owner.token, options={"verify_signature": False})
    assert claims["role"] == "authenticated" and claims["sub"] == str(owner.id)
    assert "apikey" not in request.headers


# --- the enqueue from a user's transaction (ADR-018 decision 8) -------------------


async def test_a_user_transaction_enqueues_once_and_is_the_user_again(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    queue = ProcrastinateJobQueue(throwaway.settings, [EXTRACT])
    engine = create_engine(throwaway.settings)
    factory = create_session_factory(engine)
    source = uuid.uuid4()
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    try:
        async with user_session_scope(factory, UserContext(user_id=owner.id)) as s:
            who = text("select current_user::text")
            assert (await s.execute(who)).scalar_one() == "authenticated"
            await enqueue_from_user_transaction(
                queue,
                s,
                EXTRACT,
                business_id=salon,
                payload=ExtractPayload(source_id=source),
            )
            assert (await s.execute(who)).scalar_one() == "authenticated"
            # A refusal inside the call leaves the role back as the user's too.
            with pytest.raises(JobRejected):
                await enqueue_from_user_transaction(
                    queue,
                    s,
                    EXTRACT,
                    business_id=salon,
                    payload=object(),  # type: ignore[type-var]
                )
            assert (await s.execute(who)).scalar_one() == "authenticated"
        assert throwaway.sql(
            "select task_name, args ->> 'business_id' from "
            "procrastinate.procrastinate_jobs"
        ) == [f"sources.extract|{salon}"]
        # A transaction that rolls back leaves no job behind.
        with pytest.raises(RuntimeError):
            async with user_session_scope(factory, UserContext(user_id=owner.id)) as s:
                await enqueue_from_user_transaction(
                    queue,
                    s,
                    EXTRACT,
                    business_id=salon,
                    payload=ExtractPayload(source_id=uuid.uuid4()),
                )
                raise RuntimeError("the route failed after the enqueue")
        assert len(throwaway.sql("select 1 from procrastinate.procrastinate_jobs")) == 1
    finally:
        await engine.dispose()
        throwaway.sql("delete from procrastinate.procrastinate_jobs")


# --- criterion 7: the list ------------------------------------------------------------


async def test_every_member_lists_the_sources_newest_first(
    stack: Stack, throwaway: Target, owner: AuthUser, auth_users: AuthUsers
) -> None:
    (business,) = seed(throwaway, Seed(owner.id))
    throwaway.sql(
        "insert into public.business_members (business_id, user_id, role) values "
        f"('{business}', '{auth_users[1].id}', 'viewer')"
    )
    first = (await stack.upload(business, owner, TXT, name="one.txt")).json()
    second = (await stack.upload(business, owner, PDF, name="two.pdf")).json()
    for who in (owner, auth_users[1]):  # the owner and a viewer
        response = await stack.listing(business, who)
        assert response.status_code == 200, response.text
        sources = response.json()["sources"]
        assert [s["name"] for s in sources] == ["two.pdf", "one.txt"]
        assert [s["id"] for s in sources] == [
            second["source"]["id"],
            first["source"]["id"],
        ]
        assert {s["status"] for s in sources} == {"queued"}
        assert all(
            s[key] == 0
            for s in sources
            for key in (
                "suggested_count",
                "known_count",
                "dropped_count",
                "over_cap_count",
                "rejected_before_count",
            )
        )
    # What reading found shows up as it is stored.
    throwaway.sql(
        "update public.knowledge_sources set status = 'done', suggested_count = 4, "
        f"known_count = 1, dropped_count = 2 where id = '{first['source']['id']}'"
    )
    sources = (await stack.listing(business, owner)).json()["sources"]
    done = next(s for s in sources if s["name"] == "one.txt")
    assert (done["status"], done["suggested_count"], done["known_count"]) == (
        "done",
        4,
        1,
    )
    assert done["dropped_count"] == 2


async def test_a_source_nothing_has_moved_for_15_minutes_is_listed_as_stalled(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    await stack.upload(salon, owner, TXT)
    for status, age, shown in (
        ("queued", "14 minutes", "queued"),
        ("queued", "16 minutes", "stalled"),
        ("reading", "16 minutes", "stalled"),
        ("done", "16 minutes", "done"),
        ("failed", "16 minutes", "failed"),
    ):
        failure = ", failure_code = 'timeout'" if status == "failed" else ""
        stack.target.sql(
            f"update public.knowledge_sources set status = '{status}'{failure}, "
            f"updated_at = now() - interval '{age}' where business_id = '{salon}'"
        )
        (source,) = (await stack.listing(salon, owner)).json()["sources"]
        assert source["status"] == shown, (status, age)


async def test_a_stranger_cannot_list_and_a_new_business_has_none(
    stack: Stack, salon: uuid.UUID, owner: AuthUser, auth_users: AuthUsers
) -> None:
    assert (await stack.listing(salon, owner)).json() == {"sources": []}
    await stack.upload(salon, owner, TXT)
    foreign = await stack.listing(salon, auth_users[1])
    assert foreign.status_code == 404
    assert foreign.json()["error"]["code"] == "not_found"
    signed_out = await stack.http.get(f"/v1/businesses/{salon}/sources")
    assert signed_out.status_code == 401


# --- the fix pass: bounds, the role in the write transaction, the odd inputs ----------


class Gated(FakeStorage):
    """A Storage whose `put` waits, so a test holds an upload in its long phase."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def put(self, **kwargs: Any) -> None:
        self.entered.set()
        await self.release.wait()
        await super().put(**kwargs)


async def test_a_second_upload_of_a_business_while_one_is_read_gets_429(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    """Review S1: one upload in flight per business."""
    gated = Gated()
    async with serving(throwaway, storage=gated) as stack:
        first = asyncio.create_task(stack.upload(salon, owner, TXT))
        await gated.entered.wait()
        second = await stack.upload(salon, owner, PDF)
        assert second.status_code == 429
        assert second.json()["error"]["code"] == "upload_in_progress"
        assert second.headers["retry-after"]
        # Another business of the same owner is not held by it.
        (other,) = seed(throwaway, Seed(owner.id, "Other"))
        assert (await stack.listing(other, owner)).status_code == 200
        gated.release.set()
        assert (await first).status_code == 201
        # The slot is given back when the transaction has ended.
        third = await stack.upload(salon, owner, PDF)
        assert third.status_code == 201, third.text
        assert stack.count("knowledge_sources", salon) == 2
        assert len(stack.jobs()) == 2


async def test_the_same_bytes_registered_twice_are_one_source(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    """The unique key still answers a race that the in-process gate cannot see (another
    API process): one after the other, and two at once."""
    engine = create_engine(throwaway.settings)
    factory = create_session_factory(engine)
    document = parse_document(TXT)
    sha = "a" * 64

    async def register() -> tuple[uuid.UUID, bool]:
        async with user_session_scope(factory, UserContext(user_id=owner.id)) as s:
            source, created = await service.register_file(
                s,
                salon,
                source_id=uuid.uuid4(),
                name="a.txt",
                file_type="txt",
                size_bytes=len(TXT),
                sha256=sha,
                document=document,
            )
        return source.id, created

    try:
        first = await register()
        again = await register()
        assert (first[1], again[1]) == (True, False) and first[0] == again[0]
        sha = "b" * 64
        one, two = await asyncio.gather(register(), register())
        assert sorted([one[1], two[1]]) == [False, True] and one[0] == two[0]
    finally:
        await engine.dispose()
    assert throwaway.sql(
        f"select count(*) from public.knowledge_sources where business_id = '{salon}'"
    ) == ["2"]
    assert throwaway.sql(
        f"select count(*) from public.documents where business_id = '{salon}'"
    ) == ["2"]  # a page each: the loser wrote none
    assert (
        len(
            throwaway.sql(
                "select 1 from public.audit_events "
                "where action = 'knowledge_source.added' "
                f"and business_id = '{salon}'"
            )
        )
        == 2
    )


async def test_a_full_parse_pool_answers_503_at_once_and_starves_nothing_else(
    throwaway: Target,
    owner: AuthUser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review S1: two parser threads of their own. Held by two slow files, a third
    upload is refused 503 `unavailable` at once (no waiting), and the loop's default
    pool, where every request's token check runs, is not touched."""
    gate = ParseGate(workers=2)
    release = threading.Event()
    real = parsing.parse_document

    def blocked(data: bytes) -> Any:
        release.wait(20)
        return real(data)

    monkeypatch.setattr(parsing, "PARSER", gate)
    monkeypatch.setattr(parsing, "parse_document", blocked)
    first, second, third = seed(
        throwaway, Seed(owner.id, "1"), Seed(owner.id, "2"), Seed(owner.id, "3")
    )
    async with serving(throwaway) as stack:
        holders = [
            asyncio.create_task(stack.upload(first, owner, TXT)),
            asyncio.create_task(stack.upload(second, owner, PDF)),
        ]
        async with asyncio.timeout(10):
            while gate.busy < 2:
                await asyncio.sleep(0.01)
        started = time.monotonic()
        refused = await stack.upload(third, owner, b"a different file\n" * 4)
        assert time.monotonic() - started < 2
        assert (refused.status_code, refused.json()["error"]["code"]) == (
            503,
            "unavailable",
        )
        # The token check (a thread of the default pool) still answers at once.
        listed = await stack.listing(third, owner)
        assert listed.status_code == 200
        stack.nothing_kept(third)
        release.set()
        assert [r.status_code for r in await asyncio.gather(*holders)] == [201, 201]
    assert gate.busy == 0  # a slot is given back when its thread ends


async def seed_sources(
    target: Target, business: uuid.UUID, count: int, created_at: str, *, first: int = 0
) -> None:
    target.sql(
        "insert into public.knowledge_sources (business_id, kind, name, file_type, "
        "size_bytes, sha256, pages, characters, created_at) "
        f"select '{business}', 'file', 'n' || g, 'txt', 1, "
        f"md5(g::text) || md5((g + 7)::text), 1, 1, '{created_at}' "
        f"from generate_series({first + 1}, {first + count}) g"
    )


@pytest.mark.parametrize(
    ("created_at", "expected"),
    [
        # The business is in Asia/Jerusalem (UTC+2 in December); the clock says
        # 2026-12-06 22:30 UTC, which is 00:30 on 7 December there.
        ("2026-12-06 22:10:00+00", 429),  # 00:10 on the 7th: today, so it counts
        ("2026-12-06 21:30:00+00", 201),  # 23:30 on the 6th: yesterday, it does not
    ],
)
async def test_50_new_documents_a_day_in_the_business_time_zone(
    throwaway: Target,
    salon: uuid.UUID,
    owner: AuthUser,
    created_at: str,
    expected: int,
) -> None:
    clock = lambda: datetime(2026, 12, 6, 22, 30, tzinfo=UTC)  # noqa: E731
    await seed_sources(throwaway, salon, 50, created_at)
    async with serving(throwaway, clock=clock) as stack:
        response = await stack.upload(salon, owner, TXT)
        assert response.status_code == expected, response.text
        if expected == 429:
            assert response.json()["error"]["code"] == "upload_limit"
            assert stack.storage.calls == [] and stack.jobs() == []
            # The same bytes add nothing, so they cost nothing: a repeat is still
            # answered, and another business is not counted with this one.
            throwaway.sql(
                "update public.knowledge_sources set sha256 = "
                f"'{hashlib.sha256(TXT).hexdigest()}' "
                f"where business_id = '{salon}' and name = 'n1'"
            )
            assert (await stack.upload(salon, owner, TXT)).status_code == 200
            (other,) = seed(throwaway, Seed(owner.id, "Other"))
            assert (await stack.upload(other, owner, PDF)).status_code == 201


CAP_CLOCK = lambda: datetime(2026, 12, 6, 22, 30, tzinfo=UTC)  # noqa: E731


def spoil(target: Target, source: str, state: str) -> None:
    """A source the way a failed reading or a stuck worker leaves it."""
    if state == "failed":
        target.sql(
            "update public.knowledge_sources set status = 'failed', "
            f"failure_code = 'timeout' where id = '{source}'"
        )
    else:
        target.sql(
            "update public.knowledge_sources set status = 'queued', "
            f"updated_at = now() - interval '20 minutes' where id = '{source}'"
        )


@pytest.mark.parametrize("state", ["failed", "stalled"])
async def test_at_the_daily_cap_the_same_bytes_of_a_failed_or_stalled_source_are_429(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser, state: str
) -> None:
    """T051: queueing a source again is a reading like a new one, so at the cap it is
    refused in the write transaction: no job, no `queued_again` event, the source as it
    was (the website route does the same)."""
    await seed_sources(throwaway, salon, 49, "2026-12-06 22:10:00+00")
    async with serving(throwaway, clock=CAP_CLOCK) as stack:
        first = await stack.upload(salon, owner, TXT)  # the 50th of the day
        assert first.status_code == 201, first.text
        source = first.json()["source"]["id"]
        spoil(throwaway, source, state)
        again = await stack.upload(salon, owner, TXT)
        assert again.status_code == 429, again.text
        assert again.json()["error"]["code"] == "upload_limit"
        assert stack.jobs() == [f"sources.extract|{salon}|{source}"]
        assert [e.split("|")[0] for e in stack.events(salon)] == [
            "knowledge_source.added"
        ]
        assert throwaway.sql(
            f"select status from public.knowledge_sources where id = '{source}'"
        ) == ["failed" if state == "failed" else "queued"]
        # The cap is the whole of the refusal: a queued duplicate is still 200 below.


@pytest.mark.parametrize("state", ["failed", "stalled"])
async def test_under_the_daily_cap_a_failed_or_stalled_source_is_queued_again(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser, state: str
) -> None:
    await seed_sources(throwaway, salon, 48, "2026-12-06 22:10:00+00")
    async with serving(throwaway, clock=CAP_CLOCK) as stack:
        source = (await stack.upload(salon, owner, TXT)).json()["source"]["id"]
        spoil(throwaway, source, state)  # 49 today: one reading left
        again = await stack.upload(salon, owner, TXT)
        assert again.status_code == 200, again.text
        assert (again.json()["duplicate"], again.json()["source"]["status"]) == (
            True,
            "queued",
        )
        assert stack.jobs() == [f"sources.extract|{salon}|{source}"] * 2
        assert [e.split("|")[0] for e in stack.events(salon)] == [
            "knowledge_source.added",
            "knowledge_source.queued_again",
        ]


async def test_at_the_daily_cap_a_queued_duplicate_is_still_200_with_no_job(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    await seed_sources(throwaway, salon, 49, "2026-12-06 22:10:00+00")
    async with serving(throwaway, clock=CAP_CLOCK) as stack:
        source = (await stack.upload(salon, owner, TXT)).json()["source"]["id"]
        again = await stack.upload(salon, owner, TXT)
        assert again.status_code == 200, again.text
        assert again.json()["duplicate"] is True
        assert stack.jobs() == [f"sources.extract|{salon}|{source}"]
        assert len(stack.events(salon)) == 1


# --- T051: the general body limit does not reach the upload --------------------------


def big_docx(extra_bytes: int) -> bytes:
    """A real DOCX of about `extra_bytes` more than the fixture: one stored part that no
    relationship points to, so the reader skips it. (A TXT of 1 MB is not possible: text
    over 60,000 characters is refused as `file_too_long`.)"""
    out = io.BytesIO((FIXTURES / "salon_pages.docx").read_bytes())
    with zipfile.ZipFile(out, "a", zipfile.ZIP_STORED) as archive:
        archive.writestr("customXml/padding.bin", os.urandom(extra_bytes))
    return out.getvalue()


async def test_an_upload_of_1_mb_is_not_cut_by_the_256_kb_body_limit(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    data = big_docx(1_000_000)
    assert len(data) > 1_000_000
    response = await stack.upload(salon, owner, data, name="big.docx")
    assert response.status_code == 201, response.text
    assert response.json()["source"]["file_type"] == "docx"
    assert len(stack.jobs()) == 1


async def test_a_1_mb_text_is_read_and_refused_for_its_length_not_for_the_body_limit(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    response = await stack.upload(salon, owner, b"x" * 1_000_000)
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "file_too_long"
    stack.nothing_kept(salon)


async def test_a_role_lost_during_the_upload_is_refused_in_the_write_transaction(
    throwaway: Target, owner: AuthUser
) -> None:
    """Review R1: the early role check is as old as the parse and the Storage call. A
    demoted owner gets 403, and a removed one 404, with nothing written."""

    class Demoting(FakeStorage):
        def __init__(self, sql: str) -> None:
            super().__init__()
            self.sql = sql

        async def put(self, **kwargs: Any) -> None:
            await super().put(**kwargs)
            throwaway.sql(self.sql)

    for change, expected in (
        ("update public.business_members set role = 'viewer'", (403, "forbidden")),
        ("delete from public.business_members", (404, "not_found")),
    ):
        (business,) = seed(throwaway, Seed(owner.id))
        sql = f"{change} where business_id = '{business}'"
        async with serving(throwaway, storage=Demoting(sql)) as stack:
            response = await stack.upload(business, owner, TXT)
            assert (response.status_code, response.json()["error"]["code"]) == expected
            stack.nothing_kept(business)


async def test_a_role_lost_while_the_body_arrives_stops_a_queue_again_too(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    """Review S4: the same bytes reach no Storage call, so only the write transaction's
    own check can stop a demoted owner from queueing a failed source again."""
    source = (await stack.upload(salon, owner, TXT)).json()["source"]["id"]
    stack.target.sql(
        "update public.knowledge_sources set status = 'failed', "
        f"failure_code = 'timeout' where id = '{source}'"
    )

    async def body() -> AsyncIterator[bytes]:
        yield TXT[:10]
        stack.target.sql(
            "update public.business_members set role = 'viewer' "
            f"where business_id = '{salon}'"
        )
        yield TXT[10:]

    response = await stack.http.post(
        f"/v1/businesses/{salon}/sources/files", content=body(), headers=bearer(owner)
    )
    assert response.status_code == 403
    assert stack.target.sql(
        f"select status from public.knowledge_sources where id = '{source}'"
    ) == ["failed"]
    assert len(stack.jobs()) == 1 and len(stack.events(salon)) == 1


async def test_a_token_that_ran_out_during_the_upload_is_401_not_500(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    """Review R3: Storage refuses an expired token. The app's clock says it is two hours
    later; the answer is 401 so the web app signs in again. With the clock right, the
    same refusal is 403 (T051)."""
    refusing = FakeStorage(failure=StorageRefused("no"))
    later = lambda: datetime.now(UTC) + timedelta(hours=2)  # noqa: E731
    async with serving(throwaway, storage=refusing, clock=later) as stack:
        response = await stack.upload(salon, owner, TXT)
        assert (response.status_code, response.json()["error"]["code"]) == (
            401,
            "unauthenticated",
        )
        assert response.headers["www-authenticate"] == "Bearer"
        stack.nothing_kept(salon)
    # T051: with the clock right the token is still good, so the refusal is Storage's
    # policy saying this caller may not upload (a role lost since the check): 403, no
    # source, no job, no original, and the business's one slot is given back.
    async with serving(throwaway, storage=refusing) as stack:
        response = await stack.upload(salon, owner, TXT)
        assert (response.status_code, response.json()["error"]["code"]) == (
            403,
            "forbidden",
        )
        stack.nothing_kept(salon)
        assert refusing.objects == {}
        refusing.failure = None
        again = await stack.upload(salon, owner, TXT)
        assert again.status_code == 201, again.text


async def test_a_database_error_inside_the_queue_is_503_and_the_role_is_the_users(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    """Review R4: a REAL failure inside the queue's savepoint (the function is in a
    schema that is not there). The role is `authenticated` again, the transaction is
    usable, and the route answers 503 with nothing kept."""
    broken = ProcrastinateJobQueue(
        throwaway.settings, [EXTRACT], schema="no_queue_here"
    )
    engine = create_engine(throwaway.settings)
    factory = create_session_factory(engine)
    try:
        async with user_session_scope(factory, UserContext(user_id=owner.id)) as s:
            with pytest.raises(JobQueueUnavailable):
                await enqueue_from_user_transaction(
                    broken,
                    s,
                    EXTRACT,
                    business_id=salon,
                    payload=ExtractPayload(source_id=uuid.uuid4()),
                )
            who = (await s.execute(text("select current_user::text"))).scalar_one()
            assert who == "authenticated"
            assert (await s.execute(text("select 1"))).scalar_one() == 1
    finally:
        await engine.dispose()
    async with serving(throwaway, jobs=broken) as stack:
        response = await stack.upload(salon, owner, TXT)
        assert (response.status_code, response.json()["error"]["code"]) == (
            503,
            "unavailable",
        )
        stack.nothing_kept(salon)


async def test_a_chunked_body_over_the_limit_is_refused_while_it_streams(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    """Review Q1: no `content-length` to refuse on. The server stops reading at the
    limit: of 40 MiB offered, at most the limit and one chunk were taken. (Parsing would
    refuse the size too, but only after all of it was held in memory.)"""
    chunk = 1024 * 1024
    sent = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal sent
        for _ in range(40):
            sent += chunk
            yield b"x" * chunk

    response = await stack.http.post(
        f"/v1/businesses/{salon}/sources/files", content=body(), headers=bearer(owner)
    )
    assert (response.status_code, response.json()["error"]["code"]) == (
        413,
        "file_too_large",
    )
    assert sent <= MAX_BYTES + 2 * chunk
    assert stack.storage.calls == []
    stack.nothing_kept(salon)


async def test_a_pdf_with_an_empty_page_keeps_its_page_numbers_and_counts_it(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    """Review Q2: a page with no text is counted, not stored, so a page's number is not
    its position: step 3's "עמ׳ N" rests on this."""
    pdf = files.pdf_with_text(
        [
            "First page with enough letters to be read",
            "",
            "Third page with enough letters to be read",
        ]
    )
    response = await stack.upload(salon, owner, pdf, name="three.pdf")
    assert response.status_code == 201, response.text
    source = response.json()["source"]
    assert (source["pages"], source["pages_without_text"]) == (3, 1)
    assert stack.target.sql(
        "select position || '|' || page_number || '|' || (text like 'First%')::text "
        "|| '|' || (text like 'Third%')::text from public.documents "
        f"where source_id = '{source['id']}' order by position"
    ) == ["1|1|true|false", "2|3|false|true"]
    assert source["characters"] > 0


async def test_a_name_over_1000_characters_is_a_validation_error_and_nothing_else(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    response = await stack.upload(salon, owner, TXT, name="x" * 1001)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert stack.storage.calls == []
    stack.nothing_kept(salon)
    # 1000 characters are fine, and the stored name is cut to 200.
    ok = await stack.upload(salon, owner, TXT, name="y" * 996 + ".txt")
    assert ok.status_code == 201 and len(ok.json()["source"]["name"]) <= 200


async def test_a_database_that_is_down_is_503_on_the_upload_and_the_list(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser, settings: Settings
) -> None:
    """Review Q6: the role check of the long phase, and the list, answer
    `database_unavailable` and not a 500."""
    url = throwaway.settings.engine_url.set(port=1)  # nothing listens there
    down = throwaway.settings.model_copy(
        update={"database_url": SecretStr(url.render_as_string(hide_password=False))}
    )
    async with serving(throwaway, settings=down) as stack:
        for response in (
            await stack.upload(salon, owner, TXT),
            await stack.listing(salon, owner),
        ):
            assert response.status_code == 503, response.text
            assert response.json()["error"]["code"] == "database_unavailable"
        assert stack.storage.calls == []

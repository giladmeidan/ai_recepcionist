"""The document routes (T206 step 2, criteria 6 and 7), through HTTP on a throwaway
database: the real app, a real token, the real policies and the real queue function,
with the fake Storage (the policies on Storage itself are `test_storage_policies.py`'s).

What the tables and the policies refuse alone is the tenant-isolation suite's. Here:
what a caller of each route gets, and what is in the tables, in Storage and in the queue
afterwards. "Nothing stored" means the source, its pages, the audit event, the original
and the job, all of them."""

import asyncio
import importlib.util
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.jobs.port import JobQueueUnavailable, JobRejected
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.jobs.user import enqueue_from_user_transaction
from aibos_api.core.storage import FakeStorage, StorageUnavailable, SupabaseStorage
from aibos_api.modules.identity.service import UserContext, user_session_scope
from aibos_api.modules.sources.jobs import EXTRACT, ExtractPayload
from sqlalchemy import text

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


@pytest.fixture
async def stack(throwaway: Target) -> AsyncIterator[Stack]:
    storage = FakeStorage()
    queue = ProcrastinateJobQueue(throwaway.settings, [EXTRACT])
    app = create_app(throwaway.settings, storage=storage, jobs=queue)
    engine = create_engine(throwaway.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    throwaway.sql("delete from procrastinate.procrastinate_jobs")
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://t"
        ) as client:
            yield Stack(client, storage, throwaway)
    finally:
        await engine.dispose()
        throwaway.sql("delete from procrastinate.procrastinate_jobs")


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


async def test_two_uploads_of_the_same_bytes_at_once_give_one_source_and_one_job(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    first, second = await asyncio.gather(
        stack.upload(salon, owner, PDF, name="a.pdf"),
        stack.upload(salon, owner, PDF, name="b.pdf"),
    )
    assert sorted([first.status_code, second.status_code]) == [200, 201]
    assert stack.count("knowledge_sources", salon) == 1
    assert len(stack.jobs()) == 1
    assert first.json()["source"]["id"] == second.json()["source"]["id"]
    assert [r.json()["duplicate"] for r in (first, second)].count(False) == 1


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

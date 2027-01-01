"""The two upload routes of T378 (the start, and "finished") and its migration, on a
throwaway database with the real app, real tokens, the real policies and queue function,
and the fake storage. `FakeStorage.request` is the browser's `PUT`; what a real server
does with a signed address is `test_storage_contract.py`'s."""

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import psycopg
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.jobs.port import JobQueueUnavailable
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.core.logs import JsonFormatter
from aibos_api.core.storage import FakeStorage, StoragePort
from aibos_api.core.storage_s3 import S3Storage
from aibos_api.modules.sources.jobs import EXTRACT
from pydantic import SecretStr

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
    throwaway,
)
from tests.support.throwaway_db import (
    ADMIN_PASSWORD,
    ADMIN_USER,
    MIGRATIONS,
    throwaway_database,
)

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

MAX_BYTES = 10 * 1024 * 1024
CONTENT = b"price list\n"
NOW = datetime(2026, 12, 6, 22, 30, tzinfo=UTC)  # 00:30 on the 7th in Jerusalem
TODAY = "2026-12-06 22:10:00+00"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    with throwaway_database(
        "t378_", MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


class Stack:
    def __init__(
        self, http: httpx.AsyncClient, storage: StoragePort, target: Target
    ) -> None:
        self.http, self.target = http, target
        self.storage = storage

    @property
    def fake(self) -> FakeStorage:
        assert isinstance(self.storage, FakeStorage)
        return self.storage

    async def start(
        self,
        business: uuid.UUID,
        user: AuthUser | None,
        name: str = "מחירון.txt",
        size: int = len(CONTENT),
    ) -> httpx.Response:
        return await self.http.post(
            f"/v1/businesses/{business}/sources/uploads",
            json={"name": name, "size": size},
            headers=bearer(user) if user else {},
        )

    async def finished(
        self, business: uuid.UUID, user: AuthUser | None, source: str
    ) -> httpx.Response:
        return await self.http.post(
            f"/v1/businesses/{business}/sources/uploads/{source}/finished",
            headers=bearer(user) if user else {},
        )

    async def listed(self, business: uuid.UUID, user: AuthUser) -> list[dict[str, Any]]:
        response = await self.http.get(
            f"/v1/businesses/{business}/sources", headers=bearer(user)
        )
        assert response.status_code == 200, response.text
        sources: list[dict[str, Any]] = response.json()["sources"]
        return sources

    def jobs(self) -> list[str]:
        return self.target.sql(
            "select task_name || '|' || (args ->> 'business_id') || '|' || "
            "(args -> 'payload' ->> 'source_id') from procrastinate.procrastinate_jobs "
            "order by id"
        )

    def row(self, source: str, columns: str = "status") -> str:
        (value,) = self.target.sql(
            f"select {columns} from public.knowledge_sources where id = '{source}'"
        )
        return value

    def count(self, business: uuid.UUID) -> int:
        (n,) = self.target.sql(
            "select count(*) from public.knowledge_sources "
            f"where business_id = '{business}'"
        )
        return int(n)

    def events(self, business: uuid.UUID) -> list[str]:
        return self.target.sql(
            "select action || '|' || payload::text from public.audit_events "
            f"where business_id = '{business}' and action like 'knowledge_source.%' "
            "order by created_at, id"
        )

    def nothing_kept(self, business: uuid.UUID) -> None:
        assert self.count(business) == 0
        assert self.events(business) == []
        assert self.jobs() == []
        if isinstance(self.storage, FakeStorage):
            assert self.storage.operations == []  # no address was signed


@asynccontextmanager
async def serving(
    target: Target,
    *,
    storage: StoragePort | None = None,
    jobs: Any = None,
    clock: Callable[[], datetime] | None = None,
    bare: bool = False,
) -> AsyncIterator[Stack]:
    """The app on `target`'s database. `bare`: with no storage and no queue."""
    storage = storage if storage is not None else FakeStorage()
    queue = jobs or ProcrastinateJobQueue(target.settings, [EXTRACT])
    app = create_app(
        target.settings,
        uploads=None if bare else storage,
        jobs=None if bare else queue,
        clock=clock,
    )
    engine = create_engine(target.settings)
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


def code_of(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


async def started(stack: Stack, business: uuid.UUID, user: AuthUser) -> str:
    response = await stack.start(business, user)
    assert response.status_code == 201, response.text
    source: str = response.json()["source"]["id"]
    return source


# --- the start ------------------------------------------------------------------------


async def test_a_start_writes_the_source_as_uploading_and_signs_one_address(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    storage = FakeStorage(clock=lambda: NOW)
    async with serving(throwaway, storage=storage) as stack:
        response = await stack.start(salon, owner, name="תוכנית/מחירון.txt")
        assert response.status_code == 201, response.text
        assert response.headers["cache-control"] == "no-store"
        source, upload = response.json()["source"], response.json()["upload"]
        assert (source["status"], source["kind"], source["file_type"]) == (
            "uploading",
            "file",
            "txt",
        )
        assert source["name"] == "מחירון.txt"  # cleaned: no path
        assert (source["size_bytes"], source["pages"]) == (len(CONTENT), 0)
        assert source["failure_code"] is None
        assert upload["headers"] == {"Content-Type": "text/plain", "If-None-Match": "*"}
        assert datetime.fromisoformat(upload["expires_at"]) == NOW + timedelta(
            seconds=600
        )
        assert stack.row(source["id"], "status || '|' || coalesce(sha256, '-')") == (
            "uploading|-"
        )
        # The address takes exactly this file, at the row's own storage path.
        headers = upload["headers"]
        assert storage.request("PUT", upload["url"], content=CONTENT + b"x") == 403
        assert (
            storage.request("PUT", upload["url"], headers=headers, content=CONTENT)
            == 200
        )
        assert list(storage.objects) == [
            ("documents", stack.row(source["id"], "storage_path"))
        ]
        assert stack.row(source["id"], "storage_path") == f"{salon}/{source['id']}"
        (event,) = stack.events(salon)
        action, payload = event.split("|", 1)
        assert action == "knowledge_source.added"
        assert json.loads(payload) == {"file_type": "txt", "size_bytes": len(CONTENT)}
        assert stack.jobs() == []
        # The address is said once: the list never holds it.
        (listed,) = await stack.listed(salon, owner)
        assert listed["status"] == "uploading"
        assert upload["url"] not in json.dumps(listed)


@pytest.mark.parametrize(
    ("name", "file_type", "content_type"),
    [
        ("a.pdf", "pdf", "application/pdf"),
        ("A.PDF", "pdf", "application/pdf"),
        (
            "b.Docx",
            "docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        ("c.txt", "txt", "text/plain"),
        ("d.e.CSV", "csv", "text/csv"),
        ("x" * 400 + ".pdf", "pdf", "application/pdf"),
    ],
)
async def test_the_name_decides_the_signed_type(
    stack: Stack,
    salon: uuid.UUID,
    owner: AuthUser,
    name: str,
    file_type: str,
    content_type: str,
) -> None:
    response = await stack.start(salon, owner, name=name, size=MAX_BYTES)
    assert response.status_code == 201, response.text
    assert response.json()["source"]["file_type"] == file_type
    assert response.json()["upload"]["headers"]["Content-Type"] == content_type


@pytest.mark.parametrize(
    ("name", "size", "expected"),
    [
        ("a.txt", 0, (422, "file_empty")),
        ("a.txt", MAX_BYTES + 1, (413, "file_too_large")),
        ("a.png", 5, (415, "file_type_unsupported")),
        ("a.doc", 5, (415, "file_type_unsupported")),
        ("pdf", 5, (415, "file_type_unsupported")),
        ("a.pdf.exe", 5, (415, "file_type_unsupported")),
        ("", 5, (415, "file_type_unsupported")),
        ("a.txt", -1, (422, "validation_error")),
        ("n" * 1000 + ".txt", 5, (422, "validation_error")),
    ],
)
async def test_the_start_refuses_and_keeps_nothing(
    stack: Stack,
    salon: uuid.UUID,
    owner: AuthUser,
    name: str,
    size: int,
    expected: tuple[int, str],
) -> None:
    assert code_of(await stack.start(salon, owner, name=name, size=size)) == expected
    stack.nothing_kept(salon)


async def test_both_routes_are_json_under_the_ordinary_body_limit(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    big = b" " * (256 * 1024 + 1)
    for path in ("uploads", f"uploads/{uuid.uuid4()}/finished"):
        response = await stack.http.post(
            f"/v1/businesses/{salon}/sources/{path}",
            content=big,
            headers={**bearer(owner), "content-type": "application/json"},
        )
        assert code_of(response) == (413, "request_too_large"), path
    stack.nothing_kept(salon)


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_operator_and_viewer_get_403_on_both_routes(
    stack: Stack, throwaway: Target, auth_users: AuthUsers, role: str
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id, role=role))
    assert code_of(await stack.start(business, auth_users[0])) == (403, "forbidden")
    # A body that would be refused for itself: the role answers first.
    assert code_of(await stack.start(business, auth_users[0], size=0)) == (
        403,
        "forbidden",
    )
    stack.nothing_kept(business)
    assert code_of(
        await stack.finished(business, auth_users[0], str(uuid.uuid4()))
    ) == (403, "forbidden")


async def test_an_administrator_uploads_and_a_stranger_and_signed_out_do_not(
    stack: Stack, throwaway: Target, auth_users: AuthUsers
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id, role="administrator"))
    assert code_of(await stack.start(business, auth_users[1])) == (404, "not_found")
    assert code_of(await stack.start(business, None)) == (401, "unauthenticated")
    stack.nothing_kept(business)
    source = await started(stack, business, auth_users[0])
    assert code_of(await stack.finished(business, auth_users[1], source)) == (
        404,
        "not_found",
    )
    assert code_of(await stack.finished(business, None, source)) == (
        401,
        "unauthenticated",
    )
    assert stack.jobs() == [] and stack.row(source) == "uploading"
    assert (await stack.finished(business, auth_users[0], source)).status_code == 200


# --- "finished" -----------------------------------------------------------------------


async def test_finished_queues_the_source_with_one_job(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    source = await started(stack, salon, owner)
    response = await stack.finished(salon, owner, source)
    assert response.status_code == 200, response.text
    assert (response.json()["id"], response.json()["status"]) == (source, "queued")
    assert stack.jobs() == [f"sources.extract|{salon}|{source}"]
    # No file was asked about: the API's key cannot read. The worker finds out.
    assert [operation for operation, _ in stack.fake.operations] == ["sign"]


async def test_finished_sent_twice_is_one_job(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    source = await started(stack, salon, owner)
    first = await stack.finished(salon, owner, source)
    again = await stack.finished(salon, owner, source)
    assert (first.status_code, again.status_code) == (200, 200)
    assert again.json()["status"] == "queued"
    assert len(stack.jobs()) == 1


@asynccontextmanager
async def holding(target: Target, sql: str) -> AsyncIterator[Callable[[int], Any]]:
    """A transaction of the test's own that ran `sql` and keeps its locks until the
    block ends. The yielded function waits until `n` sessions of the database wait."""
    url = target.settings.engine_url
    with psycopg.connect(
        host=url.host,
        port=url.port,
        user=ADMIN_USER,
        password=ADMIN_PASSWORD,
        dbname=target.database,
    ) as connection:
        connection.execute(sql)  # type: ignore[arg-type]

        async def waiting(n: int) -> None:
            async with asyncio.timeout(2):
                while True:
                    (found,) = target.sql(
                        "select count(*) from pg_stat_activity where datname = "
                        f"'{target.database}' and wait_event_type = 'Lock'"
                    )
                    if int(found) >= n:
                        return
                    await asyncio.sleep(0.02)

        try:
            yield waiting
        finally:
            connection.rollback()


async def test_finished_twice_at_the_same_moment_is_one_job(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    source = await started(stack, salon, owner)
    async with holding(
        stack.target,
        f"select 1 from public.knowledge_sources where id = '{source}' for update",
    ) as waiting:
        calls = [
            asyncio.create_task(stack.finished(salon, owner, source)) for _ in range(2)
        ]
        await waiting(2)
    answers = await asyncio.gather(*calls)
    assert [a.status_code for a in answers] == [200, 200]
    assert {a.json()["status"] for a in answers} == {"queued"}
    assert stack.jobs() == [f"sources.extract|{salon}|{source}"]


async def test_never_finished_shows_unfinished_after_15_minutes_and_blocks_nothing(
    stack: Stack, salon: uuid.UUID, owner: AuthUser
) -> None:
    source = await started(stack, salon, owner)
    for age, shown, failure in (
        ("14 minutes", "uploading", None),
        ("16 minutes", "failed", "upload_unfinished"),
    ):
        stack.target.sql(
            "update public.knowledge_sources set "
            f"updated_at = now() - interval '{age}' where id = '{source}'"
        )
        (listed,) = await stack.listed(salon, owner)
        assert (listed["status"], listed["failure_code"]) == (shown, failure), age
    # Computed, never stored; and the same file starts again as a new source.
    assert stack.row(source, "status || '|' || coalesce(failure_code, '-')") == (
        "uploading|-"
    )
    again = await started(stack, salon, owner)
    assert again != source and stack.jobs() == []
    # "Finished" is accepted at any age.
    late = await stack.finished(salon, owner, source)
    assert (late.status_code, late.json()["status"]) == (200, "queued")
    assert late.json()["failure_code"] is None
    assert stack.jobs() == [f"sources.extract|{salon}|{source}"]


@pytest.mark.parametrize("status", ["reading", "done", "failed"])
async def test_finished_late_leaves_a_source_the_worker_moved_as_it_is(
    stack: Stack, salon: uuid.UUID, owner: AuthUser, status: str
) -> None:
    source = await started(stack, salon, owner)
    extra = {
        "reading": "",
        "done": ", sha256 = repeat('a', 64), pages = 1, characters = 1",
        "failed": ", failure_code = 'upload_missing'",
    }[status]
    stack.target.sql(
        f"update public.knowledge_sources set status = '{status}'{extra} "
        f"where id = '{source}'"
    )
    response = await stack.finished(salon, owner, source)
    assert (response.status_code, response.json()["status"]) == (200, status)
    assert stack.jobs() == []


async def test_finished_for_no_upload_of_this_business_is_404(
    stack: Stack, throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    website, (other,) = uuid.uuid4(), seed(throwaway, Seed(owner.id, "Other"))
    throwaway.sql(
        "insert into public.knowledge_sources (business_id, id, kind, name, address) "
        f"values ('{salon}', '{website}', 'website', 'h.example', "
        "'https://h.example/')"
    )
    elsewhere = await started(stack, other, owner)
    for source in (str(website), elsewhere, str(uuid.uuid4())):
        assert code_of(await stack.finished(salon, owner, source)) == (404, "not_found")
    assert stack.jobs() == [] and stack.row(elsewhere) == "uploading"


class DownQueue:
    async def enqueue(self, *args: Any, **kwargs: Any) -> int:
        raise JobQueueUnavailable("the job queue could not take the job")


async def test_a_queue_that_is_down_is_503_and_finished_can_be_sent_again(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    async with serving(throwaway, jobs=DownQueue()) as stack:
        source = await started(stack, salon, owner)
        response = await stack.finished(salon, owner, source)
        assert code_of(response) == (503, "unavailable")
        assert stack.row(source) == "uploading"  # the move went with the job
    async with serving(throwaway) as stack:
        assert (await stack.finished(salon, owner, source)).status_code == 200
        assert len(stack.jobs()) == 1


async def test_without_storage_or_a_queue_the_routes_answer_503(
    throwaway: Target,
    salon: uuid.UUID,
    owner: AuthUser,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async with serving(throwaway, bare=True) as stack:
        assert code_of(await stack.start(salon, owner)) == (503, "unavailable")
        stack.nothing_kept(salon)
        assert "file storage is not set up" in caplog.messages
        assert code_of(await stack.finished(salon, owner, str(uuid.uuid4()))) == (
            503,
            "unavailable",
        )


# --- the daily cap --------------------------------------------------------------------


def seed_todays_uploads(target: Target, business: uuid.UUID, count: int) -> None:
    """`count` sources made today, in every state an upload can be left in."""
    target.sql(
        "insert into public.knowledge_sources (business_id, kind, name, file_type, "
        "size_bytes, sha256, pages, characters, status, failure_code, created_at) "
        f"select '{business}', 'file', 'n' || g, 'txt', 1, "
        "case when g % 5 = 4 then md5(g::text) || md5(g::text) end, "
        "case when g % 5 = 4 then 1 else 0 end, "
        "case when g % 5 = 4 then 1 else 0 end, "
        "(array['uploading','failed','failed','failed','done'])[g % 5 + 1], "
        "(array[null,'file_too_large','duplicate','upload_missing',null])[g % 5 + 1], "
        f"'{TODAY}' from generate_series(1, {count}) g"
    )


async def test_the_51st_start_of_a_day_is_429_whatever_became_of_the_50(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    seed_todays_uploads(throwaway, salon, 49)
    async with serving(throwaway, clock=lambda: NOW) as stack:
        assert (await stack.start(salon, owner)).status_code == 201
        refused = await stack.start(salon, owner, name="one more.txt")
        assert code_of(refused) == (429, "upload_limit")
        assert stack.count(salon) == 50
        assert len(stack.fake.operations) == 1  # no address for the refused one
        (other,) = seed(throwaway, Seed(owner.id, "Other"))
        assert (await stack.start(other, owner)).status_code == 201


async def test_two_starts_at_the_same_moment_at_49_give_one(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    seed_todays_uploads(throwaway, salon, 49)
    async with serving(throwaway, clock=lambda: NOW) as stack:
        async with holding(
            throwaway,
            "select pg_advisory_xact_lock(hashtext('sources.upload'), "
            f"hashtext('{salon}'))",
        ) as waiting:
            calls = [asyncio.create_task(stack.start(salon, owner)) for _ in range(2)]
            await waiting(2)
        answers = await asyncio.gather(*calls)
        assert sorted(a.status_code for a in answers) == [201, 429]
        assert stack.count(salon) == 50


# --- the address is a secret ----------------------------------------------------------


class Lines(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.setFormatter(JsonFormatter())
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record) + str(record.__dict__))


async def test_no_log_holds_the_address_or_a_key_at_debug(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    """The real adapter with planted keys (signing makes no request)."""
    secret, key_id = "PLANTEDSECRET" + "s" * 27, "PLANTEDKEYID1234"
    storage = S3Storage(
        endpoint_url="http://127.0.0.1:1",
        region="us-east-1",
        bucket="documents",
        key_id=key_id,
        key_secret=SecretStr(secret),
    )
    root, lines = logging.getLogger(), Lines()
    level = root.level
    async with serving(throwaway, storage=storage) as stack:
        root.addHandler(lines)
        root.setLevel(logging.DEBUG)
        try:
            response = await stack.start(salon, owner)
            source = response.json()["source"]["id"]
            await stack.finished(salon, owner, source)
            listed = await stack.listed(salon, owner)
        finally:
            root.removeHandler(lines)
            root.setLevel(level)
    url = response.json()["upload"]["url"]
    signature = url.split("X-Amz-Signature=")[1].split("&")[0]
    assert lines.lines, "nothing was logged at all"
    for planted in (secret, key_id, signature, "X-Amz-"):
        assert not [x for x in lines.lines if planted in x], planted
    # The secret is in no answer. (The key's id is part of any signed address.)
    assert secret not in response.text
    assert signature not in json.dumps(listed)


# --- the migration --------------------------------------------------------------------


def insert_source(target: Target, business: uuid.UUID, **values: str) -> str | None:
    """The constraint that refused the row, or None when it went in."""
    row = {"kind": "'file'", "name": "'n'", "file_type": "'txt'", "size_bytes": "1"}
    row.update(values)
    url = target.settings.engine_url
    try:
        with psycopg.connect(
            host=url.host,
            port=url.port,
            user=ADMIN_USER,
            password=ADMIN_PASSWORD,
            dbname=target.database,
        ) as connection:
            connection.execute(
                f"insert into public.knowledge_sources (business_id, {', '.join(row)}) "
                f"values ('{business}', {', '.join(row.values())})"  # type: ignore[arg-type]
            )
    except (psycopg.errors.CheckViolation, psycopg.errors.UniqueViolation) as error:
        return error.diag.constraint_name
    return None


def test_a_hash_is_one_live_source_and_any_number_of_failed_ones(
    throwaway: Target, salon: uuid.UUID
) -> None:
    same = "repeat('c', 64)"
    failed = {"sha256": same, "status": "'failed'", "failure_code": "'duplicate'"}
    assert insert_source(throwaway, salon, **failed) is None
    assert insert_source(throwaway, salon, **failed) is None
    assert insert_source(throwaway, salon, sha256=same) is None
    assert (
        insert_source(throwaway, salon, sha256=same) == "knowledge_sources_sha256_key"
    )


def test_type_hash_and_text_are_asked_of_a_file_only_when_it_is_done(
    throwaway: Target, salon: uuid.UUID
) -> None:
    refused = "knowledge_sources_file_check"
    assert insert_source(throwaway, salon, status="'uploading'") is None
    assert insert_source(throwaway, salon, status="'queued'") is None
    whole = {"status": "'done'", "sha256": "repeat('d', 64)"}
    assert insert_source(throwaway, salon, **whole) == refused  # no page, no text
    one_page = {"status": "'done'", "pages": "1", "characters": "1"}
    assert insert_source(throwaway, salon, **one_page) == refused  # no hash
    assert insert_source(throwaway, salon, pages="1", characters="1", **whole) is None
    assert insert_source(throwaway, salon, characters="60001") == refused
    site = {
        "kind": "'website'",
        "address": "'https://h.example/'",
        "file_type": "null",
        "size_bytes": "null",
    }
    assert insert_source(throwaway, salon, **site) is None
    assert insert_source(throwaway, salon, status="'uploading'", **site) == refused
    assert insert_source(throwaway, salon, **{**site, "size_bytes": "1"}) == refused
    assert insert_source(throwaway, salon, status="'gone'") == (
        "knowledge_sources_status_check"
    )

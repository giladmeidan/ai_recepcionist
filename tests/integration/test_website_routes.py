"""The website route (T207 step 2, criterion 7), through HTTP on a throwaway database:
the real app, a real token, the real policies and the real queue function.

What the tables and policies refuse alone is the tenant-isolation suite's; what the job
does is `test_website_job.py`'s. Here: what a caller of each case gets, and what is in
the tables and the queue afterwards. "Nothing stored" means the source, its audit event
and the job, all of them."""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from aibos_api.app import create_app
from aibos_api.core.db import create_engine, create_session_factory
from aibos_api.core.jobs.procrastinate_adapter import ProcrastinateJobQueue
from aibos_api.modules.sources.jobs import READ_WEBSITE

from tests.integration.test_businesses import (
    AuthUser,
    AuthUsers,
    Seed,
    Target,
    bearer,
    seed,
    throwaway,
)
from tests.integration.test_sources_uploads import DownQueue
from tests.support.throwaway_db import MIGRATIONS, throwaway_database

__all__ = ["throwaway"]

pytestmark = pytest.mark.anyio

DB_PREFIX = "t207_"
ADDRESS = "https://dana-salon.example/"


@pytest.fixture(scope="session")
def throwaway_db(auth_users: AuthUsers) -> Iterator[str]:
    """A fresh database `t207_*` with every migration applied; dropped at the end."""
    with throwaway_database(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as name:
        yield name


class Site:
    """The app on the throwaway database with the real queue."""

    def __init__(self, http: httpx.AsyncClient, target: Target) -> None:
        self.http, self.target = http, target

    def jobs(self) -> list[str]:
        return self.target.sql(
            "select task_name || '|' || (args ->> 'business_id') || '|' || "
            "(args -> 'payload' ->> 'source_id') from procrastinate.procrastinate_jobs "
            "order by id"
        )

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

    async def add(
        self, business: uuid.UUID, user: AuthUser, address: str = ADDRESS
    ) -> httpx.Response:
        return await self.http.post(
            f"/v1/businesses/{business}/sources/website",
            json={"address": address},
            headers=bearer(user),
        )

    async def listing(self, business: uuid.UUID, user: AuthUser) -> httpx.Response:
        return await self.http.get(
            f"/v1/businesses/{business}/sources", headers=bearer(user)
        )

    def set_status(
        self, business: uuid.UUID, status: str, age: str = "0 seconds", **where: str
    ) -> None:
        clause = "".join(f" and {k} = '{v}'" for k, v in where.items())
        failure = ", failure_code = 'website_unreachable'" if status == "failed" else ""
        self.target.sql(
            f"update public.knowledge_sources set status = '{status}'{failure}, "
            f"updated_at = now() - interval '{age}' "
            f"where business_id = '{business}'{clause}"
        )


async def seed_sources(
    target: Target, business: uuid.UUID, count: int, created_at: str, *, first: int = 0
) -> None:
    """`count` files read at `created_at`."""
    target.sql(
        "insert into public.knowledge_sources (business_id, kind, name, file_type, "
        "size_bytes, sha256, pages, characters, created_at) "
        f"select '{business}', 'file', 'n' || g, 'txt', 1, "
        f"md5(g::text) || md5((g + 7)::text), 1, 1, '{created_at}' "
        f"from generate_series({first + 1}, {first + count}) g"
    )


@asynccontextmanager
async def serving(
    target: Target, *, jobs: Any = None, clock: Any = None
) -> AsyncIterator[Site]:
    queue = jobs or ProcrastinateJobQueue(target.settings, [READ_WEBSITE])
    app = create_app(target.settings, jobs=queue, clock=clock)
    engine = create_engine(target.settings)
    app.state.session_factory = create_session_factory(engine)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    target.sql("delete from procrastinate.procrastinate_jobs")
    try:
        async with httpx.AsyncClient(
            transport=transport, base_url="http://t"
        ) as client:
            yield Site(client, target)
    finally:
        await engine.dispose()
        target.sql("delete from procrastinate.procrastinate_jobs")


@pytest.fixture
async def site(throwaway: Target) -> AsyncIterator[Site]:
    async with serving(throwaway) as made:
        yield made


@pytest.fixture
def owner(auth_users: AuthUsers) -> AuthUser:
    return auth_users[0]


@pytest.fixture
def salon(throwaway: Target, owner: AuthUser) -> uuid.UUID:
    (business,) = seed(throwaway, Seed(owner.id))
    return business


# --- the first reading ----------------------------------------------------------------


async def test_an_owner_adds_a_website_and_everything_is_there(
    site: Site, salon: uuid.UUID, owner: AuthUser
) -> None:
    response = await site.add(salon, owner, "Dana-Salon.example")
    assert response.status_code == 201, response.text
    body = response.json()
    source = body["source"]
    assert body["duplicate"] is False
    assert (source["kind"], source["status"], source["name"]) == (
        "website",
        "queued",
        "dana-salon.example",
    )
    assert source["address"] == ADDRESS  # the normal form: scheme and slash added
    assert (source["pages"], source["pages_not_read"]) == (0, 0)
    assert source["suggested_kinds"] == {} and source["finished_at"] is None
    assert source["file_type"] is None and source["size_bytes"] is None
    assert site.jobs() == [f"sources.read_website|{salon}|{source['id']}"]
    (event,) = site.events(salon)
    action, payload = event.split("|", 1)
    assert (action, json.loads(payload)) == (
        "knowledge_source.added",
        {"kind": "website"},
    )
    # Neither the address nor the host is in the queue's arguments or the audit payload.
    (args,) = site.target.sql("select args::text from procrastinate.procrastinate_jobs")
    assert "dana" not in args and "dana" not in payload
    assert site.target.sql(
        f"select created_by = '{owner.id}' from public.knowledge_sources "
        f"where id = '{source['id']}'"
    ) == ["t"]


@pytest.mark.parametrize("role", ["owner", "administrator"])
async def test_owner_and_administrator_may_add_a_website(
    site: Site, throwaway: Target, auth_users: AuthUsers, role: str
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id, role=role))
    response = await site.add(business, auth_users[0])
    assert response.status_code == 201, response.text
    assert len(site.jobs()) == 1


@pytest.mark.parametrize("role", ["operator", "viewer"])
async def test_operator_and_viewer_are_refused_and_nothing_is_kept(
    site: Site, throwaway: Target, auth_users: AuthUsers, role: str
) -> None:
    (business,) = seed(throwaway, Seed(auth_users[0].id, role=role))
    # An address that is invalid as well: the role answers first.
    response = await site.add(business, auth_users[0], "http://127.0.0.1/")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    site.nothing_kept(business)


async def test_a_stranger_gets_not_found_and_a_signed_out_caller_401(
    site: Site, salon: uuid.UUID, auth_users: AuthUsers
) -> None:
    stranger = await site.add(salon, auth_users[1])
    missing = await site.add(uuid.uuid4(), auth_users[1])
    assert stranger.status_code == 404
    assert stranger.json()["error"]["code"] == "not_found"
    assert (stranger.json()["error"]["message"], stranger.status_code) == (
        missing.json()["error"]["message"],
        missing.status_code,
    )
    out = await site.http.post(
        f"/v1/businesses/{salon}/sources/website", json={"address": ADDRESS}
    )
    assert out.status_code == 401
    site.nothing_kept(salon)


@pytest.mark.parametrize(
    "address",
    [
        "",
        "   ",
        "http://127.0.0.1/",
        "https://[::1]/",
        "169.254.169.254",
        "localhost",
        "https://printer.local/",
        "ftp://dana.example/",
        "https://user:pw@dana.example/",
        "https://dana.example:8443/",
        "dana",
        "https://dana.example/" + "x" * 2_000,
        # 800 characters typed, over 2,000 once quoted: the stored form is what counts.
        "dana.co.il/" + "א" * 400,
    ],
)
async def test_a_bad_address_is_400_and_nothing_is_stored(
    site: Site, salon: uuid.UUID, owner: AuthUser, address: str
) -> None:
    response = await site.add(salon, owner, address)
    assert response.status_code == 400, response.text
    error = response.json()["error"]
    assert error["code"] == "address_invalid"
    assert address.strip()[:30] not in error["message"] or not address.strip()
    site.nothing_kept(salon)


# --- the same address again -----------------------------------------------------------


@pytest.mark.parametrize("status", ["queued", "reading"])
async def test_the_same_address_in_flight_is_a_duplicate_and_queues_nothing(
    site: Site, salon: uuid.UUID, owner: AuthUser, status: str
) -> None:
    first = await site.add(salon, owner)
    site.set_status(salon, status, "5 minutes")
    again = await site.add(salon, owner, "HTTPS://Dana-Salon.example")
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["duplicate"] is True
    assert again.json()["source"]["id"] == first.json()["source"]["id"]
    assert again.json()["source"]["status"] == status
    assert len(site.jobs()) == 1 and site.count(salon) == 1
    assert len(site.events(salon)) == 1


@pytest.mark.parametrize(
    ("status", "age"),
    [("failed", "0 seconds"), ("queued", "20 minutes"), ("reading", "20 minutes")],
)
async def test_a_failed_or_stalled_reading_is_queued_again(
    site: Site, salon: uuid.UUID, owner: AuthUser, status: str, age: str
) -> None:
    source = (await site.add(salon, owner)).json()["source"]["id"]
    site.set_status(salon, status, age)
    again = await site.add(salon, owner)
    assert again.status_code == 200
    body = again.json()
    assert (body["duplicate"], body["source"]["status"]) == (True, "queued")
    assert body["source"]["id"] == source and body["source"]["failure_code"] is None
    assert site.jobs() == [f"sources.read_website|{salon}|{source}"] * 2
    actions = [event.split("|")[0] for event in site.events(salon)]
    assert actions == ["knowledge_source.added", "knowledge_source.queued_again"]
    assert site.count(salon) == 1


async def test_a_done_reading_is_read_anew_as_a_new_source(
    site: Site, salon: uuid.UUID, owner: AuthUser
) -> None:
    first = (await site.add(salon, owner)).json()["source"]["id"]
    site.set_status(salon, "done")
    again = await site.add(salon, owner)
    assert again.status_code == 201 and again.json()["duplicate"] is False
    second = again.json()["source"]["id"]
    assert second != first and site.count(salon) == 2
    assert site.jobs() == [
        f"sources.read_website|{salon}|{first}",
        f"sources.read_website|{salon}|{second}",
    ]


# --- one at a time --------------------------------------------------------------------


async def test_a_second_website_while_one_is_being_read_is_409(
    site: Site, salon: uuid.UUID, owner: AuthUser, throwaway: Target
) -> None:
    await site.add(salon, owner)
    other = await site.add(salon, owner, "https://other-salon.example/")
    assert other.status_code == 409
    assert other.json()["error"]["code"] == "website_in_progress"
    assert site.count(salon) == 1 and len(site.jobs()) == 1
    # Another business has its own one.
    (elsewhere,) = seed(throwaway, Seed(owner.id, "Other"))
    assert (await site.add(elsewhere, owner)).status_code == 201


@pytest.mark.parametrize("status", ["done", "failed"])
async def test_a_finished_website_does_not_block_another(
    site: Site, salon: uuid.UUID, owner: AuthUser, status: str
) -> None:
    await site.add(salon, owner)
    site.set_status(salon, status)
    assert (await site.add(salon, owner, "other-salon.example")).status_code == 201


@pytest.mark.parametrize("status", ["queued", "reading"])
async def test_a_stalled_website_does_not_block_another(
    site: Site, salon: uuid.UUID, owner: AuthUser, status: str
) -> None:
    await site.add(salon, owner)
    site.set_status(salon, status, "16 minutes")
    assert (await site.add(salon, owner, "other-salon.example")).status_code == 201


async def test_a_failed_one_cannot_be_queued_again_beside_one_in_flight(
    site: Site, salon: uuid.UUID, owner: AuthUser
) -> None:
    await site.add(salon, owner)
    site.set_status(salon, "failed")
    await site.add(salon, owner, "other-salon.example")  # in flight now
    again = await site.add(salon, owner)
    assert again.status_code == 409
    assert len(site.jobs()) == 2


async def test_two_requests_at_once_for_two_websites_make_one(
    site: Site, salon: uuid.UUID, owner: AuthUser
) -> None:
    a, b = await asyncio.gather(
        site.add(salon, owner, "one-salon.example"),
        site.add(salon, owner, "two-salon.example"),
    )
    assert sorted([a.status_code, b.status_code]) == [201, 409]
    assert site.count(salon) == 1 and len(site.jobs()) == 1


# --- limits and failures --------------------------------------------------------------


async def test_the_daily_cap_counts_websites_with_files(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    clock = lambda: datetime(2026, 12, 6, 22, 30, tzinfo=UTC)  # noqa: E731
    await seed_sources(throwaway, salon, 50, "2026-12-06 22:10:00+00")
    async with serving(throwaway, clock=clock) as site:
        response = await site.add(salon, owner)
        assert response.status_code == 429, response.text
        assert response.json()["error"]["code"] == "upload_limit"
        assert site.jobs() == []
        assert site.events(salon) == []


@pytest.mark.parametrize(
    ("created_at", "expected"),
    [
        # The business is in Asia/Jerusalem (UTC+2); the clock says 22:30 UTC on the
        # 6th, which is 00:30 on the 7th there.
        ("2026-12-06 22:10:00+00", 429),  # 00:10 on the 7th: today, it counts
        ("2026-12-06 21:30:00+00", 201),  # 23:30 on the 6th: yesterday, it does not
    ],
)
async def test_yesterdays_sources_do_not_count_toward_the_websites_cap(
    throwaway: Target,
    salon: uuid.UUID,
    owner: AuthUser,
    created_at: str,
    expected: int,
) -> None:
    clock = lambda: datetime(2026, 12, 6, 22, 30, tzinfo=UTC)  # noqa: E731
    await seed_sources(throwaway, salon, 50, created_at)
    async with serving(throwaway, clock=clock) as site:
        assert (await site.add(salon, owner)).status_code == expected


async def test_the_cap_follows_the_business_zone_far_from_utc(
    throwaway: Target, owner: AuthUser
) -> None:
    """In Kiritimati (UTC+14) the clock's 12:00 UTC on the 6th is 02:00 on the 7th, so
    sources made at 11:00 UTC on the 6th (01:00 on the 7th) are today's, and ones at
    09:00 UTC (23:00 on the 6th) are yesterday's: UTC's own date cannot tell."""
    (business,) = seed(throwaway, Seed(owner.id, "Far"))
    throwaway.sql(
        f"update public.businesses set time_zone = 'Pacific/Kiritimati' "
        f"where id = '{business}'"
    )
    clock = lambda: datetime(2026, 12, 6, 12, 0, tzinfo=UTC)  # noqa: E731
    await seed_sources(throwaway, business, 50, "2026-12-06 09:00:00+00")
    async with serving(throwaway, clock=clock) as site:
        assert (await site.add(business, owner)).status_code == 201
    (today,) = seed(throwaway, Seed(owner.id, "Far today"))
    throwaway.sql(
        f"update public.businesses set time_zone = 'Pacific/Kiritimati' "
        f"where id = '{today}'"
    )
    await seed_sources(throwaway, today, 50, "2026-12-06 11:00:00+00")
    async with serving(throwaway, clock=clock) as site:
        assert (await site.add(today, owner)).status_code == 429


async def test_queueing_a_failed_website_again_counts_toward_the_daily_cap(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    """S5: a failed website queued again, over and over, was uncapped."""
    await seed_sources(throwaway, salon, 48, "2026-12-07 08:00:00+00")
    clock = lambda: datetime(2026, 12, 7, 9, 0, tzinfo=UTC)  # noqa: E731
    async with serving(throwaway, clock=clock) as site:
        first = await site.add(salon, owner)  # the 49th
        assert first.status_code == 201
        site.set_status(salon, "failed")
        again = await site.add(salon, owner)  # queued again: the 50th
        assert again.status_code == 200 and again.json()["duplicate"] is True
        site.set_status(salon, "failed")
        refused = await site.add(salon, owner)  # a 51st reading today
        assert refused.status_code == 429
        assert refused.json()["error"]["code"] == "upload_limit"
        assert len(site.jobs()) == 2  # nothing was queued by the refused one
        row = site.target.sql(
            "select status from public.knowledge_sources "
            f"where id = '{first.json()['source']['id']}'"
        )
        assert row == ["failed"]  # and the source was left as it was


async def test_a_reading_somebody_else_moved_is_not_enqueued_a_second_time(
    site: Site,
    salon: uuid.UUID,
    owner: AuthUser,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C5: `queue_again` answers False when the source is no longer failed or stalled
    (a worker revived it between the look and the update); no second job then."""
    from aibos_api.modules.sources import service

    await site.add(salon, owner)
    site.set_status(salon, "failed")
    real = service.queue_again

    async def lost_the_race(*args: Any) -> Any:
        view, _ = await real(*args)
        return view, False

    monkeypatch.setattr(service, "queue_again", lost_the_race)
    again = await site.add(salon, owner)
    assert again.status_code == 200 and again.json()["duplicate"] is True
    assert len(site.jobs()) == 1  # the first reading's job, and no new one


async def test_queue_down_is_503_and_nothing_is_kept(
    throwaway: Target, salon: uuid.UUID, owner: AuthUser
) -> None:
    async with serving(throwaway, jobs=DownQueue()) as site:
        response = await site.add(salon, owner)
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "unavailable"
        site.nothing_kept(salon)


# --- the list -------------------------------------------------------------------------


async def test_the_list_shows_websites_and_files_with_the_new_fields(
    site: Site, salon: uuid.UUID, owner: AuthUser, auth_users: AuthUsers
) -> None:
    await seed_sources(site.target, salon, 1, "2026-12-01 10:00:00+00")
    added = (await site.add(salon, owner)).json()["source"]["id"]
    site.target.sql(
        "update public.knowledge_sources set status = 'done', pages = 7, "
        "characters = 900, pages_without_text = 1, pages_not_read = 3, "
        'suggested_kinds = \'{"service": 4, "hours": 2}\', '
        f"finished_at = now() where id = '{added}'"
    )
    response = await site.listing(salon, owner)
    assert response.status_code == 200
    rows = {row["id"]: row for row in response.json()["sources"]}
    website = rows[added]
    assert (website["kind"], website["address"], website["name"]) == (
        "website",
        ADDRESS,
        "dana-salon.example",
    )
    assert (website["pages"], website["pages_not_read"]) == (7, 3)
    assert website["suggested_kinds"] == {"service": 4, "hours": 2}
    assert website["finished_at"] is not None
    (file,) = [row for row in rows.values() if row["kind"] == "file"]
    assert file["address"] is None and file["pages_not_read"] == 0
    assert file["suggested_kinds"] == {} and file["finished_at"] is None

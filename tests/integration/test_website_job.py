"""The job `sources.read_website` (T207 step 2, criterion 8): a website read into stored
pages and suggestions, on a throwaway database, as the job role, with the fake fetcher,
the scripted model and the real business scope. The queue is the in-memory one, so
retries run inline. No network, no model.

What the crawl does with a site is `apps/api/tests/websites/`'s; what code keeps of the
model's facts is `apps/api/tests/documents/test_verify.py`'s. Here: what the job writes,
when it fetches and when it asks the model, what it reports, and what it never says."""

import json
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest
from aibos_api.core.db import create_engine
from aibos_api.core.fetch import FakeFetcher, FetchCode
from aibos_api.core.jobs.business import business_scope
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.jobs.port import Binding, JobContext, JobStatus
from aibos_api.core.settings import Settings
from aibos_api.modules.llm import ProviderUnavailable, SinkBinder
from aibos_api.modules.sources.jobs import READ_WEBSITE, ReadWebsitePayload
from aibos_api.modules.sources.website_job import read_website_source
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_businesses import AuthUsers, Seed, Target, seed
from tests.integration.test_extraction import (
    built,
    fact,
    job_settings,
    reply,
    scripted,
    throwaway,
)
from tests.support.throwaway_db import JobPrincipal

__all__ = ["built", "job_settings", "throwaway"]

pytestmark = pytest.mark.anyio

HOST = "dana-salon.example"
ADDRESS = f"https://{HOST}/"
INTRO = (
    "ברוכים הבאים למספרת דנה, מספרה שכונתית עם ניסיון של שנים רבות בעיצוב שיער "
    "לנשים ולגברים. אצלנו תמצאו יחס אישי, מוצרים איכותיים ואווירה נעימה לכל לקוח."
)
PRICES = "תספורת נשים 120 ש״ח"
HOURS = "א׳–ה׳ 9:00–19:00"


def page(body: str, *links: str) -> str:
    anchors = "".join(f'<a href="{href}">קישור</a>' for href in links)
    return f"<html><body><p>{INTRO}</p>{body}{anchors}</body></html>"


def salon_site() -> FakeFetcher:
    fake = FakeFetcher()
    fake.page(ADDRESS, page("<h1>מספרת דנה</h1>", "/prices", "/contact"))
    fake.page(f"{ADDRESS}prices", page(f"<p>{PRICES}</p><p>פן החל מ-90 ש״ח</p>"))
    fake.page(f"{ADDRESS}contact", page(f"<p>שעות פעילות</p><p>{HOURS}</p>"))
    return fake


PRICE_FACT = fact(
    "service",
    {"name": "תספורת נשים", "price_kind": "fixed", "price_amount": "120"},
    PRICES,
    2,
)
HOURS_FACTS = [
    fact(
        "hours",
        {
            "weekday": day,
            "is_closed": "false",
            "opens_at": "09:00",
            "closes_at": "19:00",
        },
        HOURS,
        3,
    )
    for day in ("sunday", "monday")
]


@dataclass
class Salon:
    target: Target
    business: uuid.UUID
    scope: Any
    engine: Any

    def add_website(self, address: str = ADDRESS, host: str = HOST) -> uuid.UUID:
        source = uuid.uuid4()
        self.target.sql(
            "insert into public.knowledge_sources (business_id, id, kind, name, "
            f"address) values ('{self.business}', '{source}', 'website', '{host}', "
            f"'{address}')"
        )
        return source

    async def arun(
        self,
        source: uuid.UUID,
        fetcher: FakeFetcher,
        llm: SinkBinder | None,
        time_zone: str = "UTC",
    ) -> Any:
        queue = InMemoryJobQueue([READ_WEBSITE])
        async with AsyncSession() as detached:
            await queue.enqueue(
                detached,
                READ_WEBSITE,
                business_id=self.business,
                payload=ReadWebsitePayload(source_id=source, time_zone=time_zone),
            )

        async def handler(context: JobContext, payload: ReadWebsitePayload) -> None:
            await read_website_source(
                context, payload, llm=llm, fetcher=lambda: fetcher
            )

        await queue.run_pending([Binding(READ_WEBSITE, handler)], self.scope)
        (record,) = queue.jobs
        return record

    def one(self, sql: str) -> str:
        (value,) = self.target.sql(sql.replace(":b", f"'{self.business}'"))
        return value

    def rows(self, sql: str) -> list[str]:
        return self.target.sql(sql.replace(":b", f"'{self.business}'"))

    def source(self, source: uuid.UUID) -> str:
        return self.one(
            "select status || '|' || coalesce(failure_code, '') || '|' || pages || "
            "'|' || characters || '|' || pages_without_text || '|' || pages_not_read "
            "|| '|' || suggested_count || '|' || dropped_count "
            f"from public.knowledge_sources where business_id = :b and id = '{source}'"
        )

    def stored_pages(self, source: uuid.UUID) -> list[str]:
        return self.rows(
            "select position || '|' || page_url || '|' || (page_number is null) "
            f"from public.documents where business_id = :b and source_id = '{source}' "
            "order by position"
        )

    def model_calls(self) -> str:
        return self.one("select count(*) from public.llm_calls where business_id = :b")


@pytest.fixture
async def salon(
    throwaway: Target,
    job_settings: Settings,
    auth_users: AuthUsers,
    built: tuple[str, JobPrincipal],
) -> AsyncIterator[Salon]:
    (business,) = seed(throwaway, Seed(auth_users[0].id, "סלון בדיקה"))
    engine = create_engine(job_settings)
    try:
        yield Salon(
            throwaway, business, business_scope(engine, job_role=built[1].role), engine
        )
    finally:
        await engine.dispose()


# --- the happy path -------------------------------------------------------------------


async def test_a_website_is_read_stored_once_and_becomes_suggestions(
    salon: Salon,
) -> None:
    source = salon.add_website()
    fake = salon_site()
    llm = scripted(reply(PRICE_FACT, *HOURS_FACTS))
    job = await salon.arun(source, fake, llm, time_zone="Asia/Jerusalem")
    assert (job.status, job.attempts) == (JobStatus.SUCCEEDED, 1)
    # Pages in reading order with their addresses, no page number; the counts of the
    # whole reading (3 pages, none unread, none without text).
    assert salon.stored_pages(source) == [
        f"1|{ADDRESS}|true",
        f"2|{ADDRESS}prices|true",
        f"3|{ADDRESS}contact|true",
    ]
    characters = salon.one(
        "select sum(char_length(text)) from public.documents where business_id = :b"
    )
    assert salon.source(source) == f"done||3|{characters}|0|0|3|0"
    # robots.txt first, then each page once; the port was closed once.
    assert fake.requests == [
        f"{ADDRESS}robots.txt",
        ADDRESS,
        f"{ADDRESS}prices",
        f"{ADDRESS}contact",
    ]
    assert fake.closed == 1
    # The suggestions say their source is the website, its host, the page and the day.
    rows = salon.rows(
        "select kind || '|' || source || '|' || source_name || '|' || source_place "
        "|| '|' || (source_date = (now() at time zone 'Asia/Jerusalem')::date) "
        "|| '|' || source_date_kind || '|' || status || '|' || "
        "coalesce(created_by::text, '') from public.proposals "
        "where business_id = :b order by created_at, id"
    )
    assert rows == [
        f"service|website|{HOST}|{ADDRESS}prices|true|read|proposed|",
        f"hours|website|{HOST}|{ADDRESS}contact|true|read|proposed|",
        f"hours|website|{HOST}|{ADDRESS}contact|true|read|proposed|",
    ]
    # The model was asked once, with the page text and neither host nor address.
    (request,) = llm.requests
    prompt = str(request)
    assert PRICES in prompt and HOURS in prompt
    assert HOST not in prompt and "https://" not in prompt
    assert (
        salon.one(
            "select count(*) from public.audit_events where business_id = :b "
            "and action = 'knowledge_source.read'"
        )
        == "1"
    )


async def test_pages_with_no_text_and_pages_left_unread_are_counted(
    salon: Salon,
) -> None:
    source = salon.add_website()
    fake = salon_site()
    fake.page(ADDRESS, page("", "/prices", "/empty", "/broken", "/file.pdf"))
    fake.page(f"{ADDRESS}empty", "<html><body><script>x()</script></body></html>")
    fake.fail(f"{ADDRESS}broken", FetchCode.UNREACHABLE)
    await salon.arun(source, fake, scripted(reply()))
    # Three pages with text were not asked for as pages beyond the two that were read;
    # `empty` has no text, `broken` could not be read, the pdf is no page at all.
    assert salon.source(source).split("|")[:1] == ["done"]
    assert (
        salon.one(
            "select pages || '|' || pages_without_text || '|' || pages_not_read "
            f"from public.knowledge_sources where id = '{source}'"
        )
        == "3|1|1"
    )
    assert len(salon.stored_pages(source)) == 2


# --- pages are kept; a second attempt fetches nothing ---------------------------------


async def test_a_second_attempt_finds_the_pages_and_fetches_nothing(
    salon: Salon,
) -> None:
    source = salon.add_website()
    fake = salon_site()
    llm = scripted(ProviderUnavailable("down"), reply(PRICE_FACT))
    job = await salon.arun(source, fake, llm)
    assert (job.status, job.attempts) == (JobStatus.SUCCEEDED, 2)
    assert len(fake.requests) == 4  # robots.txt and three pages, once
    assert fake.closed == 1  # the second attempt never opened a reading
    assert len(salon.stored_pages(source)) == 3
    assert salon.source(source).startswith("done||3|")
    assert (
        salon.one("select count(*) from public.proposals where business_id = :b") == "1"
    )


async def test_the_pages_survive_a_failed_reading_and_a_source_queued_again_reuses_them(
    salon: Salon,
) -> None:
    source = salon.add_website()
    fake = salon_site()
    assert (await salon.arun(source, fake, None)).status is JobStatus.FAILED
    assert salon.source(source).startswith("failed|model_unavailable|3|")
    assert len(salon.stored_pages(source)) == 3 and salon.model_calls() == "0"
    requests = len(fake.requests)
    # What the route's `queue_again` does.
    salon.target.sql(
        "update public.knowledge_sources set status = 'queued', failure_code = null, "
        f"started_at = null, finished_at = null where id = '{source}'"
    )
    await salon.arun(source, fake, scripted(reply(PRICE_FACT)))
    assert salon.source(source).startswith("done||3|")
    assert len(fake.requests) == requests  # nothing was fetched again


async def test_a_finished_source_is_left_alone(salon: Salon) -> None:
    source = salon.add_website()
    fake = salon_site()
    await salon.arun(source, fake, scripted(reply(PRICE_FACT)))
    late = scripted(reply(PRICE_FACT))
    await salon.arun(source, fake, late)  # a delivery after the end
    assert late.requests == [] and len(fake.requests) == 4 and fake.closed == 1


# --- a site that cannot be read -------------------------------------------------------


def unreachable() -> FakeFetcher:
    fake = FakeFetcher()
    fake.fail(ADDRESS, FetchCode.UNREACHABLE)
    return fake


def blocked() -> FakeFetcher:
    fake = FakeFetcher()
    fake.fail(ADDRESS, FetchCode.BLOCKED_ADDRESS)
    return fake


def off_domain() -> FakeFetcher:
    fake = FakeFetcher()
    fake.redirect(ADDRESS, "https://elsewhere.example/")
    fake.page("https://elsewhere.example/", page("<p>x</p>"))
    return fake


def robots() -> FakeFetcher:
    fake = salon_site()
    fake.page(
        f"{ADDRESS}robots.txt",
        "User-agent: *\nDisallow: /\n",
        content_type="text/plain",
    )
    return fake


def not_html() -> FakeFetcher:
    fake = FakeFetcher()
    fake.page(ADDRESS, b"%PDF-1.4", content_type="application/pdf")
    return fake


def no_text() -> FakeFetcher:
    fake = FakeFetcher()
    fake.page(ADDRESS, "<html><body><div id='app'></div><script>x()</script></body>")
    return fake


@pytest.mark.parametrize(
    ("make", "code", "attempts"),
    [
        pytest.param(
            unreachable, "website_unreachable", 2, id="unreachable: two tries"
        ),
        pytest.param(blocked, "blocked_address", 1, id="a blocked address"),
        pytest.param(off_domain, "website_off_domain", 1, id="the start page leaves"),
        pytest.param(robots, "website_robots", 1, id="robots.txt disallows all"),
        pytest.param(not_html, "website_not_html", 1, id="not a web page"),
        pytest.param(no_text, "website_no_text", 1, id="needs JavaScript"),
    ],
)
async def test_a_site_that_cannot_be_read_fails_the_source_with_no_model_call(
    salon: Salon,
    caplog: pytest.LogCaptureFixture,
    make: Any,
    code: str,
    attempts: int,
) -> None:
    caplog.set_level(logging.DEBUG)
    source = salon.add_website()
    fake = make()
    llm = scripted()
    job = await salon.arun(source, fake, llm)
    assert (job.status, job.attempts) == (JobStatus.FAILED, attempts)
    assert salon.source(source) == f"failed|{code}|0|0|0|0|0|0"
    assert llm.requests == [] and salon.model_calls() == "0"
    assert salon.stored_pages(source) == []
    assert (
        fake.closed == attempts
    )  # the port is closed once per reading, on failure too
    # The audit event holds the code and the attempt, nothing of the site.
    (event,) = salon.rows(
        "select payload::text from public.audit_events where business_id = :b "
        "and action = 'knowledge_source.failed'"
    )
    assert json.loads(event) == {"code": code, "attempt": attempts}
    assert HOST not in event
    logged = " ".join(
        f"{r.getMessage()} {getattr(r, 'fields', '')}" for r in caplog.records
    )
    assert HOST not in logged and "elsewhere.example" not in logged


async def test_nothing_of_the_site_is_logged_or_audited_on_a_good_reading(
    salon: Salon, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    source = salon.add_website()
    llm = scripted(ProviderUnavailable("down"), reply(PRICE_FACT))
    await salon.arun(source, salon_site(), llm)
    logged = " ".join(
        f"{r.getMessage()} {getattr(r, 'fields', '')}" for r in caplog.records
    )
    for word in (HOST, "https://", "תספורת", "מספרת דנה"):
        assert word not in logged
    audited = " ".join(
        salon.rows(
            "select payload::text from public.audit_events where business_id = :b"
        )
    )
    for word in (HOST, "https://", "תספורת"):
        assert word not in audited


async def test_a_source_that_is_not_there_fails_the_job_without_a_word_to_anyone(
    salon: Salon,
) -> None:
    fake = salon_site()
    job = await salon.arun(uuid.uuid4(), fake, scripted())
    assert job.status is JobStatus.FAILED and job.attempts == 1
    assert fake.requests == [] and fake.closed == 0
    assert (
        salon.one("select count(*) from public.audit_events where business_id = :b")
        == "0"
    )


async def test_a_file_source_is_not_read_as_a_website(salon: Salon) -> None:
    """The job reads `kind = 'website'` rows only: a file's id handed to it is 'not
    there', so it cannot be turned on a document."""
    source = uuid.uuid4()
    salon.target.sql(
        "insert into public.knowledge_sources (business_id, id, kind, name, file_type, "
        "size_bytes, sha256, pages, characters) values "
        f"('{salon.business}', '{source}', 'file', 'f.txt', 'txt', 1, "
        "repeat('a', 64), 1, 1)"
    )
    fake = salon_site()
    job = await salon.arun(source, fake, scripted())
    assert job.status is JobStatus.FAILED and fake.requests == []

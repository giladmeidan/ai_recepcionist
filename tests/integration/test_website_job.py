"""The job `sources.read_website` (T207 step 2, criterion 8): a website read into stored
pages and suggestions, on a throwaway database, as the job role, with the fake fetcher,
the scripted model and the real business scope. The queue is the in-memory one, so
retries run inline. No network, no model.

What the crawl does with a site is `apps/api/tests/websites/`'s; what code keeps of the
model's facts is `apps/api/tests/documents/test_verify.py`'s. Here: what the job writes,
when it fetches and when it asks the model, what it reports, and what it never says."""

import asyncio
import datetime
import json
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.core.db import create_engine
from aibos_api.core.fetch import FakeFetcher, FetchCode, FetchResponse
from aibos_api.core.jobs.business import business_scope
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.jobs.port import Binding, JobContext, JobStatus
from aibos_api.core.settings import Settings
from aibos_api.modules.llm import (
    ProviderUnavailable,
    SinkBinder,
    SpendCap,
    scripted_reply,
)
from aibos_api.modules.sources import website_job
from aibos_api.modules.sources.chunking import Chunk, halve
from aibos_api.modules.sources.jobs import READ_WEBSITE, ReadWebsitePayload
from aibos_api.modules.sources.parsing import Page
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
        handler: Any = None,
        cap: SpendCap | None = None,
    ) -> Any:
        queue = InMemoryJobQueue([READ_WEBSITE])
        async with AsyncSession() as detached:
            await queue.enqueue(
                detached,
                READ_WEBSITE,
                business_id=self.business,
                payload=ReadWebsitePayload(source_id=source, time_zone=time_zone),
            )

        async def run(context: JobContext, payload: ReadWebsitePayload) -> None:
            await read_website_source(
                context, payload, llm=llm, fetcher=lambda: fetcher, cap=cap
            )

        await queue.run_pending([Binding(READ_WEBSITE, handler or run)], self.scope)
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

    def suggested_kinds(self, source: uuid.UUID) -> dict[str, int]:
        found: dict[str, int] = json.loads(
            self.one(
                "select suggested_kinds::text from public.knowledge_sources "
                f"where business_id = :b and id = '{source}'"
            )
        )
        return found

    def statuses(self) -> list[str]:
        return self.rows(
            "select status from public.proposals where business_id = :b "
            "order by created_at, id"
        )

    def audit(self, action: str) -> int:
        return int(
            self.one(
                "select count(*) from public.audit_events where business_id = :b "
                f"and action = '{action}'"
            )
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
    engine = create_engine(job_settings, login="worker")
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


@pytest.mark.parametrize(
    "stored",
    [
        "https://dana-salon.example:8080/",
        "https://localhost/",
        "https://sub.localhost/x",
        "https://127.0.0.1/",
        "https://169.254.169.254/latest/meta-data",
        "https://[::1]/",
        "https://db.internal/",
        "https://printer.local/",
        "http://2130706433/",
    ],
)
async def test_a_stored_address_that_is_not_a_public_site_is_refused_again_by_the_job(
    salon: Salon, stored: str
) -> None:
    """Q1: the column's check allows more than the address rules do, and a member can
    UPDATE it. The job applies the rules again: no port is opened, no model called."""
    source = salon.add_website(address=stored)
    fake = salon_site()
    llm = scripted()
    job = await salon.arun(source, fake, llm)
    assert (job.status, job.attempts) == (JobStatus.FAILED, 1)
    assert salon.source(source) == "failed|address_invalid|0|0|0|0|0|0"
    assert fake.requests == [] and fake.closed == 0
    assert llm.requests == [] and salon.model_calls() == "0"
    assert salon.stored_pages(source) == []


async def test_a_source_whose_address_is_changed_after_queueing_is_checked_at_read_time(
    salon: Salon,
) -> None:
    source = salon.add_website()
    salon.target.sql(
        "update public.knowledge_sources set address = 'https://localhost:5432/' "
        f"where business_id = '{salon.business}' and id = '{source}'"
    )
    fake = salon_site()
    job = await salon.arun(source, fake, scripted())
    assert job.status is JobStatus.FAILED and fake.requests == []
    assert salon.source(source).split("|")[:2] == ["failed", "address_invalid"]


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


# --- step 3: what a website's suggestions say (criterion 10) --------------------------

FOOTER = "שעות פעילות: א׳–ה׳ 9:00–19:00"
DAYS = ("sunday", "monday", "tuesday", "wednesday", "thursday")


def footer_fact(day: str, page: int) -> dict[str, Any]:
    return fact(
        "hours",
        {
            "weekday": day,
            "is_closed": "false",
            "opens_at": "09:00",
            "closes_at": "19:00",
        },
        FOOTER,
        page,
    )


def price_fact(name: str, amount: str, quote: str, page: int) -> dict[str, Any]:
    return fact(
        "service",
        {"name": name, "price_kind": "fixed", "price_amount": amount},
        quote,
        page,
    )


async def test_a_fact_on_many_pages_is_one_suggestion_and_two_prices_are_two(
    salon: Salon,
) -> None:
    source = salon.add_website()
    fake = FakeFetcher()
    fake.page(
        ADDRESS,
        page(f"<footer>{FOOTER}</footer>", "/a", "/b", "/c", "/d"),
    )
    footer = f"<footer>{FOOTER}</footer>"
    fake.page(f"{ADDRESS}a", page(f"<p>תספורת גברים 70 ש״ח</p>{footer}"))
    fake.page(f"{ADDRESS}b", page(f"<p>תספורת גברים 80 ש״ח</p>{footer}"))
    fake.page(f"{ADDRESS}c", page(f"<footer>{FOOTER}</footer>"))
    fake.page(f"{ADDRESS}d", page(f"<footer>{FOOTER}</footer>"))
    # The model lists the footer from the LAST page first, as it may: the first page in
    # the reading order is still the one that is kept.
    facts = [
        *[footer_fact(day, 5) for day in DAYS],
        *[footer_fact(day, 1) for day in DAYS],
        *[footer_fact(day, 3) for day in DAYS],
        price_fact("תספורת גברים", "70", "תספורת גברים 70 ש״ח", 2),
        price_fact("תספורת גברים", "80", "תספורת גברים 80 ש״ח", 3),
    ]
    await salon.arun(source, fake, scripted(reply(*facts)))
    assert salon.source(source).startswith("done||5|")
    rows = salon.rows(
        "select kind || '|' || source || '|' || source_name || '|' || source_place "
        "|| '|' || quote from public.proposals where business_id = :b "
        "order by created_at, id"
    )
    assert sorted(rows) == sorted(
        [f"hours|website|{HOST}|{ADDRESS}|{FOOTER}"] * 5
        + [
            f"service|website|{HOST}|{ADDRESS}a|תספורת גברים 70 ש״ח",
            f"service|website|{HOST}|{ADDRESS}b|תספורת גברים 80 ש״ח",
        ]
    )
    # What the source says it found, by kind: five days and two prices.
    assert salon.suggested_kinds(source) == {"hours": 5, "service": 2}


async def test_a_reading_that_finds_nothing_new_says_so_in_an_empty_list_of_kinds(
    salon: Salon,
) -> None:
    source = salon.add_website()
    await salon.arun(source, salon_site(), scripted(reply()))
    assert salon.source(source).startswith("done||3|")
    assert salon.suggested_kinds(source) == {}


# --- a corrected page (criterion 11) --------------------------------------------------


def priced(host: str, amount: int) -> FakeFetcher:
    fake = FakeFetcher()
    fake.page(f"https://{host}/", page("", "/prices"))
    fake.page(f"https://{host}/prices", page(f"<p>תספורת נשים {amount} ש״ח</p>"))
    return fake


def says(amount: int) -> Any:
    return reply(price_fact("תספורת נשים", str(amount), f"תספורת נשים {amount} ש״ח", 2))


async def test_a_page_that_goes_back_to_what_the_brain_says_closes_its_older_suggestion(
    salon: Salon,
) -> None:
    salon.target.sql(
        "insert into public.services (business_id, name, price_kind, price_amount) "
        f"values ('{salon.business}', 'תספורת נשים', 'fixed', 120)"
    )
    # The page says 140, the Brain 120: a suggestion waits. Another place says 140 too.
    first = salon.add_website()
    await salon.arun(first, priced(HOST, 140), scripted(says(140)))
    other = "other.example"
    elsewhere = salon.add_website(address=f"https://{other}/", host=other)
    await salon.arun(elsewhere, priced(other, 140), scripted(says(140)))
    assert salon.statuses() == ["proposed", "proposed"]
    events = salon.audit("proposal.superseded")
    # The page is corrected to 120 and read again (a new reading is a new source).
    again = salon.add_website()
    await salon.arun(again, priced(HOST, 120), scripted(says(120)))
    # Nothing new was suggested (the Brain says 120); the older suggestion of THIS page
    # is closed, the other place's stays open.
    assert salon.source(again).startswith("done||2|")
    assert (
        salon.one(
            "select suggested_count || '|' || known_count "
            f"from public.knowledge_sources where id = '{again}'"
        )
        == "0|1"
    )
    assert salon.suggested_kinds(again) == {}
    assert salon.rows(
        "select source_name || '|' || status from public.proposals "
        "where business_id = :b order by created_at, id"
    ) == [f"{HOST}|superseded", "other.example|proposed"]
    assert salon.audit("proposal.superseded") == events + 1
    assert (
        salon.one(
            "select count(*) from public.proposals where business_id = :b "
            "and status = 'superseded' and decided_by is null "
            "and decided_at is not null"
        )
        == "1"
    )


def on_two_pages(amount: int) -> FakeFetcher:
    """The same price on the home page and on the prices page (a footer, a banner)."""
    line = f"<p>תספורת נשים {amount} ש״ח</p>"
    fake = FakeFetcher()
    fake.page(ADDRESS, page(line, "/prices"))
    fake.page(f"{ADDRESS}prices", page(line))
    return fake


async def test_a_corrected_page_is_found_whichever_of_two_pages_the_model_cites(
    salon: Salon,
) -> None:
    # Review C10. The Brain says 120. The price is on two pages; the first reading says
    # 140 and the model cites page 1, the second says 120 and the model cites page 2.
    # The place is the first page that holds the words, so both readings mean the same
    # place and the older suggestion is closed.
    salon.target.sql(
        "insert into public.services (business_id, name, price_kind, price_amount) "
        f"values ('{salon.business}', 'תספורת נשים', 'fixed', 120)"
    )

    def cites(amount: int, page_number: int) -> Any:
        return reply(
            price_fact(
                "תספורת נשים", str(amount), f"תספורת נשים {amount} ש״ח", page_number
            )
        )

    first = salon.add_website()
    await salon.arun(first, on_two_pages(140), scripted(cites(140, 1)))
    assert salon.rows(
        "select source_place || '|' || status from public.proposals "
        "where business_id = :b"
    ) == [f"{ADDRESS}|proposed"]
    again = salon.add_website()
    await salon.arun(again, on_two_pages(120), scripted(cites(120, 2)))
    assert salon.rows(
        "select source_place || '|' || status from public.proposals "
        "where business_id = :b"
    ) == [f"{ADDRESS}|superseded"]


# --- what the migration's constraints refuse (Q2) -----------------------------------

CHECK_VIOLATION = "23514"


async def test_the_columns_of_a_website_source_refuse_what_they_must(
    salon: Salon,
) -> None:
    """Each refusal has a twin that differs only in the refused thing and is accepted,
    so a dropped constraint, or one that refuses for another reason, shows."""

    def website(address: str | None, **more: str) -> str:
        columns = {"business_id": f"'{salon.business}'", "kind": "'website'"}
        columns["name"] = "'h.example'"
        if address is not None:
            columns["address"] = address
        columns.update(more)
        return (
            f"insert into public.knowledge_sources ({', '.join(columns)}) "
            f"values ({', '.join(columns.values())})"
        )

    top = "'https://h.example/' || repeat('x', 1982)"  # exactly 2,000 characters
    kinds = (
        "(select jsonb_object_agg('kind' || repeat('x', 20) || g, g) "
        "from generate_series(1, 40) g)"
    )
    cases = {
        "address_ok": website("'https://h.example/a?b=1'"),
        "address_http_ok": website("'http://h.example'"),
        "address_2000_ok": website(top),
        "address_2001": website(f"{top} || 'x'"),
        "address_no_scheme": website("'h.example/a'"),
        "address_ftp": website("'ftp://h.example/'"),
        "address_space": website("'https://h.example/a b'"),
        "address_empty": website("''"),
        "website_without_address": website(None),
        "file_with_address": (
            "insert into public.knowledge_sources (business_id, kind, name, file_type, "
            "size_bytes, sha256, pages, characters, address) values "
            f"('{salon.business}', 'file', 'f.txt', 'txt', 1, repeat('a', 64), 1, 1, "
            "'https://h.example/')"
        ),
        "file_without_address_ok": (
            "insert into public.knowledge_sources (business_id, kind, name, file_type, "
            "size_bytes, sha256, pages, characters) values "
            f"('{salon.business}', 'file', 'g.txt', 'txt', 1, repeat('b', 64), 1, 1)"
        ),
        "kinds_object_ok": website(
            "'https://h.example/'", suggested_kinds="'{\"service\": 4}'"
        ),
        "kinds_array": website("'https://h.example/'", suggested_kinds="'[]'"),
        "kinds_string": website("'https://h.example/'", suggested_kinds="'\"x\"'"),
        "kinds_too_big": website("'https://h.example/'", suggested_kinds=kinds),
        "not_read_100000_ok": website("'https://h.example/'", pages_not_read="100000"),
        "not_read_100001": website("'https://h.example/'", pages_not_read="100001"),
        "not_read_negative": website("'https://h.example/'", pages_not_read="-1"),
    }
    refused = {name for name in cases if not name.endswith("_ok")}
    assert salon.target.sqlstates(cases) == {
        name: CHECK_VIOLATION if name in refused else None for name in cases
    }


# --- the day read is the business's day (Q6) -----------------------------------------


async def test_the_day_read_is_the_day_in_the_business_time_zone_at_any_hour(
    salon: Salon,
) -> None:
    """Pago Pago (UTC-11) and Kiritimati (UTC+14) are 25 hours apart, so their calendar
    dates always differ, and UTC's can equal at most one of them: a job that used UTC or
    the server's zone fails this at every hour of the day."""
    zones = {
        "Pacific/Pago_Pago": "behind.example",
        "Pacific/Kiritimati": "ahead.example",
    }
    for amount, (zone, host) in zip((140, 150), zones.items(), strict=True):
        source = salon.add_website(address=f"https://{host}/", host=host)
        await salon.arun(source, priced(host, amount), scripted(says(amount)), zone)
    dates = {
        host: salon.one(
            f"select source_date::text from public.proposals "
            f"where business_id = :b and source_name = '{host}'"
        )
        for host in zones.values()
    }
    expected = {
        host: salon.one(f"select (now() at time zone '{zone}')::date::text")
        for zone, host in zones.items()
    }
    assert dates == expected
    assert dates["ahead.example"] != dates["behind.example"]


# --- two runs of one source (C5) -------------------------------------------------


async def test_a_second_run_that_read_the_site_too_stores_nothing_and_does_not_fail(
    salon: Salon,
) -> None:
    """A slow worker's job and the sweep's retry both read the site and both reach the
    side transaction. The second used to collide on `documents_position_key`."""
    source = salon.add_website()
    salon.target.sql(  # what the attempt's first step does before it reads
        f"update public.knowledge_sources set status = 'reading' where id = '{source}'"
    )
    fake = salon_site()

    async def twice(context: JobContext, payload: ReadWebsitePayload) -> None:
        # Both runs decided "no pages yet" before either stored: the same stale view.
        site = website_job._Site(
            host=HOST,
            address=ADDRESS,
            status="reading",
            read_on=datetime.date(2026, 12, 7),
            stored=0,
        )
        await website_job._read_and_store(context, site, source, lambda: fake)
        await website_job._read_and_store(context, site, source, lambda: fake)

    job = await salon.arun(source, fake, scripted(), handler=twice)
    assert job.status is JobStatus.SUCCEEDED
    assert len(fake.requests) == 8 and fake.closed == 2  # both read the site
    assert salon.stored_pages(source) == [
        f"1|{ADDRESS}|true",
        f"2|{ADDRESS}prices|true",
        f"3|{ADDRESS}contact|true",
    ]
    assert (
        salon.one(
            "select pages || '|' || pages_not_read from public.knowledge_sources "
            f"where id = '{source}'"
        )
        == "3|0"
    )


# --- the reading's own time limit (Q5) -----------------------------------------------


class Hanging:
    """A port whose every fetch outlasts any limit."""

    closed = 0

    async def fetch(self, url: str, **_: Any) -> FetchResponse:
        await asyncio.sleep(30)
        raise AssertionError("unreachable")  # pragma: no cover

    async def aclose(self) -> None:
        self.closed += 1


async def test_a_reading_that_overruns_its_limit_ends_timed_out_not_hung(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(website_job, "READING_SECONDS", 0.2)
    source = salon.add_website()
    hanging = Hanging()

    async def run(context: JobContext, payload: ReadWebsitePayload) -> None:
        await read_website_source(
            context,
            payload,
            llm=scripted(),
            fetcher=lambda: hanging,
            cap=None,
        )

    job = await asyncio.wait_for(
        salon.arun(source, FakeFetcher(), scripted(), handler=run), timeout=20
    )
    assert (job.status, job.attempts) == (JobStatus.FAILED, 2)  # a timeout is retried
    assert salon.source(source) == "failed|timed_out|0|0|0|0|0|0"
    assert hanging.closed == 2 and salon.model_calls() == "0"
    assert salon.stored_pages(source) == []


# --- a cut-off answer is asked again in halves (criterion 12) -------------------------

CUT_OFF = scripted_reply('{"facts": [', stop_reason="max_tokens")


def long_menu(host: str = HOST) -> tuple[FakeFetcher, list[str]]:
    rows = [f"שירות מספר {n:02d} במחיר {100 + n} ש״ח" for n in range(60)]
    fake = FakeFetcher()
    fake.page(f"https://{host}/", page("".join(f"<p>{row}</p>" for row in rows)))
    return fake, rows


def row_fact(row: str, n: int) -> dict[str, Any]:
    return price_fact(f"שירות מספר {n:02d}", str(100 + n), row, 1)


async def test_a_cut_off_answer_is_asked_again_in_halves_each_call_with_its_row(
    salon: Salon,
) -> None:
    source = salon.add_website()
    fake, rows = long_menu()
    # Each half is answered about the rows it holds (a fact whose words are not in the
    # part the model was shown is not kept), cut where the code cuts.
    halves = halve(Chunk((Page(1, "\n".join([INTRO, *rows])),)))
    assert halves is not None
    in_left = [row in halves[0].pages[0].text for row in rows]
    assert 0 < sum(in_left) < len(rows)
    llm = scripted(
        CUT_OFF,
        reply(*[row_fact(r, n) for n, r in enumerate(rows) if in_left[n]]),
        reply(*[row_fact(r, n) for n, r in enumerate(rows) if not in_left[n]]),
    )
    job = await salon.arun(source, fake, llm)
    assert (job.status, job.attempts) == (JobStatus.SUCCEEDED, 1)
    first, left, right = (str(r.messages[0].content) for r in llm.requests)
    assert all(row in first for row in rows)
    assert rows[0] in left and rows[-1] not in left
    assert rows[-1] in right and rows[0] not in right
    # The whole, then each half: three calls, three rows; the facts of both halves stay.
    assert salon.model_calls() == "3"
    assert salon.source(source).startswith("done||1|")
    assert salon.suggested_kinds(source) == {"service": 60}


async def test_a_part_still_cut_off_at_the_floor_fails_the_source_model_cut_off(
    salon: Salon,
) -> None:
    # About 300 characters of text: under the floor, so there is nothing to halve.
    small = salon.add_website()
    fake = FakeFetcher()
    fake.page(ADDRESS, page(f"<p>{INTRO}</p><p>תספורת נשים 120 ש״ח</p>"))
    job = await salon.arun(small, fake, scripted(CUT_OFF, CUT_OFF))
    # Not tried again: a second attempt would run the same tree (review S6).
    assert (job.status, job.attempts) == (JobStatus.FAILED, 1)
    assert salon.source(small).split("|")[:2] == ["failed", "model_cut_off"]
    assert salon.model_calls() == "1"
    # A long page is halved, then halved again, until a part is at the floor.
    long = salon.add_website(address="https://x.example/", host="x.example")
    fake, _ = long_menu("x.example")
    keep_cutting = scripted(*[CUT_OFF] * 10)
    job = await salon.arun(long, fake, keep_cutting)
    assert (job.status, job.attempts) == (JobStatus.FAILED, 1)
    assert salon.source(long).split("|")[:2] == ["failed", "model_cut_off"]
    sizes = [len(str(r.messages[0].content)) for r in keep_cutting.requests]
    assert len(sizes) == 3 and sizes[0] > sizes[1] > sizes[2]  # shrinking
    assert salon.model_calls() == str(1 + len(sizes))


# --- T323: the business's cap on reading sources -------------------------------


async def test_a_business_at_its_sources_cap_fails_its_website_model_budget_once(
    salon: Salon,
) -> None:
    """Criterion 2 (websites): documents and websites are one path (`document_extract`),
    so a document's spend stops a website's reading; the source fails `model_budget`
    for good, attempted once, with no model call; just under the cap it is read."""
    salon.target.sql(
        "insert into public.llm_calls (business_id, provider, requested_model, "
        "prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens, "
        "cache_creation_tokens, cost_usd, latency_ms, outcome) values "
        f"('{salon.business}', 'scripted', 'claude-haiku-5-5', 'v', "
        "'document_extract', 0, 0, 0, 0, 0.05, 1, 'ok')"
    )
    source = salon.add_website()
    llm = scripted(reply(PRICE_FACT))
    job = await salon.arun(
        source, salon_site(), llm, cap=SpendCap(Decimal("0.05"), 86400)
    )
    assert (job.status, job.attempts) == (JobStatus.FAILED, 1)
    assert llm.requests == []
    assert salon.source(source).split("|")[:2] == ["failed", "model_budget"]
    # Just under the cap, the same site (the first source gone) is read.
    salon.target.sql(
        "delete from public.knowledge_sources "
        f"where business_id = '{salon.business}' and id = '{source}'"
    )
    ok = await salon.arun(
        salon.add_website(),
        salon_site(),
        llm,
        cap=SpendCap(Decimal("0.0500001"), 86400),
    )
    assert ok.status == JobStatus.SUCCEEDED and llm.requests

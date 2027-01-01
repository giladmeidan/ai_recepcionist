"""The job `sources.extract` (T206 step 3, criteria 8, 10 and 11's job half): an
uploaded document read into suggestions, on a throwaway database, as the job role, with
the scripted model and the real business scope. The queue is the in-memory one, so
retries run inline.

What the pure checks keep or drop is `apps/api/tests/documents/test_verify.py`'s; what
`suggest` does for a person is `test_suggestions.py`'s. Here: what a job writes, what it
cannot lose when an attempt is rolled back, and what it tells the screen on the way."""

import asyncio
import datetime
import json
import logging
import secrets
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest
from aibos_api.core.db import create_engine
from aibos_api.core.jobs.business import business_scope
from aibos_api.core.jobs.fake import InMemoryJobQueue
from aibos_api.core.jobs.port import Binding, JobContext, JobStatus
from aibos_api.core.settings import Settings
from aibos_api.core.storage import StoragePort
from aibos_api.modules.llm import (
    BudgetExceeded,
    CallSink,
    LLMRequest,
    LLMResponse,
    ProviderTimeout,
    ProviderUnavailable,
    ScriptedLLM,
    SinkBinder,
    SpendCap,
    Usage,
    scripted_reply,
)
from aibos_api.modules.sources import extract as extraction
from aibos_api.modules.sources.extract import extract_source
from aibos_api.modules.sources.jobs import EXTRACT, ExtractPayload
from aibos_api.modules.sources.parse_process import ReadingProcess
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.test_businesses import (
    AuthUsers,
    Seed,
    Target,
    seed,
    settings_for,
    worker_settings,
)
from tests.support.throwaway_db import (
    MIGRATIONS,
    JobPrincipal,
    throwaway_database_with_principal,
)

pytestmark = pytest.mark.anyio

DB_PREFIX = "t206x_"
FILE_NAME = "מחירון.pdf"

PAGE_1 = (
    "מחירון\nתספורת נשים 120 ש״ח\nפן החל מ-90 ש״ח\nצבע - בהתאם לייעוץ\n"
    "תוספת טיפול קרטין 150 ש״ח"
)
PAGE_2 = "שעות פעילות\nא׳–ה׳ 9:00–19:00\nשבת: סגור\nב-25 בדצמבר סגור"
PAGE_3 = (
    "ביטול תור עד 24 שעות מראש ללא עלות.\n"
    "ילדים מתחת לגיל 6 לא נכנסים לעמדת הצבע.\n"
    "דנה - מעצבת שיער ראשית, מתמחה בצבע.\n"
    "יש חניה? כן, בחניון ברחוב הרצל."
)


def fact(
    kind: str,
    fields: dict[str, str],
    quote: str,
    page: int = 1,
    *,
    rule: bool = False,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "fields": [{"name": k, "value": v} for k, v in fields.items()],
        "page": page,
        "quote": quote,
        "confidence": "high",
        "reads_like_a_rule": rule,
    }


def reply(*facts: dict[str, Any], usage: Usage | None = None) -> Any:
    body = json.dumps({"facts": list(facts)}, ensure_ascii=False)
    return scripted_reply(body, usage=usage) if usage else scripted_reply(body)


PRICE_LIST = [
    fact(
        "service",
        {"name": "תספורת נשים", "price_kind": "fixed", "price_amount": "120"},
        "תספורת נשים 120 ש״ח",
    ),
    fact(
        "service",
        {"name": "פן", "price_kind": "from", "price_amount": "90"},
        "פן החל מ-90 ש״ח",
    ),
    fact(
        "service",
        {"name": "צבע", "price_kind": "on_consultation"},
        "צבע - בהתאם לייעוץ",
    ),
    fact(
        "service",
        {
            "name": "טיפול קרטין",
            "price_kind": "fixed",
            "price_amount": "150",
            "description": "תוספת",
        },
        "תוספת טיפול קרטין 150 ש״ח",
    ),
]
HOURS = [
    *[
        fact(
            "hours",
            {
                "weekday": day,
                "is_closed": "false",
                "opens_at": "09:00",
                "closes_at": "19:00",
            },
            "א׳–ה׳ 9:00–19:00",
            2,
        )
        for day in ("sunday", "monday", "tuesday", "wednesday", "thursday")
    ],
    fact("hours", {"weekday": "saturday", "is_closed": "true"}, "שבת: סגור", 2),
    fact("hours", {"on_date": "12-25", "is_closed": "true"}, "ב-25 בדצמבר סגור", 2),
]
REST = [
    fact(
        "policy",
        {"topic": "cancellation", "statement": "ביטול עד 24 שעות מראש ללא עלות"},
        "ביטול תור עד 24 שעות מראש ללא עלות.",
        3,
    ),
    fact(
        "faq",
        {
            "question": "ילדים בעמדת הצבע?",
            "answer": "ילדים מתחת לגיל 6 לא נכנסים לעמדת הצבע",
        },
        "ילדים מתחת לגיל 6 לא נכנסים לעמדת הצבע.",
        3,
        rule=True,
    ),
    fact(
        "employee",
        {"name": "דנה", "role": "מעצבת שיער ראשית", "specialties": "צבע"},
        "דנה - מעצבת שיער ראשית, מתמחה בצבע.",
        3,
    ),
    fact(
        "faq",
        {"question": "יש חניה?", "answer": "כן, בחניון ברחוב הרצל"},
        "יש חניה? כן, בחניון ברחוב הרצל.",
        3,
    ),
]
# What code must drop: none of these may reach a table.
BAD = [
    fact("service", {"name": "גבות"}, "גבות 50 ש״ח"),  # words on no page
    fact("preferences", {"note": "חם"}, "תספורת נשים 120 ש״ח"),
    fact(
        "service",
        {"name": "פן", "price_kind": "from", "price_amount": "95"},
        "פן החל מ-90 ש״ח",
    ),  # a number the words lack
]
EVERYTHING = [*PRICE_LIST, *HOURS, *REST]


# --- the database and the scope -------------------------------------------------------


@pytest.fixture(scope="module")
def built(auth_users: AuthUsers) -> Iterator[tuple[str, JobPrincipal]]:
    with throwaway_database_with_principal(
        DB_PREFIX, MIGRATIONS, [user.id for user in auth_users]
    ) as (name, principal):
        assert principal is not None
        yield name, principal


@pytest.fixture
def throwaway(built: tuple[str, JobPrincipal], settings: Settings) -> Iterator[Target]:
    made = Target("throwaway", built[0], settings_for(settings, built[0]))
    try:
        yield made
    finally:
        made.sql("delete from public.businesses")


@pytest.fixture
def job_settings(throwaway: Target, built: tuple[str, JobPrincipal]) -> Settings:
    """The settings of the job's own login (T043): the worker's, for `create_engine(...,
    login="worker")`."""
    return worker_settings(throwaway.settings, built[0], built[1])


def no_storage() -> StoragePort:
    """A source queued with its pages already stored (as older code queues it) needs no
    file storage at all."""
    raise AssertionError("the file storage was asked for")


@dataclass
class Salon:
    target: Target
    business: uuid.UUID
    owner: uuid.UUID
    scope: Any
    engine: Any

    def add_source(
        self,
        pages: Sequence[str] = (PAGE_1, PAGE_2, PAGE_3),
        name: str = FILE_NAME,
        file_type: str = "pdf",
        created_at: str = "now()",
    ) -> uuid.UUID:
        """A queued source and its pages, as the upload route leaves them."""
        source = uuid.uuid4()
        characters = sum(len(p) for p in pages)
        self.target.sql(
            "insert into public.knowledge_sources (business_id, id, kind, name, "
            "file_type, size_bytes, sha256, pages, characters, created_at) values ("
            f"'{self.business}', '{source}', 'file', '{name}', '{file_type}', "
            f"{characters}, '{secrets.token_hex(32)}', {len(pages)}, {characters}, "
            f"{created_at})"
        )
        for position, text in enumerate(pages, start=1):
            self.target.sql(
                "insert into public.documents (business_id, source_id, position, "
                f"page_number, text) values ('{self.business}', '{source}', "
                f"{position}, {position}, '{text}')"
            )
        return source

    async def arun(
        self,
        source: uuid.UUID,
        llm: SinkBinder | None,
        time_zone: str = "UTC",
        cap: SpendCap | None = None,
        storage: Callable[[], StoragePort] | None = None,
        parser: ReadingProcess | None = None,
    ) -> Any:
        queue = InMemoryJobQueue([EXTRACT])
        async with AsyncSession() as detached:
            await queue.enqueue(
                detached,
                EXTRACT,
                business_id=self.business,
                payload=ExtractPayload(source_id=source, time_zone=time_zone),
            )

        async def handler(context: JobContext, payload: ExtractPayload) -> None:
            await extract_source(
                context,
                payload,
                llm=llm,
                cap=cap,
                storage=storage or no_storage,
                parser=parser,
            )

        await queue.run_pending([Binding(EXTRACT, handler)], self.scope)
        (record,) = queue.jobs
        return record

    def one(self, sql: str) -> str:
        (value,) = self.target.sql(sql.replace(":b", f"'{self.business}'"))
        return value

    def rows(self, sql: str) -> list[str]:
        return self.target.sql(sql.replace(":b", f"'{self.business}'"))

    def source(self, source: uuid.UUID) -> str:
        return self.one(
            "select status || '|' || coalesce(failure_code, '') || '|' || "
            "suggested_count || '|' || known_count || '|' || dropped_count || '|' || "
            "over_cap_count || '|' || rejected_before_count "
            f"from public.knowledge_sources where business_id = :b and id = '{source}'"
        )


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
            throwaway,
            business,
            auth_users[0].id,
            business_scope(engine, job_role=built[1].role),
            engine,
        )
    finally:
        await engine.dispose()


def scripted(*replies: Any) -> ScriptedLLM:
    return ScriptedLLM(list(replies))


# --- criterion 8: a document becomes suggestions ------------------------------------


async def test_a_document_becomes_suggestions_with_the_file_the_page_and_the_words(
    salon: Salon,
) -> None:
    source = salon.add_source()
    llm = scripted(reply(*EVERYTHING, *BAD))
    job = await salon.arun(source, llm)
    assert (job.status, job.attempts) == (JobStatus.SUCCEEDED, 1)
    expected = len(PRICE_LIST) + len(HOURS) + len(REST)
    # Three facts were dropped by code and counted; nothing else was.
    assert salon.source(source) == f"done||{expected}|0|{len(BAD)}|0|0"
    rows = salon.rows(
        "select kind || '|' || source || '|' || source_name || '|' || source_place "
        "|| '|' || quote || '|' || status || '|' || source_date_kind || '|' || "
        "coalesce(note, '') || '|' || coalesce(created_by::text, '') "
        "from public.proposals where business_id = :b order by created_at, id"
    )
    assert len(rows) == expected
    # What the reading found, by kind, is on the source too (T207: the setup chat).
    assert json.loads(
        salon.one(
            "select suggested_kinds::text from public.knowledge_sources "
            "where business_id = :b"
        )
    ) == {"service": 4, "hours": 7, "policy": 1, "faq": 2, "employee": 1}
    by_quote = {row.split("|")[4]: row.split("|") for row in rows}
    price = by_quote["תספורת נשים 120 ש״ח"]
    assert price == [
        "service",
        "file",
        FILE_NAME,
        "1",
        "תספורת נשים 120 ש״ח",
        "proposed",
        "read",
        "",
        "",
    ]
    assert by_quote["ילדים מתחת לגיל 6 לא נכנסים לעמדת הצבע."][7] == (
        "policy_without_topic"
    )
    assert by_quote["שבת: סגור"][3] == "2"
    services = salon.rows(
        "select suggested ->> 'name' || '|' || coalesce(suggested ->> 'price_kind', '')"
        " || '|' || coalesce(suggested ->> 'price_amount', '') from public.proposals "
        "where business_id = :b and kind = 'service' order by 1"
    )
    assert services == [
        "טיפול קרטין|fixed|150.00",
        "פן|from|90.00",
        "צבע|on_consultation|",
        "תספורת נשים|fixed|120.00",
    ]
    days = salon.rows(
        "select coalesce(suggested ->> 'weekday', suggested ->> 'on_date') || ':' || "
        "(suggested ->> 'is_closed') from public.proposals "
        "where business_id = :b and kind = 'hours' order by 1"
    )
    uploaded = datetime.datetime.fromisoformat(
        salon.one(
            "select created_at at time zone 'UTC' from public.knowledge_sources "
            "where business_id = :b"
        )
    ).date()
    year = (
        uploaded.year
        if datetime.date(uploaded.year, 12, 25) >= uploaded
        else uploaded.year + 1
    )
    assert set(days) == {
        "0:false",
        "1:false",
        "2:false",
        "3:false",
        "4:false",
        "6:true",
        f"{year}-12-25:true",
    }
    # Nothing was written to the Brain, and nobody approved anything.
    assert (
        salon.one(
            "select (select count(*) from public.services where business_id = :b) + "
            "(select count(*) from public.business_hours where business_id = :b)"
        )
        == "0"
    )
    assert (
        salon.one(
            "select count(*) from public.proposals where business_id = :b "
            "and status <> 'proposed'"
        )
        == "0"
    )


async def test_the_upload_day_is_the_businesss_day_not_utcs(salon: Salon) -> None:
    """Review T4: a business in Jerusalem that uploads at 00:30 on 1 January has
    uploaded on 1 January, though it is still 31 December in UTC; a dated day takes the
    first such day on or after THAT day, and the suggestion says that day was the read
    day. The year is the injected day's, never the test machine's."""
    page = "שעות פעילות\nב-31 בדצמבר הסלון סגור"
    source = salon.add_source(
        pages=(page,), created_at="'2026-12-31 22:30:00+00'::timestamptz"
    )
    closed = fact(
        "hours", {"on_date": "12-31", "is_closed": "true"}, "ב-31 בדצמבר הסלון סגור", 1
    )
    await salon.arun(source, scripted(reply(closed)), time_zone="Asia/Jerusalem")
    (row,) = salon.rows(
        "select (suggested ->> 'on_date') || '|' || source_date from "
        "public.proposals where business_id = :b"
    )
    assert row == "2027-12-31|2027-01-01"
    # The same source read with no zone is read on its UTC day.
    other = salon.add_source(
        pages=(page,), created_at="'2026-12-31 22:30:00+00'::timestamptz"
    )
    await salon.arun(other, scripted(reply(closed)))
    assert "2026-12-31|2026-12-31" in salon.rows(
        "select (suggested ->> 'on_date') || '|' || source_date from "
        "public.proposals where business_id = :b"
    )


async def test_the_job_leaves_events_without_an_actor_and_one_cost_row_per_call(
    salon: Salon,
) -> None:
    source = salon.add_source()
    await salon.arun(source, scripted(reply(*PRICE_LIST)))
    suggested = salon.rows(
        "select coalesce(actor_user_id::text, 'none') || '|' || payload::text "
        "from public.audit_events where business_id = :b "
        "and action = 'proposal.suggested'"
    )
    assert suggested == ['none|{"kind": "service", "source": "file"}'] * 4
    (event,) = salon.rows(
        "select coalesce(actor_user_id::text, 'none') || '|' || payload::text "
        "from public.audit_events where business_id = :b "
        "and action = 'knowledge_source.read'"
    )
    actor, payload = event.split("|", 1)
    assert actor == "none"
    assert json.loads(payload) == {
        "suggested": 4,
        "known": 0,
        "dropped": 0,
        "over_cap": 0,
        "rejected": 0,
    }
    assert FILE_NAME not in event
    (call,) = salon.rows(
        "select purpose || '|' || prompt_version || '|' || outcome || '|' || "
        "requested_model from public.llm_calls where business_id = :b"
    )
    assert call == "document_extract|document-extract-v3|ok|claude-haiku-5-5"


async def test_the_model_gets_the_pages_and_nothing_of_the_owner_or_the_file(
    salon: Salon,
) -> None:
    source = salon.add_source()
    llm = scripted(reply())
    await salon.arun(source, llm)
    (request,) = llm.requests
    (message,) = request.messages
    assert isinstance(message.content, str)
    assert message.content.count("<page n=") == 3
    assert FILE_NAME not in message.content and "סלון בדיקה" not in message.content
    assert salon.source(source) == "done||0|0|0|0|0"


async def test_the_screen_sees_reading_while_the_model_works(salon: Salon) -> None:
    """The `reading` mark is a side transaction: it is committed before the first call,
    though the attempt's own transaction is still open."""
    source = salon.add_source()
    seen: list[str] = []

    class Watching:
        capabilities = scripted().capabilities

        def __init__(self, inner: Any) -> None:
            self.inner = inner

        def with_sinks(self, sinks: Sequence[CallSink]) -> "Watching":
            return Watching(self.inner.with_sinks(sinks))

        async def complete(self, request: LLMRequest) -> LLMResponse:
            seen.append(salon.source(source).split("|")[0])
            response: LLMResponse = await self.inner.complete(request)
            return response

        async def stream(self, request: LLMRequest, on_text: Any) -> LLMResponse:
            raise NotImplementedError

    assert salon.source(source).split("|")[0] == "queued"
    await salon.arun(source, Watching(scripted(reply())))
    assert seen == ["reading"]


# --- criterion 10: a failed attempt ---------------------------------------------------


def two_chunks() -> list[str]:
    return [PAGE_1 + "\n" + "מ" * 4_500, PAGE_2 + "\n" + "מ" * 4_500]


@pytest.mark.parametrize(
    ("script", "code", "attempts"),
    [
        pytest.param(
            [ProviderUnavailable("down"), ProviderUnavailable("down")],
            "model_failed",
            2,
            id="a provider error twice",
        ),
        pytest.param(
            [ProviderTimeout("slow"), reply(fact("service", {"name": "x"}, "x"))],
            None,
            2,
            id="a timeout, then the second attempt reads it",
        ),
        pytest.param(
            [scripted_reply('{"facts": [', stop_reason="max_tokens")] * 2,
            "model_cut_off",
            1,
            id="output cut off at the floor: the same tree is not run again",
        ),
        pytest.param(
            [scripted_reply("not json")] * 2,
            "model_failed",
            2,
            id="output that is not the schema",
        ),
        pytest.param(
            [BudgetExceeded("over")], "model_budget", 1, id="the budget: no second try"
        ),
        pytest.param(
            [scripted_reply("", stop_reason="refusal")],
            "model_refused",
            1,
            id="a refusal: no second try",
        ),
    ],
)
async def test_a_model_error_fails_the_attempt_and_the_source_after_the_last(
    salon: Salon,
    script: list[Any],
    code: str | None,
    attempts: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    source = salon.add_source()
    job = await salon.arun(source, scripted(*script))
    assert job.attempts == attempts
    if code is None:
        assert job.status is JobStatus.SUCCEEDED
        assert salon.source(source).startswith("done|")
        return
    assert job.status is JobStatus.FAILED
    assert salon.source(source).startswith(f"failed|{code}|0|0|0|0|0")
    # Nothing was suggested, and the failure is told with a code and an attempt only.
    assert (
        salon.one("select count(*) from public.proposals where business_id = :b") == "0"
    )
    (event,) = salon.rows(
        "select payload::text from public.audit_events where business_id = :b "
        "and action = 'knowledge_source.failed'"
    )
    assert json.loads(event) == {"code": code, "attempt": attempts}
    for page in (PAGE_1, PAGE_2, PAGE_3):
        assert page not in caplog.text and page.split("\n")[1] not in caplog.text


async def test_no_key_fails_the_source_at_once_and_spends_nothing(salon: Salon) -> None:
    source = salon.add_source()
    job = await salon.arun(source, None)
    assert (job.status, job.attempts) == (JobStatus.FAILED, 1)
    assert salon.source(source).startswith("failed|model_unavailable|")
    assert (
        salon.one("select count(*) from public.llm_calls where business_id = :b") == "0"
    )


async def test_a_rolled_back_attempt_keeps_the_cost_of_the_calls_it_made(
    salon: Salon,
) -> None:
    """The first chunk is read and paid for, the second fails: the attempt (and what it
    would have suggested) is gone, the two cost rows are not. Twice: two attempts."""
    source = salon.add_source(two_chunks())
    usage = Usage(input_tokens=1000, output_tokens=200)
    llm = scripted(
        *[
            item
            for _ in range(2)
            for item in (
                reply(*PRICE_LIST, usage=usage),
                ProviderUnavailable("down"),
            )
        ]
    )
    job = await salon.arun(source, llm)
    assert (job.status, job.attempts) == (JobStatus.FAILED, 2)
    assert (
        salon.one("select count(*) from public.proposals where business_id = :b") == "0"
    )
    calls = salon.rows(
        "select outcome || '|' || input_tokens || '|' || (cost_usd > 0) "
        "from public.llm_calls where business_id = :b order by created_at, id"
    )
    # An attempt reads its chunks at once, so its two rows land in either order;
    # attempt 2 starts only after attempt 1's rows are written.
    one_each = ["ok|1000|true", "unavailable|0|false"]
    assert [sorted(calls[:2]), sorted(calls[2:])] == [one_each, one_each]
    total = Decimal(
        salon.one("select sum(cost_usd) from public.llm_calls where business_id = :b")
    )
    assert (
        total == 2 * (Decimal(1000) * Decimal("0.10") + 200 * Decimal("0.50")) / 10**6
    )
    assert salon.source(source).startswith("failed|model_failed|")


async def test_an_attempt_that_takes_too_long_is_a_timeout_and_nothing_else_is_kept(
    salon: Salon, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(extraction, "ATTEMPT_SECONDS", 0.2)

    class Slow:
        capabilities = scripted().capabilities

        def __init__(self, inner: ScriptedLLM, sinks: Sequence[CallSink] = ()) -> None:
            self.inner, self.sinks = inner, sinks

        def with_sinks(self, sinks: Sequence[CallSink]) -> "Slow":
            return Slow(self.inner, sinks)

        async def complete(self, request: LLMRequest) -> LLMResponse:
            await asyncio.sleep(5)
            raise AssertionError("not reached")

        async def stream(self, request: LLMRequest, on_text: Any) -> LLMResponse:
            raise NotImplementedError

    source = salon.add_source()
    job = await salon.arun(source, Slow(scripted()))
    assert (job.status, job.attempts) == (JobStatus.FAILED, 2)
    assert salon.source(source).startswith("failed|timed_out|")
    # A call that was cut off never answered, so it has no usage to price: no cost row
    # (the calls that DID answer before a failure keep theirs: the tests above).
    assert (
        salon.one("select count(*) from public.llm_calls where business_id = :b") == "0"
    )
    assert (
        salon.one("select count(*) from public.proposals where business_id = :b") == "0"
    )


async def test_a_source_that_is_done_is_not_read_again_and_nothing_is_added_twice(
    salon: Salon,
) -> None:
    source = salon.add_source()
    first = scripted(reply(*PRICE_LIST))
    await salon.arun(source, first)
    again = scripted(reply(*PRICE_LIST))
    await salon.arun(source, again)  # a second delivery of the same job
    assert again.requests == [] and salon.source(source).startswith("done||4|")
    # Queued again by the owner: read again, and what already waits is not added.
    salon.target.sql(
        "update public.knowledge_sources set status = 'queued', suggested_count = 0 "
        f"where id = '{source}'"
    )
    await salon.arun(source, scripted(reply(*PRICE_LIST)))
    assert salon.source(source) == "done||0|4|0|0|0"
    assert (
        salon.one("select count(*) from public.proposals where business_id = :b") == "4"
    )


async def test_a_failed_source_is_not_read_until_queued_again_and_then_it_is_clean(
    salon: Salon,
) -> None:
    """Review T2: a job delivered for a `failed` source reads nothing and costs nothing;
    the owner queues it again (the upload route does) and the next reading ends `done`
    with its failure code cleared."""
    source = salon.add_source()
    broken = ScriptedLLM([ProviderUnavailable("down"), ProviderUnavailable("down")])
    await salon.arun(source, broken)
    assert salon.source(source).startswith("failed|model_failed|")
    cost = salon.one("select count(*) from public.llm_calls where business_id = :b")
    late = scripted(reply(*PRICE_LIST))
    await salon.arun(source, late)  # a delivery after the end
    assert late.requests == [] and salon.source(source).startswith(
        "failed|model_failed|"
    )
    assert (
        salon.one("select count(*) from public.llm_calls where business_id = :b")
        == cost
    )
    # What `service.queue_again` does (the table forbids a queued row with a failure).
    salon.target.sql(
        "update public.knowledge_sources set status = 'queued', failure_code = null, "
        f"started_at = null, finished_at = null where id = '{source}'"
    )
    await salon.arun(source, scripted(reply(*PRICE_LIST)))
    assert salon.source(source) == "done||4|0|0|0|0"  # no failure code left


async def test_a_source_that_is_not_there_fails_the_job_without_a_word_to_anyone(
    salon: Salon,
) -> None:
    job = await salon.arun(uuid.uuid4(), scripted())
    assert job.status is JobStatus.FAILED and job.attempts == 1
    assert (
        salon.one("select count(*) from public.audit_events where business_id = :b")
        == "0"
    )


# --- criterion 11, the job's half -----------------------------------------------------


async def test_the_sixth_value_of_a_key_is_over_the_cap_and_counted_on_the_source(
    salon: Salon,
) -> None:
    pages = [f"תספורת נשים {100 + n} ש״ח" for n in range(7)]
    source = salon.add_source(pages)
    facts = [
        fact(
            "service",
            {
                "name": "תספורת נשים",
                "price_kind": "fixed",
                "price_amount": str(100 + n),
            },
            text,
            n + 1,
        )
        for n, text in enumerate(pages)
    ]
    await salon.arun(source, scripted(reply(*facts)))
    assert salon.source(source) == "done||5|0|0|2|0"
    assert (
        salon.one(
            "select count(*) from public.proposals where business_id = :b "
            "and status = 'proposed'"
        )
        == "5"
    )


async def test_a_changed_price_in_the_same_file_closes_the_older_suggestion_as_a_job(
    salon: Salon,
) -> None:
    """The supersede statement of a job names no person (no `decided_by` grant)."""
    old = salon.add_source(["תספורת נשים 120 ש״ח"])
    await salon.arun(old, scripted(reply(PRICE_LIST[0])))
    new = salon.add_source(["תספורת נשים 130 ש״ח"])
    changed = fact(
        "service",
        {"name": "תספורת נשים", "price_kind": "fixed", "price_amount": "130"},
        "תספורת נשים 130 ש״ח",
    )
    await salon.arun(new, scripted(reply(changed)))
    rows = salon.rows(
        "select status || '|' || (suggested ->> 'price_amount') || '|' || "
        "coalesce(decided_by::text, 'none') from public.proposals "
        "where business_id = :b order by created_at, id"
    )
    assert rows == ["superseded|120.00|none", "proposed|130.00|none"]
    assert (
        salon.one(
            "select count(*) from public.audit_events where business_id = :b "
            "and action = 'proposal.superseded' and actor_user_id is null"
        )
        == "1"
    )


async def test_what_a_person_rejected_is_not_suggested_again_from_a_file(
    salon: Salon,
) -> None:
    first = salon.add_source(["תספורת נשים 120 ש״ח"])
    await salon.arun(first, scripted(reply(PRICE_LIST[0])))
    salon.target.sql(
        "update public.proposals set status = 'rejected', decided_at = now(), "
        f"decided_by = '{salon.owner}' "
        f"where business_id = '{salon.business}'"
    )
    again = salon.add_source(["תספורת נשים 120 ש״ח  "], name="אחר.pdf")
    await salon.arun(again, scripted(reply(PRICE_LIST[0])))
    assert salon.source(again) == "done||0|0|0|0|1"
    assert (
        salon.one("select count(*) from public.proposals where business_id = :b") == "1"
    )


# --- T323: the business's cap on reading sources -------------------------------

CAP = SpendCap(Decimal("0.05"), 86400)


def spend_row(
    salon: Salon, cost: str, *, purpose: str = "document_extract", age: str = "1 minute"
) -> None:
    """One `llm_calls` row of the business, written as the database owner."""
    salon.target.sql(
        "insert into public.llm_calls (business_id, provider, requested_model, "
        "prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens, "
        "cache_creation_tokens, cost_usd, latency_ms, outcome, created_at) values "
        f"('{salon.business}', 'scripted', 'claude-haiku-5-5', 'v', '{purpose}', 0, 0, "
        f"0, 0, {cost}, 1, 'ok', now() - interval '{age}')"
    )


async def test_a_business_at_its_sources_cap_fails_its_document_model_budget_once(
    salon: Salon,
) -> None:
    """Criterion 2 (documents): at the cap the source fails `model_budget` for good (one
    attempt, no call, no suggestion); just under it the reading runs; 0 refuses all."""
    source = salon.add_source()
    spend_row(salon, "0.05")
    llm = scripted(reply(*PRICE_LIST))
    job = await salon.arun(source, llm, cap=CAP)
    assert (job.status, job.attempts) == (JobStatus.FAILED, 1)
    assert llm.requests == []
    assert salon.source(source).startswith("failed|model_budget|")
    assert salon.rows("select 1 from public.proposals where business_id = :b") == []
    # Just under the cap: another business's document is read.
    other = salon.add_source(name="עוד.pdf")
    under = SpendCap(Decimal("0.0500001"), 86400)
    job = await salon.arun(other, llm, cap=under)
    assert job.status == JobStatus.SUCCEEDED and len(llm.requests) >= 1
    # A cap of 0 refuses every document.
    third = salon.add_source(name="שלישי.pdf")
    quiet = scripted(reply(*PRICE_LIST))
    await salon.arun(third, quiet, cap=SpendCap(Decimal(0), 86400))
    assert quiet.requests == []
    assert salon.source(third).startswith("failed|model_budget|")


async def test_the_sources_cap_counts_only_its_own_purpose_business_and_window(
    salon: Salon, throwaway: Target, auth_users: AuthUsers
) -> None:
    """Criterion 3: interview rows, another business's rows and rows past the window do
    not count; a shorter window (the setting) forgets what a longer one counts."""
    (sibling,) = seed(throwaway, Seed(auth_users[0].id, "אחר"))
    for purpose in ("interview_extract", "receptionist_turn", "preferences_suggest"):
        spend_row(salon, "1.00", purpose=purpose)
    spend_row(salon, "1.00", age="25 hours")
    throwaway.sql(
        "insert into public.llm_calls (business_id, provider, requested_model, "
        "prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens, "
        "cache_creation_tokens, cost_usd, latency_ms, outcome) values "
        f"('{sibling}', 'scripted', 'claude-haiku-5-5', 'v', 'document_extract', 0, 0, "
        "0, 0, 1.00, 1, 'ok')"
    )
    llm = scripted(reply(*PRICE_LIST), reply(*PRICE_LIST))
    job = await salon.arun(salon.add_source(), llm, cap=CAP)
    assert job.status == JobStatus.SUCCEEDED and llm.requests
    spend_row(salon, "0.06", age="2 hours")
    refused = salon.add_source(name="נדחה.pdf")
    await salon.arun(refused, llm, cap=CAP)
    assert salon.source(refused).startswith("failed|model_budget|")
    shorter = SpendCap(Decimal("0.05"), 3600)
    again = salon.add_source(name="שוב.pdf")
    assert (await salon.arun(again, llm, cap=shorter)).status == JobStatus.SUCCEEDED

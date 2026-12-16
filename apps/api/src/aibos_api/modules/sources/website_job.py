"""The job `sources.read_website`: read an owner's website into suggestions (T207
step 2, ADR-027). The worker binds it (`aibos_workers.website`); everything that
decides is here, so the fake fetcher, the fake queue, a throwaway database and the
scripted model prove it without a process.

ONE ATTEMPT, IN THIS ORDER
1. Read the source in the attempt's own transaction. A source that is `done` or `failed`
   is left alone (delivery is at-least-once; a failed one waits for the owner).
2. A SIDE transaction marks it `reading`.
3. PAGES. If the source has no pages yet, read the site through the `FetchPort` (the
   crawl of `crawl.py`: this host only, 20 pages, 60,000 characters, 60 s) and store
   EVERY page and the counts in ONE side transaction, under a lock on the source row
   that re-checks no pages exist (a concurrent run of the same source stores nothing).
   Pages and counts are then there whatever happens to the attempt, so a second attempt
   finds them and fetches nothing.
   A site that cannot be read is a code on the source and NO model call.
4. EXTRACTION, unchanged from a document's (`extract.suggest_from`): the pages in the
   order read, numbered by position, with no host, address or title in the prompt; the
   suggestions say their source is `website`, the host, the page's address and the day
   read in the business's zone. `done` is set in the same transaction as the
   suggestions.

A FAILURE. `website_unreachable` may be a bad minute, so the second attempt tries again;
every other code of the reading cannot get better and fails at once, as does the model's
permanent error (`extract.failure_code`). After the last attempt a side transaction
marks the source `failed` with the code and writes `knowledge_source.failed`.

THE FETCHER IS CLOSED once per attempt that opened it, whatever came of the reading.

NOTHING OF THE SITE IS EVER LOGGED OR AUDITED: no address, no page text. The logs and
the audit payload hold ids, codes, counts and the class of an error. The payload of the
job holds the source's id only (the library logs a job's arguments); the address is read
from the source row.
"""

import asyncio
import datetime
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final
from zoneinfo import ZoneInfo

from sqlalchemy import text

from aibos_api.core.fetch import FetchPort
from aibos_api.core.jobs.port import JobContext, PermanentJobError
from aibos_api.modules.brain.models import Source
from aibos_api.modules.llm import LLMConfigurationError, SinkBinder, SpendCap
from aibos_api.modules.sources import crawl
from aibos_api.modules.sources.crawl import WebsiteCode, WebsiteFailure
from aibos_api.modules.sources.extract import (
    Counts,
    fail,
    failure_code,
    finish,
    suggest_from,
)
from aibos_api.modules.sources.jobs import READ_WEBSITE, ReadWebsitePayload
from aibos_api.modules.sources.parsing import DocumentKind, Page, ParsedDocument
from aibos_api.modules.sources.website import AddressInvalid, normalize_address

logger = logging.getLogger(__name__)

# The reading's own 60 s, and a little more for the database and for closing: a reading
# that overruns it (a bug in a limit) ends as `timed_out`, not a hung worker.
READING_SECONDS: Final = crawl.MAX_SECONDS + 20.0
ADDRESS_INVALID: Final = "address_invalid"
# The one code of a reading that a second attempt may fix.
_RETRIED = WebsiteCode.UNREACHABLE.value

_READ_SOURCE = text(
    "select name, status, address, clock_timestamp() as now_at, "
    "(select count(*) from public.documents d where d.business_id = s.business_id "
    "and d.source_id = s.id) as stored "
    "from public.knowledge_sources s "
    "where business_id = :business_id and id = :id and kind = 'website'"
)
_READ_PAGES = text(
    "select position, page_url, text from public.documents "
    "where business_id = :business_id and source_id = :id order by position"
)
_READING = text(
    "update public.knowledge_sources set status = 'reading', "
    "started_at = clock_timestamp(), updated_at = clock_timestamp() "
    "where business_id = :business_id and id = :id and status in ('queued', 'reading')"
)
_LOCK_SOURCE = text(
    "select id from public.knowledge_sources "
    "where business_id = :business_id and id = :id for update"
)
_COUNT_STORED = text(
    "select count(*) from public.documents "
    "where business_id = :business_id and source_id = :id"
)
_STORE_PAGES = text(
    "insert into public.documents (business_id, source_id, position, page_url, text) "
    "values (:business_id, :source_id, :position, :page_url, :text)"
)
_STORE_COUNTS = text(
    "update public.knowledge_sources set pages = :pages, characters = :characters, "
    "pages_without_text = :without_text, pages_not_read = :not_read, "
    "updated_at = clock_timestamp() "
    "where business_id = :business_id and id = :id and status = 'reading'"
)


@dataclass(frozen=True)
class _Site:
    host: str
    address: str
    status: str
    read_on: datetime.date
    stored: int


async def read_website_source(
    context: JobContext,
    payload: ReadWebsitePayload,
    *,
    llm: SinkBinder | None,
    fetcher: Callable[[], FetchPort],
    cap: SpendCap | None = None,
) -> None:
    """One attempt of `sources.read_website` (see the module docstring). `llm` is the
    process's port, or None when it has no key; `fetcher` makes the port a reading uses
    (the guarded adapter in the worker, a fake in a test); `cap` is the business's cap
    on reading sources, shared with documents (T323; None: no cap)."""
    business_id, source_id = context.business_id, payload.source_id
    where = {"business_id": business_id, "id": source_id}
    row = (await context.session.execute(_READ_SOURCE, where)).mappings().one_or_none()
    if row is None:
        raise PermanentJobError("the source is not there")
    site = _Site(
        host=row["name"],
        address=row["address"],
        status=row["status"],
        read_on=row["now_at"].astimezone(ZoneInfo(payload.time_zone)).date(),
        stored=row["stored"],
    )
    if site.status in ("done", "failed"):
        return
    async with context.side_transaction() as side:
        await side.execute(_READING, where)
    try:
        if site.stored == 0:
            await _read_and_store(context, site, source_id, fetcher)
        result = await _extract(context, site, source_id, llm, cap)
    except Exception as error:
        code, permanent = _failure_code(error)
        last = context.attempt >= READ_WEBSITE.max_attempts
        logger.warning(
            "website reading failed",
            extra={
                "fields": {
                    "business_id": str(business_id),
                    "source_id": str(source_id),
                    "attempt": context.attempt,
                    "code": code,
                    "error": type(error).__name__,
                }
            },
        )
        if not (permanent or last):
            raise  # the queue runs the second attempt
        await fail(context, source_id, code)
        raise PermanentJobError(code) from None
    await finish(context, source_id, result)


def _failure_code(error: BaseException) -> tuple[str, bool]:
    """The code for an error and whether trying again is pointless. The reading's own
    codes first; the model's and the rest as a document's."""
    if isinstance(error, WebsiteFailure):
        return error.code.value, error.code.value != _RETRIED
    if isinstance(error, AddressInvalid):
        return ADDRESS_INVALID, True
    return failure_code(error)


async def _read_and_store(
    context: JobContext,
    site: _Site,
    source_id: uuid.UUID,
    fetcher: Callable[[], FetchPort],
) -> None:
    """Steps 3: the reading, and its pages and counts in one side transaction. Raises
    `WebsiteFailure` (nothing stored, no model called)."""
    address = normalize_address(site.address)
    port = fetcher()
    try:
        async with asyncio.timeout(READING_SECONDS):
            reading = await crawl.read_website(port, address)
    finally:
        await port.aclose()
    async with context.side_transaction() as side:
        # Two runs of one source (a slow worker's job and the sweep's retry of it) may
        # both have read the site. The row lock makes the second wait for the first's
        # commit; it then finds the pages and stores nothing: the first reading stands.
        # (Two statements: the count must be taken after the lock is granted.)
        where = {"business_id": context.business_id, "id": source_id}
        locked = (await side.execute(_LOCK_SOURCE, where)).one_or_none()
        if locked is None or (await side.execute(_COUNT_STORED, where)).scalar_one():
            return
        await side.execute(
            _STORE_PAGES,
            [
                {
                    "business_id": context.business_id,
                    "source_id": source_id,
                    "position": position,
                    "page_url": page.url,
                    "text": page.text,
                }
                for position, page in enumerate(reading.pages, start=1)
            ],
        )
        await side.execute(
            _STORE_COUNTS,
            {
                "business_id": context.business_id,
                "id": source_id,
                "pages": len(reading.pages) + reading.pages_without_text,
                "characters": reading.characters,
                "without_text": reading.pages_without_text,
                "not_read": reading.pages_not_read,
            },
        )


async def _extract(
    context: JobContext,
    site: _Site,
    source_id: uuid.UUID,
    llm: SinkBinder | None,
    cap: SpendCap | None,
) -> Counts:
    """Step 4: the stored pages to suggestions, after the business's cap is checked."""
    if llm is None:
        raise LLMConfigurationError("the job has no model")
    rows = (
        await context.session.execute(
            _READ_PAGES, {"business_id": context.business_id, "id": source_id}
        )
    ).all()
    document = ParsedDocument(
        kind=DocumentKind.TXT,
        pages=tuple(Page(number=row[0], text=row[2]) for row in rows),
        pages_without_text=0,
    )
    return await suggest_from(
        context,
        llm,
        document,
        source=Source.WEBSITE,
        name=site.host,
        read_on=site.read_on,
        places={row[0]: row[1] for row in rows},
        cap=cap,
    )

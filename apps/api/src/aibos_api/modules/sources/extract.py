"""The job `sources.extract`: read an uploaded document into suggestions (T206 step 3,
ADR-026 decisions 2 to 4; T378). The worker binds it (`aibos_workers.extract`);
everything that decides is here, so the fake queue, a throwaway database, the fake
storage and the scripted model prove it without a process.

ONE ATTEMPT, IN THIS ORDER
1. Read the source in the attempt's own transaction (the job role sees its business
   only). A source that is `done` is left alone: delivery is at-least-once. One that
   was refused only has its file deleted again.
2. A SIDE transaction marks it `reading`, so the screen sees progress at once. A source
   with no pages yet is taken in from file storage (`intake`): measured, hashed, read
   in a process of its own and stored. One with pages (also every source the older
   upload route queued) needs no storage.
3. One `document-extract-v3` call per chunk, through `LLMPort`, while the attempt's
   transaction is idle. Each call's `llm_calls` row is written in a side transaction of
   its own (`JobContext.side_transaction`), so an attempt that is rolled back keeps the
   money it spent (invariant 12). The whole attempt may take `ATTEMPT_SECONDS`.
4. `verify` (code decides) keeps the facts whose words are on their page and whose
   numbers are in the words; `proposals.suggest` adds what is new (it takes the Brain's
   write lock for this one short step); the source is `done` with its counts and the
   `knowledge_source.read` event (no actor) in the same transaction as the suggestions.

A FAILURE. An error of the model or of this attempt fails the attempt; the queue runs a
second one. After the last attempt (or at once for an error that cannot get better: no
key, a refusal, a budget) a side transaction marks the source `failed` with a code and
writes `knowledge_source.failed`: a code and an attempt number, never a word of the
document. A refused file, a duplicate and an upload with no file are final at once, and
the file is deleted from storage; where another run of the source has stored its pages
in the meantime, such a late refusal marks and deletes nothing. A model failure keeps
the file. Running a finished source again adds nothing: `suggest` knows what already
waits.

NOTHING OF THE DOCUMENT IS EVER LOGGED. The page text goes to the model and to the
database; the logs and the audit payload hold ids, codes and counts.
"""

import asyncio
import datetime
import json
import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Final, Literal
from zoneinfo import ZoneInfo

from pydantic import ValidationError
from sqlalchemy import RowMapping, text

from aibos_api.core.jobs.port import JobContext, PermanentJobError
from aibos_api.core.storage import StorageMissing, StoragePort, StorageUnavailable
from aibos_api.core.storage_settings import StorageNotConfigured
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.brain.models import Source
from aibos_api.modules.llm import (
    AuthenticationFailed,
    BudgetExceeded,
    InvalidOutput,
    LLMConfigurationError,
    LLMError,
    ModelRefused,
    OutputTruncated,
    RequestRejected,
    SinkBinder,
    SpendCap,
    SpendLimitReached,
    UnknownModelPrice,
    persisting_sinks,
    spent_since,
)
from aibos_api.modules.proposals.suggest import suggest
from aibos_api.modules.sources.chunking import Chunk, chunk_document
from aibos_api.modules.sources.intake import (
    DuplicateUpload,
    discard,
    in_flight,
    pages_stored,
    take_in,
)
from aibos_api.modules.sources.jobs import EXTRACT, ExtractPayload
from aibos_api.modules.sources.limits import DocumentRefused, Refusal
from aibos_api.modules.sources.parse_process import ReadingProcess
from aibos_api.modules.sources.parsing import DocumentKind, Page, ParsedDocument
from aibos_api.modules.sources.prompts import (
    EXTRACT_PURPOSE,
    Extraction,
    extract_request,
)
from aibos_api.modules.sources.reading import read_in_halves
from aibos_api.modules.sources.verify import verify

logger = logging.getLogger(__name__)

ATTEMPT_SECONDS: Final = 300.0


class Failure:
    """The codes a failed source carries; the web app translates them. A refused file
    carries the code of `limits.Refusal`."""

    MODEL_UNAVAILABLE = "model_unavailable"  # no key, a key refused, no price
    MODEL_BUDGET = "model_budget"  # the run's or the account's limit
    MODEL_REFUSED = "model_refused"
    MODEL_FAILED = "model_failed"  # an error of the provider, or output we cannot use
    MODEL_CUT_OFF = "model_cut_off"
    TIMED_OUT = "timed_out"
    INTERNAL = "internal_error"
    DUPLICATE = "duplicate"  # another live source holds the same bytes
    UPLOAD_MISSING = "upload_missing"  # "finished", and no file is there
    STORAGE_UNAVAILABLE = "storage_unavailable"


# What is final about the file itself: it is deleted from storage.
_DELETED: Final = frozenset(
    {*(r.value for r in Refusal), Failure.DUPLICATE, Failure.UPLOAD_MISSING}
)


# The errors a second attempt cannot fix.
_PERMANENT: dict[type[Exception], str] = {
    LLMConfigurationError: Failure.MODEL_UNAVAILABLE,
    AuthenticationFailed: Failure.MODEL_UNAVAILABLE,
    UnknownModelPrice: Failure.MODEL_UNAVAILABLE,
    BudgetExceeded: Failure.MODEL_BUDGET,
    SpendLimitReached: Failure.MODEL_BUDGET,
    ModelRefused: Failure.MODEL_REFUSED,
    RequestRejected: Failure.MODEL_FAILED,
}


def failure_code(error: BaseException) -> tuple[str, bool]:
    """The code for an error, and whether trying again is pointless."""
    if isinstance(error, DocumentRefused):
        return error.code.value, True
    if isinstance(error, DuplicateUpload):
        return Failure.DUPLICATE, True
    if isinstance(error, StorageMissing):
        return Failure.UPLOAD_MISSING, True
    if isinstance(error, StorageUnavailable | StorageNotConfigured):
        return Failure.STORAGE_UNAVAILABLE, False
    for kind, code in _PERMANENT.items():
        if isinstance(error, kind):
            return code, True
    if isinstance(error, OutputTruncated):
        # Only after the halving ran out (a part cut off at the floor, or the reading's
        # calls used): a second attempt would run the same tree (T207 review S6).
        return Failure.MODEL_CUT_OFF, True
    if isinstance(error, LLMError | InvalidOutput | ValidationError):
        return Failure.MODEL_FAILED, False
    if isinstance(error, TimeoutError):
        return Failure.TIMED_OUT, False
    return Failure.INTERNAL, False


@dataclass(frozen=True)
class _Source:
    name: str
    status: str
    failure_code: str | None
    file_type: str
    path: str
    uploaded_on: datetime.date


_READ_SOURCE = text(
    "select name, status, failure_code, file_type, storage_path, created_at "
    "from public.knowledge_sources "
    "where business_id = :business_id and id = :id and kind = 'file'"
)
_READ_PAGES = text(
    "select page_number, text from public.documents "
    "where business_id = :business_id and source_id = :id order by position"
)
_READING = text(
    "update public.knowledge_sources set status = 'reading', "
    "started_at = clock_timestamp(), updated_at = clock_timestamp() "
    "where business_id = :business_id and id = :id and status in ('queued', 'reading')"
)
_DONE = text(
    "update public.knowledge_sources set status = 'done', failure_code = null, "
    "suggested_count = :suggested, known_count = :known, dropped_count = :dropped, "
    "over_cap_count = :over_cap, rejected_before_count = :rejected_before, "
    "suggested_kinds = cast(:kinds as jsonb), "
    "finished_at = clock_timestamp(), updated_at = clock_timestamp() "
    "where business_id = :business_id and id = :id "
    "and status in ('queued', 'reading') returning id"
)
_FAILED = text(
    "update public.knowledge_sources set status = 'failed', failure_code = :code, "
    "finished_at = clock_timestamp(), updated_at = clock_timestamp() "
    "where business_id = :business_id and id = :id "
    "and status in ('queued', 'reading') returning id"
)


async def extract_source(
    context: JobContext,
    payload: ExtractPayload,
    *,
    llm: SinkBinder | None,
    cap: SpendCap | None,
    storage: Callable[[], StoragePort],
    parser: ReadingProcess | None = None,
) -> None:
    """One attempt of `sources.extract` (see the module docstring). `llm` is the
    process's port, or None when it has no key. `cap` is the business's cap on reading
    sources (T323: the worker passes the settings'; None, a script run, no cap).
    `storage` gives the worker's side of the file storage, asked only when a file has
    to be fetched or deleted; `parser` is the reading process (tests pass theirs)."""
    business_id, source_id = context.business_id, payload.source_id
    where = {"business_id": business_id, "id": source_id}
    row = (await context.session.execute(_READ_SOURCE, where)).mappings().one_or_none()
    if row is None:
        raise PermanentJobError("the source is not there")
    source = _source(row, payload)
    again = context.attempt < EXTRACT.max_attempts
    if source.status == "failed" and source.failure_code in _DELETED:
        # A worker stopped between the mark and the delete, or the delete failed.
        await discard(context, storage, source.path, again=again)
        return
    if source.status not in ("queued", "reading"):
        return  # a delivery after the end, or a source the owner has not queued again
    async with context.side_transaction() as side:
        await side.execute(_READING, where)
    try:
        if not await pages_stored(context.session, context, source_id):
            if not await take_in(
                context,
                source_id,
                source.path,
                storage=storage(),
                parser=parser or ReadingProcess(),
            ):
                return
            # The type is the one the bytes have, not the one the name had.
            row = (await context.session.execute(_READ_SOURCE, where)).mappings().one()
            source = _source(row, payload)
        result = await _read(context, source, payload, llm, cap)
    except Exception as error:
        code, permanent = failure_code(error)
        logger.warning(
            "document extraction failed",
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
        if not permanent and again:
            raise  # the queue runs the second attempt
        marked = await fail(context, source_id, code)
        if code in _DELETED:
            if not marked and await pages_stored(context.session, context, source_id):
                return  # another run read the file: it and its file are that run's
            # Also where the source was ended by somebody else: no run is left that
            # would delete its file.
            await discard(context, storage, source.path, again=again)
        raise PermanentJobError(code) from None
    await finish(context, source_id, result)


def _source(row: RowMapping, payload: ExtractPayload) -> _Source:
    return _Source(
        name=row["name"],
        status=row["status"],
        failure_code=row["failure_code"],
        file_type=row["file_type"],
        path=row["storage_path"],
        uploaded_on=row["created_at"].astimezone(ZoneInfo(payload.time_zone)).date(),
    )


async def finish(context: JobContext, source_id: uuid.UUID, result: "Counts") -> None:
    """The source is `done` with its counts, and `knowledge_source.read` is written, in
    the attempt's own transaction (the suggestions are in it too)."""
    business_id = context.business_id
    done = await context.session.execute(
        _DONE,
        {
            "business_id": business_id,
            "id": source_id,
            "suggested": result.suggested,
            "known": result.known,
            "dropped": result.dropped,
            "over_cap": result.over_cap,
            "rejected_before": result.rejected_before,
            "kinds": json.dumps(dict(result.kinds)),
        },
    )
    if done.one_or_none() is not None:
        await record(
            context.session,
            business_id=business_id,
            action=AuditAction.KNOWLEDGE_SOURCE_READ,
            target_type=AuditTarget.KNOWLEDGE_SOURCE,
            target_id=source_id,
            payload={
                "suggested": result.suggested,
                "known": result.known,
                "dropped": result.dropped,
                "over_cap": result.over_cap,
                "rejected": result.rejected_before,
            },
        )


@dataclass(frozen=True)
class Counts:
    suggested: int
    known: int
    dropped: int
    over_cap: int
    rejected_before: int
    # What this reading added, by Brain kind (`{"service": 4}`): the setup chat's words.
    kinds: Mapping[str, int] = field(default_factory=dict)


async def _read(
    context: JobContext,
    source: _Source,
    payload: ExtractPayload,
    llm: SinkBinder | None,
    cap: SpendCap | None,
) -> Counts:
    """Steps 3 and 4: the model's facts, what code keeps, and what `suggest` adds."""
    if llm is None:
        raise LLMConfigurationError("the job has no model")
    pages = (
        await context.session.execute(
            _READ_PAGES,
            {"business_id": context.business_id, "id": payload.source_id},
        )
    ).all()
    document = ParsedDocument(
        kind=DocumentKind(source.file_type),
        pages=tuple(Page(number=row[0], text=row[1]) for row in pages),
        pages_without_text=0,
    )
    return await suggest_from(
        context,
        llm,
        document,
        source=Source.FILE,
        name=source.name,
        read_on=source.uploaded_on,
        places=None,
        cap=cap,
    )


async def suggest_from(
    context: JobContext,
    llm: SinkBinder,
    document: ParsedDocument,
    *,
    source: Literal[Source.FILE, Source.WEBSITE],
    name: str,
    read_on: datetime.date,
    places: Mapping[int, str] | None,
    cap: SpendCap | None,
) -> Counts:
    """The model's facts for every chunk of `document`, what code keeps of them and what
    `suggest` adds. A file's suggestions say their page number; a website's (`places`:
    page number to the page's address) say the address.

    THE BUSINESS'S CAP (T323, ADR-039): documents and websites are one path (one
    purpose, `document_extract`). Before the first call the business's spend of that
    purpose in the cap's window is read in the attempt's own session (the job role sees
    its business only); at the cap `BudgetExceeded` ends the source `model_budget`, for
    good. A reading that began under the cap may pass it."""
    if cap is not None and cap.reached(
        await spent_since(
            context.session, context.business_id, (EXTRACT_PURPOSE,), cap.window
        )
    ):
        raise BudgetExceeded("the business's cap on reading sources is reached")
    port = llm.with_sinks(persisting_sinks(context.side_transaction))

    async def call(chunk: Chunk) -> Extraction:
        response = await port.complete(
            extract_request(chunk, business_id=context.business_id)
        )
        if not isinstance(response.parsed, Extraction):
            raise InvalidOutput("the reply is not an extraction")
        return response.parsed

    async with asyncio.timeout(ATTEMPT_SECONDS):
        # A few chunks at a time (review C3): ten dense chunks one by one could pass
        # the attempt's 300 s. A cut-off answer is asked again in halves (T207), each
        # call with its own `llm_calls` row, and the whole reading has a number of
        # calls it may not pass.
        parts = await read_in_halves(chunk_document(document), call)
    verified = verify(
        parts, file_name=name, uploaded_on=read_on, source=source, places=places
    )
    result = await suggest(context.session, context.business_id, verified.suggestions)
    return Counts(
        suggested=len(result.added),
        known=result.known + len(result.waiting),
        dropped=verified.dropped,
        over_cap=result.over_cap,
        rejected_before=result.rejected_before,
        kinds=result.added_kinds,
    )


async def fail(context: JobContext, source_id: uuid.UUID, code: str) -> bool:
    """The source is `failed` with its code, in a side transaction: the attempt's own
    is about to be rolled back. True when this call marked it.

    A code about the file itself (`_DELETED`) marks it only while no pages are stored:
    with pages, another run of this source read the file, and a late refusal of this
    one says nothing."""
    async with context.side_transaction() as side:
        # The row is locked first and its pages looked for after, so a run that is
        # storing them at this moment is waited for and seen.
        if code in _DELETED and await in_flight(side, context, source_id) is not False:
            return False
        marked = await side.execute(
            _FAILED,
            {"business_id": context.business_id, "id": source_id, "code": code},
        )
        if marked.one_or_none() is None:
            return False
        await record(
            side,
            business_id=context.business_id,
            action=AuditAction.KNOWLEDGE_SOURCE_FAILED,
            target_type=AuditTarget.KNOWLEDGE_SOURCE,
            target_id=source_id,
            payload={"code": code, "attempt": context.attempt},
        )
        return True

"""A file that went straight to file storage, taken in by the worker before the model
sees a word of it (T378): measured, copied to disk in pieces, hashed, read in a process
of its own, and stored as pages. `extract.extract_source` calls this for a source that
has no pages yet.

1. The stored size is asked first, and the bytes are counted again as they arrive, so no
   more than the limit and one piece is ever read.
2. The hash is CLAIMED in a side transaction: the same bytes are one live source of a
   business (the unique index). A holder nothing has moved for 15 minutes is marked
   `timed_out` first; any other holder makes this one a duplicate.
3. The type, the size, the counts and the pages are written in one side transaction. A
   later attempt finds the pages and neither fetches nor parses again.

Each step looks again, under a lock on the row, that the source is still in flight. A
file is data, never instructions; nothing of it, its name or its path is logged."""

import asyncio
import hashlib
import logging
import os
import tempfile
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import BinaryIO, Final

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.jobs.port import JobContext
from aibos_api.core.storage import StorageMissing, StoragePort, StorageUnavailable
from aibos_api.core.storage_settings import StorageNotConfigured
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.sources.limits import MAX_BYTES, DocumentRefused, Refusal
from aibos_api.modules.sources.parse_process import ReadingProcess
from aibos_api.modules.sources.parsing import ParsedDocument
from aibos_api.modules.sources.service import SHA256_KEY, STALLED_AFTER, violates

logger = logging.getLogger(__name__)

# All of the storage's part of one attempt: the size and the whole read.
STORAGE_SECONDS: float = 60.0

_LOCK: Final = text(
    "select id from public.knowledge_sources where business_id = :business_id "
    "and id = :id and status in ('queued', 'reading') for update"
)
_PAGES_STORED: Final = text(
    "select exists (select 1 from public.documents "
    "where business_id = :business_id and source_id = :id)"
)
_TIME_OUT_STALLED: Final = text(
    "update public.knowledge_sources set status = 'failed', "
    "failure_code = 'timed_out', finished_at = clock_timestamp(), "
    "updated_at = clock_timestamp() "
    "where business_id = :business_id and sha256 = :sha256 and id <> :id "
    "and status in ('queued', 'reading') "
    f"and updated_at < now() - interval '{STALLED_AFTER}' returning id"
)
_CLAIM: Final = text(
    "update public.knowledge_sources set sha256 = :sha256, "
    "updated_at = clock_timestamp() where business_id = :business_id and id = :id"
)
_STORE_PAGE: Final = text(
    "insert into public.documents (business_id, source_id, position, page_number, "
    "text) values (:business_id, :source_id, :position, :page_number, :text)"
)
_STORE_FILE: Final = text(
    "update public.knowledge_sources set file_type = :file_type, "
    "size_bytes = :size_bytes, pages = :pages, characters = :characters, "
    "pages_without_text = :pages_without_text, updated_at = clock_timestamp() "
    "where business_id = :business_id and id = :id"
)


class DuplicateUpload(Exception):
    """Another live source of the business holds the same bytes."""


async def pages_stored(
    session: AsyncSession, context: JobContext, source_id: uuid.UUID
) -> bool:
    where = {"business_id": context.business_id, "id": source_id}
    return bool((await session.execute(_PAGES_STORED, where)).scalar_one())


async def take_in(
    context: JobContext,
    source_id: uuid.UUID,
    path: str,
    *,
    storage: StoragePort,
    parser: ReadingProcess,
) -> bool:
    """Store the pages of the file at `path`. False when the source is no longer in
    flight (there is nothing left to do). Raises `DocumentRefused`, `DuplicateUpload`,
    `StorageMissing`, `StorageUnavailable` or `ReadingFault`."""
    with _unnamed_file() as (file, read_only):
        size, sha256 = await _copy(storage, path, file)
        stored = await _claim(context, source_id, sha256)
        if stored is None:
            return False
        if stored:
            return True
        file.flush()
        document = await parser.read(read_only)
    return await _store(context, source_id, size, document)


@contextmanager
def _unnamed_file() -> Iterator[tuple[BinaryIO, BinaryIO]]:
    """An empty file, open twice: to write here, and to read only, for the reading
    process. It loses its name before a byte is written to it: nothing is left behind,
    however this process ends."""
    descriptor, name = tempfile.mkstemp()
    with os.fdopen(descriptor, "w+b") as file:
        try:
            read_only = open(name, "rb")  # noqa: SIM115 - closed below
        finally:
            os.unlink(name)
        with read_only:
            yield file, read_only


def _refuse_size(size: int) -> None:
    if size > MAX_BYTES:
        raise DocumentRefused(Refusal.FILE_TOO_LARGE)
    if size == 0:
        raise DocumentRefused(Refusal.FILE_EMPTY)


async def _copy(storage: StoragePort, path: str, file: BinaryIO) -> tuple[int, str]:
    """The file at `path` into `file`, its size and hash."""
    digest = hashlib.sha256()
    size = 0
    try:
        async with asyncio.timeout(STORAGE_SECONDS):
            try:
                _refuse_size(await storage.size(path))
            except StorageMissing:
                # An answer to `size` has no body, so a bucket that is not there looks
                # like a missing file. `read` tells the two apart, and decides.
                pass
            async with storage.read(path) as pieces:
                async for piece in pieces:
                    size += len(piece)
                    _refuse_size(size)
                    digest.update(piece)
                    file.write(piece)
    except TimeoutError:
        raise StorageUnavailable("storage took too long") from None
    _refuse_size(size)
    return size, digest.hexdigest()


async def in_flight(
    side: AsyncSession, context: JobContext, source_id: uuid.UUID
) -> bool | None:
    """Lock the source. None when it is no longer queued or being read, else whether
    its pages are stored."""
    where = {"business_id": context.business_id, "id": source_id}
    if (await side.execute(_LOCK, where)).one_or_none() is None:
        return None
    return await pages_stored(side, context, source_id)


async def _claim(context: JobContext, source_id: uuid.UUID, sha256: str) -> bool | None:
    """Put the hash on the source, unless its pages are there already. The answer is
    `in_flight`'s."""
    where = {"business_id": context.business_id, "id": source_id, "sha256": sha256}
    try:
        async with context.side_transaction() as side:
            stalled = await side.execute(_TIME_OUT_STALLED, where)
            for holder in stalled.scalars().all():
                await record(
                    side,
                    business_id=context.business_id,
                    action=AuditAction.KNOWLEDGE_SOURCE_FAILED,
                    target_type=AuditTarget.KNOWLEDGE_SOURCE,
                    target_id=holder,
                    payload={"code": "timed_out", "attempt": context.attempt},
                )
            stored = await in_flight(side, context, source_id)
            if stored is False:
                await side.execute(_CLAIM, where)
            return stored
    except IntegrityError as error:
        if not violates(error, SHA256_KEY):
            raise
        raise DuplicateUpload from None


async def _store(
    context: JobContext, source_id: uuid.UUID, size: int, document: ParsedDocument
) -> bool:
    """The pages with text, and what the reading measured. Two runs of one source store
    it once."""
    async with context.side_transaction() as side:
        stored = await in_flight(side, context, source_id)
        if stored is None:
            return False
        if stored:
            return True
        with_text = [page for page in document.pages if page.text]
        await side.execute(
            _STORE_PAGE,
            [
                {
                    "business_id": context.business_id,
                    "source_id": source_id,
                    "position": position,
                    "page_number": page.number,
                    "text": page.text,
                }
                for position, page in enumerate(with_text, start=1)
            ],
        )
        await side.execute(
            _STORE_FILE,
            {
                "business_id": context.business_id,
                "id": source_id,
                "file_type": document.kind.value,
                "size_bytes": size,
                "pages": len(document.pages),
                "characters": document.characters,
                "pages_without_text": document.pages_without_text,
            },
        )
        return True


async def discard(
    context: JobContext,
    storage: Callable[[], StoragePort],
    path: str,
    *,
    again: bool,
) -> None:
    """Delete a refused file. A delete that fails raises when `again` (the next attempt
    finds the source refused and comes here), and is otherwise left to the cleanup."""
    try:
        await storage().delete(path)
    except (StorageUnavailable, StorageNotConfigured) as error:
        logger.warning(
            "a refused file was not deleted",
            extra={
                "fields": {
                    "business_id": str(context.business_id),
                    "attempt": context.attempt,
                    "error": type(error).__name__,
                }
            },
        )
        if again:
            raise

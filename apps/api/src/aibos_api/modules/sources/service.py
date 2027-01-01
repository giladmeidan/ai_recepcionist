"""The uploaded documents and the websites: list them, put a website in the queue again
(T206, T207), and the two moves of an upload that goes straight to storage (T378).

Every function takes the user's session (`UserSessionDep`) and never opens one, so
Row-Level Security decides what is visible. The SQL is bound parameters only. The caller
checks the role (`require_role`) before it writes. Logs carry ids, never a name or text.

An upload is a row written as `uploading` before a byte has moved (`register_upload`, no
hash and no page yet), and `finish_upload` moves it to `queued` once. One that is never
finished stays as it is; the list shows it `failed`, `upload_unfinished`, after 15
minutes. The same bytes are one LIVE source: `(business_id, sha256)` is unique among the
sources that have not failed (the worker's to settle, `intake.py`, since only it sees
the bytes).
"""

import uuid
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode
from aibos_api.modules.audit.service import AuditAction, AuditTarget, record
from aibos_api.modules.identity.businesses import Role
from aibos_api.modules.sources.limits import DAILY_UPLOAD_CAP
from aibos_api.modules.sources.schemas import SourceStatus, SourceView

# Who may upload and have a website read: the same two roles as the Brain's writers.
WRITERS = frozenset({Role.OWNER, Role.ADMINISTRATOR})
STALLED_AFTER = "15 minutes"
UNFINISHED_AFTER = "15 minutes"
UPLOAD_UNFINISHED = "upload_unfinished"
SHA256_KEY = "knowledge_sources_sha256_key"

_COLUMNS = (
    "id, kind, name, file_type, size_bytes, status, failure_code, pages, characters, "
    "pages_without_text, suggested_count, known_count, dropped_count, over_cap_count, "
    "rejected_before_count, created_at, updated_at, address, pages_not_read, "
    "suggested_kinds, finished_at, "
    f"(status in ('queued', 'reading') and updated_at < now() - interval "
    f"'{STALLED_AFTER}') as stalled, "
    f"(status = 'uploading' and updated_at < now() - interval "
    f"'{UNFINISHED_AFTER}') as unfinished"
)


def _view(row: Any) -> SourceView:
    values = dict(row)
    if values.pop("stalled"):
        values["status"] = SourceStatus.STALLED
    if values.pop("unfinished"):
        values["status"] = SourceStatus.FAILED
        values["failure_code"] = UPLOAD_UNFINISHED
    return SourceView(**values)


async def get_source(
    session: AsyncSession, business_id: uuid.UUID, source_id: uuid.UUID
) -> SourceView:
    row = (
        (
            await session.execute(
                text(
                    f"select {_COLUMNS} from public.knowledge_sources "
                    "where business_id = :business_id and id = :id"
                ),
                {"business_id": business_id, "id": source_id},
            )
        )
        .mappings()
        .one()
    )
    return _view(row)


async def list_sources(
    session: AsyncSession, business_id: uuid.UUID
) -> list[SourceView]:
    """Every source of the business, newest first."""
    result = await session.execute(
        text(
            f"select {_COLUMNS} from public.knowledge_sources "
            "where business_id = :business_id order by created_at desc, id"
        ),
        {"business_id": business_id},
    )
    return [_view(row) for row in result.mappings().all()]


def violates(error: IntegrityError, constraint: str) -> bool:
    orig = error.orig
    return (
        getattr(orig, "sqlstate", None) == "23505"
        and getattr(getattr(orig, "diag", None), "constraint_name", None) == constraint
    )


async def take_daily_cap_lock(session: AsyncSession, business_id: uuid.UUID) -> None:
    """Wait for the business's daily-cap lock and hold it until the transaction ends:
    the cap's count and the source it counts are then one step, so the cap is exact for
    documents and websites added at the same moment. Whoever adds a source takes it
    (after the website lock, where it takes that one too)."""
    await session.execute(
        text(
            "select pg_advisory_xact_lock(hashtext('sources.daily_cap'), hashtext(:b))"
        ),
        {"b": str(business_id)},
    )


async def register_upload(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    source_id: uuid.UUID,
    name: str,
    file_type: str,
    size_bytes: int,
) -> SourceView:
    """A file source as `uploading` and its `knowledge_source.added` event, in the
    caller's transaction. The type and size are what the browser said; the worker
    measures them again and adds the hash and the pages."""
    await session.execute(
        text(
            "insert into public.knowledge_sources (business_id, id, kind, name, "
            "file_type, size_bytes, status) values (:business_id, :id, 'file', :name, "
            ":file_type, :size_bytes, 'uploading')"
        ),
        {
            "business_id": business_id,
            "id": source_id,
            "name": name,
            "file_type": file_type,
            "size_bytes": size_bytes,
        },
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.KNOWLEDGE_SOURCE_ADDED,
        target_type=AuditTarget.KNOWLEDGE_SOURCE,
        target_id=source_id,
        payload={"file_type": file_type, "size_bytes": size_bytes},
    )
    return await get_source(session, business_id, source_id)


async def finish_upload(
    session: AsyncSession, business_id: uuid.UUID, source_id: uuid.UUID
) -> tuple[SourceView, bool] | None:
    """Move an `uploading` file to `queued`, however long ago it started, with a
    `knowledge_source.upload_finished` event of who did it (never `queued_again`, which
    the daily cap counts). Returns the source and whether this call moved it (the caller
    then queues its job, in the same transaction), or None when the business has no file
    of this id. Two calls at once: the second waits for the first's row and then finds
    it `queued`."""
    where = {"business_id": business_id, "id": source_id}
    moved = (
        await session.execute(
            text(
                "update public.knowledge_sources set status = 'queued', "
                "updated_at = clock_timestamp() where business_id = :business_id "
                "and id = :id and kind = 'file' and status = 'uploading' returning id"
            ),
            where,
        )
    ).one_or_none() is not None
    if moved:
        await record(
            session,
            business_id=business_id,
            action=AuditAction.KNOWLEDGE_SOURCE_UPLOAD_FINISHED,
            target_type=AuditTarget.KNOWLEDGE_SOURCE,
            target_id=source_id,
        )
    else:
        found = await session.execute(
            text(
                "select 1 from public.knowledge_sources "
                "where business_id = :business_id and id = :id and kind = 'file'"
            ),
            where,
        )
        if found.first() is None:
            return None
    return await get_source(session, business_id, source_id), moved


async def queue_again(
    session: AsyncSession, business_id: uuid.UUID, source_id: uuid.UUID
) -> tuple[SourceView, bool]:
    """Put a failed or stalled source back in the queue (status `queued`, no failure,
    counts at 0) with a `knowledge_source.queued_again` event. Returns the source and
    whether this call did it: any other source, or one somebody else just queued again,
    is left as it is."""
    row = (
        await session.execute(
            text(
                "update public.knowledge_sources set status = 'queued', "
                "failure_code = null, started_at = null, finished_at = null, "
                "suggested_count = 0, known_count = 0, dropped_count = 0, "
                "over_cap_count = 0, rejected_before_count = 0, "
                "suggested_kinds = '{}'::jsonb, updated_at = clock_timestamp() "
                "where business_id = :business_id and id = :id and (status = 'failed' "
                "or (status in ('queued', 'reading') and updated_at < now() - interval "
                f"'{STALLED_AFTER}')) returning id"
            ),
            {"business_id": business_id, "id": source_id},
        )
    ).one_or_none()
    if row is not None:
        await record(
            session,
            business_id=business_id,
            action=AuditAction.KNOWLEDGE_SOURCE_QUEUED_AGAIN,
            target_type=AuditTarget.KNOWLEDGE_SOURCE,
            target_id=source_id,
        )
    return await get_source(session, business_id, source_id), row is not None


async def take_website_lock(session: AsyncSession, business_id: uuid.UUID) -> None:
    """Wait for the business's website lock and hold it until the transaction ends: the
    check "one website in flight" and the insert that follows it are then one step, so
    two requests cannot both pass it. Same pattern as the Brain's write lock."""
    await session.execute(
        text("select pg_advisory_xact_lock(hashtext('sources.website'), hashtext(:b))"),
        {"b": str(business_id)},
    )


async def find_website(
    session: AsyncSession, business_id: uuid.UUID, address: str
) -> SourceView | None:
    """The newest reading of this exact address, whatever became of it."""
    row = (
        (
            await session.execute(
                text(
                    f"select {_COLUMNS} from public.knowledge_sources "
                    "where business_id = :business_id and kind = 'website' "
                    "and address = :address order by created_at desc, id limit 1"
                ),
                {"business_id": business_id, "address": address},
            )
        )
        .mappings()
        .one_or_none()
    )
    return None if row is None else _view(row)


async def website_in_flight(session: AsyncSession, business_id: uuid.UUID) -> bool:
    """A website of the business is queued or reading and not stalled (a stalled one
    never blocks)."""
    found = await session.execute(
        text(
            "select 1 from public.knowledge_sources where business_id = :business_id "
            "and kind = 'website' and status in ('queued', 'reading') "
            f"and updated_at >= now() - interval '{STALLED_AFTER}' limit 1"
        ),
        {"business_id": business_id},
    )
    return found.first() is not None


async def register_website(
    session: AsyncSession,
    business_id: uuid.UUID,
    *,
    source_id: uuid.UUID,
    host: str,
    address: str,
) -> SourceView:
    """A website source (`queued`) and its `knowledge_source.added` event, in the
    caller's transaction. Its pages come from the job."""
    await session.execute(
        text(
            "insert into public.knowledge_sources (business_id, id, kind, name, "
            "address) values (:business_id, :id, 'website', :name, :address)"
        ),
        {"business_id": business_id, "id": source_id, "name": host, "address": address},
    )
    await record(
        session,
        business_id=business_id,
        action=AuditAction.KNOWLEDGE_SOURCE_ADDED,
        target_type=AuditTarget.KNOWLEDGE_SOURCE,
        target_id=source_id,
        payload={"kind": "website"},
    )
    return await get_source(session, business_id, source_id)


async def business_time_zone(session: AsyncSession, business_id: uuid.UUID) -> str:
    """The business's IANA time zone."""
    zone: str = (
        await session.execute(
            text("select time_zone from public.businesses where id = :id"),
            {"id": business_id},
        )
    ).scalar_one()
    return zone


async def refuse_over_the_daily_cap(
    session: AsyncSession, business_id: uuid.UUID, now: datetime
) -> None:
    """429 `upload_limit` when the business already queued `DAILY_UPLOAD_CAP` readings
    on the current day of its own time zone: sources added and sources queued again
    (a failed website queued again is a reading like a new one: T207 S5). `now` is the
    app's injected clock."""
    zone = ZoneInfo(
        (
            await session.execute(
                text("select time_zone from public.businesses where id = :id"),
                {"id": business_id},
            )
        ).scalar_one()
    )
    local = now.astimezone(zone)
    start = datetime.combine(local.date(), time.min, tzinfo=zone)
    added = (
        await session.execute(
            text(
                "select (select count(*) from public.knowledge_sources "
                "where business_id = :business_id and created_at >= :start) + "
                "(select count(*) from public.audit_events "
                "where business_id = :business_id and created_at >= :start "
                "and action = :again)"
            ),
            {
                "business_id": business_id,
                "start": start,
                "again": AuditAction.KNOWLEDGE_SOURCE_QUEUED_AGAIN.value,
            },
        )
    ).scalar_one()
    if added >= DAILY_UPLOAD_CAP:
        raise AppError(
            ErrorCode.UPLOAD_LIMIT,
            429,
            f"At most {DAILY_UPLOAD_CAP} documents a day can be added.",
        )

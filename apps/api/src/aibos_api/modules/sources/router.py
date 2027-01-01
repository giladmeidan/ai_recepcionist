"""sources' HTTP edge (T206, T378). Only `app.py` imports this. Thin: the rules are in
`service`, `parsing` and `limits`.

AN UPLOAD STRAIGHT TO STORAGE (T378). No byte of the file passes this process. `POST
.../sources/uploads` checks the role, the name, the size and the daily cap, writes the
source as `uploading` and answers with a signed address for one `PUT` of that type and
size to `<business>/<source>`. The address is a secret while it lives: it is answered
once, with `Cache-Control: no-store`, and never logged. `POST
.../sources/uploads/{source_id}/finished` moves it to `queued` and queues its job, once,
however often it is sent. Whether the file arrived is the worker's to find out: the
API's key cannot read.

Refusals are the error envelope with the code of `limits.Refusal`; nothing is stored.
No file storage, or the queue being down, is 503 `unavailable`, nothing kept in the
database.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope
from aibos_api.core.jobs.port import JobQueuePort, JobQueueUnavailable
from aibos_api.core.jobs.user import enqueue_from_user_transaction
from aibos_api.core.openapi import BUSINESS_RESPONSES, ROLE_RESPONSES
from aibos_api.core.storage import StoragePort
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.identity.service import UserSessionDep
from aibos_api.modules.sources import service
from aibos_api.modules.sources.jobs import (
    EXTRACT,
    READ_WEBSITE,
    ExtractPayload,
    ReadWebsitePayload,
)
from aibos_api.modules.sources.limits import (
    CONTENT_TYPES,
    DocumentRefused,
    Refusal,
    refuse_before_upload,
)
from aibos_api.modules.sources.parsing import clean_file_name
from aibos_api.modules.sources.schemas import (
    SourceList,
    SourceStatus,
    SourceView,
    StartedUpload,
    UploadAddress,
    UploadedSource,
    UploadRequest,
    WebsiteRequest,
)
from aibos_api.modules.sources.website import AddressInvalid, normalize_address

_log = logging.getLogger("aibos_api.modules.sources")

router = APIRouter(prefix="/v1/businesses/{business_id}", tags=["sources"])

_STATUS = {
    Refusal.FILE_TOO_LARGE: 413,
    Refusal.FILE_TYPE_UNSUPPORTED: 415,
}

_READ: dict[int | str, dict[str, Any]] = BUSINESS_RESPONSES
_WEBSITE: dict[int | str, dict[str, Any]] = {
    **BUSINESS_RESPONSES,
    **ROLE_RESPONSES,
    200: {
        "model": UploadedSource,
        "description": (
            "The same address is queued or being read (`duplicate`, no new job), or "
            "had failed or stalled and is queued again."
        ),
    },
    400: {
        "model": ErrorEnvelope,
        "description": "address_invalid. Nothing was stored.",
    },
    409: {
        "model": ErrorEnvelope,
        "description": (
            "website_in_progress: another website of this business is queued or being "
            "read (one that is stalled does not count)."
        ),
    },
    429: {
        "model": ErrorEnvelope,
        "description": (
            "upload_limit (50 new sources a day, in the business's time zone; a "
            "source queued again counts like a new one)."
        ),
    },
    503: {
        "model": ErrorEnvelope,
        "description": (
            "unavailable (the job queue cannot take it; nothing was kept), "
            "auth_unavailable or database_unavailable."
        ),
    },
}
_START: dict[int | str, dict[str, Any]] = {
    **BUSINESS_RESPONSES,
    **ROLE_RESPONSES,
    413: {"model": ErrorEnvelope, "description": "file_too_large (over 10 MB)."},
    415: {"model": ErrorEnvelope, "description": "file_type_unsupported."},
    422: {"model": ErrorEnvelope, "description": "file_empty, or an invalid body."},
    429: {
        "model": ErrorEnvelope,
        "description": (
            "upload_limit (50 new sources a day, in the business's time zone; an "
            "upload that was refused, unfinished or a duplicate counts)."
        ),
    },
    503: {
        "model": ErrorEnvelope,
        "description": (
            "unavailable (there is no file storage; nothing was kept), "
            "auth_unavailable or database_unavailable."
        ),
    },
}
_FINISHED: dict[int | str, dict[str, Any]] = {
    **BUSINESS_RESPONSES,
    **ROLE_RESPONSES,
    503: {
        "model": ErrorEnvelope,
        "description": (
            "unavailable (the job queue cannot take it; the source is still "
            "`uploading` and this may be sent again), auth_unavailable or "
            "database_unavailable."
        ),
    },
}


async def _queue_reading(
    queue: JobQueuePort,
    session: AsyncSession,
    business_id: UUID,
    source_id: UUID,
) -> None:
    """The job that reads a document, in the transaction that queued the source."""
    try:
        await enqueue_from_user_transaction(
            queue,
            session,
            EXTRACT,
            business_id=business_id,
            payload=ExtractPayload(
                source_id=source_id,
                time_zone=await service.business_time_zone(session, business_id),
            ),
        )
    except JobQueueUnavailable:
        raise _unavailable() from None


def _unavailable() -> AppError:
    return AppError(
        ErrorCode.UNAVAILABLE, 503, "Storage or the job queue is unavailable."
    )


def _refused(error: DocumentRefused) -> AppError:
    return AppError(
        ErrorCode(error.code.value),
        _STATUS.get(error.code, 422),
        error.message,
    )


@router.post("/sources/uploads", status_code=201, responses=_START)
async def start_source_upload(
    business_id: UUID,
    body: UploadRequest,
    session: UserSessionDep,
    request: Request,
    response: Response,
) -> StartedUpload:
    """Start the upload of one document (PDF, DOCX, TXT or CSV, at most 10 MB) straight
    to file storage: 201 with an `uploading` source and the address to `PUT` the file
    to, valid 10 minutes. Send "finished" once the file is there. Owner and
    administrator only."""
    await require_role(session, business_id, service.WRITERS)
    name = clean_file_name(body.name)
    try:
        file_type = refuse_before_upload(name, body.size)
    except DocumentRefused as error:
        raise _refused(error) from None
    storage: StoragePort | None = getattr(request.app.state, "storage", None)
    if storage is None:
        reason = getattr(request.app.state, "storage_missing", None)
        _log.warning("file storage is not set up", extra={"fields": {"reason": reason}})
        raise _unavailable()
    clock: Callable[[], datetime] = request.app.state.clock
    await service.take_daily_cap_lock(session, business_id)
    await service.refuse_over_the_daily_cap(session, business_id, clock())
    source_id = uuid.uuid4()
    source = await service.register_upload(
        session,
        business_id,
        source_id=source_id,
        name=name,
        file_type=file_type,
        size_bytes=body.size,
    )
    signed = await storage.sign_upload(
        # The row's own `storage_path`: the server's ids, never a word of the caller's.
        path=f"{business_id}/{source_id}",
        content_type=CONTENT_TYPES[file_type],
        size=body.size,
    )
    response.headers["Cache-Control"] = "no-store"
    return StartedUpload(
        source=source,
        upload=UploadAddress(
            url=signed.url,
            headers=dict(signed.headers),
            expires_at=signed.expires_at,
        ),
    )


@router.post("/sources/uploads/{source_id}/finished", responses=_FINISHED)
async def finish_source_upload(
    business_id: UUID, source_id: UUID, session: UserSessionDep, request: Request
) -> SourceView:
    """Say the file of an upload is in storage: the source is `queued` and one job
    reads it. Sent again, or after the worker moved the source on, it answers the
    source as it is and queues nothing. Owner and administrator only."""
    await require_role(session, business_id, service.WRITERS)
    queue: JobQueuePort | None = getattr(request.app.state, "job_queue", None)
    if queue is None:
        raise _unavailable()
    finished = await service.finish_upload(session, business_id, source_id)
    if finished is None:
        raise AppError(ErrorCode.NOT_FOUND, 404, "There is no such upload.")
    source, moved = finished
    if not moved:
        return source
    await _queue_reading(queue, session, business_id, source_id)
    return await service.get_source(session, business_id, source_id)


@router.get("/sources", responses=_READ)
async def list_source_files(business_id: UUID, session: UserSessionDep) -> SourceList:
    """The uploaded documents of the business, newest first, with their status and what
    reading each found. Every member may read. A queued or reading one that nothing has
    moved for 15 minutes is `stalled`."""
    await require_role(session, business_id, frozenset(Role))
    return SourceList(sources=await service.list_sources(session, business_id))


@router.post("/sources/website", status_code=201, responses=_WEBSITE)
async def add_source_website(
    business_id: UUID,
    body: WebsiteRequest,
    session: UserSessionDep,
    request: Request,
    response: Response,
) -> UploadedSource:
    """Have the business's website read: 201 with a `queued` source and one job. The
    same address already queued or being read is 200 `duplicate` with no job; one that
    failed or stalled is queued again (200); one that is done is read anew (201, a new
    source: the site may have changed). One website of a business is read at a time
    (409 `website_in_progress`). The job reads the site and nothing else, in the worker.
    Owner and administrator only."""
    await require_role(session, business_id, service.WRITERS)
    try:
        address = normalize_address(body.address)
    except AddressInvalid:
        raise AppError(
            ErrorCode.ADDRESS_INVALID, 400, "The address is not a public website."
        ) from None
    queue: JobQueuePort | None = getattr(request.app.state, "job_queue", None)
    if queue is None:
        raise _unavailable()
    clock: Callable[[], datetime] = request.app.state.clock
    await service.take_website_lock(session, business_id)
    existing = await service.find_website(session, business_id, address.url)
    created = True
    if existing is not None and existing.status in (
        SourceStatus.QUEUED,
        SourceStatus.READING,
    ):
        # In flight (a stalled one reads as `stalled`, not `queued`): nothing to add.
        response.status_code = 200
        return UploadedSource(source=existing, duplicate=True)
    if await service.website_in_flight(session, business_id):
        raise AppError(
            ErrorCode.WEBSITE_IN_PROGRESS,
            409,
            "Another website of this business is being read.",
        )
    await service.take_daily_cap_lock(session, business_id)
    await service.refuse_over_the_daily_cap(session, business_id, clock())
    if existing is not None and existing.status is not SourceStatus.DONE:
        source, queued = await service.queue_again(session, business_id, existing.id)
        if not queued:  # somebody moved it since we looked: nothing of ours to run
            response.status_code = 200
            return UploadedSource(source=source, duplicate=True)
        created = False
    else:
        source = await service.register_website(
            session,
            business_id,
            source_id=uuid.uuid4(),
            host=address.host,
            address=address.url,
        )
    try:
        await enqueue_from_user_transaction(
            queue,
            session,
            READ_WEBSITE,
            business_id=business_id,
            payload=ReadWebsitePayload(
                source_id=source.id,
                time_zone=await service.business_time_zone(session, business_id),
            ),
        )
    except JobQueueUnavailable:
        raise _unavailable() from None
    source = await service.get_source(session, business_id, source.id)
    if not created:
        response.status_code = 200
    return UploadedSource(source=source, duplicate=not created)

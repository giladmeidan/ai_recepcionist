"""sources' HTTP edge (T206). Only `app.py` imports this. Thin: the rules are in
`service`,
`parsing` and `limits`.

THE UPLOAD (`POST .../sources/files`) takes the file as the request's body, raw, with
its
name in the `name` query (a multipart form needs a library this API does not have; the
web
app's route handler turns the browser's form into this). Its long work (reading the
body,
parsing up to 20 s, the Storage call) must not sit inside the user transaction, which
ends
at a 4 s deadline. So it is a dependency, `read_upload`, that runs BEFORE
`UserSessionDep`
opens: the role is checked first in a short scope of its own (a stranger gets 404 and a
viewer 403 before a byte is read), then the body is read (at most 10 MB, no further),
the
same bytes are looked for (no parse and no Storage call for a file already there), the
file
is parsed, and the original goes to Storage with the CALLER'S OWN token. Only then does
the
route open its transaction and write the source, its pages and the audit event, and
queue
the job, all or nothing. A Storage object whose transaction then fails stays orphaned
(KA-9, BEFORE_PILOT); an object is never written for a file that was refused.

Refusals are the error envelope with the code of `limits.Refusal`; nothing is stored.
Storage
or the queue being down is 503 `unavailable`, nothing kept in the database.
"""

import hashlib
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from aibos_api.core.db import is_database_unavailable
from aibos_api.core.errors import AppError, ErrorCode, ErrorEnvelope
from aibos_api.core.jobs.port import JobQueuePort, JobQueueUnavailable
from aibos_api.core.jobs.user import enqueue_from_user_transaction
from aibos_api.core.openapi import BUSINESS_RESPONSES, ROLE_RESPONSES
from aibos_api.core.storage import (
    RelayStoragePort,
    StorageRefused,
    StorageUnavailable,
    token_expired,
)
from aibos_api.modules.identity.businesses import Role, require_role
from aibos_api.modules.identity.service import (
    UserScope,
    UserScopeDep,
    UserSessionDep,
    UserTokenDep,
)
from aibos_api.modules.sources import service
from aibos_api.modules.sources.gate import UploadGate
from aibos_api.modules.sources.jobs import (
    EXTRACT,
    READ_WEBSITE,
    ExtractPayload,
    ReadWebsitePayload,
)
from aibos_api.modules.sources.limits import (
    CONTENT_TYPES,
    MAX_BYTES,
    DocumentRefused,
    Refusal,
)
from aibos_api.modules.sources.parsing import (
    ParsedDocument,
    ParserBusy,
    clean_file_name,
    read_document,
)
from aibos_api.modules.sources.schemas import (
    SourceList,
    SourceStatus,
    SourceView,
    UploadedSource,
    WebsiteRequest,
)
from aibos_api.modules.sources.website import AddressInvalid, normalize_address

_log = logging.getLogger("aibos_api.modules.sources")

router = APIRouter(prefix="/v1/businesses/{business_id}", tags=["sources"])

BUCKET = "documents"
_STATUS = {
    Refusal.FILE_TOO_LARGE: 413,
    Refusal.FILE_IS_IMAGE: 415,
    Refusal.FILE_TYPE_UNSUPPORTED: 415,
}
_FORMS = ("multipart/", "application/x-www-form-urlencoded")

_READ: dict[int | str, dict[str, Any]] = BUSINESS_RESPONSES
_UPLOAD: dict[int | str, dict[str, Any]] = {
    **BUSINESS_RESPONSES,
    **ROLE_RESPONSES,
    200: {
        "model": UploadedSource,
        "description": (
            "The same bytes were uploaded before (`duplicate`): the existing source, "
            "queued again only if it had failed or stalled."
        ),
    },
    413: {"model": ErrorEnvelope, "description": "file_too_large (over 10 MB)."},
    429: {
        "model": ErrorEnvelope,
        "description": (
            "upload_in_progress (another upload of this business is being read; "
            "`Retry-After`) or upload_limit (50 new documents a day, in the "
            "business's time zone; the same bytes of a failed or stalled source count "
            "like a new one when they queue it again)."
        ),
    },
    415: {
        "model": ErrorEnvelope,
        "description": (
            "file_is_image or file_type_unsupported, or a form was sent instead of "
            "the file itself."
        ),
    },
    422: {
        "model": ErrorEnvelope,
        "description": (
            "file_empty, file_too_long, file_no_text, file_encrypted, file_unreadable, "
            "or an invalid query. Nothing was stored."
        ),
    },
    503: {
        "model": ErrorEnvelope,
        "description": (
            "unavailable (Storage or the job queue cannot take it; nothing was kept), "
            "auth_unavailable or database_unavailable."
        ),
    },
}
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
_OCTET_BODY = {
    "requestBody": {
        "required": True,
        "description": "The file itself (at most 10 MB), not a form.",
        "content": {
            "application/octet-stream": {
                "schema": {"type": "string", "format": "binary"}
            }
        },
    }
}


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


@asynccontextmanager
async def _short(scope: UserScope) -> AsyncIterator[AsyncSession]:
    """A short transaction of its own, with a database that cannot be used answered as
    the user routes do (503 `database_unavailable`)."""
    try:
        async with scope() as session:
            yield session
    except AppError:
        raise
    except Exception as error:
        if is_database_unavailable(error):
            _log.warning(
                "database unavailable",
                extra={"fields": {"error": type(error).__name__}},
            )
            raise AppError(
                ErrorCode.DATABASE_UNAVAILABLE, 503, "The database is unavailable."
            ) from None
        raise


async def _body(request: Request) -> bytes:
    """The request body, at most `MAX_BYTES`: a longer one is refused as soon as it is
    known (the declared length) or seen (the bytes), and nothing more is read."""
    too_large = DocumentRefused(Refusal.FILE_TOO_LARGE)
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BYTES:
        raise _refused(too_large)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BYTES:
            raise _refused(too_large)
        chunks.append(chunk)
    return b"".join(chunks)


@dataclass(frozen=True)
class ReadUpload:
    """What the long phase found: an existing source (nothing was parsed or stored), or
    the parsed document whose original is in Storage at `source_id`."""

    source_id: uuid.UUID
    name: str
    size_bytes: int
    sha256: str
    document: ParsedDocument | None
    existing: SourceView | None


async def read_upload(
    business_id: UUID,
    request: Request,
    scope: UserScopeDep,
    token: UserTokenDep,
    name: Annotated[str, Query(max_length=1000)] = "",
) -> AsyncIterator[ReadUpload]:
    """The upload's long phase (see the module docstring), held until the route is done
    (a dependency with `yield`, scope `function`): its business's one slot is given back
    after the transaction ended. Raises the refusals."""
    async with _short(scope) as claim:
        await require_role(claim, business_id, service.WRITERS)
    storage: RelayStoragePort | None = getattr(request.app.state, "storage", None)
    queue: JobQueuePort | None = getattr(request.app.state, "job_queue", None)
    if storage is None or queue is None:
        raise _unavailable()
    gate: UploadGate = request.app.state.upload_gate
    gate.enter(business_id)
    try:
        yield await _read(business_id, request, scope, token.value, name, storage)
    finally:
        gate.leave(business_id)


async def _read(
    business_id: UUID,
    request: Request,
    scope: UserScope,
    user_token: str,
    name: str,
    storage: RelayStoragePort,
) -> ReadUpload:
    clock: Callable[[], datetime] = request.app.state.clock
    content_type = request.headers.get("content-type", "").lower()
    if content_type.startswith(_FORMS):
        raise AppError(
            ErrorCode.FILE_TYPE_UNSUPPORTED,
            415,
            "Send the file itself as the body, not a form.",
        )
    data = await _body(request)
    sha256 = hashlib.sha256(data).hexdigest()
    async with _short(scope) as lookup:
        existing = await service.find_by_hash(lookup, business_id, sha256)
        if existing is None:  # the same bytes again add nothing, so they cost no quota
            await service.refuse_over_the_daily_cap(lookup, business_id, clock())
    source_id = uuid.uuid4()
    clean = clean_file_name(name)
    if existing is not None:
        return ReadUpload(source_id, clean, len(data), sha256, None, existing)
    try:
        document = await read_document(data)
    except DocumentRefused as error:
        raise _refused(error) from None
    except ParserBusy:
        raise _unavailable() from None
    try:
        await storage.put(
            bucket=BUCKET,
            path=f"{business_id}/{source_id}",
            content=data,
            content_type=CONTENT_TYPES[document.kind.value],
            user_token=user_token,
        )
    except StorageUnavailable:
        raise _unavailable() from None
    except StorageRefused:
        if token_expired(user_token, clock()):
            # The token was good when the request came and ran out during the parse:
            # sign in again, not a fault.
            raise AppError(
                ErrorCode.UNAUTHENTICATED,
                401,
                "Authentication is required.",
                headers={"WWW-Authenticate": "Bearer"},
            ) from None
        # The role was checked above, so Storage's policy disagreeing is a race (the
        # role was lost since) or a gap between the two policies: the caller may not
        # upload this, and a retry cannot fix it, so it is 403 (T051), never a 500 or
        # a 503 "try again". Nothing was stored (the put failed), the slot is given
        # back by the dependency, and the log says where.
        _log.error("storage refused an upload the role check allowed")
        raise AppError(
            ErrorCode.FORBIDDEN, 403, "Your role does not allow this action."
        ) from None
    return ReadUpload(source_id, clean, len(data), sha256, document, None)


@router.post(
    "/sources/files",
    status_code=201,
    responses=_UPLOAD,
    openapi_extra=_OCTET_BODY,
)
async def upload_source_file(
    business_id: UUID,
    upload: Annotated[ReadUpload, Depends(read_upload, scope="function")],
    session: UserSessionDep,
    request: Request,
    response: Response,
) -> UploadedSource:
    """Upload one business document (PDF, DOCX, TXT or CSV with a text layer) as the
    request body, its name in `name`. 201 with a `queued` source and one job; 200 when
    the same bytes were uploaded before. Owner and administrator only."""
    # The early check is as old as the parse and the Storage call: ask again, first, in
    # the transaction that writes (review R1, S4).
    await require_role(session, business_id, service.WRITERS)
    queue: JobQueuePort = request.app.state.job_queue
    if upload.existing is not None:
        source, queued = await service.queue_again(
            session, business_id, upload.existing.id
        )
        if queued:
            # Queueing a failed or stalled source again is a reading like a new one (it
            # counts in the daily cap, as on the website route). The cap is asked in
            # this transaction after the update that decides whether this request
            # queued it, so a source that failed since the upload was read is counted
            # too (T051 S2); the refusal rolls the update and its event back, and the
            # event of this very request is not counted against it. A duplicate that is
            # queued or done adds nothing and stays 200 at the cap.
            clock: Callable[[], datetime] = request.app.state.clock
            await service.refuse_over_the_daily_cap(
                session, business_id, clock(), own=1
            )
        created = False
    else:
        assert upload.document is not None
        source, created = await service.register_file(
            session,
            business_id,
            source_id=upload.source_id,
            name=upload.name,
            file_type=upload.document.kind.value,
            size_bytes=upload.size_bytes,
            sha256=upload.sha256,
            document=upload.document,
        )
        queued = created
    if queued:
        try:
            await enqueue_from_user_transaction(
                queue,
                session,
                EXTRACT,
                business_id=business_id,
                payload=ExtractPayload(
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

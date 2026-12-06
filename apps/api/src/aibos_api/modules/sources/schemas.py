"""What the sources routes say."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class SourceStatus(StrEnum):
    QUEUED = "queued"
    READING = "reading"
    DONE = "done"
    FAILED = "failed"
    # Queued or reading, and nothing has moved it for 15 minutes (computed, never
    # stored).
    STALLED = "stalled"


class SourceView(BaseModel):
    """One uploaded document, with what reading it found. `failure_code` is set when
    `status` is `failed`. The counts are 0 until it is `done`."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    kind: str
    name: str
    file_type: str | None
    size_bytes: int | None
    status: SourceStatus
    failure_code: str | None
    pages: int
    characters: int
    pages_without_text: int
    suggested_count: int
    known_count: int
    dropped_count: int
    over_cap_count: int
    rejected_before_count: int
    created_at: datetime
    updated_at: datetime


class UploadedSource(BaseModel):
    """The answer to an upload. `duplicate` is true when the same bytes were uploaded
    before: the existing source is returned, and a queued job only if it had failed or
    stalled."""

    source: SourceView
    duplicate: bool


class SourceList(BaseModel):
    sources: list[SourceView]

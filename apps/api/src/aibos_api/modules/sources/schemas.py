"""What the sources routes say."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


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
    # T207. `address` is a website's, null for a file (its `name` is the host);
    # `pages_not_read` counts pages of the site left unread (limits, errors, robots);
    # `suggested_kinds` maps a Brain kind to the suggestions a done reading added
    # (empty until then); `finished_at` is when it ended, done or failed.
    address: str | None
    pages_not_read: int
    suggested_kinds: dict[str, int]
    finished_at: datetime | None


class UploadedSource(BaseModel):
    """The answer to an upload. `duplicate` is true when the same bytes were uploaded
    before: the existing source is returned, and a queued job only if it had failed or
    stalled."""

    source: SourceView
    duplicate: bool


class SourceList(BaseModel):
    sources: list[SourceView]


class WebsiteRequest(BaseModel):
    """The address the owner typed. What it may be is `website.normalize_address`'s
    rule (400 `address_invalid`); only an absurd length is stopped here."""

    model_config = ConfigDict(extra="forbid")

    address: str = Field(max_length=10_000)

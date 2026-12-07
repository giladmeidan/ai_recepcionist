"""The job that reads an uploaded document (T206, ADR-026). The definition lives here so
the API can queue it; the worker binds the handler (`aibos_workers`), which comes with
the
extraction. The payload is an identifier only: the queue's library logs a job's
arguments,
and the text is read from `documents` by the job itself."""

from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, field_validator

from aibos_api.core.jobs.port import JobDefinition


class ExtractPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: UUID
    # The business's IANA time zone, so the job knows the day of the upload as the
    # business lives it (the job role reads no `businesses` row). A job queued before
    # this field read the day in UTC.
    time_zone: str = "UTC"

    @field_validator("time_zone")
    @classmethod
    def _known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            raise ValueError("not an IANA time zone") from None
        return value


# Two attempts (the brief, decision 2); the time of one attempt is the worker's.
EXTRACT = JobDefinition(
    name="sources.extract",
    payload_model=ExtractPayload,
    max_attempts=2,
    retry_wait_seconds=10,
)


class ReadWebsitePayload(ExtractPayload):
    """The same two fields as a document's: the source's id (never its address, which
    the job reads from the source row) and the business's time zone."""


# Two attempts too (T207 brief). The reading itself is bounded at 60 s and the model's
# part at `extract.ATTEMPT_SECONDS`, so one attempt is well inside the stalled limits.
READ_WEBSITE = JobDefinition(
    name="sources.read_website",
    payload_model=ReadWebsitePayload,
    max_attempts=2,
    retry_wait_seconds=10,
)


# The source jobs a process that only ENQUEUES them must know (a queue refuses a job it
# does not know): the API's own queue and the e2e API use this one list, and a test ties
# it to what the worker handles (T207 review Q9).
SOURCE_JOBS = (EXTRACT, READ_WEBSITE)

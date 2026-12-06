"""The job that reads an uploaded document (T206, ADR-026). The definition lives here so
the API can queue it; the worker binds the handler (`aibos_workers`), which comes with
the
extraction. The payload is an identifier only: the queue's library logs a job's
arguments,
and the text is read from `documents` by the job itself."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from aibos_api.core.jobs.port import JobDefinition


class ExtractPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: UUID


# Two attempts (the brief, decision 2); the time of one attempt is the worker's.
EXTRACT = JobDefinition(
    name="sources.extract",
    payload_model=ExtractPayload,
    max_attempts=2,
    retry_wait_seconds=10,
)

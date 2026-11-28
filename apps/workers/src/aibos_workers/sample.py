"""The sample job, `sample.ping`: proves a job runs end to end.

T019's `make worker` runs it. It touches no table, so running it twice does no harm
(delivery is at-least-once). It logs identifiers only, never the note.
"""

import logging

from aibos_api.core.jobs.port import JobContext, JobDefinition
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class PingPayload(BaseModel):
    note: str = Field(max_length=100)


PING = JobDefinition(name="sample.ping", payload_model=PingPayload)


async def handle_ping(context: JobContext, payload: PingPayload) -> None:
    logger.info(
        "sample job ran",
        extra={
            "fields": {
                "business_id": str(context.business_id),
                "job_id": context.job_id,
                "attempt": context.attempt,
            }
        },
    )

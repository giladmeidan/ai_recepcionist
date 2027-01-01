"""The sample job, `sample.ping`: proves a job runs end to end.

`make worker` runs it (T034). It touches no table, so running it twice does no harm
(delivery is at-least-once). Procrastinate logs a job's call arguments at INFO, the
note included, so the note is a short label (letters, digits, `_`, `.`, `-`), never
free text. Our own handler logs identifiers only. A real job's payload holds
identifiers the same way (ADR-016).
"""

import logging

from aibos_api.core.jobs.port import JobContext, JobDefinition
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class PingPayload(BaseModel):
    note: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,100}$")


PING = JobDefinition(name="sample.ping", payload_model=PingPayload, priority=10)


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

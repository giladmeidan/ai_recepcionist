"""The job that saves a card after the owner comes back from the provider's page (T460,
ADR-041 note). The definition lives here so the API can queue it; the worker binds the
handler (`aibos_workers.billing`). The payload is identifiers and a time, never a
token: the queue's library logs a job's arguments."""

from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from aibos_api.core.jobs.port import JobDefinition

__all__ = ["CARD_JOBS", "REFERENCE_MAX", "SAVE_CARD", "SaveCardPayload"]

REFERENCE_MAX = 200


class SaveCardPayload(BaseModel):
    """`attempt_id` is the id the card will be saved under, `reference` is what the
    provider knows the setup by and `started_at` when the owner agreed (the database's
    clock), from the sealed attempt."""

    model_config = ConfigDict(extra="forbid")

    attempt_id: UUID
    reference: str = Field(min_length=1, max_length=REFERENCE_MAX)
    started_at: AwareDatetime


# A person is waiting on the screen: first in the background lane, short waits, and the
# third failure ends the attempt as failed (`card_setup.complete_setup`).
SAVE_CARD = JobDefinition(
    name="billing.save_card",
    payload_model=SaveCardPayload,
    max_attempts=3,
    retry_wait_seconds=5,
    priority=30,
)

# What a process that only ENQUEUES must know (a queue refuses a job it does not know).
CARD_JOBS = (SAVE_CARD,)

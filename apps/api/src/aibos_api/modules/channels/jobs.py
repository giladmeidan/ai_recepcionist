"""The job a stored WhatsApp message wakes (T315, ADR-032 decision 6):
`channels.whatsapp_turn`.

The definition lives here so the webhook, which runs in the API process, can queue it;
the worker binds the handler (step 4). THE PAYLOAD IS TWO IDENTIFIERS and no text: the
queue's library logs a job's arguments, and what the customer wrote is read from
`channel_messages` by the job itself.

The job is keyed by CONTACT, not by conversation: a conversation does not exist yet when
the webhook stores a first message (the worker's turn decides whether a chat is idle,
full or new, and which snapshot it pins). One job is queued per contact per webhook
transaction that stored something to answer, so several jobs for one contact can exist;
the handler takes the conversation's lock, answers every unanswered message once and the
rest find nothing to do (at-least-once delivery, idempotent handler, ADR-016)."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from aibos_api.core.jobs.port import JobDefinition

__all__ = ["CHANNEL_JOBS", "WHATSAPP_TURN", "WhatsappTurnPayload"]


class WhatsappTurnPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contact_id: UUID
    connection_id: UUID


# Three attempts, a short wait: the turn itself waits out the quiet gap, so a retry here
# is for a crash or a database blip, not for pacing (step 4 may tune it).
WHATSAPP_TURN = JobDefinition(
    name="channels.whatsapp_turn",
    payload_model=WhatsappTurnPayload,
    max_attempts=3,
    retry_wait_seconds=5,
)

# What a process that only ENQUEUES channel jobs must know (a queue refuses a job it
# does not know): the API's queue adds this to the source jobs.
CHANNEL_JOBS = (WHATSAPP_TURN,)

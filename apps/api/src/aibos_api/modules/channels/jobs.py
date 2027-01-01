"""The job a stored WhatsApp message wakes (T315, ADR-032 decision 6):
`channels.whatsapp_turn`.

The definition lives here so the webhook, which runs in the API process, can queue it;
the worker binds the handler (step 4). THE PAYLOAD IS TWO IDENTIFIERS and no text: the
queue's library logs a job's arguments, and what the customer wrote is read from
`channel_messages` by the job itself.

The job is keyed by CONTACT, not by conversation: a conversation does not exist yet when
the webhook stores a first message (the worker's turn decides whether a chat is idle,
full or new, and which snapshot it pins). AT MOST ONE JOB WAITS PER CONTACT: the webhook
queues it with a queueing lock and the quiet gap as its delay, and a message that finds
one waiting joins it (`enqueue_once`); the job schedules itself again, with the same
lock, when the customer is still writing or the chat's turn still runs, instead of
sleeping on the one worker. The handler reads what is unanswered when it runs, takes the
contact's lock and answers every message once, so a retry or a second job finds nothing
to do (at-least-once delivery, idempotent handler, ADR-016)."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from aibos_api.core.jobs.port import JobDefinition, Lane

__all__ = [
    "CHANNEL_JOBS",
    "RECOVER_AFTER_SECONDS",
    "WHATSAPP_TURN",
    "WhatsappTurnPayload",
    "turn_lock_name",
]


class WhatsappTurnPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contact_id: UUID
    connection_id: UUID


def turn_lock_name(contact_id: UUID) -> str:
    """The queueing lock of a contact's turn job: one WAITING job per contact."""
    return f"whatsapp_turn:{contact_id}"


# A stored reply that was never sent is recovered by the next job for the contact when
# its turn ended this long ago (`turn.recover`): younger, a send may still be in flight.
RECOVER_AFTER_SECONDS = 20.0

# Three attempts. Waiting is not a retry (the job schedules itself again), so a retry is
# for a crash or a database blip, and it waits LONGER than `RECOVER_AFTER_SECONDS`: a
# crash between a turn's ending and its send is then repaired by the retry itself, which
# sends the stored reply once.
#
# A customer waits for it, so it has the lane of its own (T379, ADR-047); a business's
# turns are spread over its places by the customer, so one customer's never overlap.
WHATSAPP_TURN = JobDefinition(
    name="channels.whatsapp_turn",
    payload_model=WhatsappTurnPayload,
    max_attempts=3,
    retry_wait_seconds=int(RECOVER_AFTER_SECONDS) + 5,
    lane=Lane.CUSTOMERS,
    priority=40,
    spread_by="contact_id",
)

# What a process that only ENQUEUES channel jobs must know (a queue refuses a job it
# does not know): the API's queue adds this to the source jobs.
CHANNEL_JOBS = (WHATSAPP_TURN,)

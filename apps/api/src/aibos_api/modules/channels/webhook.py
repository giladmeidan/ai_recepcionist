"""What the webhook does with a body once it is trusted (T315 step 3, ADR-032).

`handle_body` takes the DECODED body of a POST whose signature the route already
checked, and for each business number in it, in order:

1. looks the number up (`WebhookDoor.connection_for`). A number with no ACTIVE
   connection is skipped: nothing is stored for it and the answer is still 200 (a
   refusal would be retried for a week);
2. opens ONE transaction as the job principal of that business and, in it, stores each
   message once, moves each status forward, and queues one `channels.whatsapp_turn` per
   contact that now has something to answer. The stored rows and the queued jobs commit
   together, or neither does.

One transaction per number, not per body: a body can name several businesses, and a
business's transaction must never hold another's write (ADR-032 decision 2). If a later
number fails after an earlier one committed, the error reaches Meta as a 5xx and Meta
sends the whole body again; storing once makes the repeat a no-op for what already went
in. A failure is never swallowed here.

Nothing is logged with a message's text, a user id, a phone number or a message id; the
caller logs the counts of `Outcome` only."""

import uuid
from dataclasses import dataclass

from aibos_api.core.jobs.port import JobQueuePort
from aibos_api.modules.channels.connections import SIMULATED_PROVIDER
from aibos_api.modules.channels.door import WebhookDoor
from aibos_api.modules.channels.jobs import WHATSAPP_TURN, WhatsappTurnPayload
from aibos_api.modules.channels.store import apply_status, store_message
from aibos_api.modules.channels.updates import (
    HANDLED_FIXED_REPLY,
    HANDLED_TURN,
    NumberBatch,
    parse_body,
)

__all__ = ["PROVIDER", "Outcome", "handle_body"]

# The provider name of a Cloud API connection (`channel_connections.provider`). The
# simulator posts the same body to the same route, so its connection has this provider
# too (ADR-021 decision 12): there is no second webhook for it.
PROVIDER = SIMULATED_PROVIDER


@dataclass
class Outcome:
    """Counts, nothing else: what the route may log."""

    numbers: int = 0
    unknown_numbers: int = 0
    stored: int = 0
    duplicates: int = 0
    statuses_moved: int = 0
    turns_queued: int = 0

    def add(self, other: "Outcome") -> None:
        self.numbers += other.numbers
        self.unknown_numbers += other.unknown_numbers
        self.stored += other.stored
        self.duplicates += other.duplicates
        self.statuses_moved += other.statuses_moved
        self.turns_queued += other.turns_queued


async def handle_body(
    door: WebhookDoor,
    queue: JobQueuePort,
    body: object,
    *,
    provider: str = PROVIDER,
) -> Outcome:
    total = Outcome()
    for batch in parse_body(body):
        total.add(await _handle_number(door, queue, batch, provider))
    return total


async def _handle_number(
    door: WebhookDoor, queue: JobQueuePort, batch: NumberBatch, provider: str
) -> Outcome:
    outcome = Outcome(numbers=1)
    ref = await door.connection_for(provider, batch.phone_number_id)
    if ref is None:
        outcome.unknown_numbers = 1
        return outcome
    async with door.business_session(ref.business_id) as session:
        # A contact is woken once per body, however many messages it sent.
        to_wake: dict[uuid.UUID, None] = {}
        for message in batch.messages:
            stored = await store_message(
                session, ref.business_id, ref.connection_id, message
            )
            if stored is None:
                outcome.duplicates += 1
                continue
            outcome.stored += 1
            if stored.handled_as in (HANDLED_TURN, HANDLED_FIXED_REPLY):
                to_wake[stored.contact_id] = None
        for status in batch.statuses:
            if await apply_status(session, ref.business_id, status):
                outcome.statuses_moved += 1
        for contact_id in to_wake:
            await queue.enqueue(
                session,
                WHATSAPP_TURN,
                business_id=ref.business_id,
                payload=WhatsappTurnPayload(
                    contact_id=contact_id, connection_id=ref.connection_id
                ),
            )
            outcome.turns_queued += 1
    return outcome

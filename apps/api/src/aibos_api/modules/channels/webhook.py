"""What the webhook does with a body once it is trusted (T315 step 3, ADR-032).

`handle_body` takes the DECODED body of a POST whose signature the route already
checked, and for each business number in it, in order:

1. looks the number up (`WebhookDoor.connection_for`). A number with no ACTIVE
   connection is skipped: nothing is stored for it and the answer is still 200 (a
   refusal would be retried for a week);
2. opens ONE transaction as the job principal of that business and, in it, stores each
   message once, moves each status forward, and wakes each contact that now has
   something to answer: ONE `channels.whatsapp_turn` per contact, delayed by the quiet
   gap, and at most one WAITING per contact (a queueing lock, so a customer who writes
   every two seconds never piles up jobs: the waiting one reads everything when it
   runs). The stored rows and the queued jobs commit together, or neither does.

   A BLOCKED CONTACT (T321, ADR-043) is stored like any other but woken never: under the
   same lock the webhook asks whether she has an open block, and if she has it queues no
   job (`Outcome.held` counts the messages). The worker's claim asks again, for a job
   queued before the block.

   THE WAKE-UP RACE. A message that finds a waiting job relies on it to read the
   message. The job reads under the CONTACT's advisory lock (`turn._claim`); this
   transaction takes the same lock, in the contact's id order so two bodies cannot
   deadlock, before it asks for the job and keeps it until it commits. So a job that
   started before the lock is already running (it no longer holds the queueing lock, and
   this transaction queues a new one), and a job that starts after waits for the commit
   and reads the message.

One transaction per number, not per body: a body can name several businesses, and a
business's transaction must never hold another's write (ADR-032 decision 2). If a later
number fails after an earlier one committed, the error reaches Meta as a 5xx and Meta
sends the whole body again; storing once makes the repeat a no-op for what already went
in. A failure is never swallowed here.

Nothing is logged with a message's text, a user id, a phone number or a message id; the
caller logs the counts of `Outcome` only."""

import uuid
from dataclasses import dataclass

from sqlalchemy import text

from aibos_api.core.jobs.port import JobQueuePort
from aibos_api.modules.channels.blocks import is_blocked
from aibos_api.modules.channels.connections import SIMULATED_PROVIDER
from aibos_api.modules.channels.door import WebhookDoor
from aibos_api.modules.channels.jobs import (
    WHATSAPP_TURN,
    WhatsappTurnPayload,
    turn_lock_name,
)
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
    turns_joined: int = 0  # woke a job that was already waiting
    held: int = 0  # stored for a blocked contact and woke no job (T321)

    def add(self, other: "Outcome") -> None:
        self.numbers += other.numbers
        self.unknown_numbers += other.unknown_numbers
        self.stored += other.stored
        self.duplicates += other.duplicates
        self.statuses_moved += other.statuses_moved
        self.turns_queued += other.turns_queued
        self.turns_joined += other.turns_joined
        self.held += other.held


async def handle_body(
    door: WebhookDoor,
    queue: JobQueuePort,
    body: object,
    *,
    provider: str = PROVIDER,
    wake_delay_seconds: float = 3.0,
) -> Outcome:
    total = Outcome()
    for batch in parse_body(body):
        total.add(
            await _handle_number(door, queue, batch, provider, wake_delay_seconds)
        )
    return total


async def _handle_number(
    door: WebhookDoor,
    queue: JobQueuePort,
    batch: NumberBatch,
    provider: str,
    wake_delay_seconds: float,
) -> Outcome:
    outcome = Outcome(numbers=1)
    ref = await door.connection_for(provider, batch.phone_number_id)
    if ref is None:
        outcome.unknown_numbers = 1
        return outcome
    async with door.business_session(ref.business_id) as session:
        # A contact is woken once per body, however many messages it sent.
        to_wake: dict[uuid.UUID, int] = {}  # the contact, and how many it sent
        for message in batch.messages:
            stored = await store_message(
                session, ref.business_id, ref.connection_id, message
            )
            if stored is None:
                outcome.duplicates += 1
                continue
            outcome.stored += 1
            if stored.handled_as in (HANDLED_TURN, HANDLED_FIXED_REPLY):
                to_wake[stored.contact_id] = to_wake.get(stored.contact_id, 0) + 1
        for status in batch.statuses:
            if await apply_status(session, ref.business_id, status):
                outcome.statuses_moved += 1
        for contact_id in sorted(to_wake, key=str):
            await session.execute(
                text(
                    "select pg_advisory_xact_lock(hashtext('channels.contact'), "
                    "hashtext(:c))"
                ),
                {"c": str(contact_id)},
            )
            if await is_blocked(session, ref.business_id, contact_id):
                # T321: stored, readable, never woken: no job, so no model, no tool and
                # no reply. The block's own write takes the lock above, so a message is
                # answered before a block or held after it, never both.
                outcome.held += to_wake[contact_id]
                continue
            queued = await queue.enqueue_once(
                session,
                WHATSAPP_TURN,
                business_id=ref.business_id,
                payload=WhatsappTurnPayload(
                    contact_id=contact_id, connection_id=ref.connection_id
                ),
                queueing_lock=turn_lock_name(contact_id),
                delay_seconds=wake_delay_seconds,
            )
            if queued is None:
                outcome.turns_joined += 1
            else:
                outcome.turns_queued += 1
    return outcome

# ADR-042: A handoff pauses a WhatsApp chat; a person's reply is sent by the worker; a resume starts a new chat

## Status

Accepted, 17 December 2026 (the owner approved the six recommendations of the T309 brief). Notes in ADR-019, ADR-022, ADR-031 and ADR-032.

## Context

T309 ("שיחות") lets the owner answer a customer after a handoff (workflow WF-3, phase plan Q5). Until now a handoff was a row nobody acts on: the receptionist kept answering the same chat. A person's words now reach a customer, so three things must be exact: when she stays silent, who may write and give the chat back, and what she knows afterwards. WhatsApp lets a business reply freely only for 24 hours after the customer's last message (ADR-031).

## Decision

1. **The pause is derived, not stored.** A WhatsApp chat is paused when it has a `handoffs` row and no `conversation_resumes` row. The gate is one rule in the WhatsApp turn job's claim, under the contact's lock, before any fixed line, cap, limit or model call; a paused batch is one silent closed turn with the code `paused`. Nothing is updated: `staff_replies` and `conversation_resumes` are append-only by missing privilege (ADR-022). The playground and simulations never pause.
2. **Who and what writes a handoff.** The model's `handoff_to_human` tool (as today); the contact limit's `notify` stop (reason `contact_limit`, a fixed summary written by code, never model text); and the owner's "השתלטות" (reason `owner_took_over`) on a chat whose window is open. Each pauses the chat the same way.
3. **Owner and administrator only** may reply, resume and take over: the service checks the role and the insert policies check it again (`m.role in ('owner', 'administrator')`, the writer is `auth.uid()`), so an operator or a viewer is refused by the database. Every member may read, as today (BEFORE_PILOT "Who may read chats").
4. **A reply is a request, sent by the worker.** The route stores a `staff_replies` row (1 to 4,096 characters, one client key per chat), audits ids only and queues the contact's `channels.whatsapp_turn` job in the same transaction. The worker, under the contact's lock, sends each unsent reply once, oldest first, through `MessagingPort`, writing the outbound `channel_messages` row first (`staff_reply_id` set, no turn, no part) and never resending an `unknown` one; past 24 hours since her last message nothing is sent and the skip is audited. A staff reply is recorded in `usage_events` like any sent part and does not count toward the contact's limits.
5. **A resume ends the chat.** The customer's next message starts a NEW chat on the version live then; she never sees the person's replies or what was written during the pause, so no prompt, tool text or cassette changes. A paused chat that nobody resumes ends by the usual rule (24 hours with no message from her); the old handoff stays listed.
6. **The inbox is a read model** over existing rows, one row per contact, WhatsApp chats only; simulated rows never count.

## Consequences

Good:

- The pause cannot be skipped by a path that forgets to check a flag; it is the rows.
- A person's reply and the receptionist's turn never interleave: one lock, one worker.
- No migration of the model's prompt, so no eval run and no re-recording.

Bad:

- An outbound `channel_messages` row may now have a null turn: every reader of those rows is checked.
- A paused flood still stores one silent turn per batch (bounded at 1,000 turns per chat until T321's block); residual, proposed for BEFORE_PILOT.
- After a resume she knows nothing of what the customer told the person; the customer may have to repeat it.
- Residual until T043: code on an `aibos_api` connection can switch to the job role and read both new tables for any business.
- A person can set `created_at` on their own reply (a table-level INSERT grant), so "oldest first" is the writer's own order; harmless for the writer's own chat.

## Alternatives considered

- **A `paused` column on `conversations`.** It would make that table updatable and give two sources of truth; rejected.
- **The same chat with the person's replies in her history.** A prompt version, new cassettes and eval work; deferred as a later row.
- **Sending from the route.** The route would race the customer's turn and a retry could double-send; the worker owns the contact's lock.
- **Operators may reply.** Rejected for now (the owner's Q1); the policy is the single place to widen it.

## Revisit when

A second channel or voice needs a pause (the rule moves to the shared turn), or the owner wants her to see the person's replies after a resume.

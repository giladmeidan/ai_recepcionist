# ADR-043: Block a contact: one row per period, no trigger, held messages never answered late

## Status

Accepted, 17 December 2026 (approved with the T321 brief on 17 December: every recommendation, the trigger replaced by a column grant and a policy, the `handoffs` insert narrowed for WhatsApp chats only). Notes in ADR-019, ADR-022, ADR-031, ADR-032 and ADR-042; the protection plan (`docs/plan/whatsapp-protection-plan.md`, sections 2.2, 2.4, 4) is the source of scope.

T043, 18 December 2026 (ADR-044), the "until T043" residual of the Bad list (code on an `aibos_api` connection can switch to the job role and read every business's blocks) is answered: it can no longer become the job role (ADR-020's note of the same date). The Revisit line's "T043 gives the job role its own principal" is met, and **T321's Data API entry is decided** (ADR-044 D8): T043 changes no `authenticated` grant, and the Data API is off (`supabase/config.jsonc` `api.enabled: false`, checked by `stack.sh`), so block and unblock through it is not reachable; the entry in `tasks/BEFORE_PILOT.md` becomes "if the Data API is ever turned on". The worker login's residual stays (ADR-044 D6).

## Context

A customer who abuses a salon's WhatsApp number can keep the receptionist busy (T320 limits what one contact costs, not who she is), and a paused or stopped flood still stores one silent turn per batch (ADR-042's residual). The owner needs to stop answering one contact for good, keep her messages readable, and see who blocked whom, when and why. The plan asked for a table whose "trigger refuses any other update"; the self-check forbids a trigger on a tenant table (rule T6, `.claude/rules/database.md`), so the same guarantees must come from privileges and policies.

## Decision

1. **A block is on a contact, never on a phone number** (plan 2.2): `contact_blocks` has a foreign key `(business_id, contact_id)`. The same person writing to another salon is another contact there.
2. **One row per block period, never deleted.** Blocking inserts a row; unblocking fills `unblocked_at` and `unblocked_by` of that open row, once; blocking again inserts a new row. A partial unique index allows one open block per contact. No role has DELETE; rows go with the business by cascade. The audit event of each action is a second, independent record.
3. **No trigger.** `authenticated` holds INSERT on `business_id`, `contact_id` and `reason` only and UPDATE on the two unblock columns only, so the time and the author of a block (`blocked_at` default `now()`, `blocked_by` default `auth.uid()`), its source (`manual`) and its contact can never be chosen or changed. The UPDATE policy sees only OPEN rows (`unblocked_at is null`), so a lifted block is final, and its `with check` makes the unblock the caller's own (`unblocked_by = auth.uid()`) and stamped between the transaction's start and the clock (`unblocked_at >= now()` and `<= clock_timestamp()`). The service stamps it with `clock_timestamp()` after it holds the contact's lock: the webhook stamps a message with the start of its own transaction, which may come after the unblock request began and before it got the lock, and a message the webhook held in that window must count as before the unblock (T321 review R1). Two checks keep the pair whole and in order. The self-check pins the column grant, the policy texts and the policy set.
4. **Who.** Owner and administrator insert and unblock, naming themselves, checked by the service and by the policies; every member reads (today's rule for who may read chats). The job role reads the table and writes nothing.
5. **The reason is a fixed list or nothing** (`spam`, `abuse`, `not_a_customer`, `other`): no free text, so nothing here can hold a customer's words.
6. **Hold, not answer** (built in T321 steps 2 and 3: the reads in `channels/blocks.py`, the owner's block and unblock in `channels/block_actions.py`). The webhook stores every message of a blocked contact and queues no job; the worker's claim checks the block first, under the contact's lock, before the open-turn wait, the pause, `protect` and the non-text line, and answers nothing (one audit event `contact_blocked`, ids only). Messages that arrived while she was blocked, or were waiting when the block was placed, are never answered after an unblock: the claim reads only messages received after her latest unblock, so nothing is written to `channel_messages` (ADR-032). A turn already running finishes and sends its one reply. Your own replies to her are refused while blocked (409), and a reply written before the block and not yet sent fails visibly (`contact_blocked_at_send`). The refusal is one error code, `contact_blocked` (409, reply and take-over; resume still works). Block and unblock take the contact's lock, a repeat is 200 `repeat: true` and writes nothing, and each real change writes one audit event (`contact.blocked`, `contact.unblocked`: the block's id, the contact's id, the chat's id and the reason's code). The owner's detail lists the held messages, derived by the same rule.
7. **S3: a handoff on a WhatsApp chat is an owner's or an administrator's.** A handoff pauses that chat (ADR-042), so the `handoffs` insert policy of `authenticated` asks for an owner or an administrator when the chat's channel is `whatsapp`; on a playground or simulation chat any member still inserts one (the playground's tool writes as the signed-in user and every role may chat there). The job role's own policy is unchanged.

## Consequences

Good:

- The history cannot be rewritten by any role the application holds, including the owner: the guarantee is in the catalog, readable by the self-check, not in code that a later change could bypass.
- A flood after a block adds no turn, no model call, no tool call and no silent record; a blocked contact costs one stored row per message.
- A block placed between the webhook and the job (or while a T320 wait is pending) still holds, because the claim checks again.

Bad:

- A worker or webhook on older code ignores the table until it restarts (gotchas).
- Held messages are never answered, even after an unblock; the owner reads them and writes herself. A customer blocked by mistake gets no reply to what she wrote meanwhile.
- Blocking cancels no booking and removes no handoff; a chat that was paused stays paused after an unblock (today's rules).
- Residual until T043 (ADR-018, ADR-020): code on an `aibos_api` connection can switch to the job role and read every business's blocks.
- `handoffs` keeps one more policy shape to read: pinned literally in the self-check.

## Alternatives considered

- **A trigger that refuses other updates** (the plan's wording). Refused by rule T6, and a trigger is business logic hidden from the service.
- **A second append-only `contact_unblocks` table.** It cannot hold "one open block per contact" in the database.
- **A `blocked` flag on `contacts`.** It makes a job-written table the owner's decision and keeps no history.
- **Narrow the `handoffs` insert everywhere.** An operator's test handoff in the playground would become a refused tool.
- **Answer held messages after an unblock.** The customer would get stale replies to a conversation the owner chose to end.

## Revisit when

Automatic or temporary blocks are built (the `source` check widens on purpose), a reputation across businesses is wanted, or T043 gives the job role its own principal and the residual above is closed.

# ADR-023: Receptionist conversations: append-only events, a turn as short transactions, a lock per conversation

## Status

Accepted, 3 December 2026 (approved with the T105 brief). Builds on ADR-005 (a conversation pins a snapshot),
ADR-017 and ADR-019 (user sessions, membership policies), ADR-021 (the turn interface) and ADR-022 (keys that start
with `business_id`, immutability by missing privilege).

## Context

T105 is the first caller of `LLMPort` and the first code that writes customer-shaped text. A turn must survive a
browser that leaves, a model that fails, two sends at once and a crash, and it must never hold a database connection
while a model works (a user transaction lasts about 4.5 s; a model call can last 90 s).

## Decision

1. **Five tables, all append-only.** `conversations`, `conversation_events`, `tool_invocations`, `messages_taken`,
   `handoffs`. `authenticated` holds SELECT and INSERT and nothing else; `anon`, `service_role` and `aibos_job` hold
   nothing; the policies are the membership shape of ADR-019 for any role (a viewer may chat). All five are in the
   self-check's `APPEND_ONLY`. A turn is a log: "running" is a customer message with no ending after it, "closed" is one
   more row. `llm_calls` gains the foreign key `(business_id, conversation_id)`.
2. **Nothing leaves its business.** Every foreign key to `conversations` and to the pinned snapshot carries
   `business_id`, so a row naming another business's conversation fails for every role, `postgres` included. Keys are
   `(business_id, id)`; `conversation_events` is keyed `(business_id, conversation_id, seq)`.
3. **A turn is short transactions with no model call inside one:** the claim (the customer's message), one per tool
   call, the ending. The claim runs in the caller's own session and commits before anything else; the rest use a
   session scope (a function that opens a fresh user session), so the core takes a scope and never a user or a token.
   Between the claim and the ending the model works with no connection checked out. A model call writes its own
   `llm_calls` row through a sink in its own scope, so a cancelled or failed turn still keeps its cost row.
4. **Every event write takes the conversation's lock.** `pg_advisory_xact_lock(hashtext('conversations.events'),
   hashtext(<conversation id>))`, then it reads the events and writes (the pattern of ADR-022 decision 7). Two sends
   at once take turns: the second sees an open turn and is refused `turn_in_progress` (409). A turn is busy while its
   last turn has no ending and is younger than 120 s; an older one is closed as `interrupted` by the next claim. A late
   writer, whose turn was closed meanwhile, sees the ending under the lock and writes nothing. The unique indexes
   (one customer message and one ending per turn, one `message_key` per conversation) remain as the backstop. The
   brief said "the keys are the lock"; keys alone leave a late `action` writable at a higher sequence number.
5. **A retried send never asks the model again.** The same `message_key` returns the stored ending, or 409 while
   that turn runs. "Try again" after a failure is a new message with a new key. A conversation holds 40 turns
   (`conversation_full`).
6. **The model returns `{outcome, text, choices, facts}`** (all required, in that order). `outcome` is `answered`,
   `unknown`, `clarify`, `declined`, `message_taken` or `handed_off`. Code strips Markdown, makes the option ids and
   turns each fact key (`services/7`) into a section and an optional id with the entry from the pinned version; a key
   the version does not have is dropped and counted on the turn. Fact keys are positions in the immutable document.
   Prose that states a false price under `answered` cannot be caught in code; the eval measures it (T108).
7. **The prompt** is `receptionist-v1`, in code: fixed rules, then the owner's four wishes as delimited data, then the
   rest of the snapshot as delimited data with the cache breakpoint at its end; only then the past turns, the time now
   in the salon's zone and the customer's text. The system text is byte for byte the same for every turn of a chat.
   Everything we did not write has `<` escaped.
8. **A chat pins its version when it starts**: the live one, or the one named; never changed afterwards.
9. **One client and one budget per process, one sink per turn.** Only `create_app()` with no arguments builds the
   Claude port; an app given settings gets the model it is handed, or none (503 `model_unavailable`). The port hands
   out a copy with other sinks (`with_sinks`) that shares its backend and budget.
10. **Starting a chat and its turns write no audit event** (the tables are append-only already). `message.taken` and
    `handoff.requested` do (step 2), with the tool version and a reason code only, never a name, phone or text.
11. **Failures end a turn with a stable code** (`model_overloaded`, `model_timeout`, `model_rate_limited`,
    `model_refused`, `model_truncated`, `model_invalid_output`, `model_unavailable`, `budget_exhausted`, `model_error`,
    `turn_timeout`, `too_many_steps`, `interrupted`, `internal_error`). Only the class of an exception is logged, never
    its text.

## Consequences

Good: a viewer's chat, a cancelled browser and a crash all leave a readable, consistent log; no connection is held for
a model; tenants cannot cross through a conversation key. Bad: a conversation write waits for the lock (milliseconds,
inside the 3 s statement timeout); a turn whose process dies stays open for up to 120 s; chats are never deleted
(Phase 3 and the pilot decide retention).

## Alternatives considered

- **Keys alone as the lock.** A late writer at a higher sequence number is not stopped.
- **A `status` column and UPDATEs on a turn.** A late writer overwrites; needs row locks and UPDATE grants.
- **Holding one transaction for the whole turn.** A model call outlasts the user transaction deadline.
- **A trigger to enforce one ending per turn.** Rule T6 forbids business rules in triggers; the unique index does it.

## Revisit when

A second process runs turns for one conversation (the WhatsApp worker, ADR-021); chat retention or deletion is
decided; the lock shows in latency.

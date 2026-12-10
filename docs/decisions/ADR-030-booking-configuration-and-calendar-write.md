# ADR-030: The receptionist's configuration is a published Brain kind; a booking is a two-phase write around the calendar call

## Status

Accepted, 10 December 2026 (the owner approved the T301 brief and its questions Q1 to Q5 on 2026-12-10).
Builds on ADR-005 (tools are typed and validated), ADR-014 (the calendar sits behind a port), ADR-022 (conversation
tables), ADR-023 (the receptionist's turn) and ADR-024 (the owner's path to the Brain).

## Context

Phase 3 lets the receptionist book. Two things had to be decided before the first booking existed. First, where "what she
may do" (book, keep a lead, hand off, upsell, answer when closed) lives, so that a conversation pinned to a version keeps
behaving like that version. Second, how a booking is written when the truth is in an external calendar that can be slow,
fail, or time out after it has already created the event: invariant 7 says the customer is told it succeeded only after the
external system confirmed it, and invariant 4 says the model proposes and code decides.

## Decision

**Where the configuration lives.**

1. One row per business in `receptionist_configuration`, a Brain kind (`configuration`) written only by the owner's path
   (`PUT /brain/configuration`: one change, an undo, an audit event with codes only). It is `OWNER_ONLY`: no suggestion,
   no interview fact and no job can reach it (`proposals_insert_job` refuses the kind).
2. It is compiled into the snapshot: `schema_version` 2 holds a `configuration` block. A version 1 document has none, and
   so does a business with no row: both mean the defaults (message on, handoff on, booking, lead and upselling off,
   outside hours "as usual", a person asked for and a complaint hand off). Saving the defaults changes no hash.
3. A conversation pins a snapshot, so it keeps its configuration. The model reads it as `<receptionist_permissions>`, a
   system block of fixed English sentences chosen by code (`receptionist/configuration.py`); no owner text goes into it.
   The tools shown to the model follow the same pinned configuration and whether a calendar exists
   (`tools/chat.py`); a tool that is not offered cannot be called, and the tool's own check refuses it anyway.
4. Prompt cache: the tools and the system blocks depend on the pinned version and on the calendar's presence only. The
   clock, the language and "the salon is open now" (only under `message_only`) go in the last message.

**How a booking is executed.**

5. `check_availability` is a read: free starts from the live calendar and the opening hours, in code. The model may offer
   only starts it returned (choices or text); the evals measure it. `create_booking` re-reads and re-checks the start
   with `is_open_slot` against the live busy list, so an invented or taken time is refused (`not_a_slot`, `slot_taken`).
6. `create_booking` is a two-phase write (`tools/booking.py`): A, a short transaction (refusals, a repeat); B, the calendar
   call, with **no transaction and no lock held**; C, a short transaction that writes the `bookings` row, the
   `tool_invocations` row, the audit event and, through the turn's `leave` callback, the `action` event. A proof test
   shows the connection pool has nothing checked out during every calendar call.
7. The booking key is `sha256(conversation | service | start UTC)` and the calendar event id is made from it. Phase B
   first asks the calendar for that id (`get_event`), so a retry after a crash finds its own event and only writes the row.
8. A `create_event` that timed out or failed unknown is **read back once** by its id (answer 1 of the orchestrator): an
   event that is there, with the same times, was confirmed by the calendar, so it is booked (one row); anything else is
   `calendar_unavailable` and never reported as booked.
9. The outcomes `booked` and `lead_captured` are held back unless the matching tool succeeded in the same turn
   (`ACTION_OUTCOMES`): the reply is corrected once, else `unconfirmed_action`. "No success without a row" now covers four
   outcomes.
10. `create_booking` stays `runs_in_simulation=False` (answer 2): a simulated customer must not write to a calendar until
    T306 decides what simulation means for it. Evals and the playground use the channel `playground`.
11. `message_only` refuses all three booking tools (`check_availability`, `create_booking`, `capture_lead`) outside opening
    hours, in code from the turn's clock (answer 3); `take_message` and `handoff_to_human` stay.

## Consequences

Good:

- A version keeps behaving as published; the owner's switches are one audited, undoable change; nothing the model or a
  source says can switch booking on.
- No database transaction is open while an external call runs, so a slow calendar cannot hold the pool or a lock.
- A crash between the calendar call and the row heals on the customer's retry instead of double-booking.

Bad:

- **Overlap residual risk.** The re-check reads the busy list and then creates. A calendar that refuses an overlapping
  create (the fake and the demo calendar do) closes the window; an adapter that does not (Google, T303) leaves the gap
  between the read and the create for two simultaneous customers. Closing it needs a claim row before the call, for
  example a unique `(business_id, slot)` claim inserted in phase A and released or kept in C. That is T303's, with the
  adapter that needs it.
- **An orphan event.** If the process dies between B and C and the customer never retries, the calendar has an event with
  no `bookings` row. The key makes a retry heal it; a reconciliation job (list events by our id prefix) is for T303.
- The event summary holds the service and the customer's name, in the business's own calendar; T303 must tell the owner.
- A second snapshot schema version to read forever (the reader reads 1 and 2).
- The prompt grew (the rules and a permissions block) and every cassette and eval baseline of the receptionist is of
  `receptionist-v4`.

## Alternatives considered

- **Configuration in `preferences`.** It would have been reachable by the interview and by suggestions, so the agent could
  switch booking on from what an owner said in passing. Rejected: a permission is the owner's explicit act.
- **Configuration outside the snapshot, read live.** A published conversation would change behaviour mid-chat and the
  playground would not show what customers get. Rejected by invariant 3.
- **One transaction around the calendar call.** Simple, and wrong: a slow provider holds a connection and locks.
- **Claim row now.** Right for Google, unnecessary for the demo calendar, and it would have designed the adapter's
  contract before the adapter exists.
- **Booking in simulation.** Rejected until T306 decides what a simulated customer may write.

Revisit when: the first real calendar adapter (T303) is built, a second booking channel (WhatsApp) shares a conversation, or
a reconciliation of orphan events is needed.

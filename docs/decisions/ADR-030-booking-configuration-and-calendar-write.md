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
   only starts it returned (choices or text); the evals measure it. A reply holds whole days (at least 12 starts, then
   the rest of the day of the last one), so a time the customer names on a looked-at day is always in it; `more` means
   later days were left out. `create_booking` re-reads and re-checks the start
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
    *T306, 14 December 2026 (ADR-036 decision 8): `create_booking` now runs in a `simulation` chat, and only on a calendar the simulation
    made (`CalendarCapabilities.simulated`); any other is refused `not_available`.*
11. B and C of `create_booking` run **shielded from the turn's deadline** (`asyncio.shield`, under their own bound of 60 s):
    a cancellation of the caller does not stop them between the calendar creating the event and the row being written.
    If C cannot keep the answer in the turn's transaction (the turn was closed meanwhile, `leave` failed), the row, the
    invocation and the audit event are written in a transaction of their own, so an event the calendar made always has its
    row; the turn still gets the original error and nothing is reported as booked. A retry of the call (the same key) is
    then a repeat. (Review R2.)
12. **Limits** (review S2): at most one NEW booking in a turn and three in a chat (`booking_limit`), and three leads in a
    chat (`lead_limit`), counted from `tool_invocations`; a retry of a call already made is a repeat, not new.
13. **One calendar for each business** (review S1): `app.state.calendars` is a `CalendarDirectory`; `calendar_for(business_id)`
    answers that business's calendar. The demo calendar keeps separate in-memory events for each business, and after a
    restart takes in that business's own `bookings` rows on first use (review R3). `GET /brain`'s `calendar` field is
    asked per business.
14. `message_only` refuses all three booking tools (`check_availability`, `create_booking`, `capture_lead`) outside opening
    hours, in code from the turn's clock (answer 3); `take_message` and `handoff_to_human` stay.
15. **The yes is enforced in code** (T301, after the evals of `receptionist-v7`). The prompt asks for a read-back and a
    yes (rule 6(b)), and on v7 a front-loaded message ("name, phone, a haircut on Tuesday at ten, if there is room book
    me") still booked in its first turn in 1 of 3 runs (v6: 2 of 3). The model proposes, code decides, so `create_booking`
    is refused with `not_confirmed` (a `refused` invocation, nothing written, no calendar call, a fixed hint) unless her
    PREVIOUS reply, the last reply before the customer's current message, names the start's time in the salon's zone
    (`tools/confirmation.py`; the receptionist puts that reply's text in `ToolContext.previous_reply`). The customer's
    current message is then the yes. The first turn of a chat has no previous reply, so it cannot book. No prompt
    sentence changed: the hint is a tool result, so the version stays `receptionist-v7`.
    **The heuristic and its limits.** It checks the time only: digits (`10:00`, `9:00`, `09:00`) and 12-hour forms (`10 AM`,
    `1:00 PM` is 13:00, `4:30 p.m.`), in the text parts of her reply and not in its choices (a time offered as a choice
    is not a read-back). It does not check the service, the day, the name or the phone, and not that the customer's
    message is a yes; those stay with the prompt and the evals (`booked_unconfirmed`). A time written in words ("עשר") is
    not recognised: the hint tells her to write it in digits, and the cost of a miss is one more read-back, never a
    booking. A reply that happens to contain the time for another reason (a list of offered times in its text) passes the
    guard; the yes still has to come from the customer's next message through the model.
    *T324, 14 December 2026 (ADR-037 decisions 1 and 5): a booking also carries its chat's contact, and the same time test
    decides whether her replies named a returning customer's earlier booking before `create_booking` may run.*
    *T330, 19 December 2026 (an amendment in place; the rule of this decision, that code and not the prompt decides, is the
    same, and so is "when unsure, refuse"): the guard now checks the whole read-back and the yes, and the limits above
    ("it checks the time only", "not that the customer's message is a yes", "a time in words is not recognised") are
    lifted. `tools/confirmation.py` `require_read_back` raises `ToolRefusal` before any key, row or calendar call, in this
    order: `not_confirmed` (no previous reply, or it does not name the time, in digits or in words), `not_a_yes` (the
    customer's last message holds no word of a fixed yes list, or holds a no, a doubt, a deferral ("אחשוב"), a change
    ("בשבוע הבא", "מאוחר יותר"), a question, or another day or hour than the booking's: her message is read strictly, so a
    bare or ל-prefixed hour or weekday that is not the booking's refuses; a phone number, a price and "שבת שלום" are no hour
    or day; a part of the day that cannot fit the start ("בערב" for 10:00) and a word of another service of the
    salon (not an everyday word such as "תור" or "יום", and not the customer's own name) refuse; "תקבעי" and "מתאים" are a yes only alone or beside neutral words and this booking's own day, hour, service
    and customer), `read_back_incomplete` (a yes, but her reply left out the service (its first two words, or as many as tell it
    from another service of the salon that starts with the same ones), the day (a date, a weekday, "today"/"tomorrow"), the name (its first word) or, when the customer typed the
    phone, the phone (its last 7 digits); `missing` lists exactly those parts). A phone the channel verified
    (`ToolContext.contact_phone`) need not be read back. Each code has a fixed hint that says nothing was booked, not to
    call `create_booking` again in the message, and what to write next, so a refusal costs one message of the turn's four
    model calls. Hebrew is read as Hebrew: prefixes, whole words, final letters, niqqud and invisible characters, "שני
    תורים" is no Monday, "ב-10 בדצמבר" is no 10:00. `times_named` is unchanged (ADR-037 decision 5 uses it). Names in any script
    can be read back (Unicode letters; a name with no letter is looked for as written); an English reply (more Latin than
    Hebrew letters) is not checked for a Hebrew service name. Limits that stay: a reply that also names another service
    passes; a reply that names a second time besides the booked one passes; a number word alone ("ארבע") is not read as a time (it may be
    a count); the customer's messages since her last reply that got no reply (a turn that failed, paused or was limited) are
    read with the yes (`ToolContext.unanswered_texts`, filled from the chat's events in `receptionist/loop.py`): one that holds a no, a doubt, a deferral, a question or another time, day, part of the day or service than the booking's is `not_a_yes`, while "תודה", her name and phone or an earlier "כן" are harmless; the yes list is vocabulary and is not a limit; on 19 December 2026 the owner added "נכון", "מושלם", "מצוין", "אחלה", "בהחלט", "לאשר", yeah, yep, perfect, correct and book it, which never beat a no, a change or a question in the same message. Not decided here: the judge's copy of the yes list
    (`scripts/booking_evals.py`) and the prompt (T330 steps 2 and 3).*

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
- **An orphan event.** A cancelled turn no longer leaves one (decision 11). What is left is the process dying between B
  and C: the calendar then has an event with no `bookings` row, which blocks the slot until the same customer retries
  the same call (the key makes the retry find its own event and write the row). A customer who never retries leaves it
  blocking: a reconciliation (list events by our id prefix, write or remove) is for T303.
- **Who may book from the playground.** Any member, a viewer included, can chat in the playground and so book. Harmless
  on the demo calendar (in memory, one for each business). **Before T303 connects a real calendar**, the playground must
  book only into a demo or fake calendar, or require the owner or an administrator: otherwise a viewer writes to the
  business's real calendar. (Review S3; trigger T303.)
- The event summary holds the service and the customer's name, in the business's own calendar; T303 must tell the owner.
  *Note, 17 December 2026 (T328):* the event's description now also holds the customer's phone, as the owner dials it
  (`טלפון: 050-123-4567`), so the owner can call her from the calendar. The title is unchanged. Only code-built text goes
  in (a fixed label and digits; Google renders HTML). `MAX_DESCRIPTION_CHARS = 500` is a bound on the port's input, like
  the summary's, not a setting. The read-back compares times only, not the description, so an owner's edit never turns a
  retry into `calendar_unavailable`. Accepted: after a crash between the event and the row, a retry with another phone
  leaves the first phone on the event and the second in the row. The "חיבורים" card tells the owner.
- A second snapshot schema version to read forever (the reader reads 1 and 2).
- The prompt grew (the rules and a permissions block) and every cassette and eval baseline of the receptionist is of
  `receptionist-v7` (v4 plus: availability is checked again for a time, a message is "noted", not "passed on", the
  history holds what each look at the calendar returned, and "book me if there is room" is not the customer's yes). A look is kept as an `action` event whose payload is
  `{"read": ...}` (no migration: the table's kinds are unchanged); it is not an action, backs no claim, and no page sees it.

## Alternatives considered

- **Configuration in `preferences`.** It would have been reachable by the interview and by suggestions, so the agent could
  switch booking on from what an owner said in passing. Rejected: a permission is the owner's explicit act.
- **Configuration outside the snapshot, read live.** A published conversation would change behaviour mid-chat and the
  playground would not show what customers get. Rejected by invariant 3.
- **One transaction around the calendar call.** Simple, and wrong: a slow provider holds a connection and locks.
- **Claim row now.** Right for Google, unnecessary for the demo calendar, and it would have designed the adapter's
  contract before the adapter exists.
- **Booking in simulation.** Rejected until T306 decides what a simulated customer may write.

Revisit when: the first real calendar adapter (T303) is built (its adapter is one for each business, from that business's
connection, through `CalendarDirectory`; decide the playground's right to write to it, S3), a second booking channel (WhatsApp) shares a conversation, or
a reconciliation of orphan events is needed.

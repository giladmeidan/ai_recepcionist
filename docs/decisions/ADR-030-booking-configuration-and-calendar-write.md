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
   *Note, 20 December 2026 (T330): that last case is now its own code, `booking_unconfirmed`, also when the first
   `get_event` gets no answer (an earlier try may have made the event). Its hint and the chat's record say that the
   result is unknown, so she says neither "booked" nor "not booked" and offers a message. `calendar_unavailable` is
   left for a call that failed before anything was sent. An exception around a booking, and a later failed try of
   the same booking in that chat, are told as unknown too.*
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
15. **The yes is enforced in code** (T301, after the evals of `receptionist-v7`).
    *Pointer, 2026-12-31 (T344): a second receptionist under trial behind `RECEPTIONIST_V2` approves a card written by
    code instead of reading a read-back and a yes: ADR-045 (proposed). This decision stands for the first one.*
    *Note, 2026-12-31 (T352): where the calendar knows people (our diary, ADR-046) the guard also needs the person. Her
    previous reply must say who will do it (`missing: person`): "אצל", "עם", "with", "by" or a label, then the full
    name, and no other active person who does the treatment named so; a bare name, the salon's or the customer's, is
    not that. The person's name in the yes ("כן, אצל דנה") is the booking's own word; another person named that way
    there is no yes. When unsure it refuses. With any other calendar nothing here differs.*
    *Note, 2027-01-01 (T386): on a calendar that knows no people (Google's, the demo's, a simulation's) the first
    receptionist no longer writes the read-back or types the booking a second time, because in the paid runs her second
    typing named another thing than her own summary. `propose_booking` (`tools/booking_summary.py`) is refused for all a
    booking is refused for, looks at the calendar, and stores the proposal in the chat's events; code writes the summary and
    its one question under her words, and the stored reply names the proposal (`card`). `create_booking` then books the
    stored service, start, name and phone when the last reply showed the chat's newest proposal and `require_read_back`,
    unchanged, takes the customer's message as a yes to that text; what the model passes is not read. In every other case
    it is refused, also on WhatsApp for a yes written before the summary was sent. So the guard below still decides, over a text code wrote. The key, the claim, the live look, the limits,
    `existing_booking` and the permissions are as they were. The model is shown `create_booking` only once a summary was
    shown in the chat (the prompt is `receptionist-v12` there), which makes two saved prefixes in a booking chat.*
    *Note, 2027-01-02 (T395, `receptionist-v13`): in the paid runs she told a salon's written rule and booked against it, and
    refused after the yes. `propose_booking` there now also asks for the team line she books by (`team_line`, read by no code) and
    for the salon's line this booking would break (`against`). When that stands in the pinned data code shows no summary
    (`rule_against`), and for the rest of that turn that booking is neither shown nor made, also when its summary was shown before;
    words that stand nowhere in it are sent back to look once (`rule_not_found`), then she answers without one (`rule_unclear`). She
    still judges what a free-text rule means: code only makes the judgement come first and holds her to it.* The prompt asks for a read-back and a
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
    customer's last message is not a yes and nothing else: it holds no word of a fixed yes list, or any word that is neither
    on a fixed list of harmless words (thanks, greetings, "נתראה", an agreement said again) nor the booking's own (its
    service, day, date, hour, customer, phone). There is no list of bad words: until 20 December 2026 there was one, and it
    always missed some ("yeah i changed my mind", "בסדר, תמחקי"). So a yes with a request beside it ("כן, תשלחו לי כתובת")
    is asked again: one more read-back is the price, a plain "כן" then books), `read_back_incomplete` (a yes, but her reply left out the service (its first two words, or as many as tell it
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
    read with the yes (`ToolContext.unanswered_texts`, filled from the chat's events in `receptionist/loop.py`): each must hold only harmless words and the booking's own details, else it is `not_a_yes`; "תודה", her name and phone or an earlier "כן" are harmless; the lists are vocabulary and are not a limit; on 19 December 2026 the owner added "נכון", "מושלם", "מצוין", "אחלה", "בהחלט", "לאשר", yeah, yep, perfect, correct and book it, which never beat a no, a change or a question in the same message. On 20 December 2026 one more
    check: her reply must ask whether to make this booking and ask nothing else (`asks_to_book`, refused as `not_confirmed`).
    Every question in it names the booking or its time, and none is about a message, the team, a cancellation or a change:
    before it, "could not book <all five parts>. Shall I leave a message?" and a "כן" booked. A read-back with no question
    mark is asked again, and so is one that says she could not book, in the words of a list (`_COULD_NOT`). The check is a word list: a question nobody listed, in a
    reply that names all five parts and reports no failure, can still pass.*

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
  *Note, 20 December 2026 (T331): the worker now removes such an event; it never records it.* The reconciler
  (`tools/claims.py`, the job `calendar.reconcile`, a tick of the serving worker) deletes the event our booking made in
  Google when no `bookings` row stands behind it, and deletes old `booking_claims`.
  **Remove only, and why.** "Booked" is said only after phase C commits the row (invariant 8), and an orphan's customer
  was told it FAILED, since T330 that it could not be confirmed (`booking_unconfirmed`, or nothing at all when the process died): a row made now would book her
  for a slot she believes lost. The claim holds the key and the slot's times only (no conversation, contact, service,
  name or phone; the key is a hash), and the event's text is the owner's to edit, so a row made from either would be a
  booking nobody agreed to. The slot is freed; the customer who still wants it asks again.
  **"Ours" is proven by our own claim, not by listing.** The event id has no prefix (`event_id_from_key`: 52 base32hex
  characters, any app's shape) and `events.list` cannot tell ours from the owner's, so it is unused. Every Google create
  follows a claim committed in phase A, so the reconciler reads only `read_event_state(event_id_from_key(claim.booking_key))`
  (the port's read for this one caller; `get_event` stays the booking's own) for a claim keyed `create_booking:` older than the grace (default 600 s, always above `BOOKING_SECONDS`).
  **The five conditions** (each has a test in which it alone fails; review fix pass, 20 December 2026): no `bookings` row
  for (business, key), read before and again right before the delete; no claim of the key younger than the grace; the
  event at the derived id is UNTOUCHED since our insert (below); its slot has not ended (the database's clock: an orphan
  in the past blocks nothing, so removing it would only take history from the owner's calendar; its claims wait for the
  keep age); and the reconciler's OWN claim (`reconcile:<key>`) on the slot was inserted.
  **Untouched since our insert** (review C1/S1: an event the owner adopted without moving it is hers). The port's
  `read_event_state` returns neutral facts: a version token (Google's `etag`), the times of a TIMED event (none for an
  all-day event, which has `date` and no `dateTime`: that is an event with other times, hers, and the run goes on),
  `created`, `updated` and whether it is part of a series (`recurrence` or `recurringEventId`). The event is untouched
  only if it is timed with the claim's exact start and end, not a series, has a version, and `updated` is no later than
  `CALENDAR_RECONCILE_TOUCH_TOLERANCE_SECONDS` (default 10, bounded 1 to 60) after `created`. Any fact the calendar did
  not give counts as touched. The delete is CONDITIONAL: `events.delete` with `If-Match: <etag read>` (Google's
  "Version resources": a changed event answers 412), so an edit made between our read and our delete is refused and
  nothing is lost; both outcomes are `changed` ("the owner changed it": the claims go, the event stays, one log line
  with the business id). **Not observed:** Google's real `created`/`updated` gap on a fresh insert. If it exceeds the
  tolerance the job removes nothing (the safe failure); the owner would see it as a `changed` count in the
  `calendar reconcile ran` log line where she expected `removed`, and raises the setting. Residuals: a change that moves
  neither `updated` nor the etag (Google says a reminder change does not move `updated`), and an edit within the
  tolerance of the insert, are not seen.
  **The race, and the lease.** A same-key retry racing the delete would meet `DUPLICATE_ID`, read the event back, write
  its row and say "booked", and the delete would then leave a booking with no event. The reconciler's claim is a lease
  of at most `BOOKING_SECONDS` (the table's check): while it runs the exclusion constraint refuses the retry's new claim
  (`slot_taken`, never "booked"), and another booking's live claim on the slot refuses the reconciler's (skip). So a
  delete starts only while at least `delete_margin` of the lease is left (default 30 s, one 10 s call and room), read
  AFTER the second look and right before the delete (review C3/S2: a second look that stalls is counted), measured as the database's own remaining interval counted from a monotonic reading taken before the insert
  (no clock of the worker is compared with the database's), and once `delete_event` has been sent the claim is NEVER
  released early: the call may still be carried out after a timeout or a cancel, so the claim keeps its lease and the
  sweep takes the leftover after the grace.
  **Runs.** A run starts no new key after `CALENDAR_RECONCILE_RUN_SECONDS` (default 60, bounded 10 to 600; monotonic
  clock; the keys left are counted `deferred` and the next tick goes on), so slow answers cannot keep the one worker
  from every other job (review C5). One failed calendar call ends a business's run (the next tick retries); no transaction is open during a
  calendar call (every store method is its own side transaction); with no Google calendar for the job principal
  (none, `needs_reconnect`, no key or client, the demo, a simulated one) nothing is called and claims wait for the keep
  age (default 30 days, then deleted with no call). The job's `max_attempts` is 1: the tick is the retry. The queue's
  queueing lock `calendar-reconcile` is scoped by business (so one name serves every business and no business holds
  back another); it does not exclude a run in flight and there is no per-business `lock`, so two runs for one business
  are kept apart only by `WORKER_CONCURRENCY = 1`; two worker processes could overlap, and the worst effect is one
  duplicate `calendar_event.removed` audit event (safety rests on the claim, not on exclusion).
  *Note, 1 January 2027 (T379, ADR-047): a business now has one background job at a time by a lock in the database, so
  two runs for one business no longer overlap, however many processes run. "The one worker" above is the background
  lane, which runs two jobs at once; WhatsApp turns have their own.*
  **How it is proven.** The decisions are unit-tested on the fakes (`apps/api/tests/test_calendar_claims.py`); the SQL,
  the grants and the races (real `create_booking` calls against the reconciler on the real tables and `FakeGoogle`) are
  in `tests/integration/test_google_reconcile.py`, and the job principal's DELETE, the lookup's EXECUTE for the worker's
  login only and the isolation between businesses in `tests/tenant-isolation`; CI runs them on the pull request.
  **Residuals, stated.** (1) A same-key retry after the removal is `booking_unconfirmed`: re-inserting a deleted id is
  unverified with Google (the reference says a deleted event stays as a `cancelled` resource), so it is refused rather
  than guessed. (2) A delete that happened but timed out leaves no audit event (the next run reads a cancelled event
  and cannot tell it from one that never existed; the calendar is clean). (3) A delete that Google executes later than
  the lease has left. (4) After a reconnect with ANOTHER Google account the old account's orphan is no longer reachable
  and is never removed. (5) The demo and simulated calendars keep their events in memory and take no claims; an orphan
  there lasts until the process restarts. (6) The removal is audited (`calendar_event.removed`, target `booking_claim`,
  payload `reason` and `provider` only) and no one is told.
- **Who may book from the playground.** Any member, a viewer included, can chat in the playground and so book. Harmless
  on the demo calendar (in memory, one for each business). **Before T303 connects a real calendar**, the playground must
  book only into a demo or fake calendar, or require the owner or an administrator: otherwise a viewer writes to the
  business's real calendar. (Review S3; trigger T303.)
- The event summary holds the service and the customer's name, in the business's own calendar; T303 must tell the owner.
  *Note, 17 December 2026 (T328):* the event's description now also holds the customer's phone, as the owner dials it
  (`טלפון: 050-123-4567`), so the owner can call her from the calendar. The title is unchanged. Only code-built text goes
  in (a fixed label and digits; Google renders HTML). `MAX_DESCRIPTION_CHARS = 500` is a bound on the port's input, like
  the summary's, not a setting. The read-back compares times only, not the description, so an owner's edit never turns a
  retry into `booking_unconfirmed`. Accepted: after a crash between the event and the row, a retry with another phone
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

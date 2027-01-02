# ADR-046: Our own booking diary as an add-on; Google Calendar stays the default

## Status

Accepted, 30 December 2026: the owner approved the scope and T347 in T347's thread. Adds to ADR-014, which stays in force for Google.

## Context

ADR-014 chose one Google Calendar per business and create-only booking, and rejected a booking system of our own. That fits
a business that serves one customer at a time. With three people working, it still allows one booking an hour, and a customer
who wants to move or cancel leaves a message. The owner wants Google to stay the default and our own system to be an add-on at
an extra price, starting from templates ([plan](../plan/booking-service-plan.md)).

## Decision

- ADR-014 stays in force for every business on Google. A new business starts there.
- A business has one booking mode, `google` or `own`, in `diary_settings`. In `own`, our diary is the record. Google, if
  connected, gets a copy, and its busy time blocks time here. When they disagree, the diary wins.
- A new module `diary` owns staff, hours, time off, rules and appointments. The dashboard and the receptionist change
  appointments only through it.
- **The database prevents a double booking:** an exclusion constraint on business, person and time range, over booked and
  pending rows. Checking free times first is for the customer's sake, not for safety.
- The receptionist reaches the diary through a `CalendarPort` adapter and the existing two-phase create (ADR-030). There is one
  booking path. The `bookings` row stays the append-only record of what she did.
- Treatments and lengths stay in the Brain and are read from the pinned snapshot. Staff, hours and appointments are a live
  system, like a calendar, and are not in the snapshot.
- A customer moves or cancels only an appointment of the contact who is writing (ADR-037). A phone number or a name typed in
  the chat proves nothing. Only in `own`, after a clear yes, and within the business's limit.
- A move is one transaction. No appointment is deleted: it is cancelled.
- Templates are data. No code branches on the kind of business.
- `own` is refused outside the local setup until the add-on can be bought, and then the server asks `billing`.

## Consequences

Good:

- Several people can be booked at the same hour, and changes need no phone call.
- The owner has a diary without Google.
- Businesses on Google see no change.

Bad:

- Two booking modes to build, test and support for good.
- We hold more customer data, and an outage of ours hides the salon's day.
- Switching modes needs a careful move of upcoming appointments.
- Staff in the Brain and staff in the diary can drift apart; the link is optional.

## Alternatives considered

- **Our diary for everyone.** Recommended first; the owner chose Google as the default.
- **A Google calendar per staff member.** Keeps one mode, but gives no rules, no safe move and no database guarantee.
- **Connect an existing booking product.** A paid dependency and another provider's limits; IN-5 stays "Later".
- **Tables inside `tools`.** The dashboard would then change appointments through the chat's module.

## Revisit when

Ten paying businesses have chosen, and nearly all chose the same mode; or a salon needs rooms, or one booking for two people.

## Note, 2026-12-31 (T352: the receptionist books in the diary)

- **The seam.** `integrations` may not import `diary` (the diary imports it), so `calendar_port.py` has a second
  protocol, `PeopleCalendarPort`: a `CalendarPort` whose free times are per person, and whose create also takes the
  person, the treatment, the customer's name and phone and their answers. `diary/calendar_adapter.py` implements it;
  whoever makes a turn hands it to `CalendarDirectory`, which asks the business's mode first. `tools` sees only the
  protocol, so no import contract changed. Rejected: `tools` importing `diary`, a new edge for nothing.
- **One create path, checked again at the write.** Under the business's write lock the diary checks that the mode is
  still `own`, the salon's approval, that the person is active and does the treatment, and that the start is one of that
  person's customer free starts now. The treatment's length and name are the pinned version's. The appointment's
  request key is made by code from the booking's event id, so a repeat reads the diary and never writes twice; there is
  no `booking_claims` row (the diary refuses overlaps itself).
- **Answers.** `diary_appointments.answers` holds each of the salon's questions (read live) with the customer's words
  to it, 1 to 3. An answer is the customer's whole message that answered that question: the first one after a reply of
  hers that held the question's words, or a plain correction of it ("בעצם ..."); where she asked in other words, only
  when one message alone holds the model's words. The yes to the summary answers nothing. A message over 300
  characters, and anything unclear, is kept as not answered and the booking goes on. The words go to that column and to no log, audit event, `bookings`
  or `tool_invocations` row. The diary's appointment window shows them.
- **Who the yes books.** Before the write the guard reads every active person who does the treatment. The reply
  before the yes must name the booked one after "אצל", "עם", "with", "by" or a label, by the full name, and no other
  of them so; a yes that names another is no yes. Two active people of the very same name cannot be told apart and
  count as one.
- **Code writes the summary** (the owner's yes, 2026-12-31, after nine paid runs in which the model wrote it freely and
  another wording failed each time). Once the treatment, a looked time with its person and the customer's name are known,
  the model calls `propose_booking`, which exists only on our diary. It books nothing and stores nothing (a refusal
  leaves its `tool_invocations` row). Code then ends that turn's reply with the summary and one question
  (`tools/diary_summary.py`, `receptionist/diary_reply.py`), in Hebrew or English, people and treatments as the salon
  writes them. Of the model's own words only sentences that ask nothing, claim nothing and offer no time stay above it.
  The guard above is unchanged and still the only judge of the yes: code asks that same guard beforehand and never shows
  a summary it would refuse. A salon question not asked yet comes first (`question_not_asked`), and code adds it in the
  salon's words if the reply leaves it out. There is no card and no `confirm_booking` as in ADR-045: nothing waits in
  the database, the yes is read from the chat. Rejected: more checks on the model's own summary; a looser guard.
- **What a look holds** is bounded, since the chat stores it in one event: days until 12 times, at most 40 of one
  day, spread over it. A cut day is listed in `partial_days`, and `from_time` looks at it from a named
  time (the answer says so in `looked_from`). A day that fits is always whole, whatever `from_time` says.
- **One person per start.** The customer is told names, never staff ids. Without a name, or where customers do not
  pick, each free start comes with one person picked by code: free then, with the fewest booked appointments that
  local day, a tie in the diary's own order.
- **The worker.** The job role reads the six diary tables and inserts appointments, named columns only; no update, no
  delete. Residual (ADR-020 decision 6, ADR-044): tampered code on the worker's login could add appointments.

## Note, T351: why `diary` calls the model

The draft of the diary (T351) needs one reading of the Brain's free text: who works which days, who does what, the
cancel limit. `diary` makes that call itself, through `LLMPort`, and the import contract now allows it: the request, the
typed answer, the checks in code and the draft they are stored in are one thing, and putting the call in `onboarding`
would make `diary` depend on the setup's module. The rules stay as they are: the model reads only approved Brain text, as
data; it writes nothing (code keeps a value only when the owner's own words say it, the owner confirms, and the diary's
own services write); no transaction is held during the call; it has its own spend cap (ADR-039).

## Note, 2026-12-31 (T353: a customer moves or cancels)

- **The split** (the owner's yes, 2026-12-31). T353 is moving and cancelling only. Approving a booking while its time is
  held, and a message to the customer after the desk changed something, are T357: an approval is worth nothing until
  the customer hears of it. Until then she takes a message where the salon approves bookings itself; there a customer
  may cancel alone, but not move where the approval would cover the new time.
- **Code reads the yes and makes the change; the model is not asked.** The model may only call `propose_change`, which
  changes nothing. Code writes the summary and one question, keeps its values with the chat, and calls the diary only
  where the next message holds nothing but the words of a yes (any other message is the model's), and only where the
  provider reports the question delivered before it was written, or it is a tap on that question. A mark kept before
  the write means a repeated turn reads the diary and never writes twice.
- **The worker's update.** The job role now updates `diary_appointments`: person, times, status, `customer_change` and
  `updated_at`, by column grant, under one policy. It reaches only its own job's business, only a row the receptionist
  booked (`by_receptionist`, which nobody may set by hand) that is still booked and ahead, and only as (`booked`,
  `moved`) or (`cancelled`, `cancelled`). No delete. A change at the desk clears `customer_change`.
- **The members' insert.** A member's table-wide INSERT on `diary_appointments` is replaced by an INSERT on the thirteen
  columns it had before, so neither `by_receptionist` nor `customer_change` can be named in one. A column added later
  must be granted to members by its own migration.
- **What the database does not hold:** that the appointment is the writing contact's, the salon's time limit and the
  free-time rules. Code does. Rejected: a policy through `bookings`, whose event id leads to the appointment only by a
  hash and would guard no more.
- **Residual** (ADR-020 decision 6, ADR-044): tampered code on the worker's login could move or cancel any salon's
  future appointments that she booked. Never the desk's, never past ones, never a customer's details.

## Note, 2027-01-01 (T373: a gift for a regular customer)

- **Part of the add-on** (the owner's yes, 2026-12-31): after 3 to 10 visits a small gift in the owner's words. Only in
  `own`: off, or on Google, nothing reads the history.
- **Nothing is counted in storage.** Four columns, no new table or policy: the rule in `diary_settings`, and
  `diary_appointments.gift_given_at`. Code counts on every read (`diary/gift.py`), by phone number and local day, so a
  cancellation, a no-show or a move needs no job and no correction, and a changed number applies at once.
- **Members write the four columns, by name; the worker none.** The database holds the dates to 2020 to 2100, since a
  member may write them past our code.
- **Beside the appointments, not in them.** The marks travel by appointment id; the shapes the receptionist reads
  through are unchanged, and she says nothing of a gift. Telling a customer is T374.
- **The AI only proposes the terms**, on the owner's press: one Haiku call with counts and the treatments' names, no
  customer. It returns a number and the gift's words, no reason: a model's sentence could put a true number under a
  false claim, so the page explains the number with its own sentences. Code drops the whole answer on one failure
  (`diary/gift_terms.py`), and nothing is saved.

## Note, 2027-01-01 (T354 step 2: the move to our diary)

- **One transaction, and Google outside it.** The press reads Google again before the transaction; anything different from
  what the owner saw and nothing is written, the new list is shown. An event changed in Google between that read and the
  commit, a moment, is not seen.
- **A booking and the switch share one lock.** Lock order: the lock of the bookings (`tools.booking.lock_claims`) is always
  the LAST one taken. Before it may come a conversation's lock (a turn) or the diary's write lock (a switch), never both.
  A Google booking asks under that lock, at its claim and again when it is written down, whether the business still books in
  Google; the switch takes the same lock and waits for a claim that is open, or refuses.
- **What is kept of Google's events:** the id and the times. Never the title.
- **An appointment that moved here is the desk's** (`by_receptionist` false): a customer changes it through a message.

## Note, 2027-01-01 (T354 step 3: the way back to Google)

- **A pause, not a race.** `diary_settings.paused_at` is set under the diary's write lock, and every path that changes an
  appointment or time off asks for it under that lock: a booking in the same instant is in the list that is copied, or is
  refused. She has no calendar meanwhile. Staff, hours and rules may still change: none of them moves an appointment.
- **`diary_copies` is the one answer to "whose event is this?"**, in both directions: a row for the event an appointment came
  from, and one for each event made for it, written before Google is asked. The last one made counts. `version` is Google's
  when the event last agreed with the appointment, so an event still at it was touched by nobody.
- **A row names its Google account** (a digest of the address and the business, never the address). In another account, or
  with none connected, "not there" is not "deleted": nothing is cancelled, the appointments are named as not known, and the
  way back copies them anew.
- **The owner's own change in Google is never written over or removed** without their word on that very version. We touch only
  events that have a row here. To move one, its time is enough (the title stays as they wrote it). To remove one, nobody may
  have written on it: its version is the one we stored, or, never read back, it did not change since it was made (the
  reconciler's rule, ADR-030). An event the owner made a series or an all-day one is never ours: its version is not stored,
  and a series is not moved or removed on any word.
- **Google's etag decides, every time:** a move and a removal name the version just read. Removals come last, after Google was
  read and has every appointment.
- **An answer that was lost is looked up by the id, never sent again blindly.** A removal whose answer was lost may still land
  later, so a copy given up at "stay" is never counted as a copy again: the next attempt makes another. The mark is
  `updated_at` before `created_at` (no column, no migration).
- **At the next move to our diary** an event that nobody touched leaves our diary's word as it is. One cancelled here whose
  event still stands, changed in Google or not, is named, and stays cancelled unless the owner brings it back, at Google's
  hour. Another changed one is listed as Google has it, and one the owner deleted there is listed and cancelled by the
  press. Without Google read, the earlier blocks stay.
- **A repeated yes reads the calendar** before it says "booked" (`tools/booking.py`), on Google as on our diary: a switch, or
  the owner, may have removed or moved the event since. Gone or moved is `booking_changed`, no answer `booking_unconfirmed`.
- **Known limit:** where Google refuses an id that was deleted, the appointment gets a new one, and a booking row of hers still
  names the old. Only `diary_copies` knows both, and the worker's role cannot read it.

## Note, 2027-01-02 (T354 step 4a: the switch's routes)

- **The mode changes only through the switch.** `PUT /diary/mode` and its service are gone; `diary/switch_routes.py` has the
  move, the pause, the copy, the finish, "stay" and "leave without Google". A test that is about something else writes the
  row itself (`tests/support/diary_mode.py`).
- **A list that changed is an answer, not an error:** 200 with `outcome` (`switched` or `changed`, and on the way back
  `incomplete`) and the new list. Everything else that stops a switch is 409 `diary_switch_refused`; the reason is the
  detail's `type`, and its `loc` names an id, never a customer. Also where Google did not answer: a 503 would say that we are down.
- **A paused diary is its own code,** `diary_paused`, and `GET /diary/settings` says `paused_at`.
- **The calls to Google run before the request's own transaction opens,** in a dependency, each database step in a short one.

## Note, 2027-01-02 (T354 step 4b: the chat, the publish gate and the reconciler after a switch)

- **Her earlier bookings after a switch:** the note of this date in ADR-037.
- **The publish gate `calendar`** reads the mode. Where the business books in our diary, a Google connection, expired or
  absent, stops nothing; in mode `google` the gate is as it was. The simulation still plays a calendar for the whole salon.
- **What a dead booking left in Google is removed in every mode.** The reconciler (ADR-030) asks for the Google connection
  itself, not for the calendar in use. Its rule of what it may remove did not change. Time off that a switch made from such
  an event stays in the diary: the owner removes it.

## Note, 2027-01-02 (T394: the salon's waiting list)

- **Open requests only.** `diary_waitlist` has no state and no history: a request that ends is deleted at once (the owner's
  yes, T394-1). Nothing of a match is stored; every read compares the list with the diary as it is.
- **A person is a number,** as for the gift: one open request for a number and treatment, and a new one replaces the old.
- **A booking or a move ends the request it answers,** in its own transaction: the same number and treatment, a start inside
  the days, weekdays and hours asked for, with anybody. So do hers on WhatsApp (the owner's yes, T394-2). One that the desk
  saved from the row always ends; if it has ended already, nothing is booked (`waitlist_gone`). Python decides what is
  inside, with the function that matches the list.
- **Who waits for any time and has an appointment waits for something sooner:** a booking or a move that is not earlier than
  what they had ends nothing, unless the desk saved it from the row.
- **A typed number ends nothing.** The receptionist's booking or move ends a request only when the channel itself gave the
  appointment's number. Else (a hidden number, another one, the playground) the request stays and its row shows the appointment.
- **The worker gets no right on the table** but EXECUTE on three functions, for its own salon. `waitlist_asks` and
  `waitlist_end` work only through an appointment the receptionist made that is booked, and give no name and no number;
  `waitlist_clean` is in ADR-053's note of this date. An unexpected error there fails the booking, by choice: a booking
  that is told is never half done.
- **Locks:** the diary's write lock, the appointment, the request. Erasing a customer takes the last two in that order and
  waits for neither.
- **The switch** `diary_settings.waitlist` hides the list and refuses writes to it. Requests are kept, and still end as above.
- What the receptionist says or offers about a list is not decided here.

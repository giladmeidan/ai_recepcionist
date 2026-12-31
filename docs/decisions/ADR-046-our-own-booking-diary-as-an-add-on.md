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
- **What a look holds** is bounded, since the chat stores it in one event: days until 12 times, at most 40 of one
  day, spread over it. A cut day is listed in `partial_days`, and `from_time` looks at it from a named
  time (the answer says so in `looked_from`). A day that fits is always whole, whatever `from_time` says.
- **One person per start.** The customer is told names, never staff ids. Without a name, or where customers do not
  pick, each free start comes with one person picked by code: free then, with the fewest booked appointments that
  local day, a tie in the diary's own order.
- **The worker.** The job role reads the six diary tables and inserts appointments, named columns only; no update, no
  delete. Residual (ADR-020 decision 6, ADR-044): tampered code on the worker's login could add appointments.

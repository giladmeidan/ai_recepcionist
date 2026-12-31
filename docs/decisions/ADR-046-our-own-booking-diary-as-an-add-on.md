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

## Note, T351: why `diary` calls the model

The draft of the diary (T351) needs one reading of the Brain's free text: who works which days, who does what, the
cancel limit. `diary` makes that call itself, through `LLMPort`, and the import contract now allows it: the request, the
typed answer, the checks in code and the draft they are stored in are one thing, and putting the call in `onboarding`
would make `diary` depend on the setup's module. The rules stay as they are: the model reads only approved Brain text, as
data; it writes nothing (code keeps a value only when the owner's own words say it, the owner confirms, and the diary's
own services write); no transaction is held during the call; it has its own spend cap (ADR-039).

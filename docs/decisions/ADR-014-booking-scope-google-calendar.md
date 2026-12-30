# ADR-014: Booking scope on Google Calendar: free/busy and create-only

## Status

Accepted, 27 November 2026. Holds for a business that books through Google; a business with the booking add-on follows [ADR-046](ADR-046-our-own-booking-diary-as-an-add-on.md).

## Context

Google Calendar is a calendar, not a booking system: it has no concept of services, durations or
staff rules. v1.0 planned booking, cancellation and rescheduling over it. Cancelling or moving an
appointment on behalf of a caller needs identity verification, which is a separate problem.
The review cuts the scope (fix 7) and fixes the M2 workflow set: FAQ answer, lead capture,
availability check, booking, take a message, hand off to a human.

## Decision

- One calendar per business, connected through `CalendarPort`; Google Calendar is the first adapter.
- Service durations are fixed values in the Brain (and the snapshot). Staff-specific availability
  is out of scope in M2.
- Availability is computed by our code: business hours and service duration from the pinned
  snapshot, minus busy intervals read live from the calendar's free/busy information.
- The only write is create-booking. No cancel, no reschedule, no edit of existing events by callers.
- Booking goes through the `create_booking` tool in `tools`, which validates input, re-checks
  availability immediately before writing, and uses an idempotency key so a retry never creates a
  second event. The mechanism for idempotency on Google's side is to be confirmed in the Phase 0
  calendar spike.
- The receptionist tells the caller a booking succeeded only after the calendar adapter returns
  a confirmed event reference. On timeout or conflict it offers other times or takes a message.
- Booking records and the external event reference are stored with an audit event.
- OAuth tokens are stored encrypted per business and never returned to clients; scopes requested
  are the minimum for free/busy and event creation (exact scopes to be confirmed in Phase 0).

## Consequences

Good:

- A small, verifiable surface: availability, one write, one idempotency rule.
- Avoids caller identity verification and the risk of a caller cancelling someone else's visit.
- Salons that already use Google Calendar need no new system.

Bad:

- Callers who want to cancel or move an appointment are handed to a human or have a message taken.
- Owners editing the calendar by hand can create races; the pre-write re-check reduces but does
  not eliminate them.
- Fixed durations and no staff rules do not fit every salon.
- Dependence on Google OAuth review and quota rules, to be confirmed before M4.

## Alternatives considered

- **Full booking management in M2.** Needs identity verification and conflict policy; scope creep.
- **Build our own booking system.** Competes with tools salons already use; out of scope.
- **Different calendar first.** Google is the stated first adapter; others come through `CalendarPort`.

## Revisit when

M2 is complete and pilot businesses ask for cancel or reschedule, at which point an
identity-verification ADR is written first.

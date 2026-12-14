# Persistent customer context — phase 1: existing bookings

The owner's brief ("Persistent Customer Context, Phase 1: Existing Bookings", 2026-12-14), adjusted
to the code on `main` at `fdc2aa3f` and approved by the owner the same day as board row **T324**.
T324's planner takes in this file; where the brief and this file differ, this file wins.

## 1. The problem

A customer lives longer than a conversation. A WhatsApp chat ends when it is idle over 24 hours or
has 40 turns (`channels/turn.py`, "NEW CHAT"), and the next message opens a new conversation for the
same contact. The receptionist then knows nothing of the bookings that contact made: she cannot
answer "when is my appointment?" and books again without mentioning the booking already held.

## 2. What already exists (verified)

- `contacts` (one customer of one business, keyed `(business_id, id)`), `contact_identities`
  (WhatsApp user id → contact) and `conversations.contact_id` (WhatsApp chats only), from T315
  (`supabase/migrations/20261211120000_whatsapp_channel.sql`, ADR-031 decision 3). A phone is
  verified only when WhatsApp sent it (`receptionist/contacts.py`).
- The worker's turn holds the contact's id server-side (`WhatsappTurnPayload.contact_id`, under the
  contact's advisory lock). The job role already reads and inserts `bookings`
  (`bookings_select_job`, `bookings_insert_job`).
- `bookings` (owned by `tools`, append-only) has `conversation_id`, `customer_name`, `phone`, the
  service and the times, and **no `contact_id`**.
- `ToolContext` (`tools/contracts.py`) carries `contact_phone`, not a contact id.
- `MAX_BOOKINGS_PER_CHAT = 3` (`tools/booking.py`) counts per chat, so a new chat resets it.
- `CalendarPort.get_event` exists, for reading a booking's event back.

So the gap is propagation and ownership, not a missing customer entity — as the brief said.

## 3. Decisions (changes from the brief)

1. **Option B: a booking belongs to a contact.** Migration: `bookings.contact_id uuid` nullable,
   foreign key `(business_id, contact_id)` → `contacts`, set only when the conversation is a
   WhatsApp chat of that contact (null for playground and simulation, like
   `conversations.contact_id`); backfill from `conversations.contact_id` (no real customers yet);
   index `(business_id, contact_id, starts_at)`. Option A (join through `conversations`) is not
   taken: `tools` would read `receptionist`'s table. The column is written by code from the turn's
   own contact, never from model output. ADR in the same pull request.
2. **No read tool for the model.** At the start of a WhatsApp turn, code reads the contact's
   upcoming bookings (from now, at most a small bound) in the job session of the turn's business
   and puts a bounded block in the prompt, as data, like `<contact_phone>`. The model never names a
   contact, a phone or an id to look up; a typed phone number reaches no lookup.
3. **Checked against the live calendar.** Invariant: she answers from her version and from live
   systems. Each listed booking's event is read back with `CalendarPort.get_event`; one the calendar
   no longer holds is not stated as a booking. If the calendar cannot be reached, she says the time
   is from the salon's records and may have changed. A timeout never blocks the turn's answer.
4. **"You already have a booking" is enforced by code.** As T301's rule (`create_booking` refused
   unless her previous reply named the time), `create_booking` is refused with a typed result while
   the contact has an upcoming booking that none of her replies in this chat has named; once she has
   named it and the customer still wants to book, it proceeds. A second booking is never blocked
   outright (it may be for a child or a friend).
5. **Attribution.** The block lists bookings *made from this WhatsApp number*, each with its
   `customer_name`; she does not assume every booking is the sender's own. A booking someone else
   made for this customer is not shown (known, accepted).
6. **Tests use clocks, not waits.** The "after 24 hours" cases run in the WhatsApp eval set and the
   integration tests with their own clock. A prompt change bumps the receptionist prompt's version
   and needs a Haiku run of the WhatsApp and booking sets within the usual budget.

## 4. In scope

A `make whatsapp-sim` command that starts a new chat for the same contact as if a day had passed
(the simulator has no clock today; `/late` only sends an old message). The migration, the write of `contact_id` by `create_booking`, the turn-start read and prompt block,
the calendar read-back, the code rule of decision 4, eval cases and tests (section 5), the ADR, and
the WhatsApp simulator guide's new steps (`docs/runbooks/whatsapp-simulator.md`).

## 5. Acceptance criteria to take in

1. A customer books in chat A; with the clock 25 hours later, in chat B, "מתי התור שלי?" gets the
   right service, day and time.
2. In chat B, asking to book again: she names the existing booking and waits; `create_booking`
   before that is refused by code (test, not only an eval).
3. After the customer confirms (e.g. "it's for my daughter"), a second valid booking is made.
4. A typed phone number of another customer leads to no lookup and no data of that customer.
5. Another business's contact or booking is never read, with manipulated or stale ids
   (tenant-isolation suite).
6. Several upcoming bookings are listed accurately and unambiguously.
7. Playground and simulation chats (no contact) do no customer lookup.
8. A booking whose event is gone from the calendar is not stated as held; a calendar timeout still
   gets an answer, hedged.
9. Works across chat restarts with no earlier transcript in the prompt.

## 6. Out of scope

Cancel and reschedule (backlog, "with caller verification"); a per-contact booking cap (T320 may
use `contact_id` for it); a customer profile screen or CRM; preferences, memory, transcript replay,
vectors; the playground. Showing a contact's bookings in "שיחות" belongs to T309.

## 7. Order

Before T320 (both change the worker's turn) and before T309 (one migration at a time); before T318
and T313, so a returning customer works in the demo from the owner's phone.

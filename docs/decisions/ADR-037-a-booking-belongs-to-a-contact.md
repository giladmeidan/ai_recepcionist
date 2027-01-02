# ADR-037: A booking belongs to a contact; code reads a returning customer's bookings and checks them against the calendar

## Status

Accepted, 14 December 2026 (the owner approved the T324 brief with Q1 to Q3's recommendations, the invariant wording of decision 6
and "read the calendar once per chat"; the plan `docs/plan/customer-context-plan.md` the same day). Builds on ADR-021 (decisions 5
and 6: a contact, channels on one core), ADR-030 (decision 15: the yes in code), ADR-031 (decision 3: the contact and its phone) and
ADR-036 (decision 8: simulated bookings). Built by T324: step 1, decision 1 (the migration and the write); steps 2 to 4, the rest.

## Context

A WhatsApp chat ends after 24 idle hours or 40 turns; the next message opens a new conversation for the same contact. The
receptionist then knows nothing of the bookings that contact made: she cannot answer "מתי התור שלי?" and books again without
naming the booking already held. `bookings` had no `contact_id`, only `conversation_id`, and `tools` owns `bookings` while
`receptionist` owns `conversations`. The calendar, not our row, is the truth of whether a booking still stands.

## Decision

1. **A booking belongs to a contact.** `bookings.contact_id uuid`, nullable (playground and simulation chats have no contact).
   The database refuses any contact but the chat's own, for every role and `postgres` too, with no trigger: a foreign key on
   `(business_id, conversation_id, contact_id)` to `conversations (business_id, id, contact_id)` (T306's `simulated` pattern) and
   one on `(business_id, contact_id)` to `contacts`. `create_booking` writes it in the insert, from the conversation row it inserts
   from (`c.contact_id`), never from a request, a message, a tool input or the model. Index `(business_id, contact_id,
   starts_at)`; existing rows backfilled from their conversation (no real customers yet); no new grant or policy.
2. **Code reads, the model never asks.** At the start of a turn whose conversation has a contact, the core (channel-agnostic) reads
   in the turn's own scope that contact's bookings that start after the turn's clock, were made in other chats, are not simulated,
   nearest first, at most 5. The read lives in `tools`. No tool exists for it; no phone, id or text from the model reaches it.
3. **Checked against the live calendar, once per chat.** Each listed booking's event is read with `CalendarPort.get_event`, all at
   once, with no transaction open, bounded by one constant no greater than `CALENDAR_CALL_SECONDS`. Held: stated at the calendar's
   times (an event the owner moved is stated where it is now). Gone (deleted, Google `cancelled`, 404, 410): left out. Error,
   timeout or no calendar: listed as "from the salon's records, may have changed"; the turn never fails for it. The calendar is
   read on the chat's first turn that lists bookings, again when the listed bookings change, and again right before a
   `create_booking` while the contact has one; other turns reuse the stored result.
4. **The block is data.** Beside `<contact_phone>` in the turn's last user message, only when decision 3 lists one: per booking the
   service as booked, weekday, date, local time, `customer_name`, held or unconfirmed; every value escaped like customer text;
   its own sentences say these are data, bookings made from this number possibly for someone else, to answer "when" from them and
   to name one before booking again. `RULES` and the tool descriptions are unchanged, so a chat with none sends today's request.
5. **"You already have one" is code.** `create_booking` is refused with a typed code while a booking decision 3 listed in this turn
   has not been named by any of her stored replies in this chat before this turn. "Named" (T324 review, R1): ONE sentence of a
   reply holds both its local time (ADR-030 decision 15's time test) and its day, a weekday or a date; when the sentence writes a
   date, it must be the booking's (so "the same hour next week" with its date, or a list of free times on another day, does not
   name it). The
   refusal writes nothing and calls no calendar; its result lists the service and local start only (no name, no phone). Once
   named, the call goes on to every other check; a second booking is never blocked outright. Bookings made in this chat are not
   listed and count as named (they are in the chat's history).
6. **The invariant now reads:** the receptionist answers only from its pinned snapshot and from live systems reached through
   tools, **or read by code through a port** (decisions 2 and 3; CLAUDE.md and `.claude/rules/ai.md` changed with the owner's yes).

## Consequences

Good:

- A returning customer is known by the contact the chat's own row names; a typed phone or another business's id reaches nothing.
- The database, not a reader, keeps a booking's contact equal to its chat's, as it keeps `simulated` (ADR-036).

Bad:

- The database refuses a wrong contact, not a missing one (MATCH SIMPLE): a writer that left it null would hide a booking from
  decisions 2 and 5. Only `create_booking` writes bookings, and it reads the chat's own in the same statement.
- Decision 5's test reads digits and day words, not meaning. A sentence with a weekday and no date names that weekday of any
  week ("ביום שלישי הבא ב-10:00" names this Tuesday's 10:00); a sentence that names a booking's day and time while speaking of
  something else in it names it too. A relative day ("מחר", "היום", "מחרתיים") or a spoken hour ("בשעה עשר") does not
  name it: "יש לך כבר תור מחר ב-10:00" and "…ב-8.12 בשעה עשר" leave it unnamed. This fails closed, never open: the cost is
  one refused `create_booking` (`existing_booking`, whose hint asks for the day and the time as digits) and an extra turn.
  The eval's checker reads a relative day against the case's clock (T324 verification); code does not.
- Up to 5 Google calls, bounded, on the turns decision 3 names; a moved event is stated at the calendar's time with no
  explanation of why it moved.
- A booking someone else made for this person, or one under a changed WhatsApp id, is not shown (plan decision 5, ADR-031).

## Alternatives considered

- **Join through `conversations` alone (plan option A): the bookings of every chat of the contact, with no `contact_id`.**
  Rejected: the database would not keep a booking's contact. `tools` does read `conversations` (as `create_booking`'s insert has
  since T306): the read of decision 2 joins it only to hold the contact equal to the chat row's own, in the same statement.
- **A read tool for the model.** The model would choose when and for whom to look; a phone in a message could steer it.
- **The database's rows alone, with no calendar read.** A booking the owner deleted or moved would be stated as held.

## Revisit when

Cancel or reschedule is built (a status column changes what "upcoming" means), a per-contact booking cap (T320) reads the same
index, or a contact spans channels (ADR-031 decision 3).

## Note, 2026-12-31 (T353: decisions 2, 3 and 5 on our own diary)

For a salon on our own diary (ADR-046) the diary, not the `bookings` row, says what the contact holds. A row keeps the
time that was booked and is never changed.

- **Decision 2.** Code reads the contact's `diary` bookings that are not simulated, this chat's own included and whatever
  time the row holds, in the one statement that takes the contact from the conversation row. It then asks the diary which
  are still booked and ahead: at most 5, numbered for the turn. A typed name, number or time finds nothing.
- **Decision 3.** The diary is asked on every turn, not once per chat: a cancelled appointment is left out and a moved
  one is stated at its new time and person, also after its original time has passed.
- **Decision 5.** What counts as "already booked" is what still stands. After the desk or the customer moved or cancelled
  an appointment, the same time with the same person can be booked again in the same chat, after a new summary and yes;
  an old "כן" sent twice books nothing.
- Google and the demo calendar are unchanged.

## Note, 2027-01-02 (T354: decisions 2 and 3 after the salon changed calendars)

A booking's row names the calendar that took it, and that calendar may no longer be the one the business books in.

- **What is asked is the calendar in use now,** under the booking's own event id: our diary keeps the key of an appointment
  that came from Google, and an event copied back has the id the booking had. Only what it confirms is stated as held, at its time.
- **Not there** is "gone" in the calendar that took the booking, as before. In the other one it is "not confirmed", because a
  copy may have another id, unless our diary's own record says that the appointment was cancelled: then it is gone.
  On Google that record is read beside Google, and it is never what makes a booking "held".
- **In our diary** the read holds this chat's own Google bookings too, and every turn asks again.
- **"Once per chat" holds only for a business that our diary has nothing of.** Before the chat's stored result is used, our
  diary is asked what it has of the listed bookings (one short read of our own database, no Google call). If it has any, or is
  in use or paused, the calendar is asked again: what Google said before a switch is never repeated after it.
- **"Not confirmed" is said at the time our diary has,** where it has the appointment: the booking's row knows only the time
  first booked. So during the pause, after leaving without Google, when Google does not answer, and for a copy under another
  id. With no calendar to ask, one that our diary cancelled is gone; while Google only does not answer, it is not confirmed.
- **To move or cancel one that came from Google** stays a message to the salon (T353 changes only what was booked in our diary).
- **Known limits, each on the side of "not confirmed":** a copy whose id Google refused, known only to `diary_copies`, which
  the worker's role does not read; so also an appointment that went to our diary and back and was then deleted in Google;
  and a Google event deleted before the move to us. An appointment moved after its first time, and then carried over a switch,
  is not listed once that first time passed (the row's time decides what is ahead).

# ADR-045: A second, simpler receptionist behind a switch: the customer approves a booking card written by code

## Status

Proposed, 30 December 2026; decisions 3 to 6 changed on 31 December after the review and the first paid rounds (T344). The owner said yes to building it behind a switch on 30 December. ADR-030 decision 15 carries a dated pointer here; nothing in it is superseded while v1 runs. Turning v2 on for customers and removing v1 are later decisions of the owner's, each with its own record.

**Result, 31 December 2026 (T344's table):** v2 passed 332 of the same 387 chats, v1 366. v2 completed more plain bookings on the
invented salon (21 of 27 against 17), and booked nothing without a yes; but it booked 8 appointments the salon cannot keep (v1: 0) and promised a person
without a handoff in 5 of 6 chats. It does not meet the bar for replacing v1: v1 stays, v2 stays off.

## Context

The receptionist (v1) works from about 11,900 characters of rules, most added after a single fault, and two Hebrew word-pattern guards: `tools/confirmation.py` decides whether her last message read the booking back and whether the customer said yes, and `receptionist/booking_words.py` whether her words claim a booking. They fail safe and cost bookings: "יאללה סגור, תודה רבה מאמי!" is refused as a yes. An experiment (96 scripted Haiku chats an agent, one invented salon, 30 December 2026) gave v1 14 bookings the salon cannot keep and 16 of 27 plain ones; a prototype of 237 words of rules and four tools gave 0 and 27 of 27. One rule added to v1 also gave 0 (T343), with 18 of 27. Not tested there: WhatsApp, a busy calendar, a slot taken in the middle, bursts.

## Decision

1. **One boundary, two agents.** `begin_turn`, `finish_turn`, the pinned snapshot, stored events, tables, caps, `LLMPort` and logging are shared. v2 replaces only what the model sees and the loop inside a turn. Plain code, no framework (ADR-007), no migration.
2. **`RECEPTIONIST_V2`**, off by default, read when a turn is claimed, refused unless `APP_ENV=local`. v1's requests, rows, prompt, guards and tests do not change. Effort, model calls and output tokens are bounded settings; effort is an optional field of `LLMRequest`.
3. **A booking is one tool and one field.** `propose_booking` takes the details, runs every check a booking runs, and stores the proposal in the chat's events. Code writes the card from the stored values, with its one question and "כן" / "לא". Every answer of the model's has a required field `summary`: `show` (the card goes under this reply), `approved` (the customer's latest message agrees to the card as it is) or `none`; a missing or unknown value is `none`. On `approved` code runs `confirm_booking`, a step no model can call, which books the newest proposal through the existing create path, with a new live look at the calendar; a refusal goes back to the model, which answers again. A tool was tried first: Haiku answered "כן, תקבעי" with "I approve the appointment" and called nothing (5 of 16), while it fills the answer's fields. An accepted proposal is that event alone, with no `tool_invocations` row; the booking it becomes is stored as `create_booking`'s.
4. **Code decides whether the proposal may be booked:** it is the newest, her last reply carries its card and the customer had been sent that reply, this is the customer's first message since, a tap belongs to a reply that carries that same proposal's card, no line of it is the card's "לא", nothing that was not read (a voice note, a picture, text cut for its length) came with it, and it holds no number that is not on the card. It fails closed. In code:
   - One function writes a v2 reply, from the stored events: a turn that made a proposal gets the card or fails, whatever `summary` says. `show` without a new proposal repeats the waiting card, unless the message says "לא" or holds a number that is not on it; `show` with nothing to show goes back to the model once. The reply is stored with the number of the proposal's event (`card`), and `confirm_booking` checks that marker. A proposal that was booked is never waiting again: the next reply says so if the turn that booked was lost.
   - "Had been sent" is the channel's word, since a stored reply is not a received one. WhatsApp: every part of the reply went out (`sent`, `delivered` or `read`) and every message of the turn is later than the last part (a delivered or read one on the provider's clock, a `sent` one on ours and on the provider's); a tap on the reply proves it alone. The playground refuses a message while a turn runs, and the simulation writes its next line after the reply.
   - The numbers "on the card" are those of the appointment being approved (time, date, phone). Those of an earlier booking the card also names, of the customer's name and of the service's do not count: narrower than the card, so that "כן, אבל ב-14:00" is never a yes to 10:00.
   - The card names the customer's other upcoming bookings (from earlier chats, in place of v1's rule that a reply named them, and from this chat, as an additional appointment); one from an earlier chat that appears after the card asks for a new card, and so does a channel phone number that is not the card's.
5. **Who reads the yes.** A tap on "כן", or exactly that word, books with no model call. For any other typed answer the model decides, by `summary`.
6. **Code says what happened.** The model cannot return the outcome `booked`; the booked line is written by code after the calendar confirmed, "not known whether it was booked" after a calendar that did not confirm (on the next reply too, if that turn was lost), and "not booked yet" when a card was left open. A model call that fails after a card, a booking or an unknown result leaves code's lines alone. No word lists. What remains is measured in the evals.
7. **The team member** the model names is checked against the pinned team and kept with the proposal only: not on the card, not booked.
8. **Rules do not pile up.** A fault is fixed by a tool or by code, or is reported. The prompt has a word limit that a test holds.

## What is given up, and what still protects the customer

Given up, in v2 only: code no longer reads a typed yes, and no longer checks her own words. If the model answers `approved` to "כן, אבל ביום רביעי", "עדיף בעשר וחצי" (no digits) or "10 PM" (against 10:00), the appointment on the card is booked, against her wish. A question of the model's written without a question mark can stand above the card. The team member it chose is not on the card.
Still true: only values she was shown whole, in the message just before, can be booked; never two for one card; never a slot that is taken, closed or not permitted; "booked" is said only after the calendar confirmed, with the details, so a wrong one is visible at once. Injected text can at worst cause a yes to a card the customer has seen.

On WhatsApp a customer who answers before the card's send is recorded, or after a send that failed or is unknown, is shown the card again instead of being booked (a tap on the card still books). Our clock and the provider's are compared for a part still `sent`: a provider whose clock is behind ours by more than the time she took to answer makes her answer once more.

Also given up: after a booking whose result is unknown (`booking_unconfirmed`), asking again does not finish it. v1's retry reads the event back by its id; in v2 a new proposal of that time reads the event, if it did land, as busy. The customer is never told it was booked, and the calendar reconciler (T331) still sees the event.

## Consequences

Good:

- The approval rests on stored values and event order, the same in every language, instead of 1,660 lines of Hebrew patterns.
- Both agents are compared on the same cases, chats and tables, and the switch can be turned either way in the middle of a chat.

Bad:

- Two agents to keep working until the owner decides; every change to a shared part must leave v1 as it is.
- Who works when is still the model's reading of free text, in both agents: a low rate of errors, not a guarantee.
- Effort high costs more output and time; a turn that looks and proposes makes about three calls of about 2 seconds.
- An act she can write in place of doing is sometimes only written: the booking (now a field code reads) and the handoff (still a tool).
- She may claim a booking in words with no card before it, or announce a summary that is not there (`summary` `none`). Code no longer stops that sentence; the evals count both.

If v2 wins, a later task can delete (lines today): `confirmation.py` 1,194 (`times_named` moves, ADR-037 uses it), `booking_words.py` 468, most of `loop.py` 922, the rules in `prompt.py` 840 (its rendering stays), `configuration.py` 174: about 3,000. Tests: `test_tools_confirmation.py` 1,527, `test_receptionist_booking_words.py` 378, `test_booking_judge_yes_parity.py` 265, `test_receptionist_stream.py` 923, `_rules.py` 427, `_booking_prompt.py` 522, part of `_prompt.py` 501: about 4,000.

## Alternatives considered

- **Keep v1 and add rules.** T343 does this and it helps, but not with refused yeses, and the prompt is at its cap.
- **Buttons only, no typed yes.** Safest, but people type "כן, תודה", and numbered text has no buttons.
- **Keep the yes guard in v2.** It is what refuses real yeses and the largest part of the code; the experiment would not test the idea.
- **A second model call that checks the first.** It removed the 2 wrong names in 96 but lost 2 plain bookings. Not now.
- **A `booking_proposals` table.** Clearer to query; needs a migration and isolation for something one chat reads for one turn.
- **One tool for message, handoff and lead**, as in the prototype. The owner's inbox and permissions tell the three apart.

## Revisit when

The comparison table in T344 is filled and the owner has tried it (replace v1 or remove v2); or a v2 booking against a customer's typed answer is seen in any run; or the rules pass the word limit.

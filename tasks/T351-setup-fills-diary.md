---
id: T351
title: The setup suggests our diary and fills it in from what the owner already told it
group: later
track: full
tags: ai, schema, ui
depends: T350
touches: apps/api/src/aibos_api/modules/diary/, supabase/migrations/, apps/web/, packages/api-contracts/, packages/eval-datasets/, scripts/, pyproject.toml, tests/
status: planned
lane: diary-setup
branch: task/T351-setup-fills-diary
pr:
done:
waits:
spend:
---
# T351: The setup suggests our diary and fills it in

**Approved by the owner, 2026-12-31 11:16 Israel time, with the three recommendations (T351-1 to T351-3).** Source: `docs/plan/booking-service-plan.md` section 3, T351; ADR-046. The `planner` adds steps, files, tests and the review panel.

## Brief

### Goal
An owner with a team finishes the setup, is offered our diary once, and finds staff, days, treatments and rules already filled in, to check and not to type again.

### In scope
1. **The offer**, on the setup's last chapter, made by a fixed rule in code: two or more people in the Brain's team, mode `google`, no earlier "no". It says why (Google means one booking an hour for the whole salon) and that it is a paid extra. "Stay with Google" is one tap, is remembered, and the offer never returns by itself. A link on "חיבורים" opens the draft later.
2. **The draft.** Code copies what is known: names, treatments with their lengths, the template that fits the business's category. One model call (Haiku, through `LLMPort`) reads the approved free text of the Brain only: each person's specialties and notes, and the cancellation policy. It returns typed days, hours, treatments and a cancel limit, each with the words it came from. Code checks the words and the values.
3. **The check screen** (demo screen 3): every item says where it came from (the setup, the template). An item the model read stands beside the owner's words, marked "to check", with "right" and "fix". A person who takes no customers can be left out.
4. **Confirming** writes staff, hours, treatments and rules through the diary's own services, in one transaction. Until then nothing in the diary changes. The owner can discard the draft.
5. **One additive migration:** a place for the draft with its marks, and for the remembered "no".

### Out of scope
The price and the bill (T355); switching a salon that already has bookings (T354); moving or cancelling by customers (T353); turning a one-time holiday in a note into time off (it is shown, not filled in); any change to the interview's prompts or questions. Where our diary cannot be switched on (outside the local setup, until T355), the offer does not show.

### Acceptance criteria
1. A salon with two or more people gets the offer once. One person, or none: no offer. After a "no", a reload, a new sign-in or a return to the setup shows none.
2. The model writes nothing to the diary. Before the owner confirms, no staff, hours or rule row exists; output that fails validation, or whose words are not in the source text, is dropped and the item is left empty.
3. "עובדת ב׳, ד׳ ו-ה׳" becomes those three days, beside those words, marked "to check".
4. What nobody said is empty and marked "to check". It is never guessed.
5. While an item is "to check", confirming the draft and switching to our diary are both refused by the server, and the screen names the items. Discarding the draft lifts it.
6. Confirming never overwrites a person, an hour, a length or a rule the owner already set, and says what it added. Confirming twice adds nothing twice.
7. If the model fails or the spend limit is reached, the draft opens with what code knows, and says the rest must be filled in by hand.
8. Instructions written inside a note or a policy change nothing outside that item's own typed value.
9. Owners and administrators decide; operators and viewers do not. No other business can read or change a draft. No note text is in a log or an audit event.
10. Hebrew, right to left, at 390 and 1280 px, by keyboard; loading, empty and error states.
11. The interview's prompts are unchanged and its recorded conversations replay unchanged. A new small set for reading the notes passes its mark on Haiku.
12. The migration only adds; CI is green.

### What waits for what
- All of it can be built, reviewed and run in CI before #211 (T352) merges. #211 changes no file of `onboarding/`; both change `diary/staff.py`, `diary/models.py`, the message files, the contracts and the evals script.
- Only after #211: bringing `main` in, applying the migration on the Mac, merging.
- **Guarded:** `pyproject.toml` (the diary module may call the model port) and the isolation tests' `conftest.py`. A session that did not build it reads and merges it.
- **Paid runs:** at most 0.30 USD, Haiku. On 2026-12-31 the last seven days hold 3.14 of 5.00 USD, and T352 may use up to 1.50.

---
id: T370
title: The setup agent stays useful after publishing: tell it what changed, and see which details it did not record
group: upgrades
track: full
tags: ai, ui, schema
depends: T364, T365
touches: `apps/api` (onboarding), `apps/web`, `supabase/migrations`, `tests`
status: review
lane:
branch: task/T370-setup-after-publish
pr:
done:
waits:
spend:
---
# T370 — The setup stays useful after publishing

Number 11 of 12 in the order of T360 to T371 (owner, 2026-12-31).

## Brief

### Goal
After the first publish the owner still tells the setup agent what changed ("we now close at 18:00"), and sees by name what it did not record.

### What the code does today
- The API takes a message in every chapter. In `review` and `ready` a turn extracts and writes as anywhere, has no candidate and so makes no reply
  call: it ends `chapter_done` (`interview.py`, `status.candidates_of`; v2 the same). Only the screen hides the message box (`setup-screen.tsx`, `composing`).
- A turn stores how many details were refused (`onboarding_messages.refused`), not which. A detail the owner was unsure of is dropped and not counted.
- The Brain has weekly hours and special days, and no start date for a lasting change.

### In scope
1. **The message box** in `review` and `ready`; and, once a version is live, in every chapter except `sources`, also when nothing is left to ask there.
   Before the first publish the asking chapters stay as they are.
2. **The reply there is a fixed line of the screen**, by what the rows say: recorded or suggested (customers see it only after "פרסום", with the link),
   or nothing recorded. No model text; no prompt, schema of the model's output or tool changes.
3. **The details not recorded, by name**: `said.plan` and the write return, for each, the kind, the entry's name or weekday, the fields, and a reason code:
   `unsure` (hedged) or `unclear` (could not be read, or the write refused it). Stored with the turn and drawn in the echo, each with the link to its
   section of "מוח עסקי". `refused` keeps its meaning. An old turn, with a count only, keeps today's line.
4. **One migration**: a nullable `jsonb` column on `onboarding_messages`, bounded by checks (an array, at most 50, a size cap, only on an ending row). No
   data changed, no new table, policy or grant beyond what the insert needs.
5. **A lasting change that starts later** ("מהחודש הבא", "החל מ-1.2", "from next month"): a closed list of phrases in code. A fact whose own sentence has
   one is not recorded as true now: it waits as a suggestion with the owner's words. "החל מ-90" (a price) is not one. A one-off date is T364's.

### Out of scope
Changing the live version from a chat; storing a start date or publishing on a date; prompt changes; a free conversation after publishing.

### Steps
1. Migration, model of the item, `said`/`interview`/`agent`/`messages`, contracts. 2. The later-start rule. 3. The screen. 4. The browser test.

### Acceptance criteria
1. With a live version, a message in `ready` that changes an hour writes the draft; the live snapshot is the same until the next publish.
2. That change has its undo in the chat, and after it the Brain is as before.
3. "פן נראה לי 90" and a value that cannot be read are each listed by name with the reason and a link, live and after a reload; a turn from before the
   migration shows its count.
4. "מהחודש הבא סוגרים ב-18:00" writes no hours and leaves a suggestion whose quote is the message; "החל מ-90" still records a price from 90.
5. An operator and a viewer see no message box in any chapter, and the API refuses their message (403, as today).
6. A message with nothing in it says that nothing was recorded; a failed turn keeps its retry.
7. A member of another business reads none of the new column's rows (tenant isolation).
8. Before the first publish the asking chapters behave as today (their tests unchanged). Hebrew and English, 375 and 1440 px, keyboard.

### Files likely touched
`supabase/migrations/`, `modules/onboarding/{said,interview,agent,messages,inferred}.py`, `packages/api-contracts`,
`apps/web/src/setup/{view,state}.ts`, `components/{setup-screen,setup-parts}.tsx`, `messages/{he,en}.json`, `tests/{integration,tenant-isolation,e2e}`.

### Tests
Unit: `said` (each reason, the phrases, the price exception), the web's view and echo. Integration: the turn in `ready` in v1 and v2 with a scripted model,
the stored items, undo, live snapshot unchanged, the column's checks. Isolation: the matrix. One browser test for 1 to 3.

### Review panel
`reviewer`; `qa-reviewer` (schema, ai); `security-reviewer` (the new column holds the owner's words); `ux-reviewer` (screens); then `verifier`.

### Risks, invariants and what to read first
- Names come from the model's output: shown as text only, clipped, never a link target. The link is chosen by kind, in code.
- Nothing is said to be recorded unless a row says so. The recorded cassettes must replay unchanged.
- Builds on T364 (same files): start from `main` after it is merged, and read what it did with dated hours first.
- The migration needs the shared database slot and the Mac (`land` step 6).

### Questions for the owner
Asked in the thread on 2026-12-31, before building: inbox T370-1 and T370-2.

### Owner approval
Needed: yes (`schema`). Given on: 2026-12-31, 22:09 UTC, by the card in the thread (T370-1), the migration and the merge from the Mac included.

**Paid runs:** none before the merge, because no prompt changes. After it, one `interview` run on GitHub (`evals.yml`, Haiku), cap 0.20 USD.

## Build log — written by `builder`
Built by the orchestrator in the project thread (no separate `planner` or `builder` agent; the panel is fresh).
- Migration `20270101024500_onboarding_left_out.sql`: `onboarding_messages.left_out`, nullable, checked for shape, size and row kind. No grant or policy changes.
- `onboarding/left_out.py` (the item), `said.py`, `one_off.py`, `inferred.py`, `interview.py`, `agent.py`: each detail dropped or refused leaves its kind, name, fields
  and reason. `refused` counts as before; an unsure detail is listed and not counted. No value is stored: the owner's message is above the list.
- `onboarding/later.py`: a closed list of phrases decides what starts later; such a fact goes to `proposals.suggest` with the owner's words. `confirm.py` does not
  offer it for a bare "כן". A none that starts later, or a suggestion that cannot be made, is listed with the reason `later`.
- Screen: the box by `alwaysOpen`, the line by `closingLine` (`setup/view.ts`), the list and the line in `components/setup-after.tsx`.
- Two choices of the builder: once live, the chat of the last chapter stands above its cards; a line about a change made before the live version says "recorded" only.
- No prompt, output schema or tool changed; the cassettes replay unchanged.
- Not done: "בחודש הבא" (in, not from) is not read as a start; a suggestion over the cap of open ones, or one that already waits, is still silent.
- Run here: API unit tests 7,954 passed; interview integration files passed; web 6,005 passed; the setup browser specs (one line of `setup.spec.ts` expected no
  message box in בדיקה, which the brief changes). Pictures: `tasks/evidence/T370/`.

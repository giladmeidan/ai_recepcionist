---
id: T349
title: Run the day from the app: see the diary, add, block, move, cancel and mark a no-show
group: later
track: fast
tags: ui
depends: T348
touches: apps/web/, tests/e2e/diary.spec.ts, docs/design/README.md, tasks/BEFORE_PILOT.md
status: building
lane: diary-screens
branch: task/T349-diary-day
pr:
done:
waits:
spend:
---
# T349: The diary

## Brief (written by the orchestrator)

### Goal
The owner runs the salon's day from the app: who comes, to whom and when, and changes it by hand. Second screen of the booking diary add-on
(`docs/plan/booking-service-plan.md` section 3; ADR-046). Built on T348's branch; it merges after T347 and T348.

### In scope
1. **"יומן"** at `/businesses/<id>/diary?day=YYYY-MM-DD` (default today, in the business's zone; a bad value is today). Previous day, next day, today, and
   a date field. From `md`: a column per person who is active or has an appointment that day, with an hour grid, breaks, hours not worked and time off drawn as "not free". Below
   it: a week strip, a filter by person and a list by time. The number of appointments. Cancelled ones are not in the grid but in a closed list under it; a no-show is
   marked. A date the Brain marks closed is said. Nobody in the staff yet: a link to "צוות".
2. **One appointment** (dialog): treatment, when, with whom, customer, phone (a `tel:` link). **Move** (day, person, free time), **cancel**, **no-show** and taking
   that mark back (only once the time started). Move and cancel ask first, naming old and new.
3. **Add by hand**: customer, phone, treatment, person or "whoever is free", day, then only free times (`GET /free-times`, `for_customer=false`). With "whoever is free" the
   screen names the person it chose (of those free then, the one with the fewest appointments that day). A treatment with no length cannot be chosen, and says why.
4. **Block time**: part of a day, for one person or everyone, through T348's time-off review (the booked appointments in it are listed first). Owner and administrator only,
   as the API. A block of a part of a day also reads right on "צוות" and can be removed there and here.
5. Everywhere a change is made: the customer was **not** told, and has to be told by the owner. No message is sent (T353).
6. "יומן" in the sidebar's "תפעול יומי", shown like "צוות" (mode `own`). With mode `google` the page says that the business books through Google and offers no control.
   T348's lists of affected appointments link to that day in the diary.

### Out of scope
A week view, drag and drop, booking outside the free times, reasons or notes, who booked it (the API does not say yet, T352), messages to customers, any API or schema change.

### Acceptance criteria
1. A phone appointment is added in one form and is in the day at once, with no reload, at 390 and 1280 px.
2. The time was taken meanwhile (`time_taken`, `time_not_free`): the owner is told, what was typed stays, and the times are read again.
3. A lost answer (503 or none): it is said that it may or may not have been saved; sending the same details again makes no second one (same `request_key`); any edit makes a
   new key; closing reads the day again.
4. Move and cancel ask first; a refused move leaves the old time, and says so. A cancelled time is free again.
5. Every time is in the business's zone, whatever the browser's zone, also on the two days the clock changes and for an appointment over midnight.
6. An operator adds, moves, cancels and marks, but has no block control; a viewer only reads. The API's refusals (403, 404, 409 states, 422 phone, 429) have words, a refused field is focused.
7. Keyboard and screen reader: the grid is a list per person with the times in words, dialogs give focus back; right to left with no sideways page scroll (many people scroll inside the grid).
8. Empty day, load error with a retry, and pending states exist. All strings in `he` and `en`. No customer name or phone in a log or an address.

### Files likely touched
- `apps/web/src/app/[locale]/businesses/[id]/diary/page.tsx`, new `components/diary-*.tsx`, `src/api/diary.ts`, `src/business/diary-*.ts`, `load.ts`, `sections.ts`, `sidebar-items.tsx`, T348's components
- `apps/web/messages/{he,en}.json`, tests beside them, `tests/e2e/diary.spec.ts`, `docs/design/README.md` (one row), `tasks/BEFORE_PILOT.md` (one line, below)

### Tests
Failing first. Unit: the day's layout (minutes to position, clock changes, midnight, overlaps), who is free with the fewest, the key's life, each refusal, roles, mode. One browser
test on the real API: add, add on a time taken meanwhile, move, cancel, no-show, block; operator controls in a unit test.

### Risks and what to read first
`.claude/rules/web.md`, `docs/design-system.md`, T348's code and its Review (the same mistakes: stale fields under a review, a lost answer), `modules/diary/{router,models,appointments}.py`.
Demo screens: `tasks/evidence/T349/demo-*.png` (layout only; its "booked by" marks, notes and week view are out). `free-times` counts the appointment being moved as busy, so a move to
a time that overlaps itself is not offered: say nothing, add one line to `BEFORE_PILOT.md` (trigger: T353). An appointment whose treatment is gone or has no length has no free
times: the move says to cancel it and add a new one. T344 owns the receptionist's code: do not touch it.

### Questions for the owner
None that stop the work ("the customer was not told": agreed on 2026-12-30). The Hebrew is a draft (T349-1).

## Build log

**Built.** "יומן" at `/businesses/<id>/diary?day=` (grid per person from `md`; week strip, filter and list below it), the appointment dialog (move,
cancel, no-show and back), adding by hand, blocking a part of a day through T348's review, the day's blocks with removal, the sidebar entry. No API,
schema or Python change.

**Decisions.**
- The grid is measured in real minutes, so a skipped hour has no room and a repeated one has two.
- "Not told, tell them yourself" is said after add, move, cancel and block, not after a no-show mark.
- The key is kept per set of details for one opening of the form. Closing after a lost answer reads the day.
- T348's review is now `ReviewedTimeOff` (whole days or a part of one); its lists link to the day (in a new tab before the save).

**Outside "Files likely touched".** `api/call.ts`: the diary's four 409 codes come through as refusals, and a write may have two success statuses (add: 201 or 200).

**Commands** (cloud machine, final code).
- `make lint`, `make typecheck`, `make imports`: exit 0; import contracts 27 kept, 0 broken.
- `vitest run`: `apps/web` 181 files, 5237 passed; `packages/ui` 17 files, 279 passed.
- `E2E_WORKERS=1 make e2e E2E_ARGS='--trace off diary.spec.ts diary-staff.spec.ts'`: 2 passed.
- Not run: `make integration`, `make tenant-isolation` (no Python changed), the other browser specs (CI).

**Not verified.** Operator and viewer, 403 and 429, and the two clock-change days are shown by unit tests only, not in the browser. A lost answer was
tried in the browser for add only. On the night the clocks go back, two free times can read the same (01:30 twice). The Hebrew is a draft (T349-1).

Screenshots: `tasks/evidence/T349/diary-{day,appointment,add,move-confirm}-he-{390,1280}.png` (date fields show month first: the test browser's locale).

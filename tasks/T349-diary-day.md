---
id: T349
title: Run the day from the app: see the diary, add, block, move, cancel and mark a no-show
group: later
track: fast
tags: ui
depends: T348
touches: apps/web/, tests/e2e/diary.spec.ts, docs/design/README.md, tasks/BEFORE_PILOT.md
status: done
lane: diary-screens
branch: task/T349-diary-day
pr: 208
done: 2026-12-31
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

**Fix pass** (all six, and the phone's button stack; T347 merged). Commands on the final code: `make lint`, `make typecheck` exit 0; `vitest run` 181 files,
5247 passed; the two browser specs, 2 passed. A longer appointment moved to a time whose extra is not a whole step may be offered fewer times than are free.
An assertion of `diary.spec.ts` was wrong (14:30 is free beside a 15:00 booking) and passed only while the times were loading: corrected.

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/web/src/components/diary-appointment.tsx:78` (`useFreeTimes` of the move) | The move offers the free starts for the treatment's length **now**, but the API keeps the appointment's own length (`move_appointment`: `end = starts_at + (before.ends_at - before.starts_at)`). When the appointment is longer than the treatment is today, times are offered that are always refused, with a false reason ("נתפסה בינתיים" / "כבר לא פנויה"), and the re-read offers the same times again. | Book a 60-minute appointment, then set the treatment to 30 minutes. Person works 09:00 to 13:00, another appointment 11:00 to 12:00: run on `diary/free.py`, 10:15 and 10:30 are offered and refused `time_taken`, 12:15 and 12:30 are offered and refused `time_not_free`. Fix with no API change: when the appointment is longer than the treatment, keep a start only if the read starts, each with the treatment's length, cover the whole appointment without a hole; with a unit test. | fixed in 7d492a6 |
| 2 | minor | `apps/web/src/components/diary-add.tsx:99-109` | After a lost answer that did save, an edit (a corrected phone) makes a new key, so the API answers `time_taken` because of the owner's own first try. The form says someone took the time and to choose another: doing so makes the second appointment AC 3 is there to prevent. | Lose the answer of an add as `diary.spec.ts` does, change the phone, save: "השעה הזו נתפסה בינתיים. בחרו שעה אחרת." When `unanswered` is set, `time_taken` should say that it may be the appointment just sent and to check the diary first. | fixed in 7d492a6 |
| 3 | minor | `apps/web/src/components/diary-problem.tsx:28`, used by `diary-appointment.tsx:110` | Taking a no-show mark back when the time was booked again answers `time_taken` (the exclusion constraint counts booked ones), and the dialog says "choose another time", which it has no field for. | Mark a 10:00 appointment as a no-show, book someone else at 10:00 with the same person, open the first and press "הסרת סימון אי-ההגעה". It needs words of its own: another appointment is booked in this time, so the mark stays. | fixed in 7d492a6 |
| 4 | minor | `apps/web/src/components/diary-screen.tsx:217` | "היום" links to the `today` the page was drawn with. On a diary left open overnight, the usual use at a desk, it opens yesterday. | Leave the page open past the business's midnight, press "היום": the address gets yesterday's date; only a second press is right. Link to `/diary` with no `day`: the server decides. | fixed in 6c7be3a |
| 5 | minor | `apps/web/src/components/diary-block.tsx:194-207`, `messages/he.json` (`Diary.timeOff.removeTitle`, `removeLabel`, `results.removed`) | A block of an hour and a half is removed with the words of days off: "להסיר את ימי ההיעדרות?", then "ימי ההיעדרות הוסרו." The brief asks that a part-day block reads right here and on "צוות"; the entry's times do, its removal does not. English "time off" is fine. | Block 17:00 to 18:30, press "הסרה" under the day. | fixed in 6c7be3a |
| 6 | minor | `apps/web/src/components/diary-add.tsx:145`, `diary-appointment.tsx:123`, `diary-block.tsx:67` | "Closing reads the day again" (AC 3) has no test: `diary-screen.test.tsx` mocks `refresh` and never asserts it, and the browser test always sends again instead of closing. | Delete the `if (unanswered.current) router.refresh()` lines: every test still passes. One step in `diary.spec.ts` covers it: lose an answer, close, see the appointment in the grid with no reload. | fixed in 6c7be3a |

Read and run: the whole diff against T348's branch, the diary API, both locale files and five of the eight screenshots; finding 1 was run on
`free_starts` and `reasons`. The other test files were read, not run (CI). Findings 2 to 6 come from reading the code, not from a browser. Right to
left, strings in `he` and `en`, the empty, loading and error states, roles, the Google mode, logs and addresses: nothing further found.

Verdict: changes needed (1 major, 5 minor).

---

## Outcome — written by the orchestrator

- Pull request: #208, 2026-12-31. Works now, when the business books in our diary: "יומן" (the day per person on a computer, a list on a phone), adding by hand at
  a free time, moving, cancelling, a no-show and taking it back, blocking part of a day. No model call, nothing spent.
- To try it on the Mac: as T348 (the migration of T347, `make start`, the switch on "חיבורים"), add people in "צוות", then "יומן".
- Not done: messages to customers (T353; the screen says they were not told), a week view, booking outside the free times.
- Added to `BEFORE_PILOT.md`: a move does not offer a time that overlaps the appointment's own (T353).
- Hebrew to read: T349-1. Docs changed: `docs/design/README.md`.

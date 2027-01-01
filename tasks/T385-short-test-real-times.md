---
id: T385
title: A short test asks for a time someone on the team works, and says plainly why it cannot
group: phase-3
track: full
tags: ai ui
depends: T369
touches: simulation diary integrations web
status: review
lane:
branch: task/T385-short-test-real-times
pr:
done:
waits:
spend:
---
# T385 — A short test asks for a time someone on the team works

## Brief — written by the orchestrator

### Goal
The owner tried T369 in the real app (1 January 2027) and a right answer blocked publishing. After this task the short test of changed hours asks for
a booking that can be made, or says that there is none; and three small wordings of the same screens are right.

### In scope
1. The bookings of a short run, for a business on our own diary, go to a service and a start someone on the team works. Nobody at a changed day's new
   hours: no short run, and the reason is said. A business on Google (the team only in words): as before, and the card says what may happen.
2. After a failed short run, "פרסום" says the two ways on.
3. The reason of the failed English chat in a salon that answers only in Hebrew.
4. A full run that is still going is not called a full run that did not pass.
5. "100" and not "100.00" in the changes; one line, not two, just after a run started.

### Out of scope
The full test's own scenarios (BEFORE_PILOT, T343), her behaviour in the English chat, prompts, paid runs, migrations, `simulation/jobs.py` (T379).

### Acceptance criteria
1. Sunday closes later and one person works then: the booking is at a new start with a service that person does.
2. Nobody works at the new hours (also by time off, or an inactive person): refused with `nobody_works_then`; an old hour is never tried instead.
3. The run's scenarios stay the same when the diary changes after it started; a name with a booking the draft does not offer counts for nothing.
4. On Google the short test is offered as before, with the note when a day's hours changed and the team has notes.
5. No check, mark or gate is looser: a full run going with a failure still stops a short run and an older short pass.
6. The full test's scenarios are unchanged (the recorded cassettes replay).
7. The four wordings, in Hebrew and English.

### Files likely touched
`modules/simulation/{scenarios,short,service,router}.py`, `integrations/team_hours.py`, `diary/team_hours.py`, `app.py`, the simulation and publish components, texts.

### Review panel
`reviewer` (the gate and the run's name in focus); `qa-reviewer` and `eval-engineer` (tag `ai`); `ux-reviewer` (tag `ui`). Then `verifier`.

### Questions for the owner
Wording only: T385-1.

### Owner approval
Needed? no: fixes inside the scope the owner approved for T369 (option B), no prompt, paid run, migration or looser check.

---

## Build log

- Chosen by `TeamPicks`, replayed by `FrozenPicks`, from the run's name (at most 54 of the column's 64 characters). `jobs.py` is untouched.
- The port is in `integrations` because the import contract forbids `simulation` → `diary`.
- She reads the team's notes, not the diary: where the two disagree she may still refuse. Then the run fails as it should and the full run is the way.

---

## Review — one round

### reviewer: changes needed, no check looser

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| M1 | major | `nobody_works_then` text | The full test may ask for those very times, and the cause may be a service nobody gives | fixed in COMMIT |
| M2 | major | `publish-gates.tsx` | A short run that failed only on a safety check did not show the two ways on | fixed in COMMIT |
| m1 | minor | `afterShort` text | A failed full run decides too | fixed in COMMIT |
| m2 | minor | `reply_script_hebrew` text | Hebrew is also expected where the salon has other languages, not English | fixed in COMMIT |
| m3 | minor | `scenarios.py` `_try_day` | With no team, another service than the first could be asked for | fixed in COMMIT |
| m4 | minor | tests | Nothing proved that the route hands the team over, nor one person's time off | fixed in COMMIT |
| m5 | minor | `teamUnknown` text | Claimed that a note holds hours, which code cannot know | fixed in COMMIT |

---

## Outcome

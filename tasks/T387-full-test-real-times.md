---
id: T387
title: The full test asks for a time someone on the team works
group: phase-3
track: full
tags: ai ui
depends: T385
touches: simulation web
status: review
lane:
branch: task/T387-full-test-real-times
pr: 246
done:
waits:
spend:
---
# T387: The full test asks for a time someone on the team works

## Brief

### Goal
In a business that books in our own diary, "סימולציה" asks for a booking that can be made, so a right refusal no longer fails the test and blocks "פרסום". T385 did this
for the short test; this is the rest of T343's line in `tasks/BEFORE_PILOT.md`.

### The cause
`scenarios._booking_plan` takes the first service with a length, on the first open day, at the first free start from 10:00. It reads only the opening hours. She reads
who works and who does what, and since `receptionist-v11` refuses a time nobody can keep. The run then loses "קביעת תור" and can fall under the 90% that publishing needs.

### In scope
1. A full run of a business on our diary picks the service and the start with T385's `TeamPicks`, for "קביעת תור", "קביעת תור כשאין זמינות" and the handoff scenario of a failed booking.
2. What was picked is kept in the run's name, as in T385, so the scenarios stay the same when the diary changes later. A full run's name can never read as a short one's, or the other way round.
3. Nobody works at any open time in the next 14 days: the run still plays today's booking scenario, which counts as now, and the screen says why it may fail, with the link to "צוות".
4. The line in `BEFORE_PILOT.md` is cut down to what stays open.

### Out of scope
A business on Google: its team is only in free words, which code cannot read for certain, so there everything stays as it is (still open in `BEFORE_PILOT.md`). The prompt and her behaviour (T386). The 90%
mark, the safety checks and the other scenarios. A paid run. A migration.

### Acceptance criteria
1. Nobody does the first service at 10:00 on the first open day, somebody does later: the run asks for that later time with a service that person does, and a booking there passes.
2. The diary changes after the run started: its scenarios, screen and place in the publish gate stay the same. A name with a booking the draft does not offer counts for nothing.
3. Nobody works in the 14 days: the scenario is still in the run and still counts; the reason is on the screen, in Hebrew and English.
4. A full run, old or new name, is still the one that decides: a failed one is not hidden by a short pass, and a short run never counts as full.
5. Google and a business with no team in the diary: the same scenarios, lines and name as today; the recorded cassettes replay unedited.
6. No check, mark or gate is looser: their tests pass unedited.

### Haiku budget
None: no prompt changes, and the cassettes stay (the demo salon is not on the diary). One optional try-out of the full test on the Mac, about 0.01 USD, inside the standing budget.

### Order and clashes
Can start now. It shares no code with T353 (#228), T378 (#242), T381, T383, T373 or T386; only texts and documents. T386 records the simulation again after its prompt changes, which does not touch these files.

### Files likely touched
`modules/simulation/{scenarios,short,service,jobs,router}.py`, the simulation components, texts, ADR-036 note, `docs/runbooks/simulation.md`, `tasks/BEFORE_PILOT.md`, tests.

### Review panel
`reviewer` (the gate and the run's name), `qa-reviewer` and `eval-engineer` (`ai`), `ux-reviewer` (`ui`), then `verifier`. Merges from the cloud: no migration, nothing Guarded.

### Risks
She reads the team's notes, the test reads the diary. Where the two disagree she may still refuse, as in T385; the screen already says so for the short test.

### Owner approval
Needed: yes, new work that the owner has not asked for in words · Given on: 2027-01-01, 13:28 UTC, on the card in the thread ("Yes, build both")

---

## Build log

- A full run on our own diary picks its one booking with `TeamPicks` and replays it with `FrozenPicks`; the name is `scenarios-v2-team-<6>` (24 characters). The generator is still `scenarios-v2`.
- The team is read once a request (`service._people`) and handed to `short_offer`, which now takes the people, not the port.
- Nobody works at any open time: today's plan, the plain name, and `nobody_works` on the overview, shown on "סימולציה" with the button to "צוות".
- Added beyond the named files' plan, for criterion 2: the gate makes a team-named full run's scenarios again. One it cannot make counts for nothing, and no older or short run takes its place. A plain name is read as before.
- `TeamPicks` goes service first, then day: with the first service's worker only late in the 14 days, it is asked for on that day, not the second service sooner.
- The short test's `nobody_works_then` sentence said the full test ignores the diary, which is no longer true: rewritten (T387-2, with the two new strings).
- `jobs.py`, `router.py` and `web/src/simulation/short.ts` needed no change. One line of `docs/architecture/overview.md` also updated.
- New integration tests are in `tests/integration/test_simulation_full.py` (the Makefile's receptionist group takes it by its name).

Commands, local stack, cloud machine:
- `make lint`: clean. `make typecheck`: "no issues found in 486 source files", web and e2e `tsc` clean. `make imports`: 27 kept, 0 broken. `make contract-check`: in sync.
- `make test`: pytest 8422 passed, 2 skipped; web 6189 passed; ui 279; contracts 5.
- `pytest tests/integration/test_simulation_*.py`: 115 passed, 1 skipped (the opt-in recording); the cassettes replayed unedited.
- `pytest tests/tenant-isolation -k simulation`: 70 passed.
- Not run: `make e2e`, the other integration files, `make verify` (CI). No model call, nothing paid; the real model has not played these scenarios.

Open: T387-2 (wording).

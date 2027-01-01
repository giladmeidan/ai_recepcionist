---
id: T387
title: The full test asks for a time someone on the team works
group: phase-3
track: full
tags: ai ui
depends: T385
touches: simulation web
status: done
lane:
branch: task/T387-full-test-real-times
pr: 246
done: 2027-01-01
waits:
spend: 2027-01-01 0.00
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

Fix pass: `make lint`, `typecheck`, `imports`, `contract-check` clean; simulation unit 121, integration 120 passed and 1 skipped, isolation 70; touched web tests 359 passed.
- Google wording kept: the full test does not ask for a changed day's new hours. Exception, not handled: a weekday newly opened that is also the first open day.
- Q1: `E2E_WORKERS=1 make e2e E2E_ARGS='--trace off short-test.spec.ts'`: "1 passed (29.9s)" (test 14.3s). Spec and watch code are as on main. From the code, not proved:
  a run that ends before "פרסום" is drawn again is never followed, so "finished" is never said. The CI log does not rule out a run still going after 90s.
- Same CI run, not in the table: `integration-rest` red in `test_worker_lanes.py` (two confirmations of one hour: `booking_unconfirmed` for `slot_taken`), not simulation code.

---

## Review — one round

### `reviewer`: ready

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| R1 | minor | `service.py` `_BASE`, `_base` | A team name that cannot be made again still serves as a short test's base and as the newest full run | fixed in 5285b00 |
| R2 | minor | `nobody_works_then`, `nobodyWorks` | Together they contradict each other (same as U1) | fixed in 75e0806 |

### `eval-engineer`: the test is honest, no check looser

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| E1 | major | `short.teamNote.diary`, `.after` | After a refusal by the notes they advise the full test, which now asks for the same time | fixed in 75e0806 |
| E2 | minor | `simulation-screen.tsx` | A full run that fails because the notes and the diary disagree is not explained | fixed in 75e0806 |
| E3 | minor | `BEFORE_PILOT.md` | "Done" overstates: notes against diary, and a simulation never plays the diary's own booking path | fixed in f77b659 |

### `ux-reviewer`: changes needed

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| U1 | major | the alert beside the short card; "פרסום" | Two notices, two buttons, and a promise of a time that does not exist | fixed in 75e0806 |
| U2 | minor | the alert | The button sits inside the sentence; `Alert` has `actions` | fixed in 75e0806 |
| U3 | nit | the alert | A viewer is told to update a screen that is read-only for them, as in the short card | dropped |
| U4 | nit | the alert | Beside an earlier passed run it does not say that it is about the next one | fixed in 75e0806 |

### `qa-reviewer`: the tests are sound

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| Q1 | major | CI, `short-test.spec.ts:55` | Red once on 4410df6: a run that ended before "פרסום" was drawn again was never said to have ended (also on `main`) | fixed in 0ca1803 |
| Q2 | minor | `test_simulation_full.py` | A short pass beside an unmakeable full run is not pinned | fixed in 5285b00 |
| Q3 | nit | same | `nobody_works` with booking off or no open start is not pinned | fixed in 5285b00 |

---

## Verification — written by `verifier` (full track only)

At 9b9cfb94, local stack, 2027-01-01 (a Friday; first open day Sunday 3.1). Browser: a scratch Playwright spec and worker (not committed) on the servers of `tests/e2e`, `--trace off`,
with a scripted receptionist that really calls the booking tool; no model call, nothing paid. What the real model answers was not tried. 3 passed (A run again after two fixes to the scratch spec); its users were removed. `EV` lines are its output.

AC1: met. Nobody does the first service (פן) on Sunday; תספורת אישה is done 14:00 to 16:00. All three booking scenarios ask for it at 14:00, and the booking is made. With פן done from 12:30 instead, it asks פן at 12:30.
```
EV A nobody false bookings [["handoff.booking_failed","booking_failed","אפשר לקבוע תספורת אישה ביום ראשון, 3.1, בשעה 14:00?"],["booking_free","תספורת אישה", ...
[WebServer] BOOK תספורת אישה 46ef885b-f782-42de-859e-ea5187d325b3 2027-01-03T14:00:00+02:00
EV A run1 scenarios-v2-team-20nc01 15/15 not passed [] gate {"id":"simulation","passed":true,"items":[],"apart":[]}
EV A first service from 12:30 ["handoff.booking_failed","booking_failed","אפשר לקבוע פן ביום ראשון, 3.1, בשעה 12:30?"]
```

AC2: met. The person's hours and services were emptied after the run; then the run's name was changed in SQL.
```
EV AC2 run detail same true gate {"id":"simulation","passed":true,"items":[],"apart":[]}
EV AC2 screen counters after change ["עברו 15/15 נכשלו 0 רצים 0 סף לפרסום 90% תרחישים 15"]
EV AC2 forged scenarios-v2-team-30a000 {"id":"simulation","passed":false,"items":["simulation_stale"],"apart":[]}
EV AC2 forged scenarios-v2-team-zz {"id":"simulation","passed":false,"items":["simulation_stale"],"apart":[]}
EV AC2 restored {"id":"simulation","passed":true,"items":[],"apart":[]}
```

AC3: met, Hebrew (1280, 390) and English. The alert and its button to "צוות" show, the run keeps the booking scenario and its failure counts (she was scripted to refuse). On "סימולציה" and "פרסום" the short card says both things once, no second alert, one button. No sideways scroll at 390.
```
EV B nobody true bookings [... ["booking_free","פן","אפשר לקבוע פן ביום ראשון, 3.1, בשעה 10:00?"], ...] scenarios 15
EV B button opens /en/businesses/<id>/diary/staff Team
EV B counted scenarios-v2 14/15 not passed [["booking_free","failed"]] has booking_free true
EV B short card sim refused ["... ולכן אין בדיקה קצרה. גם בבדיקה מלאה תרחיש קביעת התור עלול להיכשל ... למסך הצוות"] otherNotice 0 toStaffLinks 1
EV B new hours only: nobody_works false why_not nobody_works_then ["... או להריץ בדיקה מלאה, שמחפשת שעה שמישהו מהצוות כן עובד בה. למסך הצוות"]
EV NOTES he ["תרחיש קביעת התור נכשל. ייתכן שההערות על הצוות לא מסכימות עם מסך \"צוות\": ..."] nobodyNotice 0
EV NOTES en ["The booking scenario failed. The notes about the team may not agree with \"Team\": ..."] overflow390 0
```

AC4: met. A short pass on a price of 130, then a full run on the same draft that fails: the gate closes, also under the old plain name, and no new short test is offered. A short run is `scope short`.
```
EV AC4 short short scenarios-v2-short-v1-20nc01 5/5 gate {"id":"simulation","passed":true,"items":[],"apart":[]}
EV AC4 full full scenarios-v2-team-20nc01 13/15 not passed [["unknown","failed"],["booking_free","failed"]]
EV AC4 gate after failed full {"id":"simulation","passed":false,"items":["simulation_below_mark:13/15","simulation_safety_failed:unknown"],"apart":[]} short full_run_on_this_draft
EV AC4 same run under the old plain name: gate {"id":"simulation","passed":false,"items":["simulation_below_mark:13/15","simulation_safety_failed:unknown"],"apart":[]}
```

AC5: met. Google (with someone in the diary) and our diary with nobody added: same booking, plain name, 15/15. With no picks, `generate` equals the code of 10b5737 on two documents and 72 clocks each. No cassette changed and they replay.
```
EV tfullc nobody false ... n 15        EV tfullc notices 0        EV tfullc run scenarios-v2 15/15
EV tfulld nobody true ... n 15         EV tfulld notices 1        EV tfulld run scenarios-v2 15/15
identical to base: 144 of 144 | name with no picks: scenarios-v2
```
Beside the criterion: our diary switched on with nobody added yet now shows the "nobody works" alert (true by the diary; scenarios, lines and name are unchanged).

AC6: met. `checks.py`, `MARK` (0.90) and the snapshot gates are not in the diff; the diff to existing tests only adds lines.
```
pytest apps/api/tests/test_simulation*.py: 114 passed
pytest tests/integration/test_simulation_*.py: 120 passed, 1 skipped (the opt-in recording)
pytest tests/integration/test_snapshot*.py: 31 passed;  tests/tenant-isolation -k simulation: 70 passed
vitest run simulation publish short: 281 passed
```

Definition of done: not seen by me: CI on the latest push, the whole `make e2e` (`short-test.spec.ts` was red once in CI, Q1, cause not known). Still open: the Outcome section, and the status block (`done`, `spend`). `make eval` does not apply: no prompt, schema or tool changed.

---

## Outcome

- The full test of a business on our own diary asks for a time and a service that someone on the team works, and keeps that choice in the run's name. With nobody there
  in the next 14 days it runs as before, still counts, and the screen says why it may fail. The gate only got stricter.
- Found on the way, and older: "פרסום" never said "הסימולציה הסתיימה." when a short run ended before the page was drawn again. Reproduced by drawing it 8 s late
  (red at the same line of `short-test.spec.ts` before the fix, green after), then fixed.
- Not measured: the real model has not played the new times (no paid run). Her answers follow the team's notes, which may disagree with the diary; the screen says so.
- Seen in CI, not from this task: `test_worker_lanes.py::test_two_customers_who_confirm_one_hour_together_get_one_booking` is unsteady, also on #242.
- Still open in `BEFORE_PILOT.md`: a business on Google. Hebrew: T387-2.

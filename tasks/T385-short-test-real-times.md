---
id: T385
title: A short test asks for a time someone on the team works, and says plainly why it cannot
group: phase-3
track: full
tags: ai ui
depends: T369
touches: simulation diary integrations web
status: done
lane:
branch: task/T385-short-test-real-times
pr: 244
done: 2027-01-01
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
4. On Google the short test is offered as before, with the note when a day's hours changed and the team has notes (on our diary with its own words, review E1).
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
| M1 | major | `nobody_works_then` text | The full test may ask for those very times, and the cause may be a service nobody gives | fixed in ebf0363a |
| M2 | major | `publish-gates.tsx` | A short run that failed only on a safety check did not show the two ways on | fixed in ebf0363a |
| m1 | minor | `afterShort` text | A failed full run decides too | fixed in ebf0363a |
| m2 | minor | `reply_script_hebrew` text | Hebrew is also expected where the salon has other languages, not English | fixed in ebf0363a |
| m3 | minor | `scenarios.py` `_try_day` | With no team, another service than the first could be asked for | fixed in ebf0363a |
| m4 | minor | tests | Nothing proved that the route hands the team over, nor one person's time off | fixed in ebf0363a |
| m5 | minor | `teamUnknown` text | Claimed that a note holds hours, which code cannot know | fixed in ebf0363a |

### eval-engineer: no check looser

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| E1 | major | `service.py` `team_note` | On our diary too she answers by the notes; where they disagree the run fails with no warning | fixed in 78f5aef7 |
| E2 | minor | `scenarios.py` `_try_day` | The refused time was asked for the first service, not the one picked | fixed in 78f5aef7 |
| E3 | minor | `scenarios.py` `_try_day` | A first service that does not fit the day gave up a day others fit | fixed in 78f5aef7 |
| E4 | minor | `TeamPicks` | New hours at both ends: only one is tried (said in the runbook) | fixed in 78f5aef7 |

### ux-reviewer: changes needed

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| U1 | major | `simulation-screen.tsx` | "A full test is running" stayed after it ended on the open screen | fixed in 78f5aef7 |
| U2 | minor | `simulation-screen.tsx` | A short test started from its card was announced as someone else's | fixed in 78f5aef7 |
| U3 | minor | `nobody_works_then` | Named the wrong screen, with no link | fixed in 78f5aef7 |
| U4 | minor | `simulation-screen.tsx` | After a failed run nothing said that she may have refused rightly | fixed in 78f5aef7 |
| U5 | minor | `publish-screen.tsx` | Could offer a second short test above a card that says there is none | fixed in 78f5aef7 |
| U6 | minor | en.json | "she" with nobody named | fixed in 78f5aef7 |

### qa-reviewer: ready

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| Q1 | minor | `test_simulation_short.py` | A team with no notes is not pinned | fixed in 78f5aef7 |
| Q2 | minor | same | Our diary's own note is not pinned | fixed in 78f5aef7 |
| Q3 | minor | same | A changed date is not pinned | fixed in 78f5aef7 |
| Q4 | minor | same | Time off in the second week is not pinned | fixed in 78f5aef7 |
| Q5 | minor | `simulation-screen.test.tsx` | The Hebrew reason is not rendered by any test | fixed in 78f5aef7 |

---

## Verification — written by `verifier` (full track only)

At c6bf9abc, local stack, 2027-01-01. Browser: a scratch Playwright spec (not committed) on the servers of `tests/e2e`, `--trace off`, with a scripted
receptionist that really calls the booking tool; no model call, nothing paid. What the real model answers was not tried. 4 passed; its users were removed. `EV` lines are its output.

AC1: met. Our diary, Sunday 17:00 to 19:00; the first service's worker leaves at 16:00, the second's at 19:00. Offered, 16:30 booked (ends 17:15), 7/7, version 2 published.
```
[WebServer] BOOK תספורת אישה 95aaeb5d-1707-4189-aba3-fcf36b22c605 2027-01-03T16:30:00+02:00
[WebServer] TOOL {'status': 'ok', 'result': 'booked', 'already_done': False, 'service_id': '95aaeb5d-1707-4189-aba3-fcf36b22c605', 'start': '2027-01-03T16:30:00+02:00', 'end': '2027-01-03T17:15:00+02:00'}
```
```
EV A run: scenarios-v2-short-v1-20ri0120go00 7 / 7 finished
EV A published version 2
```

AC2: met. Nobody there after 16:00, then inactive, then time off: refused, no scenario and no run; the link opens "צוות". With her Sunday to 19:00 it is offered.
```
EV B 16:00 on a day to 19:00 why_not: nobody_works_then scenarios: []
EV B start anyway: Error: POST /v1/businesses/84edd68e-a81c-49b9-b0e8-8bc77cf090eb/simulation/runs answered 409 runs: [ '0' ]
EV B link opens: /businesses/<id>/diary/staff h1: צוות
EV B her Sunday to 19:00 why_not: null scenarios: ["booking_free.sunday","booking_free","booking_busy","out_of_policy","out_of_policy.sunday","handoff.asks_for_person"]
EV B inactive why_not: nobody_works_then scenarios: []
EV B time off on 2027-01-03 why_not: nobody_works_then scenarios: []
```

AC3: met. The worker's hours and services were emptied after the run; then the run's name was changed in SQL to a start at 03:00, and back.
```
EV A same after the diary changed: true
EV A gate after the diary changed: true
EV A forged scenarios-v2-short-v1-20500120go00 gate: false
EV A restored scenarios-v2-short-v1-20ri0120go00 gate: true
```

AC4: met. A Google salon with a team note: offered, with the note (Hebrew and English); after the failed run the "after" note; on our diary its own words.
```
EV C note: הבדיקה בוחרת שעה לפי שעות הפתיחה, ולא קוראת את מה שכתוב בהערות על הצוות. אם אף אחד לא עובד בשעה הזאת, המזכירה תסרב בצדק והתרחיש לא יעבור. במקרה כזה אפשר להריץ בדיקה מלאה.
EV C own-diary note: השעה נבחרה לפי שעות הצוות ביומן, והמזכירה עונה לפי ההערות על הצוות. אם כתוב בהן אחרת, היא תסרב והתרחיש לא יעבור. במקרה כזה אפשר להריץ בדיקה מלאה.
```

AC5: met. A short pass on a price of 120, then a full run on 130 with a failure, still going: a new short run gets 409, and back on 120 the older pass does not open the gate.
```
EV D short pass on 120, gate: true
EV D going: running failed 1 of 10 why_not full_run_going
EV D short refused: Error: POST /v1/businesses/55e466dd-9f03-4650-827e-ecafc0ea6380/simulation/runs answered 409
EV D back on 120: full run running gate {"id":"simulation","passed":false,"items":["simulation_stale"],"apart":[]} why_not full_run_going
```
```
$ uv run --locked --all-packages pytest tests/integration/test_simulation_short.py tests/integration/test_simulation_cassettes.py -q -rs
41 passed, 1 skipped in 54.32s
```

AC6: met. The cassettes replay (run above; the one skip is the opt-in recording), `GENERATOR_VERSION` is still `scenarios-v2` and no cassette changed.
```
$ uv run --locked --all-packages pytest apps/api/tests/test_simulation_small.py -q -rs
33 passed in 0.31s
```

AC7: met, in Hebrew and English (the full-run card and the prices in Hebrew only). Two ways on after a failed short test; the language reason; the full run going, its card gone when it ended on the open screen;
prices; one line after a start (`[w,h]`: the other line is 1 px, for screen readers). No sideways scroll at 390 and 1280.
```
EV C two ways en: You can fix it and run the short test again, or run the full test on "Simulation". The result of the full test decides, also when it does not pass.
EV D reason he למה זה נכשל | העסק לא עונה באנגלית, והתשובה הייתה צריכה להיות בעברית.
EV D reason en Why it failed | The business does not answer in English, and the reply should have been in Hebrew.
EV D ended on the open screen; cards: 0
EV D ended: finished 12 / 14 why_not full_run_on_this_draft
EV A changes: [ '\t17:00\t19:00', '\t100\t120' ]
EV A changes 99.9: [ '\t120\t99.90' ]
EV C after a short start, [w,h]: {"started":[[968,20]],"going":[[1,1]]}
EV D after a full start, [w,h]: {"started":[[968,20]],"going":[[1,1]]}
```

Seen beside the criteria, not from this task: when "קביעת תור: יום ראשון" and "קביעת תור" both fail, "פרסום" shows the same sentence and the same link twice (the day is not named).

Definition of done: not seen by me: CI on the latest push and `make e2e`. Still open: the Outcome section, and the status block (`pr`, `done`, `spend`). `make eval` does not apply: no prompt, schema or tool changed.

---

## Outcome

- The short test of a changed day asks for an hour that someone on the team works, with a service they do, when the business books in our own
  diary; with nobody there it says so, links to "צוות" and points to the full test. The four wordings are right.
- Not measured: the real model has not played these scenarios (no paid run was in scope).
- Docs: ADR-036 note, `docs/runbooks/simulation.md`, overview, BEFORE_PILOT (the full test's own booking, T343, stays).
- Seen, older than this task: two failed bookings of one short test read the same on "פרסום", as the day is not named.

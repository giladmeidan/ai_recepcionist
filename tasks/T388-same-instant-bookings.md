---
id: T388
title: Two customers who ask for one hour at the same instant both get a clear answer
group: phase-3
track: full
tags:
depends: T379
touches: tools booking
status: review
lane:
branch: task/T388-same-instant-bookings
pr:
done:
waits:
spend:
---
# T388 — Two customers who ask for one hour at the same instant both get a clear answer

## Brief — written by the orchestrator

### Goal
On a Google salon, the customer who loses a race for an hour hears "taken" with other times, never "could not confirm". Found because
`test_two_customers_who_confirm_one_hour_together_get_one_booking` (T379) failed now and then in CI on branches that touch no booking code.

### Cause
`create_booking` first takes a claim on the hour (`booking_claims`, an exclusion constraint). Two claims inserted at the same instant can each wait
for the other; after `deadlock_timeout` (1 s) Postgres stops one with 40P01, not 23P01. `_take_claim` knew only 23P01, so the error left the tool and
the turn told the customer the booking could not be confirmed. The hour is never booked twice: the stopped one never reaches the calendar. The code is
T303's; T379 made it likelier by answering customers side by side. Our own diary takes no claim.

### In scope
1. `_take_claim` tries again after 40P01, at most twice, each try in a savepoint of its own.
2. Added after review C1: claims of one business are taken one at a time (an advisory lock until A's transaction ends), since with three at once
   the retry alone can run out of tries.

### Out of scope
Any other error, the calendar steps, the constraint, prompts, migrations, the 1 second the stopped customer waits, and T379's own test (unchanged).

### Acceptance criteria
1. A real deadlock between two claims, the other one committed: `slot_taken` with other times, no call to insert an event.
2. The same, the other one rolled back: `booked`, one row, one event.
3. Only 40P01 is tried again, at most twice; then the error is raised as before, with no row and no event.
4. Three customers at the same instant: one `booked`, two `slot_taken`, and no two claims are ever being inserted at once.
5. T379's test and T303's race test pass unchanged.

### Files likely touched
`apps/api/src/aibos_api/modules/tools/booking.py`, `tests/integration/test_google_booking.py`

### Review panel
`reviewer`; `security-reviewer` (tool execution); `qa-reviewer` (the forced deadlock must not be flaky).

### Owner approval
Needed? No: not tagged schema, security, paid or owner, no change of scope. The coordinator gave the go-ahead, 2027-01-01.

---

## Build log

Built by the orchestrator, not a `builder`: about 25 lines, after finding the cause. Everything in the brief is built; no deviation.
- The cause, on the real code with both inserts lined up: 2 of 15 runs of T379's test failed as in CI, both with 40P01; with the retry 15 of 15
  passed, 2 of them through a deadlock. That CI hit the same error is inferred: its log does not show the SQLSTATE.
- Two new tests force a real deadlock every time (a trigger in the throwaway database makes each side wait for the other; always the booking is the
  one stopped); one sends three customers at once. Without the retry three cases fail, without the lock the three-customer test fails.
- `test_google_booking.py`: 57 passed on the final code. T379's test, unchanged: passed. ruff, format and mypy on the two files: clean.
- Before the review fixes, on a loaded machine: doctor, lint, typecheck, imports, secrets, contract-check and llm-replay passed; unit tests 8,413
  passed and one time-limit test failed, which passed alone; integration group `receptionist` 1,061 passed. The rest is left to CI.
- Trial merge with #228 (5d76b460), before the review fixes: no conflict, booking.py merged by itself.
- Not done: the calendar reconciler's own hold can still be the one stopped in a deadlock; its job then fails and runs again later.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `booking.py` `_take_claim` | Three claims at the same instant can use up all three tries, so one customer still hears "could not confirm". | A copy of the loop on a private Postgres 16: in 10 of 40 trials with three rivals one ended in 40P01; with an advisory lock first, none in 30. | fixed in 8117fa74 |
| C2 | minor | the forced-deadlock test | The 3 s statement timeout leaves 0.7 s to spare. | By arithmetic. | fixed in 8117fa74 |
| C3 | minor | `_take_claim`, the claim's lease | A deadlock wait uses up part of the 60 s lease. | By reading; needs a very slow Google too. | fixed in 8117fa74 |
| C4 | minor | this file | A placeholder left in the build log. | Read the line. | fixed in 8117fa74 |

Verdict: changes needed (C1).

### Security — `security-reviewer`

No findings.

Verdict: ready.

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | minor | the forced-deadlock test | The lock check looks at every database of the server. | Two runs at once on one server. | fixed in 8117fa74 |
| Q2 | minor | the same | As C2. | By arithmetic. | fixed in 8117fa74 |
| Q3 | minor | the same | If the other side fails, its error is hidden. | Make its insert invalid. | fixed in 8117fa74 |

Verdict: ready.

---

## Verification — written by `verifier` (full track only)

AC 1: pass - `pytest tests/integration/test_google_booking.py -k "deadlock or three_customers or racing or only_a" -v`: `..._real_answer[commit-slot_taken-0] PASSED`, `11 passed, 46 deselected`; with a log plugin the forced cases show `'insert raised 40P01': 2`; the test asserts 2 tries, other times, no event insert.
AC 2: pass - same run: `..._real_answer[rollback-booked-1] PASSED` (asserts 2 tries, 1 row, 1 event).
AC 3: pass - same run: `only_a_deadlock_is_tried_again_and_at_most_twice[40P01-3]`, `[55P03-1]`, `[40001-1]` PASSED (tries 3/1/1, error raised, no row, claim or event).
AC 4: pass - same run: `test_three_customers_at_the_same_instant_are_answered_one_after_another PASSED` (a trigger refuses overlapping inserts); scratch, 8 at once: `['booked', 7 x 'slot_taken'] bookings 1 events 1`.
AC 5: pass - `..._racing_for_one_slot_make_one_booking_and_one_event PASSED`; `test_worker_lanes.py::test_two_customers_who_confirm_one_hour_together_get_one_booking`: `1 passed in 11.44s`; `git diff HEAD~1` adds lines only to the tests and does not touch test_worker_lanes.py.
Repeat (plugin in /tmp/t388, that worker test, both customers lined up): code before T388, two runs of 60: `6 failed, 54 passed` and `3 failed, 57 passed` (each failure a 40P01);
 retry without the lock: `60 passed`, 5 deadlocks recovered; branch code: `15 passed`, then `60 passed`, `'insert raised 23P01': 60`, no 40P01.
Not in the brief: 10:00 and 10:30 at once: `['booked', 'slot_taken']`; 10:00 and 11:00 at once: `['booked', 'booked']`, 2 events.
Not met (definition of done): `CLAIM_TRIES = 3` is a constant in booking.py, not a bounded setting in core/settings.py and .env.example. Unverified: CI (branch not on origin, no pull request).

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`: nothing.
- Docs, rules or skills changed because of what we learned: none.

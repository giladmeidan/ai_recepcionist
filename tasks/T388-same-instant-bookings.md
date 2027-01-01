---
id: T388
title: Two customers who ask for one hour at the same instant both get a clear answer
group: phase-3
track: full
tags:
depends: T379
touches: tools booking
status: done
lane:
branch: task/T388-same-instant-bookings
pr: 247
done: 2027-01-01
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
Everyone who inserts a claim (`create_booking` and the calendar reconciler's hold, the only two) first takes one lock per business, so claims are
inserted one at a time and the second always meets the first as a plain refusal; tests.

### Out of scope
The calendar steps, the constraint, prompts, migrations, and T379's own test (unchanged).

### Acceptance criteria
1. Three customers at the same instant for one hour: one `booked`, two `slot_taken` with other times, one row, one event.
2. No two claims of one business are ever being inserted at once, whether by customers or by a customer and the reconciler.
3. An hour taken or free as before in every other case: the tests of `test_google_booking.py` and `test_google_reconcile.py` pass unchanged.
4. T379's test passes unchanged, also repeated with both customers lined up just before the insert.

### Files likely touched
`apps/api/src/aibos_api/modules/tools/booking.py`, `.../tools/claims_store.py`, `tests/integration/test_google_booking.py`, `test_google_reconcile.py`

### Review panel
`reviewer`; `security-reviewer` (tool execution); `qa-reviewer` (the new tests must not be flaky).

### Owner approval
Needed? No: not tagged schema, security, paid or owner, no change of scope. The coordinator gave the go-ahead, 2027-01-01.

---

## Build log

Built by the orchestrator, not a `builder`: about 20 lines of code, after finding the cause.
- The cause, on the real code with both inserts lined up: 2 of 15 runs of T379's test failed as in CI, both with 40P01. That CI hit the same error
  is inferred: its log does not show the SQLSTATE.
- First built (8117fa74) as a retry after 40P01, at most twice, plus the lock in `create_booking` after review C1. The verifier then found that the
  number of tries was a constant and not a setting (definition of done). With the lock also in the reconciler's hold no deadlock is left to retry,
  so the retry, its constant and its tests are gone. The reviewers read the first version; the change after them is the lock in the hold.
- Each new test fails when its lock is taken away: both without the one in `create_booking`, the reconciler's without the one in the hold.
- On this version: `test_google_booking.py` 52 passed, `test_google_reconcile.py` with the store's unit tests 62 passed, T379's test passed,
  import contracts kept, ruff, format and mypy clean. Before the review fixes the unit tests gave 8,413 passed and one time-limit failure on a
  loaded machine, which passed alone. The whole gate is left to CI.
- Added after the verification: settling a claim as kept takes the same lock (the verifier forced a deadlock there on a copy of the table), with a test
  that fails without it: `test_google_booking.py` then 53 passed, the other runs above repeated and passed.
- After #228 (T353) was merged in: moving and cancelling write no claim (they work on our own diary only), and every claim insert or kept settle in the
  app takes the lock; none is held during a calendar or model call.
---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `booking.py` `_take_claim` | Three claims at the same instant can use up all three tries, so one customer still hears "could not confirm". | A copy of the loop on a private Postgres 16: in 10 of 40 trials with three rivals one ended in 40P01; with an advisory lock first, none in 30. | fixed in 3118d4ae |
| C2 | minor | the forced-deadlock test | The 3 s statement timeout leaves 0.7 s to spare. | By arithmetic. | fixed in 3118d4ae |
| C3 | minor | `_take_claim`, the claim's lease | A deadlock wait uses up part of the 60 s lease. | By reading; needs a very slow Google too. | fixed in 3118d4ae |
| C4 | minor | this file | A placeholder left in the build log. | Read the line. | fixed in 3118d4ae |

Verdict: changes needed (C1). Second look at the lock alone, at 3666acab: no findings, ready.

### Security — `security-reviewer`

No findings.

Verdict: ready.

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | minor | the forced-deadlock test | The lock check looks at every database of the server. | Two runs at once on one server. | fixed in 3118d4ae |
| Q2 | minor | the same | As C2. | By arithmetic. | fixed in 3118d4ae |
| Q3 | minor | the same | If the other side fails, its error is hidden. | Make its insert invalid. | fixed in 3118d4ae |

Verdict: ready.

---

## Verification — written by `verifier` (full track only)

AC 1: pass - `pytest -k "same_instant or settled_as_kept"`: 3 passed (three at once: `booked`, `slot_taken`, `slot_taken`, slots offered, 1 row, 1 event). Extra, on 3118d4ae, eight at once: 1 `booked`, 7 `slot_taken`, 1 row, 1 event.
AC 2: pass - both same-instant tests pass (customers, and reconciler with customer); on 3118d4ae, with `lock_claims` patched out, both failed `two claims were being inserted at once`. By reading: only two inserts, both lock first, no calendar call under the lock, no reverse lock order.
AC 3: pass - `pytest tests/integration/test_google_booking.py tests/integration/test_google_reconcile.py`: `106 passed in 36.62s`; against main the diff only adds tests (one import line changed).
AC 4: pass - T379's test, unchanged, both held before `_take_claim`: `1 passed`, `claim taken 1, claim refused 1`. On 3118d4ae, 30 times in one process: `30 passed`; without the lock then: `3 failed, 27 passed`, 40P01.
Settle finding, fixed in cf9cd351 and it holds: on a scratch copy of the table, forced non-HOT, unlocked settle against a locked insert gave 40P01 in 33 of 1647 trials, locked settle in 0 of 7748; its test fails `settled without the lock` when the settle's lock is patched out.
Run on 3666acab unless said otherwise. CI on it and the review of the lock changes are not part of this verification.

---

## Outcome — written by the orchestrator

- Pull request: #247
- Works now: on a Google salon one of several customers at the same instant is booked and the others hear that the hour is taken.
- Added to `BEFORE_PILOT.md`: nothing.
- Docs, rules or skills changed because of what we learned: none.

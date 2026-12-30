---
id: T346
title: Two unreliable tests give the same answer every time
group: phase-3
track: fast
tags:
depends: T331
touches: tests/integration
status: done
lane: project-unreliable-tests
branch: task/T346-unreliable-tests
pr: 202
done: 2026-12-30
waits:
spend:
---
# T346 — Two unreliable tests

## Brief — written by the orchestrator (fast)

### Goal
A red CI run means a real problem: one test stops failing at random, and the calendar clean-up's tests stop having an end date
(1 June 2027). Trial task 1 of the project coordinator (owner, 2026-12-30: "do for now only the 1 , 2").

### What is wrong (checked on `main` at 9441dab)
1. `test_extraction.py::test_a_rolled_back_attempt_keeps_the_cost_of_the_calls_it_made`: a document's chunks are read at the same time
   (`sources/reading.py`, `CONCURRENCY = 3`), so an attempt's two cost rows are written in two transactions that start together, and
   `order by created_at, id` may give either first. The test expects "ok" before "unavailable". The product is right: both rows are
   always kept (`CallRunner._write` is shielded). Attempt 2 starts only after attempt 1 has waited for its writes, so the first two
   rows are always attempt 1's.
2. `test_google_reconcile.py`: the slots are fixed days of June and July 2027, and the reconciler and `private.calendar_claims_due` leave
   a slot that has ended alone, by the database's clock. With `TUESDAY` moved to 2 June 2026, 27 of its 53 tests fail (one of them is
   the T331 guard, which only says so earlier).

### In scope
- (1) Compare the rows of each attempt whatever their order inside it; every other assertion stays as strict.
- (2) The file gets slots of its own, fixed and far ahead: Tuesday 1 June 2094 and 1 July 2094, with a turn clock on the Monday before.
  Fixed, not "today plus n": the same day, weekday and summer time in every run. (`READ_BACK` names days as "1.6", so it still fits.)
- (2) `test_google_booking.booking()` takes the turn's clock (`now`), default as today.
- The guard `test_these_tests_use_slots_in_2027_and_stop_being_valid_after_them` goes: what it warned of can no longer happen.

### Out of scope
- Any product code; `apps/web` (T345).

**Added when T343 (#201) merged and freed its files:** four tests in `test_booking_tools.py` and `test_whatsapp_turn.py` seed the demo calendar
from `booked_events`, which leaves out a booking that has ended by the database's clock: three would fail from 1 June 2027, one would pass
while checking nothing. They use the far slot too; it lives in `booking_world.py` (`FAR_TUESDAY`, `FAR_MONDAY_MORNING`).

### Acceptance criteria
1. With the "ok" row's write delayed so that it lands second (a temporary edit, not committed), the old test fails and the new one passes;
   without the delay the new one passes too.
2. The new test still fails when a cost row is missing, and when the two attempts' rows differ from one "ok" and one "unavailable" each.
3. With `booking_world`'s days moved to June 2026 (temporary, not committed), every test of `test_google_reconcile.py` passes.
4. No `2027` is left in `test_google_reconcile.py`; the tests of a slot that HAS ended (January 2026) are unchanged.
5. `test_extraction.py`, `test_google_reconcile.py`, `test_google_booking.py` pass; `make lint` and `make typecheck` pass.
6. With the database clock's three uses against a slot's end set to 2028 (temporary, not committed), those two files and
   `test_google_reconcile.py` pass.
7. The diff holds test files, `BEFORE_PILOT.md` and this file only.

### Files likely touched
- `tests/integration/test_extraction.py`, `test_google_reconcile.py`, `test_google_booking.py`

### Tests
The tests are the change; criteria 1 to 3 are the proof that they changed for the right reason.

### Risks, invariants and what to read first
- `.claude/rules/api.md`; `tests/support/booking_world.py`; ADR-030 and `tools/claims_store.py` for the clock.
- Do not loosen (1) into a count: invariant 12 (a rolled-back attempt keeps its cost) is what it proves.

### Questions for the owner
None: tests only, no product behaviour changes.

### Owner approval
Not needed (no `schema`, `security`, `paid` or `owner` tag).

---

## Build log — written by `builder`

Built as briefed. The extraction test compares each attempt's two rows in sorted order. The reconcile file has its own
`TUESDAY`, `MONDAY_MORNING` (2094) and a thin `booking()`; `test_google_booking.booking()` takes `now`; the guard is gone.
Deviations: none. Open questions: none.

Proof, each with a temporary edit that was then undone with `git checkout`:
- Criterion 1, "ok" row delayed 0.3 s in `llm/_db_sink.py`: old test `1 failed, 21 deselected` (`unavailable` came first);
  new test `1 passed, 21 deselected`. Without the delay it passes too (below).
- Criterion 2, attempt 2's "unavailable" row never written: `1 failed` (`['ok|1000|true']` != the pair). Same four rows and
  total but both "ok" in attempt 1: `1 failed` (`['ok|1000|true', 'ok|1000|true']`), so a count alone would not catch it.
- Criterion 3, `booking_world.py` days moved to 1, 2 and 6 June 2026: `test_google_reconcile.py` `52 passed` (53 less the guard).
- Criterion 4: `grep -n 2027 tests/integration/test_google_reconcile.py` finds nothing. `booking_sql.py` still dates its
  booking row in 2027; the reconciler matches that row by key only, so it does not expire.

Final runs, the three files side by side:
- `uv run pytest tests/integration/test_extraction.py`: `22 passed`
- `uv run pytest tests/integration/test_google_reconcile.py`: `52 passed`
- `uv run pytest tests/integration/test_google_booking.py`: `51 passed`
- `make lint`: exit 0, `All checks passed!`; `make typecheck`: `Success: no issues found in 419 source files`, tsc done
- `uv run mypy tests/integration`: `Success: no issues found in 114 source files`; `make imports`: `26 kept, 0 broken`
- Not run: `make integration`, `make verify` (CI runs them on the pull request). `make test`: no code it covers changed.

---

## Review — one round

### Code — `reviewer`

No findings.

Checked, with the patches loaded from outside the repository (nothing edited here):
- Extraction: the "ok" row delayed 0.3 s: `1 passed`. Both lists must be exactly one "ok" and one "unavailable", so a missing,
  extra or misplaced row fails. By reading, attempt 1's writes are awaited before attempt 2 (`_in_order`, `CallRunner._write`).
- `booking_world` days in June 2026: `test_google_reconcile.py` `52 passed`.
- The same days in June 2021 (1 June is a Tuesday too): `test_google_booking.py` 50 passed, 1 failed, and only on its literal
  `2027-06-01T10:00` against my moved day. So it does not expire; its other 2027 dates never meet the clock.
- `test_extraction.py`: its dates are fixed uploads or taken from the row's own `created_at`; no code it runs drops a past day.
- 1 June 2094 is a Tuesday at UTC+3; the tests of an ended slot keep January 2026, each with a control. Scope: tests only.
- Not run: criterion 2's two mutations, lint, typecheck.

Second part: no findings (commit e9a0259; patches loaded from outside the repository). The four changed tests pass, and no assertion was
dropped or loosened. Seeding switched off fails three; `not simulated` taken out of `booked_events` fails the two simulation tests, one of
them the test that went vacuous. `World.now` defaults to the old `MONDAY_MORNING` for every test that does not set it, and an explicit
`now=None` still means no clock. With the 2027 days moved to June 2021: `test_whatsapp_turn.py` 31 passed; `test_booking_tools.py`
51 passed, 3 failed, each on a literal `2027-06-01` only. No other test there reads `booked_events` or a prepared demo calendar.
Not run: `test_google_reconcile.py` (same constants, moved), lint, typecheck, criterion 6 as written.

Verdict: ready

---

## Outcome — written by the orchestrator

- Pull request: #202. No model spend. Nothing for the owner to try: tests only.
- The second part (built by the orchestrator after T343 merged): `test_booking_tools.py` 54, `test_whatsapp_turn.py` 31, reconcile and
  `test_google_booking.py` 103 passed; the same numbers with the clock set to 2028 (criterion 6), where three tests failed before.
- `BEFORE_PILOT.md`: T331's item (5) is closed.
- The "Flaky" line of `HANDOFF.md` can lose `test_extraction.py` (the coordinator's page).

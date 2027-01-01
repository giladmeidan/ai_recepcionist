---
id: T377
title: Database changes may be prepared side by side, and one failed test on the Mac repeats only its group
group: process
track: fast
tags:
depends: T375
touches: docs/process/workflow.md, docs/process/gotchas.md, docs/plan/booking-service-plan.md, .claude/rules/database.md, .claude/skills/db-migration, .claude/skills/land
status: done
lane: project thread
branch: task/T377-two-looser-rules
pr: 238
done: 2027-01-01
waits:
spend:
---
# T377: Two rules that made tasks wait

## Brief (written by the orchestrator)

### Goal
A task with a database change no longer waits for another one's to land before it starts, and a single slow test in the long run on the Mac costs minutes, not half an hour
(T377-1). On 1 January T370 waited 33 minutes for a full repeat after one answer took 5.01 seconds where the limit is 5.

### In scope
Writing migrations side by side, when they change different things. Repeating one test group after exactly one failed test in `land` step 6.

### Out of scope
Applying and merging stay one at a time, under the slot. CI still runs every test on the exact commit that merges. No limit, flag, script or test changes.

### Acceptance criteria
1. Every rule page and skill that said "one migration at a time" now says the same thing: written side by side, applied and merged one at a time.
2. Two migrations that change the same table, type, function or role still wait for each other.
3. The repeat is allowed once, for one failed test the branch does not touch, on the same commit and flags; both runs are written down.
4. Nothing in `scripts/`, `.github/` or a test changes.

### Tests
None new: no code holds these rules.

---

## Build log (written by the orchestrator, who made this change itself)

- **It loosens rules on the owner's answers T377-1 and T377-2.** Guarded: another thread reads and merges it, and needs the owner's answers at their source (two cards in this task's thread).
- **The isolation tests are a question of their own (T377-2):** new tables and permissions need entries there, so two such tasks edit the same files. The first Guarded read
  (2dc41cef) found that "Yes, both" does not cover it, and asked for the check that no line of the other task is lost. The owner answered yes, for
  their own tables only.
- `database.md` already had `--include-all` for a migration with an older date; T353 and T370 went that way on 1 January.

---

## Review (one round)

### Code (`reviewer`)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| R1 | major | land, step 6 | The repeat did not ask that every other stage had run; `make verify` stops at the first red one | fixed in ccf93de2 |
| R2 | major | workflow.md, db-migration | The overlap check looked where another thread's migration cannot be seen, and nobody compared again at landing | fixed in ccf93de2 |
| R3 | minor | land, step 6 | "Red again" did not say that the slot is kept and nothing merges | fixed in ccf93de2 |
| R4 | minor | workflow.md, rule 2 | The exception for the isolation tests was too narrow and its edge unclear | fixed in ccf93de2 |
| R5 | minor | workflow.md, rule 2 | "Change a role" was ambiguous, and using what another migration changes was missing | fixed in ccf93de2 |
| R6 | minor | workflow.md, rule 2 | "Nothing else merges meanwhile" named nobody who keeps `main` still | fixed in ccf93de2 |
| R7 | minor | land, step 6 | `--include-all` was missing | fixed in ccf93de2 |
| R8 | minor | booking-service-plan.md | It still held back T354 by the old rule | fixed in ccf93de2 |
| R9 | nit | this file | A blank line at the end | fixed in ccf93de2 |

Verdict: changes needed (0 blockers, 2 majors); all are fixed by the orchestrator, and not read by the reviewer again.

---

## Outcome (written by the orchestrator)

- Pull request: #238. Model spend: none. No screen, database, script or test change.
- Added to `BEFORE_PILOT.md`: nothing.

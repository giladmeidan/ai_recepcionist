---
id: T377
title: Database changes may be prepared side by side, and one failed test on the Mac repeats only its group
group: process
track: fast
tags:
depends: T375
touches: docs/process/workflow.md, docs/process/gotchas.md, docs/plan/booking-service-plan.md, .claude/rules/database.md, .claude/skills/db-migration, .claude/skills/land
status: review
lane: project thread
branch: task/T377-two-looser-rules
pr:
done:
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

- **It loosens two rules on the owner's answer T377-1.** Guarded: another thread reads and merges it, and needs the owner's answer at its source (the card in this task's thread).
- A reading of mine, not in the question: each task adds its own entries to the isolation tests. Without that no migration passes CI, so it is allowed as part of preparing
  one, although T375 says that shared tests wait. Said to the owner.
- `database.md` already had `--include-all` for a migration with an older date; T353 and T370 went that way on 1 January.


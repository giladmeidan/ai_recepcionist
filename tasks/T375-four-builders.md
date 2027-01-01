---
id: T375
title: Up to four tasks may be built at the same time
group: process
track: fast
tags:
depends:
touches: docs/process/workflow.md, docs/process/project-coordinator.md, .claude/skills/next-task
status: done
lane: project thread
branch: task/T375-four-builders
pr: 235
done: 2027-01-01
waits:
spend:
---
# T375: Four builders instead of two

## Brief (written by the orchestrator)

### Goal
More gets done in a night: up to four tasks are built side by side when they do not disturb each other (T375-1). Until now the limit was two.

### In scope
The number, in the three places that hold it: `workflow.md` ("Working in parallel"), the `next-task` skill, and the project instructions in
`project-coordinator.md`, whose line becomes the one the owner's project already has.

### Out of scope
Every other rule: no shared files, one migration at a time, one worktree each, one holder of the Mac's database, `main` brought in before each merge.
No script, check or test changes: `scripts/flow.py` counts no builders.

### Acceptance criteria
1. The three places say four, and no rule page or skill still says two.
2. The conditions under "Working in parallel" hold for every pair of builders, and none is removed.
3. Nothing in `scripts/`, `.github/` or a test changes.

### Tests
No new test: no code holds the number. `test_flow.py` and `test_docs_only.py` stay green.

---

## Build log (written by the orchestrator, who made this change itself)

- Two conditions were worded for two builders ("they both"); they now say that they hold for any two of the four.
- Searched `docs/process`, `docs/runbooks`, `.claude`, `scripts`, `tests`, `CLAUDE.md`, `HANDOFF.md` for the limit: three places. Old phase plans, and "two tasks
  at once" in the coordinator's trial, tell what was done then and stay.
- Guarded: another thread reads it and merges it.
- **It loosens one limit, two to four**, on the owner's typed words (T375-1), and nothing else. The reader of this change finds them as the first message of its thread.

---

## Review (one round)

### Code (`reviewer`)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| R1 | minor | this file, Build log | It did not say that a limit is loosened on purpose, so the reader of a Guarded change had nothing that allows it | fixed: the last line of the build log |

Verdict: ready (0 blockers, 0 majors). All three criteria met; the reviewer could not see the owner's message itself, so whoever merges checks it.

---

## Outcome (written by the orchestrator)

- Pull request: #235. Model spend: none. No screen, no database, no new text for customers.
- `test_flow.py` 148 passed; `test_docs_only.py` and `test_ci_workflow.py` 82 passed.
- Added to `BEFORE_PILOT.md`: nothing.

---
id: T372
title: The scripts keep the owner's new cap on model tests, 8 USD in seven days
group: process
track: fast
tags:
depends:
touches: scripts/flow.py, scripts/evals_guard.py, apps/api/tests, .github/workflows/evals.yml, CLAUDE.md, .claude/skills/run-evals, docs/runbooks/evals-on-github.md
status: review
lane: project thread
branch: task/T372-weekly-cap-in-scripts
pr:
done:
waits:
spend:
---
# T372: The weekly cap in the scripts

## Brief (written by the orchestrator)

### Goal
The rule and the scripts say the same number. The owner raised the cap on 2026-12-31 (T372-1) and #222 wrote it in `standing-answers.md`; the scripts
still keep 5: `make flow` would print OVER BUDGET above 5, and the guard of the evals on GitHub would refuse.

### In scope
5 becomes 8 in `WEEK_CAP` (`scripts/evals_guard.py`), in the default of `WEEKLY_BUDGET_USD` (`scripts/flow.py`), in their tests, and in the texts that repeat it:
`CLAUDE.md`, the comment of `evals.yml`, the `run-evals` skill, `docs/runbooks/evals-on-github.md`.

### Out of scope
Every other limit: 1.00 USD a run, 1.50 a task, 10 a month, Haiku only, `main` only. How anything is counted or compared.

### Acceptance criteria
1. With 7.75 USD booked in seven days, the guard lets a run of 0.25 start and refuses one of 0.50.
2. `make flow` prints "of 8.00 USD", and says OVER BUDGET only above 8 (or above the month's 10, as before).
3. No page, comment or script outside history still gives 5 USD as this cap.
4. Nothing but the number changes in `scripts/` and `.github/`.

### Tests
The two that hold the number (`test_evals_guard.py`, `test_flow.py`), changed to the new edge; `test_ci_workflow.py` unchanged. No new test.

---

## Build log (written by the orchestrator, who made this change itself)

- **It loosens a money limit**, on the owner's typed yes (T372-1). Guarded too: another thread reads it and merges it.
- It was first pull request #223, with no task; `flow.py land` asks for one when scripts change, so the same change is here on a task's branch. The code is that of 82ab8604.
- `pytest apps/api/tests/test_flow.py test_evals_guard.py test_ci_workflow.py`: 290 passed. On 82ab8604 the whole CI was green.
- `FOUR_75` in the test became `SEVEN_75` (seven runs of 1.00, one of 0.50, one of 0.25): the same two sides of the edge.

---

## Review (one round)

### Code (`reviewer`)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

---

## Outcome (written by the orchestrator)


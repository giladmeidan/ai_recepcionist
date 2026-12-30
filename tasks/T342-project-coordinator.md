---
id: T342
title: The owner's Claude Project is the coordinator, on trial for five tasks, with its instructions in the repository
group: process
track: fast
tags: docs
depends: T340, T341
touches: docs/plan/coordinator-trial.md, docs/plan/dev-process-v3-plan.md, docs/process, docs/runbooks, CLAUDE.md, HANDOFF.md, .claude/skills/land, tasks/BEFORE_PILOT.md
status: review
lane: coordinator
branch: task/T342-project-coordinator
pr:
done:
waits:
spend:
---
# T342: The Claude Project is the coordinator

## Brief (written by the orchestrator)

### Goal
The last step of phase B (B4). The owner chose on 2026-12-30, after one lane in each place: "Choose the project / I record it, update the process docs, give you its
instructions, then stop". After this, every page that says who coordinates says the same thing, and the owner has one text to paste.

### In scope
1. The trial's results and the decision in `docs/plan/coordinator-trial.md`, with a table for the next five tasks.
2. `docs/runbooks/project-coordinator.md`: who does what, the project's instructions, the way back.
3. `CLAUDE.md`, `HANDOFF.md`, `workflow.md`, `agents.md`, the `land` skill and `cloud-sessions.md` agree with it.
4. What the two lanes left for the coordinator: `testing.md` after T341, the finished entries of `BEFORE_PILOT.md`, the solved line of `HANDOFF.md`.

### Out of scope
Any rule made looser: who may land what, the Red list, the budgets and `standing-answers.md` stay as they are. No script, no code.

### Acceptance criteria
1. No page under `docs/process`, `docs/runbooks`, `.claude`, nor `CLAUDE.md` or `HANDOFF.md`, still says that the coordinator is a session in the desktop app.
2. The instructions text says nothing that `standing-answers.md` or `workflow.md` contradicts, stands on its own (the coordinator may not read the repository), and is under
   16,000 characters.
3. The trial's figures are those of GitHub for #198 and #199, and what is only the owner's word or an estimate says so.
4. `python3 scripts/flow.py check` passes, `HANDOFF.md` has at most 60 lines, CI is green.

### Tests
None new: documentation. The tests that read these pages run in CI.

---

## Build log (written by the orchestrator)

- Guarded (`docs/process/`, `.claude/`, `CLAUDE.md`), the coordinator's own work: read by a fresh `reviewer` before the merge.
- One new rule, stricter than before: the first change to the checks that the project prepares is read in the app as well. The hooks do not run in a project's threads, and that
  path was never tried there.
- Two jobs stay on the Mac because they cannot be done in the cloud today: `make eval` of a branch (no key there) and step 6 of the `land` skill (the Mac's own database).

---

## Review (one round)

### Code (`reviewer`)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

---

## Outcome (written by the orchestrator)

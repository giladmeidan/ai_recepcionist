---
id: T375
title: Up to four tasks at the same time, sharing text files, with the Mac always open to them
group: process
track: fast
tags:
depends:
touches: docs/process/workflow.md, docs/process/project-coordinator.md, docs/process/standing-answers.md, .claude/skills/next-task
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
`project-coordinator.md`.
Added while it was open, on two more answers: parallel tasks may share the texts, generated files and documentation (T375-2), and tasks may always use the
owner's Mac for approved paid tests, database changes and merging (T375-3; `standing-answers.md`, `project-coordinator.md`).

### Out of scope
Every other rule: no shared code, one migration at a time, one worktree each, one holder of the Mac's database, `main` brought in before each merge.
No script, check or test changes: `scripts/flow.py` counts no builders.

### Acceptance criteria
1. The three places say four, and no rule page or skill still says two.
2. The conditions under "Working in parallel" hold for every pair of builders, and none is removed.
3. The shared kinds of file are exactly the three the owner agreed to; two tasks that change the same code still wait.
4. The Mac's standing yes names what it covers, and says that budgets, scope approvals, Red and the Guarded read stay.
5. Nothing in `scripts/`, `.github/` or a test changes.

### Tests
No new test: no code holds the number. `test_flow.py` and `test_docs_only.py` stay green.

---

## Build log (written by the orchestrator, who made this change itself)

- Two conditions were worded for two builders ("they both"); they now say that they hold for any two of the four.
- Searched `docs/process`, `docs/runbooks`, `.claude`, `scripts`, `tests`, `CLAUDE.md`, `HANDOFF.md` for the limit: three places. Old phase plans, and "two tasks
  at once" in the coordinator's trial, tell what was done then and stay.
- Guarded, and it loosens rules, so the thread that merges it needs the owner's own words: the coordinator attaches the three messages (T375-1, -2, -3) to it. If that
  thread finds one of them unclear or sensitive, it asks the owner there and does not merge.
- **It loosens three rules, each on the owner's own answer, and nothing else:** two builders become four (T375-1), three kinds of file may be shared (T375-2), the Mac
  needs no new yes (T375-3). The reader of this change checks the owner's messages at their source.
- The project instructions in `project-coordinator.md` change in two lines; the live ones must get the same text after the merge.

---

## Review (one round)

### Code (`reviewer`)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| R1 | minor | this file, Build log | It did not say that a limit is loosened on purpose, so the reader of a Guarded change had nothing that allows it | fixed in b58b1668 (the last line of the build log) |

Verdict: ready (0 blockers, 0 majors). The reviewer could not see the owner's message itself, so whoever merges checks it. This round read four builders only.

### Code (`reviewer`), the two answers added later

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| R2 | major | workflow.md, rule 1 | The whole `packages/api-contracts` could be shared; only two files there are generated | fixed in 1db5224b (the two files are named) |
| R3 | major | workflow.md, rule 1 | All of `docs/` could be shared, rules, decisions and the product plan too | fixed in 1db5224b (`docs/process/` and the plan are out, and the same rule or decision waits) |
| R4 | major | this file, Build log | The merging thread was not told that it needs the owner's words for a looser rule | fixed in 1db5224b (the build log names the three answers and what to do in doubt) |
| R5 | minor | project-coordinator.md | Unclear whether the standing yes starts a session on the Mac, and what happens when none can start | fixed in 1db5224b |
| R6 | minor | project-coordinator.md, standing-answers.md | The condition on the merge was missing in one place, and "approved paid tests" was not defined | fixed in 1db5224b |
| R7 | minor | this file, Review | "Ready" covered only the first commit | fixed in 1db5224b (two rounds, each with what it read) |

Verdict: changes needed; all six are fixed by the orchestrator. The fixes were not read by the reviewer again.

---

## Outcome (written by the orchestrator)

- Pull request: #235. Model spend: none. No screen, no database, no new text for customers.
- `test_flow.py` 148 passed; `test_docs_only.py` and `test_ci_workflow.py` 82 passed.
- Added to `BEFORE_PILOT.md`: nothing.

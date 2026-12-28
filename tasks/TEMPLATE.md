---
id: T###
title: What the owner can try when it is done
group: phase-3
track: fast
tags:
depends:
touches:
status: planned
lane:
branch: task/T###-slug
pr:
done:
waits:
spend:
---
# T### — Title

<!-- The block above is what `make flow` and the board read: these keys, one line each. `status`: todo planned
building review verifying done blocked dropped (`blocked` needs `waits`; `done` needs `pr` and `done`). `track`: fast or
full. `group` names a `<!-- rows: ... -->` marker in BOARD.md. `spend`: 2026-12-28 0.42; 2026-12-29 0.30.
`python3 scripts/flow.py check` says what is wrong. -->

<!-- Limits: brief 60 lines (fast) or 100 (full), build log 30, outcome 10. Delete this comment, and any
section your track does not use. -->

## Brief — written by the orchestrator (fast) or `planner` (full)

### Goal
One or two sentences: what the owner can do when this is done, and which phase exit criterion it serves.

### In scope
-

### Out of scope
-

### Steps
Only for a big task. Each step leaves the checks green.

### Acceptance criteria
Each one checkable by a command or by looking at a screen. Include the unhappy paths that matter.

1.
2.

### Files likely touched
Paths. This list decides what may run in parallel.

-

### Tests
Which layers, and the specific cases.

-

### Review panel
Full track only: `reviewer`, plus each specialist with one line of reason.

### Risks, invariants and what to read first
-

### Questions for the owner
None, or the question and whether work can start around it.

### Owner approval
Needed? (yes for `schema`, `security`, `paid`, `owner`, or a scope change) · Given on: —

---

## Build log — written by `builder`

What was built · decisions and deviations from the brief · commands run and their result lines · not
done and open questions.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:

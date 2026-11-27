# T### — Title

| | |
|---|---|
| Phase | |
| Tags | |
| Depends on | |
| Branch | `task/T###-slug` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
One or two sentences: what will be true when this is done, and which phase exit criterion it serves.

### In scope
-

### Out of scope
-

### Acceptance criteria
Each one checkable by a command or by looking at a screen. Include the unhappy paths.

1.
2.

### Files likely touched
Exact paths. This list decides what may run in parallel.

-

### Test plan
Which layers (unit, integration, tenant isolation, contract, replay, e2e, eval) and the specific cases.

-

### Review panel
One round, all in parallel (`docs/process/workflow.md`, "The review panel"). `reviewer` always;
each specialist with one line of reason.

- `reviewer`

### Risks and invariants at stake
-

### Read first
-

### Open questions
Anything the owner must answer. If this list is not empty, say whether work can start around it.

-

### Owner approval
Needed? (yes for `schema`, `security`, `paid`, `owner`, or a scope change) · Given on: —

---

## Build log — written by `builder`

### What was built
### Decisions and deviations from the brief
### `make verify` output
### Not done / open questions

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Definition-of-done lines not met:

---

## Outcome — written by the orchestrator

- Merged as:
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:

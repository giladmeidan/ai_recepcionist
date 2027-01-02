---
id: T391
title: A short test on the Mac no longer waits behind a long one
group: phase-3
track: fast
tags:
depends:
touches: `scripts/stack.sh`, `scripts/storage.sh`, `Makefile`, test support, `flow.py` slots
status: review
lane: project thread
branch: task/T391-second-test-stack
pr:
done:
waits:
spend:
---
# T391: A short test on the Mac no longer waits behind a long one

## Brief

### Goal
Two local stacks side by side, so a task with short tests runs them while another task's full suite, paid run or the owner's try uses the main one.
Owner, 2027-01-02: "I want 2 stacks ... I want other tasks who may need shorter tests to run in parallel instead of waiting in queue".

### In scope
`make up STACK=second` in a worktree; tests, browser tests and evals follow that worktree's stack; a slot of its own; the guide.

### Out of scope
- Any test rule: full suites stay on the main database too (owner's pick on the card, 2027-01-02: "No, keep them on the main one too").
- Two apps at once (fixed ports, Google's return address). Two migrations or merges at once. Parallel tests inside one suite.

### Acceptance criteria
1. Both stacks are up together, each healthy, with its own containers, ports, keys and data; the main one is not restarted or changed.
2. A short test on the second finishes while a long one runs on the main one, and both pass.
3. In a worktree on the second stack, tests, evals and a manual `supabase migration` command reach the second one only.
4. With no choice made, everything is as before. An unknown name stops; it never means the main one.
5. `make up STACK=main` brings the worktree back. An agent cannot stop either stack.

### Files likely touched
`scripts/` (stack.sh, storage.sh, stacks.txt, stacks.py, flow.py, run_evals.py, hooks/bash_guard.py), `Makefile`, `tests/support/`, `tests/integration/conftest.py`, `tests/e2e/`, docs

### Tests
`tests/integration/test_second_stack.py` (scratch checkouts), the guard's cases, and the real thing by hand on a cloud machine.

---

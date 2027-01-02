---
id: T391
title: A short test on the Mac no longer waits behind a long one
group: phase-3
track: fast
tags:
depends:
touches: `scripts/stack.sh`, `scripts/storage.sh`, `Makefile`, test support, `flow.py` slots
status: done
lane: project thread
branch: task/T391-second-test-stack
pr: 258, 263
done: 2027-01-02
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
5. `make up STACK=main` brings the worktree back. An agent cannot stop either stack (a hook refuses it).

### Files likely touched
`scripts/` (stack.sh, storage.sh, stacks.txt, stacks.py, flow.py, run_evals.py, hooks/bash_guard.py), `Makefile`, `tests/support/`, `tests/integration/conftest.py`, `tests/e2e/`, docs

### Tests
`tests/integration/test_second_stack.py` (scratch checkouts), the guard's cases, and the real thing by hand on a cloud machine.

---
## Build log

Built by the thread itself. The CLI's own `SUPABASE_*` overrides move a whole stack (project id, every port), so `supabase/config.jsonc` and every test that reads
it stay as they are, and no second config can drift. The choice is one line in the worktree's `.env`, next to the addresses it belongs to.

On a cloud machine (4 CPU, 15 GB), main stack in this checkout, second in a clone:
- **AC 1:** `make up STACK=second`: `STACK: up`, all migrations applied; the ids of main's containers were the same before and after.
- **AC 2:** `make integration INTEGRATION_GROUP=receptionist` started on main at 09:54; on the second, 314 tests (`test_diary`, `test_queue_schema`,
  `test_stack_surface`, `test_throwaway_db`) ran 09:54:49 to 09:56:06, `314 passed`, then an eval case with no model call, while main's was at 27%. Main's: `1325 passed, 6 skipped` in 18 min 42 s, ended 10:10.
- **AC 3:** `supabase migration list --local` and `status` there answer from 56322; browser tests there (Auth and mail catcher): `google.spec.ts` and `recovery.spec.ts`, 10 passed, 5 skipped (no Google client here).
- **AC 4, 5:** `test_second_stack.py`, the guard's and the slot's cases; `make up STACK=main` put every address back to 543xx, and back again.
- Idle, a stack takes about 400 MB (Linux). **Not measured: anything on the Mac** (memory, two long runs side by side, bash 3.2 by running it).

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| 1 | major | `stack.sh` | a symlinked `.env` moved every checkout that shares it to the second stack | fixed in 5a8fb4a |
| 2 | major | `land` step 6 | on the second stack the migration gate would pass there, and main would get nothing | fixed in 5a8fb4a |
| 3 | minor | `stack.sh`, `storage.sh` | a half switch kept the other stack's worker or file-server address | fixed in 5a8fb4a |
| 4 | minor | `conftest.py` | an exported `DATABASE_URL` could be one stack and the admin SQL the other | fixed in 5a8fb4a |
| 5 | minor | `Makefile` | `STACK=second` was silently ignored on other targets | fixed in 5a8fb4a |
| 6 | minor | `cloud-setup.sh` | the second's ports were not reserved | fixed in 5a8fb4a |
| 7 | minor | `bash_guard.py` | from a temporary folder, or for the file server, a stack could be stopped | fixed in 5a8fb4a |
| 8 | nit | `stacks.py`, `stack.ts` | an odd line was read differently by script and tests | fixed in 5a8fb4a |
| 9 | nit | `test_flow.py` | no test for the second slot | fixed in 5a8fb4a |

Of 7, one old gap stays, for both stacks: a plain `make down` inside a clone in a temporary folder is not refused (the exemption for probe copies).

Verdict: changes needed; 1 to 9 fixed as above.

---

## Outcome — written by the orchestrator

- Pull request: #258. Spend 0. Owner needed twice: what to build, and the card that keeps full suites on the main database too.
- After the merge, once on the Mac: `make up STACK=second` in a worktree on `main`, and the memory Docker uses with a long run on each; the number goes into
  `docs/runbooks/local-stack.md`, "The second stack".
- Docs changed: `workflow.md`, `gotchas.md`, `land`, `db-migration`, `local-stack.md`, `supabase-local.md`, `CLAUDE.md`.

---
id: T337
title: The unit tests pass on a cloud machine too, and the tests' network guard also works behind a proxy
group: process
track: fast
tags:
depends: T336
touches: apps/workers/tests/test_worker_process.py, apps/api/tests/llm, docs/runbooks/cloud-sessions.md
status: done
lane: cloud-1
branch: task/T337-tests-any-machine
pr: 188
done: 2026-12-28
waits:
spend:
---
# T337: Tests that do not depend on the machine

## Brief (written by the orchestrator)

### Goal
`make test` passes on a cloud machine without weakening a test, so a lane there can trust it. This is also the second half of the cloud trial (plan, B2): one real
task taken from brief to merge by a cloud session, by the normal rules. The trial (T336) found 3 of 7,072 Python tests that pass in CI and fail there.

### What is known
1. **The network guard is blind behind a proxy.** `SocketGuard` (`apps/api/tests/llm/support.py`) lets loopback through. A cloud machine sends every request through a proxy on
   127.0.0.1 (`HTTPS_PROXY`), so a test could reach the internet and the guard would not see it. That is why
   `test_the_guard_fires_even_when_the_sdk_wraps_the_error` fails there: the guard is right to be tested, and it does have the hole.
2. **A time limit measures the wrong thing.** `test_a_database_that_completes_the_handshake_then_never_answers...` (`apps/workers/tests/test_worker_process.py`) allows the 8 s bound
   plus 3 s for the whole process. Loading the worker alone takes 2.7 s on the owner's Mac and more on a cloud machine (11.8 to 12.3 s in all). It also failed once in CI (11.015 s).

### In scope
1. In the LLM tests, outside a deliberate recording run, no proxy variable is in force (upper and lower case), so the guard sees the real host. A test proves it with a proxy variable
   set to a loopback address, on any machine.
2. The handshake test measures the bound itself, on the side of the silent server: from the moment it has answered the handshake to the moment the worker hangs up. The bounds stay as
   tight as today around the 8 s (not earlier than 7.5 s, less than 3 s over). The wait for the whole process may be generous, and an overrun must still fail.
3. The runbook `docs/runbooks/cloud-sessions.md`: the new result of `make test`, and a short part "Landing from a cloud machine" with the exact commands that worked.

### Out of scope
Making the worker start faster; the browser tests; any change under `src/`; raising a limit to make a test pass.

### Acceptance criteria
1. On a cloud machine `make test` ends with 0 failures, with no variable set by hand. The build log has its result line and time.
2. With the guard's change taken back, the new proxy test fails on any machine. With the 8 s bound in the product changed to 12 s (tried and taken back), the handshake test fails.
3. The recording runs still work as before: what `names_to_clear` does while recording is unchanged.
4. The pull request is opened, checked and merged by the cloud session itself, or the runbook says exactly which step it could not do.

### For the cloud session that runs this
Start with `sh scripts/cloud-setup.sh`, then `make setup`. This task needs no database, so no `make up`. Work on `task/T337-tests-any-machine` and push to it, even if you were given
another branch name. Follow the `next-task` and `land` skills from building to the end; you land this yourself, without stopping for questions. What is different there:
- `gh pr` does not work (no GraphQL). Use the built-in GitHub tools or `gh api repos/giladmeidan/ai_recepcionist/...`. A draft cannot be made ready through REST: open the pull request
  ready for review.
- The review is one fresh `reviewer` agent, while CI runs. Wait for CI without polling loops.
- When `python3 scripts/flow.py land <N>` says READY: `gh api -X PUT repos/giladmeidan/ai_recepcionist/pulls/<N>/merge -f merge_method=squash -f sha=<the head commit it checked>`.
- If a permission check or GitHub refuses the merge, do not try another way: leave the pull request open, write the exact refusal in the runbook's new part, push that, and stop. The
  coordinator merges it. That is a result too.
- The proxy refuses to delete a branch: leave it, the coordinator deletes it.
- No API key, no model call, no real data. The repository is public.

## Build log

2026-12-28, built by a cloud session (4 CPU, a proxy on 127.0.0.1).

- **Criterion 1:** `make test` on the fixed code (49bdca7), no variable set by hand: exit 0, 10 min 56 s; 7,076 Python tests passed, 2 skipped; web 4,963, ui 279, api-contracts 5 passed.
- **Guard:** `names_to_clear` also names every `*_proxy` variable outside a recording run, and the fixture sets `NO_PROXY=*`, because without any variable a Mac's own proxy settings count.
  New test: the guard's SDK test, in a process of its own with `HTTPS_PROXY` or `https_proxy` on a loopback port.
- **Handshake:** the silent server times it, from its answer to the hang-up: 8.00 s in both cases. Limits as before, 7.5 to 11 s. The whole process may take 48 s.
- **Criterion 2, tried and taken back:** without the guard's change both proxy cases fail. With the product's bound at 12 s the handshake test passed at first, because it read its limit
  from the product; the 8 s is now written in the test, and it fails (12.0 s).
- **Criterion 3:** with `recording=True`, `names_to_clear` gives the same list as before (its test, now with proxy variables in it). No recording run was made: it needs a key.
- **Mac:** the system-settings case was only simulated on Linux (passes with `NO_PROXY=*`, fails without).

## Review (one round)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/workers/tests/test_worker_process.py:331-332` | The second limit, `exited - answered < 11`, still measures the machine. All the time after the hang-up is Python shutting down, after the error line is already printed: 0.9 to 1.3 s of the 3 s on a quiet cloud machine. On a busy one the test fails with the product right, the fault this task removes (scope item 2). | 4 cores, busy loops beside the test. 4 loops: 9.6 and 10.4 s. 8 loops: the first case fails at 12.2 s (the loops ended during the second, which passed). 12 loops: both cases fail, 12.3 and 12.8 s (two later runs passed; the loops ended during the first of them). `held` was 7.99 to 8.00 s wherever it was printed. To keep the check without the shutdown: compare the error line's own timestamp with the hang-up (they agreed to 0.01 s in the five cases where both were printed), and leave the process's end to the 48 s limit. | fixed in 49bdca7 |
| 2 | minor | `apps/api/tests/llm/support.py:91-107` | On a Mac the guard can still be blind: with no `*_proxy` variable, `urllib.request.getproxies()`, which httpx uses, falls back to the proxy in the system settings. A Mac with a local proxy there has the same hole, and the guard test and the new proxy test fail on it. | Simulated on Linux, not run on a Mac: a plugin that makes `getproxies` return `http://127.0.0.1:1` when no variable is set; `test_the_guard_fires_even_when_the_sdk_wraps_the_error` fails with `hits == []`. With `NO_PROXY=*` set by the fixture outside a recording, it passes. | fixed in 49bdca7 |

## Outcome (written by the session that lands it)

- `make test` passes on a cloud machine with nothing set by hand, and the LLM tests' network guard sees the real host behind a proxy.
- Review: 1 major and 1 minor, both fixed in 49bdca7. The builder checked the fixes; the reviewer did not read them again.
- **Criterion 4:** opened and checked by the cloud session, not merged by it. The pull request is Guarded, because it changes `apps/api/tests/llm/conftest.py`: the coordinator reads and
  merges it. The runbook says so. That a cloud session can do the merge call is therefore still not proven.
- `BEFORE_PILOT.md`: nothing added. No model call, no database.

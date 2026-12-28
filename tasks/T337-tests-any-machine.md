---
id: T337
title: The unit tests pass on a cloud machine too, and the tests' network guard also works behind a proxy
group: process
track: fast
tags:
depends: T336
touches: apps/workers/tests/test_worker_process.py, apps/api/tests/llm, docs/runbooks/cloud-sessions.md
status: building
lane: cloud-1
branch: task/T337-tests-any-machine
pr:
done:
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

## Review (one round)

## Outcome (written by the session that lands it)

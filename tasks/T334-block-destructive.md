---
id: T334
title: A session cannot force-push or stop the shared database, and a CI download that hangs fails after 5 minutes
group: process
track: fast
tags: owner
depends: T333
touches: scripts/hooks, .github/workflows/ci.yml, docs/process, docs/runbooks/local-stack.md
status: done
lane: process-v3
branch: task/T334-block-destructive
pr: 184
done: 2026-12-28
waits:
spend:
---
# T334: Block the destructive commands, limit the CI download

## Brief (written by the orchestrator)

### Goal
The second half of task A4 of `docs/plan/dev-process-v3-plan.md` ("first as warnings and then enforced"), for the one rule with enough evidence, and a
fix for the CI hang of 2026-12-28.

### In scope
1. `scripts/hooks/modes.json`: `destructive` becomes `enforce`. `sleep` and `stop` stay `warn`.
2. The refusal says what to do instead: a restart of the shared stack is the owner's, asked for in the inbox. The documents that let the orchestrator
   restart it say the same.
3. `.github/workflows/ci.yml`: the checkout step gets `timeout-minutes: 5`. The `land` skill says how to rerun only the red legs.

### Out of scope
`sleep` and `stop` in `enforce` (they need real use first); new rules; a stop from a scratch clone, which is still not seen (T333); limits on other CI steps.

### Acceptance criteria
1. With the committed `modes.json`, `make down` and a force push are refused with the reason; a sleep loop is only warned about.
2. An unreadable `modes.json` still blocks nothing (T333's test stays).
3. The checkout step of `ci.yml` has a 5-minute limit, held by a test.
4. No document tells an agent to stop or restart the shared stack itself.
5. After the merge, in a live session: `make down` is refused and the stack keeps running.

### Evidence for `enforce`
Replay over 53,548 past commands: 45 hits, every one a real force push (4) or a real stop of the shared stack (41). 38 of the stops are from
2026-11-27, when the stack was first built; the last one is from 2026-12-07. So a restart will rarely need the owner.

### Owner approval
Given on 2026-12-28. Asked "Should I block force pushes and stopping the shared database, and add that 5-minute limit?", the owner answered "Yes".

## Build log (written by the orchestrator, who built it)

- The two new tests failed first: `test_the_committed_modes_refuse_the_destructive_and_warn_of_the_rest` (reads the real `modes.json`) and the 5-minute limit
  in `test_the_workflow_keeps_its_pins_and_least_privilege`.
- `test_process_hooks.py` 131 passed; `test_ci_workflow.py`, `test_docs_only.py`, `test_whatsapp_live.py` 112 passed; ruff, prettier and `flow.py check` pass.
- Found on the way: `docs/runbooks/local-stack.md` and `scripts/stack.sh` let the orchestrator restart the stack, against `workflow.md`. Now the owner does.
- Not run here: `make test`, the integration stages (CI). Criterion 5 can only be tried after the merge, because hooks load from the main checkout.

## Review (one round)

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `scripts/stack.sh:53, 1130, 1182, 1192`; `docs/runbooks/local-stack.md:130, 154`; `tests/integration/conftest.py:529`; `apps/web/README.md:320` | Criterion 4 is not met: these still tell the reader to run `make down` themselves, with no owner. Only `RESTART_MSG` was changed. The `stack.sh` lines matter most: an agent reads them exactly when the stack is broken. Fix: say the owner runs it, as `RESTART_MSG` does. | An agent's `make up` ends with "supabase start did not finish. Run: make down, then make up", and the hook refuses that very command. | fixed in f2ffd849 |
| 2 | minor | `scripts/hooks/bash_guard.py:393`; `docs/runbooks/local-stack.md:139` (the brief asks for this order) | Take the slot, then ask the owner: the slot is then held until the owner answers, perhaps overnight, and by `workflow.md` nobody else may use the stack meanwhile. Neither text says to release it. Fix: ask first (an inbox question), take the slot when the owner is ready, release it after. | T400 is refused at 23:00 and follows the text: every lane is without the stack and the migration slot until the owner is back. | fixed in f2ffd849 |
| 3 | minor | `scripts/hooks/bash_guard.py:258` (`_stops_stack`) | `sh scripts/stack.sh down` is not refused, and it is the whole recipe of `make down` (`Makefile:90`), so a session refused once finds it by reading the Makefile. | Pipe `sh scripts/stack.sh down` through the hook: no output. | fixed in f2ffd849 |
| 4 | minor | `scripts/hooks/bash_guard.py:265, 384` | Stopping a session's own probe stack is refused when it is named by `--project-id <other>`, by `--workdir=<scratch>` (with `=`), or by the label `com.supabase.cli.project=<other>`. The refusal says only "Leave it running", so the probe stays up. The documented form (`--workdir <scratch>`) passes. Fix: compare those values with the shared project, or name the form that passes. | From a worktree: `pnpm exec supabase stop --project-id aibos_t214_probe --no-backup` is denied. | fixed in f2ffd849 |

Verdict: **changes needed**. 0 blockers, 1 major, 3 minors.

**Checked, no finding**
- About 95 commands piped through the hook with the committed `modes.json`. Not refused: `make up`, `verify`, `start`, `demo-brain FRESH=1`, `migration up`, the hook's own tests, `grep`
  and heredocs that mention the commands, `git push --delete`, `git push origin :branch`, `gh pr merge --delete-branch`, `git worktree remove --force`, `docker rm -f` of own containers.
- `git commit -m "... `make down` ..."` in double quotes is refused, rightly: the shell would run it.
- Replayed over this project's transcripts: 53,572 commands, 45 `destructive` hits; the 8 without a plain `make down` were read, and all are real. No past command would have been a false alarm.
- Criteria 1 to 3: tests read the real `modes.json` and `ci.yml`; `test_process_hooks.py` and `test_ci_workflow.py` pass (170). Criterion 5 is for after the merge.
- The limit is on the step that hung (checkout, 1,329 s in run 52278678994, attempt 1). Attempt 2 of that run re-ran only the cancelled leg and kept the green ones, as the `land` line says.
- `flow.py slot take migration --task T###` parses as written; it was not run, so the slot was not touched.
- Not checked: a live session, and the CI of this pull request (still running).

## Outcome (written by the orchestrator)

- Refused from now on: a force push, and a stop of the shared stack by any route the reviewer or the replay found. `sleep` and `stop` still only warn.
- After the review: 143 hook tests pass; replay of 53,580 commands through the rule before and after the fixes: the same 45 refused, none added or lost.
- Changed from the brief by the orchestrator: a session asks the owner first and holds the slot only during the restart (finding 2).
- Still not seen: a `make down` from a scratch clone of this repository (T333).
- Criterion 5 (a live session) comes after the merge, because hooks load from the main checkout. Its result goes to the owner in chat.
- First full CI run red on two legs: `integration-rest` (a test reads the clock-skew text I had reworded; the text is fixed, the test unchanged) and
  `isolation-matrix` (`make up`: port 54324 already in use on the runner; also seen on 2026-12-20 and on #182).
- `BEFORE_PILOT.md`: nothing added.

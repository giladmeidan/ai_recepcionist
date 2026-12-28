---
id: T334
title: A session cannot force-push or stop the shared database, and a CI download that hangs fails after 5 minutes
group: process
track: fast
tags: owner
depends: T333
touches: scripts/hooks, .github/workflows/ci.yml, docs/process, docs/runbooks/local-stack.md
status: building
lane: process-v3
branch: task/T334-block-destructive
pr:
done:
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
2. The refusal says what to do instead: a restart of the shared stack is the owner's, asked for with the slot held. The documents that let the orchestrator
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

## Outcome (written by the orchestrator)

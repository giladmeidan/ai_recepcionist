# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-02.

## Where we are

**Phase 0 (Foundation) is built; its demo has not been run.** Every planned task is merged. A person can sign up,
recover a password, create a business and see its dashboard in Hebrew, and `make start` runs all of it locally.
The job queue, the audit log, tenant isolation and `LLMPort` are in place; nothing calls the model yet.

**The receptionist does not exist yet.** That is Phase 1.

## In flight

Nothing. No open task, no open migration; the migration slot is free.

## What changed on 2026-12-02: the process

The owner found development too slow, we measured it, and the rules changed. If you worked here before, read
`docs/process/workflow.md` again, "Two tracks" and "Sizing and slicing". In short:

- One task is one thing the owner can try. The 400-line limit is gone.
- Two tracks. Fast: one-page brief, builder, one reviewer, CI. Full, for database permissions, sign-in, customer data
  and AI actions: planner, panel, verifier.
- Review minors never become board rows. Hardening waits in `tasks/BEFORE_PILOT.md`.
- The green CI run is the evidence for the gate. Nobody pastes or repeats `make verify`, and no docs pull request
  follows a merge.
- Task files and this file have line limits.

## Next

1. **The Phase 0 demo** (`phase-demo` skill), when the owner says go. It also covers the screens with no canvas design.
2. **T101, the Brain exists.** Full track, tagged `schema` and `security`: the owner approves the brief first.
3. **T096, faster CI.** Fast track; can run beside either.

## Waiting on the owner

The list is on the board: the go for the Phase 0 demo, a monthly spend limit in the Anthropic console, whether the web
chat link stays in the MVP beside WhatsApp, and marking the GitGuardian false positives.

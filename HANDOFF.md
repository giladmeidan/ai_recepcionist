# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-03.

## Where we are

**Phase 0 (Foundation) is closed:** the owner ran the demo and accepted it on 2026-12-02. A person can sign up,
recover a password, create a business and see its dashboard in Hebrew, and `make start` runs all of it locally.
The job queue, the audit log, tenant isolation and `LLMPort` are in place; nothing calls the model yet.

**Phase 1 has started, and the Brain exists (T101).** A salon's details live in typed tables, are published as immutable
versions and can be rolled back. `make demo-salon` fills in and publishes a Hebrew demo salon; `make demo-versions` shows
a price change, a publish and a rollback. There is no screen or route for any of it yet (T102), and the receptionist
does not exist yet (T105).

## In flight

Nothing. The migration slot is free; T105 takes it next.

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

1. **T102** (edit screens and a plain publish button) and **T105** (chat with the receptionist). They may run side by side
   until T105's playground page. Both are full track and need the owner's yes on the brief. The board has notes for each.
2. **T108** (evals, demo, schema retro) after both.

## Waiting on the owner

The list is on the board: a monthly spend limit in the Anthropic console, whether the web
chat link stays in the MVP beside WhatsApp, and marking the GitGuardian false positives.

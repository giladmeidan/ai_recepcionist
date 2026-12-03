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
a price change, a publish and a rollback.

**The owner can fill in the salon (T102).** Under "פרטי העסק" (`/businesses/<id>/details`) the owner or an administrator
edits contact, hours, services, staff, policies, FAQs and style; the owner publishes with one button and sees the live
version. The receptionist does not exist yet (T105).

## In flight

T105 (chat with the receptionist) is being built in its own session on `task/T105-receptionist-chat`. It holds the
migration slot. Its migration reaches the shared stack only in a window the orchestrator opens right before the merge.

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

1. Finish and merge **T105**.
2. **T108** (evals, demo, schema retro) after it.

## Waiting on the owner

The list is on the board: a monthly spend limit in the Anthropic console, whether the web
chat link stays in the MVP beside WhatsApp, marking the GitGuardian false positives, and the draft Hebrew of T102.

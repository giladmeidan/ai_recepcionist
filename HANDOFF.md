# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-04.

## Where we are

**Phase 0 (Foundation) is closed:** the owner ran the demo and accepted it on 2026-12-02. A person can sign up,
recover a password, create a business and see its dashboard in Hebrew, and `make start` runs all of it locally.
The job queue, the audit log, tenant isolation and `LLMPort` are in place.

**Phase 1 (Walking skeleton) is closed:** the owner accepted it on 2026-12-04.

**The Brain exists (T101).** A salon's details live in typed tables, are published as immutable
versions and can be rolled back. `make demo-salon` fills in and publishes a Hebrew demo salon; `make demo-versions` shows
a price change, a publish and a rollback.

**The owner can fill in the salon (T102).** Under "פרטי העסק" (`/businesses/<id>/details`) the owner or an administrator
edits contact, hours, services, staff, policies, FAQs and style; the owner publishes with one button and sees the live
version.

**The owner can chat with the receptionist (T105).** On "שיחת ניסיון" (`/businesses/<id>/playground`) it answers in Hebrew
from the version the chat is pinned to, says when it does not know, takes a message or hands off, and shows the facts and
actions behind each reply. Nobody is notified of a message or a handoff yet (Phase 3). It calls real Haiku: `make start`
needs `ANTHROPIC_API_KEY` in the root `.env`, or the page says the receptionist is not available.

**The receptionist is measured (T108).** `make eval` plays 20 Hebrew cases three times on Haiku (about $0.02). Baseline: all 8
safety cases 3 of 3, 55 of 60 runs passed; the known misses are in `packages/eval-datasets/README.md`. It judges only
today's receptionist. `make eval` refuses while an older `.env` says `EVAL_BUDGET_USD=2`: set 1.

## In flight

Nothing is being built. The migration slot is free. Phase 2 is being drafted in another chat, on `docs/phase-2-plan`.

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

<<<<<<< HEAD
`plan-phase` for Phase 2, from the draft. The owner approved all eight proposals of the schema retro on 2026-12-04
(`docs/architecture/schema-retro-phase-1.md`, the Decision column): the Phase 2 briefs take in P1, P2, P7 and P8. P4 is built (T098).

## Waiting on the owner

The list is on the board: a monthly spend limit in the Anthropic console, whether the web
=======
1. The owner decides the schema retro (`docs/architecture/schema-retro-phase-1.md`): P4, P7 and P8 before T201, P1 before
   T203. Approved fixes are merged before Phase 2 uses them.
2. `plan-phase` for Phase 2, from the draft.

## Waiting on the owner

The list is on the board: the retro decisions, a monthly spend limit in the Anthropic console, whether the web
>>>>>>> origin/main
chat link stays in the MVP beside WhatsApp, marking the GitGuardian false positives, the draft Hebrew of T102 and T105, and who may read test chats.

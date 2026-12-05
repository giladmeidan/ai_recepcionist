# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-05.

## Where we are

**Phase 0 (Foundation) is closed:** the owner ran the demo and accepted it on 2026-12-02. A person can sign up,
recover a password, create a business and see its dashboard in Hebrew, and `make start` runs all of it locally.
The job queue, the audit log, tenant isolation and `LLMPort` are in place.

**Phase 1 (Walking skeleton) is closed:** the owner accepted it on 2026-12-04.

**The Brain exists (T101).** A salon's details live in typed tables, are published as immutable
versions and can be rolled back. `make demo-salon` fills in and publishes a Hebrew demo salon; `make demo-versions` shows
a price change, a publish and a rollback.

**The owner keeps the Brain and reviews suggestions (T102, T201).** "מוח עסקי" (`/businesses/<id>/details`, the old "פרטי
העסק") shows the live version, the waiting suggestions and every fact with its source. The owner or an administrator
approves, edits, rejects or approves many at once, edits by form, and can undo their own saves; only the owner publishes.
Since T213 the page is three tabs (suggestions, facts, changes), with suggestions folded by category and one facts section at a time with search. Nothing makes suggestions yet but `make demo-proposals` (guide: `docs/runbooks/review-suggestions.md`).
Every Brain write goes through the `proposals` module (ADR-024).

**The owner can chat with the receptionist (T105).** On "שיחת ניסיון" (`/businesses/<id>/playground`) it answers in Hebrew
from the version the chat is pinned to, says when it does not know, takes a message or hands off, and shows the facts and
actions behind each reply. Nobody is notified of a message or a handoff yet (Phase 3). It calls real Haiku: `make start`
needs `ANTHROPIC_API_KEY` in the root `.env`, or the page says the receptionist is not available.

**The receptionist is measured (T108).** `make eval` plays 20 Hebrew cases three times on Haiku (about $0.02). Baseline: all 8
safety cases 3 of 3, 55 of 60 runs passed; the known misses are in `packages/eval-datasets/README.md`. It judges only
today's receptionist. `make eval` refuses while an older `.env` says `EVAL_BUDGET_USD=2`: set 1.

## In flight

Nothing is being built. The migration slot is free.

## What changed on 2026-12-02: the process

Read `docs/process/workflow.md`, "Two tracks" and "Sizing and slicing", if you worked here before. In short:

- One task is one thing the owner can try. The 400-line limit is gone.
- Two tracks. Fast: one-page brief, builder, one reviewer, CI. Full, for database permissions, sign-in, customer data
  and AI actions: planner, panel, verifier.
- Review minors never become board rows. Hardening waits in `tasks/BEFORE_PILOT.md`.
- The green CI run is the evidence for the gate. Nobody pastes or repeats `make verify`, and no docs pull request
  follows a merge.
- Task files and this file have line limits.

## Next

**T203**, be interviewed: full track, the biggest row, and it takes the migration slot. The planner writes its brief and the
owner must say yes to it. Read `docs/plan/phase-2-plan.md` first (the owner's nine decisions and each task's notes), and
"Said or inferred" in `tasks/BEFORE_PILOT.md`. Two product plan edits from T201 go with T203's: the `undone` status and the
proposals endpoints.

## Waiting on the owner

The list is on the board: a monthly spend limit in the Anthropic console, whether the web
chat link stays in the MVP beside WhatsApp, marking the GitGuardian false positives, the draft Hebrew of T102, T105 and T201, who may read test chats, and what each Phase 2 task needs.

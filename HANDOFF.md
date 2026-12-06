# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-06.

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

**The owner is interviewed (T203).** A new business lands on "סוכן הקמה" (`/businesses/<id>/setup`): the agent asks in
Hebrew, each answer is recorded at once with the owner's words and an undo, the Brain panel shows readiness and "עדיין
חסר", and a reload carries on. Publishing with critical facts missing warns first. Each answer is two Haiku calls. Rules:
ADR-025 (catalog, computed coverage, said or inferred). `make eval EVAL_ARGS="--set interview"`: 20 cases, 60/60.

**The owner can chat with the receptionist (T105).** On "שיחת ניסיון" (`/businesses/<id>/playground`) it answers in Hebrew
from the version the chat is pinned to, says when it does not know, takes a message or hands off, and shows the facts and
actions behind each reply. Nobody is notified of a message or a handoff yet (Phase 3). It calls real Haiku: `make start`
needs `ANTHROPIC_API_KEY` in the root `.env`, or the page says the receptionist is not available.

**The receptionist is measured (T108).** `make eval` plays 20 Hebrew cases three times on Haiku (about $0.02). Baseline: all 8
safety cases 3 of 3, 55 of 60 runs passed; the known misses are in `packages/eval-datasets/README.md`. It judges only
today's receptionist. `make eval` refuses while an older `.env` says `EVAL_BUDGET_USD=2`: set 1.

## In flight

Nothing is being built. The migration slot is free (T203's migration is merged).

## The process (2026-12-02, and PR #97 on 2026-12-05)

Read `docs/process/workflow.md` ("Two tracks", "Sizing and slicing") and `docs/process/testing.md` ("Running tests as an
agent"): one task is one thing the owner can try; no local `make verify`, CI runs the gate on a draft PR while review runs;
review minors never become board rows; task files and this file have line limits.

## Next

**T206**, upload a price list: full track, takes the migration slot. The owner approves its brief, says yes or no to write
grants for the job role, and gives a price list or agrees to an invented one. Read `docs/plan/phase-2-plan.md` (T206's
notes). T211 (Config screen) may run beside it if the briefs show disjoint files. Agents: one turn of the setup chat
costs money; use the e2e scripted model, and the paid runs are the orchestrator's.

## Waiting on the owner

The list is on the board: a monthly spend limit in the Anthropic console, whether the web
chat link stays in the MVP beside WhatsApp, marking the GitGuardian false positives, the draft Hebrew of T102, T105, T201 and T203, who may read test chats, and what each Phase 2 task needs.

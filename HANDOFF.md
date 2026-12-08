# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-08 (T216 merged).

## Where we are

**Phase 0 (Foundation) is closed:** the owner ran the demo and accepted it on 2026-12-02. A person can sign up,
recover a password, create a business and see its dashboard in Hebrew, and `make start` runs all of it locally.
The job queue, the audit log, tenant isolation and `LLMPort` are in place. Since T214 and T215 (2026-12-07) one can also
sign in with an emailed code, or continue with Google when the owner's Google client is in `.env` (ADR-028).

**Phase 1 (Walking skeleton) is closed** (2026-12-04). **The Brain (T101):** typed tables, published as immutable versions,
rolled back; `make demo-salon` publishes a Hebrew demo salon, `make demo-versions` shows a change, a publish and a rollback.

**The owner keeps the Brain and reviews suggestions (T102, T201).** "מוח עסקי" (`/businesses/<id>/details`, the old "פרטי
העסק") shows the live version, the waiting suggestions and every fact with its source. The owner or an administrator
approves, edits, rejects or approves many at once, edits by form, and can undo their own saves; only the owner publishes.
Three tabs since T213. Every Brain write goes through `proposals` (ADR-024). Guide: `docs/runbooks/review-suggestions.md`.

**The owner is interviewed (T203).** A new business lands on "סוכן הקמה" (`/businesses/<id>/setup`): the agent asks in
Hebrew, each answer is recorded at once with the owner's words and an undo, the Brain panel shows readiness and "עדיין
חסר", and a reload carries on. Publishing with critical facts missing warns first. Each answer is two Haiku calls. Rules:
ADR-025 (catalog, computed coverage, said or inferred). `make eval EVAL_ARGS="--set interview"`: 25 cases, 3 of 3 each.

**The owner uploads business documents (T206).** "מוח עסקי" → "מקורות" (`?view=sources`) or the setup chat's מקורות step takes a
PDF, DOCX, TXT or CSV; the worker (`make start` runs it) reads it with Haiku and suggestions wait with file, page and quote.
Code drops a fact whose quote or numbers are not on the page. Scans and photos are refused (OCR later). Rules: ADR-026.
`make eval EVAL_ARGS="--set documents"`: 36 cases, gated by the owner's `documents.thresholds.json`. Guide: `docs/runbooks/upload-documents.md`.

**The owner has the website read (T207).** "קריאת אתר" on the same two screens: the worker reads that host and its `www.` twin
only (public addresses checked at connect, 20 pages, 60 requests, robots.txt); suggestions wait with page and quote, and the
setup chat says what each website or file found. `make start` reads the invented `dana-salon.example` with no network.
Rules: ADR-027. `make eval EVAL_ARGS="--set websites"`: 15 cases, baseline clean. Guide: `docs/runbooks/read-website.md`.

**The owner can chat with the receptionist (T105).** On "שיחת ניסיון" it answers in Hebrew from its pinned version, says when
it does not know, takes a message or hands off (nobody is notified yet, Phase 3). Real Haiku: `ANTHROPIC_API_KEY` in `.env`.

**The receptionist is measured (T108).** `make eval`: 20 Hebrew cases, 3 runs each on Haiku (about $0.02); 8 safety cases 3 of 3.

## In flight

**Redesign** (owner, 2026-12-08; `docs/plan/redesign-plan.md`): the look is light navy and cobalt (ADR-029). T216 merged the
tokens, fonts, logo, kit and frames; screens build only with `packages/ui` and `docs/design-system.md`. T217 to T220 (screens,
disjoint files) run side by side, then T221 checks it all. T219 merged: setup and playground share `components/chat-parts.tsx`, which new chat screens use. T220 merged: the Brain's status pills are the kit `Badge`. T218 merged: list, create, overview and account in the new look. T217 merged: signed-out pages use `AuthFrame`. The migration slot is free.

## The process

Workflow "Two tracks", testing "Running tests as an agent": one task is one thing to try; CI runs while review runs.
## Next

**T209**, settle a disagreement: full track, `ai` `ui`; two sources, or a source and the Brain, differ, and the owner picks
(phase plan's T209 notes: no newer-wins, dates shown). T211 (receptionist settings) may run beside it if the briefs list
disjoint files; then T212. Paid runs (evals, recordings) are the orchestrator's, Haiku only.

## Waiting on the owner

The list is on the board: a monthly spend limit in the Anthropic console, whether the web
chat link stays in the MVP beside WhatsApp, marking the GitGuardian false positives, the draft Hebrew of T102, T105, T201 and T203, who may read test chats, and what each Phase 2 task needs.

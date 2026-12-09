# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-09 (T212, T222 merged).

## Where we are

**Phase 0 (Foundation) is closed** (2026-12-02): sign up, recover a password, create a business, its dashboard in Hebrew;
`make start` runs it locally; job queue, audit log, tenant isolation, `LLMPort`. Since T214/T215: an emailed code, Google (ADR-028).

**Phase 1 (Walking skeleton) is closed** (2026-12-04). **The Brain (T101):** typed tables, published as immutable versions,
rolled back; `make demo-salon` publishes a Hebrew demo salon, `make demo-versions` shows a change, a publish and a rollback.
**The owner keeps the Brain and reviews suggestions (T102, T201).** "מוח עסקי" (`/businesses/<id>/details`, the old "פרטי
העסק") shows the live version, the waiting suggestions and every fact with its source. The owner or an administrator
approves, edits, rejects or approves many at once, edits by form, and can undo their own saves; only the owner publishes.
Three tabs since T213. Every Brain write goes through `proposals` (ADR-024). Guide: `docs/runbooks/review-suggestions.md`.

**The owner is interviewed (T203).** "סוכן הקמה" (`/businesses/<id>/setup`): the agent asks in Hebrew, each answer is recorded
with the owner's words and an undo, readiness and "עדיין חסר" beside it; publishing with critical facts missing warns. ADR-025.

**The owner uploads business documents (T206).** "מוח עסקי" → "מקורות" (`?view=sources`) or the setup chat's מקורות step takes a
PDF, DOCX, TXT or CSV; the worker (`make start` runs it) reads it with Haiku and suggestions wait with file, page and quote.
Code drops a fact whose quote or numbers are not on the page; scans are refused (OCR later). ADR-026; `docs/runbooks/upload-documents.md`.

**The owner has the website read (T207).** "קריאת אתר" on the same two screens: the worker reads that host and its `www.` twin
only (public addresses checked at connect, 20 pages, 60 requests, robots.txt); suggestions wait with page and quote, and the
setup chat says what each found. `make start` reads the invented `dana-salon.example` with no network. ADR-027; `read-website.md`.

**The owner settles a disagreement (T209).** Values that differ are one card with each value's sources, quotes and dates; the
owner picks one and the rest close. A fact found twice is one line; a near name asks "אולי זה אותו שירות?". A file's own date
shows when code confirms it (prompt v3). Nothing newer-wins. `make eval EVAL_ARGS="--set conflicts"`: 12 cases. Guide: review-suggestions.

**The owner sets how the receptionist speaks (T211).** "הגדרות מזכירה" (`/businesses/<id>/receptionist`): tone, reply length, greeting,
languages, topics to avoid, when to hand off; one Save with undo. "הצעה מתוך הראיון" suggests the empty ones (one Haiku call, code
checks each field, fixed defaults for handoff and topics); the owner approves. Live after publish. `--set preferences`: 29 cases.
T226: the screen opens on a profile built by code (summary, what is missing, hints), three groups, saved vs published.

**Phase 2 is judged (T212).** `make eval EVAL_ARGS="--set all"` runs every eval set under one cap against its pass marks
(`*.thresholds.json`) and prints one summary with the D8 count; on Haiku (2026-12-09) every set passed, $0.20. "אין לנו טלפון
קווי, רק וואטסאפ" no longer records a none (`interview-extract-v5` and a phone-only check in `said.py`). `make demo-brain` makes
an empty demo account (`FRESH=1` starts over); `docs/runbooks/demo-phase-2.md` is the owner's timed demo (rehearsed: 4:48). T222: the owner's own word shows "אתם" as its source.

**The owner can chat with the receptionist (T105).** On "שיחת ניסיון" it answers in Hebrew from its pinned version, says when
it does not know, takes a message or hands off (nobody is notified yet, Phase 3). Real Haiku: `ANTHROPIC_API_KEY` in `.env`.
Measured (T108): `make eval`, 20 Hebrew cases, 3 runs each on Haiku (about $0.02); 8 safety cases 3 of 3.

## In flight

T227 (describe the receptionist in your own words; full track, `ai` `ui`), its own session; its screen step builds on T226 (merged).
The setup-UX session plans T223–T225 (`docs/plan/setup-ux-plan.md`, waiting for the owner); it deep-links to T226's anchors.

Otherwise nothing. Redesign done (T216–T221, ADR-029): screens use only `packages/ui`, `docs/design-system.md`, `chat-parts`, `AuthFrame`.
Process: workflow "Two tracks", testing "Running tests as an agent": one task is one thing to try; CI runs while review runs.

## Next

**The owner's Phase 2 demo** (runbook above), then close the phase with the `phase-demo` skill (retro, phase-wide security pass),
then `plan-phase` for Phase 3. Paid runs are the orchestrator's, Haiku only.

## Waiting on the owner

On the board: a monthly spend limit, whether the web chat link stays beside WhatsApp, the GitGuardian false positives, the draft
Hebrew (T102, T105, T201, T203, T209, T211), who may read test chats, the Phase 2 demo with Q4 (D8).

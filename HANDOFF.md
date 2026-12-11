# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-11 (T301 and T307 merged).

## Where we are

**Phase 0 and Phase 1 are closed** (2026-12-02, 2026-12-04): sign-up (emailed code, Google, ADR-028), businesses, job queue, audit,
tenant isolation, `LLMPort`; the Brain as typed tables published as immutable versions (`make demo-salon`, `make demo-versions`);
"שיחת ניסיון", where the receptionist answers in Hebrew from its pinned version (`make eval`, 20 cases).
**Phase 2 (the Brain) is closed** (2026-12-10: the owner's demo went well; retro and security pass in `tasks/T212-judge-and-demo.md`): "מוח עסקי" with suggestions, sources and conflicts (T102,
T201, T209), documents (T206) and websites (T207) read by the worker, `make eval EVAL_ARGS="--set all"` within one cap.
**"הגדרות מזכירה"** (`/businesses/<id>/receptionist`): settings (T211), a profile built by code (T226), describe her in words (T227).

**Phase 3 (receptionist that books) is under way** (plan `docs/plan/phase-3-plan.md`, owner's yes 2026-12-10).
- **T301 (#130), merged 2026-12-11: book in the playground.** "הגדרות מזכירה" sets booking, leads, upselling, outside hours and
  typed handoff rules (one sticky Save); "שיחת ניסיון" offers the demo calendar's free slots as choices, reads back, books only after
  a yes (code refuses `create_booking` unless her last reply named the time), says "booked" only after the calendar confirmed, and
  takes a lead when nothing suits. Prompt `receptionist-v7`, snapshot schema v2, ADR-030, guide `docs/runbooks/book-in-playground.md`.
  Try it: `make demo`, `make start`, publish, then the playground ("אפשר תספורת אישה ביום שלישי?").
- Evidence: CI green; booking eval on Haiku 69/69, completion 27/27 (baseline `booking.baseline.json`); receptionist set re-based on v7;
  verifier 11/13 met, 5 and 13 partly (no live-model chat: cassettes and e2e). Paid ≈ $1.07 (Haiku). Migrations `20261210160000`,
  `20261210160001`, `20261210170000` are applied to the shared local stack.
- Earlier: setup UX T223–T225 (2026-12-10), guide `docs/runbooks/setup-agent.md`.

- **T307 (#129), merged 2026-12-11: "פרסום".** Publish is blocked by four gates (document, critical facts, an open critical
  conflict, a handoff with no "when"); the changes against the live version in owner words; only the draft the owner saw is
  published (409 `draft_changed`); history and restore. Try it: `make start`, "פרסום" in the sidebar.

## In flight

- Nothing. The local demo salon's draft holds the verifier's test edits (a test service, a removed FAQ, Friday to 14:00, men's
  haircut 85, reply length detailed, upselling on); live is v23. Undo them on "מוח עסקי" before `make demo-versions`.
- `docs/product/knowledge_acquisition_notes.md` is an untracked owner file: leave it.

## Next

1. T315 (WhatsApp simulated) takes the migration slot, then T303 (Google Calendar; needs the owner's Google project).

## Waiting on the owner

- **T301 Hebrew drafts** (merged as drafts): the settings and playground strings, the slot choice's weekday, the booking line,
  "רק הבעלים…", and the lead's promise (BEFORE_PILOT, T309). T307's "פרסום" strings (gates, changes, history) and the
  dashboard's "ready to publish" while a gate may block (T307 U7).
- **Setup Hebrew drafts** (merged as drafts, owner's call 2026-12-10): the Strings tables in `tasks/T223-sources-first.md`,
  `tasks/T224-chapters.md` (55 under `Setup.chapters.*`) and `tasks/T225-answer-panels.md` (`Setup.answer.*`, `Catalog.policies.*.panel.*`);
  T224's open D1–D4 and `later`'s unnumbered header; which policies get panels (T225 P1).
- On the board: a monthly spend limit, the web chat link beside WhatsApp, GitGuardian false positives, older Hebrew drafts
  (T102 to T211, T226/T227), who may read test chats, the Phase 2 demo with Q4 (D8).

## Known issues (not blocking)

- Flaky: `tests/integration/test_extraction.py::test_a_rolled_back_attempt_keeps_the_cost_of_the_calls_it_made` (orders
  `llm_calls` by `created_at, id`; failed once in T224's CI, green on rerun).
- Seen once in T223's verification: the receptionist wrote "בטלефון" (Cyrillic inside Hebrew); a not-known turn showed "פרטים
  שהמזכירה השתמשה בהם: 1", where `demo-phase-2.md` says no panel; `make demo-brain FRESH=1` deletes whatever the shared demo account holds.
- `BEFORE_PILOT.md` has T225's three entries: thanks alone on a plain turn (1 of 3 runs, `no-employees-only-me`); panels for the
  policies left to words, and the catalog panel when the agent's panel is malformed (today: none drawn); the label check on the server.

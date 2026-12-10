# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-10 (Phase 2 closed; Phase 3 being planned).

## Where we are

**Phase 0 and Phase 1 are closed** (2026-12-02, 2026-12-04): sign-up (emailed code, Google, ADR-028), businesses, job queue, audit,
tenant isolation, `LLMPort`; the Brain as typed tables published as immutable versions (`make demo-salon`, `make demo-versions`);
"שיחת ניסיון", where the receptionist answers in Hebrew from its pinned version (`make eval`, 20 cases).
**Phase 2 (the Brain) is closed** (2026-12-10: the owner's demo went well; retro and security pass in `tasks/T212-judge-and-demo.md`): "מוח עסקי" with suggestions, sources and conflicts (T102,
T201, T209), documents (T206) and websites (T207) read by the worker, `make eval EVAL_ARGS="--set all"` within one cap.
**"הגדרות מזכירה"** (`/businesses/<id>/receptionist`): settings (T211), a profile built by code (T226), describe her in words (T227).

**Setup UX (spec `docs/plan/setup-ux-plan.md`), all merged 2026-12-10:**
- **T223 (#121), sources first.** A new business opens on מקורות: the website field and drop zone in the chat, "ממשיכים" or
  "אין לי, נמשיך". The agent never asks how the receptionist speaks; "מה עוד חסר" links to "הגדרות מזכירה". Prompts ask-v7, extract-v6.
- **T224 (#124), chapters.** Short chapters, each with a clean chat, recaps whose undos work, thinking stages moved by a real `recorded`
  event, end cards with "ממשיכים", optional questions passed, "להשלמה" asking the clicked item first, the phone "N%" dialog.
- **T225 (#125), answer with a tap.** Under a question: two-button choices, deposit or cancellation with one number, ways to pay
  (plus up to 3 extras the owner named, checked by code: no action word, no condition), the week's hours, a services list. Each is sent
  as one fixed sentence through the same extraction. Prompt `interview-ask-v8` (rule 4: a hedged answer still gets a question).
- Try it: `make start`, a new business, `/businesses/<id>/setup`, "אין לי, נמשיך", answer the hours and policies chapters by tap,
  reload mid-way. Guide: `docs/runbooks/setup-agent.md`.
- Evidence: CI green on each PR (two infra-only reruns: a Docker rate limit, and the flaky test below). Interview eval on Haiku:
  T225's clean run 111/111, safety 3/3, `hedge-not-recorded` and 3 siblings with no fallback; baseline written (55 cases).
  Paid: T223 ≈ $0.035, T224 $0.032, T225 $0.107 (all Haiku). Migrations `20261209120000`, `20261210120000` and
  `20261210140000` are applied to the shared local stack; `make tenant-isolation` after T225: 1031 passed.

## In flight

Nothing. T223–T225 are done; T226/T227 merged earlier. `docs/product/knowledge_acquisition_notes.md` is an untracked owner file: leave it.

## Next

1. **Phase 3 plan** (`plan-phase`): the planner drafts `docs/plan/phase-3-plan.md` on `docs/phase-3-plan`; the rows go on the
   board after the owner's yes, then `next-task`. The owner's own Phase 2 fixes become rows when the owner names them.
2. Phase 3 briefs take in `BEFORE_PILOT.md`'s "Phase 1 security pass, chat" and "Phase 2 security pass" entries.

## Waiting on the owner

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

# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-12 (T315 merged).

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

- **T315 (#132), merged 2026-12-12: a WhatsApp customer, simulated.** `make start`, then `make whatsapp-sim`: type Hebrew as a
  customer of the demo salon, see her replies as WhatsApp shows them (text, buttons, a list), book from a list; `/dup`, `/swap`,
  `/burst`, `/voice`, `/late` show one reply per burst, a fixed line for non-text, nothing after 24 h. Real path: signed webhook,
  stored once, worker turn after a 3 s quiet gap, send at most once; 1.00 USD a day per business. ADR-031, ADR-032, guide
  `docs/runbooks/whatsapp-simulator.md`. Evidence: WhatsApp eval on Haiku 51/51 (safety 3/3, booking 6/6), verifier 13/13 (14 by
  the eval), live transcript `tasks/evidence/T315/`. Paid ≈ $0.10 (Haiku). Migrations `20261211115900`, `20261211120000` applied
  to the shared stack. Restart any `make start` from `main` (an old worker fails the new job kind: gotchas).
- **T307 (#129), merged 2026-12-11: "פרסום".** Publish is blocked by four gates (document, critical facts, an open critical
  conflict, a handoff with no "when"); the changes against the live version in owner words; only the draft the owner saw is
  published (409 `draft_changed`); history and restore. Try it: `make start`, "פרסום" in the sidebar.

## In flight

- Nothing building. T303's brief is written on `task/T303-google-calendar` (session "T303: plan the Google Calendar
  connection"), waiting for the owner's yes. The local demo salon's draft holds the verifier's test edits (a test service, a removed FAQ, Friday to 14:00, men's
  haircut 85, reply length detailed, upselling on); live is v23. Undo them on "מוח עסקי" before `make demo-versions`.
- `docs/product/knowledge_acquisition_notes.md` is an untracked owner file: leave it.

## Next

1. T303 (Google Calendar) takes the migration slot once its brief is approved; re-check its brief against T315's calendar
   and tools changes (`FollowingCalendar`, the worker's `CALENDAR_DEMO`). Then T306, T309; T318 once T303 and the Meta app exist.

## Waiting on the owner

- Decisions of 2026-12-11 are on the board ("Waiting on the owner"): all Hebrew drafts approved; T228 (screen name, `/`
  redirect) logged, not started; no CI split for now.
- Open: GitGuardian false positives; the Meta app and `cloudflared` (after the small tasks); the Google Calendar project
  (before T303's last step); the raw time zone and user ID on the account page.

## Known issues (not blocking)

- Flaky: `tests/integration/test_extraction.py::test_a_rolled_back_attempt_keeps_the_cost_of_the_calls_it_made` (orders
  `llm_calls` by `created_at, id`; failed once in T224's CI, green on rerun).
- Seen once in T223's verification: the receptionist wrote "בטלефון" (Cyrillic inside Hebrew); a not-known turn showed "פרטים
  שהמזכירה השתמשה בהם: 1", where `demo-phase-2.md` says no panel; `make demo-brain FRESH=1` deletes whatever the shared demo account holds.
- `BEFORE_PILOT.md` has T225's three entries: thanks alone on a plain turn (1 of 3 runs, `no-employees-only-me`); panels for the
  policies left to words, and the catalog panel when the agent's panel is malformed (today: none drawn); the label check on the server.

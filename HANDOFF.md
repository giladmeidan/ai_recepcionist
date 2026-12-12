# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-12 (T229 merged).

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
  takes a lead when nothing suits. `receptionist-v7`, ADR-030, guide `docs/runbooks/book-in-playground.md` (`make demo`, `make start`).
- **T315 (#132), merged 2026-12-12: a WhatsApp customer, simulated.** `make start`, then `make whatsapp-sim` (`/dup`, `/burst`,
  `/voice`, `/late`); signed webhook, worker turn after a 3 s quiet gap, send at most once; 1.00 USD a day per business. ADR-031,
  ADR-032, guide `docs/runbooks/whatsapp-simulator.md`; WhatsApp eval 51/51 on Haiku.
- **T307 (#129), merged 2026-12-11: "פרסום".** Publish is blocked by gates (document, critical facts, an open critical
  conflict, a handoff with no "when", and T303's `calendar`); the changes against the live version in owner words; only the
  draft the owner saw is published (409 `draft_changed`); history and restore. Try it: `make start`, "פרסום" in the sidebar.
- **T303 (#133), merged 2026-12-12: connect Google Calendar on "חיבורים".** The owner connects (OAuth, state + PKCE, redirect
  `http://127.0.0.1:3000/auth/google-calendar`, open the app at 127.0.0.1 not localhost); bookings from the playground (owner and
  administrator only) and the WhatsApp worker land in Google; a claim row stops double booking; an expired connection says
  "צריך חיבור מחדש" and she takes a message; "בדיקת חיבור", "ניתוק"; the token sealed (ADR-033, key made by `make up`), ADR-034.
  Guide `docs/runbooks/connect-google-calendar.md`. Verifier 15/15 (fake Google, 0 USD). Run `make up`, then restart `make start`.
- **T230 (#134), merged 2026-12-12: setup spend cap.** The setup interview stops at 0.50 USD a day per business (rolling 24 h,
  `SETUP_DAILY_CAP_USD`): the approved Hebrew line, no model call, nothing written. Guide `docs/runbooks/setup-agent.md`.
- **T229 (#135), merged 2026-12-12: setup agent conversation benchmark.** `make eval EVAL_ARGS="--set conversation"`; today's agent:
  retention 47 %, owner questions 0/21, unnecessary questions 15 %; Sonnet changes none of it (`docs/plan/setup-agent-v2-baseline.md`).

## In flight

- T303's criterion 16 waits for the owner: connect the real Google test account from `make start` and
  follow the runbook's steps (board, "Waiting on the owner"). The local demo salon's draft holds the verifier's test edits (a test service, a removed FAQ, Friday to 14:00, men's
  haircut 85, reply length detailed, upselling on); live is v23. Undo them on "מוח עסקי" before `make demo-versions`.
- `docs/product/knowledge_acquisition_notes.md` is an untracked owner file: leave it.

## Next

1. T306 (the migration slot is free), then T309; T318 once the Meta app exists.

## Waiting on the owner

- Decisions of 2026-12-11 are on the board ("Waiting on the owner"): all Hebrew drafts approved; T228 (screen name, `/`
  redirect) logged, not started; no CI split for now.
- Open: T303's criterion 16 (the real Google connect) and its draft Hebrew; GitGuardian false positives; the Meta app and
  `cloudflared`; the raw time zone and user ID on the account page; rate T229's 18 blind transcripts
  (`tasks/evidence/T229/ratings.csv`, open `key.json` after); the go for Setup Agent v2's next tasks.

## Known issues (not blocking)

- Flaky: `tests/integration/test_extraction.py::test_a_rolled_back_attempt_keeps_the_cost_of_the_calls_it_made` (orders
  `llm_calls` by `created_at, id`; failed once in T224's CI, green on rerun).
- Seen once in T223's verification: the receptionist wrote "בטלефון" (Cyrillic inside Hebrew); a not-known turn showed "פרטים
  שהמזכירה השתמשה בהם: 1", where `demo-phase-2.md` says no panel; `make demo-brain FRESH=1` deletes whatever the shared demo account holds.

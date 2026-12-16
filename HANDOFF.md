# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-16 (T323 merged).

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
- **T307 (#129), 2026-12-11: "פרסום"** behind gates, history and restore. **T324 (#153), 2026-12-15: a returning WhatsApp customer** is told her
  upcoming bookings (calendar-checked once per chat); code refuses a 2nd booking until she named the 1st. `/newchat`, ADR-037, `receptionist-v8`.
- **WhatsApp protection, 2026-12-16.** T320 (#155): per contact a day 25 % of the cap, 61 parts, 40 replies, a wait after 12
  turns in 10 min, then one polite line and silence (`/flood`, `/fast`). T323 (#158), gate G1: no AI budget in a process; every
  call checks the platform's rolling spend (`LLM_PLATFORM_DAILY_CAP_USD`, required outside local); caps per business. ADR-039.
- **T303 (#133), merged 2026-12-12: connect Google Calendar on "חיבורים"** (open the app at 127.0.0.1, not localhost); bookings
  land in Google, a claim row stops double booking, the token sealed (ADR-033, ADR-034). Guide `docs/runbooks/connect-google-calendar.md`.
- **T306 (#145), merged 2026-12-14: "סימולציה"** runs code-made scenarios on the draft (text or WhatsApp); "פרסום" needs ≥ 90% and
  no failed safety check; scripts publish through an audited local-only skip (`APP_ENV=local`). ADR-036, `docs/runbooks/simulation.md`.
- **T238–T241 (#146–#149):** CI 30 → 6.8 min (`tasks/evidence/test-audit-2026-12-13/REPORT.md`).
- **Setup Agent v2.** T229 (#135) measured v1 (retention 47 %, owner questions 0/21); T231 (#136) designed v2, approved 2026-12-12.
  **Rows V1–V3 merged 2026-12-13 behind `SETUP_AGENT_V2=1 make start`** (off by default, v1 unchanged; ADR-035; Hebrew = drafts):
  T233 (#140) replies checked against the rows, owner questions 21/21; T234 (#142) declines and "later" kept, re-asks 11 %;
  T235 (#143) code's one-line offer and a bare "כן" approve exactly it. Retention 87 %; checks 11–12 are T236.
  **T237 (#144), 2026-12-14: row V4.** Chapters shown, not enforced; a chapter's end is answered with no question; reply-v7.

## In flight

- T303's criterion 16 and T306's criterion 13 wait for the owner (board). The local demo salon's draft holds T303's verifier
  edits (a test service, a removed FAQ, Friday to 14:00, men's haircut 85, detailed replies, upselling on; live is v23): undo
  them on "מוח עסקי" before `make demo-versions`. Leave the owner's untracked `docs/product/knowledge_acquisition_notes.md` alone.

## Next

1. T309 ("שיחות"); T318 once the Meta app exists. Billing rows run in their own sessions (`docs/plan/billing-foundation-plan.md`).
2. Setup Agent v2: T236 (partial hours, checks 11–12, full track), then V5/V6 as the owner decides.

## Waiting on the owner

- T323: criterion 12's live paths (board). T320: criterion 19, `/fast` and `/flood 2` on lowered limits (board, "Waiting on the owner"). T324: try `make whatsapp-sim` → book, `/newchat`, "מתי התור שלי?" (restart `make start` first). On the board (T228 logged, not started). Open: T303's criterion 16 (the real Google connect) and its draft Hebrew; T306's criterion 13 and its draft Hebrew; GitGuardian false positives; the Meta app and
  `cloudflared`; the raw time zone and user ID on the account page; rate T229's 18 blind transcripts
  (`tasks/evidence/T229/ratings.csv`, open `key.json` after); the Hebrew drafts of Setup Agent v2 (O4; lists in the T233, T234, T235 and T237 build logs) and, optionally, T233's 12 blind transcripts.

## Known issues (not blocking)

- Flaky: `test_extraction.py::test_a_rolled_back_attempt_keeps_the_cost_of_the_calls_it_made` (T224's CI); `make up` port clash on a runner (T238, rerun).
- T223: "בטלефון" (Cyrillic in Hebrew) seen once; a not-known turn showed a sources panel; `make demo-brain FRESH=1` empties the demo account.

# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-20 (T043 and T331 merged; the live demo is next).

## Where we are

**Phase 0 and Phase 1 are closed** (2026-12-02, 2026-12-04): sign-up (emailed code, Google, ADR-028), businesses, job queue, audit,
tenant isolation, `LLMPort`; the Brain as typed tables published as immutable versions (`make demo-salon`, `make demo-versions`);
"שיחת ניסיון", where the receptionist answers in Hebrew from its pinned version (`make eval`, 20 cases).
**Phase 2 (the Brain) is closed** (2026-12-10; retro and security pass in `tasks/T212-judge-and-demo.md`): "מוח עסקי" with
suggestions, sources and conflicts, documents and websites read by the worker, `make eval EVAL_ARGS="--set all"` within one cap.
**"הגדרות מזכירה"** (`/businesses/<id>/receptionist`): settings (T211), a profile built by code (T226), describe her in words (T227).

**Phase 3 (receptionist that books): every row is merged; it closes on the owner's live demo** (plan `docs/plan/phase-3-plan.md`).
- **T313 (#177):** rehearsed from sign-up to a handoff (`docs/runbooks/demo-phase-3.md`); `receptionist-v9`, a guard on "booked" words, the greeting
  opens each WhatsApp chat. The WhatsApp booking mark (98%) is not met, accepted by the owner; figures in the task's Outcome.
- Booking in the playground (T301, ADR-030), a simulated WhatsApp customer (T315, `make whatsapp-sim`, ADR-031/032),
  "פרסום" with gates (T307), Google Calendar on "חיבורים" (T303, ADR-033/034; open the app at 127.0.0.1), "סימולציה" (T306,
  ADR-036), a returning customer (T324, ADR-037, `/newchat`), per-contact limits (T320), the platform AI budget (T323, ADR-039),
  "שיחות" with pause and take-over (T309, ADR-042) and as a three-panel workspace (T325, #167).
- **T318 (#166):** the WhatsApp card on "חיבורים" (number ID and token, proved with Meta before anything is written, the token
  sealed in `channel_credentials`), a Graph adapter behind `MessagingPort` (sent at most once, keyed on Meta's `error.code`),
  a `whatsapp` publish gate, `make start-live` + `make whatsapp-tunnel` (only the webhook is reachable), runbook
  `docs/runbooks/whatsapp-phone.md`. CI proves it on a fake Graph; Meta only by the owner's phone.
- **Setup Agent v2** rows V1–V4 merged behind `SETUP_AGENT_V2=1 make start` (off by default; ADR-035; Hebrew approved 2026-12-17).
**Billing track: T451–T458 merged 2026-12-16** (plan `docs/plan/billing-foundation-plan.md`, guide `docs/runbooks/billing.md`);
foundations only: no real gateway, no real money, nothing is ever blocked (`BILLING_ENFORCEMENT=shadow` only).

## In flight

- T459's review fixes (32b81682) sit unmerged on `task/T459-billing-page-redesign`, no PR: ask the owner whether that session still owns it.
- **T043 (#179, ADR-044) moved the database logins:** the worker logs in as `aibos_worker` (`WORKER_DATABASE_URL`); `aibos_api` can no longer
  become the job or queue role. The local database has it, so in every checkout bring `main` in and run `make up` once before using the stack.
- **T331 (#181):** the worker's `calendar.reconcile` (every 5 minutes) removes a Google event of ours with no booking. Needs its migration (local: applied).
- Building (#180): T330, she books only on a full read-back and a real yes; its evals and recordings use the shared stack.
- The local demo salon's draft holds T303's verifier edits (a test service, a removed FAQ, Friday to 14:00, men's haircut 85,
  detailed replies, upselling on; live is v23): undo them on "מוח עסקי" before `make demo-versions`.
- Leave the owner's untracked files alone (`docs/product/knowledge_acquisition_notes.md`, `overview/`, two evidence folders).

## Next

1. The owner's live demo (T313 criterion 14, guide `docs/runbooks/demo-phase-3.md`), then the verdict, the retro and the phase close
   (criterion 15, `phase-demo`), then `plan-phase` 4. T330 (#180) merges when its evals are in.
2. Setup Agent v2: T236 (partial hours, checks 11–12, full track), then V5/V6 as the owner decides.
3. Before the first real salon: T322 (WhatsApp cost), then T232 (a salon's own number, 360dialog: the owner's yes).
4. Billing, only on the owner's word: `enforce` (its own row and yes), a real gateway (paid account: the owner's yes).

## Waiting on the owner (the board's table is the list)

- The live demo (T313 14). Criteria: T326 6 and T328 10 (your phone) and the Hebrew drafts; T309 20; T323 12; T320 19; T051 9; T321 19; T331 14 (a real Google calendar).
- T232's 360dialog fee and business question; GitGuardian false positives; the account page's raw time zone.
- The WhatsApp token expires about 2027-02-09; the owner plans a no-expiry system-user token for later testing (runbook).

## Known issues (not blocking)

- Flaky: `test_extraction.py::test_a_rolled_back_attempt_keeps_the_cost_of_the_calls_it_made`; `make up` port clash on a runner.
- The eval-tool tests fail in a worktree whose `.env` has no `APP_ENV=local` (one also wants a model key); CI passes them.
- e2e `--repeat-each` fails every spec on its second round (one `E2E_RUN` tag per run; T318's verifier, V1).
- T223: "בטלефון" (Cyrillic in Hebrew) seen once; a not-known turn showed a sources panel; `make demo-brain FRESH=1` empties the demo account.

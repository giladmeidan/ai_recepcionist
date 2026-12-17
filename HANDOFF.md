# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-17 (T038 merged; T051 and T321 building).

## Where we are

**Phase 0 and Phase 1 are closed** (2026-12-02, 2026-12-04): sign-up (emailed code, Google, ADR-028), businesses, job queue, audit,
tenant isolation, `LLMPort`; the Brain as typed tables published as immutable versions (`make demo-salon`, `make demo-versions`);
"שיחת ניסיון", where the receptionist answers in Hebrew from its pinned version (`make eval`, 20 cases).
**Phase 2 (the Brain) is closed** (2026-12-10; retro and security pass in `tasks/T212-judge-and-demo.md`): "מוח עסקי" with
suggestions, sources and conflicts, documents and websites read by the worker, `make eval EVAL_ARGS="--set all"` within one cap.
**"הגדרות מזכירה"** (`/businesses/<id>/receptionist`): settings (T211), a profile built by code (T226), describe her in words (T227).

**Phase 3 (receptionist that books) is under way** (plan `docs/plan/phase-3-plan.md`); every row but T313 is merged.
- Booking in the playground (T301, ADR-030), a simulated WhatsApp customer (T315, `make whatsapp-sim`, ADR-031/032),
  "פרסום" with gates (T307), Google Calendar on "חיבורים" (T303, ADR-033/034; open the app at 127.0.0.1), "סימולציה" (T306,
  ADR-036), a returning customer (T324, ADR-037, `/newchat`), per-contact limits (T320), the platform AI budget (T323, ADR-039),
  "שיחות" with pause and take-over (T309, ADR-042) and as a three-panel workspace (T325, #167).
- **T318 (#166):** the WhatsApp card on "חיבורים" (number ID and token, proved with Meta before anything is written, the token
  sealed in `channel_credentials`), a Graph adapter behind `MessagingPort` (sent at most once, keyed on Meta's `error.code`),
  a `whatsapp` publish gate, `make start-live` + `make whatsapp-tunnel` (only the webhook is reachable), runbook
  `docs/runbooks/whatsapp-phone.md`. CI proves it on a fake Graph; Meta itself is proved only by the owner's phone run.
- **Setup Agent v2** rows V1–V4 merged behind `SETUP_AGENT_V2=1 make start` (off by default; ADR-035; Hebrew approved 2026-12-17).
**Billing track: T451–T458 merged 2026-12-16** (plan `docs/plan/billing-foundation-plan.md`, guide `docs/runbooks/billing.md`);
foundations only: no real gateway, no real money, nothing is ever blocked (`BILLING_ENFORCEMENT=shadow` only).

## In flight

- Pre-pilot lane (owner, 2026-12-17), three task sessions: T038 merged (#168: framing headers on every web response from
  `next.config.ts`, Next's own 308s excepted, their targets have them); T051 (request limits, 10 businesses per account, no
  migration) and T321 (block a contact; holds the migration slot) building. T459's review fixes (32b81682) are still on
  `task/T459-billing-page-redesign`, not merged, no PR: ask the owner whether that session still owns it.
- The local database has every migration on `main`, T318's included (applied in T318's merge window, 2026-12-17). A `make start`
  was running from the main checkout on an older `main`: pull `main` and restart it before trying T318 or T309.
- The local demo salon's draft holds T303's verifier edits (a test service, a removed FAQ, Friday to 14:00, men's haircut 85,
  detailed replies, upselling on; live is v23): undo them on "מוח עסקי" before `make demo-versions`.
- Leave the owner's untracked files alone (`docs/product/knowledge_acquisition_notes.md`, `overview/`, two evidence folders).

## Next

1. The owner's T318 phone run (criteria 9–13, board), then T313 (judge and demo, full track; `--set all` within one budget).
   A `recipient` refusal or a webhook without `from_user_id` on the real number is a fix task (BEFORE_PILOT, T318).
2. Setup Agent v2: T236 (partial hours, checks 11–12, full track), then V5/V6 as the owner decides.
3. Before the first real salon: T321 (block) and T322 (WhatsApp cost), then T232 (a salon's own number, 360dialog: the owner's yes).
4. Billing, only on the owner's word: `enforce` (its own row and yes), a real gateway (paid account: the owner's yes).

## Waiting on the owner (the board's table is the list)

- T318 criteria 9–13 from your phone and its Hebrew drafts; T309 criterion 20; T323 criterion 12; T320 criterion 19.
- T232's 360dialog fee and business question; GitGuardian false positives; the account page's raw time zone.
- The WhatsApp token expires about 2027-02-09; the owner plans a no-expiry system-user token for later testing (runbook).

## Known issues (not blocking)

- Flaky: `test_extraction.py::test_a_rolled_back_attempt_keeps_the_cost_of_the_calls_it_made`; `make up` port clash on a runner.
- `tests/integration/test_evals.py::test_the_real_sets_all_run_on_the_shared_port_and_every_one_gets_its_line` fails on a
  laptop worktree without a model key (CI passes it).
- e2e `--repeat-each` fails every spec on its second round (one `E2E_RUN` tag per run; T318's verifier, V1).
- T223: "בטלефון" (Cyrillic in Hebrew) seen once; a not-known turn showed a sources panel; `make demo-brain FRESH=1` empties the demo account.

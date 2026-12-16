# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-16 (billing track T451–T458 merged).

## Where we are

**Phase 0 and Phase 1 are closed** (2026-12-02, 2026-12-04): sign-up (emailed code, Google, ADR-028), businesses, job queue, audit,
tenant isolation, `LLMPort`; the Brain as typed tables published as immutable versions (`make demo-salon`, `make demo-versions`);
"שיחת ניסיון", where the receptionist answers in Hebrew from its pinned version (`make eval`, 20 cases).
**Phase 2 (the Brain) is closed** (2026-12-10; retro and security pass in `tasks/T212-judge-and-demo.md`): "מוח עסקי" with
suggestions, sources and conflicts, documents and websites read by the worker, `make eval EVAL_ARGS="--set all"` within one cap.
**"הגדרות מזכירה"** (`/businesses/<id>/receptionist`): settings (T211), a profile built by code (T226), describe her in words (T227).

**Phase 3 (receptionist that books) is under way** (plan `docs/plan/phase-3-plan.md`).
- Merged: booking in the playground (T301, ADR-030), a simulated WhatsApp customer (T315, `make whatsapp-sim`, ADR-031/032),
  "פרסום" with gates (T307), Google Calendar on "חיבורים" (T303, ADR-033/034; open the app at 127.0.0.1), "סימולציה" (T306,
  ADR-036), a returning customer (T324, ADR-037, `/newchat`), per-contact limits (T320) and the platform AI budget (T323, ADR-039).
- **Setup Agent v2** rows V1–V4 merged behind `SETUP_AGENT_V2=1 make start` (off by default; ADR-035; Hebrew = drafts).
**Billing track: all eight rows merged 2026-12-16** (plan `docs/plan/billing-foundation-plan.md`, guide `docs/runbooks/billing.md`);
foundations only: no real gateway, no real money, nothing is ever blocked.
- T451/T454/T456: money in minor units, the catalog and price lock (ADR-038), the pure rating engine (allowances prorated by
  days), `PaymentPort` with a fake. T452/T453: "חיוב" shows the trial and period; the append-only usage ledger.
- T455 (#159, ADR-040): statement preview, adjustments, period close by a cross-tenant tick (`make billing-adjust`, `billing-close`).
  A trial is free; `Allowance.trial_included` is the foundation for billing very high trial usage later.
- T457 (#160, ADR-041): a demo card, charges written before the call and never repeated after an unknown result, dunning
  +1/+3/+7/+14 days then suspended (never canceled), a bill above the plan fee held until released (`make billing-card`, `billing-collect`).
- T458 (#161): `BILLING_ENFORCEMENT=shadow` records, after the reply, what would have been limited; `make billing-shadow`.
  `enforce` is not built and the setting refuses it. Every demo booking shows `feature_not_included` (kept on purpose).

## In flight

- No task is being built; the working branch equals `main` (3124a1d). T303's criterion 16 and T306's criterion 13 wait for the owner (board). The local demo salon's draft holds T303's verifier
  edits (a test service, a removed FAQ, Friday to 14:00, men's haircut 85, detailed replies, upselling on; live is v23): undo
  them on "מוח עסקי" before `make demo-versions`. Leave the owner's untracked `docs/product/knowledge_acquisition_notes.md` alone.
- The billing migrations (T452–T457) reach the owner's local database with `pnpm exec supabase migration up` from the main
  checkout on `main` (as for T323); the billing scripts and `make start` need them first.

## Next

1. T309 ("שיחות"); T318 once the Meta app exists.
2. Setup Agent v2: T236 (partial hours, checks 11–12, full track), then V5/V6 as the owner decides.
3. Billing, only on the owner's word: `enforce` (its own row and yes), a real gateway (paid account: the owner's yes), the
   owner's limits screen. Read `make billing-shadow` over real traffic first. The rest is in `tasks/BEFORE_PILOT.md` (T452–T458).

## Waiting on the owner

- **Billing:** approve the Hebrew drafts of T455 and T457 (lists in their task files' Build logs); name the real "contact us"
  channel; set the real hold threshold (today: overage above the plan fee); walk T458's criterion 14 (`make demo`,
  `BILLING_ENFORCEMENT=shadow make start`, `make whatsapp-sim`, book, `make billing-shadow`).
- T323: criterion 12's live paths. T320: criterion 19 (`/fast`, `/flood 2` on lowered limits). T324: `make whatsapp-sim` → book,
  `/newchat`, "מתי התור שלי?". T303's criterion 16 and draft Hebrew; T306's criterion 13 and draft Hebrew.
- The Meta app and `cloudflared`; GitGuardian false positives; the raw time zone and user ID on the account page; rate T229's
  18 blind transcripts (`tasks/evidence/T229/ratings.csv`); Setup Agent v2's Hebrew drafts (T233–T237 build logs).

## Known issues (not blocking)

- Flaky: `test_extraction.py::test_a_rolled_back_attempt_keeps_the_cost_of_the_calls_it_made`; `make up` port clash on a runner.
- T223: "בטלефון" (Cyrillic in Hebrew) seen once; a not-known turn showed a sources panel; `make demo-brain FRESH=1` empties the demo account.

# Project handoff

One page, 60 lines at most, rewritten at the end of each session (`docs/process/workflow.md`, "Session handoff").
What the project is and how to run it: `CLAUDE.md`. Open and done tasks: `tasks/BOARD.md`. Traps:
`docs/process/gotchas.md`. Last updated: 2026-12-17 (T309 "שיחות" merged).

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
- T309 (#165, ADR-042): "שיחות"; a handoff, the contact-limit line or "השתלטות" pauses her on that chat; owner or administrator
  answers inside 24 h (sent once by the worker) and gives it back. Its migration is not yet on the local database (below).
- **Setup Agent v2** rows V1–V4 merged behind `SETUP_AGENT_V2=1 make start` (off by default; ADR-035; Hebrew = drafts).
**Billing track: all eight rows merged 2026-12-16** (plan `docs/plan/billing-foundation-plan.md`, guide `docs/runbooks/billing.md`);
foundations only: no real gateway, no real money, nothing is ever blocked.
- T451–T456: minor units, catalog and price lock (ADR-038), rating engine, `PaymentPort` fake, "חיוב", the usage ledger;
  statements, adjustments and period close (T455, ADR-040, `make billing-adjust`, `billing-close`).
- T457 (ADR-041): demo card, charges never repeated after an unknown result, dunning then suspended, a held bill
  (`make billing-card`, `billing-collect`). T458: `BILLING_ENFORCEMENT=shadow` only (`make billing-shadow`); no `enforce`.

## In flight

- No task of this orchestrator is being built. The main checkout was found on `task/T459-billing-page-redesign` (T459 is
  "in progress" on the board; #164 merged, a later commit of it is not on `main`): leave it to that session. T303's criterion 16
  and T306's criterion 13 wait for the owner (board). The local demo salon's draft holds T303's verifier
  edits (a test service, a removed FAQ, Friday to 14:00, men's haircut 85, detailed replies, upselling on; live is v23): undo
  them on "מוח עסקי" before `make demo-versions`. Leave the owner's untracked `docs/product/knowledge_acquisition_notes.md` alone.
- The billing migrations (T452–T457) and T309's `20261217120000_conversations_inbox.sql` reach the local database with
  `pnpm exec supabase migration up` from a checkout of `main`, once no other task is testing on the stack; `make start`,
  `make whatsapp-sim` and the billing scripts need them first (a worker without T309's tables fails every WhatsApp claim).

## Next

1. T318 once the Meta app exists; then T313 (judge and demo). T321 (block) and T322 (WhatsApp cost) build on "שיחות".
2. Setup Agent v2: T236 (partial hours, checks 11–12, full track), then V5/V6 as the owner decides.
3. Billing, only on the owner's word: `enforce` (its own row and yes), a real gateway (paid account: the owner's yes), the
   owner's limits screen. Read `make billing-shadow` over real traffic first. The rest is in `tasks/BEFORE_PILOT.md` (T452–T458).

## Waiting on the owner

- **Billing:** approve the Hebrew drafts of T455 and T457 (lists in their task files' Build logs); name the real "contact us"
  channel; set the real hold threshold (today: overage above the plan fee); walk T458's criterion 14 (`make demo`,
  `BILLING_ENFORCEMENT=shadow make start`, `make whatsapp-sim`, book, `make billing-shadow`).
- T309: criterion 20 in `make whatsapp-sim` (board row) and its Hebrew drafts. T323: criterion 12's live paths. T320: criterion 19 (`/fast`, `/flood 2` on lowered limits). T324: `make whatsapp-sim` → book,
  `/newchat`, "מתי התור שלי?". T303's criterion 16 and draft Hebrew; T306's criterion 13 and draft Hebrew.
- The Meta app and `cloudflared`; GitGuardian; the account page's raw time zone; T229's 18 blind transcripts; v2's Hebrew drafts.

## Known issues (not blocking)

- Flaky: `test_extraction.py::test_a_rolled_back_attempt_keeps_the_cost_of_the_calls_it_made`; `make up` port clash on a runner.
- T223: "בטלефון" (Cyrillic in Hebrew) seen once; a not-known turn showed a sources panel; `make demo-brain FRESH=1` empties the demo account.

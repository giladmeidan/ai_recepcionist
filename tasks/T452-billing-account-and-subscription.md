# T452 — Billing account and subscription (billing row B2)

| | |
|---|---|
| Phase | Billing track (owner's go 2026-12-16, `docs/plan/billing-foundation-plan.md`) |
| Track | `full` (database permissions; brief written by the orchestrator on the owner's instruction to orchestrate) |
| Tags | `schema` `security` `ui` |
| Depends on | B1 (commit 26b4c67, ADR-038) |
| Branch | `task/T452-billing-subscription` (local worktree; the orchestrator merges it, do not push) |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
Every business can hold a billing account (the buyer's legal details for a tax invoice) and one live subscription
with a state machine. The owner sees both, read-only except the billing details, on a new screen "חיוב".

### In scope
- Migration: `billing_accounts` (one per business: legal name, tax id, address, billing email, currency default
  `ILS`), `billing_subscriptions` (status `trialing|active|past_due|suspended|canceled`, cycle, anchor date,
  `catalog_version`, `trial_ends_at`, `canceled_at`), `billing_subscription_items` (price id, quantity ≥ 1,
  `active_from` date, `active_to` date null). All with `business_id`, forced RLS, policies of the harness's known
  shapes; unique indexes start with `business_id`; one non-canceled subscription per business (partial unique).
- Who may do what: every member reads the subscription and its items; owner and administrator read and write
  `billing_accounts` (column grants like the root); only the job principal and a server-side service function write
  subscriptions and items. No member writes a status or a price.
- `billing/accounts.py` and `billing/subscriptions.py`: `start_trial(session, business_id, price_ids, today)`,
  `transition(session, subscription, to, reason)` with the allowed edges as a literal table
  (trialing→active|canceled, active→past_due|canceled, past_due→active|suspended|canceled,
  suspended→active|canceled); every change writes an audit event in the same transaction. Price ids are checked
  against the catalog (ADR-038); an unknown id is refused.
- Routes (read: subscription with items and their catalog prices; read and update: billing account), with
  `UserSessionDep`, `AUTH_RESPONSES`, the error envelope; `make contracts`.
- `make demo` / `scripts/demo_salon.py`: the demo salon gets a trial on `plan.placeholder.monthly.ils.v1`
  (repeatable: a second run changes nothing).
- Web: "חיוב" at `/businesses/<id>/billing`: plan name (price id is fine for now), status, current period (from
  `periods.py`), items, and the billing-details form. Hebrew strings are drafts in `apps/web/messages/{he,en}.json`.

### Out of scope
Usage, rating, statements, charges, plan changes by the owner, enforcement, a payment method.

### Acceptance criteria
1. A member of business A cannot read or write B's billing rows (tenant-isolation cases for the 3 tables).
2. An operator or viewer cannot update `billing_accounts`; an owner can; no member can insert or update a
   subscription or item (test as `authenticated`).
3. `transition` refuses an edge not in the table and writes exactly one audit event for an allowed one.
4. `start_trial` refuses an unknown price id and a second live subscription.
5. `make demo` twice leaves exactly one trial subscription on the demo salon.
6. "חיוב" renders in `he` (RTL) and `en`, shows the trial and its period, and saves the billing details.
7. The schema self-check passes with the new tables (update its literals on purpose, as T101 did).

### Files likely touched
`supabase/migrations/<new>`, `apps/api/src/aibos_api/modules/billing/**`, `apps/api/src/aibos_api/app.py` (router),
`tests/tenant-isolation/**`, `tests/integration/test_billing_*.py`, `scripts/demo_salon.py`,
`apps/web/src/app/**/billing/**`, `apps/web/messages/*.json`, `packages/api-contracts/**`, the board row only by the
orchestrator.

### Review panel
`reviewer`; `security-reviewer` (RLS, grants, the job principal); `qa-reviewer` (schema tag); `ux-reviewer` (screen).

### Risks, invariants and what to read first
`db-migration` skill; ADR-017, ADR-019, ADR-020, ADR-038; `test_schema_self_check.py`; the `integrations` tables
(T303) as the nearest pattern for owner/administrator-only rows. Docker is running in this container; run
`make setup` then `make up` in your worktree before integration or tenant-isolation tests.

### Owner approval
Given 2026-12-16 ("start working on this plan", then "orchestrate").

---

## Build log — written by `builder`

---

## Review — one round

---

## Outcome — written by the orchestrator

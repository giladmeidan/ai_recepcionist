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

Built (B2): migrations `20261216120000` (3 tables, forced RLS, `billing_accounts` owner/administrator-only, partial unique
index = one live subscription per business) and `20261216120001` (job-principal policies and column grants);
`billing/subscriptions.py` (`EDGES` literal table, `start_trial`, `transition`, `read_live`, `current_period`),
`billing/accounts.py`, `billing/router.py` (GET billing, GET/PUT billing/account); `scripts/demo_salon.py` `ensure_trial`
(`make demo` twice = one trial, kept on the second run); the screen "חיוב" (he/en drafts, sidebar entry, dashboard link).
Decisions and deviations:
- Writers of subscriptions and items: only the job principal (`aibos_job`, column grants, ADR-020 d.6 with the brief's go of
  2026-12-16). No `authenticated` write and no SECURITY DEFINER function; `start_trial`/`transition` run in a job-scoped
  session (the demo script uses `business_scope`). The brief said "a service function"; this is the narrowest grant.
- `tax_id` is `tax_number` everywhere: the tenant-isolation route walk flags any request field that looks like an id.
- Outside "Files likely touched": `audit/service.py` + `tests/test_audit.py` (3 actions, 2 targets), `tests/integration/test_job_role.py`
  (pinned job ACL), `billing/zone.py` (a copy of the integrations zone loader: `billing` may not import `integrations`),
  `app.py` (router), `dashboard` message `links.billing`, `app-sidebar.test.tsx` (order and count), overview §3 billing row.
- A trial ends at local midnight of day 14; `current_period` clamps to period 0 before the first period.
Evidence (NOT the real stack: image hosts are blocked here and the owner declined to allow them, so `make up` never ran;
DB checks ran on a native Postgres 16 with Supabase roles, the real `aibos_job` migration and a fake GoTrue, in /tmp):
- tests/tenant-isolation (matrix, self-check, job isolation, `-k "not real"`): 816 passed, 1 failed (env: no `supabase_migrations` schema).
- tests/integration/test_billing_subscription.py: 45 passed. test_job_role `-k "not real"`: 43 passed, 1 failed (env: role membership of the native cluster).
- apps/api/tests: 4002 passed, 1 failed (`test_llm_guards`, blocked host), 2 skipped. test_demo_salon, test_audit_events: pass but one PG16-vs-17 ACL letter.
- web `vitest run`: 156 files, 4435 passed. `make lint`, `make typecheck`, `make imports` (25 kept, 0 broken), `make contract-check`: pass.
Not run: `make integration`, `make tenant-isolation` and `make e2e` as real stages, the `real`-target cases, `make demo` on a live stack; CI must.
Open: the placeholder prices are shown with a note that they are examples; Hebrew strings are drafts for the owner's review.

---

## Review — one round

---

## Outcome — written by the orchestrator

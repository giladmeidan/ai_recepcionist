---
id: T452
title: "חיוב" shows the demo salon's trial and its period; billing details saved
group: billing
track: full
tags: schema, security, ui
depends: B1 (commit 26b4c67, ADR-038)
touches:
status: done
lane:
branch: task/T452-billing-subscription
pr: 156
done: 2026-12-16
waits:
spend:
---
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

Built (B2): migrations `20261216120000` (3 tables, forced RLS, `billing_accounts` owner/administrator-only, one live
subscription per business by a partial unique index) and `20261216120001` (job-principal policies and column grants);
`billing/subscriptions.py` (`EDGES` literal table, `start_trial`, `transition`, `read_live`, `current_period`),
`billing/accounts.py`, `billing/router.py`; `scripts/demo_salon.py` `ensure_trial` (`make demo` twice = one trial); the
screen "חיוב" (he/en drafts, sidebar entry, dashboard link), an e2e spec. Fix pass after four reviews: see Review.
Decisions and deviations:
- Only the job principal writes subscriptions and items (`aibos_job`, ADR-020 d.6, the brief's go of 2026-12-16): INSERT of named
  columns, only `trialing`; UPDATE of `status`, `canceled_at`, `updated_at`, never of a canceled row (policies, no trigger: T6).
  No SECURITY DEFINER function; the brief said "a service function". The residual until T043 is in ADR-038 (note of 2026-12-16).
- The fix pass edits migration `...120001` in place: it is not on `main` (PR #156 is a draft). Fix forward if that changes.
- `tax_id` is `tax_number` everywhere: the route walk flags any request field that looks like an id.
- Outside "Files likely touched": `audit/service.py`, `test_audit.py`, `test_job_role.py` (pinned ACL), `identity/businesses.py` and
  `integrations/zones.py` (`business_zone` moved beside `known_time_zones`), `app.py`, dashboard message, `app-sidebar.test.tsx`,
  overview §3 row, ADR-038 note, `tests/e2e/support/admin-sql.ts` (`startTrial`), `test_demo_salon.py`, BEFORE_PILOT.md (one entry).
Evidence (NOT the real stack: image hosts are blocked here and the owner declined to allow them, so `make up` never ran; DB checks
ran on a native Postgres 16 with Supabase roles, the real `aibos_job` migration and a fake GoTrue, in /tmp):
- tenant-isolation + test_job_role + test_billing_subscription (57) + test_demo_salon + test_audit_events, `-k "not real"`: 988 passed,
  3 failed, 14 errors; all environment: no `supabase_migrations` schema, a role membership of the native cluster, a PG16 ACL letter,
  the storage tests (no Supabase Storage).
- apps/api/tests: 4008 passed, 2 skipped, 1 failed (`test_llm_guards`, blocked host `example.invalid`). Web `vitest run`: see report.
- `make lint`, `make typecheck` (with `tsc -p tests/e2e`), `make imports` (25 kept, 0 broken), `make contract-check`: pass.
Not run: `make integration`, `make tenant-isolation`, `make e2e` as real stages, the `real` cases, `make demo` on a live stack; CI must.
Draft Hebrew strings for the owner: `Billing.*` and `Sidebar.billing`, `Dashboard.links.billing` in `apps/web/messages/he.json`.

---

## Review — one round

Four reviews (code, security, QA, UX), no blocker. Findings only; "fixed in" is the commit of the fix pass (below).

**Code**

| # | Finding | Status |
|---|---|---|
| C1 | Billing details accept control and invisible characters (`\u0000` was a 500, `\u202e` was stored) | fixed in the fix pass: Cc, Cs, Cf, Zl, Zp refused before the trim, 422 cases added |
| C2 | `billing/zone.py` copies the integrations loader | fixed: `business_zone` and `UnknownZone` live in `identity/businesses.py`, `integrations/zones.py` re-exports, the copy is deleted |
| C3 | `except IntegrityError` in `start_trial` catches any violation | fixed: only 23505 on `billing_subscriptions_one_live` is `SubscriptionExists` |
| C4 | (found while fixing) `transition` of a canceled row answered `NoSubscription` once the job policy hid it | fixed: a plain read first, `TransitionRefused` for a canceled row |

**Security**

| # | Finding | Status |
|---|---|---|
| S1 | The job's INSERT is table-wide; a canceled subscription can be reopened by the job | fixed: INSERT of named columns only, insert policy `status = 'trialing'`, update policy `using status <> 'canceled'` (no trigger: T6), pinned in `JOB_COLUMN_GRANTS` and `JOB_NARROWED`, tests as `aibos_job` |
| S2 | The job-write residual is not written down | fixed: dated note in ADR-038, migration comment and `subscriptions.py` say owner actions go `require_role` then enqueue (or a definer function) |
| S3 | `ACCOUNT_ROLES` could be narrowed with no test failing | fixed: an administrator reads and saves the details (API test) |

**QA**

| # | Finding | Status |
|---|---|---|
| Q1 | The route test anchors the trial at 2027-03-01 and only exercises the before-anchor fallback; it breaks from 2027-04-01 | fixed: anchored 45 days before the database's local today, the period is computed by hand; one case keeps the before-anchor fallback |
| Q2 | No test of the web save path | fixed: `billing-actions.test.ts` (saved, 422, 403, 404, 401, Auth down, bad id), form tests for invalid, saved, running, error states, a page test for who reads the details |
| Q3 | No e2e spec | fixed: `tests/e2e/billing.spec.ts` (typechecks; not run here, no stack: CI runs it) |
| Q4 | Nothing proves `make demo` and `make demo-salon` call `ensure_trial`; no clock-change trial case | fixed: both commands' tests check the trial line and the row; Jerusalem 2027-03-20 ends 21:00 UTC on 2 April |
| Q5 | No concurrent start/transition test | before pilot (BEFORE_PILOT.md) |

**UX**

| # | Finding | Status |
|---|---|---|
| U1 | The trial shows the end instant, not its last included day; the price id is not shown | fixed |
| U2 | The saved notice is plain text, stays after an edit, and shows what was typed, not what was stored | fixed: kit success alert, cleared on edit, the saved state returns the stored values |
| U3 | No next step for no subscription, past_due, suspended, canceled | fixed: one line each (draft Hebrew) |
| U4 | Wide gap inside dt/dd; no autocomplete; no tax-number format hint | fixed |
| U5 | Only trialing is rendered in tests | fixed: all five statuses and the `price: null` branch |

---

## Outcome — written by the orchestrator

- Merged into `claude/beautiful-archimedes-r9cpcu` (draft PR #156) after one fix pass on four reviews (code, security,
  QA, UX: no blocker). CI green on `3d403e2` (run 49813595785): all ten legs on the real Supabase stack, e2e included.
- CI's first e2e run caught a server crash the unit tests could not: `billing-actions.ts` (a "use server" module)
  exported the field list. Fixed by the orchestrator (`billing-fields.ts`) with a guard test over every "use server" file.
- Before pilot: concurrent start and transition tests (`BEFORE_PILOT.md`). Owner: the draft Hebrew of `Billing.*`.

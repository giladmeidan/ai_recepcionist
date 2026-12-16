# T455 — The statement preview, adjustments, the period close and the billing tick (billing rows B4b + B5)

| | |
|---|---|
| Phase | Billing track (owner's go 2026-12-16, `docs/plan/billing-foundation-plan.md`) |
| Track | `full` (new tenant tables, job grants, a definer function, a cross-tenant loop) |
| Tags | `schema` `security`; the planner proposes `ui` too (two new cards on "חיוב") |
| Depends on | T453 and T454 (both merged on `claude/beautiful-archimedes-r9cpcu`) |
| Branch | `task/T455-billing-statements` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
On "חיוב" the owner sees what the current period would cost now (a preview: computed, never stored, nothing charged) and,
after a period ends, its closed statement: immutable, written once by the job principal, found by a worker tick that
crosses businesses only through one narrow lookup (ADR-039). Completes plan rows B4 and B5, so T457 has a statement.
**Out of scope:** charges, payment methods, dunning, status moves, enforcement (T457); money moved; an operator UI;
reversing an adjustment; the usage-inflation cap (Q2).

### Decisions this brief makes (raise a conflict rather than reopen one)
- **D1** Money is read by owner and administrator only (plan §2 rule 8, the roles of `billing_accounts`): RLS and routes.
- **D2 Adjustments.** No `authenticated` privilege writes one; the job principal does, from a local-only operator script
  (plan §3.3) and from the close (carry-forward). `credit` (amount, currency) or `percent` (basis points), reason (≤200,
  no control characters), source (`operator` | `carry_forward`); append-only. **Pending** until a close consumes it; a
  close consumes all pending and records which. Rejected: a target period per row (races the close, can name a closed one).
- **D3** `billing_subscriptions.next_close_at` (end of the oldest unclosed period; null = due), set by the close; only
  `periods.py` computes periods (rejected: periods again in SQL). **D4** A run closes at most one period, the oldest.
- **D5 (assumed, Q1)** Trial days are not billed: item ranges and the usage window start at the trial's end, in the one
  function that builds `rate()`'s inputs for preview and close. **D6** The close moves no status and charges nothing
  (T457); a canceled subscription is never due.

### Steps (each ends with its checks green)
1. **Migration** (two files, as T452/T453). `billing_adjustments`, `billing_statements`, `billing_statement_lines`:
   `business_id` first in keys, forced RLS, `APPEND_ONLY`, SELECT for owner/administrator, no user write. A statement pins
   subscription, period number, days and instants, catalog version, currency, net, VAT, gross, VAT rate, carry-forward,
   limits exceeded, usage rated, adjustments consumed, fingerprint; unique `(business_id, subscription_id, period_number)`.
   Lines: position, kind, price id, metric, quantity, amount, reason. Job: SELECT on the three and `usage_events`, INSERT
   of named columns on the three, UPDATE of `next_close_at`. `private.billing_due_businesses(max integer)` (definer rules
   of `database.md`): **business ids only**, non-canceled, `next_close_at` null or ≤ `now()`, oldest first, at most `max`
   (1–1000, else refused); EXECUTE to `aibos_api` only (the worker's login, as ADR-032). Self-check and matrices updated.
2. **Service** `billing/adjustments.py`, `billing/statements.py` (`preview`, `close_due_period`). The close, one job
   transaction: lock the subscription; not ended by the database clock → set `next_close_at` only; ended → usage `[start,
   end)`, pending adjustments, `rate()`, statement, lines, any carry-forward, `next_close_at`, one audit event (ids, totals,
   counts; no reason text). `RatingError` → no statement, one `close_failed`, not due for an hour, the job succeeds.
3. **Reconciliation** (BEFORE_PILOT, T453). Ledger source ids against bookings confirmed and parts sent in the period (the
   writers' rules); misses are counts in the closed event and a warning log line, never a usage write. The worker gets the
   ids from a read function in `tools` and in `channels` (`billing` imports identity, audit; rejected: SQL across modules).
4. **Worker.** Job `billing.close_period` (`aibos_workers/billing.py`, in `HANDLERS`); a tick beside the stalled-job sweep,
   serve mode only, every `BILLING_TICK_SECONDS` (300): one lookup on the login, then per id a job-principal transaction
   that `enqueue_once`s the close (lock `billing-close`). A failure is one log line, never the end or a skip of others.
5. **ADR-039** (`new-adr`): the lookup's contract and grant; the loop as the only cross-business reader, holding only that
   call; every write under one business's job principal; the residual until T043 (code on `aibos_api` learns which are
   due); the grants (ADR-020 note); rejected: Procrastinate `periodic` (a job has one business, ADR-018) and a
   per-business self-rescheduling chain (a lost chain silently stops billing). ADR-038 note, overview §3.
6. **Routes, screen.** `GET .../billing/preview` (lines, totals, carry-forward, limits exceeded, as-of, placeholder flag;
   null with no subscription; a stable code if not rateable), `GET .../billing/statements` (newest first, ≤24, lines);
   `make contracts`. "חיוב", owner and administrator only: a preview card ("not a bill, nothing charged") and closed
   statements with an empty state. Draft Hebrew.
7. **Scripts** (local only, `demo_salon.py`'s refusals). `make billing-adjust` (`--credit-minor N` | `--percent-bp N`,
   `--reason`), as the job, audited with a null actor. `make billing-close`: moves the demo salon's billing one cycle back
   locally (`docker exec psql` as `/newchat`: anchor, trial, items, usage, statements; `next_close_at` null), runs one tick
   and the close, prints the statement; `--no-age`; refuses an anchor day after 28. `docs/runbooks/billing.md`, CLAUDE.md.

### Acceptance criteria
1. After `make whatsapp-sim` and a booking, the owner's preview shows base or proration, usage against the prorated
   allowance, overage when over, VAT and total, equal to `rate()` on the same inputs; nothing is written.
2. Operator and viewer 403, non-member 404, no subscription a null preview; a lost price id the stable code, never a 500.
3. No `authenticated` role writes the three tables; B's members read none of A's; an operator or viewer reads none.
4. `make billing-adjust --credit-minor 5000`: a credit line on the preview, one audit event; another currency is refused.
5. After the period ends one run writes one statement whose fingerprint equals `rate()` recomputed from stored inputs; a
   second run, a duplicate job and two concurrent runs (two sessions) write nothing more.
6. Usage just before `period.end` is in it, at `period.end` in the next; a row after the close never changes it. A credit
   above the net gives net 0 and a carry-forward the next statement consumes; nothing is consumed twice.
7. Not ended: no statement, `next_close_at` = period end. Canceled: never due. Trial days not billed (D5). A rating
   failure: no statement, one `close_failed`, not due for an hour, no retry.
8. A booking whose usage row was lost (T453's fault injection) is one missing `booking.confirmed`; a clean period, zeros.
9. The lookup: ids of due businesses only, ≤ `max`; refuses 0 and 1001; only `aibos_api` executes it; self-check pinned.
10. A tick enqueues one close per due business, a second none; a failing business never stops the next; no tick in drain.
11. The job role: its own business only; no UPDATE or DELETE on the three tables; on subscriptions, T452's columns and
    `next_close_at` only; an insert for another business is refused.
12. `make billing-close` twice: two consecutive statements; `--no-age` then writes nothing; refused off a local stack.
    "חיוב" shows the preview and a closed statement in `he` (RTL) and `en` (e2e). ADR-039 is in the pull request.

### Files likely touched
Two migrations; `modules/billing/{statements,adjustments,router,subscriptions}.py`, `audit/service.py`, one read function
in `tools/` and `channels/`, `core/settings.py`; `aibos_workers/{billing,worker}.py`; `scripts/billing_{adjust,close}.py`,
`Makefile`, `CLAUDE.md`; `tests/{tenant-isolation,integration}/**`, `tests/e2e/{billing.spec.ts,support/admin-sql.ts}`; web
billing components, api, page, `messages/*.json`; `packages/api-contracts`; ADR-039, -020, -038, overview, runbook.

### Tests
Unit: inputs builder (trial clip, pending set), script refusals. Integration (real Postgres, RLS on): 1, 2, 4–8, 10 (tick
through a serving worker). Tenant isolation: 3, 9, 11. E2E and vitest: 12 and the screen's states. No model call.

### Review panel
`reviewer`. `security-reviewer`: a cross-tenant definer, new job write grants, no user writes money. `qa-reviewer`:
the tags; concurrency, period edges, idempotency. `ux-reviewer`: two cards on "חיוב" (no design screen: follow T452's).

### Risks, invariants and what to read first
Invariant 1 (RLS, no service role), "closed is closed" (plan §2.5), integer money, the DB clock. Read plan §3, ADR-018,
-020, -032, -038, T452/T453 migrations and self-check, `worker.py`, `enqueue_once` (a running job holds no lock), the
`db-migration` skill. One worker process: keep the close short. A split (steps 1–2, 6, adjust as T455a): not recommended.

### Questions for the owner
- **Q1 Trial.** Are trial days, and the usage in them, free (D5, recommended)? Work can start on D5.
- **Q2 Inflation cap** (BEFORE_PILOT, T453). Recommend deciding it in T457, before money moves; statements only record.
- **Q3 Grants** (step 1's job grants and lookup, residual until T043): needed before the build.

### Owner approval
Needed (`schema`, `security`, new job write grants, ADR-039) · Given on: —

---

## Build log — written by `builder`

---

## Review — one round

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

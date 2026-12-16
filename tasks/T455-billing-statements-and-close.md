# T455 — The statement preview, adjustments, the period close and the billing tick (billing rows B4b + B5)

| | |
|---|---|
| Phase | Billing track (owner's go 2026-12-16, `docs/plan/billing-foundation-plan.md`) |
| Track | `full` (new tenant tables, job grants, a definer function, a cross-tenant loop) |
| Tags | `schema` `security` `ui` (owner, 2026-12-16) |
| Depends on | T453 and T454 (both merged on `claude/beautiful-archimedes-r9cpcu`) |
| Branch | `task/T455-billing-statements` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
On "חיוב" the owner sees what the current period would cost now (a preview: computed, never stored, nothing charged) and,
after a period ends, its closed statement: immutable, written once by the job principal, found by a worker tick that
crosses businesses only through one narrow lookup (ADR-040). Completes plan rows B4 and B5, so T457 has a statement.
**Out of scope:** charges, payment methods, dunning, status moves, enforcement, the inflation cap (all T457); money moved;
an operator UI; reversing an adjustment; any screen for the trial threshold beyond the preview's lines.

### Decisions (the owner's of 2026-12-16 marked; raise a conflict rather than reopen one)
- **D1** Money is read by owner and administrator only (plan §2 rule 8, the roles of `billing_accounts`): RLS and routes.
- **D2 Adjustments.** No `authenticated` write; the job principal writes them from a local operator script (plan §3.3)
  and the close (carry-forward): `credit` (amount, currency) or `percent`, reason (≤200, no control characters), source;
  append-only; pending until a close consumes all pending and records which. Rejected: a target period per row (races).
- **D3** `billing_subscriptions.next_close_at` (end of the oldest unclosed period; null = due; never for a canceled one),
  set by the close; only `periods.py` computes periods (rejected: periods again in SQL). **D4** One period per run.
- **D5 Trial (owner: "free, but leave an option to bill for really high usage, just the foundation").** Trial window
  `[period 0 start, trial_ends_at)` (assert it fits in period 0); its days and usage are not billed (items and usage start
  at its end). Foundation: optional `Allowance.trial_included` (units free over the whole trial, not prorated; refused
  without an `overage`); usage above it is a `trial_overage` line (new kind, that metric's block price, no plan fee);
  unset, no line. A period wholly in the trial still gets one statement (zero, or only those lines). The placeholder
  catalog leaves it unset. **Lock:** the fingerprint omits that field when unset (`"overage": null` stays in), so no
  committed fingerprint changes and the lock is not regenerated; setting it on a locked id fails, so it needs a new id.

### Steps (each ends with its checks green)
1. **Migration** (two files, as T452/T453). `billing_adjustments`, `billing_statements`, `billing_statement_lines`:
   `business_id` first in keys, forced RLS, `APPEND_ONLY`, SELECT for owner/administrator, no user write. A statement pins
   subscription, period (number, days, instants), catalog version, totals, VAT rate, carry-forward, limits exceeded, usage,
   adjustments consumed, fingerprint; unique `(business_id, subscription_id, period_number)`. Lines: position, kind
   (incl. `trial_overage`), price id, metric, quantity, amount, reason. Job: SELECT on the three and `usage_events`,
   INSERT of named columns on the three, UPDATE of `next_close_at`. `private.billing_due_businesses(max integer)` (definer
   rules of `database.md`): **business ids only**, non-canceled, `next_close_at` null or ≤ `now()`, oldest first, ≤ `max`
   (1–1000, else refused); EXECUTE to `aibos_api` only (worker's login, as ADR-032). Self-check.
2. **Catalog and rating** (D5): the field, the fingerprint rule, `rate()` taking trial usage; an ADR-038 note.
3. **Service** `billing/{adjustments,statements}.py`. The close, one job transaction: lock the subscription; not ended by
   the DB clock → `next_close_at` only; ended → usage, pending adjustments, `rate()`, statement, lines, carry-forward,
   `next_close_at`, one audit event (no reason text). `RatingError` → one `close_failed`, an hour's wait, job succeeds.
4. **Reconciliation** (BEFORE_PILOT, T453). Ledger source ids against bookings confirmed and parts sent in the period (the
   writers' rules); misses are counts in the closed event and a warning log line, never a usage write. The worker gets the
   ids from a read function in `tools` and in `channels` (`billing` imports identity, audit; rejected: SQL across modules).
5. **Worker.** Job `billing.close_period` (`aibos_workers/billing.py`, in `HANDLERS`); a tick beside the stalled-job sweep,
   serve mode only, every `BILLING_TICK_SECONDS` (300): one lookup on the login, then per id a job-principal transaction
   that `enqueue_once`s the close (lock `billing-close`). A failure is one log line, never the end or a skip of others.
6. **ADR-040** (`new-adr`): the lookup's contract and grant; the loop as the only cross-business reader, holding only that
   call; writes only as one business's job principal; residual until T043 (`aibos_api` code learns which are due); grants
   (ADR-020 note); rejected: Procrastinate `periodic` (ADR-018), a per-business chain (a lost one stops billing). Overview.
   BEFORE_PILOT: T453 trigger → T457; add adjustment reversal, a real operator path, trial→active, `next_close_at` index.
7. **Routes, screen.** `GET .../billing/preview` (lines, totals, carry-forward, limits exceeded, as-of, placeholder flag;
   null with no subscription; a stable code if not rateable), `GET .../billing/statements` (newest first, ≤24, lines);
   `make contracts`. "חיוב", owner and administrator only: a preview card ("not a bill, nothing charged") and closed
   statements with an empty state; a label per line kind. Draft Hebrew.
8. **Scripts** (local only, `demo_salon.py`'s refusals). `make billing-adjust` (`--credit-minor`|`--percent-bp`, `--reason`)
   as the job, null actor. `make billing-close` moves the demo salon's billing one cycle back (`docker exec psql` as
   `/newchat`: anchor, trial, items, usage, statements; `next_close_at` null), runs a tick and the close, prints the
   statement; `--no-age`; refuses an anchor day after 28. `docs/runbooks/billing.md`, CLAUDE.md.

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
7. Not ended: no statement, `next_close_at` set. Canceled: never due. Rating failure: one `close_failed`, an hour's wait.
8. Trial, with a test catalog: threshold unset → trial days and usage unbilled, a period wholly in the trial a zero
   statement; set → only usage above it as `trial_overage` at the block price (exactly at it: no line), no plan fee. The
   committed lock passes unchanged; `trial_included` added to a locked id fails the lock test.
9. A booking whose usage row was lost (T453's fault injection) is one missing `booking.confirmed`; a clean period, zeros.
10. The lookup: ids of due businesses only, ≤ `max`; refuses 0 and 1001; only `aibos_api` executes it; self-check pinned.
11. A tick enqueues one close per due business, a second none; a failing business never stops the next; no tick in drain.
12. The job role: its own business only; no UPDATE or DELETE on the three tables; on subscriptions, T452's columns and
    `next_close_at` only; an insert for another business is refused.
13. `make billing-close` twice: two consecutive statements; `--no-age` then writes nothing; refused off a local stack.
    "חיוב" shows the preview and a closed statement in `he` (RTL) and `en` (e2e). ADR-040 is in the pull request.

### Files likely touched
Two migrations; `modules/billing/{catalog,rating,statements,adjustments,router,subscriptions}.py`, `audit/service.py`, a
read function in `tools/`, `channels/`; `core/settings.py`; `aibos_workers/{billing,worker}.py`; `scripts/billing_*.py`,
`Makefile`, `CLAUDE.md`; `tests/{tenant-isolation,integration,e2e}/**`, `apps/api/tests/test_billing_*`; web billing files,
`messages/*.json`; `packages/api-contracts`; ADR-040, -020, -038, overview, runbook, `tasks/BEFORE_PILOT.md`.

### Tests
Unit: inputs builder, `rate()` trial lines, the fingerprint rule (8), script refusals. Integration (real Postgres, RLS):
1, 2, 4–7, 9, 11 (tick through a serving worker). Tenant isolation: 3, 10, 12. E2E and vitest: 13 and the screen states.

### Review panel
`reviewer`; `security-reviewer` (cross-tenant definer, job write grants); `qa-reviewer` (concurrency, edges, trial);
`ux-reviewer` (two cards on "חיוב"; no design screen exists: follow T452's and `docs/design-system.md`).

### Risks, invariants and what to read first
Invariant 1 (RLS, no service role), "closed is closed" (plan §2.5), integer money, the DB clock. Read plan §3, ADR-018,
-020, -032, -038, T452/T453 migrations and self-check, `worker.py`, `enqueue_once` (a running job holds no lock),
`db-migration`. One worker process: keep the close short. Split (steps 1–3, 7 as T455a): possible, not recommended.

### Owner approval
Given 2026-12-16: Q1 (D5), Q2 (cap in T457), Q3 (grants, lookup, residual in ADR-040), the `ui` tag and the panel.

---

## Build log — written by `builder`

**Built.** Migrations `20261216150000/150001` (renumbered after T323 took 140000): `next_close_at`, `billing_adjustments`, `billing_statements`, `billing_statement_lines` (RLS, owner/admin read, no user write), the definer `private.billing_due_businesses` (ids only, 1..1000, `aibos_api` only), job grants (column-level INSERT, UPDATE of `next_close_at`). `billing/`: `statements.py` (one computation for `preview` and `close_period`), `adjustments.py`, trial rating (`Allowance.trial_included`, `trial_overage`; the fingerprint omits it when unset, lock unchanged), two routes (`/billing/preview`, `/billing/statements`, owner and administrator). Worker: `billing.close_period` and `billing_tick` (lookup on the login, one job per business, `queueing_lock`), `BILLING_TICK_SECONDS`. Reconciliation counts misses through two readers (`tools`, `channels`) handed in by the worker. Web: preview and closed-statement cards (he, en). `make billing-adjust`, `make billing-close`, `docs/runbooks/billing.md`, ADR-040 (+ notes in ADR-020, 038, overview, BEFORE_PILOT).
**Decisions.** The close takes `now` as a parameter (the handler passes the database's `now()`); a failed rating writes one `close_failed` audit event and waits an hour; reconciliation runs in a savepoint so a fault never undoes a close; the tick stops by an event, not by cancel (a cancelled lookup made psycopg log after "worker stopped": found by `test_worker_process`, flaky until fixed). The reason of an adjustment is checked for Cc/Cs/Cf/Zl/Zp before trimming (`clean_reason`).
**Deviations.** Files outside "Files likely touched", each forced by the schema or the contract: the T452/T453 test files and `test_job_role.py`, `test_job_queue.py`, `test_worker_process.py` (new table, grants, job name), `chat/failure.ts` (+ `ErrorCode.BILLING_NOT_RATEABLE`), `included_units(floor=)`, `period_sources` and `clean_reason` made public. No decision of the brief changed.
**Commands (native PostgreSQL 16, no stack).** `make lint` clean; `make typecheck` Success (357 files, web, e2e tsc); `make imports` 26 kept, 0 broken; `make contract-check` in sync; `apps` + `packages` pytest 4477 passed, 2 failed (`test_settings` list: mine, fixed; `test_llm_guards` blocked host: environment); `apps/workers` 221 passed; web vitest 4543 passed; integration `test_billing_close` 42, `test_billing_scripts` 3 (+11 unit), `test_billing_subscription/usage`, `test_job_role` (ACL test passes with T455 entries) all passed.
**Not run / environment only.** `make e2e` (no stack; `tests/e2e/billing.spec.ts` extended for the preview and a closed statement in he and en, type-checked only). Full `tests/integration`: 180 failed, 14 errors, none in billing: evals (need `supabase_admin` psql), identity, auth_context, stack_script and stack_surface (Docker), ACL letter `m` (PG 16 vs 17: audit_events, businesses, llm_calls, queue_schema), the `real` rows of `test_job_role`, `test_zones`, `test_proposals` no-break-space checks, `test_throwaway_db`. `tests/tenant-isolation`: 933 passed, 2 failed, 14 errors (the supabase_migrations schema, Storage). `test_worker_process` SIGTERM/SIGINT and the drain test pass only where the database holds the T455 migration (here `postgres` does not: the tick's lookup logs a failure); CI's fresh stack has it.
**Open questions.** Settle margin for a usage transaction that commits after `period.end` (BEFORE_PILOT); when a trial becomes `active` (B6); whether the cap and abuse exclusion (T457) should read `statements` limits.

---

## Review — one round

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

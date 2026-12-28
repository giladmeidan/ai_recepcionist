---
id: T455
title: The statement preview, adjustments, period close and the cross-tenant tick (ADR-040)
group: billing
track: full
tags: schema, security, ui
depends: T453 and T454 (both merged on `claude/beautiful-archimedes-r9cpcu`)
touches:
status: done
lane:
branch: task/T455-billing-statements
pr: 159
done: 2026-12-16
waits:
spend:
---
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

**Fix pass (after the panel).** Done: percent adjustments over 100% refused at write time (subscription row locked, serialises with the close); one count for the bill and the usage cards (`period_windows`: the preview card now holds the usage against the prorated allowance, the T453 card shows only when there is no estimate); any close error records `close_failed` once and waits an hour; wall-clock tests made date-independent; production-path test (tick, real queue, handler, one statement); lookup order/limit; real reconciliation readers with data; the QA minors; the preview 409 declared in the contract; SimError caught in `billing_close.py`; ADR-040, BEFORE_PILOT and the runbook say what a late usage row really does (never billed, never flagged). CI items: e2e `startTrial` wrote the trial end at UTC midnight, which the engine refuses for a business in Jerusalem (preview 409); it now ends at the business's own midnight, with an integration test of that 409. Shutdown: ticks stop by an event and are awaited before "worker stopped"; deterministic test of that order.
Web: money never wraps and keeps its sign (`bdi`, nowrap, `signDisplay`), plan/add-on lines show the price id, lines are a table with caption, adjustment reasons isolated (none: "adjustment"), closed-on date, as-of on its own line, trial note tense by the business's day, `format.list`, no VAT note or zero totals in an empty preview, a failed preview or statements read is that card's error and the details form stays. Not fixed: nothing from the list; `make e2e` and the stack-dependent tests could not run here. Checks: lint, typecheck (python, web, e2e tsc), imports, contract-check, mypy tests/integration + tenant-isolation clean; apps+packages 4524 passed, 1 environment failure (`test_llm_guards`, blocked host; `test_worker_process` preflight-bound timing test failed once under load, passes alone); web vitest 4561 passed; billing integration files, `test_job_role` (non-`real`) pass apart from the PG16 `postgres` member and a missing `LLM_PLATFORM_DAILY_CAP_USD` in `test_job_principal` (environment).
**Hebrew copy changed (drafts for the owner; he / en):**
- usage.trial: "שימוש בתקופת הניסיון" / "Used during the trial"
- preview.notABill: "זו אינה חשבונית אלא הערכה: כך נראה החיוב לתקופה הזו לפי השימוש עד עכשיו. שום דבר לא מחויב." / "This is not a bill but an estimate: what this period comes to with the usage so far. Nothing is charged."
- preview.unavailableTitle: "אי אפשר להעריך את החיוב כרגע" / "We can't estimate the bill right now"
- preview.unavailable: "משהו בהגדרות המנוי או במחירים שלו לא מסתדר, ולכן אי אפשר לחשב את ההערכה. שום דבר לא חויב. צרו איתנו קשר ונסדר את זה." / "Something in the subscription's settings or prices doesn't add up, so the estimate can't be worked out. Nothing was charged. Contact us and we will sort it out."
- preview.errorTitle / error: "לא הצלחנו לקרוא את ההערכה" + "אפשר לרענן את הדף בעוד רגע. שאר הפרטים בדף תקינים." / "We couldn't read the estimate" + "Try refreshing the page in a moment. The rest of the page is fine."
- preview.trialNote / trialOver: "תקופת הניסיון נמשכת עד {date}. הימים והשימוש בה לא מחויבים, ומה שכלול במנוי מחושב רק לימים שאחריה." / "...הסתיימה ב־{date}..." ; en "The trial runs until / ended on {date}. Its days and usage are not billed, and what the subscription includes is counted only for the days after it."
- preview.limits: "חרגתם ממה שכלול ב{metrics}, אבל עדיין אין מחיר לתוספת הזו, ולכן לא נוסף חיוב." / "You went past what is included for {metrics}, but there is no price for the extra yet, so nothing was added to the bill."
- preview.empty: "עד עכשיו אין חיוב בתקופה הזו." / "Nothing to pay so far this period."
- statements.lead: "כל תקופה נסגרת פעם אחת, אחרי שהיא נגמרת, ומה שנסגר לא משתנה. הסיכום של תקופה אינו חשבונית." / "Each period is closed once, after it ends, and what was closed never changes. A period summary is not an invoice." ("דף חשבון" is now "סיכום")
- statements.empty: "עוד לא נסגרה אף תקופה. הסיכום הראשון יופיע אחרי שהתקופה הראשונה תסתיים." / "No period has closed yet. The first summary appears after the first period ends."
- statements.closedOn "נסגרה ב־{date}" / "Closed on {date}"; linesCaption "פירוט החיוב לתקופה {range}" / "Charges for the period {range}"; errorTitle/error "לא הצלחנו לקרוא את התקופות שנסגרו" + the same refresh line / "We couldn't read the closed periods" + the same.
- lines.item "פריט" / "Item"; lines.amount "סכום" / "Amount"; lines.adjustment "התאמה" / "Adjustment"; lines.proration "{what} (חלק מהתקופה)" / "{what} (part of the period)".
- lines.overage: "{metric} מעבר למה שכלול: {blocks} חבילה נוספת אחת / # חבילות נוספות" / "{metric} beyond what is included: # extra pack(s)" ("בלוק" is now "חבילה נוספת"); lines.trialOverage the same with "מעבר למה שהניסיון כולל" / "beyond what the trial includes".
- lines.unknownPrice: "מחיר שכבר לא ברשימת המחירים" / "A price that is no longer on the price list" ("קטלוג" removed).

---

## Review — one round

### QA (qa-reviewer)

Read, not run (no stack): every test file in the brief's list. Ran the 34 unit tests of `test_billing_trial`, `test_billing_scripts` (unit) and `test_billing_tick`: green. Sound and checked: concurrent close (three sessions on the pool, lock then unique key; the injected `now` everywhere in `test_billing_close` except the two below), usage at `end-1s`/`end`/after-close, a credit above the net with its carry consumed once (counted per adjustment), backoff at +30 min and +1 h, canceled never due or closed, lookup bounds 0/-1/1001/null and 1/1000, EXECUTE ACL (login only, PUBLIC and `authenticated` out, job role out), pg_temp planting, trial unset/1000/1001/1101, lock unchanged and refused on a locked id, reconciliation zero and one-missing, operator/viewer 403 and stranger 404 on both routes, `--drain` runs no tick (the guard removed turns it red), the e2e in he and en, three roles in the tenant-isolation read matrix.

**blocker**
1. `tests/integration/test_billing_close.py:567-582` and `:605-621` depend on the wall clock and go red on 2027-02-09 22:00 UTC (about eight weeks). `test_the_due_businesses_are_found_by_the_lookup_then_not` closes at `END_0 - 3d`, which sets `next_close_at = END_0`, then asserts the business is NOT in the lookup; the lookup uses the database's `now()`, so once `now() >= END_0` it is due and the assert fails. `test_a_tick_queues_one_close...` asserts `close_period_now` gives `not_ended` ("the database's clock is before 2027") and the business not due afterwards; after 2027-02-09 it closes period 0 and, after 2027-03-09, is due again. Fix: anchor those two tests on the real today (as `test_the_preview_route...` does with `local_today()`), or set `next_close_at` far in the future (year 2100) by SQL.

**major**
2. Acceptance 11 ("tick through a serving worker") and the whole production path are never run: tick -> real `enqueue_once` under the job principal -> `billing.close_period` handler -> `close_period_now(sources=period_sources)`. `handle_billing_close` has no test that calls it; `billing_tick` runs only against `WaitingQueue`, a fake that assumes the real adapter's answers (`queueing_lock`, the empty `ClosePayload` serialising with `extra=forbid`, the job-role's grant on the queue enqueue). A wiring fault here writes no statement in production and every test stays green. Missing: one integration test that runs `billing_tick` on the real `ProcrastinateJobQueue` in a throwaway queue schema (a second tick queues nothing), then `run_worker(wait=False)` or the handler with a real `JobContext`, and checks the statement exists.
3. Acceptance 10 ("ids of due businesses only, at most `max`"): no test has two businesses. With one business, deleting `limit billing_due_businesses.max` or the `order by` stays green (`test_the_lookup_returns_business_ids_only...` asserts `[billing.business]` for `max=1`). Missing: three businesses, two due and one not (a future `next_close_at`), `max=1` returns exactly the oldest (null-first/oldest `next_close_at`), `max=1000` returns the two and not the third.
4. Acceptance 9 and the reconciliation's real readers: `confirmed_booking_keys` and `sent_part_ids` (`tools/usage_reads.py`, `channels/usage_reads.py`) have no test with data. The close tests pass a fake `reader([...], [...])`; the script test runs the real readers on a demo salon that has no bookings or parts. Inputs that slip through: a `booking_key` whose format differs from the ledger's `source_id` (every booking reported missing, or none), an owner-channel (playground) booking counted, `failed`/`unknown` parts counted, a `created_at` at `end` counted in the wrong period, a read in the wrong business. Missing: integration test with real `bookings`/`channel_messages` rows through the real booking/outbox writers (T453's fault injection: lose one usage row, expect one missing), plus the period bounds and the owner-channel and status exclusions.

**minor**
5. A failed rating (`test_a_period_that_cannot_be_rated...`) has no pending adjustment: nothing proves a `close_failed` leaves a credit pending and unconsumed (and writes no carry-forward). A pending adjustment in another currency, which makes `_computed` raise `RatingError` every hour (`statements.py` currency check), is also untested.
6. The trial boundary is tested only at hours away (`TRIAL_END - 1h`, `+1 day`), not at `TRIAL_END - 1s` and `TRIAL_END` as the period end is; a `<=` slip would double-count a row at the instant. A trial that does not end at a local midnight (the `local.time() != time(0)` branch, an hourly `close_failed`) has no integration test either.
7. Month-end clamp and DST at the close level: every close test uses anchor 10 January and stays in winter time (`ANCHOR`, `END_*`). `next_close_at` after a close and two consecutive statements (`period_start` of n+1 equals `period_end` of n, no gap, no overlap) on an anchor of 31 January (Feb 28) and on one that crosses 26 March 2027 are untested here; only `test_billing_periods.py` covers the arithmetic. The script refuses day > 28, so the demo cannot show it either.
8. No administrator on the routes: `test_an_operator_or_viewer_reads_no_money` rejects two roles, the owner is the only caller allowed, and an owner-only guard would pass. Add `administrator` -> 200 on `/preview` and `/statements`. `list_statements` limit (24) and an over-bound `credit_minor` (`10**12 + 1`, bool) are untested.
9. Timing: `test_a_serving_worker_ticks...` (`served >= 3` in 0.2 s at 20 ms) and `test_the_loop_ticks_at_once...` (`sleep(0.15)`, `>= 4`) depend on scheduler speed on a loaded CI runner; assert on an event or a counter reached with `wait_for`. The shutdown branch that cancels a tick that does not finish within `TICK_STOP_SECONDS` is untested. `test_billing_close_refuses_a_day_after_the_28th...` ends with `assert anchor != ["2026-11-30"]`, which asserts nothing about the script.
10. `test_a_credit_above_the_net...` and `test_two_runs_at_once` never run `add_adjustment` concurrently with a close; the design (consumption by id, read committed) looks safe, but the property "an adjustment added during a close is listed by exactly one statement, now or next" is unproven.

Gate: all new files sit under `tests/integration`, `tests/tenant-isolation`, `apps/*/tests` and `tests/e2e`, which the stages collect; `test_billing_scripts.py` exists in both `apps/api/tests` and `tests/integration` (different sessions, no clash today). Nothing prints `SKIP` for them. The e2e writes its closed statement by SQL (`closeFirstPeriod`), so it proves the screen, not the close; acceptable, the close is the integration tests'.

Counts: 1 blocker, 3 major, 6 minor. Verdict: changes needed.

### UX (ux-reviewer)

**How checked.** Read the diff, T452's screen and `docs/design-system.md` (no design file exists for "חיוב", as the brief says).
Web unit tests for billing and `chat/failure` pass (109). The Supabase stack cannot run, so I rendered `BillingScreen` with mocked
data to static markup (a throwaway test, deleted; nothing in the tree changed), compiled the app's own Tailwind CSS and
screenshotted it in headless Chrome at 375 and 1024 px, he (RTL) and en: full, empty preview, not rateable, no subscription.
Screenshots: `tasks/evidence/T455/review/billing-*.png` (static markup, not the served app: no focus, no real fonts).
Passes: `dir`/`lang` come from the layout; only logical/flex classes, no `left`/`right`, no hex; `Card`, `Alert`, `Badge` from
`@aibos/ui`; both locale files have the same new keys; the period range and trial day use the local calendar days (UTC
rendering of a date, as T452); "as of" uses the business zone; no horizontal scroll at 375; the `billing_not_rateable` 409
is an in-page warning, not a crash; no subscription, no statements and not-rateable each have a message.

**Blocker**: none.

**Major**
1. `billing-money.tsx:22-26` (`amount`), used by every line and total: the money span has no `whitespace-nowrap`, so at 375 px a
   negative credit breaks as "-" on one line and "₪50.00" on the next (en: both credit lines; see
   `billing-full-en-375.png`, the "Goodwill credit" and "Credit carried" rows; he wraps the same way when the label is long).
   A detached minus reads as a dash; a salon owner can misread a credit as a charge. Add `whitespace-nowrap shrink-0` to the amount.
   Also positive he amounts render "54.84₪" with no gap while negative ones render "-50.00 ₪" (`billing-full-he-*.png`): one
   format, one spacing.
2. `billing-money.tsx:36-52` (`lineLabel`, base and proration): every plan line reads "חבילה" / "Plan", every add-on "תוספת" /
   "Add-on". Two different add-ons (or a plan and a plan after an upgrade) are indistinguishable on a statement, the document the
   owner will later compare with a charge (T457). T452's card at least shows the price id under the label; the statement shows
   nothing. Show the price id (Latin, `dir="ltr"`) or a name per price, as the subscription card does.
3. `billing-money.tsx:109` (`!money.rateable`): the warning is a title only, so the whole message is bold warning-colour text,
   and it ends "צריך לבדוק את המחירים של המנוי" with no who and no next step ("needs a look", by whom?). The screen's own
   convention (`subscription.next.past_due`) is "כדאי ליצור איתנו קשר". Say what the owner does (contact us) and put the
   sentence in the body, with a short title. Reachable only on a fault, so not a blocker, but the brief names this state.

**Minor**
4. `billing-money.tsx:153` and `:127`: the preview ends with "המחירים לפני מע״מ." (`subscription.beforeVat`, reused) directly
   under rows that show VAT and a total including VAT, and on an empty preview under "אין מה לשלם עד עכשיו" followed by three
   `0.00` rows (`billing-empty-preview-he-375.png`). It contradicts the block above it. Drop it from the preview, and when
   there are no lines show the message instead of the all-zero totals.
5. Statement lines are `ul`/`li` with a label and an amount; the brief asked for table semantics. Reading is label then
   amount, which works for a screen reader, but there is no column header and no association. A `table` with a
   visually-hidden caption per statement, or `role="list"` kept with each `li`'s amount tied to its label, would meet it.
   Related: the header `Badge` with the gross amount (`:181`) is unlabeled (a screen reader hears an amount with no word), repeats
   the total below, and uses a status component for money. Drop it or label it.
6. `billing-money.tsx:38` adjustment lines print `line.reason` as written by an operator: not localized, not isolated (mixed
   Hebrew and Latin as in my fixture reorders), and when it is null the row is an amount with no label
   (`billing-full-he-375.png`, last row). Wrap the reason in `<bdi>` and fall back to a generic "התאמה" / "Adjustment" label.
7. `:115-117` date range and "as of" sit in one sentence that wraps through the date at 375 px ("נכון ל־16 / בדצמ׳ 2026",
   en "As of Dec 16, / 2026"). Put "as of" on its own line, or `whitespace-nowrap` each date.
8. `:121` the trial note says "נמשכת עד" / "runs until" whenever `trial_end_day` is set, which is for all of period 0 including after
   the trial ended (the API only checks `period.number == 0`). After the end date it states a past date in the present tense.
   Branch on today's date (business zone) or reword neutrally ("הניסיון נמשך עד"... as past/future).

**Notes, not requirements**
- The page fails whole if the preview or statements read fails (`page.tsx` error branch), taking the subscription card and
  the tax details form with it; T452's account read already does this, but these are two more read-only reads. Consider showing
  the rest of the page with the failed card in an error state. Left to the builder's call.
- A canceled or suspended subscription still gets a "this period so far" estimate; confirm that is intended.
- No statement "closed on" date is shown; fine for now, likely wanted by T457.
- `limits` joins metrics with ", " (`.join(", ")`, `:135` and `:188`); `format.list` gives the locale's "ו"/"and". Raw codes
  ("voice.minute") for an unknown metric are the existing T453 rule, so not a finding.

**Hebrew copy for the owner to approve** (new strings in `Billing.money`; I do not decide wording). Flagged ones read stiff,
unclear or like internal terms:
- `preview.title` "התקופה הנוכחית עד עכשיו"; `preview.notABill` "זו אינה חשבונית. זו הערכה של מה שהתקופה הזו הייתה עולה עם השימוש
  עד עכשיו. שום דבר לא מחויב." (long; "הייתה עולה" is conditional and a little stilted)
- `preview.asOf` "נכון ל־{date}"; `preview.none` "אין מה להעריך עד שיתחיל מנוי."; `preview.empty` "אין מה לשלם עד עכשיו בתקופה
  הזו." (colloquial; check it is not read as a promise)
- `preview.unavailable` "לא הצלחנו לחשב את ההערכה כרגע. צריך לבדוק את המחירים של המנוי. שום דבר לא חויב." (FLAG: passive, no
  next step; see 3)
- `preview.trialNote` "תקופת הניסיון נמשכת עד {date}. הימים והשימוש בה לא מחויבים."; `preview.trialUsage` "שימוש בתקופת הניסיון"
- `preview.limits` "שימוש מעבר למה שכלול, ללא מחיר מוגדר: {metrics}" (FLAG: an owner cannot tell if this costs money or
  stops service)
- `statements.title` "תקופות שנסגרו"; `statements.lead` "תקופה נסגרת פעם אחת, אחרי שהיא נגמרת, ודף חשבון שנסגר לא משתנה. דף
  חשבון אינו חשבונית." (FLAG: "דף חשבון" is the bank-statement term and "חשבון" also means bill, in a sentence that says it is
  not one; the sentence reads like policy text); `statements.empty` "עוד לא נסגרה אף תקופה. דף החשבון הראשון יופיע אחרי
  שהתקופה הראשונה תסתיים."; `statements.forPeriod` "תקופה {range}"
- `lines.proration` "{what}, חלק מהתקופה"; `lines.overage` "{metric} מעבר למה שכלול ({blocks, plural, one {בלוק #} other {#
  בלוקים}})" and `lines.trialOverage` "... מעבר למכסת הניסיון (...)" (FLAG: "בלוק" is an unexplained loanword, the line
  does not say how many units a block holds or what a block costs, and "בלוק 1" should probably be "בלוק אחד"; same in en,
  "block"); `lines.carryForward` "זיכוי שהועבר מהתקופה הקודמת"; `lines.unknownPrice` "מחיר שכבר אינו בקטלוג" (FLAG: "קטלוג" is
  internal jargon)
- `totals.net` "סך הכל לפני מע״מ"; `totals.vat` "מע״מ ({rate})"; `totals.gross` "סך הכל כולל מע״מ"; `totals.carry` "זיכוי שיועבר
  לתקופה הבאה"

**Counts:** 0 blocker, 3 major, 5 minor (4-8), 4 notes. **Changes needed.**

### Security (security-reviewer)

**Tested.** I applied T452's, T453's and T455's two migrations each to a throwaway native PG 16, with stand-ins for `auth.uid()` and
`private.job_business_id()`, then dropped it.
- Lookup `proacl` is `{postgres, aibos_api}`, `search_path=""`, definer. 0, 1001 and null are refused with 22023. It returns one
  `business_id` column. Canceled subscriptions and those with a future `next_close_at` are left out.
- `authenticated`, `anon` and `aibos_job` get "permission denied for function", including through `SET ROLE` from `aibos_api` and
  with USAGE on `private` granted. A planted `pg_temp.billing_subscriptions`, `pg_temp.int4` and `pg_temp.uuid` change nothing.
- Owner and administrator of A read A's 3 tables. Operator and viewer of A read 0 rows. B's owner reads none of A's.
- Owner INSERT, UPDATE and DELETE on all three tables, and UPDATE of `next_close_at`, are refused (no privilege).
- A's job:
  - It reads only A's rows. With no scope it reads 0.
  - INSERT for B is refused on adjustments and statements (RLS). A client `id` or `created_at` is refused (column grant).
  - UPDATE and DELETE on the three tables and `usage_events` are refused. UPDATE of `anchor_date` is refused.
  - UPDATE of `next_close_at` touches 0 rows of B's and 1 of A's. `for update` on A's live row works.
- No trigger. Column ACLs equal the brief's list exactly; the self-check pins them (`JOB_COLUMN_GRANTS`, F2 exact ACL).
- By reading the code:
  - Both routes `require_role(ACCOUNT_ROLES)` before any read: 404 for a non-member, 403 for another role.
  - No money comes from a request.
  - The tick's lookup is the only login-level read (`guard_against_bypass_role` engine). Every enqueue and close runs in
    `scope(business_id)`, with the queueing lock prefixed by the business in `aibos_enqueue_v2`.
  - Both scripts refuse a non-local stack (and Docker) before any read, and use no service-role key. `AGE_SQL` passes only
    `-v` literals.
  - Audit payloads hold no reason text. Logs hold class names and ids. No `dangerouslySetInnerHTML`.
  - The e2e `closeFirstPeriod` checks the UUID before it interpolates it.

**minor**
1. `apps/api/src/aibos_api/modules/billing/statements.py:412` with `apps/workers/src/aibos_workers/billing.py:75`.
   - **Failure.** Only `RatingError` sets the hour's wait. Any other error in the close leaves `next_close_at` past or null:
     an `IntegrityError` from `_store` (a 201st line, a `quantity` over 1e9, `usage` over 4096 bytes) or a bug.
   - **Effect.** The business is re-found and re-queued every tick, 3 attempts each, on a one-concurrency worker, for good.
     It is never billed and gets no `close_failed` event. Being oldest-first, it stays at the head of the ≤1000 list.
   - **Fix.** Run compute and store in a savepoint. On any database or unexpected error, roll back to it, record
     `close_failed` with a code, and set `next_close_at = now + RETRY_AFTER`. Add one test that injects an `IntegrityError`.

**notes**
- `20261216120000_billing_account_and_subscription.sql:176`: every member, operator and viewer included, reads
  `next_close_at`, also through PostgREST. It is not money, but a `now()+1h` value shows a failed close.
- `channels/door.py:69`: the public WhatsApp webhook opens a job scope in the API process. That unauthenticated path now holds
  INSERT on statements and adjustments and SELECT on `usage_events` (ADR-020 decision 6 residual). ADR-039's "Bad" could name it.
- `20261216140001_billing_statements_job_policy.sql:63`: any job of a business can append a line to an already-closed
  statement. "Closed is closed" rests on code until T043, as the file says.
- `rating.py:444`: operator percents summing over 100% give a permanent hourly `close_failed`, with no reversal path
  (operator-only).

**Counts:** 0 blocker, 0 major, 1 minor, 4 notes. **Ready** (security).

### Code (reviewer)

| # | Sev | Where | What is wrong, and how to see it fail |
|---|---|---|---|
| R1 | major | `billing/adjustments.py:163-171`; `rating.py:445` | `add_adjustment` checks each percent alone (1..10000) but not the sum of the pending ones, and `rate()` refuses a sum above 100%. Run `make billing-adjust ARGS='--percent-bp 6000 --reason a'` and then `--percent-bp 5000`. Both are stored. From then on the preview is 409 `billing_not_rateable` and every close is `close_failed`, retried hourly for ever. Nothing can undo it: adjustments are append-only, there is no reversal, and a later row cannot lower the sum. Refuse it in `add_adjustment` (as `currency_mismatch` is) and test it. Security lists the same case only as a note; I rate it major because the only remedy is a hand DELETE. |
| R2 | major | `billing-money.tsx:106-160`; `billing-screen.tsx:132-171`; `router.py:336-365` | AC1 says "usage against the prorated allowance", but the preview never renders `preview.usage`. The only usage on "חיוב" is T453's card. That card counts the whole period (trial units included) against the full-period allowance, with no trial floor. In period 0, so the demo salon right after `make whatsapp-sim`, the screen contradicts the bill. Example: anchor 10 Jan, trial to 24 Jan, 900 parts after the trial. The card shows "900 of 1000" (under the allowance), while `rate()` includes only 548 (17 of 31 days) and the preview bills overage on 352. Render `preview.usage`/`included`, or have `_usage` use `_computed`'s window and floor. |
| R3 | major | `tools/usage_reads.py:24`, `channels/usage_reads.py:24` | (Same as QA 4.) No test runs the two real readers, and a fault in them is swallowed by the savepoint (`statements.py:442`). Every close would then say `reconciled: false` and no test would fail. |
| R4 | minor | `router.py:471` | The preview raises 409 `billing_not_rateable`, but its `responses` declare no 409 `ErrorEnvelope` (`openapi.json` lists 200/401/403/404/422/503). `.claude/rules/api.md` requires an explicit error status. |
| R5 | minor | `statements.py:43-46`, ADR-039 "Bad", BEFORE_PILOT | These say that a usage row committing after the close read "is counted by reconciliation". It is not reliably counted. `_missing` searches the ledger at any time, so once that row has committed it is "found". Its `recorded_at < period.end` keeps it out of the next window too, so the unit is never billed and never flagged. Turns are never reconciled at all. Correct the claim. |
| R6 | minor | `scripts/billing_close.py:249` | `whatsapp_sim.local_psql` raises `SimError` (`whatsapp_sim.py:694`), which is not in the caught tuple. With Docker down the owner sees "Something unexpected went wrong (SimError)" instead of its "Is Docker running?" text. |

Checked, with no finding of mine: the preview and the close share `_computed`, and the preview writes nothing. Close idempotency: the `for update` lock and the re-read after the wait, `now` read in the transaction, and the unique period key. Adjustments: consumed by being listed, the carry-forward as a new row, a mismatched currency refused at insert. The trial window and its midnight check. `trial_included` and the fingerprint rule. `next_close_at` from `periods.py` in the business's zone. The tick: the login is used for the lookup only, each enqueue runs in its business's own scope, there is no tick in drain, and it stops by an event. The `billing.close_period` name passes `aibos_enqueue_v2`'s name check. Route roles. Invariants 1-3, 13 and 14. Script refusals. The 34 billing unit tests pass locally. The real-queue tick (QA 2) and the non-`RatingError` retry loop (Security 1) are not repeated here. **0 blocker, 3 major, 3 minor. Changes needed.**

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

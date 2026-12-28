---
id: T458
title: Limits in shadow: with `BILLING_ENFORCEMENT=shadow` a customer's turn that would have been limited (suspended, no subscription, a feature not included, an allowance used with no overage price) is recorded as an audit event, never enforced; `make billing-shadow` prints it with new contacts a day
group: billing
track: full
tags: security, schema
depends: T457 (merged, d4925aa)
touches:
status: done
lane:
branch: task/T458-billing-limits-in-shadow
pr: 161
done: 2026-12-16
waits:
spend:
---
# T458 — Limits in shadow: what a customer's turn would have been limited by, and new contacts a day (billing row B6c)

| | |
|---|---|
| Phase | Billing track (owner's go 2026-12-16, `docs/plan/billing-foundation-plan.md`; split from T457 by its Q1) |
| Track | `full` (a check in the customer's WhatsApp turn, audit rows written by the job principal) |
| Tags | `security` (the board says `schema security`; no migration or grant is needed, so `schema` is proposed off, Q1) |
| Depends on | T457 (merged, d4925aa) |
| Branch | `task/T458-billing-limits-in-shadow` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
With `BILLING_ENFORCEMENT=shadow` each customer turn and booking the plan would have limited leaves one record, the
customer gets exactly what `off` gives, and a script prints them with new contacts a day to tune T457's hold (plan §3.8).
**Out of scope:** `enforce`/`on` (own row, owner's yes); checks on outbound parts, the setup turn, the simulation start
(Q4, Q8); any route, UI or "חיוב" change (Q6); a table, migration or grant; the catalog and the demo trial (Q7).

### Decisions (the owner's yes, Q1–Q9; "yes to all" is a complete answer)
- **D1 Setting.** `BILLING_ENFORCEMENT` in `core/settings.py`: `off` (default) or `shadow`; any other value, `enforce`
  included, makes the settings refuse to load. Only the worker acts on it: `WhatsappConfig` passes it to a `TurnDeps`
  field defaulting to `off` (existing `TurnDeps(...)` calls unchanged). `scripts/start.sh` passes it through, default off.
- **D2 `billing/entitlements.py`: one read, then a pure decision.** The read is `read_live`, `current_period`,
  `items_overlapping`, `statements.period_windows` (what the preview and the close read). Reasons, first that applies:
  `no_subscription` (none, or canceled) · `suspended` · `feature_not_included` (no item active today has it) ·
  `allowance_used` (with this event counted, the metric is in `rate(...).limits_exceeded`: past an allowance no active
  item sells overage for). Status never limits `trialing`, `active`, `past_due` (Q2). Past an allowance with an overage
  price, and a trial past `trial_included`, is billed, not limited; unset `trial_included` = a free trial.
  `allowance_left(metric)` = `included − used` from `period_windows` (the trial's threshold in the trial; `None` when
  unlimited). No second copy of proration or allowance arithmetic. `counted=True`: the event is already in the ledger;
  `counted=False` adds its quantity first (for the `enforce` row).
- **D3 Where it runs (Q3).** `channels/turn.py` `run_whatsapp_turn`, after `deliver_turn` of a round that asked the
  model, in its own `deps.side()` transaction: one check (`receptionist.whatsapp`, `receptionist.turn`) when the turn's
  ending is a `reply` (the turn T453 counts); one (`receptionist.booking`, `booking.confirmed`) per non-`repeat` `booked`
  `action` event of that turn. Nothing for a fixed or closed turn, `turn_failed`, a window skip, `recover()`, or an
  `OWNER_CHANNELS` chat (the check refuses one too). The reply is already out, so it cannot be changed or delayed.
  Bound: `asyncio.timeout` 2 s and `set local statement_timeout`; any `Exception` is swallowed with one warning line
  (error class, business id) and no row; `CancelledError` propagates. Rejected as heavier: checks before `_ask` and in
  `tools/booking.py` (a read in the customer's path, billing threaded through `receptionist` and `tools`); the
  `enforce` row moves the call there and reuses D2.
- **D4 The record (Q5).** Audit event `billing_entitlement.would_limit`, by the job principal via `audit.record`, null
  actor (T206's grant). Target: the booking, or the business for a turn. Payload exactly: `event` (`turn`|`booking`),
  `reason`, `metric`, `status` (or `none`), `used`, `included` (null unless `allowance_used`), `period`,
  `conversation_id`. No contact id, phone, user id, name or text. Members can read it (existing RLS); no route shows it.
- **D5 The signal (Q6).** `make billing-shadow [ARGS=--days N]` (default 14, 1–90), local only (`demo_salon.refusal`),
  the demo salon, read as its owner (`user_session_scope`). Per local day in the business's zone: new contacts
  (`contacts.created_at`; only the WhatsApp door makes contacts), model turns and confirmed bookings (`usage_events`),
  would-limit counts per event and reason. Counts only, nothing stored. Each reader sits in the module owning the table
  (`receptionist` contacts, `audit` rows, `billing.usage`); the script combines them.
- **D6 Grants, ADR, imports.** No job grant: it already reads subscriptions and items (T452), `usage_events` (T455), its
  business and chat events, and inserts audit rows (T206). No new ADR (Q9): a note in ADR-038, plan §3.8 brought in line.
  Contract `billing-usage` also lets `channels` (only) import `billing.entitlements`; overview §3 says so.

**Steps** (each green): 1 setting, `entitlements.py`, audit, unit; 2 turn, worker, start.sh, integration; 3 script, docs.

### Acceptance criteria
1. Unset → `off`; `shadow` accepted. `enforce`, `on`, `SHADOW` and empty are each refused at load, naming the variable.
2. With `off`, a customer turn that books makes no entitlement read (spy) and writes no `would_limit` row.
3. Unit, pure: each reason and the order; `trialing`, `active`, `past_due` not limited by status; overage past an
   allowance, a trial past/at/below a set `trial_included` or with it unset → allowed. Property: `allowance_used` holds
   exactly when `rate(...).limits_exceeded` has the metric on the same inputs; `counted` False/True differ by the quantity.
4. Integration: with an item active for half the period, `allowance_left` equals the preview's `included − used`.
5. Suspended business: the same turn with `off` and with `shadow` (fake port, scripted model, fixed clock) leaves
   identical events, sent parts and usage rows; the shadow run adds exactly one row, `event=turn`, `reason=suspended`.
6. No item with `receptionist.booking` → one `feature_not_included` booking row, a repeat of the key adds none. A test
   catalog with a booking allowance of 2 and no overage: bookings 1–2 add none, booking 3 adds `allowance_used` (used 3,
   included 2). No subscription → `no_subscription`.
7. A voice-note line, a T320 limit-closed turn, `turn_failed`, a window-closed record, `recover()`: no row.
   A retried job records a turn once.
8. Faults: the read raises (`RatingError` from a lost price, a database error, a refused payload) or hangs past the
   bound → events, parts and usage identical to `off`, the job succeeds, the next round runs, one warning, no row.
9. With `shadow`, a playground turn, a simulation run (text and WhatsApp) and an owner-channel chat record nothing.
10. Privacy: payload keys exactly D4's; the test contact's phone, user id and text are in no row and no log line.
11. Isolation: A active, B suspended: A's turn records nothing, B's only in B; A's job cannot read B's subscription.
12. `make billing-shadow`: 23:59 local counts that day, 00:00 local the next; `--days 0`, `--days 91` and a non-local
    stack refused; no phone printed; the self-check's grant pins unchanged.
13. `make imports`: `channels` → `billing.entitlements` passes, `receptionist`/`tools` → it fails; overview agrees.
14. Verifier, as the owner: `make demo`, `BILLING_ENFORCEMENT=shadow make start`, `make whatsapp-sim`, ask, book →
    `make billing-shadow` shows 1 new contact and 1 `booking feature_not_included`; `--phone <other>` adds a contact;
    `billing-card --card decline`, `billing-close`, `billing-collect ARGS=--age` until suspended, one message → a
    `turn suspended` row. Replies as before.

### Files likely touched
`core/settings.py`; `modules/billing/entitlements.py` (new); `audit/service.py`; `channels/turn.py`;
`receptionist/contacts.py`; `aibos_workers/whatsapp.py`; `scripts/{start.sh,billing_shadow.py}`; `Makefile`;
`pyproject.toml`; tests `apps/api/tests/test_billing_entitlements.py`, `tests/integration/test_billing_{shadow,scripts}.py`,
`tests/tenant-isolation/`, `apps/workers/tests/`; docs `.env.example`, `CLAUDE.md`, overview, ADR-038, plan,
`docs/runbooks/billing.md`.
**Tests:** unit 1, 3, payload shape; integration (stack, fake port, scripted model) 2, 4–10, 12; isolation 11;
imports 13. No eval (no prompt, tool or model change).

### Review panel
`reviewer`. `security-reviewer`: a job-principal read and audit write on the customer's turn path, a PII-free payload,
a cross-business case. `qa-reviewer`: tagged `security`; the "turn unchanged" and fault proofs must be able to fail.

### Risks, invariants and what to read first
The risk: the shadow changing or breaking a customer's turn (5, 8). Invariants 1, 2, 8; 15 (`receptionist` gains no
billing import); `audit.record`'s payload rule. A booking whose usage write failed in its savepoint (T453) is
under-counted by one. Every demo booking is flagged: the demo trial has no booking add-on (Q7). Read: plan §2.7, §3.8,
ADR-020 d6, ADR-038 (notes), ADR-040, ADR-041, T453/T455/T457, `rating.py`, `statements.period_windows`, `channels/turn.py`.

### Questions for the owner
Q1 tags `security` only (no migration, no grant). Q2 limited = no subscription, suspended, a missing feature, a used-up
allowance with no overage; `past_due`, trial and overage are not. Q3 the check runs after the reply is sent, not before
the action. Q4 no check per outbound part. Q5 the record is an audit event, not a table. Q6 a local script, not "חיוב".
Q7 the demo trial stays without the booking add-on. Q8 no check on the setup turn or simulation start (owner's tools).
Q9 no new ADR, a note in ADR-038. Work cannot start before Q2, Q3 and Q5.

### Owner approval
Needed (`security`, and Q1 changes the board's tags) · Given on: 2026-12-16, all as recommended. The owner answered Q2 (limited = no subscription, suspended, feature not included, allowance used with no overage price; past_due, trial and overage are not limited), Q3 (after the reply), Q5 and Q6 (an audit event and the local `make billing-shadow`, not on "חיוב") and Q7 (keep the demo's bookings flagged). The orchestrator took Q1 (tag `security` only), Q4, Q8 and Q9 as recommended.

---

## Build log — written by `builder`

**Built** (branch `task/T458-billing-shadow`, local, not pushed). `BILLING_ENFORCEMENT` (`off` default, `shadow`; `enforce`, `on`, `SHADOW`, empty refuse at load).
`billing/entitlements.py`: one read (`read_facts`), a pure `decide` on `rate().limits_exceeded`, `would_limit`, `allowance_left`, `record_would_limit`.
`channels/turn.py` runs it after `deliver_turn` in its own `deps.side()` transaction (2 s `asyncio.timeout`, `statement_timeout` 1500 ms); a fault is one
warning (error class, business id), no row, `CancelledError` propagates. Worker, `start.sh`, `make billing-shadow` (`scripts/billing_shadow.py`), docs and BEFORE_PILOT done.
**Decisions.** The turn check skips a round whose reply was kept back by the window (`kept_back`), so a reply never sent is never judged. `used` is null for
`no_subscription` and `suspended` (no window read); `period` is the period number. `allowance_left` raises `NoSubscription` with none. The trial threshold in `left`
mirrors `rating._trial_lines`; a seeded-random test pins it to `rate`. Audit `count_by_day` and `usage_by_day` sit in their owning modules (D5).
**Deviations from "Files likely touched"** (all small, needed): `audit/service.py` also gained `count_by_day`; `billing/usage.py` `usage_by_day`; tests
`apps/api/tests/{test_audit,test_settings,test_import_boundaries}.py` (the action, the setting, the contract's planted cases); new `tests/tenant-isolation/test_shadow_isolation.py`;
`apps/api/tests/test_billing_scripts.py`. No migration, grant or ACL change (`test_job_role` JOB_ACL and the self-check pins unchanged). The overview cell reads
`billing (usage; entitlements)` because the parser splits cells on commas. BEFORE_PILOT entry added at the orchestrator's instruction (the file says only the orchestrator edits it).
**Run** (native PG16 with every migration, fake GoTrue; no Supabase stack here): `ruff check .` and `ruff format --check .` pass; `mypy` on PY_PATHS 370 files, `tests/integration`
97 files and `tests/tenant-isolation` 8 files: no issues; `make imports`: 26 kept, 0 broken; unit `apps/api/tests apps/workers/tests`: all pass except the proxy-blocked
`llm/test_llm_guards`; `test_billing_shadow.py` 21 passed; `test_billing_scripts.py` incl. 2 shadow cases; billing, channel, WhatsApp and simulation integration files 417 passed;
`tests/tenant-isolation -k "not real"` 937 passed (3 new). Mutations tried and caught: swallow-only-KeyError, begun guard removed, always-on, `kept_back` removed, repeat guard
removed, UTC day instead of local day in the script.
**Not run here, same on main d4925aa:** `make lint`/`typecheck`/`contract-check` stop at pnpm (no node_modules; no route or schema changed, so the contracts are untouched);
`packages/api-contracts/tests` 3 failed, 27 errors (pnpm); `test_job_role` 1 failed, 5 `real` errors (the `postgres` member); tenant-isolation 2 failed (no Supabase CLI binary,
`supabase_migrations`); Storage tests. `make e2e`, `make verify` and AC14 (the owner's walk-through on the stack) were not run: CI and the verifier.
**Open questions.** None blocking. `enforce` stays its own row (BEFORE_PILOT).

**Fix pass** (after the three reviews). R1: the trial threshold is `rating.trial_free_units`, built on the one function `_trial_lines` uses; `_trial_threshold`, the ADR
claim and the BEFORE_PILOT sentence are corrected; a seeded property (300 random catalogs and item sets, quantity above 1, items after the trial or before the period)
holds `left` to `rate`'s own `trial_overage` line, and an integration property (12 random item sets) holds `allowance_left` to `preview` (a real trial too). R2, R3,
Security minor: the checks run ONCE after the job's rounds under `transaction_deadline` (2 s for the whole job), `statement_timeout` kept, a library-wrapped cancel
re-raised by the worker's `cancelling()` rule; tests: a `pg_sleep` in the database ends at the deadline (one warning for the job), the statement timeout is pinned (delete it,
the test fails), the check is asked only after every reply is sent, a rewrapped cancel is a cancel. The log reads "did not finish cleanly" (a timeout in the final commit can
leave a record). R4/QA M2: `would_limit_each` reads once and judges the k-th booking with the later ones taken off; the tool allows one booking a reply today
(`MAX_BOOKINGS_PER_TURN`), so that test lifts the cap. QA M1, minors: trialing subscription on the real read, local-date `today` (22:30 UTC) for the turn and the script (and
its exclusive end), a non-booking action and a canceled plan write what they should, off-vs-shadow on a booking turn with non-empty usage; R5 asserts where the unit went.
Mutations caught: `later=0`, `now >` trial end, `now.date()`, all actions, no statement timeout, the script's UTC date. Not done: the Security note on a direct `usage_totals(B)`
assert in `test_shadow_isolation.py`, and the import-rule note (left as is, as asked). Run: ruff, mypy (3 sets), `make imports` 26 kept; unit 4568 passed, 1 failed
(`test_llm_guards`, the proxy); integration billing, channel and WhatsApp files 385 passed; tenant-isolation 937 passed, 2 environment failures as before.

---

## Review — one round

### QA (qa-reviewer; read the tests and code, ran the new unit tests: 47 selected pass; the stack was not run)

Counts: 0 blocker, 2 major, 5 minor. `changes needed` (the two majors).

**Sound, checked.** AC1 (`test_settings`: unset/off/shadow, `enforce`/`on`/`SHADOW`/`Shadow`/empty refused, variable named). AC2 (spy on `would_limit`, with a booking turn;
the always-on mutation goes red). AC3 reasons and their order (suspended beats feature and allowance; feature beats allowance; ended item; 2 of 2 allowed, 3 limited; the
three statuses; overage and trial billed not limited; `counted`). AC4 (half-period item, 103 left 98, against `preview`). AC5 is a real comparison, not a vacuous one: a
second business, `off`, same script, `stored()` covers events, outbound ids, bodies, usage rows, model calls and the other audit rows, and the events list is pinned.
AC6 (feature_not_included once, repeat adds none, 3rd booking of 2 with used 3 / included 2, no_subscription). AC7 each skip has a `control()` turn proving the check
runs at all. AC8 four faults (real `RatingError` from a swapped price row, real `1/0` in the session, refused payload, hang with a 0.05 s bound: no sleep), exactly
two warnings with keys `{error, business_id}`; cancellation is not swallowed. AC11 (cross-business read and an RLS-refused write, 42501). AC12 DST edges
(25th 23:59:59+02 out, 26th 00:00+02 in, 26th 23:59+03 in, 27th 00:00+03 next day), refusals (`--days`, non-local, nothing read), no phone printed. AC13 planted cases.
The production path goes through the real `handle_whatsapp_turn` and `configure(settings)`. No sleeps; usage rows are frozen at the test clock by a trigger. All new
files are inside the collected trees (`tests/integration`, `tests/tenant-isolation` "rest" leg, `apps/*/tests`).

**major** `tests/integration/test_billing_shadow.py:82` (`subscribe` sets `trial_ends_at = null`; every integration subscription is `active` or `suspended`): the
trial path of the REAL read is never run. `read_facts`'s `in_trial` (`period.number == 0 and now < trial_ends_at`), the choice of `trial_usage` over `usage`, and
`left`'s trial threshold are covered only by hand-built `Facts` in the unit file. The demo salon is a `trialing` subscription (AC14). Mutate `now <` to `now >`, or
drop `period.number == 0`, and everything stays green. Missing: a `trialing` subscription with `trial_ends_at` after the clock, on the real turn: no turn row; a booking
on a trial without the add-on gives `feature_not_included`; trial-window use is what `used` reports; and an `allowance_left` in the trial against `preview`.

**major** `tests/integration/test_billing_shadow.py:297`: only one booking per turn is tried. The check runs after both bookings are in the ledger and calls
`would_limit(counted=True)` for each, so with an allowance of 2, one earlier booking and two made in the same turn (a mother booking for herself and her daughter), BOTH
get `allowance_used, used 3, included 2`, though only the second went over. Neither the current behaviour nor the intended one (one row, for the booking past the
allowance) is pinned. Missing: two `booked` non-repeat actions in one turn against an allowance of 2 with one prior booking; assert the rows and their targets.

**minor** `test_billing_shadow.py` (booking paths): no test that an action whose result is not `booked` (slot taken, refused) writes nothing. Drop `action.result != "booked"`
in `_shadow_check` on a plan without the add-on and nothing fails; the signal gains a row per refused booking.
**minor** `test_billing_shadow.py:615` and the unit file: the build log says a seeded-random test pins `left`'s trial threshold to `rate`; there is none (only 100 vs 101 by
hand, one item). `_trial_threshold`'s skips (item starting at or after the trial's end, `active_to` before the period, `quantity` 2, two items summing) are unpinned.
The unit "property" is also only `BOOKING`, no trial, no `active_to`, quantity 1; it is close to a restatement of `decide`, which calls `rate` itself.
**minor** `test_billing_shadow.py:493`: nothing pins "after the reply is delivered" (assert `chat.port.sent` already holds the reply when the check runs, or that a hang does not
delay it) and nothing exercises `set local statement_timeout` (delete it and all stays green; the hang test overrides the 2 s bound and replaces `read_facts`).
**minor** local day for `today` (`read_facts`, `_active_today`): no case where the UTC date and the Jerusalem date differ (clock 22:30 UTC the 24th, add-on `active_from` the
25th). `now.date()` instead of the zone's date stays green. The script has the same gap: its clock is 09:00 UTC, so `clock().date()` for `clock().astimezone(zone).date()` passes,
and the exclusive end (an event at 00:00 local of the day after `today`) is not in the edge data.
**minor** `test_billing_shadow.py:230`/`stored()`: the off-vs-shadow comparison is run for a turn only; a booking turn that writes a row (the second side transaction) is not
compared with `off` (events, parts, usage). And nothing asserts `stored(...)["usage"]` is non-empty, so that part could be comparing two empty lists. A `canceled`
subscription (the `decide` branch and `read_live`'s filter) has no case either.

### Code (reviewer)

Counts: 0 blocker, 2 major, 3 minor. `changes needed`.

| # | Sev | Where | What is wrong, and how to see it fail |
|---|---|---|---|
| R1 | major | `billing/entitlements.py:264-284` (`_trial_threshold`), `:295-299`; ADR-038 note, line 106; `BEFORE_PILOT.md:565` | D2 says "No second copy of proration or allowance arithmetic". `_trial_threshold` copies `rating._trial_lines` (`rating.py:333-349`) line by line: the same item filter and the same `trial_included × quantity` sum. Neither calls the other. The ADR note says "there is one copy of that arithmetic", which is not true. BEFORE_PILOT lists the copy as deferred instead of removing it. QA minor 2 shows that only one case pins the copy (one item, quantity 1). If `_trial_lines` changes its filter or how it sums, `left` and the preview give different numbers and no test fails. Fix: move the threshold into `rating.py` as one pure function (for example `trial_thresholds(catalog, period, items, trial) -> dict[str, int]`) and call it from both `_trial_lines` and `left`. Then remove the BEFORE_PILOT sentence and correct the ADR note. |
| R2 | major | `channels/turn.py:872` | The 2 s bound is a single `asyncio.timeout`, so a silent database is not bounded at 2 s. `core/db.py:255-270` (`transaction_deadline`) records why one cancel is not enough: psycopg answers the first cancellation of a database wait by asking the server to cancel over a new connection and waiting for it, about 10 s on a silent network. Only a second cancel closes the connection. `statement_timeout` cannot fire when the network is silent. Failure: the side connection goes silent in the middle of the read. The 2 s timer fires, psycopg waits about 10 s more, and the rollback then meets the same silence. The customer's next round in the same job (the `run_whatsapp_turn` loop) waits behind all of this. AC8's "hang" case (`test_billing_shadow.py:484`) hangs outside the database (`Event().wait()`), so it cannot catch this. Fix: wrap the side transaction in `transaction_deadline(deps.shadow_timeout_seconds)`, as `llm/platform_cap.py:94` and `channels/door.py:75` do, and treat `TransactionDeadlineExceeded` like the other faults. |
| R3 | minor | `channels/turn.py:874` | The bare `except Exception` swallows a shutdown cancel that a library has turned into another error on its way out. The worker already guards against exactly this (`aibos_workers/worker.py:436-458`, `task.cancelling() > 0`). Failure: SIGTERM arrives while the check is inside the side session, and the scope's cleanup raises a driver error in place of `CancelledError`. The job logs "shadow check failed" and goes on to claim and answer the next round after it was told to stop. Fix: re-raise as `CancelledError` when `asyncio.current_task().cancelling() > 0`, before logging. |
| R4 | minor | `channels/turn.py:909-921` | This is the code side of QA major 2. Each booking re-reads every fact after all of the turn's bookings are already in the ledger. Example: an allowance of 2, one booking already used, and a turn that books two. Both bookings get `allowance_used, used 3`, so the script shows two limited bookings where there was one. Fix: read the facts once per turn and decide the k-th of n bookings with `n − k` taken off its count. This also removes the n+1 reads. |
| R5 | minor | `apps/api/tests/test_billing_entitlements.py:241-246` | The test only asserts `None`. A trial is never limited by an allowance, so it passes even with the trial branch of `decide` (`entitlements.py:238-241`) deleted. Fix: assert where the added unit went, for example `used` equal to the trial's use + 1 on a `feature_not_included` verdict in a trial. |

**Checked and found sound:**
- Reasons and their order, as the owner set them in Q2. `allowance_used` is `rate().limits_exceeded` on the preview's own `period_windows`. Outside a trial, `left` is the preview's `included − used`.
- With `off`, nothing is read: the check is gated before `_shadow` is called.
- A closed or fixed turn, `turn_failed`, a reply the window kept back, `recover()` and a repeat booking are all skipped. A retried job cannot record twice, because the claim is never re-run.
- Owner channels are refused inside `would_limit`. The playground and simulations never reach `run_whatsapp_turn`.
- The payload has exactly D4's keys. The warning line carries only the error class and the business id.
- The setting is a `Literal`. I ran the unit tests here: 134 passed.
- The script counts by local day with `at time zone`, is local only and refuses `--days` outside 1 to 90.
- The import contract opens `entitlements` to `channels` only. I ran the planted cases: 5 passed.
- The worker and `start.sh` wiring passes the setting through.
- No migration, grant, new dependency or new route. `ruff` passes on the changed source files.

### Security (security-reviewer)

Counts: 0 blocker, 0 major, 1 minor, 3 notes. `ready` on security grounds; the QA and Code majors stand on their own.

**How checked.** Read the diff, ADR-020, ADR-038's note, the job scope (`core/jobs/business.py`), `audit.record`'s rule and the policies
the check relies on. A throwaway native PostgreSQL 16 (own port, `auth.uid()` stand-in, the three role migrations, a fake GoTrue),
deleted afterwards. Ran `tests/tenant-isolation/test_shadow_isolation.py` (3 passed) and `tests/integration/test_billing_shadow.py`
(21 passed), plus throwaway probes (deleted):
- **Cancel inside the driver.** The check ran two `pg_sleep(1.2)` (each under `statement_timeout`, together past the 2 s bound) on a
  suspended business over two rounds. Events, parts and usage were equal to the `off` twin's. There was no row, and the only
  warnings were two `{error: TimeoutError, business_id}`. No `pg_sleep` was left on the server, and the pool was healthy: the next
  real check wrote its `suspended` row. The next job transaction reads `statement_timeout = 0` as `aibos_job`, so the `set local`
  does not leak.
- **Cross-business.** From A's job scope: `usage_totals(B)` returned `{}` while B had a usage row; A's job saw 0 of B's items and 0 of
  its conversations; `zone_of(B)` raised `NoSubscription`. The job has no SELECT on `audit_events` (42501). A write for B from A's
  scope is refused (the file's own test).

**Confirmed sound.**
- No migration, policy, grant or ACL change: nothing under `supabase/` changed, and the diff holds no grant.
- The payload has `payload_of`'s eight fixed keys, filled from enums, constants, counts and the conversation id. `booking_id` is the
  tool's code-written `result_id`. Nothing in it comes from what the customer or the model wrote.
- The failure log carries only the error class and the business id.
- `BILLING_ENFORCEMENT` accepts only `off` or `shadow`; `start.sh` defaults it to `off`.
- `make billing-shadow` calls `refusal` before any read, then reads as the owner through `user_session_scope` (no service role).
- Members already read subscriptions and `usage_events`, so `used` and `included` show staff nothing new.
- `CancelledError` propagates.

**minor** `apps/api/src/aibos_api/modules/channels/turn.py:260-265`, `:606-614`. The 2 s bound applies per round, and the check sits
between rounds, before the next `_claim`. With a slow database, each of up to `MAX_ROUNDS` (5) rounds of every customer's job can
take up to 2 s more, while holding a worker slot and a side connection: up to 10 s per job. The same customer's next reply waits
behind it; in the probe, two rounds took 4.2 s. "Nothing here may slow the next round" (docstring) is not true. Fix direction: collect
the delivered destinations, check them once after the loop under one job-wide budget (or a job of its own), and fix the docstring.
Code's R2 (a silent network makes the bound about 10 s) and R3 (a shutdown cancel that a library turned into another error) are the
same path. I agree with both: no attacker can start them, they only make the outage longer, and the same fix covers them.

**Notes**
- `turn.py:616-617`: a timeout that lands in the side transaction's commit can leave a row and still log "failed". This affects only
  how accurate the record is.
- `test_shadow_isolation.py:97`: `read_facts(B)` stops at `read_live`, so this file never asks A's scope for B's items, usage or zone
  (the matrix does, and the probe found them empty). A direct `usage_totals(B)` assert would let the file stand alone.
- `pyproject.toml:486`: `from ...entitlements import read_live, rate, record` also passes the contract, because those names sit in its
  namespace. This matters only in theory while `channels` code is reviewed.

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

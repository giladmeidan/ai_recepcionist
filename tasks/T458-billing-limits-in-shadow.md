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

---

## Review — one round

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

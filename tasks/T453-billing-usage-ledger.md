---
id: T453
title: Usage this period on "חיוב" after `make whatsapp-sim`
group: billing
track: full
tags: schema
depends: T452 (merged on `claude/beautiful-archimedes-r9cpcu`, PR #156)
touches:
status: done
lane:
branch: task/T453-billing-usage
pr: 157
done: 2026-12-16
waits:
spend:
---
# T453 — The usage ledger (billing row B3)

| | |
|---|---|
| Phase | Billing track (owner's go 2026-12-16, `docs/plan/billing-foundation-plan.md`) |
| Track | `full` (a new tenant table written from three modules' transactions; brief by the orchestrator) |
| Tags | `schema` |
| Depends on | T452 (merged on `claude/beautiful-archimedes-r9cpcu`, PR #156) |
| Branch | `task/T453-billing-usage` (local worktree from `claude/beautiful-archimedes-r9cpcu`; the orchestrator merges, do not push) |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
Every billable thing a customer causes leaves one immutable ledger row, in the same transaction as the event, so a
statement (T455) can be computed from the ledger alone. The owner sees this period's usage on "חיוב".

### In scope
- Migration: `usage_events` (`business_id`, `metric`, `quantity` int > 0, `source_kind`, `source_id` text,
  `recorded_at` timestamptz default `now()`). Forced RLS; append-only (`APPEND_ONLY` in the self-check); unique
  `(business_id, metric, source_kind, source_id)`; index `(business_id, recorded_at)`. Every member reads; the job
  principal inserts named columns only (ADR-020 decision 6, as T452); no update or delete for anyone. A metric must be
  a catalog metric (checked in Python; optionally a check on the code shape).
- `billing/usage.py`: `record_usage(session, business_id, metric, quantity, source_kind, source_id) -> bool`
  (`insert … on conflict do nothing`; False on a duplicate), and `usage_totals(session, business_id, start, end)`
  for the period `[start, end)` by `recorded_at`. This file is the one writer; an import-linter contract (like
  `sources-proposals`) lets `channels`, `receptionist` and `tools` import `billing.usage` and nothing else of billing.
  Update overview §3: those three modules may import `billing (usage)`; `billing` still imports only identity, audit.
- The three calls (plan §3.4), each in the transaction that already exists, never for the playground or a simulation:
  `whatsapp.outbound_part` when `channels/outbox.py` records a part as `sent` (source: the `channel_messages` id);
  `receptionist.turn` when a customer turn completes in `receptionist/turn.py` (source: the turn's event id; skip
  playground and simulation conversations by the conversation's own flag); `booking.confirmed` in
  `tools/booking.py` `_write_booking` (source: the booking key; skip simulated calendars as that code already does).
- "חיוב": a "this period" card: per catalog metric, used against the subscription's prorated allowance (call
  `rating.py` for the allowance arithmetic only if it is a pure helper; else show used numbers only and say so).
  Route field added; `make contracts`.

### Out of scope
Statements, overage money on screen, enforcement, voice, Meta's billable flag (T322).

### Acceptance criteria
1. A retried job or a duplicate webhook records a source once (unique key; test each of the three writers twice).
2. A playground turn, a simulation run and a simulated booking record nothing.
3. A rolled-back turn or send leaves no usage row (same transaction).
4. No member can insert, update or delete `usage_events`; members of business B cannot read A's (tenant-isolation).
5. `make whatsapp-sim`, one booking, then "חיוב" shows parts, turns and one booking this period (e2e or integration).
6. `usage_totals` puts a row at the period's exact end into the next period.
7. Import contracts: only `billing.usage` is importable by those three modules; the overview table matches.

### Files likely touched
`supabase/migrations/<new>`, `billing/usage.py`, `billing/router.py`, `channels/outbox.py`, `receptionist/turn.py`,
`tools/booking.py`, `pyproject.toml`, `docs/architecture/overview.md` §3, `tests/tenant-isolation/**`,
`tests/integration/test_billing_usage.py`, the web billing screen and messages, `packages/api-contracts/**`.

### Review panel
`reviewer`; `security-reviewer` (job grants, append-only, cross-module write path); `qa-reviewer` (schema).

### Risks, invariants and what to read first
ADR-020, ADR-031 (outbound rows), ADR-038 and its T452 note; T452's migrations as the pattern; `db-migration`
skill. Receptionist must stay channel-agnostic (invariant 15): it records a turn, never a channel part. The real
Supabase stack cannot start in this container: test on a native Postgres as T452 did, and CI runs the real stack.

### Owner approval
Given 2026-12-16 (the plan, then "orchestrate").

---

## Build log — written by `builder`

Built: `usage_events` (append-only, forced RLS, member select; the job principal inserts five named columns, no SELECT), `billing/usage.py` (`record_usage`, `record_chat_usage`, `usage_totals`), three writers in the same transaction as the event: part (`channels/outbox._record`, only status `sent`), turn (`receptionist/turn.finish_turn`, `reply` endings only), booking (`tools/booking._write_booking`, only when the row is new). `SubscriptionView.usage` on the route and a usage card on "חיוב" (used of included, no money). Import-linter contract `billing-usage` (26 contracts), overview §3, ADR-038 note, BEFORE_PILOT entry.
Decisions: PK is the source key `(business_id, metric, source_kind, source_id)`, no id column; job insert has no RETURNING, so "newly recorded" is `rowcount == 1`; turn source id is `<conversation>:<turn>` (events have no id); `record_chat_usage` reads the conversation channel first and issues no insert for playground and simulation (owner role has no INSERT right, and Postgres checks it even for zero rows); allowance on the screen comes from the new pure `rating.included_units`, so rating and screen share one rule.
Deviations (outside "Files likely touched"): `receptionist/conversations.py` (`also` hook on `append_ending`), `rating.py`, `test_import_boundaries.py`, `test_job_role.py`, `test_isolation_matrix.py`, `tests/e2e/billing.spec.ts`, `test_booking_tools.py` (one test books a WhatsApp chat as the owner; it stubs the ledger write), ADR-038, BEFORE_PILOT. A failing usage write fails its transaction on purpose (a turn ends `internal_error`). An `unknown` part later `delivered` is not counted (BEFORE_PILOT, decide with T322). B5's close needs its own SELECT grant for the job role.
Environment: no Supabase stack here; DB work on native Postgres 16 (CI runs the real stack).
Commands:
- `make lint`, `make typecheck` (incl. `tsc -p tests/e2e`), `make imports` (26 kept, 0 broken), `make contract-check`: pass.
- `pytest apps/api/tests/test_import_boundaries.py`: 121 passed; `test_billing_usage.py` + `test_billing_rating.py`: 62 passed.
- Root `pytest` (python half of `make test`): 4444 passed, 1 failed (`test_llm_guards`, blocked host, environment only). `pnpm vitest run`: 4516 passed.
- `tests/integration/test_billing_usage.py`: 13 passed; `test_booking_tools.py`: 50 passed; `test_billing_subscription.py`: 57 passed.
- `tests/tenant-isolation` (native PG): 882 passed, 719 skipped, 2 failed + 14 errors, all environmental (no `supabase_migrations`, no Storage).
- Full `tests/integration` (native PG, before the booking-tools fix): 2756 passed, 179 failed, 14 errors. The ones checked are environmental: PG16 ACL letter (`arwdDxt` vs `arwdDxtm`), `postgres` role membership, procrastinate function ACL, no GoTrue/Storage, real-model eval files (no key). One was mine (`test_booking_tools`, an owner session booking a WhatsApp chat), fixed; it now passes.
Not done: `make verify`, `make e2e`, `/verify`, any run on the real stack; no concurrency test of two writers racing on one source (the primary key and `on conflict do nothing` decide it).
Open: should `unknown` parts later confirmed `delivered` count (T322)?

Fix pass (review): `record_chat_usage_kept` (savepoint, logs `a usage row was not recorded`, never raises) now writes the booking (`tools/booking.py`) and the part (`channels/outbox.py`), so a ledger fault loses neither the booking row/audit nor `sent` and its provider id; the turn writer keeps failing its transaction (`internal_error`, now asserted). Tests rewritten: a persistent fault keeps the part and the booking (calendar event, audit) with no usage row; an outer rollback leaves no usage row; a one-shot failure retried under the same key records once. Added: a model failure and a fixed voice-note line record no turn; a late `append_ending` runs no `also`; `usage_totals` ignores another business (user member of both) and a March 2027 period across the clocks change; the screen with an add-on from mid-period (prorated) and a row one second before `period.start`. Docs: fixed replies are not turns (usage.py, overview §3, ADR-038); BEFORE_PILOT (B5 compares the ledger with bookings and sent parts, cap inflation by many contacts, B4/B5). The no-target `on conflict do nothing` is commented at the insert. Not added: a duplicate inbound webhook replay (the dedup is the webhook's unique key, tested there; the ledger only sees the turn after it, and the retried-job test covers that). The booking-claim settlement is not asserted (the fake calendar makes no claim row). Commands: `make lint`, `make typecheck`, `make imports` (26 kept), `make contract-check` pass; unit (usage, rating, boundaries) 183 passed; native PG integration: usage, booking_tools, billing_subscription, whatsapp_turn/protection/returning_customer, google_booking, receptionist_booking/turn, simulation_runs, whatsapp/simulation cassettes: 374 passed, 2 skipped.

---

## Review — one round

### QA (qa-reviewer; read the tests and the diff, ran nothing: no stack here, the unit files were not re-run)

Sound: the three writers are run through the real job principal in `tests/integration/test_billing_usage.py` (a booking on WhatsApp gives parts = sent, 2 turns, 1 booking, sources checked by id); playground and simulation chats are run through the real finish_turn/booking path with a booking that really happens, so removing the `OWNER_CHANNELS` guard goes red (member has no INSERT; job would add a row); `unknown`/`failed` parts are pinned; the rollback tests write the row and then raise, so they prove "same transaction" (not just "no call"); the period edge test uses real rows at start-1s, start, end-1s, end; `included_units` is tied to `rate` (one more unit = first overage block); the job grant, `recorded_at` refusal, other-business `with check`, no SELECT/UPDATE/DELETE/TRUNCATE and the table checks are in `test_job_isolation.py`; the matrix, self-check (`APPEND_ONLY`, pinned policy set, column grants) and `expected_job_acl` are extended; new files sit in the `rest` integration group, so `make integration` collects them. The `test_booking_tools` stub is acceptable: that world books every chat as the owner, a WhatsApp chat is never booked that way, and the real principal is covered in `test_billing_usage.py`. It only means that one test no longer proves booking-and-ledger together.

1. **major** `tests/integration/test_billing_usage.py:340-348` (and `apps/api/src/aibos_api/modules/tools/booking.py:~925-945`): the booking-failure test makes `record_chat_usage` raise on EVERY call and asserts `bookings == 0`. That encodes a bad state as the intended one: the calendar already has the event, `_confirm_and_write` then calls `_keep_row` to guarantee a row ("the event never blocks the slot with no booking behind it"), and `_keep_row` goes through `_write_booking` too, so a ledger failure now defeats that guarantee. Slipping through: a ledger outage (a missing grant after a migration, a bad metric) leaves a real calendar event, a blocked slot and no booking row/audit. The test never looks at the calendar's events, never retries the same key, and never tries a one-shot failure. Missing: (a) a transient failure (raise once): expect the row kept by `_keep_row`, one booking, one usage row; (b) the persistent case asserting what the calendar and a retry of the same key do. Either the test or the design must say which is right; today nothing does.
2. **major** `tests/integration/test_billing_usage.py` (no test): a turn that ends in anything but `reply` records no turn. `append_ending(..., "turn_failed")` has no `also`, but the only turn_failed test (line 306) fails by rollback, so it would stay green if someone passed `also=_bill_turn(turn)` to the failure endings (the Boom monkeypatch also fails that path). Missing: a model failure (scripted `BudgetExceeded`/invalid output/timeout, as `test_receptionist_turn.py` does) must give `turn_failed`, `RECEPTIONIST_TURN not in ledger`, and only the apology part counted. A customer billed for a turn she got no answer to is a money bug.
3. **minor** `test_billing_usage.py:137-173`: "each writer called twice" calls the helper `record_chat_usage` with the real ids; it does not run the three call sites twice. `test_a_retried_job...` re-runs a job with nothing left to do and re-asks the same booking, which proves the booking path by outcome only (a second `record` on the `already_done` path would give the same count: same key, `on conflict`). No test replays a duplicate inbound webhook (same provider message id) and asserts the ledger unchanged, nor a part retried after a crash between send and `sent`. Brief criterion 1 says "test each of the three writers twice"; parts and turns are only covered at the helper.
4. **minor** `append_ending`'s `also` is documented to run "never for a late writer" (a turn already `interrupted`). No test: reply arrives after an `interrupted` ending, expect no reply stored and no usage. Today structure protects it; a refactor would bill an unanswered turn.
5. **minor** `test_billing_usage.py:435-452`, `billing/router.py:_usage`: the screen is tested only for a full period (trial started 3 days ago, allowance 1000/300/200 unprorated), and only with rows of this period. No case with an add-on added mid-period (expect a prorated `included`, the wiring of `active_from`/`active_to` into `PinnedItem`), and no row recorded just before `period.start` that must not show. Proration is proven only in the pure unit test; a swapped argument in the router passes.
6. **minor** period edges are UTC instants in February only (no DST month: a period crossing 26 March or 25 October, where local midnight is UTC+2 at one end and UTC+3 at the other). `usage_totals` takes instants, so the zone logic is T452's `periods.py`; ask only that one screen/integration case uses an anchor whose period spans the change. Also no test that `usage_totals(A)` ignores B's rows with RLS bypassed (the explicit `business_id` filter is untested; RLS alone hides it).
7. **minor** `test_billing_usage.py:306-320`: the build log says a failing usage write ends the turn `internal_error`; the test asserts only `turn_failed`, not the code. A different code (e.g. `interrupted`) would pass.
8. **note** no concurrency test of two writers racing on one source (builder says so; the primary key decides; acceptable). The e2e only checks the empty card (zeros, "not included"); non-zero numbers on the screen are covered by the API-level integration test and the vitest render, not in a browser: acceptable for criterion 5 ("e2e or integration").

Counts: blocker 0, major 2, minor 5, note 1 (and the sound list above). Verdict: changes needed.

### Security (security-reviewer)

Sound. Proved on a scratch PostgreSQL 16 with both migrations applied (stub `auth.uid()`, `private.job_business_id()`): the job for A
inserts A's row (`INSERT 0 1`), the same source again with `on conflict do nothing` gives `INSERT 0 0` with no SELECT grant; B's
`business_id` and a job with no business set are both refused by RLS; job UPDATE and DELETE are refused; a member of A reads only A's
rows, a non-member reads 0; `authenticated` INSERT, UPDATE and DELETE are refused. Read: `send_outgoing`'s only caller is the worker's
job turn (`channels/turn.py:819`); channels are `playground|simulation|whatsapp` and `conversations.simulated` is generated from
`channel = 'simulation'`, so the owner's tools never reach the insert; `begin_turn` refuses another channel's conversation, so an
owner session cannot drive a WhatsApp turn; `record_chat_usage` reads the conversation under the caller's RLS with `business_id = :b`,
so a job for A cannot bill B's conversation, part or booking (the policy pins `business_id` to the job's business; the source is not
tied to a row, which only lets tampered code inflate its own business: the ADR-038 residual). `GET .../billing` runs
`require_role(MEMBERS)` before `usage_totals` on the user session, and is in the isolation matrix with `usage_events`. Self-check pins
(`APPEND_ONLY`, `PINNED_POLICY_SETS`, `JOB_COLUMN_GRANTS`, `T452_COLUMN_KEYS`) match the migration; the plain job policy correctly
stays out of `JOB_NARROWED`.

| Severity | Where | What fails | Fix direction |
|---|---|---|---|
| minor | `apps/api/src/aibos_api/modules/tools/booking.py:679` with `:942` | Same root as QA 1, from the action side: a ledger fault that repeats (`load_catalog()` raising, or a catalog version without `booking.confirmed` → `UnknownMetric` at `billing/usage.py:103`) fails both `_write_booking` and `_keep_row` after the calendar confirmed: a real event holds the slot with no `bookings` row and no audit event, only a log line. Not attacker-reachable, hence minor here. | Check the metric (`_checked`) before the calendar call, and let `_keep_row` keep the booking row and audit when only the usage insert fails (savepoint around it, log the miss for B5). |
| note | `billing/usage.py` (all three writers) | Each customer turn and part is now a billable unit; WhatsApp messages from rotating numbers get past the per-contact limits (T320) and inflate a salon's count. No money yet. | B4/B5: a per-business cap or abuse exclusion before overage is charged. |
| note | `supabase/migrations/20261216130001_usage_events_job_policy.sql:10` | Verified: `on conflict (business_id, metric, source_kind, source_id) do nothing` is `permission denied` for the job (a conflict target needs SELECT). The writer has no target, which is right; a writer that adds one fails every turn. | Keep the no-target form. |

Counts: blocker 0, major 0, minor 1, note 2. Verdict (security): ready.

### Code (reviewer)

| # | Severity | Where | What is wrong, and how to see it fail |
|---|---|---|---|
| 1 | major | `tools/booking.py:679`, through `_keep_row` `:929-942`; pinned by `tests/integration/test_billing_usage.py:340-347` | Same as QA 1 and the security minor. I rate it **major**: it is a regression of the guarantee `_keep_row` exists for. The calendar confirms the event, and then the ledger write fails and keeps failing, for example `aibos_job` lacks the grant (42501) or `UnknownMetric`. Step C rolls back, and `_keep_row` → `_write_booking` fails the same way. `_settle(kept=True)` is rolled back with it. Result: the calendar has the event, there is no `bookings` row, no audit event and the claim is unsettled, so the slot is blocked by nothing anyone can see. Before T453 the row was kept. Fix: put the ledger insert in a savepoint (`begin_nested`), at least on the `_keep_row` path, log a miss at error level, and assert in the test that the row is kept. |
| 2 | major | `channels/outbox.py:219-231`; pinned by `test_billing_usage.py:323-336` | The same root cause for a part. `_record` runs after the provider has **accepted** the part. If the ledger write fails, `sent` and `provider_message_id` are rolled back with it and the job raises. On the retry, `_claim_part` marks the row `unknown`/`interrupted`, and `_stops_here` stops the reply. Result: a 3-part reply reaches the customer as part 1 only. The row says `unknown` for a message that went out, Meta's statuses can never match it (it has no provider id), and the part is never billed. ADR-031 says the row records what happened. A savepoint around the ledger insert keeps AC3, because if the outer transaction rolls back, the usage row still goes with it. |
| 3 | minor | `billing/usage.py:14-15`, overview §3 billing cell | The docs say a turn is recorded "when a turn's reply is stored (any channel)". But `channels/turn.py` `closed()` (lines 650-707: the non-text fixed line, the cap lines) stores `reply` endings through `write_closed_turn` and records no turn. That is probably the right rule (no model call), but it is a billing definition: write "a turn the model answered". |

Asked to judge: if a failing usage write ends the **turn** as `internal_error`, that is acceptable, not a regression. That transaction commits nothing external, the customer gets an honest apology, and BEFORE_PILOT records it. The **booking** and the **part** are regressions (1, 2): there the rollback erases the record of something that already happened outside.

I agree with QA 2 and QA 4 (the late writer of `also`) and do not repeat them.

Checked and sound:
- The `billing-usage` contract: `lint-imports` gives 26 kept and 0 broken; the import-boundary overview and billing tests pass (13).
- `rowcount == 1` as "newly recorded".
- `record_chat_usage` reads the channel. The playground route only opens `playground` chats, and simulation WhatsApp mode never reaches the outbox.
- The booking key is 79 characters, within the 128 limit.
- `SubscriptionView.usage` and `included_units` share `_included` with `rate`; a lost price gives `null`, not an error.
- The card: he and en keys, logical flex (`justify-between`, `items-end`), the `0` and `null` allowance states, and no card without a subscription.
- The demo salon starts a trial, so AC5 works by hand.

I ran `pytest test_billing_usage.py test_billing_rating.py`: 62 passed. No database run.

Counts: blocker 0, major 2, minor 1. Verdict: **changes needed**.

---

## Outcome — written by the orchestrator

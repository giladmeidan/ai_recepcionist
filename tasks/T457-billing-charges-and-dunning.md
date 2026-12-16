# T457 — Charges on the fake, the card on file, dunning and the usage hold (billing row B6b, first part)

| | |
|---|---|
| Phase | Billing track (owner's go 2026-12-16, `docs/plan/billing-foundation-plan.md`) |
| Track | `full` (new tenant tables, job write grants, a definer lookup, sealed tokens, money moved on a fake) |
| Tags | `schema` `security` `ui` (the board row says `security`; `schema` and `ui` proposed, Q7) |
| Depends on | T455 and T456 (merged, 7641103) |
| Branch | `task/T457-billing-charges` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
A closed statement is charged on the fake gateway at most once, even when the answer is lost, with the tax document in
the same call; a decline walks dunning; an unusual bill is held for review before any charge (the owner's inflation cap,
before money moves). "חיוב" shows the card and each payment state. Plan row B6 except "limits in shadow" (Q1).
**Out of scope:** `BILLING_ENFORCEMENT`, `entitlements.py`, would-limit records, a new-contacts signal (the second part);
refunds (`refund` keeps no caller: a key, `find_refund` and the credit-note remainder first, T456); a real adapter, hosted
card page, webhook, an owner route that adds a card (plan §4, needs T401); automatic cancel; T455's settle margin.

### Decisions (the owner's yes needed, Q2–Q6)
- **D1 Card.** `billing_payment_methods`: provider, last four, expiry, status `active|replaced`, the token sealed by
  `core/credentials.py` (binding `<business>|<method id>|billing.card_token`); one active per business. Owner and
  administrator may add or replace it; in T457 the only path is a local script standing in for the hosted page
  (`complete_card_setup`, then saved as the job principal, null actor). A replacement makes collection due at once.
- **D2 Charges.** `billing_charges`: statement, attempt 1..10, key `<statement id>:<attempt>` (unique per business), method,
  amount, currency, status `pending|succeeded|failed|unknown` (forward only; settled is final), reason, provider reference,
  document and allocation numbers, `retry_at`, lookups, `next_lookup_at`. Row first in a committed transaction, the call
  with no transaction or lock held (ADR-030), the result in another. Attempt n+1 only after n is `failed`. `unknown`, a
  crash-left `pending`, `IdempotencyConflict` or any exception from the port → `find_charge` under the SAME key at +1 m,
  5 m, 30 m, 2 h, 6 h, then daily; `None`/`UNKNOWN` → look again; one `billing_charge.unresolved` after 24 h; never a new
  key. `PaymentError` → `failed`, `billing_charge.refused`, no retry or status move. Document: buyer from the account, a
  line per statement line (quantity 1), its VAT rate, gross = statement gross. A zero gross statement gets no row.
- **D3 Dunning** (placeholder `RETRY_DAYS = (1, 3, 7, 14)` after the first failure). A decline, or no card, missing
  billing details, an unreadable token (`failed` rows `no_payment_method`, `billing_details_missing`,
  `payment_method_unreadable`, no call) → active→past_due (`payment_failed`); the last retry failing → suspended
  (`dunning_exhausted`); never canceled. Nothing unpaid → active (`payment_succeeded`). Only via `transition`, audited.
  **D4** Trial → active at the close of period 0, in its transaction (`trial_ended`).
- **D5 The hold (the inflation cap).** A statement whose overage lines (incl. `trial_overage`) exceed its plan fee (base
  + proration) is closed as usual with one `billing_statement.held` event, never charged automatically; an operator
  script releases it to one attempt, then the usual rules. `rate()` is unchanged.
- **D6 Tick.** `private.billing_collect_due(max)`, ADR-040's rules (ids only, 1–1000 else 22023, non-canceled,
  `aibos_api` only), on a new `billing_subscriptions.next_collect_at <= now()` (null: nothing). The close sets it for a
  gross > 0 statement; job `billing.collect` (lock `billing-collect`) runs what is due, oldest first, then sets the next.
- **D7 Demo gateway.** `PAYMENTS_DEMO=1` (refused without an explicit `APP_ENV=local`, as `CALENDAR_DEMO`) gives the worker
  `DemoPayments`: a `FakePayments` whose outcome is read from the demo card's token (`approve`, `decline`, `insufficient`,
  `timeout-after`, `timeout-before`, `late`), no shared state; `make start` sets it. No port configured: no lookup.

### Job grants for the owner's yes (ADR-020 decision 6; residual until T043)
`billing_accounts` SELECT. `billing_payment_methods` SELECT; INSERT (`id`, `business_id`, `provider`, `key_id`, `nonce`,
`ciphertext`, `last_four`, `expiry_month`, `expiry_year`); UPDATE (`status`, `replaced_at`) of an `active` row only.
`billing_charges` SELECT; INSERT (`business_id`, `statement_id`, `attempt`, `idempotency_key`, `payment_method_id`,
`amount_minor`, `currency`, `status`, `reason`, `retry_at`) of a `pending` or `failed` row; UPDATE (`status`, `reason`,
`provider_reference`, `document_number`, `allocation_number`, `retry_at`, `lookups`, `next_lookup_at`, `settled_at`) of a
`pending` or `unknown` row only. `billing_subscriptions` UPDATE (`next_collect_at`). No DELETE. Owner and administrator
SELECT both tables (ciphertext opaque, ADR-033 decision 4); no `authenticated` write.
- **Steps** (each green): migration, self-check; card, demo gateway; `charges.py`, D4; worker; "חיוב"; scripts, docs.

### Acceptance criteria
1. `make billing-card ARGS='--card approve'` saves one active card; again replaces it. No token, nonce or ciphertext in
   a route, log, audit or job payload. No key → `not_configured`, nothing written; not local → refused; copied rows fail.
2. Period 0's close moves trialing→active, audited; a gross 0 statement never gets a row or a port call.
3. Approve: the row is committed `pending` before the call, no transaction or lock open during it (`before_call`), then
   `succeeded` with reference, document, allocation, audited. Document gross = amount = statement gross (property test).
4. `timeout_after_charge` → `unknown`, the next lookup settles it, one charge held. `timeout_before` → `None` on every
   lookup, one `unresolved` after 24 h, never attempt 2. `late`, `fail_lookup` settle later. `IdempotencyConflict`, an
   exception, a crash-left `pending` resolve by lookup. Two collects at once: one row, one charge.
5. Decline: `failed` with the code, past_due; no call before `retry_at`; retries at +1, +3, +7, +14 days (injected
   clock); the fifth failure → suspended, no more automatic attempts. A replaced card is tried at once; success with
   nothing else unpaid → active. No card, missing details, unreadable token: no call, same dunning.
6. `PaymentError` → `failed` with its code, `refused` event, no retry, status unchanged.
7. Hold: overage above the fee → `held` at the close, no attempt by any collect; the release script → one attempt.
8. The lookup: due ids only, ≤ `max`, refuses 0 and 1001, canceled never, `aibos_api` only, a planted `pg_temp` type
   changes nothing. A tick queues one collect per due business, a second none; a failing business never stops the
   next. One test runs tick → real queue → handler → fake → a paid row.
9. Owner and administrator read their cards and charges; operator, viewer, B's owner none; no user writes. The job: its
   own business only, an insert for B refused, no UPDATE of a settled charge or replaced card, no DELETE.
10. "חיוב" (owner, administrator): the card or "no card"; per statement paid (date, document number), declined (reason in
   words, next try), checking with the provider, held for review, nothing to charge, not charged (no card or details);
   `he` RTL and `en`, 375 and 1024 px; e2e.
11. `make start`; `--card decline`, `make billing-close` → declined, past_due; `--card approve` → paid, active;
   `--card timeout-after`, close → "checking", then paid, one charge; `make billing-collect ARGS=--age` ×4 on a declining
   card → suspended. `PAYMENTS_DEMO` without an explicit local `APP_ENV` → the settings refuse.

### Files likely touched
Two migrations; `modules/billing/{payment_methods,charges,demo_payments,statements,subscriptions,router}.py`, `audit/`,
`core/settings.py`; `aibos_workers/{billing,worker}.py`; `scripts/{billing_card,billing_collect,start.sh}`, `Makefile`,
`CLAUDE.md`; `tests/{tenant-isolation,integration,e2e}/**`, `apps/*/tests/`; web `billing-*`, `api/billing.ts`, messages;
`packages/api-contracts`; ADR-041 (new), notes in ADR-020/033/038/040, overview, runbook `billing.md`, BEFORE_PILOT.

### Tests
Unit: dunning dates, hold rule, document builder, demo cards, settings. Integration (RLS, fake port): 2–8, 11's scripts,
the production path; from BEFORE_PILOT (T452) two sessions moving one subscription. Isolation: 1, 8, 9. E2E, vitest: 10.

### Review panel
`reviewer`; `security-reviewer` (job write grants, a second cross-business lookup, sealed tokens); `qa-reviewer` (unknown
results, concurrency, dunning clock); `ux-reviewer` (new states on "חיוב"; no design screen exists: follow T455's cards).

### Risks, invariants and what to read first
Invariants 8 ("paid" only after `SUCCEEDED`) and 1; the DB clock. The risk is a double charge. A demo worker restart
loses the fake's charges (an `unknown` stays unknown: safe). Read plan §2–§3, ADR-020, -030, -031 d4, -033, -038, -040,
T455/T456, `payment_port.py`, `JobContext.side_transaction`, `channels/outbox.py`, `db-migration`.

### Questions for the owner
Q1 split off "limits in shadow". Q2 the hold as the cap (D5). Q3 dunning days, suspend not cancel. Q4 the grants, lookup,
sealing. Q5 D4. Q6 no card or details is a failed attempt. Q7 tags. Work cannot start before Q1, Q2 and Q4.

### Owner approval
Needed (`schema`, `security`, a split) · Given on: 2026-12-16, all as recommended: Q1 split (limits in shadow is T458, B6c); Q2 the hold is the cap (overage above the plan fee is held until an operator releases it); Q3 retry +1/+3/+7/+14 days, then suspended, never canceled automatically; Q4 the job grants, the `billing_collect_due` lookup and sealing the card token (ADR-033 note) exactly as listed; Q5 trialing becomes active at the close of period 0; Q6 no card or no billing details is a failed attempt; Q7 tags `schema security ui`; refunds out of T457.

---

## Build log — written by `builder`

**Built.** Migrations `20261216170000/170001` (card + charges tables, job grants exactly as listed, `private.billing_collect_due`); `payment_methods.py` (sealed token), `charges.py` (collect, dunning, hold, lookups, status), `demo_payments.py`, close hooks (trial to active at period 0, `next_collect_at`, held event); worker job `billing.collect` + second tick in the close's loop; `GET /billing/card` and a `payment` per statement; web card + payment line; `make billing-card`, `make billing-collect`; ADR-041 and notes in ADR-020/033/038/040.
**Decisions.** Hold is derived (overage lines > base+proration, no charge row), release = a `failed`/`released` control row, not a payment failure. Retry at max(first failure + 1/3/7/14 d, now + 1 d); a new card is tried at once even after the 5th failure. Status derived and idempotent (`reconcile`), never canceled. "Unresolved" is count-based: the 6th inconclusive look (32 h 36 m). Collection finish locks the subscription row (the close's lock) before it writes `next_collect_at`. No gateway configured: the collect tick does not run. No key: skipped, next try in 1 h.
**Deviations.** None from the brief's scope. `make start` also sets `BILLING_TICK_SECONDS=5` for the worker. Document wording is placeholder English (BEFORE_PILOT). Owner-card route not built (T401). T458 not built.
**Hebrew drafts for the owner (`Billing.money.card.*`, `payment.*`; he / en):** כרטיס אשראי לחיוב / Card for charging; "אנחנו שומרים רק את ארבע הספרות האחרונות ואת התוקף" / "We keep only its last four digits and expiry"; "עוד לא נשמר כרטיס. עד שיישמר כרטיס, אי אפשר לחייב" / "No card is saved yet. Nothing can be charged until one is"; "שולם ב־{date}. חשבונית מס קבלה {document}" / "Paid on {date}. Tax invoice-receipt {document}"; "החיוב נכשל ({reason}). ננסה שוב ב־{date}" / "The charge failed ({reason}). We will try again on {date}"; "…לא נשארו ניסיונות. המנוי מושעה…" / "…no tries are left. The subscription is suspended…"; "החשבון הזה גבוה בצורה חריגה, ולכן הוא לא חויב…" / "This bill is unusually high, so it was not charged…"; state labels (שולם, בבדיקה, נכשל ננסה שוב, ממתין לבדיקה, עוד לא חויב...) and the seven reasons.
**Commands (native PostgreSQL 16 with the migrations; no Supabase stack here).** `make lint` ok; `make typecheck` ok (mypy strict, web tsc, e2e tsc); `make imports` 26 kept, 0 broken; `make contract-check` in sync; `uv run mypy tests/tenant-isolation` and `tests/integration` ok. Unit: `apps/api/tests/test_billing_charges.py` 34 passed; web `vitest run` 159 files, 4592 passed. `tests/integration/test_billing_charges.py` 24 passed (production path tick to real queue to handler to fake to paid row; row committed and no lock at the call; lost answer, crash-left pending, exception, conflict; dunning to suspended; hold and release; two collections at once; two real sessions on one subscription). Together with the close, subscription, worker-process, job-queue files and all `apps` tests: 4770 passed, 1 failed (the proxy-blocked guard test below), 2 skipped.
Tenant-isolation `-k "not real"`: 51 failed, 885 passed, 14 errors; the 51 failures are a subset of the baseline's 52 on the untouched HEAD (self-check findings in Supabase-managed schemas, Storage, the PG16 ACL letter, the `postgres` member: environment only); none new.
**Not run here.** `make e2e` (the card's empty state is one added line in `tests/e2e/billing.spec.ts`, type-checked only), the stack-backed legs of `make integration` and the `real` tenant-isolation target, `make verify` (CI). One unit test, `llm/test_llm_guards.py::test_the_guard_fires...`, fails here only because the proxy blocks `example.invalid`.
**Open questions.** The hold's threshold (overage above base) is invented: owner to set. Whether a canceled subscription's open charge should still be looked up (excluded now). Real adapter: Hebrew document wording, allocation numbers, `find_refund`.

---

## Review — one round

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

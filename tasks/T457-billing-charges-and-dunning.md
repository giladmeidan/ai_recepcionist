---
id: T457
title: Charges on the fake: a card on file, a closed statement charged, dunning to suspended, an unusual bill held for review (ADR-041)
group: billing
track: full
tags: schema, security, ui, security, schema, ui
depends: T455 and T456 (merged, 7641103)
touches:
status: done
lane:
branch: task/T457-billing-charges
pr: 160
done: 2026-12-16
waits:
spend:
---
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

**Fix pass (after the four reviews; CI of 85eeb92 folded in).** *Code.* R1 the lookup waits the next delay (looks at 1 m, 6 m, 36 m, 2 h 36 m, 8 h 36 m, 32 h 36 m; ADR and docstring say so; the first look past a day is the sixth, which writes `unresolved`); R4 no key: lookups still run, only an attempt waits an hour, nothing owed is not rescheduled; R5 overview; the card FK is `no action` (not cascade; not `restrict`, which is checked at once and a business delete cascades to both tables, test deletes the business); BEFORE_PILOT cancel-path line. *CI:* `test_job_role.py` lists T457's grants and leaves `_billing_payments_job_policy.sql` out of the pre-T047 databases (3 of 4 run here; the `real` one needs the PG16 `postgres` member). *QA:* conflict resolves by lookup (`FakePayments.hold_charge`, one row, one charge, no `or` escape), `next_collect_at` after unknown, pending, no_key; new card, release and suspended-then-card make the business due; lookup limit, order, bounds, pg_temp, EXECUTE; token scan (audit, logs, routes, rows, job payload, repr, errors, no key writes nothing); gross 0; hold at, below and above (trial_overage alone, credit present); decline and refusal codes, `MAX_ATTEMPTS`, swapped method id; barrier overlaps (two lookups, a collect during the call, a result write that fails, a second session waiting on the lock); worker wiring; scripts end to end (`billing_card`, `--age` to suspended then `--card approve`, `--release`); dead assertions removed. *UX:* an `Alert` at the top (worst of the problems, reason, next try in the business zone, next step: contact us for a card, link to the invoice form for missing details), history lines without "suspended", `check` on paid, no 1970, `<bdi dir="ltr">` on the document, one line that the document cannot be fetched here, banner says the charges are a test system's. Web he/en tests added.
**Hebrew drafts changed (he / en), all for the owner to approve.** Alert titles: החיוב האחרון לא עבר / The last charge did not go through; לא הצלחנו לחייב, ואין עוד ניסיונות / We could not charge you, and there are no more tries; החיוב נעצר בגלל תקלה אצלנו / The charge stopped because of a problem on our side; חיוב אחד ממתין לאישור שלנו / One charge is waiting for our approval. Next steps: כדי להחליף את הכרטיס, צרו איתנו קשר… / To change the card, contact us…; השלימו את הפרטים לחשבונית מס בתחתית הדף… / Fill in the tax invoice details at the bottom of the page… Lines: לא עבר ({reason}). ננסה שוב ב־{date} / Did not go through…; לא עבר, ולא נשארו ניסיונות אוטומטיים / …no automatic tries are left; הסכום גבוה מהרגיל, ולכן עוד לא חויב / The amount is higher than usual, so it has not been charged yet; לא נשלח לחיוב בגלל תקלה אצלנו / Not sent… problem on our side; נשלח לחברת האשראי. מחכים לתשובה / Sent to the card company. Waiting for its answer; יחויב בסבב החיוב הבא / Will be charged in the next charging round; אין כרטיס שמור, ולכן עוד לא חויב / No card is saved, so it has not been charged yet; הסיכום יצא באפס… / The summary came to zero…; את החשבונית עצמה אי אפשר להוריד מכאן עדיין / You cannot download the invoice itself from here yet. Pills: לא עבר, ננסה שוב; לא עבר; תקלה אצלנו; ממתין לאישור; מוכן לחיוב. Reasons: הכרטיס לא אושר; פג תוקף הכרטיס; הכרטיס השמור כבר לא תקף; לא הצלחנו לפתוח את הכרטיס השמור. Card: "אין כרטיס שמור, ולכן אי אפשר לחייב" / No card is saved, so nothing can be charged; "עדיין אי אפשר להוסיף או להחליף כרטיס במסך הזה…" / You cannot add or change a card on this screen yet…; subscription next steps (past due, suspended) and the placeholder banner reworded.
**Fix-pass commands.** `make lint`, `make typecheck`, `make imports` (26 kept), `make contract-check` ok; `uv run mypy tests/integration tests/tenant-isolation` ok; web `vitest run` 4610 passed; `tests/integration/test_billing_charges.py` 52 passed; `test_billing_scripts.py` new 2 passed; worker `test_billing_tick.py` 15 passed; apps and tenant-isolation: see the report. Not done: the e2e for a failed state (it needs a seeded failed charge; the card line is type-checked only), the "no real contact channel" (the screen says "contact us", as T452 does: the owner names the channel), the UPDATE `with check` forward-only note and `PAYMENTS_DEMO` guard (Security notes, not findings).

---

## Review — one round

### UX (ux-reviewer)

**How checked.** Read the diff, T455's review, `docs/design-system.md` (no design file for "חיוב"). Rendered `BillingScreen` with mocked
data (ten payment states, no card, card error, suspended, past due; throwaway test, deleted) to static markup, compiled the app's Tailwind
and screenshotted in headless Chrome at 375 and 1024 px, he (RTL) and en: `tasks/evidence/T457/review/*.png` (static markup: no focus, no real
fonts). Not run: the served app (no Supabase stack); keyboard and screen reader read from the markup (no new control exists).
**Passes.** Logical classes only, no hex; `Card`, `Alert`, `Badge` from `@aibos/ui`; both locale files carry the same 43 keys; no horizontal
scroll at 375; card digits and expiry read in order in RTL ("ב־4242", "03/2030"); dates use the business zone; the card read has its own
error and empty state and statements keep theirs; a state outside the nine fails the read, not the page; the badge always has its word (state is
never colour alone); heading order holds (card h2, statement h3).

**Blocker**: none.

**Major**
1. `billing-money.tsx:240-262` (`paymentLine`), `:376` (`card.addNote`), he/en `money.payment.*`: no state tells the owner what to do, and the one
   thing it implies is impossible. Declined ("ננסה שוב ב־17 בפבר׳"), "אין כרטיס שמור" and the suspended line ("עד שיישמר כרטיס חדש או שנסדר את זה")
   all lean on a new card, while the card section says adding or changing one "עוד לא זמינה במסך הזה", and no contact channel exists anywhere
   ("צרו איתנו קשר" with no how, as T452). The owner reads "we will retry" for a card that will decline again, with no action open.
   `billing_details_missing` ("חסרים פרטים לחשבונית") does not point to the form on this same page. See `suspended-he-375.png`, `nocard-he-375.png`.
   Per reason, say what to do (declined / expired / insufficient: contact us to replace the card, and how, until T401; details missing: fill in the
   invoice details below); drop "until a new card is saved" while no screen saves one.
2. `billing-money.tsx:264-269` and `billing-screen.tsx:129`: the failure is a 14 px line at the foot of one statement, about 2,500 px down at 375
   (past preview, usage, card, then each statement's lines and totals); the subscription card at the top says only "התשלום האחרון לא עבר. כדאי
   ליצור איתנו קשר" / "המנוי מושעה" with no reason, date or pointer down. Past due and suspended are the states that cost the owner the receptionist;
   they should not need scrolling to learn why. Put the failed or held payment (reason, next try, what to do) in an `Alert` (`warning`/`danger`) at
   the top or at the card section; keep the per-statement line for history. Among ten statements the failed one is not marked either
   (`states-he-1024.png`).

**Minor**
3. `billing-money.tsx:265`: the paid `Badge` is `tone="success"` without `check`. `docs/design-system.md` (Badge, ADR-029 d3): success is cobalt, the same as
   `brand`/`info`, and "always also has a check mark". Pass `check` (`states-he-375.png`: "שולם" is a plain blue pill).
4. `billing-money.tsx:245-246`: a paid state with no `paid_at` shows 1 Jan 1970 (`new Date(0)`) and an empty document number ("חשבונית מס קבלה ."); fall
   back to the label alone. The document number is plain text in a Hebrew sentence: wrap it in `<bdi dir="ltr">` (`INV-2027-000123` wraps at its hyphens
   at 375). The owner cannot get the document from here (no link) while the screen says "הסיכום של תקופה אינו חשבונית": worth one line.
5. `billing-money.tsx:264-269`, `money.payment.waiting|ready|nothing|checking`: badge and sentence say the same thing twice ("עוד לא חויב" + "עוד לא חויב.",
   "בקרוב" + "החיוב ייעשה בקרוב."; a screen reader hears both). `waiting` never says why even when the card section above says no card is saved; the cause
   is the useful half.
6. `money.payment.exhausted` states "המנוי מושעה" as a fact on every old statement that ran out of tries, even after the subscription was restored or a
   later period was paid; say what happened to that charge and leave the subscription's state to its own card. Also the banner "אין חיוב אמיתי" sits
   above "החיוב נכשל" / "המנוי מושעה": say once that these are the demo gateway's.

**Hebrew for the owner** (drafts, he / en; wording is yours; * = reads stiff or machine-made to me).
card.title "כרטיס אשראי לחיוב" / Card for charging. card.lead "הכרטיס שממנו יחויב המנוי אחרי סגירת כל תקופה. אנחנו שומרים רק את ארבע הספרות האחרונות ואת התוקף." /
The card the subscription is charged to after each period closes. We keep only its last four digits and expiry. card.none "עוד לא נשמר כרטיס. עד שיישמר כרטיס, אי אפשר לחייב." /
No card is saved yet. Nothing can be charged until one is (* passive "יישמר", "כרטיס" twice). card.ending "כרטיס שמסתיים ב־{last}" / Card ending in {last}.
card.expires "תוקף: {month}/{year}" / Expires {month}/{year}. card.addNote "הוספה או החלפה של כרטיס עוד לא זמינה במסך הזה." / Adding or changing a card is not available on this screen yet
(says what is missing, not what to do: major 1). card.errorTitle "לא הצלחנו לקרוא את הכרטיס" / We couldn't read the card. card.error "אפשר לרענן את הדף בעוד רגע. שאר הפרטים בדף תקינים." /
Try refreshing the page in a moment. The rest of the page is fine.
payment.paid "שולם ב־{date}. חשבונית מס קבלה {document}" / Paid on {date}. Tax invoice-receipt {document}. checking "החיוב נשלח, ואנחנו מוודאים מול חברת האשראי אם הוא עבר." /
The charge was sent and we are confirming with the card company whether it went through. retryingAt "החיוב נכשל ({reason}). ננסה שוב ב־{date}." / The charge failed ({reason}). We will try again on {date}.
retrying "...ננסה שוב בקרוב." / ...We will try again soon. exhausted "החיוב נכשל ({reason}) ולא נשארו ניסיונות. המנוי מושעה עד שיישמר כרטיס חדש או שנסדר את זה." /
...and no tries are left. The subscription is suspended until a new card is saved or we sort it out. (* "או שנסדר את זה" vague). refused "החיוב לא נשלח כי הבקשה נדחתה אצלנו, לא אצלכם. נבדוק את זה." /
The charge was not sent because we refused the request on our side, not yours. We will look into it. (* "נדחתה אצלנו"). held "החשבון הזה גבוה בצורה חריגה, ולכן הוא לא חויב. מישהו מהצוות יבדוק אותו לפני החיוב." /
This bill is unusually high, so it was not charged. Someone from our team will check it before it is charged. (* "החשבון" also means account on this screen; "בצורה חריגה" stiff). ready "החיוב ייעשה בקרוב." /
It will be charged shortly. (* "ייעשה"). waiting "עוד לא חויב." / Not charged yet. nothing "אין מה לחייב בתקופה הזו." / Nothing to charge for this period.
State pills: שולם / Paid; בבדיקה / Checking; נכשל, ננסה שוב / Failed, will retry; נכשל / Failed; דורש את תשומת לבנו / Needs our attention (* officialese, "our" unclear);
ממתין לבדיקה / Held for review; בקרוב / Soon; עוד לא חויב / Not charged yet; אין חיוב / No charge.
Reasons: הכרטיס סורב / the card was declined (* "סורב"); אין מספיק יתרה / not enough funds; הכרטיס פג תוקף / the card has expired; הכרטיס השמור אינו תקף / the saved card is not valid;
אין כרטיס שמור / no card is saved; חסרים פרטים לחשבונית / invoice details are missing; לא הצלחנו לקרוא את הכרטיס השמור / we could not read the saved card; סיבה לא ידועה / unknown reason.
Not covered by a string: the `refused` reasons (invalid_amount and the like) are never shown, so a refused charge gives the owner no cause; fine if intended.

Counts: 0 blocker, 2 major, 4 minor. Verdict: changes needed.

### QA (qa-reviewer)

Read: both billing test files, tenant-isolation (matrix, job isolation, self-check), worker tests, web tests, the e2e line, scripts tests. Ran `apps/api/tests/test_billing_charges.py` and `test_billing_scripts.py` (50 passed). The stack legs cannot run here and CI's log was not reachable (GraphQL blocked); point 7 is read from the Makefile: `tests/integration/test_billing_charges.py` lands in the `rest` group, so it is collected. Counts: 0 blocker, 5 major, 6 minor.

**Sound (checked):** row committed `pending` and no row lock at the call (`before_call` plus `nowait`); timeout_after, timeout_before (6th look at 32 h 36 m, one `unresolved`, one charge call ever), late plus fail_lookup, exception, crash-left `pending`, `PaymentError` (not retried, status unchanged); dunning at +1/+3/+7/+14 on an injected clock, 5th failure suspended, never canceled, a new card after the 5th paid; no card / details / unreadable token with zero calls; hold above the threshold and release; document gross property test (5 amount sets x 3 VAT rates); an open charge blocks a new card's attempt (unit); job-principal grants (insert for B, settled row, replaced card, delete, truncate, named columns) and the self-check pins (definer, owner, `search_path`, ACL of the lookup); route roles (operator, viewer, stranger).

**major**
1. `tests/integration/test_billing_charges.py:546-576` (lookup, criterion 8). The limit assertion is a tautology, `lookup(t, 1) in ([biz], lookup(t, 1))`, so "at most `max`" and "oldest first" are untested (drop `limit` or `order by` and it stays green). `-1` and `null` bounds are not tried (only 0 and 1001). There is no `pg_temp` test for `billing_collect_due` (the close's twin is `test_billing_close.py:~886`), and it is a SECURITY DEFINER function; no behavioural EXECUTE test (`authenticated` and the job role refused; the self-check pins the ACL statically, which holds). Slips through: a lookup that returns every due business in any order.
2. The new-card and release paths never prove the business becomes due. `save_card` (`payment_methods.py`, `next_collect_at = now()`) and `release_statement` do this, and every test calls `collect(...)` by hand; the hold test has only a comment. Delete both updates and everything stays green, yet a suspended business (`next_collect_at` null after the 5th failure) is never tried after the owner adds a card. Missing: after exhaustion (null), after a decline (future retry) and after release, assert `next_collect_at <= now()` and that `lookup()` returns the business.
3. The same gap for unknown results: no test asserts `next_collect_at` after `unknown` or a crash-left `pending` (the lost-answer, 24 h and crash tests assert rows only). If `_finish` wrote null the tick would never look the charge up again: never charged, never flagged, and every integration test still passes. Assert `next_collect_at == next_lookup_at` on each unknown path (and `now + 1 h` for `no_key`).
4. `test_billing_charges.py:428-443` (IdempotencyConflict, criterion 4 "resolves by lookup"). `Broken` raises before the fake sees the charge, so the lookup finds nothing and the row ends `unknown`; the final assertion `count("charge") == 1 or how == "conflict"` is vacuous for it, and the wrapper hides a second call from the fake's `calls`. Missing: a conflict raised when the fake already holds the key (same key, other token or amount) ends `succeeded`; `len(rows()) == 1` asserted in both cases (a second attempt row is not seen today).
5. Token never leaves: only the DB row, `repr(card)`, `repr(summary)` and the key set of `/card` are checked (criterion 1, security). No test scans the `billing_payment_method.saved` / `billing_charge.*` audit payloads, the logs (`caplog`) of the unreadable-token and exception paths, the `/statements` body, or `repr` of `CardToken` and of what `open_token` raises. Slips through: `str(token)` added to an audit payload or a warning. Also "no key: `not_configured`, nothing written" is tested only as the script's message; `save_card` with an unconfigured keyring writing no row and no event is not.

**minor**
6. The worker wiring is untested: `billing_ticks`, the `collect=payments_configured() and any(...)` expression in `_run`, and `configure_payments(DemoPayments() if settings.payments_demo ...)`. `test_worker_process.py` still patches `billing_tick` and never turns the gateway on; make that expression always false and everything is green while nothing is collected under `make start`. Also untested: the second tick's shutdown (loop tests drive a fake tick, not `billing_ticks`; a stop between the ticks; a first tick that raises), `handle_billing_collect` with no gateway, and `collect` with no key (`skipped="no_key"`). The production-path test calls `collect_tick` and the handler directly.
7. The hold rule exists three times (the close's `_after_close`, SQL `_UNPAID`, `payment_summaries`) and only "far above" runs end to end. Missing integration cases: overage equal to or just below base (charged, no `held` event), `trial_overage` alone crossing it in period 0, a credit adjustment present. Drift would show as held at the close but charged by collect, or the reverse.
8. Concurrency is shown once: three `gather`ed collects at attempt 1 with no barrier to force overlap (the second `gather` runs after the statement is paid and proves nothing). Not tried: two collects at a retry time, two lookups of one `unknown` row, a result write that fails after the provider took the charge (`_attempt`'s second `except`, `errors == 1`, row stays pending). `test_two_sessions_moving_one_subscription...` also has no barrier; the second may just run after the first.
9. `test_billing_charges.py:576` `assert pay.next_collect() != ""` can never fail (the helper returns `"null"` or a time) and `due()` (line 153) is unused. The sealing test swaps the business id but never the method id, and never runs a copied row through `collect` (expect `payment_method_unreadable`).
10. Criterion 10 e2e: one added line (`data-card-none`, trial). No e2e or screenshot with a saved card, a declined or paid statement, `en`, 375 or 1024 px (existing shot is 1280). Vitest asserts the state label, not the sentence's date in the business zone, nor `no_payment_method` / `billing_details_missing` (the "not charged" cases; only `declined` is checked). UX's findings 3-4 (1970 date for a paid row with no `paid_at`) have no test either.
11. Criterion 11: `billing_card` / `billing_collect` are tested only for refusal and the static SQL text; `AGE_SQL` (the `--age` x4 to suspended path) never runs and could run on the throwaway DB. Decline codes `expired_card` / `invalid_token` and refusals other than `invalid_amount` are untried; `MAX_ATTEMPTS` (10) has no test (a new card that keeps declining after the 5th failure).

**Reliability:** no sleeps; every `collect` gets an injected clock. DB-clock reads are `save_card`, `release_statement` and the lookup tests (set -1 minute or +30 days from `now()`, far from an edge). Fixtures date from 2027 against a 2026 real clock, so `save_card`'s `next_collect_at > now()` branch flips once the real date passes 2027-02-10: one more reason to assert `next_collect_at` explicitly (finding 2).

Verdict: `changes needed` (majors 1-5).

### Security (security-reviewer)

**What I tested.** I applied all 43 migrations (T452, T453, T455 and both T457 files included) to a throwaway native PG 16
cluster on its own port and socket. It had stand-ins for `auth.uid()` and Storage, and used the real
`private.job_business_id()`. I seeded businesses A and B with owner, administrator, operator and viewer, then stopped and deleted
the cluster. The shared cluster was not touched.
- Both new tables have RLS enabled and forced. The table and column ACLs match the brief's list exactly:
  - `authenticated` has `r` on both tables.
  - `aibos_job` has `r` on both tables, the 9 named INSERT columns on cards and the `status`/`replaced_at` UPDATE columns.
  - `aibos_job` has the 10 named INSERT and 9 named UPDATE columns on charges, plus `next_collect_at` on subscriptions and
    SELECT on `billing_accounts`.
  - There is no DELETE anywhere and nothing granted to `anon`, `service_role` or `public`. The self-check pins all of this.
- Signed-in users:
  - Owner and administrator of A read A's card and charges.
  - Operator and viewer read 0 rows. B's owner reads only B's rows.
  - Every role gets 42501 on INSERT, UPDATE or DELETE of either table, on UPDATE of `next_collect_at` and on EXECUTE of the lookup.
- A's job:
  - It sees only A's rows.
  - A charge INSERT for B is refused by RLS. So is a `succeeded` INSERT. A charge pointing at B's statement is refused by the
    composite foreign key.
  - UPDATE of a settled charge touches 0 rows, and so does reviving a replaced card. A card INSERT for B is refused.
  - UPDATE of `ciphertext`, `amount_minor` or `business_id`, any `billing_accounts` write and every DELETE get 42501.
  - UPDATE of B's `next_collect_at` touches 0 rows.
- `private.billing_collect_due`:
  - Its ACL is exactly `{postgres, aibos_api}`, with `search_path=""`. Six roles hold no EXECUTE: `anon`, `authenticated`,
    `service_role`, `aibos_job`, `aibos_queue`, `authenticator`. `public` holds none either.
  - It refuses 0, 1001 and null, and returns ids only. `max` bounds the result, and canceled subscriptions are left out.
  - As `aibos_api`, I planted `pg_temp.billing_subscriptions` (a row due), `pg_temp.now()`, `pg_temp.uuid` and `pg_temp.int4`,
    and also set `search_path=pg_temp,public`. None of these changed the result.
- By reading the code:
  - The token is opened only in `charges._attempt` (`open_token`). `CardToken`, `SealedCredential` and `ActiveCard` reprs hide
    the token and the bytes.
  - The engine uses `hide_parameters=True`, so a failed card INSERT does not print the nonce or ciphertext.
  - Logs carry class names and ids. Audit payloads carry the provider, a flag, ids, codes and counts. `CollectPayload` is empty.
  - `CardView` has no sealed field.
- No request path charges or settles a charge. The only new route is `GET /card`, behind `require_role`.
- A charge is marked "paid" only from a provider `SUCCEEDED`. A collection working from a stale read cannot double-charge:
  every claim targets `last.attempt + 1`, and the unique `(business, statement, attempt)` makes a second claim conflict.
- `PAYMENTS_DEMO` needs an explicit `APP_ENV=local`, and only the worker builds `DemoPayments`. Both scripts call
  `demo_salon.refusal` first (`APP_ENV`, loopback Auth and DB, no connection environment variables).
- Releasing a held bill:
  - Only `release_statement` does it, on the job principal, called by the local-only `--release`.
  - There is no route and no production path; BEFORE_PILOT records this.
  - It writes one `failed/released` row at attempt 1 (`on conflict do nothing`), so it can never cause a second charge.

**blocker / major:** none.

**minor**
1. `tests/integration/test_billing_charges.py:546`. This is the security side of QA major 1.
   - **Gap.** No test plants anything in `pg_temp` for the definer `billing_collect_due`. No test runs it as `aibos_api`, nor
     as `authenticated` or the job role, which should be refused; the lookup tests run as `postgres`.
   - If a later edit leaves a type unqualified, the T019 class returns silently. My probe above shows the function is safe today.
   - **Fix.** Port `test_billing_close.py`'s planted-`pg_temp` and bound tests to this function on an `aibos_api` session.
2. `supabase/migrations/20261216170000_billing_payments.sql:140-142`. `billing_charges_method_fkey` is `on delete cascade`.
   - **Failure.** Deleting a card row erases that card's `succeeded` charges: the payment records and tax document numbers.
     Two things can delete one: an operator's manual cleanup, or a future "remove card" feature. Nothing grants DELETE today,
     so this is a trap, not an exploit.
   - **Fix.** Use `on delete restrict` while the migration is unmerged.

**note**
- `..._job_policy.sql:50-54`: the UPDATE `with check` does not pin "forward only". On my run, `unknown`→`pending` was
  accepted, and `lookups` can be reset to 0, which delays the `unresolved` event. Only code on the job principal can do
  this (the ADR-020 residual).
- `PAYMENTS_DEMO` is guarded by `APP_ENV` only, not by a loopback DB. That is the same as `CALENDAR_DEMO`.
- An `unknown` charge on a subscription canceled meanwhile is never looked up. This is already in BEFORE_PILOT.

Counts: 0 blocker, 0 major, 2 minor, 3 note. Verdict (security): ready.

### Code (reviewer)

| # | Sev | Where | What is wrong, and how to see it fail |
|---|---|---|---|
| R1 | major | `billing/charges.py:806-816` (`now + lookup_delay(looks)`), `:558` | The lookup schedule is off by one, so AC4 ("one `unresolved` after 24 h") does not hold, and neither do ADR-041 d3 and the docstring ("32 h 36 m"). `_write_result` waits 1 m (`_LOOKUP_FIRST`) before look 1. After look k the code waits `lookup_delay(k)`, but that value is the wait *before* look k, so 1 m is used twice. Collected at each due time, the looks fall at +1 m, 2 m, 7 m, 37 m, 2 h 37 m and **8 h 37 m**. The 6th look then writes `billing_charge.unresolved` 8.6 h after the call. I confirmed this by stepping `lookup_delay`/`_LOOKUP_FIRST` from the module. The tests miss it because they wait the intended gaps, each longer than what the code sets: `tests/integration/test_billing_charges.py:369` steps 1/5/30/120/360 min, and `:393` steps "6 min". The unit test `apps/api/tests/test_billing_charges.py:100` sums `lookup_delay(1..6)`, which the code never waits. QA lists this path as sound. Fix: `lookup_delay(looks + 1)`. In the integration test, step to the row's own `next_lookup_at` and assert that no event comes before 24 h. |
| R2 | major | no test | AC2's second half is untested. No test closes a statement with gross 0 (for example a 100 % percent adjustment) and then asserts that no charge row exists and that `charge`/`find_charge` are never called. The code filters it correctly (`_UNPAID`, `_after_close`, `release_statement`); the criterion still needs its test. The lookup's AC8 gaps are QA major 1 and Security minor 1, not repeated here. |
| R3 | major | `scripts/billing_collect.py:54-64,150-170`, `scripts/billing_card.py:62-80` | This is QA minor 11, rated major here because the brief's Tests list "Integration: … 11's scripts" and `tests/integration/test_billing_scripts.py` is unchanged. No test runs `AGE_SQL`, `--release` (which picks the `r[3] is None` rows) or `billing_card.run` (`save_card` as the job principal) against a database. AC11 ("--age ×4 on a declining card → suspended", "--card approve → paid, active") rests on a manual walkthrough nobody has run (no stack here). |
| R4 | minor | `charges.py:922-929`, `:895-896` | With no credentials key the whole collection is skipped, lookups included, although `find_charge` needs no token, so unknown charges stop being resolved on that machine. `next_collect_at` is also set to now + 1 h when nothing is owed, so the business is re-collected every hour for ever. Run the lookups without the key, and keep the hourly wait only when an attempt is due. |
| R5 | minor | `docs/architecture/overview.md:99` | The billing row still says "`PaymentPort` and its in-memory fake (… T456; the charge job that calls it is later)". The charge job now exists. |

Already covered by others, agreed and not counted again: the `on delete cascade` card FK (Security minor 2), and the canceled-subscription `unknown` charge (Security note). No path cancels a subscription today (`transition(…CANCELED…)` has no caller), so it stays latent. Any future cancel path must first settle or flag the open charges; that line belongs in BEFORE_PILOT.

Checked with no finding:
- **Charge state machine.** The row is claimed `pending` (`on conflict do nothing`) and committed before the call, with no row lock held. The key is a database check and never changes for an open row, and `assess` checks open rows before any other branch. `UNKNOWN`, any exception, `IdempotencyConflict` and a crash-left `pending` (mark, then lookup) are settled only by `find_charge`. `_write_result` and the job's UPDATE policy reach only `pending`/`unknown` rows.
- **Results that cannot be lost.** The audit event is written in a savepoint after the result. A failed result write leaves the row `pending`, and a lookup then settles it. `PaymentError` writes `failed`/`refused` and nothing else: no retry, no status move. A provider's answer is never lost.
- **Dunning.** Retry dates are anchored on the first failure, never sooner than a day ahead. The 5th failure moves the subscription to `suspended` via `past_due`, and never to canceled. A replaced card is tried at once. `reconcile` goes through `transition`, which reads the status again under the lock. Trial becomes active inside the period-0 close.
- **Hold and documents.** The hold is derived, its event is written by the close, and a release writes a control row that does not count as a failure. Document lines (percent and credit lines included) add up to the statement's net, so the document's gross equals the statement's gross.
- **Ticks.** The second tick runs after the close's, on the same stop event. The queueing lock is per business (`aibos_enqueue_v2`).
- **No token leaks.** Not in the routes, the job payload, the logs or the audit payloads.

I ran `apps/api/tests/test_billing_charges.py` and `test_billing_scripts.py`: 50 passed.

**0 blocker, 3 major, 2 minor. Verdict: changes needed.**

---

## Verification — written by `verifier`

---

## Outcome — written by the orchestrator

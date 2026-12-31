---
id: T460
title: The owner adds or replaces the card on "חיוב" (a marked test page until there is a provider)
group: billing
track: full
tags: security, ui
depends: T457
touches: apps/api billing, apps/workers billing, apps/web billing
status: review
lane:
branch: task/T460-owner-adds-card
pr: 229
done:
waits:
spend:
---
# T460 — The owner adds or replaces the card

## Brief — written by the orchestrator

### Goal
A salon's owner adds the card our app charges, or replaces it, from "חיוב", without a script and without contacting us. There is
no payment provider yet, so locally the step at the provider is a marked test page. A real provider then needs its adapter, its
keys and a public address, not new screens.

### In scope
- **"הוספת כרטיס" / "החלפת כרטיס"** on the card tile, and in the notices that today say "contact us" about a missing or failed card.
  Owner and administrator only, as the billing details are today.
- **A step before the provider:** what will be charged and when, that card details are typed only at the provider, and a tick box
  agreeing to be charged automatically. The agreement is recorded (who, when, which wording version) as an audit event.
- **The way there and back:** the API starts a card setup through `PaymentPort` and answers the provider's address; the browser returns
  to our app; the worker asks the provider for the result and saves the card with today's `save_card`. The return address proves nothing.
- **The attempt is sealed** (`core/credentials.py`) with the business, the user, the provider's reference and an expiry, in an httpOnly
  cookie. No table, so no migration.
- **The test page:** on a local computer only (`PAYMENTS_DEMO=1`, refused without `APP_ENV=local`). It says it is a test, has NO field for a
  card number, and offers a card that works, one that is declined, one without funds, and "cancel".
- **After it:** the card's last four digits and expiry; saving, cancelled, failed and expired attempts each say so in Hebrew and English.
  An unpaid statement is tried on the new card, as today.
- The provider assessment brought up to date (2026-12-31); `docs/runbooks/billing.md`; an ADR-041 note.

### Out of scope
A real provider, its account, keys or adapter; real money; taking the card off without a new one; Bit, Apple Pay; refunds; customers
paying the salon; blocking a salon that does not pay (`enforce`); any schema change.

### Acceptance criteria
1. Locally, an owner with no card adds one from "חיוב" and sees its last four digits and expiry, with no script.
2. With a card on file, the owner replaces it; the old one is `replaced` and only the new one is charged.
3. After a declined charge, a new working card is charged at the next tick and the statement shows as paid.
4. Without the tick box nothing starts, on the screen and in the API; with it, one audit event holds the wording version.
5. Without a payment provider (every setup but a local test one) no card can be added: the button stays "בקרוב", the API refuses, the
   test page is 404.
6. No field, request, log line, audit payload, job payload, cookie or address of ours carries a card number or a token in the clear.
7. An operator, a viewer, a member of another business and a signed-out visitor can neither start nor finish an attempt.
8. An attempt that is expired, altered, another user's or another business's saves nothing and says so.
9. Cancelling, a failed answer from the provider and a double return leave the card on file as it was, or save one card once.
10. The screens work in Hebrew and English, at phone and desktop width, and with a keyboard.

### Files likely touched
`apps/api/.../billing/{router,payment_port,fake_payments,demo_payments}.py` and a new `card_setup.py`; `apps/workers/.../billing.py`;
`apps/web/src/components/billing-*.tsx`, the billing routes, `messages/*.json`; `packages/api-contracts`; `tests/`; the docs named above.

### Tests
Unit: sealing, expiry, wrong user or business, demo switch. Integration: start, finish, replace, cancel, double return, roles. Tenant
isolation: both routes. Web: every state. One browser test of criteria 1 to 3.

### How (decided by the orchestrator; technical, not questions)
- **Attempt.** `POST .../billing/card/setup {consent_version}`: role, gateway and key configured (else 503 `unavailable`), known consent
  version; no transaction open during the port call; the consent audit event; answers the provider's address and the sealed attempt
  (id, business, user, provider reference, expiry of 30 minutes, purpose `billing.card_setup`). The web keeps it in an httpOnly, SameSite=Lax cookie.
- **Return.** `POST .../billing/card/finish {attempt}`: opens it for this business and user, still in the role, not expired; queues
  `billing.save_card` (payload: attempt id and provider reference, no token). The worker calls `complete_card_setup`, then `save_card` with the
  ATTEMPT ID AS THE METHOD ID: a second return finds the row and does nothing, even after a newer card replaced it.
- **Status.** The screen asks for the attempt's state: saved (a row with that id), failed (an audit event with that target), or still saving.
- **Test page.** A web page of ours, 404 unless the API says the demo gateway is on. Its choice goes to a demo-only API route that answers a newly
  sealed attempt with the reference `demo-setup-<outcome>`; the real path stays as a provider's. The demo's own references are stateless,
  because the API and the worker are two processes. "Cancel" returns with nothing chosen.
- **`scripts/start.sh`** gives the API `PAYMENTS_DEMO=1` too. That file is Guarded: a thread that did not build this reads and merges it.

### Review panel
`reviewer`; `security-reviewer` (sessions, a return from outside, a stored token); `qa-reviewer` (tagged security); `ux-reviewer` (screens).

### Questions for the owner
T460-1: may it be built as proposed.

### Owner approval
Needed: yes (`security`) · Given on: 2026-12-31, by Gilad, on the card in this task's thread (T460-1).

## Build log — written by the builder

Built: criteria 1 to 10 as "How" says. The card page is its own step (`/billing/card`); the test page posts a plain form to a web
route, so the demo comes back through the same `/auth/billing-card` a provider would use.

Decisions: `adding` (`unavailable`/`provider`/`test`) on `GET /billing/card` tells the web what to draw; one save at a time per
business (advisory lock; the two-runs test fails without it); the demo's declined cards end 0002 and 9995 (one assertion in
`test_billing_scripts` changed); the web's cookie lives 2 hours, so a late return is told "expired".

Deviations: beyond "Files likely touched": `settings.py` and `.env.example` (new `BILLING_CARD_RETURN_URL`, local default),
`app.py`, `audit/service.py` (two actions, `has_event`), `billing/jobs.py`, `worker.py`, the e2e support and config, and
`scripts/start.sh` (Guarded, as briefed; `make start` itself was not run). Pinned lists gained the new action, setting and job.
Also fixed: with a closed statement, a phone's width pushed three cards off the screen (the grid and the statement's row).

Results (31 December 2026): `make lint`, `make typecheck`, `make imports`, `make contract-check` passed; web vitest 5924 passed;
`apps/api` + `apps/workers` 8062 passed and 1 pinned list, fixed and re-run; billing integration 193 passed; worker, queue,
audit and job-isolation files 918 passed; isolation walk for the card routes 25 passed; `make e2e E2E_ARGS='-g חיוב'` 4 passed.
Screenshots: `tasks/evidence/T460/`.

Not verified: no real provider; the whole `make integration`, `tenant-isolation` and `e2e` stages (CI); English at phone width; a
screen reader. Keyboard was driven in the browser on the consent step only.

Open: T460-2 (the new Hebrew). For the security review: a visit to the return address during an open setup finishes it early
and it fails (nothing saved or charged); noted in BEFORE_PILOT for the real adapter.

Review fixes (all findings): S1 is an audit event `billing_card.returned` under a lock, not `enqueue_once` (`aibos_api` may
not execute it; a grant is a schema change). `superseded` state, the 40-minute deadline, `no_tries_left` / `new_card` on a
payment. The ticked sentence is unchanged; U5 changed the two sentences about what is kept. After the fixes: lint,
typecheck, imports, contract-check passed; billing integration 136 and api/worker units 425 passed; isolation billing 168;
web 588; `make e2e E2E_ARGS='-g חיוב'` 4 (with a signed-out return). Q1-Q5, Q7 and the in-lock C2 check red under mutation.

---

## Review — one round, on d8511b8

The reviewers edited nothing; the orchestrator wrote their findings here, shortened.

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `charges.py` `MAX_ATTEMPTS`, `billing-money.tsx` | After ten attempts on a statement no new card is ever charged, while the screen promises it will be | Ten declined cards and collections, then a good card | |
| C2 | minor | `card_setup.py` `complete_setup` | An older attempt's retry can replace a newer card | A unanswered, B saved, A run again | |
| C3 | minor | `card-return.ts` | A return while signed out or with the API down is never finished; nothing leads back to it | Sign out on the card page, choose, sign in | |
| C4 | minor | `card_setup.py` | A lost last job run leaves the attempt "saving" for ever | Kill the worker on the third try | |
| C5 | minor | consent texts | Nothing ties the wording to its recorded version | Change the sentence, keep the version | |
| C6 | minor | `overview.md`, `settings.py`, foundation plan | They do not name the new files, job, routes and use | Read them | |

Verdict: changes needed.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `finish` route | One attempt can queue any number of jobs for 30 minutes | Finish 20 times: 20 jobs | |
| S2 | minor | `auth/billing-card/test/route.ts` | The demo's form route exists everywhere and reads the body before any check | POST a bad body with no cookie: 500 | |
| S3 | minor | `BEFORE_PILOT.md` | The remedy written for a real adapter does not stop a relayed provider page | By design | |

Verdict: ready. Both residuals the builder wrote down are right to leave for the real adapter.

### Tests — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | `app.py` job list | No test sees that the real API process can queue `billing.save_card` | Drop `CARD_JOBS`: green | |
| Q2 | major | `test_billing_card_setup.py` | The "no token in a log" checks do not see structured fields | Log the token as a field: green | |
| Q3 | minor | same | No administrator adds a card in a test | Owner only: green | |
| Q4 | minor | same | The worker half of "no transaction during the call" cannot fail | Call inside a transaction: green | |
| Q5 | minor | same | A provider error at the start is not tested | Remove the `try` | |
| Q6 | minor | `card-notice.tsx` | The refresh, its end and the slow text have no unit test | Delete the refresh: green | |
| Q7 | minor | `/card/test` | 404 with a real gateway is not tested | Change the condition: green | |

Verdict: changes needed.

### Screens — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | major | `billing-screen.tsx` banner | It says "replace the card" whatever the failure was: no card, or missing invoice details | A suspended salon with no billing details | |
| U2 | major | `card-notice.tsx`, `PaymentAlert` | "Card saved" stands over "the charge did not go through, replace the card", and stays after the new card was charged | Replace a declined card, do not reload | |
| U3 | minor | `card-return.ts` | Back after a save, then a card: "too much time passed" | On the test page | |
| U4 | minor | `attempt_state` | An old address says a replaced card is the one charged | Open it after a replacement | |
| U5 | minor | consent text | "We keep only the last four digits and the expiry" leaves out the sealed token | Read it | |
| U6 | minor | `card-notice.tsx` | Notices that arrive with the page may not be announced | Screen reader (not tried) | |

Verdict: changes needed. `make start` gives the API the test gateway (seen in the running process).

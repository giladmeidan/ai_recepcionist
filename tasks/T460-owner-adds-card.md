---
id: T460
title: The owner adds or replaces the card on "חיוב" (a marked test page until there is a provider)
group: billing
track: full
tags: security, ui
depends: T457
touches: apps/api billing, apps/workers billing, apps/web billing
status: building
lane:
branch: task/T460-owner-adds-card
pr:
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

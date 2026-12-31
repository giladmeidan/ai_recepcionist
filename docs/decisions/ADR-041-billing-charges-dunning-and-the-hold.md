# ADR-041: Billing charges: the card on file, charging a closed statement, dunning, and the held bill

## Status

Accepted, 16 December 2026 (approved with the T457 brief; the owner's go on the job grants, the collection lookup and the sealed card token).

T043, 18 December 2026 (ADR-044), the "until T043" of the Bad line and the Revisit line are answered. `private.billing_collect_due` is executable by `aibos_worker`, no longer by `aibos_api` (ADR-044 D5; decision 4's "`aibos_api` alone" now names the worker login). The job role's grants of this ADR are unchanged and reached by the worker login only; `PAYMENTS_DEMO` and the demo scripts build the job scope on the worker engine (`scripts/billing_*.py`). The residual that stays is the worker login's (ADR-044 D6). Decision text is not edited.

T460, 31 December 2026: the owner's card route of "Revisit when" is built, ahead of T401, on the same port and `save_card`. The API starts a setup and records the consent with the wording's version; the attempt (business, user, the provider's reference, 30 minutes) is sealed with `core/credentials.py` and held in the browser's httpOnly, SameSite=Lax cookie, so there is no table and no new grant. The return address (`BILLING_CARD_RETURN_URL`, from configuration only) proves nothing: the web asks the API to finish, which queues `billing.save_card`, and the worker reads the card from the gateway and saves it under the ATTEMPT'S ID, under a per-business advisory lock, so a second return or a second run writes nothing. The API now also holds the gateway (to start a setup) and `PAYMENTS_DEMO`; the demo's card page is the app's own marked test page, not found anywhere else. A real adapter still needs its consent terms, the check of its page's host (redirect or frame) and its notifications. From the review: one attempt queues one job (an audit event, `billing_card.returned`, under a lock); a card saved after an attempt started wins over it (`superseded`), and an attempt saves nothing 40 minutes after its start, so that the screen may then say it was not saved. A statement that used all its attempts is not charged by a new card either; the screen says to contact us.

## Context

B6b (T457) charges a closed statement (ADR-040) through `PaymentPort` (T456, on the fake) and keeps the business paying.
ADR-030 and ADR-031 already say how money is moved safely (row first, no transaction across the provider call, an unknown
result is looked up and never retried under a new key); this ADR applies them to the platform's own billing and decides
what they leave open: where the card lives, who finds the businesses to collect from, what a failure does to the
subscription, and what a bill that looks wrong does. The brief's owner answers: "limits in shadow" is a separate task
(T458); the hold is the cap; retries at +1, +3, +7 and +14 days, then suspended, never canceled; no card or no billing
details is a failed attempt; refunds are out.

## Decision

1. **The card is a sealed token.** `billing_payment_methods` keeps the provider, last four digits and expiry (what the
   owner sees) and the provider's token sealed by `core/credentials.py` (ADR-033: AES-256-GCM, bound to
   `<business>|<method id>|billing.card_token`). One active card per business (a partial unique index); a new card replaces
   the old one, which is marked `replaced` and never revived. No route, log line, audit payload or job payload carries the
   token. In T457 a card is added only by a local script standing in for the provider's hosted page; an owner route waits
   for a public address (T401).
2. **A charge is a row first (ADR-030, 031).** `billing_charges` has one row per attempt, key `<statement id>:<attempt>`
   (a check, so no job can charge under another key), written `pending` and committed before the provider is called;
   the call holds no transaction and no lock; the result is written in another transaction first, then the audit event and
   the subscription's status each in a place a failure cannot take the result back. A settled row is final (the job's
   UPDATE reaches `pending` and `unknown` rows only). "Paid" is a `succeeded` row, from the provider's `SUCCEEDED` alone.
3. **An answer that is not an answer is looked up.** `UNKNOWN`, an exception from the port, `IdempotencyConflict`, a row
   left `pending` by a crash: the row becomes `unknown` and `find_charge` is called under the SAME key at 1 minute, then
   5 minutes, 30 minutes, 2 hours, 6 hours after the previous look, then daily: the looks fall 1 m, 6 m, 36 m, 2 h 36 m, 8 h 36 m and 32 h 36 m after the call. The sixth inconclusive look (32 h 36 m after the call, the first past a day) writes
   one `billing_charge.unresolved` event for a person. A new key is never used for a statement with an open row.
4. **The collection is one job per business.** `billing.collect`, queued by the worker's tick (the close's loop, the same
   stop event) from `private.billing_collect_due(max)`: business ids only, 1 to 1000 else 22023, `search_path = ''`,
   executable by `aibos_api` alone, exactly as ADR-040 decision 4. `billing_subscriptions.next_collect_at` says when a
   business is next due; the close sets it for a statement with an amount, a new card sets it to now, the collection
   writes it from what is left (under the subscription's row lock, the close's own, so a statement stored meanwhile is
   not missed). With no payment gateway configured the tick does not run. The handler uses the job's side transactions
   only: the attempt's own transaction stays idle during the provider call. Two collections at once make one attempt
   (`insert ... on conflict do nothing` on the unique `(business, statement, attempt)`).
5. **Dunning.** A payment failure is a provider decline (`declined`, `insufficient_funds`, `expired_card`,
   `invalid_token`) or an attempt that never reached a provider (`no_payment_method`, `billing_details_missing`,
   `payment_method_unreadable`). Retries fall due 1, 3, 7 and 14 days after the FIRST failure (never closer than a day to
   the last); the fifth failure ends them. A card saved after a failure is tried at once, even after the fifth.
   A request the port refuses before any call (`PaymentError`) is not a payment failure: the row is `failed` with the code,
   nothing is retried, the status does not move and `billing_charge.refused` is written for a person.
6. **The subscription's status is derived from the statements, idempotently.** An exhausted statement: `suspended`
   (through `past_due` when active); a payment failure with retries left: `past_due`; every owed statement paid or held:
   back to `active`. Never `canceled` by this code. The end of period 0 moves `trialing` to `active` (`trial_ended`).
7. **The hold is the cap.** A statement whose overage lines (`overage`, `trial_overage`) add up to more than its base and
   proration lines, and which has no charge row yet, is HELD: derived, not stored; the close writes one
   `billing_statement.held` event and sets no due time. An operator releases it (`make billing-collect ARGS=--release`):
   a control row (`failed`, reason `released`) that is not a payment failure, and the next attempt is made at once.
   The rule and its threshold are invented until the owner sets them (BEFORE_PILOT).
8. **The job role gets exactly:** SELECT on `billing_accounts` and the two new tables; INSERT of named columns of
   `billing_payment_methods` (a new active card) and `billing_charges` (a `pending` or `failed` row); UPDATE of
   `status` and `replaced_at` on an active card only to `replaced`; UPDATE of the result columns of a `pending` or
   `unknown` charge; UPDATE of `billing_subscriptions.next_collect_at`. No DELETE. Owner and administrator read both tables
   through RLS; no `authenticated` privilege writes them.
9. **Statements stay immutable.** A statement's payment state is read from its charges (`paid`, `checking`, `retrying`,
   `exhausted`, `refused`, `held`, `waiting`), never stored on the statement.

## Consequences

Good: a provider's answer cannot be lost to a later failure; a crash between the row and the call, and a lost answer,
both end in a lookup under the same key; two workers cannot charge twice; an unusual bill is never charged by surprise;
the cross-business read is one more id-only call with the same test.

Bad: until T043 the job role's writes rest on reviewers (ADR-020 decision 6). The demo gateway keeps its charges in the
worker's memory, so an unknown result across a worker restart stays unknown (safe: nothing is charged twice) and is
flagged after a day. A refund is not built: it needs an idempotency key and `find_refund` first. An unknown result
for a subscription canceled meanwhile is not looked up (the lookup excludes canceled subscriptions). The document's
wording is a placeholder (English codes), not the Hebrew a real tax document needs. The lookup scans subscriptions without
an index on `next_collect_at`.

## Alternatives considered

- **Store the hold on the statement.** Statements are immutable; a derived rule needs no UPDATE grant.
- **A lock held across the provider call.** Blocks the close and every other collector for as long as a provider takes.
- **A new key for a retry of an unknown charge.** Can charge twice; ADR-031 forbids it.
- **Cancel after the last retry.** A person decides that; suspension stops service without losing the data.
- **The API enqueues a charge when a card is saved.** Needs the API process to hold job scope; the due time on the
  subscription gets the same result with the one scope the worker has.

## Revisit when

A real payment adapter exists (the document's Hebrew wording, allocation numbers, `find_refund`), the hold's threshold is
set with the owner, T401 brings the owner's card route, or T043 lands.

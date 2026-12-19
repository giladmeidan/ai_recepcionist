# ADR-038: The billing module, money as minor units, the catalog as a locked file

## Status

Accepted, 16 December 2026 (B1 of `docs/plan/billing-foundation-plan.md`; the owner's go on O1–O6 the same day).

T043, 18 December 2026 (ADR-044), the residual "until T043" (Consequences) (the job role can insert usage rows for any business for code on an `aibos_api` connection) is answered: that code can no longer become the job role (ADR-020's note of the same date). It is now a rule for code on the worker login, which ADR-044 D6 records; the reviewers' rule on a usage write stays.

## Context

The payment provider assessment (`docs/plan/payment-provider-assessment.md`) found that no Israeli provider can
meter usage, prorate or apply allowances, so the app computes every amount and the provider only charges it.
Amounts that are wrong by an agora, or a price that silently changes meaning, are expensive to undo once a tax
document has been issued. The schema self-check (`tests/tenant-isolation/test_schema_self_check.py`) fails closed on
any relation without `business_id`, so a platform-wide price table needs a new relation class.

## Decision

1. A module `billing` owns the commercial engine. It may import `identity` and `audit` only. Other modules will call
   it through `billing/usage.py` and `billing/entitlements.py` (B3, B6), each added with its own import contract.
2. **Money is an `int` of minor units with an ISO 4217 code**, together, always: `amount_minor bigint` plus
   `currency char(3)` in tables, `billing.money.Money` in Python. A float, a bool or a `Decimal` is refused. Amounts
   of two currencies never combine. Supported: ILS, USD, EUR (all two decimals).
3. **One rounding rule**: `round_half_up` on an exact ratio of integers, half away from zero, used only where a
   ratio is taken: VAT on a statement's net total (once) and a prorated share of days.
4. **Prices are stored before VAT.** The VAT rate comes from the catalog with an `effective_from` date.
5. **Billing periods** are pure functions of an anchor date, a cycle (monthly, yearly) and the business's IANA zone:
   local midnight to local midnight, half open, the anchor's day clamped to short months and restored after.
6. **The catalog is a checked-in file**, `packages/domain-schemas/billing-catalog.v1.json`, validated by
   `billing.catalog`. **A price id means one price forever**: `billing-catalog.lock.json` holds a fingerprint per id;
   a test fails when an id is removed, changed or not locked. A new price is a new id, locked with
   `make billing-catalog ARGS=--write-lock`, which only adds. Overage is sold per block of units so every amount is
   a whole number of agorot.
7. The committed catalog is a **placeholder** (`"placeholder": true`): invented numbers, not a pricing decision.

## Consequences

Good:

- No float or rounding drift can reach a statement; the tests compare `round_half_up` with `Decimal` on random ratios.
- A statement that records a price id can be recomputed years later and give the same lines.
- No change to the tenant-isolation harness.

Bad:

- Changing a price needs a commit and a deploy; a per-business deal must be an adjustment row, not a catalog entry.
- The lock grows forever; removing a placeholder id later means a deliberate lock edit in its own pull request.

## Alternatives considered

- **Catalog tables (`billing_plans`, `billing_prices`).** Editable without a deploy, but needs a "platform
  reference" relation class in the schema check and an operator path to write them. Not worth it before real prices.
- **`Decimal` amounts.** Exact, but invites fractional agorot and context-dependent rounding.

## Revisit when

Prices change more than once a month, or an operator who is not a developer must change them.

## Note, 2026-12-16 (T452: the subscription's writer)

B2 gives the business's subscription and its items **one writer: the job principal** (`aibos_job`), with column
grants (INSERT of named columns, a policy that only a `trialing` row is inserted and that a `canceled` row is
never updated; ADR-020 decision 6, the owner's go of 2026-12-16). No `authenticated` privilege writes either table.
The residual is ADR-020's until T043: code on an `aibos_api` connection can switch to the job role and write a
subscription for any business, and the end check does not catch a handler that tampers and restores.

So a later action of an **owner** on a subscription (cancel, change the plan, B3 onward) does not open a job scope
in the request. It checks `require_role` first and then enqueues a job (`JobQueuePort`), or goes through a
`SECURITY DEFINER` function that checks the user's own role. The job's handler is the only code that writes. Until
T043 this is a rule for reviewers, not something the database enforces.

## Note, 2026-12-16 (T453: the usage ledger)

B3 adds `usage_events`: one immutable row per billable event, **written in the transaction of the event and once per
source** (the key `(business, metric, source kind, source id)`; `on conflict do nothing`). `billing/usage.py` is its one
writer; `channels`, `receptionist` and `tools` may import that file and no other of `billing` (the contract `billing-usage`,
an allowlist like `sources-proposals`; overview section 3). Who writes is again **the job principal only**, five named
columns, no SELECT, no UPDATE, no DELETE for anyone (ADR-020 decision 6, the owner's go of 2026-12-16); `recorded_at` is the
database's clock, so a period's usage is `[start, end)` by it and a late event never reopens a closed period. The residual
of the T452 note applies unchanged: until T043, code on an `aibos_api` connection can switch to the job role and insert a
usage row for any business (it can inflate a salon's count, never change or remove a row). The owner's own tools (the
playground, a simulation) record nothing, by the conversation's channel. Usage is **units**, not money: rating is B4.

Fix pass (T453 review): what counts is **a turn the model answered** (a reply stored after a model call). A fixed reply
that writes no model call (the voice-note or picture line, a per-contact limit line) is not a turn and records nothing, nor
does a turn that ended `turn_failed` or `interrupted`; only the parts they send are counted. A usage write that fails has
two shapes by what already happened outside: for a turn it fails the transaction (`internal_error`); for a booking the
calendar made and a part the provider accepted it runs in a savepoint (`record_chat_usage_kept`), so only the usage row
is lost, logged, and the booking row and `sent` stand (B5's close finds the miss). The job's insert stays `on conflict do
nothing` with no conflict target: a target needs SELECT.

## Note, 2026-12-16 (T455: the trial and the close)

A trial is free by default: usage in `[period 0 start, trial_ends_at)` is not billed. A catalog allowance may set
`trial_included` (it needs `overage`): usage over it in the trial becomes a `trial_overage` line. The field is left out of a
price's fingerprint when unset, so the committed lock is unchanged. The close, its statements and adjustments are ADR-040.

## Note, 2026-12-16 (T457: charging)

The subscription's `past_due` and `suspended` states are now reached by the charge job (ADR-041): a payment failure moves
an active subscription to `past_due`, the fifth failure to `suspended`, and a paid statement back to `active`; the end of
period 0 moves `trialing` to `active`. Nothing here cancels a subscription.

## Note, 2026-12-16 (T458: limits in shadow)

`billing/entitlements.py` decides whether the plan would limit a customer event: no live subscription, `suspended`, a
feature no active item has, or an allowance used with no overage price to bill it by (the rating engine's own
`limits_exceeded`; what is left of a trial is `rating.trial_free_units`, the function the
`trial_overage` lines are made from, so there is one copy of that arithmetic). `trialing`, `active` and `past_due`, overage and a trial are
never limited. With `BILLING_ENFORCEMENT=shadow` (default `off`; `enforce` is refused when the settings load) the worker
asks it once, after the job's last reply is delivered, in transactions of their own under one deadline for the whole job (`core.db.transaction_deadline` and a statement timeout), and writes one
`billing_entitlement.would_limit` audit event (the job principal, the grants it already has) with a fixed payload and no
contact data; a fault is logged once and changes nothing the customer gets. `channels` may import `entitlements` beside
`usage.py` (contract `billing-usage`); `receptionist` and `tools` may not. `make billing-shadow` prints the
records beside new contacts per local day. Turning `enforce` on is a row of its own with the owner's yes. No new ADR.


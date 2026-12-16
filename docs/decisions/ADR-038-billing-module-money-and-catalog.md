# ADR-038: The billing module, money as minor units, the catalog as a locked file

## Status

Accepted, 16 December 2026 (B1 of `docs/plan/billing-foundation-plan.md`; the owner's go on O1–O6 the same day).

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

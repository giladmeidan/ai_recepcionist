# T454 — The rating engine, pure (billing row B4, first half)

| | |
|---|---|
| Phase | Billing track (owner's go 2026-12-16, `docs/plan/billing-foundation-plan.md`) |
| Track | `fast` (pure code, no table, no route) |
| Tags | — |
| Depends on | B1 (commit 26b4c67, ADR-038) |
| Branch | `task/T454-billing-rating` (local worktree; the orchestrator merges it, do not push) |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
`billing/rating.py`: one pure function that turns what a subscription pinned, a period, usage totals and
adjustments into statement lines and totals. The preview (later) and the period close (B5) both call it.

### In scope
- Inputs as frozen dataclasses or Pydantic models in `rating.py`: `PinnedItem(price_id, quantity, active_from,
  active_to)`, `Adjustment(kind: credit|percent, amount_minor or basis_points, reason)`, usage totals
  `Mapping[metric, int]`, the `Period` (B1), the `Catalog` (B1) and the local date whose VAT applies (the period's
  first day).
- Output `StatementDraft`: ordered lines (`base`, `proration`, `overage`, `adjustment`) each with price id or None,
  metric or None, quantity, `Money`; `net`, `vat`, `gross`; `vat_basis_points`; and `fingerprint` (sha256 of the
  canonical lines and totals).
- Rules (plan §3.5): a base line per item covering the whole period; an item active for part of the period is a
  `proration` line (`prorate(amount × quantity, overlap_days, period.days)`); allowances of all active items are
  summed per metric (an addon's add to the plan's); overage per metric
  `ceil((used − included) / block) × price_minor` using the block and price of the plan item that sells it (if
  none sells overage, no line, and `limits_exceeded` lists the metric); a percent adjustment applies to the net
  before credits; credits last; VAT once on the net (`vat_on`); a net below zero is clamped to zero and the
  rest reported as `carry_forward`. All prices of one draft share one currency or it is refused.
- No database, no clock, no I/O, no new dependency.

### Out of scope
Tables, routes, the preview screen, statements storage, usage collection.

### Acceptance criteria
1. Fixed cases: a full month; a mid-month start; a mid-month switch of plan (one item ends, another starts the
   same day); zero usage; usage exactly at the allowance; one over (one block charged); an addon raising an
   allowance; a credit larger than the net (carry-forward); a percent discount; a leap-year February; a yearly
   item.
2. Property tests with seeded `random` (no hypothesis): the same inputs give the same fingerprint; lines' sum
   equals `net`; `gross = net + vat`; splitting a period's item at any day gives prorations summing to the full
   base within one agora; net is never negative.
3. A price id not in the catalog, mixed currencies, or a negative usage total is refused with a clear error.

### Files likely touched
`apps/api/src/aibos_api/modules/billing/rating.py`, `apps/api/tests/test_billing_rating.py`. Nothing else.

### Risks, invariants and what to read first
ADR-038; `billing/money.py`, `periods.py`, `catalog.py` and their tests. Integer minor units only; `round_half_up`
is the only rounding. Run `uv run pytest apps/api/tests/test_billing_rating.py`, `make lint`, `make typecheck`,
`make imports` (no stack needed; Node 24 and the pinned uv are installed; run `make setup` first if needed).

### Owner approval
Not needed (fast track, no schema). Given with the plan, 2026-12-16.

---

## Build log — written by `builder`

Built `billing/rating.py`: `rate(catalog, period, items, usage, adjustments=()) -> StatementDraft`, pure, integer
minor units, `prorate`/`vat_on` from B1 the only rounding. Tests in `apps/api/tests/test_billing_rating.py` (39).

Decisions the brief left open:
- Line order: item lines (input order), overage by metric code, percent adjustments, credits.
- Several `percent` adjustments each apply to the same pre-discount subtotal (they add up); together over 100% is refused.
- A credit is applied only as far as the net allows, so the credit line shows what was used, the net is never
  negative, and the lines always sum to `net`. The rest is `carry_forward`; a credit that fits nothing leaves no line.
- Overage seller of a metric: a plan before an addon, then longest active in the period, then later start, then price id.
- Use of a metric with no allowance at all and no seller goes to `limits_exceeded` (included is 0).
- Refused with `RatingError`: unknown price id, unknown metric in usage, negative or non-int (bool, float) usage,
  mixed currencies, no items, quantity < 1, empty or reversed active range, percent over 100% in total.
- `Adjustment` is a dataclass with `.credit(minor, reason)` and `.percent(bp, reason)` constructors; `active_from`
  and `active_to` are local dates, the same half-open convention as `periods.overlap_days`.
- The fingerprint hashes lines (kind, price, metric, quantity, amount, reason), net, vat, gross, currency, VAT rate,
  carry-forward and limits.

Open question for the owner or planner: allowances of a part-period item count in full (brief: "summed"), so a plan
switch mid-period gives the customer both plans' allowances for that period. Prorating the allowance is a one-line
change in `_overage_lines` if wanted. The "time-zone change of the business" case of plan section 3.5 is not here:
`rate()` takes a `Period` already built in a zone, so it is a `periods.py` case.

Commands: `uv run pytest apps/api/tests/test_billing_rating.py` 39 passed; `make lint` ok; `make typecheck` ok;
`make imports` 25 kept, 0 broken. `make setup` fails here only on the missing gitleaks (pre-commit hook not
installed); `uv sync` and `pnpm install` were run by hand. Not run: `make test` (whole stage; only the new module
and file changed, no stack needed).

---

## Review — one round

---

## Outcome — written by the orchestrator

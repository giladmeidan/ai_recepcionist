---
id: T454
title: The pure rating engine (statement lines from plan, usage and credits)
group: billing
track: fast
tags:
depends: B1 (commit 26b4c67, ADR-038)
touches:
status: done
lane:
branch: task/T454-billing-rating
pr: 156
done: 2026-12-16
waits:
spend:
---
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

Fix pass (review 1-4): percents round once on their summed basis points and split (last line takes the rest);
an active item whose price cycle differs from the period is refused; item lines are sorted (plan before addon, price id,
start, end, quantity) inside `rate()`; the property test no longer mixes cycles and checks VAT once. Now 42 tests.

Commands: `uv run pytest apps/api/tests/test_billing_rating.py` 39 passed; `make lint` ok; `make typecheck` ok;
`make imports` 25 kept, 0 broken. `make setup` fails here only on the missing gitleaks (pre-commit hook not
installed); `uv sync` and `pnpm install` were run by hand. Not run: `make test` (whole stage; only the new module
and file changed, no stack needed).

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | blocker | `rating.py:299-319` | Each percent is rounded on its own (`round_half_up` per adjustment), so percents adding up to 100% (or close) can take off more than was charged: the net goes negative (criterion 2), and a following credit gets `applied = min(asked, -1) = -1`, which writes a **positive** adjustment line and a carry-forward larger than the credit. Round once: `off_total = round_half_up(charged × Σbp, 10000)`, split it over the percent lines with the last (or largest remainder) taking the rest; and clamp `remaining` at 0 before credits. Add the fixed case below; the seeded property test never draws it. | `rate(JAN, [item(active_from=2027-01-09)], {}, [percent(5000,"a"), percent(5000,"b")])` → lines 14765, -7383, -7383, net **-1**, gross -1. Add `credit(500,"c")` → a line of **+1**, net 0, carry_forward **501**. | fixed in 320b26b |
| 2 | major | `rating.py:161-183`, `:276-291` | A price's `cycle` is never checked against the period. A yearly price on a monthly period is charged its whole yearly amount as a `base` line every month (12× a year). Nothing is guessed but this is; the property test even feeds `YEARLY` into monthly periods. Refuse with `RatingError` when the period's span in months (`(end.year-first.year)*12 + end.month-first.month`, robust to the day clamp) differs from `price.cycle.months`, or take the cycle as an input. | `run([item(YEARLY)])` on `JAN` (monthly) → `[("base", 199000)]`, no error. | fixed in 320b26b |
| 3 | minor | `test_billing_rating.py:387-401` | "VAT once on the net" is pinned by no test that would fail: in every fixed case with several lines VAT per line sums to the same agora (percent case: 3582+522-410-180 = 3514), and the property test does not check VAT. | Change `rate` to sum `vat_on` per line → all 39 pass. Add `assert draft.vat == vat_on(draft.net, draft.vat_basis_points)` to the property test. | fixed in 320b26b |
| 4 | minor | `rating.py:276` | Item lines, and so the fingerprint, follow the caller's item order. The preview and the close (B5) will read items from the database; without the same `ORDER BY` on both, the same subscription gives two fingerprints. Sort item lines canonically (e.g. `active_from`, `price_id`, `quantity`) inside `rate()`; credits keep their given order, which matters. | `run([item(BASIC), item(MORE_TURNS)]).fingerprint != run([item(MORE_TURNS), item(BASIC)]).fingerprint` → True. | fixed in 320b26b |
| 5 | minor | `rating.py:202` | Builder's open question: allowances of a part-period item count in full. It follows the brief's "summed", but it is a revenue leak, not only a plan-switch kindness: an addon added on the period's last day costs 1/31 of its price and brings its whole allowance. Recommend prorating the allowance by `round_half_up(included × qty × days, period.days)` (units, not money); needs the planner's or owner's yes before B5, not a merge blocker for this task. | Plan + `MORE_TURNS` from 2027-01-31, `{TURN: 500}` → net 19997 (97 for the addon), against 25700 without it: 57 shekels of overage saved for 0.97. | fixed after the owner chose "prorate" (2026-12-16) |

Open choices in the build log: several percents adding on one pre-discount subtotal is sound (no
compounding, order-free), but only with one rounding on the sum (#1). The overage-seller tie-break (plan, then
longest active, then later start, then price id) is deterministic and sensible for a switch: the plan held
longer sets the block price, a tie goes to the newer plan. Full allowances for part-period items: see #5.
Credits shown only as far as they fit (instead of clamping the net) is a sound reading of the brief: lines
always sum to the net. Checked and found right: integer-only paths (no float, `prorate`/`vat_on`/
`round_half_up` the only rounding), one rounding per proration on `price × quantity`, ceil of overage blocks
(301→1, 400→1, 401→2), percents before credits, VAT on the net at the period's first day, currency mixing
refused, usage sorted by metric, `json.dumps(sort_keys=True)` for the hash, track (pure code, nothing on the
full-track list), scope (two files plus the task file, no dependency).

Verdict: changes needed (1 blocker, 1 major, 3 minors).

---

## Outcome — written by the orchestrator

- Merged into `claude/beautiful-archimedes-r9cpcu` after the fix pass (320b26b); the orchestrator re-ran the billing and import tests: 198 passed; lint, format and mypy clean.
- Finding 5: the owner chose "prorate" on 2026-12-16; allowances of part-period items are prorated by days (orchestrator, two tests).

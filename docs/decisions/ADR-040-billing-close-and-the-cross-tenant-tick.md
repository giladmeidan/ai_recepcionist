# ADR-040: Billing close: statements as snapshots, adjustments as pending rows, and one cross-business lookup

## Status

Accepted, 16 December 2026 (approved with the T455 brief: the job-role grants and the definer lookup).

T043, 18 December 2026 (ADR-044), the "until T043" of Decision 4 and of the Bad line is answered. `private.billing_due_businesses` is executable by `aibos_worker`, no longer by `aibos_api` (ADR-044 D5, "alone" in Decision 4 now names the worker login); the close then runs as one business's job principal on the worker login. The job role's grants of this ADR are unchanged and reached by the worker login only, since the API login can no longer become the job role. The residual that stays is the worker login's (ADR-044 D6). Decision text is not edited.

## Context

B5 (T455) closes a billing period: it rates the usage ledger (ADR-038, T453) into an immutable statement and starts the
next period. Something must find the businesses whose period ended, and the loop that does is the first code that
looks across businesses; ADR-020 gives every job one business. The brief's owner answers: a trial is free by default,
with an optional fair-use foundation; the usage cap is T457's; money is read by an owner or administrator only.

## Decision

1. **A statement is a snapshot.** `billing_statements` and `billing_statement_lines` are written once, by the close, as
   the job principal for one business (column-level INSERT grants, no UPDATE, no DELETE). It stores what `rate()` returned
   for the period, so a later catalog change never rewrites a closed statement. Preview and close share one computation.
2. **One period per run, a due time on the subscription.** `billing_subscriptions.next_close_at` (null: due) is the one
   column a job may update; only `periods.py` computes periods. A run that finds `now` before the period's end sets it to
   that end and writes nothing. A period that cannot be rated writes one `billing_period.close_failed` audit event and
   waits an hour; a business with no live subscription is never due.
3. **Adjustments are append-only and pending until a statement lists them.** A credit or a percent, a reason of at most
   200 characters with no control, format or surrogate character, a source `operator` or `carry_forward`. A statement's
   `adjustment_ids` consume them; nothing is updated. A negative total is carried as a new pending credit.
4. **The tick is one definer lookup and then ordinary jobs.** `private.billing_due_businesses(max)` returns business ids
   only (1 to 1000, else 22023), is executable by `aibos_api` alone, and sets `search_path = ''`. The worker calls it on
   its own login connection, then enqueues `billing.close_period` per business with `queueing_lock`, so the handler runs
   in the business's own job scope as every other job. The loop holds that one call and nothing else across businesses.
5. **The trial is free; `Allowance.trial_included` is optional.** The trial window is `[period 0 start, trial_ends_at)`.
   With the field set, usage over it in the trial is a `trial_overage` line; unset, the catalog's fingerprint is unchanged.
6. **Reconciliation counts, never writes.** After a close, billing asks two readers it is handed (`tools`, `channels`)
   for the period's confirmed bookings and sent parts and counts those missing from the ledger in the audit event.

## Consequences

Good: a closed period never changes; the cross-business read is one id-only call with a test that plants a `pg_temp`
type; the close is idempotent and repeatable under concurrency (the subscription row is locked).

Bad: until T043 the job role's writes rest on reviewers (ADR-020 decision 6; the T452 note). A usage transaction that
began before `period.end` and commits after the close read is never billed and never flagged (reconciliation reads
the ledger rows' source ids, not the commit time; a late row is simply absent from both); a settle margin is a
BEFORE_PILOT item. The public WhatsApp webhook's job scope in the API process now holds the job grants (the ADR-020
residual, until T043). A part
that was `unknown` and later `delivered` is a false miss. A canceled subscription's last partial period is never billed.
A pending adjustment cannot be reversed. The lookup scans subscriptions without an index on `next_close_at`.

## Alternatives considered

- **Procrastinate `periodic`.** ADR-018 rejected it: it needs a process that owns the schedule; our tick is a plain loop.
- **A per-business self-rescheduling chain.** A lost job stops a business's billing for good; the tick re-finds it.
- **An `UPDATE` flag on adjustments (consumed).** Needs UPDATE for the job role on a ledger table; a statement's id list
  keeps it append-only.
- **A service-role read across businesses.** Breaks the invariant that no request or job holds more than one business.

## Revisit when

A real operator path exists (the operator script is local only), subscriptions pass about a thousand (index, paging), or
T043 lands (the job role's write grants then rest on the database).

## Note, 2026-12-16 (T457: after the close)

The close now also ends the trial at the end of period 0 (`trialing` to `active`, reason `trial_ended`), makes the business
due for collection (`next_collect_at`) when the statement has an amount, and writes `billing_statement.held` for an unusual
bill (ADR-041). A statement is still never changed; its payment state is read from `billing_charges`.

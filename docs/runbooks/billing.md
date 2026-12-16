# Billing: the preview, an adjustment, the close (T455)

What the owner can try on the laptop, and what runs by itself. Design: ADR-038 and ADR-040.

## What the owner sees

"חיוב" (`/businesses/<id>/billing`, owner and administrator only) shows two cards under the plan:

- **The period so far** (the preview): the same computation the close runs, on the usage so far, with the pending
  adjustments. It changes as usage arrives and writes nothing. A period that cannot be rated shows a short message
  (409 `billing_not_rateable`); the close waits an hour and tries again. The usage list shown with it is the count the
  bill uses: the allowance is the part after the trial, in proportion, and the trial's own units are listed apart.
- **Closed statements**: one per closed period, with its lines, the VAT once, the total and any carried credit.
  A closed statement never changes, even if the catalog does.

A trial is free: usage up to the trial's end is not billed. If the catalog's allowance sets `trial_included`, usage over
it in the trial shows as a "fair use" line.

## Try it

Needs `make up`, `make demo-salon` and `make start` (the worker runs the tick every `BILLING_TICK_SECONDS`, default 300).

1. `make billing-adjust ARGS='--credit-minor 5000 --reason "goodwill"'` (or `--percent-bp 1000`) adds a pending
   adjustment to the demo salon; the preview shows it at once. The reason is up to 200 characters, never printed back
   into the audit event.
2. `make billing-close` moves the demo salon's billing one cycle back (its zone, calendar months) so a period has ended,
   closes it as the worker does, and prints the statement. Run it again for the next period. `ARGS=--no-age` closes only
   what is already due. It refuses a billing anchored after day 28 and anything that is not this computer's stack and Docker.
3. Reload "חיוב": the statement is under "Closed statements"; the adjustment is consumed (shown on the statement).

Both scripts are local only: they refuse unless `APP_ENV=local` was given and the stack and Docker are loopback. There
is no operator screen yet (BEFORE_PILOT).

## How the close works

The tick (`worker.billing_tick`) calls `private.billing_due_businesses` (business ids only), then enqueues one
`billing.close_period` per business (one at a time per business). The job locks the live subscription, closes **one**
period, sets `next_close_at` to the end of the next one, and writes one `billing_period.closed` audit event with
the counts, never names or text. A repeat or a concurrent run closes nothing twice.

Reconciliation counts the period's confirmed bookings and sent parts that have no ledger row (`missing_bookings`,
`missing_parts`) in that audit event; it never writes usage. A miss means a usage write failed in a savepoint
(see T453); find it in the logs ("a usage row was not recorded").

## When it does not close

- `billing_period.close_failed` in the audit with `not_rateable`: the catalog or the trial end does not fit the
  period (the trial must end at the business's local midnight). It is retried every hour.
- Any other error while closing (a database fault, say) is recorded the same way, with reason `error`, and retried in an hour;
  the pending adjustments stay pending until a close succeeds.
- Percent adjustments that would add up to more than 100% are refused when added (`make billing-adjust` says so), because
  such a period could never be rated.
- Nothing happens: the subscription is `canceled` (never due), or `now` is before `next_close_at`.

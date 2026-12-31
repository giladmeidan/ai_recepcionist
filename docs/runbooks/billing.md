# Billing: the preview, an adjustment, the close (T455), the card and the charge (T457), limits in shadow (T458)

What the owner can try on the laptop, and what runs by itself. Design: ADR-038, ADR-040 and ADR-041.

## What the owner sees

"חיוב" (`/businesses/<id>/billing`, owner and administrator only) shows these cards under the plan:

- **The period so far** (the preview): the same computation the close runs, on the usage so far, with the pending
  adjustments. It changes as usage arrives and writes nothing. A period that cannot be rated shows a short message
  (409 `billing_not_rateable`); the close waits an hour and tries again. The usage list shown with it is the count the
  bill uses: the allowance is the part after the trial, in proportion, and the trial's own units are listed apart.
- **Card for charging** (T457, T460): the card on file, its last four digits and expiry, or that none is saved, and
  "הוספת כרטיס" or "החלפת כרטיס" where a card can be added. With no payment provider (every setup but a local test one)
  the button stays "coming soon".
- **Closed statements**: one per closed period, with its lines, the VAT once, the total and any carried credit.
  A closed statement never changes, even if the catalog does. Each says where its payment stands: paid (with the tax
  document number), being checked with the provider, failed with the next try, no tries left, held for review, or not
  charged yet.

A trial is free: usage up to the trial's end is not billed. If the catalog's allowance sets `trial_included`, usage over
it in the trial shows as a "fair use" line.

## Try it

Needs `make up`, `make demo-salon` and `make start` (the worker runs the tick every `BILLING_TICK_SECONDS`, default 300).
Since T043 the scripts below (`billing-adjust`, `billing-close`, `billing-card`, `billing-collect`) run the job scope and the
due lookup on the worker's own login: `WORKER_DATABASE_URL` must be in `.env` (`make up` writes it once the T043 migration is
applied); without it they stop with a plain line.

1. `make billing-adjust ARGS='--credit-minor 5000 --reason "goodwill"'` (or `--percent-bp 1000`) adds a pending
   adjustment to the demo salon; the preview shows it at once. The reason is up to 200 characters, never printed back
   into the audit event.
2. `make billing-close` moves the demo salon's billing one cycle back (its zone, calendar months) so a period has ended,
   closes it as the worker does, and prints the statement. Run it again for the next period. `ARGS=--no-age` closes only
   what is already due. It refuses a billing anchored after day 28 and anything that is not this computer's stack and Docker.
3. Reload "חיוב": the statement is under "Closed statements"; the adjustment is consumed (shown on the statement).

Both scripts are local only: they refuse unless `APP_ENV=local` was given and the stack and Docker are loopback. There
is no operator screen yet (BEFORE_PILOT).

## Try adding a card (T460)

Needs `make up`, `make demo-salon` and `make start` (the API and the worker both get the demo gateway, `PAYMENTS_DEMO=1`).

1. On "חיוב" press "הוספת כרטיס" (or "החלפת כרטיס"). The next screen says what is charged and when; nothing starts without
   the tick.
2. The test page says it is a test and has no field for a card. Choose a card that works, one that is declined or one
   without funds, or cancel.
3. Back on "חיוב" the card is saved a few seconds later (the worker reads it from the gateway), with its last four
   digits: 4242 works, 0002 is declined, 9995 has no funds.
4. To see it charged, give the billing details (step 1 below) and close a period (`make billing-close`):
   the next tick charges the statement. A declined card is retried later; a working card put in its place is charged at
   once, and the page draws itself again until the result is in. A statement that used all ten attempts is not charged
   again, not even on a new card: the screen says to contact us (BEFORE_PILOT).

How it works: `POST .../billing/card/setup` records the consent (`billing_card.consent_given`, with the wording's version)
and answers the provider's address and a sealed attempt, which the web keeps in an httpOnly cookie for this browser. The
provider sends the browser back to `BILLING_CARD_RETURN_URL` (`/auth/billing-card`); `POST .../card/finish` queues
`billing.save_card`, once for each attempt (`billing_card.returned`), and the worker asks the gateway for the card. An
attempt is good for 30 minutes. Signed out on the way back, sign-in leads to the return address again. The card is saved
under the attempt's id, so a second return saves nothing more. A provider that says it never heard of the setup, or does
not answer three times, ends as `billing_card.setup_failed` (a code only) and the card on file stays. So does a job that
runs 40 minutes after the start (`too_late`), and one whose setup started before another card was saved (`superseded`).

## Try the charge (T457)

Needs the steps above, `make start` (the worker then has the demo gateway, `PAYMENTS_DEMO=1`, and ticks every 5
seconds) and a statement (`make billing-close`).

1. Give the salon its billing details on "חיוב" (the legal name, tax number and email): without them the charge fails with
   "invoice details are missing".
2. `make billing-card ARGS='--card approve'` saves a demo card. The card decides what the demo gateway does with the next
   charge: `approve`, `decline`, `insufficient`, `timeout-after` (charged, the answer lost), `timeout-before` (no answer,
   nothing charged), `late` (charged, visible at the second look). It needs the machine's `CONNECTION_CREDENTIALS_KEY`
   (`make up` makes it).
3. `make billing-collect` waits for the worker's tick and prints each charge and the subscription's status. Reload "חיוב".
4. Retries are 1, 3, 7 and 14 days after the first failure: `make billing-card ARGS='--card decline'`, then
   `make billing-collect ARGS=--age` four times moves the charges 15 days back each time; the fifth failure suspends the
   subscription (it is never canceled). A new card (`--card approve`) is tried at once and puts it back to active.
5. A statement whose usage charges are above its plan's own is held, not charged: `make billing-collect ARGS=--release`.

The charge is made only by the worker's job `billing.collect`. The demo gateway lives in the worker's memory; restart the
worker and an unknown result stays unknown (nothing is charged twice).

## Limits in shadow (T458)

The plan's limits are only recorded, never enforced. Limited means: no subscription, a `suspended` one, a feature the plan
does not include (the receptionist on WhatsApp, booking), or an allowance used up with no overage price. `past_due`, a trial
and overage are not limited. Needs `make up`, `make demo-salon`, `make demo` and the worker started as
`BILLING_ENFORCEMENT=shadow make start` (the default is `off`; `enforce` makes the app refuse to start).

1. `make whatsapp-sim`, ask something and book. The customer's replies are exactly what `off` gives: the check runs once the
   job's last reply is sent, in short transactions of its own under a 2-second budget for the whole job, and a fault in it is
   only logged ("the billing shadow check did not finish cleanly", with the error class and the business id; a timeout during
   the final commit can leave the record all the same).
2. `make billing-shadow` (`ARGS='--days 30'` for more; 1 to 90, default 14) prints, per local day of the salon's own time
   zone: new contacts, model turns, confirmed bookings and what would have been limited, by event and reason. Counts only:
   no phone, name or message text is read or printed.
3. Every booking of the demo salon is listed as `booking feature_not_included`: its trial has no booking add-on (the owner
   chose to keep it so). To see `turn suspended`, decline the card until the subscription is suspended (steps above).

The records are `billing_entitlement.would_limit` audit events (members can read them; no screen shows them yet). Use the
new-contacts column to tune the unusual-bill hold of T457.

## How the charge works

The tick calls `private.billing_collect_due` (ids only) and queues one `billing.collect` per business. The job reads the
unpaid statements and decides for each: look up an unknown charge, make the next attempt, or wait. An attempt writes its
row `pending` and commits it, calls the gateway with no transaction open, then writes the result. A lost answer is looked
up under the same key (1 m, 5 m, 30 m, 2 h, 6 h, then daily); after a day with no answer one `billing_charge.unresolved`
audit event says a person must look. Never a second charge. The log has one "billing collection ran" line per run, with
counts only.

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

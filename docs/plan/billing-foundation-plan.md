# Billing foundation: plan

**Status: approved by the owner, 2026-12-16 ("start working on this plan"; O1–O6 as recommended). B1 built (ADR-038).** Billing is a non-goal in
the product plan (`docs/product/product_plan.md`, sections 1 and 2.1). This plan proposes the foundation the owner can
move into scope (hard rule 2). It needs no money, no account and no provider, and runs on a laptop under `make verify`.

Source: `docs/plan/payment-provider-assessment.md` (same branch). It recommends Cardcom as a gateway and says our app
owns the commercial logic in every case. This plan is that logic, the **engine**, built so that a provider adapter is
the last piece and the smallest.

Read for this plan: the assessment; overview §3, §4 and §6; ADR-005 (immutable snapshots), ADR-017 and ADR-020 (app
role, job principal), ADR-030 and ADR-031 (idempotent external actions, never resend after an unknown result), ADR-033
(sealed credentials); `core/jobs/port.py` (`enqueue_once`); `modules/llm/spend.py` and the caps in `core/settings.py`;
`aibos_workers/worker.py` (`sweep_forever`); `tests/tenant-isolation/test_schema_self_check.py`.

## 1. What "foundation" means here

The foundation is everything that is true whatever we end up charging. It does not pick prices, modules or units.
It makes them **data** the engine reads, so a later pricing decision is a data change rather than a code change.

| Built now (engine) | Left as data or for later (specifics) |
|---|---|
| A money type and rounding rules; billing periods in the business's time zone | Prices, currency mix, trial length |
| A versioned catalog *format* and its loader; a placeholder catalog for tests and the demo | Which modules and plans exist, what each includes |
| Billing account and subscription, with a state machine | Upgrade or downgrade policy details |
| An append-only usage ledger fed by the events that cost us money | Which metrics are billed, the allowances, the overage prices |
| A pure rating engine: subscription + usage + adjustments → statement lines | Discounts and promotions beyond a plain credit or percentage line |
| Immutable statements; period close as a job | Invoice wording and layout (the provider issues the tax document) |
| `PaymentPort`, its fake, charges that are idempotent and resolve unknown results | Cardcom (or Grow) adapter, hosted card page, real webhooks |
| Entitlement and limit checks, **in shadow mode** | Turning enforcement on; dunning day numbers |
| A read-only owner screen "חיוב" (plan, usage, preview, past statements) | Self-serve plan change, card update, refunds UI, operator admin |

## 2. Principles (each one is a rule the rows test)

1. **The app owns the commercial truth; the provider is a pipe.** Catalog, prices, subscriptions, usage, statements
   and limits live in our tables and files. The provider stores the card token, executes a charge for an amount we
   computed, and issues the tax document in the same call (assessment §6).
2. **Money is integer minor units with a currency.** `amount_minor bigint` and `currency char(3)` are always together
   in a table; in Python, a frozen `Money(minor: int, currency: str)` that refuses mixed currencies and floats.
   One rounding rule (half up to the agora) applied at one place per line, and VAT computed **once** per statement on
   its taxable total. Prices are stored before VAT; the VAT rate comes from the catalog with an effective date.
3. **What defines a price is never edited in place.** A price id means one amount forever; a new amount is a new id
   (the snapshot rule, ADR-005). A closed statement records the price ids and the catalog version it used, the way a
   conversation pins a snapshot.
4. **Ledger first, computed later.** Usage is an append-only event, written **in the same transaction** as the thing
   that caused it, with a unique source id so a retried job counts once. Statements are computed from the ledger,
   never from operational logs (`llm_calls`, `channel_messages`) that are not billing records.
5. **Closed is closed.** Statements, statement lines and usage events are append-only (`APPEND_ONLY` in the schema
   check). A correction is an adjustment on the next statement, never an edit.
6. **A charge follows the booking rules** (invariant 8, ADR-031): write the charge row with its idempotency key
   first, then call the provider; on an unknown result never charge again, resolve it with `find_charge`; tell the
   owner "paid" only after the provider confirmed it; a provider notification is a hint that a lookup confirms.
7. **Code decides, nothing is enforced until the owner says so.** Entitlement checks run everywhere from the start,
   in `off` or `shadow` mode (`BILLING_ENFORCEMENT`, default `off`); shadow records what *would* have been limited as
   an audit event, so limits are tuned on real data before they ever stop a salon.
8. **Tenant rules unchanged.** Every billing table has `business_id`, forced RLS and the policy shapes the harness
   already knows. Owner and administrator members **read** billing; only the job principal writes statements, charges
   and usage. No user request writes a money amount.

## 3. Design

### 3.1 A new module: `billing`

`billing` may import `identity` and `audit` (overview §3). It does not import `llm`, `channels`, `receptionist` or
`tools`; they call **it**, so there is no cycle. As with `sources-proposals`, an import-linter contract limits the
files other modules may import to two: `billing/usage.py` (record an event) and `billing/entitlements.py` (ask
whether something is allowed). Everything else in the module is private.

| File | Holds |
|---|---|
| `money.py` | `Money`, rounding, VAT on a total |
| `periods.py` | Pure: the period containing an instant, from the cycle, the anchor and the business's time zone; proration by days |
| `catalog.py` | Loads and validates the catalog file (Pydantic); looks up a price id; refuses an edited id (hash check) |
| `accounts.py`, `subscriptions.py` | The billing account and the subscription state machine; every transition audited |
| `usage.py` | `record_usage(session, business_id, metric, quantity, source_kind, source_id)`, the one writer of the ledger |
| `rating.py` | Pure: `rate(pinned_subscription, catalog, usage_totals, adjustments, period) -> StatementDraft` |
| `statements.py` | Preview (computed, not stored) and close (stored, immutable) |
| `payment_port.py`, `fake_payments.py` | The port and its scriptable fake |
| `charges.py` | Charge attempts, unknown-result resolution, refunds later |
| `entitlements.py` | `allowance_left(business, metric)`, `may_use(business, feature)`; `off`, `shadow`, `on` |
| `jobs.py` | `billing.close_period`, `billing.charge`, `billing.resolve_charge` |
| `router.py` | Read-only routes for "חיוב" |

### 3.2 The catalog is a checked-in data file, not a table

The schema self-check fails closed on any relation that has no `business_id` (it knows only tenant and queue
tables). A platform-wide `billing_plans` table would need a new relation class in the harness and its own ADR. The
house style already has the answer: versioned data files validated by code (`salon-template.json`,
`simulation-lines.v1.json`). So:

- `packages/domain-schemas/billing-catalog.v1.json`: metrics (code, unit, name keys for i18n), features, plans,
  prices (id, plan or add-on, cycle, `amount_minor`, currency, allowances per metric, overage per **block** of units),
  and VAT rates with `effective_from`.
- Overage is priced per block (for example per 100 messages) so every amount stays a whole number of agorot.
- A test keeps a hash of every price id; changing what an existing id means fails CI. Adding a new id is free.
- A per-business deal (a discount, a credit) is tenant data: `billing_adjustments`, below.
- Revisit when prices change often enough that a deploy per change hurts; then the harness learns a "platform
  reference" class by ADR.

The placeholder catalog has one plan, one add-on and three metrics, marked as invented. It exists so the engine and
the demo have something to rate.

### 3.3 Tables (all with `business_id`, forced RLS)

| Table | Holds | Writes | Notes |
|---|---|---|---|
| `billing_accounts` | One per business: legal name, tax id (ח.פ./ע.מ.), address, billing email, currency | Owner or administrator (columns granted, like the root) | The buyer details a tax invoice needs; nullable until the first charge |
| `billing_subscriptions` | Status (`trialing`, `active`, `past_due`, `suspended`, `canceled`), cycle, anchor, current period, scheduled change, catalog version | Job principal and a service function called by an owner action | One live row per business (unique partial index); status moves only along the state machine |
| `billing_subscription_items` | Price ids on the subscription, quantity, from / to | Same as above | History kept; an item is closed with `to`, never deleted |
| `usage_events` | Metric, quantity, `source_kind`, `source_id`, `recorded_at` (DB clock) | Job principal (and the API path for owner-side metrics) | Append-only; unique `(business_id, metric, source_kind, source_id)`; counts in the period that holds `recorded_at`, so a late event never reopens a closed period |
| `billing_adjustments` | A credit or a percentage, reason, actor, the period it applies to | Operator path (a script until there is an admin) | Append-only; a reversal is a new row |
| `billing_statements` | Period, subscription and catalog version pinned, totals (net, VAT, gross), a hash of its lines | Job principal | Append-only; one per business and period (unique) |
| `billing_statement_lines` | Kind (`base`, `proration`, `overage`, `adjustment`), price id, quantity, `amount_minor` | Job principal | Append-only, written with the statement |
| `payment_methods` | Provider, token **sealed** with `core/credentials.py` (ADR-033), last four digits, expiry, status | Job principal (from the confirmed card setup) | Never readable as a token by a member |
| `charges` | Statement, attempt number, idempotency key (`statement_id:attempt`), status (`pending`, `succeeded`, `failed`, `unknown`), provider reference, document number, allocation number | Job principal | Status moves forward only, like `channel_messages`; the row is written before the provider call |
| `payment_provider_events` | The raw notification, stored once by provider event id | Webhook door, later | Built with the adapter row, not in the foundation |

Payment state is not a column on the statement (that would make it mutable); it is read from its charges.

### 3.4 Where usage comes from

Each call is one line, in the transaction that already exists, with a source id that is already unique:

| Metric (placeholder code) | Recorded in | Source id |
|---|---|---|
| `whatsapp.outbound_part` | `channels/outbox.py`, when a part is recorded as sent | the `channel_messages` id |
| `receptionist.turn` | the receptionist's turn, when it completes (any channel) | the turn's event id |
| `booking.confirmed` | `tools/booking.py`, when the calendar confirmed it | the booking key |

Simulation and the playground record nothing: they are the owner's tool, not a customer's use. Whether Meta billed a
part (T322) becomes a field once T322 stores it. Voice minutes join in Phase 5 as one more metric and one more call.

### 3.5 The rating engine

`rate()` is a pure function with no database and no clock of its own. It takes what was pinned (the subscription's
items and the catalog version), the period, the usage totals per metric and the adjustments. It returns statement
lines and totals. Rules: base price per cycle; proration by days in the business's time zone when an item starts or
ends inside the period; allowances prorated the same way, in units, rounded half up once per item (the owner's
decision, 2026-12-16: an add-on bought on the last day brings only that day's share); overage as `ceil((used - included) / block) * block_price` when used exceeds the allowance;
adjustments last; VAT once on the taxable total. Tested with fixed cases (a month, a mid-month upgrade, zero usage,
exact allowance, one over, a leap year, a time-zone change of the business) and property tests: the total is never
negative without a credit, prorations of a split period add up to the whole to within one agora per split, and the
same inputs always give the same lines and hash.

The preview the owner sees and the closed statement call the same function. The preview's inputs are "now", and the
close's are the period's end.

### 3.6 Period close and the cross-tenant tick

Today every job belongs to one business and nothing runs across businesses. The worker already runs one periodic
loop, the stalled-job sweep (`sweep_forever`). The billing tick is a second loop of the same shape:

1. Every few minutes it calls `private.billing_due_businesses(limit)`, a narrow `SECURITY DEFINER` function that
   returns **ids only** of businesses whose current period has ended. This is the same shape as the WhatsApp
   webhook's one lookup (ADR-032).
2. For each id it calls `enqueue_once(billing.close_period, business_id, lock = "billing-close:<period start>")`.
3. The job runs as that business's job principal: it reads the ledger, calls `rate()`, writes the statement and its
   lines, rolls the subscription to the next period, writes an audit event, and (once a payment method exists)
   enqueues `billing.charge`, all in one transaction. A second run for the same period finds the unique statement
   and does nothing.

This is a platform change, so it gets **ADR-040** in its row.

### 3.7 `PaymentPort` and its fake

```
start_card_setup(business, return_url) -> CardSetup          # a hosted page; we never see card data
complete_card_setup(provider_reference) -> PaymentMethodInfo # token, last four, expiry, after a lookup
charge(token, amount: Money, idempotency_key, document: TaxDocumentRequest) -> ChargeResult
find_charge(idempotency_key) -> ChargeResult | None          # how an unknown result is resolved
refund(charge_reference, amount: Money, document) -> RefundResult
capabilities -> {issues_tax_document, signed_notifications, currencies, ...}
```

The document request (buyer details, lines, VAT) travels **inside** `charge`, because Cardcom and Grow issue it in
the same call. `ChargeResult` is `succeeded`, `failed(reason)` or `unknown`. The fake can be scripted to approve,
decline, time out after charging (the dangerous case), time out before charging, and answer `find_charge` either way.
The port is shaped for gateways. A merchant of record (Paddle) is not an adapter swap; the assessment §6 says why.

Card setup is built on the fake (T460, ADR-041 note), ahead of the adapter: the owner or an administrator agrees to the
automatic charge, the API calls `start_card_setup`, and the job `billing.save_card` calls `complete_card_setup` after the
browser is back. The demo gateway's card page is the app's own marked test page.

### 3.8 Entitlements and limits, in shadow mode

Built in T458 (ADR-038 note, 2026-12-16). `billing/entitlements.py` reads the subscription, its items and the open
period's usage (the preview's own read) and decides, purely: limited means no subscription, `suspended`, a feature no
active item has, or an allowance used with no overage price (the rating engine's `limits_exceeded`); `past_due`, a
trial and overage are not limited. It is called in one place, `channels/turn.py`, after a customer's WhatsApp reply is
delivered: once for the turn and once per booking it made, not for the setup turn or the simulation start. In `off`
(the default) nothing is called. In `shadow` (`BILLING_ENFORCEMENT=shadow`) the answer is recorded as an audit event,
`billing_entitlement.would_limit`, and nothing changes for the salon; `make billing-shadow` prints the records with new
contacts per local day. `enforce` is not built and the setting refuses it; turning it on is a row of its own with the
owner's yes. The existing USD caps (our cost) stay as they are: they protect us, while these limits are the customer's
plan.

Dunning is a data list of retry days (for example 1, 3, 7, 14) and a final status. In the foundation it moves a
subscription to `past_due` and `suspended` and records the shadow outcome. It never blocks.

## 4. Rows

Each row is one thing the owner can try, under `make verify`, with the fake. Proposed numbers are B1–B6 until the
owner puts billing in scope; then the board gives them T numbers.

| Row | What the owner can try | Builds | Track | Depends on |
|---|---|---|---|---|
| **B0** Decide | Nothing to try: decisions only | The owner's answers to section 5; this plan approved | — | — |
| **B1** Money, periods and the catalog | `make billing-catalog` prints the placeholder catalog and the periods of the demo salon for the next 3 months | `money.py`, `periods.py`, `catalog.py`, the catalog file and its hash test; **ADR-038** (billing module, money and immutability rules, catalog as a file) | fast | B0 |
| **B2** Account and subscription | `make demo` gives the demo salon a trial subscription; "חיוב" shows the plan, the period and the billing details form | Migration (`billing_accounts`, `billing_subscriptions`, `_items`), state machine, audit, tenant-isolation cases, the read-only screen | full (`schema`, `security`, `ui`) | B1 |
| **B3** Usage ledger | `make whatsapp-sim`, book once, and "חיוב" shows parts, turns and bookings this period | `usage_events`, `record_usage` in the three places of §3.4, the import contract, a retried job counts once | full (`schema`) | B2 |
| **B4** Rating and the preview | "חיוב" shows the statement as it stands now: base, usage against the allowance, overage, VAT, total | `rating.py` with fixed and property tests; `billing_adjustments`; preview route | full (money) | B3 |
| **B5** Period close | `make billing-close` ages the demo salon's period locally; a closed statement appears, and running it again changes nothing | The worker's tick, `private.billing_due_businesses`, `billing.close_period`, `billing_statements` and `_lines`; **ADR-040** (cross-tenant trigger) | full (`schema`, `security`) | B4 |
| **B6** Charges on the fake, limits in shadow | The fake "card" pays the closed statement; a scripted timeout shows "checking with the provider" and is resolved by lookup, never charged twice; a declined card moves the salon to `past_due` and audits what would have been limited | `PaymentPort`, `FakePayments`, `payment_methods`, `charges`, `billing.charge` and `billing.resolve_charge`, the dunning list, entitlements in `shadow` | full (`security`, money) | B5 |

After B6 the engine is complete and provider-free. **Not in this plan**, each needs the owner's yes and most need
money or an account: the Cardcom adapter against its test terminal and the card-setup page (needs T401's public
address, and a Cardcom account); the payment webhook door; refunds with a credit document; an operator path; turning
enforcement `on`; self-serve plan changes; a second rail for customers outside Israel.

## 5. Decisions the owner makes in B0

Each has a recommendation, so a "yes to all" is a complete answer.

| # | Decision | Recommendation |
|---|---|---|
| O1 | Move billing's foundation into scope, and where | Yes, as a track beside Phase 4, after T401; B1–B4 can start before it because they need no public address |
| O2 | Prices stored before VAT, VAT once per statement | Yes (Israeli B2B norm; one rounding point) |
| O3 | Bill in units the salon understands (conversations, messages, bookings), not our token cost | Yes; the placeholder metrics in §3.4 are the shape, not the final list |
| O4 | Catalog as a checked-in file until prices change often | Yes (§3.2) |
| O5 | Enforcement ships `off`, then `shadow`; `on` is a separate decision | Yes |
| O6 | Pilot salons are billed by hand from the provider's dashboard, not by this engine | Yes (assessment §7); B6's fake proves the flow before any real card |

## 6. Risks

- **Building too early.** Mitigated by stopping at the fake: nothing here is paid, and every row is something the
  owner sees on the demo salon.
- **Double charges.** Mitigated by the row-first rule, a per-statement advisory lock (Cardcom does not protect two
  simultaneous requests) and `find_charge` on every unknown result, tested with the fake's "charged, then timed out".
- **A late or retried usage event changes a closed statement.** Mitigated by counting on `recorded_at` into the
  open period and a unique source id.
- **Rounding drift.** Mitigated by integer agorot, block pricing and one VAT computation, with property tests.
- **A pricing change later forces a rewrite.** Mitigated by keeping prices, metrics, allowances and dunning days as
  data, and the rating engine a pure function of them.

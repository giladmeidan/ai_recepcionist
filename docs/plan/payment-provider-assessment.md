# Payment provider assessment: Cardcom, Grow, Paddle, Stripe

Research only, 2026-12-16. No code was changed. Provider claims below were checked against each provider's own API
reference, help centre or pricing page (links inline). Anything not confirmed there is marked **unverified**. The
codebase findings were checked against `main` at `448dcbc5`.

## The answer in short

- **Start with Cardcom, used as a gateway**: a hosted page saves the card as a token, our server charges that token for
  the amount our app computed, and the same call issues the Israeli tax invoice/receipt with its allocation number.
  Do not use Cardcom's own recurring module.
- **Grow is the runner-up.** It has the lowest published prices, but its API is weaker for this job: access needs
  Grow's permission, there is no currency field, an Israeli mobile number is required on token charges, refunds issue no
  credit document, there are at most 2 refunds per transaction, and payouts are slow.
- **Paddle does not fit Israeli customers.** It is not registered for Israeli VAT, so an Israeli salon gets no
  חשבונית מס and cannot deduct the VAT. Consider it later for customers outside Israel.
- **Stripe cannot be used by an Israeli company today.** Israel is not on stripe.com/global. The only route is a US
  entity (Atlas), at about 6% plus $0.30 per Israeli card charge, with no Israeli invoices. It remains the benchmark
  and a possible later option.
- **The proposed split is right, and with an Israeli provider it is not optional**: neither Cardcom nor Grow can meter
  usage, prorate or apply allowances, so our app must own the commercial logic in any case. A narrow `PaymentPort` with
  a fake is the repository's normal pattern, not extra abstraction.
- **The codebase has no billing at all**, and the product plan lists billing as a non-goal. The foundations are good:
  RLS, the job queue, the webhook door, `llm_calls`, `channel_messages` and the spend caps. Three things are missing:
  a scheduler that runs across tenants, an immutable usage ledger, and the business's legal and tax details.

## 1. Comparison

| | **Cardcom** | **Grow (Meshulam)** | **Paddle Billing** | **Stripe Billing** |
|---|---|---|---|---|
| Can an Israeli company use it? | Yes. It holds its own acquiring licence, or works as a gateway over our acquirer | Yes. A licensed payment company; no acquirer agreement of our own | Probably (Israel is not on the unsupported list); **unverified** | **No.** Only through a US entity (Atlas) |
| Role | Gateway / acquirer | Payment facilitator | Merchant of Record (Paddle is the seller) | Processor |
| Token, then charge any amount by API | Native (`Transactions/Transaction` with `Token`) | Native (`createTransactionWithToken`), needs Grow's permission | Native, as one-time charges on a subscription, with limits | Native (off-session PaymentIntents) |
| Its own recurring | Monthly or yearly module; create and update only through the older Name-to-Value API | Monthly only (`createPaymentProcess`, `updateDirectDebit`) | Full subscriptions | Full subscriptions |
| Upgrades with proration | Not native | Not native | Native (`proration_billing_mode`) | Native (`proration_behavior`) |
| Usage / overage | None, we build it | None, we build it | Beta; overage not billed; Paddle advises a custom line item | Native (Meters) |
| Idempotency | `ExternalUniqTranId` plus a lookup by that id | `transactionUniqueIdentifier` (required) plus a lookup | **No API idempotency key** | `Idempotency-Key` header |
| Webhook signing | **Not signed**; confirm by API. Token charges answer synchronously | **Not signed**; IP list, then confirm | HMAC `Paddle-Signature`, about 60 retries over 2 days | HMAC `Stripe-Signature`, retries for 3 days |
| Dunning | Its module only; on tokens, ours | Its module only; on tokens, ours | Native (Retain, 30 days) | Native (Smart Retries) |
| Refunds | Full or partial; credit document through `CancelDoc` or a refund transaction | Full or partial, at most 2 per transaction, **no credit document** | Credit note automatic; refunds over $400 need Paddle's approval | Native, with credit notes |
| Customer portal | No; a card-update link sent from the admin panel | No; a card-update link after a failure | Native | Native |
| Israeli tax invoice with allocation number | **Native.** `Document` on the charge; `TaxAuthorityAllocationNumber` in the response | Native documents; allocation number claimed in marketing, **not in any API field** | **No.** Not registered for Israeli VAT | **No.** Stripe Tax does not cover Israel |
| Currencies | ILS and USD by default; others on request | ILS only (no currency field; **unverified**) | ILS for charges; payout in USD, EUR or GBP | ILS for charges; a US account settles in USD |
| Bit / Apple Pay / Google Pay | Yes, but one-off only; never tokens | Yes, but one-off only; never tokens | Apple Pay and Google Pay; no Bit | No Bit |
| Price | **On quote**; nothing published | 59 ₪ a month (annual plan) + 0.75%; 100 transactions and 100 documents included, then 0.5 ₪ each; API and token fee **unpublished** | 5% + 50¢, an FX margin, $20 per chargeback | About 6.1% + $0.30 on an Israeli card through a US account (2.9% + 1.5% + 1% + 0.7% Billing) |
| Developer experience | OpenAPI v11 spec; the older Name-to-Value API still needed for recurring; test terminal 1000 runs on the production host | Form-encoded POSTs, Hebrew errors, inconsistent docs, a Postman collection, a sandbox | Good; official Python SDK; sandbox | Best in class |

Sources: Cardcom [swagger v11](https://secure.cardcom.solutions/swagger/v11/swagger.json),
[recurring (NV)](https://cardcomapinametovalue.zendesk.com/hc/he/articles/27008148287634),
[webhooks](https://cardcomapi.zendesk.com/hc/he/articles/28448202810514),
[allocation numbers](https://support.cardcom.solutions/hc/he/articles/19522038057362);
Grow [API reference](https://developers.grow.business/reference/), [fees](https://grow.business/fees),
[terms](https://grow.business/terms);
Paddle [usage-based billing](https://developer.paddle.com/build/usage-based-billing),
[one-time charges](https://developer.paddle.com/build/subscriptions/bill-add-one-time-charge),
[tax countries](https://www.paddle.com/help/sell/tax/which-countries-does-paddle-charge-sales-tax-or-vat-for),
[pricing](https://www.paddle.com/pricing);
Stripe [global](https://stripe.com/global), [Atlas](https://stripe.com/atlas),
[Tax countries](https://docs.stripe.com/tax/supported-countries), [pricing](https://stripe.com/us/payments/pricing).

## 2. Verified capabilities and the limitations that matter

### Cardcom

- **Token charge**:
  - The token is created on a hosted page or iframe (`LowProfile/Create`, `Operation=ChargeAndCreateToken` or
    `CreateTokenOnly`). Card data never reaches our server.
  - We then call `Transactions/Transaction` with `Token` and `Amount`.
  - It needs the paid token module and a terminal that does not ask for CVV.
- **Tax document in the same call**:
  - A `Document` object on the charge issues `TaxInvoiceAndReceipt` (or `TaxInvoice`, `Receipt`, the refund types) when
    the charge succeeds.
  - The allocation number is fetched from the Tax Authority and returned as `TaxAuthorityAllocationNumber`.
  - The threshold is ₪5,000 before VAT since 1.6.2026, so almost every monthly B2B invoice of ours falls below it.
  - The owner must register with "חשבוניות ישראל" and **renew a code in Cardcom's admin panel every 3 months**. If
    that lapses, invoices go out without the number.
- **Idempotency**:
  - `ExternalUniqTranId` makes a repeat return error 608, or the original answer.
  - `GetTransactionByExternalUniqTran` looks a charge up by that id, which is how we resolve an unknown result.
  - Cardcom warns that two simultaneous requests are not protected, so we need our own lock per charge.
- **Refunds**: `RefundByTransactionId` refunds in full or in part **but issues no document**. Use `Documents/CancelDoc`, or
  a refund transaction that carries a refund document.
- **Security limitations**:
  - Webhooks are **unsigned**. Confirm each one by calling the API.
  - The token charge requires **no API password**, only `TerminalNumber` and `ApiName`. Ask whether it can be limited
    to our IP addresses.
- **Not native**: proration, usage billing, retries on tokens, a customer portal. The JSON API can only *read*
  recurring orders.

### Grow

- **Token charge**:
  - `createTransactionWithToken` charges any `sum` and requires a unique `transactionUniqueIdentifier`; a reused id is
    rejected even after a failure.
  - The customer must tick a checkbox to approve saving the card.
- **Recurring**: monthly only. There is no yearly interval, and no endpoint lists or reads a subscription.
- **Webhooks**: `notifyUrl` sends a form POST, not signed; we must answer with `approveTransaction`. Not sent for token
  charges.
- **Refunds**: at most 2 per transaction; a same-day refund can only be a full cancellation; the money must be in the
  Grow balance; and "No invoice is generated for a refund".
- **Access**: the API needs Grow's permission, and tokens and premium recurring each need separate permission. Grow
  reviews the integration before issuing production credentials.
- **Payouts**: money is available from the 1st of the next month, and moves to the bank automatically on the 9th only
  above 50,000 ₪.
- **International**: there is no currency parameter, and an Israeli mobile number is required on token charges. Both
  are blockers for expansion.

### Paddle

- **Billing features fit our model**:
  - Item changes with proration: `PATCH /subscriptions/{id}`, which must send the full item list.
  - One-off and overage charges: `POST /subscriptions/{id}/charge` with `effective_from: next_billing_period`, so the
    plan and the overage go out as one renewal charge.
  - A portal, dunning and signed webhooks.
- **Limits**:
  - No API idempotency keys.
  - At most 20 charges per subscription an hour; none within 30 minutes of renewal or while `past_due`.
  - Refunds over $400 need Paddle's approval.
- **The blocker**: Israel is not in Paddle's list of countries where it is VAT-registered. An Israeli salon would get a
  foreign invoice with no Israeli VAT, so it cannot deduct input VAT. Paddle prohibits "Message App marketing" and
  "Phone services", so our product description must be clearly SaaS.

### Stripe

- **Eligibility**:
  - Israel is not on [stripe.com/global](https://stripe.com/global). Stripe has hired for an Israel country manager
    (press, October 2026), with no launch date.
  - Atlas: $500, then $100 a year plus Delaware fees. The US entity becomes the seller, which raises transfer-pricing,
    permanent-establishment and VAT questions for an accountant.
- **Technically it covers everything**:
  - Meters with a dedupe `identifier`, invoice items, proration, Smart Retries, a portal.
  - `Idempotency-Key`, signed webhooks.
- **What it does not give us**: Israeli tax invoices, Bit or a Hebrew Checkout locale.

## 3. What the codebase has today

**There is no billing code.** No table, module, port, route, setting or migration mentions subscriptions, plans,
invoices, payments or a payment provider. The only "payment" in the code is the salon's own `policies.payment_methods`,
which is Brain data. The product plan calls billing a non-goal: "No billing or monetization work"
(`docs/product/product_plan.md:29`), and lists "billing, metering or resellers" among the non-goals (`:38`). Billing is
not in Phase 4 or 5 of `docs/plan/mvp_dev_plan.md`. `tasks/BEFORE_PILOT.md:248` parks "a per-business monthly AI budget
(with pricing plans)".

| Area | What exists | Where | What it means for billing |
|---|---|---|---|
| Billing account | `businesses` (id, name, time zone, category) and `business_members` (owner, administrator, operator, viewer). No legal name, company or dealer number (ח.פ./ע.מ.), address or billing email | `supabase/migrations/20261128190330_businesses.sql` | The business is the natural billing account. An Israeli tax invoice needs the buyer's legal name and number, so these must be added |
| Tenant isolation | Forced RLS on every tenant table, an auth context per transaction, the app role and the job role (`aibos_job`), no service-role key on requests, a schema check in CI | ADR-003, ADR-017, ADR-020; `tests/tenant-isolation` | Billing tables fit the same pattern. A monthly close runs over **all** businesses, and nothing does that today except the queue fetch |
| Jobs | Procrastinate behind `JobQueuePort`: `enqueue`, `enqueue_once(queueing_lock, delay_seconds ≤ 86400)`, constant-wait retries; each job bound to one `business_id` and run as the job principal | `apps/api/src/aibos_api/core/jobs/port.py:177-216`, `business.py` | Good for a charge job per business that is idempotent and retried. **There is no periodic or cron trigger** (procrastinate's periodic tasks are unused), and no job runs across tenants |
| Webhooks | One public webhook (WhatsApp): a signature check, a size cap, a `SECURITY DEFINER` lookup from provider account to business, one job-principal transaction per business, the provider id stored once, statuses only move forward | `modules/channels/router.py`, `door.py`, ADR-032; invariant 16 | A payment webhook can copy this pattern. It is code specific to the channel, not a shared framework. Cardcom and Grow do not sign their webhooks, so "verify" means "confirm by API" |
| Usage facts | `llm_calls`: one row per model call (business, purpose, tokens, `cost_usd numeric`). `channel_messages`: inbound and outbound rows with delivery status. Meta's `pricing` object (billable, category) is **not stored yet** (T322) | `20261201165423_llm_calls.sql`, `20261211120000_whatsapp_channel.sql`, `docs/plan/whatsapp-protection-plan.md:43` | Raw facts for AI cost and message counts exist. They are operational logs: no billing period, no price, not immutable, no link to an invoice. Voice minutes arrive in Phase 5 |
| Spend caps | Rolling 24-hour USD caps per business from settings (WhatsApp, setup, simulation); `llm.spent_since` | `core/settings.py:119-130`, `modules/llm/spend.py` | A working pattern for spending limits. But these are our cost in USD, over a rolling day, set platform-wide. Billing needs limits per business and per period, in what the customer pays |
| Audit | `audit_events`, append-only, written in the same transaction | invariant 13 | Plan changes, charges and refunds fit here |
| Idempotency habit | Booking key (invariant 8), `enqueue_once` locks, unique provider ids, "never resend after an unknown result" (ADR-031) | ADR-030, ADR-031 | The same rules carry over to a charge |
| Ports | Every provider sits behind a port with a fake | `docs/architecture/overview.md` §4 | A `PaymentPort` is the house style |
| Money | `services.price_amount` in shekels (Brain data), `cost_usd numeric` | brain migration, `llm_calls` | No money type, currency column or rounding rule exists for billing |
| Accounting and invoices | None | none | Entirely new |
| Hosting | Local only until T401. No public address except the demo tunnel | `mvp_dev_plan.md` Phase 4 | A hosted payment page's return and the webhooks need the cloud deployment |
| Platform admin | None ("until then SQL on `audit_events`") | `tasks/BEFORE_PILOT.md:250` | Refunds, credits and manual overrides need an operator path |

**Can the architecture carry the billing model without major changes?** Yes for the shape: a new `billing` module
with its own tables, the existing job queue, a webhook built like the WhatsApp one, and a port with a fake. Two things
are real platform changes and each needs an ADR:

1. **A trigger that runs across tenants.** It enqueues a per-business "close period" job every day. Today every job
   needs one business and there is no scheduler. The trigger should read only "which businesses are due" through a
   narrow `SECURITY DEFINER` function, like the webhook lookup, and do all real work as the job principal of one
   business.
2. **An immutable usage ledger.** It must be written in the same transaction as the event that causes it (a delivered
   billable message, a turn), not computed later from operational logs that can change.

## 4. Gaps between today and the billing model

| Need | Gap |
|---|---|
| Scope | Billing is a product-plan non-goal. The owner must move it into scope (hard rule 2) and choose a phase |
| Catalog and dynamic pricing | No plans, modules, versioned prices, discounts or promotions |
| Subscription and entitlements | No subscription state (period, cycle monthly or yearly, modules, scheduled change), and no entitlement check in the receptionist, channels or setup |
| Included allowances and overage | No billable unit is defined. `llm_calls.cost_usd` is our cost, not a customer unit. WhatsApp billable counts wait for T322. Voice does not exist |
| Usage ledger | Nothing immutable, period-stamped or deduplicated by source id |
| Billing periods and statements | Nothing. A closed statement must be immutable, like a snapshot (ADR-005 spirit) |
| Charges | No charge record with an idempotency key, the states `pending`, `succeeded`, `failed` and `unknown`, or resolution of an unknown result by lookup |
| Payment method | No token reference, card expiry or "update card" flow |
| Tax documents | No buyer tax details, VAT rate (18%) or document reference and allocation number on our side |
| Dunning and limits | No retry schedule of our own, grace period, entitlement suspension, or per-business spending cap in billing terms |
| Scheduler | No periodic trigger; no job that runs across tenants (see above) |
| Operator path | No admin to refund, credit or override |
| Money correctness | No integer-agorot convention, currency column or rounding rule |
| Hosting | No public HTTPS address before T401 |

## 5. Recommended provider for Israel: Cardcom

Our app computes every amount, so the deciding questions are four. Can we charge a token for an exact amount,
safely? Does that charge produce a valid Israeli tax document? Can we find out what happened to a charge whose answer
we lost? Can we refund with a credit document? Cardcom answers all four natively, through one documented JSON API, and
returns the allocation number in the response. It also keeps doors open: ILS and USD now, other currencies and foreign
cards on request, and either Cardcom's own acquiring or a gateway over a bank acquirer.

Grow would also work, at lower published cost, if Cardcom's quote is far higher. Before choosing it we would need
written answers on four things: an allocation number in the API, a credit document on refunds, signed webhooks, and
the API and token fees. Its payout schedule and Israel-only design are real costs for a subscription business.

Paddle and Stripe are not choices for Israeli customers today. Both are candidates for a **second rail** for customers
outside Israel later, once Stripe is available in Israel or a foreign entity exists for other reasons.

Not native to Cardcom, so we build it: the scheduler, proration, usage and overage, our own retries and dunning, and
the customer's billing screen. This is the same list we would build with Grow.

## 6. Recommended architecture

The proposed separation is right. Our app is the source of truth for the commercial side: the catalog, prices,
entitlements, allowances, usage, periods, statements and limits. The provider holds the card token, executes the
charge, reports its status and issues the financial document. Concretely:

- **A new `billing` module** (overview §3; its tables are private; it may import identity, audit and llm). Tables, all
  carrying `business_id` and RLS:
  - Catalog: `billing_plans` and `billing_prices`, versioned and never edited in place.
  - `billing_subscriptions`: current modules, cycle, period, and any scheduled change.
  - `usage_events`: append-only, with a unique source id. Written by `channels`, the receptionist turn and later voice,
    through a billing service function.
  - `billing_statements`: one per period, immutable once closed. Lines for the base price, proration, overage and
    discount, all in integer agorot with VAT computed once.
  - `charges`: idempotency key = statement id + attempt; status; provider transaction id; document number; allocation
    number.
  - `payment_methods`: a token reference only, plus last 4 digits and expiry.
  - `refunds` and `provider_events`: each provider event stored once.
- **`PaymentPort` with a fake**, kept narrow:
  - `start_card_setup` (a hosted page that returns a token)
  - `charge(token, amount, currency, idempotency_key, document)`
  - `find_charge(idempotency_key)`
  - `refund(charge, amount, document)`
  - `parse_notification(raw)`, which a later `find_charge` confirms.

  The document (buyer details, lines, VAT) goes **inside** the charge call, because Cardcom and Grow issue it
  atomically with the payment.
- **Charging follows the booking rules already in the code** (invariant 8, ADR-031):
  - Write the charge row with its key first, then call the provider.
  - When the result is unknown, never charge again; resolve it with `find_charge`.
  - Tell the owner it is paid only after the provider confirmed it.
- **A daily trigger across tenants** enqueues `billing.close_period` per due business with `enqueue_once`, keyed by the
  business and the period. Retries use the existing job retries; dunning is our schedule, for example days 1, 3, 7 and
  14, then entitlements are limited.
- **Spending limits**: grow the existing cap pattern into a per-business limit in customer terms, checked where the
  caps are checked today.

**What the abstraction buys, honestly.** Changing Israeli gateways (Cardcom to Grow) is an adapter swap: both are
"token + amount + document". Changing to a Merchant of Record (Paddle) is **not** an adapter swap. With an MoR,
Paddle is the seller, it issues the invoice, and it owns the subscription. Our statement would become a "one-time
charge on a Paddle subscription". Keep the port for gateways, and do not design it around an MoR until that move is
decided.

## 7. Risks, unknowns and questions for the providers

**Risks**

- **Financial correctness**: double charges on retries, especially since Cardcom does not protect two simultaneous
  requests. Mitigation: a charge row and lock first, `find_charge` on unknown, never charge again blindly.
- **Unsigned webhooks** (Cardcom and Grow). Treat a notification as a hint only, and confirm every one by API.
- **A token charge needs no password at Cardcom.** A leaked API name could charge saved cards. Restrict it to our IP
  addresses if Cardcom allows that, and keep the secret behind settings.
- **The allocation number lapses** if nobody renews the code every 3 months. Needs a calendar reminder or an alert.
- **Pricing units**: charging for "AI usage" in our cost (USD tokens) exposes customers to our model choices. Define
  units the customer understands (conversations, bookings, messages).
- **Scope**: billing is not in the plan. Building it before the pilot salons pay anything is premature: for 2–3 pilot
  salons, invoicing by hand from the provider's dashboard is enough.

**Questions for Cardcom**

1. Full prices: monthly fee, acquiring rate (Cardcom as acquirer or gateway only), token module, documents module,
   setup fee.
2. Can token charges require the API password or be limited to our IP addresses?
3. Is a signed webhook planned? What IP addresses do notifications come from?
4. Is there an API call that creates the "update your card" link?
5. Do tokens survive a reissued card (the מחליפים service)? What is a token's lifetime?
6. How long is an `ExternalUniqTranId` kept, and can it be reused after a failed attempt?
7. Can the 3-month allocation code be alerted on or automated?
8. Is there a test environment other than terminal 1000 on the production host?
9. Foreign cards and foreign currency: what is needed to enable them later?
10. What documents does an Israeli company need for onboarding, and how long does approval take?

**Questions for Grow** (if Cardcom's quote is far higher)

1. Are the API, token and premium-recurring permissions included in the Grow plan?
2. Does a token charge issue the document automatically, and is the allocation number returned?
3. How do we issue a credit document for an API refund?
4. Can webhooks be signed (what is `webhookKey`)?
5. Can the 2-refund cap and the payout schedule be changed?
6. Are non-ILS currencies or non-Israeli phone numbers supported?

**Questions for Paddle and Stripe** (international, later): Paddle, Israeli VAT registration plans and the FX margin on
ILS; Stripe, an Israel launch date.

**Questions for an accountant**: VAT and invoicing for a SaaS sold to Israeli businesses; the treatment of selling
through a foreign MoR; the cost and implications of a US entity.

**Unverified**

- Cardcom: all prices, rate limits, the PCI attestation level for its hosted page, token lifetime.
- Grow: allocation number in the API, invoices on token charges, a yearly interval, currencies, the API fee.
- Paddle: acceptance of an Israeli seller with Israeli buyers, the current ILS FX margin.
- Stripe: settling ILS on a US account, Israeli domestic-only cards on a US account.

## 8. Suggested phases (no implementation yet)

0. **Decide, no code.**
   - The owner moves billing into scope and chooses its phase.
   - Define the pricing model: modules, units, allowances.
   - Accountant review.
   - Cardcom and Grow quotes and written answers to the questions above.
   - An ADR for the provider and the module.
1. **The commercial model, without money.**
   - Catalog, subscriptions and entitlements.
   - The usage ledger, fed by WhatsApp (after T322) and turns.
   - A statement preview the owner can see, and per-business limits.
   - `PaymentPort` with only its fake.
   - Runs fully local with `make verify`.
2. **Cardcom adapter against the test terminal.**
   - Hosted card setup, a token charge with a document, idempotency and resolving an unknown result.
   - Refund with a credit document; notification then confirmation.
   - Needs the public address from T401.
3. **Billing run.**
   - The daily trigger across tenants (ADR), period close, the charge job.
   - Our dunning schedule, the card-update flow, limiting entitlements when unpaid.
   - The owner's billing screen, and a minimal operator path for refunds and credits.
4. **Real money with the pilot salons.** Before then, bill them by hand from Cardcom's dashboard if they pay at all.
5. **International.** A second rail (Stripe if it launches in Israel, or Paddle as MoR for non-Israeli buyers), decided
   by its own ADR.

## 9. Checked again, 2026-12-31 (T460)

The recommendation stands: ask **Cardcom** first. Nothing has been bought or opened.

| | What was found | Source |
|---|---|---|
| Cardcom | Still no monthly price published; a comparison site says about 1.2% a transaction, documents a paid module. A quote is needed | [barbareshet](https://barbareshet.co.il/israeli-payment-gateways-comparison/), [Arbiter](https://arbiter.co.il/credit-card-clearing-comparison) (both third party) |
| Grow | 69 ₪ a month, or 59 ₪ paid yearly, with 0.75%; 100 transactions and 100 documents included; 6.90 ₪ a refund. The API and token fee is still not published | [Grow's fees](https://grow.business/fees) |
| PayPlus (new here) | Its API index lists saved-card tokens, documents, refunds, test cards and a page on validating its notifications. **Not checked:** charging a token for any amount, or a document in the same call. A comparison site says 195 ₪ to join, 59 ₪ a month and about 1.2% | [API index](https://docs.payplus.co.il), [barbareshet](https://barbareshet.co.il/israeli-payment-gateways-comparison/) (third party) |
| Stripe | Still not open to businesses in Israel (checked by the source on 2026-12-16) | [founderpayouts](https://founderpayouts.com/country/israel/) (third party) |

Before a contract, the questions of section 7 go to Cardcom, and the two unchecked points go to PayPlus.

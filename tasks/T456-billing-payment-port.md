# T456 — `PaymentPort` and its fake (billing row B6, first half)

| | |
|---|---|
| Phase | Billing track (owner's go 2026-12-16, `docs/plan/billing-foundation-plan.md`) |
| Track | `fast` (a port and an in-memory fake; no table, no route, no provider) |
| Tags | — |
| Depends on | B1 (commit 26b4c67, ADR-038) |
| Branch | `task/T456-billing-payment-port` (local worktree; the orchestrator merges it, do not push) |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
The provider boundary the charge job (B6, later) will use, shaped for a gateway that issues the Israeli tax
document in the same call (assessment §5–§6), with a fake that can play every outcome that matters for money.

### In scope
- `billing/payment_port.py`: a `Protocol` `PaymentPort` with async `start_card_setup(business_id, return_url)`,
  `complete_card_setup(provider_reference)`, `charge(token, amount: Money, idempotency_key, document)`,
  `find_charge(idempotency_key)`, `refund(charge_reference, amount: Money, document)`, and `capabilities`
  (provider name, `issues_tax_document`, `signed_notifications`, currencies). Typed request and result models:
  `TaxDocumentRequest` (buyer legal name, tax id, email, lines with `Money`, VAT basis points, document kind),
  `ChargeResult` (`succeeded` with provider reference, document number, allocation number or None; `failed` with a
  stable reason code; `unknown`), `RefundResult`, `CardSetup`, `PaymentMethodInfo` (token, last four, expiry month
  and year). The token type wraps the value so its `repr` never shows it.
- `billing/fake_payments.py`: `FakePayments`, in memory, scriptable per call: approve; decline (reason);
  **charged then timed out** (the provider kept the charge, the caller sees `unknown`, `find_charge` finds it);
  timed out before charging (`unknown`, `find_charge` finds nothing); a repeated idempotency key returns the
  first result and never charges twice; refunds bounded by the charged amount. It records every call for tests.
- Add the port to `docs/architecture/overview.md` §4 (one row) and a line in the billing row of §3.

### Out of scope
Any real provider, HTTP, webhooks, tables, jobs, sealing tokens (B6 stores them with `core/credentials.py`).

### Acceptance criteria
1. `FakePayments` satisfies `PaymentPort` (mypy strict, a typed assignment in the test).
2. Each scripted outcome above behaves as stated, including "charged then timed out" resolved by `find_charge`
   and a repeated key never producing a second charge.
3. A refund above the remaining charged amount, a charge of zero or negative `Money`, and a currency the fake's
   capabilities do not list are refused.
4. No token value appears in `repr` or `str` of any model.

### Files likely touched
`apps/api/src/aibos_api/modules/billing/payment_port.py`, `.../billing/fake_payments.py`,
`apps/api/tests/test_billing_payments.py`, `docs/architecture/overview.md` (§4 row, billing row of §3).

### Risks, invariants and what to read first
ADR-031 (never resend after an unknown result), ADR-038, `docs/plan/payment-provider-assessment.md` §5–§7,
`integrations/calendar_port.py` and `fake_calendar.py` as the house pattern. Run `uv run pytest` on the new test,
`make lint`, `make typecheck`, `make imports` (`make setup` first if needed).

### Owner approval
Not needed (fast track). Given with the plan, 2026-12-16.

---

## Build log — written by `builder`

---

## Review — one round

---

## Outcome — written by the orchestrator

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

**Built.** `billing/payment_port.py`: `PaymentPort` (Protocol), `CardToken` (hides its value, `reveal()` reads it),
`TaxDocumentRequest`/`DocumentLine` (VAT once on the net, so `gross` is the amount), `ChargeResult`/`RefundResult`
(status-checked fields), `PaymentCode`, `PaymentError` (code only), `PaymentCapabilities`, `CardSetup`,
`PaymentMethodInfo`. `billing/fake_payments.py`: `FakePayments` with `approve`, `decline(reason)`,
`timeout_after_charge`, `timeout_before_charge` (a FIFO script, one entry per NEW charge) and `decline_next_refund`;
it records `calls`, `charges`, `refunds` and has a `before_call` hook like `FakeCalendar`. 30 tests, one file.
Overview §4 gets one row and the billing row of §3 one clause.

**Decisions beyond the brief (small, say if unwanted).**
- A charge or refund is refused (`PaymentError`) when its document is not for exactly that `Money` (`gross`) or has the
  wrong kind (charge: tax invoice receipt, refund: credit note), so the gateway can never issue a document that
  disagrees with the money. B6 builds the document from the statement; VAT once on the net gives that equality.
- A key reused for a different token, amount or document raises `IDEMPOTENCY_CONFLICT`; a decline also spends its key
  (the repeat returns the decline); `find_charge` returns it. Assessment question 6 (reuse after a failure) is open at
  Cardcom, so B6 should use a new key per attempt (statement id + attempt), as planned.
- `find_charge` is `None` only when the provider holds nothing for the key.
- Buyer name, tax id and email are `repr=False` on `TaxDocumentRequest` (PII out of logs, beyond the token rule).
- Default fake currencies: ILS and USD ("ILS and USD now", assessment §5). `Money` already refuses other codes.
- `refund` has no idempotency key, as the brief's signature says. A refund timeout is therefore not scripted; B6 must
  decide how a lost refund answer is resolved (a key and a `find_refund`, or a manual path) before a real adapter.

**Setup note.** The worktree started on `main`, which has no billing code or brief; I created the branch from the
orchestrator's `claude/beautiful-archimedes-r9cpcu` (8dfdb0f, B1 + briefs). `make setup` fails in this container only
at `gitleaks` (absent), so I ran `uv sync --locked --all-packages` and `pnpm install --frozen-lockfile` by hand; the
pre-commit hook is not installed, so commits here were not hook-checked (lint and typecheck were run by hand).

**Commands.** `pytest apps/api/tests/test_billing_payments.py`: 30 passed. With `test_import_boundaries.py`: 140
passed. `make lint`: clean. `make typecheck`: `Success: no issues found in 336 source files` (+ tsc). `make imports`:
`Contracts: 25 kept, 0 broken`. The test for "no token in repr" caught the fake's own record holding the raw token
(fixed: it stores the `CardToken`).

**Not done.** No real adapter, webhooks, `parse_notification` (the assessment lists it; the brief and plan §3.7 do not),
tables, jobs or token sealing. `make test` and `make verify` not run (CI does).

---

## Review — one round

---

## Outcome — written by the orchestrator

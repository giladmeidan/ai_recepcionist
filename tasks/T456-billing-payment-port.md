---
id: T456
title: `PaymentPort` and a fake that plays approve, decline and "charged then timed out"
group: billing
track: fast
tags:
depends: B1 (commit 26b4c67, ADR-038)
touches:
status: done
lane:
branch: task/T456-billing-payment-port
pr: 156
done: 2026-12-16
waits:
spend:
---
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

**Fix pass (review).** `find_charge` may answer `UNKNOWN` (lookup failed) and `None` only allows a later lookup under the SAME key; the fake scripts `fail_lookup` and `timeout_late_landing`. `IdempotencyConflict` is its own exception (a charge may exist), decided on token and amount only. Refusals moved to `check_payment_request` in the port. `refund` docstring says it is not retry-safe. VAT-once test now able to fail.

**Not done.** No real adapter, webhooks, `parse_notification` (the assessment lists it; the brief and plan §3.7 do not),
tables, jobs or token sealing. `make test` and `make verify` not run (CI does).

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `payment_port.py:15-19`, `:350-352`; `fake_payments.py:182-185` | `find_charge` is how B6 resolves an unknown result, but its contract has no answer for a lookup that itself fails or times out. `PaymentCode` has no `UNAVAILABLE`/`TIMEOUT`, and nothing says whether `find_charge` may return `ChargeResult.unknown()`. An adapter's only documented "no" is `None`, and the docstring defines `None` as "nothing was taken". B6 reads that and starts a new attempt key, so the customer is charged twice. `None` is also stated as final, but a request that timed out can still land later: Cardcom does not protect two simultaneous requests (assessment §7). The fake cannot script either case, so B6's `resolve_charge` cannot be tested on them. | `fake.timeout_after_charge()`, `charge(...)` gives `UNKNOWN`. There is no way to make `find_charge("k")` fail or say "cannot tell", and the port gives a real adapter none. Fix: give `find_charge` a documented "could not tell" outcome (a `PaymentError` code, or `UNKNOWN` allowed here). Document that `None` allows a retry under the same key only, after a settle delay, and never a new attempt key. Let the fake script a failed lookup and a late-landing charge (`None`, then found), each with a test. | fixed in a19caff |
| 2 | major | `payment_port.py:21-24`, `:345-346`; `fake_payments.py:155-159` | `IDEMPOTENCY_CONFLICT` is raised as a `PaymentError`, which the port defines as "nothing was sent to the provider". Yet a charge exists under the key. B6, following the docstring, marks the attempt failed and charges again under `attempt+1`. The fingerprint also contains the whole document, buyer email included, so editing the billing account (`billing_accounts`, B2) before a repeat with the same key is enough to hit this case. | Run `timeout_after_charge()` then `charge(t, 11800, "stmt:1", D)`, which gives `UNKNOWN`. Then `charge(t, 11800, "stmt:1", D with a new email)` raises `idempotency_conflict`, while `fake.charges["stmt:1"]` is `succeeded` (run by hand). Fix: document on the code and on `charge` that a conflict means a charge may exist under this key, so resolve it with `find_charge` and never mark it failed. Add a test that `find_charge` still returns the first result after a conflict. Consider fingerprinting on token and amount only. | fixed in a19caff |
| 3 | minor | `payment_port.py:354-361`; `fake_payments.py:187-214` | `refund` takes no idempotency key and has no `find_refund`, yet `RefundResult.unknown()` exists. A lost refund answer cannot be resolved, and a retry refunds twice. Partial credit notes also cannot always reach the remainder exactly: after one refund the rest may be no document's `gross` (VAT is computed once on each note). **This can wait.** B6 only charges, and plan §4 lists "refunds with a credit document" outside the foundation. While the fake is the only implementer, adding a key and `find_refund` later is cheap. Now: one docstring line saying a refund is not safe to retry and needs a key and `find_refund` before its first caller. | Charge a net of 10 000 (gross 11 800), then refund a net of 25 (gross 30). The 11 770 left is no credit note's gross at 18%: net 9 975 gives 11 771 and net 9 974 gives 11 769. A remainder like this follows 200 of the 9 999 possible first refunds. | fixed in a19caff |
| 4 | minor | `fake_payments.py:218-226` | The port's own refusals (`INVALID_AMOUNT`, `UNSUPPORTED_CURRENCY`, `DOCUMENT_MISMATCH` including gross == amount) live only in the fake. The Cardcom adapter must copy them, and every test on the fake would pass even if it did not. The calendar port keeps its shared rule (`valid_event_id`) in the port module for this reason. | An adapter without the check charges 11 800 with a document whose gross is 11 799, and no test notices. Fix: move `_refuse` into `payment_port.py` as a function that every adapter calls. | fixed in a19caff |
| 5 | minor | `test_billing_payments.py:322-335` | The "computes VAT once" test cannot fail. For lines 3×333 and 1×1, VAT per line (180+0) and per unit (3×60+0) both equal VAT once on the net (180). | Change `TaxDocumentRequest.vat` to sum `vat_on` per line and the test still passes (180 = 180, run by hand). Fix: use lines where rounding differs, for example three lines of 1 agora (once: 1; per line: 0). | fixed in a19caff |

Also noted, no finding:
- Track: `CardToken` is only a type here. Nothing stores, sends or seals a real token, so this diff stays fast. B6, which stores and uses tokens, is full track.
- "Declined, then the answer was lost" (`UNKNOWN`, then `find_charge` gives `FAILED`) can be scripted only through an unknown token. B6 should add it with its resolve path.
- The port says "a repeated key never charges twice" without qualification, but Cardcom does not deduplicate simultaneous requests. B6's row lock covers this, and the docstring should say so.

Checked, no problem found:
- Acceptance criteria 1 to 4: a typed assignment under mypy strict, since tests are in `PY_PATHS`. Each script outcome and its test fails when it should. Zero or negative amounts, an unlisted currency and an over-refund are refused. The token is hidden in `repr`/`str` and f-strings, and `asdict` keeps `CardToken(<hidden>)`.
- `PaymentError` carries the code only, `calls` holds names only, and the buyer is `repr=False`.
- VAT is computed once on the net, so `gross` equals the amount, and a document in another currency gives a mismatch, not an exception.
- A decline spends its key, which suits B6's key per attempt (statement and attempt number).
- Import boundaries hold (140 passed), and the overview rows are added.

Verdict: changes needed (0 blocker, 2 major, 3 minor). Fix 1 and 2 in the port's contract and the fake before B6 builds on them. Finding 3 can wait until refunds have a caller.

---

## Outcome — written by the orchestrator

- Merged into `claude/beautiful-archimedes-r9cpcu` after the fix pass (a19caff); the orchestrator re-ran the billing and import tests: 238 passed; lint, format, mypy, imports (25 kept) and prettier clean.
- For T457: refunds need an idempotency key and `find_refund` before a real caller; partial credit notes cannot always match the remainder.

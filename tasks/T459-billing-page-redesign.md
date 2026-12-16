# T459 — "חיוב ומנוי": the billing page laid out again after the owner's mockup

| | |
|---|---|
| Phase | Billing track |
| Track | `fast` (one screen's layout and strings: no migration, policy, route, API contract, prompt or secret; the reads and the save action are unchanged) |
| Tags | `ui` |
| Depends on | T452–T458 (merged); PR #154 (provider assessment, Cardcom) for where the placeholders will connect |
| Branch | `task/T459-billing-page-redesign` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
The owner's brief of 2026-12-17 and blue-and-white mockup: the billing page reads as a premium part of the Business OS. A
UI redesign only: every figure stays the API's, no calculation, lifecycle, schema or contract changes. The owner: "some of
this does not exist functionally, we can implement as dummy for now", so what cannot be done yet is shown disabled,
marked "בקרוב", never backed by invented data. The owner approved the styling on the running app (2026-12-17).

### In scope
- Header "חיוב ומנוי" and its lead; the sidebar label stays "חיוב".
- A blue banner: plan (by cycle, no plan name exists in the data), status, next step, price of the open items (before
  VAT), the trial's last day or the period's end, the period, and the preview's total as an estimate. "שינוי חבילה" disabled.
- A trial strip, only while trialing: last day, first billed day (`trial_end_day`), plan price, whether a card is needed.
- Usage card: a row per metric with an allowance bar and percent only against an allowance the API gave; 0 is "not
  included", null is "could not work out"; over the allowance turns amber. Trial usage apart.
- Expected charge card (the preview) with an "estimate" badge and a prominent total; payment method card (last four,
  expiry; "update/add card" disabled); statements as compact rows (status, total, disabled download, details folded);
  invoice details as a read view with "עדכון פרטים" opening the existing form.
- Price ids (`plan.placeholder.monthly.ils.v1`) never shown. Design-system note for the banner's gradient.

### Out of scope
Changing the plan, saving a card, invoice documents or a history page, a card brand (the API has no field), a plan name.

### Acceptance criteria
1. All values come from `BillingView`, `PreviewView`, `StatementView`, `CardView`, `AccountView`; nothing hard-coded.
2. The disabled controls cannot submit anything and say "בקרוב".
3. No price id or provider name in the page; existing states (errors, empty, no subscription, viewer) still render.
4. Hebrew RTL; no horizontal scroll at 390, 820 and 1440 px; the web tests, types, lint and format pass.

## Build log — orchestrator (30 lines at most)
- Built: `billing-screen.tsx` (banner, trial strip, grid), `billing-usage.tsx` (bars), `billing-money.tsx` split into
  `ChargeCard`, `PaymentMethodCard`, `StatementsCard`, `SoonAction` (PaymentAlert unchanged), `billing-account-form.tsx`
  (read view + `<details>` form; opens by itself when empty or after a refusal, closes after a save), new
  `billing-icons.tsx` and `billing-parts.tsx`; strings in `messages/{he,en}.json`; `docs/design-system.md` §1.
- Tests: the three that expected price ids now expect none; new: the trial strip only while trialing, the disabled
  "בקרוב" control, the price counts open items only. Web suite 4,614 passed; tsc, eslint, prettier clean.
- Seen on `make start` (demo salon, trialing, no card, no closed period) at 1440, 820 and 390 px; the card and statement
  states are covered by the tests only (`make billing-card`, `make billing-close` show them locally).
- Draft Hebrew for the owner: `Billing.banner.*`, `Billing.trial.*`, `Billing.soon`, `usage.over`, `usage.inTrial`,
  `money.preview.title` "פירוט החיוב הצפוי", `money.preview.estimate`, `money.card.{title,saved,update,add}`,
  `money.statements.{title,details,download}` "סיכומי חיוב", `account.{edit,notEntered}`.
- In sync with T309 (branch `task/T309-conversations-inbox`): it edits other keys of the same two locale files.

---
id: T459
title: "חיוב ומנוי" laid out after the owner's mockup: a blue banner (plan, price, trial, estimate), usage bars, the expected charge, card, statements and invoice details; what is not built yet disabled and marked "בקרוב"; no price id shown
group: billing
track: fast
tags: ui
depends: T452–T458
touches: web, messages, design-system
status: done
lane:
branch: task/T459-billing-page-redesign
pr: 164
done: 2026-12-17
waits:
spend:
---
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
- Draft Hebrew for the owner: `Billing.banner.*`, `Billing.trial.*`, `Billing.soon`, `usage.over`,
  `money.preview.title` "פירוט החיוב הצפוי", `money.preview.estimate`, `money.card.{title,saved,update,add}`,
  `money.statements.{title,details,download}` "סיכומי חיוב", `account.{edit,notEntered}`.
- In sync with T309 (branch `task/T309-conversations-inbox`): it edits other keys of the same two locale files.

## Review — reviewer (30 lines at most)
Verdict: **changes needed**. 1 blocker, 1 major, 4 minor. Ran `billing-screen.test.tsx`: 118 passed.
- **blocker** `tests/e2e/billing.spec.ts` was not updated, and the `e2e` CI leg will fail in three places. (1) Line 90:
  after the save at :87, `state.status === "saved"` calls `setOpen(false)` (`billing-account-form.tsx:66`), so the
  inputs sit inside a closed `<details>`. `fill()` needs a visible element and times out. (2) Line 114: the English page
  has all four details stored, so the form starts closed and `taxNumberHint` is not visible. (3) Line 153: the operator's
  `main` now has a button, the disabled "שינוי חבילה" (`billing-screen.tsx:181`, shown when there is any subscription), so
  `getByRole("button")` no longer counts 0. Fix: open "עדכון פרטים" in the spec where it fills fields. For (3), change the
  spec or show the soon control only to `can_edit_account`, since an operator can never change the plan.
- **major** `billing-account-form.tsx:69-71,100-102`: the new read view shows `shown`. After a refusal or a failure
  (`invalid`, `unavailable`, `error`, ...) `shown` holds the values that were typed and not saved. The e2e at :71-76
  shows it: tax number "12345" is refused, and the summary list then reads "12345" as the stored number. Every typed
  field shows the same way, as if it were saved. The read view must show `account`, or `state.values` only when
  `state.status === "saved"`. Add a test for this.
- minor: new logic with no test. No test covers the over-allowance row (`billing-usage.tsx:44-100`: amber, percent,
  `usage.over` count), the read view and the "not entered" text, the `<details>` opening when nothing is entered,
  `trial.needCard`/`trial.ready`, or the banner's estimate (`gross_minor`). At least the over row and the read view
  need a test.
- minor `billing-usage.tsx:88`: `maximumFractionDigits: 0` rounds 999 of 1000 up to "100%", drawn in blue because the
  row is not over, and 3 of 1000 down to "0%". Use floor-style rounding so 100% only shows when the allowance is reached.
- minor: some strings are never rendered. `Billing.banner.changePlanSoon` and `Billing.usage.inTrial` are new and are
  listed as drafts for the owner, but nothing uses them. `subscription.{title,cycle,cycles,items}` are now dead too.
  Remove them, or remove the new ones from the draft list.
- minor `billing-money.tsx:211-236`: on the banner and card controls, the "בקרוב" span is a sibling of the disabled
  button and not part of its name. A screen reader announces "שינוי חבילה, dimmed" with no reason. The download
  button does include the reason in its `aria-label` (:407). Do the same here, or use `aria-describedby`. Also
  `billing-account-form.tsx:66`: a save closes `<details>` while focus is on its submit button, so focus drops to `body`.
Checked, no finding: banner price (open items only, quantity, one currency, else "—"); trial dates; the estimate
(`gross_minor`) and VAT (`vat_basis_points`); usage bar only when `included > 0`. Soon controls are `type="button"
disabled`, outside any form. Save action unchanged; `role=status` outside `<details>`; logical classes; `bdi`. No price
id or provider shown; keys in he and en; tests lose only price-id asserts. Fast track OK.

## Fixes after review — orchestrator
- Blocker: `tests/e2e/billing.spec.ts` opens "Edit details" on the English page and a statement's "Details" before its
  checks, expects the banner's plan name; the operator test stands as written because "שינוי חבילה" now shows only to
  `can_edit_account` (an operator can never change the plan).
- Major: the read view shows what is stored (the page's read, then what the last save stored; the action does not reload
  the page), never what was typed and refused. The form now stays open after a save, so the focus stays on its button.
- Minors: percent rounded down (999 of 1,000 is 99 %); "(בקרוב)" is part of the disabled buttons' names; removed the
  unused `banner.changePlanSoon`, `usage.inTrial` and `subscription.{title,cycle,cycles,items}`; tests added for the
  over-allowance row, the read view after a refusal and a save, "not entered" and the form's opening, the trial strip's
  card line, the banner estimate, and the control's name and audience. Web suite 4,626 passed; tsc, eslint, prettier clean.

## Outcome
- Merged by #164 on 2026-12-17, review fixes included: the pull request's last commit is 32b81682, and the files of the squash
  commit (377cbcd7) are identical to it. The note that the fixes were "not merged" was wrong (checked 2026-12-28).
- CI on 32b81682: `verify` and all its legs green, `e2e` among them.
- Not re-run on 2026-12-28: the screen itself; nothing in its components or its e2e spec has changed on `main` since.

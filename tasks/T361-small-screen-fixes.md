---
id: T361
title: Small screen improvements: the price line of "חיוב ומנוי" at laptop width, the welcome text, and Israel's time zone ready when a business is created
group: upgrades
track: fast
tags: ui
depends:
touches: `apps/web`, `tests/e2e`, `docs/runbooks`
status: done
lane: small-screen-fixes
branch: task/T361-small-screen-fixes
pr: 216
done: 2026-12-31
waits:
spend:
---
# T361 — Three first screens read well: billing, welcome, create a business

## Brief — written by the orchestrator

### Goal
The owner's first impressions are right: the price on "חיוב ומנוי" is readable on a laptop, the welcome page says what the product is and for
whom, and creating a business in Israel needs no list of time zones. Number 2 of 12 in the order of T360 to T371 (owner, 2026-12-31).

### In scope
1. **Billing banner** (`SubscriptionBanner`). The four columns start at `lg` (1024 px), where the sidebar leaves them too little room for a
   price that cannot wrap. The plan takes a row of its own and the figures a row below it until there is room for all four side by side. The
   amount never breaks in the middle; its unit ("לחודש") may go to the line below, inside its own column.
2. **Welcome text** (`Home.title`, `Home.description`, both languages), drafts:
   - he: "מזכירה דיגיטלית לעסק שלכם" / "למספרות, למכוני יופי ולעסקים שעובדים עם תורים. היא עונה ללקוחות בוואטסאפ, קובעת תורים ומעבירה אליכם
     רק את מה שצריך."
   - en: "A digital receptionist for your business" / "For hair and beauty salons and other businesses that work by appointment. She answers
     customers on WhatsApp, books appointments and passes on to you only what needs you."
3. **Create a business.** Israel is already the default (`DEFAULT_TIME_ZONE`); what is new is that the list of about 400 names is not shown.
   Under "אזור זמן" the form says "שעון ישראל" ("Israel time") with a text button "אזור זמן אחר" ("Another time zone"). Pressing it puts
   today's select in its place, with the focus on it. Until then a hidden field sends `Asia/Jerusalem`.

### Out of scope
- Prices, plans, payment, the other billing cards. The form's other fields. The server action, `rules.ts` and the API: unchanged.
- The shell and the redirect of a signed-in person from `/` (T228, #214). The inbox and the side menu (T360, at the same time).

### Acceptance criteria
1. At 1024, 1280 and 1440 px, in Hebrew and English, no text of the banner is wider than its column or lies over another, with a monthly price
   and with a yearly one in four digits; no sideways scroll there or at 390 px.
2. `/` and `/en` show the new title and line; no "under construction" is left.
3. A fresh create form shows "שעון ישראל" and no select; sending it makes a business in `Asia/Jerusalem`.
4. "אזור זמן אחר" shows the labelled select, focused, on Asia/Jerusalem; choosing Europe/London makes the business in it.
5. The select is there from the start when it must be: a draft brought by the language switch with another zone, a state returned with another
   zone, or a time-zone error (focus goes to it). A language switch and a 503 keep the chosen zone, as today.
6. While the form is being sent the button and the select are disabled. All of it works by keyboard.

### Files likely touched
- `apps/web/src/components/`: `billing-screen.tsx`, `create-business-form.tsx` and their tests (`create-business-{form,focus,select-key}.test.tsx`)
- `apps/web/messages/{he,en}.json`: `Home` (2 values), `CreateBusiness` (2 new keys, side by side); `apps/web/src/messages.test.ts` only if it pins them
- `tests/e2e/`: `billing`, `journey`, `create-error`, `business-limit` specs; `apps/web/README.md` ("Create a business"), `docs/runbooks/demo-phase-2.md`, `demo-phase-3.md`

### Tests
- Unit: the fresh form (text, button, hidden field, no select), the select on another zone, on a zone error, disabled while pending.
- Browser: billing measures the banner's texts against their columns at the three widths (it must fail on today's code); journey opens the list by
  the keyboard and goes on as today; create-error and business-limit open it first.

### Risks and what to read first
- `.claude/rules/web.md`, `docs/design-system.md`. Logical CSS, no hex values, strings in both files.
- `create-business-focus.test.tsx` relies on the order of the form's `useRef` calls. The button leaves the page when pressed, so the focus must
  move to the select in the same step, or a keyboard user starts from the top.

### Questions for the owner
None before building. The Hebrew is a draft, in the inbox as one `wording` item.

---

## Build log — written by `builder`

**Built.** The three screens of the brief.
- Billing: the banner's four columns depend on its own width (container query, `@min-[54rem]`), not the window's; from
  `@xl` (36rem) below that the plan has a row and the figures one under it. The price line wraps; the amount never does.
- Welcome: the brief's two lines, both languages.
- Create form: "שעון ישראל" and a hidden `Asia/Jerusalem` until "אזור זמן אחר"; the list is also there for a returned or
  drafted other zone and for a zone error, and once shown stays. Focus moves in the same step (`flushSync`).

**Decisions.** 54rem: the banner is 912 px wide at a 1280 window (four columns, also with a 15 px scrollbar) and 656 px at
1024. The closed state's "אזור זמן" is a `<p>`, not a `<label>`: there is no control to name.

**Deviations.** Also changed: `businesses/new/page.test.tsx` (it read the server's zone list off the fresh form; it now
checks the closed form, and reads the list through a language-switch draft), `messages.test.ts` (it pins the key set),
`support/admin-sql.ts` (`startTrial` takes a cycle, for the four-digit yearly price), the select-key test (with Israel's
zone or none there is a select only after an error or a press).

**Run** (cloud machine, on the final code).
- `make lint`, `make typecheck`: passed. `make imports`: 27 kept, 0 broken.
- `pnpm vitest run` in `apps/web`: 185 files, 5332 tests passed.
- `E2E_WORKERS=1 make e2e E2E_ARGS="--trace off journey.spec.ts create-error.spec.ts business-limit.spec.ts
  billing.spec.ts"`: 7 passed.
- The billing measurement failed on the old code (at 1024 px amounts wider than their column and "לחודש" over the trial
  date; at 1280 px "לחודש" wider than its column).
- Not run: pytest (no Python changed), `make integration`, `tenant-isolation`, the other browser specs: CI.

**Pictures** (not committed): `/tmp/T361-shots/before` and `after`.

**Open.** The brief says the Hebrew is in the inbox as a `wording` item; this branch has none in `tasks/inbox/`. At
390 px the new title wraps with "שלכם" alone on the second line.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `tests/e2e/billing.spec.ts`, `bannerTextProblems`, the loop over `bdi` | The check "the amount is broken over two lines" cannot fail for the subscription price, the amount criterion 1 is about. The price line is now `flex`, so its `<bdi>` is a flex item with `display: block`, and `getClientRects()` of a block is always one box. It still works for the estimate, whose `<bdi>` is inline. Measure a `Range` over the amount's text instead, as the loop above it does. | In Chromium, a `<bdi>` in the same flex line with its text wrapped over two lines: `bdi.getClientRects()` gives 1 box, a `Range` over its text gives 2. | fixed in 5d8267d |

Verdict: ready (0 blockers, 0 majors, 1 minor).

---

## Outcome — written by the orchestrator

- Pull request: #216. Works now: the billing figures fit their columns on a laptop, the welcome page says what the product does and for whom, and
  creating a business starts from "שעון ישראל" with the list of zones behind a button.
- The orchestrator looked at the pictures: billing at 1024 and 1280 px, the welcome page at 390 px, the form at 1280 and 390 px, all in Hebrew.
- Model spend: none. No database or API change.
- Waiting for the owner, stops nothing: the Hebrew (inbox `T361-1`).
- Added to `BEFORE_PILOT.md`: nothing. Docs changed: `apps/web/README.md`, the demo guides of phases 2 and 3.

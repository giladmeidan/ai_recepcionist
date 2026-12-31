---
id: T361
title: Small screen improvements: the price line of "חיוב ומנוי" at laptop width, the welcome text, and Israel's time zone ready when a business is created
group: upgrades
track: fast
tags: ui
depends:
touches: `apps/web`, `tests/e2e`, `docs/runbooks`
status: building
lane: small-screen-fixes
branch: task/T361-small-screen-fixes
pr:
done:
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

---

## Review — one round

### Code — `reviewer`

---

## Outcome — written by the orchestrator

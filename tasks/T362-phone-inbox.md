---
id: T362
title: "שיחות" on a phone: the list or one chat at a time, with a way back, and only what the owner needs on each row
group: upgrades
track: fast
tags: ui
depends: T360
touches: `apps/web`, `tests/e2e`, `docs/design`
status: done
lane: project thread
branch: task/T362-phone-inbox
pr: 218
done: 2026-12-31
waits:
spend:
---
# T362: "שיחות" on a phone

Number 3 of 12 in the order of T360 to T371 (owner, 2026-12-31).

## Brief (written by the orchestrator)

### Goal
On a phone the owner opens a customer from the list, answers, goes back and opens the next, with no long scrolling.

### In scope ("phone" is any width below `lg`, 1024 px; from `lg` up nothing changes but the cost)
1. **One at a time.** No chat in the address: only the list. A chat, or one that is gone or could not be read: only the chat panel. The other panel stays in the
   page, hidden with CSS (`max-lg:hidden`), so the search text and T360's drafts live on. The server's markup is right at any width: no script decides it.
2. **The way back.** The chat panel starts with a slim bar, `lg:hidden`, sticky at the top: a link to the list (same filter and cursor, `scroll={false}`,
   at least 44 px, `ChevronForwardIcon` turned round so it points back in both directions) and, at its other end, who the chat is with (`Contact`, `aria-hidden`: the `h2`
   says it). It is there in the "gone" and "error" states too.
3. **The page scrolls, not a box in it.** On a phone the transcript keeps its natural height. The panel must not be a scroll container below `lg`
   (`overflow-clip` there, `overflow-hidden` from `lg`), or nothing in it can stick.
4. **The box in reach.** The reply form is `max-lg:sticky max-lg:bottom-0` with a background and a layer over the transcript and under the sidebar's menu. On a phone it is short: the hint
   is for a screen reader only (the banner says until when) and the counter shows only from 80% of the limit. Refusals and "sent" stay visible in it.
5. **The end of the chat.** Opening a chat on a phone, by a press or by its address, shows its newest line and the box (the window at its end). T360's rule moves
   to the window: a later draw is followed only if the person was at the end (`AT_END_PX`) or wrote the line; otherwise nothing moves.
6. **Back where they were.** Returning to the list (the link or the browser's Back) restores the list's scroll position and puts the focus on that customer's row,
   or on the list panel when the row is not there. Opening a chat puts the focus on the chat panel, as now, and not in the box (no keyboard jumps up).
7. **"Not current" line** (sticky on a phone, T360) and the bar never cover each other.
8. **No model cost** on the rows or in "פרטי שיחה". The fold "cost" goes; "תחילת השיחה" moves to the fold "activity". Message keys left without a user are removed
   from both languages. "סימולציה" and "שיחת ניסיון" keep their costs.

### Out of scope
Search, names, phone numbers (T367); the API and its `cost_usd` field; other changes to the row; the menu; the simulation screen.

### Acceptance criteria
1. 375x667, `he` and `en`: with no chat the list is visible and the chat panel is not; after a press on a row the reverse; "back" returns to the list with the same filter.
2. A chat with a long transcript opens with its last line and the box inside the window; scrolled to its top, the bar and the box are still inside the window.
3. With 15 rows or more: scroll down, open one, go back by the link, then again by the browser's Back: the scroll position is the same (within 2 px) and the row has the focus.
4. Reading further up, a new message does not move the page; at the end, it is followed. A half-written reply survives going to the list, to another chat and back.
5. A chat that is gone shows its message and the way back, not an empty page.
6. No "דולר" or "USD" on the screen, in the list or the details, in either language.
7. No sideways scroll at 375. At 1024 and 1440 the panels, their own scrolling and T360's behaviour are as they were: the existing specs pass, unweakened.

### Files likely touched
In `apps/web`: `src/components/conversations-{screen,parts,details,controls}.tsx` and the screen's test, a new helper in `src/conversations/` (pure, tested with fakes as `simulation/reveal.ts` is),
`messages/{he,en}.json` (few keys: #211, #213 and #214 edit these files too); `tests/e2e/conversations-phone.spec.ts` (new); `docs/design/README.md` ("שיחות", the layout and cost lines).

### Tests
Unit: the helper; the markup in both states (which panel is hidden, bar, gone, cost words absent). Browser: one new spec at 375x667 with criteria 1 to 5, seeded as
`conversations-waiting.spec.ts` (the 15 rows may be inserted with `runBusinessSql`); pictures to `tasks/evidence/T362/`.

### Read first
`.claude/rules/web.md`, `docs/process/gotchas.md` (web, browser tests), T360's comments in `conversations-screen.tsx`, `conversations-live.tsx`.

### Questions for the owner
None. New Hebrew (the back link) goes to the inbox as `wording`. **Owner approval:** not needed (no tag that asks for it, scope as in the row).

---

## Build log — written by `builder`

**Built.** Below 1024 px "שיחות" is the list or one chat (CSS only, so the server's markup is right); the chat has a sticky
bar back to the same list; the page scrolls; the reply box sticks to the foot and is short; a chat opens at its end and
T360's following moved to the window; the link and the browser's Back restore the list's place and the row's focus; no
model cost on the rows or in "פרטי שיחה" (the "cost" fold is gone, "תחילת השיחה" is under "activity").

**Decisions.** The window logic is `conversations/phone.ts` (tested with a fake window). The bar learns how tall the
"not current" line is from a `ResizeObserver` (CSS variable). `revealOnPhone` is no longer used here (the simulation keeps
it). With a chat opened by its address the focus is left where a fresh page has it (it moves to the panel on a press, as
before). With no remembered place (opened by address, then "back") the list starts at the top and the row is scrolled into view.
New string, a draft for the owner: `Conversations.detail.back`, "חזרה לרשימה" / "Back to the list". Removed: `Conversations.cost`,
`outcomeCard.cost`, `details.cost`.

**Changed older tests** (the brief contradicts them): three screen unit assertions that expected the cost and the "cost"
fold now do without them; the Hebrew "no Latin word" test no longer allows "USD". No existing browser spec changed.

**Commands.** `pnpm vitest run` (apps/web): 5392 passed. `make lint`, `make typecheck`, `make imports`: exit 0.
`E2E_WORKERS=1 make e2e E2E_ARGS='--trace off conversations'`: 6 passed (8.0m). Pictures: `tasks/evidence/T362/`.

**Not verified.** A real phone (iOS Safari's moving toolbars, the on-screen keyboard over the sticky box); returning to the
list by the menu's "שיחות" link (Next scrolls to the top there, as for any menu link).

**Open.** The new string is in the inbox as T362-1 (`wording`).
**Review fix (dc69643).** The list's place is also noted when the list is drawn; chat controls have a scroll margin below `lg`, the sticky parts left out (`data-stuck`).
Before the fixes the spec failed (unscrolled list: 38 for 0; focus under the box); now 1 passed, unit 166 passed, lint and typecheck exit 0.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/web/src/components/conversations-screen.tsx:413-421`, `:437-442`; `apps/web/src/conversations/phone.ts:55-59` | Criterion 3: the list's place is noted only by a `scroll` event under the present filter and cursor. A list not scrolled since it was drawn has no place, so the way back takes the "opened by its address" path: scroll to 0, then `focus({ preventScroll: false })`, which moves the page. The place must also be read when the list is left (or first drawn). `phone.test.ts` "with no place remembered" and the browser spec (it starts beyond 500 px) both miss it. | 375x667, open the list, do not scroll, press the row cut by the window's foot ("0002" in `phone-list-he-375.png`), go back: the page is not at 0. Checked in Chromium on a bare page with that picture's row sizes, not in the app: row at y=625, `scrollY` 50 after the focus. Same cause, from reading the code: press a filter while scrolled about 80 px (Next does not scroll there), open a row, go back: 0 and not 80. | fixed in dc69643 |
| 2 | minor | `apps/web/src/components/conversations-controls.tsx:121`, `conversations-screen.tsx:349` | Nothing reserves room for the two sticky parts when the focus scrolls the page (`scroll-padding` or `scroll-margin`), so a control reached by keyboard can end up wholly behind the box or the bar. A desktop at 150% zoom also gets this layout. | From reading the code, not run: below 1024 px, a chat longer than the window, Tab or Shift+Tab to a "פרטים טכניים" that is off the screen: the browser brings it to the window's edge, under the box (about 78 px) or the bar (53 px). | fixed in dc69643 |

Verdict: changes needed (0 blockers, 1 major, 1 minor).

---

## Outcome — written by the orchestrator

- Pull request: #218. Web only: no migration, no API change, no model calls. The one major and the one minor are fixed.
- Added to `BEFORE_PILOT.md`: nothing.
- Hebrew for the owner to read: `tasks/inbox/T362-1`.
- Not verified: a real phone (the on-screen keyboard, iOS Safari's moving toolbars).

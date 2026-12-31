---
id: T362
title: "שיחות" on a phone: the list or one chat at a time, with a way back, and only what the owner needs on each row
group: upgrades
track: fast
tags: ui
depends: T360
touches: `apps/web`, `tests/e2e`, `docs/design`
status: building
lane: project thread
branch: task/T362-phone-inbox
pr:
done:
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

**Open.** The `wording` inbox question for the new string is not filed.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict:

---

## Outcome — written by the orchestrator

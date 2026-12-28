---
id: T327
title: "שיחות" opens no chat by itself: the list and one soft line beside it ("בחרו שיחה מהרשימה כדי לפתוח אותה."), no details panel until a chat is chosen; an open chat spreads to the left edge (the page is not held to 1200 px)
group: phase-3
track: fast
tags:
depends: T325
touches:
status: done
lane:
branch: task/T327-conversations-no-default-chat
pr: 174
done: 2026-12-17
waits:
spend:
---
# T327 — "שיחות" opens no chat by itself, and the open chat takes the width

| | |
|---|---|
| Phase | 3 |
| Track | `fast` |
| Tags | ui |
| Depends on | T325 |
| Branch | `task/T327-conversations-no-default-chat` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
The owner (2026-12-17): "שיחות" opened the newest chat by default, which made the screen crowded. With no chat chosen,
show the list and one soft line beside it ("בחרו שיחה מהרשימה כדי לפתוח אותה.", on the page's background, no card, no
details panel; the owner chose this over a full-width list and a summary panel). When a chat is open it spreads as far
to the left as the screen allows: "שיחות" is not held to the 1200 px column of the other pages.

### In scope
- No `?chat=` means no chat: no default to the first row, no writing of it into the address.
- With no chat: no "פרטי שיחה" panel; the chat's place is an empty state with an icon and no card, hidden on a phone.
- The business layout drops its 1200 px cap and narrows its margin for a page with `data-workspace`.
- One new locale key `Conversations.detail.choose` (he, en); the unused `details.none` removed.

### Out of scope
Slimmer list rows, a collapsed sidebar, quieter timeline lines (suggested to the owner, not asked for).

### Acceptance criteria
1. `/businesses/<id>/conversations` with customers opens no chat and its address keeps no `?chat=`.
2. With no chat, no details panel is drawn and the chat's place has no card; on a phone only the list.
3. Clicking a row opens that chat with its details, as before.
4. At 1920 px the open chat reaches the page's left margin; other business pages keep the 1200 px column.
5. Unit tests and the two "שיחות" e2e specs updated; CI green.

### Owner approval
The owner asked for it and chose the empty view (2026-12-17). The Hebrew line is a draft for the owner to approve.

---

## Build log — written by the orchestrator

`conversations/load.ts` opens only `query.chat` (`chosenChat` removed); `conversations-screen.tsx` drops `explicit` and the
effect that wrote the first row into the address, draws the details panel only with a chat, and the chat's empty place
without `PANEL`; `layout.tsx` adds `has-[[data-workspace]]:max-w-none md:has-[[data-workspace]]:px-6`. Unit: one new
assertion block in `conversations-screen.test.tsx`; web suite 169 files, 4957 tests pass; typecheck, lint, prettier
clean. E2E: `conversations.spec.ts` checks the "choose" line and clicks the paused row; `conversations-block.spec.ts`
clicks the row (owner and viewer) — not run locally, CI runs them. Checked by hand in the running app at 1920, 1440,
1024 and 375 px: no chat by default, the soft line, a click opens the chat with details, at 1920 the chat is 1000 px wide
starting 24 px from the left edge, "סקירה" is still 1120 px wide.

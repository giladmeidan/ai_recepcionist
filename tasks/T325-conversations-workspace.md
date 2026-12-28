---
id: T325
title: "שיחות" as a three-panel workspace after the owner's plan and picture: the customers, "פרטי שיחה" (status, why it waits, next step, customer, activity, appointments, context, handoffs, cost) and the chat, the widest, with ONE control in its header and the box across it; no attachment; a dialog for the details below 1360 px
group: phase-3
track: fast
tags: ui
depends: T309 (merged, #165)
touches:
status: done
lane:
branch: task/T325-
pr: 167
done: 2026-12-17
waits:
spend:
---
# T325 — "שיחות" as a three-panel workspace: the list, "פרטי שיחה", and the chat

| | |
|---|---|
| Phase | Phase 3 |
| Track | `fast` (one screen's layout and strings: no migration, policy, route, API contract, prompt or secret; the reads and the three actions of T309 are unchanged) |
| Tags | `ui` |
| Depends on | T309 (merged, #165) |
| Branch | `claude/optimistic-newton-tavqi1` (the cloud session's assigned branch, in place of `task/T325-…`) |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
The owner's plan and reference picture of 2026-12-17: "שיחות" reads as a business communication workspace. Three panels:
the customers (start side), "פרטי שיחה" (centre), the chat (end side, the widest). A presentation task only: the data, the
API, the permissions, the pause lifecycle and the WhatsApp window are T309's and do not change.

### In scope
- The list: title "שיחות" (the page's `h1`), a search over the rows of the page shown, the three filters with counts,
  rows with the masked number, time, preview, "ממתינה לך" (amber edge and badge), outcome, counts and cost; the selected
  row on the soft cobalt fill. Cursor links, paused first, `?chat=`, every empty and error state kept.
- "פרטי שיחה", from the chat the API already returns (and the customer's list row, for her counts): the status (an amber
  "נדרשת התערבות" with the handoff's reason and summary when paused; the next step in words), then folds: customer
  (masked number, the names she gave, her other chats), activity (counts, last activity, messages taken, leads),
  appointments, business context (services named, pinned version), handoff history (reason, summary, time), cost (USD).
- The chat: header (number, status, last activity, the ONE control: "החזרת השיחה למזכירה" when paused, "השתלטות" when it
  may be taken over, none otherwise or for a viewer), the T309 timeline restyled, the composer across the chat's width
  (one box, one send button; the 4,096 limit, client key, window rules and notices kept); no attachment, nothing under it.
- 1360 px and up: three panels. 1024–1359: list and chat; the details in a dialog from the chat's header. Below 1024: the
  list then the chat (T309's phone model), the details in the same dialog. Hebrew RTL and English LTR.

### Out of scope
A search on the server, unread state, a customer's name or photo the API does not hold, a "business context" of hours and
prices (only the pinned version and the services named), attachments, a menu in the chat's header, a confirm before
"השתלטות". No new route, endpoint, migration or contract.

### Acceptance criteria
1. Three panels at 1440 px in Hebrew: list on the right, details in the centre, chat on the left and the widest.
2. The composer spans the chat; one box and one send button; no attachment; no pause or resume under it.
3. Exactly one receptionist control, in the chat's header, by the table above; a viewer has none.
4. Details panel content comes only from `InboxDetail` and `InboxRow`; nothing invented; folds work by keyboard.
5. T309's behaviour unchanged: its unit and e2e checks still pass (adjusted only where the layout moved).
6. No horizontal scroll at 375, 1024 and 1440 px, Hebrew and English; web tests, types, lint and format pass.

## Build log — orchestrator (30 lines at most)
- Built: `conversations-screen.tsx` (the grid, the chat panel: header with the one control and the details dialog, the
  timeline scroller that opens at the newest line, the banner, the composer or its notice), new
  `conversations-details.tsx` (status and six `<details>` folds), `conversations-parts.tsx` (list panel with the search,
  restyled rows and bubbles, a time under each customer message; the outcome card moved to the details panel),
  `conversations-controls.tsx` (the composer row; the resume and take-over forms as one compact header control, the hint
  as its description), `conversations/view.ts` (pure readings: last activity, names given, services named, counts, latest
  handoff, next step, header control). "נקבע תור" moved from the green tone to cobalt (no green on the screen).
- Removed keys: `Conversations.lead` (no page header now), `list.title`, `outcomeCard.title`, `outcomeCard.handoffs`.
- Tests: three T309 assertions moved with the layout (the header's name is "שיחה עם" for a screen reader, the list's
  heading is the page's `h1`, the grid's classes); new: the three panels and their order, the composer, exactly one header
  control per state, the details panel, the search, no green; `view.test.ts` for each reading. e2e: the three panels'
  positions and widths at 1440, the tablet at 1024, the dialog at 375, English at 1440 and 375, screenshots in
  `tasks/evidence/T325/`.
- e2e found and fixed: `min-[1360px]:` did not sort after `lg:` (px against rem), so the row stayed two columns at 1440;
  now `min-[85rem]:`. T309's viewer check "no button in the chat" now reads "no button that acts": the one button a viewer
  sees under 1360 px is the read-only "פרטי שיחה" opener; resume, take-over and send are each checked absent.
- A take-over pause says T309's paused words in "נדרשת התערבות", not "she handed it over". The paused banner is the title
  and the window's time only (the details' next step says what to do). Side panels 320 and 288 px at most.
- Evidence: web suite 4,729 passed; tsc, eslint, prettier clean; `make e2e -g שיחות` passed on the local stack (real API,
  worker, fake messaging port), Chromium aliased to the container's build; `tasks/evidence/T325/*.png`. Not run here: the
  whole `make verify` (the other stages are untouched by this change; CI runs them).
- Draft Hebrew for the owner: `Conversations.details.*`, `list.search`, `list.searchPlaceholder`, `list.searchEmpty`,
  `chatHeader.lastActivity`, `reply.placeholder`, `reply.takeOverFirst`.
- In sync with T318 (local session, `task/T318-whatsapp-phone`): it edits other keys of the same two locale files, other
  sections of `docs/design/README.md` and another row of `tasks/BOARD.md`; it was told by message which files this touches.

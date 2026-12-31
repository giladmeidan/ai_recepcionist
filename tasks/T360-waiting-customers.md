---
id: T360
title: "שיחות" shows how many customers wait for a person: a badge in the sidebar and the browser tab, a list that refreshes itself, and a status that follows the owner's reply
group: upgrades
track: full
tags: ui
depends:
touches: `apps/web`, `apps/api` (channels), `packages/api-contracts`, `tests`
status: review
lane: project thread
branch: task/T360-waiting-customers
pr: 217
done:
waits:
spend:
---
# T360: see who is waiting

Number 1 of 12 in the order of T360 to T371 (owner, 2026-12-31: "start taking as many tasks you can"). **Full track, not fast as the row said:** it adds a web
route that reads a business's data. No migration, grant, policy or role changes; if one turns out to be needed, stop.

## Brief (written by the orchestrator)

### Goal
From any page the owner sees that a customer waits for a person, an open "שיחות" stays current by itself, and after a reply it says so.

### What "waiting" means (decided here)
A contact waits when her newest chat is paused, she is not blocked, and no staff reply came after her last message. A reply whose delivery `failed` is no answer.
If she writes again, she waits again. A new outcome `staff_answered` is a chat that is paused and answered; `paused` (the boolean) stays true for it.

### In scope
1. **API, `channels`.** `Outcome` gains `staff_answered` (first after `paused` in `outcome_of`), in the list, the detail and its `other_chats`. ONE SQL definition in
   `chat_state.py`, used by both. "After her last message" compares `staff_replies.created_at` with the newest answerable inbound's `received_at`.
   `totals.waiting` and the filter `paused` ("ממתינות לך") hold only those who wait. Order: waiting, then paused and answered, then the rest, each newest first; the cursor
   carries that rank. `make contracts`.
2. **Web route** `GET /[locale]/businesses/[id]/conversations/waiting`: `{waiting: n}` and nothing else, `no-store`, through `readInbox` with the filter `paused` and the user's own
   session. Bad id or locale 404; no session 401 (never a redirect); the API's 404 is 404; anything else 503. No body, id or text in a log.
3. **Badge** on "שיחות" in `app-sidebar.tsx`, like the one on "פרטי העסק" (99+, words for a screen reader), first from the layout, for owner and administrator
   (`canEdit`); not known is no badge. It asks the route every 30 s, in a hidden tab too, and keeps the last number when a call fails.
4. **Tab title**: `(3) ` before the page's own title while the count is above 0; it survives Next writing the title again, and goes with the count or the sidebar.
5. **The open inbox** draws itself again (`router.refresh()`) every 15 s while the tab is visible, and at once when it becomes visible. Before each draw it calls the
   route: not ok means no draw this time, 401 stops it. Any member, a viewer too.
6. **Nothing is disturbed.** What is typed (reply, search), the focus, an open dialog and the reading place stay. The transcript follows a new line only when the person is
   at its end or wrote the line. A draw that could not read the list or the chat keeps the last one shown, with one line saying it is not current.
7. **Words.** The row, the chat's header and "פרטי שיחה" say "עניתם" in place of "ממתינה לך" and "נדרשת התערבות"; the banner still says she is paused.
8. One poller in `src/conversations/` (no React in it): never two calls at once, a stop aborts the call in flight. Pressing sign-out stops it at once (BEFORE_PILOT T086: a late
   answer must not sign the browser in again).

### Out of scope
Messages outside the app (T407), sound, browser notifications, the phone layout and costs (T362), any change to who may read or write.

### Acceptance criteria
1. A customer asks for a person: with the diary or home page open and untouched, the badge and the title show 1 within 35 s.
2. The owner replies: the row, header and details say "עניתם", the badge and the "ממתינות לך" count drop by one, the chat is still paused and can be given back.
3. She writes again: she waits again, in the list, the badge and the title. A failed delivery leaves her waiting. A blocked one is never counted.
4. The filter "ממתינות לך" lists exactly the number it shows; pages of the list have no repeat and no gap across the three ranks.
5. A new customer appears in an open inbox within 20 s with no press; a half-written reply, the search, the focus and a scrolled-up transcript are as they were.
6. With the API failing for one draw, the list and the half-written reply stay and the line says it is not current; the next good draw removes it.
7. The route: 401 with no session, 404 for a stranger's or malformed id, only `waiting` in the body, `no-store`. A viewer has no badge.
8. After sign-out no more calls are made, and one in flight is aborted.
9. Hebrew and English, 375 and 1440 px: no sideways scroll, the badge is in the phone menu too.

### Files likely touched
`apps/api/src/aibos_api/modules/channels/{inbox_reads,chat_state,inbox_routes}.py`, `packages/api-contracts/`; in `apps/web`: `src/conversations/`, `src/api/conversations.ts`,
`src/business/load.ts`, `components/{app-sidebar,sign-out-button,conversations-screen,conversations-parts,conversations-details}.tsx`, the business layout, the conversations page
and its new `waiting/route.ts`, `messages/{he,en}.json` (few keys, grouped: T361 edits these files too); `tests/integration/test_conversations_inbox.py`,
`tests/e2e/conversations*.spec.ts`; a dated note in ADR-042. Not touched: `(shell)/layout.tsx`, `header-frame.tsx` (T228).

### Tests
- Integration: criteria 2 to 4 on the database (reply, failed reply, new message, blocked, pages of one row across the ranks, another business's reply counts nothing).
- Unit, web: the poller with fake timers (no overlap, hidden, abort, 401), the title, the route's answers, the screen's words, the kept last draw.
- Browser: one test with criteria 1, 2, 3 and 5, beside the existing `conversations.spec.ts`.

### Review panel
`reviewer`; `security-reviewer` (a new route that reads a business's data, polling beside sign-out); `ux-reviewer` (a screen on the full track). Then `verifier`.

### Read first
ADR-042, `chat_state.py`, `src/chat/relay.ts`, `src/conversations/watch.ts`, `business/load.ts` (`loadWaitingCount`), `docs/process/gotchas.md`.

### Questions for the owner
None before the build. New Hebrew goes to the inbox as `wording`.

### Owner approval
Not needed (no `schema`, `security`, `paid` or `owner` tag, scope as in the row).

---

## Build log — written by `builder`

**Built.** `staff_answered` in the list, detail and `other_chats` (one SQL, `chat_state.staff_answered_sql`); order waiting, answered,
rest; the web count route; the badge and tab title; the open inbox drawing itself every 15 s with the last draw kept; "עניתם"; ADR-042 note.

**Decisions and deviations.**
- "One poller": one implementation, two instances (badge 30 s, inbox 15 s), so on the inbox page their two calls may coincide.
- Two keys beyond the brief (`details.next.answered`, `answeredViewer`): the old next step told a viewer an answered chat waits for an answer.
- The "not current" line also shows when the count route fails (no draw then), so a long outage is not silent. Wording: inbox T360-1.
- The banner takes the focus only after the person's own press; before, any change did, which a self-drawn page would set off.
- A focus keeper for moved rows was written, then removed: with it switched off the browser test still passed (React restores focus).
- One existing integration test now sends her "while paused" message after the reply (`age=0`); it was dated 30 s before it.

**Run, on the final code unless said.** `make lint`, `typecheck`, `contract-check` exit 0; `make imports` 27 kept, 0 broken.
`make test`: pytest 7524 passed, 2 skipped; web 5361 passed; ui 279; api-contracts 5.
Integration, five files (inbox, staff delivery, block routes, greeting, receptionist routes): 139 passed. Isolation `-k inbox`: 14 passed.
`make e2e`, `E2E_WORKERS=1 --trace off`: `conversations-waiting` 1 passed (before the unused focus keeper was removed; it also
passed with it switched off); the three older conversation specs 3 passed (final code). Shots in `tasks/evidence/T360/` (5).
Temporary, not committed: a spec that broke the list read, then the chat read, during real draws: line shown, draft and focus kept, 1 passed.

**Not done, known limits.**
- Whole `make integration`, `tenant-isolation` and `e2e` not run here: CI.
- A draw whose business read fails after a good count (layout error) still replaces the screen; the brief names the list and chat only.
- A tab hidden for long may be woken by Chrome only once a minute, so the title can lag past 30 s. Not measured.
- Sign-out stopping the poller is proved by unit tests and the form's mark, not in the browser.
- Each business page now makes one more inbox read (the badge).
- Seen, not changed (older): in English at 1440 a waiting row cuts the number to "•••-…" beside the badge (`inbox-en-1440.png`).

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:

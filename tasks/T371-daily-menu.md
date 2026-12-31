---
id: T371
title: The menu moves between pages without a full reload
group: upgrades
track: full
tags: ui
depends: T360, T366
touches: `apps/web`, `tests`
status: review
lane: project thread
branch: task/T371-daily-menu
pr: 230
done:
waits:
spend:
---
# T371: the menu moves between pages without a full reload

Number 12 of 12 in the order of T360 to T371 (owner, 2026-12-31). The menu's new look landed with T366 (#220); this is the rest. **Full track, not fast as the row
said:** it adds a web route that reads a business's data. No migration, grant, policy, role or API change; if one turns out to be needed, stop.

## Brief (written by the orchestrator)

### Goal
Pressing a page in the menu answers at once: the menu stays, the pressed page is marked, the page's place shows that it is loading, and only the page is fetched.

### In scope
1. **The menu's links** (`app-sidebar.tsx`, every page of `SIDEBAR_ITEMS`) navigate in the browser. A new tab or window (Ctrl, middle press) works as before.
   Pressing the page one is already on loads it whole, as today (an open chat, a chosen day or a tab in the address goes back to the start). No prefetching.
2. **While the next page loads:** the pressed row is the current one, the old page is hidden and skeletons stand in its place with "טוען…" for a screen reader (the
   existing `Loading.label`). On a phone the menu closes and the focus goes to its button.
3. **No loading boundary on the server.** No `loading.tsx` and no `<Suspense>` under `businesses/[id]`: the state is drawn by the browser, so a full load of another
   business's address, an unknown id or a missing entry is still a real 404, and signed out is still a real 307. `route-boundaries.test.ts` stays as it is.
4. **Badges stay current.** The layout is not drawn again on such a move, so after each move the menu asks a new route once,
   `GET /[locale]/businesses/[id]/menu`: `{suggestions, chats, diary}` and nothing else, `no-store`, with the user's own session. Bad id or locale 404; no session 401
   (never a redirect); the API's 404 is 404; the business unreadable 503. One number that cannot be read is null, and the menu keeps its last one. The two counts are
   null for who gets no badge (`canEdit`). A newer draw of the layout wins over an answer still on its way. Sign-out aborts the call (T360's rule, BEFORE_PILOT T086).
   The 30 s poll of who waits stays as it is.

### Out of scope
The menu's look, merging or removing screens, links inside the pages, moving between businesses, faster API reads.

### Acceptance criteria
1. From "סקירה" every other page of the menu opens with no full load: the menu is the same element, the address, the tab's title and the one `aria-current` follow.
2. While the answer is held back, the pressed row is current, the old page is not visible, skeletons and "טוען…" are; both go when the page comes.
3. Pressing the current page loads it whole. Ctrl-press opens a tab and changes nothing here. Back and forward work, and the current row follows.
4. Another user's business, an unknown id and a malformed id answer 404 to a full load of a page under `businesses/<id>`; signed out answers 307.
5. A suggestion added while a page is open shows in the badge after the next move, with no full load; so does our diary's entry when the mode changed.
6. Access lost while a page is open: the next move ends on the not-found page (removed) or on sign-in (session over), with no business's menu around it.
7. The route: 401 with no session, 404 for a stranger's or malformed id, only the three keys in the body, `no-store`; a viewer gets no counts.
8. Phone (375): the press closes the menu, no sideways scroll, the new page is read from its top. Hebrew and English.

### Files likely touched
In `apps/web/src`: `components/{app-sidebar,business-navigation}.tsx`, `conversations/{poller,menu-numbers}.ts`, the business layout, its new `menu/route.ts`;
`tests/e2e/menu-navigation.spec.ts`, `tests/e2e/journey.spec.ts`; `docs/design-system.md` (Sidebar).

### Tests
- Unit, web: the route's answers; the one-time ask (abort, sign-out, bad body); the sidebar's rows while a page loads; the skeleton.
- Browser: criteria 1 to 6 and 8 in one spec.

### Review panel
`reviewer`; `security-reviewer` (a new route that reads a business's data, moves that skip the layout's check); `ux-reviewer` (screen on the full track). Then `verifier`.

### Risks and what to read first
The layout's check does not run on a move, so each page must decide 404 and sign-in itself (they do, through `business/load.ts`). `docs/process/gotchas.md` "Never put a
`loading.tsx`", `business-frame.tsx`, `poller.ts`.

### Questions for the owner
None. No new words.

### Owner approval
Not needed (no `schema`, `security`, `paid` or `owner` tag, scope as in the row). The owner asked for it tonight, 2026-12-31.

---

## Build log (written by the orchestrator, who built it: the brief needed the whole code read; the panel and the verifier are separate agents)

**Built.** `BusinessNavigation` holds the page on its way (a transition around `router.push`); the sidebar's links use it, `PageColumn` hides the old page and draws
`PageLoading`. `menu/route.ts` and `askMenu` keep the badges and the diary's entries current. `onSignOut` came out of `poller.ts` for both callers.

**Decisions.**
- No `loading.tsx`: under `businesses/[id]` it would turn the 404 of a missing entry into a 200, and moving thirteen pages into groups buys nothing more.
- Pressing the current page loads it whole: the same page keeps its state on a move to itself (an open trial chat would stay).
- No prefetch: thirteen links, each a page of several reads.
- The playground did not decide the business's 404 itself (`chat/load.ts`); on a move that would have been its error state. It does now.
- A number that could not be read keeps the last one, for the suggestions too (before: no badge).

**Run.** Web unit tests 5860 passed (before the last small test edits; the changed files again: 219 passed); typecheck, eslint and prettier clean.
`make e2e`: `menu-navigation` 2 passed, `journey` 2 passed. Pictures: `tasks/evidence/T371/`.

**Not done.** The other browser tests, integration and isolation: CI. Not tried on a real phone.

---

## Review — one round

### Code — `reviewer`

### Security — `security-reviewer`

### Screens — `ux-reviewer`

---

## Verification — written by `verifier`

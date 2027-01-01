---
id: T371
title: The menu moves between pages without a full reload
group: upgrades
track: full
tags: ui
depends: T360, T366
touches: `apps/web`, `tests`
status: done
lane: project thread
branch: task/T371-daily-menu
pr: 230
done: 2026-12-31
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
2. While the answer is held back, the pressed row is current at once; after 150 ms (so a fast page does not flash) the old page is not visible, skeletons and "טוען…" are; both go when the page comes.
3. Pressing the current page loads it whole. Ctrl-press opens a tab and changes nothing here. Back and forward to another page of the menu show it as it is now, at the
   reading place it was left, and the current row follows.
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

**Fix pass (review round), 36c75de.** Back and forward to another page of the menu load it whole (Next's memory is as old as the first read); the reading place is kept in the
history entry. A move that ends on sign-in or on the 404 empties that memory. `useStillHere`: a late "draft made" or "chat started" does nothing once the person moved
on. Skeletons after 150 ms, over the old page's place. All three browser tests passed after it, web unit tests in CI.
Seen, left: a read of the sources sent at the very moment of a move gets a 409 from Next and a line in the server's log; the screen that asked is gone and ignores it.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `business-navigation.tsx` | Back after a move shows the page as it was first read, from Next's memory: no chat started since, no interview answers | Start a trial chat, press "פרסום", Back: no chat | fixed in 36c75de |
| C2 | major | `diary-draft-offer.tsx:99` | A draft that is ready after a minute pulls the owner off the page they moved to | Press the offer in the setup, move on, wait | fixed in 36c75de |
| C3 | minor | `playground.tsx:219` | The same for a chat that starts late: the address becomes the playground's | A slow start and a press in the menu | fixed in 36c75de |
| C4 | minor | `app-sidebar.tsx`, `menu/route.ts` | A role changed while the app is open: an old badge stays | An owner made a viewer moves between pages | fixed in 36c75de |
| C5 | minor | `app-sidebar.tsx` | "A newer draw wins" has no test | Remove `draw` from the effect | fixed in 36c75de |
| C6 | nit | about ten pages' comments | They still say the layout has decided 404 and sign-in | Read them | fixed in 36c75de |

Verdict: changes needed (0 blockers, 2 majors). C6 is said once, in the layout. No finding on the pages' own 404 and sign-in, the links, the route, scope.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `business-navigation.tsx` | After lost access or an ended session Back shows earlier pages from the browser's memory, with no request | Removed member: press a page, then Back | fixed in 36c75de |
| S2 | nit | `menu/route.ts` | C4, seen from the route; no access is gained | By reading | fixed in 36c75de |
| S3 | note | `proxy-session.ts` | T086 stays open: a move in flight at sign-out cannot be aborted, as a full load could not | By reading | before pilot |
| S4 | note | the loaders' comments | C6 | By reading | fixed in 36c75de |

Verdict: only S1 to fix. All 17 pages under `businesses/[id]` decide 404 and sign-in themselves; the route is sound.

### Screens — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | major | setup after Back | C1: the intro card again, as if the interview was lost | "מתחילים", "חיוב", Back | fixed in 36c75de |
| U2 | minor | Back on a long page | The reading place is lost | Scroll the settings, move, Back | fixed in 36c75de |
| U3 | minor | a fast page | The skeletons flash for 30 to 60 ms | "שיחת ניסיון", "שיחות" on a local stack | fixed in 36c75de |
| U4 | nit | `app-sidebar.tsx` | Pressing the page one is leaving loads it whole | Hold an answer, press the first page | fixed in 36c75de |
| U5 | nit | the loading state | No `main` while loading; a status line that comes with its text is often not read out | By reading | dropped |
| U6 | note | not covered | A real phone, a real screen reader | | dropped |

Verdict: changes needed (0 blockers, 1 major). U5: the same as the app's other loading states; Next announces the new page's title.

---

## Verification — written by `verifier`

How: a temporary browser spec of the verifier's own (deleted after), `E2E_WORKERS=1 make e2e E2E_ARGS='--trace off zz-verify-t371'`, on 436f993; the output lines are its log.

AC 1: met. All 12 other pages from "סקירה", our diary's three included: `{"sameMenu":true,"noReload":true,"current":1}` each; `document requests during 24 moves 0`; the 12 titles equal a full load's.
AC 2: met. Answer held: at 32 and 72 ms `"current":"פרסום","old":"visible","loader":"0"`; at 372 ms `"old":"hidden","loader":"1","status":"טוען…"`; released: `h1: פרסום {"loaders":0}`.
AC 3: met. Press on the current page: `/details?view=sources -> full load, at /details` (also the diary's date, the overview). Ctrl and middle press: a tab on /billing, here `/publish`, `"noReload":true`. Back: `badge 1`, the suggestion added while away is on the page; Back again `scrollY 600`, current "הגדרות המזכירה"; Forward "מוח עסקי".
AC 4: met. Another user's, unknown and malformed id, all 13 pages: `statuses [404]`. Signed out, real and unknown id: `["307 /sign-in"]`.
AC 5: met. Suggestion and `mode = 'own'` while open, one move: `badge 1 diary entries 3 {"noReload":true}`; back to `google` and one more: `badge 2 diary entries 0`.
AC 6: met. Member removed, then a move (six pages): `h1: הדף לא נמצא navs: 0`. Signed out in another tab, next press: `session over, ends on /sign-in navs: 0`.
AC 7: met. Owner `200 cache-control=no-store {"suggestions":2,"chats":0,"diary":true}`; signed out `401`, no location; stranger's, unknown, malformed id `404`; POST `405`; viewer `{"suggestions":0,"chats":0,"diary":true}`, 0 badges before and after a move. `vitest run menu/route.test.ts menu-numbers`: `Tests 17 passed (17)`.
AC 8: met. 375 px, four pages each in `rtl` and `ltr`: `"menuExpanded":"false"`, focus on the menu button, `"overflow":0` while loading and after, h1 shown; `scrollAfter` 0 to 10 (10 where the page was 10 px down at the press).
Tried besides: a second press before the first page came ends on the second (`/billing`, `loaders 0`); Enter on a link and then "English" keep the page; the menu route answering 503 leaves the badge as it was.

---

## Outcome — written by the orchestrator

- Pull request: #230. The menu of a business moves between its pages in the browser; the frame stays, the pressed page is marked, skeletons stand in for a slow one.
- Back and forward to another page still load whole, on purpose. Links inside the pages are as they were.
- Added to `BEFORE_PILOT.md`: nothing (T086 there already covers a move in flight at sign-out).
- Docs changed: `docs/design-system.md` (Sidebar). A line for `docs/process/gotchas.md` is left out (Guarded): a page under `businesses/[id]` decides 404 and sign-in
  itself, because a move does not run the layout. It stands in the layout's own comment.
- Not tried on a real phone or with a screen reader. No spend, no new words.

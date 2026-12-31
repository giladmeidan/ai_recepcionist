---
id: T360
title: "שיחות" shows how many customers wait for a person: a badge in the sidebar and the browser tab, a list that refreshes itself, and a status that follows the owner's reply
group: upgrades
track: full
tags: ui
depends:
touches: `apps/web`, `apps/api` (channels), `packages/api-contracts`, `tests`
status: done
lane: project thread
branch: task/T360-waiting-customers
pr: 217
done: 2026-12-31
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
- The "not current" line also shows when the count route fails (no draw then); after a 401 it asks to sign in again. Wording: inbox T360-1.
- The banner takes the focus only after the person's own press; before, any change did, which a self-drawn page would set off.
- One existing integration test now sends her "while paused" message after the reply (`age=0`); it was dated 30 s before it.

**Fix pass (review round).** `BusinessFrame` keeps the last good layout through one failed business read (C1); delivery watching asks the
count first; unsent text and its key are held per chat in memory, shown if the box goes (U2, C3); the phone menu button carries the
count (U1); C2, C4, S1 (BroadcastChannel), U3, U4 (the header button wraps), U5 as found. S2, S4: `BEFORE_PILOT.md`. S3: no action.
`tests/e2e/support/chat_api.py` got a test-only "fail this GET once".

**Run.** First pass: `make lint`, `typecheck`, `contract-check` exit 0; `make imports` 27 kept, 0 broken; `make test` pytest 7524 passed,
2 skipped, web 5361, ui 279; integration, five files: 139 passed; isolation `-k inbox`: 14 passed.
After the fixes (web and e2e only): web unit tests 5364 passed; `make typecheck` and `make lint` exit 0.
`make e2e`, `E2E_WORKERS=1 --trace off`: `conversations-waiting` 2 passed; the three older conversation specs 3 passed. Shots in `tasks/evidence/T360/` (5).
A temporary spec measured the list and chat header at 375, 1024, 1440 in `he` and `en`: nothing cut, covered or outside; not committed.

**Not done, known limits.**
- Whole `make integration`, `tenant-isolation` and `e2e` not run here: CI.
- A tab hidden for long may be woken by Chrome only once a minute, so the title can lag past 30 s. Not measured.
- Each business page makes one more inbox read (the badge).

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `businesses/[id]/layout.tsx:47`, `conversations/page.tsx:42`, `conversations-screen.tsx:327` | Criterion 6 fails when the API itself fails for a draw. The layout and the page share one cached `loadBusiness`; on an error the layout returns `HeaderFrame` + `BusinessLoadError` in place of the sidebar and the page, so `ConversationsLive`, what it kept and both pollers unmount. The page's `business.status === "error"` branch can never show. `watchDelivery` also draws every 3 s for up to a minute after a reply with no count asked first (item 5: "before each draw"), so this is not only a small gap after a good count. The build log lists it as a limit; the criterion does not allow it, and no committed test breaks a real draw (only the count route) | Send a reply that stays `queued`, type the next one, make `GET /v1/businesses/{id}` answer 503 for one draw: the inbox becomes "could not load", the draft is gone, and nothing draws again until the person presses retry. Read from the code, not run | fixed in 148f800, e7b9ef2; test 237a563 |
| C2 | minor | `conversations-screen.tsx:187` | The transcript follows only when the number of entries grows. A turn drawn while `running` gets its reply inside the same entry, so `lines` is unchanged and nothing scrolls. Drawing every 15 s makes this common | At the end of a live chat, a draw lands during her turn ("running" bubble); the next draw puts a long reply there: it is below the fold though the person was at the end | fixed in e7b9ef2 |
| C3 | minor | `conversations-screen.tsx:262` (`controls.reply &&`) | A draw nobody pressed can remove the reply box with what is typed in it (item 6). Before, the box stayed and the API's refusal was shown beside the text | Owner types a reply; a second administrator gives the chat back; within 15 s the box and the text are gone, with no word why | fixed in e7b9ef2 |
| C4 | minor | `conversations-screen.tsx:327`, `Conversations.detail.stalled` | The line "the message status no longer updates by itself. Reload the page" is now untrue: the inbox's own draw moves the status every 15 s. The comment above it ("any press, a reload") is stale too | Worker off, send a reply, wait a minute: the line shows; start the worker: the status moves with no reload | fixed in e7b9ef2 |

Verdict: changes needed (0 blockers, 1 major, 3 minor). Read against the code with no finding: the waiting rule, ranks and cursor, the route, the title, and criteria 1 to 5, 7 and 9. Criterion 8 holds for the poller by its unit tests, not in a browser. I ran no test.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `apps/web/src/conversations/poller.ts:64` (`onSubmit`) | Sign-out stops only the pollers of its own tab: `submit` is an event of one document. Every other open tab of a business keeps asking, hidden too, and each ask passes the proxy, which renews the session when under 90 s of the token are left. Such an answer landing after sign-out's sets the cookie again (T086), now with no person acting in that tab. Rare (once per token hour, a call in flight at that moment). Fix: the submit also tells the other tabs (`BroadcastChannel`), and each poller stops on it. | Temporary unit test, two pages with a hanging call, sign-out submitted in the first: aborted is `[true, false]`, wanted `[true, true]`. The late cookie itself was not reproduced here. | fixed in e7b9ef2 |
| S2 | minor | `waiting/route.ts:28`, `business/load.ts:163` | To get one number the API runs the whole inbox statement twice (page and totals, every chat of the business with its costs) and sends a page of rows with message previews to the web server. It is now on timers with no limit per account: an open inbox makes about 14 such reads a minute, a hidden tab 2, and every business page waits for one (2 s at most). Customers make the rows, so a large inbox loads the shared database for every tenant. Fix: a count-only read (waiting contacts only, no page, no cost sums) for the route and the badge. | Temporary integration test, 2500 contacts with one chat of 10 events each: `GET /conversations?filter=paused` took 759 ms on average, against 15 to 30 ms for one contact. | before pilot |
| S3 | note | `conversations-live.tsx:44`, `poller.ts:55` | When access is gone (401 after sign-out in another tab, 404 for a removed member) no draw follows, so the transcript stays on the screen under "could not refresh". Not worse than before (the page was static), and nothing new is read. One draw on 401 or 404 would take it away. | By reading: not ok calls `onFailed` only. | no action |
| S4 | note | `poller.ts:67`, `supabase/config.jsonc:366` | The badge asks in a hidden tab for ever, so a session with an open tab never goes idle. `inactivity_timeout` is commented out today; if the pilot turns it on, an unattended open tab would defeat it. | By reading. | before pilot |

No blocker or major. Checked: every subquery of `staff_answered_sql` is bound to the business and `staff_replies` has select policies for members and the job
role; the list keeps `require_role`; the cursor's rank is 0, 1 or 2 and bound as a parameter; the route checks the id before the session, uses the user's own token,
returns only the number, `no-store`, and logs no id. Run: the route's unit tests (9 passed), `test_another_businesss_reply_answers_nobody_here` and
`test_a_reply_answers_her_until_she_writes_again_or_it_fails` (passed). The temporary tests are deleted.

Verdict: ready

### Screens — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | major | `app-sidebar.tsx:181` (the phone "תפריט" button) | On a phone nothing shows that a customer waits until the menu is opened: the badge is inside the closed menu, and a phone browser shows no tab title. The goal is "from any page the owner sees", and owners are on phones. T362 changes the inbox, not this button. Fix: the count (or a dot) on the menu button while `waitingChats > 0`, with the same screen-reader words in the button's name | 375, `he`, the business's home page, two customers waiting, menu closed: the title is `(2) …`, the screen shows no sign, and the button is named only "תפריט" (run) | fixed in e7b9ef2 |
| U2 | major | `conversations-screen.tsx:263` (`<ReplyBox>` has no `key`) | A half-written reply stays in the box when another customer's chat is opened, and "שליחה" then sends it to her. Older than this diff (`main` has no key either), one line to fix: `key={detail.conversation_id}`, which keeps the draft through self-refresh and gives each chat its own retry key and "sent" or error line | 1440, `he`: type in the chat of •••-4111, press the row "ללא מספר": the header changes and the text is still in the box (run). The form's hidden `conversation` is then the new chat (read in the code; not sent) | fixed in e7b9ef2 |
| U3 | minor | `conversations-parts.tsx:148` | In English a waiting row cuts who is waiting: "•••-…" (51 of 66 px) and "No n…" beside its badge, at 1024, 1280, 1360, 1440 and 1920, chat open or not; at 375 "No number" by 1 px. Hebrew is whole at all these widths. This diff does not make it worse (an answered row loses that badge and is whole). Tiny fix: the row's first line `flex-wrap`, the number `shrink-0` in place of `min-w-0 truncate` | `/en/…/conversations`, 1440. With the fix injected as CSS: nothing cut at 375, 1024 and 1440 in `he` and `en`; the English date goes to a second line, Hebrew looks as before (run) | fixed in f27e71b |
| U4 | minor | `conversations-screen.tsx:192` (chat header) | In English the give-back button covers the status: "Waiting for yo…", "Last activity De…" go under it at 1440, and at 375 the button itself is cut at the card's edge. Older layout; the status word is what this task changes. Likely fix, not tried: give the text column a basis (`basis-48`) so the button wraps under it, and let its words wrap on a phone | `/en/…`, a paused chat open, 1440 and 375 (run) | fixed in e7b9ef2 |
| U5 | minor | `conversations-screen.tsx:362` (the "not current" line) | It sits above a workspace that is already as tall as the window: at 1440x900 the page grows to 932 px, gets a scrollbar and the reply box drops to the bottom edge. At 375, while writing a reply, the line is some 470 px above the screen. It does not say that it retries, and after a 401 it never goes (polling has stopped) with no word to sign in or reload. Fix: draw it in the chat panel or keep the page's height; on 401 say to reload | Answer the count route 503: see the page height and, on a phone, scroll to the reply box. Answer it 401 once, then well: the line is still there 35 s later (run) | fixed in e7b9ef2 |
| U6 | note | `messages/he.json` (`waitingChats`, `staff_answered`) | For the owner, wording: the new "שיחה אחת ממתינה לכם" and "עניתם" are plural beside "ממתינה לך" and "ממתינות לך" on the same screen, and "עניתם" says "you" also when a colleague answered | Sidebar (screen reader), list row and filter in `he` | asked in T360-1 |

Verdict: changes needed (0 blockers, 2 major, 3 minor, 1 note). Looked at in a real browser, `he` and `en`, 375 and 1440 (a temporary spec, 1 passed, deleted; pictures not committed). No finding: the badge's words
(link named "שיחות שתי שיחות ממתינות לכם"), "עניתם" / "You replied" in row, header, details and the phone dialog, the filter's empty state after the last reply, the focus going to the banner after one's own give-back.
C3 seen too: with another tab's give-back the box and the typed text go and the focus falls to the page (the "given back" banner does show).

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

Verifier, 2026-12-31, cloud machine, code of 163d8b4 (the same code as 9fa498b; only this file differs). Own temporary spec `zz-verify-t360.spec.ts`
(deleted), real Chromium, signed webhooks, the scripted receptionist and the fake messaging port; no model call:
`E2E_WORKERS=1 make e2e E2E_ARGS="--trace off zz-verify-t360.spec.ts -g '<V1..V7>'"`. Last runs: V1, V3 to V6 `5 passed (8.8m)`; V7 `1 passed`; V2 passed in the run before.
The lines below are its `console.log` output. Three earlier attempts failed on mistakes in the temporary spec (a closed fold, a wrong URL, a wrong way to find the API's process).

AC 1: met. The diary page open and untouched, she asks for a person by webhook.
`AC1 badge 1 after 27.1s from webhook send; title now: (1) יומן – AI Business OS`

AC 2: met. Reply typed and sent on the screen; then, with two waiting, one answered and given back with the button.
`AC2 after 0.3s row: •••-0001 ... | header: עניתם | details answered: עניתםהמזכירה מושהית בשיחה הזאת | badge count 0 | ... | banner paused 1 | give back button 1`
`AC2 two waiting, one answered: badge 1 filter 1` / `AC2 gave back: paused banner 0 badge 1`

AC 3: met. She writes again; then a second reply, and Meta's own `failed` status for it posted to the webhook; then blocked on the screen, and she writes once more.
`AC3 she writes again: row waits after 15.3s` / `AC3 badge 1 after 15.3s title (1) שיחות – AI Business OS filter 1`
`AC3 db after webhook: failed` / `AC3 failed delivery: row waits, badge 1, filter 1 after 13.5s header: ממתינה לך`
`AC3 blocked, wrote again, 34s later: badge count 0 ... api totals {"contacts":3,"waiting":0,"unanswered":0,"blocked":1} paused rows 0`

AC 4: met. 40 customers (27 waiting, 8 answered and oldest, 5 other and newest), pages of 25 over the API and on the screen.
`AC4 all page 1: 25 rows WWWWWWWWWWWWWWWWWWWWWWWWW` / `AC4 all page 2: 15 rows WWAAAAAAAAooooo` / `AC4 all: pages 2 rows 40 unique 40 totals.waiting 27 ranks ordered true`
`AC4 screen: tab count 27 page1 25 page2 2 distinct 27`
`uv run --locked pytest tests/integration/test_conversations_inbox.py -q -k '...'` (pages of one row, reply, blocked, other business): `4 passed, 40 deselected`

AC 5: met. A chat open, a half-written reply with the caret at 3, a search, the transcript scrolled up; a new customer writes.
`AC5 new row after 11.5s rows 2->3; draft= חצי תשובה search= 0 focused= true caret= 3 scrollTop= 50`

AC 6: met. One list read answered 503; then, apart from that, the e2e API process frozen (SIGSTOP) for over 40 s and released.
`AC6 one list read 503, after 15.1s | line: "לא הצלחנו לעדכן. מוצג מה שנטען בפעם האחרונה, ונמשיך לנסות." | rows 1 | draft "חצי משפט" | badge 1`
`AC6 next good draw, after 14.9s | line: "" | rows 1 | draft "חצי משפט" | badge 1`
`AC6 API still frozen 20s later | line: "לא הצלחנו לעדכן. ..." | rows 1 | draft "חצי משפט" | badge 1` / `AC6 API back, line gone after 2.3s | line: "" | rows 1 | draft "חצי משפט" | badge 1`

AC 7: met. GET on the route (Hebrew has no prefix; `/he/...` is answered 307 to the unprefixed address for any path, by the locale middleware).
`owner he|en -> 200 cache-control= no-store body= {"waiting":1}`
`no session he|en -> 401 {"error":{"code":"unauthenticated"}}` / `forged cookie -> 401`
`stranger -> 404` / `unknown uuid -> 404` / `malformed id -> 404 {"error":{"code":"not_found"}}` (`/fr/...` also 404)
`viewer -> 200 {"waiting":1}` / `viewer home: badges 0 title סקירה – AI Business OS badge asks in 33s 0` / `viewer inbox: drew itself; badges 0` (the operator the same)

AC 8: met. Two tabs, every count call held, sign-out pressed in the first; 45 s watched.
`AC8 tab1 abort at 54 ms from press` / `AC8 tab2 start at -6 ms from press` / `AC8 tab2 abort at 56 ms from press`
`AC8 calls started after the press in 45s: 0` / `AC8 auth cookies left: 0`

AC 9: met. Home, diary, list and an open chat (one customer with no number and a very long word) in `he` and `en` at 375 and 1440: all 16 `overflow 0`, `rtl`/`ltr` as expected.
`AC9 he menu button accessible: - button "תפריט שתי שיחות ממתינות לכם"` / `AC9 en menu button accessible: - button "Menu 2 conversations are waiting for you"` / `open menu badge 2, overflow 0` (both)

Also tried: the block question left open through a draw stayed open with its reason chosen; a reply sent from a second tab showed on the first (`answered and badge 1 after 14.6s`);
browser Back from the inbox kept one `(2) ` before the title; page 2 of the list stayed page 2 through its own draw.
Review fixes: one box per chat, at 1440 and 375 (type in the first, open the second, come back after a draw, send from the second):
`other chat's box: ""` / `back on first after a draw: "רק לראשונה 375"` / `stored: ... רק לשנייה 375 -> 0002`. The closed phone menu button's count is under AC 9.
Not measured: the badge in a tab hidden for a long time (the browser may slow it), a real phone, real Meta.

Definition of done: CI on pull request 217 (head 9fa498b) is **red**: `verify` failed because `gate (integration-setup)` could not start its database
(`failed to bind host port for 0.0.0.0:54322 ... address already in use`), no test ran there; the other nine gates passed. Re-run it. The branch is also behind `main`, and 163d8b4 is not pushed.

---

## Outcome — written by the orchestrator

- Pull request: #217. No model calls, no migration. All blockers and majors are closed; all nine criteria were tried on the running app.
- Added to `BEFORE_PILOT.md`: a count-only read for the badge, and what the polling does to an inactivity timeout (S2, S4).
- Accepted: the web app's poll intervals are constants in `src/conversations/constants.ts`, as its other limits are; there is no per-screen setting to use.
- Hebrew for the owner to read: `tasks/inbox/T360-1`.
- Not measured: a tab hidden for a long time, a real phone, the real WhatsApp.

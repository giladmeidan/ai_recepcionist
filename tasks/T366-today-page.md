---
id: T366
title: "סקירה" is the owner's dashboard: is she live, who waits, today's bookings, and the last 7 days in four numbers; with the new menu of T371
group: upgrades
track: full
tags: ui, security
depends: T360
touches: `apps/web`, `apps/api` (channels, tools: reads), `packages/api-contracts`, `tests`
status: done
lane: project thread
branch: task/T366-today-page
pr: 220
done: 2026-12-31
waits:
spend:
---
# T366: "סקירה" as a dashboard

## Brief (written by the orchestrator)

### Goal
One page answers, in this order: is she working, what waits for me, what is today, how did the last 7 days go. Useful and easy to understand
(owner, 2026-12-31: "this week numbers can be great. think of it as kind of dashboard"). Number 7 of T360 to T371.
Full track, not fast as the row said: step 2 adds a route that reads customers' data. It needs neither T351, T352 nor T365:
what she books in our own diary (T352) also gets a `bookings` row, so the count will include it.

### In scope
**Step 1, web only, from reads that exist**
1. **Header**: "סקירה · name", today's date by the business's clock.
2. **Status card** from one pure function: live only when a version is published AND WhatsApp is `connected` (or the local simulator is active, and then the
   chip says simulator). Otherwise the title names the first thing missing (not published, WhatsApp not connected, WhatsApp needs reconnecting) with one link.
   Chips: WhatsApp, the calendar (Google: connected, needs reconnecting, not connected; or our diary), the live version. A read that failed never says "live"
   nor "missing": it says it could not check.
3. **"מה מחכה לכם"**: up to 3 waiting customers (`readInbox`, filter `paused`; last 4 digits, words or kind of the last message, how long ago), each opening her
   chat, and "all N" when there are more; suggestions waiting; unpublished changes, by T363's rule `nothingWaits` (its file, once it is on `main`; no second
   rule). The last two for owner and administrator. Nothing waits: one calm line. Unreadable: its own line, never "nothing waits".
4. **The setup card** stays first until the setup is READY and a version was published; then it goes. Time zone, category and role become one quiet line at the foot. The list
   "ניהול העסק" goes: the sidebar has the same links.
5. **Kept current**: drawn again while visible, with T360's poller, so the page never contradicts the sidebar's badge.

**Step 2, the new read (after the owner's yes)**
6. `GET /v1/businesses/{id}/overview`, any member (as the inbox), the user's own session, `BUSINESS_RESPONSES`. Read only. No phone number, no message text.
   - `week`: 7 local days with today last: `days[{day, customers}]`, and `customers` (distinct contacts with an answerable inbound message), `bookings` (`created_at` in
     the window, WhatsApp chats, not simulated), `handoffs` (distinct chats with a handoff not `owner_took_over`), `unanswered` (replies with outcome `unknown`).
   - `previous`: the four counts of the same stretch 7 days earlier, ending at the same time of day; null when her first WhatsApp chat is later than its start.
   - `today`: bookings that start today by the business's clock (time, service, customer's name, chat id), at most 50 with a `total`; `tomorrow`: a count.
   - Blocked contacts count in none but `bookings`/`today`. An injected clock, the business's zone, right on a day the clocks change.
7. **"התורים היום"**: with our diary, its booked appointments of today (the existing read); with Google, `today`, saying it holds only what she booked and
   that a change made in Google is not seen, with a link to Google Calendar. Empty: one line, and tomorrow's count.
8. **"7 הימים האחרונים"**: four tiles: the number (big), the change in per cent beside it, "לעומת N בשבוע שלפני", a plain meaning.
   The per cent (owner, 2026-12-31: "show metrics in percentages of growth") is one pure function: whole, signed, only when the week before had at least 5 (one
   constant); else only the two numbers. Its colour and arrow follow what is good for the owner: customers and bookings up is good, `unanswered` up is not,
   `handoffs` and no change stay neutral; said in words too, never by colour alone, "שאלות בלי תשובה" linked to the inbox filter;
   bars of customers per day with their values in words for a screen reader. Not drawn before a first publish; after it with no chat yet, one line and no zeros.

**Step 3, the new menu (T371's look; owner, 2026-12-31: "great. add it to the mission of the daashboard. lets squash it into")**
9. `sidebar-items.tsx` and `app-sidebar.tsx` as drawn in `tasks/evidence/T366/menu-drawing.png` (right side). Computer: the business box holds "כל העסקים" under a hairline;
   סקירה, שיחות, יומן with icons and no heading; "המזכירה" (הגדרות המזכירה, שיחת ניסיון, סימולציה, פרסום) and "העסק" (סוכן הקמה, מוח עסקי, צוות, הגדרת התורים, חיבורים,
   חיוב) under quiet headings, no icons, 32 px rows; at the foot under a hairline the account, the language and sign-out, a line and an icon each. Phone: the business line ends
   with "כל העסקים", the two groups in two columns, 44 px rows, the foot in one row. Every page stays visible, nothing folds. Badges, `aria-current`, the scrim, Escape
   and focus, the title count and sign-out's stop of the pollers stay. T371 keeps the rest of its row: moving between pages without a full reload.

### Out of scope
Income, cancellations made in Google, longer periods, costs, a go-live checklist (T365), moving between pages without a full reload (T371), any migration, grant, policy, prompt or model call.

### Acceptance criteria
1. A salon that is live reads "פעילה"; with WhatsApp unconnected, needing a reconnect, or no version, it does not, and the link leads to the fix.
2. A customer asks for a person: with the page open and untouched she appears within 65 s; after a reply she is gone. The number agrees with "שיחות".
3. Each week number equals what the rows in the database give, on both sides of a local midnight, on a clock-change day, and leaves out playground, simulation and
   blocked contacts; `owner_took_over` is no handoff.
4. Google salon: today's list is what she booked for today, not yesterday or tomorrow; our diary: every booked appointment, no cancelled one.
5. A new business sees the setup step first and no zeros. A salon with no chats or bookings yet reads well.
6. Any one read failing leaves the rest of the page, and its own card says so.
7. Route: 401 without a session; 404 for a stranger, an unknown and a malformed id; another business's rows never count; no phone or message text in the body or a log.
8. A viewer sees the page without suggestions or publish rows.
10. The menu: same pages, same badges, same keyboard and focus as before, in the drawn order, in Hebrew and English; at 390x844 the open menu needs no scrolling.
9. Hebrew and English, 375, 1024 and 1440 px, no sideways scroll, keyboard, one `h1`.

### Files likely touched
`apps/web/src/components/business-dashboard.tsx` and new `overview-*` parts, `src/business/{load,overview}.ts`, `src/api/overview.ts`, the business `page.tsx`,
`messages/{he,en}.json` (`Dashboard` only); `apps/api/.../channels/{overview_reads,inbox_routes}.py`, `tools/inbox_reads.py`; `packages/api-contracts`;
`tests/integration/test_overview.py`, tenant isolation, `tests/e2e/overview.spec.ts`; `docs/design/README.md` row 8, `docs/architecture/overview.md` section 3 if a
read is added. **Not touched:** the publish screens, `draft-banner.tsx`, details pages (T363).

### Tests
Integration for criteria 3, 4 and 7; web unit for the status and per cent functions (0, 4, 5, equal, down, each tile's good direction), each card's states and the failed reads; one browser test for 1, 2 and 5.

### Review panel
`reviewer`; `security-reviewer` (a new read of customers' data); `qa-reviewer` (tag `security`); `ux-reviewer` (a screen). Then `verifier`.

### Read first
ADR-042, `inbox_reads.py`, `tools/inbox_reads.py`, `business/load.ts`, `src/conversations/{poller,load}.ts`, `conversations-live.tsx`, `docs/design-system.md`,
`.claude/rules/{web,api}.md`, gotchas. The look: the drawings shown to the owner, `/mnt/project-files/T366/plan-{desktop,phone}-he.png`.

### Owner approval
Needed for the new read (a route that reads customers' data). Shown 2026-12-31 as a picture and a card (goal, numbers, the read, who sees it). **Given 2026-12-31**, typed in the
project chat and attached to the thread: "looks good. show metrcis in percentages of growth . looks good in the eys of the owner".

## Build log

API half (scope item 6), 2026-12-31. `GET /v1/businesses/{id}/overview`: `channels/overview_reads.py`, four reads in `tools/inbox_reads.py`, contracts regenerated.
- Added `has_chats` (not in the listed shape): without it the screen cannot tell "no chat yet" from a quiet fortnight (item 8).
- A malformed id is 404 here (criterion 7); other business routes answer 422. The contract still says `format: uuid`.
- The week ends at the end of today, not at `now` (same rows; a database clock ahead of the API's hides nothing).
- Outside "Files likely touched": `tools/__init__.py` (exports), one line in `tasks/BEFORE_PILOT.md` (indexes).
- `test_overview.py` 9 passed (all 404 before the route); `test_isolation_matrix.py` 1290 passed; openapi, errors, limits, user-route and boundary unit tests passed; lint, typecheck, mypy on both test dirs, imports (27 kept), contract-check in sync.
- Not run here: the whole stages, e2e. No migration, setting or model call.

Web half (items 1 to 5, 7 to 9), 2026-12-31. Rules `business/overview.ts`; reads `business/overview-load.ts`; cards `components/overview-*`; menu `sidebar-items.tsx`, `app-sidebar.tsx`.
- The badge and the card of who waits share one inbox read. The page redraws every 45 s with T360's poller. `publish-state.ts` is T363's, unchanged.
- `loadReadiness` removed (no user left). Loaders are not in `load.ts`, which T363 edits.
- Deviations from the drawings: a Google booking shows its start only (the read holds no end); the Google footer says a change made there is not seen; the per cent sits beside each number.
- Menu: the account icon is `TeamIcon` (a person); `SubmitButton` gained `startIcon`; on a phone the foot has no icons, as drawn.
- Changed to fit: the account-entry test helper (an icon before the name), the approved-copy test (two new group names for the old one), order or text checks in `journey`, `receptionist-settings` and `overview` specs.
- Review fixes: the calendar is `BrainView.calendar` (the integrations read is gone; the demo calendar has its own chip); the version read waits 5 s here; the time passed sits on the number's line (room for 2 lines of message); once published the status card is first.
- Left as is: on the demo or no calendar a day of over 6 bookings has no link to the rest; a message of exactly 120 characters also gets an ellipsis (the API does not say it cut); the badge (30 s) can lead the card (45 s).
- Outside "Files likely touched": `conversations/constants.ts`, `tests/e2e/support/admin-sql.ts` (`connectCalendar`), `tasks/BEFORE_PILOT.md`.
- After the fixes: lint, typecheck, imports (27 kept) green; web unit 5745 passed; `test_overview.py` 12 passed; browser specs journey (2) and overview (1) passed. Each mutation of Q1 to Q7 went red. Whole stages of e2e and integration not run.
- Pictures `tasks/evidence/T366/` (invented data): `{live,new}-he-{1440,375}.png`, `menu-phone-he-390.png`. The Hebrew is a draft for the owner.

---

## Review — one round

On c2f573c (CI green there). Statuses are filled after the fix pass.

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `overview.ts` `calendarState`, `overview-today.tsx` | With no Google connection the page says she cannot book, false with the demo calendar (`make start`); a stored connection on a machine with no key reads "connected". `BrainView.calendar` has the real answer | Demo salon, no Google, book through the simulator: the booking is listed above "cannot book" | fixed in de7edb2 |
| C2 | minor | `overview-setup.tsx` | After a publish a failed setup read makes an unfinished setup's card vanish with no word | `readSession` fails on one redraw | fixed in de7edb2 |
| C3 | minor | `overview-load.ts` `TIMEOUT_MS` | "The longest wait" is 8 s (`loadLiveVersion` has no timeout), not 5 | `/snapshots/live` hangs | fixed in de7edb2 |
| C4 | minor | `docs/design/README.md:203`, `:322` | Two lines describe the old menu | Compare with `sidebar-items.tsx` | fixed in 6c6fccf |

Verdict: changes needed.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `overview-refresh.tsx`, `overview_reads.py` | Each visible tab draws about 12 reads every 30 s; two of them grow with history and the pool of 15 is shared by all businesses | 250,000 messages: `/overview` 418 to 678 ms; 4 draws at once gave 503s | fixed in 05f8de3 |
| S2 | note | `overview-refresh.tsx:41` | After a 401 or 404 names stay on the screen (as T360 S3) | By reading | no action |
| S3 | note | `overview-refresh.tsx:39` | A draw in flight at sign-out is not aborted (T086, very unlikely) | By reading | no action |

RLS alone, tried as another owner on every read, gave nothing. The route shows no role anything it could not read before. Verdict: ready.

### Tests — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | `test_overview.py` | Playground and simulation left out of `handoffs` and `unanswered` is not proven: the blocked contact in the test hides it | Remove the channel filter: 9 of 9 pass | fixed in 974d2a1 |
| Q2 | major | `test_overview.py` | The `business_id` filters are not proven for one owner of two businesses | `or true` in the filters: 9 of 9 pass | fixed in 974d2a1 |
| Q3 | major | `overview-load.ts`, `dashboard.test.tsx` | Which days the loader asks our diary for is not tested | Ask for yesterday, or use the UTC day: all pass | fixed in de7edb2 |
| Q4 | major | `overview-load.ts` | Unpublished changes and suggestions are not tested from the reads to the page | Always `false` or 0: all pass | fixed in de7edb2 |
| Q5 | minor | `test_overview.py` | Blocked contacts in the week before are not tested | Pass `[]`: all pass | fixed in 974d2a1 |
| Q6 | minor | `overview-refresh.tsx` | The "not current" and signed-out lines have no test | Never set them: all pass | fixed in b9a772d |
| Q7 | minor | `overview-load.ts` | The number may be the page's rows instead of the total | `rows.length`: all pass | fixed in de7edb2 |

Verdict: changes needed.

### Screens — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | minor | `overview-today.tsx` | A name in the other direction jumps to the far edge of its column | A Latin service name in Hebrew at 375 | fixed in de7edb2 |
| U2 | minor | `overview-waiting.tsx` | A long message takes 5 to 6 lines on a phone, and a cut one looks whole | A 170-character message | fixed in de7edb2 |
| U3 | minor | `app-sidebar.tsx` | On a 375x667 phone the menu's foot is below the fold with no sign of it | Open the menu there | fixed in b9a772d |
| U4 | minor | `overview.ts` | Our diary's day is not capped, so the numbers end up many screens down | 20 appointments today | fixed in de7edb2 |
| U5 | minor | `overview-week.tsx` | The tile's link is a 16 px target | Measure it at 375 | fixed in de7edb2 |
| U6 | note | `overview-waiting.tsx` | "לפני דקה (1)", "לפני שעתיים (2)" read wrong | A wait of one minute | fixed in de7edb2 |
| U7 | note | `overview-setup.tsx` | A live salon whose setup never started opens with "the setup is not finished" above "she is live" | Publish without the setup agent | fixed in de7edb2 |
| U8 | note | tile link | The tile counts 7 days, its link opens a list of all time | Follow it | fixed in de7edb2 |

Verdict: ready.

## Verification (written by the verifier, on 2fc4561, the real app in Chromium and the local stack)

`test_overview.py` 12 passed; six web unit files 552 passed; `overview.spec.ts` 1 passed.

AC 1: met. Not published, not connected, needs reconnect and connected in the browser test; by hand "וואטסאפ לא מחובר" leads to the connections, then "פעילה".
AC 2: met. Browser test: the untouched page shows the customer within 65 s, gone after the reply. By hand: 4 waiting, badge 4, inbox 4.
AC 3: met. Seeded rows on both sides of midnight: own SQL, the route and the tiles agree (8, 6, 6, 2 and 5, 5, 3, 6). Clock-change days: integration tests.
AC 4: met. Google: 00:00, 14:30 and 23:59 today, neither yesterday's 23:59 nor the day after. Our diary: 3 booked, the cancelled one absent.
AC 5: met. A new salon: the setup first, no zeros. A published one with no chats: a sentence in each card.
AC 6: met. Each of ten reads answered 500 in turn: page 200, one `h1`, the card concerned says so, the rest stays.
AC 7: met. Integration tests for 401, the 404s, another business, and no phone or text in body or log; the live body had none.
AC 8: met. As viewer and as operator: waiting customers, no suggestions or publish rows.
AC 9: met. Hebrew and English at 375, 1024 and 1440: no sideways scroll, one `h1`, Tab in the order seen with a visible focus.
AC 10: met. Drawn order in both languages, badges 4 and 2, Escape and focus as before, nothing hidden at 390x844.

Seen, left as is: if only the live-version read fails for a salon published without the setup agent, the setup card shows until the next refresh.

## Outcome

- "סקירה" is the dashboard, and the menu has T371's look (version A). Pull request 220. No migration, no model call, spend 0.
- Left for later: the line in `tasks/BEFORE_PILOT.md` (indexes, timer, pool); moving between pages without a full reload stays in T371.
- The page cannot count income, and does not see a change made in Google Calendar; it says the second.
- The Hebrew is a draft (inbox T366-1). Tried in Chromium at phone sizes, not on a real phone.

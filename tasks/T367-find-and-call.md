---
id: T367
title: Find a customer in "שיחות" by name or number across all chats, and call with one tap
group: upgrades
track: full
tags: security, ui
depends: T362
touches: `apps/api` (channels, tools, audit), `packages/api-contracts`, `apps/web`, `tests`
status: done
lane: project thread
branch: task/T367-find-and-call
pr: 232
done: 2027-01-01
waits:
spend: 0
---
# T367: find a customer and call them

Number 8 of 12 in the order of T360 to T371 (owner, 2026-12-31). **Full track:** it opens a customer's full number, which the list and the chat mask today.
No migration, grant or policy changes; if one turns out to be needed, stop and ask.

## Brief (written by the orchestrator)

### Goal
The owner finds yesterday's customer in seconds, whatever page of "שיחות" she is on, and calls her back.

### Decided here
- **The name** is the newest one she gave, over her bookings (never a simulated one), messages taken and leads: her words, not a verified name.
- **Managers** are owner and administrator (T367-1). Everyone else keeps the last four digits.
- **Search is for one tab at a time**, so a blocked customer is found only under "חסומים" (ADR-043, the owner's Q2).

### In scope
1. **Name.** `InboxRow` and `InboxDetail` gain `customer_name` (null: none given). The row shows it beside the masked number; so do the chat's header and the phone's top bar.
   The tools' tables are read only through `tools/inbox_reads.py`.
2. **Search, API.** `POST /v1/businesses/{id}/conversations/search`, body `{query, filter, cursor}`, answers an `InboxPage` in the list's own order and cursor; `totals` stay
   the unfiltered counts. `query` is trimmed, 1 to 100 characters, bound as a value and compared as plain text (`%` and `_` mean themselves). Any member. A POST, so
   that the words reach no address and no access log. It matches any of:
   - a name she gave, any of them, case-insensitive, part of a word is enough;
   - the words of her last message (as the box does today, now over every customer);
   - digits, when `query` is only digits, spaces, `+`, `-`, `(`, `)`. For managers: any run of digits in her WhatsApp number or in a number she left, typed as `050...`, `+972...` or
     `972...`. For everyone else: at most four digits, against the last four only; five or more match no number.
3. **Search, web.** The box asks a route `POST /[locale]/businesses/[id]/conversations/search` (the user's own session, `no-store`; 401 with no session, never a redirect) after a
   short pause in typing. One question at a time: a newer one aborts the older. The words are never in the page's address. While something is typed the list is the
   answer, with "more" for the next page, and T360's redraw asks again. Searching, nothing found and could not search each have their words. Clearing brings the list back.
4. **Full number, API.** `POST /v1/businesses/{id}/conversations/{chat}/phone` answers `{phone}` with `no-store`, managers only (403), 404 as the other routes (stranger, another
   business, playground, simulation) and 404 `no_phone` for a customer with no number. Each success writes one `contact.phone_viewed` audit event in the same transaction: ids only.
5. **Full number, web.** In "פרטי שיחה" and the chat's header, managers get "הצגת המספר"; it becomes the number as a `tel:` link (`PhoneLink`). It is held in the screen's memory
   only and goes when another chat is opened. A failure says so and can be tried again. Others see no button.
6. **Numbers she left** in a message or a lead: `MessageTakenView` and `LeadView` gain `phone_last4`, and `phone` is null unless the reader is a manager. Managers see a `tel:` link.
7. A dated note in ADR-042, and "Who may read chats" in `BEFORE_PILOT.md` says what is decided and what is still open.

### Out of scope
A customer list or notes; search in whole conversations; the diary's own numbers (T349); who may read chats at all; calls through the app; hiding a number a person typed
inside free text (a chat line, a message's text, a handoff's summary): those are read as written.

### Acceptance criteria
1. With more customers than one page holds, one who is not on the first page is found by part of her name, by her last four digits and, for a manager, by `050...` and `+972...`.
2. No list, search or chat response holds a full WhatsApp number, for any role (checked on the raw body).
3. The phone route: owner and administrator 200 with one audit event holding no digit of the number; operator and viewer 403; stranger and another business 404; none writes an event.
4. For an operator and a viewer, a search of five or more digits of a real number finds nobody by number, and the numbers she left are null in the raw body.
5. A search never returns another business's customer; `%`, `_`, a quote and a 100-character query are safe; 101 characters or only spaces is 422.
6. A blocked customer is found under "חסומים" and in no other tab. Pages of a search have no repeat and no gap.
7. The words typed and the number are in no page address and no log line of the API or the web server.
8. On the screen: a row shows the name; two taps from an open chat reach a `tel:` link; opening another chat hides the number. A viewer sees no button.
9. A half-typed search, its answer and the focus survive T360's redraw, and opening a chat and coming back on a phone.
10. Hebrew and English, 375 and 1440 px: no sideways scroll; "nothing found", "could not search" and "no number" are drawn; a long name is cut, not the number.
11. With 2,000 customers of one business in a local database, a search answers in under 1 second; the time is in the build log. Slower: stop, an index is a migration.

### Files likely touched
`modules/channels/{inbox_reads,inbox_routes}.py` and a new `phone_reveal.py`, `modules/tools/inbox_reads.py`, `modules/audit/service.py` (one action), `packages/api-contracts/`; in
`apps/web`: `src/api/conversations.ts`, `src/conversations/`, `components/conversations-*.tsx`, the new `conversations/search/route.ts`, `messages/{he,en}.json`;
`tests/integration/`, `tests/tenant-isolation/test_isolation_matrix.py`, `tests/e2e/`; ADR-042, `docs/design/README.md`, `tasks/BEFORE_PILOT.md`.

### Steps
A. API: name, search, phone, masking, contract. B. Web: search and name. C. Web: the number and the call.

### Tests
- Integration, on the database: criteria 1 to 6 for all four roles and a stranger; the audit row; the newest name among several; a simulated booking's name never shown.
- Unit: the digit forms, with no database; the web route's answers; the search's timing (pause, abort, redraw) with fake timers; the screen by role.
- Logs: criterion 7 on captured API and web log lines.
- Browser: one test, find a customer beyond page one, open her, show the number, read the `tel:` address (nothing is dialled).

### Review panel
`reviewer`; `security-reviewer` (customer numbers by role, a search that must not leak them); `qa-reviewer` (tag `security`); `ux-reviewer` (screens). Then `verifier`.

### Read first
ADR-042, ADR-043, ADR-020, `inbox_reads.py`, `block_actions.py` (the audit pattern), `conversations-live.tsx`, `conversations/{keep,phone,poller}.ts`, `docs/process/gotchas.md`.

### Questions for the owner
T367-1 (one card: build, roles, record, numbers left, merge). New Hebrew goes to the inbox as `wording`.

### Owner approval
Needed (`security`, and full numbers are opened to managers). Asked 2026-12-31 in this task's thread. Given on: 2026-12-31, 22:11 UTC, typed in the thread: "Yes all approved" (T367-1, everything as recommended, the merge included)

## Build log
**Step A, the API (2027-01-01).** Built: `customer_name` on row and chat; `POST .../conversations/search`; `POST .../{chat}/phone`
with `contact.phone_viewed` (target: the chat) and error `no_phone`; left numbers as `phone` or null plus `phone_last4`. No migration.
- **To judge:** a left number equal to her WhatsApp number is null even to a manager (criterion 2 against item 6: on WhatsApp the
  tools always store her own number, so item 6 read alone would send it in the chat and skip the record). Step C shows her digits there.
- Non-managers' four digits are matched against the last four of her number and of numbers she left. A booking's phone is not searched.
- Criterion 11: 2,000 contacts, 6,000 chats, 20,000 messages, 6,000 bookings: medians 540 to 780 ms (plain list 801 ms), worst
  single call 1,054 ms. One-off script on this cloud machine, not committed.
- Web: only what typecheck and its tests needed (`no_phone` in `REFUSAL_OF`, fixtures). Screens are steps B and C.
- Results: new integration file 29 passed; inbox, block, overview, audit integration 132 passed; isolation matrix 1336 passed;
  `make lint`, `typecheck`, `imports` (27 kept), `contract-check`, `mypy tests/integration tests/tenant-isolation` clean.
**Steps B and C, the web (2027-01-01).** Built: the search box asks `POST .../conversations/search` (this page's route: same origin,
own session, `no-store`) over every customer of the tab; the newest name in row, header and phone bar; "הצגת המספר" (header and
"פרטי שיחה") becomes a `tel:` link; left numbers call, or show four digits. Timing and the number's holding are React-free modules.
- `rowMatches` and its test are gone with the page-only search. Markup assertions in the screen test follow the new name span.
- Outside "Files likely touched": `chat/relay.ts` (`readBody` exported), the design doc's "שיחות as built", inbox T367-2 (wording).
- The number is a server action called directly, not `useActionState`: a navigation leaves a discarded action unsettled for good,
  which would jam a form's state. No answer in 10 s is a failure the person can retry.
- Not done: "could not search" is proved on the markup and with fake timers, not in a browser, and has no screenshot.
- Results (cloud machine): `make lint`, `typecheck`, `imports`, `contract-check` pass; `test` 8139 passed, 2 skipped (web 6045);
  `integration` 4260 passed, 10 skipped; `tenant-isolation` 2293 passed; `e2e` 134 passed, 5 skipped. Screenshots: `evidence/T367/`.
- **Review fix pass:** Q1, Q2, R1, R2, R4, U1, U2, U3, S1, S2 done; R3, U4, Q3, Q4 left. Re-run: `lint`, `typecheck`, `imports`,
  `contract-check`, mypy on integration pass; search, inbox and channels tests 148 passed; web 6060; conversations e2e 7 passed.

---

## Review — one round

### Code (`reviewer`)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | minor | `conversations/view.ts` `namesGiven`, `conversations-details.tsx` ("שמות") | The new name is the customer's over all her chats, but the details' names come from this chat's messages and leads (only bookings are hers everywhere). For a returning customer the header says her name and "פרטי שיחה" beside it says "הלקוח לא מסר שם." | Run: a message taken as "נועה" in an older chat, then open her newest: `customer_name` "נועה", `messages_taken`, `leads` and `bookings` empty, so `noNames` is drawn. Fix: put `detail.customer_name` first in `namesGiven`. | fixed in f60c28a |
| R2 | minor | `conversations/search.ts:152` (`type`, `if (stopped) return`) | After sign-out is pressed in another tab the searcher is stopped but says nothing: new words keep the older words' rows and count; a question cut off in flight says "מחפשים…" for good. | Run on the module: answer for "dana", the sign-out event, type "noa", 600 ms: the state is still `found`, `query: "dana"`, her row. Fix: when stopped by sign-out, put `signedOut` with no rows. | fixed in 4937328 |
| R3 | minor | `conversations-screen.tsx` (`rows={page.rows}`, twice), `view.ts` `countsOf` | A customer found beyond the page, which is what the search is for, is not in `page.rows`, so her details fall back to this chat's counts: unanswered always 0, handoffs and failures of this chat only. The row just pressed shows the true ones. | By reading: find a customer beyond page one who has a question without an answer and open her: the row says it, the details do not. Fix: hand the details the found row too. | dropped |
| R4 | minor | `inbox_reads.py:362` (`number_terms`) | Two common ways to write a number find nobody, though `tools.normalize_phone` reads both. | Run, as a manager: `+972 (0)52-987-6543` asks for `9720529876543`; `00972529876543` for itself and `9720972529876543`. Fix: drop `(0)` and a leading `00` before the digits are read. | fixed in 47855e8 |

- **To judge (a left number equal to her WhatsApp number is null to a manager): right, keep it.** Criterion 2 is absolute, and sending it would open
  the number in the chat unrecorded. Nothing is lost: the button is in the same panel. Both are E.164 by a database check, so `!=` is safe; with no WhatsApp number the left one is sent.
- **Criterion 11: met.** My own run (2,000 contacts, 6,000 chats, 18,000 messages, 36,000 events, 6,000 bookings; 12 searches, hits and misses, owner and viewer, 8 each):
  medians 241 to 278 ms, worst 329 ms; before, under load, 502 ms. The log's 1,054 ms is one call on a busy machine, and the plain list costs the same, so no index is called for.
  With no table statistics at all (right after a bulk load) search took 3.9 s, but so did the list, and without T367's name it was 503: an older weakness, not this task's.
- Checked: criteria 1 to 11 against code and tests, roles, pages, redraw and abort order, the audit transaction, logs, module boundaries, scope. Not run: the browser test.

**Verdict:** ready (0 blockers, 0 majors, 4 minors).

### Security (`security-reviewer`)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `inbox_routes.py:105` (search), `inbox_reads.py:362` (`number_terms`), ADR-042 note | The search has no per-account limit, and for a manager it is a digit-by-digit oracle: an administrator who wants numbers without a trace never presses "הצגת המספר". ADR-042 says no opening goes unrecorded, which this makes untrue. Each call is also 0.5 to 1 s of database time (build log), open to any member, a viewer too. | Run as an administrator: from "6543", putting one digit in front at a time, 47 searches gave `0529876543` with 0 `contact.phone_viewed` events. Fix: a per-user window on search (and on `/phone`: 150 openings in a row were all 200), as `diary_write_limit`; say in the ADR that a manager's digit search is not recorded. | before pilot |
| S2 | minor | `tasks/BEFORE_PILOT.md:144`, ADR-042 note; `diary/router.py:290` | Both texts say an operator and a viewer see the last four only. In a salon on our own diary that is not so: `GET .../appointments` gives every member, a viewer included, the full `phone`, and a WhatsApp booking stores her verified number there; nothing is recorded. The brief leaves the diary out (T349), so the code is as agreed, but the open hole is written nowhere and card T367-1 did not name it. | By reading and existing tests: `test_diary.py:396` (full phone in the list) and the role test at 708 (a viewer gets 200). Fix: name the diary as the exception in both texts, open for the owner to decide; no code in this task. | fixed in bdb840b |

Probed on the database with a throwaway test (not committed), and sound: an operator and a viewer get no fifth digit by search (all ten tried), and no full number, hers or
left, in the chat, the inbox detail, the list, the overview, the search, or the 403, 405 and 422 answers. `test_conversations_find.py`: 29 passed (roles, other business, blocked, logs, a failed audit write gives no number).
Read, and sound: the audit row commits with the read, before the answer is sent; role and business come from the database; every typed value is a bind and is hidden in
database errors; the web route checks origin, content type and size before the session and answers `no-store`; the number comes only from the server action (the framework's
origin check, argument logging off) and is in no address; left numbers are null for non-managers in the API's answer, so also in the page's data.

Verdict: ready. No blocker, no major, 2 minors.

### Tests (`qa-reviewer`)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | `apps/api/src/aibos_api/modules/tools/inbox_reads.py:112`; `tests/integration/test_conversations_find.py:326` | No test proves that the four digits of an operator or viewer match the **last** four only. The code is right today, but every non-manager query with a miss expected has five digits or more, so the SQL `:tail` condition is never asked for a short run from the middle. A regression would let staff rebuild a customer's full number from overlapping short searches. Needed: as operator and as viewer, short runs of `+972529876543` outside its last four find nobody by number. | Change `strpos(right({p}, 4), ...)` to `strpos({p}, ...)`: the file stays 29 passed (the e2e viewer searches only `0500000123` and `0123`, so it stays green too). A probe as viewer then found her by `5298`, `9876` and `972`; real code finds her by none. | fixed in 1200949 |
| Q2 | minor | `apps/api/src/aibos_api/modules/channels/inbox_reads.py:537`; `tests/integration/test_conversations_find.py:189` | Case-insensitive search of the last message's words has no test: names are searched in mixed case, message words only in Hebrew and lower case. The deleted `rowMatches` test covered it ("Hello THERE" by "there"). | Drop both `lower(...)` from the `last_body` condition: 29 passed. | fixed in b7859d5 |
| Q3 | minor | `tests/e2e/conversations-find.spec.ts` | Criterion 10's "could not search" and "no number" are proven by static markup and fake timers only; the spec never draws them at 375 or 1440, though aborting the search route and seeding a customer with no phone would. The screen reviewer's hand check is not repeated by CI. | Nothing in `make e2e` reaches either state. | dropped |
| Q4 | note | Build log, criterion 11 | The log gives a worst single call of 1,054 ms against "under 1 second" (medians 540 to 780 ms), from a script that is not committed, so it cannot be re-run. | Read the build log. | dropped |

Checked: CI `verify` passed on ccca3a0 and its logs show the new integration file, the e2e spec and the new web tests ran. Locally `test_conversations_find.py` 29 passed; on a scratch worktree it went red for: own WhatsApp number sent to a manager as a left number, the number route opened to any member, the oldest name winning, the search words logged. Criteria 1 to 9 otherwise have tests at the right layer.

Verdict: changes needed (Q1: one test).

### Screens (`ux-reviewer`)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | minor | list rows, `apps/web/src/components/conversations-parts.tsx:160` | On a waiting row with a name, the time drops to a second line, even for the 3-letter "דנה": the name box takes `min-w-36` whatever its length, and with the "ממתינה לך" badge nothing is left. These are the rows she reads first; the comment at :159 says the time stays on the line. | he, 375 and 1440: a chat with a handoff and a name. `evidence/T367/review/waiting-rows-he-375.png` | fixed in 90e7212 |
| U2 | minor | search for an operator or viewer, `apps/web/src/components/conversations-search.tsx:86`; `apps/web/messages/he.json:2884` | They may search a number by its last four digits only, but the box says "שם, מספר או הודעה…" to every role. A full number of an existing customer answers "no customers match", so staff will think she never wrote. Needs a line (or their own placeholder) saying: last 4 digits. | Sign in as a viewer, type the whole number of a listed customer. | fixed in 1e1b863 |
| U3 | minor | shown number in the chat header, `apps/web/src/components/conversations-screen.tsx:254` (`PhoneLink`, `diary-text.tsx:49`) | From 768 px up the `tel:` link is 25 px high beside 44 px buttons: it sits about 10 px above their centre line, and on a tablet it is a small target for the one-tap call. | he, 768: open a chat, press "הצגת המספר". `evidence/T367/review/chat-number-he-768.png` | fixed in 2b680af |
| U4 | note | "פרטי שיחה", "שם שמסר", `apps/web/src/components/conversations-details.tsx` (the names pair, unchanged here: older than this task) | A very long name with no space is not wrapped: at 375 the details dialog scrolls sideways and cuts it. The list, header and phone bar cut long names correctly. Unlikely in real use. | 375: a 100-letter unbroken name, open the chat, "פרטי שיחה", "פרטי לקוח". `evidence/T367/review/details-long-name-he-375.png` | fixed in bf35f89 |

Checked in Chromium on a fresh build, he and en, 320 to 1440: no page sideways scroll; long names are cut and the masked number never is; no-number rows and header draw; nothing found in all four tabs; could not search retries by itself (about 14 s) and recovers; signed-out words; a failed "הצגת המספר" says so and keeps the focus; keyboard order, Escape, visible focus, focus moving to the `tel:` link (header and phone dialog); a viewer has no button and no `tel:` link. New Hebrew is already with the owner (T367-2).

Verdict: ready. No blocker or major.

---

## Verification — written by `verifier` (full track only)

Run on the cloud machine on 2027-01-01 against `make start` (API, worker, `next dev`) and the local database; the screens in
Chromium. Code as on 28769b0 (CI `verify` success; the one later local commit changes this file only). Invented customers,
seeded by scratch SQL and removed afterwards. Pictures: `evidence/T367/verify/`. The production build was not used here.

AC 1: pass (API for owner and administrator, and the screen). The customer is not on page one of 25.
`AC1 page1 rows 25 more True target on page1 False`; `AC1 administrator '+972500000321' hit= True 200 rows=1`, the same for
part of the name, `0321`, `050-000-0321`, `972...`, `+972 (0)50...`, `00972...`; screen: `"050-000-0321" rows 1 ... url unchanged true`.

AC 2: pass. Raw bodies of list, blocked list, search (all pages), overview and every WhatsApp chat, checked against all 32
WhatsApp numbers in E.164, no-plus and `05...` forms: `AC2 owner bodies 43 ... found in raw bodies: none`, the same for
administrator, operator, viewer. By design a manager's chat body holds a number she LEFT that differs from her own (item 6).

AC 3: pass. `AC3 owner 200 {"phone":"+972500000321"} cache-control= no-store events 0 -> 1`; administrator `1 -> 2`;
operator and viewer 403, stranger, another business, its chat, playground, simulation 404, no number `404 no_phone`, all
`events 2 -> 2`. Row: `"target_type":"conversation" ... "payload":{"contact_id": "d709c15d-..."}`; `digits of number present: False`.

AC 4: pass. Operator and viewer: `00321`, `500000321`, `0500000321`, `+972500000321`, `0500000654` all `200 rows=0`;
`0321` rows=1. Raw chat body: `left target [(None, '0654')] nophone lead [(None, '0987')]`.

AC 5: pass. Another business's name and `0555`: `rows=0`; `%`, `_`, quote, `' or 1=1 --`, 100 characters: 200; `100%`, `כן_לא`,
`O'Brien` find their message and `100_`, `כן%לא` find none; 101 characters, spaces only, empty, NUL: `422`; no token `401`.

AC 6: pass. `AC6 all name 200 rows=0 | number 200 rows=0` (also paused, unanswered); `blocked ... rows=1 [('חסומה Blocked', '0432')]`;
`AC6 pages 2 rows 30 unique 30 expected from db 30 same set True`.

AC 7: pass, on the running servers. 2443 log lines of API, worker and `next dev`, 227 web search lines, e.g.
`POST /businesses/<id>/conversations/search 200 in 69ms`; a grep for the words typed and the numbers: no hit, nor in
`apps/web/.next/dev/logs/`. No http address the browser asked for holds either (a `tel:` link itself does, as it must).

AC 8: pass. Row and header `יעל Verify •••-0321`; one press then the link: `tap1 -> header link tel:+972500000321`; another
chat and back: `hidden again, tel 0 show buttons 1`; viewer: `show buttons 0 tel links 0`. Of the viewer's 80 web responses,
`containing any full number []`. A failed press (API frozen) says so after about 8 s and the next press works.

AC 9: pass. `redraw: new match appeared true after s 7.88 rows 2 value Ver focused true`; on a phone after her chat and back
`{"value":"Verify","rows":1,"focusOnRow":true}`.

AC 10: pass (bf35f89). he and en at 375 and 1440: page overflow 0 on list, results, chat, number, nothing found, could not
search (also with the API really frozen), no number; list name cut with the masked number whole. The first run found a
100-letter unbroken name making "פרטי שיחה" scroll sideways (590 in 341); run again after the fix, he and en at 375, with a
message and a lead under that name, customer fold, activity fold and both: `with {"dialog":"341/341","wider":0,"page":0}`;
the same page with `wrap-anywhere` taken off: `{"dialog":"738/341","wider":397}`; put back: `wider 0`. The name wraps whole
in the dialog (`details-long-name-he-375.png`).

AC 11: pass. 2,000 customers, 6,000 chats, 24,000 messages, 6,000 bookings, tables analysed, 9 queries x owner and viewer x 6:
`AC11 worst single search 229 ms over 108 calls` (plain list 181 ms).

Tried besides the brief: a triple press on "הצגת המספר" wrote one event (a `tel:` request showed in that run, most likely the
third press landing on the new link; a double tap at 375 made none); reload after showing: `tel 0 button back 1`.

Definition of done, not ticked: the limit line (`MAX_QUERY_CHARS = 100` and the 300 ms pause are constants, not settings);
`make e2e` and the rest of the gate are CI's run, not repeated here, and CI on
5ddbdce was red in `checks`: `tests/e2e/conversations-find.spec.ts(298,14): error TS2488` (the new check's spread of a `NodeListOf`; the next commit fixes it); status `done`/Outcome are not written yet (the lander's).

---

## Outcome — written by the orchestrator

- Pull request: #232. The owner finds a customer by name, number or last message across all chats, sees the name she gave, and calls her from her chat.
- No migration, grant, policy or paid run.
- Added to `BEFORE_PILOT.md`: a per-user limit on the search and the phone route; the diary's full numbers, which every member still sees, under "Who may read chats".
- Left as it is (R3): for a customer who is not on the list's current page, the details count handoffs, failures and unanswered questions of the open chat only.
- Not tried on a real phone. New Hebrew is a draft (inbox T367-2).

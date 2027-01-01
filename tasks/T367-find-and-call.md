---
id: T367
title: Find a customer in "שיחות" by name or number across all chats, and call with one tap
group: upgrades
track: full
tags: security, ui
depends: T362
touches: `apps/api` (channels, tools, audit), `packages/api-contracts`, `apps/web`, `tests`
status: review
lane: project thread
branch: task/T367-find-and-call
pr: 232
done:
waits:
spend:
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

---

## Review — one round

### Code (`reviewer`)

(pending reviewer)

### Security (`security-reviewer`)

(pending security-reviewer)

### Tests (`qa-reviewer`)

(pending qa-reviewer)

### Screens (`ux-reviewer`)

(pending ux-reviewer)

---

## Verification — written by `verifier` (full track only)

(pending verifier)

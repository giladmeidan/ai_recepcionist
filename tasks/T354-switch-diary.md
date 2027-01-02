---
id: T354
title: A salon moves to our own diary and back without losing an appointment (local until the price, T355)
group: later
track: full
tags: schema, security, ui
depends: T353, T386, T390
touches: supabase/migrations/, apps/api/src/aibos_api/modules/diary/, apps/api/src/aibos_api/modules/integrations/, apps/api/src/aibos_api/modules/tools/contact_bookings.py, apps/api/src/aibos_api/modules/snapshots/gates.py, packages/api-contracts/, apps/web/, tests/, docs/
status: done
lane: project
branch: task/T354-switch-diary
pr: 257
done: 2027-01-02
waits:
spend: 2027-01-02 0.0081
---
# T354: Switch to our own diary, and back

Screens: /mnt/project-files/diary-switch/screens (drawings, draft Hebrew). Plan for the owner: https://claude.ai/artifact/AqY196vEzEpgw9DvnjCnrY

## Brief — written by the orchestrator (2027-01-01, at 739ddcee). Approved, see the end

### Goal
An owner or administrator moves a working salon from Google Calendar to our diary, or back. No appointment is lost, none is booked twice, and no customer gets a message.

### What is true today
`set_mode` flips one value, and the card says that no appointment moves. After the flip to `own` the diary does not know what is booked in Google, so the same hour can be booked again; after the flip back,
Google does not know the diary's appointments. `read_back` asks only the provider that made a booking, so a returning customer's appointment becomes "unconfirmed" after a switch.

### In scope
1. **A page of its own** (`.../diary/switch`), opened from the card on "חיבורים". The card itself belongs to T390 (`integrations-calendar-choice.tsx`): its one button becomes a link here, its line "המעבר לא מזיז ולא מבטל אף תור" changes, and `UseBand` gets two wordings, copying and copy stopped.
2. **To our diary, first a list** of what is ahead in Google, at most 180 days and 500 events: (a) appointments in `bookings` whose event still stands, at the event's time now; (b) the calendar's other busy events, a series as one line.
   Events marked "free" in Google are left out. Above the bound the page says so and refuses; it never cuts silently.
3. **Each (a) gets a person** who is active, chosen by the owner, and becomes a diary appointment. Its request key is made from the booking's event id, so the same customer's "when is my appointment?" finds it. Nobody is suggested as certain; with one active person, that person is filled in.
4. **Each (b) blocks time** as time off: everyone (the default), one person, or not at all. Its title is shown on the page and never stored, logged or audited (diary migration, decision 7).
5. **One press, one transaction:** under the diary's write lock and the booking lock of T388, appointments, blocks and mode are written together or not at all. Google is read again just before; if something changed, the new list is shown and nothing is written. An open booking claim is waited for, then refused with "try again".
6. **Refused** when nobody active has hours and a treatment with a length, when a draft has an item to check (today's rule), or when a connected Google cannot be read. No Google connection: no list, and it says so.
7. **Back to Google, copy first.** A pause is stored, and every path that books or changes an appointment refuses while it is on; she takes a message. Upcoming booked appointments are created in Google (customer, phone, treatment, person), in batches the page asks for.
   A receptionist's booking keeps its own event id; others get one made from the appointment. Only when every copy was read back does the mode change.
8. **A copy that fails** is named on the page. "Try again" never makes a second event. "Stay" removes the copies made by this attempt (`delete_event`, conditional on the version: an event the owner edited stays and is named) and ends the pause. Leaving the page keeps the pause, and the page and the card say so.
9. **Back without Google:** allowed after its own confirmation. She takes messages; nothing is copied.
10. **After going back,** "יומן", "צוות" and "הגדרת התורים" stay readable while appointments are ahead, without changes. Going to our diary a second time matches the copies by event id: unchanged ones are kept silently, moved or removed ones are listed with Google's state, because Google was the record meanwhile.
11. **A chat in the middle of a booking:** a summary or a time offered before the switch books nothing after it. She looks again and offers times from the diary that is now in use. No model text, tool or prompt changes.
12. **`BEFORE_PILOT`, T352 point 2:** in mode `own` an expired Google connection no longer blocks "פרסום"; an event our booking left in Google without a row is still removed after the switch.

### Out of scope
- **The running copy to Google, and Google's busy time blocking ours after the switch.** ADR-046 promised both; they become their own task (number from the coordinator), and the ADR gets a dated note.
- The price and the real opening: `allowed_here` stays as it is until T355. Messages to customers (T357). Customers moving or cancelling an appointment that came from Google: she takes a message, as for one typed at the desk (T353, question 3).
- Turning Google titles into appointments (no phone or treatment to read); a second Google calendar; the design of the card on "חיבורים".

### Acceptance criteria ([T] automatic · [M] on the owner's Mac with the real Google)
1. To our diary with 3 receptionist appointments, 2 own events and 1 series: each has its person or block, the times equal Google's, and she offers none of them. Google is unchanged. [T, M]
2. Until every (a) has a person, the switch is refused by the API too. Two appointments at one hour for one person are refused by name. [T]
3. An event added, moved or deleted between the list and the press: nothing is written, the new list shows. A forced failure at any write leaves mode, appointments and blocks as they were. [T]
4. Twenty rounds of a customer's "כן" in the same instant as the switch, both directions: the appointment is in the record now in use, or she says it was not booked. Never both, never neither after "booked". [T]
5. Back to Google with 12 appointments, two at one hour: 12 events, once each, also after a timeout before or after Google saved, a second press, and a reload in the middle. The mode changes only after the twelfth is read back. [T, M]
6. One copy fails: still on our diary, paused, the appointment is named. "Stay" removes this attempt's copies, leaves one the owner edited, and she books again. [T]
7. During the pause no path changes an appointment: chat, desk, customer's move or cancellation. Each says why. [T]
8. To, back and to again: no duplicate. One moved and one deleted in Google meanwhile are listed as Google has them. [T]
9. After a switch in either direction the same WhatsApp customer hears the right time for an earlier appointment, and "כן" to an old summary books nothing. [T]
10. No customer gets a message because of a switch; the fake messaging port's count is zero. [T]
11. Operator and viewer: 403, no controls. Another business: 404, and the isolation matrix covers what the migration adds. [T]
12. No customer name, phone or event title in an audit event or log line; no title in the database. [T]
13. Outside the local setup `own` is refused as today. With `google` and no switch, recorded conversations replay unchanged. [T]
14. Hebrew at 390 and 1280, keyboard only, English once; loading, empty, lost answer, 403 and 429 have words. [T]

### Cloud and Mac
Cloud: everything marked [T], against the fake Google. Mac: one additive migration (the pause; which appointments were copied under which event id) and one try with the Google account already connected there, on "סטודיו ניסיון". Paid model calls: none planned; if a prompt or a tool has to change, the thread stops and asks.

### Steps, one builder each; the touched checks are green after each
Steps 1 to 3 touch no code file of T373, T384, T386 or T390 (`diary/router.py`, `diary/models.py`, `audit/service.py`, `tools/contact_bookings.py`, `tools/service.py`, `tools/diary_change.py`, `receptionist/**`,
`snapshots/service.py`, the web app). What they need there waits for steps 4 and 5; new models go in new files.
1. **Google's list.** A read for the switch only, beside `CalendarPort`, not a tool of the receptionist: the busy events ahead (id, start, end, all-day, series, title, version), paged and bounded, in the Google adapter, the fake Google and the fake calendar. Facts checked in Google's own documentation and added to `docs/references/google-calendar.md`.
2. **To our diary.** The migration (the stored pause; which appointment was copied under which event id), numbered after every open branch's; `diary/switch.py`: the list, the check, the one transaction. Driven by integration tests, no route.
3. **Back to Google.** The pause in the diary's own write paths, the copy in batches, retry, stay, without Google, and switching again. **`security-reviewer` reads steps 2 and 3 when they are ready.**
4. **After T373, T384 and T386:** routes, audit actions, contracts, the chat after a switch, the gate, orphan events, the isolation matrix.
5. **After T373 and T390:** the page and the link from the card. Draft pull request, panel (`reviewer`, `security-reviewer`, `qa-reviewer`, `ux-reviewer`), fix pass, verifier; then the try with the owner's Google account on the Mac.

### Risks
- `events.list` accepts the permission we already hold, `calendar.events.owned` (Google's discovery document, read 2027-01-01). Not tried on a real account: step 1 ends with that try on the Mac. If Google refuses, the list shows times without titles (`freeBusy`); a wider permission would be a new question.
- An owner who goes on writing in Google after the switch is not protected until the running copy exists. The page says so before the press.
- T386 edits the receptionist's booking path, so this starts after it. T390 redraws the card: it merges first.

### Questions for the owner (each with what I recommend)
1. Appointments already in Google: the owner gives each one to a person before the switch. **Yes.**
2. Going back: copy everything ahead to Google first, and change only when all arrived. **Yes.**
3. The running copy to Google: a later task, not this one. **Yes, later.**
4. She takes messages for the minute or two of the copy. **Yes.**
5. Who may switch: owner and administrator, as today and as for billing. **Yes.**
6. Before the price is decided: build and try it locally, closed to real salons until T355. **Yes.**

### Owner approval
Needed: yes (`schema`, `security`, and question 3 changes ADR-046) · Given on: 2027-01-01 19:39 UTC, the owner chose "Yes, build it, start tonight" on the decision card in T354's thread: the brief and questions 1 to 6 as recommended. Parts that share files with T373, T384, T386 and T390 wait for them; the merge waits for a try with the owner's connected Google account on the Mac.

## Build log — written by `builder`

### Step 1: Google's list (2027-01-01)
- `integrations/calendar_list.py`: `list_events(start, end, *, keep=())` on `GoogleCalendar` and `FakeCalendar` gives `ListedEvent(event_id, start, end, all_day, series_id, version, title)`; UTC, earliest first, title out of the repr.
- Refusals: `ListTooLarge` (`too_many_days`: a window over 180 days; `too_many_events`: over 500, or over 40 pages); a failed page is `CalendarError`, never a shorter list.
- The 500 counts instances, not series lines: a daily series is about 180 of them.
- 180 days bounds the window asked for; an event after `end` is not looked for. So the page must say how far it looked, and step 2 must not take a booking missing from the list as gone.
- `keep` (added): a booking's event the owner marked "free" is still listed. Also left out: events of no length.
- An instance id is not a `CalendarPort` id (`get_event` answers None for it). The caller bounds the whole read's time (each request has only its own timeout).
- `events.list` facts and their sources: `docs/references/google-calendar.md`. The fake Google now lists, pages, expands daily/weekly series, and its free/busy skips "free" events.
- Run: `pytest` on test_google_calendar, test_calendar, test_calendar_claims, test_tools_booking, test_google_oauth: 262 passed; integration test_google_booking, test_worker_google, test_integrations_routes: 67 passed; `make lint`, `make typecheck` (512 files), `make imports` (27 kept, 0 broken): green.
- NOT done: the try on a real Google account (the Mac). Not observed there: the read with only `calendar.events.owned`; declined invitations (they would be listed).

### Step 2: To our diary (2027-01-01)
- `diary/switch.py`: `switch_list` (reads only) and `switch_to_own` (the press; gives the settings, or a new list when something changed). Refusals: `SwitchRefused` with a `SwitchReason` and which rows. Models in `switch_models.py`. No route yet, so no HTTP codes (step 4).
- Migration `20270101200000`: `diary_settings.paused_at`, `diary_time_off.event_id`, table `diary_copies` (owner and administrator only). Only `event_id` is used in this step; the other two are for step 3. `event_id` is beyond the decisions: a second move must replace the first one's blocks.
- The race: a Google booking asks at its claim and again when written down, under the bookings' lock, if the salon still books there. Lock order: ADR-046 note. The seam is two protocols in `integrations/`, because `tools` and `diary` may not import each other.
- A booking not in the 180 days is read by its id (`read_event_state`, not `get_event`, which hides all-day events). A moved one is taken at Google's time.
- Declined invitations are left out (adapter and fake); the field is from Google's documentation, not observed.
- Refused: a booking whose event now lasts over 24 hours or all day (`event_too_long`); two at one hour for one person (`same_hour`, names both).
- For step 3: an appointment here whose Google event was deleted stays booked here and is only counted (`gone`); desk copies are not matched yet; the job role cannot read `diary_copies`.
- Known: the old mode route takes only the diary's lock, so it does not wait for a booking in flight; that booking then ends as "unconfirmed" and its event stays for the reconciler.
- Run: `make test` green; integration, every google, booking, diary, connections, job-role file: 783 passed, 2 skipped; WhatsApp and simulation files: 515 passed, 2 skipped; `make tenant-isolation`'s whole suite: 2329 passed; lint, typecheck, imports (27 kept, 0 broken), contract-check: green. One timing test (`test_user_transaction_deadline`, `[commit]`) failed once in a repeat of the whole unit run on a busy machine, then passed 3 times alone; not touched here. The race: 20 rounds on real connections, both orders seen; taking any of its checks out made a test fail.
- NOT done: a real Google account; a race of our-diary bookings against the way back (step 3).

### Step 3: Back to Google (2027-01-01)
- Built: `diary/switch_back.py` (`back_view`, `start_back`, `copy_next`, `switch_to_google`, `stay_here`, `leave_without_google`) over `diary/copies.py`; `GoogleCalendar.move_event` on the switch's own protocol. Why: ADR-046 note, step 3. No new grant, no audit event for the pause or "stay" (`audit/service.py` was out of bounds).
- Changed in step 2's code: an event deleted in Google is listed in `removed` and the press cancels it. An appointment cancelled here whose event nobody touched stays cancelled; before, it came back. One step 2 test expected that and was changed, for the reviewer to judge. `booking_id` is now `id` in the list and the press.
- Run: `make test` 10181 + 6608 web and packages passed, 2 skipped; `make tenant-isolation` 2329 passed; integration files for diary, google, booking, integrations, job role, receptionist 1075 passed, 4 skipped (the other WhatsApp, worker and simulation files not run: CI); lint, typecheck, imports (27 kept, 0 broken), contract-check green. Taking out the pause's lock, its check at a copy, or the two stay guards made a test fail.
- After the early review (S1 to S7): `diary_copies.account` was added to the unmerged migration, reapplied on this machine's empty stack; the list names what it leaves (`cancelled_here` with `come_back`, `gone`, `not_read`, `blocks_kept`), "stay" names `unknown`. Run again: isolation 2352 passed; the files above with every WhatsApp, worker and simulation one 1871 passed, 6 skipped; API and worker unit tests 10164 passed, 2 skipped; the static checks green. NOT done: a real Google account (a 412 on a patch and an all-day event given hours are from the documentation only). Limit for step 4: a deleted event's id cannot be used again, so her booking row may name the old one.

### Step 4a: The routes (2027-01-02)
- Built: `diary/switch_routes.py`, eight routes under `/diary/switch` (owner and administrator, the diary's write limit on all, reads too, because each calls Google). A changed list is 200 with `outcome: changed`; every refusal is 409 `diary_switch_refused` with the reason as the detail's type; a paused diary is 409 `diary_paused`. Why: ADR-046 note, step 4a. The port is handed in by `app.py`; the new file joined the existing "routers" import contract.
- `GET /diary/settings` has `paused_at`. Audit: `diary_copy.started` and `diary_copy.stopped`, counts only.
- S9: `PUT /diary/mode` and `set_mode` are gone. `scripts/demo_gift.py` uses the real switch and stops if a Google account is connected; tests about other things write the row through a helper.
- Cancelled here and changed in Google since: now in `cancelled_here` and stays cancelled unless brought back, at Google's hour.
- Tests changed, for the reviewer to judge: two switch tests expected that event back in `appointments`; the cases of the old `set_mode` went with it; `paused` is now a code; the card's browser test no longer switches with an empty team (refused, `no_team`).
- Web, the smallest thing until the page: the card's button switches only when nothing is ahead in either direction, otherwise it says the general error and changes nothing. No words yet for the switch's reasons or for `diary_paused`.
- Run: unit tests of the API and workers 10475 passed, 2 skipped, 2 failed (the pinned lists of audit actions and limited routes; extended, both files pass again), web and packages 6743 passed; integration files for the diary, switch, gift, receptionist and WhatsApp on our diary, google, limits, audit, job role, snapshots, simulation 807 passed, 2 skipped; `make tenant-isolation`'s whole suite 2378 passed; browser: the 11 tests of the diary, staff, draft, settings, gift and overview specs passed (settings on a second run: it sent `paused_at` back to a route that takes only rules); lint, typecheck, imports (27 kept, 0 broken), contract-check green.
- NOT done: a real Google account; the page; chat, gate and orphan-event items (wait for T384 and T386).

### Step 4b: The chat (2027-01-02)
- Built: after a switch, either way, her earlier appointments are asked of the calendar in use now, and stated only when it confirms them. In our diary every turn asks again, and this chat's own Google bookings are in the list. Why and the limits: ADR-037 note.
- Found by the failing tests and fixed: true words about an appointment were held back in the same chat after the move; stored answers were said as current; the gate and the orphan item below.
- Already right, now proved in a chat: a "כן" to a summary from before a switch, both ways, with T386's stored summary and the diary's own, books nothing and does not claim it did; a switch inside the turn of the yes; the pause (nothing booked or changed, a message taken); an appointment from Google is moved by a message only; no message sent because of a switch (criteria 4, 7, 9, 10).
- The publish gate reads the mode: an expired or missing Google connection stops nothing in our diary. In `google` as before.
- The reconciler asks for the Google connection itself, so an orphan event goes also after the move and during the pause.
- No prompt, tool schema or text she reads changed; no migration, grant or policy; no real model call.
- **Limit, as ordered:** a copy under a new id, because Google refused the old one, is known only to `diary_copies`, which the job role cannot read: it is "not confirmed", and she offers a message. So is an appointment that went to us and back and was then deleted in Google, and a Google event deleted before the move.
- Limits, not changed: an appointment moved past its first time and carried over a switch is not listed once that first time passed. A chat that read Google, then had no turn until the pause or the way back, repeats what Google said (read once a chat, ADR-037). When she also has an appointment in our diary, one from Google is listed as "cannot be changed here" without "not confirmed"; the words are the model's, so a paid run. Time off made from an orphan event stays.
- Test changed, for the reviewer to judge: the pinned parameters of `upcoming_bookings` got `in_diary`, a yes or no; its phone check now covers both statements. The isolation test of that read runs the second statement too.
- Run: `make test` 10965 passed, 2 skipped, 1 failed (the reconcile job's unit test replaced a function that is gone; fixed, its file passes: 14; the whole stage not run again), web and packages 6614, 279 and 5; integration `receptionist` 1432 passed, 14 skipped, `worker` 162, `rest` 2664, 1 skipped; `make tenant-isolation` 2397; `make llm-replay` 35, 1 skipped; lint, typecheck, imports, contract-check green. The new file, 20 tests, was 9 red before the code.
- NOT done: a real Google account; the browser suite and `make build` (CI; no screen changed).

### Step 5: The page (2027-01-02)
- Built: `/businesses/<id>/diary/switch`, both ways, and the card on "חיבורים" as a link to it; `diary_paused` in words on every diary write; the paused and, in Google mode, the read-only day. Hebrew draft: inbox T354-2.
- A lost answer (75 seconds) reads the state again and only then says done, not done, or not known. The choices live in the page only, never in the address.
- Beyond the drawings: cards for cancelled here, removed, gone, not read, conflicts; gender-neutral Hebrew; the line that a customer leaves a message to move an appointment that came from Google.
- Limits: the strip cannot tell a copy that runs from one that stopped (only `paused_at` is known); what "stay" left in Google is shown once, because the API does not keep it. In Google mode "צוות" and "הגדרת התורים" stay editable, against point 10, because the team must exist before a switch; only the day is read-only.
- Browser tests: `diary-switch.spec.ts`, 3 tests against the fake Google, through a door that exists only in the e2e server (`support/chat_api.py`). Her bookings are written by SQL with a fake event of the same id, no model call.
- Tests changed, for the reviewer to judge: the cases of the old button's action went with it; the staff spec sets the mode by its helper instead of pressing it; the draft spec goes through the page; the diary spec's last step expected no day in Google mode and now expects the read-only one.
- Run: `make test` 10528 API and workers (2 skipped), 6614 web, 279 and 5 packages passed; lint, typecheck, imports, contract-check green; browser: switch 3, and staff, draft, diary, gift, settings, integrations, menu and overview specs passed (draft and diary on a second run, after the changes above). Integration and isolation stages not run: no API code changed.
- NOT done: a real Google account; the rest of the browser suite and `make build` (CI).

### Fix pass, API (2027-01-02)
- **The migration `20270101200000` is final** with S11/m3 (and S14 in the runbook): first commit of this pass, reapplied on this machine; owner and grants of the two T384 functions compared, the same.
- Commits: S11, m3, S14 `b176e07`; Q5, S12 (adapter) `77dbcb9`; M1, M3, m1, S12, Q1, Q4 `a8a208d`; M2 `02d6106`; Q3 `af7881c`; Q6 `e0cd0f4`; the corrections the whole stages asked for: the commit with these lines.
- **For the owner:** S11 makes the migration Red for `land` ("deletes rows": it replaces T384's erase function, and running it deletes nothing). Listed with its reason in `test_flow.py`; that is not a yes.
- Also fixed on the way: the last step deleted events and answered "incomplete" after the attempt had ended, and a batch could write to an account connected meanwhile.
- Changed tests to judge: "leave" tests now set `needs_reconnect`; an erase test sets the salon to `own`; the race tests fix the order of their first rounds and accept "a booking is under way" where she was booked.
- Checks: lint, imports (27 kept), contract-check, llm-replay (35) green; mypy green, `tsc` red in 4 places until the page sends the new fields; unit 10,968 passed and 1 failed, then `test_flow.py` 148 passed; integration receptionist 1,440 and rest 2,686 passed; isolation 2,399 passed.
- Not verified: a real Google account, the browser suite, `make build`, the other integration groups. Left: no lock between erasing a customer and a switch at the same moment.

### Last pass: limits as settings, two wordings (2027-01-02)
- Nine bounded settings `diary_switch_*`, today's values as defaults; a test holds their tops under the page's 75 seconds, so a read and a wait can only be shortened. The 10 s tolerance is the reconciler's setting. Still in the code, as how it works and not a limit to tune: 5 calls side by side, 3 reads, 5 tries, a look every half second. Changed tests to judge: the two that patched constants set settings; `calendar_list.py`'s ceiling is now 366 days, the top of the setting.
- Without Google "אחרי החזרה" says she takes messages; our paused card ticks nothing; "more than 500" lost its number. Not done: hiding "היומן שלנו, לקריאה" where our diary was never used; the card's data cannot tell (needs an API field).
- Run: `make test` 10,979 passed, 2 skipped, web and packages 6,648, 279 and 5; the four switch integration files 134; browser `diary-switch integrations` 9; lint, typecheck, imports, contract-check green. Not run: the other integration groups, isolation.

## Review

### Early security read of steps 1 to 3 — `security-reviewer`, at d0ca7e7 (the full panel follows after step 5)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| S1 | major | `diary/switch_back.py` `_untouched` | An event the owner edited (title, same times) is removed without a word; the same in "stay" for a copy never read back | fixed in 2d977bf |
| S2 | major | `diary/switch_back.py` `_stands` | A booking event the owner made weekly counts as ours, so the whole series can be removed | fixed in 2d977bf |
| S3 | major | `diary/switch.py` `stays` | Cancelled here while its event stands in Google: skipped silently, and the hour is sold again | fixed in 2d977bf |
| S4 | major | `tools/booking.py` | On Google a repeated yes answers "booked" from the row without asking the calendar, after our switch removed or moved the event (on `main` too, when the owner deletes it) | fixed in 5bb7b96 |
| S5 | major | `diary/switch.py` `_write_blocks` | A switch with no Google connection deletes the blocks of the earlier move | fixed in 2d977bf |
| S6 | major | `diary/switch.py`, `diary_copies` | Another Google account looks like "the owner deleted everything", and one press cancels it all | fixed in 2d977bf |
| S7 | minor | `diary/switch_back.py` | "Stay" does not name a copy whose create was never answered | fixed in 2d977bf |
| S8 | minor | `tools/switch_reads.py` | The reconciler's claim also counts as a booking in progress (up to 90 seconds, safe side) | accepted |
| S9 | note | `diary/router.py` | The old mode route goes around the switch | fixed in 53f30ec |
| S10 | note | `diary/switch_back.py` | After leaving without Google, moved appointments keep their old time there: say so | fixed in 4041c50 |

### Full panel at ba18f67: `reviewer` (M, m), `security-reviewer` (S), `qa-reviewer` (Q), `ux-reviewer` (U)

| # | Severity | Where | What is wrong | Status |
|---|---|---|---|---|
| M1/U3 | major | `switch_back.py` `leave_without_google`, `diary-switch-back.tsx` | "Stop without Google" is open while Google is connected and only slow: she then books there blind, and the page says she takes messages | fixed in a8a208d |
| M2 | major | `receptionist/earlier.py`, `tools/contact_bookings.py` | After a switch a chat can repeat an old time as certain, or show the time first booked although our diary knows the new one | fixed in 02d6106 |
| M3 | major | `switch_back.py` `BackView`, the page | Time off written in our diary does not go to Google, and nobody says so | fixed in a8a208d |
| S11/m3 | major | `private.retention_diary_links`, `private.erase_customer` | Erasing a customer misses the diary row of a booking that came from Google, and is impossible while a copied appointment is ahead in Google mode | fixed in b176e07 |
| Q1 | major | `switch_back.py` `switch_to_google`, `copy_next` | No test for "stay", a new pause or another account arriving while it reads Google | fixed in a8a208d |
| U1 | major | `diary-switch-own.tsx`, `diary-switch-screen.tsx` | "Something changed, so we did not switch" can go unseen, and a second press accepts it | fixed in 20eec02 |
| U2 | major | `diary-switch-screen.tsx` | The names of what did not move are gone after the press | fixed in 20eec02 |
| U4 | major | `integrations-calendar-choice.tsx` | After going back nothing leads to our diary "to read" | fixed in 15fd0cc |
| U5 | major | `diary-screen.tsx`, messages | The paused band says the copy runs and ends by itself | fixed in 15fd0cc |
| U6 | major | `diary-switch-parts.tsx` | On a phone "after the switch" stands below the button | fixed in e18a6b3 |
| m1 | minor | `switch_back.py` `switch_to_google` | An event cancelled here after the page opened is removed without having been named | fixed in a8a208d |
| m2/U11 | minor | messages | The team and the rules are not "to read only" | fixed in 2f1982f |
| m4 | minor | messages | "Deleted in Google" can mean another connected account | fixed in 2f1982f |
| m5 | minor | `diary-switch.spec.ts` | Seeds a provider that does not exist | fixed in bd4066d |
| S12 | minor | `switch_back.py` `_take_back` | "Stay" can send a DELETE for a series the owner made | fixed in a8a208d |
| Q2 | minor | `diary-switch.spec.ts` | A press that worked and lost its answer is not tested | fixed in bd4066d |
| Q3 | minor | `test_isolation_matrix.py` | Some legs are refused before the foreign id is read | fixed in af7881c |
| Q4 | minor | `test_diary_switch_back.py` | "Stay" and "leave" with an expired connection after part of a copy | fixed in a8a208d |
| Q5 | minor | `fake_google.py` | The fake moves an all-day event without `date: null` | fixed in 77dbcb9 |
| Q6 | minor | the two 20-round races | May fail on a slow machine without a fault | fixed in e0cd0f4 |
| U7 to U10 | minor | the page | What moves or stays is not fully said; `aria-invalid`; no word when the list is ready; a lost answer names Google when there is none | fixed in 2f1982f |
| S13 | note | `google_calendar.py` `_listed` | Unanswered invitations are listed and block by default: look at it with the real account | accepted |
| S14 | note | `keeping-data.md` | After the way back desk customers' details are in the salon's Google too: say so | fixed in b176e07 |
| R1 | major | `private.erase_customer` | Found by the Mac's read: copied to Google, ours again, cancelled here, then erased: the event stays in Google and nothing can remove it | fixed in f64d178 |

## Verification — written by `verifier` (full track only)

On ca04a1d6, 2027-01-02, local stack, fake Google, no model call. B: `make e2e E2E_ARGS='diary-switch.spec.ts'`, `5 passed (50.5s)`. I: the four switch files (`test_diary_switch.py`, `_back`, `_routes`, `test_whatsapp_diary_switch.py`), `128 passed in 133.36s`. J: switch, erase, gate, orphan and isolation cases, `176 passed, 2314 deselected`. P: the verifier's own probes, not committed. M: the try with real Google on the owner's Mac at c3c01954, the Mac session's own report, relayed by the coordinator on 2027-01-02. The verifier did not see it. It made 18 Haiku calls, 0.0081 USD, 0 warnings or errors in the app log, and no screenshots (a name and a phone would show).

AC 1: [T] pass, [M] pass as reported (M), not seen by the verifier - B and I (`test_everything_ahead_moves_at_the_time_google_has_it`); in B the appointments stand at Google's times and Google's events equal those before. M: the owner pressed, the session read the database: 3 appointments she had booked in Google and two own events, one a series of 3; one appointment moved an hour in Google while the list was open, so the first press was refused and the second moved; then 3 appointments with the chosen person, the changed one at its new hour, and 4 blocks for everyone at Google's times. The owner: "All works". Not tried live: asking her for a time in chat after the switch; that rests on [T].
AC 2: [T] pass - I: `test_nothing_moves_until_every_appointment_has_an_active_person`, `test_two_at_one_hour_for_one_person_are_refused_by_name`; the button is off on the screen.
AC 3: [T] pass - I: `test_a_change_in_google_since_the_list_writes_nothing`, `test_a_failure_at_any_write_leaves_everything_as_it_was` (4 cases); B shows the new list, marked, with no appointment written.
AC 4: [T] pass - I: `test_twenty_rounds_of_a_yes_and_a_switch_at_once`, `test_twenty_rounds_of_a_booking_and_the_pause_at_once`.
AC 5: [T] pass, [M] pass as reported (M), not seen by the verifier - I: `test_twelve_appointments_reach_google_once_each`, `test_an_answer_that_is_lost_is_looked_up_and_never_copied_twice` (6 cases), second press, closed page; B closes the page in the middle and ends with 7 events for 7. M, pressed and seen by the Mac session: 12 ahead, two at 11:00 for two people; "8 to copy, 4 already there"; the page left at 5 of 12 and at 10 of 12 and continued; 12 events in Google, once each, and the mode changed after the copy. "Stay" at 10 of 12 removed all 6 new copies and ended the pause. Not tried live: a timeout before or after Google saved, and a second press; those rest on [T].
AC 6: [T] pass - B: `6/7`, the failed one named, "stay" leaves only the two events that were there; I: `test_one_that_fails_is_named_and_stay_takes_the_others_back`, `test_stay_just_before_a_copy_is_made`. P: leaving without Google while it is connected and silent: no button, and the API `answered 409`.
AC 7: [T] pass - I: `test_no_path_changes_an_appointment_during_the_pause`, `test_during_the_pause_she_takes_a_message_and_confirms_nothing`, `test_a_yes_to_a_change_during_the_pause_changes_nothing`; B: the day has no "add" and says why.
AC 8: [T] pass - I: `test_there_back_and_there_again_doubles_nothing`. P: 4 random runs of 3 full rounds, with the desk and the owner moving, cancelling and deleting: `4 passed`, the same times on both sides after every switch, no double. P, in the browser: the moved one came at 15:00, the deleted one was listed and then cancelled.
AC 9: [T] pass - I: the 27 chat cases. P: one customer over Google, ours, Google, ours heard 10:00, 12:00 (desk), 12:00, 15:00 (Google), 15:00, never an old time; an old "כן" books nothing, both ways.
AC 10: [T] pass - I: the fake port's count is the same before and after every switch in the chat file, and `test_to_our_diary_and_back_to_google` finds no row of the chats, channel or jobs changed.
AC 11: [T] pass - I: `test_who_may_and_how_often`; J: the matrix with `diary_copies` and the eight routes. P, in the browser: a stranger 404; operator and viewer `buttons 0`, no link on the card.
AC 12: [T] pass - I: audit, log and stored rows searched for name, phone and title in both directions, none found. P, S11: a booking from Google with another number, after three switches: refused while ahead, then `'bookings': 1, 'diary_appointments': 1` erased, 0 rows left in `diary_copies`.
AC 13: [T] pass (second look at cd6ffcc; at ca04a1d6 the second half was open in part) - outside local: 409 `diary_mode_refused` (I, ca04a1d6). Replay now, with T386's eight new recordings: the nine `test_*cassettes*.py` files `56 passed, 10 skipped in 132.89s`, every skip an opt-in `make record-...`; `make llm-replay` `35 passed, 1 skipped` (opt-in). Against origin/main (de040044): no difference in any cassette, prompt file, `domain-schemas` or eval set; the tools' names, descriptions and schemas, built from both trees, have the same hashes (6 of 6 sets). At ca04a1d6: the three recorded conversations there are pass (simple booking, diary booking, diary change). The eight others (`receptionist_price`, `_message`, `_booking`, `whatsapp_burst`, `_list_booking`, `_returning`, `simulation_text`, `_whatsapp`) skipped, because T386 had removed them until they were recorded again.
AC 14: [T] pass - 26 pictures looked at, Hebrew at 390 and 1280, English once, no sideways scroll; B presses by keyboard; loading and lost answer seen in the browser; empty, 403 and 429 by the page's unit tests (`148 passed`), not in the browser.

Definition of done, now (at ca04a1d6 three lines were open: limits as constants, CI still running, status block and Outcome):
- Limits: met. bb4e0ae made nine bounded settings (`diary_switch_*`, in `settings.py` and `.env.example`; `test_settings.py` `118 passed`, the page's 75 seconds held against their tops). One was left at cd6ffcc: the web's `diary/page.tsx` read 180 days ahead whatever the setting. 2e47ed4 makes it 366, the setting's top, read in parts of 62 days; the page's and the client's tests `61 passed`, the range asserted. So it is no limit of its own. Read in the code: it counts from midnight and the switch from now, so only at a setting of exactly 366 the last hours of the last day are outside it.
- Other constants, acceptable in the verifier's view, as they are no policy: the tops of two settings (366, 500), Google's page size and page bound (250, 40), tries, reads and calls at once (5, 3, 5), a look every 0.5 s, 30 s of margin on a booking in progress, 24 hours (the database's own check).
- CI: green on c3c01954 (`verify` and all ten legs). It still waits on the newest commit: on 9153d78, which holds the code change 2e47ed4, seven legs were green and three running when looked at, none failed.
- Outcome: written. Status block: waits for the orchestrator at landing (`done` and `spend` are empty, status `verifying`).
Minor, seen on the screens at ca04a1d6: with no Google, "אחרי החזרה" still says that she books one appointment an hour; during the pause our card still ticks "קביעת תור"; "היומן שלנו, לקריאה" shows before our diary was ever used.
At cd6ffcc (B again `5 passed (51.6s)`, its pictures at 390 looked at): the first two are fixed (1c44441): "המזכירה לוקחת הודעות ולא קובעת תורים עד ש-Google Calendar יחובר", and the paused card ticks nothing. The third stands, a known limit. The pictures were taken again in 2e47ed4; these two, at 390, show the new words.

## Outcome — written by the orchestrator

- Pull request: #257. Panel at ba18f67: no blocker, 11 majors, all fixed; the read on the Mac found one more (R1), fixed. Model spend: 0 for the build, 0.0081 USD for the try on the Mac (18 Haiku calls).
- Different from the brief: "צוות" and "הגדרת התורים" stay editable in Google mode (point 10), because the team must exist before the first move. On the way back, events of appointments cancelled here are removed from Google, each named on the page first. "Stop without Google" is closed while a working connection is there.
- Limits: a copy under a new id reads "not confirmed" in a chat; the card shows "היומן שלנו, לקריאה" also to a salon that never used our diary; nothing locks erasing a customer against a switch in the same moment.
- Not in it, and not approved: the running copy to Google (its own task). `allowed_here` stays local until T355.
- Seen in the try, left for later (`BEFORE_PILOT.md`, T354): after "כמו ביומן שלנו" the summary's two numbers differ by the one event that will be moved back.

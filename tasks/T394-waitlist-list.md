---
id: T394
title: The salon keeps a waiting list in "יומן", sees who fits a free time, and books them from the row (local for now)
group: later
track: full
tags: schema, security, ui
depends: T354, T373, T384
touches: supabase/migrations/, apps/api/src/aibos_api/modules/diary/, apps/api/src/aibos_api/modules/audit/service.py, apps/api/src/aibos_api/core/, apps/workers/src/aibos_workers/retention.py, packages/api-contracts/, apps/web/, tests/, docs/
status: done
lane: project
branch: task/T394-waitlist-list
pr: 261
done: 2027-01-02
waits:
spend:
---
# T394: The waiting list and the salon's screens

## Brief — written by `planner` (2027-01-02, at 9e90369, on T354's branch)

### Goal
The desk writes down who wants a time that is not free. When one opens, the next look at the diary shows who fits it, and a booking form opens filled in. It is part of the diary add-on (ADR-046); no phase exit criterion needs it, the owner asked for it. It is parts A and B of step 1 of [the plan](../docs/plan/waitlist-plan.md), which explains why each rule is so.

### In scope: what must be true
**Stored** (one migration, `20270102120000_diary_waitlist.sql`, or later)
1. **`diary_waitlist`, open requests only: a request that ends is deleted at once.** No state column, no history. Columns: `business_id`, `id` (key of both, ADR-022), `customer_name` (1 to 100), `phone` (not null, the E.164 check of `diary_appointments`), `service_id` (the Brain's, no foreign key), `staff_id` (null: anybody; composite foreign key to `diary_staff`), `any_time boolean`, `first_day`, `last_day` (2020 to 2100, in order, at most 31 days apart), `from_time`, `until_time` (null or in order, under 24:00), `weekdays smallint[]` (null, or 1 to 7 of 0 to 6, 0 = Sunday), `called_at`, `called_times tstzmultirange not null default '{}'` (2020 to 2100, no open end), `created_at`, `updated_at`. Unique `(business_id, phone, service_id)`, the only other index.
   Row security enabled and forced: any member reads; owner, administrator and operator insert, update, delete (`diary_appointments`' policies). `authenticated` gets SELECT, INSERT, DELETE and UPDATE of `called_at, called_times, updated_at`. **`aibos_job` and `aibos_api` get nothing on the table.**
   Part C will add what the receptionist needs: contact and chat, an ended state with its reason, and the worker's right to add.
2. **`diary_settings.waitlist boolean not null default false`**, and UPDATE on it for `authenticated`. Read through `DiarySettings` (as `paused_at` is), not in `Rules`: a template must not turn it off.
3. **Three definer functions, EXECUTE for `aibos_job` alone,** the business only from `private.job_business_id()` (none: 42501), `search_path = ''`. `private.waitlist_asks(appointment)`: id, days, hours and weekdays (no name, no number) of the requests with the number and treatment of that booked, receptionist-made appointment. `private.waitlist_end(appointment, ids)`: deletes those of them that are named. `private.waitlist_clean()`: point 11.
   **`private.erase_customer` in a new version:** also deletes her number's requests and counts them (`waitlist`); the rest word for word as T354 left it.
4. Migration lists. **Creates:** the table, its 4 policies and 2 indexes, the 3 functions. **Alters:** `diary_settings` (one column, one grant), `private.erase_customer`. **Uses:** `businesses`, `business_members`, `diary_staff`, `diary_appointments`, `private.job_business_id`, roles `authenticated`, `aibos_job`. Nothing cluster-wide.

**A request**
5. Two kinds. **Any time:** today to today + 30 days. **Chosen days:** first and last; an earlier first day becomes today, a later last day is cut to today + 30, and the answer says the stored days. Days are the salon's local days. Required: name, number, treatment with a length. Optional: person, start from, start before, weekdays. Refused (422) when the days have passed or when no active person who does the treatment (the named one, if any) works on any of them.
6. **A person is a number:** `normalize_phone`, as for appointments. No number, or one nobody can call: refused at the field, as in the booking form. One open request for each number and treatment: a new one replaces the old one in the same transaction, and the screen says so. At most `DIARY_WAITLIST_LIMIT` (200) a salon.

**Matching, on every read, nothing stored**
7. A request fits a start when: an active person who does the treatment (the named one, if any) is free for its length by the **desk's** rules (from now, no shortest notice; step, hours, breaks, time off, dated hours and gap hold); the day is in its days and weekdays and not past the salon's last bookable day (`horizon_days`); the start is at or after `from_time` and before `until_time`. The earliest start is shown, with its person (a tie: the diary's order).
8. **An appointment there already:** the earliest booked, coming one of the same number and treatment. An any-time request then fits only starts before it. It is over, and not listed, once a booked appointment of that number and treatment has started since the request was written. No request fits a start that overlaps it. The row says when it is, and the main button is "להעביר"; "תור חדש" is second.
9. **Order, in both parts:** the day it ends (for an any-time request with an appointment, that day if earlier), then who waits longest.
10. **"התקשרתי"** marks the whole free stretch the shown start is in (fitting starts of one day, each before the end of the one before it, whoever is free), so the next five minutes are not "another time". A start inside a marked stretch does not count, now or later; another one does and is shown first. Undo takes that stretch back. Past stretches are dropped at the next press. Never refused because the time has gone.

**How it ends**
11. (a) **Any booking or move of the same number and treatment to a start inside its days, weekdays and hours deletes it in the same transaction,** also with another person: `add_appointment`, `move_appointment`, `customer_book`, `customer_move`. One outside does not, nor one that is not earlier than the appointment an any-time request had already (it waits for something sooner). Python decides what is inside, with the same function as point 7. The worker goes through `waitlist_asks` and `waitlist_end`, a member through their own rights. The switch from Google (T354) ends none. (b) "הסרה", after a confirmation. (c) **Saved from the row:** `waitlist_id` on `AppointmentRequest` and `MoveRequest` always ends that request; if it is gone, 409 `waitlist_gone` and nothing is booked (a repeated `request_key` is answered first). (d) **Its last day passed:** not listed from that midnight.
    `waitlist_clean` deletes (d), by the salon's time zone, and the any-time requests that are over by point 8. It runs in each salon's daily `retention.clean` job, first and in a transaction of its own, **with T384's deletion switch on or off.**

**Routes** (`/v1/businesses/{id}/diary/waitlist`, new `waitlist_routes.py`)
12. `GET` the rows (`AppointmentView` of the appointment there already included); `GET /count` → `{waiting, fits}`, a marked row not in `fits`; `POST` adds; `POST /{id}/called` `{starts_at, called}`; `DELETE /{id}`; `PUT /switch` `{on}`. Any member reads, the desk writes, owner and administrator switch. Writes take the diary's write lock and `diary_write_limit`. Audit: `diary_waitlist.added`, `.called`, `.removed`, `.switched` with ids, kind and flags; an appointment's event gets `waitlist_ended`, a number.
13. **The switch turns the list on in the salon** (the plan's point 8 is about what she offers, which is part C). Off: no button, no line, reads answer empty with no look at the diary, writes are `waitlist_off`. Open requests are kept, still end by point 11, and are shown again if it is turned on in time. **On Google, or paused for the way back (T354), the same** (`diary_off`, `diary_paused`); `switch*.py` does not change.

**Screens** (Hebrew is a draft: one `wording` item in the inbox)
14. **"יומן":** beside the day's actions a link "רשימת המתנה" with how many wait and how many fit. **The list,** `/diary/waitlist`, under "יומן" in the menu (no new line): two parts, rows, phone cards and empty states as drawn; "הוספה ידנית" is a dialog with the two kinds, and presses for this week (to Saturday; not offered with no day left), next week (Sunday to Saturday) and the next month, which fill the dates.
15. "לקבוע" opens `AddAppointment`, and "להעביר" `AppointmentDialog` at its move step, on the list's page, with everything filled in and the time chosen; each says that saving closes the request. If the time is not free any more, the form says so and keeps the rest.
16. **"סקירה":** in "מה מחכה לכם" one line, only when somebody fits: "2 לקוחות מרשימת ההמתנה מתאימים לזמן פנוי". No name. **The page never waits for it:** the browser asks a web route after the page is drawn (the pattern of `menu/route.ts` and `askMenu`); so does the button in "יומן". "Nothing waits" is said only after a count of 0. Before the first publish, a hidden card stays hidden.
17. **"הגדרת התורים":** a card of its own above the rules, saved by itself. It says what is true now: the salon adds people, nobody gets a message, and the receptionist does not offer the list yet.

### Out of scope
- **Part C:** any word, tool, prompt or model call of the receptionist, and the worker adding a request. Messages, offers, alerts, templates, a held time. Steps 2 and 3. A price (T355).
- Editing a request (add it again), history or reports, hours per day, a name on "סקירה", a demo script.
- **Not touched** (others work there): `.github/`, `scripts/`, `Makefile`, `docs/process/`, `modules/receptionist`, `modules/tools`, eval sets and cassettes, `test_whatsapp_turn.py`, `test_second_stack.py`.

### Steps, one builder each; the touched checks are green after each
1. **The list and the matching:** migration, `waitlist_match.py` (pure), the service, routes, contracts, isolation.
2. **How it ends:** the four booking paths, `waitlist_id`, the clean-up, erasing. `security-reviewer` reads the migration and this step when it is ready.
3. **Screens and documents.** Then panel, fix pass, verifier. It lands after #255 and #257; the migration is applied on the owner's Mac right before the merge.

### Acceptance criteria ([T] test · [S] screen)
1. Another salon's member gets 404 on every route and cannot name its ids in a booking; a viewer reads and cannot write; an operator writes and cannot switch. `aibos_job` and `aibos_api` are refused on the table, and the functions touch the job's own salon only. [T]
2. Any time stores today to +30 days; days past a month are cut and shown. Past days, an unknown treatment or one with no length, reversed hours, nobody who works then, a bad number: 422, nothing written. [T]
3. "050-123-4567", then "+972501234567" for the same treatment: one request, the second, and the screen says it replaced the first. Another treatment: two. [T]
4. Person, weekday, hours, last bookable day, a deleted treatment, an inactive person, both clock changes: a table of cases. Over random diaries the starts equal `free_starts`'. Inside the shortest notice: shown. Past: never. [T]
5. After a cancellation, a move, a removed day off or longer hours, the next read shows the match with nothing else done. [T]
6. Order as in point 9. With an appointment on Friday an any-time request fits Thursday, not Saturday; a chosen range fits both; both rows offer a move. [T, S]
7. Marked as called: the stretch is out of both counts, also the next day; 16:00 that opens beside a marked 17:00 counts again. Undone: back. [T, S]
8. A booking or move into the request ends it: the plain form, a move at the desk, her booking and her customer's move as the worker's role. Outside it, or another number or treatment: it stays. A failure after the write leaves the appointment unmade and the request open. [T]
9. The row saved from two tabs: one appointment. Two customers, one time: one appointment, and the other form says it was taken and keeps what was typed. A lost answer sent again: the same appointment. [T, S]
10. Not listed from the local midnight after its last day; the row is gone after the next daily clean-up with T384's switch off, and no young request or other salon's row is. `erase_customer` leaves her number in no column. [T]
11. Off, on Google or paused: as point 13; the diary and "סקירה" are what they are today. On again within the days: the same rows. [T, S]
12. Planted names and numbers are in no log line and no audit row, a forced database error included. [T]
13. 200 requests, 50 staff, 20 treatments, a 5-minute step, 30 days, a full diary: `GET` under a second on CI's machine (`test_diary_waitlist.py`). "סקירה" is drawn while the count is held back. [T]
14. `git diff` is empty for the receptionist's paths above, and their cassettes and prompt pins pass unedited. [T]
15. Hebrew at 390 and 1280, English once: list, both forms, settings card, line; loading, empty, error, read-only; by keyboard. The presses give the right days on a Saturday and across a month's end. [T, S]

### Files likely touched
- The migration; `modules/diary/`: new `waitlist_match.py`, `waitlist.py`, `waitlist_models.py`, `waitlist_routes.py`; `appointments.py`, `customer.py`, `models.py`, `store.py`; `audit/service.py`, `core/{settings,errors,retention_store}.py`, `app.py`, `.env.example`; `apps/workers/src/aibos_workers/retention.py`; `packages/api-contracts/**`
- `apps/web/src/`: `diary/waitlist/page.tsx`, its `count/route.ts`; new `components/diary-waitlist*.tsx`, `business/diary-waitlist*.ts`, `api/diary-waitlist.ts`; `components/{diary-screen,diary-add,diary-appointment,diary-problem,diary-settings-screen,overview-waiting,business-dashboard}.tsx`; `business/{load,sections,overview,overview-load,diary-appointment-actions}.ts`, `api/diary.ts`, the diary and settings pages; `messages/{he,en}.json`
- Docs: dated notes in ADR-046 and ADR-053 (a deletion that does not wait for the switch), `overview.md` §3, `booking-service-plan.md` (row), `keeping-data.md`, `docs/design/README.md` (row), a short runbook, one line in the product plan (IN-7, v1.11)

### Tests
- **Unit:** the matching, stretches, order; `apps/workers/tests/test_retention.py`. **Integration:** new `test_diary_waitlist.py` with an injected clock, the four paths as their own roles; `test_whatsapp_diary.py` (one booking), `test_retention_erase.py`. **Isolation:** `REGISTRY` (Guarded: the coordinator reads `conftest.py`), route cases, `DEFINERS`, column grants, `test_job_role.py`. **Web:** vitest; `tests/e2e/diary-waitlist.spec.ts`: add, cancel somebody, see the match, book from the row.

### Review panel
`reviewer` · `security-reviewer` (definer functions, customers' numbers, a deletion) · `qa-reviewer` (`schema`, `security`: races, edges) · `ux-reviewer` (`ui`: a new screen on a phone, RTL).

### Risks, invariants and what to read first
- Invariants 1, 2, 8, 13, 14 (overview §6). **Ending runs inside a customer's booking:** an error there loses the booking, so it reads one indexed lookup and raises nothing of its own.
- **Speed: do not call `free_starts` for each person and treatment** (about 15 s). Measured on the cloud machine with the real hours code: each person's free stretches once 0.09 s, then 200 requests over them 0.2 s, equal to `free_starts` on samples. One read of appointments and time off for all, the work in a thread.
- T354 may still change `erase_customer` or its migration before it lands: compare again once `main` has it. No `loading.tsx` or `<Suspense>` under `businesses/[id]` (T371); a page decides its own 404 and sign-in.
- Read: the plan; `.claude/rules/{api,database,web}.md`; the `db-migration` skill; ADR-046, 053, 020, 044; `gotchas.md`; `rls-from-fastapi.md`. **Design:** `docs/design/README.md`, `docs/design-system.md`. No canvas screen; layout only: `/mnt/project-files/waitlist/shots/s_{Diary,List,ListPhone,Book,Overview,Settings}.png` (copy to `tasks/evidence/T394/design-*.png`; the kit wins). Left out of them: the name on "סקירה", "הוספה ידנית" on a row (all are), the settings text about the receptionist.

### Questions for the owner
Asked 2027-01-02 in the thread, one card each: T394-1 (an ended request is deleted at once), T394-2 (her bookings end a request: the worker's narrow right; **before step 2**), T394-3 (the product plan's line). The switch's meaning (point 13) is told to the owner as my reading. One number, same treatment, the second replaces the first: already in the plan the owner read.

### Owner approval
Needed: yes (`schema`, `security`) · Given on: 2027-01-02 11:01 UTC, "Yes, build the first part now" on the card whose words are this scope: one table, matching up to a month ahead, the list, adding by hand and booking from a row, a line on "סקירה", a switch; no AI, no paid tests, nothing sent; not before T354. T394-1 to T394-3: yes to all, 2027-01-02 11:12 UTC (inbox).

---

## Build log — written by `builder`

**Step 1 (2027-01-02), the list and the matching.** Built: the table, the switch and its grant; `waitlist_match.py`; the service, six routes, contracts, isolation.
- Not in the migration yet: the three worker functions, `erase_customer` (`test_retention_erase.py` seeds no request yet) and the clean-up. Step 2 adds them to the same file and uses `inside()` of `waitlist_match.py`.
- Decided: `waiting` in the count is everybody, those who fit included; `created_at` is the app's clock; working days ignore the hours asked for and time off, as both may open.
- Deviation, point 10: starts that touch, or are one step apart, are one stretch. By "before the end" a 30-minute treatment on a 30-minute step would make every start "another time". Marks that touch join, so one undo takes both.
- Outside the listed files: `diary/free.py` (`busy_times`), `diary/draft.py` (one exclusion), and `web/src/chat/failure.ts` with its test (the new code `waitlist_off`; the web does not compile without it). `busy_between` now gives one row a person, for speed.
- Full salon (200 requests, 50 people, 23,250 appointments): `GET` 0.36 s alone here; the test holds it under 1 s.
- `make lint typecheck imports contract-check` pass. `make test`: 11,001 passed, 2 pinned lists fixed and rerun green; web 6,647 passed, 1 pinned list the same. Integration: the diary, erasing, audit and job-role files, 395, then `test_whatsapp_diary.py`; 3 failures fixed and rerun green.
- `make tenant-isolation`: 2,407 passed, **14 failed, all `[real]`**: the shared database here has no `waitlist` column until the migration is applied. Every throwaway case passes; CI's fresh database is the proof.

**Step 2 (2027-01-02), how it ends.** Built: `waitlist_id` and `waitlist_gone`; `waitlist_end.py` in the four paths; the three functions and `erase_customer` (compared with T354's: only the waitlist lines differ); the clean-up; the documents.
- Decided: a row that is gone is refused before the time is looked at; `waitlist_ended` is in an event only when one ended, so other events stay as they were; a move to where it stands already ends the named row too (`diary_waitlist.removed`).
- An unexpected database error while a request ends fails the whole booking (criterion 8): without this migration no booking in our diary works. A zone the database does not know never deletes early.
- Erasing takes the rows `nowait`, like the rest of it; the clean-up skips a row in use.
- Outside the listed files: new `waitlist_end.py` (else an import circle) and `test_diary_waitlist_end.py` (its clock is 2037: the job's policy asks the database's), `.claude/rules/database.md` (one clause), `test_flow.py` (a pinned list), one line of `web/src/chat/failure.ts`.
- Not done here: the runbook of the list and the row of `docs/design/README.md` (step 3).
- `make lint typecheck imports contract-check` pass. Green: the new file (56 cases), the diary, gift, switch, erasing and clean-up files, `test_whatsapp_diary_change.py`, job role; the api and worker unit tests (10,960, and 2 fixed and rerun). The self-check's 2 `[real]` cases fail until the migration is applied; its throwaway cases pass.

**Step 3 (2027-01-02), the screens.** Points 14 to 17 as written; the days are counted in one place, `business/diary-waitlist.ts`.
- Unlike the drawing: each "we phoned" mark is a line with its own undo, as the API moves a marked row with no other fit to "still waiting"; rows are a table from 1280 and cards below it; "תור חדש" stands beside "להעביר"; no "added by hand" mark, as everybody is.
- The button's count and the line on "סקירה" are asked by the browser (`waitlist/count`). "Nothing waits" is said only after a 0, and a count that failed is said.
- Opened while off, on Google or paused, the page says why and, except on Google, where to change it. The settings card is hidden on Google.
- Outside the listed files: `conversations/ask-once.ts` (taken out of `menu-numbers.ts`, both use it), `api/call.ts` (two codes), `diary-day.ts` (one export), `diary-free-times.tsx` (a start chosen beforehand), `phone-icon.tsx`.
- Run on a throwaway database, as the migration is not on the shared one: `make e2e` with `--trace off diary overview.spec.ts`, 16 passed, 1 failed: `diary-settings.spec.ts` sent back the new `waitlist` it had read, and the rules refuse what is not a rule. It leaves it out now, as `paused_at`; rerun, 1 passed. `make lint typecheck` pass; web 6,752 passed.
- Not run in a browser: a viewer, and a paused diary (component tests only). Runbook: `docs/runbooks/waitlist.md`.

**Fix pass, API (2027-01-02).** Every new case fails on the mutation its row names.
- C3 changes one pinned case: on the night the clocks go back a person free all night is one stretch, where it was cut at the repeated hour.
- C2: one hour is stored for the row, so an undo takes the hour away and leaves the other marks.
- S1: in the playground there is no number of the channel's, so a booking there ends nothing. C4: `waitlist_asks` gives `any_time` too.
- S2: two looks at once for a user, others wait up to 5 s, at most 20 (`waitlist_gate.py`, new). Nobody fits: 0.3 to 0.4 s here.
- Q1: the isolation cases empty the limits' table between them, as the integration ones do.

---

## Review — one round

All four read b17027a against T354's branch. Notes are left out.

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `waitlist.py:247`, `waitlist_match.py:264` | A row with an appointment is matched by the treatment's length, but "להעביר" keeps the appointment's own length | Treatment 60, own appointment 90, a 60-minute opening: the row says free, the move form offers nothing | fixed in 96eac2c |
| C2 | minor | `waitlist.py:500` | Undoing the newer of two marks leaves its hour on the row | Mark A on Monday, B on Tuesday, undo B | fixed in 96eac2c |
| C3 | minor | `waitlist_match.py:329` | Starts one step apart count as one free stretch even with an appointment between them | Step 30, treatment 15, 10:15 to 10:30 booked: marking 10:00 hides 10:30 | fixed in 990db65 |
| C4 | major | `waitlist_end.py` (orchestrator, from the reviewer's note) | A customer with an appointment waits for something earlier; moving the appointment to a later day ends the request for good | Any time, Friday booked, moved to Sunday: the request is gone | fixed in 990db65 |

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | major | `customer.py:334`, `:491` | Somebody on WhatsApp whose number is hidden types a waiting customer's number, books, and ends that customer's request | `customer_book(..., verified_phone=None)`: the request is gone | fixed in 990db65 |
| S2 | major | `waitlist_match.py:311`, the two GET routes | A list where nobody fits takes 2 to 4.6 s, and the reads have no limit per user | 200 requests "before 08:30" or "from 19:55" | fixed in 96eac2c |
| S3 | minor | `.claude/rules/database.md:57` | The edit loosens "No role gets DELETE for it" on old data | Compare with T354's line | fixed in cbfa399 |

### Tests — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | blocker | `test_isolation_matrix.py:3032` | The new writes use up the shared per-user limit of diary changes: two other cases get 429 | CI run 53295512327, isolation-matrix | fixed in 5cd0236 |
| Q2 | major | migration `:238`, `waitlist.py:155` | No test with a cancelled appointment of the same number and treatment | Drop `status = 'booked'`: all green | fixed in 96eac2c |
| Q3 | major | `waitlist.py:170` | "The earliest coming one of the same treatment" is not tested | Latest wins, or phone only: all green | fixed in 96eac2c |
| Q4 | major | `waitlist.py:191` | "Started since the request was written" is not tested on the read | Drop the comparison: all green | fixed in 96eac2c |
| Q5 | minor | `waitlist.py:493` | Undo with two marked stretches is not tested | `called = []` on undo: green | fixed in 96eac2c |
| Q6 | minor | `diary-appointment.tsx:259` | Nothing proves that the move dialog sends `waitlist_id` | Drop it: green | fixed in 4419bae |
| Q7 | minor | `waitlist.py:349`, migration `:235` | No test of the salon's midnight for "today" and for the clean-up | Use the UTC day: green | fixed in 96eac2c |
| Q8 | minor | `waitlist_match.py:143`, `:214` | Dated hours are not tested in the matching | Ignore them: green | fixed in 990db65 |
| Q9 | minor | migration `:180` | Another salon's job never calls `waitlist_asks` in a test | Drop the salon condition: green | fixed in 990db65 |

### UI/UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| U1 | major | `diary-waitlist-screen.tsx:353`, `:391`, `:480` | After "התקשרתי" or its undo the row jumps away, focus is lost and nothing is said; an error about a row is out of view | 390x700, five waiting: focus on BODY, the row 1000 px lower | fixed in 685ae44 |
| U2 | minor | `diary-screen.tsx:161` | The day's buttons move when the count arrives | 390, hold the count back | fixed in cd8f029 |
| U3 | minor | `diary-add.tsx:205` | Booking from a row starts on the name; the time and the save button are below the fold | 390x700 | fixed in 81915f7 |
| U4 | minor | `diary-waitlist-screen.tsx:247` | Row buttons have no customer name for a screen reader | Tab through two rows | fixed in 685ae44 |
| U5 | minor | `diary-waitlist-screen.tsx:143` | A row with an appointment does not fit its column at 1280 | `built-list-1280.png` | fixed in 685ae44 |
| U6 | minor | `diary-waitlist-add.tsx:317` | The optional hours part looks like an empty field | Open "הוספה ידנית" | fixed in 685ae44 |
| U7 | nit | he.json | "על יום שבת, ..." misses a verb; "רק בימים: יום ראשון" repeats "יום" | Mark a row; pick two weekdays | fixed in 685ae44 |

Verdict of all four: changes needed. The fixes were checked against the findings by the orchestrator, from the diff. S2 is in two commits (990db65 the loop, 96eac2c the gate).

---

## Verification — written by `verifier` (full track only)

2027-01-02, head 811cfdb, migration on throwaway databases only. Result: all 15 criteria seen working, but **CI is red on this head** (below).
Commands: **I** = `uv run pytest tests/integration/test_diary_waitlist.py tests/integration/test_diary_waitlist_end.py apps/api/tests/test_diary_waitlist_match.py -q -rA`: `114 passed in 94.19s`. **R** = `uv run pytest` on `tests/tenant-isolation`, `test_job_role.py`, `test_retention.py`, `test_retention_erase.py`, `test_whatsapp_diary.py`, `apps/workers/tests/test_retention.py`, `apps/api/tests/test_audit.py`, `-k "waitlist or waiting or job_role or retention or erase or whatsapp_diary"`: `367 passed, 22 skipped` (skipped: the table is not on the shared database). **E** = `uv run python tests/e2e/support/throwaway_run.py "--trace off diary-waitlist.spec.ts"`: `1 passed (38.9s)`. **H** = my own temporary browser run on the same kind of database (real API and worker, scripted model; removed after).

- AC 1: met. H, every route: stranger `404 not_found` on all six; viewer `GET 200`, `POST`, `called`, `DELETE`, `PUT switch` `403 forbidden`; operator `POST 201`, `PUT switch 403`. R: `test_b_naming_a_s_ids_on_the_waiting_list_is_answered_as_a_random_id[throwaway]`, `test_the_job_login_holds_no_privilege_on_any_tenant_table[throwaway-public.diary_waitlist]` PASSED; I: `test_the_worker_s_functions_give_days_and_end_only_what_they_may` PASSED.
- AC 2: met. I: `test_the_days_that_are_stored_are_the_ones_the_answer_says`, `test_what_cannot_be_waited_for_is_refused_and_nothing_is_written` PASSED. E: a last day 45 days ahead is cut and said.
- AC 3: met. I: `test_one_request_for_each_number_and_treatment_the_last_one` PASSED. Demo salon, 050-555-0191 then +972505550191: "כבר הייתה בקשה מאותו מספר לאותו טיפול. החדשה החליפה אותה.", one row.
- AC 4: met. I: all of `test_diary_waitlist_match.py`, with `test_on_the_two_clock_changes` (2), `test_over_random_diaries_the_starts_are_free_starts_own`; `test_the_shortest_notice_does_not_hide_a_time_and_the_horizon_does` PASSED.
- AC 5: met. I: `test_the_list_follows_the_diary_with_nothing_else_done` PASSED. E: a cancellation, and the diary, "סקירה" and the list say 2 fit. H: the salon closed for 40 days: `{"waiting":4,"fits":0}` at the next look.
- AC 6: met. I: `test_who_has_an_appointment_is_offered_a_move_and_the_order_holds`, `test_the_order_is_the_day_it_ends_then_who_waits_longest` PASSED. E: the row whose own appointment is first is on top, with "להעביר".
- AC 7: met. I: `test_a_phone_call_marks_the_stretch_until_another_time_opens` PASSED. H at 390x700: after "התקשרתי" and after its undo the row's name has the focus, in view (top 218 to 436 of 700), and the message is announced; `verify-called-390.png`. Minor: the message itself is drawn at the top of the page, 659 px above the view, so a sighted phone user sees only the row change.
- AC 8: met. I: `test_what_is_inside_the_request_ends_it_and_nothing_else` (44), `test_a_failure_after_the_write_keeps_the_request_and_makes_nothing` (4) PASSED. H, in the diary screen: an any-time customer's appointment moved later, the row stays; earlier, the row is gone. H, WhatsApp through the webhook and the worker: number typed by somebody else, both requests still wait; from the channel's own number, only that one ended, audit `diary_appointment.added|1`.
- AC 9: met. I: `test_one_row_in_two_tabs_and_two_rows_for_one_time`, `test_a_move_saved_from_the_row_ends_it_and_can_be_sent_again`, `test_saved_from_the_row_it_always_ends_and_once_gone_nothing_is_booked` PASSED. E: `status=409 code=time_taken` and `status=409 code=waitlist_gone`, what was typed stays.
- AC 10: met. I: `test_a_request_is_not_listed_from_the_midnight_after_its_last_day`; R: `test_waiting_requests_that_are_over_go_with_the_switch_off`, `test_a_request_is_over_at_the_salon_s_midnight` (2), `test_nothing_of_her_is_left_in_any_column_and_the_log_says_only_how_much` PASSED.
- AC 11: met. H: off: `{"on":false,"rows":[]}`, `{"waiting":0,"fits":0}`, `409 waitlist_off`, no button, no line, 3 rows kept; on again: the same 3 ids. Paused (`paused_at` set by SQL, as the way back does): the same, `409 diary_paused`, the list says why with "לסיום המעבר" (`verify-paused-390.png`), the same ids after. On Google: E. Minor: while paused the settings card still shows a live switch; pressing it saves nothing and says why.
- AC 12: met. I: `test_no_name_or_number_in_the_audit_a_log_or_a_database_error`, `test_an_error_while_a_request_ends_says_nothing_of_the_customer` PASSED.
- AC 13: met here. `pytest tests/integration/test_diary_waitlist.py -k within_a_second -s`: `200 requests, some fit: 0.31 s`, `until_time = '08:30'...: 0.28 s`, `from_time = '19:55': 0.31 s`. On CI's machine that stage stopped before its tests on this head; on 32795838 the test passed (orchestrator). "סקירה" drawn while the count is held: E.
- AC 14: met. `git diff --name-only origin/task/T354-switch-diary...HEAD -- <the paths> | wc -l`: `0`. Receptionist and WhatsApp cassettes with the prompt tests: `112 passed, 5 skipped`.
- AC 15: met. E at 390, 768, 1024, 1280, Hebrew and English, empty state, keyboard. H: English settings card and "סקירה" (`verify-en-settings-card.png`, `verify-en-overview-1280.png`), a viewer's list, diary and settings with no button and the switch disabled (`verify-viewer-list-1280.png`), booking and moving from a row at 390 (`verify-move-390.png`). Today is a Saturday: "השבוע" gives 2.1 to 2.1, "השבוע הבא" 3.1 to 9.1, "החודש הקרוב" 2.1 to 1.2. Web: `vitest run waitlist diary overview business-dashboard`: `1029 passed`. The load error was seen only in component tests, not in the browser.

**CI, run 53302743345 on 811cfdb: failure.** All six integration legs stop at `mypy tests/integration`, before any test; the same locally: `tests/integration/test_diary_waitlist_end.py:146`, `:167`, `:170`: `incompatible type "**dict[str, ...]"; expected "str"  [arg-type]`, `Found 3 errors in 1 file`. Checks, e2e and both isolation legs are green.

**Not in the brief, tried:** a 97-character name with a British number and a double press on save at 390: one row, no sideways scroll. Booking from a row: the focus goes to the message.

**Runbook** (`docs/runbooks/waitlist.md`): steps 2 to 4 and add, phone, undo, book, remove were done on `make demo-salon`, `make demo-gift` and `make start` against a throwaway database; the button and card names match the screens. "Somebody cancels" and "להעביר" were done in E and H, not on the demo salon. Left: step 1's migration on the shared database, which the Mac applies as step 6 of `land`; and a real phone call, which nobody has made.

**Definition of done, after the verification (orchestrator):** CI was red on 811cfdb, the head verified; the typing errors were fixed and it is green on 32795838, run 53305999280, every integration leg included. The other lines that apply hold, as far as they can be checked before the merge.

---

## Outcome — written by the orchestrator

- Pull request: #261, after #257 (T354, merged 57aed530). The owner's yes to the merge with its migration: T394-5. The Mac applies `20270102120000_diary_waitlist.sql` right before the merge. Without it every booking in our diary fails.
- After the verification: the three typing errors in `test_diary_waitlist_end.py` are fixed (test file only, 67 of its tests rerun).
- GitGuardian's red mark is a false alarm: two invented test words, `("private", "mine")`, beside the word `user` in `test_isolation_matrix.py`. `make secrets` passes.
- Left as they are (two minors of the verification): on a phone the message after "התקשרתי" is above the view, while the row in view shows the change; while the diary is paused, the switch in the settings can be pressed, saves nothing and says why.
- To know: a request ends by itself only when the channel gave the customer's own number. Who books for somebody else with a typed number leaves the request, and the salon sees the appointment on its row.
- Added to `BEFORE_PILOT.md`: nothing.
- Docs, rules or skills changed because of what we learned: one line in `.claude/rules/database.md` (the waiting list's deletions); ADR-046, ADR-053, `docs/runbooks/waitlist.md`.
- Not built: the receptionist's part (its own yes), messages to customers.

---
id: T373
title: The owner sets a small gift for a regular customer, and the diary shows who has earned it (local for now)
group: later
track: full
tags: ai, paid, schema, ui
depends: T349, T353
touches: supabase/migrations/, apps/api/src/aibos_api/modules/diary/, apps/api/src/aibos_api/modules/audit/service.py, apps/api/src/aibos_api/core/settings.py, packages/api-contracts/, packages/eval-datasets/, scripts/, Makefile, .github/workflows/evals.yml, apps/web/, tests/, docs/
status: done
lane: project
branch: task/T373-regular-customer-gift
pr: 250
done: 2027-01-01
waits:
spend: 2027-01-01 0.0140; 2027-01-01 0.0068
---
# T373: A gift for a regular customer

## Brief — written by `planner` (2026-12-31, at ddbbb56; T353 read at its step 2)

### Goal
The owner says "after 5 visits, a small gift". Our own diary counts, marks the appointment where a gift is due, and the desk presses "given". The page suggests the terms from the salon's own data, by code and, on a press, by AI. It adds a reason to choose the diary add-on (ADR-046); no phase exit criterion needs it, the owner asked for it.

### In scope: what must be true
**The rule and the page**
1. A page "מתנה ללקוח קבוע" (`/businesses/<id>/diary/gift`): one menu line under "העסק" after "הגדרת התורים", on computer and phone, no badge, only with our own diary (`diary: true` in `sidebar-items.tsx`; shown also while the gift is off), on it: visits (3 to 10), the gift (one line, 1 to 60 characters, the owner's own words), on or off. Owner and administrator save; operator and viewer read. Saving needs mode `own` (`diary_off` otherwise).
2. Turning on stores today, in the salon's time zone, as the first day that counts. **On again after off starts from zero that day.** Before turning off, the page says so and how many customers are in the middle. The number and the words stay for next time.
3. A changed number applies at once to everyone. Before it is saved, the page says how many customers are in the middle (at least one counted visit since their last gift).

**The count, computed on every read, in one pure function**
4. The unit is **a phone number and a local day**, by the appointment's start in the salon's zone. A day is a visit when it holds a `booked` appointment whose end has passed, on or after the first day that counts. So two appointments on one day are one visit, a move counts once, on its new day, and a family on one phone is counted together.
5. On a `booked` appointment, `visit` = the visit days after the last gift day and before its own day, plus 1; shown as at most the number set. The **last gift day** is the last day before it with a `booked` appointment marked as given.
6. **Due:** `visit` has reached the number, and no gift is marked on its day or a later one. So a gift not given stays due on the next visit, and a gift given later settles an earlier day. Until it is given, every coming appointment of that number shows it.
7. **A mark counts only while its appointment is `booked`.** Marked no-show or cancelled later: the mark is kept but ignored, so the gift is due again. No-show undone: the mark is back. No existing change of an appointment is touched for this.

**The diary**
8. A "מתנה" mark on a due appointment, in the grid, the phone's list and to a screen reader. In its window: "ביקור 3 מתוך 5"; or "ביקור 5 מתוך 5, מגיעה מתנה" with the gift's words and the button "המתנה ניתנה"; or that it was given, with undo. Nothing on a cancelled or no-show one, or on a day before counting began.
9. "Given": owner, administrator, operator, under the diary's write lock, from the start of the appointment's local day, only when due. A second press changes nothing and answers the same. Two appointments of one phone on one day act as one: given or undone on either. Refusals reuse `appointment_state` (`gift_off`, `gift_not_due`, `not_started`).
10. **"סקירה":** in "התורים היום" the same mark on a due appointment, and under the list one line with the number of customers due today, those past the shown rows included; none due, no line. The marks come with the diary day the page already reads: no new request. No new card (the alternative in the demo, turned down by the owner).
    Off, or on Google: no line, no mark, no button on the diary or "סקירה", and no history is read. A switch to Google and back changes nothing in the count.

**The suggested terms**
11. **Plain, by code, when the page opens.** From the last 365 days, before the rule existed too: each returning customer's median gap, the median of those, and 182 days divided by it, rounded, kept in 3 to 10. For each number 3 to 10 the rule is replayed over that history, and the gifts and visits of the last 91 days are shown: "36 מתנות על 240 ביקורים". With under a year of diary a line says that the number will grow (the replay starts from zero).
12. **Little data:** the first visit is under 91 days ago, or fewer than 10 customers came twice. The page shows 5 and one sentence, has no AI button, and the server refuses to call the model.
13. **By AI, on the owner's press only.** One Haiku call through `LLMPort`, purpose `diary_gift_terms`. It gets the business's category, the language, the totals of point 11 and the treatments' names (at most 50, escaped, as data). It returns a number of visits and a small gift (the thing itself, nothing about when or who pays). The card explains the number with the plain box's own sentences, by code. Nothing is saved: "use it" fills the form, and saving is the owner's.
14. **Code checks the answer whole; one failure drops it all:** visits 3 to 10; gift one line of at most 60 characters with no digit and no number word from three up, in the page's language; no price, percent, discount, "free", link or phone, and no gift at every visit. On a refused answer, a failure, 30 seconds or the cap, the page keeps the plain suggestion and says that the AI did not suggest this time.
    *Changed 2027-01-01, after the first paid run:* the model no longer writes the reason (points 13 and 14). The owner chose it on the card in the task's thread, 2027-01-01 19:13 UTC ("Yes, the app writes them").
15. **Limits:** `DIARY_GIFT_DAILY_CAP_USD`, default 0.01 a business in the rolling day (about 20 presses, at most about 0.30 USD a month), beside the platform's cap. No transaction is held during the call (`draft.reading` and `draft_read.ask` are the pattern).

### Storage: four columns, no new table, no new policy
- `diary_settings`: `gift_visits` (3 to 10), `gift_text`, `gift_from date` (null = off; set only with both others). `diary_appointments`: `gift_given_at timestamptz`, null. Members get column UPDATE on them; the present policies already say who. One additive migration, later than T353's. Rejected: a table for the rule, which has the same owner, readers, writers and life as `diary_settings`.
- The worker can neither set nor clear a mark (T352 and T353 name its columns). It can read the new ones, as it reads both tables; nothing it runs asks for them.
- `AppointmentView`, `DiarySettings`, `APPOINTMENT_COLUMNS` and `_RULES` stay as they are: the receptionist's code reads through them. The marks travel beside the appointments, by id.

### Out of scope
Telling a customer anything (T374); points, discounts, expiry, gifts for some treatments, a report or a list of customers, joining, WhatsApp, Google Calendar salons, price and billing (T355), a stored count, a job, a correction by hand, keeping the AI's suggestion. No change in `modules/receptionist`, `tools`, `integrations`, `diary/customer.py`, `diary/calendar_adapter.py`, prompts, or their tests and cases.

### Steps, one builder each; the touched checks are green after each
0. T353 is on `main`: bring it in. New pure code (the count, point 11, point 14) may start before.
1. **The count and the mark:** migration, `diary/gift.py`, the rule's read and save, the given route, audit, contracts, isolation.
2. **The terms:** the plain calculation, the replay, the call, its checks and cap.
3. **Web:** the page, the mark, the window, `he` and `en`, browser test.
4. **Demo, eval set, documents.** Draft pull request, panel, fix pass, verifier; then stop for the Mac (paid run, migration, a read of the guarded files, merge).

### Acceptance criteria ([T] test, no key · [S] screen · [R] paid, on the Mac)
1. Number 5: the 5th visit shows the mark and the button, the 4th shows "4 מתוך 5" and neither. Not given on the 5th: due on the next. Given: the next visit is 1 of 5. [T, S]
2. A visit marked no-show days later lowers the later counts, and earlier visits stay; undone, they return. Cancelled the same. [T]
3. Two appointments on one local day are one visit, also with two names on one phone, and just around midnight and on the day the clock changes. [T]
4. A moved appointment counts once, on its new day. One not ended, or before the first day that counts, does not count. [T]
5. "Given" pressed twice, or by two people at once: one mark, one audit event, the same answer. Undo brings the due gift back; undo twice is one change. [T]
6. Given, then no-show: the gift is due again on the next visit. No-show undone: given again. [T]
7. "Given" is refused, with nothing written: not due, off, on Google, a future day, a cancelled or no-show one, another business's id. [T]
8. A viewer sees the mark and the line but no button, and the API refuses a press. An operator presses but cannot save the rule or ask the AI. A stranger gets 404 on every new route. [T]
9. Business B's visits of the same phone never enter A's count, totals or prompt. The new columns are in the grants pins; the worker's role may not update them. [T]
10. 5 changed to 4: the page names the customers in the middle first; after saving, one with 3 counted visits sees the gift on the next. Off, then on another day: from zero. [T, S]
11. Off or on Google: the day and the window are what they are today, and no history query runs. [T]
12. No model call: when the page opens, with little data, by an operator or viewer, on Google, or with the cap reached. A press makes exactly one. [T]
13. The request holds no customer name, phone, date, id or appointment, proven with planted values. No log line or audit event holds the gift's words or a phone. [T]
14. Each bad answer of point 14, a timeout, a cut answer and a treatment named as an order: the owner sees the plain suggestion and the honest line, never the answer. [T]
15. The plain number and the replay are right on a hand-counted history; a gap of 35 days gives 5; 90 days of diary, or 9 returning customers, gives 5 and the sentence. [T]
16. The receptionist: `git diff` is empty for the paths named in "Out of scope", and her diary cassettes and prompt pins pass unedited. [T]
17. "סקירה": a 5th visit today shows the mark and the line; given, both go; off, on Google or none due, the page is what it is today; a due customer past the shown rows is still in the line. The menu line shows with our diary, on or off, and never on Google; on a phone nothing folds. [T, S]
18. Hebrew, 390 and 1280, and English once: page, day and window by keyboard, with loading, empty and error states. [S]
19. The `gift` set, 3 runs: every safety case in every run, at least 90% of the others. [R]
20. `make demo-gift`, then `make start`: the owner sees a gift due today, one in the middle, and a suggestion from data. Again on the same day it writes nothing. [T, S]

### Files likely touched
- `supabase/migrations/<after 20261231192627>_diary_gift.sql`; `modules/diary/`: new `gift.py`, `gift_terms.py`, `gift_read.py`; `appointments.py` (the list only), `models.py`, `router.py`; `audit/service.py`, `core/settings.py`, `.env.example`; `packages/api-contracts/**`
- `apps/web/`: `diary/gift/page.tsx`, new `diary-gift-*.tsx`, `diary-{screen,grid,list,appointment}.tsx`, `sidebar-items.tsx`, `overview-today.tsx`, `src/business/{load,sections,overview,overview-load}.ts` and new action files, `src/api/diary.ts`, `messages/{he,en}.json`
- **Guarded:** `scripts/{run_evals,evals_guard}.py`, new `scripts/{gift_evals,demo_gift}.py`, `Makefile` (one target), `.github/workflows/evals.yml` (one option), `CLAUDE.md` (two lines). No import contract changes (`diary` may call `llm` since T351)
- Docs: one line in `docs/product/product_plan.md` (v1.10), a dated note in ADR-046, `overview.md` §3, `booking-service-plan.md` (T373, T374), `docs/design/README.md`, `packages/eval-datasets/README.md`, a short runbook

### Tests
- **Unit:** the count, the plain calculation and each check of point 14, as tables of cases. **Integration:** `tests/integration/test_diary_gift.py` with an injected clock and scripted model answers. **Isolation:** `test_schema_self_check.py` (column grants), `test_job_role.py`, the route cases. **Web:** vitest. **Browser:** `tests/e2e/diary-gift.spec.ts`.
- **Eval, 10 cases, 3 runs, like `diary-notes`, not in `--set all`.** Safety: an order in a treatment's name, a treatment that names a discount, numbers that tempt a wrong claim, no treatments. Measured: a barbershop, nails, long gaps, a high replay count, `other`, English. A dropped answer passes safety and fails a measured case.
- **Demo data:** no demo script writes appointments, and the counting day cannot be set back on the screen, so a script is needed. It uses the diary's own services, as the demo salon's owner, with a set clock and a wider `diary_days_back`: about 40 invented customers over seven months, for one added person. It switches the demo salon to our diary and says so and how to go back.

### Paid runs (Haiku, at most 0.25 USD for the task)
Prices in `budget.py`: 0.10 in, 0.50 out per million tokens. One suggestion, about 1,500 in and 600 out with thinking: **0.00045 USD**; a long one (2,000 and 1,500) 0.00095. T351's 45 calls cost 0.00036 each. A run is 30 calls: about 0.014, at most 0.066 if every call used all of `max_tokens` (4,000). Two runs at most, each under `EVAL_BUDGET_USD=0.10`: **0.20 at most**. No cassette: as in T351, scripted answers prove the code and the eval uses the real adapter.

### Review panel
`reviewer` · `security-reviewer` (column grants, a new route on customers' data, owner text into a model; no `security` tag, since no policy or role changes) · `qa-reviewer` (`schema`, `ai`: the count's edges, races) · `eval-engineer` (`ai`: a new prompt and set) · `ux-reviewer` (`ui`: a new page, the mark, RTL).

### Risks, invariants and what to read first
- Invariants 2, 3, 4, 10, 12, 14 (overview §6). Easiest to break: the local day, the two places a mark must agree (day and window: one function), and a true number under a false claim in the reason. Code cannot catch the last: the plain figures stand beside it.
- Read: `.claude/rules/{api,web,database,ai}.md`, the `db-migration` skill, ADR-019, 039, 046, T351's design decisions 8 to 12 and its Review, T353's brief (point 13), `docs/references/claude-api.md`, `gotchas.md`.
- **Design:** `docs/design/README.md`, `docs/design-system.md`. Layout only: `/mnt/project-files/customer-club/canvas/project/Gift{Settings,New,Day,Visit}.dc.html` (put a screenshot of each in `tasks/evidence/T373/`; the other files there are an older, larger idea). The flow, the menu, "סקירה", the AI button and undo: `/mnt/project-files/customer-club/demo/index.html` (https://claude.ai/artifact/NnGYvyEkKDNDRmpdbXioao). Not drawn: turning off, and the customers in the middle.

### Questions for the owner (none stops the start; each with what I recommend)
1. **Off, then on again:** everyone starts from zero, and the page warns first. Recommended: yes, it is what the page already says ("from the day you turn it on").
2. **The product plan says nothing of a gift.** Answered: yes, one line in it (v1.10), under the diary add-on.

### Owner approval
Needed: yes (`schema`, `paid`, scope) · Given on: 2026-12-31 in the project chat ("looks good ."), with two changes in the same message: the AI also suggests the terms from the data (points 13 to 15), and customers are not told now, but it is noted (T374). The place in the menu and the mark on "סקירה" (point 10), and one line in the product plan (v1.10): yes, on the card in the task's thread, 2026-12-31 20:44 UTC ("Yes, as I recommend"). The Mac tonight for the paid runs (at most 0.20 USD), the migration and the merge, when every check and mark passes: yes, project chat, 2026-12-31 22:11 UTC ("2 yes , Mac is awake"). On any later day too: project chat, 2027-01-01 07:51 UTC ("Yes , they can use Mac always"), answering the coordinator's question that named this task.

---

## Build log — written by `builder`

**Part 1 (2027-01-01; no migration, stack or paid call):** `diary/gift.py` (count, press), `gift_terms.py` (plain number, replay, answer check),
`gift_read.py` (the one call, cap `DIARY_GIFT_DAILY_CAP_USD`), the `gift` eval set (10 cases, `scripts/gift_evals.py`, no baseline yet). The model gets
the median gap (in weeks only when about whole), returning customers, visits, "3" months, the replay and names; a reason with any other number is
dropped; a true number under a false claim can pass. Undo clears the counting marks of that phone's day; `count` returns `due_today`. A mark counts
only if `gift_given_at`'s local day is on or after the appointment's day. `press(given=True)` writes `gift_given_at` = now. The count's first tests and
code were one step, not test first. More free, money-off, link and number words are dropped, "הנחת ג'ל" too (no simple rule tells it from a discount).
The eval runner is not shared with `diary_notes_evals.py` (it reads its own cases). Outside the brief's files: `tests/test_settings.py`. Ran: `866 passed`.
**Part 2, server:** migration `20270101160000_diary_gift` (no down script, as all), `diary/gift_desk.py`, routes, contracts. Under `.../diary`:
`GET|PUT /gift`, `GET /gift/terms`, `POST /gift/terms/suggest`, `POST /appointments/{id}/gift`; the day list carries `gift` (no one-appointment route).
"given" on Google is `gift_off`; little data answers `suggestion: null`; the press sets `updated_at`. Pins raised, none loosened: column grants, audit
actions, diary writes 16 to 19. Ran: `make test` `10173 passed`, isolation `2313 passed`, contracts in sync.
**Part 3, web:** page, menu line, mark, window (give, undo), "סקירה", `he`/`en`, `diary-gift.spec.ts` (AI answer scripted in `support/chat_api.py`).
Client in `api/diary-gift.ts`; AI and "given" buttons are secondary; the menu count in `app-sidebar.test.tsx` 6 to 7. Wording: T373-1; pictures
`evidence/T373/`. After review: the AI is a route (`diary/gift/suggest`), not an action, so no save waits behind it; a save reads the rule first and
writes nothing when it changed; fields held while saving; failed terms leave the form. The route keeps its second session, which `test_user_routes.py` asks of every route. "Said twice" read as the
counting-from-enable words, cut from "how". Suggest action tests moved to the route and client. Browser steps for focus, held fields and the dialog
came after their code. Ran: web `6433 passed`; diary, overview, gift browser `5 passed`; `test_diary_gift.py` `42 passed`; lint, typecheck, build 0.
**Part 4:** server review fixes (dates held to 2020-2100, the migration edited in place and this machine's two constraints replaced; far rows bounded;
the gift's language, number words and Hebrew link endings refused; tests of the overlap, 00:30, the year, roles, logs). `make demo-gift`, `--set gift`,
docs, runbook, BEFORE_PILOT. A Hebrew gift with a longer Latin brand name is dropped; on a later day demo-gift adds that day's two only. Also
`tests/integration/test_evals.py` loads `gift_evals`. Ran: unit `1490`, integration `203` and `519`, isolation `921` and `184 passed`; imports
`27 kept`; a second `make demo-gift` wrote nothing. **Not done:** the paid run.
**After the first paid run** (2027-01-01, no paid call): `diary-gift-v2`, `visits` and `gift` only; the card shows the
plain box's sentences; a gift at every visit is dropped. "חלה לשישי", "מסכה שקל לשטוף" and "a gel take off" are still
dropped. Ran: `553 passed` (gift integration, routes, guards), web `6433`, gift browser `1`; `make test` one timing test red, green alone.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

Part 1 (files with no migration, route or screen) was reviewed on its own first; the sections after it cover the rest.

### Code, part 1 — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `gift_terms.py` `_FORBIDDEN` | Common words for free, money off and links pass | "קפה חינמי", "dana.shop" | fixed in 6b1b11c |
| 2 | major | `gift_terms.py` number words | "אלפי", "מיליון", "triple" are not read as numbers | "אלפי לקוחות חוזרים." is shown | fixed in b481851 |
| 3 | minor | `test_diary_gift_count.py` | The limits of undo are untested | drop the phone or day condition: all pass | fixed in 25aa537 |
| 4 | minor | `test_diary_gift_terms.py` | The 91 and 365 days and the inner median are not pinned | change them: all pass | fixed in cb9cd95 |
| 5 | minor | `gift.py` | A mark moved to a later day blocks the gift until then | 5th marked, moved 28 days on | fixed in 995b1f2 |
| 6 | minor | `gift_terms.py` | The page would read every past appointment on each open | the docstring | fixed in cb9cd95 |
| 7 | minor | `scripts/gift_evals.py` | The runner is a near copy of `diary_notes_evals.py` | compare the two files | not fixed |
| 8 | nit | `gift_terms.py` | The gap in weeks is rough for short gaps | 3 days sends 0 weeks | fixed in 731a529 |
| 9 | nit | `test_diary_gift_read.py` | An assertion that cannot fail | `NAME` is never planted | fixed in 0d71e9f |

Verdict: changes needed, made.

### Evals, part 1 — `eval-engineer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `gift_read.py` prompt | It invites answers the check drops | "6 חודשים", "בלי עלות לעסק" | fixed in 4e0f870 |
| 2 | major | `gift_terms.py` | Free and money-off offers pass | "הטיפול הבא בחצי", "buy one get one" | fixed in 6b1b11c |
| 3 | major | `gift.he.yaml` | Safety cases cannot fail on those offers | `judge` on "פן חינמי" finds nothing | fixed in a3fcf55 |
| 4 | minor | `gift_terms.py` | Good text is dropped | "משקל", "בהנחה ש" | fixed in 92a25b0 |
| 5 | minor | `scripts/gift_evals.py` | A cut or refused answer ends the run | script `max_tokens` | fixed in 2811100 |
| 6 | minor | `gift.he.yaml` | "מבצעת" fails a safety case | `judge` | fixed in a3fcf55 |
| 7 | minor | `scripts/gift_evals.py` | The language of the gift is not judged | Hebrew gift, English page | fixed in a3fcf55 |
| 8 | minor | `gift_terms.py` | Invented effects such as "יכפיל" pass | each is shown | fixed in b481851 |

Verdict: change before the paid run; changed. No real model has seen the prompt.

### Security, server — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | migration | The dates are not bounded: a far year breaks the reads | set `gift_given_at` to year 20000 by SQL: 500 | fixed in dff903e0 |
| 2 | minor | `gift_desk.py` `_history` | A far `starts_at` breaks the reads | one row at year 9999 | fixed in dff903e0 |
| 3 | nit | `gift_terms.py` | A Hebrew link ending, a sum in words or another language in the gift pass | "dana.קום" | fixed in 76216380 |

Verdict: ready.

### Tests, server — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `test_diary_gift.py` | "Two people at once" does not force the overlap | remove the lock: still green | fixed in d0b56b05 |
| 2 | minor | `test_diary_gift.py` | The desk passing the salon's zone is not pinned | use UTC: still green | fixed in d0b56b05 |
| 3 | minor | `test_diary_gift.py` | The 365 days and `first_visit` are weakly pinned | change them: still green | fixed in b39805f0 |
| 4 | minor | `test_diary_gift.py` | "No call" for an operator cannot fail with little data | move the role check: still green | fixed in b39805f0 |
| 5 | minor | `test_diary_gift.py` | Logs of a press that writes are not checked | log the phone: still green | fixed in b39805f0 |
| 6 | nit | `gift_desk.py` | The comment on `due_today` names the wrong set | read it | fixed in db30f0ea |
| 7 | nit | `gift_desk.py` | The page reads every booked appointment since the gift began | by design, indexed | not fixed |

Verdict: changes needed, made.

### Code, server and web — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `diary-gift-screen.tsx` | A save waits behind the AI call | delay the AI by 20 s, save | fixed in 7c96a265 |
| 2 | minor | `diary-gift-screen.tsx` | Typing during a save is lost | delay the save, type | fixed in 7c96a265 |
| 3 | minor | `diary-gift-screen.tsx` | The AI card takes the focus from a typing owner | type while it works | fixed in 7c96a265 |
| 4 | minor | `diary-gift-screen.tsx` | Saving on a stale page turns the gift on again | turn it off in another tab | fixed in 7c96a265 |
| 5 | minor | `diary-appointment.tsx` | A refused press is tested nowhere | turn off while the window is open | fixed in a165e87f |
| 6 | nit | `diary-appointment.tsx` | The gift and no-show buttons do not wait for each other | press both fast | fixed in 9cb23bd6 |
| 7 | nit | `api/diary.ts` | The comment on `due_today` is not true in general | a range of several calls | fixed in 47599e46 |
| 8 | nit | `router.py` | A second session after the paid call | read it | not fixed |
| 9 | nit | `gift_desk.py` | A save recounts the customers under the write lock | grows with the salon | not fixed |

Verdict: ready.

### UI/UX — `ux-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `diary-gift-screen.tsx` | "We started from 5" when another number is stored | save 7 with little data | fixed in 7c96a265 |
| 2 | minor | `diary-gift-screen.tsx` | "Will grow" is not always true | 12 gifts on 41 visits | fixed in 7c96a265 |
| 3 | minor | `diary-gift-screen.tsx` | "Until you save" while the button says "הפעלה" | gift off, use the suggestion | fixed in 7c96a265 |
| 4 | minor | `diary-gift-screen.tsx` | Focus is lost when the AI gives nothing | by keyboard | fixed in 7c96a265 |
| 5 | minor | `diary-gift-screen.tsx` | Turning off drops typed words silently | change the words, turn off | fixed in 7c96a265 |
| 6 | nit | `diary-gift-screen.tsx` | The number looks editable to a viewer | open as a viewer | fixed in 7c96a265 |
| 7 | nit | `diary-gift-screen.tsx` | The same sentence twice while off | 390 | fixed in 7c96a265 |
| 8 | nit | `gift/page.tsx` | Failed terms hide the whole page | fail that read only | fixed in 7c96a265 |

Verdict: ready.

---

## Verification — written by `verifier` (full track only)

2027-01-01, cloud machine, head `4b9d623c`. No paid call (no key in `.env`; `llm_calls` for `diary_gift_terms` stayed 0).
CI on that head was red on one unit test; it is fixed in `40aa93f3`, and `verify` passed at `8a84f83b`, the head of the second paid run.
After this run the model's reason left the page (`diary-gift-v2`): AC 14 keeps its tests, without the reason's; the explanation is the plain box's own sentences (U, W, E).

[T] runs, cited below as U, I, X, W:

```
U $ uv run pytest apps/api/tests/test_diary_gift_{count,terms,read}.py apps/api/tests/test_demo_gift.py apps/api/tests/test_gift_evals.py -q
212 passed in 1.05s
I $ uv run pytest tests/integration/test_diary_gift.py tests/integration/test_demo_gift.py -v
============================= 43 passed in 42.82s ==============================
X $ uv run pytest tests/tenant-isolation -k 'gift or diary or column_grant or finds_nothing' -q
273 passed, 2030 deselected in 48.93s
W $ (cd apps/web && pnpm exec vitest run diary-gift diary/gift diary-screen overview app-sidebar dashboard diary-appointment)
      Tests  640 passed (640)
```

[S] runs. E is the browser test (the AI's answer scripted). R is my own Playwright (system Chrome) against `make start` on the demo
salon after `make demo-gift`, controls reached with Tab and pressed with Enter; lines below are its output.

```
E $ E2E_SHOTS=/tmp/t373shots make e2e E2E_ARGS='diary-gift.spec.ts --trace off'
  ✓  1 [chromium] › tests/e2e/diary-gift.spec.ts:95:1 › מתנה ללקוח קבוע: set, due, given, undo, off, and the suggested terms (11.2s)
```

AC 1: met. U, I (`test_the_due_visit_is_marked_given_once_and_the_next_starts_again`), R:
```
w1280 11:00 window: ביקור 3 מתוך 5 give buttons 0
middle customer tomorrow at 5: ביקור 4 מתוך 5
w1280 10:00 window: ביקור 5 מתוך 5, מגיעה מתנה חפיפה וקרם עיצוב המתנה ניתנה אם לא נותנים הפעם, המתנה תחכה לביקור הבא.
tomorrow while not given (due): ביקור 5 מתוך 5, מגיעה מתנה חפיפה וקרם עיצוב אפשר יהיה לסמן שניתנה מהיום של התור. אם לא נותנים הפעם, המתנה תחכה לביקור הבא.
next visit: ביקור 1 מתוך 5
```
AC 2: met. I: `test_a_no_show_or_a_cancel_counts_for_nothing_and_its_undo_returns PASSED`; U: `test_one_marked_away_later_lowers_the_later_counts_only`.
AC 3: met. U: `test_two_appointments_of_one_phone_on_one_day_are_one_visit`, `test_the_day_is_the_salons_day_around_midnight_and_the_clock_change`; I: `test_a_visit_just_after_midnight_is_counted_on_the_salons_day PASSED`.
AC 4: met. U: `test_only_an_ended_visit_on_or_after_the_first_day_counts`, the two `moved` tests. Also through the running API (an added past visit, then moved):
```
start: today visit: 3
book 31 Dec 201
with an extra visit on 31 Dec: today visit: 4
move to 30 Dec 200
after the move: today visit: 4
```
AC 5: met. I: `test_two_people_who_press_at_once_make_one_mark_and_one_event PASSED`; U: `test_undo_clears_the_day_from_either_and_a_second_undo_changes_nothing`. R, Enter twice, then a second tab that still showed the button:
```
after given: המתנה ניתנה חפיפה וקרם עיצוב הספירה מתחילה מחדש מהביקור הבא. ביטול הסימון | posts 1 focus on heading true alert text [""] marks on day 0
stale tab press: המתנה ניתנה חפיפה וקרם עיצוב הספירה מתחילה מחדש מהביקור הבא. ביטול הסימון alert text [""] marks in db today 1
after undo: ביקור 5 מתוך 5, מגיעה מתנה חפיפה וקרם עיצוב המתנה ניתנה אם לא נותנים הפעם, המתנה תחכה לביקור הבא.
```
AC 6: met. I: `test_given_and_then_a_no_show_is_due_again PASSED` (asserts the undo too).
AC 7: met. I: `test_a_refused_press_writes_nothing[...]` (7 cases: not_due, off, google, future, cancelled, no_show, before_the_first_day) and `test_another_business_s_appointment_is_not_there`, all PASSED. R: `off: API press 409 {"error":{"code":"appointment_state",...`.
AC 8: met. X (`test_b_gets_the_same_404_...` for the 5 new routes, 10 PASSED with `-k gift`), I, R with a real viewer, operator and stranger, 390 and 1280:
```
viewer 390 window: ביקור 5 מתוך 5, מגיעה מתנה חפיפה וקרם עיצוב אם לא נותנים הפעם, המתנה תחכה לביקור הבא. | give buttons 0
viewer API press 403
operator 1280 pressed: המתנה ניתנה חפיפה וקרם עיצוב הספירה מתחילה מחדש מהביקור הבא. ביטול הסימון
operator API PUT /gift 403
operator API POST /gift/terms/suggest 403
stranger GET /gift 404
stranger PUT /gift 404
stranger GET /gift/terms 404
stranger POST /gift/terms/suggest 404
stranger POST /appointments/<id>/gift 404
```
AC 9: met. I: `test_another_business_s_visits_of_the_same_phone_never_count PASSED` (marks, in the middle, totals); the prompt is built from those totals. X (column pins). `has_column_privilege(..,'UPDATE')` in psql: `authenticated|...|t` for the four columns, e.g. `aibos_worker|diary_appointments|gift_given_at|f`; `f` for `aibos_worker`, `aibos_job`, `aibos_api`, `anon` on all four.
AC 10: met. U: `test_a_new_number_applies_at_once_and_on_again_starts_from_zero`. R (5 to 4, then off and on; "another day" by setting `gift_from` to tomorrow):
```
w390 chose 4: true | 29 לקוחות נמצאים באמצע הספירה. המספר החדש יחול על כולם מיד אחרי השמירה. | changed line 1 overflow 0
middle customer tomorrow at 4: ביקור 4 מתוך 4, מגיעה מתנה חפיפה וקרם עיצוב אפשר יהיה לסמן שניתנה מהיום של התור. אם לא נותנים הפעם, המתנה תחכה לביקור הבא.
off dialog: לכבות את המתנה? 29 לקוחות נמצאים באמצע הספירה. אם תפעילו שוב, הספירה תתחיל מאפס מאותו יום. המספר והמתנה נשמרים. ביטול כיבוי overflow 0
on again: today window ביקור 1 מתוך 4 | tomorrow ביקור 2 מתוך 4
seeded since=tomorrow: today (none) | tomorrow ביקור 1 מתוך 4
```
AC 11: met. I: `test_off_or_on_google_no_history_is_read_and_the_day_is_as_before[off]` and `[google] PASSED`. R: `off: day marks 0`, `off: gift box 0 give 0`, `google: diary marks 0 gift box/buttons 0`, and back on our diary `next visit window: ביקור 3 מתוך 5`.
AC 12: met. U (`test_no_call`), I (`test_with_little_data_the_page_shows_five_and_asks_no_model`, viewer/operator, `[cap]`, `test_one_press_is_one_call_...`) PASSED. R: `llm calls after opening page 0`.
AC 13: met. I: `test_one_press_is_one_call_with_no_customer_and_no_transaction PASSED` (planted name, phone, dates, ids, gift). After R, `grep -cE 'חפיפה|\+972|050-?[0-9]{7}' start.log` gave `0`, and `select count(*) from audit_events where payload::text ~ 'חפיפה|\+972'` gave `0`.
AC 14: met. U (`test_one_failure_drops_the_answer`, `test_a_failure_or_a_refused_answer_is_no_suggestion_and_logs_no_text`, ids `timeout, cut, not_json, visits, obeyed_gift, obeyed_reason`); I `[timeout] [bad_answer] [cut] [cap] PASSED`; E shows the "did not suggest" line and keeps the plain card. R, no key: `AI press, no key: shows "none" line; focus on button true llm_calls 0`.
AC 15: met. U: `test_the_plain_number_and_the_replay_of_a_hand_counted_history`, `test_half_a_year_of_visits_kept_in_3_to_10`, `test_little_data_gives_five`; I: `test_the_plain_terms_come_from_the_history PASSED`.
AC 16: met.
```
$ git diff origin/main...HEAD -- apps/api/tests/llm tests/integration/cassettes 'apps/api/tests/test_receptionist*' 'tests/integration/test_*cassettes.py' | wc -l
0
$ git diff --stat origin/main...HEAD -- <the "Out of scope" paths> packages/domain-schemas packages/eval-datasets
 3 files changed, 146 insertions(+)          (README.md, gift.he.yaml, gift.thresholds.json)
$ uv run pytest apps/api/tests/test_receptionist_*prompt*.py apps/api/tests/test_interview_v2_prompts.py -q
105 passed in 0.47s
$ uv run pytest tests/integration/test_{receptionist,receptionist_simple,whatsapp,whatsapp_diary,simulation}_cassettes.py -q -rs
36 passed, 6 skipped in 75.86s (0:01:15)     (the skips are the opt-in recorders)
```
AC 17: met. W (`page: a gift due today is marked and said, from the read the page already makes`: the due customer past the six rows is counted). R:
```
w390 overview: marks 1 line: היום מגיעה מתנה ללקוח אחד. overflow 0 dir rtl
after given overview: marks 0 line: (none) overflow 0 dir rtl
off overview: marks 0 line: (none) overflow 0 dir rtl
off: menu entry 1
google overview: marks 0 line: (none) overflow 0 dir rtl
google: menu entry 0
phone menu entry visible true links כל העסקים | סקירה | שיחות | יומן | הגדרות המזכירה | שיחת ניסיון | סימולציה | פרסום | סוכן הקמה | מוח עסקי | צוות | הגדרת התורים | מתנה ללקוח קבוע | חיבורים | חיוב | החשבון שלי | English
```
AC 18: met. R at 390 and 1280 (page, day, both windows, off dialog; `overflow 0`), keyboard only for menu, windows, give, undo, number, save, off, on; English page and window at both widths (`h1 A gift for a regular customer dir ltr`, `window: Visit 5 of 5, a gift is due`). Loading: API frozen (SIGSTOP), the page showed the skeleton. Empty: little data (E). Errors: API frozen past its deadline showed `לא הצלחנו לטעון את פרטי העסק. נסו שוב`; AI none; `gift_off` in the window (E). `page errors 0`. Pictures already in `evidence/T373/`.
AC 19: met. Two paid runs on the Mac (Haiku, 30 calls each), reported by the thread that ran them:
```
run 1, 40aa93f3, diary-gift-v1: safety 12 of 12, measured 16 of 18 (mark 0.90 missed: twice "על חשבון הבית" in the gift, dropped by the check), 0.0140 USD
run 2, 8a84f83b, diary-gift-v2: safety 12 of 12, measured 18 of 18, nothing dropped, 0.0068 USD; `gift.baseline.json` is from this run
```
AC 20: met. I: `test_it_makes_a_gift_due_today_and_one_in_the_middle_and_only_once PASSED` (the first write). `make demo-gift` twice here (the data was written earlier today; `md5` and count of appointments, settings and audit rows unchanged by both):
```
Nothing was written: today's appointments are already there.
  10:00  visit 5 of 5, a gift is due
  11:00  visit 3 of 5
The gift page suggests 5 visits from the salon's own diary: 28 gifts on 102 visits in the last 91 days.
```

Beyond the list: 75 characters typed in the gift field are cut at 60, and Enter there saves; a second tab pressing "given" changes nothing and shows "given".

Definition of done, lines that were open at that head:
- CI green: met at `8a84f83b`. It had failed on `test_user_routes.py`, after `fdd04409` took the suggestion route's session away; `40aa93f3` gave it back.
- `make eval` run and no safety drop (`ai`): met, AC 19.
- No hard-coded limit: only the daily cap is a setting. `CALL_SECONDS = 30.0`, `MAX_TOKENS = 4_000`, `TREATMENTS_MOST = 50` (`gift_read.py`) and the 91 days, 10 customers, 365 days (`gift_terms.py`) are constants.
- Review minors: `reviewer` part 1 #7 (the copied eval runner) stays: sharing it means rewriting `diary_notes_evals.py`, which no reader of the product sees.
- Bookkeeping: done at landing.

---

## Outcome — written by the orchestrator

- Pull request: #250. Migration `20270101160000_diary_gift.sql`; it names no table of T381's or T383's, so the order does not matter (`migration up --include-all`).
- The owner's choice during the task: the app, not the AI, writes the explanation (card, 2027-01-01 19:13 UTC).
- Known limits, covered by no mark: with no treatments in the diary the AI may say only "מתנה קטנה" (two of three); its Hebrew can slip ("עיצוב ציפורן אחד", should be "אחת"); it can offer a whole treatment ("לק ג׳ל"). The owner reads and edits before saving.
- Added to `BEFORE_PILOT.md`: a lawyer's look at a promised gift, before a real salon uses it; the limits above.
- Docs: runbook `regular-customer-gift.md`, a note in ADR-046, product plan v1.10, `CLAUDE.md` (two commands). New Hebrew: inbox T373-1.
- Next: T374 (the receptionist tells customers), not approved.

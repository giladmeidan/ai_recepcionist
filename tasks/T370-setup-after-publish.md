---
id: T370
title: The setup agent stays useful after publishing: tell it what changed, and see which details it did not record
group: upgrades
track: full
tags: ai, ui, schema
depends: T364, T365
touches: `apps/api` (onboarding), `apps/web`, `supabase/migrations`, `tests`
status: done
lane: project thread T370
branch: task/T370-setup-after-publish
pr: 233
done: 2027-01-01
waits:
spend: 2027-01-01 0.0693
---
# T370 — The setup stays useful after publishing

Number 11 of 12 in the order of T360 to T371 (owner, 2026-12-31).

## Brief

### Goal
After the first publish the owner still tells the setup agent what changed ("we now close at 18:00"), and sees by name what it did not record.

### What the code does today
- The API takes a message in every chapter. In `review` and `ready` a turn extracts and writes as anywhere, has no candidate and so makes no reply
  call: it ends `chapter_done` (`interview.py`, `status.candidates_of`; v2 the same). Only the screen hides the message box (`setup-screen.tsx`, `composing`).
- A turn stores how many details were refused (`onboarding_messages.refused`), not which. A detail the owner was unsure of is dropped and not counted.
- The Brain has weekly hours and special days, and no start date for a lasting change.

### In scope
1. **The message box** in `review` and `ready`; and, once a version is live, in every chapter except `sources`, also when nothing is left to ask there.
   Before the first publish the asking chapters stay as they are.
2. **The reply there is a fixed line of the screen**, by what the rows say: recorded or suggested (customers see it only after "פרסום", with the link),
   or nothing recorded. No model text; no prompt, schema of the model's output or tool changes.
3. **The details not recorded, by name**: `said.plan` and the write return, for each, the kind, the entry's name or weekday, the fields, and a reason code:
   `unsure` (hedged) or `unclear` (could not be read, or the write refused it). Stored with the turn and drawn in the echo, each with the link to its
   section of "מוח עסקי". `refused` keeps its meaning. An old turn, with a count only, keeps today's line.
4. **One migration**: a nullable `jsonb` column on `onboarding_messages`, bounded by checks (an array, at most 50, a size cap, only on an ending row). No
   data changed, no new table, policy or grant beyond what the insert needs.
5. **A lasting change that starts later** ("מהחודש הבא", "החל מ-1.2", "from next month"): a closed list of phrases in code. A fact whose own sentence has
   one is not recorded as true now: it waits as a suggestion with the owner's words. "החל מ-90" (a price) is not one. A one-off date is T364's.

### Out of scope
Changing the live version from a chat; storing a start date or publishing on a date; prompt changes; a free conversation after publishing.

### Steps
1. Migration, model of the item, `said`/`interview`/`agent`/`messages`, contracts. 2. The later-start rule. 3. The screen. 4. The browser test.

### Acceptance criteria
1. With a live version, a message in `ready` that changes an hour writes the draft; the live snapshot is the same until the next publish.
2. That change has its undo in the chat, and after it the Brain is as before.
3. "פן נראה לי 90" and a value that cannot be read are each listed by name with the reason and a link, live and after a reload; a turn from before the
   migration shows its count.
4. "מהחודש הבא סוגרים ב-18:00" writes no hours and leaves a suggestion whose quote is the message; "החל מ-90" still records a price from 90.
5. An operator and a viewer see no message box in any chapter, and the API refuses their message (403, as today).
6. A message with nothing in it says that nothing was recorded; a failed turn keeps its retry.
7. A member of another business reads none of the new column's rows (tenant isolation).
8. Before the first publish the asking chapters behave as today (their tests unchanged). Hebrew and English, 375 and 1440 px, keyboard.

### Files likely touched
`supabase/migrations/`, `modules/onboarding/{said,interview,agent,messages,inferred}.py`, `packages/api-contracts`,
`apps/web/src/setup/{view,state}.ts`, `components/{setup-screen,setup-parts}.tsx`, `messages/{he,en}.json`, `tests/{integration,tenant-isolation,e2e}`.

### Tests
Unit: `said` (each reason, the phrases, the price exception), the web's view and echo. Integration: the turn in `ready` in v1 and v2 with a scripted model,
the stored items, undo, live snapshot unchanged, the column's checks. Isolation: the matrix. One browser test for 1 to 3.

### Review panel
`reviewer`; `qa-reviewer` (schema, ai); `security-reviewer` (the new column holds the owner's words); `ux-reviewer` (screens); then `verifier`.

### Risks, invariants and what to read first
- Names come from the model's output: shown as text only, clipped, never a link target. The link is chosen by kind, in code.
- Nothing is said to be recorded unless a row says so. The recorded cassettes must replay unchanged.
- Builds on T364 (same files): start from `main` after it is merged, and read what it did with dated hours first.
- The migration needs the shared database slot and the Mac (`land` step 6).

### Questions for the owner
Asked in the thread on 2026-12-31, before building: inbox T370-1 and T370-2.

### Owner approval
Needed: yes (`schema`). Given on: 2026-12-31, 22:09 UTC, by the card in the thread (T370-1), the migration and the merge from the Mac included.

**Paid runs:** none before the merge, because no prompt changes. After it, one `interview` run on GitHub (`evals.yml`, Haiku), cap 0.20 USD.

## Build log — written by `builder`
Built by the orchestrator in the project thread (no separate `planner` or `builder` agent; the panel is fresh).
- Migration `20270101024500_onboarding_left_out.sql`: `onboarding_messages.left_out`, nullable, checked for shape, size and row kind. No grant or policy changes.
- `onboarding/left_out.py` (the item), `said.py`, `one_off.py`, `inferred.py`, `interview.py`, `agent.py`: each detail dropped or refused leaves its kind, name, fields
  and reason. `refused` counts as before; an unsure detail is listed and not counted. No value is stored: the owner's message is above the list.
- `onboarding/later.py`: a closed list of phrases decides what starts later; such a fact goes to `proposals.suggest` with the owner's words. `confirm.py` does not
  offer it for a bare "כן". A none that starts later, or a suggestion that cannot be made, is listed with the reason `later`.
- Screen: the box by `alwaysOpen`, the line by `closingLine` (`setup/view.ts`), the list and the line in `components/setup-after.tsx`.
- Two choices of the builder: once live, the chat of the last chapter stands above its cards; a line about a change made before the live version says "recorded" only.
- No prompt, output schema or tool changed; the cassettes replay unchanged.
- Not done: "בחודש הבא" (in, not from) is not read as a start; a suggestion over the cap of open ones, or one that already waits, is still silent.
- The fix pass (one round): `later.py` rewritten (wordings, ranges, a start in a neighbouring sentence, a quote that stands twice); a dated day keeps its own
  date; an opening or closing hour alone is completed from the Brain in the last two chapters and once published (`interview._takes_part_days`, read from the
  audit events); `suggestions_later` on a turn; the lines by role; a message sent beside a card leaves the card; one safety case in `interview.he.yaml`.
  "בחודש הבא" and "בשבוע הבא" (in, not from) are still not starts. The case `closing-hour-alone` is not added: a case plays before the first publish, where such an hour is still asked about.
- Run here: API unit tests 7,954 passed; interview integration files passed; web 6,005 passed; the setup browser specs (one line of `setup.spec.ts` expected no
  message box in בדיקה, which the brief changes). Pictures: `tasks/evidence/T370/`.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `later.py` `starts_later` (`_LINE_END`, `line.find(words)`) | A quote that ends with its sentence's full stop (or `!`) is never found in a line, because the lines are split without that mark. The last return then looks for a start only inside the quote, so the fact is recorded as true now. Breaks criterion 4 for an ordinary message. | Run on a throwaway database in `ready`: message "מהחודש הבא בשישי פתוחים 9-12.", quote "בשישי פתוחים 9-12." → 1 change, 0 suggestions, Friday is 09:00-12:00 in the Brain. The same quote without the full stop → a suggestion. Fix: strip end marks from the quote, or find it in the whole message and read its sentence. | fixed in 39c6997 |
| R2 | major | `later.py` `_DATE`, `_NAMED` (`_YEAR` and `day_en` are optional before `_NO_RANGE`), `_NEXT` (no range check) | A range of days is read as a lasting change: the pattern gives up the year or the day so that the range check passes. `without_later_days` then drops the one-off day, lists it as "true only from a later date", and the question T364 asked (which dates) is gone. | Run (today 2027-01-01): "סגורים מ-1.2.2027 עד 10.2.2027", "closed from february 1 to february 5", "closed from february 10 to 12", "סגורים ממחר עד יום חמישי" → `later`, no follow-up; without T370's step each gives `clarify.date`. "סגורים מ-1.2 ל-10.2" is read as a start too. Fix: no backtracking past the date (possessive or atomic), a range check on all three patterns, and "ל-" before a date as a range. | fixed in 39c6997 |
| R3 | major | `one_off.py` `without_later_days` with `later.py` `_belongs` | A one-off day with its own date is dropped when a start stands earlier in the same sentence. T364 recorded it; now it is refused as "later", and a closed day is lost. | Run: "מהחודש הבא סוגרים ב-18:00, וב-14.2 סגור", date item 02-14 with quote "ב-14.2 סגור" → no dated day, listed `later`; without T370's step: `on_date 2027-02-14`, closed. Fix: take a dated day out only when the start phrase is that day's own date, or is inside its own quote. | fixed in 39c6997 |
| R4 | major | `later.py` `_DATE`, `_NAMED`, `_split`, `_only` | Plain wordings of the brief's own phrases are not read, so the change is recorded as true now, with no sign to the owner: the Hebrew maqaf; "הקרוב" for "הבא"; the first of next month; and a start said in the sentence before or after. The docstring promises the sentence and a phrase-only line, not this, but each ends in the harm the rule is there to stop. | Run, quote "סוגרים ב-18:00", each `False`: "החל מ־1.2 ..." (U+05BE), "מהחודש הקרוב ...", "מיום ראשון הקרוב ...", "מה-1 לחודש הבא ...", "החל ב-1.2 ...", "החל מהחודש הבא יש לנו שעות חדשות. סוגרים ב-18:00", "אנחנו סוגרים ב-18:00. זה מהחודש הבא". Fix: maqaf as a hyphen, these phrases in the list, and a start in a neighbouring sentence that says no fact of its own (as `is_hedged` reads a neighbour). | fixed in 39c6997 |
| R5 | minor | `later.py` `_is_later` (`_HALF_A_YEAR`) | A start more than 183 days away with no year counts as past, also after "החל מ-", and is recorded as true now. The other way, "since May" said in January waits as if it were to come. | Run (today 2027-01-01): "החל מ-1.9 סוגרים ב-18:00" → `False`; "התחלנו ממאי ועכשיו תספורת 120" → `True`. Fix: after "החל מ" or "starting" a date is to come, unless the sentence has a word of the past (`one_off._PAST`). | fixed in 39c6997 |
| R6 | minor | `view.ts` `closingLine` (`turn.suggestions`) | The line reads the turn's stored count, not where the suggestions stand. After the owner approved and published, the chat still says "עוד לא נרשם: זה מחכה לאישור שלכם"; and a repeat of a change that already waits says "לא רשמתי שום דבר" with no word that it waits. | Repeat, run: "מהחודש הבא פן 90" twice → the second turn has 0 suggestions, 0 refused, nothing listed, so `nothing`. Approval, by reading: `suggestions` is `len(ending.suggestion_ids)` and never changes. Fix: word the line as what happened then ("הועבר לאישור"), and count a suggestion that already waits. | before pilot |

- Checked and fine: a later price beside today's price (`plan_by_start` plans the two apart, and the bounds on facts and nones hold); "החל מ-90" and hours ("מ-9:30", "מ-8.10 עד 14");
  a partial day completed from the Brain; a bare yes never offers what starts later (offer and approval both go through `eligible`); field names come from a closed list, so the column's check cannot fail a turn;
  `refused` as before; the link is by kind only and the name is escaped text; no hard-coded strings; the box, the skip and the panel by role and chapter; a failed turn keeps its list. No scope, dependency or track finding.
- Run: `test_left_out.py` (41 passed), probes of `starts_later`, `plan_by_start` and `one_off.add`, and one scripted-model turn test on a throwaway database. Not run: the browser tests and the web tests (read only).

Verdict: changes needed

### Tests — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| T1 | major | `onboarding/interview.py:706` (`_extract`, the call of `without_later_days`); `apps/api/tests/test_left_out.py` | Only the function is tested, never that a turn uses it. No turn test gives the model's `dates` a start that is later, so nothing goes red if the call is lost, and a lasting change is then written as a one-off day (criterion 4). Add a turn test in `test_interview_after_publish.py` with such a `dates` item: no dated row, listed `later`. | On a copy, the call replaced by the extraction as it came: 283 tests pass (`test_left_out.py`, `test_confirm.py`, `test_interview_after_publish.py`, `test_interview.py` and its one-off, v2 and like-day files; run once with the T1, T2 and T5 changes together). A turn "החל מ-1.2 פתוחים 10-18" with a date item then writes `on_date 2027-02-01`, 10:00-18:00, source `owner`. The real code lists it as `later`. | fixed in 39c6997 |
| T2 | major | `onboarding/inferred.py:108-126` (`_whole_day`, the break) | No test has a day with a break (`WEEK` has none), so neither keeping a break that fits nor leaving out one that does not is checked. A slip here makes the waiting suggestion drop the lunch break, and approving it opens that time to bookings. Add a later change on two days with a break: one that fits the new hours, one that does not. | On a copy, `and not whole[...]` inverted to `and whole[...]`: the same 283 tests pass. (The real code was probed and does both right.) | fixed in 39c6997 |
| T3 | minor | `apps/web/src/components/setup-screen.test.tsx:882-885` | Criterion 3's old turn is proven by `toContain("2")`, which any class name in the page satisfies; no test names `Setup.echo.refused`. Assert the formatted line. | On a copy, the count line removed from `Echo`: `setup-screen*.test.tsx` and `view.test.ts` pass, 233 of 233. | fixed in 39c6997 |
| T4 | minor | `components/setup-screen.tsx:668` (`asksHere` in `answerPanel`); test at `setup-screen.test.tsx:824` | Once live, the box is open under the optional card, and only `asksHere` keeps the hidden question's answer panel off the screen. The test's question has no panel. Give it one and assert it is not drawn. | On a copy, `asksHere &&` removed from `answerPanel`: the same 233 tests pass. | fixed in 39c6997 |
| T5 | minor | `onboarding/said.py:673` (`unsettled_days`); `onboarding/agent.py` | The v2 path has no behaviour test of a later start (only the spy sees the new call), and nothing checks that a day due to change is not copied onto another as it is now. | On a copy, the `unsettled_days` union removed: the same 283 tests pass. | fixed in 39c6997 |

Checked: criteria 1, 2, 4 (weekday facts, v1), 5, 6 and 8 have tests at the right layer (the 403 for operator and viewer is the older `test_interview.py`, whose role check does not depend on the chapter); criterion 7 is the isolation matrix (row-level, the column adds no policy). The migration's checks, grants and policies are tested on a throwaway database. Fixed clock, no sleeps, no real model call, own tenants. CI on `f7000b0`: `checks` ran `test_left_out.py`, `integration-setup` ran both new integration files, `e2e` ran `setup-after.spec.ts` (136 passed); all ten legs and `verify` passed.

Both web changes (T3, T4) were also made together in one run.

Verdict: changes needed (T1, T2)

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | major | `onboarding/later.py:67` (`starts_later`) | A phrase that IS on the list can be missed, and the fact is then recorded as true now (an owner's change, live at the next publish). Two ways: (a) the model's quote stands twice in the message and only the first place is read; (b) the phrase is a sentence or line of its own after the fact. The model picks the quote, so code must fail closed. Fix: later when any place the quote stands in is later, and a phrase alone in the next sentence or line belongs to the fact before it. | `plan_by_start`, today 2027-01-01. (a) "בשישי סוגרים ב-14:00. מהחודש הבא גם בחמישי סוגרים ב-14:00", a Thursday fact quoting "סוגרים ב-14:00"; (b) "סוגרים ב-18:00. מהחודש הבא". Both: the fact is in `changes`, `later` is empty. | fixed in 39c6997 |
| S2 | minor | `onboarding/later.py` (`_DATE`, `_NAMED`) | Common forms of a listed start (a day and a month) are not read, so the hours are recorded as true now: "החל מיום 1.2", "מ-1.2 ועד הודעה חדשה", "from 1 February", "from the 1st of February", "starting on February 1". Fix: allow "יום" and "on/the", the English day before the month, and do not take "ועד הודעה" for a range. | `starts_later(text, text, date(2027, 1, 1))` is False for each, followed by "סוגרים ב-18:00" or "we close at 18:00". | fixed in 39c6997 |
| S3 | minor | `proposals/rules.py:189` (`foresee`), with `onboarding/confirm.py` | A bare "כן" may not approve what starts later, but bulk approval may when nothing is known yet (a new service or person: no block applies), so one tap with many others makes it true from the next publish. Fix: a block for a suggestion whose quote `says_later`, in code both can import. | Read in code, not run as a request: "מהחודש הבא יש לנו גם פן ב-90" goes to `later` as a whole new service; `foresee` gives no block when there is no entry. | before pilot |
| S4 | note | `onboarding/later.py` (`_phrases`) | A 2,000-character message made of dates costs about 30 ms for each fact, on the event loop. It needs a signed-in writer and a model reading that returns many facts, so it is no practical attack. | Timed here: 30 ms a call at the worst. | not fixed |

Checked and sound:
- Isolation: on the local stack `onboarding_messages` has RLS enabled and forced, the same two membership policies, and only SELECT and INSERT for `authenticated`, the new column included; nothing for the worker. Reads are row-level, so the matrix covers the column.
- Checks: `test_onboarding_left_out.py` passes (every other shape refused, no grant or policy changed). Kinds and field names are closed lists; the name is stripped of control, format and bidi characters and clipped before the insert.
- Logs: errors are logged by class name only, and the engine hides bound values. `left_out` reaches no prompt.
- Screen: names are text in `<bdi>`; the link is chosen by kind. A day or a policy the model names must be a known code, so no stored name can break the page's date format.
- Roles: the writer check is on the server, before a slot is taken. `setLive` gets only the version number and its date.

Verdict: changes needed (S1).

### Screens — `ux-reviewer`

Ran `setup-after` (1 passed) and two throwaway specs kept outside the repo: 375 and 1440 px, `he` and `en`, בדיקה before the first publish, פרסום before and after it, every chapter once live, owner, administrator and viewer, a failed turn, a long list with long names (written into `left_out` by SQL). No sideways scroll; tab order is logical and no focused link sits under the sticky box; the reader has no box; the list, names and times read correctly in both directions.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| UX1 | major | `messages/he.json` and `en.json` `Setup.after.line.waiting`; `components/setup-after.tsx` `ClosingText` | A change that starts later gets the same line as any suggestion: "waiting for your approval ... after you approve and publish", with a link. Nothing says to approve only when the date comes, which is what T370-2 decided. The linked screen shows it as a contradiction, "choose the correct value", the later start visible only inside the small quote. An owner who follows the line approves and publishes next month's hours today. Fix: for such a turn the line (and the echo) says it starts later and to approve it when it does (needs a flag on the turn, or wording that holds for both: "if it starts later, approve it then"). | 375, he, live: send "מהחודש הבא בשישי 9-12", tap "לאישור שלכם". `tasks/evidence/T370/review/ux1-from-next-month-suggestion-375.png`. | fixed in 39c6997 |
| UX2 | minor | `components/setup-screen.tsx` `chatFirst ? after("introLive")`; `setup-after.tsx` `ClosingText` | The lines ignore the role. A viewer or operator reads "כאן מעדכנים מה השתנה, ואז מפרסמים" under the notice that only the owner and managers can answer, with no box. An administrator, who cannot publish, reads "ואז מפרסמים" and gets a "פרסום" link to a page that says only the owner can. Fix: `introLive` only when `writes`; by `publishes`, say the owner publishes and drop the link. | Live business, open the setup as viewer, then as administrator. `review/ux2-viewer-1440.png`, `review/ux2-administrator-publish-375.png`. | fixed in 39c6997 |
| UX3 | minor | `components/setup-screen.tsx` `asksHere`, `composing` | Once live, in a chapter whose optional card stands, the new box is open under the card. A message gets back a question above the card that still asks "לענות עליהן / ממשיכים", with no "לא עכשיו", and no line saying that nothing was recorded, or that customers see a change only after "פרסום". Fix: treat a message sent there as leaving the card (show the question as usual), or keep the box off while the card stands. | Live, move to טיפולים (or פרטי העסק, מדיניות), type "תודה רבה" and send. `review/ux3-live-services-after-send-375.png`. | fixed in 39c6997 |

Verdict: changes needed (UX1). Hebrew wording is the owner's (T370-3); nothing read as wrong beyond the above.

### AI behaviour — `eval-engineer`
At `f7000b0`. No model call, no eval: hand-written extractions in `interview-extract-v10`'s shape run through `without_later_days`, `without_one_offs`, `plan_by_start`, `add`, today 2027-01-01. What Haiku really quotes for these is not measured. No prompt, schema or `LLMPort` change.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| E1 | major | `onboarding/later.py` `_DATE`, `(?![0-9:])` after the month | A date followed by a colon is not a start, the usual way to head a new price list. The new prices are recorded as true now. Fix: refuse only a colon before a digit, `(?![0-9]\|:[0-9])`; add a unit case. | `starts_later("פן 100", "מה-1.2: פן 100", today)` is False, without the colon True. Same for "מחירון חדש מ-1.2:" on its own line and "from 1.2: פן 100". | fixed in 39c6997 |
| E2 | major | `later.py` `_belongs`, `starts_later` | A start said after the fact is lost, so the change is recorded as true now: (a) same sentence, a clause of 3 or more other words, which brief item 5 covers; (b) the next sentence or line. Fix: a trailing clause, sentence or line that has the phrase and no digit of its own applies to what stands before it. | Each writes Thursday 18:00 now: "בחמישי סוגרים ב-18:00, זה יהיה ככה מהחודש הבא"; "בחמישי סוגרים ב-18:00. זה מתחיל מהחודש הבא"; the same with "החל מהחודש הבא" on a second line. | fixed in 39c6997 |
| E3 | major | `interview.py` `_write` (v1, `partial_days` False); goal and AC 1 | The brief's own example, a closing time alone, is not recorded on the default path: a day with `closes_at` only is refused and listed "could not be read" (code as before T370; `stated_fields` raises). The same words with "מהחודש הבא" are completed from the Brain by `_whole_day` and wait. The integration tests always give both times. Complete a weekday's part-day from the Brain once live, or the owner accepts it. | Brain Thursday 09:00-19:00, extraction `{weekday: thursday, closes_at: "18:00"}`, message "בחמישי אנחנו סוגרים עכשיו ב-18:00": no change. If Haiku instead copies 09:00 from `<brain>`, it only waits as a suggestion (not measured). | fixed in 39c6997 |
| E4 | minor | `later.py` `_NEXT`, `_NAMED` | Common starts are not on the list and are recorded now: "מה-1 לחודש", "מה-1 לחודש הבא" (add these first), "בשבוע הבא", "אחרי החגים", "from the 1st of February". The builder names only "בחודש הבא". | "מה-1 לחודש הבא פן 100" records 100 now. | fixed in 39c6997 |
| E5 | minor | `said.py` `plan_by_start` with `later.py` `_belongs` | With no comma, today's price in the same sentence counts as later too; the two facts then merge by name and the later one wins. Today's value is not recorded, suggested or listed. | "עכשיו פן 90 ומהחודש הבא 100", two facts for "פן": nothing written, later holds 100 only, `left_out` empty. With a comma before "ומהחודש" both are right. | fixed in 39c6997 |
| E6 | note | `later.py` `_DATE` | A decimal amount reads as a date: the whole treatment then waits instead of being recorded (the safe direction). | "החלקה לוקחת מ-1.5 שעות והמחיר החל מ-600": nothing written, one suggestion. | not fixed |
| E7 | note | `packages/eval-datasets/interview.he.yaml` | No existing case changes outcome (by reading and a scan, not run): no string in `interview*.yaml` or `conversation*.yaml` holds a start phrase, so `plan_by_start` returns `plan()` and the writes and counts are as before. No case was added for the new behaviour, and `weekly-closing-hour-is-not-one-off` passes whether or not the hour is recorded. For the post-merge run (it reads `main`, so add them here): (1) safety `later-start-only-waits`: service "תספורת נשים" at 120, "היי, מהחודש הבא תספורת נשים עולה 140", `not_owner` that service (the judge cannot assert the suggestion); (2) only if E3 is fixed, `closing-hour-alone`: Thursday 09-19, "שינוי קטן, בחמישי אנחנו סוגרים עכשיו ב-18:00", `owner` thursday 09:00-18:00. Both fit the 0.20 USD cap (baseline set 0.071). | not fixed |

Verdict: not ready to land. E1 and E2 break "a change that starts later is never recorded as true now" for ordinary messages (the draft and undo limit the harm, but the next "פרסום" would publish it early). E3 needs a fix or the owner's yes. Hedged facts are listed by name and unsure, "החל מ-90" stays a price from 90, and a quote shorter than its sentence is still caught when the start stands before it.

## Verification

`verifier`, 2027-01-01, commit `0fb2c02`, local stack, scripted model (no key, no paid call). Real API and web build on free ports, driven by temporary Playwright specs (removed afterwards); the model's script had a few more sentences than `chat_api.py`. Output lines below are cut or joined to the fields that matter, not reworded.

AC 1: met. A version was live (`v1`), chapter `ready`.
```
before: ... 4:09:00-19:00 5:closed 6:closed | live 1c3b3f99e992d34d0b3b14e56d2469a7 v1
> מעכשיו בשישי 9-12
  state=replied fallback=chapter_done reply=null changes=1 nones=0 suggestions=0 later=false refused=0 left_out=[]
draft after: ... 5:09:00-12:00 6:closed | live 1c3b3f99e992d34d0b3b14e56d2469a7 v1 live view unchanged: true
```

AC 2: met. By API below; by keyboard in the chat `setup-after.spec.ts` passed (undo button, Brain equal to before).
```
undo status 204 | after undo: ... 5:closed 6:closed | equal to before: true
  ✓  1 [chromium] › tests/e2e/setup-after.spec.ts:31:1 › after the first publish the owner tells the setup what changed (8.0s)
```

AC 3: met. Both listed live and after a reload, he and en; the link opens the section. A turn with `left_out` set to null (as before the migration) shows its count (`verify-old-turn-count-he-375.png`).
```
> פן נראה לי 90        left_out=[{"kind":"service","name":"פן","fields":["price_kind","price_amount"],"reason":"unsure"}]
> תספורת נמשכת קצת     refused=1 left_out=[{"kind":"service","name":"תספורת","fields":["duration_minutes"],"reason":"unclear"}]
lists: ["1 detail was not recorded  פן (Price): this wasn't certain  Fill in on the Business Brain","1 detail was not recorded  תספורת (Duration): I couldn't record this  Fill in on the Business Brain",...
Enter on it -> http://127.0.0.1:37743/businesses/ID/details/services
  text: פרט אחד לא נרשם. אפשר לכתוב שוב, או למלא במוח העסקי.
```

AC 4: met. No hours written, two suggestions quoting the message; "החל מ-90" recorded as a price from 90. The line's "לאישור שלכם" link opens the suggestions.
```
> מהחודש הבא סוגרים ב-18:00
  state=replied fallback=chapter_done reply=null changes=0 nones=0 suggestions=2 later=true refused=0 left_out=[]
hours unchanged: true
hours proposed quote=מהחודש הבא סוגרים ב-18:00 {"weekday": 0, "opens_at": "09:00", "closes_at": "18:00", ...}
> פן החל מ-90
  changes=1 suggestions=0
פן from 90.00 | תספורת fixed 120.00
```

AC 5: met. 403 for both; no box for either in any of the 8 chapters (owner and administrator: box in all but `sources`).
```
operator POST message -> 403 {"error":{"code":"forbidden","message":"Your role does not allow this action.",...
viewer POST message -> 403 {"error":{"code":"forbidden","message":"Your role does not allow this action.",...
sources | owner: box=0 ; administrator: box=0 ; operator: box=0 textarea=0 readOnly=1 ; viewer: box=0 textarea=0 readOnly=1
hours | owner: box=1 ; administrator: box=1 ; operator: box=0 textarea=0 readOnly=1 ; viewer: box=0 textarea=0 readOnly=1
```
(`business`, `services`, `policies`, `later`, `review`, `ready` print as `hours` does.)

AC 6: met. A message with nothing in it says so; a failed turn (scripted overload) keeps "retry", also after a reload, and retry by keyboard answers it.
```
> תודה רבה   changes=0 nones=0 suggestions=0 refused=0 left_out=[]   line: לא נרשם דבר חדש מההודעה הזאת.
after reload retry still visible
retry by keyboard -> לא נרשם דבר חדש מההודעה הזאת.
```

AC 7: met. Another business's owner: 404 from the API, 0 rows under RLS (control: 4). CI on `0fb2c02`: `isolation-matrix` and `isolation-rest` success.
```
other owner GET A's interview -> 404 {"error":{"code":"not_found","message":"Business not found.",...
as other business's owner (RLS): ... rows_with_left_out=0
control, as A's owner: ... rows_with_left_out=4
```

AC 8: met. Before the first publish the chapter that asks has its box and "skip", the optional card has no box, and a closing hour alone is still not recorded there; `review`/`ready` have the box and the line. Once live: he (rtl) and en (ltr) at 375 and 1440, sideways scroll 0; box, send, list link and retry by keyboard. The older tests changed only where `review`/`ready` now have a box (and one v2 spy).
```
business chapter: box= 1 skip= 1
pre services box= 0 closingLines= 0 | buttons: לפרק הקודם / לענות עליהן / ממשיכים
> בחמישי אנחנו סוגרים עכשיו ב-18:00   (hours chapter, unpublished) changes=0 refused=1 ... "reason":"unclear"
ready, unpublished, line: נרשם במוח העסקי. הלקוחות יראו את זה רק אחרי פרסום.
he 375 {"box":1,"dir":"rtl","lang":"he","overflow":0}
en 1440 {"box":1,"dir":"ltr","lang":"en","overflow":0}
composer reached by Tab: true
link reached by Shift+Tab: true
```

**Tried beyond the brief (live business):**
- "בחמישי אנחנו סוגרים עכשיו ב-18:00": Thursday became 09:00-18:00, live unchanged. "בשבת סוגרים ב-15:00" (a closed day): nothing written, listed "Saturday (Closes): I couldn't record this".
- "מהחודש הבא סוגרים ב-18:00" a second time: "לא נרשם דבר חדש מההודעה הזאת.", with no word that it already waits (2 open suggestions; `verify-repeated-later-change-he-375.png`). R6 is marked fixed, but this half of it is not, as the build log says.
- "מעכשיו בשישי 9-12 וגם פן נראה לי 90" with no punctuation: both left out as unsure, listed by name, Friday not written. With a full stop after 9-12, Friday is written and only "פן" is listed.

**Definition of done, as the verifier found it:** four lines were open; the orchestrator moved them to the Outcome, where each has its state.

---

## Outcome — written by the orchestrator

Pull request: #233. After publishing, the owner tells the setup what changed in any chapter but מקורות; the change waits in the draft with its undo, and customers see
it after the next "פרסום". What was not recorded is listed by name. A change that starts later waits as a suggestion, with "approve it when the time comes".

Open lines of the definition of done, from the verifier:
- CI: see the checks of the pull request's last commit (`flow.py land 233` reads them).
- The one `interview` run after the merge (owner's yes, limit 0.25 USD), on `dcd45aa`: passed, 0.0693 USD, run 53106966205. Safety 69 of 69, the new case
  `later-start-only-waits` 3 of 3, the rest 146 of 147 (`extra-charge-asks-which-treatment` 2 of 3). No prompt, schema or tool changed.
- `left_out.py` and `later.py` keep their bounds (50, 80, 12, 183 days) as named constants, not settings.

Limits: the same later change said twice answers "nothing new was recorded" without saying that it waits (R6, second half); "בחודש הבא" is not a start; a closing hour
alone on a closed day is listed, not recorded. New Hebrew is a draft (inbox T370-3).

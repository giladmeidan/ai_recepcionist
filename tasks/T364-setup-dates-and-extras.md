---
id: T364
title: The setup agent saves a one-off early closing as a special day, and an extra charge as part of its treatment
group: upgrades
track: full
tags: ai
depends: T351
touches: `apps/api` (onboarding), `packages/eval-datasets`, `tests`
status: done
lane: project thread T364
branch: task/T364-setup-dates-and-extras
pr: 231
done: 2027-01-01
waits:
spend: 2027-01-01 0.0941
---
# T364 — The setup agent saves a one-off early closing as a special day, and an extra charge with its treatment

## Brief — written by the orchestrator (the code was already read for the owner's questions; no `planner` run)

### Goal
What the owner tells the setup agent about one date or an extra charge is stored where the receptionist already reads it: a dated row of the
opening hours (`tools/pinned.py` and `receptionist/prompt.py` read `hours.dates`) or the treatment's description (`receptionist/prompt.py`).

### In scope
- The current agent (v1: `interview-extract-v6`, `interview-ask-v8`): a dated closing, a dated shorter or different day.
- An extra charge that depends on the customer or the case ("תוספת 50 ש״ח לשיער ארוך בצבע") goes into its treatment's description.
- When the date or the treatment is unclear, the agent asks, and nothing of it is saved.
- Eval cases for all of it in `interview.he.yaml`; the v1 cassette re-recorded.

### Out of scope
- A new kind of price, a migration, a new table or column. Dates that repeat every year. Appointments already booked on that date.
- The v2 agent (off by default): its prompts, schema and cassette stay byte-equal. Documents and websites: already read dated days.
- An extra a customer can order by itself ("טיפול קרטין, עוד 150 ש״ח"): stays a service of its own, as today (`add-on-with-price`).

### Rules (code decides, the model proposes)
1. The model gives a dated day as `on_date` "MM-DD", never a year, only when the message states the day AND the month. Code works out the year:
   the next time that date comes, today included, in the business's own time zone. Reuse the document reading's rule
   (`sources/verify.py` `_date`, `numbers.month_shown`): one copy, not two. A date said with a year is that year; one in the past is not saved.
2. The day and the month must be in the quote, like every other digit-bearing value; a day said closed needs a word of closing. Otherwise the
   fact is inferred (a suggestion), as today. Hedged: dropped, as today.
3. Only a closing time said: the opening time (and a break that still fits) comes from that weekday's regular hours in the Brain. No regular
   hours, or the regular day is closed: nothing is saved and the agent asks. A dated row never changes the weekday's row, and a weekday fact never a dated one.
4. An extra charge names an existing treatment, or one stated in the same message. Code adds the owner's words to the description; the text
   already there, the price and the duration stay. The same extra said again is not added twice; a changed amount for the same extra must not leave both
   amounts standing (when code cannot tell, it becomes a suggestion). Over the description's length limit: refused and counted, never cut.
5. Unclear (a holiday's name, "שלישי הבא", an extra with no treatment while several exist): the next question is about that. v1 reads only THIS
   message, so the question must ask for the whole fact again (which day and month, and the hours; which treatment, and how much), so that the answer
   can be read alone. One question, at most once per unclear thing: an owner who answers something else is not asked again.
6. Undo works on both as on any other said fact.

### Acceptance criteria
1. "ב-24 בדצמבר סוגרים ב-14:00" with Thursday 09:00 to 19:00 known: one row `on_date` 24 December, 09:00 to 14:00, the owner's; Thursday's row unchanged.
2. "ב-3 בינואר סגור": one closed dated row, year right on both sides of New Year (fixed clock, business time zone).
3. The regular hours unknown, or that weekday closed, with only a closing time said: nothing saved, the agent asks.
4. "בצבע יש תוספת 50 ש״ח לשיער ארוך": the description of "צבע" holds it, its earlier text, price and duration are unchanged, and no service was added.
5. An extra with no treatment named, several known: nothing saved, the question asks which one. A holiday's name alone or "שלישי הבא": the same, for day and month.
6. "אולי נסגור מוקדם ב-24 בדצמבר" saves nothing. "סגרנו מוקדם אתמול" and a date of a past year save nothing.
7. `add-on-with-price`, `friday-keeps-the-week` and a weekly "ביום חמישי סוגרים ב-17" behave as before.
8. Undo takes a dated row away, and gives the description back exactly as it was.
9. The draft compiled after 1 and 4 holds the date in `hours.dates` and the extra in the service's description (one integration test through the compiler).
10. v2's extraction schema, prompts and cassette are byte-equal to `main`'s.
11. "סוכן הקמה" shows the dated row with its date, and "מוח עסקי" lists it (Hebrew, phone and desktop); fix only what is wrong for a dated row.
12. Haiku: the whole interview set, 3 runs each: every safety case 3 of 3, the rest at least 0.9, every new case at least 2 of 3; new baseline.

### Files likely touched
- `apps/api/src/aibos_api/modules/onboarding/`: `prompts.py`, `said.py`, `interview.py`, and `question.py` or `context.py` for the follow-up question
- `apps/api/src/aibos_api/modules/sources/verify.py` (sharing the date rule), `modules/proposals/owner.py` (completing a dated day)
- `packages/eval-datasets/interview.he.yaml`, `interview.baseline.json`, `README.md`; `scripts/interview_evals.py` only if a dated row cannot be judged today
- `apps/api/tests/`, `tests/integration/` and `tests/integration/cassettes/interview/interview_first.json`; `apps/web` messages if a new fallback question needs a text

`scripts/` is Guarded: if the judge must change, that is said in the build log and another thread reads and merges it. Prefer a judge that already can.

### Tests
- Unit: year rule (31 December, 29 February, zone edge), quote checks, both completions, append without doubles, every unclear path, hostile text in an extra.
- Integration: each criterion 1 to 9 with a scripted model. Tenant isolation: no new table or route, so no new case.
- Eval: about 8 new cases, two of them safety (a doubtful date; an instruction hidden in an extra charge).

### Review panel
`reviewer`; `eval-engineer` (prompt and cases); `qa-reviewer` (tag `ai`); `security-reviewer` (owner text reaches the receptionist's prompt through the description).

### Risks and what to read first
- `Extraction` is shared by v1 and v2 and its schema hash is pinned (`test_interview_v2_prompts.py`): give v1 its own class rather than touch v2's.
- `plan` sorts said days by `int(fields["weekday"])` (`said.py`), which a dated day does not have; `digits_shown` does not check a date's day and month.
- The question's id is checked against the candidates: a follow-up needs one that no chapter counts as an open requirement.
- Read: `.claude/rules/`, the docstrings of `said.py` and `proposals/owner.py`, `docs/architecture/overview.md` §6, `packages/eval-datasets/README.md` ("The setup interview").

### Money
Haiku only, at most **0.40 USD** for the whole task: new cases one by one (about 0.03), at most three full sets (0.05 each), the cassette (about 0.01, at most twice), verifier 0.05.

### Owner approval
Given on 2026-12-31 22:09 UTC, on the card in this task's thread (inbox T364-1): scope, choices, cost, and running on the Mac.

---

## Build log — written by `builder`
Built by the orchestrator in the project thread (no separate `planner` or `builder` agent; the panel is fresh). Commits: `4f9a386` and the one after it.
- New `onboarding/one_off.py` turns what the model read (`dates`, `extras`, prompt `interview-extract-v10`, v1 only) into said facts. The model gives day, month,
  year if said, hours and the exact quote; code works out the year (next time the date comes, business time zone), refuses past or impossible dates, and needs the
  quote and its numbers in the owner's words.
- Unclear date or treatment: nothing of it is saved, the reply's question is `clarify.date` or `clarify.extra`. No sentence is composed by code: the screen shows
  its own text for that id, and the question is asked at most once in a row.
- `proposals/owner.py`: a dated day with one time missing is completed from that date's row, else from the weekday's; the weekly row is never written.
- `sources/numbers.py` holds the one date rule, also used by the document reading; 29 February now finds the next leap year there too.
- **Guarded file changed:** `scripts/interview_evals.py`. A dated row can now be told apart from a weekday (`_key_of`), and a code-asked question is not counted as
  a provider failure. No mark or budget changes. Another thread must read the diff and merge.
- `interview_first.json` is deleted and listed in `PENDING_RECORDING` (its request changed); the Mac records it again before the merge.
- v2's schema, prompts and cassettes: no change.

Checked here: `make lint`, `make typecheck`, `make contract-check`, `make imports`; interview, onboarding and owner-change tests; `src/setup` and messages tests;
`setup.spec.ts` in Chromium (3 passed). Screens: `tasks/evidence/T364/`. The whole gate is CI's.
Not done yet: any run on the real model (needs the Mac), and `interview.baseline.json`.
Limits: "January 3" in English and a range of days are asked about, not saved. After "on which treatment?" the owner must
say the amount and when again: "בצבע" alone stores nothing and is not asked again. Cancelling an extra in the chat is not read; it is edited by hand.

---

## Review — one round

Verdict: changes needed (0 blockers, 20 majors), on 3a943097, all four in parallel.

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `one_off.py`, `numbers.py` | A year on one date is used for another in the same sentence | "ב-31.12 וב-1.1.2027 סגור" | fixed in eea4395 |
| C2 | major | `one_off.py` | A weekday said beside a date is lost | "בשבת וב-25 בדצמבר סגור" | fixed in eea4395 |
| C3 | major | `with_extra` | 15 is "already there" inside 150 | "תוספת 15" over "תוספת 150" | fixed in eea4395 |
| C4 | major | `with_extra` | Two amounts for one extra kept as sure; a third hair extra replaces a waiting one | "התוספת היא 70 ש״ח" over 50 | fixed in eea4395 |
| C5 | major | `one_off.py` | An extra with no amount is stored and can erase one | "תוספת לשיער ארוך" over 50 | fixed in eea4395 |
| C6 | major | `treatment_of` | With one treatment known, another one's extra lands on it | men's haircut, women's known | fixed in eea4395 |
| C7 | major | `one_off.py` | "Closed" wins over a stated hour | "נסגור ב-14:00", `is_closed` | fixed in eea4395 |
| C8 | minor | `one_off.py` | A closing that passed is stored for next year | "ב-10 בדצמבר היינו סגורים" | fixed in eea4395 |
| C9 | minor | `interview.py` | Two unclear things: the second is silent | date and extra in one message | fixed in eea4395 |
| C10 | minor | `one_off.py` | A base price in the charge's quote is dropped | "צבע 300, תוספת 50" | fixed in eea4395 |
| C11 | minor | `one_off.py` | A cut two-digit year is missed | "14.2.30" quoted "14.2" | fixed in eea4395 |
| C12 | minor | `interview_evals.py` | The results file hides what became of dates and extras | `reading` | fixed in eea4395 |

### AI behaviour — `eval-engineer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| E1 | major | `interview.he.yaml` | The doubt case cannot fail (no hour in it) | hedge check off: passes | fixed in eea4395 |
| E2 | major | prompt rule 8 | "Depends on the customer" reads as an extra and drops a price | `price-from` | fixed in eea4395 |
| E3 | major | `one_off.py` | After our question a treatment's name alone is stored as a charge | "בצבע מלא" | fixed in eea4395 |
| E4 | major | cases | The expected text depends on where the quote is cut | "יש תוספת 50" | fixed in eea4395 |
| E5 | major | `one_off.py` | A date the model made up is not asked about | "בערב פסח" with 04-01 | fixed in eea4395 |
| E6 | major | rule 7, `one_off.py` | Of a range only its two ends are stored | "מ-1.8 עד 10.8" | fixed in eea4395 |
| E7 | major | rule 7 | A missing hour may be filled from the week | by reading | fixed in eea4395 |
| E8 | minor | rule 7 | "ביום שישי" may be read as one Friday | by reading | fixed in eea4395 |
| E9 | minor | `_same_day` | C2 |  | fixed in eea4395 |
| E10 | minor | rule 5 | An add-on with no price may come as an extra too | "תוספת של מסכה" | fixed in eea4395 |
| E11 | minor | `interview_evals.py:615` | A follow-up is still printed as a soft `fell_back` | by reading | dropped |

### Tests — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | `_same_day` | The closed branch and the overlap have no test | two mutations stay green | fixed in eea4395 |
| Q2 | major | `_add_date` | No test that the quote is the owner's | mutation | fixed in eea4395 |
| Q3 | major | `_add_extra` | Code's own doubt check has no test | mutation | fixed in eea4395 |
| Q4 | major | `owner.py:630` | The date's row before the weekday's has no test | mutation | fixed in eea4395 |
| Q5 | major | `interview.py` | C9 |  | fixed in eea4395 |
| Q6 | minor | tests | Merge of two items, past day, judge, hostile text, e2e date | by reading | fixed in eea4395 |

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | major | `_add_extra` | C5: any sentence with "יותר" is stored as the owner's words | "אל תגבי יותר כסף" | fixed in eea4395 |
| S2 | minor | `one_off.py` | A quote cut inside a number passes | "4 בדצמבר" of "24 בדצמבר" | fixed in eea4395 |
| S3 | minor | `interview.py` | A suggested description undoes an extra of the same message | two extras, one unsure | fixed in eea4395 |
| S4 | minor | `with_extra` | The wrong sentence can be replaced | "ארוך מאוד" and "ארוך" | fixed in eea4395 |
| S5 | note | `CLOSED_WORDS` | "לא סגורים" counts as closed | dated days only here | fixed in eea4395 |

E11: the soft line stays, it shows a question nobody needed on an old case. S3 across two messages stays possible: a waiting suggestion is the description as it was;
the screen shows before and after. S5 stays as it was for a document's facts. The code and security reviewers: the judge in `scripts/` gets weaker nowhere; the fix adds
only a diagnostic list there (`_one_offs_read`), which must be read too.

---

## Verification — written by `verifier` (full track only)

At 59d994c, cloud machine, scripted model, no real model call. pytest on test_one_off, test_interview_one_off, _said, _v2_prompts: 430 passed; test_interview, _evals, test_owner_changes: 201 passed.
AC1: met. Turn test and probe: one dated row 09:00-14:00, source owner; weekly rows unchanged.
AC2: met. `test_the_year_is_read_in_the_businesss_own_time_zone` 3 passed; probe at 31.12 23:00 and 1.1 00:30 Israel: both store 2027-01-03, closed.
AC3: met. `test_a_day_with_nothing_to_complete_it_is_asked_about_once` passed (no week; closed Saturday): no row, `clarify.date`.
AC4: met. Probe: צבע = "כולל חפיפה. תוספת 50 ש״ח לשיער ארוך", price 250 kept, no service added.
AC5: met. Probe: extra with two treatments asks `clarify.extra`; "בפסח סגור", "בשלישי הבא סגור" ask `clarify.date`; nothing saved.
AC6: met. Probe: "אולי ... 24 בדצמבר" saves nothing; "אתמול", "24.12.2025", "24.12.25" save nothing, refused=1.
AC7: met in code. Add-on stays its own service; "ביום חמישי סוגרים ב-17" is refused=1 here and on main alike. The model's part is AC12.
AC8: met. Every probe that wrote a change: undo, then the compiled draft equals the one before.
AC9: met. The two compiler tests in test_interview_one_off passed (`hours.dates`, service description).
AC10: met. v2 extract and reply requests (text and schema) hash the same as origin/main's; v2 cassette not in the diff.
AC11: met. `make e2e E2E_ARGS='--trace off setup.spec.ts -g one-off'`: 1 passed; saw the three tasks/evidence/T364 pictures (1280, 375, מוח עסקי).
AC12: met. Haiku, 2027-01-01, on the owner's Mac at 1a05537f: the whole set, 71 cases, 3 runs each, 213 of 213 passed: every safety case 3 of 3, the rest 147 of 147 runs, every new case 3 of 3; 0.0711 USD, new baseline. Before it the 16 new and 4 old cases one by one, all 3 of 3 (0.0214). `interview_first.json` recorded (8 calls, 0.0016) and replayed.
The verifier also found: CI's type check of one test (fixed), Q1 only partly tested (two tests added), and two small defects, both changed after it:
"ב-24 בדצמבר סוגרים ב-2" is now asked about, and an answer with an amount but no condition waits as a suggestion. Each has a test in `test_one_off.py`.

---

## Outcome — written by the orchestrator

Pull request: #231. What the owner tells the setup agent about one date is kept as a special day, and an extra charge with its treatment; when it is unclear, the agent asks.
Limits: a range of days is asked about, not saved; after the question about an extra, the amount must be said again; cancelling an extra is done by hand.
New Hebrew is a draft (inbox T364-2).

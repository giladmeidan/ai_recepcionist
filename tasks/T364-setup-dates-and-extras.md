---
id: T364
title: The setup agent saves a one-off early closing as a special day, and an extra charge as part of its treatment
group: upgrades
track: full
tags: ai
depends: T351
touches: `apps/api` (onboarding), `packages/eval-datasets`, `tests`
status: review
lane: project thread T364
branch: task/T364-setup-dates-and-extras
pr: 231
done:
waits:
spend:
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
Limits: "January 3" in English, a range of dates, and "סוגרים" with a date but no hour or "closed" are not saved as one-off days.

---

## Review — one round

---

## Verification — written by `verifier` (full track only)

---

## Outcome — written by the orchestrator

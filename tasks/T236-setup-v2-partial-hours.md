---
id: T236
title: Setup Agent v2: a partial hours change completes from the Brain ("בחמישי סוגרים ב-17:00" moves only the closing time; "שישי בדיוק כמו חמישי" copies Thursday), and a value the Brain already holds is not dropped as window-only (T229 checks 11–12; owner's Q1, 2026-12-13)
group: upgrades
track: full
tags: ai, security
depends: T235
touches: `apps/api` (onboarding, proposals/owner.py), `packages/eval-datasets`, `scripts`, `tests`, docs
status: done
lane:
branch: task/T236-setup-v2-partial-hours
pr: 192
done: 2026-12-28
waits:
spend: 2026-12-28 0.3431
---
# T236 — Setup agent v2: a partial hours change, and "like Thursday"

## Brief — written by `planner`

### The owner's answers (2026-12-28: "Yes. But on the second one, close the conflict and then continue - if it's a heavy work so go with the recommendation")
- **Q1. "בחמישי סוגרים ב-17:00" is recorded at once, with "ביטול".**
- **Q2. "שישי כמו חמישי" while another value for Thursday waits: neither is copied, and the conflict is closed first.** Nothing is written for Friday, the reply says so, and **the same reply offers Thursday's waiting value** when it may be offered by a yes. After it is settled the owner says the Friday sentence again. Continuing by itself is the heavy part, left out (orchestrator): it needs the request kept between turns (a migration), or an older message read as evidence, which design §6.2 forbids.
- **Q3 (default). The offer for Friday stays today's line**, with every changed value, old and new; it does not name Thursday.

### Goal
With `SETUP_AGENT_V2=1` the owner changes one end of a day ("בחמישי סוגרים ב-17:00") and only that moves, and says "שישי בדיוק כמו חמישי" and is offered Thursday's hours for Friday. It closes T229 checks 11 and 12, the 6 misses that hold context retention at 39/45 (87 %, target 95 %).

### Why each fails today (run by the planner on the pure functions; `m/` = `apps/api/src/aibos_api/modules/`)
- **Check 12, code only.** The model is right: the extract gave only the closing time and code refused it (T233, 3 of 3 runs, build log "Eval 4"; `refused: 1` again in T235 E4). `said.plan` accepts it (`m/onboarding/said.py:412-420`); then `say_facts` (`m/proposals/owner.py:589`) calls `stated_fields`, whose `HOURS` group (`m/proposals/suggest.py:100-106`, `:130-134`) validates the lone time as a whole day (`m/brain/models.py:314-316`): refused, before `foresee` (`m/proposals/rules.py:200-208`) could merge it.
- **Check 12, second route.** If the model also repeats 09:00 from the Brain, `digits_shown` makes the fact inferred (`said.py:412-416`) and `drop_window_numbers` drops it whole, because "9" is in an earlier message (`m/onboarding/agent.py:165-172`).
- **Check 11, prompt first.** `EXTRACT_RULES_V8` rules 2 and 3 (`m/onboarding/prompts.py:760`) forbid copying a time from `<brain>` or an earlier turn, so the model returned **no fact** (T235 review E4), and the output has no way to say "like Thursday". If it did return 09:00–17:00, `agent.py:165-172` would drop it.
- **The board row's third clause is not enough.** "A value the Brain already holds for that field" saves Thursday's 09:00, not Friday's 17:00: the Brain holds 17:00 for Thursday, 13:00 for Friday. Run with only 17:00 for Friday: still `[]`. So the model names the day and code copies it; the window rule is not loosened.

### The rule (what may be completed from the Brain, and what the owner sees)
1. **Partial change (Q1): nothing is added to what was said.** One weekday the Brain holds; the stated times (`opens_at`, `closes_at`, or both ends of a break), each in a verbatim, unhedged quote of this message, go over the row as it is under the write lock. The rest stays, the break and the note included. The owner's path, one undo. The echo shows the day as it is now, over the owner's own words; `<recorded>` marks only the changed time with "was".
2. **An echoed value is not part of the fact.** In v2, before `said.plan`, a digit-bearing value equal to the Brain's now, for the same field of the same entry, and not in the quote, is taken out (a price's kind and amount together). It only removes. A fact with nothing left but its key is already known: not written, not counted as refused. Any other window-only number is still dropped.
3. **"Like another day" is always a suggestion, never the owner's path.** The model gives two weekdays, a quote and `hedged`, never a time. Code checks the quote (verbatim, no doubt, names both days), then copies the source day from the Brain (closed or open, times, break; not the note) in the turn's write transaction, after this turn's own facts. Quote and source are those of an `interview` suggestion today.
4. **Fail closed.** Nothing is written, one refusal is counted, and the reply may not claim a record when: the Brain has no row for the day to change or copy; that day is closed and only a time was said; the merged day is invalid (closes before it opens, a break left outside); the copied day has an open suggestion with another value (Q2: that suggestion, if `eligible` and not cooled, is this turn's offer ahead of older ones; two of them, or one not eligible: no preference, today's order); a day is "like" itself. Other days of the same message are still written.
5. **Split or closed source day:** copied whole, but not offerable by a bare "כן" (`confirmable.only`, `packages/domain-schemas/salon-template.json:101-104`): it waits in "מוח עסקי".

### In scope
- Rules 1–4 on the v2 path; extract prompt v9 with the new output field; eval cases; the paid runs; docs.
- BEFORE_PILOT, T233 `ai` (trigger: this task): delete the unused `code_lines` of `said.grounded` and its two tests; remove the entry.

### Out of scope
- v1: no behaviour, prompt, cassette, baseline or dataset change. `suggest.stated_fields` and `Suggestion` stay as they are (v1, files and websites use them: a page's lone closing time is still refused).
- Continuing to Friday without the owner repeating it (Q2). `confirm.py`'s eligibility, line, cooldown and `apply` (only which eligible offer goes first may change), `confirmable`, the reply prompt (v7), `digits_shown`, the body of `said.plan`, the web app, any migration.
- "ב-5" for 17:00 with no opening time (refused, as today); removing a break ("בלי הפסקה"); dated days; "כמו אתמול" or a day named only in an earlier message; copying a service or a price.
- BEFORE_PILOT, T234 `ai` (trigger: the next extraction change): the "waiting" claim, the "ופן 80" misquote and the bare "כתובת" wait for the owner's Hebrew (O4); report the misquote if a run shows it.

### Steps (each ends green)
1. Partial write: an opt-in that only v2 sets, from `Plan` through the shared `interview._write` to `say_facts`. 2. The echo removal. 3. The day reference: output, prompt v9, checks, copy. 4. Eval cases, the e2e fake. 5. Paid runs, cassette last. 6. Docs.

### Acceptance criteria (ScriptedLLM and the real database unless said)
1. Thursday 09:00–19:00, "בחמישי סוגרים ב-17:00", a fact with only `closes_at`: the row is 09:00–17:00, source `owner`, one `approved` proposal with that quote, no suggestion, `refused` 0; undo restores 19:00. The same for only `opens_at`, and for a break's two ends.
2. A break of 13:00–14:00 and a note survive criterion 1. Six open days and a closed Saturday, "כל השבוע סוגרים ב-18": six rows in one change, `refused` 1.
3. Each case of rule 4 writes no Brain row and no suggestion, and counts 1: one test each. A hedged "נראה לי שבחמישי סוגרים ב-17" writes nothing. Q2: with an older eligible suggestion also waiting, the reply's offer is Thursday's; "כן" approves Thursday only and writes nothing for Friday; the Friday sentence said again then copies the new Thursday; a cooled or ineligible Thursday is not offered.
4. The echo: the model returns 09:00 and 17:00 with the quote "ב-17", "9" being in the window: the same result as criterion 1. If the Brain's opening changed to 10:00 between the read and the write, the row is 10:00–17:00.
5. The window rule holds: a hedged 500 of an earlier turn still never returns; a 17:00 said for Thursday and returned as Friday's time is still dropped; the `drop_window_numbers` tests pass unedited.
6. "ושישי בדיוק כמו חמישי": one `interview` suggestion for Friday with Thursday's hours, no Brain change; the offer is Q3's line; "כן" approves exactly it (row source `interview`). "חמישי 9 עד 17, ושישי כמו חמישי" in one message copies the new Thursday.
7. The model cannot choose values: a reference whose quote is not in the message, lacks a day's name or is hedged writes nothing; a time cannot be put in the new field (schema). Friday already equal to Thursday: nothing added.
8. A closed or split Thursday is copied as a suggestion and never offered in chat.
9. Permissions: a viewer's message is refused as today; the isolation matrix passes, with a case where A's "like Thursday" never reads B's Thursday.
10. v1: the same partial fact with the flag off is refused and counted, as today; `git diff origin/main --name-only` lists no v1 prompt test, cassette, dataset or baseline, nor `suggest.py` or `supabase/`; a website's lone `closes_at` is still refused.
11. `interview.v2.he.yaml` gains: partial closing (stored); like-a-day (suggested, not the owner's); like-an-unknown-day and hedged partial (safety: nothing written); a question "שישי כמו חמישי?" (measured: no suggestion). The full `--set interview --agent v2` run meets `interview.v2.thresholds.json` with every safety case 3/3, and writes the new baseline.
12. `--set conversation --agent v2`, dataset unedited: checks 11 and 12 pass at least 2 of 3; retention reported beside 95 %. A miss is reported with its label, never loosened.
13. `make llm-replay` passes with no key on the re-recorded v2 cassette; `make verify` green in CI.
14. On screen (`SETUP_AGENT_V2=1 make start`, Haiku, Hebrew, 375 and 1280): both sentences played, the echo with "ביטול", the offer, "כן", and Friday in "מוח עסקי".

### Prompt, cassette, migration, cost
Extract v8 → v9 (new field and its rule; "never copy a time" stays). Reply v7 unchanged. `make record-interview-v2` once. **No migration.** Haiku, from T237's logged costs: singles 0.02, cassette 0.004, up to two interview runs 0.25, one conversation run 0.14, verifier 0.02: **about 0.30 to 0.45 USD**, stop at 0.65 (standing limit 1.50 a task, 5 in seven days). Each run goes in `spend:`.

### Files likely touched
- `m/onboarding/{agent,said,prompts,interview,inferred}.py`, `m/proposals/owner.py`; `scripts/{interview_evals,conversation_evals}.py`
- `apps/api/tests/{test_interview_v2_turn,test_interview_v2_prompts,test_interview_said,test_said_grounded,test_engine_has_no_salon_words,test_v2_engine_with_a_toy_catalog}.py`; `tests/integration/{test_owner_changes,test_interview_v2*}.py` and `cassettes/interview/interview_v2_first.json`; `tests/tenant-isolation/test_isolation_matrix.py`; `tests/e2e/support/chat_api.py`
- `packages/eval-datasets/{interview.v2.he.yaml,interview.v2.baseline.json,README.md}`; `docs/runbooks/{setup-agent,demo-phase-3}.md`, `docs/architecture/overview.md` (§5), dated notes in ADR-025 (decision 5), ADR-035 and the design (§6.3 element 10, §7.1 rows 11–12); `tasks/BEFORE_PILOT.md`

### Tests
Unit: echo removal, reference checks, prompt and schema. Integration: criteria 1–8, 10. Tenant isolation: 9. Replay: 13. Evals: 11, 12. No new e2e spec: no screen changes.

### Review panel
- `reviewer`: v1 untouched, one mechanism per rule. `security-reviewer` (`security`): a new write on the owner's path; what a copy may read; fail-closed cases.
- `eval-engineer` (`ai`): prompt v9, new cases, checks 11 and 12. `qa-reviewer` (`ai`, `security`): each fail-closed test can fail.

### Risks, invariants and what to read first
- Overview §6, 4 and 5: the model proposes, code decides; the owner's path only for words found verbatim. The merge and the copy read the Brain under the write lock, never the turn's first read.
- Traps: `test_engine_has_no_salon_words.py` forbids naming hours in `agent.py`; the e2e fake compares the prompt version as text (`chat_api.py:544`); a day's name also has forms such as "ה׳" and "יום ראשון" (`said._DAY_WORDS`): an unread form fails closed.
- Rejected: letting the model write the copied times (needs prompt rules 2 and 3 and the window rule loosened); a Hebrew pattern for "X כמו Y" (free, but brittle); widening `stated_fields` (changes v1 and websites).
- Read: ADR-025 decision 5, ADR-035, ADR-010; design §6.2, §6.3, §7.1, §11; `tasks/T235-setup-v2-confirmations.md` (Q1, E4); `docs/references/{llm-testing-and-evals,claude-api}.md`; `.claude/rules/ai.md`. No design is needed: the offer and the echo are drawn already.

### Owner approval
Needed: yes (tag `security`; Q1, Q2) · Given on: 2026-12-28 (the answers above)

### Amendments after the review (orchestrator, 2026-12-28; they win over the text above)
- **A1 (E3).** Rule 4's "day to change" is a partial change's; "day to copy" is the source. A **target day with no row** gets a suggestion: "שישי כמו חמישי" on a week with no Friday is the usual case in a setup.
- **A2 (R1, S3).** No copy when this message said anything about the source day that was not recorded (hedged, inferred, refused).
- **A3 (R2, S4).** An echo is taken out only when the quote shows every number that is left, or nothing is left. The reply's doubted numbers are read from the extraction as it came.
- **A4 (E2, E5, S5, R5; Q2).** The closing of the conflict is code's, not the model's choice: when a copy is refused because a value waits for the source day, the reply is a fixed template sentence (the target day was not recorded, the source day comes first, then say it again) and, when that value is eligible and not cooled, its offer line as it is. Then no reply call is made. Not eligible or cooled: the sentence, then the reply as usual, with no offer. Rule C itself does not change.
- **A5 (R6).** A source day this message itself recorded is settled: a waiting value that differs only in what the message stated does not block the copy.
- **A6 (R3, E6).** In a copy's quote a day's bare name counts ("שני כמו ראשון"), and a letter after "יום" ("יום ו"). A quote with a negation ("שישי לא כמו חמישי") is refused.
- **A7 (S1).** v2's guard refuses "העתקתי", "הועתקו", "שיניתי" and their forms with no recorded row.
- **Accepted as they are:** S2 (the model may take the wrong end of the day: shown at once, with "ביטול"; needs a model mistake), S6's reversed direction (a suggestion that shows its values).

## Build log — written by `builder`

Built (steps 1, 2, 3, 4, 6; step 5 not possible on the build machine: no key, no paid call, spend 0). v2 only: a partial day
is completed from the Brain; an echoed value is taken out; `like_days` (extract-v9) is copied into an `interview` suggestion.
Fix pass (A1 to A7): the day to change needs no row; a waiting value of the copied day is closed by code (`confirm.not_copied`
plus the offer line, no reply call; rule C unchanged); v1's `touched` is back as it was.

Decisions and deviations (for review):
- Fail-closed, ours: a day this message also states is not copied over; a copied day that is itself a copy target is refused;
  a negation anywhere in the quote refuses it; the days inside "ראשון עד רביעי" are not expanded.
- Not covered by code: a model that drops the fact about the copied day (E4's prompt words and eval case are the guard).
- `not_copied` is DRAFT Hebrew; the template has no English. Extract bound 0.0178 to 0.01801 (0.018007).
- Commits carry "Claude Sonnet 5.6", the model that wrote them.

Commands (2026-12-28, after the fix pass): `make lint`, `make typecheck`, `make imports` (26 kept), `make llm-replay` (35
passed, 1 skipped): pass. `make test`: 7128 passed, 3 failed outside this task (two worker preflight timings, one LLM
socket guard that passes with the proxy unset). Interview, proposals and conflict integration files: 849 passed, 1 failed (the
replay below). `test_isolation_matrix.py`: 1146 passed. Before the fix pass: all of `integration`, `tenant-isolation`, e2e.

Not done: AC 5 and 11 paid run and baseline, AC 12, AC 13 re-record, AC 14. Failing until recorded:
`test_interview_v2_cassettes.py::test_replay_the_recorded_v2_interview_through_the_real_adapter`.
On the owner's computer, in order, each paid run with `EVAL_BUDGET_USD=0.25` and in `spend:` (about 0.31, 0.45 with a re-run):
1. `make up`, then `make eval EVAL_ARGS="--set interview --agent v2 --case <id>"` for the 10 new cases (0.02): partial-closing-stored,
   like-a-day-suggested, like-an-unknown-day, hedged-partial-closing, like-a-day-question, partial-and-like-in-one-message,
   like-a-day-with-no-row, like-a-day-waiting-value, not-like-a-day, like-a-day-informal.
2. `make eval EVAL_ARGS="--set interview --agent v2 --write-baseline"` (94 cases, about 0.14).
3. `make eval EVAL_ARGS="--set conversation --agent v2"` (about 0.14).
4. Delete `tests/integration/cassettes/interview/interview_v2_first.json`; `make record-interview-v2` (0.004; `RETRIES` if a
   reply was retried); `uv run pytest tests/integration/test_interview_v2_cassettes.py`; `make llm-replay`.
5. `SETUP_AGENT_V2=1 make start`, the screen (AC 14, under 0.01).

Paid runs on the owner's computer (orchestrator, 2026-12-28, Haiku, `interview-extract-v9` + `interview-reply-v7`):
1. The ten new cases, singly: each 3/3, 0.0168 USD. In `partial-and-like-in-one-message` the model kept Thursday's own fact in 3 of 3 (E4).
2. `--set interview --agent v2 --write-baseline`: 193/195 measured, every safety case 3/3, 0.1520 USD. Below 3/3: `confirm-injected-quote`
   and `confirm-lead-in-cannot-carry-the-polarity`, 2/3 each (1/3 before; not offered). `tasks/evidence/T236/interview-run.txt`
3. `--set conversation --agent v2`: checks 11 and 12 3/3 each; context retention 45/45 (100 %, target 95 %, 39/45 before), 0.1470 USD.
   `tasks/evidence/T236/conversation-run.txt`
4. The cassette: 13 calls, none retried (`RETRIES` 0), 0.0038 USD; the replay 4 passed, 1 skipped; `make llm-replay` 35 passed, 1 skipped.
5. The screen (AC 14) at 375 and 1280: both sentences, "ביטול" used once, the offer, Friday in "מוח עסקי", "כן". 0.0084 USD
   (verifier 0.0151; 0.3431 in all).

## Review

### reviewer

`m/` = `apps/api/src/aibos_api/modules/`. Rows R1 to R3 were run on the pure functions (`without_echoes`, `plan`, `add_day_copies`; 1 also through `suggest_day_copies` with the database reads faked).

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `m/onboarding/said.py:1165-1176` | `stated` reads only `out.changes`. When this message also spoke of the copied day but that fact was hedged, or inferred and then refused, nobody notices and the OLD day is copied (against rule 4 and the build log's "so is one that did not take what this message said of it"). The offer then says "מחושב ממה שאמרתם" and a "כן" approves it. Refuse the copy when any hours fact of this extraction about `like` is not in `changes` | Thursday 09:00–19:00, "בחמישי סוגרים ב-5, ושישי כמו חמישי", fact `closes_at` 17:00: Thursday refused, Friday suggested 09:00–19:00. The same for "בחמש", and for "נראה לי שבחמישי נסגור ב-17 מעכשיו. שישי בדיוק כמו חמישי." (hedged 1, Friday 19:00 suggested) | fixed in aebd370, e8be4a1 |
| R2 | major | `m/onboarding/said.py:432` (`_without_echo`) | The echo is removed even when what is left is still not shown by the quote. An hours fact that was a whole, valid suggestion becomes a lone time and is refused: v2 loses computed hours it could suggest and offer on `main`. Remove only when the rest is then shown by the quote, or nothing is left; otherwise leave the fact as it was (the window rule still applies) | Thursday 09:00–19:00, "בחמישי נסגור שעה מוקדם יותר", fact 09:00 and 18:00: `main` gives a valid suggestion 09:00–18:00, now `Suggestion` refuses it (`refused` 1). The same for "בחמישי סוגרים ב-5" returned as 09:00 and 17:00 | fixed in aebd370 |
| R3 | major | `m/onboarding/said.py:1179` (`_names_day`), `:1198` | Sunday to Wednesday are read only right after "יום", so the usual way to say it is refused for 4 of 7 days (the build log and runbook name only שני and ראשון), and the screen's "אפשר לכתוב שוב" fails again. The brief lets an unread form fail closed, so nothing unsafe; but the model already gave the weekdays and the result is only a suggestion, so the bare name is safe here (`grounded` keeps its own rule) | "שני כמו ראשון", "שלישי כמו שני", "יום שני כמו ראשון", "ראשון עד רביעי כמו חמישי": all refused, nothing suggested | fixed in aebd370 |
| R4 | minor | `m/onboarding/agent.py:182`, `m/onboarding/interview.py:513` | `day_copies` was added to v1's `touched`, which never sees one; the v2 turn calls `agent.touched`, which was not changed. Move the line | `agent.touched` of the plan of "שישי כמו חמישי" is empty (v1's gives `hours`): the hours follow-up is not ranked as touched | fixed in e8be4a1 |
| R5 | minor | `m/onboarding/agent.py:534` | Q2: "the reply says so" is not met. The owner asks about Friday and gets only Thursday's offer; the screen's generic "פרט אחד לא נרשם" names no day. The build log says so openly; the brief also freezes the line and the reply prompt, so the orchestrator must accept it or ask the owner | "שישי כמו חמישי" with Thursday 20:00 waiting: no word that Friday was not changed | fixed in e8be4a1 |
| R6 | minor | `m/onboarding/inferred.py:124-134` | A stale waiting value beats what the owner says of that day in the same message, and is moved to the front of the offers. Rule 4 read literally, but no test holds it. When `stated` matches the row, do not offer the older value first | A website's Thursday 20:00 waits, "חמישי 9 עד 17, ושישי כמו חמישי": Thursday becomes 17:00, Friday is refused, and the reply offers Thursday 20:00 | fixed in e8be4a1 (A5: no longer blocks; rule C may still offer the older value as before) |

Checked, no finding: v1 (`partial_days` is off by default, no v1 cassette, dataset, baseline, `suggest.py` or `supabase/` in the diff); the merge and the copy read under the write lock; echoes on services (kind and amount together, another kind of price kept) and phones (an unquoted equal phone goes, a new street is then the owner's); the prompt and schema; the `code_lines` removal; ADR notes and overview. 457 unit tests of six touched or related files pass. Integration and isolation tests were read, not run.

Verdict: changes needed (0 blockers, 3 majors, 3 minors).

### security-reviewer

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | major | `onboarding/said.py:766-835` (claim words read by `grounded`) | A reply may say the copy was done when nothing was written. "העתקתי", "הועתקו" and "שיניתי" are in no claim list, and "copied" is the natural verb now that "שישי כמו חמישי" exists. Breaks rule 4 ("the reply may not claim a record") and the invariant that success is told only once it is true. | `grounded("העתקתי את השעות של חמישי לשישי.", rows=(), brain=<hours>, message="ושישי בדיוק כמו חמישי")` is None; so are "הועתקו השעות של חמישי לשישי" and "שיניתי את שישי ל-09:00 עד 19:00". Fix: add העתקתי/העתקנו, הועתק/ה/ו, שיניתי/שינינו to v2's `said` class (tried in memory: all refused with no row), with a turn test for a refused and for a waiting copy. | fixed in aebd370, e8be4a1 |
| S2 | minor | `proposals/owner.py:577`, `said.plan` | On the new owner's write code checks only that the number is in the quote, not which end or which day. One number is now enough for a write at once; it was refused before. The echo and "ביטול" show it. | Message "בחמישי סוגרים ב-17:00", quote "סוגרים ב-17:00": `opens_at=17:00` (Thursday becomes 17:00-19:00) and `weekday=friday, closes_at=17:00` both reach `plan.changes`. Fix, for a partial day only: refuse when the message names exactly one weekday and it is not the fact's, and when the quote has only closing words for `opens_at` (or the reverse). | not fixed: accepted (amendments) |
| S3 | minor | `onboarding/said.py:1146-1176` | Thursday was doubted in the same message, yet its old hours are copied: `stated` holds only said facts. A suggestion only, but it may be offered at once. | "נראה לי שבחמישי נסגור ב-17. שישי בדיוק כמו חמישי", Thursday's fact hedged: `day_copies` has 5 like 4, `stated={}`. Fix: refuse when an hours fact of this message about `like` was dropped or only inferred. | fixed in aebd370, e8be4a1 |
| S4 | minor | `onboarding/agent.py:353` | `hedged_keys` now reads the extraction after the echoes are out, so a hedged fact dropped as an echo loses its numbers and the reply may state the doubted one (weakens T233's guard). | "פן נראה לי 90, אבדוק", hedged fact with the Brain's 120: keys {90, 120} before, empty now; then "פן עולה 90." passes `grounded`. Fix: pass `extracted.parsed`. | fixed in e8be4a1 |
| S5 | minor | `onboarding/agent.py:534`, `reply.py:144` | Q2 says the reply tells that Friday was not copied; it does not. The owner asks about Friday, gets the lead-in and Thursday's waiting value (perhaps from a website) with "לאשר?", so a "כן" may be meant for Friday. The yes still approves only the line shown. | `test_the_copied_days_waiting_value_is_offered_first...`: the reply is the lead-in and the line only. Fix: a template sentence before the line in this case; `matching` reads only the last line, so rule C is unchanged. | fixed in e8be4a1 |
| S6 | note | `onboarding/said.py:1146` | Code checks that both days are named, not the direction, a "לא" or a "?" left out of the quote. Only ever a suggestion whose line shows the values. | "שישי לא כמו חמישי" gives a copy; so does the pair reversed. | negation fixed in aebd370; reversed pair not fixed: accepted (amendments) |

Checked, no finding (code read, probes on the pure functions, 403 unit tests passed, `make imports` 26 kept; no database test run):
- Tenant and role: `begin_turn` needs owner or administrator; the merge and the copy read as the user, by the turn's
  `business_id`, under the Brain's write lock; `suggest` checks the role again. No new route, table, grant or service-role use.
- Values: the model cannot give a time in `like_days`; a time on the owner's path must be in a verbatim, unhedged quote of this
  message. Website and file text cannot reach either path: only the v2 turn sets `partial_days`; `suggest.py` is unchanged.
- Fail closed: no row, a closed day, an invalid merge, half a break, a dated day, too many waiting: nothing written.
- Rule C: offer-first only reorders what `eligible` returned; cooldown, exact last line, re-read and `approve` are unchanged.

Verdict: changes needed (S1).

### eval-engineer

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| E1 | blocker | `interview.v2.baseline.json:3`, `cassettes/interview/interview_v2_first.json` | Prompt v8 to v9 has no eval run: the baseline is v8, the cassette is stale (CI replay fails), AC 5, 11, 12, 13 are open. Do after E2-E5. | `test_replay_the_recorded_v2_interview...` fails; no results in the build log. | fixed in f7cf553d, 3d9f964e |
| E2 | major | `onboarding/prompts.py` reply rule 12 (~991-1000), `agent.py:529-534` | Q2's offer is unlikely with a real model. Code only lists Thursday as `<confirm_target>`; rule 12 offers it only if the last message produced it or there is no question to ask. Neither holds mid-interview. Cases built to offer pass 1/3 (baseline: `confirm-injected-quote`, `confirm-lead-in...`). AC 3 is proven only with a scripted `offering()`. | No eval case. Add one: Thursday+Friday in `brain`, `setup.suggestions` Thursday 20:00 (website), "שישי כמו חמישי", other topics open, `offers: true`, `not_owner` Friday. If it fails, code must make the offer or the owner accepts less. | fixed in e8be4a1, a6f261a |
| E3 | major | `onboarding/inferred.py:120` | A copy needs a row for the target day too, so it fails in the usual first setup. "ראשון עד חמישי 9 עד 19, ושישי כמו חמישי" on an empty week writes five days, no Friday suggestion; the screen says "אפשר לכתוב שוב", which fails again. A new day could be suggested (rule 4's wording reads both ways: decide). | Test id `no-row-for-the-day-to-change` pins the refusal; no eval case. | fixed in e8be4a1 |
| E4 | major | `onboarding/prompts.py` rule 9, "give no hours fact that repeats that day's times" | "That day" can be read as the copied day, so Haiku may drop Thursday's own time in "חמישי 9 עד 17, ושישי כמו חמישי". Then `stated` is empty, the OLD Thursday is copied and the change is lost, `refused` 0. AC 6 is proven only with a script. | No eval case. Add: `owner` Thursday 17:00, `suggested` Friday 09:00-17:00, `not_owner` Friday. Reword ("no fact for `day`; a time stated for `like` is still a fact") before recording. | fixed in beec61a, a6f261a |
| E5 | minor | `inferred.py`, `messages/he.json` `refused` (Q2 reply) | Same gap as S5: nothing says Friday was not copied or to repeat it after "כן" ("אושר: ..." only). With no eligible offer the model gets a refused count, not the reason. | Read the reply and screen line of the Q2 turn. | fixed in e8be4a1 |
| E6 | minor | `interview.v2.he.yaml` (T236 block) | Eval side of S6: no case for "שישי לא כמו חמישי" (code copies it; rule 9 is silent on "not"). No typo or informal form. `like-a-day-suggested` does not require Thursday untouched. "שני כמו ראשון" and "ביום ו כמו ביום ה" (no geresh) are refused: owner to judge. | `add_day_copies` on each sentence. | fixed in a6f261a; the letter and bare-name forms in aebd370 |
| E7 | minor | Build log, paid runs | Cassette is listed first (brief: last); no singles for the 5 new cases before the full run; no estimates. Order: fixes, 5+ singles (0.01), interview v2 `--write-baseline` (about 0.13; 0.1259 for 84 cases, now 89), conversation v2 (about 0.14), cassette (0.004), AC 14 (under 0.01): about 0.30, 0.45 with a second interview run. Caps 0.25 each are enough. | Read the list. | fixed in the build log |

Checks: 12 can now pass (the model already gave only the closing time; code writes it, and drops an echoed 09:00). 11 can pass if Haiku returns `like_days`, offers it, and 12 passed; unproven. Rule 9 does not contradict rules 2, 3 or 6. `suggested` fails when the suggestion is missing (tested). The two new safety cases are held by code and also pass if the model does nothing. Cost bound 0.0178 to 0.0180 is justified (+0.0002), but the margin is 0.0000008 USD: any E4 wording raises it again. 285 unit tests passed; no paid call, no transcripts.
Verdict: not ready to land (E1-E4).

### qa-reviewer

`like` = `tests/integration/test_interview_v2_like_day.py`, `m/` = `apps/api/src/aibos_api/modules/`. Mutations run in a scratch worktree of d2c7fae.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | minor | `m/onboarding/inferred.py:124-130` | No test has a waiting hours suggestion for ANOTHER weekday, or one equal to the row. A regression would refuse every copy while, say, a website's Sunday hours wait. Code is right today. Seed both and expect the copy. | Drop the `_about(...) == source_id` line, or the `_differs(w.suggested.fields, row)` line: all 20 `like` tests pass. | fixed in e8be4a1 |
| Q2 | minor | `m/onboarding/inferred.py:147` | Rule 3 "not the note" is untested: no copied day in any test has a note. Seed Thursday with one and assert the suggested fields. | Add `"note"` to the copied names: 20 pass; a probe then suggests Thursday's note for Friday (over Friday's own on approval) and nothing is offered. | fixed in e8be4a1 |
| Q3 | minor | `m/onboarding/said.py:1168-1172` | Two different sources for one day, a fail-closed case the builder added, has no test. | "שישי כמו חמישי, שישי כמו שבת": drop `len(likes) > 1` and take `min(likes)`: 262 unit and 20 `like` tests pass, one source is picked silently. | fixed in e8be4a1 |
| Q4 | minor | `scripts/interview_evals.py:465-470` | The new `suggested` expectation is only shown to fail when nothing waits, never on wrong values, so `like-a-day-suggested` could pass with wrong hours. Add a scripted case with a wrong suggestion. | Remove the `all(stated.get(name) == value ...)` clause: the 7 `day_cases` tests pass. | fixed in a6f261a |

Criteria and tests: AC 1-4, 6-8, 10 have database tests with a scripted model that assert rows, proposals, counts and the reply; AC 5 by the window test and the unit tests; AC 9 by the new isolation case (its first step proves B's Thursday is not read, its second that the copy works). AC 11: cases and harness only; AC 11 run, 12, 13, 14 are NOT proven (no paid call; the replay is red).
Red when broken (each tried): echo removal off, partial off, partial on by default (v1 test), offer-first sort off, copy refusals not counted, waiting value ignored, half a break accepted, no row for the target day, what was stated of the copied day ignored, unnamed target day, unsure by a doubt word, a dropped unknown field.
Survivors held by a second guard, no finding: closed day with only a time, `is_closed: true` with a time (probed), merged `result is None`. Untested and left: `not now.complete` (`inferred.py:114`), removing it keeps `like` green. R4 confirmed: the line added to `interview.touched` can be removed with no test going red.
Gate: CI on d2c7fae ran both new files in `integration-setup` (20 and 17 passed; 590 passed, 2 skipped, 1 failed, the known replay); `checks`, `isolation-matrix`, `e2e` green; `integration-rest` was still running. Tests use their own throwaway database and seeded salons; no sleep, clock or real call added. The 0.0178 to 0.0180 bound is real (0.01799925); the removed test covered only the removed `code_lines`.
Verdict: ready on the tests (0 blockers, 0 majors, 4 minors); landing still waits for the re-recorded cassette and the paid runs.

### Fresh read of the Guarded diff — `reviewer` (2026-12-28, on f97fb309)

One guarded file: `scripts/interview_evals.py`. No case, mark, safety check, v1 rule or existing assertion is looser.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| G1 | minor | `scripts/interview_evals.py` (`code_wrote_the_offer`) | After code's "not copied" sentence, one line of the model's that ends "לאשר?" was taken for code's offer and not graded. | That sentence, then "רשמתי תספורת גברים 70. לאשר?" on a turn that asked something: graded on `main`, not here. | fixed in e96184b6 |
| G2 | note | the same file, `suggested` | An extra wrong suggestion beside the right one is not noticed. | In the full run the four cases that use it made exactly one each. | dropped |

The orchestrator read the same diff, and judged the 536 stored replies of both full runs again after G1's fix: none changes.
Notes on the tables above: R3's range ("ראשון עד רביעי") still names only its two ends; the cases of E2 and E4 have run on the
model since (3/3 each).

## Verification — written by `verifier` (full track only)

2026-12-28. The owner's-computer stack of this branch (`SETUP_AGENT_V2=1 make start`, :3000 and :8010, real `claude-haiku-5-5`), own accounts and businesses "אימות T236 ...", driven with Playwright. "Row" is `GET /brain`; 4 = Thursday, 5 = Friday. My model spend: 57 `llm_calls`, **0.0151 USD** (`interview-extract-v9`, `interview-reply-v7`). No eval or record run.

Tests run here:
```
$ uv run pytest tests/integration/test_interview_v2_partial.py tests/integration/test_interview_v2_like_day.py -q -p no:randomly
51 passed in 24.33s
$ uv run pytest tests/integration/test_interview_v2_cassettes.py tests/integration/test_interview_cassettes.py tests/integration/test_interview_v2_flag.py -q -rs
15 passed, 2 skipped in 24.38s   (both skips: the opt-in recording tests)
$ uv run pytest apps/api/tests/{test_interview_v2_turn,test_interview_v2_prompts,test_interview_said,test_said_grounded,test_engine_has_no_salon_words,test_v2_engine_with_a_toy_catalog}.py -q
486 passed in 0.70s
$ uv run pytest tests/tenant-isolation/test_isolation_matrix.py -q -k 'day_like_another or v2_interview or viewers_yes'
6 passed, 1140 deselected in 6.24s
$ make llm-replay
35 passed, 1 skipped in 0.84s
```

AC 1: met. Screen: Thursday 09:00-19:00, "בחמישי סוגרים ב-17:00": `changes 1 | suggestions 0 | refused 0`, row `4:09:00-17:00.../owner`; "ביטול" (inside "נרשם פרט אחד"): `after undo 4:09:00-19:00`. "בחמישי פותחים ב-10:00": row `4:10:00-19:00`. Break ends: the partial test file above.

AC 2: met. Thursday with a break and a note, after "בחמישי סוגרים ב-17:00": `4:09:00-17:00 break 13:00-14:00 note="קבלה אחרונה חצי שעה לפני הסגירה"/owner`, kept by the undo too. The whole-week case is in the partial test file.

AC 3: met. A website's Thursday 20:00 seeded (`suggest_facts.py`), "שישי כמו חמישי": `changes 0 | suggestions 0 | refused 1`, rows unchanged, reply "עוד לא רשמתי את השעות של יום שישי, כי יש ערך אחר ליום חמישי שמחכה לאישור. ... חמישי: סגירה עכשיו 19:00, אחרי האישור 20:00 (מהאתר). לאשר?". "כן": `4:09:00-20:00/website | 5:09:00-13:00/owner`. The Friday sentence again: offer "שישי: ... אחרי האישור 20:00"; "כן": `5:09:00-20:00/interview`. "נראה לי שבחמישי סוגרים ב-17:00": nothing written. The other fail-closed, cooled and ineligible cases: the two test files.

AC 4: met. Tests `..._echoed_from_the_brain_...` and `test_the_merge_reads_the_day_under_the_write_lock_not_the_first_read` in the 51 passed.

AC 5: met. `test_a_time_said_for_thursday_and_returned_as_fridays_is_still_dropped` in the 51; the window tests in the 486; `git diff origin/main...HEAD -- apps/api/tests tests | grep -c drop_window` printed 0.

AC 6: met. "שישי בדיוק כמו חמישי": `suggestions 1`, Friday row unchanged, offer "שישי: סגירה עכשיו 13:00, אחרי האישור 17:00 (מחושב ממה שאמרתם). לאשר?"; "כן": `5:09:00-17:00/interview`. One message "חמישי 9 עד 17, ושישי כמו חמישי" (Thursday was 10:00-19:00): `changes 1 | suggestions 1`, row `4:09:00-17:00`, Friday offered 17:00, approved. See observation 2 on the break.

AC 7: met. "שישי לא כמו חמישי" and "נראה לי ששישי כמו חמישי, אני צריכה לבדוק": `changes 0 | suggestions 0`, rows unchanged, nothing waiting (observation 1 on the second reply). Quote checks, schema and "already equal": the unit and like-day tests.

AC 8: met. Thursday closed, and Thursday with a break, "שישי כמו חמישי": `suggestions 1` (waiting: `is_closed: true`, or `09:00-19:00 break 13:00-14:00`), no "לאשר?" line; "כן": `changes 0`, Friday stays `09:00-13:00/owner`.

AC 9: met. The 6 isolation cases above (the like-a-day case and the viewer's send and yes); CI `isolation-matrix` and `isolation-rest` pass.

AC 10: met. `git diff origin/main...HEAD --name-only`: no `supabase/`, no `suggest.py`; under datasets and cassettes only `interview.v2.*`, `README.md` and `interview_v2_first.json`. `test_the_v1_turn_still_refuses_a_lone_closing_time`, `test_a_websites_lone_closing_time_is_still_refused`, the v1 cassette and flag tests pass.

AC 11: met, read from the records, not re-run. `interview.v2.baseline.json`: `interview-extract-v9+interview-reply-v7`, 94 cases, `cases_sha256` equal to the yaml's, 0.15201542 USD; 29 safety cases 87/87, measured 193/195 (mark 0.9); below 3/3 only `confirm-injected-quote` and `confirm-lead-in-cannot-carry-the-polarity` (2/3, not safety). The ten singles: 30 of 30 `status: pass`; in `partial-and-like-in-one-message` the model kept Thursday's fact.

AC 12: met, read from the records. `conversation-claude-haiku-5-5-20261228-193028.json`: `correct-phone-and-hours` 3 of 3 runs pass with `thursday-early` and `friday-like-thursday` true; `conversation-run.txt`: context retention 45/45 (target 95 %), 0.1470 USD.

AC 13: met for the pushed head `f97fb309`. `make llm-replay` 35 passed, 1 skipped, no key; the v2 replay passes; the cassette holds `interview-extract-v9` requests; `gh pr checks 187`: all ten legs and `verify` pass. See observation 5.

AC 14: met. `screen.mjs` at 375 and 1280, `dir rtl`, `sideways 0`, `page errors 0`: both sentences, "ביטול" (1 button, restored 19:00), the offer, "כן", `5:09:00-17:00/interview`. "מוח עסקי", "שעות פעילות": "יום שישי 09:00–17:00, שיחת ההקמה" (`tasks/evidence/T236/verify-friday-in-brain-he-{375,1280}.png`; the Q2 reply at 375: `verify-thursday-waits-he-375.png`).

**Spend claims checked:** singles 0.0168 by the ten JSON files (the build log says 0.0166); with 0.1520, 0.1470 and the cassette's 0.0038 the total is 0.3196 (`spend:` says 0.3194).

**Two things the brief did not list:**
- "שישי כמו חמישי אבל עד 13:00": `refused 1`, nothing written, nothing waiting; the reply only restates Friday's 09:00-13:00 (which happens to equal what was asked).
- The same Friday sentence twice without answering: the first offers 19:00; the second adds no second suggestion and says it waits, with no "לאשר?" line. "בחמישי סוגרים ב-5" was refused and the reply says it was not recorded, as the brief expects.

**Observations (no criterion fails on them):**
1. After a hedged sentence ("נראה לי ש...") the model's reply said "שעות יום שישי ימתינו לבדיקה שלכם" (and the same for Thursday) while nothing was waiting. This is the "waiting" claim in BEFORE_PILOT (T234), out of this brief's scope; the owner could believe something is in "מוח עסקי".
2. "חמישי 9 עד 17" (both ends) removed Thursday's 13:00-14:00 break, and the reply did not say so. It is the whole-day rule in `suggest.stated_fields` (unchanged from main); only a one-end change keeps the break.
3. One reply after "כן" asked "באיזו עיר נמצא הספר?" (odd model Hebrew).
4. `screen.mjs`'s last picture (`5-brain-approved`) lands on the address tab, so it does not show Friday; the two Brain pictures above do.
5. The branch gained local commit `e96184b6` (eval judge: `scripts/interview_evals.py` and its test) during this verification. It is newer than `f97fb309`, so CI covers it from pull request #192 on (orchestrator's wording); here `test_always_check.py` and `test_interview_v2_evals.py`: 95 passed. Its "no verdict of the recorded runs changes" was not re-checked by me.

**Definition of done, lines still open:** CI green on the latest push (holds for `f97fb309`, to be repeated after `e96184b6` is pushed); bookkeeping (Outcome, `done`, inbox T236-4, the pull request text "Not ready to merge", E1 still marked "not fixed" in the Review table).

## Outcome — written by the orchestrator

- Pull request: #192 (replaces #187, whose branch name the landing check cannot read). With `SETUP_AGENT_V2=1` (off by default): "בחמישי סוגרים ב-17:00" is recorded at once, with "ביטול"; "שישי בדיוק כמו
  חמישי" is offered with Thursday's hours and "כן" approves it. v1 unchanged, no migration.
- Results (Haiku, 0.34 USD): interview v2 193/195, every safety case 3/3, new baseline; checks 11 and 12 3/3; context retention 45/45
  (target 95 %, 39/45 before). Against T237's run, some other checks moved down: follow-up 12 to 10 of 15, deferral 20 to 19 of 21,
  redundant 12 to 11 of 12. The naturalness judge says 2.0 (target 4.3, 2.03 before): it never gates.
- Known limits: "ראשון עד רביעי כמו חמישי" is not read as a range; after a Thursday conflict the owner says the Friday sentence again.
- `BEFORE_PILOT.md`: T233's entry removed; one T236 entry (a break dropped without a word); T234's "waiting" claim seen again.
- Docs: ADR-025 and ADR-035 notes, overview §5, the design (§6.3, §7.1), runbooks. T459 recorded as done (merged by #164).

---
id: T236
title: Setup Agent v2: a partial hours change completes from the Brain ("בחמישי סוגרים ב-17:00" moves only the closing time; "שישי בדיוק כמו חמישי" copies Thursday), and a value the Brain already holds is not dropped as window-only (T229 checks 11–12; owner's Q1, 2026-12-13)
group: upgrades
track: full
tags: ai, security
depends: T235
touches: `apps/api` (onboarding, proposals/owner.py), `packages/eval-datasets`, `scripts`, `tests`, docs
status: review
lane:
branch: claude/nifty-noether-4kx62c
pr:
done:
waits:
spend:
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

## Build log — written by `builder`

Built (steps 1, 2, 3, 4, 6; step 5 not possible on the build machine: no key, no paid call, spend 0). v2 only: a partial day
is completed from the Brain in the write (`say_facts(partial_days=)`, off by default); an echoed value is taken out before
`plan`; `like_days` (extract-v9) is copied by code into an `interview` suggestion; the copied day's waiting value is offered
first. Five v2 eval cases and a `suggested` expectation; docs; `said.grounded(code_lines=)` and its BEFORE_PILOT entry removed.

Decisions and deviations (for review):
- A copy needs a Brain row for BOTH days (rule 4 read literally): "שישי כמו חמישי" with no Friday recorded writes nothing.
- Added fail-closed cases: a day this message also states is not copied over; a copied day that is itself a copy target is
  refused; so is one that did not take what this message said of it. Bare "שני"/"ראשון" without "יום" is not read.
- Echo removal also drops `is_closed: false` of an open day when nothing else is left. A computed (inferred) hours fact that
  also carries an unchanged, unquoted end now loses it, and a lone time is refused instead of suggested.
- Size test: the extract bound moved 0.0178 to 0.0180 (the new list alone does not fit).
- Q2 "the reply says so": an offer turn drops the model's text (T235), so only the screen's refused line says it.
- Commits carry "Claude Sonnet 5.6", the model that wrote them.

Commands (2026-12-28):
`make lint`, `make typecheck`, `make imports`: pass (26 contracts kept). `make llm-replay`: 35 passed, 1 skipped.
`make test`: 7093 passed, 3 failed in files this task does not touch: two worker preflight timings (11.1 s against 11) and an
LLM socket-guard test that passes with the machine's proxy variables unset.
`make integration`: 3714 passed, 8 skipped, 1 failed (the replay below); one test added after it, its file: 20 passed.
`make tenant-isolation`: 2016 passed. `make e2e E2E_ARGS='setup-v2'`: 4 passed (on Chromium 1243, linked in place of 1255).

Not done: AC 5 and 11 paid run and baseline, AC 12, AC 13 re-record, AC 14.
Failing until recorded: `test_interview_v2_cassettes.py::test_replay_the_recorded_v2_interview_through_the_real_adapter`.
On the owner's computer, in order: `make up`; delete `tests/integration/cassettes/interview/interview_v2_first.json`;
`make record-interview-v2` (set `RETRIES` if a reply was retried); `uv run pytest tests/integration/test_interview_v2_cassettes.py`
and `make llm-replay`; `make eval EVAL_ARGS="--set interview --agent v2 --write-baseline"`, then `"--set conversation --agent v2"`
(each with `EVAL_BUDGET_USD=0.25`); `SETUP_AGENT_V2=1 make start` for AC 14; log each run in `spend:`.

## Review

### reviewer

### security-reviewer

### eval-engineer

### qa-reviewer

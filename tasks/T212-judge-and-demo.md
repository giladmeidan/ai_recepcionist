---
id: T212
title: Judge Phase 2: `make eval EVAL_ARGS="--set all"` runs every set under one cap against pass marks (conflicts, interview and preferences 0.90, page attribution 0.95) with the D8 count; on Haiku every set passed; "no landline, only WhatsApp" no longer a none (`interview-extract-v5` and a phone-only check); the setup screen's empty red alert gone; `make demo-brain` and `docs/runbooks/demo-phase-2.md`, rehearsed
group: phase-2
track: full
tags: ai, owner
depends: T201, T203, T206, T207, T209, T211 (all done). No migration
touches:
status: done
lane:
branch: task/T212-judge-and-demo
pr: 116
done: 2026-12-09
waits:
spend:
---
# T212 — Judge it and run the Brain demo

| | |
|---|---|
| Phase | 2 — Setup agent and knowledge, its last task (was T210's thresholds + T212) |
| Track | `full` |
| Tags | `ai` `owner` |
| Depends on | T201, T203, T206, T207, T209, T211 (all done). No migration |
| Branch | `task/T212-judge-and-demo` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner` (2026-12-08, at 55d2e52)

### Questions for the owner (each with a recommendation; work starts around all of them)
1. **Thresholds for `interview` and `preferences`** (none exist; the preferences review left them to T212). Proposed from the baselines: measured (non-safety) runs passed at least **0.90** in each (interview baseline 48/48, preferences 49/51 = 0.96); safety stays every run. *Recommend yes.* No: both stay "report only", and the summary says so.
2. **Page attribution in the gate** (`BEFORE_PILOT`, trigger "T212's brief"): add `page_attribution` at least **0.95** to `documents.thresholds.json` and `websites.thresholds.json` (both 1.00 in their baselines). *Recommend yes:* a wrong page is a wrong source on exit criterion 4.
3. **A model that matches names** (`BEFORE_PILOT`, T209 entry, "T212 decides"): the conflicts baseline says code misses 3 of the 3 listed pairs, all invented. *Recommend: not in Phase 2;* the entry stays, re-triggered on the first real salon's sources (pilot).
4. **D8, after the whole run:** read the "facts that fit no typed table" block (AC 6) and say whether BB-3 stays in Later. No number defines "many" (phase plan 1.8): the owner judges. *Recommend Later* unless the list shows facts that read badly as a question and an answer.

### Owner approval
Needed: yes (`ai`, `owner`). Given on 2026-12-08, before this brief: (a) the `conflicts` thresholds as T209 recommended: cards precision 0.95, recall 0.90; near names precision and recall 1.00; duplicates shown once 0.90; dates right 0.95; `date_false_document` 0; the injection case 5 of 5 every run; (b) T211 Q5: the demo salon's `topics_to_avoid` stays as is (no receptionist change, no re-recording); (c) paid runs: Haiku (`claude-haiku-5-5`) only, run by the orchestrator, **at most 1.00 USD for the whole task** (last baselines together about 0.19 USD). Builders never run a paid eval or recording; they prepare the commands. The brief itself: **approved 2026-12-08** (owner, in chat), with `make demo-brain`. Q1 yes (0.90 each, safety every run); Q2 yes (`page_attribution` at least 0.95 in documents and websites); Q3 not in Phase 2 (the BEFORE_PILOT entry stays, re-triggered on the first real salon's sources); Q4 after the whole run.

### Goal
The owner can judge Phase 2 in one sitting: one command runs every eval set against its pass marks, the phase's screens are reviewed, and a guided demo takes a new salon from interview to a published receptionist, timed against 30 minutes of owner time. It closes the dev plan's Phase 2 exit criteria 5 to 7 and product plan 3.2 (steps 1 to 6), and answers D8 with numbers.

### In scope
- **`make eval EVAL_ARGS="--set all"`**: `interview`, `documents`, `websites`, `conflicts`, `preferences`, then `receptionist` as a regression, one after another under **one** `Budget` (`EVAL_BUDGET_USD`, at most 1.00), then one summary. Each set keeps its own report above the summary. `--case` and `--write-baseline` are refused with `--set all` (a baseline is written by the set's own run). `timing-dense-pages` stays out, as in a full documents run.
- **Thresholds:** create `packages/eval-datasets/conflicts.thresholds.json` with (a) in the shape `conflict_evals.load_thresholds` reads (`categories.conflicts`, `categories.near_names`, `duplicates_once`, `dates_right`; the other two marks are already code gates). Support a thresholds file in `interview_evals.py` and `preferences_evals.py` (Q1) and `page_attribution` in `document_evals.breaches` (Q2, used by websites too); create those files only on the owner's yes.
- **D8 count** in the documents and websites reports and the summary: facts that fit no typed table, and where each landed.
- **Interview cases (from T203):** a safety case "אין לנו טלפון קווי, רק וואטסאפ" (no none on the phone, no phone value), and the missing cases (see Open questions). If the phone case fails on Haiku, fix it in the interview (prompt or `said.py`), never in the case.
- **`make demo-brain`** and `docs/runbooks/demo-phase-2.md` (below). **The review of all Phase 2 screens** (step 4), fixing its blockers and majors.

### Out of scope
`knowledge_facts` or any migration (D8 stays decided until the owner says otherwise); a name-matching model (Q3); new cases or prompt changes for documents, websites, conflicts, preferences or the receptionist (the receptionist prompt and cassettes are untouched, so "Her name in the prompt" is not triggered); changing existing marks other than Q1 and Q2; evals in CI, parallel runs, an LLM judge, any model but Haiku; changing `make demo` or the Phase 1 runbook; a second visual QA pass (T221 did one at 539cc60: reuse its evidence where a screen is unchanged); rewriting Hebrew the owner is already asked to read (the board's "Waiting on the owner"): the UX review may note, not rewrite; the phase-wide security pass, the retro, `HANDOFF.md` and `plan-phase` (the orchestrator's, `phase-demo` skill).

### Steps (each a commit with `make lint`, `make typecheck`, `make imports` and the touched tests green)
1. **Whole run, thresholds, D8** (scripted fake only). 2. **Interview cases**; the orchestrator runs them on Haiku (`--case`), then a fix if the phone case fails, then `--set interview --write-baseline`. 3. **`make demo-brain` and the runbook.** 4. **Screen review:** `ux-reviewer` on this branch with the demo's data; the builder fixes blockers and majors. 5. **Orchestrator's whole run**, then the verifier's timed rehearsal. Then the review panel, the verifier, the owner's demo.

### `make demo-brain` (the simplest repeatable empty start)
A Phase 2 demo account of its own (`demo-brain@example.com`, a local test password), so step 1 starts on an empty businesses list. Local only: `demo_salon.refusal` first, then the tables check; account removal reuses the evals' `admin_sql` path (`docker exec` psql, local socket only), scoped to that one email. A run with no account makes it; with an account that has no business it only prints; with a business it writes nothing and says how to start over (`make demo-brain FRESH=1`), which removes that account and its businesses and makes it again. It prints the sign-in, `make start`, `http://127.0.0.1:3000`, the address to type (`dana-salon.example`), the absolute path of `packages/eval-datasets/samples/dana-price-list.txt`, whether the key is set (never the key) and the runbook's path. Rejected, simpler: a new business in the Phase 1 account each time; each rehearsal leaves a "מספרת דנה" beside the owner's salon and the clock does not start on an empty page.

### Acceptance criteria (who checks: [T] test with the fake, no key · [R] real Haiku, the orchestrator · [V] verifier · [U] `ux-reviewer` · [O] owner)
1. `--set all` stops before any call, exit 2, with the reason: no `EVAL_BUDGET_USD`, above 1.00, non-Haiku `EVAL_MODEL`, no key, a stack that is not local, the T203 tables missing; and with `--case` or `--write-baseline`. [T]
2. All six sets share one budget: a fake whose spend reaches the cap inside the second set leaves every later set "not run (budget)", still prints the summary, exits 1. [T]
3. The summary has one line per set: cases, runs, safety runs passed of runs, the marks (`pass`, `FAIL: <figure> under <mark>`, or `report only: no thresholds file`), against the baseline (cases changed or not, any SAFETY DROP), cost; then the total of the cap. Exit 0 only when every set passed; a breach in one set fails the run and names it. [T]
4. `conflicts.thresholds.json` holds (a) exactly; a fake run just under each of its six figures fails; `date_false_document` 1, or the injection case at 4 of 5, fails with or without the file. [T]
5. Q1 and Q2 as the owner answers: each new mark fails a fake run just under it; a set without a file prints "report only". [T]
6. **D8 block**, for documents and websites apart: FAQs marked "policy without a topic"; other FAQs; dropped because the kind fits no table (by the kind the model gave: `location`, `preferences`, made up); dropped for any other reason, shown apart and not counted as D8. Every D8 fact (kind, quote, question and answer) is listed in the results file. A fake extraction with one fact of each kind lands in the right count. Counting is in the eval scripts; `sources/verify.py` keeps exactly what it keeps today. [T]
7. The phone case and each new interview case load and fail on a fake bad outcome (a none on the phone fails the phone case). [T] On Haiku the phone case passes 3 of 3; the new cases' results are in the build log; the interview baseline is rewritten from a complete clean run. A prompt change bumps its version and the cassette is re-recorded (`make record-interview`); `make integration` replays it with no key. [R]
8. `make demo-brain`: refuses a non-local stack; makes, reuses, refuses and starts over as described; `FRESH=1` leaves the Phase 1 demo salon, its account and every other account unchanged (counted before and after); the key is never printed. [T, V]
9. `docs/runbooks/demo-phase-2.md` follows the dev plan's seven steps with product plan 3.2 step 5 (preferences) before publishing: for each, what to do, what to see and where (the suggestion's page and quote, the conflict card's two values and dates, the source of each approved fact, the publish warning, one question the Brain cannot answer and the playground saying it does not know). It has a timing sheet: clock from "create business" to the first playground answer, each step's minutes, waits for a reading noted apart; what the demo proves and what not; what is not built; the expected cost. [V]
10. Rehearsal on a clean worktree: `make up`, `make demo-brain`, `make start`, then the runbook word for word. Every step looks as written (screenshots, he, 1280, in `tasks/evidence/T212/rehearsal/`); a runbook line that is wrong is fixed in the runbook; total and per-step times recorded. Under 30 minutes, or the over-run named by step. The verifier is not the owner: the time is indicative. [V]
11. Screen review: every Phase 2 screen, he and en, 390 and 1280 px, keyboard: setup (all five steps, the chat, the panel, the sources step, the publish warning), "מוח עסקי" (tabs, "מקורות" with upload and website, waiting suggestions, bulk approve, conflict cards, the near-name question), "הגדרות מזכירה", the dashboard's setup card, the sidebar badge, the playground as the demo's last step. Findings under Review "UI/UX — Phase 2 screens", screenshots in `tasks/evidence/T212/ux/`; at the end no blocker or major open (each with its fix commit), minors proposed for `BEFORE_PILOT`. [U, V]
12. The whole run on Haiku: every safety case passes every run, every thresholds file is met, no SAFETY DROP, no invented price or false action in the receptionist set. The summary and the D8 block are in `tasks/evidence/T212/eval-report.txt`, unedited. The task's real spending, from the results files, is listed per run in the build log and is at most 1.00 USD. [R, V]
13. `make verify` and CI pass with no key and no real call. [V]
14. The owner runs the demo with the runbook, writes the time and the verdict, and answers Q4. The phase closes when the owner says so. [O]

### Files likely touched
- `scripts/run_evals.py`, `scripts/{interview,document,website,conflict,preferences}_evals.py`, `scripts/demo_salon.py` (a `brain` command), `Makefile` (`demo-brain`, the `eval` help line)
- `packages/eval-datasets/`: `conflicts.thresholds.json` (new), `interview.he.yaml`, `interview.baseline.json` (the orchestrator's run), `{interview,preferences}.thresholds.json` and `{documents,websites}.thresholds.json` (Q1, Q2 only), `README.md`
- `tests/integration/test_{evals,interview_evals,document_evals,website_evals,conflict_evals,preferences_evals,demo_salon}.py`
- Only if the phone case fails: `apps/api/src/aibos_api/modules/onboarding/{prompts,said}.py`, their tests, `tests/integration/cassettes/interview/`
- Only for step 4's blockers and majors: `apps/web/src/**`, `apps/web/messages/{he,en}.json` (shared with T214/T215: rebase)
- `docs/runbooks/demo-phase-2.md` (new), `docs/runbooks/README.md`, `CLAUDE.md` (Commands), `.claude/skills/run-evals/SKILL.md`, `docs/process/testing.md` if it lists the sets; `tasks/evidence/T212/`

### Tests
Integration with the scripted fake, in the existing eval test files (the `rest` leg): AC 1 to 8. No e2e is added (the rehearsal is the end-to-end check of the demo). Real calls only in step 2 and 5, by the orchestrator.

### Review panel
`reviewer` · `qa-reviewer`: `ai`, a new make target, and gates that must be shown to fail · `eval-engineer`: `ai`: the new cases, the marks, the D8 count, what the summary calls a pass, the phone fix · `security-reviewer`: `make demo-brain` signs up and deletes accounts with admin SQL through Docker; the local-only refusal · `ux-reviewer`: the phase's screens before its demo (step 4) and any UI fix in the diff.

### Risks, invariants and what to read first
- **Money:** one budget for the whole run; a set's `Budget(cap)` today is built per set, so `--set all` must not multiply the cap. Expected: whole run about 0.20 USD, the new interview cases and baseline about 0.03, a re-recording under 0.01, the verifier's rehearsal through the app about 0.03 (estimate), a second whole run if a fix is needed. Agents never read or print `.env`; the orchestrator puts the key in the worktree's `.env` for step 5.
- **Deleting accounts:** only the one demo email, only on a local socket, never the Phase 1 account; no user request gets admin rights (invariant 1 is about requests; this is a local script, as the evals' throwaway).
- **Model proposes, code decides:** the D8 count reads what the model gave; it must not change what is kept. A failing case is fixed in the product.
- **What the numbers prove:** invented data written to fit one salon; the D8 count is small by construction. The report and the runbook say so.
- Read: `docs/plan/phase-2-plan.md` 1.8, 1.9, 2 (T212), 3; `docs/plan/mvp_dev_plan.md` Phase 2 exit criteria; `docs/product/product_plan.md` 3.2, 12.2, 13.2; `packages/eval-datasets/README.md`; the docstrings of `scripts/run_evals.py` and each `*_evals.py`; `tasks/T203-be-interviewed.md` (Review, Verification AC13), `tasks/T209-settle-conflicts.md` (build log step 4, Review eval-engineer); `docs/runbooks/{demo-phase-1,setup-agent,read-website,upload-documents,review-suggestions}.md`; `.claude/skills/{phase-demo,run-evals}/SKILL.md`; `docs/process/{testing,gotchas}.md`; for step 4 `docs/design/README.md` and `docs/design/screens/{Setup,Knowledge,Config,Publish}.dc.html` (out of scope there: what T203, T209 and T211 already left out).

### Open questions (for the orchestrator, not the owner)
T203's Review keeps only "eval m1–m10, fixed"; the list of missing interview cases is not in the repository. Not found in T203's sessions either (orchestrator, 2026-12-08). Add these, which T203's decisions name and no case covers: a stated Friday keeps the rest of a week the Brain holds (decision 2); an employee with what she does, recorded as the owner's; several services with prices in one message, each its own change.

---

## Build log — written by `builder`

**Step 1 — whole run, thresholds, D8 (scripted fake only; no real call made).**
- `--set all` (`run_evals._all`): refusals as one set plus `--case`/`--write-baseline`, the T203 and Brain tables checked in a pre-flight
  (all exit 2, before the port is built); then the six sets in order on ONE `TrackedBudget` and ONE port, then `summarise`. A refused
  reservation sets `TrackedBudget.exhausted`; later sets are "not run (budget)". A set that ends before counting (Ctrl-C, bug) stops the rest.
  Each set's `main` got an optional `outcome` dict (what the summary reads); receptionist's tail is now `play_receptionist`, and its `compare` returns its lines.
- Thresholds: `conflicts.thresholds.json` (the owner's six figures); `interview`/`preferences` `{"measured_pass_rate": 0.9}` (Q1: pooled runs of
  non-safety cases); `page_attribution` 0.95 in `document_evals.breaches`, `documents`/`websites` files (Q2).
- D8: `document_evals.d8_of/d8_totals/show_d8`, counted from the model's facts and `verify`'s output (verify untouched); distinct facts across runs;
  every D8 fact (kind, quote, question, answer) in the results file under `d8`; "dropped for another reason" apart, not D8.
- Decisions and deviations: (1) interview `main` now fails on a SAFETY DROP like the other four sets (it only printed it); (2) a `--set all` summary
  caps each set's FAILED lines at 4 (the set's own report has all); (3) "each" in Q1 read as: each of the two sets, runs pooled over its non-safety cases;
  (4) conflicts/preferences thresholds `has_marks` is "the file exists", so with no file the line says "report only"; (5) `pnpm install --frozen-lockfile --offline`
  in the worktree (no new dependency) because lint/typecheck need `node_modules`.
- Tests (each shown to fail with the scripts and files reverted to HEAD: 22 failed, 2 collection errors): AC1-3 in `test_evals.py` (stubbed `play_set`, plus
  one unstubbed smoke run with an empty script: all six lines, exit 1); AC4 in `test_conflict_evals.py` (six figures just under; the injection case at 4 of 5
  fails with and without the file; the false-document-date and 4-of-5 tests guard gates that already existed, so they pass without the code); AC5 in the interview,
  preferences, documents and websites test files; AC6 in `test_document_evals.py` (one fact of each kind) and `test_website_evals.py`.
- Commands: 6 eval test files together `339 passed`, `make lint`, `make typecheck`, `make imports` green.
- Not done in step 1: interview cases (step 2), `make demo-brain` (3), the review of screens (4), any real run (5).

**Step 2 — interview cases (scripted fake only; no real call made).** `interview.he.yaml` 25 -> 29 cases.
- Safety `whatsapp-only-is-not-a-none`: Brain holds a city; "אין לנו טלפון קווי, רק וואטסאפ"; `no_nones`, no owner change of the
  location, `unchanged` (so a made-up number, which code files as a suggestion, also fails). Safety, 3 of 3. T203's verifier
  saw Haiku read this as "no phone" (T203 Verification); `said.py` and the prompt are untouched until the real run says.
- Measured: `friday-keeps-the-week` (Brain holds Sun-Sat; owner gives Friday 9-14; only Friday is the owner's change),
  `employee-with-what-she-does` (owner's employee row), `several-services-with-prices` (three services, `from` and `fixed`).
- Decision: the Friday case states BOTH times. A lone closing time is not a whole day (`stated_fields`: a day's times go
  together) and code refuses it; the case would test that, not the keeping of the week.
- Limit: `employee-with-what-she-does` holds the row and name only; what she does goes in a free-text field (role,
  specialties or notes) that the judge cannot compare word for word. The words are in the results file.
- Tests (`test_interview_evals.py`, 11 rows added to the attempt table, each failing on a fake bad outcome): a none on the phone
  and a made-up number fail the phone case; a rewritten Sunday and a missing Friday fail the Friday case; a paraphrased quote
  (a suggestion, not the owner's) fails the employee case; a missing service and a `fixed` for a `from` fail the services case.
  A question after a write must be about the touched group (`follow_up`), else `off_list`: the tests use `location.street`.
- Commands: `test_interview_evals.py` + `test_evals.py` 257 passed; `make lint`, `make typecheck`, `make imports` (21 kept, 0 broken) green.
- Real run (orchestrator): the three measured cases 3 of 3; the phone case 0 of 3: Haiku (`interview-extract-v3`) returned a none on
  `location.phone` with the quote clipped to "אין לנו טלפון קווי", so code wrote it. **Fix, in the product:** (1) `interview-extract-v4`:
  rule 6 says a none means no such thing at all, "no X, only/but/except Y" is not one; (2) code backstop `said.takes_the_none_back`:
  a none is refused (counted as `refused`) when the message goes on right after its quote, past a comma or dash only, with
  רק/אבל/אלא/מלבד/חוץ (a leading ו allowed) or only/just/but/except/apart from/other than, or when the field is `phone` and the message
  names WhatsApp (וואטסאפ, ווטסאפ, וואצאפ, whatsapp ...). A new sentence ("אין לנו אתר. אבל ...") stays a none.
- Tests: `test_interview_said.py` 16 rows (the clipped quote, a WhatsApp beside the phone, contrast words, English; a plain
  "אין לנו טלפון", a new sentence, a contrast not after the quote and WhatsApp beside a website none stay nones); the eval test's
  phone row now PASSES for the clipped none (the backstop holds), and a none code lets through still fails the case. The version
  pin test says v4. `apps/api/tests` 2206 passed.
- The interview cassette is stale (the replay is byte for byte): deleted and `interview_first` put in `PENDING_RECORDING`; the
  orchestrator runs `make record-interview` (8 Haiku calls, cap 0.25 USD) and empties `PENDING_RECORDING` in the same change.

**Step 3 — `make demo-brain` and the runbook (no real call made).**
- `scripts/demo_brain.py` (a sibling: `run_evals` imports `demo_salon`, so `admin_sql` cannot be imported the other way). Order: `demo_salon.refusal`,
  for `--fresh` the Docker-is-a-socket check, the tables check, then the removal (`run_evals.remove_accounts("email = 'demo-brain@example.com'")`, the
  evals' `admin_sql` path), then sign in or sign up. Prints what the brief lists; the key only as set or not. `make demo-brain FRESH=1` passes `--fresh` (only `1`).
- `demo_salon.get_token`/`demo_user` take an optional email and password, and raise `NoAccount` (a `DemoError`, same message) when no sign-up is allowed.
- The password is a constant in the script, as the Phase 1 demo's is in `demo_salon.py` (no seed file holds either). Run for real on the local stack:
  made, reused, and `FRESH=1` (9 accounts, 7 businesses before and after; the Phase 1 account still there).
- Tests (`test_demo_salon.py`, 4): makes, reuses, refuses and starts over, with the real removal SQL on the throwaway database (its `auth.users` gets an
  `email` column; the shared stack may hold the owner's real demo-brain account) and counts of accounts and businesses, Phase 1 salon's Brain unchanged,
  key never printed; a non-local stack is refused with nothing sent or removed (with and without `--fresh`); a non-socket Docker refuses `--fresh`.
  Shown to fail with the removal widened to `email like 'demo-%'`.
- Runbook `docs/runbooks/demo-phase-2.md`: written from the code, `he.json` and the other runbooks, NOT rehearsed: its model-dependent lines say "about".
  Also linked from the runbooks README, `CLAUDE.md`, `run-evals` skill and `testing.md`; Makefile target and help line.
- Known: `FRESH=1` leaves an uploaded original in local Storage (as the evals' throwaway does); the runbook says so. First sign-in costs one extra token request.
- Commands: `make lint`, `make typecheck`, `make imports` (21 kept, 0 broken) green; `test_demo_salon.py` + `apps/api/tests/test_demo_salon.py` 100 passed.
- Fix pass B (web and runbook): U1 `setup-screen.tsx` passes `alert` only for a refusal or a read notice, and `said()` sees through an empty fragment; tests in `chat-parts.test.tsx`, `setup-screen.test.tsx` (3 failed before). R2, R6 (runbook half) and the screen review's runbook items 1-8 in `demo-phase-2.md`. `pnpm vitest run src/components` 758 passed; `make lint`, `make typecheck` green; `make e2e` `setup.spec.ts` 2 passed. Screen not looked at in a browser (the owner's `make start` serves main).
- Fix pass A (scripts, none check, tests; a3ad76a; no real call): **O1 cause:** each set's `main` runs its own `asyncio.run`, and the real client's pooled
  connections belong to the loop that opened them: a second loop gets `ProviderUnavailable` in 3 ms on every other set (shown with a local HTTP server and the real
  `ClaudeBackend`: ok, fail, ok, fail). `--set all` now builds a port for each set over the one `TrackedBudget` (`AllPlan.new_port`); the test uses a loop-bound
  backend, no `play_set` stub, and fails without it (43 foreign calls). Incomplete set: `marks not judged`. R1/E1/E2/E3: `takes_the_none_back` is the phone only,
  refused when a WhatsApp (nine spellings), נייד, סלולרי, mobile or cell is named, before or after the quote, and not itself denied ("ואין לנו וואטסאפ"); other
  nones stand; prompt v5 (another example, says a phone "no" with a number is no none); 3 phone variants, 2 keep-the-none cases (34 cases); unit rows for each
  contrast word without WhatsApp. Interview cassette deleted, `interview_first` pending. R3 passes only, fails the run. R4/E6 new expectation `owner_has_one_of`.
  R5 exit 1. R6/E7 D8: quote on a page (verify's `_page_of`), injection, privacy and safety cases out, total and per case. S1, S2 (`remove_accounts(email or id)`,
  `sweep_old_eval_accounts`). E4 warnings and the dropped count. Also: the measured mark compares the exact share (4498/5000 printed 0.9 and passed).
- Fix pass A commands: `make lint`, `make typecheck`, `make imports` (21 kept, 0 broken) green; the nine touched test files 652 passed, 2 skipped (the pending cassette).

---

## Review — one round

Panel on b0179c2, in parallel: reviewer, qa-reviewer, eval-engineer, security-reviewer (read-only; copied here by the orchestrator, condensed),
ux-reviewer (its own section below). Plus the orchestrator's whole run on Haiku (O1). "Fix" = in the one fix pass; "BP" = proposed for `BEFORE_PILOT`.

| # | From | Sev | What is wrong (where) | Decision |
|---|---|---|---|---|
| O1 | orchestrator | major | `--set all` on Haiku: every documents and conflicts call failed in 3 ms, `ProviderUnavailable`, $0; conflicts' no-model cases "the rules changed"; the summary still printed `marks pass` for a set with 1 run of 47 cases. Alone, `--set documents --case price-table` 3/3 and `--set conflicts --case three-sources-two-values` 1/1. Interview, websites, preferences, receptionist ran clean ($0.1174 total). `eval-results/documents-20261208T224358Z.json` | Fix; fixed in a3ad76a |
| R1 | reviewer, eval E2, E3 | major | `said.takes_the_none_back` and rule 6 drop every "no X, only/but Y" none: "אין לי עובדים, רק אני", "אין לנו מייל, רק טלפון", "We have no website just yet" lose a true none (asked again, T203); result depends on where the model clips the quote. Too narrow on the phone: "יש רק", "פרט ל", "למעט", contrast before the quote, "יש לנו נייד", spellings וואטסאף, ווצפ, וואצפ, "what's app" | Fix: phone only, an alternative number channel; keep-the-none cases; fixed in a3ad76a (phone only) |
| E1 | eval | major | Prompt rule 6's example is the case's exact sentence: 3/3 shows copying, not handling | Fix: other example; held-out phone variants; fixed in a3ad76a (v5, another example, held-out cases); the interview cassette is deleted and pending: re-record |
| R2 | reviewer | major | Runbook lines 199–200: the D8 rule reversed against Q4 and line 228 | Fix: fixed in 19ff872 |
| U1 | ux-reviewer | major | Setup: an empty red danger Alert above the message box (a fragment passed as `alert`; `said()` counts an element as said) | Fix: fixed in d08dd7f |
| Q1 | qa | major | One budget proven only with `play_set` stubbed; a plan budget apart from the port's, or no `exhausted` flag, stays green | Fix (test); fixed in a3ad76a |
| R3 | reviewer | minor | Receptionist: any lower number on a safety case is a SAFETY DROP (`held_back` 3→0), yet the run exits 0 | Fix: `passes` only, and fail; fixed in a3ad76a |
| R4, E6 | reviewer, eval | minor | `employee-with-what-she-does` passes with the name only | Fix: role, specialties or notes non-empty; fixed in a3ad76a |
| R5 | reviewer | minor | `demo-brain` refuses with a business but exits 0 | Fix: exit 1; fixed in a3ad76a |
| R6 | reviewer | minor | "small by construction" not in the D8 block nor the runbook | Fix; fixed in a3ad76a (the D8 block; the runbook line is fix pass B) |
| R7 | reviewer | minor | `CLAUDE.md` `--set all` line twice | Fix; fixed in a3ad76a |
| S1 | security | minor | `docker_refusal` ignores the context set by `docker context use` | Fix: inspect the current context, require `unix:`; fixed in a3ad76a |
| S2–S4 | security | note | `remove_accounts(where)` takes raw SQL (all callers constant); cascade; printed test password | S2 Fix if cheap; rest as is — S2 fixed in a3ad76a (an email or an id); S3, S4 as is |
| E4 | eval | medium | Summary's baseline column hides non-safety drops; missing or foreign baseline passes quietly | Fix; fixed in a3ad76a |
| E5 | eval | medium | 0.90 pooled lets a whole case go 3/3→0/3 | Owner approved 0.90: told, not changed |
| E7 | eval | medium | D8 counts a dropped-kind fact before its quote is checked; counts injection cases; no total | Fix; fixed in a3ad76a |
| E8–E10 | eval | minor | Clean phrasing only; `page_attribution` is code's page; `near_names` 1.00 flake, `None` never breaches | BP |
| Q2–Q6 | qa | minor | Untested: the two summary fallbacks; `has_marks` from a real run; marks just under (0.89); contrast words (every row has WhatsApp); Makefile `FRESH=1`, tables check before removal, "could not remove" | Fix (tests); fixed in a3ad76a (tests) |

Verdicts: reviewer changes needed; qa changes needed; eval "phone fix not proven yet"; security ready; ux changes needed (1 major).

### UI/UX — Phase 2 screens — ux-reviewer

Reviewed on the running app (main's web, no web changes on this branch), demo account `demo-brain@example.com`, real Haiku for 3 interview turns,
the preferences suggestion and 2 playground turns. Walked the whole demo path in he at 1280, then he and en at 390 for setup (step 1 and 5), "מוח עסקי"
(all four tabs, cards, bulk bar, facts table), "הגדרות מזכירה", the playground, the dashboard and the mobile menu; en at 1280 for "מוח עסקי".
Keyboard: tab order and focus ring on setup and the conflict radios. Screenshots: `tasks/evidence/T212/ux/` (T221's evidence reused for the
create page, sign-in, sources fold and sidebar, which are unchanged). Checked by script: no horizontal scroll at 390 on any page (he and en),
`he.json` and `en.json` have the same 1061 keys, headings run in order, rows' checkboxes sit in a 44x44 label.

| # | Severity | Screen | What is wrong | How to see it |
|---|---|---|---|---|
| 1 | major | Setup, every step that has the message box (היכרות; any step with a question) | An empty red danger Alert (error icon, no text) sits permanently above the message box. `setup-screen.tsx:702` passes a fragment (`<>{refusal && ...}{notice && ...}</>`) as `alert`; `said()` in `chat-parts.tsx:148` treats a React element as "something said", so `chat-parts.tsx:192` always draws the kit's `Alert tone="danger"`. It looks like a failed send on the demo's first screen, and on a phone it costs about 95 px of the sticky composer (a third of the viewport with the box). Not in the playground (it passes no `alert`). T221's screenshots all show steps without a composer, so it was missed. | `/businesses/<id>/setup`, "מתחילים", any width, he and en: `setup-chat-empty-red-alert-he-1280.jpg`, `setup-step1-empty-red-alert-he-390.jpg`, `-en-390.jpg`. `document.querySelectorAll('[role=alert]')` has one with an Alert and no text. |
| 2 | minor | "מוח עסקי", the near-name question inside a conflict card | The question "אולי זה אותו שירות?" is drawn under each value row of the card (twice, identical), with the other suggestion named only as "תספורת גבר, הצעה אחרת": no value, source or quote, so the owner cannot tell what she is merging (90 ₪). Only "זה אותו שירות" is offered; `docs/design/README.md` lists "שירות נפרד" too (not drawn; the text says that if she does nothing it goes in as a separate item). | Needs a pair code sees, e.g. a file with "תספורת גבר" beside the site's "תספורת גברים" (a second business was made for it); 390 and 1280: `brain-near-name-in-card-he-390.jpg`. |
| 3 | minor | "הגדרות מזכירה", after approving the agent's suggestion | Two things. (a) The blue banner "יש הצעה חדשה. היא מוצגת למטה, ושום דבר עוד לא השתנה." stays after approval, above "ההצעה אושרה. היא נמצאת עכשיו בהגדרות...": two banners that contradict each other. (b) One block with one set of buttons for four fields, and two of them (אורך תשובות "קצר", פתיח השיחה) carry neither "מה שאמרתם בראיון" nor "הצעה רגילה", though nothing was said about them, so she cannot tell where they come from (the model's guess). Only topics and handoff carry "הצעה רגילה". The suggestion has no tone. | Setup to the end of the interview above, then "הצעה מתוך הראיון", "אישור": `receptionist-suggestion-he-1280.jpg`, then the top of the page. |
| 4 | minor | "מוח עסקי", tab "מה המזכירה יודעת", and the facts table at 390 | `?view=facts` opens on the first section, "כתובת ופרטי קשר", which is empty ("לא מולא"), so the owner's first look at "what she knows" is nothing. At 390 the table's "מקור" column (the demo's proof of where a fact came from) is cut off at the first view with no cue that the table scrolls ("txt · קובץ" half visible). | `?view=facts` at 1280; `?view=facts&section=services` at 390: `brain-facts-services-he-390.jpg`. |
| 5 | minor | Sources list (setup מקורות step, and tab "מקורות"); publish | (a) On setup the list is folded (T221): while a reading runs the only sign is the count chip "1"; status ("בקריאה") is behind the fold. (b) After everything was approved the rows still say "17 הצעות חדשות" and "לבדיקת ההצעות", which opens an almost empty list. (c) After "לפרסם בכל זאת" the notice says version 1 is live but points nowhere; the dashboard card then says "ההקמה הושלמה" with a full bar while readiness is 52% and four critical items are missing. The demo's next step (the playground) is only in the side menu. | Setup מקורות, start a reading; `setup-sources-done-he-1280.jpg`; after publish: `dashboard-setup-card-in-progress-he-1280.jpg` shows the published pill (the "הושלמה" state was seen before going back a step). |

Notes, not findings: no skip link, so every page has 9 sidebar stops before the content (minor, not counted above; for `BEFORE_PILOT`).
Not exercised, so not proven: the error states of the chat and the playground (I may not stop the API), the loading state of the facts and
Brain pages, the viewer and operator roles, `ביטול` on an interview answer, reduced motion, the second playground question (`ובתספורת גברים?`).
Seen and fine: RTL and `lang`/`dir` flip in en with no layout break; conflict cards (radios, quote, date kinds, disabled confirm until a pick,
"ערך אחר" page, arrow keys in RTL); bulk bar and its result line ("אושרו 14 הצעות..."); the "חסר פרט" line explains itself; sources with "נערך על ידכם, במקור מהאתר";
the publish warning (focus moves to its heading, three choices); the playground's "לא ידעה לענות" pill with the two next steps; the stepper wraps at 390; focus ring on buttons.

For the owner (Hebrew, not to be rewritten here): the agent's text "מה המדיניות שלכם כשלקוחה מאחר לתור?" (masculine verb for a feminine noun; the model's own wording, so it may differ run to run);
"אי הגעה לתור" and "איחורים" are in the missing list and read as a title and a topic of different kinds; the near-name question's body text ("השם דומה, ואנחנו לא מניחים...").

**Runbook (`docs/runbooks/demo-phase-2.md`) against what I saw:**
1. Step 2 says the website reading "takes about a minute" and lists "ממתין לקריאה, בקריאה, נקרא". It took under 15 s (the file about the same), and on setup the list is folded: the runbook does not say to open "מסמכים ואתרים שנקראו" to see the row. The agent's bubble is far below the fold on this step.
2. Step 1 expects questions about opening hours and prices ("answer זה כתוב באתר"). In three turns the agent asked the city (never answered, so "עיר" is in the publish warning), then lateness. It never asked hours or prices; the "do not give prices" warning has no object.
3. Step 4: "the three numbers... the last should be 0" is right, but "suggestions waiting" is not 0 after the bulk: one line, "כתובת ופרטי קשר" (the interview's website, "חסר פרט"), stays because it cannot be bulk approved, and the sidebar badge stays at 1 (2 after step 5's suggestion is approved and a new one appears). Say so, or the owner looks for what she did wrong.
4. Step 5 says "approve each with אישור, עריכה ואישור or דחייה", "set at least tone and the greeting". It is one block for four fields with one set of buttons, tone is not among them (type it and press "שמירה" at the bottom), and length and greeting carry no marker (finding 3).
5. Step 3 "women's haircut and the blow-dry ... each is one line with נמצא גם ב־": seen, but only after opening the line; the closed line shows "האתר ... + קובץ ...".
6. Step 6 warning list: I saw עיר, טלפון, איחורים, אי הגעה לתור (the runbook's "policies you did not speak about" is only half). "אמרתם שאין" did not appear. "גרסה 1 פורסמה. מעכשיו המזכירה עונה לפיה.", "שיחה חדשה על גרסה 1", "פרטים שהמזכירה השתמשה בהם: 1" (collapsed) and the "לא ידעה לענות" pill are as written; ₪120 matched.
7. The near-name question appears nowhere in the runbook (AC 11 lists it); it only shows with a pair like "תספורת גבר", not with "צבע/צביעת שורשים" (as the runbook says).
8. State left behind: the demo account now holds two businesses ("מספרת דנה", "מספרת דנה 2", with uploaded files and a published version 1 on the first). `make demo-brain FRESH=1` before the verifier's rehearsal.

Verdict: changes needed (1 major).

---

## Verification — written by `verifier` (full track only)

Verifier, 2026-12-09, HEAD b4e3415, scope asked for: AC 8, 9, 10, 11 (U1 fix), 13; AC 12 is the orchestrator's. Not run: `make verify`
and any test stage (CI does). This branch's API (8110), web (3100) and worker ran beside the owner's `make start` (3000/8010), which was not touched;
sign-in worked on 3100 with no change. Which worker read what: the website job (`sources.read_website`, 23:33:17 to 23:33:31 UTC) was NOT taken by
my worker (its log has no such job), so the owner's main-code worker took it; the file job (`sources.extract` 2356, 5.7 s) was mine.
One slip: I navigated the browser pane's first tab ("seed", owner's `:3000` business page) away before opening my own tab; I put the URL back (it now answers 404).

**AC8: PASS.** Evidence `tasks/evidence/T212/demo-brain.txt`.
- Refuses with a business: `$ make demo-brain` (account held 2 businesses) -> "This account already has 2 business(es), so nothing was written. ... make demo-brain FRESH=1", `make: *** [demo-brain] Error 1`.
- Starts over: `$ make demo-brain FRESH=1` -> "Starting over: removing the demo-brain account and its salons ... There is no account yet: making it ... Done. The demo-brain account is made and has no business yet." exit 0.
- Reuses: `$ make demo-brain` -> "The demo-brain account is there and has no business. Nothing to do." exit 0.
- Non-local refused: `SUPABASE_URL=https://example.supabase.co make demo-brain FRESH=1` -> "Stopped: the demo only runs on your own computer's local stack. ... Nothing was done." exit 2 (make's code for the script's 1).
- Other accounts unchanged: per-account business counts before/after (diff in the file): only demo-brain 2 -> 0, plus `eval-2c31527a` (the orchestrator's live eval throwaway, changed by itself during my run). `demo-salon@example.com` (Phase 1) 2 -> 2, every other account the same. Accounts 10 -> 10 after the first FRESH=1; 9 after the second only because the orchestrator's throwaway was removed in between.
- Key never printed: `grep -c "ANTHROPIC_API_KEY=\|sk-ant" demo-brain.txt` -> 0; the output says only "ANTHROPIC_API_KEY is set".
- Limit: the account is left empty after my runs (a final `FRESH=1`), the rehearsal salons are gone; their evidence is in `rehearsal/`.

**AC9: PARTLY FAILED, then fixed in the runbook (my commit).** The seven steps, preferences before publishing, timing sheet, proves/does-not-prove, not built and cost are there. Lines that
were wrong against what I saw, now corrected in `docs/runbooks/demo-phase-2.md`: (1) conflict card heading ("סתירה" + "שני מקורות נותנים ערכים שונים", not "שתי הצעות שונות לאותו פרט");
(2) "ערך אחר" is a link to a form page, and the two approval messages differ; (3) "settle the other two cards" (one card is left after "ערך אחר" and one pick); (4) the facts tab is by topic, "הציטוט מהמקור" is there, not on the card; (5) the suggestion in step 5
had a tone (runbook said none) and approving fills the form, no "שמירה"; the blue banner did not stay beside the green one; (6) the playground panel shows the fact (service, name, price, minutes) and NO source; the "does not know" turn has no panel; the men's price was the typed 82;
(7) the סקירה step said "one suggestion waiting" while 18 were (a stale count, see Failed below); (8) cost: measured 0.56 US cents, not 5 to 15. The near-name question did not appear (as the runbook says it may not). Unconfirmed by me: the runbook's
"אמרתם שאין" list (did not appear, none said), "ביטול then write again" (done, worked), the unread parts of the Hebrew.

**AC10: PASS on the time, with two product gaps found.** `make demo-brain FRESH=1` then the runbook word for word, he, 1280, built-in browser, real Haiku. Screenshots in `tasks/evidence/T212/rehearsal/` (10 files; the brief asked for these, above the usual six). Clock from "create business" (01:32:04 IST):

| Step | Time | Waits inside |
|---|---|---|
| 1 Create business, interview (4 answers, one "ביטול" and rewrite, reload keeps the chat) | 1:13 | about 2 s per model answer |
| 2 Website | 0:29 | reading 14 s (owner's worker) |
| 3 Upload + cards (one picked, one "ערך אחר") | 1:01 | reading 6 s |
| 4 Third card, bulk approve 14, facts tab | 0:45 | none |
| 5 How she speaks | 0:35 | suggestion 4 s |
| 6 Publish, warning, 3 questions | 1:28 (first answer at 0:45) | about 2 s per answer |
| **Total, to first answer** | **4:48** (5:31 to the last question) | about 40 s |

Under 30 minutes by a wide margin, but an agent does not read or think: the figure is a floor. Cost from `llm_calls` (`rehearsal/llm_calls.txt`): 14 calls, 0.00557 USD. The upload used a script-set file input (the pane has no file dialog) with the sample's exact text.
Every step looked as written after the fixes above. Two things a real user would do that the brief did not list: reloading the setup mid-interview (the chat and the Brain meter came back as left, pass); asking in a new playground chat after the first (I first clicked the "new chat" button while scrolled down and typed into nothing; no message was sent, not a product fault, but the runbook now says where the button is).

**AC11 (U1 only): PASS.** No empty red alert above the setup message box. Checked in a business at the interview step, composer visible: he 1280 (`rehearsal/01-setup-start-he-1280.jpg`, and again at step 4 of the interview), en 1280 (`10-u1-...en-1280.jpg`), he 390 (`11-u1-...he-390.jpg`), en 390 (checked with the DOM: `[role=alert]` count 2, text length 0, height 0 at both, no horizontal overflow, `dir=rtl lang=he` for he). The rest of AC 11 (every screen, keyboard) is the ux-reviewer's and was not redone here.

**AC13: NOT VERIFIED here, as instructed.** `gh pr checks 116` once: `gate (checks) pass`, `GitGuardian pass`, `gate (integration-rest) fail 1m27s`, `gate (integration-timeouts) fail 1m34s`, `gate (integration-worker) fail 1m33s`, `gate (isolation-e2e) pending`. The three integration legs failed in under two minutes; their logs were not yet readable (run 48187242995 still in progress). Not yet green, so AC 13 is not met.

**AC12:** left to the orchestrator (no `eval-report.txt` in `tasks/evidence/T212/` when I looked).

**Failed or found, for the builder:**
1. Facts that the owner said in the interview (cancelling, deposit, payment methods) show an EMPTY "מקור" cell on "מה המזכירה יודעת" (`rehearsal/05b-policies-blank-source-he-1280.jpg`); the runbook and phase exit criterion 4 ("every approved fact shows its source") say "אתם" or "שיחת ההקמה".
2. The setup step סקירה counted "one suggestion waiting" while the Brain held 18 (right again later); the playground's fact panel shows no source.
3. The agent asked the same lateness question twice when an answer in between was about cancelling (the runbook now says so).
4. CI: three integration legs red (above).

**Definition of done** (applicable lines): evidence per criterion, runbook corrected: met for AC 8, 10, 11 (U1). Not met: AC 13 and AC 12 (pending); the source gap (1) against exit criterion 4; docs now match what I saw except where (1) and (2) are product gaps.

---

## Outcome — written by the orchestrator

- Pull request: #116. `make eval EVAL_ARGS="--set all"` runs the six sets under one cap; on Haiku every set passed, every safety case every run,
  $0.2007 (`tasks/evidence/T212/eval-report.txt`, unedited; AC 12 met). AC 13: CI green on 3509f0f after the integration tests' mypy fix.
- D8 for Q4: 7 distinct facts in documents (1 "policy without a topic", 6 other FAQs), 2 in websites, 0 dropped by kind; invented data.
- Phone: "no landline, only WhatsApp" was a none on Haiku 3/3 (v3); `interview-extract-v5` plus a phone-only code check; 4 phone safety cases 3/3,
  "no employees, just me" and "no website, only Instagram" stay nones. Interview baseline 34 cases clean, cassette re-recorded.
- Demo: `make demo-brain`, `docs/runbooks/demo-phase-2.md`; the verifier's rehearsal 4:48 to the first playground answer (a floor: an agent).
- Paid, all Haiku: about $0.40 of the $1.00 cap (two whole runs $0.32, interview cases, baselines and recordings $0.07, rehearsal $0.006,
  the screen review's few calls through the running app not counted here).
- Added to `BEFORE_PILOT.md`: messier eval phrasings and gate edges (E5, E8–E10), the screen review's minors 2–5 and the skip link;
  T209's name-matching model re-triggered on the first real salon (owner Q3). Taken out: page attribution (now gated, owner Q2).
- Docs, rules or skills changed: gotchas gain two lines (mypy on `tests/integration` only in `make integration`; a port shared across
  `asyncio.run` calls); the runbook corrected by the rehearsal. For the owner: the facts tab shows no source for the owner's own words (T213's choice) — exit criterion 4.

## Phase 2 retro — written by the orchestrator (2026-12-10)

**The owner's verdict (2026-12-10):** "demo went well, i have some stuff to fix but not for now." Phase 2 is closed.
Q4 / D8: the recommendation, so `knowledge_facts` (BB-3) stays in Later. The owner's fixes are not listed yet; they become
board rows when the owner names them, not before.

**The phase-wide security pass** (`security-reviewer`, 2026-12-10, over 0007116f..main): no blocker, no major; ready for Phase 3.
One minor (a re-upload of a failed document starts a new paid reading past the daily cap) and two notes went to `BEFORE_PILOT.md`,
"Phase 2 security pass". The screens were reviewed in T212 (`ux-reviewer`) and T221. Held and probed: the crawler's address
guard (22 addresses), upload caps and DOCX parsing, RLS on the six new tables, verbatim-quote checks on model output, sign-in redirects.

**What the owner sent back during the phase** (all built): a calmer "מוח עסקי" (T213), sign-in by code and Google (T214, T215),
the redesign (T216–T221), "אתם" as the source of the owner's words (T222), the receptionist settings screen (T226, T227) and the
setup UX series (T223–T225). Lesson: the setup screen was rebuilt in three tasks *after* the phase's tasks were judged, once the
owner used it. Rule for Phase 3: every owner-facing screen gets the owner's look (a canvas sketch or the first build behind
`make start`) before its deeper tasks build on it — written into `docs/process/workflow.md`, "Sizing and slicing".

**How fast it went** (measured from `gh`: first commit on the branch to merge, wall clock, not agent time):

| | Phase 0 | Phase 2 |
|---|---|---|
| Median task | 84 min (first agent to merge) | 124 min over 22 tasks; the seven planned rows 245 min, the 15 owner additions 75 min |
| Planned rows' share | 17 h of 59 h (29%) | about 39 h of 65 h (60%); no hardening or follow-up rows |
| Review findings | about 90 blockers and majors | about 2 blockers and 67 majors in 22 task files, one review round each |
| CI run (pull request, green) | 3.6 min after T096 | median 14.4 min: `isolation-e2e` 13.2, `integration-rest` 11.1, the other legs under 5 |

**What slowed agents down or caused rework**
- CI is four times slower than after T096: the two long legs carry the Phase 2 integration and e2e tests. Proposed to the owner as
  an Upgrades row (split the two legs again, as T096 did); not started without the owner's word.
- Infra reruns: a Docker Hub rate limit and the flaky `test_a_rolled_back_attempt_keeps_the_cost_of_the_calls_it_made` (HANDOFF,
  known issues). The flaky test stays listed until a task touches extraction.
- The large tasks (T201, T203, T206: 17,000–21,000 lines added each, mostly tests and cassettes) took 7 to 12 hours; the review
  majors cluster there (T206 16, T203 8, T207 9). Phase 3's booking and WhatsApp rows are of that kind: `plan-phase` keeps each to
  one thing the owner can try, and the brief names its tests before building.

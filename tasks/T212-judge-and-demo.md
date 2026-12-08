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

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier` (full track only)

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:

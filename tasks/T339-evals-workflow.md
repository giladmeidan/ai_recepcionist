---
id: T339
title: The real-model evals run on GitHub, started by hand, with a hard budget
group: process
track: full
tags: security
depends: T338
touches: .github/workflows/evals.yml, scripts/evals_guard.py, apps/api/tests/test_ci_workflow.py, apps/api/tests/test_evals_guard.py, docs/runbooks, docs/references/github-actions.md, docs/process/testing.md, .claude/skills/run-evals, CLAUDE.md
status: done
lane: coordinator
branch: task/T339-evals-workflow
pr: 191
done: 2026-12-28
waits:
spend: 2026-12-30 0.0018
---
# T339: The real-model evals on GitHub

## Brief (written by `planner`)

### Goal
Row B3 of `docs/plan/dev-process-v3-plan.md`: the owner or a session starts `make eval` on GitHub by hand and reads verdict and cost there, with no laptop. The
Anthropic key it needs lives in GitHub, and only code that is on `main` can get it.

### In scope
1. **`.github/workflows/evals.yml`**, only trigger `workflow_dispatch`. Inputs: `set` (the names of `--set`), `agent` (v1, v2), `case` (optional text), `budget` (quoted choices "0.25", "0.50",
   "1.00"). No input or text for another model, a baseline, `--runs` or `--owner-approved-run`: Haiku only. `run-name` holds set, agent and budget, **not** the case (free text).
   One constant concurrency group, `cancel-in-progress: false`. Top: `contents: read`, `cache-mode: read`; the two jobs each have `contents: read` and `actions: read` (the run list), nothing else.
2. **Job `guard`** (no secret, no environment, 5 minutes): the checks of item 4. It gives the clear message; it is not the lock, because a branch can edit it away.
3. **Job `evals`** (`needs: guard`, `environment: evals`, 120 minutes: the longest saved run of one set had 22 minutes of model time): the steps of a stack leg in `ci.yml` (reserved ports,
   pinned tools, `make setup`, images read only, `make up`, Diagnostics), then **the seven-day check again**, then the one paid step, then the report. Its checkout names no `ref` and no `repository`.
4. **`scripts/evals_guard.py`** (standard library, `gh api`). `check` refuses: a ref other than `refs/heads/main`; a case that is not wholly `[a-z0-9][a-z0-9-]{0,79}`; a case with set `all`;
   agent v2 with a set other than `interview` or `conversation`; a run that would pass 5.00 USD in seven days. It never prints the refused text. `report` writes the notice of item 6.
5. **The seven-day count.** The budget of every attempt whose paid step started in the last seven days, plus this run's, may be 5.00 at most. How to read it right:
   - "Re-run failed jobs" runs `evals` without `guard`, so the check in `guard` alone would be skipped. That is why it runs twice.
   - A run can be re-run for 30 days and keeps its `created_at`: list the runs of the last 38 days, all pages, and take each attempt (`jobs?filter=all`) by the start time of its own paid step.
   - A **skipped** step also has a `started_at` (seen in run 52355755247): decide by `status` and `conclusion`. Queued, pending or skipped counts nothing; anything else counts.
   - An `evals` job that ended on a runner and lists no paid step counts. A name with no readable budget counts 1.00. A failed or incomplete answer from GitHub refuses the run.
6. **The public log.** The paid step prints `::stop-commands::<random>` first and the end token last, also when `make eval` fails, and keeps its exit code. The case reaches `make` through `env`.
   Then one notice, made only from checked inputs, the commit and numbers: passed or failed, and the cost summed from `eval-results/*.json` (`real_usd` + `assumed_usd`, or `cost_usd`).
   Cancelled, or no result file: it says the cost is unknown and to book the whole budget.
7. **Tests** (below) and **docs**: a runbook `docs/runbooks/evals-on-github.md` with its line in the README there; the "no secrets" statements of `docs/references/github-actions.md` and the facts above;
   `docs/process/testing.md` ("Never in CI by default"); the `run-evals` skill; one line in `CLAUDE.md`; the plan's status.
8. **The runbook and the skill say plainly: this tests what is on `main`.** A branch's prompt change still needs `make eval` where a key is, before its merge. The runbook also says: how to start one
   (site, `gh api`), read it (the job's annotations) and book it in `spend`; check the lock (AC 9); cancel or replace the key; that the count sees GitHub runs only, so read `make flow` first.

### Out of scope
- Running a branch's code with the key: it would give the key to code nobody merged. Schedules, pull request comments, baselines written on GitHub, other models, recording cassettes.
- Uploading transcripts. The log shows findings, not whole conversations (to the owner or coordinator as a later wish, not built here). An ADR: deleting the key undoes this.

### Steps
1. Script and its tests. 2. Workflow and its tests. 3. Docs. Each ends green.
4. The coordinator, before any probe: creates environment `evals` by API with custom branch policies, **one** policy `{"name":"main","type":"branch"}`, and `can_admins_bypass: false`; reads both back.
   (`can_admins_bypass` is not in the REST page; the Terraform provider and go-github send it. If the read-back still says true, the owner unticks the box on the site.)
   First, because a job that names a missing environment makes one with no rules.
5. The coordinator runs the probes of AC 7, 8 and 10 **while no key exists anywhere on GitHub**. 6. Review, verify, merge. 7. "After the merge", in that order.

### Acceptance criteria
All of 1 to 11 are proven before the merge and need **no key**.

1. `test_ci_workflow.py` passes and holds for `evals.yml`: actions pinned by SHA, `ubuntu-24.04`, `persist-credentials: false`, no `continue-on-error`, no `${{` inside a `run:`, ports reserved before the tools,
   cache only restored, the permissions of item 1 and no other, and a checkout with no `ref` or `repository`.
2. The same file holds, over **every** file in `.github/workflows` (a new file with no entry fails): the exact triggers of each; `evals.yml` alone names an environment or uses the `secrets` context (in
   any form, `inherit` included), once, in the `env` of the paid step. Shown to fail on a copy with the secret at job level, and on a copy of `ci.yml` that uses it.
3. The `set` choices equal the script's `--set` choices, the budgets are at most 1.00, and the workflow holds no `--model`, `--write-baseline`, `--owner-approved-run`, `--runs` or `--export`.
4. `check` refuses, exit code not 0 and a plain reason: `refs/heads/x`, `refs/tags/main`, `refs/pull/1/merge`, an empty ref; the cases `a b`, `x;id`, `$(id)`, `-x`, `a` + newline + `::error::x`; `all` with a
   case; v2 with `whatsapp`. An empty case and every case id in `packages/eval-datasets` pass.
5. The count, on recorded answers with a fixed clock: 4.75 + 0.25 passes, 4.75 + 0.50 does not; a skipped paid step counts 0, a cancelled or failed one its budget; a re-run counts again, also when the
   run is 20 days old; 8 days ago counts 0; an unreadable name counts 1.00; a second page is read; a `gh` error, bad JSON or a missing page refuses.
6. The paid step's script, taken from the workflow and run with a fake `make` that prints `::error::x` and fails: that line is between the stop and the end token, and the exit code is the failure's. The report,
   on one file of each shape, on none and on a broken one: one notice, the right sum or "unknown", and no text from the file.
7. **The environment alone refuses a branch.** A throwaway branch whose `evals.yml` has a `push` trigger and no `guard`: the `evals` job ends with GitHub's own refusal naming the branch, no runner and no step.
8. **The guard refuses a branch.** After that push GitHub knows the workflow (as T005 saw with `ci.yml`), so a dispatch with `ref=task/T339-evals-workflow` is accepted; `guard` fails and says why; `evals` is skipped.
   If GitHub answers 404 instead, a throwaway branch with a `push` trigger that keeps `guard` shows the same.
9. Read back by API: one policy, `main`, type `branch`; `can_admins_bypass` false; no secret in the environment, none at repository level, and `main` still protected with `enforce_admins`.
10. **The steps work on a runner.** A second throwaway branch, with neither `guard` nor `environment`, budget "0.25" in its run name, plays `--set whatsapp --case wa-voice-note-no-model-call` (no model call):
    green, one notice with cost 0. The count on a laptop (`gh` login) then includes this run and not those of 7 and 8. Both branches are deleted after.
11. The docs of items 7 and 8 are there, `python3 scripts/flow.py check` and CI are green.

### After the merge (not criteria: they cannot exist before it; the coordinator writes the results in Outcome)
- **No key yet:** the free case of AC 10 from `main` is green. A paid case (`known-fixed-price`, 0.25) stops with "ANTHROPIC_API_KEY is not set" and no call. "Re-run failed jobs" on it runs the second check.
- **The owner pastes the key** in Settings, Environments, `evals`, "Environment secrets". Then by API: the environment lists `ANTHROPIC_API_KEY` and the **repository level still lists none**. A key pasted
  there works just as well and any branch could read it: delete it, and replace it in the Anthropic Console.
- **Needs the key:** `known-fixed-price` at 0.25 passes, its notice has a cost above 0, the log holds no `sk-ant`. Booked in `spend`. Until this line is written, the task's report says "not proven yet".

### Files likely touched
The `touches` line above, and `docs/plan/dev-process-v3-plan.md`. Not `ci.yml`, `ci-images.yml`, `run_evals.py` or the `Makefile`.

### Tests
Unit only: `test_ci_workflow.py` extended and `test_evals_guard.py` new (AC 1 to 6; a fake `gh`, no network). The probes are the integration test. No paid call before the last line of "After the merge".

### Review panel
- `reviewer`: always; the coordinator's own Guarded work is read by a fresh one. `security-reviewer`: a real secret, tag `security`. `qa-reviewer`: tag `security`; tests that guard CI. Then `verifier`.

### Risks, invariants and what to read first
- **Ways to the key, and what holds.** Edited workflow on a branch, `push`, `pull_request`, `deployment`, `release`: the ref is not `main`, the environment refuses. A tag `main`: the policy is for branches. `pull_request_target`,
  `workflow_run`, `schedule`: the ref **is** `main` but the file is `main`'s, so the exact trigger list (AC 2) holds. A re-run keeps its old commit and ref. Do not push a tag named `main` to try it: git prefers it over the branch.
- **What does not hold.** Whoever has the owner's GitHub login can change the environment or delete runs (and with them the count); agents use that login. Merged code and its locked dependencies run on the
  machine that has the key; keeping it out of the install step's `env` lowers that risk, it does not end it. The last limit on money is the one in the Anthropic Console.
- A third start while one waits cancels the waiting one (GitHub's default); a run the harness itself refuses counts its budget, because the step had started. Both are safe; the runbook says so.
- Invariants: model output is data (item 6); no real secrets without the owner's yes; evidence, not claims.
- Read: `ci.yml`, `ci-images.yml`, `scripts/run_evals.py` (docstring, `refusal`, `main`), `docs/references/github-actions.md`, `docs/process/standing-answers.md`, `docs/runbooks/cloud-sessions.md`; GitHub docs: [environments](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments), [re-runs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs), [workflow commands](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands).

### Questions for the owner
None that stops the build. When making the key: put it in a workspace of its own in the Anthropic Console with a small monthly limit? Recommended; the owner's choice, asked with "where to paste it".

### Owner approval
Needed (`security`, a real secret). Given on 2026-12-28 for the key: "Approve the key / I build the workflow, then tell you where to paste the key", shown with: hand-started from `main` only, no pull
request, at most 1.00 a run inside 5 a week and 10 a month. So the goal, the scope and the limits were shown before the build; the protections were told to the owner in chat when the
build started, not criterion by criterion. Not covered: any wider use of the key.

---

## Build log — written by `builder`

Steps 1 to 3: `scripts/evals_guard.py` (`check`, `count`, `report`), `.github/workflows/evals.yml`, their tests, the runbook and docs.
I started no run, changed nothing on GitHub and made no paid call; the coordinator ran the probes (AC 7, 8, 10) after the build.

**Seen failing first.** Guard tests against a do-nothing script: `59 failed, 11 passed`. Workflow tests with no `evals.yml`: `17 failed, 49 passed`.
On a naive draft (key on the whole job, no `stop-commands`, case in the run name), the key, run-name and log tests failed for those reasons (`5 failed`).

**Decisions and deviations.**
- Added `count` (reads only, no ref check): AC 10's "count on a laptop" needs a way; `gh` fills `{owner}/{repo}` there.
- `check` and `report` also refuse an unknown set, agent or budget: the notice is made only from checked inputs.
- A list holding more than it counts is accepted (over-counts), one holding less refuses. A job's `steps` may be absent; `runner_id` may not.
- The paid step joins stderr to stdout (`2>&1`): read as two streams, a line could fall outside `stop-commands`.
- Limits are constants in the script, not settings: a setting could change with no pull request. The runbook uses `{owner}/{repo}`: no account name.

**Review fixes (8b6462ce), seen failing first:** S1, S2 and C2 tests on the old code (`8 failed, 134 passed`); Q1 to Q4 and S1's exact keys by breaking the thing each guards.
Matcher names read at the pinned commits. S3: "replace the key" left out, environment secrets are read when the job starts.
To see in the first real run: the second check does not count its own run.

**Commands.** `pytest test_evals_guard.py test_ci_workflow.py test_docs_only.py`: `158 passed`. With `test_flow.py`, `test_import_boundaries.py`: green.
`ruff check .`: `All checks passed!`; `ruff format --check .`: `562 files already formatted`; `mypy` on the 3 files: `Success`; `prettier --check` on the yml and docs: pass;
`flow.py check`: exit 0. Read only on GitHub: environment `evals` reads `can_admins_bypass` false, one policy `main` (branch), no secret; repository secrets 0.
Not run: `make verify`, `make lint` and `make typecheck` whole, `actionlint` (not installed).

**Limits to know.** A failed `--set all` or a set that broke off can report less than it spent (the runbook says book the budget); the count books the budget anyway.
Not seen: the notice after a cancel (if `stop-commands` were still open it would be a log line, not an annotation).

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `evals_guard.py`, count | A paid job not named `evals` (a matrix) books 0 | A job `evals (x)` with the paid step | fixed in 8b6462ce |
| S2 | minor | `evals.yml`, paid step | Problem matchers still read model text under `stop-commands` | A line shaped like a compiler error | fixed in 8b6462ce |
| S3 | nit | runbook, money rule | A re-run uses the old guard for 30 days. Not written: "replace the key", a re-run reads today's key | Re-run a run from before a guard fix | fixed in 8b6462ce |
| S4 | nit | runbook, money rule | A stranger's pull request can add runs that look booked | Blocks evals for a week; never spends | fixed in 8b6462ce |

Verdict: ready

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | minor | runbook, lock check | Trailing comments are refused by interactive zsh | Paste a command | fixed in 8b6462ce |
| C2 | minor | `evals.yml`, checkout | No 5-minute limit on the checkout of `evals` | A hung checkout takes up to 120 minutes | fixed in 8b6462ce |
| C3 | minor | runbook, read and book | "a set that broke off leaves no file" is not true: it may count too little | Read the result writers | fixed in 8b6462ce |
| C4 | nit | `github-actions.md` | "below" for "above" | Read it | fixed in 8b6462ce |

Verdict: ready

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | minor | `test_ci_workflow.py`, log test | A paid step that raises the budget passed | `export EVAL_BUDGET_USD=1.00` in the script | fixed in 8b6462ce |
| Q2 | minor | `test_ci_workflow.py`, copies | A lost anchor passed the test | Change one anchor | fixed in 8b6462ce |
| Q3 | minor | `test_evals_guard.py`, window | The seven-day edge was not pinned | `>` for `>=` | fixed in 8b6462ce |
| Q4 | minor | `test_evals_guard.py`, report | Nothing tied the report to what writes the results | Another results folder in the guard | fixed in 8b6462ce |
| Q5 | nit | `test_ci_workflow.py`, file list | A new file could be in the trigger list and miss the other checks | Add a workflow | fixed in 8b6462ce |

Verdict: ready

---

## Verification — written by `verifier` (full track only)

Verifier, 2026-12-28, commit 21f827ae. No paid call, no `make eval`. No local stack: no criterion touches it.

AC 1: `uv run pytest apps/api/tests/test_ci_workflow.py apps/api/tests/test_evals_guard.py -q` -> `142 passed in 58.43s`. Copies of the repo broken one way each (action unpinned, `ubuntu-latest`, `persist-credentials: true`, `continue-on-error`, `${{` in `run:`, a step before the port reservation, cache not restore-only, `contents: write`, a `ref:`): each `exit 1`; unchanged copy `34 passed`.

AC 2: same copies: key at job level of `evals.yml` -> `test_only_the_paid_step_of_evals_names_the_key_or_an_environment` fails; key in `ci.yml` -> the same test fails; new file `x.yml` or a `push` trigger -> `test_every_workflow_has_exactly_its_triggers` fails.

AC 3: copies with `--model x` in the paid step, a budget `2.00`, or the `conversation` choice removed -> each fails `test_the_inputs_offer_the_known_sets_haiku_only_and_1_00_at_most`; the unchanged file passes it.

AC 4: `evals_guard.py check` by hand, fake `gh` on PATH: the 4 refs -> `1 ::error::This runs only from main.`; the 5 cases -> `1 ::error::The case must be a case id: ...`; all+case -> `A case cannot be named with the set all.`; v2 whatsapp -> `Agent v2 works only with the sets interview and conversation.` Empty case -> `it may start`; `distinct ids: 299 refused: []` (ids of `packages/eval-datasets`).

AC 5: same CLI on made-up GitHub answers, dates relative to the real clock (fixed clock: the unit tests): `4.75 ... it may start`; `+0.50 would pass 5.00`; booked: skipped 0.00, cancelled 0.50, failed 0.50, both attempts 2.00, 20-day-old run re-run 1.00, 8 days ago 0.00, unreadable name 1.00, two pages 0.75 (pages asked 1, 2); `gh` error, bad JSON and missing page each exit 1.

AC 6: the paid step's script from `evals.yml`, fake `make` exiting 7: `exit 7`, `::stop-commands::387b...`, `::error::x`, `::warning::err`, `::387b...::`. `report`: `cost 0.0133 USD` (real+assumed), `cost 0.0200 USD` (cost_usd), both `0.0333`; none, broken, text amount, cancelled -> `cost unknown: book the whole budget, 0.25 USD`; no text of a file in any notice. Two real past result files of this laptop sum to their own figures.

AC 7: `gh api` on run 52362616346 (`push`, probe/T339-lock, only change `evals.yml`: push trigger, no `guard`): `job evals completed/failure runner=0 steps=0`, annotation `Branch "probe/T339-lock" is not allowed to deploy to evals due to environment protection rules.`

AC 8: run 52362700841 (9802ab6f) and 52364686417 (21f827ae), `workflow_dispatch` on the task branch: `guard completed/failure` at `May this run start?`, annotation `This runs only from main.`; `evals completed/skipped`, no runner, 0 steps.

AC 9: `gh api .../environments/evals` -> `can_admins_bypass:false`; policies `total_count 1`, `main`, `branch`; environment secrets `total_count 0`; repository secrets `total_count 0`; `main` protection `enforce_admins:true`, check `verify`. The runbook's "Check the lock" commands pasted in zsh give the same.

AC 10: run 52364688598 (bc6971fe, parent 21f827ae; only `evals.yml`: push trigger, no `guard`, second check or environment, fixed inputs): `success`, one notice `... case wa-voice-note-no-model-call, budget 0.25 USD, commit bc6971fe..., cost 0.0000 USD`; log `whatsapp: 3 of 3 runs passed`, `sk-ant` 0 matches. (52362702721, first version: the same.) `python3 scripts/evals_guard.py count` -> runs 52364688598 and 52362702721, `booked ... 0.50 USD of 5.00`; no run of AC 7 or 8. Deleting the probe branches is left to the coordinator.

AC 11: diff read: runbook `evals-on-github.md` (says it tests what is on `main`; start, read, book, lock check, cancel or replace, `make flow` first) and its README line, `github-actions.md`, `testing.md`, `run-evals`, `CLAUDE.md`, plan status. `python3 scripts/flow.py check` -> exit 0. CI run 52364677973 on pull request 191 at 21f827ae: `completed success`, the ten `gate` legs and `verify` SUCCESS.

---

## Outcome — written by the orchestrator

- `make eval` can be started by hand on GitHub from `main`, at most 1.00 USD a run and 5.00 in seven days. The environment refused a branch by itself, and the free case is green on a runner.
- **After the merge, no key yet (2026-12-28, abdc822d):** the free case from `main` is green, cost 0.0000 (run 52369157078). `known-fixed-price` stopped with "ANTHROPIC_API_KEY is not set" and no call (run 52369185079);
  "Re-run failed jobs" on it skipped `guard`, ran the second check, and that check counted the first attempt and not its own: 0.75 booked before the first, 1.00 before the second.
- **With the owner's key (2026-12-30, ef6fb464):** by API, `evals` lists `ANTHROPIC_API_KEY`, the repository level lists none, the lock is as in AC 9. `known-fixed-price` at 0.25 passed 3 of 3 on Haiku,
  cost 0.0018 USD (run 52766733274). Its two logs hold no `sk-ant`; the key shows once, as `***`; no artifact. Proven.
- The limits (5.00, 1.00, 38 days) are constants in `scripts/evals_guard.py`, against the owner's rule that limits are settings: a setting on GitHub could be raised with no pull
  request. The owner is told.
- A well-formed case name that does not exist passes the guard, stops before any call, and still books its budget. Left so: the runbook says it.
- Commits of the builder carry its own model's name. The probe branches are deleted; their runs stay as evidence. `BEFORE_PILOT.md`: nothing added.

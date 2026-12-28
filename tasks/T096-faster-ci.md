---
id: T096
title: Faster CI: the gate in five parallel legs, 9 min 25 s down to 3 min 36 s
group: phase-0
track: fast
tags:
depends:
touches:
status: done
lane:
branch: task/T096-faster-ci
pr: 86, 87
done: 2026-12-02
waits:
spend:
---
# T096 — Faster CI

| | |
|---|---|
| Phase | 0 |
| Track | `fast` |
| Tags | — |
| Depends on | — |
| Branch | `task/T096-faster-ci` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
A pull request's CI run takes about 5 minutes or less instead of 9 to 10, with every check it has today.

### Measured first (green runs 46906814127, 9 min 25 s, and 46882849622, 9 min 16 s; seconds)
Integration 239-250 · `test` 97 · tenant-isolation 53-57 · typecheck 15 · `build` 9 · lint 5 · the other stages 5
together · `make setup` 11-24 · Playwright's Linux libraries 11-38 (189 once, in 46768221928) · `make up` 30-64 · e2e 13-22.
Integration files: `test_worker_process` 56, `test_user_transaction_deadline` 34, `test_user_server_bounds` 22,
`test_audit_events` 19, `test_job_role` 16, `test_job_queue` 15, the other 15 files 84 together. Integration
alone plus its setup is over 5 minutes, so it must be split too.

### In scope
- `ci.yml`: today's one job becomes a matrix job `gate` with `fail-fast: false`. Its steps stay as they are (one copy of each
  pin, the docs-only decision in each leg), except that a leg runs `make $TARGETS` from the matrix, and only legs that need
  them run `make up` and the Playwright libraries. Five legs:

  | Leg | Stack | Targets |
  |---|---|---|
  | checks | no | doctor lint typecheck imports test secrets-guard secrets contract-check llm-replay build |
  | integration-worker | yes | integration, group `worker`: `test_worker_process`, `test_job_queue`, `test_job_role` |
  | integration-timeouts | yes | integration, group `timeouts`: `test_user_transaction_deadline`, `test_user_server_bounds`, `test_audit_events` |
  | integration-rest | yes | integration, group `rest`: everything else in `tests/integration` |
  | isolation-e2e | yes | tenant-isolation e2e |
- A job `verify` (exactly that name): `needs: gate`, `if: always()`, passes only when `needs.gate.result` is `success`.
  `always()` matters: GitHub counts a skipped required check as passed.
- `Makefile`: `make integration INTEGRATION_GROUP=<worker|timeouts|rest>`. `rest` is the whole directory minus the named
  files (`--ignore`), so a new test file always runs. No group means all of it, as today. An unknown group fails. The
  variable counts only on the command line of `make integration`, so neither the environment nor
  `make verify INTEGRATION_GROUP=...` can shorten the gate.

### Out of scope
Faster tests, pytest-xdist, caches, larger runners, the branch-protection rule, the order of `scripts/verify.sh`.

### Acceptance criteria
1. A green `pull_request` run takes 5 minutes or less from creation to the end of `verify`; its time is written beside the old one.
2. A run with one deliberately failing stage has a red `verify` check; the failure is then reverted.
3. The targets of all legs are exactly the stages of `scripts/verify.sh` plus `e2e`, and the integration legs are exactly
   the groups of the Makefile. A test fails when a stage is missing from CI, or `verify` would accept a failed, cancelled or skipped `gate`.
4. The three groups together collect exactly the tests `make integration` collects, none twice.
5. `make verify` runs every stage in order, in full, also with `INTEGRATION_GROUP` set.
6. A docs-only run starts no stack, still runs `make secrets`, and takes about a minute.
7. Still true: full history for gitleaks, actions pinned by SHA, `contents: read`, no secrets, `ubuntu-24.04` runners.

### Files likely touched
`.github/workflows/ci.yml`, `Makefile`, `apps/api/tests/test_ci_workflow.py` (new), `docs/process/testing.md`,
`docs/references/github-actions.md`, and the sentences on what CI runs in `CLAUDE.md`, `README.md`, `docs/references/playwright.md`.

### Tests
Unit, `test_ci_workflow.py`: criteria 3, 5 and 7 from the parsed files; run the `verify` step's own script with
each result (`success`, `failure`, `cancelled`, `skipped`, empty). Use `make -n` for the groups. Criteria 1, 2 and 6 on real runs.

### Risks, invariants and what to read first
- `testpaths` is the unit tests: a pytest call with an empty path list would run those and pass.
- `test_import_boundaries.py` and `test_llm_replay.py` read recipe lines of the Makefile. `docs/references/github-actions.md` first.

### Questions for the owner
None. Nothing paid: standard runners are free on this public repository.

## Build log — written by the builder

**Built.** `.github/workflows/ci.yml`: job `gate` is a matrix (`fail-fast: false`, five `include` legs with
`leg`, `stack`, `browser`, `targets`); each leg keeps the old steps and runs `make $TARGETS` (value through
`env`). `make up` runs only where `matrix.stack`, Playwright's libraries only where `matrix.browser`
(`isolation-e2e`). Job `verify`: `needs: gate`, `if: always()`, one step that fails unless
`GATE_RESULT` (from `needs.gate.result`, through `env`) is `success`. `Makefile`: `INTEGRATION_GROUPS`,
`INTEGRATION_GROUP=worker|timeouts|rest`; `rest` is `tests/integration` plus six `--ignore=`. New
`apps/api/tests/test_ci_workflow.py` (20 tests). Docs: `testing.md` (leg table), `github-actions.md`
(recommended approach, history kept short), `playwright.md`, `CLAUDE.md`, `README.md`.

**Decisions.**
- The variable counts only when `$(origin INTEGRATION_GROUP)` is `command line`. `make verify INTEGRATION_GROUP=x`
  reaches the stage as an environment variable (command-line variables are exported; `verify.sh` clears
  `MAKEFLAGS`), so it is ignored. The unknown-group check is the first recipe line, before mypy and pytest,
  and a value like `worker rest` is unknown too.
- Docs-only run: every leg checks out and decides; only `checks` runs `make secrets`. The gitleaks install stays
  unconditional in all legs, as the brief says the steps stay.
- Criterion 5 is tested by running the real `make verify MAKE=<stub>` (the stub records each stage and prints
  `make -n integration` for the integration one); `make -n verify` would re-run `verify.sh` for real.
- PyYAML is loaded with `importlib.import_module` typed `Any`: mypy strict has no stubs for `yaml`
  (`import-untyped`) and no dependency may be added. No `type: ignore`.
- The test collects with real `pytest --collect-only` (4 calls, about 6 s added to `make test`, which now
  ends `1052 passed, 1 skipped in 94.20s`).

**Evidence.**
- `make doctor lint typecheck imports test secrets-guard secrets contract-check llm-replay build`: exit 0
  (`All checks passed!`, `Success: no issues found in 91 source files`, `Contracts: 17 kept, 0 broken.`,
  `1052 passed, 1 skipped`, `no leaks found`, `next build` ok).
- `make integration INTEGRATION_GROUP=worker` against the shared stack: `146 passed in 82.08s`.
- Mutations: a stage removed from `checks`, and `verify` only rejecting `failure`, each turn the tests red.
- Not run: `make verify` as a whole, the other two integration groups for real (their collection is covered),
  `make e2e`, the workflow itself on GitHub (criteria 1, 2, 6: the orchestrator's runs).

**Open.** None for the owner. Timings and run numbers of the new workflow are not in the docs yet. After the
first merge the branch-protection check name `verify` is unchanged, but the old single job's name is now the
job `verify` with no steps of its own besides the result check.

**Fix pass (review).** `test_ci_workflow.py` now compares every gate step's `if` exactly (and `verify`'s `always()`),
forbids `continue-on-error` and any make variable but `INTEGRATION_GROUP`, and evaluates the conditions per leg for a
docs-only and a full run; the fixed counts 5 and 6 are gone. gitleaks installs in `checks` only on a docs-only run.

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/api/tests/test_ci_workflow.py:162` (`"always()" in`), `:133` (`"docs_only != 'true'" in`), `:53` (`words`) | Criterion 3 asks for a test that fails when `verify` would accept a failed, cancelled or skipped `gate`. The workflow itself is right today, but the conditions are compared as substrings, `continue-on-error` is never looked at, and extra make variables on a leg are ignored. So the guard misses the edits that make a red gate green. Cheap fix: compare exactly. `verify` job `if` is `always()`, its only step has no `if`; the `make $TARGETS` step's `if` is exactly the docs-only condition; no job or step has `continue-on-error`; the only `NAME=value` word in any leg is `INTEGRATION_GROUP` on `integration`. | Each edit to `ci.yml` alone, in a clone: all `20 passed`. (a) `verify` job `if: always() && needs.gate.result == 'success'` (skipped when a leg fails, and a skipped required check counts as passed); (b) the same condition as `if:` on its step; (c) `continue-on-error: true` on that step, (d) on the `gate` job, (e) on the `make $TARGETS` step; (f) `&& matrix.leg == 'checks'` on the `make $TARGETS` step: four legs run nothing; (g) `targets: tenant-isolation e2e E2E_ARGS=-gx`: e2e is filtered. | fixed in `87aef66` |
| 2 | minor | `apps/api/tests/test_ci_workflow.py:289` | `len(named) == 6` forbids the change `docs/process/testing.md:50` tells people to make (add a slow file to a group list). Use "not empty", or compare with the two lists. | Add `tests/integration/test_llm_calls.py` to `INTEGRATION_TIMEOUTS_FILES`: a correct split, and `test_the_named_files_exist_so_a_rename_cannot_empty_a_group` fails. | fixed in `87aef66` |
| 3 | minor | `docs/references/github-actions.md:139-140`, `ci.yml` step "Install gitleaks" | The doc says that on a docs-only pull request the other four legs "end after the checkout". They also download gitleaks, which they never use there, so a failed download in any of five legs turns a docs-only run red. Either skip the install there (`docs_only != 'true' \|\| matrix.leg == 'checks'`) or correct the sentence. | Read the step: it has no `if`. | fixed in `87aef66` |

Checked, no finding:

- **Can `verify` be green without the gate?** Not in the workflow as written. A failed, cancelled, timed-out or skipped leg
  makes `needs.gate.result` something other than `success`; `always()` keeps the job from being skipped. Docs-only: the decision is the
  same in each leg, fails closed (an error in `git diff` gives a full run), and the scan is in a leg `verify` waits for.
  `workflow_dispatch` has no base SHA, so it runs everything. History is still full, pins and permissions are unchanged.
- **New stage in `verify.sh`**, also with a trailing comment the regex does not read: the tests go red (tried both).
- **New or renamed integration file:** a new one lands in `rest`; a renamed named file makes pytest and the test fail.
- **Variables:** `INTEGRATION_GROUP` empty, blank, `worker rest`, `%`, from the environment, and with `make -e`: each runs
  everything or fails. `make verify` ignores it (real `verify.sh`, stub make).
- **No `.env` and no stack in `checks`:** the only skip in the unit tests is the LLM recording test, and `test_ci_workflow.py` passes in
  a fresh clone without `.env` (20 passed). Integration tests have no check that spans files, so the split drops none.
- Not run: the full `make verify`, the integration groups for real, GitHub runs (criteria 1, 2 and 6 are still open).

Verdict: changes needed (0 blockers, 1 major, 2 minors).

---

## Outcome — written by the orchestrator

- Pull requests: #86 (the split, merged before the review fixes) and #87 (the fixes, the proofs below, this file).
- 1, time: run 46952762083 (#86, `pull_request`) took 3 min 36 s; run 46906814127 (#84) took 9 min 25 s. Same tests in both.
- 2, red: run 46954404928, one failing test in a new, unlisted file. `integration-rest` failed, the other four legs passed, `verify`
  failed ("finished as 'failure', not 'success'") and the merge was blocked. It took 5 min 33 s: late start and a slow apt mirror.
- 6, docs-only: run 46955555231, with the decision step made to see only `HANDOFF.md`: 26 s, no setup and no stack in any leg, the secret scan
  ran (94 commits, no leaks). Both temporary commits are reverted on the branch.
- 3, 4, 5 and 7: `test_ci_workflow.py`, in the `checks` leg of every full run.
- Added to `BEFORE_PILOT.md`: nothing.
- Docs changed: `testing.md`, `github-actions.md`, `playwright.md`, `CLAUDE.md`, `README.md`.

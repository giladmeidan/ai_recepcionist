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

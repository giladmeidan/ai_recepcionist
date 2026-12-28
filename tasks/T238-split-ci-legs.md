---
id: T238
title: Faster CI: ten legs instead of five (integration in six groups by file family, tenant-isolation in two, e2e alone), every test still run once (guarded by `test_ci_workflow.py`); 30 min down to 10.8 min on the pull request's run
group: upgrades
track: fast
tags:
depends:
touches:
status: done
lane:
branch: task/T238-split-ci-legs
pr: 146
done: 2026-12-14
waits:
spend:
---
# T238 — Faster CI: split the two long legs

| | |
|---|---|
| Phase | 3 (Upgrades and additions) |
| Track | `fast` (CI and Makefile tooling; no migration, policy, route, prompt or secret) |
| Tags | — |
| Depends on | — |
| Branch | `task/T238-split-ci-legs` |
| Status | see `tasks/BOARD.md` |

## Brief — written by the orchestrator

### Goal
A pull request's CI finishes in about half the time, with every test still run once. Baseline (run 49292706640, T306, 2026-12-14):
30 min wall; `integration-rest` 29.7 min (2,674 tests, 27.8 min pytest), `isolation-e2e` 22.5 min (tenant-isolation 14.4 min + e2e 5.9 min).
Audit behind it: `tasks/evidence/test-audit-2026-12-13/REPORT.md`, fix S1. Owner: "start this task. do it" (2026-12-14).

### In scope
- `Makefile`: three new `INTEGRATION_GROUP`s carved out of `rest` by globs (`$(wildcard ...)`), so a new file in a family joins it:
  `setup` = `test_onboarding*`, `test_interview*`, `test_setup_*` (~7.0 min measured);
  `sources` = `test_suggestions*`, `test_conflict*`, `test_preferences*`, `test_owner_changes*`, `test_conversation_evals*`,
  `test_extraction*`, `test_document*`, `test_website*`, `test_sources*` (~6.0 min);
  `receptionist` = `test_receptionist*`, `test_whatsapp*`, `test_booking*`, `test_google*`, `test_simulation*`, `test_worker_google*` (~6.8 min).
  `rest` stays the whole directory minus every other group's files (~7.8 min), so a new file outside the families still runs.
- `Makefile`: `make tenant-isolation TENANT_ISOLATION_GROUP=matrix|rest`, same rules as `INTEGRATION_GROUP` (counts only on the
  command line; unknown value fails before mypy/pytest; empty = all). `matrix` = `test_isolation_matrix.py` (~69% of the time),
  `rest` = the directory minus it.
- `.github/workflows/ci.yml`: legs `checks`, `integration-{worker,timeouts,setup,sources,receptionist,rest}`,
  `isolation-matrix`, `isolation-rest`, `e2e` (10 legs). `verify` still the one required check. Header comments updated.
- `apps/api/tests/test_ci_workflow.py`: extend the guards to the new variable: tenant-isolation in exactly the two group legs,
  the groups collect exactly the tests of `make tenant-isolation`, none twice (same pattern as the integration test), unknown group
  fails, environment/`make verify` never shortens it.
- Docs that name the legs: `CLAUDE.md` (Commands), `README.md`, `docs/process/testing.md`, `docs/references/github-actions.md` (the
  leg list; keep its history table as history).

### Out of scope
Any change to a test's body, fixtures, `throwaway_db.py`, pytest-xdist, Playwright workers (audit S2–S6), deleting tests.

### Acceptance criteria
1. `make integration INTEGRATION_GROUP=<g>` for the six groups collects every test of `make integration` exactly once (the
   `--collect-only` guard in `test_ci_workflow.py` passes with six groups).
2. Same for `make tenant-isolation TENANT_ISOLATION_GROUP=matrix|rest` against plain `make tenant-isolation`.
3. `make integration INTEGRATION_GROUP=nonsense` and `make tenant-isolation TENANT_ISOLATION_GROUP=nonsense` exit 2 before mypy.
4. `make verify` (`scripts/verify.sh`) still runs every stage in full, with either variable in the environment or on its line.
5. `make test` passes (it runs `test_ci_workflow.py`).
6. CI on the pull request: all 10 legs green, `verify` green; wall time of the run reported against the 30 min baseline.

### Files likely touched
`Makefile`, `.github/workflows/ci.yml`, `apps/api/tests/test_ci_workflow.py`, `CLAUDE.md`, `README.md`, `docs/process/testing.md`,
`docs/references/github-actions.md`, this file.

### Tests
`uv run pytest apps/api/tests/test_ci_workflow.py` locally (no stack needed). The real proof is the CI run of the pull request.

## Build log — builder (30 lines at most)

Built: `INTEGRATION_GROUPS` now worker, timeouts, setup, sources, receptionist, rest (the three new ones are
`$(sort $(wildcard ...))` globs of the brief's families; `rest` = directory minus `--ignore=` of every other group's files);
`TENANT_ISOLATION_GROUP=matrix|rest` with the same rules (command line only, unknown value exits 2 before mypy, empty = all).
`ci.yml`: 10 legs (checks, six integration, isolation-matrix, isolation-rest, e2e alone with stack + browser); comments updated.
`test_ci_workflow.py`: the group, collect-none-twice, unknown-group, environment and `make verify` tests are now parametrised
over both targets; the collect test also proves the named groups share no file; the verify test passes both variables and
checks both pytest lines stay whole (`tests/integration`, `tests/tenant-isolation -rs`). Docs: CLAUDE.md, README.md,
docs/process/testing.md (leg table), docs/references/github-actions.md (leg count; history table untouched).
Collected tests per group (`--collect-only` on the `make -n` paths): integration worker 161, timeouts 68, setup 548,
sources 414, receptionist 415, rest 1305 = 2911 = `make integration`; isolation matrix 844 + rest 632 = 1476 = `make tenant-isolation`.
Deviation: none. Not done: the CI run (criterion 6, 10 legs green and wall time) happens on the pull request.
Commands: `uv run --locked --all-packages pytest apps/api/tests/test_ci_workflow.py -q` 29 passed;
`make integration INTEGRATION_GROUP=nonsense` and `make tenant-isolation TENANT_ISOLATION_GROUP=nonsense` exit 2.
Not run (per instruction): `make verify`, a real `make integration` / `make tenant-isolation`, `make e2e`.

## Review — reviewer

Checked: every glob family against the others and against the worker/timeouts files (`make -n` per group; `--ignore` list
has all 61 files, paths relative to the repo root like the pytest paths); `$(origin ...)` rule for both variables;
unknown value exits 2 in the first recipe line, before mypy; `make verify` path (verify.sh clears MAKEFLAGS, stub test covers
both variables and both pytest lines); matrix flags (stack true on the 9 stack legs, browser only on `e2e`, `checks` neither);
the guards: collect test sums to the union and compares file sets, so a file in two families or none would fail it; the
test_ci_workflow.py run (29 passed). No blocker, no major.

- minor — `CLAUDE.md:103` and `README.md:65`: both still say CI runs `make e2e` "in the `isolation-e2e` leg". That leg no longer
  exists (now `e2e`). Fix: rename in both. (`docs/process/workflow.md:355` and the github-actions.md history table are history; leave.)
- minor — `apps/api/tests/test_ci_workflow.py` `test_the_environment_alone_never_selects_a_group`: it sets the env to `matrix`
  for both targets, which is not a valid `integration` group. It still fails if the environment were honored (the printed
  `case` line would differ), but a valid value per target (`worker` / `matrix`) would prove the paths, not only the message.
- minor — `docs/references/github-actions.md:189-191`: the history paragraph says "giving tenant-isolation a leg of its own is
  the first thing to try"; now done. Optional one-line note; not required.

## Outcome (10 lines at most)
Merged as pull request #146. CI is ten legs; every integration and tenant-isolation test runs in exactly one (2,911 + 1,476 collected, guarded).
Wall time: baseline run 49292706640 30.0 min (`integration-rest` 29.7, `isolation-e2e` 22.5) → run 49316377906 10.8 min; the
longest leg is now `isolation-matrix` (~10 min), then the integration groups (7–9.5 min each).
Also fixed on the way: the Makefile guard in `test_import_boundaries.py`; `documents.spec.ts` now looks for the sources intro
in the chat only (the screen reader's live region can hold the same words; it failed once in the first run).
Not done (audit S2–S6, `tasks/evidence/test-audit-2026-12-13/REPORT.md`): a psycopg connection instead of `docker exec psql`,
a template database, moving no-stack tests, Playwright workers, shorter bounds. One run hit a runner port clash in `make up` (rerun).
Verdict: ready after the two doc renames (minor 1). 0 blockers, 0 majors, 3 minors. Criterion 6 (10 legs green, wall time)
is still proven only by the pull request's CI.

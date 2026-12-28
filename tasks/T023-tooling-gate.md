---
id: T023
title: Tooling and gate hardening (with T026, T032, T058)
group: phase-0
track:
tags:
depends: T005, T009, T016, T021 (all done)
touches:
status: done
lane:
branch: task/T023-tooling-gate
pr: 47
done: 2026-11-29
waits:
spend:
---
# T023 — Tooling and gate hardening: uv pin, worker import boundary, secrets-guard check, `make tenant-isolation`

| | |
|---|---|
| Phase | 0 — Foundation |
| Tags | — |
| Depends on | T005, T009, T016, T021 (all done) |
| Branch | `task/T023-tooling-gate` |
| Status | see `tasks/BOARD.md` |

This one row merges four old rows (board, 2026-11-29): T023, T026, T032 and T058. The brief
covers all four as Parts A to D. Estimated size is about 300 changed lines, with the docs. That
fits one builder session, so no split is proposed.

---

## Brief — written by `planner`

### Goal
Four gaps in the tooling and the gate get closed. They serve the Phase 0 exit criterion "on a
clean clone, `make up` and `make verify` … pass, locally and in CI":

- **A (T023).** The laptop and CI run the same uv, and `make doctor` says so. Origin:
  `tasks/T005-ci.md`, Open question 1.
- **B (T026).** `make imports` also analyses `aibos_workers`, so `aibos_api` can never import the
  worker. The worker also cannot reach a module's private `_` files: ADR-001 says the worker calls
  module services. Origin: `tasks/T016-import-boundaries.md` Open question 2 and its Outcome.
- **C (T032).** A scripted check, run by `make verify`, proves that the shallow-clone guard of
  `make secrets` still fails closed. It replaces T021's one-time command evidence. Origin:
  `tasks/T021-shallow-secret-scan.md` QA 2 and QA 3.
- **D (T058).** `make tenant-isolation` becomes a real make target, so every `make verify` stage is
  a make target. Origin: `tasks/T009-tenant-isolation.md` Q2.

### Facts checked while planning (2026-11-29, in this worktree)
- **uv versions.** CI installs uv `0.12.16`: `.github/workflows/ci.yml` passes `version: "0.12.16"`
  to `astral-sh/setup-uv` v10.4.0, with `require-checksums: true`. Locally, `uv --version` prints
  `uv 0.12.16 (Homebrew 2026-09-17 aarch64-apple-darwin)`. The latest uv is 0.13.10
  (`docs/references/python-api-stack.md`, 2026-11-24).
- **`required-version`** ([uv settings](https://docs.astral.sh/uv/reference/settings/)):
  - Its type is `str` and it takes a PEP 440 specifier (`==0.5.0`, `>=0.5.0`) under `[tool.uv]`.
    The docs say: "If the version of uv does not meet the requirement at runtime, uv will exit with
    an error."
  - Measured on a scratch copy of the workspace (root and member `pyproject.toml` files, `uv.lock`
    and `src/`) with `required-version = "==0.12.16"`: `uv lock --check --offline` exits 0 and
    `uv.lock` is byte-identical. The setting does not change the lockfile.
  - With `"==0.0.1"`, both `uv lock --check` and `uv python find 3.12` exit 2 and print
    `error: Required uv version `==0.0.1` does not match the running version `0.12.16``.
    `uv --version` still exits 0, so it does **not** check the pin.
- **Installing a given uv** ([uv installation](https://docs.astral.sh/uv/getting-started/installation/)):
  - The standalone installer takes the version in the URL:
    `curl -LsSf https://astral.sh/uv/<version>/install.sh | sh`.
  - `uv self update` works only for standalone installs: "When another installation method is used,
    self-updates are disabled."
  - The page describes no way to pick a version with `uv self update`.
- **import-linter 2.17**, read in the installed source at
  `/Users/giladmeidan/ai_recepcionist/.venv/lib/python3.12/site-packages/importlinter`:
  - `application/use_cases.py:436-441` turns `root_package` into `root_packages = [root_package]`
    and then drops `root_package`. So `root_packages` is the real setting and the two are
    equivalent for one package.
  - `contracts/forbidden.py:234-263` treats a forbidden module outside every root package as
    *external*. That is an error unless `include_external_packages = true` is set. So the
    `api-not-workers` contract **needs** `aibos_workers` in `root_packages`.
  - `contracts/private_modules.py:32-35, 98-100`: without `packages_with_private_modules`, "the
    private modules in all of the root packages are checked". The checker walks every module in the
    graph. So adding `aibos_workers` to the roots also checks the worker's imports of
    `aibos_api.**._*`.
- **What the worker imports today**: only `aibos_api.core.{db,jobs.business,jobs.port,
  jobs.procrastinate_adapter,logs,settings}` and its own files. No module of `aibos_api` has a name
  that starts with `_` yet. `aibos_api` names `aibos_workers` only in two docstrings
  (`core/jobs/port.py:100`, `core/jobs/business.py:181`). The new contract therefore holds on the
  real tree today, and no code has to change for it.

### In scope

**Part A — pin uv (from T023)**
- Root `pyproject.toml`, `[tool.uv]`: `required-version = "==0.12.16"`.
- **Exact pin, chosen.** It is the exact version CI installs. The doctor check becomes a string
  comparison against one source, the `pyproject.toml` line. In CI the doctor runs first inside
  `make setup`, so if anyone bumps `ci.yml` without `pyproject.toml` (or the other way round), CI
  goes red at once. That is the CI half of "cannot drift", and it needs no extra test.
  **Rejected: a range such as `>=0.12.16,<0.13`.** Patch releases would keep working on a laptop
  after `brew upgrade`. But the laptop and CI could then run different uv builds, which is exactly
  what T005 Q1 asked to stop. A range would also need a PEP 440 comparison in POSIX sh, or a
  second copy of the bounds in `doctor.sh`. The cost of the exact pin is in Open questions 1.
- `scripts/doctor.sh`:
  - Read the pin from `pyproject.toml`. A `sed` match on the `required-version = "==X.Y.Z"` line is
    enough. Do not put a second copy of the number in `doctor.sh`.
  - Compare the pin with the second word of `uv --version`.
  - The `ok` line names the version and says it matches the pin.
  - A mismatch prints a `FAIL` line with the required version, the found version and the fix:
    `curl -LsSf https://astral.sh/uv/<pin>/install.sh | sh`, or bump the pin in `pyproject.toml`
    and `.github/workflows/ci.yml` together in a task. Add that a Homebrew uv cannot be moved back.
  - A missing pin, or one that is not exact (`>=…`), is also a `FAIL`.
  - When the uv version is wrong, skip the `uv python find` line with a note naming the cause. A
    real wrong uv makes `uv python find` exit 2 (see Facts), and that would print a misleading
    Python FAIL.
  - The "uv not found" hint changes from `brew install uv` to the pinned standalone installer.
    Homebrew installs the latest uv (0.13.x), which would fail the pin at once.

**Part B — worker import boundary (from T026)**
- Root `pyproject.toml` `[tool.importlinter]`: replace `root_package = "aibos_api"` with
  `root_packages = ["aibos_api", "aibos_workers"]`.
- Add one contract and update the T016 comment block above `[tool.importlinter]` to match. The
  contract:
  ```toml
  [[tool.importlinter.contracts]]
  id = "api-not-workers"
  name = "aibos_api does not import aibos_workers (ADR-001)"
  type = "forbidden"
  source_modules = ["aibos_api"]
  forbidden_modules = ["aibos_workers"]
  ```
  Leave `allow_indirect_imports` at its default (false). Nothing else in the graph may relay an
  import either.
- `apps/api/tests/test_import_boundaries.py`:
  - `ROOT` becomes `{"root_packages", "contracts"}`.
  - The root check requires `root_packages == ["aibos_api", "aibos_workers"]`. The order is fixed
    and `root_package` must be absent.
  - `expected_contracts` gains `api-not-workers`, with exactly the options above.
  - The hard-coded `16` (in three places) becomes 17, or is derived from `len(ALL_IDS)` where that
    keeps the test meaningful. `test_config_matches_the_overview_table` keeps an explicit 17.
  - `Tree.copy_to` also copies `apps/workers/src/aibos_workers` to `<tmp>/src/aibos_workers`, so
    the PYTHONPATH copy is analysed and not the installed tree. `python_files()` counts both
    packages, because `Analyzed N files` now includes the worker.
  - The DRIFT case "root option" gets a new anchor.
  - New cases are listed in the Test plan.
- `docs/architecture/overview.md` §3, the paragraph above the table: one sentence saying that
  `make imports` also analyses `apps/workers`, that `aibos_api` never imports `aibos_workers`,
  and that the worker cannot import a module's `_` files. The table itself does not change.
- `docs/references/import-linter.md`:
  - "Known limitations": the line "Only `aibos_api` is analysed" becomes "the tests are not
    analysed".
  - Add the three source facts above, with file references.
  - Update "Last verified", and the date in its `docs/references/README.md` index line.
- `apps/api/README.md` (lines 289-310): "16 contracts" becomes 17, plus one bullet for
  `api-not-workers` and the worker's `_`-file rule. Also fix the line that says the worker is not
  analysed, if there is one.

**Part C — the `secrets` guard check (from T032)**
- New `scripts/check-secrets-guard.sh`, POSIX sh, the same style as `doctor.sh` and `verify.sh`.
  It runs `make secrets` from this working tree's `Makefile` in three throw-away fixtures. It never
  runs the real gitleaks: a shim records every call.
  1. **Setup.**
     - Make a temp dir with `mktemp -d "${TMPDIR:-/tmp}/aibos-secrets-guard.XXXXXX"`.
     - Set `trap` cleanup on EXIT, INT and TERM.
     - `export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1` and unset `GIT_DIR` and
       `GIT_WORK_TREE`. No user hook, signing or identity setting can then touch the fixtures.
     - Pass `-c user.name=… -c user.email=…@example.invalid` to each commit.
     - A shim dir with an executable `gitleaks` that appends one line (its arguments) to a marker
       file and exits **0**. Exit 0 means a broken guard would look like a passing scan, so the
       exit-code assertion alone catches it.
  2. **Fixture repository.** `git init` a small repository in the temp dir with two commits. It
     holds no secrets.
     - It is self-contained, so it does not depend on the real repository's HEAD state: a worktree,
       or CI's detached merge commit.
     - It needs no network.
     - It is fast.
  3. **Case "full clone"** (positive control).
     - Run `MAKEFLAGS= PATH="<shim>:$PATH" make --no-print-directory -C <fixture> -f
       <repo>/Makefile secrets`.
     - Assert exit 0 and exactly one recorded call.
     - This proves the shim is the `gitleaks` the recipe calls. Without it, the "not run"
       assertions below would hold vacuously.
  4. **Case "shallow clone".**
     - Run `git clone --quiet --depth 1 "file://<fixture>" <tmp>/shallow`. The `file://` form makes
       `--depth` take effect on a local clone.
     - Assert that `git rev-parse --is-shallow-repository` prints `true` there, so the fixture
       really is shallow.
     - Run `make secrets` the same way. Assert a non-zero exit, output that contains
       `this clone is shallow`, and no recorded call.
  5. **Case "not a repository".**
     - Run in `<tmp>/norepo`, an empty dir, with `GIT_CEILING_DIRECTORIES=<tmp>`, so git cannot
       find a repository in a parent directory.
     - Assert a non-zero exit, output that contains `could not confirm a full git history`, and no
       recorded call.
  6. **Output.**
     - One `ok   <case>: …` line per case, then `secrets-guard: pass`, exit 0.
     - On any failure, a `FAIL <case>: <what>` line that includes the captured `make` output, then
       exit 1.
     - Always use `-f <repo>/Makefile` (the working-tree copy, edits not yet committed included). A
       mutation of the guard is then caught without a commit.
- `Makefile`:
  - New target `secrets-guard: ## Regression check of the make secrets shallow-clone guard (T021); a stage of make verify`.
  - Its recipe is `@sh scripts/check-secrets-guard.sh`.
  - Add it to `.PHONY`.
- `scripts/verify.sh`: `run_stage secrets-guard` directly before `run_stage secrets`.
- **Where it lives, and why.**
  - It is a script plus a make target and its own verify stage: the gate's output then shows the
    stage by name, and the check needs no Python. `make test` stays "pytest and vitest".
  - Rejected: a pytest under `apps/api/tests`. It is the wrong package for a Makefile check.
  - Rejected: a pytest under `tests/`. Every subdirectory there is owned by a parallel session, and
    a new one would need a `testpaths` change.
  - Rejected: putting the check inside the `secrets` target. It would recurse, and the docs-only CI
    path runs `make secrets` alone.

**Part D — `make tenant-isolation` (from T058)**
- `Makefile`: the target sits next to `integration` and mirrors it, with its own
  `.PHONY: tenant-isolation` line as `integration` has. The test path stays exactly as it is today.
  ```make
  .PHONY: tenant-isolation
  tenant-isolation: ## Tenant-isolation suite against the local Postgres (needs make up; fails, never skips, if Postgres is unreachable)
  	$(UV_RUN) mypy tests/tenant-isolation
  	$(UV_RUN) pytest tests/tenant-isolation -rs
  ```
  The two commands are byte-for-byte what `tenant_isolation()` in `verify.sh` runs now, through
  `UV_RUN`.
- `scripts/verify.sh`:
  - `run_command_stage tenant-isolation tenant_isolation` becomes `run_stage tenant-isolation`, in
    the same position (after `integration`, before `contract-check`).
  - Delete `run_command_stage()` and `tenant_isolation()`, with their comments.
  - Fix the header comment: every stage is now a make target, with no exception.
  - The header `== tenant-isolation ==` and the fail line `RESULT: fail at tenant-isolation` stay
    the same.

**All parts — docs that name make targets or verify stages**
- `Makefile` help text: `verify:` lists the stages in order, including `secrets-guard` and
  `tenant-isolation`. `doctor:` says uv is checked against the pin.
- `docs/process/testing.md`:
  - Stage 0: uv at the pinned version.
  - Stage 5: `make secrets-guard` runs first.
  - Stage 7: `make tenant-isolation`, replacing the "command stage … no `make tenant-isolation`
    yet" sentence.
  - The "What exists now" paragraph.
- `CLAUDE.md`, the Commands section only:
  - The line "`make verify` prints `SKIP` for stages not built yet (tenant isolation T009, LLM
    replay T104)" is stale. Only LLM replay is left.
  - Add `make tenant-isolation` and `make secrets-guard` to the command list.
  - Add a clause on the uv pin.
- `README.md`: line 56 (the `make verify` row, which still says tenant isolation prints `SKIP`) and
  line 58 (the list of single-stage targets).
- `.claude/skills/verify/SKILL.md` step 2: the stage list.
- `docs/references/github-actions.md` lines 85-86: "The repo has no uv `required-version`, so the
  version is set in the workflow" becomes the new truth. The workflow keeps an explicit `version`
  because `require-checksums` is tied to it, and `pyproject.toml` `required-version` must equal it,
  which the doctor checks in CI. Update its "Last verified" line and index date if the file has
  them.

### Out of scope
- `.github/workflows/ci.yml`: no change. The explicit `version: "0.12.16"` stays. Dropping it so
  that setup-uv reads `required-version` is a possible later simplification. It is not needed,
  and it would have to be re-checked against `require-checksums`.
- Bumping uv to 0.13.x. That would be its own task, changing `pyproject.toml` and `ci.yml`
  together.
- Any change to the `secrets` recipe itself, to gitleaks flags, to `.gitleaks.toml` or to the
  pre-commit hook. T021's guard is tested, not changed.
- `tests/tenant-isolation/**` (T052 is editing it now), `tests/integration/**`, `tests/support/**`,
  `supabase/**`, `scripts/stack.sh`, `apps/web/**` (T031), `apps/workers/**` and
  `apps/api/src/aibos_api/core/jobs/**` (T053). The import test only **reads**
  `apps/workers/src` to copy it.
- New contracts beyond `api-not-workers`:
  - for example "`aibos_workers` does not import `aibos_api.app`";
  - and T027's "(read)", "(status)" and `router.py` rules, which are Phase 1.
  Proposed only as an optional follow-up (Outcome draft).
- `tasks/BOARD.md` and `HANDOFF.md`. The orchestrator owns them. The lines this task makes stale
  are in the Outcome draft.
- Any new dependency. `uv.lock` must not change.

### Acceptance criteria
Run from the worktree root with Node 24 active and the stack up (`make up`), unless the criterion
says otherwise. "Revert" means `git diff` afterwards shows only the task's intended changes.

**Part A — uv pin**
1. Root `pyproject.toml` `[tool.uv]` has `required-version = "==0.12.16"`. That equals `version:`
   in `.github/workflows/ci.yml` (`grep -n 'required-version\|version: "0.12' pyproject.toml
   .github/workflows/ci.yml`). `uv lock --check` exits 0, and `git diff origin/main -- uv.lock`
   prints nothing.
2. uv enforces the pin. Temporarily set `"==0.0.1"`. Then
   `uv run --locked --all-packages python -c pass` exits non-zero with
   `Required uv version `==0.0.1` does not match the running version`. Revert.
3. `make doctor` on this laptop prints an `ok` uv line with `0.12.16` and the word `pin` (or
   equivalent), and exits 0.
4. **Wrong uv installed.** Put a PATH shim `uv` first on PATH. It answers `--version` with
   `uv 0.11.0 (shim)` and `exec`s the real uv for anything else. `make doctor`, run with that PATH,
   exits non-zero. It prints one `FAIL` line naming the required `0.12.16`, the found `0.11.0` and
   the fix (the pinned installer URL), and the summary line `doctor: problems found`.
5. **A real mismatch.** Temporarily set the pin to `"==0.0.1"`. `make doctor` exits non-zero with
   the uv `FAIL` line. It prints no Python `FAIL` line caused by uv's refusal: the Python check is
   skipped with a note. Revert.
6. **Missing or loose pin.** With the `required-version` line deleted, and again with it set to
   `">=0.12.16"`, `make doctor` exits non-zero with a `FAIL` line that says an exact `==X.Y.Z` pin
   is required. Revert each time.
7. The doctor source holds no second copy of `0.12.16`: `grep -c '0\.12\.16' scripts/doctor.sh`
   prints `0`.

**Part B — worker import boundary**
8. `[tool.importlinter]` holds `root_packages = ["aibos_api", "aibos_workers"]` and no
   `root_package` key, plus the `api-not-workers` contract exactly as in scope. `make imports`
   exits 0 with `Contracts: 17 kept, 0 broken.`. Its `Analyzed N files` line has an N equal to
   `find apps/api/src/aibos_api apps/workers/src/aibos_workers -name '*.py' -not -path '*/__pycache__/*' | wc -l`.
   This shows the worker is analysed.
9. **Planted import, real tree** (orchestrator evidence). Create
   `apps/api/src/aibos_api/core/probe.py` containing `import aibos_workers`. `make imports` then
   exits non-zero with `Contracts: 16 kept, 1 broken.`, the line
   `aibos_api does not import aibos_workers (ADR-001) BROKEN` and the edge
   `aibos_api.core.probe -> aibos_workers`. Every other contract reads `KEPT`. Delete the file;
   `make imports` is back to `17 kept`. Paste both outputs.
10. `uv run --locked --all-packages pytest apps/api/tests/test_import_boundaries.py -q` passes. It
    includes the new cases in the Test plan:
    - each planted `aibos_api` → `aibos_workers` form breaks only `api-not-workers`;
    - a worker importing `aibos_api.modules.brain._private` breaks only `private-modules`;
    - a worker importing `aibos_api.modules.brain.service` keeps all 17, with file and dependency
      counts that prove the worker copy was analysed;
    - three new drift cases are named.
11. **Mutation.** Temporarily delete the `api-not-workers` block from `pyproject.toml`, then run
    the test file. `test_config_matches_the_overview_table` fails, naming
    `contract 'api-not-workers' is missing`. Revert. Then temporarily change `root_packages` back to
    `root_package = "aibos_api"`. The parity test fails, naming the root option, and `make imports`
    prints `does not exist` or a configuration error for `aibos_workers`. Revert. Paste the failing
    lines.

**Part C — the secrets guard check**
12. `make secrets-guard` exits 0 in this worktree. It prints three `ok` lines (full clone, shallow
    clone, not a repository) and `secrets-guard: pass`, in under 5 seconds (`time make secrets-guard`).
13. **Mutation, the check catches a broken guard** (orchestrator evidence). Each mutation is made
    in the working-tree `Makefile`, then reverted:
    - a. In the shallow branch of the `secrets` recipe, replace `exit 1` with `true`. `make
      secrets-guard` exits non-zero with a `FAIL` line for the shallow case: the exit was 0 and/or
      gitleaks was called.
    - b. Do the same in the "could not confirm" branch. The not-a-repository case fails.
    - c. Delete both guard branches (the `if … fi` lines). Both negative cases fail.
    - d. Rename the recipe's `gitleaks` call to `gitleaks-renamed`. The positive control fails (no
      recorded call). This proves the shim is what the recipe runs.
    Paste each run's output and exit code. `git diff -- Makefile` after the reverts shows only this
    task's intended changes.
14. **Leaves nothing behind.**
    - After `make secrets-guard`, `git status --porcelain` is empty, apart from the task's own
      edits, and no `aibos-secrets-guard.*` dir remains under `${TMPDIR:-/tmp}`.
    - The same holds after an interrupted run: start it, send SIGINT, then run the `ls` check.
    - The script's source has no `https://` or `git@` URL and no network command
      (`grep -nE 'https?://|git@|curl|wget' scripts/check-secrets-guard.sh` prints nothing).
15. **The real scan is unaffected.** In the same `make verify` run, the `secrets` stage after
    `secrets-guard` still prints real gitleaks output: `INF <n> commits scanned.` with n > 2, and
    `INF no leaks found`. So the shim did not leak into the real scan's PATH.
16. **CI.** The pull request's `verify` run shows `== secrets-guard ==` with its three `ok` lines on
    `ubuntu-24.04`. Put the run URL in the build log, or in the verification if the build log
    predates the push.

**Part D — `make tenant-isolation`**
17. `make help` lists `tenant-isolation`. The `Makefile` declares it `.PHONY`. Its recipe is exactly
    the two lines in scope: `grep -n -A2 '^tenant-isolation:' Makefile`. `make tenant-isolation`
    exits 0 with the stack up, and its pytest summary has no unexpected skips. With
    `DATABASE_URL` pointing at `127.0.0.1:1`, it exits non-zero with the suite's "Run make up"
    message and never skips.
18. `scripts/verify.sh` has `run_stage tenant-isolation` after `run_stage integration` and before
    `run_stage contract-check`. `grep -c 'run_command_stage\|tenant_isolation' scripts/verify.sh`
    prints `0`.
19. **Fail line.** Create a temporary, **untracked** file
    `tests/tenant-isolation/test_t023_probe.py` holding `def test_probe() -> None: assert False`.
    `make verify` then ends `RESULT: fail at tenant-isolation`. Delete the file at once; it is never
    staged. `git status --porcelain tests/` is empty afterwards. This is the only contact with that
    directory.

**Whole task**
20. **`make verify` passes** (orchestrator evidence). The stage headers, in order: `doctor`, `lint`,
    `typecheck`, `imports`, `test`, `secrets-guard`, `secrets`, `integration`, `tenant-isolation`,
    `contract-check`, `LLM replay`, `build`. The only `SKIP` line is `SKIP LLM replay - … T104`. It
    ends `RESULT: pass`. Paste the headers, the SKIP line and the RESULT line, trimmed by whole
    lines only (`docs/process/testing.md`).
21. The docs listed under "All parts" say what the code now does:
    `git grep -n "run_command_stage\|no \`make tenant-isolation\`\|tenant isolation T009" -- ':!tasks/'`
    prints only `HANDOFF.md` lines, which belong to the orchestrator.
22. **Scope.** `git diff --name-only origin/main...HEAD` lists only files from "Files likely
    touched". Nothing appears under `tests/`, `supabase/`, `apps/web/`, `apps/workers/`,
    `apps/api/src/`, `.github/` or `scripts/stack.sh`.

### Files likely touched
- `pyproject.toml` (root: `[tool.uv]`, `[tool.importlinter]`)
- `uv.lock` (expected unchanged; listed because this session owns it)
- `scripts/doctor.sh`
- `scripts/verify.sh`
- `scripts/check-secrets-guard.sh` (new)
- `Makefile` (`.PHONY`, the `secrets-guard` and `tenant-isolation` targets, the `verify:` and
  `doctor:` help text)
- `apps/api/tests/test_import_boundaries.py`
- `apps/api/README.md` (the import-boundary paragraph)
- `docs/architecture/overview.md` (§3, the paragraph above the table)
- `docs/references/import-linter.md`, `docs/references/github-actions.md`,
  `docs/references/README.md` (index dates)
- `docs/process/testing.md`
- `CLAUDE.md` (Commands section only)
- `README.md` (lines 56 and 58)
- `.claude/skills/verify/SKILL.md`
- `tasks/T023-tooling-gate.md`

Parallel sessions: T052 owns `tests/tenant-isolation`, `tests/integration`, `tests/support` and a
migration. T031 owns `apps/web`. T053 owns `apps/workers` and `core/jobs`. None of their files is in
this list. The import test reads `apps/workers/src` at run time. If T053 adds a worker import of an
`aibos_api` `_` module, or an `aibos_api` import of `aibos_workers`, `make imports` goes red after
both merge. That is the intended catch (see Risks).

### Test plan
- **Unit (pytest, `apps/api/tests/test_import_boundaries.py`).** All run on the existing copy
  mechanism, `Tree`, which now also copies `aibos_workers`.
  - Parity: `test_config_matches_the_overview_table` asserts 17 contracts and that the root is
    `root_packages = ["aibos_api", "aibos_workers"]`.
  - New DRIFT cases:
    - "worker root dropped" (`root_packages = ["aibos_api"]`) names the root problem;
    - "api-not-workers removed" (rename its id) gives `contract 'api-not-workers' is missing`;
    - "indirect allowed on api-not-workers" (add `allow_indirect_imports = true`) gives
      `api-not-workers: unexpected option 'allow_indirect_imports'`;
    - the existing "root option" case gets the new anchor.
  - Runtime, `aibos_api` → `aibos_workers`, parametrized over the forms import, from-import,
    in a function and `TYPE_CHECKING`, planted in `core/probe.py`, plus one planted in
    `modules/identity/probe.py`. Each breaks only `api-not-workers`, and the output shows the edge.
  - Runtime, worker private import: `tree.ensure("modules/brain/_private.py")`, then a new file in
    the worker copy with `import aibos_api.modules.brain._private`. Only `private-modules` breaks.
  - Legal: a new worker file `import aibos_api.modules.brain.service` (target ensured) keeps 17. The
    files count equals the Python files in both copies, and the dependencies equal the baseline + 1.
    The `Tree` helpers (`write` and `ensure`) need a way to address the worker copy, for example a
    `package` argument or a second property. The builder chooses.
  - `test_real_tree_keeps_every_contract` asserts `(17, 0)`.
- **Gate scripts (shell, no pytest).** `make secrets-guard` covers the three cases. Its mutation
  proof is AC 13, run by hand and pasted, because a check of the check would be circular. The
  doctor's uv cases are AC 4 to 7, run by hand with a PATH shim and temporary pin edits, and pasted.
- **Gate wiring.** AC 19 (the tenant-isolation fail line) and AC 20 (the full `make verify` stage
  order).
- **CI.** AC 16, the pull request run.
- No integration, tenant-isolation, contract, replay, e2e or eval tests change.

### Review panel
One round, all in parallel (`docs/process/workflow.md`, "The review panel").
- `reviewer`: always. Brief met across four parts, scope (no files of the parallel sessions),
  simplicity of the doctor and guard scripts, docs truthful.
- `qa-reviewer`: required. The task adds a `make verify` stage (`secrets-guard`), turns
  `tenant-isolation` into a make target, and changes the import-boundary tests. QA checks that each
  check would fail when it should (the mutations in AC 11 and 13), that the positive control makes
  the "gitleaks not run" assertion meaningful, and that the stage order is right.
- `security-reviewer`: proposed. The diff touches the secret-scan gate and puts a fake `gitleaks`
  on PATH. It checks that the shim can never reach the real `secrets` stage (AC 15), that the
  guard still fails closed, that the fixtures cannot pick up user git hooks or config, and that the
  uv pin and its install hint do not weaken the supply-chain checks T005 set up. The task has no
  `security` tag, so the orchestrator may drop it. The table's "diff touches … secrets" line
  argues for keeping it.

### Risks and invariants at stake
- **The real secret scan turns into a no-op.** If the shim directory leaked into the `secrets`
  stage's PATH, `make verify` would pass with no scan. Mitigation: the shim exists only inside the
  script's temp dir, and PATH changes only for the child `make` calls. AC 15 shows real gitleaks
  output in the same run.
- **A vacuous guard check.** "gitleaks did not run" proves nothing unless the shim is the binary
  the recipe calls. Mitigation: the positive control (AC 12) and mutation d (AC 13).
- **Fixture and environment leaks.** The user's global git config (hooks, signing, identity) could
  fail or alter the fixture commits. A non-repo dir inside some repo would find a parent repo.
  Mitigation: `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CEILING_DIRECTORIES`,
  and `trap` cleanup. macOS `mktemp -d` and BSD tools: the script stays POSIX, so no `sed -i`, no
  `mktemp --tmpdir`, no `readlink -f`.
- **The uv pin halts every make target on a laptop** after an unplanned `brew upgrade` (Homebrew
  has 0.13.x). That is the intended behaviour, and the doctor's message must make the fix obvious.
  See Open questions 1.
- **A drifting import-test copy.** If `Tree` did not copy `aibos_workers`, lint-imports would
  analyse the installed worker. The counts would still change, and a planted worker file would not
  be seen. AC 10's count checks guard this.
- **Merge order with T053.** T053 edits `apps/workers`. A worker import of an `aibos_api` `_`
  module, or a new top-level file in `aibos_api`, would turn `make imports` red after both merge.
  That is correct behaviour, but the second branch to merge must pull `main` and re-run
  `make verify`. Rebasing T053 onto this branch is not this task's job; the orchestrator schedules
  it.
- **T052 running at the same time.** `make tenant-isolation` runs whatever is in
  `tests/tenant-isolation` on this branch. AC 19's probe file is temporary and untracked in this
  worktree only.
- Invariants (overview §6): only the module-boundary one, "Modules talk through service
  interfaces, never through another module's tables or internals" (ADR-001). This task makes it
  stronger: the worker is now checked too. No tenant, RLS, model or i18n invariant is touched.

### Read first
- `tasks/BOARD.md`, row T023 (the four merged parts).
- `tasks/T005-ci.md`: Open question 1 (line ~473) and "Tool drift" (line ~422).
- `tasks/T016-import-boundaries.md`: Open question 2 (line ~398) and Outcome (worker row, line ~1157).
- `tasks/T021-shallow-secret-scan.md`: QA 2, QA 3 and QA 4 (the extra fail-closed cases).
- `tasks/T009-tenant-isolation.md`: Q2 (lines ~596, 649) and the stage description (line ~214).
- `docs/decisions/ADR-001-modular-monolith-worker-voice-runtime.md`.
- `docs/architecture/overview.md` §3 and §6.
- `docs/references/import-linter.md`, `docs/references/github-actions.md` (setup-uv paragraph),
  `docs/references/python-api-stack.md` (the uv version line).
- `apps/api/tests/test_import_boundaries.py`. Read all of it before changing `Tree`.
- `Makefile`, `scripts/verify.sh`, `scripts/doctor.sh`, root `pyproject.toml`.
- `docs/process/testing.md` (evidence trimmed by whole lines only) and
  `docs/process/definition_of_done.md`.
- Upstream, re-read at build time: <https://docs.astral.sh/uv/reference/settings/>
  (`required-version`) and <https://docs.astral.sh/uv/getting-started/installation/>.

### Open questions
1. **For the owner, does not block the build: the exact uv pin and Homebrew.** With
   `required-version = "==0.12.16"`, a `brew upgrade` that moves uv to 0.13.x (already released)
   makes every `uv`-based make target fail on the laptop. Two ways out: reinstall 0.12.16 with the
   standalone installer (`curl -LsSf https://astral.sh/uv/0.12.16/install.sh | sh`; no account, no
   cost), or run a small task that bumps `pyproject.toml` and `ci.yml` together. The planner chose
   the exact pin because the row asks that "laptop and CI cannot drift". If the owner prefers
   patch upgrades to keep working, the alternative is a `>=0.12.16,<0.13` range with a shell
   comparison in the doctor. That is a small change either way. Work can start on the exact pin.
2. None of the other parts has an open question. No `schema`, `security`, `paid` or `owner` tag
   applies, and nothing goes beyond the board row.

### Owner approval
Needed? No. There are no tags and no scope change: every part is in the merged board row. The uv
pin's laptop impact (Open questions 1) is a note for the owner, not a gate. · Given on: —

---

## Build log — written by `builder`

### What was built
Five commits on `task/T023-tooling-gate`, on top of the brief (d019004). Nothing pushed.

| Commit | Part | Files |
|---|---|---|
| e977770 | A, uv pin | `pyproject.toml` (`[tool.uv] required-version = "==0.12.16"`), `scripts/doctor.sh` |
| 7bdd06c | B, worker import boundary | `pyproject.toml` (`root_packages`, `api-not-workers`, T016 comment), `apps/api/tests/test_import_boundaries.py`, `docs/architecture/overview.md`, `docs/references/import-linter.md`, `docs/references/README.md`, `apps/api/README.md` |
| a279d13 | C, secrets guard check | `scripts/check-secrets-guard.sh` (new, executable), `Makefile` (`secrets-guard` target, `.PHONY`), `scripts/verify.sh` (`run_stage secrets-guard` before `secrets`) |
| ab444ca | D, `make tenant-isolation` | `Makefile` (target, own `.PHONY`, `verify:` and `doctor:` help text, help column 17 to 18), `scripts/verify.sh` (`run_command_stage` and `tenant_isolation()` gone, header fixed) |
| a5ab2bd | docs | `docs/process/testing.md`, `CLAUDE.md` (Commands only), `README.md` (lines 56, 58), `.claude/skills/verify/SKILL.md`, `docs/references/github-actions.md`, `docs/references/README.md` |

- **Doctor (A).** It reads the pin from the `required-version` line of `pyproject.toml` with one
  `sed`, and accepts only `==X.Y.Z`. It compares the pin with the second word of `uv --version`.
  The `ok` line says the version matches the pin. A mismatch prints one `FAIL` line: the required
  version, the found version, the pinned installer URL, the Homebrew note and "bump both in a
  task". The Python check is then replaced by a `note` that names the cause. If the pin is missing
  or loose, a `FAIL` line asks for an exact `==X.Y.Z` pin and the uv line becomes a `note`. The
  "uv not found" hint now gives the pinned standalone installer, not `brew install uv`.
- **Import test (B).** `Tree` copies both packages. `write` and `ensure` take a
  `package="aibos_api"` argument, so a test can write into the worker copy. `python_files()`
  counts both packages. New tests:
  - `test_api_importing_the_worker_breaks_only_api_not_workers`, over 4 forms: import,
    from-import, in a function, `TYPE_CHECKING`;
  - `test_module_importing_the_worker_breaks_only_api_not_workers`, with the probe in
    `modules/identity`;
  - `test_worker_importing_a_private_module_breaks_only_private_modules`;
  - `test_worker_importing_a_module_service_keeps_every_contract`, where files equal both copies
    and dependencies equal the baseline + 1.

  `test_real_tree_keeps_every_contract` now asserts `(17, 0)`, and that `Analyzed N files` equals
  the real `.py` count of both packages. There are four new DRIFT cases: "worker root dropped",
  "single root_package again", "api-not-workers removed" and "indirect allowed on
  api-not-workers". The "root option" case got its new anchor. The file went from 36 to 54
  tests; all pass.
- **Guard check (C).** The script follows the brief step by step. It passes `-c init.defaultBranch=main`
  to `git init`, so no hint goes to stderr. It also passes `--no-verify` to the fixture commits,
  and resolves the temp dir with `pwd -P`. That matters for `GIT_CEILING_DIRECTORIES` on macOS,
  where `/var` is a symlink to `/private/var`. The `make` it calls is `$MAKE`, which the recipe
  passes the same way `verify:` does.

### Decisions and deviations from the brief
1. **AC 19 probe body.** The brief's `assert False` fails ruff B011, so `make verify` stopped at
   `lint` (`RESULT: fail at lint`, seen once). I used `raise AssertionError("T023 probe: …")`
   instead. It is the same failing test, and it passes lint, so the run reaches the
   tenant-isolation stage. Still untracked, deleted at once, and `git status --porcelain tests/` was empty.
2. **One extra DRIFT case**, "single root_package again". It restores `root_package = "aibos_api"`
   and gives `unexpected [tool.importlinter] options: ['root_package']`. This makes "`root_package`
   must be absent" a tested rule. The other check, "root_packages must be [...]", catches the
   same edit too.
3. **The guard-check FAIL lines** give the exit code and the gitleaks call count together, for
   example `make secrets exited 2 (expected 0) and called gitleaks 0 times (expected once; …)`.
   So mutation d shows "no recorded call", and mutations a and b show both symptoms.
4. **The `make help` column** went from 17 to 18 characters. `tenant-isolation` is 16 characters,
   so at 17 it ran into its description.
5. **`make setup` and `make up` were run once in this worktree.** It had no `node_modules` and no
   `.env`. `.env` is git-ignored. `make up` only synced the four Supabase values; the shared stack
   was already up.
6. The doctor's pin `sed` reads the first `required-version` line in the root `pyproject.toml`.
   That is the brief's "a `sed` match is enough". No member `pyproject.toml` has the key.

### Evidence for the acceptance criteria (run 2026-11-29, Node 24, stack up, `CI` unset)
**AC 1.** `grep -n 'required-version\|version: "0.12' pyproject.toml .github/workflows/ci.yml`
gives `pyproject.toml:23:required-version = "==0.12.16"` and
`.github/workflows/ci.yml:72:          version: "0.12.16"`. `uv lock --check` exits 0.
`git diff origin/main -- uv.lock | wc -l` gives `0`.

**AC 2.** With the pin set to `==0.0.1`: `uv run --locked --all-packages python -c pass` prints
``error: Required uv version `==0.0.1` does not match the running version `0.12.16` `` and exits
2. Reverted.

**AC 3.** `make doctor` prints
`ok    uv          0.12.16, matches the pin in pyproject.toml (uv 0.12.16 (Homebrew 2026-09-17 aarch64-apple-darwin))`
and `doctor: all required tools present`, and exits 0.

**AC 4.** A shim `uv` was put first on PATH. It answers `--version` with `uv 0.11.0 (shim)` and
`exec`s the real uv for anything else. `make doctor` then exits non-zero (make exit 2):
```
  FAIL  uv 0.12.16 is required (the pin in pyproject.toml, same as CI), found 0.11.0. Fix: curl -LsSf https://astral.sh/uv/0.12.16/install.sh | sh (a Homebrew uv cannot be moved back to an older version: run brew uninstall uv first), or bump the pin in pyproject.toml and .github/workflows/ci.yml together, in a task
  note  python      not checked: uv is not at the pinned version (see the uv FAIL line)
  ...
doctor: problems found (see FAIL lines above)
```

**AC 5.** With the pin set to `==0.0.1`, the only FAIL line is the uv one: `FAIL  uv 0.0.1 is
required …, found 0.12.16. Fix: …`. Then comes
`note  python      not checked: uv is not at the pinned version`. There is no Python FAIL line.
`doctor: problems found`, make exit 2. Reverted.

**AC 6.** With the line deleted, doctor prints `FAIL  uv pin: pyproject.toml [tool.uv] needs an
exact required-version = "==X.Y.Z" pin, equal to setup-uv's version: in
.github/workflows/ci.yml; found no required-version line`. With `">=0.12.16"`, the same line
ends `found >=0.12.16`. Both runs end `doctor: problems found` with make exit 2. Reverted
each time.

**AC 7.** `grep -c '0\.12\.16' scripts/doctor.sh` gives `0`.

**AC 8.** `make imports` gives `Analyzed 38 files, 46 dependencies.` and then
`Contracts: 17 kept, 0 broken.`, exit 0. The `find … | wc -l` count is also `38`.

**AC 9.** With `apps/api/src/aibos_api/core/probe.py` holding `import aibos_workers`, `make
imports` fails (make `Error 1`):
```
Analyzed 39 files, 47 dependencies.
...
simulation may import only identity, audit, brain, snapshots, receptionist (overview §3) KEPT
aibos_api does not import aibos_workers (ADR-001) BROKEN
a module whose name starts with _ is imported only from inside its parent package KEPT

Contracts: 16 kept, 1 broken.
...
aibos_api is not allowed to import aibos_workers:

-   aibos_api.core.probe -> aibos_workers (l.1)
```
The other 16 contracts all read `KEPT`. After deleting the file: `Analyzed 38 files, 46
dependencies.` and `Contracts: 17 kept, 0 broken.`

**AC 10.** `uv run --locked --all-packages pytest apps/api/tests/test_import_boundaries.py -q`
gives `54 passed in 7.20s`. Before the `pyproject.toml` change, the same file gave
`18 failed, 36 passed`: the tests were written first.

**AC 11.**
- With the `api-not-workers` block deleted:
  ```
  E         Left contains one more item: "contract 'api-not-workers' is missing"
  FAILED apps/api/tests/test_import_boundaries.py::test_config_matches_the_overview_table
  14 failed, 40 passed
  ```
  Reverted.
- With `root_package = "aibos_api"` restored:
  ```
  E         Left contains 2 more items, first extra item: "unexpected [tool.importlinter] options: ['root_package']"
  FAILED apps/api/tests/test_import_boundaries.py::test_config_matches_the_overview_table
  ```
  The second item is the `root_packages must be …` line. `make imports` stops with
  `The top level configuration must have include_external_packages=True when there are external
  forbidden modules.` and make `Error 1`. Reverted.

**AC 12.** `time make secrets-guard`:
```
ok   full clone: make secrets exited 0 and ran gitleaks once
ok   shallow clone: make secrets exited 2, said the clone is shallow, gitleaks not run
ok   not a repository: make secrets exited 2, could not confirm the history, gitleaks not run
secrets-guard: pass
make secrets-guard  0.12s user 0.14s system 37% cpu 0.689 total
```

**AC 13.** Each mutation was made in the working-tree `Makefile`, then the file was restored
from a copy.
- a. Shallow branch, `exit 1` → `true`. Exit 2:
  ```
  FAIL shallow clone: make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
         | secrets: this clone is shallow, so the history scan would be incomplete; ...
         | gitleaks git --redact --no-banner .
  secrets-guard: fail
  ```
- b. "Could not confirm" branch, `exit 1` → `true`. Exit 2:
  ```
  FAIL not a repository: make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
  secrets-guard: fail
  ```
- c. Both `if … fi` lines deleted. Exit 2, and both negative cases fail:
  ```
  FAIL shallow clone: make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
  FAIL not a repository: the output does not say 'could not confirm a full git history'
         | make[1]: *** [secrets] Error 128
  secrets-guard: fail
  ```
  In the not-a-repository case, the left-over `s=$(git rev-parse …)` line exits 128 by itself.
  So only the message check catches it there.
- d. `gitleaks` → `gitleaks-renamed`. Exit 2:
  ```
  FAIL full clone: make secrets exited 2 (expected 0) and called gitleaks 0 times (expected once; does the recipe still call gitleaks?)
         | make[1]: gitleaks-renamed: No such file or directory
  secrets-guard: fail
  ```

After the reverts, `make secrets-guard` passes again. The only diff in the `Makefile` is this
task's own.

**AC 14.**
- After a run, `ls -d ${TMPDIR}/aibos-secrets-guard.*` finds nothing, and `git status
  --porcelain` showed only the task's own edits.
- Interrupted runs: a driver script waited until the fixture's `.git` existed, then signalled.
  SIGINT gave `temp dir present before INT: 1`, `script exit after INT: 130`, `temp dirs left: 0`.
  SIGTERM gave exit 143 and `temp dirs left: 0`.
- `grep -nE 'https?://|git@|curl|wget' scripts/check-secrets-guard.sh` prints nothing (exit 1).

**AC 15.** In the same `make verify` run, the `secrets` stage after `secrets-guard` prints
`INF 72 commits scanned.` and `INF no leaks found`.

**AC 16.** Not done. The branch is not pushed, so there is no CI run yet. The verifier adds the
run URL.

**AC 17.**
- `make help` lists `tenant-isolation`.
- `grep -n -A2 '^tenant-isolation:' Makefile` shows the target at line 109, followed by
  `$(UV_RUN) mypy tests/tenant-isolation` and `$(UV_RUN) pytest tests/tenant-isolation -rs`.
- Line 108 is `.PHONY: tenant-isolation`.
- `make tenant-isolation` gives `107 passed, 1 warning` with no skips, exit 0.
- With `DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:1/postgres`, it exits 2 with
  `integration: cannot reach Postgres at 127.0.0.1:1 (OperationalError). Run make up (the stack
  must be running).` It does not skip.

**AC 18.** `scripts/verify.sh` runs `run_stage integration`, then `run_stage tenant-isolation`,
then `run_stage contract-check`. `grep -c 'run_command_stage\|tenant_isolation' scripts/verify.sh`
gives `0`.

**AC 19.** With the untracked probe (see deviation 1), `make verify` shows `== tenant-isolation ==`,
then `1 failed, 107 passed, 1 warning`, then `RESULT: fail at tenant-isolation`. The probe was deleted at once.
`git status --porcelain tests/` was empty.

**AC 20.** See the `make verify` output below.

**AC 21.** The `git grep … -- ':!tasks/'` prints only
`HANDOFF.md:250:  - Stage runs through \`run_command_stage\` …`, which is the orchestrator's line.

**AC 22.** `git diff --name-only origin/main...HEAD` lists:
- `.claude/skills/verify/SKILL.md`, `CLAUDE.md`, `Makefile`, `README.md`;
- `apps/api/README.md`, `apps/api/tests/test_import_boundaries.py`;
- `docs/architecture/overview.md`, `docs/process/testing.md`, `docs/references/README.md`,
  `docs/references/github-actions.md`, `docs/references/import-linter.md`;
- `pyproject.toml`, `scripts/check-secrets-guard.sh`, `scripts/doctor.sh`, `scripts/verify.sh`;
- `tasks/T023-tooling-gate.md`.

All are in "Files likely touched". Nothing is under `tests/`, `supabase/`, `apps/web/`,
`apps/workers/`, `apps/api/src/`, `.github/` or `scripts/stack.sh`.

### `make verify` output
Run on 2026-11-29 at HEAD a5ab2bd, with a clean tree, Node 24, the stack up and `CI` unset. It took
3 min 11 s. Trimmed by whole lines:
```
$ make verify
== doctor ==
doctor: all required tools present
== lint ==
All checks passed!
== typecheck ==
== imports ==
Analyzed 38 files, 46 dependencies.
Contracts: 17 kept, 0 broken.
== test ==
================== 756 passed, 1 warning in 61.60s (0:01:01) ===================
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:       Tests  12 passed (12)
apps/web test:       Tests  501 passed (501)
== secrets-guard ==
ok   full clone: make secrets exited 0 and ran gitleaks once
ok   shallow clone: make secrets exited 2, said the clone is shallow, gitleaks not run
ok   not a repository: make secrets exited 2, could not confirm the history, gitleaks not run
secrets-guard: pass
== secrets ==
5:01PM INF 72 commits scanned.
5:01PM INF no leaks found
== integration ==
============= 428 passed, 1 skipped, 1 warning in 86.76s (0:01:26) =============
== tenant-isolation ==
======================= 107 passed, 1 warning in 22.20s ========================
== contract-check ==
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```

### Not done / open questions
- **AC 16 (CI) is not verified.** Nothing is pushed. The `== secrets-guard ==` lines on
  `ubuntu-24.04` still need to be read from the pull request's `verify` run.
- **One test in the integration stage is skipped.** That stage reports `1 skipped`. The skip
  comes from existing `tests/integration` code (`pytest.skip` calls in `test_queue_schema.py`,
  `test_businesses.py` and `test_identity.py`). This task does not touch that code, and the
  `integration` target has no `-rs`, so I did not find out which test was skipped. It is not the
  `SKIP` stage line AC 20 talks about, but the verifier may want to confirm that it is expected.
- **The brief's Open question 1 stands for the owner.** After a `brew upgrade` to uv 0.13.x,
  every uv-based target fails until uv 0.12.16 is installed again with the standalone installer,
  or a task bumps the pin. The doctor's FAIL line names both fixes.
- **Q3 is deferred (proposed follow-up, tags none).** The suggested row: "Script the doctor's
  uv-pin cases (AC 4 to 6) like `make secrets-guard`". It would use a `uv` shim on PATH and a
  fixture dir with its own `pyproject.toml`; the doctor reads `pyproject.toml` from cwd. Until
  then those cases are proved only by the pasted runs, here and in the fix pass. uv still
  enforces `required-version` itself on every `uv run`. So a doctor regression loses the
  diagnosis, not the pin. S6, R4, Q4 and Q5 are deferred too, as the orchestrator said.

### Fix pass (after the review panel, at 2408843)
Six commits, run on 2026-11-29 with Node 24, the stack up and `CI` unset:

| Commit | Findings |
|---|---|
| 1476a6e | Q1, R1, S1, S2, S4, and S5 (a note, taken because it is one line): `scripts/check-secrets-guard.sh` |
| 0ab4a5b | R2, S3: `scripts/doctor.sh` |
| faaf97f | R3: `docs/references/import-linter.md`; R5: `README.md` |
| d43f9d3 | Q2: `apps/api/tests/test_import_boundaries.py` |
| 04c0135 | Q1 follow-on: `docs/process/testing.md` stage 5 now names the new case |

**Q1, the "git cannot answer" case (AC 13e).**
- A second fake, `git`, goes first on PATH for this case only. It answers
  `rev-parse --is-shallow-repository` in one of two ways. Mode `echo` prints the option back and
  exits 0, as git older than 2.15 does. Mode `fail` prints nothing and exits 128. Every other
  call goes to the real git.
- The case runs in the full fixture, which case 1 scans. If the fake were not the git the recipe
  calls, the real git would answer `false` and gitleaks would run. So the case cannot pass
  vacuously.
- `make secrets-guard` now prints five `ok` lines. AC 12 said three; there are now two more.
- Before the fix, the mutation `elif [ "$$s" != "false" ]` → `elif [ -z "$$s" ]` passed. All
  three old `ok` lines printed, then `secrets-guard: pass`, exit 0.
- After the fix, the same mutation fails:
  ```
  ok   full clone: make secrets exited 0 and ran gitleaks once
  ok   shallow clone: make secrets exited 2, said 'this clone is shallow', gitleaks not run
  ok   not a repository: make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
  FAIL git cannot answer (older than 2.15, prints the option back): make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
  ok   git cannot answer (fails with no output): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
  secrets-guard: fail
  ```
- Re-run of mutations a to d with the new script:
  - a fails the shallow case only;
  - b fails not-a-repository and both git-cannot-answer cases;
  - c fails all four negative cases;
  - d fails the full-clone control only.
- After the reverts, `git diff --stat -- Makefile` is empty.
- The unmutated script passes in 1.0 s under `sh` and also under `dash`, CI's `/bin/sh`: 5 `ok`
  lines, then `secrets-guard: pass`.
- `grep -nE 'https?://|git@|curl|wget' scripts/check-secrets-guard.sh` still prints nothing.

**R1.** The script runs `unset CDPATH` first. `CDPATH=.:/tmp MAKE=make dash
scripts/check-secrets-guard.sh` gives `secrets-guard: pass`, and so does the same under `bash`.
Before the fix, the reviewer saw `FAIL full clone`. No other relative `cd` was added in this diff.
`doctor.sh` and `verify.sh` have none.

**R2.** The Python check is now also skipped, with a note, when the pin is not an exact `==X.Y.Z`.
The reviewer's repro used a scratch dir with `required-version = ">=0.13"`. There,
`dash scripts/doctor.sh` gives `FAIL  uv pin: … found >=0.13`, then
`note  uv … (not compared: no exact pin…)`, then
`note  python      not checked: no exact uv pin (see the uv pin FAIL line)`. There is no
`Python 3.12 not found` line. `==0.12` gives the same three lines.

**S1.** `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT` and `GIT_CONFIG` are now unset. Once the
count is unset, git ignores the `GIT_CONFIG_KEY_n`/`VALUE_n` pairs; the comment now says exactly
that.
- `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=commit.gpgsign GIT_CONFIG_VALUE_0=true` gives
  `secrets-guard: pass`. Before the fix it gave `FAIL setup`.
- `GIT_CONFIG_PARAMETERS="'core.fsmonitor'='touch <scratch>/FSMONITOR_RAN; false'"` gives
  `secrets-guard: pass`, and the marker file does not exist.

**S2.** `trap 'exit 129' HUP` was added. The interrupt driver printed
`temp dir present before HUP: 1`, `script exit after HUP: 129` and `temp dirs left: 0`.

**S4.** Both fakes are written from quoted heredocs. They read `AIBOS_GUARD_CALLS`,
`AIBOS_GUARD_REAL_GIT` and `AIBOS_GUARD_GIT_MODE` from the environment, so no path is pasted
into them. A run with `TMPDIR` set to a dir named `td"q$(touch <scratch>/INJECTED)` gives
`secrets-guard: pass`. `INJECTED` does not exist, and the dir is empty afterwards.

**S5.** The physical path goes into a new variable, `tmp_physical`, with `|| exit 1`. If that
step fails, `$tmp` still holds the mktemp path, so the EXIT trap still removes it.

**S3.** The printed hint is now
`curl --proto '=https' --tlsv1.2 -LsSf https://astral.sh/uv/0.12.16/install.sh | sh`. This
covers both the mismatch line, shown below with the shim on PATH, and "uv not found". The
checksum-verified alternative was not added. The finding listed it as optional hardening, and
the orchestrator asked only for the flags.
```
  FAIL  uv 0.12.16 is required (the pin in pyproject.toml, same as CI), found 0.12.16.1. Fix: curl --proto '=https' --tlsv1.2 -LsSf https://astral.sh/uv/0.12.16/install.sh | sh (a Homebrew uv cannot be moved back …), or bump the pin …
  note  python      not checked: uv is not at the pinned version (see the uv FAIL line)
```
The scratch shim now answers `0.12.16.1`; a reviewer had edited it. That also shows the
comparison is an exact match. `make doctor` without the shim still gives
`ok    uv          0.12.16, matches the pin`. `grep -c '0\.12\.16' scripts/doctor.sh` gives `0`.

**R3.** The "With no config argument …" bullet is back as the last item of "Contract types
used here", above `## Two root packages (T023)`. In `git diff origin/main` it is now an
unchanged context line.

**R5.** `README.md` "Running it" now says uv must be exactly the version pinned by
`required-version`. It says `make doctor` prints the installer command, and that Homebrew
installs the latest uv, which fails the pin.

**Q2.** The new `test_gate_runs_secrets_guard_and_tenant_isolation_in_place` sits next to
`test_gate_runs_imports_between_typecheck_and_test`. It checks the stage order in `verify.sh`:
- `secrets-guard` appears once and directly before `secrets`;
- `tenant-isolation` appears once, between `integration` and `contract-check`.

It also checks both make recipes: `secrets-guard` runs `sh scripts/check-secrets-guard.sh`, and
`tenant-isolation` runs exactly its two `$(UV_RUN)` lines. Three mutations of `verify.sh`, each
reverted, all fail it:
- `run_stage secrets-guard` deleted gives `assert 0 == 1`;
- `secrets-guard` moved after `secrets` gives `assert (6 + 1) == 5`;
- `run_stage tenant-isolation` deleted gives `assert 0 == 1`.

The test file now has `55 passed`.

**`make verify` after the fix pass.** At HEAD 04c0135, with a clean tree, Node 24, the stack up and `CI`
unset. Trimmed by whole lines:
```
$ make verify
== doctor ==
doctor: all required tools present
== lint ==
All checks passed!
== typecheck ==
== imports ==
Analyzed 38 files, 46 dependencies.
Contracts: 17 kept, 0 broken.
== test ==
================== 757 passed, 1 warning in 60.85s (0:01:00) ===================
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:       Tests  12 passed (12)
apps/web test:       Tests  501 passed (501)
== secrets-guard ==
ok   full clone: make secrets exited 0 and ran gitleaks once
ok   shallow clone: make secrets exited 2, said 'this clone is shallow', gitleaks not run
ok   not a repository: make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
ok   git cannot answer (older than 2.15, prints the option back): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
ok   git cannot answer (fails with no output): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
secrets-guard: pass
== secrets ==
5:17PM INF 90 commits scanned.
5:17PM INF no leaks found
== integration ==
============= 428 passed, 1 skipped, 1 warning in 75.63s (0:01:15) =============
== tenant-isolation ==
======================= 107 passed, 1 warning in 20.81s ========================
== contract-check ==
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```
The integration stage still reports `1 skipped`, the same pre-existing skip as before (see Not
done). AC 16, the CI run, is still open: the branch is not pushed.

---

## Review — written by the review panel (one round)

### Code — `reviewer`

Reviewed `git diff origin/main...4cab2ad` against the brief (Parts A to D, AC 1 to 22), overview
§3 and §6, and ADR-001. No blocker, no major. 3 minor, 2 notes. I did not repeat the security
and QA findings below (S1 `GIT_CONFIG_PARAMETERS`, S2 SIGHUP, Q1 old-git case, Q5 the quoting in
the doctor's `sed`). I agree with them.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | minor | `scripts/check-secrets-guard.sh:14` | `repo=$(cd "$(dirname "$0")/.." && pwd -P)`. `dirname "$0"` is the relative `scripts`, because the Makefile calls `sh scripts/check-secrets-guard.sh`. So `cd` looks it up through `CDPATH`, and when a `CDPATH` entry is used, `cd` prints the new directory to stdout. `$repo` then holds two lines, `-f "$makefile"` names a file that does not exist, and the gate goes red for a reason unrelated to the guard. It fails closed, but anyone who exports `CDPATH` (a common bashrc line) cannot pass `make verify`. | `CDPATH=.:/tmp MAKE=make dash scripts/check-secrets-guard.sh` (the same under `bash`) gives `FAIL full clone: make secrets exited 2 …` and `make: /Users/…/t023-tooling-gate-14dbf2⏎/Users/…/Makefile: No such file or directory`. Fix: `CDPATH= cd -- …`, or `unset CDPATH` at the top. |
| R2 | minor | `scripts/doctor.sh:67-86` | The brief says the Python check is skipped with a note when uv refuses to run, so that no misleading Python FAIL appears. The skip covers only the "exact pin, wrong uv" branch. With a loose pin that the running uv does not meet (or a two-part `==0.12`), `uv_wrong` stays 0. Then `uv python find` runs, uv refuses it, and the doctor prints a second, wrong FAIL. The same false cause AC 5 was written to stop. | In a scratch dir with `[project] name="x" version="0"` and `[tool.uv] required-version = ">=0.13"`, `dash <repo>/scripts/doctor.sh` prints the correct `FAIL  uv pin: … found >=0.13`. It also prints `FAIL  Python 3.12 not found by uv. Install: uv python install 3.12`, which is false. Fix: skip the Python check whenever `UV_PIN_VERSION` is empty too (the uv line is already a `note` there). |
| R3 | minor | `docs/references/import-linter.md:38-53` | The new `## Two root packages (T023)` heading went in above the last bullet of the previous section. The bullet "With no config argument, it reads `setup.cfg`, `.importlinter` or `pyproject.toml` …" now sits under "Two root packages", where it does not belong. The doc says something the brief did not intend. | `sed -n 36,53p docs/references/import-linter.md`: the config-file bullet is the last item under the T023 heading. Fix: move the bullet back above the heading. |
| R4 | note | `scripts/doctor.sh:11` | The `sed` takes the first `required-version` line anywhere in the root `pyproject.toml`, in any table, not just the one under `[tool.uv]`. Nothing else uses that key today. A later `[tool.<x>] required-version = "==…"` placed above `[tool.uv]` would be read as the uv pin. | A scratch `pyproject.toml` with `[tool.x] required-version = ">=1"` and then `[tool.uv] required-version = "==0.12.16"`: the doctor prints `FAIL uv pin: … found >=1`. It fails closed, so this is a note only. |
| R5 | note | `README.md:52` | "Needs `uv`, Node 24 …": this line does not say uv must be the pinned version. Line 58 does say it ("`make doctor` fails unless uv is exactly the version pinned"), so this is not wrong. But someone who reads only line 52 will still `brew install uv` and get 0.13.x. The brief listed only lines 56 and 58, so this line is outside the brief. | — |

**What I checked and found sound** (run myself in this worktree, Node 20 in my shell, so only the
doctor's Node and pnpm lines failed. They are unrelated to this task):
- **Part A.**
  - `uv lock --check` passes, and `git diff origin/main...4cab2ad -- uv.lock` is empty.
  - `grep -c '0\.12\.16' scripts/doctor.sh` prints `0`.
  - Under `dash`, the doctor prints `ok uv 0.12.16, matches the pin in pyproject.toml`.
  - With a `uv 0.11.0 (shim)` first on PATH, it prints one uv FAIL (the pinned installer URL, the Homebrew note, bump both), then `note python not checked`, then `doctor: problems found`, exit 1.
  - With `'==0.12.16'`, `==0.12` or `>=…`, it prints the "exact `==X.Y.Z`" FAIL.
- **Part B.**
  - `make imports` gives `Contracts: 17 kept, 0 broken.`
  - `pytest apps/api/tests/test_import_boundaries.py -q` gives `54 passed`.
  - The worker cases cannot pass vacuously: the probe lives only in the PYTHONPATH copy, and `files` and `dependencies` are compared against both copies.
  - `allow_indirect_imports` is left at its default. With two roots, every chain out of `aibos_api` reaches `aibos_workers` on a direct edge, so the setting changes nothing at runtime. The parity test pins it.
  - No file under `apps/workers` or `apps/api/src` changed.
- **Part C.**
  - `make secrets-guard` passes in 0.8 s. It also passes under `dash`, `/bin/sh` and `bash` directly.
  - SIGINT and SIGTERM (sent with SIGINT not ignored) give exit 130 and 143, and no dir is left, under all three shells.
  - Mutations a, b and d, run on scratch copies of the `Makefile` and the script, each give the expected `FAIL` line and `secrets-guard: fail`.
  - The shim's PATH is set only for the child `make` inside `$(…)`. `verify.sh` runs `secrets` as its own process.
  - `MAKEFLAGS=` is cleared for the child, and `-f` points at the working-tree `Makefile`.
  - The `secrets` recipe is unchanged.
  - The `grep` for URLs and network commands prints nothing.
  - The script uses no `sed -i`, `mktemp --tmpdir` or `readlink -f`. `GIT_CEILING_DIRECTORIES` is set on the `pwd -P` path.
- **Part D.**
  - `grep -n -A2 '^tenant-isolation:' Makefile` shows the two `UV_RUN` lines. The target has its own `.PHONY` line.
  - `make tenant-isolation` gives `107 passed`.
  - With `DATABASE_URL=…@127.0.0.1:1/…`, it gives `Run make up …` and make exits 2. It never skips.
  - `verify.sh` has no `run_command_stage` or `tenant_isolation`, and the stage order matches AC 20.
  - `make help` under GNU Make 3.81 lists `secrets-guard` and `tenant-isolation`, and the 18-character column fits.
- **Docs and scope.**
  - The AC 21 `git grep` finds only `HANDOFF.md` lines.
  - `git diff --name-only` holds only files from "Files likely touched", with no new dependency or env var.
  - `origin/main` has moved by one docs-only commit (#45), and `git merge-tree` against it is clean.
  - No invariant in overview §6 is touched. The module-boundary one is made stronger.
- **Not checked by me:** AC 16 (the CI run on `ubuntu-24.04`; the branch is not pushed) and a full `make verify` (mutation c, AC 19 and AC 20 are left to the verifier).

Verdict: **ready for verification** from the code side. R1 to R3 are small fixes the builder should take in this pull request. None of them blocks the merge. The panel's overall verdict still depends on QA's Q1.

### Security — security-reviewer

Reviewed `git diff origin/main...4cab2ad`. Focus: the secret-scan gate, the new import contract and
the uv pin and doctor change. No blocker, no major.

| # | Severity | Where | Attack or scenario | Fix direction |
|---|---|---|---|---|
| S1 | minor | `scripts/check-secrets-guard.sh:27-31` | The comment says "no outer git environment can redirect them", but `GIT_CONFIG_PARAMETERS` and `GIT_CONFIG_COUNT`/`GIT_CONFIG_KEY_n`/`GIT_CONFIG_VALUE_n` are still inherited, and they beat `GIT_CONFIG_GLOBAL=/dev/null`. Proved: `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=commit.gpgsign GIT_CONFIG_VALUE_0=true sh scripts/check-secrets-guard.sh` gives `FAIL setup: could not build the fixture repository`. `GIT_CONFIG_PARAMETERS="'core.fsmonitor'='touch …/FSMONITOR_RAN; false'"` runs the command and the check still passes. Only the caller's own environment can do this, so it is not a trust-boundary break. But the brief's promise ("no user hook, signing or identity setting can then touch the fixtures") is not kept. | Add `GIT_CONFIG_PARAMETERS GIT_CONFIG_COUNT GIT_CONFIG` to the `unset` list (once `GIT_CONFIG_COUNT` is unset, the `KEY_n`/`VALUE_n` pairs are ignored). |
| S2 | minor | `scripts/check-secrets-guard.sh:23-25` | INT and TERM clean up: tested under `dash` and `bash` with job control, exit 130 and 143, no dir left. **SIGHUP is not trapped.** A closed terminal or a dropped ssh session leaves `aibos-secrets-guard.*` (with its `shim/gitleaks`) under `$TMPDIR`. Proved: `kill -HUP` gives exit 129 and the dir is still there. It is harmless, because the dir is on no PATH and holds no secret, but AC14's "leaves nothing behind" holds only for INT and TERM. | `trap 'exit 129' HUP` (maybe also `QUIT`). |
| S3 | minor | `scripts/doctor.sh:16-17`, used at `:42` and `:73` | The hint `curl -LsSf https://astral.sh/uv/<pin>/install.sh \| sh` is only printed, never run. Its version is checked against `^[0-9]+[.][0-9]+[.][0-9]+$` before it goes into the string, so `pyproject.toml` cannot inject a command into it (read and confirmed). It is the vendor's documented, versioned installer over HTTPS. But it tells the owner to pipe remote code to `sh` with no checksum step. CI's uv (`require-checksums: true`) and gitleaks (`sha256sum -c`) are both checksum-checked, so the laptop path is the one weaker link. `-L` with no `--proto` also lets a redirect leave HTTPS. | Acceptable as a hint. To harden it, print `curl --proto '=https' --tlsv1.2 -LsSf …`, and add the checked alternative: download the release archive and its `.sha256` from the GitHub release, then `shasum -a 256 -c`. |
| S4 | note | `scripts/check-secrets-guard.sh:35-39` | The heredoc writes `$calls` (which comes from `$TMPDIR`) into the shim inside double quotes, unescaped. A `$TMPDIR` that contains `"` breaks the shim (proved: `FAIL full clone … unexpected EOF`). One that contains `$(…)` would run that text whenever the shim runs. Only the caller controls `TMPDIR`, and the failure is closed (the positive control fails). | Use a quoted heredoc (`<<'EOF'`). The shim can find its log from `"$(dirname "$0")/../gitleaks-calls"`, or take the path from an exported variable. |
| S5 | note | `scripts/check-secrets-guard.sh:22` | `tmp=$(cd "$tmp" && pwd -P)` has no failure branch. If it ever failed, `tmp` would be empty, and the fixtures would go to `/shim`, `/full`, … . The trap's `rm -rf ""` is then a no-op, so nothing wrong is ever deleted, but the mktemp dir would leak. In practice this cannot happen, because mktemp has just made the dir. | `\|\| exit 1` after it, like the mktemp line. |
| S6 | note | `pyproject.toml` `api-not-workers` contract | It is a sound static boundary: `make imports` gives `Analyzed 38 files … Contracts: 17 kept, 0 broken`, and indirect imports stay forbidden. It is not a security control. `importlib.import_module("aibos_workers")` and the test files are not analysed (documented in the pyproject comment). The worker can still import any non-`_` `aibos_api` module, `aibos_api.app` included. | No change needed now. The planner's optional follow-up contract ("`aibos_workers` does not import `aibos_api.app`") is worth having. |

**What I tested, and found sound:**
- **The fake gitleaks cannot stand in for the real scan.**
  - `PATH="$tmp/shim:$PATH"` is set only in the environment of the child `make` inside the `$(…)` (line 58), and it is never exported.
  - `verify.sh` runs `secrets-guard` and `secrets` as separate `make` processes.
  - The shim's dir is deleted on exit.
  - Run in sequence, `make secrets-guard` and then `make secrets` printed `INF 79 commits scanned.` and `INF no leaks found` from the real `/opt/homebrew/bin/gitleaks`.
  - CI's docs-only path runs `make secrets` alone and never touches the guard.
- **The real `secrets` recipe is unchanged.** The `Makefile` diff adds only the comment, the `secrets-guard` target and `tenant-isolation`. Lines 56-60 are byte-identical to `origin/main`.
- **MAKEFLAGS.** `MAKEFLAGS=in make secrets-guard` still runs every case and passes: the recipe line holds `$(MAKE)`, and the script clears `MAKEFLAGS` for its child. Outer `-i`/`-k`/`-n` cannot reach the fixture runs.
- **cwd and Makefile.** `-f` is the absolute `$repo/Makefile`, resolved from `$0` with `pwd -P`. `-C` points at the fixture. The Makefile has no `include` or `$(shell)` that the fixture's cwd could affect.
- **Fail-closed.** A missing shim, a shim that cannot run, or a broken heredoc all make the positive control fail (0 calls recorded). They never make a negative case pass.
- **Temp dir and cleanup.**
  - `rm -rf "$tmp"` only ever gets the mktemp result (or the empty string, see S5). The trap is set only after mktemp succeeded, and nothing reassigns `tmp`.
  - The macOS `/var` to `/private/var` symlink is resolved, so `GIT_CEILING_DIRECTORIES` works.
  - No dir was left after normal runs, or after INT or TERM.
- **uv pin.** `required-version = "==0.12.16"` is an exact pin, the same as CI, and `uv.lock` is unchanged. A toolchain pin is a small supply-chain gain.

Verdict: **ready**. S1 to S3 are cheap hardening the builder may take in this pull request. None of them blocks the merge.

### Tests — qa-reviewer

Reviewed `git diff origin/main...4cab2ad` against the brief's ACs and Test plan and `docs/process/testing.md`.
1 major, 2 minor, 4 notes.

| # | Severity | Where | What is missing or weak | Input that slips through |
|---|---|---|---|---|
| Q1 | major | `scripts/check-secrets-guard.sh:102-117` (the case for `Makefile:59`) | The "not a repository" case only makes `git rev-parse --is-shallow-repository` print **nothing**. The guard fails closed because it is an allowlist (`!= "false"`), and none of the three cases tells that apart from a denylist. The guard's own message names "git failed or is older than 2.15" (T021 QA 4: old git prints the option back), and no case covers it. **Proved on a scratch copy** of `Makefile` and the script: with `elif [ "$$s" != "false" ]` changed to `elif [ -z "$$s" ]`, the script prints all three `ok` lines and `secrets-guard: pass`, exit 0. Then, in a repo, with a PATH `git` shim that answers `rev-parse` with `--is-shallow-repository`, the mutated `make secrets` runs gitleaks and exits 0. The unmutated recipe refuses correctly. | That "simplification" of the guard (`-z` in place of `!= "false"`), on a laptop or runner whose git prints anything other than `true` or `false`. The scan then runs on a history nobody confirmed. Fix direction: add a fourth case, "git cannot answer". Use a `git` shim on the child's PATH (it answers `rev-parse` with `--is-shallow-repository` and execs the real git otherwise). Assert a non-zero exit, the `could not confirm` message and no gitleaks call. |
| Q2 | minor | `scripts/verify.sh:26` and `:29` | Nothing automated pins the new wiring. The repo already has the pattern: `test_gate_runs_imports_between_typecheck_and_test` (`apps/api/tests/test_import_boundaries.py:364`) parses `^run_stage (\S+)$` and asserts the order. Nothing asserts that `secrets-guard` comes right before `secrets`, or that `tenant-isolation` sits between `integration` and `contract-check`. AC 18 and AC 20 are one-time greps and pastes. | Delete `run_stage secrets-guard` (or move it after `secrets`). `make verify` still ends `RESULT: pass` and every test stays green. The check this task exists for (T021 QA 3) quietly leaves the gate. The same goes for a deleted `run_stage tenant-isolation`. |
| Q3 | minor | `scripts/doctor.sh:8-20, 59-87` | The pin cases (AC 4: wrong uv; AC 5: skipping the Python check; AC 6: missing or loose pin) are proved only by a one-time manual paste. That is the pattern T021 QA 2 and QA 3 flagged, and Part C replaces it for the secrets guard. They can be automated the same way: a `uv` shim on PATH and a fixture dir with its own `pyproject.toml` (the doctor reads `pyproject.toml` from cwd). The risk is lowered because uv enforces `required-version` itself on every `uv run`, so a doctor regression loses the diagnosis, not the pin. | Change `[ "$uv_v" = "$UV_PIN_VERSION" ]` to always true, or drop the `uv_wrong` skip so the misleading Python FAIL comes back. Every check stays green. |
| Q4 | note | `scripts/check-secrets-guard.sh:77-83` | The positive control counts gitleaks calls but ignores their arguments. `gitleaks version`, or `gitleaks dir .` in place of `gitleaks git …`, would pass it. That is outside the guard's job, and the real `secrets` stage shows the real scan. But AC 15 (real `INF … commits scanned`) is checked by eye in the verify output, not asserted. | — |
| Q5 | note | `scripts/doctor.sh:11` | The `sed` matches only an unindented `required-version = "…"` with double quotes. An indented key or single quotes (both valid TOML, both enforced by uv) gives "found no required-version line". It fails closed, but the message is wrong. | — |
| Q6 | note | `apps/api/tests/test_import_boundaries.py` DRIFT "indirect allowed on api-not-workers" | Parity only, and that is enough. With exactly two root packages, any chain out of `aibos_api` enters `aibos_workers` on its first edge, so `allow_indirect_imports` cannot change the runtime result. There is no runtime case to add. | — |
| Q7 | note | AC 16, AC 17 (`127.0.0.1:1`), AC 19 | These are manual gate-wiring proofs. That is acceptable, because automating them would be circular. AC 16 (the CI run on `ubuntu-24.04`, where `/bin/sh` is dash) is still open for the verifier. | — |

**What I checked and found sound:**
- `uv run --locked --all-packages pytest apps/api/tests/test_import_boundaries.py -q` gives `54 passed`. `make imports` gives `Analyzed 38 files, 46 dependencies.` and `Contracts: 17 kept, 0 broken.`, and the `find … | wc -l` count is `38`.
- The worker cases cannot pass vacuously.
  - The private-import probe exists only in the PYTHONPATH copy, so it breaks only if the copy is analysed.
  - The legal worker case asserts files equal to both copies and dependencies equal to baseline + 1.
  - `test_real_tree_keeps_every_contract` now asserts the file count of both real packages.
  - `assert_only_broken` derives `len(ALL_IDS) - 1` and needs a parsed summary, so a lint-imports config error cannot pass as "broken".
  - The parity check compares the exact options of `api-not-workers` and the exact `root_packages` list. The DRIFT harness asserts each anchor occurs exactly once.
- `make secrets-guard`: 3 `ok` lines, `secrets-guard: pass`, 0.71 s.
- Mutations. I ran Q1's on a scratch copy; it survives. The builder ran AC 13 a to d, and they are caught. I reasoned through these without running them, and each is caught: `exit 1` to `exit 0` in a branch (by the exit code); a hard-coded `s=false` (both negative cases fail); a recipe that calls gitleaks by absolute path (the positive control fails).
- The script under `dash` (CI's `/bin/sh`) passes. SIGINT gives 130 and SIGTERM gives 143, with no `aibos-secrets-guard.*` dir left under a private `TMPDIR`.
- The doctor with a `uv` shim:
  - `0.11.0` gives the FAIL line and the Python `note`;
  - `0.12.16.1` also fails, so the comparison is an exact string match, not a prefix.
- `make tenant-isolation` cannot pass empty. pytest exits 5 when it collects nothing and 4 when the path is missing. A renamed target makes `run_stage` fail with "No rule".

Verdict: **changes needed** (Q1). Q2 and Q3 are cheap, and the builder may take them in this pull request.

---

### Fix pass — checked by the orchestrator

One fix pass by the builder (2408843..d357254). The orchestrator read the diff against each
finding below. The orchestrator also re-ran Q1's mutation on the working-tree `Makefile`
(`!= "false"` → `-z`). `make secrets-guard` then exits 2 with
`FAIL git cannot answer (older than 2.15, prints the option back): make secrets exited 0 … called gitleaks 1 times`.
After the revert it prints `secrets-guard: pass`.

| # | Result |
|---|---|
| Q1 (major) | fixed in 1476a6e: a new "git cannot answer" case with a fake `git` in two modes, `echo` and `fail`. It catches the `-z` mutation. |
| Q2 | fixed in d43f9d3: a test pins `secrets-guard` → `secrets` and `integration` → `tenant-isolation` → `contract-check`, and checks both recipes. |
| Q3 | deferred: a proposed follow-up row (Outcome draft). Risk is lower because uv enforces `required-version` itself. |
| Q4, Q5, Q6, Q7 | notes, no change. Q7's AC 16 is covered by the PR's CI run. |
| R1 | fixed in 1476a6e: `unset CDPATH`. |
| R2 | fixed in 0ab4a5b: the Python check is also skipped when there is no exact pin. |
| R3 | fixed in faaf97f: the bullet is back under its own heading. |
| R4 | note, no change: it fails closed. |
| R5 | fixed in faaf97f: `README.md` names the uv pin. |
| S1 | fixed in 1476a6e: `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_COUNT` and `GIT_CONFIG` are unset, and the comment matches. |
| S2 | fixed in 1476a6e: `trap 'exit 129' HUP`. |
| S3 | fixed in 0ab4a5b: `--proto '=https' --tlsv1.2` added to the printed hint. There is no checksum alternative, and S3 marked that as optional. |
| S4 | fixed in 1476a6e: quoted heredocs, with paths passed through environment variables. |
| S5 | fixed in 1476a6e: `|| exit 1` added, and the physical path is resolved after the trap. |
| S6 | note: the follow-up contract "`aibos_workers` does not import `aibos_api.app`" is proposed in the Outcome draft. |

## Verification — written by `verifier`

Run on 2026-11-29 in this worktree at HEAD 861b973 (same as `origin/task/T023-tooling-gate`), with
Node v24.22.3 (`nvm use`), `CI` unset and the shared stack up (`make status` ends `STACK: up`).
Every mutation below was made in the working tree and reverted with `git checkout -- <file>`;
after each group `git status --porcelain` printed nothing. Output is trimmed by whole lines or
`grep` only. `gitleaks` prints ANSI colour codes; they are stripped in the `secrets` lines.

**Result: 23 of 23 checked criteria pass (AC 1-22 and AC 13e). None failed, none unverified.**

### `make verify` (AC 20, AC 15)
`make verify`, 17:21:55 to 17:24:48, exit 0. `grep -c '^SKIP'` on the log gives `1`.
```
$ make verify
== doctor ==
doctor: all required tools present
== lint ==
All checks passed!
== typecheck ==
== imports ==
Analyzed 38 files, 46 dependencies.
Contracts: 17 kept, 0 broken.
== test ==
================== 757 passed, 1 warning in 63.74s (0:01:03) ===================
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:       Tests  12 passed (12)
apps/web test:       Tests  501 passed (501)
== secrets-guard ==
ok   full clone: make secrets exited 0 and ran gitleaks once
ok   shallow clone: make secrets exited 2, said 'this clone is shallow', gitleaks not run
ok   not a repository: make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
ok   git cannot answer (older than 2.15, prints the option back): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
ok   git cannot answer (fails with no output): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
secrets-guard: pass
== secrets ==
5:23PM INF 96 commits scanned.
5:23PM INF no leaks found
== integration ==
============= 428 passed, 1 skipped, 1 warning in 72.07s (0:01:12) =============
== tenant-isolation ==
======================= 107 passed, 1 warning in 19.01s ========================
== contract-check ==
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```
- AC 20: **pass.** The headers are in the order the AC gives. The only SKIP is LLM replay (T104).
- AC 15: **pass.** The `secrets` stage, right after `secrets-guard`, is the real gitleaks:
  `96 commits scanned` (n > 2) and `no leaks found`.

**The 1 integration skip** (the builder's open question). Read only:
```
$ uv run --locked --all-packages pytest tests/integration -rs -q | grep -E 'SKIPPED|passed'
SKIPPED [1] tests/integration/test_identity.py:125: JWT_SECRET is not in the environment or .env (make up does not write it; `supabase status -o env` prints it), so the stack's real secret is unknown
428 passed, 1 skipped, 1 warning in 76.26s (0:01:16)
```
It is `test_identity_an_hs256_token_signed_with_the_stacks_real_jwt_secret_is_refused`. It predates
this task: `git log -1 -- tests/integration/test_identity.py` gives c4f0380 (T030, #27,
2026-11-28), which is also the latest commit on `origin/main` for that file, and this branch does
not touch `tests/`. CI shows the same `428 passed, 1 skipped`.

### Part A — uv pin
**AC 1: pass.**
```
$ grep -n 'required-version\|version: "0.12' pyproject.toml .github/workflows/ci.yml
pyproject.toml:23:required-version = "==0.12.16"
.github/workflows/ci.yml:72:          version: "0.12.16"
$ uv lock --check; echo "exit=$?"
Resolved 64 packages in 3ms
exit=0
$ git diff origin/main -- uv.lock | wc -l
       0
```
**AC 2: pass.** With the pin edited to `==0.0.1`:
```
$ uv run --locked --all-packages python -c pass; echo "exit=$?"
error: Required uv version `==0.0.1` does not match the running version `0.12.16`
exit=2
```
Reverted.

**AC 3: pass.**
```
$ make doctor | grep -E ' uv |python|doctor:'
  ok    uv          0.12.16, matches the pin in pyproject.toml (uv 0.12.16 (Homebrew 2026-09-17 aarch64-apple-darwin))
  ok    python      Python 3.12.14 (/Users/giladmeidan/ai_recepcionist/.claude/worktrees/t023-tooling-gate-14dbf2/.venv/bin/python)
doctor: all required tools present
exit=0
```
**AC 4: pass.** The shim, in the verifier's scratch dir and first on PATH:
```
#!/bin/sh
if [ "$1" = "--version" ]; then echo "uv 0.11.0 (shim)"; exit 0; fi
exec /opt/homebrew/bin/uv "$@"
```
```
$ PATH=<shim>:$PATH make doctor | grep -E 'FAIL|note|doctor:'
  FAIL  uv 0.12.16 is required (the pin in pyproject.toml, same as CI), found 0.11.0. Fix: curl --proto '=https' --tlsv1.2 -LsSf https://astral.sh/uv/0.12.16/install.sh | sh (a Homebrew uv cannot be moved back to an older version: run brew uninstall uv first), or bump the pin in pyproject.toml and .github/workflows/ci.yml together, in a task
  note  python      not checked: uv is not at the pinned version (see the uv FAIL line)
doctor: problems found (see FAIL lines above)
make-doctor-exit=2
```
There is one FAIL line. It names 0.12.16, 0.11.0 and the pinned installer URL.

**AC 5: pass.** With the pin set to `==0.0.1`:
```
$ make doctor | grep -E 'FAIL|note|doctor:'
  FAIL  uv 0.0.1 is required (the pin in pyproject.toml, same as CI), found 0.12.16. Fix: curl --proto '=https' --tlsv1.2 -LsSf https://astral.sh/uv/0.0.1/install.sh | sh (a Homebrew uv cannot be moved back to an older version: run brew uninstall uv first), or bump the pin in pyproject.toml and .github/workflows/ci.yml together, in a task
  note  python      not checked: uv is not at the pinned version (see the uv FAIL line)
doctor: problems found (see FAIL lines above)
make-doctor-exit=2
```
There is no Python FAIL line. Reverted.

**AC 6: pass.** First with the `required-version` line deleted (`grep -c '^required-version'`
gives `0`), then with it set to `">=0.12.16"`. Reverted after each.
```
$ make doctor | grep -E 'FAIL|note|doctor:'      # line deleted
  FAIL  uv pin: pyproject.toml [tool.uv] needs an exact required-version = "==X.Y.Z" pin, equal to setup-uv's version: in .github/workflows/ci.yml; found no required-version line
  note  uv          uv 0.12.16 (Homebrew 2026-09-17 aarch64-apple-darwin) (not compared: no exact pin, see the FAIL line)
  note  python      not checked: no exact uv pin (see the uv pin FAIL line)
doctor: problems found (see FAIL lines above)
make-doctor-exit=2
$ make doctor | grep -E 'FAIL|note|doctor:'      # ">=0.12.16"
  FAIL  uv pin: pyproject.toml [tool.uv] needs an exact required-version = "==X.Y.Z" pin, equal to setup-uv's version: in .github/workflows/ci.yml; found >=0.12.16
  note  uv          uv 0.12.16 (Homebrew 2026-09-17 aarch64-apple-darwin) (not compared: no exact pin, see the FAIL line)
  note  python      not checked: no exact uv pin (see the uv pin FAIL line)
doctor: problems found (see FAIL lines above)
make-doctor-exit=2
```
**AC 7: pass.** `grep -c '0\.12\.16' scripts/doctor.sh` gives `0`.

### Part B — worker import boundary
**AC 8: pass.**
```
$ grep -n 'root_package' pyproject.toml
66:root_packages = ["aibos_api", "aibos_workers"]
$ make imports | grep -E 'Analyzed|Contracts:'
Analyzed 38 files, 46 dependencies.
Contracts: 17 kept, 0 broken.
exit=0
$ find apps/api/src/aibos_api apps/workers/src/aibos_workers -name '*.py' -not -path '*/__pycache__/*' | wc -l
      38
```
The `api-not-workers` block in `pyproject.toml` (lines 317-322) matches the brief exactly.

**AC 9: pass.** `echo 'import aibos_workers' > apps/api/src/aibos_api/core/probe.py`:
```
$ make imports; echo "exit=$?"     # grep -E 'Analyzed|KEPT|BROKEN|Contracts:|->|not allowed|Error'
exit=2
Analyzed 39 files, 47 dependencies.
core imports no module and not aibos_api.app KEPT
modules do not import aibos_api.app KEPT
aibos_api and aibos_api.modules __init__ files import no module KEPT
identity imports no other module (overview §3) KEPT
audit imports no other module (overview §3) KEPT
llm imports no other module (overview §3) KEPT
brain may import only identity, audit (overview §3) KEPT
proposals may import only identity, audit, brain (overview §3) KEPT
sources may import only identity, audit, llm, brain, proposals (overview §3) KEPT
onboarding may import only identity, audit, llm, brain, proposals, sources (overview §3) KEPT
snapshots may import only identity, audit, brain (overview §3) KEPT
integrations may import only identity, audit (overview §3) KEPT
tools may import only identity, audit, snapshots, integrations (overview §3) KEPT
receptionist may import only identity, audit, llm, snapshots, tools (overview §3) KEPT
simulation may import only identity, audit, brain, snapshots, receptionist (overview §3) KEPT
aibos_api does not import aibos_workers (ADR-001) BROKEN
a module whose name starts with _ is imported only from inside its parent package KEPT
Contracts: 16 kept, 1 broken.
aibos_api is not allowed to import aibos_workers:
-   aibos_api.core.probe -> aibos_workers (l.1)
make: *** [imports] Error 1
```
`grep -c ' KEPT$'` gives `16`. Then the file was deleted:
```
$ make imports | grep -E 'Analyzed|Contracts:'
Analyzed 38 files, 46 dependencies.
Contracts: 17 kept, 0 broken.
exit=0
```
**AC 10: pass.** `uv run --locked --all-packages pytest apps/api/tests/test_import_boundaries.py -q`
gives `55 passed in 8.17s`. `--collect-only` lists the cases the Test plan asks for:
```
test_parity_check_catches_drift[root option]
test_parity_check_catches_drift[worker root dropped]
test_parity_check_catches_drift[single root_package again]
test_parity_check_catches_drift[api-not-workers removed]
test_parity_check_catches_drift[indirect allowed on api-not-workers]
test_api_importing_the_worker_breaks_only_api_not_workers[import]
test_api_importing_the_worker_breaks_only_api_not_workers[from-import]
test_api_importing_the_worker_breaks_only_api_not_workers[in a function]
test_api_importing_the_worker_breaks_only_api_not_workers[TYPE_CHECKING]
test_module_importing_the_worker_breaks_only_api_not_workers
test_worker_importing_a_private_module_breaks_only_private_modules
test_worker_importing_a_module_service_keeps_every_contract
```
(The lines are trimmed by `grep`; the `apps/api/tests/test_import_boundaries.py::` prefix is cut.)

**AC 11: pass.**
- The `api-not-workers` block (lines 317-323) was deleted:
  ```
  E         Left contains one more item: "contract 'api-not-workers' is missing"
  FAILED apps/api/tests/test_import_boundaries.py::test_config_matches_the_overview_table
  14 failed, 41 passed in 7.69s
  ```
  Reverted.
- `root_packages = [...]` was replaced with `root_package = "aibos_api"`:
  ```
  E         Left contains 2 more items, first extra item: "unexpected [tool.importlinter] options: ['root_package']"
  FAILED apps/api/tests/test_import_boundaries.py::test_config_matches_the_overview_table
  35 failed, 15 passed, 5 errors in 7.20s
  $ make imports
  The top level configuration must have include_external_packages=True when there are external forbidden modules.
  make: *** [imports] Error 1
  make-imports-exit=2
  ```
  Reverted. The 35 failures and 5 errors are expected: the DRIFT and runtime cases depend on the
  `root_packages` anchor, and it is gone.

### Part C — the secrets guard check
**AC 12: pass.** There are now five `ok` lines, the three from the AC and the two added in the fix pass.
```
$ /usr/bin/time -p make secrets-guard
ok   full clone: make secrets exited 0 and ran gitleaks once
ok   shallow clone: make secrets exited 2, said 'this clone is shallow', gitleaks not run
ok   not a repository: make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
ok   git cannot answer (older than 2.15, prints the option back): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
ok   git cannot answer (fails with no output): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
secrets-guard: pass
real 1.04
exit=0
```
**AC 13 a-e: pass.** Each mutation was made with `sed` on the working-tree `Makefile`, then
`make secrets-guard` was run, then `git checkout -- Makefile`.
- **a.** Line 58, the shallow branch: `>&2; exit 1; \` becomes `>&2; true; \`. Exit 2:
  ```
  ok   full clone: make secrets exited 0 and ran gitleaks once
  FAIL shallow clone: make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
         | secrets: this clone is shallow, so the history scan would be incomplete; run: git fetch --unshallow (in CI keep fetch-depth: 0 on actions/checkout)
         | gitleaks git --redact --no-banner .
  ok   not a repository: make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
  ok   git cannot answer (older than 2.15, prints the option back): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
  ok   git cannot answer (fails with no output): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
  secrets-guard: fail
  make: *** [secrets-guard] Error 1
  ```
- **b.** Line 59, the "could not confirm" branch: `>&2; exit 1; fi` becomes `>&2; true; fi`. Exit 2:
  ```
  ok   full clone: make secrets exited 0 and ran gitleaks once
  ok   shallow clone: make secrets exited 2, said 'this clone is shallow', gitleaks not run
  FAIL not a repository: make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
  FAIL git cannot answer (older than 2.15, prints the option back): make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
  FAIL git cannot answer (fails with no output): make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
  secrets-guard: fail
  make: *** [secrets-guard] Error 1
  ```
  (The `|` lines under each FAIL are cut by `grep`.)
- **c.** Lines 58-59 deleted (`sed '58,59d'`). Line 57's trailing `\` now joins `s=…` to the
  `gitleaks` line. Exit 2, and all four negative cases fail:
  ```
  ok   full clone: make secrets exited 0 and ran gitleaks once
  FAIL shallow clone: make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
  FAIL not a repository: make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
  FAIL git cannot answer (older than 2.15, prints the option back): make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
  FAIL git cannot answer (fails with no output): make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
  secrets-guard: fail
  make: *** [secrets-guard] Error 1
  ```
  This differs from the build log's run c, where not-a-repository exited 128. That run removed the
  lines differently, and here gitleaks is reached. Either way, every negative case fails.
- **d.** Line 60: `gitleaks git` becomes `gitleaks-renamed git`. Exit 2:
  ```
  FAIL full clone: make secrets exited 2 (expected 0) and called gitleaks 0 times (expected once; does the recipe still call gitleaks?)
         | gitleaks-renamed git --redact --no-banner .
         | make[1]: gitleaks-renamed: No such file or directory
         | make[1]: *** [secrets] Error 1
  ok   shallow clone: make secrets exited 2, said 'this clone is shallow', gitleaks not run
  ok   not a repository: make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
  ok   git cannot answer (older than 2.15, prints the option back): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
  ok   git cannot answer (fails with no output): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
  secrets-guard: fail
  make: *** [secrets-guard] Error 1
  ```
- **e** (fix pass, QA Q1). Line 59: `elif [ "$$s" != "false" ]` becomes `elif [ -z "$$s" ]`. Exit 2:
  ```
  ok   full clone: make secrets exited 0 and ran gitleaks once
  ok   shallow clone: make secrets exited 2, said 'this clone is shallow', gitleaks not run
  ok   not a repository: make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
  FAIL git cannot answer (older than 2.15, prints the option back): make secrets exited 0 (expected non-zero) and called gitleaks 1 times (expected never)
         | gitleaks git --redact --no-banner .
  ok   git cannot answer (fails with no output): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
  secrets-guard: fail
  make: *** [secrets-guard] Error 1
  ```
- After the reverts, `git diff --stat -- Makefile` printed nothing. `make secrets-guard` ended
  `secrets-guard: pass`, exit 0.

**AC 14: pass.**
- After each run, `ls -d $TMPDIR/aibos-secrets-guard.*` found no match (`0`), and
  `git status --porcelain` printed nothing.
- Interrupted runs. A driver waited for `<tmp>/full/.git` to exist, then sent the signal:
  ```
  INT: temp dir present before signal: 1
  INT: script exit: 130
  INT: temp dirs left: 0
  TERM: temp dir present before signal: 1
  TERM: script exit: 143
  TERM: temp dirs left: 0
  HUP: temp dir present before signal: 1
  HUP: script exit: 129
  HUP: temp dirs left: 0
  ```
  INT was sent under `bash -c 'set -m; …'`. Without job control, a background job ignores SIGINT.
  My first try ran without it: the script ran to the end (exit 0), so that try proved nothing.
- `grep -nE 'https?://|git@|curl|wget' scripts/check-secrets-guard.sh` prints nothing (exit 1).

**AC 15: pass.** See the `make verify` block above.

**AC 16: pass.** The PR's CI run is <https://github.com/giladmeidan/ai_recepcionist/actions/runs/46277931504>.
It ran on `pull_request` at head `861b973cf6cc3f3cfb642610edb8daacba5d93a5`, with conclusion `success`.
```
$ gh pr checks 47
GitGuardian Security Checks	pass	0	https://dashboard.gitguardian.com
verify	pass	3m47s	https://github.com/giladmeidan/ai_recepcionist/actions/runs/46277931504/job/141393318449
$ gh run view 46277931504 --log | grep -E 'Image: |make verify.*(ok    uv |== secrets-guard ==|Z ok   |secrets-guard: pass|SKIP |RESULT:)'
verify	Set up job	2026-11-29T15:21:15.5935644Z Image: ubuntu-24.04
verify	make verify	2026-11-29T15:22:15.4090663Z   ok    uv          0.12.16, matches the pin in pyproject.toml (uv 0.12.16 (x86_64-unknown-linux-gnu))
verify	make verify	2026-11-29T15:23:34.8262016Z == secrets-guard ==
verify	make verify	2026-11-29T15:23:34.8519096Z ok   full clone: make secrets exited 0 and ran gitleaks once
verify	make verify	2026-11-29T15:23:34.8716038Z ok   shallow clone: make secrets exited 2, said 'this clone is shallow', gitleaks not run
verify	make verify	2026-11-29T15:23:34.8763961Z ok   not a repository: make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
verify	make verify	2026-11-29T15:23:34.8804867Z ok   git cannot answer (older than 2.15, prints the option back): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
verify	make verify	2026-11-29T15:23:34.8844149Z ok   git cannot answer (fails with no output): make secrets exited 2, said 'could not confirm a full git history', gitleaks not run
verify	make verify	2026-11-29T15:23:34.8844689Z secrets-guard: pass
verify	make verify	2026-11-29T15:24:54.7472017Z SKIP LLM replay - not implemented yet, delivered by T104
verify	make verify	2026-11-29T15:25:01.1274140Z RESULT: pass
```
In the same CI run:
- `secrets` printed `64 commits scanned.` and `no leaks found`;
- imports gave `Contracts: 17 kept, 0 broken.`;
- integration gave `428 passed, 1 skipped`;
- tenant-isolation gave `107 passed`.

The doctor's uv-pin line printed `ok` in CI too, inside both `make setup` and `make verify`.

### Part D — `make tenant-isolation`
**AC 17: pass.**
```
$ make help | grep tenant-isolation
    verify           The gate for every task: doctor, lint, typecheck, imports, test, secrets-guard, secrets, integration and tenant-isolation (need make up), contract-check, SKIP lines, build
    tenant-isolation Tenant-isolation suite against the local Postgres (needs make up; fails, never skips, if Postgres is unreachable)
$ grep -n -A2 '^tenant-isolation:' Makefile
109:tenant-isolation: ## Tenant-isolation suite against the local Postgres (needs make up; fails, never skips, if Postgres is unreachable)
110-	$(UV_RUN) mypy tests/tenant-isolation
111-	$(UV_RUN) pytest tests/tenant-isolation -rs
$ grep -n '^.PHONY: tenant-isolation' Makefile
108:.PHONY: tenant-isolation
$ make tenant-isolation | grep -E 'Success|SKIPPED|passed|failed|Error'
Success: no issues found in 3 source files
======================= 107 passed, 1 warning in 19.24s ========================
exit=0
$ DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:1/postgres make tenant-isolation | grep -E 'make up|SKIPPED|skipped|passed|failed|Error'
! _pytest.outcomes.Exit: integration: cannot reach Postgres at 127.0.0.1:1 (OperationalError). Run make up (the stack must be running). !
make: *** [tenant-isolation] Error 1
exit=2
```
There is no `SKIPPED` line in either run.

**AC 18: pass.**
```
$ grep -n 'run_stage' scripts/verify.sh | sed -n '7,11p'
26:run_stage secrets-guard
27:run_stage secrets
28:run_stage integration
29:run_stage tenant-isolation
30:run_stage contract-check
$ grep -c 'run_command_stage\|tenant_isolation' scripts/verify.sh
0
```

**AC 19: pass.** The probe was untracked:
`tests/tenant-isolation/test_t023_probe.py`, holding
`def test_probe() -> None:` / `raise AssertionError("T023 probe: verifier, temporary")`. That is
the builder's deviation 1: the brief's `assert False` stops at lint (ruff B011).
`git status --porcelain tests/` gave `?? tests/tenant-isolation/test_t023_probe.py`.
```
$ make verify; echo "exit=$?"     # grep -E '^== (integration|tenant-isolation)|AssertionError: T023|[0-9]+ (passed|failed)|RESULT', minus the test stage's lines
== integration ==
============= 428 passed, 1 skipped, 1 warning in 75.25s (0:01:15) =============
== tenant-isolation ==
E       AssertionError: T023 probe: verifier, temporary
================== 1 failed, 107 passed, 1 warning in 19.89s ===================
RESULT: fail at tenant-isolation
exit=2
```
The file was deleted straight after the run and was never staged. `git status --porcelain tests/`
then printed nothing, and `find tests -name '*t023*'` found nothing.

### Whole task
**AC 20: pass.** See the `make verify` block above.

**AC 21: pass.**
```
$ git grep -n "run_command_stage\|no \`make tenant-isolation\`\|tenant isolation T009" -- ':!tasks/'
HANDOFF.md:250:  - Stage runs through `run_command_stage` in `scripts/verify.sh` until T058 adds a make target.
```
That is the orchestrator's line only. The Outcome draft already proposes its new text.

**AC 22: pass.** `git diff --name-only origin/main...HEAD` lists 16 files:
- `.claude/skills/verify/SKILL.md`, `CLAUDE.md`, `Makefile`, `README.md`;
- `apps/api/README.md`, `apps/api/tests/test_import_boundaries.py`;
- `docs/architecture/overview.md`, `docs/process/testing.md`, `docs/references/README.md`,
  `docs/references/github-actions.md`, `docs/references/import-linter.md`;
- `pyproject.toml`, `scripts/check-secrets-guard.sh`, `scripts/doctor.sh`, `scripts/verify.sh`;
- `tasks/T023-tooling-gate.md`.

All of them are in "Files likely touched". The same list piped through
`grep -E '^(tests/|supabase/|apps/web/|apps/workers/|apps/api/src/|\.github/|scripts/stack\.sh)'`
prints nothing (exit 1).

`origin/main` has moved two docs-only commits past the merge base 0697734: 1d97606 (#45) and
aaccc21 (#46). `git merge-tree --write-tree HEAD origin/main` is clean. Nothing was rebased.

### Two things the brief did not list
1. **The owner runs `brew upgrade` and gets uv 0.13.x, then runs the gate.** A shim answering
   `uv 0.13.10 (shim)` was put first on PATH:
   ```
   $ PATH=<shim>:$PATH make verify | grep -E '^== |FAIL|RESULT'
   == doctor ==
     FAIL  uv 0.12.16 is required (the pin in pyproject.toml, same as CI), found 0.13.10. Fix: curl --proto '=https' --tlsv1.2 -LsSf https://astral.sh/uv/0.12.16/install.sh | sh (a Homebrew uv cannot be moved back to an older version: run brew uninstall uv first), or bump the pin in pyproject.toml and .github/workflows/ci.yml together, in a task
   RESULT: fail at doctor
   exit=2
   ```
   The gate stops at its first stage, with the fix named. This is the expected cost noted in Open
   question 1.
2. **Running the check from another directory**, `cd / && make -C <worktree> --no-print-directory secrets-guard`:
   it ends `secrets-guard: pass`, exit 0. The script finds the repository from `$0`, not from the
   cwd.

At the end, `git status --porcelain` showed only this section's edit to the task file. No
`aibos-secrets-guard.*` dir was left under `$TMPDIR`.

### Definition of done
- [x] Every acceptance criterion is shown working, with evidence (above).
- [x] `make verify` passes on the branch, with the output pasted.
- [x] New behaviour has tests. These are the import-boundary cases (AC 10) and the gate-wiring
  test from Q2. The guard check is itself a test, and its mutation proof is AC 13.
- [x] The review panel ran its one round. No blocker or major finding is open: Q1 is fixed and
  re-proved here by mutation e. Q3 is minor, deferred, and proposed as a row in the build log's
  "Not done". The orchestrator must still add it to the board.
- [x] Nothing outside the brief's scope changed (AC 22). The deviations are in the build log.
- [x] No secrets, real customer data or commented-out code were added. gitleaks found no leaks,
  locally and in CI.
- [x] Docs the change made untrue are updated (AC 21). The only stale line left is `HANDOFF.md:250`,
  which the orchestrator owns.
- [ ] Pull request merged with green CI: **not yet.** CI is green (run 46277931504). Merging,
  the board row and the Outcome belong to the orchestrator.
- Tag-specific lines: none apply (the task has no tags).

Definition-of-done lines not met: only "Pull request merged … board row moved to `done`; task file
has its Outcome section". Those are the orchestrator's merge steps.

---

## Outcome — written by the orchestrator

Draft by the T023 task session. The orchestrator owns `tasks/BOARD.md`, `HANDOFF.md`, the merge
and "Merged as".

- Merged as: d6e0f96 (squash), 2026-11-29 · PR https://github.com/giladmeidan/ai_recepcionist/pull/47
- Orchestrator check before merge: read the diffs to `Makefile`, `scripts/verify.sh`, `scripts/doctor.sh`,
  `scripts/check-secrets-guard.sh` and `pyproject.toml`; the uv pin `==0.12.16` equals `ci.yml`'s setup-uv
  `version`. Merged `origin/main` in (349f8e9); `make verify` on the laptop (Node 24, `CI` unset) ended
  `RESULT: pass` with only `SKIP LLM replay`; CI `verify` green on 349f8e9,
  https://github.com/giladmeidan/ai_recepcionist/actions/runs/46279469623 (`428 passed, 1 skipped` in
  integration, the same single skip as T009's run, so not from this task).
- Board, as done by the orchestrator: T023 `done`; Q3 and S6 became one row, T064 ("Gate self-checks",
  under "Hardening with a later deadline"); the uv 0.13 bump is not a row, it is the owner's call.
- CI: `verify` green on code head 861b973, https://github.com/giladmeidan/ai_recepcionist/actions/runs/46277931504
  (ubuntu-24.04: `== secrets-guard ==` with its 5 `ok` lines, `Contracts: 17 kept, 0 broken.`,
  only `SKIP LLM replay`, `RESULT: pass`). The commits after it change only this task file.
- Proposed board changes:
  - Row T023 → `done` at merge.
  - Footer (`tasks/BOARD.md` lines 73-75): drop "`Makefile` and `scripts/verify.sh` (T023)" from
    the one-owner-at-a-time note.
  - New row (from QA Q3, minor, deferred): "Script the doctor's uv-pin cases. A
    `scripts/check-doctor-pin.sh` (or an extension of an existing check) with a `uv` shim and a
    fixture `pyproject.toml` covering wrong uv, a missing pin, a loose pin and the Python-check
    skip (T023 AC 4-6). It replaces T023's one-time pasted evidence." Tags none. Depends on T023.
    Files: `scripts/`, `Makefile`, `scripts/verify.sh`. Lower risk because uv enforces
    `required-version` itself.
  - New row, optional, Phase 1 or later (from planner and security S6): "Worker contract:
    `aibos_workers` does not import `aibos_api.app` (ADR-001; the worker uses module services as
    a library, not the HTTP app)". Tags none. Files: root `pyproject.toml`,
    `apps/api/tests/test_import_boundaries.py`.
  - Possible later row: "Bump uv to 0.13.x: `pyproject.toml` `required-version` and `ci.yml`
    `version` together (with its checksum)". This is the owner's call; see Open questions 1.
- Proposed `HANDOFF.md` lines:
  - Line 250, "Stage runs through `run_command_stage` in `scripts/verify.sh` until T058 adds a make
    target.", becomes "Run it alone with `make tenant-isolation` (T023)."
  - Lines 105-106 (T016, "runs 16 import-linter contracts"): add "17 since T023. The worker
    (`aibos_workers`) is analysed too, and `aibos_api` never imports it."
  - Add a new T023 entry: "[x] T023 tooling and gate hardening, pull request #47.
    - `make doctor` fails unless uv is exactly the version pinned in `pyproject.toml`
      (`required-version`, the same as CI's `0.12.16`). Do not `brew upgrade uv` until a task
      bumps the pin in `pyproject.toml` and `ci.yml` together.
    - `make secrets-guard`, a `make verify` stage that runs before `secrets`, proves the
      shallow-clone guard still fails closed. It covers a shallow clone, a directory that is not a
      repository, and a git that cannot answer.
    - `make imports` analyses the worker; `aibos_api` must not import `aibos_workers`.
    - `make tenant-isolation` runs that stage alone."
- Open for the owner: Open questions 1, the exact uv pin versus `brew upgrade`. The doctor's FAIL
  line names both fixes. A uv 0.13.10 on PATH stops `make verify` at once with
  `RESULT: fail at doctor`.
- Docs, rules or skills changed because of what we learned: none beyond the task's own doc updates.

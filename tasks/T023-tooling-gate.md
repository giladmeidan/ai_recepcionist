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

---

## Review — written by the review panel (one round)

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Definition-of-done lines not met:

---

## Outcome — written by the orchestrator

Draft by the planner. The orchestrator owns `tasks/BOARD.md`, `HANDOFF.md` and the merge, and
replaces this draft.

- Merged as:
- Proposed board changes (for the orchestrator):
  - Row T023 → `done` at merge.
  - The "One owner at a time … `Makefile` and `scripts/verify.sh` (T023)" note in the board's
    footer can be dropped at merge.
  - Optional follow-up, tags none, Phase 1 or "later": "Worker contract: `aibos_workers` does not
    import `aibos_api.app`" (the worker runs module services as a library, not the HTTP app;
    ADR-001). Raise it only if the reviewer agrees it is worth a contract.
  - Possible later row: "Bump uv to 0.13.x: `pyproject.toml` `required-version` and `ci.yml`
    `version` (with its bundled checksum) together".
- Proposed `HANDOFF.md` lines:
  - Line 250 ("Stage runs through `run_command_stage` in `scripts/verify.sh` until T058 adds a make
    target") becomes "Run it alone with `make tenant-isolation` (T023)".
  - Lines 105-106 (T016, "runs 16 import-linter contracts") get a note: "17 since T023; the worker
    (`aibos_workers`) is analysed too, `aibos_api` never imports it".
  - Under Environment & Commands: "`make doctor` fails unless uv is exactly the version pinned in
    `pyproject.toml` (`required-version`, same as CI). Do not `brew upgrade uv` until a task bumps
    the pin." Also: "`make secrets-guard` (a `make verify` stage before `secrets`) proves the
    shallow-clone guard still fails closed."
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:

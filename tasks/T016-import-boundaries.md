---
id: T016
title: API import-boundary check
group: phase-0
track:
tags:
depends: T014 (merged, pull request #12)
touches:
status: done
lane:
branch: task/T016-import-boundaries
pr: 20
done: 2026-11-28
waits:
spend:
---
# T016 — API import-boundary check: import-linter contracts (ADR-001) and their `make verify` stage

| | |
|---|---|
| Phase | 0 — Foundation |
| Tags | — (none) |
| Depends on | T014 (merged, pull request #12) |
| Branch | `task/T016-import-boundaries` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
ADR-001 says module boundaries are "enforced in CI by an import-boundary check, not by convention
alone". Today nothing enforces them (`apps/api/README.md`: "Nothing enforces these rules yet").
When this task is done, import-linter checks the may-import table of
`docs/architecture/overview.md` §3 as its own `make verify` stage, `imports`. A test fails if the
contracts and the table drift apart. A cross-module import that the table does not allow makes
`make verify` end in `RESULT: fail at imports`, both locally and in CI.

This serves the Phase 0 exit criterion "`make verify` passes on a clean clone, locally and in CI",
and it makes one of the ADR-001 consequences true ("Discipline depends on the CI boundary check")
before Phase 1 puts code into the modules. T006, in flight, already adds `identity/service.py` and
`identity/_auth_context.py`.

Source: the board row, and `tasks/T014-api-db-session.md` "Split to T016" (design, criteria, risks,
links and panel). This brief renumbers those criteria and makes the changes listed under
"Decisions taken in this brief".

Conventions in this brief:
- Commands run from the worktree root.
- `uvr` is short for `uv run --locked --all-packages`.
- `$SCRATCH` is any folder outside the repo (use the session scratchpad).

### Decisions taken in this brief
1. **Gate wiring: a named stage, with tests in pytest as well.**
   - A new target `make imports` runs `uvr lint-imports --no-cache --no-logo`.
   - `scripts/verify.sh` gets `run_stage imports` after `typecheck` and before `test`.
   - The tests that guard the check itself (config against the overview table, violation cases,
     legal cases) live in `apps/api/tests/test_import_boundaries.py` and run in `make test`.
   - Why not T014's plan (pytest only): with a stage, a failure reads `RESULT: fail at imports`
     followed by import-linter's own report. Under pytest it would read `fail at test`, with the
     report buried in an assertion message. A stage is also runnable alone in about a second
     without the stack, and it matches "each stage is a make target" in `verify.sh`.
   - Why before `test`: the manual proof (AC 12) then fails at `imports`, not at a pytest test
     that also sees the probe.
   - CI runs `make verify`, so CI enforces the check with no change to `.github/`.
2. **Version: `import-linter` 2.17, not 2.16.** The provenance question is resolved (checked
   2026-11-28):
   - The GitHub API returns the same repository for `seddonym/import-linter` and
     `import-linter/import-linter`: id 167795381, created 2019-01-27. The old name redirects to
     the new one. This is a repository transfer, not a fork or a new project.
   - The 2.17 release notes (`docs/release_notes.md` at tag `v2.17`) say "Migrate to import-linter
     Github organization."
   - The release commit `2ec9c2b` and the workflow change `a07f6b7` ("Publish to PyPI from a
     dedicated environment") are both by `seddonym`, the maintainer since 2019. PyPI's author is
     David Seddon.
   - PyPI attestations:

     | Version | Publisher repository | Workflow | Environment |
     |---|---|---|---|
     | 2.16 | `seddonym/import-linter` | `release.yml` | none |
     | 2.17 | `import-linter/import-linter` | `release.yml` | `pypi` |

     Trusted Publishing was turned on for 2.16 (commit `816cf47`, 2026-11-06).
   - Decisive: the `private_modules` contract type **first ships in 2.17**. Pinning 2.16 would
     drop contract 4.
   - 2.17 also deprecates `--config`. Pass config files as positional arguments.
3. **The contracts are derived from the overview §3 table, not from today's code.** Today's code
   has no cross-module import at all; only `core` and `app` contain code. The test in AC 4 parses
   the table, so the config cannot drift from the doc without failing.
4. **`private_modules` without `packages_with_private_modules`.** The default applies the
   contract to every module of the root package. That has the same effect as the non-private
   ancestor `aibos_api` that T014 proposed, but takes one line less. It also avoids the wildcard
   trap that the docs warn about.
5. **Contracts have `id`s** (for example `module-identity`), so one contract can be run with
   `lint-imports --contract module-identity`. 2.17 errors on duplicate ids, which guards against
   copy-paste mistakes.

### In scope
- **Dependency.** Add `import-linter>=2.17,<2.18` to the root `[dependency-groups] dev` in
  `pyproject.toml`, then run `uv lock`.
  - Expected new lock entries: `import-linter` 2.17 (uploaded 2026-11-18), `grimp` 3.20
    (2026-11-13, compiled wheels for cp312 on macOS arm64/x86_64 and manylinux), `rich` 15.0.0
    (2026-04-12), `markdown-it-py` 4.3.0 (2026-11-10) and `mdurl` 0.1.2 (2022-08-14).
  - `click` 8.5.1 and `pygments` 2.21.0 are already locked.
  - All of these are older than 24 hours on 2026-11-28. Record the resolved versions and upload
    dates from `uv.lock` in the build log.
- **Config**: `[tool.importlinter]` in the root `pyproject.toml`, with `root_package = "aibos_api"`
  and 15 contracts:
  1. `core` (forbidden): `aibos_api.core` must not import `aibos_api.modules` or `aibos_api.app`.
     Keep the default and forbid indirect imports as well: core must reach no module at all.
  2. `modules-not-app` (forbidden): `aibos_api.modules` must not import `aibos_api.app`.
  3. Twelve `module-<name>` contracts (forbidden), one per module:
     - `source_modules = ["aibos_api.modules.<name>"]`.
     - `forbidden_modules` is every **other** module that is **not** in its "May import" column,
       written out as full names. No wildcards: `aibos_api.modules.*` would overlap the source and
       cannot express the allowed ones.
     - `allow_indirect_imports = true`, so legal chains pass (tools → snapshots → brain,
       receptionist → tools → integrations).
     - `name` starts with the module name and states the rule, for example
       `"identity imports no other module (overview §3)"`.
     - Optional: a one-line `broken_contract_guidance` that points to overview §3.
  4. `private-modules` (`private_modules`): a module whose name starts with `_` may be imported
     only from inside its parent package. Siblings may import it; dunder modules are not private.
  - Keep the default: imports under `TYPE_CHECKING` count.
  - `include_external_packages` stays off.
- **Make target** `imports` (with `##` help text and listed in `.PHONY`), and its line in
  `scripts/verify.sh` (Decision 1). The `verify:` help text in the `Makefile` gains "imports".
- **Tests**: `apps/api/tests/test_import_boundaries.py` (see Test plan). They run in `make test`
  and are hermetic: no stack, no `.env`, no network.
- **Docs that this task makes untrue.** Exact lines on `main` at f727a41:
  - `apps/api/README.md` lines 158–159, "Nothing enforces these rules yet: the import-boundary
    check arrives with T016. Until then reviewers check them by hand." Replace them with:
    - what `make imports` enforces: the may-import table, core and app, and `_` files being
      private;
    - how to run it, including one contract by id;
    - what it does not enforce: the "(read)" and "(status)" qualifiers, `router.py` being imported
      only by `app.py`, and tests (they are not analysed);
    - that adding a module or changing the table means changing the contracts in the same pull
      request.

    Line 151 ("Only `app.py` imports it (by convention)") stays true.
  - `docs/architecture/overview.md` line 70, "CI checks imports." Name the check
    (`make imports`, import-linter, a stage of `make verify`) and add one sentence saying the
    "(read)" and "(status)" qualifiers are reviewed by hand, not checked.
  - `docs/process/testing.md`:
    - Lines 11–20, the stage list: insert "3. Import boundaries — import-linter contracts from the
      §3 may-import table (`make imports`)" and renumber the old 3–9 as 4–10.
    - Lines 31–36: add T016 to the task list, change "stages 0 to 5" to "stages 0 to 6", "the
      build (stage 9)" to "(stage 10)", and "Stage 5 (integration" to "Stage 6 (integration".
  - `CLAUDE.md` lines 74–75, the Commands list: add `make imports` (import-boundary contracts, a
    stage of `make verify`; no stack needed).
  - `README.md`:
    - Line 56, the `make verify` stage list: add "the import-boundary check" after type checks.
    - Line 58: add `make imports` to "Each is one stage of `make verify`".
  - `.claude/skills/verify/SKILL.md` lines 8–10, the stage list: add "the import-boundary check"
    after type checks.
  - Under T014 Decision 2, each task edits only its own stage's words on these shared lines. If a
    parallel task changed the same line, keep both changes.
- **New reference** `docs/references/import-linter.md`, about 30 lines, plus its index line in
  `docs/references/README.md`. It holds the facts this brief confirmed: version and provenance,
  the contract types used, the `private_modules` rules, positional config files, `--no-cache`,
  the summary line format, and the known limitations. CLAUDE.md asks that third-party facts live
  in `docs/references/`. This is outside the orchestrator's file list; see Open question 1.

### Out of scope
- **Any change to `apps/api/src`.** If `make imports` finds a real violation on the branch (none
  exists at f727a41), the builder reports it in the build log with the import line and stops for
  the orchestrator. The builder does not fix it and does not add `ignore_imports`.
- **`apps/workers` (`aibos_workers`).** It imports only `aibos_api.core.jobs` today. A worker
  contract is a follow-up; see Open question 2. The root package stays `aibos_api`, so worker
  imports are not analysed.
- **Enforcing "(read)" and "(status)".** At package level import-linter cannot tell a read
  interface from an apply-change one. When brain, sources and snapshots have files, a follow-up
  can add forbidden contracts with `as_packages = false` on named files (for example brain's
  apply-change module), or a `protected` contract. This is recorded as a known limitation, not
  built.
- **Enforcing "router.py is imported only by app.py"** (`protected` contract type). Today that
  is a convention, and the README says so.
- **The `acyclic_siblings` contract.** The per-module contracts already forbid every edge not
  in an acyclic table.
- **Analysing tests.** Tests import private modules legitimately: T006's integration test imports
  `identity._auth_context`.
- Running `lint-imports` in pre-commit.
- Changes to `.github/`, `scripts/stack.sh`, `supabase/`, `.gitignore`, `tasks/BOARD.md` and
  `HANDOFF.md`. `HANDOFF.md` line 213 lists the stages and becomes stale; the orchestrator
  updates it.
- No ADR. ADR-001 already decides the check; adding a dev tool is easy to reverse.

### Acceptance criteria
`uvr` = `uv run --locked --all-packages`.

**The dependency**
1. `pyproject.toml` lists `import-linter>=2.17,<2.18` in `[dependency-groups] dev`.
   - `uv lock --check` passes.
   - `git diff origin/main -- uv.lock` shows only the new packages (In scope, "Dependency") and the
     root dev-group line. No version of an existing package changes.
   - The build log records each new package's version and upload date, and none was uploaded in
     the 24 hours before the build.
   - `uvr lint-imports --version` prints 2.17.

**The check passes on `main`'s code and is a stage of the gate**
2. `make imports` exits 0, and its output ends with `Contracts: 15 kept, 0 broken.`
   - It passes with Docker stopped and with no `.env`, run as `env -u DATABASE_URL make imports`.
   - Afterwards `git status --porcelain` prints nothing: no `.import_linter_cache`.
3. `make verify` prints `== imports ==` between `== typecheck ==` and `== test ==`, with the 15
   kept contracts, and ends with `RESULT: pass`. `make help` lists `imports`.

**The contracts match the overview table**
4. `uvr pytest apps/api/tests/test_import_boundaries.py -v` passes. It includes a test that reads
   `docs/architecture/overview.md` §3 and the `[tool.importlinter]` section of `pyproject.toml`,
   and asserts all of the following:
   - (a) The modules in the table, the packages under `apps/api/src/aibos_api/modules/`, and the
     `module-*` contracts are the same 12 names.
   - (b) Each `module-<name>` contract has exactly the forbidden set "all modules − itself − its
     May import column", with `(read)`/`(status)` qualifiers stripped, and has
     `allow_indirect_imports = true`.
   - (c) The `core`, `modules-not-app` and `private-modules` contracts exist with the sources,
     targets and types above.
   - (d) There are 15 contracts in total.
5. Unhappy paths of AC 4, shown in the build log by editing scratch copies, never the real
   files. Each makes the AC 4 test fail with a message that names the problem:
   - a contract removed from the config;
   - `brain` removed from proposals' May-import cell in the overview;
   - a 13th package `aibos_api/modules/billing/` with no contract.

   A test may run these on copies, or the builder may show them once by hand. The build log says
   which.

**Violations fail, and each breaks only the contract it should**
Each case runs on a temporary copy of `apps/api/src/aibos_api` placed first on `PYTHONPATH`, with
`lint-imports <copy of the config> --no-cache`.
6. identity → brain breaks exactly one contract. Output: `14 kept, 1 broken`, and `module-identity`
   BROKEN. Exit code non-zero. Each import form below is its own case, so `TYPE_CHECKING`,
   relative and lazy imports are proven to count:
   - `import aibos_api.modules.brain`;
   - `from aibos_api.modules import brain`;
   - `from .. import brain` (relative);
   - an import inside a function body;
   - an import under `if TYPE_CHECKING:`.
7. A file in `aibos_api/core` that imports `aibos_api.modules.identity` breaks `core`, and only
   `core`.
8. A module that imports `aibos_api.app` breaks `modules-not-app`, and only it.
9. `proposals` imports `aibos_api.modules.brain._private` (proposals may import brain). Only
   `private-modules` breaks: proposals → brain is legal, and the private import is the only
   violation.
10. A config whose contract names a module that does not exist exits non-zero. The case: in the
    copy, the `llm` package is deleted. It must not report "kept". (Since 2.16, a missing
    `forbidden_modules` entry is an error. Confirm what a missing `source_modules` entry does and
    record it in the build log.)

**Legal imports pass**
11. On the same kind of copy, each case below gives `15 kept, 0 broken` and exit 0:
    - proposals imports `aibos_api.modules.brain.service`;
    - the chain tools → snapshots → brain;
    - a sibling inside brain imports `brain._private`;
    - identity imports `aibos_api.core.db`. Module → core is allowed; this is T006's shape.

**Manual proof through the real gate**
12. Create `apps/api/src/aibos_api/modules/identity/probe.py` with two lines:
    `import aibos_api.modules.brain` and `PROBE = aibos_api.modules.brain`. The second line keeps
    ruff and mypy passing, so the gate reaches `imports`.
    - `make verify` ends with `RESULT: fail at imports`. The output shows the identity contract
      BROKEN and the line `aibos_api.modules.identity.probe -> aibos_api.modules.brain`.
    - Delete the file. `git status --porcelain` prints nothing.
    - Paste the trimmed output into the build log.

**Docs and scope**
13. Every line listed under "Docs that this task makes untrue" is updated.
    `grep -rn "Nothing enforces these rules yet\|arrives with T016" --exclude-dir=tasks .` prints
    nothing.
14. `git diff --name-only origin/main` lists only paths from "Files likely touched". Nothing
    under `apps/api/src`, `.github/`, `scripts/stack.sh`, `supabase/`, `tasks/BOARD.md` or
    `HANDOFF.md` is in the diff.

### Files likely touched
- `pyproject.toml`: the dev group and `[tool.importlinter]`, about 120 lines.
- `uv.lock`: generated.
- `Makefile`: the `imports` target, `.PHONY` and the `verify:` help text.
- `scripts/verify.sh`: one `run_stage imports` line.
- `apps/api/tests/test_import_boundaries.py` (new), about 180 lines.
- `apps/api/README.md`: the Modules section, lines 158–159. T006 edits the "Database session"
  paragraph of the same file; different hunks.
- `docs/architecture/overview.md`: §3, lines 69–71.
- `docs/process/testing.md`: lines 9–36.
- `CLAUDE.md`: Commands, lines 74–75.
- `README.md`: lines 56 and 58.
- `.claude/skills/verify/SKILL.md`: lines 8–10.
- `docs/references/import-linter.md` (new) and `docs/references/README.md` (one index line).
  Subject to Open question 1.
- `tasks/T016-import-boundaries.md`: the build log and later sections, each by its owner.

Estimate: about 360 hand-written lines (config 120, tests 180, Makefile and `verify.sh` 6,
docs 55), plus the generated `uv.lock`.

Parallel work:
- T006 shares only `apps/api/README.md`, in a different section.
- T017 is planned for `apps/api` and `packages/api-contracts`. If its brief touches the
  `Makefile`, `verify.sh` or `testing.md`, the second to merge keeps both changes.

### Test plan
Layer: unit (pytest in `make test`), plus the new `imports` stage. There is no integration,
tenant-isolation, contract, replay, e2e or eval impact.

`apps/api/tests/test_import_boundaries.py`:
- **Paths and the helper.**
  - The repo root is `Path(__file__).resolve().parents[3]`.
  - The binary is `Path(sys.executable).parent / "lint-imports"`, so the test needs no `uv` on
    PATH.
  - Run it in a subprocess with `cwd` set to the copy, `--no-cache`, `--no-logo`, the copy's
    config as a positional argument (`--config` is deprecated in 2.17), and
    `PYTHONPATH=<copy>/src`. Keep the rest of `os.environ`.
  - The helper returns the exit code and the text. Assertions parse the
    `Contracts: N kept, M broken.` line and the per-contract `KEPT`/`BROKEN` lines. Contract names
    come from the config read with `tomllib`, not from hardcoded strings.
- **The copy.**
  - `shutil.copytree` of `apps/api/src/aibos_api` into `tmp_path/src/aibos_api`, ignoring
    `__pycache__`.
  - The config copy is the root `pyproject.toml` copied into `tmp_path`.
  - The case writes its extra files, for example `modules/brain/_private.py`,
    `modules/brain/service.py`, `modules/snapshots/service.py`, `modules/tools/service.py`, or
    deletes a package.
- **Config against the overview (AC 4).** This test needs no subprocess.
  - Parse the §3 table: the rows between the header and the next `##`, the first and last
    columns.
  - Strip the `(…)` qualifiers. `(none)` means an empty set.
  - Compare the table with `tomllib.load(pyproject)["tool"]["importlinter"]["contracts"]` and
    with the package directories.
- **The real tree (AC 2).** One test runs the helper against the real repo root, not a copy, and
  asserts exit 0 and `15 kept, 0 broken`. This catches a contract that silently stops being
  checked.
- **Violations (AC 6–10)**, parametrized. Each case asserts the exit code, the kept/broken
  counts, and exactly which contract is BROKEN. AC 9 also asserts that the line for proposals'
  module contract says KEPT.
- **Legal cases (AC 11)**, parametrized. The violation cases share the same copy helper, and they
  prove that the copy (not the installed package) is what gets analysed. Without that proof the
  legal cases could pass vacuously.
- **Run time.** About 14 subprocess runs at under a second each on a 30-file tree. Record the
  test file's duration in the build log; it must stay under 20 s.
- **mypy and ruff.** `make typecheck` covers `apps/api/tests` (strict). The test imports nothing
  from `importlinter`, so the tool's typing does not matter.

Manual: AC 5 (if not automated) and AC 12, with the output in the build log.

### Review panel
One round, all in parallel (`docs/process/workflow.md`, "The review panel").
- `reviewer`: whether the brief is met, the contracts are correct against §3, the scope is
  respected, and the docs are true.
- `qa-reviewer`: required by the table, because the task adds a `make verify` stage. It checks
  that every violation and legal case would fail if the contract were wrong, and that the
  overview-parity test cannot pass vacuously.

`security-reviewer` is not required: there is no auth, RLS, secrets, crawling, upload, tool
execution, webhook or public endpoint. The orchestrator reads the `Makefile` and `scripts/` diff
before merging (`docs/process/workflow.md`, stage 5).

### Risks and invariants at stake
- **Invariant**: "a module's tables are private; other modules use its service interface"
  (overview §3, ADR-001). A wrong contract either blocks a legal import later (a false fail) or,
  worse, passes an illegal one. The AC 4 parity test and the AC 6/11 cases are the guard.
- **`allow_indirect_imports`.** Without it, legal chains break. With it, an illegal edge still
  fails, because every direct edge is checked by its own module's contract.
- **Vacuous passes.** Three ways:
  - the copy is not the package being analysed (installed editable vs `PYTHONPATH`);
  - a contract is deleted;
  - a new module is added without a contract.

  They are covered by the violation cases, AC 4(d) and AC 4(a).
- **Facts to confirm against the installed 2.17**, recording each in the build log and the
  reference file:
  - the exit code for broken contracts and for config errors;
  - what happens when `source_modules` names a missing module;
  - that `from aibos_api.modules import brain` is recorded as an import of
    `aibos_api.modules.brain`;
  - that `PYTHONPATH` shadows the editable install;
  - the exact `Contracts: N kept, M broken.` line;
  - whether the logo prints without `--no-logo`.
- **The cache folder** `.import_linter_cache` is not git-ignored, and `.gitignore` is out of
  scope. Every run uses `--no-cache`.
- **The overview parser is coupled to the markdown table's shape.** A reformat of §3 fails the
  test loudly; that is intended. The failure message says to update the parser or the table.
- **Merges with parallel tasks.**
  - Renumbering `testing.md` conflicts with any task that edits the same lines (T009 later).
  - T006 changes `apps/api/README.md`.
  - The second to merge rebases its doc lines. Merge `origin/main` in, do not rebase, per T014
    Decision 4's practice.
- **T006's identity code**, once merged, must pass:
  - `identity/service.py` imports `identity._auth_context` (sibling, legal);
  - `_auth_context` imports `identity.service` under `TYPE_CHECKING` (sibling, legal);
  - both import `aibos_api.core.db` (legal).

  If T006 merges first, re-run `make imports` after merging `origin/main` in.

### Read first
- `tasks/T014-api-db-session.md`, "Split to T016" (the design this brief starts from).
- `docs/architecture/overview.md` §3 (the module map and the may-import table).
- `docs/decisions/ADR-001-modular-monolith-worker-voice-runtime.md`.
- `scripts/verify.sh`, `Makefile`, the root `pyproject.toml`, `apps/api/README.md` "Modules".
- `docs/process/testing.md`, `docs/process/definition_of_done.md`.
- import-linter 2.17 docs (opened 2026-11-28 from the tag `v2.17` of
  `github.com/import-linter/import-linter`):
  - https://import-linter.readthedocs.io/en/stable/contract_types/forbidden/
  - https://import-linter.readthedocs.io/en/stable/contract_types/private_modules/
  - https://import-linter.readthedocs.io/en/stable/get_started/configure/
  - https://import-linter.readthedocs.io/en/stable/get_started/run/
  - The 2.17 release notes: `docs/release_notes.md` at `v2.17`.
- PyPI metadata: https://pypi.org/pypi/import-linter/json, https://pypi.org/pypi/grimp/3.20/json.

### Open questions
For the orchestrator. Work can start around both; the default applies if there is no answer.
1. **The new reference file** (`docs/references/import-linter.md` plus its index line) is outside
   the file list the orchestrator gave. It is about 30 lines.
   - Default: include it, because CLAUDE.md wants third-party facts in `docs/references/`.
   - If struck, the confirmed facts stay in this task file only.
2. **A worker contract**, as a follow-up row rather than part of T016.
   - The design: `root_packages = ["aibos_api", "aibos_workers"]`, plus one forbidden contract,
     "`aibos_api` must not import `aibos_workers`".
   - The existing `private-modules` contract would then also stop the worker from reaching module
     internals (`brain._repository`). ADR-001 says the worker calls module services.
   - About 10 config lines and 2 test cases; the kept count becomes 16.
   - Default: out of T016. Propose it as a new board row tagged none, depending on T016.

### Owner approval
Needed? No. The task has no `schema`, `security`, `paid` or `owner` tag. Adding a dev-only
dependency is within the board row and Hard rule 1 (it is free, needs no account, and runs
offline). There is no scope change. · Given on: —

---

## Build log — written by `builder`

### What was built
Branch `task/T016-import-boundaries`. By file:
- `pyproject.toml`: `import-linter>=2.17,<2.18` in the dev group; `[tool.importlinter]` with
  `root_package = "aibos_api"` and 15 contracts: `core`, `modules-not-app`, twelve
  `module-<name>` (forbidden, full names, `allow_indirect_imports = true`, a one-line
  `broken_contract_guidance` pointing to overview §3) and `private-modules`. Defaults kept:
  `TYPE_CHECKING` imports count, `include_external_packages` off, no `ignore_imports`.
- `uv.lock`: generated; adds 5 packages and the root dev-group line, removes nothing.
- `Makefile`: `imports` target (`COLUMNS=120 uv run --locked --all-packages lint-imports
  --no-cache --no-logo`), in `.PHONY`, with help text; `verify:` help text gains "imports".
- `scripts/verify.sh`: `run_stage imports` after `typecheck`, before `test`.
- `apps/api/tests/test_import_boundaries.py` (new, 21 tests, about 2.9 s):
  - `parity_problems()` compares the overview §3 table, the package directories and the
    contracts, and returns every disagreement by name (AC 4). A reformatted table raises with
    "update the parser or the table".
  - AC 5 is automated on in-memory/`tmp_path` copies (`test_parity_check_catches_drift`).
  - AC 2/6–11 run `lint-imports` in a subprocess on a `tmp_path` copy of `aibos_api` with
    `PYTHONPATH=<copy>/src`, `COLUMNS=1000`, the copy's config as a positional argument. Status
    per contract is parsed from the `KEPT`/`BROKEN` lines using names read from the config.
  - Legal cases also assert the analysed file count equals the copy's `.py` count and the
    dependency count equals an unmodified copy's count plus the imports the case adds, so they
    cannot pass on the installed package.
  - Case files are new probe files; `Tree.write` refuses to overwrite real code.
- Docs: `apps/api/README.md` (Modules: what `make imports` enforces, how to run one contract,
  what it does not check, change contracts with the table; also "only identity has code"),
  `docs/architecture/overview.md` §3, `docs/process/testing.md` (stage list 0–10, task list,
  stage numbers, `make imports` in the target list), `CLAUDE.md` Commands, `README.md` lines 56
  and 58, `.claude/skills/verify/SKILL.md`.
- `docs/references/import-linter.md` (new) and its index line in `docs/references/README.md`
  (orchestrator decision 1).

Commits: `6f93836` dependency, `870d572` config + tests, `b19b324` make target + stage,
`59064b6` docs, `52070bc` COLUMNS, `c4a7359` merge of `origin/main` (T006), `1a0e9ae` probe
files instead of overwriting, `8182f0f` README identity line, then this build log.

**AC 1, the dependency.** Upload dates from PyPI JSON (`upload_time_iso_8601`, all files of the
release), checked 2026-11-28; none is within 24 hours:

| Package | Version in `uv.lock` | Uploaded |
|---|---|---|
| import-linter | 2.17 | 2026-11-18 |
| grimp | 3.20 | 2026-11-13 |
| rich | 15.0.0 | 2026-04-12 |
| markdown-it-py | 4.3.0 | 2026-11-10 |
| mdurl | 0.1.2 | 2022-08-14 |

```
$ uv lock --check
Resolved 60 packages in 3ms
$ git diff origin/main -- uv.lock | grep -cE '^-[^-]'      # removed lines
0
$ git diff origin/main -- uv.lock | grep -E '^\+name'
+name = "grimp"
+name = "import-linter"
+name = "markdown-it-py"
+name = "mdurl"
+name = "rich"
$ uv run --locked --all-packages lint-imports --version
import-linter 2.17
```
The other added lock lines are the two root dev-group entries (`{ name = "import-linter" }` and
its specifier).

**AC 2.** `.env` moved out of the worktree for the run and put back; Docker made unreachable with
a bogus `DOCKER_HOST` (the shared stack was not stopped, see Not done):
```
$ env -u DATABASE_URL DOCKER_HOST=unix:///nonexistent.sock make imports   # no .env present
...
Analyzed 26 files, 15 dependencies.
core imports no module and not aibos_api.app KEPT
...
a module whose name starts with _ is imported only from inside its parent package KEPT

Contracts: 15 kept, 0 broken.
exit=0
$ git status --porcelain
$
```
After merging T006: `Analyzed 28 files, 18 dependencies.` and `Contracts: 15 kept, 0 broken.`
(identity `service.py` → `_auth_context`, `_auth_context` → `service` under `TYPE_CHECKING`, both
→ `core.db`: all legal).

**AC 3.** See the `make verify` output below; `make help` lists
`imports   Import-boundary contracts (import-linter, overview section 3); a stage of make verify`.

**AC 4, 6–11.** `uv run --locked --all-packages pytest apps/api/tests/test_import_boundaries.py -v`:
```
test_config_matches_the_overview_table PASSED
test_parser_reads_qualifiers_and_none PASSED
test_parity_check_catches_drift[contract removed-...] PASSED
test_parity_check_catches_drift[brain removed from proposals' cell-...] PASSED
test_parity_check_catches_drift[13th package-...] PASSED
test_parity_check_reports_a_reformatted_table PASSED
test_real_tree_keeps_every_contract PASSED
test_identity_importing_brain_breaks_only_its_contract[import] PASSED
test_identity_importing_brain_breaks_only_its_contract[from-import] PASSED
test_identity_importing_brain_breaks_only_its_contract[relative] PASSED
test_identity_importing_brain_breaks_only_its_contract[in a function] PASSED
test_identity_importing_brain_breaks_only_its_contract[TYPE_CHECKING] PASSED
test_core_importing_a_module_breaks_only_core PASSED
test_core_importing_app_breaks_only_core PASSED
test_module_importing_app_breaks_only_modules_not_app PASSED
test_private_module_of_another_module_breaks_only_private_modules PASSED
test_contract_naming_a_missing_module_is_an_error PASSED
test_legal_imports_keep_every_contract[proposals imports brain.service] PASSED
test_legal_imports_keep_every_contract[tools -> snapshots -> brain] PASSED
test_legal_imports_keep_every_contract[brain sibling imports brain._private] PASSED
test_legal_imports_keep_every_contract[identity imports core.db] PASSED
21 passed in 2.86s     (slowest single test 0.19 s; limit was 20 s)
```

**AC 5** is automated (test above). The messages it asserts:
- contract removed: `table module 'tools' has no 'module-tools' contract`;
- brain removed from proposals' cell:
  `module-proposals: aibos_api.modules.brain should be forbidden but is not`;
- 13th package: `package modules/billing is not in the overview section 3 table` and
  `package modules/billing has no 'module-billing' contract`.

**Mutation checks, by hand on a scratch copy** (that the cases are not vacuous):
- `module-tools` with `allow_indirect_imports = false` and the chain tools → snapshots → brain:
  `tools may import only ... BROKEN`, `Contracts: 14 kept, 1 broken.` (the real config: 15 kept).
- `aibos_api.modules.brain` removed from `module-identity`'s forbidden list, with
  identity → brain: `Contracts: 15 kept, 0 broken.`, so the AC 6 test would fail.
- The merge with T006 showed the dependency-count guard working: the core.db legal case then
  overwrote the real `identity/service.py` and failed with `assert 17 == (18 + 1)`; fixed in
  `1a0e9ae`.

**Facts confirmed against the installed 2.17** (also in `docs/references/import-linter.md`):
- Exit 1 when any contract is broken; exit 1 on a config error.
- A missing module as `source_modules` only (`--contract module-llm`, llm deleted) and as
  `forbidden_modules` only (`--contract module-identity`) both print
  `Module 'aibos_api.modules.llm' does not exist.`, exit 1, and print no summary line.
- `from aibos_api.modules import brain` is recorded as
  `aibos_api.modules.identity.probe -> aibos_api.modules.brain`.
- `PYTHONPATH` shadows the editable install. Without it, a copy-only violation reports
  `Contracts: 15 kept, 0 broken.` (the installed package was analysed); with it, `14 kept, 1
  broken`.
- Summary line: `Contracts: N kept, M broken.` exactly.
- The ASCII logo prints unless `--no-logo` is passed.
- Output wraps at 80 columns when it is not a terminal; `COLUMNS` overrides it.

**AC 12, the manual probe through the real gate**, run on the merged tree (`8182f0f`).
`apps/api/src/aibos_api/modules/identity/probe.py`:
```
import aibos_api.modules.brain

PROBE = aibos_api.modules.brain
```
```
$ make verify
== doctor ==
== lint ==
All checks passed!
== typecheck ==
Success: no issues found in 46 source files
== imports ==
identity imports no other module (overview §3) BROKEN
Contracts: 14 kept, 1 broken.
----------------
Broken contracts
----------------
identity imports no other module (overview §3)
----------------------------------------------
aibos_api.modules.identity is not allowed to import aibos_api.modules.brain:
-   aibos_api.modules.identity.probe -> aibos_api.modules.brain (l.1)
Allowed imports: the may-import table, docs/architecture/overview.md section 3.
RESULT: fail at imports
$ rm apps/api/src/aibos_api/modules/identity/probe.py
$ git status --porcelain
$
```

**AC 13.**
```
$ grep -rn "Nothing enforces these rules yet\|arrives with T016" --exclude-dir=tasks --exclude-dir=node_modules --exclude-dir=.venv .
$ echo $?
1
```
(`--exclude-dir=node_modules --exclude-dir=.venv` added only to keep the run short; neither holds
our docs.)

**AC 14.** `git diff --name-only origin/main` after the merge:
```
.claude/skills/verify/SKILL.md
CLAUDE.md
Makefile
README.md
apps/api/README.md
apps/api/tests/test_import_boundaries.py
docs/architecture/overview.md
docs/process/testing.md
docs/references/README.md
docs/references/import-linter.md
pyproject.toml
scripts/verify.sh
tasks/T016-import-boundaries.md
uv.lock
```

### Decisions and deviations from the brief
- **Merged `origin/main` into the branch** (`c4a7359`, no rebase). T006 merged (#19) while I was
  building; the brief says to re-run `make imports` after merging it in. The merge had no
  conflicts. T006's identity code keeps all 15 contracts.
- **`COLUMNS=120` in the `imports` target.** Without it `rich` wraps the long contract names at
  80 columns in the gate's output, which split names over two lines. This is a display setting
  only.
- **AC 12 probe file has a blank line between its two lines.** The pre-commit and lint stages
  passed with it; the brief's two lines are unchanged.
- **Contract names** use "`<module>` may import only a, b, c (overview §3)" for modules with
  allowed imports and "`<module>` imports no other module (overview §3)" for the three with none.
- **The parity check also rejects** `ignore_imports` on any contract, unknown contract ids,
  duplicate ids, `root_packages`, `include_external_packages`, options on `private-modules` other
  than id/name/type/guidance, indirect imports allowed on `core`/`modules-not-app`, and a "May
  import" entry that is not a module. These are additions to AC 4, not changes.
- **`apps/api/README.md` line "Each holds only an `__init__.py` for now"** was made untrue by
  T006, in the section this task edits; corrected (CLAUDE.md: fix a doc that disagrees with the
  code).
- **`docs/process/testing.md`** also gains `make imports` in the "plus `make lint`, ..." target
  list (line 33), beyond the listed edits.

### `make verify` output
Run on `fb17d97` (the code of the final commit; the final commit adds only this output). Trimmed
to each stage's summary lines; the `imports` stage printed all 15 contract lines, each `KEPT`.
```
$ make verify
== doctor ==
== lint ==
All checks passed!
49 files already formatted
== typecheck ==
Success: no issues found in 45 source files
== imports ==
Analyzed 28 files, 18 dependencies.
Contracts: 15 kept, 0 broken.
== test ==
238 passed, 1 warning in 23.08s
packages/api-contracts: Tests 2 passed (2) · packages/ui: Tests 7 passed (7) · apps/web: Tests 125 passed (125)
== secrets ==
INF no leaks found
== integration ==
Success: no issues found in 4 source files
114 passed, 1 warning in 10.56s
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==
contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
✓ Compiled successfully
RESULT: pass
```
The warning is the existing `StarletteDeprecationWarning` from `fastapi.testclient`, not new.
Tenant isolation and LLM replay are SKIP, not pass.

The first run after the merge ended `RESULT: fail at integration`: this worktree's `.env` predated
T006, whose integration stage refuses a `DATABASE_URL` that connects as `postgres`. `make status`
showed the stack healthy; `make up` printed "Stack is already running; not restarting it." and
`updated: DATABASE_URL` (it applies no migration). The run above followed.

### Not done / open questions
- **AC 2's "with Docker stopped" was not run literally.** The stack is shared with other sessions
  and the orchestrator forbade stopping it. Shown instead: `make imports` passes with Docker
  unreachable (`DOCKER_HOST=unix:///nonexistent.sock`), with no `.env` and without
  `DATABASE_URL`; lint-imports builds its graph from source files only.
- The worker contract (Open question 2) is not built, per the orchestrator.
- `HANDOFF.md` line about the stage list is now stale (out of scope; the orchestrator updates it).

### Fix pass
One pass for every finding in both review tables. Commits: `d502459` (config, Makefile,
tests), `c9aba01` (docs), and this build log. No change under `apps/api/src`; no merge of
`main`; the stack was not touched.

| Finding | What fixed it | Commit |
|---|---|---|
| Code #1 (major) | A 16th contract, `init-files` (forbidden): `source_modules = ["aibos_api", "aibos_api.modules"]`, `as_packages = false`, `forbidden_modules = ["aibos_api.modules.**"]`. The parity test now rejects any top-level entry of `aibos_api` other than `__init__.py`, `app.py`, `py.typed`, `core/` and `modules/` (case b), and any plain file in `modules/` (the same hole one level down: `modules/helpers.py`). There are runtime cases for (a) a `modules/__init__.py` re-export and (c) `aibos_api/__init__.py` importing `brain` or `brain.probe`; each breaks only `init-files`. Real tree: `Contracts: 16 kept, 0 broken.`, with T006's identity code included. | `d502459` |
| Code #2 / QA #1 (major) | `expected_contracts()` lists every option each contract may set; the parity check reports any other option (`as_packages`, `ignore_imports`, ...) and any wrong value. `[tool.importlinter]` may hold only `root_package` and `contracts`, so `exclude_type_checking_imports` fails. `test_each_module_contract_is_checked` is parametrized over the 12 modules: each imports the first module its row does not allow, and only its contract may break (about 2 s). | `d502459` |
| QA #2 | `find_cycle()`: the parity check names a cycle (drift case: proposals added to brain's cell gives `brain -> proposals -> brain`). | `d502459` |
| QA #3 | The parser raises `module 'brain' has two rows in section 3`. | `d502459` |
| QA #4 | The recipe is `lint-imports pyproject.toml --no-cache --no-logo`. | `d502459` |
| QA #5 | `test_gate_runs_imports_between_typecheck_and_test` reads `verify.sh` (`typecheck` < `imports` < `test`) and the `Makefile` recipe (`lint-imports pyproject.toml --no-cache`). | `d502459` |
| QA #6 | Covered by the Code #1 runtime cases. | `d502459` |
| QA #7 | A `modules/<dir>/` without `__init__.py` is reported: `modules/billing has no __init__.py, so it is not analysed`. | `d502459` |
| QA #8 | Dynamic imports are listed as unseen in the reference, the API README and the `pyproject.toml` comment. | `c9aba01` |
| Code #3 | Removed: the duplicate `ignore_imports` check, the overlapping id, count and name checks (now one comparison against `expected_contracts()`), the duplicate-id check, the duplicated baseline copy code (`Tree.copy_to`), `test_parser_reads_qualifiers_and_none`, and the drift lambdas and helpers (the drift cases are now anchor/replacement data). | `d502459` |
| Code #4 | The reference now says workers are not analysed because `root_package = "aibos_api"`, and that `include_external_packages` only adds third-party packages. | `c9aba01` |
| Code #5 | The README bullet now says that a chain through modules a module may import is fine and why. It adds the `init-files` rule and the closed layout, and lists dynamic imports under "does not check". | `c9aba01` |

**Deviation from the requested fix.** The fix the reviewer checked forbade the 12 modules by name.
On 2.17, `as_packages = false` also applies to the forbidden side, so a forbidden
`aibos_api.modules.brain` then means the `__init__` alone. I ran it on a scratch copy with a
contract of each form. With `aibos_api/__init__.py` holding
`from aibos_api.modules.brain import service`:
```
A12 KEPT        # the 12 names
STAR BROKEN     # aibos_api.modules.**
```
Both broke on the `modules/__init__.py` re-export, and both kept the real tree. So `init-files`
uses `aibos_api.modules.**`, which also covers modules added later. The parity check pins that
exact value.

**Size.** The test file is 617 lines (was 553), with 43 tests (was 21): 10 drift cases, 12
per-module cases, 3 `init-files` cases, the duplicate-row check and the gate-wiring test. The
removed duplication paid for part of it, but the file still grew by 64 lines.

**Mutation check, by hand on a scratch copy.** `as_packages = false` added to `module-tools`,
with `tools/probe.py` importing `llm` (the per-module case for tools): the mutated config prints
`tools ... KEPT`, `Contracts: 16 kept, 0 broken.`, and the real config prints `tools ... BROKEN`.
So `test_each_module_contract_is_checked[tools]` fails on that mutation, as does the parity
drift case.

**Tests.**
```
$ uv run --locked --all-packages pytest apps/api/tests/test_import_boundaries.py -q
43 passed in 5.64s     (slowest single test 0.20 s)
$ env -u DATABASE_URL make imports
COLUMNS=120 uv run --locked --all-packages lint-imports pyproject.toml --no-cache --no-logo
Analyzed 28 files, 18 dependencies.
...
aibos_api and aibos_api.modules __init__ files import no module KEPT
...
Contracts: 16 kept, 0 broken.
```

**AC 12 again**, on `c9aba01`, with the same `identity/probe.py`:
```
$ make verify
== doctor ==
== lint ==
All checks passed!
== typecheck ==
Success: no issues found in 46 source files
== imports ==
COLUMNS=120 uv run --locked --all-packages lint-imports pyproject.toml --no-cache --no-logo
identity imports no other module (overview §3) BROKEN
Contracts: 15 kept, 1 broken.
aibos_api.modules.identity is not allowed to import aibos_api.modules.brain:
-   aibos_api.modules.identity.probe -> aibos_api.modules.brain (l.1)
RESULT: fail at imports
$ rm apps/api/src/aibos_api/modules/identity/probe.py
$ git status --porcelain
$
```

**Counts that changed.** The brief and the first build log say 15 contracts; there are now 16.
The tests read 16 (`test_config_matches_the_overview_table`, the real-tree and legal cases).
The API README says 16. No other doc stated a count.

**`make verify` after the fix pass**, run on `ff1e707`. The final commit adds only this
paragraph.
```
$ make verify
== doctor ==
== lint ==
All checks passed!
49 files already formatted
== typecheck ==
Success: no issues found in 45 source files
== imports ==
Contracts: 16 kept, 0 broken.
== test ==
260 passed, 1 warning in 25.85s
packages/api-contracts: Tests 2 passed (2) · packages/ui: Tests 7 passed (7) · apps/web: Tests 125 passed (125)
== secrets ==
INF no leaks found
== integration ==
Success: no issues found in 4 source files
114 passed, 1 warning in 10.54s
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==
contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
✓ Compiled successfully
RESULT: pass
```

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Checked: the 12 forbidden sets against the §3 May-import column, by hand, row by row (all exact;
core has no module, module → core allowed); `make imports` (exit 0, `Contracts: 15 kept, 0
broken.`, `git status --porcelain` empty afterwards); `uvr pytest apps/api/tests/test_import_boundaries.py -q`
(21 passed in 2.90 s); `verify.sh` order and `run_stage` convention; `make help`; `.PHONY`;
`uv.lock` diff (no removed lines); scope (no path under `apps/api/src`, `.github/`,
`scripts/stack.sh`, `supabase/`, `.gitignore`, `tasks/BOARD.md` or `HANDOFF.md`); the docs grep
for AC 13 and for other stale stage lists (only `HANDOFF.md`, out of scope). I did not run
`make verify` (shared stack); the verifier does.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `pyproject.toml:75-79` (the per-module contracts, `allow_indirect_imports = true`); `apps/api/tests/test_import_boundaries.py:91` | `allow_indirect_imports = true` lets an illegal module → module dependency pass when the chain runs through code that is neither a module, `core` nor `app`. No contract checks `aibos_api/__init__.py`, `aibos_api/modules/__init__.py` or a new top-level file such as `aibos_api/shared.py`. A module can import one of these, and the file then imports any module. The Risks section's claim that "an illegal edge still fails, because every direct edge is checked by its own module's contract" holds only when both ends are modules. Cycles the table forbids pass the same way (brain → `aibos_api.shared` → proposals → brain). | On a scratch copy run with `PYTHONPATH=<copy>/src lint-imports pyproject.toml --no-cache`. (a) Append `from . import brain` to `modules/__init__.py`, and add `identity/probe.py` with `from aibos_api import modules` / `X = modules.brain`: `Contracts: 15 kept, 0 broken.`, exit 0. (b) Add `aibos_api/shared.py` with `import aibos_api.modules.brain`, and `identity/probe.py` with `import aibos_api.shared`: 15 kept, exit 0. (c) Append `from aibos_api.modules import brain` to `aibos_api/__init__.py`, and have identity do `import aibos_api`: 15 kept, exit 0. Fix I checked: a 16th forbidden contract with `source_modules = ["aibos_api", "aibos_api.modules"]`, `as_packages = false`, and the 12 modules as `forbidden_modules`. It breaks (a) and (c) (`15 kept, 1 broken`), and the real tree stays at 16 kept. For (b), the parity test can assert that the top level of `aibos_api` is exactly `__init__.py`, `app.py`, `core/` and `modules/`. Or document the gap in the README, the reference file and overview §3 as a known limitation. | fixed in d502459 (`init-files` contract + closed-layout check; orchestrator re-ran case (a): `init-files` BROKEN) |
| 2 | minor | `apps/api/tests/test_import_boundaries.py:129-150, 164-180` | The parity check does not reject `as_packages` (or any other unexpected key) on the `module-*`, `core` and `modules-not-app` contracts, though it does for `private-modules` (line 188). With `as_packages = false`, a contract checks only the two `__init__` files, so almost every real violation passes, and both the parity test and `make imports` stay green. | Add `as_packages = false` under `source_modules` in `module-identity`, then add `identity/probe.py` with `import aibos_api.modules.brain`. `parity_problems(...)` returns `[]` and lint-imports prints `Contracts: 15 kept, 0 broken.` The same holds for `core`: `parity_problems` returns `[]`. Fix: an allow-list of keys per contract, as for `private-modules`. | fixed in d502459 (per-contract option allow-list) |
| 3 | minor | `apps/api/tests/test_import_boundaries.py` (553 lines; the brief estimated about 180) | The task is about 900 hand-written lines (tests 553, config 249, docs and Makefile about 95) against the ~400-line budget and the brief's own estimate of 360. The config's size is mostly forced, because the brief asks for 15 contracts written out in full. The test file has removable bulk: `ignore_imports` is checked twice, at 179-180 and again at 192-194, so `core` and `modules-not-app` report it twice. Unknown ids (195-201), the contract count (202-205) and the table/contract name diffs (119-124) overlap. The duplicate-id check (103-104) repeats an error that import-linter 2.17 raises itself. The `baseline` fixture (404-416) repeats the `tree` fixture's copy code. `test_parser_reads_qualifiers_and_none` mostly repeats what parity already proves. Roughly 80-100 lines could go without losing a guard. | `git diff --numstat origin/main...HEAD`. To see the duplicate: add `ignore_imports = ["x -> y"]` to `core`; `parity_problems` lists `core: ignore_imports is not allowed` twice. | fixed in d502459 (bulk removed; file still 617 lines with 43 tests) |
| 4 | note | `docs/references/import-linter.md:48-49` | "not `apps/workers` (`include_external_packages` is off)" gives the wrong reason. Workers are not analysed because `root_package = "aibos_api"`. `include_external_packages` only adds third-party packages as graph nodes. | Read against the 2.17 docs for `include_external_packages`. | fixed in c9aba01 |
| 5 | note | `apps/api/README.md:170` | "indirect chains through allowed modules are fine" is true, but readers will take it to mean that no other chain passes. Update this line with whatever finding 1 decides: fix the gap, or list it under "does not check". | See finding 1. | fixed in c9aba01 |

Verdict: changes needed (finding 1)

### QA — `qa-reviewer`

Checked: `uvr pytest apps/api/tests/test_import_boundaries.py -q --durations=5` (21 passed in
2.87 s, slowest 0.18 s); `make test`'s pytest collects all 21 (`testpaths` includes
`apps/api/tests`); `env -u DATABASE_URL make imports` (exit 0, `Contracts: 15 kept, 0 broken.`).
I mutated scratch copies of `pyproject.toml`, overview.md, `aibos_api` and the test file and ran
the copied test file against each. These went red: a forbidden entry dropped from `module-brain`;
`allow_indirect_imports` flipped on `module-snapshots`, on `module-tools` (parity and the chain
case) and on `core`; `private-modules` deleted (7 tests); root `exclude_type_checking_imports =
true` (the TYPE_CHECKING case); `as_packages = false` on `module-identity` (5 AC 6 cases) and on
`core` (2 cases); `snapshots` removed from tools' May-import cell. The copy is really analysed:
violation cases need the copy's probe to reach BROKEN, and legal cases assert the file count and
the dependency count. The parser cannot pass on zero rows (fewer than 3 rows raises, and the real
test asserts 12). Config errors cannot pass the stage. I gave lint-imports each of these: no
`[tool.importlinter]`, no contracts, an unknown type, an unknown root package, bad TOML, a
duplicate id and a missing config file. Every one exits 1 and prints no summary, and the
`imports` recipe and `run_stage` pass the exit code on. The tests are hermetic: no stack, no
`.env`, no network. They use `tmp_path` and `--no-cache`. `git status` was clean apart from this
section.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/api/tests/test_import_boundaries.py:129-150` (module-contract checks), `:452-463` (the only runtime per-module case) | 11 of the 12 `module-*` contracts can be switched off without any test failing. Parity has no allow-list of keys for `module-*` contracts, only for `private-modules` at :188. The only runtime violation case is identity's (empty allowed set). So `as_packages = false` on `module-audit` … `module-simulation` makes the contract check only the package `__init__`, and every submodule import goes through. The brief says the real-tree test "catches a contract that silently stops being checked", but it does not here. (Code-review #2 found the same gap. It is major here because the gate passes all tests with a contract switched off.) | Scratch copy: add `as_packages = false` to `module-tools` → `21 passed`. Then add `modules/tools/probe.py` with `import aibos_api.modules.brain` → `tools may import only … KEPT`, `Contracts: 15 kept, 0 broken.`, exit 0 (the real config gives `14 kept, 1 broken`). Fix: an allow-list of keys for every contract in `parity_problems`. A parametrized runtime case per module, each importing one module it may not (12 × ~0.17 s), would also catch any future option that weakens a contract. | fixed in d502459 (option allow-list + one runtime case per module; orchestrator re-ran `as_packages = false` on module-tools: 3 tests fail) |
| 2 | minor | `apps/api/tests/test_import_boundaries.py:91-206` | Nothing checks that the §3 table is acyclic. The overview states "The dependency graph is acyclic", and the brief leaves `acyclic_siblings` out on that premise. A table edit plus a matching contract edit that creates a cycle passes. | Scratch copy: add `proposals` to brain's May-import cell, drop `aibos_api.modules.proposals` from `module-brain`'s forbidden list and rename the contract → `21 passed`, and brain ↔ proposals is now allowed. Fix: a topological-sort check on the parsed table in `parity_problems`. | fixed in d502459 |
| 3 | minor | `apps/api/tests/test_import_boundaries.py:66-74` | `parse_may_import_table` silently overwrites duplicate module rows, so the doc can hold two contradictory rows for one module and the test passes on the last one. | Scratch copy: insert `\| brain \| dup \| x \| identity, audit, llm, tools \|` above the real brain row → `21 passed`. Fix: raise on a repeated module name. | fixed in d502459 |
| 4 | minor | `Makefile:48` | `make imports` passes no config file. import-linter reads `setup.cfg` / `.importlinter` (INI reader) before `pyproject.toml`, but the tests pass `pyproject.toml` explicitly, so nothing checks that the stage runs the contracts the tests checked. Real violations would still fail at `test` (real-tree test), but the `imports` stage would print a pass. | Scratch: a root `.importlinter` with one trivial contract next to the real `pyproject.toml`, then `lint-imports --no-cache --no-logo` → `Contracts: 1 kept, 0 broken.`, exit 0; the test file still passes. Fix: pass `pyproject.toml` as the positional argument in the recipe (2.17 style), or have a test assert the stage's `15 kept`. | fixed in d502459 |
| 5 | minor | `scripts/verify.sh:24`, AC 3 | AC 3's wiring is proven only by a manual `make verify` run. Deleting `run_stage imports` or moving it after `test` fails no test, and violations would then read `fail at test`, which defeats Decision 1. | Delete line 24 → `make test` and the test file stay green. Fix (cheap): a unit test that reads `verify.sh` and asserts `typecheck` < `imports` < `test`, plus that the `imports` target exists in the `Makefile`. | fixed in d502459 |
| 6 | note | code-review #1 | No test covers the indirect path through non-module code: `aibos_api/__init__.py`, `modules/__init__.py` or a new top-level file. If that finding is fixed by a contract, add a runtime case for it: identity → `aibos_api.shared` → brain must break. | See code-review #1. | fixed in d502459 |
| 7 | note | `apps/api/tests/test_import_boundaries.py:83-88` | `module_packages` sees only directories that have `__init__.py`, and grimp does not analyse a namespace directory either. A `modules/billing/` without `__init__.py` is invisible to parity and to lint-imports. The legal cases' file-count assertion (`result.files == tree.python_files()`) catches it, but only as a bare count mismatch. | Scratch: `modules/billing/x.py` (no `__init__`) importing brain → the 4 legal cases fail with `assert 28 == 29`-style messages; parity and the real-tree test pass. A clearer message would help; no change needed. | fixed in d502459 |
| 8 | note | `docs/references/import-linter.md:44-49` | The known limitations leave out dynamic imports (`importlib.import_module("aibos_api.modules.brain")`, `__import__`), which import-linter cannot see. | Add a probe with `importlib.import_module("aibos_api.modules.brain")` under identity → `15 kept`. | fixed in c9aba01 |

Verdict: changes needed (finding 1)

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Run on `68f73ce` (worktree `t016-import-boundaries-973e91`), 2026-11-28, Node v24.22.3. The
shared stack was already up (`make status` → `STACK: up`); I did not start, stop or reset it.
The fix pass added the 16th contract `init-files`, so "15 kept" in the ACs reads as 16 and
"14 kept, 1 broken" as "15 kept, 1 broken". Scratch copies lived under the session scratchpad
(`.../scratchpad/probes`), run as
`cd $S && PYTHONPATH=$S/src uv run --project <worktree> --locked --all-packages lint-imports pyproject.toml --no-cache --no-logo`.

**Gate on the head**
```
$ make verify
== doctor ==
== lint ==
All checks passed!
49 files already formatted
== typecheck ==
Success: no issues found in 45 source files
== imports ==
COLUMNS=120 uv run --locked --all-packages lint-imports pyproject.toml --no-cache --no-logo
Analyzed 28 files, 18 dependencies.
core imports no module and not aibos_api.app KEPT
modules do not import aibos_api.app KEPT
aibos_api and aibos_api.modules __init__ files import no module KEPT
identity imports no other module (overview §3) KEPT
... (all 12 module-* contracts KEPT)
a module whose name starts with _ is imported only from inside its parent package KEPT
Contracts: 16 kept, 0 broken.
== test ==
260 passed, 1 warning in 25.87s
packages/api-contracts Tests 2 passed (2) · packages/ui Tests 7 passed (7) · apps/web Tests 125 passed (125)
== secrets ==
INF no leaks found
== integration ==
Success: no issues found in 4 source files
114 passed, 1 warning in 10.57s
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==
contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
✓ Compiled successfully in 220ms
RESULT: pass
```
Exit 0. The two `SKIP` stages are not passes; they belong to T009 and T104.

| AC | Result |
|---|---|
| 1 | pass |
| 2 | pass, with a substitute for "Docker stopped" (see below) |
| 3 | pass |
| 4 | pass (16 contracts) |
| 5 | pass |
| 6 | pass (15 kept, 1 broken) |
| 7 | pass |
| 8 | pass |
| 9 | pass |
| 10 | pass |
| 11 | pass (16 kept) |
| 12 | pass, with a note on the probe's exact text |
| 13 | pass |
| 14 | pass |

**AC 1, the dependency**
```
$ grep -n 'import-linter' pyproject.toml
11:  "import-linter>=2.17,<2.18",
$ uv lock --check
Resolved 60 packages in 4ms          (exit 0)
$ uv run --locked --all-packages lint-imports --version
import-linter 2.17
$ git diff --stat origin/main -- uv.lock
 uv.lock | 73 +++++++++  (73 insertions(+), no deletions)
$ git diff origin/main -- uv.lock | grep '^+name\|^+version'
grimp 3.20 · import-linter 2.17 · markdown-it-py 4.3.0 · mdurl 0.1.2 · rich 15.0.0
```
The only other added lines are the root dev group's `{ name = "import-linter" }` and
`{ name = "import-linter", specifier = ">=2.17,<2.18" }`. No line removed, so no existing version
changed. Upload times in the added lines: earliest 2022-08-14 (mdurl), latest
2026-11-18T11:33:10Z (import-linter), so none falls in the 24 hours before 2026-11-28. The build
log lists the same versions and dates.

**AC 2, `make imports` alone, no `.env`, no Docker.** Substitute: the stack is shared by other
sessions, so I did not stop Docker. Instead I moved `.env` out of the worktree and pointed the
Docker client at a socket that does not exist.
```
$ mv .env <scratch>/; test -e .env || echo "no .env present"
no .env present
$ DOCKER_HOST=unix:///nonexistent docker info   → exit 1 (Docker unreachable this way)
$ DOCKER_HOST=unix:///nonexistent env -u DATABASE_URL make imports
...
Contracts: 16 kept, 0 broken.
make imports exit=0
$ mv <scratch>/.env .env; git status --porcelain
(empty; no .import_linter_cache)
```
This shows `make imports` needs neither `.env` nor a Docker connection. It does not literally
show it with the Docker daemon stopped.

**AC 3, the stage in the gate.** The `make verify` output above prints `== imports ==` after
`== typecheck ==` and before `== test ==`, with 16 kept, and ends `RESULT: pass`.
```
$ make help | grep -E 'imports|verify'
    imports         Import-boundary contracts (import-linter, overview section 3); a stage of make verify
    verify          The gate for every task: doctor, lint, typecheck, imports, test, secrets, integration (needs make up), contract check, SKIP lines, build
```

**AC 4, the contracts match the table**
```
$ uv run --locked --all-packages pytest apps/api/tests/test_import_boundaries.py -v
test_config_matches_the_overview_table PASSED
test_parity_check_catches_drift[contract removed] PASSED
test_parity_check_catches_drift[brain removed from proposals' cell] PASSED
test_parity_check_catches_drift[13th package] PASSED
... 7 more drift cases, parser, gate wiring, real tree, 5 identity forms, 12 per-module,
    core x2, modules-not-app, init-files x3, private-modules, missing module, 4 legal cases
43 passed in 5.69s
```
I read the test: `test_config_matches_the_overview_table` asserts 12 table rows, an empty
`parity_problems(...)` (names, forbidden sets, `allow_indirect_imports`, the core,
modules-not-app, init-files and private-modules contracts, and an allow-list of options), and
`len(contracts) == 16`.

**AC 5, the unhappy paths.** The drift cases above run on scratch copies (`tmp_path`) and assert
a named problem. Cases for the three in the brief: `contract removed`,
`brain removed from proposals' cell`, `13th package`, all PASSED. One more by hand on the real
tree, which I then deleted: I added `apps/api/src/aibos_api/shared.py` and ran the parity test.
```
E  Left contains one more item: 'aibos_api/shared.py is outside every contract: move it'
1 failed, 42 deselected
$ rm apps/api/src/aibos_api/shared.py; git status --porcelain   → (empty)
```

**ACs 6 to 11, on scratch copies (my own runs, alongside the tests' cases)**
```
AC6 TYPE_CHECKING (if TYPE_CHECKING: import aibos_api.modules.brain)   exit=1
  identity imports no other module (overview §3) BROKEN
  Contracts: 15 kept, 1 broken.
  -   aibos_api.modules.identity.probe -> aibos_api.modules.brain (l.3)
AC6 relative (from .. import brain)                                     exit=1
  identity ... BROKEN · Contracts: 15 kept, 1 broken. · identity.probe -> brain (l.1)
AC6 lazy (import inside a function)                                     exit=1
  identity ... BROKEN · Contracts: 15 kept, 1 broken. · identity.probe -> brain (l.2)
AC7 core/probe.py imports aibos_api.modules.identity                    exit=1
  core imports no module and not aibos_api.app BROKEN · Contracts: 15 kept, 1 broken.
AC8 modules/audit/probe.py imports aibos_api.app                        exit=1
  modules do not import aibos_api.app BROKEN · Contracts: 15 kept, 1 broken.
AC9 proposals/probe.py imports aibos_api.modules.brain._private         exit=1
  proposals may import only identity, audit, brain (overview §3) KEPT
  a module whose name starts with _ ... BROKEN · Contracts: 15 kept, 1 broken.
  - aibos_api.modules.proposals.probe -> aibos_api.modules.brain._private (l.1)
AC10 modules/llm deleted                                                exit=1
  Module 'aibos_api.modules.llm' does not exist.      (no "kept", no summary line)
AC11 proposals imports brain.service                                    exit=0  Contracts: 16 kept, 0 broken.
AC11 tools -> snapshots.probe -> brain                                  exit=0  Contracts: 16 kept, 0 broken.
AC11 brain/probe.py: from . import _private                             exit=0  Contracts: 16 kept, 0 broken.
AC11 identity imports aibos_api.core.db                                 exit=0  Contracts: 16 kept, 0 broken.
```
In the pytest run, the `import` and `from-import` forms for AC 6, and the same cases for ACs 7 to
11, PASSED. Each uses `assert_only_broken`, which checks `(15, 1)`, a non-zero exit and that every
other contract is KEPT. The legal cases also check the file and dependency counts. The build log
records what a missing `source_modules` entry does (AC 10). The test asserts the
`does not exist.` message.

**AC 12, the manual probe through the real gate**

With the probe exactly as the brief words it, two lines and no blank line between, the gate stops
before `imports`:
```
$ printf 'import aibos_api.modules.brain\nPROBE = aibos_api.modules.brain\n' > apps/api/src/aibos_api/modules/identity/probe.py
$ make verify
== lint ==
I001 [*] Import block is un-sorted or un-formatted
 --> apps/api/src/aibos_api/modules/identity/probe.py:1:1
RESULT: fail at lint
```
That comes from the brief's wording, not the code: ruff wants a blank line after an import block.
With that blank line added (the same two statements):
```
$ printf 'import aibos_api.modules.brain\n\nPROBE = aibos_api.modules.brain\n' > apps/api/src/aibos_api/modules/identity/probe.py
$ make verify            (exit 2)
== doctor ==
== lint ==
All checks passed!
50 files already formatted
== typecheck ==
Success: no issues found in 46 source files
== imports ==
identity imports no other module (overview §3) BROKEN
Contracts: 15 kept, 1 broken.
aibos_api.modules.identity is not allowed to import aibos_api.modules.brain:
-   aibos_api.modules.identity.probe -> aibos_api.modules.brain (l.1)
RESULT: fail at imports
$ rm apps/api/src/aibos_api/modules/identity/probe.py
$ git status --porcelain
(empty)
```

**AC 13, docs**
```
$ grep -rn "Nothing enforces these rules yet\|arrives with T016" --exclude-dir=tasks --exclude-dir=node_modules --exclude-dir=.git .
(no output, exit 1)
```
I checked each listed line:
- `apps/api/README.md` 166–187: what is enforced, how to run one contract by id
  (`--contract module-identity`), what is not checked ((read)/(status), router.py, dynamic
  imports, tests), and "same pull request". Line 159 "Only `app.py` imports it (by convention)"
  is unchanged.
- `docs/architecture/overview.md` 69–72: names `make imports`, import-linter and the gate stage;
  "(read)" and "(status)" are "reviewed by hand, not checked".
- `docs/process/testing.md`: stage 3 is Import boundaries and the stages run 0–10; "(tasks T001,
  T012, T014, T005, T016): stages 0 to 6 ... the build (stage 10)", "Stage 6 (integration".
- `CLAUDE.md:76` lists `make imports`.
- `README.md:56` says "the import-boundary check"; `README.md:58` lists `make imports`.
- `.claude/skills/verify/SKILL.md:9` says "the import-boundary check".
- `docs/references/import-linter.md` is new (59 lines), with its index line at
  `docs/references/README.md:18`.

**AC 14, scope**
```
$ git diff --name-only origin/main
.claude/skills/verify/SKILL.md  CLAUDE.md  Makefile  README.md  apps/api/README.md
apps/api/tests/test_import_boundaries.py  docs/architecture/overview.md  docs/process/testing.md
docs/references/README.md  docs/references/import-linter.md  pyproject.toml  scripts/verify.sh
tasks/T016-import-boundaries.md  uv.lock
$ git diff --name-only origin/main | grep -E '^(apps/api/src|\.github/|scripts/stack\.sh|supabase/|tasks/BOARD\.md|HANDOFF\.md|\.gitignore)'
(no output)
```
Every path is in "Files likely touched". `origin/main` is an ancestor of HEAD.

**Two things the brief did not list that a real developer would do**
1. A dynamic import, `importlib.import_module("aibos_api.modules.brain")`, in `identity/probe.py`
   on a scratch copy: `Contracts: 16 kept, 0 broken.`, exit 0. The import is not caught. This is
   a documented limitation (API README, the reference, the `pyproject.toml` comment), not a
   regression.
2. Relaying through a new top-level file, `aibos_api/shared.py` importing brain, with identity
   importing `aibos_api.shared`, on a scratch copy: `make imports` style run gives
   `16 kept, 0 broken`, exit 0. On the real tree the parity test fails with
   `aibos_api/shared.py is outside every contract: move it` (see AC 5). So the gate catches it,
   but at `RESULT: fail at test`, not at `imports`.

**Definition of done (every task; the task has no tags)**
- [x] Every acceptance criterion is shown working, with evidence above. AC 2 uses a substitute
  for the stopped daemon; AC 12 needed a blank line in the probe.
- [x] `make verify` passes on the branch, `RESULT: pass`, output pasted (2 stages SKIP: T009, T104).
- [x] New behaviour has tests: 43 in `test_import_boundaries.py`, run by `make test`.
- [x] The review panel ran its one round (Code, QA). Both majors and all minors are marked fixed
  in `d502459`/`c9aba01`, and I reproduced their effect: init-files breaks on a relay, the option
  allow-list cases pass.
- [x] Nothing outside scope changed (AC 14). Deviations (16th contract, `aibos_api.modules.**`)
  are explained in the build log's Fix pass.
- [x] No secrets (`gitleaks`: no leaks found), no customer data. I saw no commented-out code in
  the diff.
- [x] Docs the change made untrue are updated (AC 13). `HANDOFF.md`'s stage list is left to the
  orchestrator, as the brief says.
- [ ] Pull request merged with green CI, board row moved to `done`, Outcome section. Not done
  yet: there is no pull request, and this belongs to the orchestrator.

Definition-of-done lines not met:
- "Pull request merged with green CI (`gh pr checks <N>`, run URL in the task file) ... board row
  moved to `done`; task file has its Outcome section." No pull request or CI run exists yet; the
  orchestrator owns this after verification.

---

## Outcome — written by the orchestrator

Draft by the T016 task session. The orchestrator session owns `tasks/BOARD.md`, `HANDOFF.md`
and the merge, and fills "Merged as".

- Merged as: pull request #20, squash-merged by the orchestrator with `make verify` and a
  green `pull_request` run on the final head. `main` was already in the branch through
  `c4a7359`. Orchestrator applied:
  - rows T026 (worker import boundary) and T027 (qualifiers and `router.py`, Phase 1);
  - the HANDOFF lines;
  - a `next-task` skill line: the no-`main`-merge rule is passed to every agent a session
    starts. The builder's merge here happened because it was not.
- What works now: `make imports` (a stage of `make verify`, between typecheck and test) runs 16
  import-linter contracts derived from the overview §3 may-import table. A cross-module import
  the table does not allow ends the gate with `RESULT: fail at imports` (AC 12, Verification).
  `apps/api/tests/test_import_boundaries.py` (43 tests, about 6 s) fails if the contracts, the
  table and the module folders drift apart, if a contract is weakened, or if `verify.sh` drops
  the stage.
- Review: one round (`reviewer`, `qa-reviewer`). Two majors, both fixed in `d502459` and
  re-checked by the orchestrator on scratch copies: Code #1, chains through `__init__` or other
  non-module code passed, now closed by the `init-files` contract and the closed-layout check;
  QA #1, 11 of 12 module contracts could be switched off unseen, now closed by a per-contract
  option allow-list and one runtime case per module. All minors and notes fixed.
- Deviations: the build merged `origin/main` once (`c4a7359`, T006 #19, no conflicts) to check
  T006's identity code against the contracts; the contract count is 16, not the brief's 15
  (`init-files` added in review); the AC 12 probe needs a blank line between its two lines or
  ruff (I001) stops the gate at `lint` first; size is about 990 hand-written lines (tests 617,
  config about 270) against the ~400 budget, accepted because the config is forced by the
  12-row table and the tests are what make the check trustworthy.
- Proposed board rows (numbers for the orchestrator to assign; none `paid` or `owner`):
  - Row T016 → `done`, with "Merged as".
  - **Worker import boundary** — tags none, depends on T016, touches root `pyproject.toml`,
    `apps/api/tests/test_import_boundaries.py`. `root_packages = ["aibos_api", "aibos_workers"]`,
    a contract "`aibos_api` must not import `aibos_workers`", so `private-modules` also stops the
    worker from reaching module internals (ADR-001: the worker calls module services). About 10
    config lines and 2 tests; kept count 17.
  - **Enforce the "(read)" and "(status)" qualifiers and `router.py` imported only by `app.py`**
    — tags none, depends on T016 and on brain, sources and snapshots having real files (Phase 1).
    Forbidden contracts with `as_packages = false` on the named apply-change files, and a
    `protected` contract for `router.py`. Until then they are reviewed by hand (overview §3 says
    so).
  - Optional, minor: a new top-level file in `aibos_api` that relays an import passes
    `lint-imports` and is caught one stage later by the parity test (`fail at test`). It could be
    moved into the stage only by a custom contract; not worth a row unless a reviewer asks.
- Proposed `HANDOFF.md` lines:
  - Line 228 (Environment & Commands, `make verify` stages): "doctor, lint, typecheck, imports,
    test, secrets, integration, ..." and add "`make imports`: the import-boundary contracts
    (ADR-001, overview §3); no stack or `.env` needed."
  - Line 118: "(ADR-001; enforced by `make imports` since T016)".
  - Lines 28, 37–40 and 104: T016 merged; T017 may build.
  - Under "Known gotchas": "Adding a module or changing the §3 may-import table means changing
    the contracts in root `pyproject.toml` in the same pull request; the parity test fails
    otherwise. Dynamic imports (`importlib`) are not seen."
- Docs, rules or skills changed because of what we learned: `apps/api/README.md` (Modules),
  `docs/architecture/overview.md` §3, `docs/process/testing.md`, `CLAUDE.md` Commands,
  `README.md`, `.claude/skills/verify/SKILL.md`, new `docs/references/import-linter.md` (facts
  confirmed against 2.17) with its index line.

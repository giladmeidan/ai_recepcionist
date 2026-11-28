# T021 — Secret scan fails on a shallow clone

| | |
|---|---|
| Phase | 0 (hardening follow-up to T005) |
| Tags | none |
| Depends on | T005 (done) |
| Branch | `task/T021-shallow-secret-scan` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
`make secrets` fails loudly when the repository is a shallow clone, so a dropped `fetch-depth: 0` in CI (or a `--depth` clone) cannot turn the history scan into a one-commit pass. Origin: `tasks/T005-ci.md` QA finding Q2.

### In scope
- A guard at the top of the `secrets` make target: if `git rev-parse --is-shallow-repository` does not print exactly `false`, print one line naming the cause and the fix, and exit non-zero without running gitleaks. This covers `true` and also a `git rev-parse` error (not a git repository), so the scan never silently passes.
- Fix any doc line the change makes untrue (see Files).

Simpler option chosen: the guard lives in the make target, which works on a laptop and in CI because `make verify` calls it. A CI-only step was rejected because it would not protect local runs and could drift from the gate.

### Out of scope
- Any other Makefile line (T019 edits the Makefile in parallel: no `.PHONY`, no help text of other targets). Keep the `secrets: ## gitleaks scan of committed history` line's help comment unchanged.
- Changing gitleaks flags, the pre-commit hook, `.gitleaks.toml`, `scripts/verify.sh` logic, or `fetch-depth: 0` in `.github/workflows/ci.yml` (leave as is).
- Anything under `supabase/`, `apps/`, `core/`, `packages/`; `tasks/BOARD.md`; `HANDOFF.md`.

### Acceptance criteria
1. In a shallow clone (`git clone --depth 1 file://<repo> <scratch>/shallow`, scratch dir from the session scratchpad), `make -C <scratch>/shallow secrets` exits non-zero, prints a single-line message that contains "shallow" and the fix (`git fetch --unshallow`, or `fetch-depth: 0` in CI), and gitleaks is not run (no gitleaks output).
2. In this worktree (a git worktree, full history), `make secrets` exits 0 and gitleaks prints `no leaks found`.
3. In a full normal clone (`git clone file://<repo> <scratch>/full`), `make -C <scratch>/full secrets` exits 0 with `no leaks found`.
4. Not a git repository: running the target's guard where `git rev-parse` fails (e.g. `GIT_DIR=<empty scratch dir>/nope make secrets`, or the Makefile copied into an empty directory) exits non-zero with a clear message and does not run gitleaks. It must not report a pass.
5. `make verify` passes in this worktree (needs `make up` first); the `secrets` stage output shows `no leaks found`.
6. `git diff` of `Makefile` touches only the `secrets` recipe lines (and no other target, `.PHONY` or help comment). `docs/process/testing.md` line 16 and `README.md` line 58 say the scan fails on a shallow clone, if the builder judges the wording needed.

### Files likely touched
- `Makefile` (the `secrets` recipe only)
- `docs/process/testing.md` (line 16, one clause)
- `README.md` (only if the secrets description needs a clause)
- `tasks/T021-shallow-secret-scan.md` (build log, evidence)

### Test plan
Command evidence pasted in the task file's build log for criteria 1 to 5 (scratch clones only, nothing written into the repo). No new test file: the repo has no test directory this change may own without colliding with other modules.

### Review panel
- `reviewer`: always.
- `qa-reviewer`: this changes a `make verify` stage, and the origin was a QA finding. Checks the failure path really fails, the message is one line, and worktrees still pass.
- `security-reviewer`: not needed. It narrows the gate (fails more often), adds no secret handling, and touches no auth, tenant or data paths. If the reviewer disagrees, add it.

### Risks and invariants at stake
- False failure in a worktree or in CI: `--is-shallow-repository` is `false` in worktrees of a full repo; verify it, do not assume.
- Make quoting: `$$` and `$(...)` escaping in the recipe; exit status must propagate (no `-` prefix, no `|| true`).
- Older git: `--is-shallow-repository` needs git 2.15+. A failure or empty output must fail closed (treat anything but `false` as failure).
- No architecture invariant is touched.

### Read first
- `tasks/T005-ci.md` (QA finding Q2, around line 933)
- `Makefile` (`secrets` target), `scripts/verify.sh`, `.github/workflows/ci.yml` line 37
- `docs/process/testing.md`

### Open questions
None. Work can start now.

### Owner approval
Needed? No (no tags, no scope change). Given on: owner approved building it straight away.

---

## Build log — written by `builder`

### What was built
`Makefile` `secrets` recipe: one new first line, `@s=$$(git rev-parse --is-shallow-repository 2>/dev/null); if [ "$$s" != "false" ]; then echo "secrets: not a full git clone (shallow or not a repository), so the history scan would be incomplete; run: git fetch --unshallow (in CI keep fetch-depth: 0 on actions/checkout)" >&2; exit 1; fi`. The gitleaks line and the `secrets: ## ...` line are unchanged. `docs/process/testing.md` line 16 gained "fails on a shallow clone;". README line 58 left as is (still true). Commit 8858bfe.

### Decisions and deviations from the brief
- Anything other than exactly `false` fails closed (shallow, not a repo, old git, empty output). The message goes to stderr as one line; make adds its own `make: *** [secrets] Error 1` line and exits 2 (non-zero).
- No deviations.

Evidence (scratch clones of commit 8858bfe under the session scratchpad; `git -C <clone> log --oneline -1` printed `8858bfe T021: ...` for both):
```
--- AC1  make -C <scratch>/c/shallow secrets   (clone --depth 1)
secrets: not a full git clone (shallow or not a repository), so the history scan would be incomplete; run: git fetch --unshallow (in CI keep fetch-depth: 0 on actions/checkout)
make: *** [secrets] Error 1
exit=2        (no gitleaks output)
--- AC2  make secrets   (this worktree)
gitleaks git --redact --no-banner .
INF 43 commits scanned.
INF no leaks found
exit=0
--- AC3  make -C <scratch>/c/full secrets   (full clone)
INF 27 commits scanned.
INF no leaks found
exit=0
--- AC4  GIT_DIR=<scratch>/c/empty/nope make secrets
secrets: not a full git clone (shallow or not a repository), ... (same line)
make: *** [secrets] Error 1
exit=2
--- AC4b Makefile copied into an empty dir, make secrets
same message, exit=2   (no gitleaks output)
```

### `make verify` output
Exit 0. Stage headings and key lines:
```
== secrets ==
INF no leaks found
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
RESULT: pass
```

### Not done / open questions
None. The Makefile diff is one added line inside the secrets recipe.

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

- Merged as:
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:

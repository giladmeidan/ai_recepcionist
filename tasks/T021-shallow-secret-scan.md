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
None. The Makefile diff is only inside the secrets recipe.

### Fix pass (commit fd428ae)
- QA 1: the guard now splits by cause. `true` prints a shallow-clone line with `git fetch --unshallow` (CI: keep `fetch-depth: 0`); any other non-`false` result prints a "could not confirm a full git history (not a git repository, or git failed or is older than 2.15); scan not run" line. Both still exit 1 and never run gitleaks.
- QA 2: AC1 and AC4 re-run against fd428ae in fresh clones, full output, make's exit code captured separately, and `grep -c gitleaks` on the combined output. A scripted check stays a follow-up row (QA 3); no test file added.

```
--- AC1 (clone --depth 1; git log -1 = fd428ae)
exit=2
secrets: this clone is shallow, so the history scan would be incomplete; run: git fetch --unshallow (in CI keep fetch-depth: 0 on actions/checkout)
make: *** [secrets] Error 1
gitleaks mentions: 0
--- AC4a (GIT_DIR=<scratch>/empty/nope make secrets)
exit=2
secrets: could not confirm a full git history (not a git repository, or git failed or is older than 2.15); scan not run
make: *** [secrets] Error 1
gitleaks mentions: 0
--- AC4b (Makefile copied into an empty dir)
exit=2
secrets: could not confirm a full git history (not a git repository, or git failed or is older than 2.15); scan not run
make: *** [secrets] Error 1
gitleaks mentions: 0
--- AC2 (this worktree)   exit=0, "46 commits scanned ... no leaks found"
--- AC3 (full clone)      exit=0, "30 commits scanned ... no leaks found"
--- make verify           exit=0
== secrets ==
INF no leaks found
SKIP tenant isolation - not implemented yet, delivered by T009
SKIP LLM replay - not implemented yet, delivered by T104
RESULT: pass
```

---

## Review — written by the review panel (one round)

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | note | `Makefile:57` | Guard is correct: fails closed on anything but `false` (shallow, non-repo, old git, empty); `$$` quoting right; `exit 1` propagates (make exits 2); message is one line on stderr. Worktree returns `false` and `make secrets` passes (44 commits, no leaks). Diff touches only the secrets recipe plus testing.md line 16. | `make secrets` in this worktree: exit 0. | |
| 2 | note | `Makefile:57` | If `git` is missing from PATH the message says "not a full git clone", slightly misleading but still fails closed. Not worth changing. | n/a | |
| 3 | note | `.github/workflows/ci.yml` | Not changed, as the brief requires. CI relies on `fetch-depth: 0`; the guard now catches a regression there. | n/a | |

No blockers or majors. Checked: brief criteria 1 to 6 against the diff, make quoting and exit status, worktree behaviour, scope, doc wording (README line 58 left as is, still true).

Verdict: ready for verification.

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `Makefile:57` | The message says "(shallow or not a repository)" and always advises `git fetch --unshallow`, which is the wrong fix when the directory is not a repository (a tarball export, for example). The line is also long (about 190 characters). | `cd <empty dir with the Makefile copied in> && make secrets`: it prints the unshallow advice, which cannot work there. | fixed in fd428ae (one message per cause; orchestrator re-ran shallow clone and empty dir: both exit 2 with the right line) |
| 2 | minor | build log, AC1/AC4 | No assertion that gitleaks did not run. The log says "no gitleaks output", but the pasted failure output is trimmed with "(same line)" and "...". The check is manual and only proves the guard today. If `exit 1` were removed, the next line would run gitleaks and print an error, but nothing automated would catch that. | Delete `exit 1` from the guard. A shallow clone then prints the message and runs gitleaks. The evidence would not be re-run. | evidence part fixed in 02af2ae (untrimmed output, `grep -c gitleaks` = 0); scripted regression check proposed as a follow-up row in the Outcome draft |
| 3 | note | build log | The evidence is a one-time paste. Given the brief's file limits (no test directory may be touched), the choice is acceptable. A follow-up task should add a scripted check, for example a test in `scripts/` or `tests/` that clones with `--depth 1` and asserts a non-zero exit. | | |
| 4 | note | not covered | Cases not in the log. I ran them and they behave correctly (fail closed): a worktree of a shallow clone prints `true` and exits 2; `GIT_DIR` pointing at a shallow repo from a full tree exits 2. Old git (before 2.15) lacks `--is-shallow-repository`, prints the option back, and fails closed. Not covered by the log, but the `!= "false"` test handles it. | | |

What I checked: the guard is the only Makefile change, the gitleaks line is unchanged, `fetch-depth: 0` is still in `.github/workflows/ci.yml:37`, and `testing.md` is updated. In scratch clones, a shallow clone fails with exit 2, and a worktree of a shallow clone also fails with exit 2. The message goes to stderr and is a single line. The pass cases (the worktree and a full clone) are in the build log. I did not re-run `make verify`.

Verdict: ready (no blockers or majors; 2 minor, 2 note).

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output. Verified at HEAD 3aab2f4 on Node 24.22.3. Fresh scratch clones under the session scratchpad `verify/` (`git clone --depth 1 --branch task/T021-shallow-secret-scan file://<worktree>` and a full `git clone`); `git log --oneline -1` in both printed `3aab2f4 T021: record fix status for QA findings`. Result: 6 passed, 0 failed, 0 unverified.

**AC1 pass** (`make -C <scratch>/shallow secrets`, output captured to a file, exit code taken separately)
```
exit=2
secrets: this clone is shallow, so the history scan would be incomplete; run: git fetch --unshallow (in CI keep fetch-depth: 0 on actions/checkout)
make: *** [secrets] Error 1
gitleaks mentions: 0        (grep -c gitleaks on the output)
```
The message is one line, contains "shallow" and both fixes.

**AC2 pass** (`make secrets` in this worktree): exit=0, output has `INF 48 commits scanned.` and `INF no leaks found` (`grep -c "no leaks found"` = 1).

**AC3 pass** (`make -C <scratch>/full secrets`, full clone): exit=0, `INF 32 commits scanned.`, `INF no leaks found` (count 1).

**AC4 pass**
```
GIT_DIR=<scratch>/empty/nope make secrets
exit=2
secrets: could not confirm a full git history (not a git repository, or git failed or is older than 2.15); scan not run
make: *** [secrets] Error 1
gitleaks mentions: 0
Makefile copied into an empty dir, make -C <dir> secrets
exit=2   same message   gitleaks mentions: 0
```

**AC5 pass** (`make status` first: `STACK: up`; then `make verify`, exit=0). Stages in order:
```
== doctor ==  == lint ==  == typecheck ==  == imports ==  == test ==
== secrets ==
INF no leaks found
== integration ==
== tenant isolation ==
SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```
The two SKIP stages are not passes; they belong to T009 and T104, not this task.

**AC6 pass**
`git diff origin/main..HEAD -- Makefile`: one hunk, `@@ -54,6 +54,9 @@`, three added lines inside the `secrets` recipe (the shallow check, the `true` branch, the `elif` branch), the `secrets: ## gitleaks scan of committed history` line and the gitleaks line unchanged as context; no `.PHONY` or other target touched.
`git diff --stat origin/main..HEAD`:
```
 Makefile                          |   3 +
 docs/process/testing.md           |   2 +-
 tasks/T021-shallow-secret-scan.md | 190 +++
 3 files changed, 194 insertions(+), 1 deletion(-)
```
testing.md line 16 now reads "... (fails on a shallow clone; staged changes are scanned by the pre-commit hook)". README left as is, as the brief allows.

**Beyond the brief**
1. A git worktree of a shallow clone (`git -C <scratch>/shallow worktree add <scratch>/swt HEAD`, then `make -C <scratch>/swt secrets`): exit=2, the shallow message, gitleaks mentions 0. Fails as expected.
2. Two clones were scanned from a `file://` source and both worktree and full clone passed (AC2, AC3), so no false failure on a worktree of a full repo.
No tests were added (the brief says none); a scripted regression check is the QA follow-up row, so the failure path is verified only by the manual commands above.

Definition-of-done lines not met: "New behaviour has tests" (no automated test; brief excluded it, QA 3 proposes a follow-up row); the PR merged with green CI, board row `done` and Outcome section lines (the orchestrator's, still open). All other lines met.

---

## Outcome — written by the orchestrator

**Draft by the T021 task session.** The orchestrator owns the board, the handoff, follow-up
numbering, the CI run URL and the merge (workflow.md "One orchestrator, several task sessions").

- Merged as: _(orchestrator fills in)_
- CI `verify` run on the PR head: _(orchestrator fills in)_
- Follow-up tasks proposed (orchestrator numbers them; not on `tasks/BOARD.md` yet):

  | ID | Task | Tags | Depends on | Files | Status |
  |---|---|---|---|---|---|
  | T0xx | Scripted regression check for the `secrets` shallow guard (T021 QA 2, QA 3): a check that makes a `--depth 1` clone and a non-repository directory, asserts `make secrets` exits non-zero, and asserts gitleaks did not run. It replaces the one-time command evidence. Wire it into `make verify` or `make test` | — | T021 | a new script under `scripts/` (or `tests/`) plus one `make verify` stage line | todo |

- Proposed board change: T021 row → `done`.
- Proposed `HANDOFF.md` line: "T021 merged: `make secrets` now fails closed when the clone is
  shallow (`git fetch --unshallow`, or keep `fetch-depth: 0` in CI). Outside a repository, or
  when git fails or is older than 2.15, the scan does not run. So a dropped `fetch-depth: 0` can
  no longer turn the gitleaks history scan into a one-commit pass (T005 QA Q2 closed)."
- Docs, rules or skills changed because of what we learned: `docs/process/testing.md` (verify
  stage 5 says the scan fails on a shallow clone). Nothing else.

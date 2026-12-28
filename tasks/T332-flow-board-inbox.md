---
id: T332
title: See every lane, what it waits for and for how long (`make flow`), and answer everything that waits for you in one list (`make inbox`); the board is generated and a session lands its own finished work
group: process
track: fast
tags: owner
depends:
touches: scripts, Makefile, .github, tasks, docs/process, .claude/skills
status: done
lane: process-v3
branch: task/T332-flow
pr: 183
done: 2026-12-28
waits:
spend:
---
# T332: One list for the owner, a generated board, and lanes that land their own work

## Brief (written by the orchestrator)

### Goal
Phase A tasks A1 to A3 of [dev process v3](../docs/plan/dev-process-v3-plan.md), approved by the owner on 2026-12-28 with its four
choices as written. Two holes close: work stopped on a question to the owner (H1), and every merge editing the same shared files (H5).

### In scope (builder)
1. **Status block**: flat front matter on top of every `tasks/T###-*.md`, exactly the keys above, one line each, no YAML library.
   `status`: todo planned building review verifying done blocked dropped. `blocked` needs `waits`; `done` needs `pr` and `done`.
2. **Move the board's data once.** Every row of today's `tasks/BOARD.md` becomes the block of its task file (a row without a file gets
   a short one). `tasks/BOARD.md` becomes a page that rarely changes: its intro and each section's prose, with a marker line
   `<!-- rows: phase-3 -->` or `<!-- done -->` where a table goes. "Decided by the owner on ..." moves word for word to `tasks/DECIDED.md`.
3. **Inbox**: one file per question, `tasks/inbox/<id>-<slug>.md`, id `T332-1` (or `G-1` when no task owns it). Keys: `id`, `kind`,
   `asked` (UTC), `stops` (what waits, or `nothing`), `go_after`, `status` (open answered defaulted dropped), `answered`, `answer`. Then
   the question in one sentence and a `**Recommendation:**` line. `kind`: `decision` (only the owner), `choice` (easy to undo, goes ahead
   on the recommendation at `go_after`, two hours after `asked`), `check` (the owner tries something), `wording` (Hebrew drafts to read).
   Only `choice` may have `go_after` or become `defaulted`. Today's "Waiting on the owner" rows that are not done become inbox files.
4. **`scripts/flow.py`**, standard library only, **must run on macOS's `/usr/bin/python3` (3.9)**, because hooks call it. GitHub only through
   `gh api` REST (no `gh pr`: cloud machines block GraphQL), a short timeout, and it still prints what it knows when `gh` fails.
   - `check`: validates every block and inbox file; `path: what is wrong`, exit 1. In `make lint`, and a CI step on docs-only pull requests.
   - `board`: renders `tasks/BOARD.generated.md` (git-ignored) from the page and the blocks; `--stdout`.
   - `flow`: one line per lane: task, status, pull request, CI, what it waits for, how long since its last activity. Reads the live files of
     every `git worktree`, then open pull requests with no worktree. Marks `READY` (green, not merged) and `QUIET` (unfinished, no
     activity for an hour). Ends with the slot holder, Haiku spend for 7 days and this month, and inbox counts.
   - `inbox`: every open question across all worktrees and `main`, what stops work first; `--all`. A question seen in two checkouts is
     one question, and the copy that is no longer `open` wins.
   - `ask <task> --kind --question --recommend --stops`: writes the file with the times filled in.
   - `wait <question-id>` / `wait slot`: returns when answered, at `go_after`, or when the slot is free (for `run_in_background`).
   - `slot take|release|show migration --task T###`: one atomic holder for the shared database, kept under `git rev-parse --git-common-dir`,
     so all worktrees see it. A second `take` fails and names the holder; only the holder releases.
   - `answer <question-id> --answer "<the owner's words>"`: finds the live copy (the owning task's branch first), sets `answered`
     and prints the path; refuses a question that is not open. `default <question-id>`: only a `choice`, only after `go_after`.
     (Added by the orchestrator during the build.)
   - `land <pr>`: **reads only, never merges.** Prints the tier and every reason it is not ready, exit 1 if any. Checks: open, not a draft,
     base `main`, from this repository, clean tree, local head = pull request head, not behind `main`, `verify` green on that head from
     app 15368, block says `done` with this number, no blocker or major without `fixed in`/`dropped` in the Review tables, no open `decision` of
     this task, and on the full track a non-empty Verification. Tiers: **guarded** when a changed path is `.github/`, `Makefile`, `scripts/`,
     `.gitleaks*`, `.pre-commit-config.yaml`, `.claude/settings.json`, `.claude/agents/`, `.claude/skills/`, `docs/process/`, or a test that guards CI
     (`test_ci_workflow.py`, `test_docs_only.py`): not ready without `--coordinator-read <head sha>`. **red** when added migration lines drop,
     truncate or delete, disable row security, or grant to `anon`: not ready without an answered `decision` of this task.
   - `quiet --cwd P`: JSON `{"ok": true}` or `{"ok": false, "task", "status", "reason"}`. Not ok only when P is on a `task/T###` branch whose block is
     planned, building, review or verifying and the task has no open question. `brief --cwd P`: at most 40 lines for a new session (open
     decisions, lanes, slot, this checkout's task), under 5 seconds.
5. `make flow`, `make inbox`, `make board`; `.gitattributes` with `merge=union` for `tasks/BEFORE_PILOT.md` and `docs/process/gotchas.md`.

### In scope (orchestrator, same branch): `docs/process/`, `CLAUDE.md`, `HANDOFF.md`, `.claude/skills/`, `.claude/agents/`, `docs/plan/`. Builder: do not touch these.

### Out of scope
Hooks (T333), the lander workflow, review record check beyond the line above, anything in the cloud, any repository setting.

### Acceptance criteria
1. The generated board has every ID of the old board exactly once, with the same status, date and pull request (a script compares; its output is in the build log).
2. Two branches that each finish a task merge into `main` one after the other with no conflict (a test in a throw-away repository).
3. `flow.py check` fails on: a missing key, an unknown key or status, `blocked` without `waits`, a duplicate ID, a `decision` with `go_after`.
4. `land` says not ready, with the reason, for each check above, and names the tier (tests with a fake `gh`).
5. `slot take` from two processes at once has one winner.
6. All commands work under `/usr/bin/python3`; `flow`, `inbox` and `brief` work with `gh` failing.

### Tests
`apps/api/tests/test_flow.py`: throw-away git repositories and a fake `gh` on `PATH`; no network, no stack. Update `test_docs_only.py` or `test_ci_workflow.py`
only for the new CI step.

### Risks
A crash in `flow.py` must never stop a session: the hooks fail open, and `check` is the only command that gates anything.

## Build log (written by `builder`)

Built: `scripts/flow.py` (commands), `flow_files.py` (blocks, inbox, board, check), `flow_land.py`; blocks on 119 existing task files and 6 new
short ones (126 with T332); `BOARD.md` as a page, `DECIDED.md`, 13 inbox files; `make flow|inbox|board`; `flow.py check` in `make lint` and on docs-only CI.
Criterion 1 (script against `origin/main:tasks/BOARD.md`):
`old board: 125 rows, 125 distinct IDs; generated: 126 rows, 126 distinct IDs` · `IDs more than once: old [] new []` · `missing: [] extra: ['T332']`
`same status, date and pull request: 124 of 125` · `differs T327: old=('in review','',[]) new=('done','2026-12-17',['174'])`
`title, tags, depends, touches and status prose kept: 125 of 125 rows`. T327: git log shows 20b67301 (#174) merged; the board was stale.
Decisions and deviations:
- Three files, 1,381 lines, not one of about 700; `pyproject.toml` gets `scripts` on `mypy_path` so the sibling imports type-check (outside `touches`).
- Orchestrator additions built: `answer`, `default`; `quiet` also holds a `done` task that main does not call done, and counts only decision/choice;
  `READY` not on drafts; Red means losing data or opening access (3 of 51 migrations, pinned in a test); `docs/` branches land without a task.
- Red also catches `alter table ... drop <name>` without COLUMN. `delete` means `delete from`, so `on delete cascade` is not Red.
- `brief` makes no GitHub call (it must be under 5 s). `wait` and `brief` choose nothing: `default` records a choice.
- The T318 waiting row was done, so it became no inbox file. Old task files keep their header tables; only TEMPLATE.md lost it.
- Spend counts only `spend:` keys, written from now on: it shows 0.00 for December although earlier runs were paid.
Fix pass (0d885c00, one commit: the parts change together): R1 to R5, R8 to R10, R12, R13, failing tests first. `land` now fails closed.
- Choices where the decision left one: a closed status is exactly `fixed in <hashes>` or `dropped (<id>)`; a verification entry is `AC 3`,
  `Criterion 3` or a row under an `AC` column (a numbered list is not one); "not run" or "unverified" anywhere in Verification stops it,
  so an owner-only criterion names its inbox question instead. A docs/ branch opens Red with a `G-n` decision.
- `tasks/TEMPLATE.md` is read by a test, so `scripts/docs-only.sh` now gives a change to it the full run (and a task branch).
Fix pass results: `test_flow`, `test_ci_workflow`, `test_docs_only` `192 passed`; Red pin unchanged (3 of 51); `make lint`, `typecheck` exit 0.
Limits: the script reads files that agents can write; it stops mistakes, not forgery.
Commands: `uv run pytest apps/api/tests/{test_flow,test_ci_workflow,test_docs_only}.py` -> `142 passed`; `make lint`, `make typecheck`, `make imports`
exit 0 (`Contracts: 26 kept, 0 broken.`); `make test` exit 0
(pytest `6869 passed, 1 skipped`; web `4963 passed`, ui `279`, contracts `5`).
Not run: `make integration`, `tenant-isolation`, `e2e`, `contracts` (nothing they cover changed); the new CI step runs for the first time on the PR.

## Review (one round)

### Code — `reviewer`

Read at b85871a2. Every "seen" below was run with the real script in a throw-away repository and a fake `gh`.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | blocker | `scripts/flow_land.py:93-110`, `:259` | `land` fails open: a review it cannot read counts as a clean review. No check that a review exists at all | Seen, each READY, exit 0: no Review section; the empty table of TEMPLATE.md; `- **blocker** ...` as a bullet; a column named `Sev.` (T203 used it); a table with a blank line in the middle, whose next row is taken as a header, so R2 and R3 (blockers, `not fixed`) vanish; a heading `## Security review`; status `fixed in part, the leak is still there`; a literal `fixed in <commit>`. Not theoretical: 13 of the 55 tasks done since 8 Dec have no graded row `land` can see (T209, T224, T225, T325, T452 ...), and T459's review is bullets with a blocker. Same for the full track: a Verification that says "Not run yet." or holds only a sub-heading passes. Fix: fail closed. Need at least one graded row or an explicit "no findings" verdict; any line in Review that names a blocker or major outside a row it understood is a reason; `fixed in` needs a commit hash | fixed in 0d885c00 |
| R2 | major | `scripts/flow_land.py:274-286` | Any answered decision of the task opens Red, whatever it asked and whatever the owner said | Seen: `drop table public.customers` with a decision answered "No, do not delete it" prints READY, exit 0. An old answer about a button colour does the same. The land skill never tells the agent to read the note. Fix: the question must name the migration file (or the pull request), and Red is never plain READY: ask for `--owner-said <question id>` or similar | fixed in 0d885c00 |
| R3 | major | `scripts/flow.py:453`, `:471-475`; `test_flow.py` (the `choice` with `go_after=stamp()`) | `quiet` tells a session with unfinished work that it may stop. Any open decision or choice of the task is enough | Seen `{"ok": true}` for a `building` task with: a decision that `stops: nothing`; a choice 9 hours past `go_after`, which nothing holds any more (this is H1 again, and a test pins it). Also `status: todo` on a task branch with uncommitted code: the moved rows T232, T236 and T322 start as `todo`, and the fast track in next-task never says to set `building`. The other way: a finished Guarded task that waits for the coordinator's read is held, and only a false question to the owner silences it. Fix: count a question only when `stops` is not `nothing` and a choice only before `go_after`; include `todo` on a task branch | fixed in 0d885c00 |
| R4 | major | `scripts/flow.py:167-184`, `:199-202`; workflow.md "The coordinator"; land skill step 7 | The owner's answer can be lost, and nobody is told to commit it | Seen: T001 is merged, its worktree is still there (as those of T043, T329, T330 and T331 are now). `answer T001-1` run from a docs worktree writes into the old T001 worktree; the docs worktree stays clean; when the old one is removed the question is open again. Of the twelve open questions, nine belong to merged tasks and one to no task. Run from the main checkout, `ask` and `answer` leave an uncommitted file on `main`, where nobody commits. Fix: prefer the task's branch only while its block is not `done` on main, else the caller's checkout; and write down who commits answers and where (a `docs/` branch of the coordinator) | fixed in 0d885c00 |
| R5 | major | `scripts/flow.py:92`, `:205-213`; `scripts/flow_files.py:267-292` | An agent can make a decision go ahead by itself, and a choice sooner than the owner's two hours | Seen: main has T001-1 as `decision`; the lane's copy says `kind: choice` with a past `go_after`; `check` passes, `default T001-1` succeeds, and the owner's inbox says "nothing waits for you". `FLOW_CHOICE_WAIT_HOURS=0.25 flow.py ask` gives 15 minutes; `go_after` equal to `asked` passes `check` and `default`. Changing `decision` to `check` also makes `land` READY over it. The owner approved "after 2 hours". Fix: `decision` in any copy wins; the setting's lower bound is 2; `check` and `default` require `go_after` at least two hours after `asked` | fixed in 0d885c00 |
| R6 | major | `standing-answers.md` "What counts as the owner's answer"; land skill step 5; workflow.md "The coordinator" | Three rules disagree on a Red change, so a lane cannot know whether to merge | standing-answers: an answer is "not a file" and not another session's word, and for Red "the session the owner typed in does the step itself" (the coordinator merges). land skill: put a `decision` in the inbox, do other work until it is answered (then the lane merges). workflow: the coordinator records the answer and "the waiting lane notices by itself", from a file. Fix: say once that an inbox answer recorded by the session the owner typed in counts for ordinary decisions, and name who merges Red | fixed in d278a33c |
| R7 | major | `.claude/skills/land/SKILL.md` steps 3 to 7; next-task "Ship"; db-migration step 6 | No step applies a migration. The land skill releases the slot "if held", but nothing tells the lane to take it, run the zero-skip suite and `migration up` before the merge | Follow `next-task` then `land` for a `schema` task: main has the migration and the shared database does not, so every other checkout breaks on it. The rule is only in workflow.md prose and gotchas.md, and db-migration step 6 still gives it to "the orchestrator ... in a window". Fix: a numbered step after `flow.py land` is clean and before the merge | fixed in d278a33c |
| R8 | major | `scripts/flow_land.py:24-33`, `:244`; `standing-answers.md` Guarded row | "The checks and rules themselves" are Guarded, but the file with the hard rules is not | Seen READY without `--coordinator-read`: `CLAUDE.md` (nothing paid, Haiku only, the invariants), `.claude/rules/*.md`, `pyproject.toml` (ruff, mypy and pytest settings), `tests/tenant-isolation/conftest.py`. A `docs/` branch with `CLAUDE.md` and `docs/product/product_plan.md` is READY, tier Green, with no task and no reviewer, though the product plan changes only with the owner. Also say where the coordinator runs `land`: from an updated main checkout, because in the lane's worktree the pull request's own `flow_land.py` judges itself | fixed in 0d885c00 |
| R9 | minor | `scripts/flow.py:108-112`, `:172-174` | A choice that went ahead leaves `make inbox` at once, and the owner's later "no, undo it" is refused | Seen: `flow: T001-1 is not open: it is defaulted`. Let `answer` overrule `defaulted`, and list defaulted choices of the last days | fixed in 0d885c00 |
| R10 | minor | `scripts/flow.py:220-258` | A slot whose holder is gone looks normally held, and no document says what to do | Seen: worktree removed, `flow` still prints the holder with no mark and `wait slot` never returns. Mark a missing tree, and write that the coordinator releases it (`release --task <holder>` works for anyone) | fixed in 0d885c00 |
| R11 | minor | `CLAUDE.md:12`; `HANDOFF.md:35`; `builder.md:21`; `agents.md:18`; `demo-phase-3.md:267`; `gotchas.md:170` | Leftovers that contradict the new rules | CLAUDE.md tells every session to end with `create-handoff`, but only the coordinator may edit HANDOFF. HANDOFF names `scripts/hooks/report.py`, and builder.md a 30-minute Bash timeout (testing.md says 600000 ms): both exist only after T333. The last three still send people to rows on the board | fixed in d278a33c |
| R12 | minor | `scripts/flow.py:311` | Pull requests are matched by branch name only, and the repository is public | Seen: a fork's pull request from its own `task/T001-x` replaces the real one: `#9 ci green READY` instead of #8, red. Skip heads from another repository (`land` itself does refuse them) | fixed in 0d885c00 |
| R13 | minor | `scripts/flow_land.py:50` | `grant ... to public` is not Red, though it includes `anon` and db-migration forbids both | Seen: `grant select on public.customers to public;` is READY | fixed in 0d885c00 |

Checked, no finding: 125 old board rows are all there once, and only T327 differs (correctly); the task files' text is unchanged under the block;
two takers of the slot; numbering by `ask` across worktrees; Hebrew; `gh` failing; a second `verify` still running; behind `main`; file paging and
renames (right by reading, but no test covers either); the CI step and `make lint` (standard library only, reads only the checkout, and strict
branches keep `main` valid). Accepted: `land` does not look at other legs, so an old green `verify` stays green during a manual rerun.
Ran: `test_flow.py`, all passed. Not run: any whole stage.

Verdict: **changes needed** (1 blocker, 7 majors, 5 minors).

## Outcome (written by the orchestrator)

- The orchestrator read the scripts twice and one fresh reviewer read everything; R1 (a review nobody can read counted as clean) was the reason the second read paid off.
- After the review: a criterion that is `not met` stops a landing until its line names the owner's answered decision (d278a33c).
- Bigger than asked: about 1,720 lines in three scripts, against 700. Kept: every part closes a hole the plan or the review names.
- First landing: `main` has no `flow.py` yet, so the check ran from this worktree; from the next one on, the coordinator runs it from `main`.
- `BEFORE_PILOT.md`: nothing added. The owner's part: `make inbox`.

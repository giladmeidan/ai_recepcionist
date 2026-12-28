---
id: T332
title: See every lane, what it waits for and for how long (`make flow`), and answer everything that waits for you in one list (`make inbox`); the board is generated and a session lands its own finished work
group: process
track: fast
tags: owner
depends:
touches: scripts, Makefile, .github, tasks, docs/process, .claude/skills
status: building
lane: process-v3
branch: task/T332-flow
pr:
done:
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
Limits: `land` reads Review TABLES with a Severity column only (bulleted findings pass); any answered `decision` of the task covers Red (it prints them).
Commands: `uv run pytest apps/api/tests/{test_flow,test_ci_workflow,test_docs_only}.py` -> `142 passed`; `make lint`, `make typecheck`, `make imports`
exit 0 (`Contracts: 26 kept, 0 broken.`); `make test` exit 0
(pytest `6869 passed, 1 skipped`; web `4963 passed`, ui `279`, contracts `5`).
Not run: `make integration`, `tenant-isolation`, `e2e`, `contracts` (nothing they cover changed); the new CI step runs for the first time on the PR.

## Review (one round)

## Outcome (written by the orchestrator)

---
name: next-task
description: Run one task from tasks/BOARD.md through the full loop - plan, build, review, verify, ship. Use when the owner says "next task", "continue", "do T###", or asks to keep building.
argument-hint: "[task-id]"
---
Run one task through the loop defined in `docs/process/workflow.md`. You are the orchestrator.
Task: $ARGUMENTS (if empty, pick the first `todo` row on `tasks/BOARD.md` whose dependencies are `done`).

## 0. Orient
Read `HANDOFF.md` and `tasks/BOARD.md`. If a task is already `building`, `review` or `verifying`,
finish that one first. If the chosen task is tagged `paid` or `owner`, ask the owner before anything else.

## 1. Plan
Start the `planner` agent with the task ID. When it returns, read the brief yourself.
- Tagged `schema`, `security`, `paid`, `owner`, or it changes scope → show the owner the goal,
  scope and acceptance criteria and wait for a yes.
- Otherwise continue. Set the board row to `planned`.

## 2. Build
Start the `builder` agent with the task file path. Set the row to `building`.
Every task has its own branch `task/T###-slug` in its own git worktree, created from the latest
`origin/main` before planning (workflow "One task, one branch, one worktree"). Never build in the
main checkout or on another task's branch. Two builders run at once only when the parallel rules
in the workflow doc all hold.

## 3. Review
Confirm the review panel the brief proposes against `docs/process/workflow.md` ("The review
panel"): `reviewer` always; `security-reviewer`, `qa-reviewer`, `ux-reviewer`, `eval-engineer`
and any other specialist as the task's tags and diff require. Add an agent if the diff touches
more than the brief said; never drop a required one. Start every panel agent with the task file
path, all in parallel on the same commit. Set the row to `review`.
There is **one review round per task**, however many agents are on the panel. No panel agent
runs again on the same task.
- Blockers or majors from any panel agent → send them all back to the same builder in one fix pass. Then check the fix yourself:
  read the fix diff against each blocker and major and confirm it is addressed. Record the result
  under each finding in the Review section (`fixed in <commit>` or `not fixed`). Do not restart
  the reviewer.
- The builder disputes a blocker or major, cannot fix it, or the fix does not address it → stop
  and bring it to the owner.
- Minors → fixed in the same fix pass. One that can wait joins an open row for the same area, or
  becomes a new row only if it is task-sized or has a different deadline (workflow.md "Sizing and
  slicing").

## 4. Verify
Start `verifier`. Set the row to `verifying`. A failed or unverified criterion goes back to the
builder, then to the verifier again. It does not trigger a second review round.

## 5. Ship
Only when review is clean and every criterion has evidence:
1. Read the diff summary and the evidence yourself. Agent reports are claims; check them.
2. Open a pull request from `task/T###-slug`; the body links the task file and pastes the evidence.
3. If `main` moved since the branch was cut: `git fetch && git merge origin/main` (never rebase or
   force-push a pushed branch), keep both sides in `tasks/BOARD.md` and `HANDOFF.md`, run
   `make verify`, and have the verifier recheck on the merged commit.
4. On the branch, in one last commit: write the Outcome section of the task file ("Merged as" to be
   filled in), set the row to `done`, add follow-up rows, and update `HANDOFF.md`. Push normally.
5. Merge (squash) when CI is green and the evidence is checked; do not ask the owner for approval
   to merge. Check CI with `gh pr checks <N>`: the `verify` job must pass on the latest push, and
   its run URL goes into the task file. A run that did not start is not green, and a `SKIP`
   stage is not a pass for that stage. Also run `make verify` yourself on the head you merge.
   If there is no GitHub remote yet, say so and ask the owner how to proceed. Then delete the
   remote branch, archive the task's session if it ran in its own, and remove the worktree and
   local branch.
   - When this task runs as a session started by an orchestrator session (workflow.md "One
     orchestrator, several task sessions"), the orchestrator owns steps 3 to 5 and the
     bookkeeping. Open the pull request (step 2), put proposed follow-up rows and handoff lines in
     the task file's Outcome draft instead of editing `tasks/BOARD.md` or `HANDOFF.md`, report the
     URL and evidence to the orchestrator, and stop. Do not merge `main` in, merge, or clean up.
     Pass this rule to every agent you start (builder, verifier, reviewers): they do not merge
     `main` in either. If the build needs code that is on `main`, ask the orchestrator.

## Report to the owner
Three or four lines: what now works, how they can see it, what is not done, what is next.
No file lists unless asked.

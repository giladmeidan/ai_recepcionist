---
name: next-task
description: Run one task from tasks/BOARD.md from brief to merge, on its track (fast or full). Use when the owner says "next task", "continue", "do T###", or asks to keep building.
argument-hint: "[task-id]"
---
Run one task as defined in `docs/process/workflow.md`. You are the orchestrator.
Task: $ARGUMENTS (if empty, pick the first `todo` row on `tasks/BOARD.md` whose dependencies are `done`).

## 0. Orient
Read `HANDOFF.md` and `tasks/BOARD.md`. If a task is already `building`, `review` or `verifying`,
finish that one first. If the chosen task is tagged `paid` or `owner`, ask the owner before anything else.

Check the row's track against workflow.md "Two tracks". When in doubt, it is full.

Create the branch `task/T###-slug` in its own git worktree from the latest `origin/main` (workflow
"One task, one branch, one worktree"). Never build in the main checkout or on another task's branch.

## Fast track
1. **Brief.** Write it yourself from `tasks/TEMPLATE.md`, 60 lines at most: goal, in and out of scope,
   acceptance criteria, files, tests. Look at the code first. Take in the entries of
   `tasks/BEFORE_PILOT.md` whose trigger is this task. A question only the owner can answer is asked now.
2. **Build.** Start `builder` with the task file path. When it reports, push the branch and open the
   pull request as a draft (`gh pr create --draft`), so CI runs the whole gate while the review runs.
3. **Review.** Start `reviewer`, once, without waiting for CI. Send every blocker and major back to the same builder in one fix
   pass, with the tiny minors, and check each fix against its finding yourself.
4. **Look.** If a screen changed, open it yourself: Hebrew, phone and desktop.
5. **Ship** (below). There is no planner, no panel and no verifier.

If the builder or the reviewer finds that the task touches the full-track list, switch to the full
track: add the missing reviewers, and the verifier.

## Full track
1. **Brief.** Start `planner` with the task ID and read the brief yourself. Tagged `schema`, `security`,
   `paid` or `owner`, or it changes scope → show the owner the goal, scope and acceptance criteria, and
   wait for a yes. Otherwise continue. Set the row to `planned`.
2. **Build.** Start `builder` with the task file path and set the row to `building`. Give a brief with
   steps one step at a time; use a fresh builder when the context is full. Nobody runs `make verify` locally: when the last
   step reports, push the branch and open the pull request as a draft (`gh pr create --draft`), so CI runs
   the whole gate while the panel reviews. A red stage goes back to the builder with the review findings.
3. **Review.** Start the panel without waiting for CI. Confirm the panel against workflow.md "The review panel": add an agent if the diff touches
   more than the brief said, never drop a required one. Start them all in parallel on the same commit, and
   set the row to `review`. One round; nobody runs again. Blockers and majors from everyone go to the
   same builder in one fix pass; read the fix diff against each finding and record `fixed in <commit>` or
   `not fixed`.
4. **Verify.** Start `verifier` and set the row to `verifying`. A failed criterion goes back to the builder,
   then to the verifier again. It does not start a second review.

## Both tracks
- What happens to a finding: workflow.md "What happens to a finding". Minors never become board rows.
- The builder disputes a blocker or major, cannot fix it, or the fix does not address it → stop and
  bring it to the owner.
- Two builders run at once only when the parallel rules in the workflow doc all hold.

## Ship
1. Read the diff summary yourself. Agent reports are claims; check them.
2. On the branch, in one last commit: write the Outcome section (10 lines at most), move the row to the
   board's Done table, add the `tasks/BEFORE_PILOT.md` entries, and rewrite the lines of `HANDOFF.md`
   that changed (one page, 60 lines at most).
3. Finish the draft pull request from `task/T###-slug` and mark it ready (`gh pr ready <N>`). Its body
   links the task file and says in a few lines what now works. Put its number in the Done table and the Outcome, and push.
4. If `main` moved: `git fetch && git merge origin/main` (never rebase or force-push a pushed branch), keep
   both sides in `tasks/BOARD.md`, and push. CI tests the merged commit.
5. Merge (squash) when the `verify` job is green on the latest push (`gh pr checks <N>`); do not ask the
   owner. Do not run `make verify` again. A run that did not start is not green, and a `SKIP` stage is
   not a pass. No docs pull request follows the merge.
6. Delete the remote branch, archive the task's session if it ran in its own, and remove the worktree and
   the local branch.

When this task runs as a session started by an orchestrator session (workflow.md "One orchestrator,
several task sessions"), stop after opening the pull request. Put the proposed board, `BEFORE_PILOT.md`
and handoff lines in the task file's Outcome draft instead of editing those files, report the URL, and do
not merge `main` in, merge, or clean up. Pass this rule to every agent you start. If the build needs code
that is on `main`, ask the orchestrator.

## Report to the owner
Three or four lines: what now works, how they can see it, what is not done, what is next.
No file lists unless asked.

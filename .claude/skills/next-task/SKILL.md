---
name: next-task
description: Run one task, or a lane of related tasks, from brief to merged, on its track (fast or full). Use when the owner says "next task", "continue", "do T###", or asks to keep building.
argument-hint: "[task-id]"
---
Run one task as defined in `docs/process/workflow.md`. You are its orchestrator, and you take it all the way to merged.
Task: $ARGUMENTS (if empty, the first `todo` task of `make board` whose dependencies are `done`). With several tasks you are a
**lane** (workflow.md "Coordinator and lanes"): one after another, and a blocked one never stops the next.

## 0. Orient
Read `HANDOFF.md`, `docs/process/standing-answers.md` and `make flow`. If a task of yours is already `building`, `review` or
`verifying`, finish that one first. Another lane's task is not yours, unless its lane is `QUIET` and does not answer.
If the chosen task is tagged `paid` or `owner`, ask the owner before anything else.

**Ask once.** For every task of the lane, write down now the questions that only the owner can answer, each with a recommendation, and
show them as one list (inbox files, `flow.py ask`). Later questions go to the inbox too; go on with what does not depend on them.

Check the task's track against workflow.md "Two tracks". When in doubt, it is full. Keep the status block current:
`status`, `lane`, `branch`, `pr`, `waits`.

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
   wait for a yes. Otherwise continue. Set `status: planned`.
2. **Build.** Start `builder` with the task file path and set `status: building`. Give a brief with
   steps one step at a time; use a fresh builder when the context is full. Nobody runs `make verify` locally: when the last
   step reports, push the branch and open the pull request as a draft (`gh pr create --draft`), so CI runs
   the whole gate while the panel reviews. A red stage goes back to the builder with the review findings.
3. **Review.** Start the panel without waiting for CI. Confirm the panel against workflow.md "The review panel": add an agent if the diff touches
   more than the brief said, never drop a required one. Start them all in parallel on the same commit, and
   set `status: review`. One round; nobody runs again. Blockers and majors from everyone go to the
   same builder in one fix pass; read the fix diff against each finding and record `fixed in <commit>` or
   `not fixed`.
4. **Verify.** Start `verifier` and set `status: verifying`. A failed criterion goes back to the builder,
   then to the verifier again. It does not start a second review.

## Both tracks
- What happens to a finding: workflow.md "What happens to a finding". Minors never become board rows.
- The builder disputes a blocker or major, cannot fix it, or the fix does not address it → a `decision` in the inbox, and the lane's
  next task meanwhile.
- Waiting for CI, an answer or the slot happens in the background, never by going quiet and never in a sleep loop.
- Up to four builders run at once, and only when the parallel rules in the workflow doc all hold.

## Ship
Use the `land` skill: bookkeeping in the status block and Outcome, `main` in once, CI, `flow.py land <N>`, merge, clean up. Then the lane's
next task.

## Report to the owner
Three or four lines: what now works, how they can see it, what is not done, what is next.
No file lists unless asked.

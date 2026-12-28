---
name: land
description: Land a finished task pull request on main - check it is ready, bring main in once, wait for CI, merge, clean up. Use when a task is built, reviewed and (full track) verified, or when asked to merge or land a pull request.
argument-hint: "[pull request number]"
---
Land pull request $ARGUMENTS. The session that built the task lands it; the rules are in `docs/process/standing-answers.md`, "Who lands a change".

1. **Read the diff yourself**: `git diff origin/main...HEAD --stat`, then every file that is not a test or generated. Agent reports are claims.
2. **Bookkeeping, in one last commit**: the Outcome section (10 lines at most); in the status block `status: done`, `pr`, `done` (today) and
   `spend`; entries for `tasks/BEFORE_PILOT.md`; new Hebrew as one `wording` question; what only the owner can try as one `check` question.
   Do not touch `HANDOFF.md` or `tasks/BOARD.md`. `python3 scripts/flow.py check` passes.
3. **Bring `main` in, once**: `git fetch && git merge origin/main`, never a rebase or a force push. Regenerate what is generated
   (`make contracts`). If both sides touched the web app, run its typecheck and unit tests. Push, and mark the pull request ready.
4. **Wait for CI in the background** (`gh pr checks <N> --watch` with `run_in_background`, or the app's Auto-fix) and do something else: the next
   task's brief. A red leg: read the first real error. In tests this branch does not touch, one re-run of that leg; twice red is a bug to fix.
5. **Ask the script**: `python3 scripts/flow.py land <N>`. It prints the kind (Green, Amber, Guarded, Red) and everything missing.
   - *Guarded*: send the coordinator the number and one line on what changed in the checks; it reads the diff and runs the same command with
     `--coordinator-read <head sha>`. A new push needs a new read. Take other work meanwhile. The coordinator's own Guarded work is read
     by a fresh `reviewer` first.
   - *Red*: a `decision` in the inbox, and other work until it is answered.
   - *Behind `main`*: back to step 3.
6. **Merge exactly what was checked**: `gh pr merge <N> --squash --match-head-commit <head sha>`. Do not ask the owner.
7. **Clean up**: delete the remote branch, release the slot if held (`flow.py slot release migration --task T###`), remove the worktree and the
   local branch once `git status` there is clean. Never remove a worktree you did not make.
8. **Take the lane's next task.** Report to the owner only when the lane is empty: what works now, how to see it, what is not done.

If the merge is refused by a permission check, do not try another way: put a `decision` in the inbox that names the pull request.

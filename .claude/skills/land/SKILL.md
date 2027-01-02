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
   task's brief. A red leg: read the first real error. In tests this branch does not touch, one re-run of that leg
   (`gh run rerun <run id> --failed` keeps the green ones); twice red is a bug to fix. A leg stuck in a setup step for over 6 minutes: `gh run cancel`, wait until it has ended, then the same.
5. **Ask the script**: `python3 scripts/flow.py land <N>`. It prints the kind (Green, Amber, Guarded, Red) and everything missing.
   - *Behind `main`*: back to step 3.
   - *Guarded, and nothing else missing*: stop here. The coordinator sees "coordinator reads #N" in `make flow`; it reads and merges it
     (below). Take the lane's next task; clean up when it is merged. A new push needs a new read.
   - *A criterion or quality mark is not met*: a `decision` in the inbox; after a yes, its id goes on that line of the Verification.
   - *Red*: a `decision` in the inbox that names the pull request and says exactly what is deleted, spent or loosened. Take other work. The session
     the owner answers in merges it, with `--owner-said <question id>`.
6. **A migration?** Now, not earlier: `make up STACK=main` if this worktree tested on the second stack (the next command refuses otherwise); `flow.py slot take migration --task T###`; apply it to the shared database (`pnpm exec supabase --agent no
   migration up`, never a reset) and run the zero-skip suite with the `REQUIRE_*` flags (`docs/process/gotchas.md`, "Applying a migration"). It fails:
   fix it with the slot still held, and merge nothing. The slot is taken: other work, or `flow.py wait slot` in the background, then step 3 again.
   **One failed test is not a whole repeat.** When every stage ran to its end with no skip (`make verify` stops at the first red one: run the rest), exactly one test failed, and
   this branch does not touch it, repeat only its group: `make integration INTEGRATION_GROUP=<group>`, `make tenant-isolation TENANT_ISOLATION_GROUP=<group>`, or its stage. Once, on
   the same commit, with the same flags and no limit changed. All green with no skip: go on, and write both runs into the task file. Red again: keep the slot, merge nothing, ask at once.
   A migration older than one already applied needs `migration up --include-all`.
   **On a cloud machine stop here:** its slot and database are its own, so this step would prove nothing. Say so; a session on the Mac does steps 6 to 8.
7. **Merge exactly what was checked**: `gh pr merge <N> --squash --match-head-commit <head sha>`. Do not ask the owner.
8. **Clean up**: release the slot (`flow.py slot release migration --task T###`), delete the remote branch, remove the worktree and the
   local branch once `git status` there is clean. Never remove a worktree you did not make. Then `git fetch`.
9. **Take the lane's next task.** Report to the owner only when the lane is empty: what works now, how to see it, what is not done.

## You are the coordinator, and the pull request is Guarded
1. Bring the **main checkout** up to date (`git pull --ff-only`) and work from there: in the lane's worktree the pull request's own script would
   judge itself. On a cloud machine the clone on `main` is that checkout, and the pull request's branch gets a worktree of its own (`flow.py land` prints the command); `gh pr` is refused there, so read with `git diff origin/main...<branch>` and merge as `docs/runbooks/cloud-sessions.md` says. Read the whole diff of the guarded files (`gh pr diff <N>`): does any check get weaker, any rule looser? Then it is Red.
2. `python3 scripts/flow.py land <N> --coordinator-read <head sha>`, and on READY steps 6 to 8 above, a migration included.

If the merge is refused by a permission check, do not try another way: put a `decision` in the inbox that names the pull request.

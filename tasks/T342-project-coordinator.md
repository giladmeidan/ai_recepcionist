---
id: T342
title: The owner's Claude Project is the coordinator, on trial for five tasks, with its instructions in the repository
group: process
track: fast
tags: docs
depends: T340, T341
touches: docs/plan/coordinator-trial.md, docs/plan/dev-process-v3-plan.md, docs/process, docs/runbooks, CLAUDE.md, HANDOFF.md, .claude/skills/land, tasks/BEFORE_PILOT.md
status: done
lane: coordinator
branch: task/T342-project-coordinator
pr: 200
done: 2026-12-30
waits:
spend:
---
# T342: The Claude Project is the coordinator

## Brief (written by the orchestrator)

### Goal
The last step of phase B (B4). The owner chose on 2026-12-30, after one lane in each place: "Choose the project / I record it, update the process docs, give you its
instructions, then stop". After this, every page that says who coordinates says the same thing, and the owner has one text to paste.

### In scope
1. The trial's results and the decision in `docs/plan/coordinator-trial.md`, with a table for the next five tasks.
2. `docs/process/project-coordinator.md`: who does what, the project's instructions, the way back.
3. `CLAUDE.md`, `HANDOFF.md`, `workflow.md`, `agents.md`, the `land` skill and `cloud-sessions.md` agree with it.
4. What the two lanes left for the coordinator: `testing.md` after T341, the finished entries of `BEFORE_PILOT.md`, the solved line of `HANDOFF.md`.

### Out of scope
Any rule made looser: who may land what, the Red list, the budgets and `standing-answers.md` stay as they are. No script, no code.

### Acceptance criteria
1. No page under `docs/process`, `docs/runbooks`, `.claude`, nor `CLAUDE.md` or `HANDOFF.md`, still says that the coordinator is a session in the desktop app.
2. The instructions text says nothing that `standing-answers.md` or `workflow.md` contradicts, stands on its own (the coordinator may not read the repository), and is under
   16,000 characters.
3. The trial's figures are those of GitHub for #198 and #199, and what is only the owner's word or an estimate says so.
4. `python3 scripts/flow.py check` passes, `HANDOFF.md` has at most 60 lines, CI is green.

### Tests
None new: documentation. The tests that read these pages run in CI.

---

## Build log (written by the orchestrator)

- Guarded (`docs/process/`, `.claude/`, `CLAUDE.md`), the coordinator's own work: read by a fresh `reviewer` before the merge.
- Two new rules, both stricter than before: the first change to the checks that the project prepares is read and merged in the app (the hooks do not run in a project's threads, and
  that path was never tried there); a task with a migration built in the cloud is landed from the Mac (step 6 of `land` would run on the cloud machine's own database).
- After the review the page moved from `docs/runbooks/` to `docs/process/`: it holds rules, so a change to it has to be Guarded.
- Two jobs stay on the Mac because they cannot be done in the cloud today: `make eval` of a branch (no key there) and step 6 of the `land` skill (the Mac's own database).

---

## Review (one round)

### Code (`reviewer`)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `docs/runbooks/project-coordinator.md:1` (the whole page) | The page now holds rules (who reads a change to the checks, who merges a migration, where paid evals run, the project's instructions), and every thread is told to read it and that the repository wins. But `docs/runbooks/` is not Guarded. A project thread can change its own rules there and land that alone as Green. The project can also edit the pasted text itself (Anthropic's Projects page: "or ask Claude to change the instructions"), and NEVER does not forbid it. Fix without a script: move the page to `docs/process/`, and add "change these instructions" to NEVER. | `is_guarded('docs/runbooks/project-coordinator.md')` of `scripts/flow_land.py` is `False`; with `docs/process/` it is `True`. | fixed in 6c01cc7b |
| 2 | major | `docs/runbooks/project-coordinator.md:38,41-45` | Nobody is named who acts on a yes. `standing-answers.md` (Red): the session the owner typed in does that step itself, with `--owner-said`. The text says only that relayed words do not count, while the owner types to the coordinator and a thread holds the pull request. So either the thread acts on a relayed yes, or nobody may act. The same for "wait for my word" on the first change to the checks. Say it: the conversation I typed the yes in does that step itself; a thread that needs a yes gets it typed in that thread. | Read only the text and play it: a thread's migration drops a column, the owner answers "yes" to the coordinator. No line says who merges. | fixed in 6c01cc7b |
| 3 | major | `docs/runbooks/project-coordinator.md:32`, `docs/process/workflow.md:252-259` | Questions have two answers. The text: blocked means "say in this project what is missing"; it never names the inbox. `workflow.md`, "Questions for the owner": a question asked only in a chat message is one nobody sees. And the inbox way kept for "whoever coordinates" does not work between threads: `make flow` and `make inbox` read the worktrees and `.git/flow` of one clone, and each thread has a clone of its own. So "`make flow` lists them" (reads that wait) and "the waiting lane notices by itself" are false in the project. Say how it goes there (asked in the project, then the answer written to the inbox file and pushed, for example). | `scripts/flow.py:498` (`waiting_reads` reads `common_dir`), `:300` (`wait_for` reads local copies), `flow_files.py:187` (`worktrees`). An answer recorded on machine A never ends `flow.py wait` on machine B. | fixed in 6c01cc7b |
| 4 | major | `docs/runbooks/cloud-sessions.md:57-59`, `docs/runbooks/project-coordinator.md:31`, `docs/plan/coordinator-trial.md:35,71` | `git push origin --delete` is given as the command for a cloud machine, and every thread is told to delete its branch. The cloud's proxy refuses that. The trial then books the left branch as something T340 did wrong; it could not do otherwise with git. Say that the branch stays and who deletes it (the app, say), and correct the trial. | `tasks/T337-tests-any-machine.md:57`: "The proxy refuses to delete a branch". Anthropic's cloud-environments page, "GitHub proxy": "the proxy rejects branch deletions". #199 has no `head_ref_deleted` event. Not run by me. | fixed in 6c01cc7b |
| 5 | minor | `docs/runbooks/project-coordinator.md:31,38` | "Merges ... without asking, when `flow.py land` says READY" has no exception beside it, though the script cannot see everything Red (`standing-answers.md`), nor a prompt change whose evals were not run. The list of the checks leaves out `.gitleaks*`, `.pre-commit-config.yaml` and the tests that guard CI. Also missing: when a permission check refuses, do not try another way. | Compare with the Guarded row of `standing-answers.md` and `GUARDED_*` in `flow_land.py`. The script still says Guarded for the missing ones, so this is the text only. | fixed in 6c01cc7b |
| 6 | minor | `.claude/skills/land/SKILL.md:34-35` | The sentence added for a cloud machine is followed by `gh pr diff <N>`, and then by step 7, `gh pr merge`. Both are refused there. Name `git diff origin/main...<branch>` and point to `cloud-sessions.md` for the merge. | `cloud-sessions.md`, table: "`gh pr` is refused (403, no GraphQL)". | fixed in 6c01cc7b |
| 7 | minor | `docs/runbooks/project-coordinator.md:13,49` | Paid runs have two answers. The table gives the project evals of `main` (`evals-on-github.md`); the text says never make a paid model call, because there is no key on the machines. That workflow needs no key there: one `gh api` call starts it, up to 1.00 USD. Name it in the text: forbidden, or allowed inside 1.50 USD a task and 5 USD in seven days, booked in `spend`. | `evals-on-github.md`, "Start one". | fixed in 6c01cc7b |
| 8 | minor | `docs/plan/coordinator-trial.md:33-34,51` | Facts. #198 merged at 15:32:38 UTC and its first commit is 14:21:44: 71 min, not 72, and also counted from the first commit, which only the other column says. "Woke by itself: Yes" for the project is not visible on GitHub and is not marked as the owner's word or a guess. The Result writes "0 and 0" where the table says "0 known", and "none of the listed rules" where the rule above it says "broke no rule": say that this is a judgement. | `gh api repos/giladmeidan/ai_recepcionist/pulls/198` and `/commits`; #199: `verify` ended 15:04:11, merged 15:15:55. | fixed in 6c01cc7b |
| 9 | minor | `docs/runbooks/project-coordinator.md:14`, `.claude/skills/land/SKILL.md:24-26` | Who lands a migration changed (the app applies and merges), while `standing-answers.md` (Amber) and step 6 of the skill still say the session that built it. On a cloud machine step 6 even succeeds, on the slot and database of that machine, so a thread that follows the skill merges and the Mac's database never gets it. Add one sentence to step 6, and name this second new rule in the build log. | `slot_file` in `flow.py:245` is local to the clone; `cloud-sessions.md`: "Its database is its own". | fixed in 6c01cc7b |
| 10 | nit | `docs/runbooks/project-coordinator.md:17` | "The hooks do not run in a project's threads" holds for cloud threads. A thread started on the Mac through Remote Control runs with the Mac's hooks, `.env` key and shared database, so "there is no key on these machines" is false there. And `cloud-sessions.md` (table) says the hooks work in a cloud session: say that this was a plain session, not a project's thread. | Anthropic's Projects page, "Run a thread on your own computer". | fixed in 6c01cc7b |
| 11 | minor | `docs/process/project-coordinator.md`, "EVERY THREAD" | Re-read of the fixes: the merge line names only ASK ME FIRST, so a prompt change without its branch evals passes that sentence; only WHAT NEEDS MY MAC stops it. | Read that line alone. | fixed in adf0c47e |
| 12 | nit | the same, "EVERY THREAD" | A `HANDOFF.md` pull request has no task, and `workflow.md` names its branch `docs/<slug>`. | Compare the two. | fixed in adf0c47e |

---

## Outcome (written by the orchestrator)

- The owner's Claude Project is the coordinator, on trial for five tasks. Every page that says who coordinates says so, and the text the owner pastes is in
  `docs/process/project-coordinator.md`. Phase B is done; phases C and D wait for their own yes.
- Two rules are stricter, none is looser: the project's first change to the checks is read and merged in the app, and a task with a migration is landed from the Mac.
- **Not tried in a project:** a red CI, a change to the checks, two threads at once, a question through the inbox, a full-track task. The five tasks have to show them.
- `BEFORE_PILOT.md`: T233's test entry out (T340), T452's cut to what is left, one new for `make e2e` beside a worker with a key. The branch T340 left is deleted.
- Learned: a rule belongs in a Guarded folder. The first draft put this page where a lane could have changed it alone.

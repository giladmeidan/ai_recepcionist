# How work gets done

One owner directs AI agents. This file defines the loop every task goes through, who does each
step, what is handed over between steps, and where the owner must say yes.

Related: [agents.md](agents.md) (who the agents are) · [testing.md](testing.md) (how we verify) ·
[definition_of_done.md](definition_of_done.md) · [dev plan](../plan/mvp_dev_plan.md) ·
[board](../../tasks/BOARD.md)

## The loop

```
 Board ──► 1 PLAN ──► 2 BUILD ──► 3 REVIEW ──► 4 VERIFY ──► 5 SHIP ──► Board
            planner     builder     panel        verifier     orchestrator
            (brief)     (branch)    (findings)   (evidence)   (merge, update)
               ▲           ▲            │            │
     owner gate│           └── fix ─────┴────────────┘
   (tagged tasks)
                                         every phase end: 6 DEMO ── owner gate
                                         from Phase 4:    7 DEPLOY ─ owner gate
```

| # | Stage | Who | Input | Output | Gate to pass |
|---|---|---|---|---|---|
| 1 | Plan | `planner` | Board row, dev plan, product plan, ADRs | Task brief `tasks/T###-slug.md` | Brief has testable acceptance criteria. Owner approves if the task is tagged `schema`, `security`, `paid`, `owner`, or changes scope |
| 2 | Build | `builder` | Approved brief | Branch `task/T###-slug`, code + tests, build log in the task file | `make verify` passes; evidence pasted |
| 3 | Review | The task's review panel: `reviewer` always, plus specialists chosen for the task (see [The review panel](#the-review-panel)) | Diff + brief, fresh context | Findings in the task file, each with severity | One review round only, however many agents are on the panel. Every blocker and major is fixed by the builder, and the orchestrator confirms each fix against the fix diff; reviewers are not run again |
| 4 | Verify | `verifier` | Branch | Evidence in the task file: commands run, output, screenshots for UI | Every acceptance criterion shown working, not just tested |
| 5 | Ship | orchestrator | Reviewed, verified branch | Pull request merged to `main` with green CI; board and `HANDOFF.md` updated; ADR added if a decision was made. The orchestrator merges without the owner's approval once the evidence meets the brief and the definition of done | CI green on the pull request: `gh pr checks <N>` shows the `verify` job passing on the latest push (a `pull_request` run tests the merge with current `main`), and the run URL is in the task file. Read the run's stage list: a `SKIP` line is not a pass for that stage. A run that did not start (merge conflict, billing) is not green. A pull request runs its own `ci.yml`, `Makefile` and scripts, so read every diff to `.github/`, `Makefile`, `scripts/` and `.gitleaks*` before merging on green |
| 6 | Demo | owner | `make demo` + the phase's exit criteria | Accepted, or a list of fixes that become tasks | Owner says the phase is done |
| 7 | Deploy | orchestrator, owner approves | From Phase 4 (Pilot) only: staging → smoke tests → production | Release note, rollback point | Owner approves each production release |

Until Phase 4 (Pilot) there is no cloud. "Deployed" means `make demo` works on a clean clone of `main`.

## Roles in one line each

- **Owner** — sets priorities, answers product questions, approves gated tasks, runs demos, judges Hebrew quality, pays for things. Not required to review code for a task to ship.
- **Orchestrator** — the main Claude Code session the owner talks to. Picks the next task, starts the right agent for each stage, checks their output, merges, keeps the board and handoff current. Does not rubber-stamp: it reads the diff summary and the evidence before moving a task forward.
- **planner, builder, reviewer, security-reviewer, qa-reviewer, ux-reviewer, eval-engineer, verifier** — subagents defined in `.claude/agents/`. See [agents.md](agents.md).

## The review panel

Stage 3 is a single round run by a panel of agents, each reviewing the same diff from its own
angle, in parallel, once. The panel is sized to the task: a docs-only change gets the code
reviewer alone; a screen with a new tenant table gets four reviewers.

| Agent | Angle | On the panel when |
|---|---|---|
| `reviewer` | Code: brief met, correctness, invariants, scope, simplicity | Always |
| `security-reviewer` | Security: tenant isolation, authorization, model as attack surface, secrets | Tagged `security`, or the diff touches auth, RLS, secrets, crawling, uploads, tool execution, webhooks or a public endpoint |
| `qa-reviewer` | QA: every criterion and unhappy path has a test that would fail, at the right layer | Tagged `schema`, `security` or `ai`, or the task adds a test layer or a `make verify` stage |
| `ux-reviewer` | UI/UX: Hebrew RTL, i18n, states, widths, accessibility, consistency with `packages/ui` | Tagged `ui` |
| `eval-engineer` | AI behaviour: eval cases, grounding, abstention, injection resistance | Tagged `ai` |

Other specialists join when the task calls for it, for example `agent-skills:web-performance-auditor`
for a performance-sensitive page. They run on Opus or Sonnet at medium or high effort like every
subagent, write under their own heading in the Review section, and count as part of the same round.

- **Who picks.** The planner proposes the panel in the brief ("Review panel"), with one line of
  reason per specialist. The orchestrator confirms it before review and may add an agent when the
  diff turns out to touch more than the brief said; it never drops `reviewer`, or a specialist
  the table above requires.
- **One round.** All panel agents start together on the same commit. Nobody on the panel runs
  again on the task. The builder fixes every blocker and major from every agent in one fix pass,
  and the orchestrator checks each fix against its finding.
- **Conflicting findings** between two panel agents are settled by the orchestrator against the
  brief and the invariants; if that changes scope, the owner decides.

## Task states

`todo → planned → building → review → verifying → done`, plus `blocked` (with the reason and who can unblock).

Only the orchestrator changes the status column on the board. Agents report; they do not self-certify.

## The task file is the baton

Every task has one file, `tasks/T###-slug.md`, created from [tasks/TEMPLATE.md](../../tasks/TEMPLATE.md).
It is the only thing an agent can rely on when it starts with an empty context, so each stage
writes its own section and never edits another stage's section:

| Section | Written by | Contains |
|---|---|---|
| Brief | planner | Goal, why, in scope, out of scope, acceptance criteria, files likely touched, test plan, review panel, risks, links |
| Build log | builder | What was built, decisions taken, deviations from the brief and why, `make verify` output, open questions |
| Review | the review panel, one heading per agent | Findings: severity, file:line, what is wrong, how to see it fail |
| Verification | verifier | For each acceptance criterion: the command or steps, and the actual output |
| Outcome | orchestrator | Merge commit, follow-up tasks created, anything learned that should change a doc |

A stage that cannot finish writes what it tried and what blocked it. A half-finished stage with
honest notes is fine; a "done" with no evidence is not.

## Session handoff

`HANDOFF.md` at the repo root is the state of the project between sessions: current phase, tasks
in flight, what was just finished, what is next, open questions for the owner. Update it with the
`create-handoff` skill at the end of every working session, and start sessions with
`continue-from-handoff`. The handoff is a pointer to the board and task files, not a copy of them.

## Sizing and slicing

- A task fits one builder session: one module or one screen, roughly up to 400 changed lines excluding generated files and fixtures. Bigger than that → the planner splits it.
- Slice vertically where possible: schema + service + endpoint + test for one behaviour, rather than "all the tables" then "all the endpoints".
- **Small findings do not become rows** (owner, 2026-11-29). A review or verification finding that
  is a small change in files the task already touches (roughly under 50 lines) is fixed in the same
  pull request. A finding that can wait is added to an open row for the same area and files, if one
  exists, instead of a new row. A new row is for work of task size, or work whose deadline differs.
  The board says which old IDs were merged into which row (Phase 0 went from 34 open rows to 14).
- Rows that no phase exit needs, with a deadline such as "before M4", go under the board's
  "Hardening with a later deadline", not in the current phase's table.
- A `spike` task is time-boxed, ends in a decision written into an ADR, and its code is thrown away unless the brief says otherwise.

## Working in parallel

Two builders may run at the same time only when all of these hold:

1. Their briefs list disjoint paths under "Files likely touched".
2. At most one of them writes a database migration. Migrations are strictly one at a time.
3. Any API contract they both depend on is already merged. Contract first, then web and API in parallel.
4. Each works in its own git worktree and branch.

Worktrees isolate files, not the database or ports. Parallel builders share one local Supabase,
so tests must create their own tenants and never assume an empty database.

- **One stack for all worktrees.** Every worktree has the same `project_id`, so `make up` in any of
  them reaches the same containers. A per-user lock (`~/.cache/aibos/`) makes concurrent `make up`
  and `make down` wait for each other. Never run `make down` while another builder may be testing.
- **An unmerged migration never stays on the shared database** (T019, 2026-11-28). Roles and
  schemas are cluster-wide, so one branch's applied migration breaks every other branch's tests,
  for example the exact-membership test of ADR-017. Build and test with throwaway, uniquely named
  objects that the tests drop again, and never grant anything to `aibos_api`. The real `migration
  up` runs only in a window the orchestrator opens right before the merge, with nobody else on
  the stack, and the branch merges straight after.
- **A stack restart happens only in an orchestrator window.** Every other session pauses its stack
  use first. A checkout without the stack change must not run `make up`, `make down` or `make
  verify` afterwards until `main` is brought in, because an old `make up` can put the old config
  back.
- **Each worktree has its own `.env`.** `.env` is git-ignored, so a new worktree has none; its first
  `make up` creates one from `.env.example` with the four local Supabase values. It does not copy
  secrets such as `ANTHROPIC_API_KEY`; a task that needs one gets it from the owner, never from
  another worktree's file.
- **Shared root files** (`Makefile`, `scripts/`, `.env.example`, `README.md`, `.pre-commit-config.yaml`,
  `package.json`, `pyproject.toml` and their lockfiles) count as paths for rule 1. Parallel briefs
  split them explicitly; `tasks/BOARD.md` and `HANDOFF.md` are edited by the orchestrator only.
- **The orchestrator brings `main` into the second branch to merge**, with a merge, not a rebase
  (see Git rules). It resolves `tasks/BOARD.md`, `HANDOFF.md` and any shared section by keeping
  both tasks' lines, regenerates anything generated from both sides (for example `make contracts`),
  runs `make setup` if the other task changed dependencies, then `make verify` on that merged
  commit. The task session does not do this step.

## One task, one branch, one worktree

Every task, parallel or not, is built on its own branch `task/T###-slug` in its own git worktree
(under `.claude/worktrees/`). No two tasks share a branch or a worktree, and no task is built in
the main checkout. The main checkout stays on `main` and never switches branch: the orchestrator uses it only to
read and to run `make up`. Its own docs-only pull requests (`docs/…` branches) get a worktree of
their own too, because the owner may have more than one chat open in the main checkout, and a
branch switch in one moves every other (2026-11-29: a commit landed on local `main` that way).

- Create the worktree when the task starts (before the planner writes the brief), from the latest
  `origin/main`. If the tool names the branch with its own prefix, rename it to `task/T###-slug`
  before the first commit.
- A task's agents work only in its worktree. A task never commits to another task's branch, even
  for a one-line fix; it asks that task's orchestrator.
- After the merge, the orchestrator deletes the task's remote branch, archives the task's session
  (if it ran in one) and removes the worktree and the local branch.

## One orchestrator, several task sessions

When the owner asks for tasks to run in parallel, each task runs as its own linked Claude Code
session, started by the orchestrator, in its own worktree on its own `task/T###-slug` branch,
running `next-task` for that task.

**Two orchestrators, two lanes** (owner, 2026-11-29). The owner may run a second orchestrator chat.
Each orchestrator owns a lane: the tasks it started, and only those. It merges, does the
bookkeeping and cleans up for its own tasks; it edits only its own tasks' board rows and handoff
lines, by a docs pull request from its own worktree after `git merge origin/main`. The lanes'
tasks must have disjoint files, and at most one lane holds the migration slot. That lane runs the
merge window: every running task session in either lane holds its shared-stack runs until "window
closed", then brings `main` in. `HANDOFF.md` "Current Work" names the lanes and their tasks.

**The orchestrator owns merging and the process; task sessions do not.** A task session runs plan,
build, review and verify for its task, opens the pull request, reports its URL and evidence, and
stops. It does not merge, does not bring `main` into its branch, does not resolve another task's
lines, does not edit `tasks/BOARD.md` or `HANDOFF.md` (it lists its proposed follow-up rows and
handoff lines in its task file's Outcome draft), does not archive sessions or remove worktrees,
and does not start or renumber other tasks. All of that is the orchestrator's. The orchestrator
stays with the owner and:

- **Relays.** The owner talks only to the orchestrator. It passes the owner's decisions to the task
  sessions, and a task session sends the orchestrator anything it may not decide itself.
- **Escalates only what is the owner's.** Scope changes, anything paid, secrets or new accounts,
  a disputed blocker or major, Hebrew wording, and anything a permission check blocks. Everything
  else the orchestrator settles against the brief, the invariants and this file.
  - **An owner approval counts in the session where the owner typed it.** A task session's
    permission check does not accept an approval relayed by the orchestrator for a guarded
    change, such as an edit to a security-guard test. When the owner cannot reach that session,
    the orchestrator may make that one change itself on the owner's typed word in its own
    session, and records it in the commit and the task file (T019). Never work around a refusal
    any other way.
- **Checks the evidence itself.** A task session stops at an open pull request and does not merge.
  The orchestrator reads the diff summary and the evidence, and runs `make verify` itself on the
  pull request head, in that task's worktree.
- **Does the bookkeeping.** Board status, follow-up rows and their numbers, `HANDOFF.md`, and the
  Done table, on the task branch before merging.
- **Merges without asking the owner** once every acceptance criterion and the
  [definition of done](definition_of_done.md) are met. For the second branch it brings `main` in
  itself (see "Working in parallel" above) and re-runs `make verify` on the merged commit before
  merging.
- **Cleans up after each merge** as in the last bullet of the section above.
- **Never starts a task tagged `owner`** (for example T005, CI) without the owner's yes.
- **Starts every session in a turn the owner typed** (2026-11-29). The desktop app refuses to start
  a session from a turn that a task notification or another session's message started. So when a
  split creates a task that should run in the same batch (T009 → T052), it waits as a card for the
  owner. Plan for it: when the owner hands over a batch, say up front that split-offs need their
  click, or run them in the next batch.
- **Does not rely on a task session's report arriving.** A session can open its pull request and
  stop without the message reaching the orchestrator (T050). Before calling a batch stuck, list
  the linked sessions and their pull requests.
- **Waits for CI on the head it merges.** The orchestrator's bookkeeping push cancels the run the
  task session started, so a session's "CI was running" never counts. A failure on the merged
  head is the task's to fix (T009's first run failed on a table only a fresh stack has). A
  `make verify` failure in tests the branch does not touch gets one re-run before it blocks the
  merge, and a follow-up row if it repeats (T062).

## Git rules

- `main` is always green. Nobody commits to `main` directly; everything arrives by pull request.
- **Docs-only pull requests skip the full gate** (owner decision, 2026-11-29). When every changed
  file is documentation that no test reads (`scripts/docs-only.sh` decides: `HANDOFF.md`,
  `CLAUDE.md`, any `README.md`, `tasks/**`, `.claude/**/*.md`, and `docs/**` except
  `docs/architecture/**` and `docs/runbooks/**`), CI skips the stack and `make verify` and runs
  only the secret scan, so the required `verify` check passes in about a minute. Nobody runs
  `make verify` locally for such a pull request either. Merge it once that check is green.
  `apps/api/tests/test_docs_only.py` fails if a test starts reading a Markdown file the fast path
  would skip.
- **Branch protection on `main`** (owner decision, 2026-11-28; turned on right after T005 merged).
  It requires the `verify` check, from GitHub Actions only (`app_id` 15368), to pass on the latest
  commit. It also requires the branch to be up to date with `main` (`strict`), applies to admins
  (`enforce_admins`), and blocks force pushes and deletion of `main`. So nothing reaches `main`
  without a green `pull_request` run. After one pull request merges, every other open branch
  must first get `git merge origin/main` and a new green run.
  - Changing or lifting the rule is the owner's decision.
  - Evidence and the exact settings: `gh api repos/<owner>/<repo>/branches/main/protection`.
- Branch per task: `task/T###-slug`, in its own worktree (above). Small commits with messages that say why.
- **Never rewrite a pushed branch.** No `git rebase` of a branch that is on GitHub, no `--amend` of
  a pushed commit, no `git push --force`. To bring in new `main`, run `git fetch` and
  `git merge origin/main` on the task branch and push normally. Pull requests are squash-merged,
  so the merge commits never reach `main`'s history. A local branch that was never pushed may be
  rebased.
- One task, one pull request. The pull request body links the task file and pastes the verification evidence.
- The task's last commit before the merge carries its bookkeeping: the Outcome section (with
  "Merged as" left to fill in), its board row set to `done` with follow-up rows, and its
  `HANDOFF.md` lines. Nothing about a task is committed to `main` outside its pull request.
- Migrations are forward-only once merged. Fix a bad migration with a new one.
- Never commit secrets, `.env` files, real customer data or call recordings.

## When to stop and ask the owner

Agents ask instead of guessing when:

- Anything costs money, needs a new account, or needs a secret.
- The brief and the product plan disagree, or a task would change scope.
- A change to the Brain schema is needed after the Phase 1 retro.
- Data would be deleted or a migration is destructive.
- After the single review round, a blocker or major is disputed by the builder, cannot be fixed,
  or the fix does not address it.
- A Hebrew wording or tone decision is needed. Agents draft; the owner decides.

Questions go into the task file under "Open questions" and into `HANDOFF.md`, and the task moves
to `blocked` if work cannot continue around it.

## Keeping the documents true

- A decision that is expensive to reverse gets an ADR (`new-adr` skill) in the same pull request.
- If the code and a doc disagree, fixing the doc is part of the task that noticed.
- The product plan changes only through an owner-approved edit that bumps its version.
- End of each phase: a short retro — what slowed agents down, which doc or skill should change — and those edits are made before the next phase starts.

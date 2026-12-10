# How work gets done

One owner directs AI agents. This file defines the loop every task goes through, who does each
step, what is handed over between steps, and where the owner must say yes.

Related: [agents.md](agents.md) (who the agents are) · [testing.md](testing.md) (how we verify) ·
[definition_of_done.md](definition_of_done.md) · [dev plan](../plan/mvp_dev_plan.md) ·
[board](../../tasks/BOARD.md)

## Two tracks

Every task runs on one of two tracks (owner, 2026-12-02; why and the numbers: [below](#why-two-tracks)).

| | **Fast** (the default) | **Full** |
|---|---|---|
| For | Screens, tooling, ordinary code, docs, spikes | Anything in the list below |
| Brief | The orchestrator writes it: one page, 60 lines at most | `planner`, 100 lines at most |
| Build | One `builder` | `builder`; a big task is built in steps |
| Review | One `reviewer` | The [review panel](#the-review-panel) |
| Verify | CI, plus the orchestrator opens a changed screen once (Hebrew, phone and desktop) | `verifier`, then CI |
| Target, plan to merge | About an hour | Whatever it needs |

**A task is full track when its diff touches any of these:**

- a migration, a policy, a grant or a database role
- sign-in, sessions, cookies, tokens, secrets, or who is allowed to do what
- a new route or job that reads or writes a business's or a customer's data
- prompts, tools, the `LLMPort`, or any action the AI can take
- crawling, uploads, webhooks, or a page or route the public can reach
- anything tagged `schema`, `security`, `ai` or `paid`

The orchestrator writes the track on the board row. A fast task that turns out to touch the list
becomes full at once: the builder stops and says so, and the orchestrator adds the missing
reviewers and the verifier. A full task never becomes fast to save time.

## The loop

```
 Fast:  Board ──► brief (orchestrator) ──► build ──► one reviewer ──► fix ──► pull request, CI ──► merge
 Full:  Board ──► 1 PLAN ──► 2 BUILD ──► 3 REVIEW ──► fix ──► 4 VERIFY ──► 5 SHIP ──► Board
                 planner     builder     panel                verifier     pull request, CI, merge
                    └─ owner gate (tagged tasks)
 Every phase end: 6 DEMO (owner gate) · From Phase 4: 7 DEPLOY (owner gate)
```

| # | Stage | Who | Output | Gate to pass |
|---|---|---|---|---|
| 1 | Plan | Fast: orchestrator. Full: `planner` | Brief `tasks/T###-slug.md` | Testable acceptance criteria. The owner approves if the task is tagged `schema`, `security`, `paid`, `owner`, or changes scope |
| 2 | Build | `builder` | Branch `task/T###-slug`, code and tests, a short build log | The tests and checks for what changed pass locally, each whole stage run once at the end (testing.md, "Running tests as an agent"). Nobody runs `make verify` locally: the orchestrator pushes and opens a draft pull request, and CI runs the whole gate while the review runs |
| 3 | Review | Fast: `reviewer`. Full: the panel | Findings in the task file, each with a severity | Starts at once, without waiting for CI. Reviewers run only the tests they doubt, never a whole stage. One round only. Every blocker and major is fixed by the builder, and the orchestrator checks each fix against the fix diff; reviewers do not run again |
| 4 | Verify | Full track only: `verifier` | Each acceptance criterion exercised on the running software | Every criterion seen working, not just tested |
| 5 | Ship | Orchestrator | Pull request merged to `main`; board, `HANDOFF.md` and any ADR updated in the same pull request | CI green on the latest push: `gh pr checks <N>` shows the `verify` job passing. **The CI run is the evidence for the gate**; nobody pastes `make verify` output or runs it again before merging. A `SKIP` line is not a pass for that stage, and a run that did not start (merge conflict, billing) is not green. A pull request runs its own `ci.yml`, `Makefile` and scripts, so read every diff to `.github/`, `Makefile`, `scripts/` and `.gitleaks*` before merging on green |
| 6 | Demo | Owner | Accepted, or a list of fixes that become tasks | The owner says the phase is done |
| 7 | Deploy | Orchestrator, owner approves | From Phase 4 (Pilot) only: staging → smoke tests → production, release note, rollback point | The owner approves each production release |

Until Phase 4 (Pilot) there is no cloud. "Deployed" means `make demo` works on a clean clone of `main`.

## Roles in one line each

- **Owner** — sets priorities, answers product questions, approves gated tasks, runs demos, judges Hebrew quality, pays for things. Not required to review code for a task to ship.
- **Orchestrator** — the main Claude Code session the owner talks to. Picks the next task, starts the right agent for each stage, checks their output, merges, keeps the board and handoff current. Does not rubber-stamp: it reads the diff summary and the evidence before moving a task forward.
- **planner, builder, reviewer, security-reviewer, qa-reviewer, ux-reviewer, eval-engineer, verifier** — subagents defined in `.claude/agents/`. See [agents.md](agents.md).

## The review panel

On the full track, stage 3 is a single round run by a panel of agents, each reviewing the same diff
from its own angle, in parallel, once. The panel is sized to the task. On the fast track the panel
is `reviewer` alone, who also checks Hebrew RTL, strings and states on a screen; `ux-reviewer` looks
at all the phase's screens together before the phase demo.

| Agent | Angle | On the panel when |
|---|---|---|
| `reviewer` | Code: brief met, correctness, invariants, scope, simplicity | Always, on both tracks |
| `security-reviewer` | Security: tenant isolation, authorization, model as attack surface, secrets | Tagged `security`, or the diff touches auth, RLS, secrets, crawling, uploads, tool execution, webhooks or a public endpoint |
| `qa-reviewer` | QA: every criterion and unhappy path has a test that would fail, at the right layer | Tagged `schema`, `security` or `ai`, or the task adds a test layer or a `make verify` stage |
| `ux-reviewer` | UI/UX: Hebrew RTL, i18n, states, widths, accessibility, consistency with `packages/ui` | Full-track tasks tagged `ui`; the phase's screens before its demo |
| `eval-engineer` | AI behaviour: eval cases, grounding, abstention, injection resistance | Tagged `ai` |

Other specialists join when the task calls for it, for example `agent-skills:web-performance-auditor`
for a performance-sensitive page. They run on Opus or Sonnet at medium or high effort like every
subagent, write under their own heading in the Review section, and count as part of the same round.

- **Who picks.** The planner proposes the panel in the brief ("Review panel"), with one line of
  reason per specialist. The orchestrator confirms it before review and may add an agent when the
  diff turns out to touch more than the brief said; it never drops `reviewer`, or a specialist
  the table above requires.
- **One round.** All panel agents start together on the same commit. Nobody on the panel reads the
  same code twice. A big task built in steps may have its risky step (usually the migration)
  reviewed when that step is ready; the end review then covers the rest. The builder fixes every
  blocker and major from every agent in one fix pass, and the orchestrator checks each fix against
  its finding.
- **Conflicting findings** between two panel agents are settled by the orchestrator against the
  brief and the invariants; if that changes scope, the owner decides.

### What happens to a finding

| Severity | What happens |
|---|---|
| Blocker, major | Fixed in this task, before the merge. If the right fix is bigger than the task, the merge stops and the owner decides |
| Minor, tiny fix in a file the task already touches (about 10 lines) | Fixed in the same fix pass |
| Minor, anything else | One line in [`tasks/BEFORE_PILOT.md`](../../tasks/BEFORE_PILOT.md), or dropped |
| Note | Stays in the review. No action |

**A review finding never becomes a board row.** Reviewers report every blocker and major they find
and at most five minors each, the ones worth fixing.

## Task states

`todo → planned → building → review → verifying → done`, plus `blocked` (with the reason and who can unblock).
A fast task skips `verifying`.

Only the orchestrator changes the status column on the board. Agents report; they do not self-certify.

## The task file is the baton

Every task has one file, `tasks/T###-slug.md`, created from [tasks/TEMPLATE.md](../../tasks/TEMPLATE.md).
It is the only thing an agent can rely on when it starts with an empty context, so each stage
writes its own section and never edits another stage's section:

| Section | Written by | Contains | At most |
|---|---|---|---|
| Brief | orchestrator (fast) or planner (full) | Goal, in and out of scope, acceptance criteria, files likely touched, test plan, risks, links | 60 lines fast, 100 full |
| Build log | builder | What was built, decisions, deviations from the brief and why, open questions | 30 lines |
| Review | the reviewers, one heading per agent | Findings: severity, file:line, what is wrong, how to see it fail | One table each |
| Verification (full only) | verifier | Per acceptance criterion: the command or steps, and the output lines that prove it | One entry per criterion |
| Outcome | orchestrator | Pull request number, lines added to `BEFORE_PILOT.md`, docs changed | 10 lines |

The limits are real: a longer file is read by every later agent and slows each one. Link to code, an
ADR or a test instead of retelling it. Put logs and screenshots in `tasks/evidence/T###/` only when
a person will look at them: a few screenshots of a new screen, not one per criterion.

A stage that cannot finish writes what it tried and what blocked it. A half-finished stage with
honest notes is fine; a "done" with no evidence is not.

## Session handoff

`HANDOFF.md` at the repo root is **one page, 60 lines at most**: the current phase, what is in flight,
what is next, and what a new session would otherwise get wrong today. It is rewritten, not appended
to, at the end of every working session (`create-handoff` skill; this limit wins over the skill's
own template), and read at the start (`continue-from-handoff`). It never lists finished work or past
sessions; the board's Done table, the pull requests and git hold those. A trap that will still be true
next month goes to [gotchas.md](gotchas.md).

## Sizing and slicing

- **One task = one thing the owner can try** or see working: "fill in the salon's details", "chat with
  the receptionist". Schema, service, route, screen and tests for it belong to one task, one branch and
  one pull request.
- **There is no line limit** (the 400-line rule was dropped on 2026-12-02: it counted tests, so it cut
  one feature into five tasks). A big task is built in steps on the same branch, each step a commit that
  leaves the checks green, with a fresh builder for a step when the context is full.
- **Split only when** each part could be shown to the owner on its own, or when a migration or an API
  contract must merge first so another task can start.
- **Nothing before its first user.** Infrastructure is built in the task that first needs it, as small as
  that task needs.
- **Hardening waits.** Work that no exit criterion of the current phase needs goes to
  [`tasks/BEFORE_PILOT.md`](../../tasks/BEFORE_PILOT.md) as one entry with its trigger, not to the board.
  - The planner (or the orchestrator, on the fast track) reads that file's "Before a specific feature"
    part when it writes a brief, and takes in the entries whose trigger is this task.
  - The rest is done in one hardening pass just before the pilot.
  - What does not wait: a hole that lets one business reach another's data, loses data, or lets someone
    in without signing in. That is fixed now.
- A `spike` task is time-boxed, ends in a decision written into an ADR, and its code is thrown away unless the brief says otherwise.
- **The owner sees a screen before deeper work builds on it** (Phase 2 retro: the setup screen was rebuilt in three tasks after
  the phase was judged). A task that adds an owner-facing screen shows it to the owner (a canvas sketch, or the first build behind
  `make start`) before a later task in the phase builds on that screen; the owner's changes go into the next brief, not a rework row.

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
  runs `make setup` if the other task changed dependencies, pushes, and waits for CI on that merged
  commit. The task session does not do this step.
- **One CI run per pull request after `main` moves** (owner, 2026-12-08). `main` requires a branch to be up to
  date before it merges (kept on purpose), so each parallel pull request brings `main` in once, just before
  its own merge, with its board and handoff lines in that same push; nobody brings `main` in earlier, and no
  bookkeeping goes in a push of its own. Run the web typecheck and unit tests locally on the merged commit
  before pushing, so a red stage does not cost a second run.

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
lines, does not edit `tasks/BOARD.md` or `HANDOFF.md` (it lists its proposed `BEFORE_PILOT.md` entries and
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
  The orchestrator reads the diff summary and the evidence, and checks that CI is green on the
  pull request head. It does not run `make verify` again.
- **Does the bookkeeping.** Board status, new entries in `BEFORE_PILOT.md`, `HANDOFF.md`, and the
  Done table, on the task branch before merging.
- **Merges without asking the owner** once every acceptance criterion and the
  [definition of done](definition_of_done.md) are met. For the second branch it brings `main` in
  itself (see "Working in parallel" above) and waits for CI on the merged commit before merging.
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
  merge, and a fix task if it repeats (T062).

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
- One task, one pull request. The pull request body links the task file and says in a few lines what now works.
- The task's last commit before the merge carries its bookkeeping: the Outcome section with the pull
  request's number, its row moved to the board's Done table, and `HANDOFF.md`. **There is no docs pull
  request after a merge** to record it; git already knows the merge commit.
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

## Why two tracks

Measured on 2026-12-02 over Phase 0's 84 pull requests and the agents' transcripts. The phase retro
compares against these numbers.

| Phase 0 | |
|---|---|
| Median task, first agent to merge | 84 min: plan 10, build and fix 41, review 7, verify 9, pull request to merge 9 |
| Product code in a median task | about 200 lines |
| Agent time | 59 h: 17 h on the 14 planned tasks, 21 h on parts split from them or asked for by the owner, 21 h on hardening and follow-ups |
| Lines merged | product 15,000 · tests 48,000 · task files, handoff and evidence 63,000 |
| Reviews | about 90 blockers and majors, in 34 of 50 task files; about 480 minors |
| CI run | 3 min at the start, 9 to 10 min at the end |

Phase 2, measured on 2026-12-10 from `gh` (first commit on the branch to merge, wall clock; retro in `tasks/T212-judge-and-demo.md`):
median task 124 min over 22 tasks (the seven planned rows 245 min, the owner's additions 75 min); planned rows about 60% of the time,
no hardening rows; about 2 blockers and 67 majors; CI 14.4 min median (`isolation-e2e` and `integration-rest` the long legs).

Reviews earned their time, so both tracks keep them. The separate verifier clearly rejected one task
that we could find, so it stays only where a mistake is expensive. The accepted cost of this process is
that some minor bugs stay open until the pilot.

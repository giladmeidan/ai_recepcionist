# How work gets done

One owner directs AI agents. This file defines the loop every task goes through, who does each
step, what is handed over between steps, and where the owner must say yes.

Related: [agents.md](agents.md) (who the agents are) · [testing.md](testing.md) (how we verify) ·
[definition_of_done.md](definition_of_done.md) · [standing-answers.md](standing-answers.md) (what the owner has already
answered, and who lands what) · [dev plan](../plan/mvp_dev_plan.md) · [board](../../tasks/BOARD.md)

**See it live:** `make flow` (every lane, its pull request, what it waits for and for how long) · `make inbox` (what waits for the
owner) · `make board` (open and done tasks, generated from the task files).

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

The orchestrator writes the track in the task's status block. A fast task that turns out to touch the list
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
| 5 | Ship | The session that built it (`land` skill) | Pull request merged to `main`; status block, Outcome and any ADR in the same pull request | `python3 scripts/flow.py land <N>` has nothing left to list, `verify` green on the latest push included. **The CI run is the evidence for the gate**; nobody runs `make verify` again before merging. A `SKIP` line is not a pass for that stage, and a run that did not start (merge conflict, billing) is not green. Changes to the checks themselves are read and merged by the coordinator, and some things are always the owner's: [who lands a change](standing-answers.md#who-lands-a-change-owner-2026-12-28) |
| 6 | Demo | Owner | Accepted, or a list of fixes that become tasks | The owner says the phase is done |
| 7 | Deploy | Orchestrator, owner approves | From Phase 4 (Pilot) only: staging → smoke tests → production, release note, rollback point | The owner approves each production release |

Until Phase 4 (Pilot) there is no cloud. "Deployed" means `make demo` works on a clean clone of `main`.

## Roles in one line each

- **Owner** — sets priorities, answers the inbox, approves gated tasks, runs demos, judges Hebrew quality, pays for things. Not required to review code for a task to ship.
- **Orchestrator** — the session that runs a task: starts the right agent for each stage, checks their output, lands the pull request. Does not rubber-stamp: it reads the diff summary and the evidence before moving a task forward. In a lane, that is the lane's own session.
- **Coordinator** — the one the owner talks to: since 2026-12-30 a Claude Project ([project-coordinator.md](project-coordinator.md)). Hands out lanes, asks the owner everything once, reads changes to the checks, keeps `HANDOFF.md`. It relays nothing else. With one session at work it is also the orchestrator. See [Coordinator and lanes](#coordinator-and-lanes).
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

The state is the `status` line of the task file's status block, and only the task's orchestrator changes it. Agents report; they do not
self-certify. A blocked task says why in `waits`, and the session goes on with another task.

## The task file is the baton

Every task has one file, `tasks/T###-slug.md`, created from [tasks/TEMPLATE.md](../../tasks/TEMPLATE.md).
It is the only thing an agent can rely on when it starts with an empty context, so each stage
writes its own section and never edits another stage's section. On top sits the **status block** (`status`, `lane`, `pr`, `waits`,
`spend`, ...): the board, `make flow` and the hooks read it, and `python3 scripts/flow.py check` (part of `make lint`) keeps it valid.

| Section | Written by | Contains | At most |
|---|---|---|---|
| Brief | orchestrator (fast) or planner (full) | Goal, in and out of scope, acceptance criteria, files likely touched, test plan, risks, links | 60 lines fast, 100 full |
| Build log | builder | What was built, decisions, deviations from the brief and why, open questions | 30 lines |
| Review | the reviewers, one heading per agent | Findings: severity, file:line, what is wrong, how to see it fail | One table each |
| Verification (full only) | verifier | Per acceptance criterion: the command or steps, and the output lines that prove it | One entry per criterion |
| Status block | orchestrator | The state, the lane, the pull request, what it waits for, model spend | One line each |
| Outcome | orchestrator | Lines added to `BEFORE_PILOT.md`, docs changed | 10 lines |

The limits are real: a longer file is read by every later agent and slows each one. Link to code, an
ADR or a test instead of retelling it. Put logs and screenshots in `tasks/evidence/T###/` only when
a person will look at them: a few screenshots of a new screen, not one per criterion.

A stage that cannot finish writes what it tried and what blocked it. A half-finished stage with
honest notes is fine; a "done" with no evidence is not.

## Session handoff

`HANDOFF.md` at the repo root is **one page, 60 lines at most**: the current phase, what is next, and what a new session would otherwise get
wrong today. **Only the coordinator edits it**, at the end of a working session, not once per task. What is in flight is not written there:
`make flow` shows it live, and every session starts with it (T333). It is rewritten, not appended to (`create-handoff` skill; this limit
wins over the skill's own template), and read at the start (`continue-from-handoff`). It never lists finished work; the board, the
pull requests and git hold that. A trap that will still be true next month goes to [gotchas.md](gotchas.md).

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

Up to four builders may run at the same time (owner, 2027-01-01; two until then), and only when all of these hold:

1. Their briefs list disjoint paths, each against every other, under "Files likely touched". **They may share three kinds of file** (owner, 2027-01-01): the Hebrew and English texts
   (`apps/web/messages/`), the generated contracts (`openapi.json` and `src/schema.ts` in `packages/api-contracts`) and documentation (`docs/`,
   `tasks/BEFORE_PILOT.md`; not `docs/process/`, except `gotchas.md`, and not the product plan). Tasks that change the same code, tests included, or the
   same rule or decision, still wait for each other. Whichever lands later brings `main` in, regenerates what is generated, and passes all the checks again before it merges.
2. Several of them may write a database migration (owner, 2027-01-01; one until then), on different tables: never two that create or alter the same table, type,
   function, policy or role, or where one uses what the other changes (a grant on a table of its own is no change to a role). Each brief lists what its migration
   creates, alters and uses. The coordinator compares the lists before it starts the second one, and the one that lands later compares again once it has `main`.
   **Applying and merging stay strictly one at a time**: one holder of the slot below, no other migration applied or merged meanwhile, and the coordinator keeps `main`
   still for it. The later one brings `main` in, CI runs again with both, and it applies with `migration up --include-all` when its date is the older one.
   In `tests/tenant-isolation/` and the lists of pins, each adds or changes only entries and cases of the tables its own migration changes, and no shared helper; that is not
   "the same code" of rule 1. The one that lands later checks that its diff against `main` removes none of the other task's lines there: no test fails when a merge drops one.
3. Any API contract that two of them depend on is already merged. Contract first, then web and API in parallel.
4. Each works in its own git worktree and branch.

Worktrees isolate files, not the database or ports. Parallel builders share one local Supabase,
so tests must create their own tenants and never assume an empty database.

- **One stack for all worktrees.** Every worktree has the same `project_id`, so `make up` in any of
  them reaches the same containers. A per-user lock (`~/.cache/aibos/`) makes concurrent `make up`
  and `make down` wait for each other. No agent runs `make down`: it stops everyone's tests, and a hook refuses it (T334).
- **A second stack, for tests that should not wait** (T391; owner, 2027-01-02: "I want other tasks who may need shorter tests to run in parallel instead of
  waiting in queue"). In a worktree: `python3 scripts/flow.py slot take second --task T###`, `make up STACK=second`, then the tests, `make e2e` or `make eval` as always;
  release it after. Everything in that worktree then uses it, and `.env` remembers. One task at a time on each stack (two full suites on one use up its database
  connections). It takes only migrations that are on `main`. **It replaces nothing:** a migration still goes to the main stack with the whole zero-skip suite there,
  and merges stay one at a time. The app (`make start`) stays on the main one. How: [local-stack.md](../runbooks/local-stack.md), "The second stack".
- **The slot replaces "the window".** Whoever must change the shared stack (apply a real migration, or have the owner restart it) takes it:
  `python3 scripts/flow.py slot take migration --task T###`. One holder at a time; nobody asks and nobody announces, `make flow` and every new
  session show it. While someone else holds it, do not use the stack: push and let CI test, take other work, or run `flow.py wait slot`
  in the background. After it is released, bring `main` in and run `make up` once.
- **An unmerged migration never stays on the shared database** (T019, 2026-11-28). Roles and
  schemas are cluster-wide, so one branch's applied migration breaks every other branch's tests,
  for example the exact-membership test of ADR-017. Build and test with throwaway, uniquely named
  objects that the tests drop again, and never grant anything to `aibos_api`. The real `migration
  up` runs only while holding the slot, right before the merge, and the branch merges straight after.
- **A checkout without a stack change** must not run `make up` or `make verify` after it landed until `main` is brought in,
  because an old `make up` can put the old config back.
- **Each worktree has its own `.env`.** `.env` is git-ignored, so a new worktree has none; its first
  `make up` creates one from `.env.example` with the four local Supabase values. It does not copy
  secrets such as `ANTHROPIC_API_KEY`; a task that needs one gets it from the owner, never from
  another worktree's file.
- **Shared root files** (`Makefile`, `scripts/`, `.env.example`, `README.md`, `.pre-commit-config.yaml`,
  `package.json`, `pyproject.toml` and their lockfiles) count as paths for rule 1. Parallel briefs
  split them explicitly. No task edits `tasks/BOARD.md` or `HANDOFF.md`; `tasks/BEFORE_PILOT.md` and `gotchas.md` merge by
  keeping both sides' lines (`.gitattributes`).
- **Each session brings `main` into its own branch**, with a merge, not a rebase (see Git rules). It keeps both tasks'
  lines in any shared section, regenerates anything generated from both sides (for example `make contracts`),
  runs `make setup` if the other task changed dependencies, pushes, and waits for CI on that merged commit.
- **One CI run per pull request after `main` moves** (owner, 2026-12-08). `main` requires a branch to be up to
  date before it merges (kept on purpose), so each parallel pull request brings `main` in once, just before
  its own merge, with its bookkeeping in that same push; nobody brings `main` in earlier. Run the web typecheck and unit tests locally on the merged commit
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
- After the merge, the orchestrator deletes the task's remote branch and removes the worktree and the local branch.

## Coordinator and lanes

A **lane** is one session that owns two to five related tasks and takes each from brief to merged (owner, 2026-12-28; why:
[dev process v3](../plan/dev-process-v3-plan.md)). Its tasks run one after another, each with its own branch, worktree and pull request.
Two lanes have disjoint files, except the three kinds that "Working in parallel", rule 1, lets them share.

**Before a lane starts, the coordinator asks once** (in the project, each thread asks in its own conversation). It reads the lane's tasks, writes down every question that will come up, with a
recommendation each, and shows the owner one list, together with the briefs that need the owner's yes. The answers go into the inbox files. A task
whose questions are not answered is not started; the others are.

**A lane:**

- **Lands its own work** with the `land` skill. Changes to the checks it prepares until only the coordinator's read is missing, and goes on.
- **Never waits behind another task.** Blocked means: put a question in the inbox (or `status: blocked` with `waits`), then take the lane's
  next task. "Tell me when X is merged" is not a state; `flow.py wait` in the background is.
- **Goes quiet only** when something it started still runs in the background, a question of its own is open and no other work is left, or the lane is empty.
- **Messages another session** only to settle a file both need. Status, and what the coordinator has to read, is in `make flow`.
- Edits only its own tasks' files, and never `HANDOFF.md` or `tasks/BOARD.md`.

**The coordinator** is the owner's Claude Project, on trial for five tasks (owner, 2026-12-30). A session in the desktop app is a lane, or does a job that
needs the Mac; who does what is in [project-coordinator.md](project-coordinator.md). Whoever coordinates:

- Hands out lanes and watches `make flow`: `READY` for long means a lane forgot to land; `QUIET` means a lane stopped. It wakes that session; if it does not
  answer, another session goes on from the task file.
- Reads every change to the checks and merges it, on the exact commit and from the main checkout (`land` skill, last part). `make flow` lists them.
  In the project a thread that did not build the change does this, and the first one is read and merged in the app. `make flow`, the inbox and the slot see one clone
  only: how a yes, a question and a waiting read go between threads is in [project-coordinator.md](project-coordinator.md).
- Brings the owner the inbox in one go, what stops work first, and records the answers (`flow.py answer`). The waiting lane notices by itself.
  An answer to a task that is not merged lands in that task's worktree, and its lane commits it. Any other answer, and `HANDOFF.md`, goes
  into the coordinator's own worktree on a `docs/<slug>` branch, landed like any pull request; `flow.py` refuses to write on `main`.
- Frees the slot when its holder's worktree is gone (`make flow` marks it): `flow.py slot release migration --task <holder>`, after looking at
  whether its migration was applied.
- Never starts a task tagged `owner` without the owner's yes.
- In the desktop app, **starts every session in a turn the owner typed** (2026-11-29). The app refuses to start a session from a turn that a
  notification or another session's message started, so the owner clicks a card for those.

**An owner approval counts in the session where the owner typed it** (T019), or, in the Claude Project, in the thread the coordinator attached the owner's message to
([project-coordinator.md](project-coordinator.md); not for a sensitive request). A permission check does not accept a relayed one. When the owner
cannot reach the lane, the coordinator makes that one change itself on the owner's typed word, and records it in the commit and the
task file. Never work around a refusal any other way.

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
- The task's last commit before the merge carries its bookkeeping: the Outcome section and the status block (`done`, the pull
  request's number, the date). **There is no docs pull request after a merge** to record it; git already knows the merge commit.
- Migrations are forward-only once merged. Fix a bad migration with a new one.
- Never commit secrets, `.env` files, real customer data or call recordings.

## Questions for the owner

First look in [standing-answers.md](standing-answers.md): the answer may be there. A technical choice is not a question. Everything else goes to the
inbox, one file per question, always with a recommendation:

```
python3 scripts/flow.py ask T### --kind choice --question "..." --recommend "..." --stops "what waits for it, or nothing"
```

| Kind | For | What happens |
|---|---|---|
| `choice` | Easy to undo | Goes ahead on the recommendation after two hours: `flow.py wait <id>` in the background, then `flow.py default <id>` |
| `decision` | Only the owner: the Red list, and a blocker or major that the builder disputes or cannot fix, or whose fix is bigger than the task | Waits. The lane takes other work |
| `check` | Something only the owner can try (a phone, a real account) | Stops nothing |
| `wording` | A task's new Hebrew | Ships as a draft; read later |

The session does everything that does not depend on the answer first. A question asked only in a chat message, or only in a task
file, is a question nobody sees.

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

Phase 3, measured the same way on 2026-12-30 (retro in `tasks/T313-judge-and-demo.md`): median task 201 min over 22 tasks (the eight planned
rows 609 min, the additions 105 min); planned rows about 56% of the time; 10 blocker and about 100 major rows; CI 9.1 min median since T241.

Reviews earned their time, so both tracks keep them. The separate verifier clearly rejected one task
that we could find, so it stays only where a mistake is expensive. The accepted cost of this process is
that some minor bugs stay open until the pilot.

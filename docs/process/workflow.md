# How work gets done

One owner directs AI agents. This file defines the loop every task goes through, who does each
step, what is handed over between steps, and where the owner must say yes.

Related: [agents.md](agents.md) (who the agents are) · [testing.md](testing.md) (how we verify) ·
[definition_of_done.md](definition_of_done.md) · [dev plan](../plan/mvp_dev_plan.md) ·
[board](../../tasks/BOARD.md)

## The loop

```
 Board ──► 1 PLAN ──► 2 BUILD ──► 3 REVIEW ──► 4 VERIFY ──► 5 SHIP ──► Board
            planner     builder     reviewer     verifier     orchestrator
            (brief)     (branch)    (findings)   (evidence)   (merge, update)
               ▲           ▲            │            │
     owner gate│           └── fix ─────┴────────────┘
   (tagged tasks)
                                         every phase end: 6 DEMO ── owner gate
                                         from Phase 5:    7 DEPLOY ─ owner gate
```

| # | Stage | Who | Input | Output | Gate to pass |
|---|---|---|---|---|---|
| 1 | Plan | `planner` | Board row, dev plan, product plan, ADRs | Task brief `tasks/T###-slug.md` | Brief has testable acceptance criteria. Owner approves if the task is tagged `schema`, `security`, `paid`, `owner`, or changes scope |
| 2 | Build | `builder` | Approved brief | Branch `task/T###-slug`, code + tests, build log in the task file | `make verify` passes; evidence pasted |
| 3 | Review | `reviewer` (+ `security-reviewer` on `security` tasks, `eval-engineer` on `ai` tasks) | Diff + brief, fresh context | Findings in the task file, each with severity | One review round only. Every blocker and major is fixed by the builder, and the orchestrator confirms each fix against the fix diff; reviewers are not run again |
| 4 | Verify | `verifier` | Branch | Evidence in the task file: commands run, output, screenshots for UI | Every acceptance criterion shown working, not just tested |
| 5 | Ship | orchestrator | Reviewed, verified branch | Pull request merged to `main` with green CI; board and `HANDOFF.md` updated; ADR added if a decision was made | CI green on the merge commit |
| 6 | Demo | owner | `make demo` + the phase's exit criteria | Accepted, or a list of fixes that become tasks | Owner says the phase is done |
| 7 | Deploy | orchestrator, owner approves | From Phase 5 only: staging → smoke tests → production | Release note, rollback point | Owner approves each production release |

Until Phase 5 there is no cloud. "Deployed" means `make demo` works on a clean clone of `main`.

## Roles in one line each

- **Owner** — sets priorities, answers product questions, approves gated tasks, runs demos, judges Hebrew quality, pays for things. Not required to review code for a task to ship.
- **Orchestrator** — the main Claude Code session the owner talks to. Picks the next task, starts the right agent for each stage, checks their output, merges, keeps the board and handoff current. Does not rubber-stamp: it reads the diff summary and the evidence before moving a task forward.
- **planner, builder, reviewer, verifier, security-reviewer, eval-engineer** — subagents defined in `.claude/agents/`. See [agents.md](agents.md).

## Task states

`todo → planned → building → review → verifying → done`, plus `blocked` (with the reason and who can unblock).

Only the orchestrator changes the status column on the board. Agents report; they do not self-certify.

## The task file is the baton

Every task has one file, `tasks/T###-slug.md`, created from [tasks/TEMPLATE.md](../../tasks/TEMPLATE.md).
It is the only thing an agent can rely on when it starts with an empty context, so each stage
writes its own section and never edits another stage's section:

| Section | Written by | Contains |
|---|---|---|
| Brief | planner | Goal, why, in scope, out of scope, acceptance criteria, files likely touched, test plan, risks, links |
| Build log | builder | What was built, decisions taken, deviations from the brief and why, `make verify` output, open questions |
| Review | reviewer(s) | Findings: severity, file:line, what is wrong, how to see it fail |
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
- **Each worktree has its own `.env`.** `.env` is git-ignored, so a new worktree has none; its first
  `make up` creates one from `.env.example` with the four local Supabase values. It does not copy
  secrets such as `ANTHROPIC_API_KEY`; a task that needs one gets it from the owner, never from
  another worktree's file.
- **Shared root files** (`Makefile`, `scripts/`, `.env.example`, `README.md`, `.pre-commit-config.yaml`,
  `package.json`, `pyproject.toml` and their lockfiles) count as paths for rule 1. Parallel briefs
  split them explicitly; `tasks/BOARD.md` and `HANDOFF.md` are edited by the orchestrator only.

## Git rules

- `main` is always green. Nobody commits to `main` directly; everything arrives by pull request.
- Branch per task: `task/T###-slug`. Small commits with messages that say why.
- One task, one pull request. The pull request body links the task file and pastes the verification evidence.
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

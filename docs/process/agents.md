# Agents and skills

Who does what, on which model, and which skills they use. Definitions live in `.claude/agents/`
and `.claude/skills/`; this file is the map.

## Model policy

Subagents run on **Opus or Sonnet only, at medium or high effort** (owner's rule).
Judgement work gets Opus at high effort; execution work gets Sonnet.

The **fast track** uses two of these agents, `builder` and `reviewer`; the orchestrator writes the
brief. The **full track** uses the planner, the panel and the verifier. Which task is which:
[workflow.md, "Two tracks"](workflow.md#two-tracks).

| Agent | Stage | Model · effort | Writes to | Never |
|---|---|---|---|---|
| `planner` | 1 Plan (full track) | Opus · high | `tasks/`, `docs/` | Writes application code |
| `builder` | 2 Build | Sonnet · high | Code, tests, migrations on its task branch; Build log | Commits to `main`, edits the status block, uses paid services |
| `reviewer` | 3 Review panel (always): code | Opus · high | Review section of the task file | Fixes code |
| `security-reviewer` | 3 Review panel (`security` tasks; full pass before each milestone): security | Opus · high | Review section | Fixes code |
| `qa-reviewer` | 3 Review panel (`schema`, `security`, `ai` tasks; new test layers): tests | Sonnet · high | Review section | Fixes code, writes the missing tests |
| `ux-reviewer` | 3 Review panel (full-track `ui` tasks; all the phase's screens before its demo): UI/UX, RTL, accessibility | Sonnet · high | Review section, `tasks/evidence/T###/review/` | Fixes code, decides Hebrew wording |
| `eval-engineer` | 3 Review panel (`ai` tasks): AI behaviour; owns eval datasets | Sonnet · high | `packages/eval-datasets`, Review section | Loosens a case to raise a score |
| `verifier` | 4 Verify (full track) | Sonnet · medium | Verification section, `tasks/evidence/` | Fixes code, says "should work" |

The **orchestrator** is the session that runs a task and lands it. When several sessions work, each is a **lane** with its own tasks, and the
one the owner talks to is the **coordinator**, since 2026-12-30 a Claude Project; see [workflow.md, "Coordinator and lanes"](workflow.md#coordinator-and-lanes).

Stage 3 is one round: `reviewer` alone on the fast track; on the full track a **review panel**, which
is `reviewer` plus the specialists the task needs, all in parallel and once. Which agents join for which task is in
[workflow.md, "The review panel"](workflow.md#the-review-panel).

Why review and verification are separate agents with fresh contexts: an agent that wrote code
tends to confirm it. The reviewer reads the diff before the build log; the verifier runs the
software instead of reading it.

## Project skills (`.claude/skills/`)

| Skill | Who uses it | What it does |
|---|---|---|
| `next-task` | orchestrator | Runs one task, or a lane of tasks, through its track, from brief to merged |
| `land` | orchestrator | Lands a finished pull request: `main` in once, CI, the readiness check, merge, clean up |
| `plan-phase` | orchestrator + planner | Breaks the next phase into board rows at the start of a phase |
| `verify` | anyone, when the owner asks or CI cannot run (not a task step: CI runs the gate) | Runs `make verify` and reports the result |
| `db-migration` | builder | Checklist for a schema change: migration, RLS, isolation test, snapshot schema |
| `run-evals` | eval-engineer, builder on `ai` tasks | Runs the eval suite within a budget and compares with the baseline |
| `new-adr` | anyone making a hard-to-reverse decision | Creates the next ADR from the template and indexes it |
| `phase-demo` | orchestrator | Prepares the end-of-phase demo, checks exit criteria, writes the retro |

## Skills already installed that this process uses

| Need | Skill or agent |
|---|---|
| Start and end of a session | `continue-from-handoff`, `create-handoff` |
| Spec for a fuzzy feature before planning | `agent-skills:spec` |
| Test-first building, proving a bug before fixing | `agent-skills:test` |
| A second, independent review of a risky diff | `/code-review`, `agent-skills:code-reviewer` |
| Deep security pass before a milestone | `security-audit`, `agent-skills:security-auditor` |
| Pre-launch checklist (from Phase 4, the pilot) | `agent-skills:ship` |
| Web performance check before pilot | `agent-skills:webperf` |
| Anything using the Anthropic API | `claude-api` — load it before writing or changing `LLMPort` code |
| Looking at the running web app | the built-in browser tools; `/run` |
| Understanding the codebase once it grows | `graphify` |

## Path-scoped rules (`.claude/rules/`)

Loaded automatically when an agent touches matching files, so the rules arrive exactly when they matter:

| File | Applies to |
|---|---|
| `api.md` | `apps/api/**`, `apps/workers/**` |
| `web.md` | `apps/web/**`, `packages/ui/**` |
| `database.md` | `supabase/**` |
| `ai.md` | LLM, receptionist, onboarding and eval code |

## Adding or changing an agent or skill

Change them when a phase retro shows a repeated failure, not speculatively. Keep each agent file
short enough to read in a minute. Frontmatter keys are case-sensitive and unknown keys are
silently ignored, so copy the shape of an existing file.

# T231 — the owner's request, 2026-12-12 (verbatim, binding)

Run task T231 with the `next-task` skill: Setup Agent v2 — technical design and ADR (the audit's "T2"). Full track, tags `ai` (docs only, no production code).

## Read first (in this order)
1. `CLAUDE.md`, `HANDOFF.md`, `tasks/BOARD.md`, `docs/process/workflow.md`.
2. `docs/plan/setup-agent-v2-audit.md`: the Phase 0 audit. 22 capabilities assessed, the LangGraph recommendation, a target shape (D1–D7) and a provisional task list T4–T9.
3. `docs/plan/setup-agent-v2-baseline.md` and `tasks/T229-conversation-benchmark.md`: the measured baseline of today's agent.
   - Haiku: context retention 47%, owner questions answered 0/21, true redundant questions 15%, multi-fact extraction 100%.
   - Sonnet 5.5 turned no failure into a pass, so the gap is architecture and prompts, not model size.
4. `tasks/T230-setup-spend-cap.md`: the per-business setup spend cap that is now on `main`.
5. ADR-007, ADR-010, ADR-024, ADR-025 (with its T223/T224 amendments), ADR-009, and `docs/plan/setup-ux-plan.md` (the owner's 2026-12-09 chapter decisions).

The owner's original v2 brief (outside the repo, read-only): `/Users/giladmeidan/Downloads/setup-agent-v2-claude-code-plan.md`
(§4 product behaviour, §5 principles, §6 LangGraph, §7 graph/tools, §8 vertical-agnostic, §9 context, §10 sources, §11 natural
conversation, §12 readiness, §13.4 design task, §13.5 independent verification, §15 evaluation, §16 production, §17 migration, §18 non-goals).

## Goal
A reviewed, repository-grounded technical design for Setup Agent v2 that the owner can approve and that becomes build tasks. Deliverables:
- `docs/plan/setup-agent-v2-design.md`
- `docs/decisions/ADR-035-…md`
- revised board rows for the build tasks, proposed in the task file
No production code, no prompt changes, no migrations.

## The owner's requirements (2026-12-12), all binding
1. **Preserve the safety architecture unchanged**: the verbatim-quote said/inferred rule (`onboarding/said.py`), provenance, suggestions
   and approval, undo, `brain_nones`, tenant isolation (RLS), idempotent turns, the interview lock and safe persistence. The new
   conversational behaviour must not weaken any of them. Where multi-turn evidence needs something new (e.g. "כן" confirming a value the
   agent showed), design an explicit, reviewable extension. Never loosen the existing rule.
2. **The vertical-agnostic discovery engine is a core architectural requirement.**
   - Don't just move salon wording into configuration.
   - The generic engine owns conversation, context, planning, tools, evidence handling and safety.
   - A domain configuration defines that business type's concepts, requirements, relationships and discovery guidance (terminology,
     examples, source guidance, readiness criteria).
   - Inspect the existing template/catalog model first (`packages/domain-schemas/salon-template.json`, `brain/catalog.py`,
     `brain/coverage.py`, the closed `Check`/`Predicate` enums, `salon_catalog()` callers). Extend it rather than building a parallel plugin system.
   - Show, as an acceptance test on paper, what a second vertical (e.g. property management) would need: its schemas, requirements,
     terminology and evals, not changes to the orchestration.
   - Building a second vertical is out of scope.
3. **Inspect the existing implementation again before designing each part.** Reuse working components; avoid unnecessary abstractions or rewrites.
   - The audit found the receptionist's bounded, streamed tool loop (`receptionist/loop.py`) reusable.
   - LangGraph is not adopted unless the code shows a concrete need. ADR-007's revisit trigger is the test.
   - For every component, state reuse unchanged / extend / new, with file references.
4. **Do not decide on a larger model without measurement.** The production model is decided by an eval run after the core change (T4).
   Opus is compared only then, with `--estimate` first and the owner's yes for the spend.

## The design must cover (the audit brief's §13.4 topics)
- Product behaviour, with 4–6 example conversations in natural Israeli Hebrew showing: acknowledgement only of what code recorded;
  answering an owner question from the Brain; resolving a reference from earlier turns; deferral; a correction; a confirmation of a
  source value; a topic change.
- Each decision D1–D7 from the audit, confirmed, changed or rejected, with reasons and code references:
  memory from recent turns plus code-built open items (no new table unless justified); acknowledgement grounded in rows; candidates
  across all groups; owner questions answered from the Brain; confirmation evidence; chapters as progress only; the feature flag.
- Every failure in T229's baseline mapped to the design change that fixes it, and the T229 check that will prove it.
- Tool contracts and authorization for the read tools: Brain, pending suggestions and conflicts, source search over `documents`. Each
  business-scoped, bounded, injection-safe, and added to the tenant-isolation matrix.
- Limits on loops, tool calls and deadlines. Cost per turn against T230's $0.50/day cap.
- Persistence, idempotency, recovery and rollback (old path kept behind the flag).
- Evaluation plan: T229 targets (≥95% retention, ≤10% true redundant questions, owner questions answered, naturalness 4.3/5 by human
  rating); the 55 existing interview cases still pass, any re-scoping written down, never silently loosened; new eval cases for new behaviour.
- Frontend changes and API-contract compatibility (`OnboardingSession`, `InterviewView`, `OpenQuestion`, the SSE events).
- Explicit non-goals.

## Owner decisions to put to the owner, not to decide
- **O1:** chapters become a progress display only (no server-side gate, no forced "ממשיכים"). Partly reverses the 2026-12-09 decision.
- **O4:** the Hebrew voice of the examples.
- Anything that changes scope, costs money, or adds a migration to the build tasks' plan.

## Process
- Branch `task/T231-setup-agent-v2-design` in its own worktree from the latest `origin/main`. `planner` writes the brief.
- Review panel: `reviewer`, `security-reviewer` (trust boundary, tools, tenant isolation, prompt injection) and `eval-engineer`, one
  round, with the §13.5 challenge list: Is any new framework justified? Does the design duplicate state or services? Is the engine
  genuinely vertical-agnostic? Is the trust boundary preserved? Can context summaries become evidence? Can source content influence
  tools? Can loops exceed budgets? Does isolation hold through every tool? Is rollback safe? Does it fix the rigidity rather than move it?
- A docs-and-ADR pull request through CI. No real model calls; if one seems needed, ask the owner first (Haiku only, with a cost).
- End with: the Hebrew example conversations; the D1–D7 decisions; the build tasks with board rows (each one thing the owner can try,
  track and tags, files, dependencies, which one writes a migration); the O1 question. Then stop for the owner's approval before any build task starts.

---
name: plan-phase
description: Break the next phase of the dev plan into board rows with dependencies, tags and parallel groups. Use at the start of a phase, after the previous phase's demo was accepted.
argument-hint: "[phase-number]"
---
Prepare phase $ARGUMENTS of `docs/plan/mvp_dev_plan.md` for building.

1. Read the phase section of the dev plan, the previous phase's retro (in its demo task file),
   `docs/product/product_plan.md` for the requirements in scope, and the current code.
2. Start the `planner` agent to turn the phase's task sketch into final board rows. It may split,
   merge or reorder tasks, and must say why when it departs from the dev plan.
3. Each row needs: ID, title, tags, depends-on, and "touches" (top-level paths) so parallel work
   can be judged.
4. Check the rows against the phase's exit criteria: every criterion must be delivered by some
   task, and no task should deliver nothing an exit criterion needs. Cut those.
5. List what the owner must provide for this phase (accounts, keys, decisions) and its cost.
6. Show the owner the rows and the owner actions. After their yes, write the rows to
   `tasks/BOARD.md` and update the dev plan if tasks changed.

Briefs are written one task at a time by `next-task`, not here; what is learned building T201
should shape T202's brief.

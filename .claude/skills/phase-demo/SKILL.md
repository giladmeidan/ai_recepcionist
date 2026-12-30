---
name: phase-demo
description: Close a phase - check its exit criteria, prepare the demo the owner will run, and write the retro. Use when every task in a phase is done.
argument-hint: "[phase-number]"
---
1. List the exit criteria for phase $ARGUMENTS from `docs/plan/mvp_dev_plan.md`.
2. On a clean clone of `main` (a fresh worktree is fine): `make up`, `make verify`, `make e2e`,
   and for phases with model behaviour, the full eval run. Record the output.
3. Start `security-reviewer` for a full pass over everything merged in the phase, and `ux-reviewer` for
   one pass over all the phase's screens. Blockers and majors are fixed before the demo; the rest goes
   to `tasks/BEFORE_PILOT.md` or is dropped.
4. Update `make demo` and write `docs/runbooks/demo-phase-N.md`: the exact steps the owner
   follows, in plain language, with what they should see at each step. Run it yourself first,
   start to finish, as the owner would. Then hold back every change to what the demo shows until the owner has
   run it; if one must merge, rehearse the changed steps again before you call the demo ready.
   Keep the owner's run to about 15 minutes: what needs the owner's own phone or accounts is asked for when
   the task that builds it merges, not saved for the end.
5. Tick each exit criterion with its evidence, or mark it not met. Do not round up. Name the version the
   evidence is from; if that path changed since, repeat the check or write that it was not repeated.
6. Give the owner: the demo steps, the criteria table, the known gaps, and a set of real
   Hebrew transcripts to judge.
7. After the owner's verdict, write the retro in the phase's demo task file:
   - what the owner sent back → new board rows
   - what slowed agents down or caused rework → the doc, rule, agent or skill to change
   - how fast it went, against workflow.md "Why two tracks": median time from first agent to merge,
     the share of agent time that went to planned rows, the CI run time
   - make those changes now, before the next phase starts
8. Update `HANDOFF.md`, then run `plan-phase` for the next phase.

The phase is done when the owner says so, not when the tasks are. If the owner closes it without the demo, write
that criterion as not met, and put the run in `tasks/BEFORE_PILOT.md` with its trigger.

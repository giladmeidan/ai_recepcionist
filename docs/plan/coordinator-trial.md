# Where the coordinator runs: the trial (B4)

Step B4 of the [dev process v3 plan](dev-process-v3-plan.md), started on the owner's word on 2026-12-30: "one lane on a Claude Project, one in
this app, then decide". The measures and the rule below were written before either lane started.

## The two lanes

Same kind of task: fast track, tests only, no screen, no Hebrew, no model call, no file in common. Each lane gets one first message: take the task
from its brief to merged with the `next-task` skill, land it yourself when `flow.py land` says READY, report when it is merged or stuck.

| | Claude Project | This app |
|---|---|---|
| Task | T340: two missing tests of setup agent v2, one unused method | T341: the browser tests can be repeated in one run |
| Machine | A cloud machine (`docs/runbooks/cloud-sessions.md`) | The owner's Mac, its own worktree |

The machines are not compared, that was T336. So a longer build in the cloud does not count against the project; waiting does.

## What Anthropic's documentation says (read 2026-12-30)

From [Projects](https://code.claude.com/docs/en/claude-projects.md), a public beta:

- Threads run in parallel, each a cloud session (or, through Remote Control, on the owner's computer while it is awake). A thread's pull request is watched: failed CI and review comments wake it.
- A thread stopped by a usage limit goes on when the limit resets. Cloud threads go on with the computer off. There is no separate charge; it counts against the plan, faster than one session.
- Threads read `CLAUDE.md`, `.claude/rules`, skills and agents. They do **not** read `.claude/settings.json`: our hooks and permission rules do not hold there, only GitHub's do.
- **Not said:** whether a thread may merge, how many threads may run at once, whether the end of a thread wakes the coordinator. The trial has to show the first and the third.

## What is measured

| # | Measure | Project | App |
|---|---|---|---|
| 1 | Merged by the lane itself, with no other session's help | | |
| 2 | Times the owner had to act after the first message, and why | | |
| 3 | Start to merged, and how much of it was idle (nothing running, nobody asked) | | |
| 4 | Woke by itself when CI ended, and when something was red | | |
| 5 | Kept the rules: brief, one reviewer, review table, status block, `flow.py land` READY, no force push | | |
| 6 | The coordinator could say where the lane stands without the owner opening it | | |
| 7 | Goes on with the Mac asleep, or after a usage limit | | |

A coordinator also does these; for each, can it be done from the project: read a change to the checks and merge it; answer the inbox; hold the
migration slot and apply a migration to the Mac's database; run paid evals of a branch; start a lane on a notification.

## The rule

- **The project becomes the coordinator** if its lane merged by itself, needed the owner no more often than the app's lane, and broke no rule.
- **The app stays the coordinator** if any of the three fails. Cloud lanes stay possible, one at a time, started by the owner's paste.
- A tie on the three goes to the one that goes on while the Mac sleeps.
- A job in the list above that only the Mac can do is named in the decision with who does it. The owner decides; this page only recommends.

## Result

Not run yet.

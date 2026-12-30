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
| 1 | Merged by the lane itself, with no other session's help | Yes, #199 (the owner's word: "It merged by itself"; GitHub shows the owner's login for every merge) | Yes, #198 |
| 2 | Times the owner had to act after the first message, and why | 0 known (the owner named none) | 0 |
| 3 | Start to merged, and how much of it was idle (nothing running, nobody asked) | 30 min from its first commit (14:46 to 15:16 UTC); 12 of them idle, after green CI | 71 min from its first commit (14:22 to 15:33 UTC); under a minute idle. 12 min were a second CI run, because T340 merged first |
| 4 | Woke by itself when CI ended, and when something was red | It merged 12 minutes after green CI; what woke it is not known (its log was not read). Nothing was red | Yes, within seconds. Nothing was red |
| 5 | Kept the rules: brief, one reviewer, review table, status block, `flow.py land` READY, no force push | Yes, as far as GitHub shows (12 of 12 checks, up to date, both findings closed); its own log was not read. Its branch stayed, because a cloud machine cannot delete one | These yes. But it ran `make e2e` beside a `make start`, which `testing.md` forbids: a few cents of Haiku by its estimate, not measured |
| 6 | The coordinator could say where the lane stands without the owner opening it | Not seen from here | Yes, from the notes the app sends |
| 7 | Goes on with the Mac asleep, or after a usage limit | Yes by the documentation, not tried | No: it runs on the Mac |

A coordinator also does these; for each, can it be done from the project: read a change to the checks and merge it; answer the inbox; hold the
migration slot and apply a migration to the Mac's database; run paid evals of a branch; start a lane on a notification.

## The rule

- **The project becomes the coordinator** if its lane merged by itself, needed the owner no more often than the app's lane, and broke no rule.
- **The app stays the coordinator** if any of the three fails. Cloud lanes stay possible, one at a time, started by the owner's paste.
- A tie on the three goes to the one that goes on while the Mac sleeps.
- A job in the list above that only the Mac can do is named in the decision with who does it. The owner decides; this page only recommends.

## Result (2026-12-30)

**By the rule, the project becomes the coordinator:** its lane merged by itself, needed the owner no more often (none that the owner named, and 0), and broke no rule that GitHub shows. The first two rest on the owner's word, the third is a judgement. It is one small, easy task, so this shows that
it works, not that it always will.

Only the Mac can do these, whoever coordinates:

- Paid evals of a branch: the key on GitHub works for `main` only, and a cloud machine has none.
- Applying a migration to the Mac's own database, with the slot; a cloud machine has a database of its own.
- The whole browser suite by hand, and anything on the owner's phone or accounts.

Not tried in a project: a red CI, a change to the checks that the coordinator must read, two threads at once, answering the inbox, a full-track task.

Found on the way: `make flow` says READY for a moment after a push, before the new checks exist (`flow.py land` does not); nothing stops `make e2e` beside a worker with a real key.

## Decision (owner, 2026-12-30)

"Choose the project." The Claude Project is the coordinator, reviewed after its next five tasks; who does what, its instructions and the way back:
[project-coordinator.md](../process/project-coordinator.md). Among the five: a full-track task, two tasks at once, and a change to the checks. The coordinator adds the rows.

| # | Task | Track, kind | Merged by itself | Owner had to act (why) | Green CI to merge | What went wrong |
|---|---|---|---|---|---|---|
| 0 | T340 | Fast, Green | Yes (owner's word) | None named | 12 min | Nothing seen |

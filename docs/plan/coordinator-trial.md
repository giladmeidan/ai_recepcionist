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
| 1 | T345 | Fast, Green; beside T346 | Yes | No | 2 min | T343 merged first, so the CI run on the old base was lost (about 12 min) |
| 2 | T346 | Fast, Green; beside T345 | Yes | No | Under 1 min | Two of its three finished CI rounds were repeats, because other pull requests merged first (about 32 min of waits, the thread's figure) |
| 3 | T347 | Full, Guarded, migration | **No:** a session on the owner's Mac merged it | Twice: the yes to start, and pasting the landing text into that session | 29 min | Two red CI rounds; five pushes after the first |
| 4 | T348 | Fast, Green | Yes | No | 1 min | Two red CI rounds: a T347 test already fixed there, and a busy port that passed on a re-run. 19 min waiting for T347 to merge |
| 5 | T349 | Fast, Green | Yes | No | 1 min | One red browser test, gone after the review fixes. 23 min waiting for T347 and T348 to merge |
| 6 | T350 | Fast, Green; after the fifth | Yes | No | 4 min | 21 min waiting for T348 and T349; a browser leg hung for 14 min on GitHub's machine, cancelled and re-run |
| 7 | T361 | Fast, Green; beside T360 | Yes | No | Under 1 min | Nothing seen |
| 8 | T360 | Full, Amber; beside T361 | Yes | No | Under 1 min | One red CI leg: the port of the database was busy on GitHub's machine, no test ran there |
| 9 | T228 | Full, Amber (`security`) | Yes | Twice: the scope, and merging before T351 and T352 | Under 1 min | Nothing red. It was green at 13:26 and waited until 16:13 for the agreed merge order |
| 10 | T362 | Fast, Green; beside T352 | Yes | No | Under 1 min | Nothing red; three CI runs cancelled by its own later pushes |
| 11 | T351 | Full, Guarded, migration, paid runs | **No:** a session on the owner's Mac merged it | At least five times: the scope, the Mac, a commit address, what to do with a missed treatment, landing before T352. And closing the app for a test | 60 min: migration and suites on the Mac | One red CI round. Paid runs 1 and 2 failed, run 3 passed (0.049 USD) |
| 12 | T363 | Fast, Green | Yes | No | Under 1 min | Nothing red. It was green at 17:17 and waited until 18:02 for T351 |
| 13 | T352 | Full, Guarded, migration, paid runs | **No:** a session on the owner's Mac merged it, on the owner's yes | At least nine typed answers: scope, paid runs, a corrected checker, a change of design, two missed marks, the merge | 37 min: migration and suites on the Mac | Ten paid runs (1.277 USD). Nine failed on how she worded the booking summary, until code wrote it. Two sets still missed their marks; the owner accepted both (T352-8, T352-9) |
| 14 | T366, with the menu of T371 | Full, Amber (`security`) | Yes | Once: the page and its new read | Under 1 min | One red CI leg, passed on a re-run; its thread says a busy port |
| 15 | T365 | Fast, Green; beside T353 | Yes | No | Under 1 min | Nothing red. Two CI runs cancelled by its own later pushes |
| 16 | T372 | Fast, Guarded (a change to the checks) | **No, by the rule:** a thread that did not build it read and merged it | Once: the yes to the cap, which came before the task | 1 min | It was first a pull request with no task (#223); `flow.py land` refused that, so the same change went through CI again |
| 17 | T460 | Full, Guarded (`security`; it changed `scripts/start.sh`) | **No, by the rule:** another thread merged it | Once: the scope | 2 min | Nothing red |
| 18 | T371, its rest | Full, Amber | Yes | No | Under 1 min | Nothing red |
| 19 | T364 | Full, Amber (`ai`), paid runs | Yes | Once: the scope | 1 min | One red CI round, a type error in its own test; one leg re-run. Its paid runs were done on the Mac (0.0941 USD) |
| 20 | T367 | Full, Amber (`security`) | Yes | Once: the scope | 1 min | One red CI round, a type error in a test |
| 21 | T370 | Full, Amber, migration | **No:** a session on the owner's Mac merged it, on the owner's yes | Twice: the scope, and 0.25 USD instead of 0.20 for the run after the merge (GitHub's smallest limit) | 74 min: migration and suites on the Mac | One red CI leg: a second test counts the interview cases. Two CI runs cancelled by its own later pushes |

### The five tasks (30 to 31 December 2026, UTC)

| Task | Pull request | Started | Merged | Start to merged |
|---|---|---|---|---|
| T345 | #203 | 20:06 | 20:46 | 40 min |
| T346 | #202 | 20:06 | 21:05 | 59 min |
| T347 | #205 | 20:48 (the yes) | 23:20 | 2 h 32 min |
| T348 | #207 | 21:35 | 23:36 | 2 h 1 min |
| T349 | #208 | 22:16 | 23:50 | 1 h 34 min |
| T350, after the fifth | #209 | 23:01 | 00:15 | 1 h 14 min |

Merge times, CI rounds and "green CI to merge" were read from GitHub. Start times, the causes of the waits and how often the owner had to act come from the
threads' own reports: GitHub does not show them. No model money was spent, by the same reports.

What the trial asked for:

- **Two tasks at once:** done, T345 beside T346.
- **A full-track task:** done, T347, but its merge needed the Mac (a migration and guarded files).
- **A change to the checks: not met.** T347 changed guarded files (`pyproject.toml`'s import contracts, `test_import_boundaries.py`, the isolation tests'
  `conftest.py`) and was merged on the Mac, but the task planned for this, two stricter checks, has not run.

Whether the project stays the coordinator is the owner's to decide, and is not decided yet.

### After the five (31 December 2026 and 1 January 2027, UTC)

In the order they merged. Read as above: GitHub for the merge times and CI, the task files for the spend, the threads' reports for the rest.

| Task | Pull request | Started | Merged | Start to merged |
|---|---|---|---|---|
| T361 | #216 | 13:49 | 14:19 | 31 min |
| T360 | #217 | 13:42 | 15:55 | 2 h 13 min |
| T228 | #214 | 12:33 (the yes) | 16:25 | 3 h 52 min |
| T362 | #218 | 15:55 | 16:43 | 49 min |
| T351 | #213 | 09:16 (the yes) | 18:01 | 8 h 45 min |
| T363 | #219 | 16:26 | 18:16 | 1 h 50 min |
| T352 | #211 | 02:09 (the yes: 20:56 the day before) | 19:05 | 16 h 56 min |
| T366 | #220 | 16:57 | 19:28 | 2 h 31 min |
| T365 | #224 | 19:28 | 20:04 | 36 min |
| T372 | #225, first #223 | 19:33 | 20:21 | 48 min |
| T460 | #229 | 20:57 (the yes) | 22:42 | 1 h 45 min |
| T371 | #230 | 22:41 | 23:31 | 50 min |
| T364 | #231 | 23:32 | 01:09 | 1 h 37 min |
| T367 | #232 | 00:27 | 03:14 | 2 h 47 min |
| T370 | #233 | 02:34 | 05:44 | 3 h 10 min |
| T375 | #235 | 07:47 | 08:00 | 13 min |
| T377 | #238 | 07:56 (the yes) | 08:08 | 12 min |
| T368 | #236 | 07:28 (the yes: 22:09 the day before) | 08:40 | 1 h 12 min |
| T376 | #237 | 08:00 (first commit) | 08:51 | 51 min, 24 of them held for #234 and #236 |
| T369 | #241 | after 07:47 (the yes: 22:10 the day before) | 09:32 | under 1 h 45 min |
| T380 | #240 | 08:37 (the yes: 08:36) | 10:51, from the Mac | 2 h 14 min |
| T385 | #244 | about 09:40, after the try-out on the Mac | 11:28 | about 1 h 48 min; one CI leg re-run: GitHub's checkout timed out before any test |
| T379 | #243 | 08:36 (the yes) | 12:20, from the Mac | 3 h 44 min |
| T387 | #246 | 13:28 (the yes) | 14:49 | 1 h 21 min |
| T353 | #228 | 19:22 the day before (the yes) | 16:19, from the Mac | 20 h 57 min; a migration, $1.2555 of $1.80, and three Google booking misses and two WhatsApp misses accepted by the owner for this task only |
| T388 | #247 | 14:22 (the go-ahead) | 16:37 | 2 h 15 min, held at the end for #228 |
| T378 | #242 | 08:43 (the yes to its third scope) | 17:30, from the Mac | 8 h 47 min; a migration |
| T381 | #248 | 09:38 (the yes) | 19:23, from the Mac | 9 h 45 min, waiting for T353, T379 and T380 first; two migrations |
| T389 | #251 | 18:42 (the pull request) | 19:43 | 1 h 1 min, held for #248 |
| T390 | #253 | 19:40 (the pull request) | 20:54 | 1 h 14 min |
| T383 | #249 | 13:15 (the yes) | 22:30, from the Mac | 9 h 15 min; a migration; its test set-up used up the Mac's database connections, which took two fixes and two more CI rounds |
| T373 | #250 | 07:48 (first part), 15:42 (the rest, after #228) | 23:27, from the Mac | 15 h 39 min with the wait for #228; $0.0208 in two paid runs: the first missed (16 of 18, mark 90%), the second passed |
| T384 | #254 | 18:38 | 00:24 (2 January), from the Mac | 5 h 46 min; a migration; three red CI runs before the first green one (22:03), then #249 and #250 taken in |
| T391 | #258 | 09:44 (2 January, the yes) | 10:56 | 1 h 12 min; a change to the checks, read and merged by another thread; two CI legs re-run once, both on tests it does not touch |
| T392 | #259 | 10:36 (the go-ahead) | 11:16 | 40 min; one of those two tests, fixed |
| T393 | #260 | 10:36 (the go-ahead) | 11:37 | 1 h 1 min; a change to the checks, read and merged by another thread |
| T386 | #255 | 13:28 (1 January, the yes) | 12:43 (2 January) | 23 h 15 min; $0.9465 in paid runs, stopped three times by a checker that took right sentences for mistakes; the owner accepted one miss |

- **Screens and reads went through alone:** seven of the first ten merged themselves within a minute of green CI, and five of those needed the owner for nothing
  but the one yes to the whole list of tasks (T360 to T371).
- **A migration or a paid run needs the Mac and the owner:** T351 and T352 took most of the day, and other finished work waited for them.
- **A change to the checks, read and merged by a thread that did not build it, now works in the project:** T372 (scripts and their tests) and two changes to the
  rules, #222 and #226. The reader stopped twice, rightly: at #223, which had no task, and at #226, whose text passed the coordinator's reading off as the owner's.

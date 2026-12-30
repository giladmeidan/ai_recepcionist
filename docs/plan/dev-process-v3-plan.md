# Dev process v3: from a relay race to a factory

Status: **Phase A approved by the owner on 2026-12-28**, with decisions 1 to 4 of section 6 as recommended (now in
`docs/process/standing-answers.md`). Built by T332 (A1 to A3), T333 and T334 (A4). **Phase B started on the owner's word on 2026-12-28** (T336: B1 and the trial's first half: go for building a task there, no-go for the whole gate; T337: a cloud session took one real task from brief to a reviewed, green pull request in 45 minutes (16:49 to 17:34 UTC). It was Guarded, so the coordinator merged it; a merge by a cloud session itself is still to be seen, on the next Green task there. T338: `flow.py land` says when a branch has no checkout here. B3, T339: the evals workflow is built, decision 5 is yes (2026-12-28: a key usable only from `main`) and a paid run from `main` passed on 2026-12-30. B4, 2026-12-30: [the trial](coordinator-trial.md), T340 and T341: a cloud thread merged its own work, and the owner chose the Claude Project as coordinator, reviewed after five tasks; T342. Phase B is done). Phases C and D wait for their own yes. Second version, corrected
after an independent review. Each phase replaces its part of `docs/process/workflow.md`.

## 1. The idea in five lines

Today sessions wait: for the owner, for each other, for the one shared database. Every wait is a place to get stuck.

1. **You are asked once, before work starts,** and small choices go ahead on the recommendation.
2. **A blocked task never blocks a lane.** The session takes the next task instead of waiting.
3. **A lane owns its work to the end.** One session takes a few related tasks from brief to merged. No relay.
4. **Each lane gets its own cloud machine and database.** No taking turns, and your Mac can be closed.
5. **A rule that matters becomes a check.** A rule that is only written down is a wish.

## 2. What I found

From 170 session transcripts, 847 subagent transcripts, 181 pull requests and the last 500 CI runs (27 Nov to 28 Dec).

| # | Hole | Evidence |
|---|---|---|
| H1 | **One question to you can stop everything** | #177 waited 39 hours on four answers (18 to 19 Dec). About 43 hours of waiting in other sessions piled up behind it |
| H2 | **Sessions wait for "tell me when X is merged"** | 9 waits of over 2 hours, 58 session-hours together (some overlap). They start nothing else meanwhile |
| H3 | **Task sessions may not finish their own work** | `workflow.md` tells them to stop at an open pull request and report. 478 messages between sessions so far; 3.5 per merge before 6 Dec, 1.8 since |
| H4 | **Ready work sits** | From the first full green CI run to merge: median 10 minutes, but 36 of 92 task pull requests took over 15, and 21 over an hour. Some of that is late fixes, not waiting |
| H5 | **Every task edits the same two files** | 48 of the last 51 merges changed the board or the handoff: a built-in conflict |
| H6 | **One database for everyone** | 100 messages about whose "window" it is. Fewer lately, but it still held up T330 and T331 |
| H7 | **Written rules are only sometimes followed** | On 5 Dec two habits were banned in writing. Local `make verify` fell from 10% of shell time to almost none. Sleep-and-check loops did not move: 33% before, 36% after |
| H8 | **Nothing is enforced** | No `.claude/settings.json`, no hooks, no deny rules |
| H9 | **Agents carry too much paper** | `CLAUDE.md` is 19.6 KB; the process, overview and board files are 288 KB together |
| H10 | **Nights are empty** | 15 of 178 merges happened between 02:00 and 11:00 |

**The four answers #177 waited for,** and what would have avoided the wait:

| Question | Waited | What would have avoided it |
|---|---|---|
| Raise the model-test budget to $3.50? | 22.4 h | A standing budget you set once |
| Add a guard against false "booked" wording? | 14.0 h | A technical choice: go ahead on the recommendation |
| Merge although the 98% booking mark is not met? | 1.4 h | Nothing. This one is truly yours |
| Have you stopped the app on your Mac? | 1.2 h | A separate machine |

**What is already good, and stays:** the task file as the baton, reviewers with a fresh context, the required `verify` check, the rule
that a branch must be up to date, invariants, ADRs.

**You have already built in the cloud.** Seven pull requests on 16 and 17 December (most of billing, T325, T326), median 85 minutes from first
commit to merge. Local tasks on the same two days took 67, so **the cloud is not faster**. What it gives is a separate database per
lane, work that continues with the Mac closed, and room for more lanes. In most of those seven the database stack could not start.

## 3. How it works after the change

```
 You ──► Coordinator ──► Lane A (own machine, own database) ──► pull request ──► checks ──► main
  ▲      (assigns lanes,  Lane B (own machine, own database) ──► pull request ──► checks ──► main
  │       never relays)
  └── Decision inbox: only what is yours, each with a recommendation
```

| Kind of work | Who lands it |
|---|---|
| **Green:** fast track | The lane, when `verify` is green and the reviewer's blockers and majors are closed |
| **Amber:** full track (permissions, customer data, AI actions, migrations) | The lane, with the full panel and verifier recorded |
| **Guarded:** changes to the checks themselves (`.github/`, `Makefile`, `scripts/`, hooks) | The coordinator reads the change first. A pull request runs its own copy of the checks, so a lane must not approve its own. 22 of the last 51 merges touched these files |
| **Red:** deletes data, real money, weaker security, new accounts, a missed quality mark | You, every time |

New Hebrew wording ships as a draft and is collected for you to read. It does not stop a merge.

## 4. The work, in four phases

Each phase is useful alone and can be undone. We look at the numbers in section 5 before starting the next.

### Phase A: stop the waiting (on the Mac, no cloud needed)

| Task | What | Fixes |
|---|---|---|
| A1 | **Ask once.** Before a lane starts, its likely questions come to you in one list. Standing answers (test budget, what counts as a technical choice) are kept in one short file. Later questions go to one inbox with a recommendation; easy-to-undo ones go ahead after a time you set | H1 |
| A2 | **No more shared lists.** Each task file gets a small status block; the board and most of the handoff are generated from them | H5 |
| A3 | **Lanes land their own work,** with a `land` skill, and never wait behind another task: blocked means "take the next one". **`make flow`** shows every lane, its pull request, what it waits for and for how long | H2, H3, H4 |
| A4 | **Hooks**, in a new `.claude/settings.json`, each with tests, first as warnings and then enforced: (1) a session cannot go quiet with unfinished work, unless something is running in the background or a typed reason is in the inbox; (2) refuse sleep loops; (3) refuse force-push and `make down`; (4) show live status at session start | H2, H7, H8 |

Hook 2 needs care. Replayed on your history it catches 1,345 commands (38.6 hours), but nearly all are subagents waiting for tests, and a quarter
ended within 8 seconds. So A4 first gives subagents a better way to wait, and only then blocks the old one.

### Phase B: prove the cloud, then move

| Task | What |
|---|---|
| B1 | **The cloud setup script**: the right Node and uv versions, a browser, and the database images stored so sessions start ready |
| B2 | **A go or no-go trial** on one machine: `make up`, the full gate, the browser tests, then one real fast task to merge. It writes down what worked and what did not |
| B3 | **Real-model evals as a GitHub workflow**, started by hand, with a hard budget. Cloud machines now block calls made with your own API key by default |
| B4 | **Choose the coordinator**: a Claude Project (runs lanes, follows their pull requests, continues after usage limits) or this desktop app. One lane on each, then decide |

Known obstacles, all checked today, none yet tried on a cloud machine:

- **Database images.** Blocked in your earlier cloud sessions, and you chose not to open more network access. All five are also on Docker Hub, which
  is allowed by default. Two have other names there and must be renamed by the script.
- **The test browser** downloads from a site that is not allowed by default. The machine already has Chrome; T325 used that.
- **`gh pr` commands do not work there.** Our skills must use GitHub's other interface.
- **Hooks do not run in Project threads.** There, the checks in GitHub are the only enforcement.

If the trial fails, lanes stay on the Mac and Phases A, C and D still stand.

**What stays on your Mac:** demos from your phone, the real Google and WhatsApp connections, and one database that only ever holds `main`.

### Phase C: GitHub lands the work, and agents carry less

| Task | What |
|---|---|
| C1 | **The lander.** A lane adds a `land` label. A small workflow, run from `main`'s own copy, takes one pull request at a time, brings `main` in, waits for `verify` and merges. On red or conflict it removes the label and wakes the lane. It refuses Guarded and Red work, and anything from outside your account |
| C2 | **Review record check.** At landing, a script checks that every required review is recorded and no blocker or major is open. It proves the reviews were recorded, not that they were good |
| C3 | **Paper diet.** `CLAUDE.md` to about a third of its size. Every process rule gets a check that enforces it or an expiry date |
| C4 | **Skills for repeated work** (below) |

| Skill | Replaces |
|---|---|
| `lane` | `next-task` plus the hand-offs to the orchestrator |
| `land` (from A3) | Bringing `main` in, checking CI, merging, cleaning up: about 1,500 `gh` calls by hand so far |
| `ci-triage` | Reading failed runs: finds the first real error, knows the flaky tests, retries once, then reports |
| `drive-app` | Opening the app by hand: starts it, walks the changed flow in Hebrew on phone and desktop, checks the database, saves a recording. Anthropic's Claude Code team reports that skills like this had the largest effect on quality |
| `paid-run` | Eval and recording runs: checks the budget, runs, compares with the baseline (332 runs so far) |

### Phase D: the ambitious part (only after A and B moved the numbers)

| Task | What |
|---|---|
| D1 | **Night shift.** Lanes start in the evening on answers you gave that day, and you wake up to landed work and one short list |
| D2 | **Mystery shopper.** Every night invented Hebrew customers try to confuse the receptionist through the WhatsApp simulator. New failures become proposed tasks and eval cases |
| D3 | **Hidden exam.** The planner writes a few acceptance scenarios the builder cannot see; only the verifier runs them. A builder cannot write code just to pass the tests it knows |
| D4 | **Patrol.** A scheduled agent finds quiet lanes and restarts them from the task file |
| D5 | **The process improves itself.** Weekly, a script measures section 5 from the transcripts and proposes at most three changes: a check first, a written rule last |

## 5. How we will know it worked

| Measure | Today | Target |
|---|---|---|
| Hours of work stopped on a question to you | 39 on #177 alone | under 4 a week, except Red |
| Waits of over 2 hours on another session | 9 in a month | 0 |
| Task pull requests merged over an hour after the first full green | 21 of 92 | under 5% |
| Merges that hand-edit the board or handoff | 48 of 51 | 0 |
| Messages between sessions per merge | 1.8 | under 0.5 |
| Shell time in sleep loops | 36% | under 5% |
| Merges between 02:00 and 11:00 | 8% | over 30% (Phase D) |
| Bugs found after merge | not measured | measured from Phase A. If it rises, Amber work goes back to you |

## 6. Decisions that are yours

| # | Decision | Needed for | My recommendation |
|---|---|---|---|
| 1 | May lanes land Green and Amber work without asking you? Today the orchestrator does this; now the session that built it would | A | Yes. Guarded goes to the coordinator, Red to you |
| 2 | A standing model-test budget, Haiku only | A | $5 a week in total, at most $1.50 a task. The $10 monthly API limit of 2026-12-11 still holds, so the month can end the runs first |
| 3 | Easy-to-undo choices go ahead on the recommendation after a set time | A | Yes, after 2 hours |
| 4 | New Hebrew wording ships as a draft you read later | A | Yes, until there are real customers |
| 5 | An API key stored in GitHub for evals | B | Yes, usable only from `main` |
| 6 | A GitHub token for the lander, this repository only | C | Yes. GitHub's built-in token cannot restart CI without a click |
| 7 | The repository is public, and this plan puts more of your process in it | any time | Decide on purpose. Private would use paid CI minutes: one full run is about 53 machine-minutes |

## 7. What I would not do

- **Move to the cloud for speed.** Move for separate databases and closed-lid work.
- **Put more builders on one feature.** Parallel lanes and parallel reviews pay off; several builders on one feature mostly make conflicts.
- **Turn off the required check or the up-to-date rule.**
- **Adopt an outside orchestration framework.** GitHub and Claude Code already have the parts.
- **Move the repository into a GitHub organisation just for its built-in merge queue.** It would replace C1, but it is another account to run and works on the free plan only while the repository is public. Worth another look if C1 proves fiddly.

## 8. Limits of this plan

- Agents act on GitHub as you, so "Red needs the owner" is held by checks and refusals, not by a separate identity. Closing that fully needs a
  separate GitHub account or app for agents.
- By default Claude Code's auto mode blocks merging a pull request no human approved. It rarely happened here (1 refusal in 184 merge commands), but
  cloud sessions cannot load your personal settings, so B2 must test it. This is one more reason for C1.
- Projects and cloud scheduled tasks are previews and may change.
- Waits were found by searching the last message before each long gap, so those counts are close, not exact.

## 9. Sources

- Claude Code docs: [cloud environments](https://code.claude.com/docs/en/cloud-environments), [Projects](https://code.claude.com/docs/en/claude-projects), [what auto mode blocks](https://code.claude.com/docs/en/permission-modes), [auto mode settings](https://code.claude.com/docs/en/auto-mode-config), [messages between sessions](https://code.claude.com/docs/en/cross-session-messaging), [hooks](https://code.claude.com/docs/en/hooks), [scheduled tasks](https://code.claude.com/docs/en/routines)
- Anthropic engineers: [harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps), [parallel Claudes building a compiler](https://www.anthropic.com/engineering/building-c-compiler), [effective harnesses](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents), [how the Claude Code team uses skills](https://claude.dev/blog/lessons-from-building-claude-code-how-we-use-skills/)
- Others, first-hand: [OpenAI on harness engineering](https://openai.com/index/harness-engineering/), [Stripe's Minions](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2). The hidden exam is StrongDM's idea, [reported by Simon Willison](https://simonwillison.net/2026/Feb/7/software-factory/)
- GitHub docs: [what the built-in token can trigger](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow), [merge queue](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue)

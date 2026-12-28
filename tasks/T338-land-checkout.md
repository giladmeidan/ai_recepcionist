---
id: T338
title: The landing check says when a branch is not checked out here, and gives the command
group: process
track: fast
tags:
depends: T337
touches: scripts/flow_land.py, apps/api/tests/test_flow.py, docs/runbooks/cloud-sessions.md
status: done
lane: coordinator
branch: task/T338-land-checkout
pr: 190
done: 2026-12-28
waits:
spend:
---
# T338: Landing a branch that was built on another machine

## Brief (written by the coordinator)

### Goal
`flow.py land` reads the task file from the checkout that has the pull request's branch, and took the current folder when there was none. For #188, built by a
cloud session, it read `main` and gave five reasons that were not the pull request's ("the block's status is planned"). It refused, so nothing wrong could
land; but the reasons sent the reader the wrong way, and every branch built in the cloud would do the same.

### In scope
1. No checkout of the branch here, and this folder is not at the pull request's head: that is the one local reason, with the command that makes a checkout.
   What GitHub alone says (a draft, closed, another base, a fork) is still listed.
2. The runbook's "Landing from a cloud machine" says how the coordinator lands such a branch; the plan has the result of the cloud trial (B2).

### Out of scope
Reading the task file from GitHub with no checkout; any change to what makes a pull request ready.

### Acceptance criteria
1. With no checkout: NOT READY, exit 1, exactly one reason, and it holds a `git worktree add` line that works as printed.
2. A branch name from GitHub is quoted in that line.
3. A folder at the pull request's head with no branch is still read, as before. Every other test of `land` passes unchanged.

## Build log

- Tests first: the two new tests of the reason failed before the change. The third (criterion 3) holds behaviour that was there already.
- After the review: five more tests, each seen failing before 3e2dde1c. One runs the printed command as it is, from another folder, in a clone that fetches only
  `main`, and the next `land` says READY.
- `test_flow.py`: 148 passed (in three parts side by side). ruff and mypy pass. Live, read only: `land 187`, a branch with no checkout here, gives the new reason.
- The first pull request for this, #189, was closed: a change to a runbook needs a task, because tests read runbooks.

## Review (one round)

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `scripts/flow_land.py:389` | With the branch in two worktrees the last one was read, not the first: a pull request could come out READY that did not before | Branch checked out twice, the first with uncommitted changes: main's script refuses, this branch said READY | fixed in 3e2dde1c |
| 2 | minor | `scripts/flow_land.py:402` | The early return left an old note that the pull request waits for the coordinator's read, naming an old commit | Guarded pull request noted, its worktree removed, its head moved: the session brief still asked for the old commit | fixed in 3e2dde1c |
| 3 | minor | `apps/api/tests/test_flow.py:1142` | The brief says the command works as printed; the test only matched its text | Take `git fetch origin` out of the command: the test still passed | fixed in 3e2dde1c |
| 4 | nit | `scripts/flow_land.py:396` | A comma stuck to the end of the command, and a relative folder that lands inside a lane's worktree | Copy the line with its comma; run it from another folder | fixed in 3e2dde1c |
| 5 | nit | `scripts/flow_land.py:391` | The command was also printed for a fork, and in a clone that fetches one branch, where it cannot work | `git clone --depth 1`: `fatal: invalid reference` | fixed in 3e2dde1c |

Verdict: ready, no blocker or major.

## Outcome

- `flow.py land` for a branch that has no checkout here gives that one reason and a command that works from any folder. What makes a pull request ready is unchanged.
- The runbook says how the coordinator lands a cloud-built branch, and the plan has the result of the cloud trial.
- `BEFORE_PILOT.md`: nothing added. No model call, no database.

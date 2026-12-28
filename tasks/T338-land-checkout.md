---
id: T338
title: The landing check says when a branch is not checked out here, and gives the command
group: process
track: fast
tags:
depends: T337
touches: scripts/flow_land.py, apps/api/tests/test_flow.py, docs/runbooks/cloud-sessions.md
status: building
lane: coordinator
branch: task/T338-land-checkout
pr:
done:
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

## Review (one round)

## Outcome

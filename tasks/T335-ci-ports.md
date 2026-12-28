---
id: T335
title: The test database starts in CI every time: no other connection can take its network ports
group: process
track: fast
tags: owner
depends: T334
touches: .github/workflows, apps/api/tests/test_ci_workflow.py, docs/references
status: done
lane: process-v3
branch: task/T335-ci-ports
pr: 185
done: 2026-12-28
waits:
spend:
---
# T335: Reserve the stack's ports in CI

## Brief (written by the orchestrator)

### Goal
Twice on 2026-12-28 a CI leg failed in `make up` because a port of the stack was taken on the GitHub machine (54322 on #182, 54324 on #184). Each one costs
a rerun and looks like a fault in the change.

### Cause
Linux gives outgoing connections any free port from 32768 to 60999; the stack listens on 54320 to 54329. Reproduced in a throwaway container with no network
and the range narrowed to 54312-54337, so the clash is certain and not rare:

| | Connections that took a port of the stack | Listening on 54324 |
|---|---|---|
| as today | 10 of 26 | `EADDRINUSE` |
| `ip_local_reserved_ports=54320-54329` | 0 of 16 | ok |

Which program held the port in the two real failures is not known: nothing recorded it.

### In scope
1. `ci.yml` (the legs with the stack) and `ci-images.yml`: a step before the tools are installed reserves 54320-54329 and keeps what is reserved already.
2. The Diagnostics step prints who holds a port of the stack, so that a next time names the program.

### Out of scope
Retrying `make up`; other ports; the laptop (macOS has the same kind of range; `make up` again is enough there).

### Acceptance criteria
1. The step runs in exactly the legs that run `make up`, before anything is installed, in both workflows. Held by a test.
2. Every port in `supabase/config.jsonc` that Linux could give away is inside the reserved range. Held by a test.
3. The CI log of a stack leg shows the range reserved, and `make up` still starts.

### Owner approval
Given on 2026-12-28: "keep going until T334 is merged, then fix the port problem".

## Build log (written by the orchestrator, who built it)

- Four tests failed first (the step list, the full run, and the new test for both workflows).
- `test_ci_workflow.py` 41 passed, `test_docs_only.py` 16 passed; ruff, mypy, prettier and `flow.py check` pass.
- The new step also prints who holds a port of the stack already: the reservation cannot free it. No image on the laptop has `ss`, so the CI run is the
  first proof of that line.

## Review (one round)

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `apps/api/tests/test_ci_workflow.py:236-255` | The new test looks for `54320-54329` anywhere in the step's text, so it passes when the step reserves nothing, and it never checks that the step in `ci-images.yml` has no `if` (criterion 1 says both workflows are held by a test). | On a copy, each of these alone breaks no test: `# ` before the `sudo sysctl` line; the key changed to `ip_local_port_range`; `${reserved:+$reserved,}` removed; `if: false` on the step in `ci-images.yml`. Comparing the exact `sysctl` line and asserting no `if` there catches all four. | fixed in 2df10cca |
| 2 | minor | `docs/references/github-actions.md:203-204`; `.github/workflows/ci.yml:117-118` | Both say as fact that an outgoing connection made `make up` fail on 2026-12-28. The brief says the holder is not known. The logs show only the bind error. | Read them beside "Which program held the port in the two real failures is not known" in the brief. "Can make `make up` fail; the likely cause of ..." is what was shown. | fixed in 2df10cca |
| 3 | minor | `.github/workflows/ci.yml:226`; `.github/workflows/ci-images.yml:101` | The comment that limits what Diagnostics may print still says "Container states and disk only". The step now also prints sockets, with peer addresses and process names, in a public log. Nothing secret, but the rule no longer describes the step. | Read the comment above the step. | fixed in 2df10cca |

Checked, no finding:
- Cause: reproduced here in a container with no network and the range 54312-54337. As today, 10 of 26 connections took a stack port and the listen gave `EADDRINUSE`; reserved, 0 of 16 and the listen worked. The two real errors are in the logs (54324, job 161714534359; 54322, job 161647383547).
- Run 52295824826, read while still running: five stack legs (timeouts, setup, sources, both isolation legs) are green, print `ip_local_reserved_ports = 54320-54329` and an empty `ss` list with exit 0. In `checks` the step is skipped. The worker, receptionist, rest, e2e and checks legs had not finished.
- The runner's reserved list was empty before, so the branch that keeps an existing value has not run in CI. A connection opened before the step can still hold a port, as the docs say.
- Mutations of the range (both files), the order and the `if` in `ci.yml` fail the tests. `test_ci_workflow.py`: 41 passed.
- A search of the Makefile, scripts, tests, apps and `supabase/` found no other port in 32768-60999 that CI listens on. Not on the full-track list.

Verdict: **ready**. 0 blockers, 0 majors, 3 minors.

## Outcome (written by the orchestrator)

- The stack legs reserve the ports and print who holds one. In run 52295824826 every stack leg read by the reviewer showed the range reserved and nobody holding a port.
- After the review, nine ways of breaking the step (commented out, another setting, a shorter range, `if: false`, ...) each turn the test red.
- A rare clash cannot be shown to be gone by one green run. If `make up` fails on a port again, the Diagnostics step names the program.
- `ci-images.yml` runs only on `main`; its first run with the step follows the merge.
- `BEFORE_PILOT.md`: nothing added.

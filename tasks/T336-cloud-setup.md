---
id: T336
title: The whole project runs on a cloud machine: one setup script, and a written go or no-go
group: process
track: fast
tags: owner
depends: T335
touches: scripts/cloud-setup.sh, docs/runbooks, apps/api/tests/test_cloud_setup.py, Makefile, tests/e2e, CLAUDE.md
status: done
lane: process-v3
branch: task/T336-cloud-setup
pr: 186
done: 2026-12-28
waits:
spend:
---
# T336: The project on a cloud machine

## Brief (written by the orchestrator)

### Goal
Phase B of `docs/plan/dev-process-v3-plan.md`, tasks B1 and the first half of B2: find out whether a Claude Code cloud machine can do everything a lane does
on the Mac (stack, full gate, browser tests), with one script that prepares it. A clear "no" is as good a result as a "yes".

### What is known (read on 2026-12-28; the machine itself is not tried yet)
- [Cloud environments](https://code.claude.com/docs/en/cloud-environments): 4 vCPU, 16 GB memory, 30 GB disk; Docker, Node 22 (24 in `/opt/node24/bin`), uv, `gh`, Chrome at
  `/usr/bin/google-chrome`. A setup script runs as root before Claude Code; under about 5 minutes its files are kept for later sessions, running programs are not.
- Blocked by default: `cdn.playwright.dev` (so `make setup` cannot finish its `playwright install chromium`) and `astral.sh`. Allowed: npm, PyPI, GitHub releases, Docker Hub, Google Fonts.
- The images of the stack could not be pulled from `public.ecr.aws` in earlier cloud sessions. All five are on Docker Hub with the **same digest** (compared today):

| Runs as | Pull from Docker Hub |
|---|---|
| `public.ecr.aws/supabase/postgres:17.12.0.002` | `supabase/postgres@sha256:3049c3a081fcc259894ee962edbe2331901fbf7eb0e46c2930c61649a5a7b64a` |
| `public.ecr.aws/supabase/storage-api:v1.98.8` | `supabase/storage-api@sha256:18db24f029e090511c6f48f5b2b28a84feca19eabd30c22f303199f5951fe821` |
| `public.ecr.aws/supabase/gotrue:v2.198.0` | `supabase/gotrue@sha256:5e9ee59d7406d21412b35e6b524a1f2004ff518a0b49fa3cc08dee75811af09d` |
| `public.ecr.aws/supabase/kong:2.8.1` | `kong@sha256:e21b0b793879ab96720ed4188f9441260273f4bf775bcbff8d435e019ffb759a` |
| `public.ecr.aws/supabase/mailpit:v1.31.3` | `axllent/mailpit@sha256:13de4ffbd28f3089be6dff32afbc8210edb5a593d738fa877ae7272cc73aeb67` |

- `gh pr` and `gh issue` do not work there (GraphQL); `gh api repos/...` does.

### In scope
1. `scripts/cloud-setup.sh`: Node 24 first on `PATH`, uv and pnpm at the versions this repository pins (`pyproject.toml`, `package.json`), gitleaks as `ci.yml` installs it (version and
   SHA-256), Docker running, the five images pulled **by digest** and tagged with the names above. Safe to run twice. It says what it could not do and still exits 0, because a
   non-zero setup script stops the session from starting. It refuses to run outside a cloud machine (`CLAUDE_CODE_REMOTE`, or a flag if that is not set in a setup script).
2. The browser tests use the machine's Chrome there. Nothing changes on the Mac or in CI.
3. The trial, on that machine, each with its command, result line and time: the script (first and second run), dependencies, `make up`, every stage of `make verify`, `make e2e`, a commit
   through the hooks, a push of this branch, `gh api` for this branch's CI, `python3 scripts/flow.py flow`, and whether the hooks of `.claude/settings.json` fire.
4. `docs/runbooks/cloud-sessions.md` (at most 80 lines): how to use it, and a table with **go**, **no-go** or **go with a workaround** per item.

### Out of scope
Merging anything; the cloud environment's settings (the owner's); wider network access; any API key, model call or real data; a real lane in the cloud (next task); evals (B3).

### For the cloud session that runs this
You build and run this task from start to end, without stopping for questions. Read `CLAUDE.md`, `docs/process/gotchas.md` and `docs/process/testing.md`
("Running tests as an agent") first. Deliver, on this branch: the script with its test, the trial, the runbook, and the Build log below (at most 30 lines).
- Work on `task/T336-cloud-setup` and push to it, even if you were given another branch name. Push after every item: this machine can be paused or reclaimed.
- Do not merge, open or change a pull request, touch `main`, rebase, amend or force-push. Leave the status block and the other sections of this file alone: the
  coordinator opens the pull request and has it reviewed.
- No API key, model call or real data. The repository is public: no token and no environment dump in a file, a commit or a log you commit.
- End with a short report: what is go, what is no-go and why, the times, and what you could not check.

### Rules for the trial
- An item that fails after two different attempts is written down as no-go with its error, and the trial goes on. Do not weaken or skip a check to get a "go".
- Every stage runs, even after an earlier one failed. A test that fails there and passes in CI is a finding, not something to fix here, unless the fix is small and only for the cloud.

### Acceptance criteria
1. On a cloud machine with default network access the script ends in under 5 minutes, exit 0; a second run in under 30 seconds.
2. `make up` starts from the pinned images and prints `STACK: up`, or the runbook says exactly what stops it.
3. The runbook has a result and a time for every item of the trial.
4. A test (no network) holds: every image is pinned by a full digest, and the five names are the ones the stack runs, so a new Supabase CLI cannot leave the list behind unseen.
5. On the Mac and in CI nothing changes: CI is green.

### Owner approval
Given on 2026-12-28: "start Phase B".

## Build log (written by the cloud session that builds and runs it)

2026-12-28, on a cloud machine with default network access. Results and times per item: `docs/runbooks/cloud-sessions.md`.

- **Verdict:** go for building a task there (stack, single tests, commit, push). No-go for the whole gate: `make test` has 3 failures and `make e2e` 2 that CI does not have,
  and the stages take about 73 minutes. CI stays the gate.
- **Built:** `scripts/cloud-setup.sh` (every version read from the file that pins it; tools linked into `~/.local/bin`, which is already on the PATH before Node 22; ports reserved as
  in T335); `tests/e2e/support/cloud-browser.ts`, used by the Playwright config and `check-browser.mjs`; `make setup` skips the browser download. The last three act only where
  `CLAUDE_CODE_REMOTE=true`. The Makefile and `tests/e2e` are not in this file's `touches`.
- **Test:** `apps/api/tests/test_cloud_setup.py`, 5 passed. The five names are compared with the image list inside the pinned CLI's program and the Postgres version in `config.jsonc`;
  another test fails if a switched-off service is turned on.
- **Script:** 33 s, then 1.5 s, exit 0 both times; outside a cloud machine it exits 1 and does nothing. The timed first run came after I removed what an earlier attempt had
  installed; that attempt hung because `wait` also waited for Docker (fixed).
- **Stack:** `STACK: up` in 22 s from the pinned images. Integration 3,672 passed, tenant isolation 2,014 passed.
- **Failures, each looked into (details in the runbook):** the proxy hides a request from the LLM guard test; two worker timing tests miss their limit because processes start slowly;
  two long browser tests pass only with one worker; the machine's browser sometimes opens no file dialog on Enter, also on a bare page.
- **Beyond "two attempts":** `make e2e` stayed no-go after two full runs (as it is, and with `--trace off`). The later runs of single specs were to find the cause.

Not checked:
- Criterion 5: CI has not run on this branch, because it starts only with a pull request. Nothing was run on a Mac.
- The script as the environment's Setup script: whether `CLAUDE_CODE_REMOTE` is set there (hence `--cloud`) and whether the images are kept for later sessions.
- The reason for the 8 skips in integration and the 5 in the browser tests.

For the coordinator: the script must run at the start of each session. A SessionStart hook could do it; not added, because it is not in the brief.

### After the review
- The reworked script (4c52d3d), first run: 35 s, exit 0, `CLOUD SETUP: ready`; second run: 1.2 s, exit 0, `CLOUD SETUP: ready`. All 11 lines said ok both times.
- Before the first run everything the script had installed was gone: Node links, pnpm, uv (back to 0.11.32), gitleaks, ports, Docker's data. The earlier 33 s still had pnpm from the attempt before it.
- Not asked, but it happened: the machine had restarted with its disk kept (no Docker, no reserved ports, an old `docker.pid`). There the script took 10 s, exit 0, `CLOUD SETUP: ready`.
- `make setup`: 9 s, `pre-commit installed at .git/hooks/pre-commit`. `make up` on an empty database: 22 s, `STACK: up`.
- `check-browser.mjs`: exit 0. `test_cloud_setup.py`: 7 passed. No time limit was reached, so the limits themselves are not proven on a real machine.

## Review (one round)

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `scripts/cloud-setup.sh:65,76,86,115-124,138-149` | The script's time is not bounded under 5 minutes (criterion 1). The limits run one after another: 60 + 60 + 60 + 30 + 200 s. `docker info`, `docker image inspect` and `docker tag` have no limit at all, and the "30 s" loop counts turns, not seconds. As a Setup script, over 5 minutes means nothing is kept, and a hang stops the session from starting. A tool that times out also gives a FAIL line with no cause (`have none: `). | Stub commands in an amd64 container. Every download slow: 408 s. A `docker info` that never answers: the script was still in it when killed at 460 s, with no docker line and no summary. Put a limit on each docker call and one deadline on the whole (for example the tools side by side, the images given what is left). | fixed in 4c52d3d0 |
| 2 | minor | `scripts/cloud-setup.sh:58-59,39` | `setup_node` prints `ok` without looking at the version, so the script can say `ready` with a wrong or broken Node. A failed `mktemp` ends with exit 0 and neither a FAIL line nor a summary. | Same container. `node` that exits 127: `ok    node` and an empty version. `~/.local/bin` not writable: `ok    node      v22.0.0`. Neither counted as a problem. Compare the major with `.nvmrc`. | fixed in 4c52d3d0 |
| 3 | minor | `apps/api/tests/test_cloud_setup.py:78-89` | The refusal test does not hold the `CLAUDE_CODE_REMOTE` guard. The second refusal (root on Linux x86_64) has the same exit code and also says "nothing was done", and it is what stops the script on a Mac and on a CI runner. | By reading, not run: delete the first `if` of the script; on a Mac and for CI's non-root user the test still passes. Assert the first message ("not a Claude Code cloud machine"). | fixed in 4c52d3d0 |
| 4 | minor | `docs/runbooks/cloud-sessions.md:8,22-26` | Three things in "Use it" were not checked and do not say so there. The Setup script line is offered as an option, and only the table says "not tried"; "It runs one folder above the repository" is stated as fact, and if it is wrong the line does nothing, silently; "33 s on a new machine" was timed on a machine cleaned by hand after an earlier attempt (Build log). A kept disk may also bring back `/var/run/docker.pid`, which can stop Docker in the next session. | `docker:dind`, a `docker.pid` that names a live process of another program: `failed to start daemon ... process with PID 73 is still running`. Whether the cloud keeps that file is not known. Say "not tried" beside the option, and what to do on that FAIL line. | fixed in 4c52d3d0 |
| 5 | minor | `apps/api/tests/test_cloud_setup.py:20-21` | The list can still be left behind in two ways. A service the new CLI always starts under a new name is ignored, because only four fixed names and `pg` are read. `OFF` leaves out `db.pooler` and `storage.image_transformation`, which start images too. | By reading, not run: set `db.pooler.enabled` to `true` (`config.jsonc:57`): all 5 tests pass and the pooler's image is not in the list. Compare the CLI's whole list of names with a known set, and add the two switches. | fixed in 4c52d3d0 |

## Outcome (written by the orchestrator)

- **Go** for building a task on a cloud machine: tools, Docker, the stack with its own empty database, single tests, commit, push. **No-go** for the whole gate there; CI stays the gate.
- The five failures seen there (3 Python tests, 2 browser tests) all pass in CI. The three Python tests are T337: one of them showed that the tests' network guard sees nothing behind a proxy.
- The review's major is fixed: slow or stuck cases took 408 s or never ended; the slowest one measured is now 247 s with stand-in commands, and the bound is about 270 s by the reviewer's
  reading. On the real machine: 35 s, then 1.2 s, and 10 s after a restart that kept the disk and an old `docker.pid`. The reviewer read the fixes: no new blocker or major.
- Criterion 5: `make setup`, the browser check and the script's tests were run on the Mac; CI was green on the first commit, before the fixes.
- Not proven: the time limits on a real machine (none was reached there; the containers have another `timeout` program than Ubuntu's), and that the script's tests fail when it is
  broken (not tried). The script as the environment's Setup script is untried; it would save about half a minute a session.
- Added beyond the brief: one line in `CLAUDE.md` that tells a cloud session to run the script first.
- `BEFORE_PILOT.md`: nothing added.

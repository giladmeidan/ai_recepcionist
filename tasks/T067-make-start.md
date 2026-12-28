---
id: T067
title: `make start`
group: phase-0
track:
tags:
depends: T002, T004
touches:
status: done
lane:
branch: task/T067-make-start
pr: 62
done: 2026-11-29
waits:
spend:
---
# T067 — `make start`

| | |
|---|---|
| Phase | 0 |
| Tags | — |
| Depends on | T002, T004 |
| Branch | `task/T067-make-start` |
| Status | see `tasks/BOARD.md` |

---

## Brief — from the owner's request (2026-11-29)

### Goal
One `make` command starts the web app and the API on the owner's machine.

### In scope
- `make start`, `scripts/start.sh`, and the lines in `README.md` and `CLAUDE.md` that list commands.

### Out of scope
- The worker (`make worker`), API auto-reload, any deployment.

### Acceptance criteria
1. `make start` runs the stack, then the API on 8010 and the web dev server on 3000; both answer.
2. Ctrl-C stops both servers and leaves no process behind; the stack keeps running.
3. With a port taken, it refuses and names the port.
4. If one server exits, the other is stopped and the command fails.
5. It works from a terminal without Node 24 on `PATH` when nvm has it.

---

## Review — written by the review panel (one round)

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `scripts/start.sh` | The web port was not passed to Next, so `PORT` moved the web app and the banner lied | `PORT=4000 make start` | fixed (`-p`) |
| 2 | minor | `scripts/start.sh` | Ctrl-C or any failure of the stack start blamed Docker | Ctrl-C during `stack.sh up` | fixed |
| 3 | minor | `scripts/start.sh` | If `uv` or `pnpm` itself dies, its children can survive | `kill -9` the wrapper | not fixed: known limit, noted in the script; the next start refuses the taken port |
| 4 | minor | `scripts/start.sh` | A server ignoring SIGTERM hung the command | child that ignores TERM | fixed (SIGKILL after 10 s) |
| 5 | note | `tasks/` | No task file or board row | — | fixed |
| 6 | note | `README.md` | The sign-in section still shows the two-command way | — | not changed: still correct |
| 7 | note | terminal output | Ctrl-C prints pnpm's `ELIFECYCLE` line | — | not changed: cosmetic |

Verdict: changes needed; one major, fixed.

---

## Verification

Run on the owner's Mac, after the fixes:

- Real stack and servers, `PATH` without nvm's Node, `PORT=4000` set: both ports listened and
  `/health` and `/` answered 200 (AC 1, 5); a second `make start` refused on port 8010 (AC 3); an
  interrupt to the process group left no listener and no process (AC 2); killing the API server,
  then the web server, stopped the other and exited 2 (AC 4).
- Stubbed servers: a server ignoring TERM was killed and none survived; `stack.sh` exit 130 exits
  130 silently, exit 1 prints "see the reason above".
- `make verify`: see the pull request.

---

## Outcome — written by the orchestrator

- Merged as:
- Follow-up tasks created: none.
- Docs, rules or skills changed because of what we learned: `README.md`, `CLAUDE.md` commands.

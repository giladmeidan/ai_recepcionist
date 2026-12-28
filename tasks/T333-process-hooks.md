---
id: T333
title: The key process rules hold by themselves: a session does not go quiet with unfinished work, does not wait in sleep loops, cannot force-push or stop the shared database, and starts with live status
group: process
track: fast
tags: owner
depends: T332
touches: scripts/hooks, .claude/settings.json, docs/process/testing.md
status: building
lane: process-v3
branch: task/T333-hooks
pr:
done:
waits:
spend:
---
# T333: Hooks for the rules that matter

## Brief (written by the orchestrator)

### Goal
Phase A task A4 of `docs/plan/dev-process-v3-plan.md` (lands with T332), approved by the owner on 2026-12-28. A rule that is only written down is
sometimes followed: sleep-and-check loops were banned on 2026-12-05 and still take about a third of shell time.

### In scope
1. `.claude/settings.json` (new; only `env` and `hooks`, **no permission rules of any kind**):
   - `env`: `BASH_DEFAULT_TIMEOUT_MS=600000`, `BASH_MAX_TIMEOUT_MS=1800000`, so a test run simply runs in the foreground. This is the better way to wait
     that must exist before sleep loops are refused.
   - `PreToolUse` (matcher `Bash`), `Stop`, `SessionStart`, each running `python3 "${CLAUDE_PROJECT_DIR}"/scripts/hooks/<name>.py` with a short timeout.
2. `scripts/hooks/bash_guard.py`:
   - **destructive**: force pushes (`--force`, `-f`, `--force-with-lease`, `+refspec`, `git -C dir push ...`), `make down`, `supabase stop`, and
     `docker stop|rm|kill` or `docker compose down|stop` aimed at the Supabase containers. The reason says what to do instead (`git merge origin/main`; the owner
     stops the stack).
   - **sleep**: a foreground command with a `for|while|until` loop that sleeps, or a bare `sleep` of 20 seconds or more. `run_in_background` is always
     allowed: a background loop that ends when the thing happens is the right way. The reason names the two right ways: run it in the foreground with a
     `timeout` up to 1800000, or `run_in_background` and carry on.
   - Text inside heredocs, quotes and comments is not a command (`git commit -m "no make down"`, `grep 'push --force'`, a brief written with `cat <<EOF`).
3. `scripts/hooks/stop_guard.py`: allows the stop when `stop_hook_active` is true (one nudge, never a trap), when `background_tasks` or `session_crons` is not empty, or
   when `python3 scripts/flow.py quiet --cwd <cwd>` says `{"ok": true}`. Otherwise it gives Claude the `reason` from that JSON.
4. `scripts/hooks/session_start.py`: prints `python3 scripts/flow.py brief --cwd <cwd>` as context (SessionStart, all sources). **T332 builds `flow.py`**; here only
   this contract is used, tests use a stand-in, and a missing `flow.py` prints nothing.
5. `scripts/hooks/modes.json`: `{"destructive": "warn", "sleep": "warn", "stop": "warn"}`, each `off`, `warn` or `enforce`. In `warn`, bash_guard lets the command run and adds
   the advice as `additionalContext`; stop_guard only records. `enforce` denies (PreToolUse `permissionDecision: "deny"`) or blocks (Stop `decision: "block"`).
6. Every hit, in any mode, is one JSON line in `~/.cache/aibos/hooks.jsonl` (time, rule, mode, session id, main or subagent, the first 200 characters of the command with
   anything that looks like a secret removed). `python3 scripts/hooks/report.py [--days 7]` prints counts and the most common commands per rule.
7. `docs/process/testing.md`, "Running tests as an agent", the "Waiting" bullet only: 30 minutes in the foreground, and that the hook says so.

### Out of scope
`flow.py`, other process docs, switching any rule to `enforce` (the orchestrator does that on evidence, after the replay below), permission rules.

### Acceptance criteria
1. Fails open: broken input, an exception, a missing `flow.py` or `modes.json` → exit 0, nothing blocked, a line in the log where possible.
2. Tests for each pattern above, both a hit and a look-alike that must pass, and each mode.
3. Runs under macOS's `/usr/bin/python3` (3.9), standard library only, `bash_guard` under 150 ms.
4. `scripts/hooks/replay.py <folder>` runs `bash_guard`'s rules over the Bash commands in Claude Code transcripts (`*.jsonl`, read only) and prints the hits per rule and
   all distinct `destructive` hits, so false alarms are visible. Its result over the owner's transcripts is in the build log as counts only.
5. The exact JSON of each hook follows the official docs (https://code.claude.com/docs/en/hooks), with the field names in a test.

### Tests
`apps/api/tests/test_process_hooks.py`: runs the scripts as Claude Code does (JSON on stdin), with `HOME` pointed at a temporary folder. No network, no stack.

### Risks
These are guard rails for a co-operating agent, not a security boundary; do not chase every way to write the same command. A false alarm that blocks real work is worse
than a miss.

## Build log (written by `builder`)

Built: `scripts/hooks` (`bash_guard`, `stop_guard`, `session_start`, `hooklib`, `modes.json` all `warn`, `report`, `replay`), `.claude/settings.json`, the testing.md bullet.

Decisions and deviations:
- Settings commands end in `|| true`: python3 exits 2 for a missing script and exit 2 on PreToolUse blocks the call, so an older checkout would lose Bash.
- Not `destructive`: a stop or force push inside a temporary folder (`cd`, `-C`, `--workdir`, session cwd), and `supabase_<svc>_<other project>` containers. The replay's only false alarms.
- `sh|bash|zsh -c '...'` is read as commands (32 of the past sleep waits use it).
- Size: about 560 lines of hook code plus 110 for report and replay, against "about 300" asked; the shell tokeniser is about 170 of it (formatting included).

Replay (1,020 transcripts, 53,333 Bash calls), counts only:
- `destructive`: 45 calls (42 distinct), 0 false alarms: 4 force pushes of task branches, 41 stops of the shared stack. Without the folder rule: 90, of them 43 throwaway probe
  stacks, and 2 real misses (a scratch clone of the repo, which shares the project id).
- `sleep`: 1,292. Random 25: all polls. About 16 are `for` loops that pause between pieces of work (false alarms; a hit by the brief's rule). About 213 ran 0 s: Claude Code
  itself had refused them. After the build the orchestrator narrowed the rule: a `for` loop that works on its items and only pauses between them is no wait.
  Old rule against new on the same history: `sleep` 1,292 → 1,285 (the 7 dropped were read, all false alarms), nothing newly flagged, `destructive` 45 → 45.

Misses left on purpose: heredoc fed to `bash`, `sh scripts/stack.sh down`, container names held in variables.

Evidence:
- `uv run pytest apps/api/tests/test_process_hooks.py apps/api/tests/test_docs_only.py`: 119 passed (hooks run under `/usr/bin/python3` 3.9.6).
- `make test`: 6885 passed, 1 skipped; web 4963, ui 279, api-contracts 5 passed. `make lint`, `make typecheck` (412 files), `make imports` (26 kept): pass.
- `bash_guard`, median of 20 runs: 33 ms with `python3` (3.14), 101 ms with `/usr/bin/python3` (first run 200 ms).
- Not run: `make integration`, `tenant-isolation`, `e2e`, `contracts` (nothing they cover changed). Not tried: the hooks inside a live Claude Code session.

Open: `flow.py` is T332's; until it lands `stop` and `session_start` only log an `error` line per run.

## Review (one round)

## Outcome (written by the orchestrator)

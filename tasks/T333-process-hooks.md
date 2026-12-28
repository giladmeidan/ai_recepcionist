---
id: T333
title: The key process rules hold by themselves: a session does not go quiet with unfinished work, does not wait in sleep loops, cannot force-push or stop the shared database, and starts with live status
group: process
track: fast
tags: owner
depends: T332
touches: scripts/hooks, .claude/settings.json, docs/process/testing.md
status: done
lane: process-v3
branch: task/T333-hooks
pr: 182
done: 2026-12-28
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
- Not `destructive`: a stack stop inside a temporary folder (`cd`, `-C`, `--workdir`, session cwd), and `supabase_<svc>_<other project>` containers. A force push always is.
- `sh|bash|zsh -c '...'` is read as commands (32 of the past sleep waits use it).
- Size: about 620 lines of hook code plus 110 for report and replay, against "about 300" asked; the shell tokeniser is about 170 of it (formatting included).

Replay (1,020 transcripts, 53,333 Bash calls), counts only:
- `destructive`: 45 calls (42 distinct), 0 false alarms: 4 force pushes of task branches, 41 stops of the shared stack. Without the folder rule: 90, of them 43 throwaway probe
  stacks, and 2 real misses (a scratch clone of the repo, which shares the project id).
- `sleep`: 1,292. Random 25: all polls. About 16 are `for` loops that pause between pieces of work (false alarms; a hit by the brief's rule). About 213 ran 0 s: Claude Code
  itself had refused them. After the build the orchestrator narrowed the rule: a `for` loop that works on its items and only pauses between them is no wait.
  Old rule against new on the same history: `sleep` 1,292 → 1,285 (the 7 dropped were read, all false alarms), nothing newly flagged, `destructive` 45 → 45.

After the review fix pass (1,022 transcripts, 53,461 calls), old rule against new: `destructive` 45 → 45 (4 force pushes, 41 stack stops, no false alarm), `sleep`
1,287 → 1,287, no call changed verdict: the history holds none of the shapes the fixes decide differently.

Misses left on purpose: heredoc fed to `bash`, `sh scripts/stack.sh down`, container names held in variables, a stack stop from a scratch clone of the repo.

Evidence:
- `uv run pytest apps/api/tests/test_process_hooks.py`: 130 passed after the fix pass (hooks run under `/usr/bin/python3` 3.9.6).
- `make test` (before the fix pass): 6885 passed, 1 skipped; web 4963, ui 279, api-contracts 5 passed. `make lint`, `make typecheck` (412 files), `make imports` (26 kept): pass.
- `bash_guard`, median of 20 runs: 33 ms with `python3` (3.14), 101 ms with `/usr/bin/python3` (first run 200 ms).
- Not run: `make integration`, `tenant-isolation`, `e2e`, `contracts` (nothing they cover changed). Not tried: the hooks inside a live Claude Code session.

Open: `flow.py` is T332's; until it lands `stop` and `session_start` only log an `error` line per run.

## Review (one round)

Verdict: **changes needed**. 0 blockers, 2 majors, 5 minors. Nothing found that blocks or crashes a session while all rules are `warn`.

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `scripts/hooks/bash_guard.py:365`, the scratch-folder exemption (not in the brief) | It also lets force pushes through, and a scratch clone has the real `origin`. `_moved` keeps "scratch" after `cd -`, and the build log names 2 real stops of the shared stack from a scratch clone. The owner's transcripts hold no real force push that needed the exemption. Fix: exempt stack stops only, never `git push`; `cd -` leaves the folder; move the `git -C $d/clone push -f` test case to the hits | `cd /private/tmp/x/scratchpad/clone && git push --force origin main` gives no hit; `cd /tmp/x && cd - && make down` passes too | fixed in 10a47a26 (a bare `cd` leaves the folder too) |
| 2 | major | `scripts/hooks/bash_guard.py:384` and `docs/process/testing.md`, "Waiting" | Both promise 30 minutes in the foreground. A background subagent's command is moved to the background after 3 minutes whatever its `timeout` (tools-reference.md, "Foreground commands that move to the background"). By the v3 plan nearly all waits are subagents', so an agent told this can start the run again. Fix both texts: do not start it again, do not poll, its end is announced | A background subagent runs a command with `timeout` 240000: it is moved at 180 s (seen in this review) | fixed in 10a47a26 |

**Minors**
1. `bash_guard.py:293-301, 346` (the `_Frame` rule). Missed poll: `for i in $(seq 1 60); do echo "try $i"; gh pr checks 5; sleep 10; done`, because printing the counter counts as
   working on the item. False alarms once enforced: `while read -r u; do curl "$u"; sleep 1; done < urls.txt` and `for f in a b; do upload "$f" || exit 1; sleep 1; done`.
   Suggest: a `for` over `$(seq ...)` or `{1..N}` polls; `while read` and a `for` over other words do not, unless they `break`.
   **Status:** fixed in 10a47a26, by the orchestrator's rule: `while read` works through items; a `for` waits when it breaks out or only prints its item.
2. `bash_guard.py:109, 329, 340` (words after `)` or `{`). Not seen: `f() { make down; }; f`, `case x in a) make down;; esac`, a `break` in a `case` arm, `{ until x; do sleep 1; done; }`.
   An empty program name (`"" ; ls`, a line `dir/`) equals the base frame's closer and pops it: `IndexError`, so the whole check is lost (fails open, logged).
   **Status:** fixed in 10a47a26 (`function f {` too).
3. `hooklib.py:21, 63`. `DB_PASS=x`, `passphrase=x`, `curl -u user:x`, `Authorization: token x` and `gh secret set N --body x` reach the log unmasked, and a new log is
   `-rw-r--r--` in a `drwxr-xr-x` folder. Create them 0600 and 0700 and add those patterns.
   **Status:** fixed in 17caa139 (an existing folder keeps its mode).
4. `test_process_hooks.py:140`. The hit cases run without `supabase/config.jsonc`, which the real checkout always has. With `other[1] != shared` removed from
   `bash_guard.py:249` (no `supabase_*_ai_recepcionist` container is ever protected) all 45 destructive tests still pass. Copy the config in the hit test too.
   **Status:** fixed in 10a47a26; with that mutation 3 hit cases now fail.
5. Before `stop` is `enforce`: `stop_hook_active` covers one turn only, so on a branch with work in flight every reply to the owner, even to a plain question, is pushed on once.
   The hook has `last_assistant_message` but passes only `--cwd`. Decide how a session in conversation is told apart; harmless in `warn`.
   **Status:** dropped: the orchestrator keeps one nudge a turn, and T332's reason text says how to pause.

**Checked, no finding**
- Field names, exit codes and the `settings.json` shape against hooks.md; the settings commands run by hand with a normal, a non-UTF-8 and a lone-surrogate input: always exit 0.
- `|| true` is needed (exit 2 of a missing script blocks PreToolUse) and loses no decision. A PreToolUse timeout lets the call run.
- Speed: inputs of 100 KB to 900 KB took under 2 s. Only thousands of nested loops, a hundred `xargs docker`, or `a=$a$a` repeated about 30 times get slow; the 10 s timeout ends those.
- 80 parallel runs of the hook: every log line parses.
- The `env` timeouts do what the brief says. Their price: a command that hangs with no `timeout` holds the main session for 10 minutes, not 2.
- Tests: 107 passed here; they run nothing guarded and write only under a temporary HOME. No clearly simpler parser that keeps the tested behaviours (`shlex` lacks heredocs and `$( )`).
- Not tried: the hooks inside a live Claude Code session. CI not looked at.

## Outcome (written by the orchestrator)

- All three rules start in `warn`: they log to `~/.cache/aibos/hooks.jsonl` and change nothing. `python3 scripts/hooks/report.py` shows the hits.
- Replay over 53,461 past commands: `destructive` 45 hits, no false alarm; `sleep` 1,287 hits.
- Tried together with T332 in a throwaway copy, with `enforce` on: an unfinished task is told to go on once, a session waiting for a background run is left
  alone, `make down` is refused, a normal push passes.
- In a real Claude Code session only the start hook has run (it ended cleanly); the command-line login had expired before a command could run.
  **Not verified yet:** the Bash and Stop hooks in a live session. That comes first after the merge, and `enforce` only after it.
- Known gap: `make down` from a scratch clone of this repository is not seen.
- `BEFORE_PILOT.md`: nothing added.

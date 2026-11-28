# T022 — Fix flaky hostile-header correlation test

| | |
|---|---|
| Phase | 0 — Foundation |
| Tags | none |
| Depends on | T014 |
| Branch | `task/T022-flaky-correlation-test` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
`test_correlation_hostile_header_is_replaced_and_never_logged` checks what it means to check:
the hostile value is not the request ID and is never logged. It no longer does a substring search
that a random 32-hex ID can match, so the test is deterministic and CI stops failing at random
(seen: T005, CI run 46138544654, attempt 1, case `[abc\n]`). Serves Phase 0 exit: `main` stays green.

Cause, confirmed in the code: `resolve_request_id` (`apps/api/src/aibos_api/core/correlation.py`)
returns `uuid.uuid4().hex` for an invalid input. That ID is in the response header and the access
log line. The test asserts `"abc" not in capsys.readouterr().out`, and `uuid4().hex` contains
`abc` by chance (about 0.7% of runs: 30 start positions, `1/4096` each; the `abc\n` case is the one that fires because its needle is the bare `abc`).

### In scope
- Rewrite the assertions of the one test (lines ~97-119 of `apps/api/tests/test_correlation_and_logs.py`).
  Approach (the orchestrator's design; the builder may refine it, but must keep its guarantees):
  1. Read the log with the existing `logged` fixture (`apps/api/tests/conftest.py`, parses stdout as
     JSON lines) instead of searching raw text, so JSON escaping cannot hide a value. Call it once;
     it drains stdout.
  2. Take the response header ID and the access record's `request_id` (logger `aibos_api.access`).
     Assert both are the same 32-hex ID (`HEX32.fullmatch`) and differ from the hostile value.
  3. Walk every logged record (keys and values, nested) and assert no string contains the hostile
     value, decoded latin-1 as the middleware decodes it (`raw.decode("latin-1")`), or, for
     `evil\nsecond-line`, the fragment `second-line`.
  4. Every needle must contain at least one character outside `[0-9a-f]`; assert that in the test
     before searching, so a needle random hex could match is rejected up front. Use the whole decoded
     value as the needle (so `abc\n` is searched as `abc\n`, `abc\r` as `abc\r`), not bare `abc`.
  5. The empty-header case has no needle; it only checks the ID is a fresh 32-hex.
  6. Add a regression test that forces the generated ID to contain `abc` and shows steps 2-4 still
     pass. Force it by replacing `uuid` as seen from the correlation module (for example
     `monkeypatch.setattr(correlation, "uuid", SimpleNamespace(uuid4=lambda: uuid.UUID(hex="abc" * 10 + "ab")))`),
     not by patching the global `uuid` module. Share the checks with the main test through a helper
     so both run the same assertions, over the same parametrized raw values.
- Evidence files under `tasks/evidence/T022/` (the convention used by T004, T015, T018).

### Out of scope
- Any change under `apps/api/src`, other test files (T030 edits the identity tests in parallel),
  `apps/api/tests/conftest.py`, root files, `pyproject.toml`, `uv.lock`. No new dependency.
- Changing how the middleware generates or validates IDs.
- The other tests in this file (the `value not in capsys...` check in
  `test_correlation_invalid_header_is_replaced_and_never_logged` uses needles with non-hex
  characters, so it cannot flake; leave it).

### Acceptance criteria
1. The hostile test passes with a forced generated ID containing `abc`: a committed regression
   test does this, over every parametrized raw value. `cd apps/api && uv run pytest tests/test_correlation_and_logs.py -q` passes.
2. Mutation, evidence only (not committed, not an edit of `src`): from a scratch pytest plugin
   outside the repo (for example in the scratchpad, loaded with `-p` and `PYTHONPATH`) make
   `resolve_request_id` return its input unchanged. The hostile test then fails for every non-empty
   case (`evil\nsecond-line`, `abc\n`, `abc\r`, both `é` cases, `x*65`). Save the failing output.
   Also show that with the old assertion text the unmutated test could fail on a forced `abc` ID
   (the regression test written against the old assertions fails), so the fix is shown to matter.
3. Repetition: the hostile test id passes in a loop of at least 200 runs (a shell loop over
   `uv run pytest <id>`, or one run with many repeats; `pytest-repeat` is not installed, and
   the installed pytest is `>=8,<10` with only the `anyio` plugin; add no dependency). Save the count and the result.
4. `make verify` passes (lint, mypy, the test stage, `make imports`, contract check, build).
5. `git diff --stat origin/main` lists only `apps/api/tests/test_correlation_and_logs.py`,
   `tasks/T022-flaky-correlation-test.md` and files under `tasks/evidence/T022/`.
6. The test proves its needles are safe: a deliberate bare `"abc"` needle makes the up-front
   non-hex check fail (show once in evidence, do not commit).

### Files likely touched
- `apps/api/tests/test_correlation_and_logs.py`
- `tasks/T022-flaky-correlation-test.md` (build log)
- `tasks/evidence/T022/` (new)

### Test plan
Unit layer only (the file is a unit test; no stack needed beyond `make verify`'s own).
- Hostile test, 7 parametrized raws, deterministic assertions as above.
- Regression test with forced `abc`-heavy ID, same raws.
- Evidence: mutation run (criterion 2), repetition loop (3), `make verify` tail (4), diff stat (5).

### Review panel
- `reviewer`: the new assertions are correct and the helper does not weaken the old checks.
- `qa-reviewer`: a test-quality fix; checks each assertion would fail on the mutation and cannot
  flake, and that the empty and `é` cases are still meaningful. (The workflow table does not
  require it for a task with no tags; the orchestrator asked for it.)

No security, ux or eval specialist: no tags, no product code, no user-facing text.

### Risks and invariants at stake
- Making the test weaker while making it stable (for example a needle so short or so generic it
  never fails). The mutation run is the guard.
- Over-fitting: patching `uuid` globally could leak into other tests; use `monkeypatch` on the
  correlation module's name only.
- Invariant touched: none. This tests "never log the hostile input" (logging rules in the
  architecture overview); it must not change behaviour.

### Read first
- `CLAUDE.md`, `docs/process/testing.md`
- `apps/api/src/aibos_api/core/correlation.py` (`resolve_request_id`, `RequestContextMiddleware`)
- `apps/api/tests/test_correlation_and_logs.py` (the test, `call_asgi`, `_id_header`)
- `apps/api/tests/conftest.py` (`logged`, `app`; read only)

### Open questions
None. Work can start now.

### Owner approval
Needed? No (no tags). Owner approval: not needed (no tags); owner approved building straight away via the orchestrator · Given on: 2026-11-28

---

## Build log — written by `builder`

### What was built
Only `apps/api/tests/test_correlation_and_logs.py` changed (plus this log and `tasks/evidence/T022/`).
- `HOSTILE_RAW_HEADERS`: the 7 raw values, hoisted to a module constant and shared by both tests.
- `assert_hostile_header_is_replaced_and_never_logged(app, logged, raw)`: the shared helper. In order:
  1. builds the needles (`_needles`: the value decoded latin-1 as the middleware does, plus
     `second-line` for the multi-line value; none for the empty header) and asserts each has a
     character outside `0-9a-f` (`set(needle) - HEX_CHARS`) before sending anything;
  2. sends the request, checks status 200, the header ID is `HEX32` and differs from the decoded value;
  3. calls `logged()` once, takes the one record whose logger is `aibos_api.access` and asserts its
     `request_id` equals the header ID;
  4. walks every record (`_log_strings`: keys and values, nested dicts and lists) and asserts no
     string contains any needle.
- `test_correlation_hostile_header_is_replaced_and_never_logged`: the old test, now a call to the helper.
- `test_correlation_hostile_header_check_holds_when_the_generated_id_has_abc` (regression): same
  parametrized raws; `monkeypatch.setattr(correlation, "uuid", SimpleNamespace(uuid4=...))` forces the
  generated ID to `abcabc...ab` (it asserts `"abc"` is in `resolve_request_id(None)` first, so the
  forcing is proven to work). The global `uuid` module is not touched.

### Decisions and deviations from the brief
- **Correction to the brief's cause paragraph (the Brief section is left as written).** It says the
  `abc\n` case is the one that fires. Both `[abc\n]` and `[abc\r]` can flake: the old loop searched
  the bare fragment `abc` whenever `b"abc"` was in the raw value, so both cases searched for plain `abc`.
  Reproduced with the generated ID forced to contain `abc`: the OLD test fails exactly `[abc\n]` and
  `[abc\r]` (2 failed, 5 passed) - evidence 01.
- Both needles for the multi-line case are checked (the whole decoded value and `second-line`).
  The whole-value needle is the check that matters for the `abc` cases (`abc\n` is not hex).
- The helper is an `async def` called from two tests, not a fixture, so both tests read plainly.
- Extra evidence beyond the brief (03b): a second scratch plugin that keeps the ID correct but adds
  the raw header to the access record under an extra key. 12 of 14 hostile cases fail (the empty
  case has no needle, so it correctly passes). This shows the log walk itself works, since mutation
  03 is caught earlier by the header check.
- The mutation 03 trips `assert HEX32.fullmatch(header_id)` in every case, including the empty header
  (the pass-through plugin returns `""` unchanged, which is not a 32-hex ID). The brief expected the
  empty case to be unaffected; it fails too, which is stronger, not weaker.
- No change under `apps/api/src`, conftest, other tests, root files or dependencies.

Evidence, all in `tasks/evidence/T022/`:
| # | File | Shows |
|---|---|---|
| 1 | `01-old-test-forced-abc-fails.txt` | Old test, ID forced to contain `abc`: `[abc\n]` and `[abc\r]` fail (2 failed, 5 passed). Criterion 2, second part |
| 2 | `02-new-tests-pass.txt` | New file passes (52 passed); 14 hostile cases pass; whole file also passes with the forced-`abc` plugin (52 passed). Criterion 1 |
| 3 | `03-pass-through-mutation-fails.txt` | `resolve_request_id` passes input through: 14 failed (all 14 cases, both tests, empty case included), at `HEX32.fullmatch(header_id)`. Criterion 2 |
| 3b | `03b-logs-hostile-value-mutation-fails.txt` | Raw header leaked into the access record: 12 failed, 2 passed (empty case), at the log walk |
| 4 | `04-bare-abc-needle-rejected.txt` | Scratch copy with a bare `abc` needle: the up-front check fails 4 cases. Not committed. Criterion 6 |
| 5 | `05-repetition-200.txt` | 200 separate pytest runs of both hostile tests: 200 passed, 0 failed. Criterion 3 |
| 6 | `06-make-verify.txt` | `make verify` summary, `RESULT: pass`. Criterion 4 |
| 7 | `07-diff-stat.txt` | `git diff --stat origin/main`. Criterion 5 |

The scratch plugins are outside the repo (the session scratchpad: `t022_force_abc.py`,
`t022_pass_through.py`, `t022_log_hostile.py`) and are not committed.

### Fix pass (review findings; commits 1d8f9df and e82cec8 kept)
`_needles(raw)` now returns `(substring, exact)` needles, both derived from the value by code:
the latin-1-decoded value; its `unicode_escape` form; every piece split on control characters and
whitespace; and, for a value over 64 chars, its first 64 chars. A form with a non-hex character is a
substring needle (up-front assert kept). A hex-only piece (`abc`) is an exact needle: no log string
may EQUAL it, and up front `not HEX32.fullmatch(needle)` proves a generated ID can never equal it.
The log strings are built once as a flat list. The hard-coded `second-line` case is gone (the split
yields `evil` and `second-line`).

| Finding | Change | Evidence |
|---|---|---|
| QA 1 (major): stripped or escaped leak of `abc\n`, `abc\r`, `é` passes | Stripped `abc` is an exact needle; `abc\n`-escaped and `\xe9` forms are substring needles | 08: strip and escape mutations fail every non-empty case |
| QA 2 (minor): leak cut to 64 chars passes | First-64-chars needle for values over 64 chars | 08: trunc64 fails `x*65` (and the other cases, as the plugin still leaks them whole) |
| Code 1 (minor): bare `abc` leak elsewhere not caught | Same as QA 1 (exact needle `abc`) | 08 |
| Code 2 (note): per-needle generator | `texts` list built once | n/a |

Note on 08: each plugin mode applies its transform to every case. For a value the transform leaves
unchanged (for example `strip` on `é`) the run is a verbatim leak. The cases that need the new needles
are `abc\n` and `abc\r` under `strip` (the logged `abc` is caught only by the exact needle),
`abc\n`, `abc\r` and both `é` under `escape` (the escaped forms), and `x*65` under `trunc64` (the logged
`x*64` is caught only by the 64-char needle). Evidence 04 was redone for the new shape: moving `abc`
into the substring needles, and adding a 32-hex exact needle, are both rejected by the up-front
asserts. Evidence 02, 03, 03b, 05, 06 and 07 were rerun after the fix pass.

### `make verify` output
`RESULT: pass` (Node 24, stack up). Summary: lint clean; mypy "no issues found in 53 source files";
import contracts pass; unit tests 422 passed (Python) plus vitest 5 + 7 + 125 passed; secret scan
clean; integration 127 passed, 1 skipped; tenant isolation SKIP (delivered by T009, not a pass);
contract-check in sync; LLM replay SKIP (delivered by T104, not a pass); production build ok.
Full summary in `tasks/evidence/T022/06-make-verify.txt`.

### Not done / open questions
Nothing outstanding. Review panel and the board are the orchestrator's. Residual risk: the 200-run
loop shows the real random IDs never failed the test, but the forced-`abc` regression test is what
proves it deterministically; a flake rate of ~0.7% per old run would have shown several failures in 200.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `apps/api/tests/test_correlation_and_logs.py` `_needles` (about line 125) | For `abc\n` and `abc\r` the only needle is the whole value with its control character, as the brief asked. A leak of the trimmed value (`abc`) in any log field other than `request_id` is no longer caught. The old test searched bare `abc` and would have caught it (at random). The `request_id` field is still covered because it must equal the 32-hex header ID. | Scratch plugin that adds `raw.strip()` to the access record under an extra key, with the `abc\n` case: the test passes. | fixed in 6b5c45b (hex-only pieces such as `abc` are exact needles; evidence 08 `strip`) |
| 2 | note | same file, helper last loop | `for text in (t for record in records for t in _log_strings(record))` is rebuilt per needle and is harder to read than a flat `texts = [...]` list built once. No behaviour difference. | n/a | fixed in 6b5c45b (flat `texts` list built once) |

Checked and fine: needles are the latin-1 decoding the middleware uses; every needle is proven non-hex before the request is sent; the header ID is `HEX32` and differs from the hostile value; `logged()` is called once and still fails on any non-JSON line, so a raw newline leak breaks the test; the walk covers keys and nested values; the regression test patches `correlation.uuid` only, and asserts `abc` is in the forced ID first; the empty case has no needle but still checks the ID. Scope: only the test file, the task file and `tasks/evidence/T022/` (`git diff --name-only`). I ran the file: 52 passed.

Verdict: ready for verification (no blocker or major; finding 1 is optional).

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/api/tests/test_correlation_and_logs.py` `_needles` / helper log walk (lines ~120-160) | The needle for `abc\n` and `abc\r` is the whole raw value, searched as a substring. A leak in transformed form (newline stripped, or escaped to the two characters `\n`) no longer contains the needle, so the test stays green for exactly the cases this task exists for. The only way to catch it is to compare whole strings: a log string equal to `needle.strip()` or to its escaped form can never be a random 32-hex ID, so it is deterministic. | Scratch plugin (same shape as `t022_log_hostile`) adding `extra["fields"]["echo"] = raw.strip()`: `[abc\n]` and `[abc\r]` pass in both tests (8 failed, 6 passed overall). With `raw.encode("unicode_escape").decode()` instead: `[abc\n]`, `[abc\r]`, `[é]` (both) pass (4 failed, 10 passed). | fixed in 6b5c45b (stripped and `unicode_escape` forms are needles; evidence 08 `strip` and `escape`: all 12 non-empty cases fail) |
| 2 | minor | same, `x*65` case | A leak truncated to 64 characters (`raw[:64]`) is not caught: needle `x*65` is not a substring of `x*64`. The old test did not check this either. | Plugin echoing `raw[:64]` in the access record: `[x*65]` passes in both tests (10 failed, 4 passed). | fixed in 6b5c45b (first 64 chars of an over-long value is a needle; evidence 08 `trunc64`) |
| 3 | note | helper | Checked and sound: ID passed through (evidence 03, 14 of 14 fail, empty case included); raw value logged under an extra key (my own run of `t022_log_hostile`-style plugins: fails for every needle case); value re-decoded as UTF-8 (`é` UTF-8 case and others fail). Cannot flake: every needle has a non-hex character (asserted before sending), the empty case has no needle, and the only other log text is fixed (`/health`, `GET`, logger names). The regression test really forces `abc` into the logged ID: it patches the name `uuid` inside `correlation`, asserts `resolve_request_id(None)` contains `abc`, and the access `request_id` is compared to the header ID. The `header_id != raw` check is trivial (HEX32 already implies it) but harmless. | n/a | n/a |

Verdict: changes needed. The assertions fail on the mutation (ID pass-through) and on a verbatim leak, and they cannot flake. The log check is weaker than the brief's intent for a transformed leak of `abc\n` / `abc\r` (finding 1); add whole-string equality checks against the stripped and escaped forms of the value (safe for hex-only values because a generated ID is 32 characters).

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output. Verifier re-ran everything
at commit cd9241a (Node 24, stack up). Scratch plugins are outside the repo (session scratchpad).
Evidence file 08 was found abbreviated (test ids shortened by hand); replaced with the real,
unedited FAILED lines from the verifier's run (also covers the pass-through and log-hostile mutations).

1. **Forced `abc` ID, every raw value: PASS.**
   `cd apps/api && uv run --locked pytest tests/test_correlation_and_logs.py -q` -> `52 passed, 1 warning in 0.47s`.
   `PYTHONPATH=<plugins> uv run --locked pytest -p t022_force_abc tests/test_correlation_and_logs.py -q` -> `52 passed, 1 warning in 0.49s`.
2. **Mutation and old-test failure: PASS.**
   - Pass-through (`-p t022_pass_through ... -k hostile`): `14 failed, 38 deselected` (all 7 raws in both tests, empty case included).
   - Raw header added to access record (`-p t022_log_hostile`): `12 failed, 2 passed` (the 2 passes are the empty header, which has no needle).
   - Transformed leaks (`T022_LEAK=verbatim|strip|escape|trunc64`, `-p t022_leak`): each `12 failed, 2 passed` (non-empty raws fail; empty passes). Full FAILED lines: evidence 08.
   - Old test from `git show 4af59f3:...` copied to a temp test file (deleted afterwards, never committed), run with `-p t022_force_abc -k hostile`:
     `FAILED ...[abc\n]`, `FAILED ...[abc\r]`, `2 failed, 5 passed, 38 deselected`.
3. **200 runs: PASS.** Shell loop of 200 separate `uv run --locked pytest tests/test_correlation_and_logs.py -k "<both hostile tests>" -q`: `runs=200 passed=200 failed=0`.
4. **`make verify`: PASS.** `RESULT: pass`. lint clean; mypy 53 files no issues; import contracts 16 kept, 0 broken; unit 422 passed plus vitest 5 + 7 + 125 passed; secrets clean; integration `127 passed, 1 skipped`; contract-check in sync; build ok. `SKIP tenant isolation (T009)` and `SKIP LLM replay (T104)` are skips, not passes.
5. **Diff scope: PASS.** `git diff --stat 4af59f3 HEAD` (merge-base; origin/main has moved) lists only `apps/api/tests/test_correlation_and_logs.py`, `tasks/T022-flaky-correlation-test.md` and `tasks/evidence/T022/*` (11 files).
6. **Bare `abc` needle rejected: PASS.** Scratch copy of the test file with `abc` added as a substring needle for raws starting `abc` (deleted afterwards): `AssertionError: needle 'abc' could match a hex ID` at the up-front check; `FAILED ...[abc\n]`, `FAILED ...[abc\r]` (both tests' classes for those raws).

Unlisted checks tried: (a) `git status` after each scratch copy, clean (no temp files left); (b) the old test with a forced `abc` ID, as above, shows the original flake mechanism is real and now closed.

Definition-of-done lines not met: none found for a no-tag test-only task. Note for the orchestrator: `tenant isolation` and `LLM replay` stages are SKIP, not pass (not this task's scope).

---

## Outcome — written by the orchestrator

Draft by the T022 task session; the orchestrator owns the final version, the board and `HANDOFF.md`.

- Merged as: _to be filled in by the orchestrator_ (PR from `task/T022-flaky-correlation-test`;
  the branch is cut from `4af59f3` and `main` has moved since — not merged in, per the task-session rule).
- Follow-up tasks created: none by this session. Proposed row for the orchestrator to decide:
  - T0xx — `docs/process/testing.md` / `definition_of_done.md`: state that evidence files are
    unedited command output (trim by whole lines or `grep`, never rewrite lines). Why: in this
    task the builder hand-shortened test IDs in evidence 08; the verifier caught it and replaced
    the file with a real run. Tags: none. Depends on: —. Area: `docs/process`.
- Proposed `tasks/BOARD.md` change: T022 row → `done`, with the merge commit.
- Proposed `HANDOFF.md` lines:
  - "T022 merged: the hostile-header correlation test is deterministic. Needles that contain a
    non-hex character are searched as substrings; hex-only pieces (such as `abc`) must not equal
    any whole log string. It now also catches leaks that are stripped, escaped or cut to 64
    characters. The forced-`abc` regression test guards the old flake."
  - "Pattern for log-leak tests: never search for a needle that a random ID could contain;
    assert up front that every needle has a non-hex character."
- Docs, rules or skills changed because of what we learned: none in this pull request (see the proposed row above).

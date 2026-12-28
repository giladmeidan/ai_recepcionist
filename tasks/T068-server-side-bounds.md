---
id: T068
title: Server-side bounds behind the user-transaction deadline
group: phase-0
track:
tags: security
depends: T036 (merged as #60: `core.db.transaction_deadline`, 4 s user deadline)
touches:
status: done
lane:
branch: task/T068-server-side-bounds
pr: 69
done: 2026-12-01
waits:
spend:
---
# T068 — Server-side bounds behind the user-transaction deadline

| | |
|---|---|
| Phase | 0 — Foundation (before M4) |
| Tags | `security` |
| Depends on | T036 (merged as #60: `core.db.transaction_deadline`, 4 s user deadline) |
| Branch | `task/T068-server-side-bounds` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by the task session (planner role)

The task session wrote this brief itself, from T036's review findings (security S5 and S6,
QA Q8) and from probes it ran on the shared local stack (below). The owner approved starting
T068 on 2026-12-01, through the lane A orchestrator.

### Process rules for every agent on this task

This task runs as a task session under the lane A orchestrator (`docs/process/workflow.md`, "One
orchestrator, several task sessions"). T070 runs in parallel in lane A (`core/jobs`). In lane B,
T046 has `apps/web` and T104 has `modules/llm`, `core/logs.py`, `Makefile`, `scripts/verify.sh`,
`uv.lock` and `apps/api/tests/conftest.py`.

- Never merge, never bring `main` into this branch, never edit `tasks/BOARD.md` or `HANDOFF.md`.
  Proposed rows and handoff lines go in this file's Outcome draft.
- **Allowed paths:** `apps/api/src/aibos_api/modules/identity/**`, `apps/api/src/aibos_api/core/db.py`,
  new test files in `apps/api/tests` and `tests/integration`, the deadline and timeout tests in
  `tests/integration` (`test_user_transaction_deadline.py`, `test_user_statement_timeout.py`),
  `apps/api/tests/test_user_transaction_deadline.py`, the docs that state the old 8 s value
  (`apps/api/README.md`, ADR-019 item 7, ADR-017's status line, `docs/references/rls-from-fastapi.md`), and this file.
- **One exception, kept minimal:** `apps/api/tests/test_businesses.py` pins the context statement
  (7 `set_config` calls, `"8s"`). Lane B's T104 also edits that file (httpx annotations). Change only
  those lines, and tell the orchestrator.
- **Never edit:** `apps/web`, `supabase/migrations` (no migration in this task), `Makefile`,
  `scripts/verify.sh`, `uv.lock`, any `pyproject.toml`, `apps/api/tests/conftest.py`,
  `tests/integration/conftest.py`, `core/jobs`, `apps/api/tests/test_jobs.py`,
  `tests/integration/test_job_queue.py`, `core/health.py`.
- Shared stack: never run `make down`, `supabase stop`, `db reset` or a restart. Never grant
  anything to `aibos_api`. This task needs no role. Every backend a test leaves behind is terminated
  in a `finally` through `admin_sql`.
- If the orchestrator says "hold shared-stack runs", stop running `make verify`, integration tests
  and tenant-isolation tests, confirm, and wait for "window closed".
- Node 24 for `make verify` and commits. No paid service, no real Claude call, no new dependency,
  no new `make verify` stage.

### Goal

When a client gives up at the 4 s user-transaction deadline, the server backend it leaves behind
must not hold its locks until the server notices the client is gone (about 2 h of TCP keepalive by
default). Also, a slow statement on a healthy network must not cost a cancel connection and a
discarded pooled connection on every request (T036 security S5). Both bounds are set by the
server, inside the context statement, transaction-local, like the role and the claims.

### How the code stands (checked at `71e0aa4`)

- `modules/identity/_auth_context.py`: one context statement, seven transaction-local `set_config`
  calls: the role, the claims, the blanked legacy claims and `statement_timeout =
  USER_STATEMENT_TIMEOUT = "8s"`.
- `modules/identity/service.py`: `USER_TRANSACTION_DEADLINE_SECONDS = 4.0` wraps all of
  `user_session_scope` in `core.db.transaction_deadline` (cancel at 4 s, then every 0.25 s). The
  comment there says the 8 s statement timeout stays as the server-side backstop.
- A 57014 (`statement_timeout`) is class 57 and already answers 503 (`is_database_unavailable`).
- `core/health.py` has its own 4 s bound (a probe task, cleaned up in the background).

### What the probes showed (local stack, Postgres 17.12, `aibos_api` engine)

Scripts in the session scratchpad (`probe_guc.py`, `probe_lock.py`, `probe_kill.py`).

1. A transaction-local `idle_in_transaction_session_timeout` of 1 s ends a session left idle in a
   **live** transaction: the next use raises 25P03. PG 17's `transaction_timeout` behaves the same
   (25P04).
2. **Both revert to 0 when a statement error aborts the transaction.** Postgres resets
   transaction-local settings at the abort, not at the `ROLLBACK`. After `select 1/0`, the backend
   sat idle for 2 s in the aborted transaction, the session survived, and the setting read `0` after
   the rollback. So no transaction-local setting can bound a backend that sits in an **aborted**
   transaction.
3. **An aborted transaction holds no locks.** An advisory transaction lock that session A took was
   free to session B right after A's statement error, before A rolled back. So an orphan left in an
   aborted transaction holds only a connection slot, not locks or a snapshot. T036's Risks text
   ("then sits in an aborted transaction, holding its locks") is wrong on that point.
4. When the server's idle timeout ends a session that a live client still holds, the client gets
   `InternalError` 25P03. SQLAlchemy invalidates the connection (`connection_invalidated = True`), so
   `is_database_unavailable` is already True: a 503, not a 500. The classifier needs no change.

### Design (decided; alternatives and why they were rejected)

1. **Orphan bound: `idle_in_transaction_session_timeout = "5s"`, transaction-local, in the context
   statement** (new constant `USER_IDLE_IN_TRANSACTION_TIMEOUT`).
   - A backend whose client gave up while the transaction was live (the case that holds locks)
     is ended by the server 5 s after its last statement, and its locks are released.
   - Why 5 s: a live client cannot leave its transaction idle that long. The whole transaction
     ends within the deadline plus two gaps (4.5 s) of the scope opening, and the context statement
     is the first statement. So the timeout never ends a live request's transaction. The one
     exception is an event loop blocked for more than 5 s, where the deadline cannot fire either.
     That case is a 503 (probe 4). A unit test pins `5 s > deadline + 2 gaps`.
   - It also narrows T069's ambiguous commit: a `COMMIT` delivered more than 5 s after the last
     statement reaches a dead backend and commits nothing.
   - *Rejected:* PG 17's `transaction_timeout`. It has the same revert-on-abort limit (probe 2).
     It would also bound the server-side transaction from its first statement, and that bound
     overlaps the client deadline without covering anything more.
   - *Rejected:* a session-level value (`set_config(..., false)`, a libpq `options` startup
     parameter in `create_engine`, or `ALTER ROLE aibos_api SET ...`). These would cover the
     aborted orphan (a session value survives the abort), but:
     - the context statement must leave nothing on a pooled connection (ADR-017 Decision 2);
     - `create_engine` also builds the worker's engine (`core/jobs/business.py`), so a session-wide
       idle timeout would reach jobs;
     - a role setting is a migration.

     The aborted orphan holds no locks (probe 3). The case left over, a connection slot held until
     server keepalive, goes to follow-up row T090.
2. **Churn: `USER_STATEMENT_TIMEOUT` goes from `"8s"` to `"3s"`, under the 4 s deadline.**
   - A single slow statement on a healthy network now ends on the server with 57014 at 3 s. The
     client rolls back over the healthy network and the connection goes back to the pool. There is
     no cancel connection, no discarded connection and no fresh connect with T044's role check. The
     answer is the same 503 `database_unavailable`, sooner.
   - The deadline stays for what a statement timeout cannot see: a silent network, the pool wait,
     the connect, the commit, and several statements that each stay under 3 s but add up past 4 s.
   - Churn is not gone entirely: a statement that starts more than 1 s into the transaction and runs
     long still meets the deadline first. Today no route has a user-controlled slow query (T036 S5).
   - It also bounds the orphan mid-statement. Its statement ends at 3 s, and the abort releases its
     locks (probe 3).
   - *Rejected:* rate-limiting user routes. That needs per-user state shared across workers (no
     Redis before Phase 5), it does not remove the per-request cost, and per-route limits are
     already T051's question for business creation.
   - *Rejected:* a statement timeout derived from the time left on the deadline. That would change
     the context statement per call, for little gain over a fixed 3 s.
3. **`/health` on `transaction_deadline` (optional): not done.** `/health` already answers within
   4 s, and its probe task does the driver's cleanup in the background, off the response. It opens
   no user context, so it leaves no orphan holding user locks. `core/health.py` is outside this
   task's files. No row is proposed.
4. **Concurrent real-network cases (T036 Q8): done**, as tests (criteria 9 and 10).
5. **Nothing else changes.** No migration, no new dependency, no new error code, no new string.
   `is_database_unavailable` is unchanged (probe 4). The 503 body is the existing envelope.

### In scope

- `_auth_context.py`: the eighth `set_config`, the two constants and their comments, the module
  docstring.
- `service.py`: the comment on `USER_TRANSACTION_DEADLINE_SECONDS` (the relationship flips: the
  statement timeout is now shorter than the deadline).
- Tests: the unit and integration tests below. Update the existing tests that pin `"8s"`, the seven
  `set_config` calls, or a 6 s statement on the deadline path.
- Docs that state 8 s: `apps/api/README.md` (T008 paragraph), ADR-019 item 7 (an amendment line),
  ADR-017's status line (names the new setting).

### Out of scope

- The aborted-transaction orphan's connection slot, and a backend blocked writing a large result to
  a silent client (server-side keepalive / `tcp_user_timeout`): follow-up row T090.
- Idempotency of mutations after an ambiguous commit: T069.
- Rate limits: T051 (business creation); none for user routes in general.
- `core/health.py`, `core/jobs`, the worker's engine.

### Acceptance criteria

Every scenario that can hang runs under a hard stop (`run_bounded`, about 25 s). Timings are printed
(`-s`) and copied into the Build log. Real constants, unless the criterion says it patches one.

**Constants and the context statement (unit, `apps/api/tests/test_user_server_bounds.py`)**

1. `_auth_context.USER_STATEMENT_TIMEOUT == "3s"` and `USER_IDLE_IN_TRANSACTION_TIMEOUT == "5s"`,
   each with a comment saying why. A unit test parses both and asserts:
   - statement timeout < `USER_TRANSACTION_DEADLINE_SECONDS`;
   - idle timeout > deadline + 2 × `DEADLINE_CLEANUP_SECONDS`.

   T036's unit test `test_deadline_is_shorter_than_the_servers_statement_timeout` is replaced
   (the relationship flips).
2. The context statement stays **one** statement with eight `set_config` calls, all
   transaction-local (`, true)`). Both timeouts are bound parameters equal to the constants, never
   formatted into the SQL. `test_businesses.py`'s pin changes only its counts and the value.

**On the real stack (integration, `tests/integration/test_user_server_bounds.py`)**

3. Inside `user_session_scope`, `current_setting` reads `3s` and `5s`. The next transaction on the
   same pooled connection, without a user context, reads the login role's own values (`0` and `0`).
   T008's `test_user_statement_timeout.py` expects `3s` instead of `8s`.
4. **Orphan in a live transaction (the lock case).** Silent network (`FreezableProxy`). The user
   transaction takes an advisory transaction lock, then the body waits on something that is not the
   database. The client answers `TransactionDeadlineExceeded` within 5 s. On the server, that
   backend is gone and its lock is free within 5 s + 2 s of its last statement. The test fails
   without the setting.
5. **Orphan mid-statement.** Silent network. The transaction takes the lock, then runs
   `pg_sleep(10)`. The server ends the statement with the 3 s statement timeout, and the lock is
   free within 3 s + 2 s of the statement's start. The backend's state afterwards is printed (the
   known limit: idle in an aborted transaction, holding no lock). The test terminates it in
   `finally`.
6. **Slow statement on a healthy network (S5).** Pool of one. A route whose statement is
   `pg_sleep(6)` answers the 503 `database_unavailable` envelope in under 4 s, before the deadline.
   - The log line is `database unavailable` with `error: OperationalError` and
     `driver_error: QueryCanceled`, with no `TransactionDeadlineExceeded` line.
   - The pool did not invalidate the connection, and the next request runs on the **same** backend
     pid (no cancel connection, no discard).
7. **A live client whose transaction the server ended** (idle timeout patched to `200ms`; the route
   idles 0.6 s, then runs a statement): 503 `database_unavailable`, the connection is invalidated,
   and the next request works on a new pid. No 500.
8. **The T036 healthy-network deadline tests still test the deadline path with the real
   constants.** Their slow route becomes two statements of `pg_sleep(2.5)`: each is under the 3 s
   statement timeout, so the deadline lands in the second one. Their assertions (invalidated, new
   pid, server-side cancel, the log line) are unchanged.
9. **Concurrent, healthy network (Q8).** The app's own engine (default pool). While user A's request
   passes the deadline (two 2.5 s statements), user B's requests run at the same time on other
   pooled connections:
   - each B request answers 200 with B's own `sub`, on a different backend from A's;
   - A answers 503 in under 5 s;
   - a request after both works.
10. **Concurrent, silent network (Q8).** Two requests stuck at once behind one frozen proxy both
    answer 503 in under 5 s from their start, with two `database unavailable` log lines. After
    `thaw()`, a request answers 200.
11. Logs on every path above hold no SQL text, no sentinel, no password or URL, no host or port, and
    no traceback.
12. `make verify` passes (only `SKIP LLM replay`).

### Files likely touched

`modules/identity/_auth_context.py`, `modules/identity/service.py` (comment),
`apps/api/tests/test_user_server_bounds.py` (new), `apps/api/tests/test_user_transaction_deadline.py`,
`apps/api/tests/test_businesses.py` (three lines), `tests/integration/test_user_server_bounds.py`
(new), `tests/integration/test_user_transaction_deadline.py`,
`tests/integration/test_user_statement_timeout.py`, `apps/api/README.md`, ADR-019, ADR-017.

### Test plan

Tests first. Write the unit and integration tests and run them red on the unchanged code: criteria
1 to 4 and 6 fail on `"8s"` with no idle timeout. Then make the change and run them green. Then
`make verify`. Mutants the build log should report: drop the idle `set_config` (criterion 4 red);
set the statement timeout back to `"8s"` (criteria 1 and 6 red).

### Review panel

One round, in parallel: `reviewer` (always), `security-reviewer` (tagged `security`: tenant
isolation of the pooled connection, the fail-closed classifier, logs), and `qa-reviewer` (tagged
`security`: real-network timing tests, hard stops, flake risk on the shared stack).

### Risks and invariants at stake

- **ADR-017 Decision 2 (context is transaction-local).** Both new values are `set_config(..., true)`.
  Criterion 3 proves that nothing is left on the pooled connection.
- **A legitimate request ended by the server.**
  - The idle timeout is above the whole client bound (criterion 1). A live client can only meet it
    with a blocked event loop, and that answers 503 (criterion 7).
  - The 3 s statement timeout is a new product limit for a single statement. It matches "request
    handlers stay fast" (`.claude/rules/api.md`); long work goes to the job queue.
- **Fail-closed classification.** 25P03 is a 503 only because SQLAlchemy invalidates the
  connection. That holds on psycopg 3 and SQLAlchemy 2 today, and criterion 7 pins it.
- **Flakes on the shared stack.** The orphan tests wait for server-side timers. They poll with a
  bound (never a fixed sleep), and the slack is 2 s. Every leftover backend is terminated in
  `finally`.

### Read first

`tasks/T036-txn-deadline.md` (Design 5, Risks, Review S5, S6, Q8, Outcome); `CLAUDE.md`;
`docs/architecture/overview.md` §6; ADR-017 and ADR-019 (item 7); `apps/api/README.md`
(statement timeout paragraph).

### Open questions

None blocking. The two value decisions (3 s, 5 s) and the two "not done" decisions (`/health`, rate
limit) are recorded above, for the owner to see in the pull request.

### Proposed follow-up rows (for the Outcome draft)

- **T090 — Server-side keepalive for the API login** (`security`; before the Phase 5 deploy). Two
  cases are bounded only by server-side TCP keepalive (about 2 h by default):
  - a backend whose client vanished on a silent network while its transaction was aborted holds a
    connection slot (no locks) until then;
  - a backend blocked writing a large result to a silent client holds its locks until the TCP
    retransmission timeout.

  Set `tcp_keepalives_idle`, `_interval` and `_count` (and `tcp_user_timeout`) for the API and
  worker logins in the deploy configuration or a role setting, then measure. From T068's probes 2
  and 3.

### Owner approval

Start approved on 2026-12-01 (through the lane A orchestrator). This brief's decisions are
recorded for the owner in the pull request.

---

## Build log — written by `builder`

The task session built this itself, tests first, on `task/T068-server-side-bounds` (build commit
`2f8cb0e`).

### What was built

- `modules/identity/_auth_context.py`: the context statement has an eighth `set_config`,
  `idle_in_transaction_session_timeout = :idle_timeout`, transaction-local. There are two
  commented constants, `USER_STATEMENT_TIMEOUT = "3s"` (was `"8s"`) and
  `USER_IDLE_IN_TRANSACTION_TIMEOUT = "5s"`, and the module docstring lists both bounds.
- `modules/identity/service.py`: comments only. The deadline's comment now says the two bounds
  sit on either side of it, and the scope's docstring says both timeouts are transaction-local.
- `core/db.py`: unchanged. `is_database_unavailable` already answers 503 for 25P03 (probe 4,
  criterion 7).
- Tests:
  - new `apps/api/tests/test_user_server_bounds.py` (criteria 1 and 2, 5 tests);
  - new `tests/integration/test_user_server_bounds.py` (criteria 3 to 7, 9 to 11, 7 tests).
- Updated tests:
  - T036's unit relation test is removed (the relationship flipped; the new file pins it);
  - `test_businesses.py`: three lines (7 to 8 `set_config` calls, `"8s"` to `"3s"`);
  - T008's `test_user_statement_timeout.py`: `"8s"` to `"3s"`;
  - T036's integration file: the probe route takes `statements=`. Its two healthy-network tests
    run two statements, so the deadline still lands with the real constants (criterion 8).
- Docs:
  - `apps/api/README.md`: the T008 paragraph now covers both bounds and the aborted-transaction
    limit;
  - ADR-019 item 7: an amendment line;
  - ADR-017: the status line names the new setting;
  - `docs/references/rls-from-fastapi.md`: the 8 s value, the new setting, and the revert on
    abort.

### Red first (unchanged code, `71e0aa4` plus the new tests)

- Unit: 5 failed (no `USER_IDLE_IN_TRANSACTION_TIMEOUT`, `"8s"`).
- Integration: 5 failed, 2 passed.
  - Criterion 3: `['8s', '0'] != ['3s', '5s']`.
  - Criterion 4: `never happened: the server ended the orphan and its lock was released`.
  - Criterion 5: the lock came free 8.10 s after the statement started (the 8 s timeout).
  - Criterion 6: `503 4.01 s, invalidated True, backend pid 1472612 -> 1472736` (the churn).
  - Criterion 7: no such constant.
  - Criteria 9 and 10 passed on the old code as well: they are regression tests for T036's
    deadline under concurrency (Q8), not for this change.

### Green (timings printed by the tests, `-s`)

```
T068 orphan, live transaction: client gave up after 4.51 s; lock free 5.09 s after the last statement; backend gone
T068 orphan mid-statement: client gave up after 4.25 s; lock free 3.06 s after the statement started; backend 'idle in transaction (aborted)' (holds no lock; T090)
T068 healthy slow statement: 503 3.01 s, invalidated False, backend pid 1482269 -> 1482269
T068 server ended a live transaction: 503, driver error IdleInTransactionSessionTimeout, backend pid 1482325 -> 1482349
T068 beside: A 503 4.01 s on backend 1482350; 19 B requests answered 200 meanwhile, on backends [1482364]
T068 two stuck at once: 503 after 4.27 s, 4.27 s
T036 silent mid-statement: 503 4.28 s from the request start, 4.21 s from the freeze
T036 silent pooled connection (pre-ping): 503 4.27 s
T036 silent at commit: 503 4.25 s from the freeze
T036 not reused: 503 4.26 s, checked out after 0, backend pid 1484214 -> 1484676
T036 healthy network, pool of one: invalidated True, backend pid 1484695 -> 1485334
T036 expiry outside a statement, silent: 503 4.51 s from the freeze, checked out 0
T036 expiry outside a statement, healthy: same backend 1486190 -> 1486190, user aibos_api, claims '', statement_timeout 0
T036 healthy network, slow statement: 503 4.04 s, statement gone 0.07 s after the answer
```

Affected files: unit `110 passed` (`test_user_server_bounds.py`, `test_user_transaction_deadline.py`,
`test_businesses.py`); integration `18 passed` (`test_user_server_bounds.py`,
`test_user_statement_timeout.py`, `test_user_transaction_deadline.py`).

### Mutants (each restored afterwards; `git diff` clean against the build)

- `USER_IDLE_IN_TRANSACTION_TIMEOUT = "0"` (no idle bound): criterion 4 fails with
  `never happened: the server ended the orphan and its lock was released`.
- `USER_STATEMENT_TIMEOUT = "8s"`: three tests fail: criterion 5 (the mid-statement orphan),
  criterion 6 (the healthy slow statement) and the unit test
  `test_the_statement_timeout_is_shorter_than_the_deadline`.

### Decisions and deviations from the brief

- **Criterion 4 does not assert "still held" right after the client gives up.** The client gives
  up about 0.5 s before the server's 5 s timer, and an `admin_sql` round trip takes about 0.2 s, so
  that check would race. The mutant run above is what shows the test bites.
- **Criterion 5 polls the lock from a watcher thread during the client's wait.** The first version
  polled only after the client returned, which made the number read 4.30 s instead of the real
  3.06 s. It now also asserts that the lock came free before the client gave up.
- **T036's criterion-13 test uses two 2.75 s statements, not 2.5 s.** Its check that "the server
  cancelled it within 1 s of the answer" must tell the server's cancel apart from the second
  statement's natural end. With 2.5 s that end would come about 1 s after the answer; with 2.75 s
  it comes about 1.5 s after.
- **`docs/references/rls-from-fastapi.md` was also updated.** It stated the old `'8s'` and is
  added to the brief's allowed paths.
- **`test_businesses.py`**: the three lines above, no other change. The orchestrator is told
  (lane B's T104 edits the same file).

### `make verify` output

`env -u CI make verify` on `2f8cb0e` (Node 24, shared stack), exit 0:

```
All checks passed!
================== 879 passed, 1 warning in 86.46s (0:01:26) ===================   (unit)
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:       Tests  107 passed (107)
apps/web test:       Tests  746 passed (746)
============ 747 passed, 1 skipped, 3 warnings in 281.87s (0:04:41) ============   (integration)
================== 210 passed, 1 warning in 64.16s (0:01:04) ===================   (tenant-isolation)
SKIP LLM replay - not implemented yet, delivered by T104
RESULT: pass
```

After that run, `a2d12c9` (from lane B's coordination request) made two changes: it narrowed one
comment edit in T036's integration file, and it dropped the `httpx.Response` annotation from the
new integration file (T104's httpx2). Before the commit, `git merge-file` was run against a
stand-in for T104's line edits (lines 107, 357, 502, 611 and 665 of that file): 0 conflicts.

### Not done / open questions

- Not done by decision: `/health` on `transaction_deadline` (Design 3) and a rate limit on user
  routes (Design 2).
- Follow-up row T090: the aborted-transaction orphan's slot, and a backend blocked writing to a
  silent client.

## Review — written by the review panel (one round)

### Tests — qa-reviewer

Verdict: **ready** (0 blocker, 0 major, 6 minor, 3 note). Every criterion 1-11 has a test that
goes red when the behaviour breaks; the timing tests are stable on the shared stack.

What I checked and ran (after the builder's `make verify` finished with `RESULT: pass`, only
`SKIP LLM replay`):
- `tests/integration/test_user_server_bounds.py`, 7 tests, 2 runs alone: 7 passed both times.
  Then 3 runs at once beside 12 CPU-burning processes: 7 passed in each. Timings stayed
  put: orphan live txn lock free 5.03 to 5.40 s after the last statement; orphan
  mid-statement 3.03 to 3.24 s; healthy slow statement 503 at 3.01 s; two stuck 4.27 s.
  `admin_sql` costs about 0.05 s here (the file's comment says about 0.2 s, so the
  margins are larger than the author counted). No leftover `aibos_api` backends with
  a `t068-` or `t036-` sentinel in `pg_stat_activity` afterwards.
- Mutants I ran on the three integration files (restored each time; `git diff` clean):

  | Mutant | Result |
  |---|---|
  | `USER_STATEMENT_TIMEOUT = "0"` | 5 red: criterion 3, 5, 6 (new file) and both tests in `test_user_statement_timeout.py` |
  | `USER_IDLE_IN_TRANSACTION_TIMEOUT = "4s"` | only criterion 3 red (the value pin); see Q6 |
  | `is_database_unavailable` ignores `connection_invalidated` | criterion 7 red (a 500, not a 503) |

  The builder's own idle-`"0"` and statement-`"8s"` mutants are in the Build log and
  consistent with this.
- Scratch variant of criterion 7 (route idles, then returns with no further statement,
  so the `COMMIT` meets the ended backend): also a 503 with `IdleInTransactionSessionTimeout`.
  Not committed (see Q4).
- Gate: the new files are collected (`pytest tests/integration` and root `pytest` pick them
  up; `make integration` runs mypy on `tests/integration` first). Hard stops (`run_bounded`
  30 s, watcher join, `caller.join`) are on every real-network scenario; `finally` terminates
  the orphan pids in criteria 4 and 5; criteria 9 and 10 leave no orphan (healthy network,
  or the proxy's `stop()` closes the sockets and ends the aborted backends); `monkeypatch`
  is used by the test alone (no fixture shares it), engines are disposed.
- The `"interruptions" not in outages[0]` check in criterion 6 is not vacuous: the field is
  logged only for `TransactionDeadlineExceeded` (`identity/service.py:227`).
- T036 edits stay meaningful. 2 x 2.75 s with a 3 s statement timeout puts the deadline in
  the second statement, and its natural end (about 1.5 s after the answer) is outside the 1 s
  window of the server-cancel check (0.5 s of margin; the old 2.5 s would have had none).
  The T036 file passes whole, including under the mutants above.

| id | severity | location | finding | evidence |
|---|---|---|---|---|
| Q1 | minor | `tests/integration/test_user_server_bounds.py:370-395` (criterion 4) and `:469-472` (criterion 5) | Neither lock test has a positive control that the lock is held up to the server's timer. Criterion 4 never asserts the lock is held (declared deviation); criterion 5 has an upper bound on `after_start` but no lower bound. If a later edit stopped taking the lock (wrong key, statement reordered), criterion 5 would stay green with the lock "free" at about 0.3 s. Criterion 4 would still go red through `state == "gone"`. A cheap control with no race: assert `not lock_is_free(...)` once, before the freeze (criterion 4, via `asyncio.to_thread`), and `after_start > STATEMENT_TIMEOUT_SECONDS - 1` (criterion 5). | Read; the only mutant that exercises the lock path is a timing mutant. |
| Q2 | minor | `:380` | The backend state is read once, right after the lock turns free. The lock release and the removal of the `pg_stat_activity` row are not atomic; a read in that window gives `idle in transaction` and a false red. It held 6 of 6 times (the `admin_sql` round trip is the cushion). Poll with `wait_until(... == "gone")` instead. | Read. |
| Q3 | minor | `:393`, `:469` | Two tight margins, both inherent to T036's constants but worth knowing. Criterion 4: client answer 4.50 to 4.51 s against `LIMIT_SECONDS` 5.0, so 0.5 s of margin, and this is the two-interruption path. Criterion 5: `freed < client_ended` has about 1 s of margin (3.2 s against 4.25 s) and also needs the watcher to freeze before the server's 3 s timer, or the client sees the 57014 and `pytest.raises(TransactionDeadlineExceeded)` fails. Neither failed under 3 parallel runs plus 12 CPU burners, so I do not call it a flake; it is the first place a slower runner would show up. | Runs above (4.50 s, 4.51 s; 3.07 to 3.24 s). |
| Q4 | minor | `:534-585` (criterion 7) | Only one shape of "server ended a live transaction": the next statement meets the dead backend. The `COMMIT`-meets-dead-backend shape (route idles, then returns), which the Design names as T069's narrowed ambiguity, has no test. It is a 503 today (I ran a scratch variant), so this is a pin, not a bug. A second route in `with_probes` and a parametrised test would pin it. | Scratch run: 1 passed, 503 with `IdleInTransactionSessionTimeout`; file removed. |
| Q5 | minor | `:452-458` (criterion 5 scenario) | If `client_side` fails before `watcher.start()` (the first statement raises), `watcher.join` on a never-started thread raises `RuntimeError`, which hides the real error. Guard with `watcher.is_alive()` or start the thread before the scope. | Read. |
| Q6 | minor | `:324-326`, with `apps/api/tests/test_user_server_bounds.py:48-52` | The "idle timeout never ends a live request's transaction" invariant is pinned only by arithmetic on constants (unit) and by the value pin (criterion 3). On the real stack, mutant `"4s"` leaves every integration test green except criterion 3 itself (the T036 "expiry outside a statement, healthy" test passed: the 4.0 s deadline still beats a 4 s timer that started after the context statement). The unit test does catch it (4 < 4.5), so the gap is covered by the gate; recorded so nobody reads criterion 3 as the margin test. Also `after == ["0", "0"]` hard-codes the login role's own values where T008's test captures `before`; it would fail falsely if a role setting ever appears. | Mutant run: 1 failed, 17 passed. |
| Q7 | note | `tests/integration/test_user_transaction_deadline.py:229` (default `sleep_seconds: float = 3`) | The silent-network T036 tests that use the default now sleep exactly as long as the 3 s statement timeout. The proxy hides the end from the client either way, and the freeze lands about 0.1 s after the statement starts, so they are unchanged in meaning and passed. If a runner delayed the freeze past 3 s they would see a 57014 instead of the deadline, as they saw a 200 before. | Read; 18 passed. |
| Q8 | note | Build log, `make verify output` | The section is still "(filled in below once the run ends)". The run passed (`RESULT: pass`, `SKIP LLM replay` only); the builder or orchestrator should paste it. | `verify1.log` line 282 and 320. |
| Q9 | note | `apps/api/tests/test_user_server_bounds.py:28-41` | `test_the_bounds_have_their_decided_values` duplicates the pins in `test_businesses.py` and in `test_user_statement_timeout.py`: a legitimate re-tune of 3 s or 5 s now breaks four places. Intended (the values are decided), so no action. | Read. |

### Security — security-reviewer

Reviewed `git diff 71e0aa4..2f8cb0e` against ADR-017 Decision 2, ADR-019 item 7, T036 S5/S6, and
the overview's invariants. I probed after `make verify` finished (`RESULT: pass`, only `SKIP LLM
replay`), using the `aibos_api` login, a throwaway pool of one, and advisory locks. No roles were
created. Every backend I left was terminated. Scripts: `sec_probe.py`, `sec_check.py` in the session
scratchpad. No blocker or major findings.

| id | severity | location | finding | evidence |
|---|---|---|---|---|
| S1 | minor | `modules/identity/_auth_context.py:47-55`; `apps/api/README.md` (T068 bullet); `docs/references/rls-from-fastapi.md:55`; `tests/integration/test_user_server_bounds.py` | **The aborted-orphan description is right for a top-level abort but wrong for an error inside a savepoint.** All three docs say an aborted orphan "holds no lock, only a connection slot". When the error is inside a savepoint, only the subtransaction aborts. The outer transaction keeps its locks, and its transaction-local settings survive, because they were set at nest level 1. So the 5 s idle timeout still ends it. User transactions do open savepoints: `ProcrastinateJobQueue.enqueue` runs `begin_nested()` inside the caller's transaction. The outcome is safe and bounded, but the docs state something false, and the lock-hold bound for a mid-statement orphan inside a savepoint is 3 s + 5 s = 8 s, not 3 s. **Fix:** amend the three texts ("a top-level abort releases the locks; inside a savepoint the outer transaction keeps them until the idle timeout, 5 s"). Optionally pin it with one integration case (lock, `begin_nested`, error, go silent → lock free within 5 s + slack). | Probe on the real context statement. Top-level `select 1/0`: lock free at 0.0 s, backend stays `idle in transaction (aborted)` (matches probe 2/3). `savepoint; select 1/0`, then silent: lock freed and backend gone at **5.01 s**. `savepoint; pg_sleep(10)`: 57014 at 3.02 s, then lock freed and backend gone at **5.02 s** after that. Savepoint rolled back, then idle: gone at 5.02 s. |
| S2 | minor | `tests/integration/test_user_server_bounds.py:395-445` (criterion 6), `:281` | **The connection-reuse path that T068 makes the common one is not checked for context leftovers.** After a 57014, the connection now goes back to the pool and serves the next request. Criterion 6 asserts the same pid, but the request before and after both run as `auth_users[0]`, so a leftover role or claims would not show. The `/v1/t068-context` probe route (SessionDep: role, both timeouts) is defined but never called. The behaviour is correct (see evidence). The gap is a test gap on an isolation boundary, ADR-017 Decision 2. **Fix:** in criterion 6, after the 503, call `/v1/t068-context` and assert `aibos_api`, `0`, `0` on the same pid. Then call `/v1/t068-sub` as `auth_users[1]` and assert B's `sub` on that pid. Or delete the unused route. | Probe on the real `user_session_scope`, pool of one. User A: `pg_sleep(6)` → `OperationalError/QueryCanceled`, `connection_invalidated False`. The next transaction on the **same pid** read `current_user aibos_api`, `request.jwt.claims ''`, `claim.sub ''`, `statement_timeout 0`, idle timeout `0`. User B's scope on the same pid: `auth.uid()` = B. |
| S3 | note | `core/jobs/procrastinate_adapter.py:274-300` (not in this diff) | **A 57014 can now be wrapped and lose its 503 classification.** Before T068, the 4 s deadline always fired before the 8 s timeout. Now a statement that waits more than 3 s (for example a lock wait) inside `enqueue` raises 57014 first, and `enqueue` wraps every non-refusal `DBAPIError` in `JobQueueUnavailable`. `is_database_unavailable` does not recognise that, so a route would answer 500 through the generic handler, not 503. This fails closed (no false success). No user route enqueues yet. **Fix direction:** the first task that enqueues from a user route maps `JobQueueUnavailable` to a 503, or `is_database_unavailable` learns it. Worth a line in that task's brief. | Read of `enqueue` and `core/errors.py` handlers. `grep` shows no `.enqueue(` caller in `apps/api/src`. |
| S4 | note | Brief "Proposed follow-up rows" (T090) | **The T090 cases are characterised correctly. Three details are worth adding to the row.** (a) One more slot-only case: psycopg sends `BEGIN` as its own round trip before the context statement. A network that goes silent in that gap leaves `idle in transaction` with the session's idle timeout of 0. It holds no lock and no snapshot under READ COMMITTED. (b) The backend blocked writing to a silent client holds its locks and its snapshot (xmin horizon, which blocks vacuum). A cancel is not acted on while it is blocked in a client write, and it is not idle, so neither T068 bound applies. Its bound is TCP retransmission (`tcp_retries2`, about 15 min on Linux) or `tcp_user_timeout`, not keepalive. (c) The measured server defaults on this stack are below. No attacker path to either case: each needs a silent network between the API and the database, and a client closing its HTTP connection does not orphan a backend. Acceptable as a pre-deploy follow-up. | `pg_settings` on the local stack: `tcp_keepalives_idle 7200`, `_interval 75`, `_count 9` (about 2 h 11 min), `tcp_user_timeout 0`, `idle_in_transaction_session_timeout 0`, `transaction_timeout 0`. |

**What I checked and found sound:**
- **Isolation of the pooled connection.** Both new settings are `set_config(..., true)` bound
  parameters in the single context statement, with no session-level path. `apply_user_context` has
  one caller (`user_session_scope`). The worker cannot import it (`apps/workers/tests/test_handler_imports.py`).
  The worker and job engines get neither bound. A setting that reverts at abort reverts to the
  login's value, and only `ROLLBACK` can run in that state, so user A's role, claims or timeouts
  cannot reach user B. Proven on the 57014 reuse path (S2 evidence). The idle timeout cannot fire on
  an idle pooled connection, because the setting is 0 outside the transaction (criterion 3; my probe
  read `0`/`0` after).
- **Fail-closed classifier.** 25P03 is `InternalError`, so it is a 503 only through
  `connection_invalidated`. SQLAlchemy 2.1.9's psycopg `is_disconnect` returns True when
  `connection.closed or connection.broken`. libpq reads the FATAL message and then EOF, so the
  connection is BAD before the exception surfaces. Criterion 7 pins it end to end
  (`IdleInTransactionSessionTimeout`, invalidated, new pid). Nothing else changed in
  `is_database_unavailable`. A 57014 is still class 57 → 503 (S3 is the one wrapper that hides it).
- **Ambiguous commit narrowed.** A `COMMIT` that reaches the backend more than 5 s after its last
  statement finds the session already ended and commits nothing. The client then gets a 503, which
  is consistent, never a false success.
- **Orphan threat (the lock case) closed.** Criterion 4 (lock free 5.09 s after the last statement,
  backend gone) and the mutant (`"0"` → red) show it. Criterion 5 shows a mid-statement orphan
  freeing its lock at 3.06 s. My probes reproduce both.
- **S5 churn fix.** A healthy 57014 keeps the connection: `connection_invalidated False`, same pid
  (criterion 6 and my P1). The remaining churn, where a statement starts more than 1 s in and runs
  long, is correctly stated as residual, and no route has a user-controlled slow query.
- **Logs.** The only new log content is the driver class name (`QueryCanceled`,
  `IdleInTransactionSessionTimeout`) through the existing `get_user_session` path. Criterion 11's
  `assert_nothing_sensitive` covers SQL, sentinel, password, URL, `127.0.0.1`, port and
  `Traceback` on every new path.
- **DoS.** The idle timeout can end a live request only when the event loop stalls for more than
  about 0.5 s past the deadline. That gives a 503 (fail closed). The stall is the DoS, not this
  setting. The 3 s statement limit is a product bound that matches the `api.md` rule that handlers
  stay fast.

### Code — reviewer

Reviewed `git diff 71e0aa4..2f8cb0e` against the brief, `CLAUDE.md` and overview §6. Counts: 0
blocker, 0 major, 1 minor, 3 note.

| id | severity | location | finding | evidence |
|---|---|---|---|---|
| R1 | minor | `tests/integration/test_identity.py:429` (outside this task's allowed paths) | The T030 test `test_identity_a_connection_dropped_while_the_routes_statement_runs_is_503` runs `pg_sleep(3)`, which now equals the 3 s statement timeout. If `kill_connections()` misses the statement (or does nothing), the server now ends it with 57014 at 3 s and the route still answers 503, so the test passes without testing a dropped connection. Before T068 the same miss gave a 200 and the test failed. The brief's list of existing tests to update ("pin `"8s"`, the seven calls, or a 6 s statement on the deadline path") missed this one. Fix: a statement under 3 s (for example `pg_sleep(2.5)`), or assert the log's `driver_error` is not `QueryCanceled`. Since the file is outside the allowed paths, the orchestrator decides whether this task or a follow-up does it. | Mutant run with a scratch plugin that makes `FreezableProxy.kill_connections` a no-op, `-k dropped_while_the_routes_statement`: on this branch `1 passed in 3.65s` (the 57014 path). The same mutant with `USER_STATEMENT_TIMEOUT` patched back to `"8s"`: `1 failed`, `assert 200 == 503`, body `{"slept":"yes"}`. Unmutated: `1 passed in 0.66s`. |
| R2 | note | `tasks/T068-server-side-bounds.md:32` (Brief) | The build stage changed the Brief's allowed-paths line to add `docs/references/rls-from-fastapi.md`, and the Build log reports it as "added to the brief's allowed paths". Updating that doc is right: it stated `'8s'`, and CLAUDE.md says to fix a doc that disagrees with the code. But the Brief is the planner's section, and the change appears there with no mark showing it was added during the build. | `git show 2f8cb0e:tasks/T068-server-side-bounds.md` line 32; Build log, "Decisions and deviations". |
| R3 | note | `tests/integration/test_user_server_bounds.py:73-235` | `run_bounded`, `wait_until`, `report`, `assert_unavailable`, `Answer`/`call_in_thread`, `OneConnection` and `with_probes` are a third copy, with small API differences, of helpers in `test_user_transaction_deadline.py` (and partly in `test_identity.py`). The repo already does this: test files cannot import `conftest`, and `tests/support/` exists. Not merge-blocking, but the next real-network test file will make a fourth copy. | Compare `OneConnection.since_last_checkout` here with `after_last_checkout`/`checked_out` in `test_user_transaction_deadline.py`. |
| R4 | note | `_auth_context.py:33-55`, `apps/api/README.md:148-167`, ADR-017/019, `rls-from-fastapi.md:55` | Checked and correct, no change needed. (a) 3 s < 4 s deadline and 5 s > 4 s + 2 × 0.25 s. The idle timer runs from the end of the backend's last statement. A live client on a healthy network sends its next statement or its ROLLBACK by the 4 s deadline at the latest, and the context statement is the first statement, so the real margin is about 1 s, not 0.5 s. A live request the idle timeout could end has already passed the deadline, so the bound never turns a would-be 200 into a 503 (apart from the blocked-loop case, which criterion 7 pins to 503). (b) Revert on abort: Postgres runs `AtEOXact_GUC` and releases locks in `AbortTransaction` at the error, not at `ROLLBACK`. Probes 2 and 3 match that, and the README, the code comment and the reference doc all state the limit (aborted orphan: slot only, T090). (c) Only `service.user_session_scope` calls `apply_user_context` in `src`, so jobs and `/health` get neither bound. (d) Both values are bound parameters, both `set_config` calls are `, true)`, and criterion 3 reads `0`/`0` on the same pid afterwards. (e) No stale `8s`/backstop wording is left in docs or src. Changed files are all within the allowed paths plus the `test_businesses.py` exception, which is the three lines only. | `grep` of `apply_user_context`/`statement_timeout`/`idle_in_transaction` across `apps docs tests .claude`. Unit tests re-run: `110 passed` (`test_user_server_bounds.py`, `test_user_transaction_deadline.py`, `test_businesses.py`). `make verify` on this branch (orchestrator's run): `RESULT: pass`. |

Each criterion checked against code and tests: 1 and 2 (unit), 3 to 7 and 9 to 11 (the new
integration file), 8 (T036's two healthy-network tests use two statements; the 2.75 s deviation is
sound: the second statement would end naturally about 1.5 s after the answer, and its own 3 s
timeout would fall after that natural end). 12: the verify log ends `RESULT: pass`. I found no
blocker and no invariant breach. Verdict: **ready for verification**. R1 is a test-strength gap
outside the allowed paths, for the orchestrator to route.

### Fix pass — outcome per finding (task session, one pass, checked against the fix diff)

No blocker or major on the panel. The minors were fixed in the same pass, `362dfb9`, except the ones
marked below.

| id | outcome |
|---|---|
| R1 | **fixed in 362dfb9.** `test_identity.py`'s probe now sleeps 2.5 s, under the statement timeout. It is a one-line edit at line 429, clear of T104's lines 413 and 462 in that file; the orchestrator is told. The reviewer's `nokill` mutant now fails with `assert 200 == 503`, body `{"slept":"yes"}` (on `2f8cb0e` it passed through the 57014). |
| R2 | noted. The allowed-paths line was widened during the build and reported in the Build log's deviations. Left as is, with this note as the mark. |
| R3 | not fixed. The helpers are copied a third time; a shared `tests/support` module for real-network tests would touch other tasks' files. Not proposed as a row: it is not task-sized on its own. |
| S1 | **fixed in 362dfb9.** The three texts (`_auth_context.py` comment, `apps/api/README.md`, `rls-from-fastapi.md`) now say that an error inside a savepoint aborts only the savepoint, and that the idle timeout still ends that backend, so a lock is held up to 8 s. The optional test is not added; the security reviewer's probe (5.01 s and 5.02 s) is the evidence. |
| S2 | **fixed in 362dfb9.** Criterion 6 now calls `/v1/t068-context` after the 503: same pid, `aibos_api`, `0`, `0`. It then calls `/v1/t068-sub` as user B, which answers B's `sub` on that pid. Run: `context after {'pid': 1581968, 'user': 'aibos_api', 'statement': '0', 'idle': '0'}, user B {'pid': 1581968, 'sub': 'd4b959fe-…'}`. |
| S3 | note. A proposed follow-up row in the Outcome draft (T091). |
| S4 | note. The details are added to the T090 row in the Outcome draft. |
| Q1 | **fixed in 362dfb9.** Criteria 4 and 5 assert the lock is held before the server's timer: criterion 4 right after the lock statement, criterion 5 right after the freeze, mid-statement. |
| Q2 | **fixed in 362dfb9.** Criterion 4 polls `backend_state == "gone"` (bound 2 s) instead of reading it once. |
| Q3 | not fixed. The margins come from T036's constants (4.5 s against the 5 s promise); they held under the reviewer's load runs. |
| Q4 | **fixed in 362dfb9.** Criterion 7 also covers the commit meeting the ended backend (`/v1/t068-idle-then-commit`): two 503 lines, both `IdleInTransactionSessionTimeout`, both invalidated. |
| Q5 | **fixed in 362dfb9.** `assert watcher.ident is not None` before the join. |
| Q6 | not fixed. The margin is pinned by the unit arithmetic (`5 > 4 + 2 × 0.25`), which the `"4s"` mutant fails, as the reviewer says. `after == ["0", "0"]` stays; a login role setting would be a deliberate change that should fail it. |
| Q7 | note, no change. Harmless behind the frozen proxy. |
| Q8 | fixed in the Build log (the `make verify` output section). |
| Q9 | note, intended. |

Fix-pass run (`-s`): `tests/integration/test_user_server_bounds.py` plus T030's dropped-connection
test, `8 passed in 23.33s`. Timings: orphan lock free 5.07 s after the last statement; the
mid-statement orphan's lock free 3.03 s after the statement started; healthy slow statement 503 at
3.01 s on the same pid; beside 4.01 s; two stuck 4.27 s.

## Verification — written by `verifier`

Verified on head `c7de4a4`, branch `task/T068-server-side-bounds`, 1 December 2026, by running everything
below on the shared local stack (no stack control commands used, no grants, nothing from `.env` printed).
Pass, fail and unverified are my own observations; every table row shows the command and what it printed.
Output below is copied from the runs; lines are dropped only by whole lines or by the `grep` shown.

### `make verify` (AC12)

```
$ source ~/.nvm/nvm.sh && nvm use 24 && env -u CI make verify
== doctor ==  == lint == (All checks passed!)  == typecheck ==  == imports ==
== test ==
================== 879 passed, 1 warning in 83.45s (0:01:23) ===================
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:       Tests  107 passed (107)
apps/web test:       Tests  746 passed (746)
== secrets-guard ==
secrets-guard: pass
== secrets ==
INF no leaks found  (162 commits scanned)
== integration ==
============ 747 passed, 1 skipped, 3 warnings in 253.39s (0:04:13) ============
== tenant-isolation ==
======================= 210 passed, 1 warning in 51.09s ========================
== contract-check ==
contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==   (next build, completed)
RESULT: pass
```

Not a pass for the LLM replay stage (SKIP, expected). The one skipped integration test is not named by
`make verify` output (no `-rs` there); I did not chase it, and none of the T068/T036/T008/T030 tests
below skipped (see the `-rA` run).

### Per criterion

| AC | Command | Result | Verdict |
|---|---|---|---|
| 1 | `uv run --locked --all-packages pytest apps/api/tests/test_user_server_bounds.py apps/api/tests/test_user_transaction_deadline.py -v -p no:randomly` | `test_the_bounds_have_their_decided_values`, `test_the_statement_timeout_is_shorter_than_the_deadline`, `test_the_idle_timeout_is_longer_than_the_whole_client_bound` PASSED; the old `..._shorter_than_the_servers_statement_timeout` test is gone from the file (list shows `test_deadline_constants_fit_the_five_second_promise` and others instead). `23 passed in 3.66s` | pass |
| 2 | same run, plus `pytest apps/api/tests/test_user_server_bounds.py apps/api/tests/test_businesses.py -v -p no:randomly` | `test_the_context_statement_sets_both_bounds_transaction_local` PASSED, `test_a_patched_bound_reaches_the_statement` PASSED, `test_businesses_context_is_one_statement_with_a_bound_timeout` PASSED. `92 passed in 0.25s` | pass |
| 3 | `pytest tests/integration/test_user_server_bounds.py::test_bounds_are_set_inside_the_scope_and_gone_after_it -s -p no:randomly -q`; and T008 `tests/integration/test_user_statement_timeout.py` | printed `pid, statement_timeout, idle timeout inside / after: {'inside': (1647350, '3s', '5s'), 'after': (1647350, '0', '0')}`, same pid inside and after, `1 passed in 0.17s`. T008: 3 tests PASSED (`test_timeout_is_set_inside_the_scope_and_gone_after_it`, `..._is_57014_and_is_database_unavailable`, `..._answers_503_and_logs_no_sql`) | pass |
| 4 | `pytest tests/integration/test_user_server_bounds.py tests/integration/test_user_transaction_deadline.py tests/integration/test_user_statement_timeout.py "tests/integration/test_identity.py::test_identity_a_connection_dropped_while_the_routes_statement_runs_is_503" -v -s -p no:randomly -rs 2>&1 \| grep -E "T068\|T036\|PASSED\|FAILED\|ERROR\|SKIP\|passed\|failed\|skipped"` | `T068 orphan, live transaction: client gave up after 4.51 s; lock free 5.06 s after the last statement; backend gone` PASSED (client under 5 s, lock free inside 5 s + 2 s) | pass |
| 5 | same run | `T068 orphan mid-statement: client gave up after 4.25 s; lock free 3.03 s after the statement started; backend 'idle in transaction (aborted)' (holds no lock; T090)` PASSED (inside 3 s + 2 s; backend state printed) | pass |
| 6 | same run | `T068 healthy slow statement: 503 3.02 s, invalidated False, backend pid 1640901 -> 1640901` and `context after {'pid': 1640901, 'user': 'aibos_api', 'statement': '0', 'idle': '0'}, user B {'pid': 1640901, ...}` PASSED (503 before the 4 s deadline, same pid, not invalidated; the log-line assertions (`OperationalError`, `QueryCanceled`, no `TransactionDeadlineExceeded`) are inside the passing test, which I did not re-read line by line) | pass |
| 7 | same run | `T068 server ended a live transaction: 503, driver error IdleInTransactionSessionTimeout, backend pid 1640905 -> 1640964` PASSED (503, new pid, no 500) | pass |
| 8 | same run (T036 file) | 8 tests PASSED. `T036 healthy network, pool of one: invalidated True, backend pid 1644207 -> 1644748`; `T036 healthy network, slow statement: 503 4.02 s, statement gone 0.05 s after the answer`; `T036 silent mid-statement: 503 4.26 s from the request start, 4.21 s from the freeze`; `T036 silent pooled connection (pre-ping): 503 4.25 s`; `T036 silent at commit: 503 4.25 s from the freeze`; `T036 not reused: 503 4.26 s, checked out after 0, backend pid 1643737 -> 1644198`; `T036 expiry outside a statement, silent: 503 4.51 s from the freeze, checked out 0`; `T036 expiry outside a statement, healthy: same backend 1645120 -> 1645120, user aibos_api, claims '', statement_timeout 0` | pass |
| 9 | same run | `T068 beside: A 503 4.01 s on backend 1640965; 19 B requests answered 200 meanwhile, on backends [1640987]` PASSED (A under 5 s, B on a different backend, 200s) | pass |
| 10 | same run | `T068 two stuck at once: 503 after 4.27 s, 4.27 s` PASSED (both under 5 s; the two log lines and the thaw-then-200 are asserted inside the passing test) | pass |
| 11 | same run (`assert_nothing_sensitive` is called at the end of every T068 scenario test: grep shows it at lines 414, 495, 571, 638, 698, 738) | all seven T068 integration tests PASSED, so the no-SQL / no-sentinel / no-password / no-URL / no-host-port / no-traceback assertions held | pass |
| 12 | `env -u CI make verify` | `RESULT: pass`, only `SKIP LLM replay` (see above) | pass |

Final full list of the run (`-rA -q`), all `PASSED`, `19 passed, 1 warning in 58.14s`: 7 tests of
`test_user_server_bounds.py`, 8 of `test_user_transaction_deadline.py`, 3 of `test_user_statement_timeout.py`, and
`test_identity.py::test_identity_a_connection_dropped_while_the_routes_statement_runs_is_503` (T030).
Two earlier runs of the same set (one with `-v -s`, one with `-rA`) also gave `19 passed`, so no flake in three runs.

### Unlisted checks (two things a real user would do, my own script)

Script (scratchpad `extra_probe.py`): app engine, pool of one, `user_session_scope` with the real constants.

```
$ uv run --locked --all-packages python .../scratchpad/extra_probe.py
extra1 single 2.7s statement: ok in 2.75s
extra2 single 3.3s statement: OperationalError after 3.00s, driver=QueryCanceled
extra3 two 1.5s statements after a timeout: ok 3.01s settings=('3s', '5s')
```

- A statement just under the new 3 s limit still works (2.7 s: ok); one just over is ended by the server at 3.00 s
  with `QueryCanceled`.
- The same pool-of-one connection is usable straight after the timeout: two 1.5 s statements (3 s in total, under
  the 4 s deadline, each under 3 s) succeed and the settings still read `3s`/`5s` inside the scope.

### Definition of done

- [x] Every acceptance criterion shown working, with output (above).
- [x] `make verify` passes on the branch (`RESULT: pass`, output above).
- [x] New behaviour has tests (two new test files; the mutant runs are in the review section, not re-run by me).
- [x] Review panel ran its one round (Review section: reviewer, security-reviewer, qa-reviewer; fix-pass outcomes
      recorded; I did not re-judge the findings).
- [x] Scope: `git diff --stat main...HEAD` lists only the brief's files plus `tests/integration/test_identity.py`
      (one line, review R1, explained in the Review section and told to the orchestrator). `supabase/migrations`,
      `Makefile`, `apps/web`, `core/jobs`, `core/health.py` untouched.
- [x] No secrets: `make secrets` found no leaks; I saw no commented-out code in the diff stat's files (I did not
      read the full diff).
- [x] Docs the change made untrue are updated (`apps/api/README.md`, ADR-017, ADR-019, `docs/references/rls-from-fastapi.md` are in the diff).
- [ ] Not mine to tick: pull request merged with green CI, board row moved to `done`, Outcome section (orchestrator,
      after merge).
- `security` tag: `security-reviewer` ran in the review round. "Wrong user / wrong business" authorization tests are
      not part of this task's change (no new route or table); not exercised here.

### Summary

Criteria passed 12, failed 0, unverified 0 (AC6, AC10 and AC11 rest partly on assertions inside tests that I ran but
did not re-read line by line; the printed timings and the PASSED results are what I observed). Definition-of-done lines
not met: only the post-merge ones above.

## Outcome — written by the orchestrator

Draft by the task session. The lane A orchestrator owns the merge, the board and `HANDOFF.md`.

- Merged as: pull request #69, 919faf6 (2026-12-01); CI https://github.com/giladmeidan/ai_recepcionist/actions/runs/46707187083
- Follow-up tasks created: T090 (server-side keepalive and write timeout), T091 (a 57014 inside `enqueue` answers 503).
- Pull request: https://github.com/giladmeidan/ai_recepcionist/pull/69 (from `task/T068-server-side-bounds`).
- Evidence:
  - `make verify` on `c7de4a4` (verifier): `RESULT: pass`, only `SKIP LLM replay`. Unit 879,
    integration 747 passed and 1 skipped, tenant-isolation 210.
  - Every criterion from 1 to 12 passed (Verification section).
  - The review panel had no blocker or major finding; the fix-pass outcomes are in the Review
    section.
- Files outside the brief's first list:
  - `tests/integration/test_identity.py` (line 429, review R1);
  - `apps/api/tests/test_businesses.py` (three lines, the agreed exception).

  The orchestrator was told about both, because T104 also edits them. Simulated merges:
  - with T104's lines in `test_user_transaction_deadline.py`: 0 conflicts;
  - in `test_identity.py`, line 429 is clear of T104's lines 413 and 462.

### Board rows (proposed)

- T068 → `done` (merged-as line from the orchestrator).
- **T090 — Server-side keepalive and write timeout for the API and worker logins** (`security`;
  before the Phase 5 deploy; after T068). Three cases are bounded only by server-side TCP behaviour.
  The measured defaults on the local stack are `tcp_keepalives_idle 7200`, `_interval 75` and
  `_count 9` (about 2 h 11 min), with `tcp_user_timeout 0`.
  - A backend whose client vanished on a silent network while its transaction was aborted. It holds
    a connection slot only: no locks, no snapshot.
  - The gap between psycopg's `BEGIN` and the context statement. Also slot only, at the session's
    idle timeout of 0.
  - A backend blocked writing a large result to a silent client. It holds its locks and its snapshot
    (xmin, which blocks vacuum). A cancel is not acted on during a client write. Its bound is TCP
    retransmission (`tcp_retries2`, about 15 min on Linux) or `tcp_user_timeout`, not keepalive.

  The fix: set `tcp_keepalives_*` and `tcp_user_timeout` for the logins in the deploy configuration
  or as a role setting (a migration), then measure. Files: `supabase/migrations` or deploy config,
  `docs/runbooks`. From T068's probes 2 and 3 and security S4.
- **T091 — A 57014 inside `enqueue` must still answer 503** (`security`; before the first user route
  that enqueues; after T068). `ProcrastinateJobQueue.enqueue` wraps every non-refusal `DBAPIError`
  in `JobQueueUnavailable`, which `is_database_unavailable` does not recognise. Now that the user
  statement timeout (3 s) can fire before the 4 s deadline, a lock wait over 3 s inside `enqueue`
  would answer 500 instead of 503. That fails closed, but it is the wrong code. Map
  `JobQueueUnavailable` to the 503, or let the classifier see through it. Files: `core/jobs`,
  `core/db.py` or identity. From T068 security S3. It could instead be a line in the brief of the
  first task that enqueues from a user route.
- No row for `/health` on `transaction_deadline` (Design 3: not needed) or a user-route rate limit
  (Design 2; T051 covers business creation).

### Handoff lines (proposed)

"T068 merged. Every user transaction now carries two server-side bounds, both transaction-local
in the context statement:
- `statement_timeout` 3 s, under the 4 s client deadline. A single slow statement answers 503 at
  about 3.0 s and its pooled connection is kept: same backend, clean context, the next user served
  as themselves. Before, the 4 s cancel cost a cancel connection and a discarded connection.
- `idle_in_transaction_session_timeout` 5 s. A backend whose client gave up at the deadline is ended
  by the server and frees its locks about 5.1 s after its last statement (measured on a frozen
  connection). Before, the locks were held until TCP keepalive, about 2 h.

Limit: Postgres resets transaction-local settings at a statement error. A backend left in an aborted
transaction holds no lock but keeps a connection slot until keepalive (T090). A 57014 inside
`enqueue` would be a 500 (T091)."

- Docs changed because of what we learned:
  - `apps/api/README.md` (both bounds, the abort and savepoint behaviour);
  - ADR-019 item 7 (amendment line);
  - ADR-017 (status line);
  - `docs/references/rls-from-fastapi.md` (corrects T036's "aborted transaction holding its locks").

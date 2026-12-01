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

## Review — written by the review panel (one round)

## Verification — written by `verifier`

## Outcome — written by the orchestrator

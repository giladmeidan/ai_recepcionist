---
id: T036
title: User-transaction deadline
group: phase-0
track:
tags: security
depends: T030 (merged as #27; its 503 mapping `core.db.is_database_unavailable`, open question 2)
touches:
status: done
lane:
branch: task/T036-txn-deadline
pr: 60
done: 2026-11-29
waits:
spend:
---
# T036 — User-transaction deadline: a silent database connection answers 503 within about 5 s

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `security` |
| Depends on | T030 (merged as #27; its 503 mapping `core.db.is_database_unavailable`, open question 2) |
| Branch | `task/T036-txn-deadline` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Process rules for every agent on this task

This task runs as a task session under an orchestrator (`docs/process/workflow.md`, "One
orchestrator, several task sessions"). Other tasks run in parallel on the same shared local stack
(T053 in lane A holds `core/jobs` and `apps/workers`; T010 holds `identity/businesses.py`,
`supabase/migrations` and `tests/tenant-isolation`; T063 holds `apps/web` and `packages/ui`).

- Never merge. Never bring `main` into this branch. Never edit `tasks/BOARD.md` or `HANDOFF.md`:
  proposed rows and handoff lines go in this file's Outcome draft.
- **Allowed paths only:** `apps/api/src/aibos_api/core/db.py`; `apps/api/src/aibos_api/modules/identity/**`
  **except `businesses.py`**; `apps/api/tests/**` **except `test_audit.py`, `test_businesses.py` and
  `test_import_boundaries.py`** (T010 edits them; orchestrator, 2026-11-29); one **new** file of this task's own under
  `tests/integration/`; this task file.
- **Never edit:** `apps/api/src/aibos_api/core/jobs/**`, `apps/workers`, `supabase/migrations`,
  `supabase/config*`, `scripts/stack.sh`, `tests/tenant-isolation`, `apps/web`, `packages/ui`,
  `apps/api/src/aibos_api/modules/identity/businesses.py`, `core/health.py`, any existing file in
  `tests/integration/` (including `conftest.py`: use its `proxy`, `settings_via`, `auth_users` and
  `admin_sql` fixtures as they are), `tests/support/`, `apps/api/pyproject.toml`, `uv.lock`,
  `Makefile`, `apps/api/README.md`, `docs/**`. If the design seems to need one, stop and raise it
  with the orchestrator (see Open questions 1 and 2).
- **Not here:** T025's `core/db.py` renames (`_KEEPALIVE_ARGS`, `_ROLE_QUERY` stay as they are).
- **No new dependency and no new process or stage in `make verify`.** If the design needs one,
  stop and raise it.
- Shared stack: never run `make down`, `supabase stop`, `supabase db reset`, `migration repair` or a
  restart. **Never grant anything to `aibos_api`** (roles are cluster-wide); this task should need
  no role at all. If one turns out to be needed, use a throwaway role (`t036_<hex>`) made through
  `admin_sql` and dropped in a `finally`. Tests create no rows (read-only statements, `pg_sleep`,
  `pg_stat_activity` reads), and reuse the session-scoped `auth_users` (local Auth allows 30
  sign-ups per 5 minutes per IP).
- A new worktree needs `make setup`, then `make up` (idempotent; it does not restart a running
  stack), before `make verify`. Use Node 24 (`nvm use`).
- No paid service, no new account, no real secret, no real Claude API call.

### Goal

Every user transaction (`identity.user_session_scope`, which is every `UserSessionDep` route) ends
within a wall-clock bound, so a database connection that goes silent (no RST, no FIN: packets just
stop) answers 503 `database_unavailable` within about 5 s, as `/health`'s 4 s check already does,
and the stuck connection is thrown away, never handed to the next request in the middle of the old
transaction. This closes T030's open question 2. It is not a Phase 0 exit criterion itself. It
finishes T030's contract for user routes ("an outage is a 503, in bounded time"), which the
web app (T028/T031/T046) relies on to show "try again" instead of hanging.

### How the code stands (checked on this branch at `5a04099`)

- `core/db.py`: `CONNECT_TIMEOUT_SECONDS = 3` (libpq; a `localhost` with `::1` and `127.0.0.1` can
  spend it twice), `POOL_TIMEOUT_SECONDS = 3`, `pool_pre_ping=True`, `_KEEPALIVE_ARGS` (30 s idle,
  10 s × 3 probes, `tcp_user_timeout` 30 s on Linux only). `is_database_unavailable` returns True for
  `UnsafeDatabaseRole`, a pool `TimeoutError`, an invalidated `DBAPIError`, and an
  `OperationalError` with no SQLSTATE or class 08/53/57. A bare `OSError`/`TimeoutError` is
  deliberately **not** an outage.
- `identity/service.py`: `user_session_scope` = `session_scope` + `apply_user_context` (one
  statement: role `authenticated`, the claims, `statement_timeout` = `USER_STATEMENT_TIMEOUT`,
  all transaction-local), then `yield`. `get_user_session` wraps it and maps
  `is_database_unavailable` failures to 503 with the log line `database unavailable` (class names
  only). `VERIFY_DEADLINE_SECONDS = 4.0` bounds the token check, which runs **before** the scope.
- `identity/_auth_context.py`: `USER_STATEMENT_TIMEOUT = "8s"` (T008). It is enforced by the
  server, so it cannot end a client wait on a silent network.
- `core/health.py`: `CHECK_TIMEOUT_SECONDS = 4`. The probe runs in its **own task**. On timeout it
  is cancelled and left to finish cleaning up in the background (`_cleaning_up`), because
  "cancelling a stalled query makes the driver ask the server to cancel it and wait up to 10 s".
  A user route cannot copy this: the route body uses the session in the request task, so the
  request task itself is the one waiting on the silent socket.
- **What the driver does when it is cancelled** (read now in psycopg 3.3.9,
  `psycopg/connection_async.py`, `AsyncConnection.wait`): on `CancelledError` while the query is
  `ACTIVE`, it sends a cancel request (`cancel_safe`, a new connection, timeout 5 s), then waits up
  to 5 s more for the query to end, then `pgconn.finish()`. On a silent network that is about
  10 s **after** the cancel. If it is **interrupted again** during that cleanup (`except
  BaseException`, psycopg issue #1435), it calls `pgconn.finish()` at once and re-raises. So a
  single `asyncio.timeout(4)` around the transaction would answer after about 14 s. The bound needs
  a second stage.
- SQLAlchemy 2.1.9 (`engine/base.py` `_handle_dbapi_exception`, `util.is_exit_exception`):
  a `CancelledError`/`TimeoutError` during a statement counts as a disconnect, so the connection
  is **invalidated**, not checked back in. `docs/references/rls-from-fastapi.md` records the same
  thing from T006 ("a statement cancelled by `asyncio.timeout` makes the pool drop that
  connection"), and `tests/integration/test_auth_context.py::test_nothing_leaks_after_a_scope_cancelled_by_a_timeout`
  pins it (new backend pid).
- FastAPI 0.165 (`fastapi/routing.py`): the request's and the function's `AsyncExitStack`s and the
  endpoint run in **one coroutine**, so a dependency's enter, the route body and the
  dependency's exit are in the same task. An `asyncio.timeout` entered in `get_user_session`'s
  scope and exited after the route works there.
- `tests/integration/conftest.py` already has `FreezableProxy` (`proxy` fixture) and
  `settings_via(port)`. `freeze()` stops forwarding in both directions **without closing**
  anything. New connections are still accepted and connected upstream, but their bytes are held
  too, so psycopg's cancel request also goes silent. That is the "silent network" this task needs.
  It also models a stalled middlebox or a paused server, which the client's TCP keepalive cannot
  see at all (the proxy's kernel answers the keepalive probes). So the test shows the bound, not
  keepalive.

### Design (recommended; alternatives and why they were rejected)

1. **Where the deadline lives: around the whole of `user_session_scope`.** It covers every await
   of a user transaction: waiting for a pooled connection, `pool_pre_ping` on a pooled connection,
   connecting, the connect-time role check, the context statement, the route's statements and the
   commit or rollback on exit. It starts when the scope opens, which is after the token check, so
   `VERIFY_DEADLINE_SECONDS` stays a separate bound. Putting it in `user_session_scope` (not only
   in `get_user_session`) means every user transaction gets it, whoever opens it.
   *Rejected:* a per-statement deadline. N statements × the bound has no total, it would not cover
   the pool wait, pre-ping or commit, and SQLAlchemy has no async per-statement hook to put it on.
   *Rejected:* health's own-task pattern. It cannot work, because the route body awaits the
   session in the request task.
2. **Two stages, standard library only.** Add a helper to `core/db.py`, for example
   `transaction_deadline(seconds)`: an async context manager made of two nested `asyncio.timeout`s,
   the inner at `seconds` and the outer at `seconds + DEADLINE_CLEANUP_SECONDS`.
   - Stage 1 (inner) cancels the pending await. On a reachable but slow server, psycopg's cancel
     request works and the server stops the query (a clean server-side cancel).
   - Stage 2 (outer) fires only if the driver is still cleaning up (a silent network). The second
     cancellation makes psycopg `finish()` the connection at once.
   - Python 3.12's nested `asyncio.timeout`s keep the task's cancellation count correct. The
     planner checked this in a scratch script: inner and outer both `expired()`, `TimeoutError` at
     the outer bound, and `current_task().cancelling() == 0` afterwards.
   - Only a timeout that **this** helper caused is turned into the typed exception (use
     `expired()`). A `TimeoutError` that the route body raises for its own reasons, and a
     cancellation from outside (client gone, shutdown), pass through unchanged.
   - *Rejected:* one `asyncio.timeout`. That gives about 14 s on a silent network (see above).
   - *Rejected:* `anyio.fail_after`. Its level-triggered cancel would be one construct, but
     `anyio` is not a declared dependency of `aibos_api` (adding it is a new dependency). It would
     also drop psycopg's polite server-side cancel on a healthy network.
   - *Rejected:* shutting down the socket from a watchdog. It needs the driver's fd, and there is
     none to reach during pre-ping or connect.
   - *Rejected:* subclassing psycopg's `AsyncConnection` to skip the cancel attempt. It is more
     coupled to driver internals than the documented second-interrupt path.
   - *Rejected:* shorter keepalive or `tcp_user_timeout`. That is Linux-only, it cannot see an
     application-level stall, and it is T025's file area.
3. **On expiry the connection is discarded.** The cancellation goes through SQLAlchemy as an exit
   exception, so the pool invalidates the connection (closes it). It never checks it back in in
   the middle of a transaction. That matters for tenant isolation: a connection checked back in
   with user A's transaction-local `role` and claims still in force would serve user B's next
   statements inside A's transaction. The builder must not add any code that "rescues" the
   connection (for example a `shield`ed rollback). The rollback on exit goes to an invalidated
   connection and does not touch the network.
4. **Mapping: a typed exception, not `TimeoutError`.** Raise `TransactionDeadlineExceeded` (in
   `core/db.py`, a `RuntimeError`, **not** an `OSError`/`TimeoutError` subclass, so a generic
   `except OSError` elsewhere cannot catch it by accident). Add it to `is_database_unavailable`
   next to `UnsafeDatabaseRole`. Do **not** make every `TimeoutError` an outage: a provider
   timeout in a route body must not read as "database unavailable" (T030 criterion: a provider
   error stays what it is). `get_user_session` then needs no new branch: it logs
   `database unavailable` with `error: TransactionDeadlineExceeded` and answers the same 503 body
   as today (`from None`).
5. **The relationship to `statement_timeout`: the client deadline is shorter, and
   `USER_STATEMENT_TIMEOUT` stays `"8s"`.** The two bound different sides:
   - The deadline (4 s) bounds the client's wait for the whole transaction, including the pool,
     connect and commit, which a statement timeout cannot see.
   - `statement_timeout` (8 s) stays the server-side backstop: after the client gives up on a
     silent network, the server backend keeps running the statement until it ends or hits 8 s.
   - A test that lowers `USER_STATEMENT_TIMEOUT` (T008's tests patch it to 200 ms) still sees the
     server's 57014 first.
   - *Alternative, not chosen:* lower `statement_timeout` below the deadline (for example 3 s), so
     a slow statement on a healthy network ends with a 57014 and the connection is kept. That
     changes T008's tested value and its README paragraph for little gain. Record it in the
     Outcome draft if review prefers it.
6. **Constants, each named and commented:**
   - `USER_TRANSACTION_DEADLINE_SECONDS = 4.0` in `modules/identity/service.py`, next to
     `VERIFY_DEADLINE_SECONDS`, matching `/health`'s 4 s.
   - `DEADLINE_CLEANUP_SECONDS = 0.5` in `core/db.py`: how long the driver may spend cancelling
     before it is interrupted and the connection is closed.
   - Worst case 4.5 s, under the 5 s promise.
   - If CI timing leaves less than about 0.3 s of margin, lower the cleanup value to 0.25 s and say
     so. Do not loosen the 5 s assertion.
7. **Strings and logs.** There is no new user-facing string. The 503 body is the existing
   `"The database is unavailable."` envelope (API error text; the web maps the code). Logs carry
   class names and, optionally, `deadline_seconds`. Never SQL text, bound parameters, the driver's
   message, the host or the user. psycopg's own warnings on this path ("query cancellation
   interrupted (CancelledError): closing connection", "query cancellation failed: ...") hold no
   SQL. They may appear and are not to be silenced.
8. **Docstrings say the limits:**
   - The deadline crosses a `yield`, which is correct only because the scope is entered and exited
     in one task (FastAPI does this; a caller that does not gets undefined behaviour).
   - A route body that does long non-database work inside a user transaction is cut at 4 s, in
     line with `.claude/rules/api.md`: "Long work goes to the job queue; request handlers stay
     fast".
   - A 503 from a deadline during the commit means the outcome is **unknown**, not "nothing
     happened" (see Risks).

### In scope

- `core/db.py`: `TransactionDeadlineExceeded`, `DEADLINE_CLEANUP_SECONDS`, the
  `transaction_deadline(seconds)` helper, `is_database_unavailable` extended, and the module
  docstring.
- `modules/identity/service.py`: `USER_TRANSACTION_DEADLINE_SECONDS`, and `user_session_scope`
  inside the deadline. Fix the `user_session_scope` and `get_user_session` docstrings:
  "`user_session_scope` itself is not changed: other callers get the raw exception" stops being
  true for a deadline.
- `modules/identity/_auth_context.py`: comment only (the statement timeout is the server-side
  backstop and the client deadline is shorter), if the builder finds it useful.
- Unit tests (no stack) and one new integration file with the real-network measurement.
- Tighten `POOLED_LIMIT_SECONDS` in `apps/api/tests/test_identity_database_outage.py` to the new
  bound (criterion 8).

### Out of scope

- `/health` (`core/health.py`): it keeps its own 4 s own-task bound. Moving it onto the helper is
  a possible follow-up, and the file is not in the allowed list.
- `session_scope` / `SessionDep` and job transactions (`core/jobs`, `business_scope`,
  `apps/workers`): no deadline here (T053, T047, T025).
- Changing `USER_STATEMENT_TIMEOUT`, `CONNECT_TIMEOUT_SECONDS`, `POOL_TIMEOUT_SECONDS`,
  `_KEEPALIVE_ARGS` or any T025 rename.
- A server-side bound for the orphaned backend after the client gives up
  (`idle_in_transaction_session_timeout`). Proposed as a follow-up row.
- Idempotency of `POST /v1/businesses` and other ambiguous-commit handling. Proposed as a
  follow-up row.
- Retrying after a deadline, streaming (SSE) routes, a per-route deadline override.
- Any doc outside the allowed paths (Open question 1).
- Any change to the OpenAPI output: no route or schema changes, so `packages/api-contracts` is
  unchanged.

### Acceptance criteria

Timing numbers in criteria 7 and 9 to 13 are printed by the tests (`-s` or the test's own print)
and copied into the Build log as evidence. Every scenario that can hang runs under a hard stop
(a thread joined with a timeout, as in `tests/integration/test_database.py::run_bounded`, about
25 s), so a missing bound fails the test instead of hanging the stage.

**Constants and classification (unit, `apps/api/tests`)**

1. `USER_TRANSACTION_DEADLINE_SECONDS` (`identity/service.py`) and `DEADLINE_CLEANUP_SECONDS`
   (`core/db.py`) exist as named constants with a comment saying why. A unit test asserts:
   - their sum is under 5 s;
   - the deadline is shorter than `USER_STATEMENT_TIMEOUT`, parsed from `_auth_context` (still
     `"8s"`);
   - the deadline is not shorter than `/health`'s `CHECK_TIMEOUT_SECONDS`. Delete this check if
     the builder finds no reason for it, and say so.
2. `is_database_unavailable(TransactionDeadlineExceeded(...))` is True. A bare `TimeoutError`,
   `asyncio.TimeoutError` and `OSError` stay False (rows added to the classifier table in
   `test_db.py`). `TransactionDeadlineExceeded` is not a subclass of `OSError`.

**The helper (unit, no database; short values injected, for example 0.2 s and 0.1 s)**

3. A body that finishes inside the deadline is untouched: its result and its own exceptions come
   out unchanged.
4. A body blocked on an await raises `TransactionDeadlineExceeded` after about `seconds`.
5. A body that catches the first cancellation and keeps awaiting (a stand-in for psycopg's cancel
   attempt) is interrupted again at about `seconds + cleanup`, its cleanup sees the second
   cancellation, and the helper raises `TransactionDeadlineExceeded`. After every case above,
   `asyncio.current_task().cancelling() == 0`.
6. Unhappy paths that must **not** become a deadline:
   - a `TimeoutError` raised by the body itself (no deadline expired) comes out as that
     `TimeoutError`;
   - a cancellation from outside the task (`task.cancel()` from another task) comes out as
     `CancelledError`;
   - an outer `asyncio.timeout` shorter than the deadline still raises its own `TimeoutError`.
     Already pinned by the existing
     `test_auth_context.py::test_nothing_leaks_after_a_scope_cancelled_by_a_timeout`, which must
     stay green unchanged.

**Through the real FastAPI stack, without the database (unit, `apps/api/tests`)**

7. A `UserSessionDep` probe route whose fake session never returns from `execute`, and whose fake
   swallows the first cancellation (like the driver), answers:
   - 503 with exactly the T030 body (`database_unavailable`, `"The database is unavailable."`,
     `request_id`) and no exception chain;
   - in under 5 s with the real constants, or the bound scaled with injected values (the builder
     says which);
   - with the log line `database unavailable`, `error: TransactionDeadlineExceeded`, and the
     captured output does not contain the probe's SQL sentinel literal, its bound parameter
     sentinel or `pg_sleep`.
8. The existing T030 unit cases stay green unchanged: a route's own `AppError`, a provider error
   in a route body, permission denied and deadlock as 500, a working fake session as 200, and a
   refused token as 401 with the database down. In
   `test_outage_twenty_concurrent_users_against_a_silent_database_each_get_503_in_time`, the limit
   becomes 5 s (the deadline now covers the pool wait and the connect, which could add up to more
   than 6 s before). The slowest of the 20 is printed and recorded.

**Real network, real stack (new file `tests/integration/test_user_transaction_deadline.py`,
real constants, real token from `auth_users`, `TestClient` over `create_app(settings_via(proxy.start()))`)**

9. **Measurement: silent mid-statement.**
   - A `UserSessionDep` probe route runs `select pg_sleep(2), '<unique sentinel>'`.
   - The test waits until `pg_stat_activity` (through `admin_sql`, filtered on
     `usename = 'aibos_api'`, `state = 'active'` and the sentinel) shows the statement running,
     then `proxy.freeze()`: no socket is closed.
   - The response is 503 `database_unavailable`.
   - The elapsed time **from the request's start** is under 5.0 s. The test prints it and the time
     from the freeze.
   - The Verification section also shows this test failing at the hard stop on `main` (or with
     the deadline patched out), so it bites.
10. **Silent pooled connection (pre-ping on a real route).** `GET /v1/me` gives 200, then
    `proxy.freeze()`, then `GET /v1/me` gives 503 `database_unavailable` in under 5.0 s, printed.
11. **Silent at commit.**
    - A probe route runs one read-only statement, then waits (polling with `await asyncio.sleep`)
      for a `threading.Event` that the test sets after `proxy.freeze()`, then returns, so the
      commit on exit meets the silent network.
    - The answer is 503 `database_unavailable` in under 5.0 s from the freeze, printed.
    - Nothing is written.
12. **Not reused, and recovery.**
    - On an app whose session factory uses an engine with a pool of one (`pool_size=1,
      max_overflow=0`, `guard_against_bypass_role` applied, as `one_connection` in
      `test_user_statement_timeout.py`), a probe route returns `pg_backend_pid()` (200), then
      criterion 9's expiry happens on that connection.
    - Right after the 503, `pool.checkedout() == 0`: nothing waits in the background holding it.
    - After `proxy.thaw()`, the next request answers 200 on a **different** backend pid, and
      `GET /v1/me` answers 200.
    - The invalidated connection was not handed out again.
13. **Healthy network, slow statement.** With no freeze, a probe route runs
    `select pg_sleep(6), '<sentinel>'` (longer than the deadline, shorter than the 8 s statement
    timeout). It answers 503 `database_unavailable` in under 5.0 s, printed. Within about 2 s after
    the response, `pg_stat_activity` no longer shows the sentinel as active: stage 1's cancel
    reached the server.
14. **Existing behaviour unchanged** (these files are not edited; they pass in `make verify`):
    - `test_user_statement_timeout.py`: 57014 at 200 ms is still a 503 whose log names
      `QueryCanceled`;
    - `test_auth_context.py` (including the outer-timeout leak test);
    - `test_identity.py` (its `pg_sleep(3)` probe sits under the 4 s deadline; if it turns flaky,
      raise it, do not edit it);
    - `test_database.py`'s `/health` tests;
    - `test_businesses.py`.

**Logs, scope and gate**

15. In criteria 9 to 13, the captured output contains no sentinel literal, no `pg_sleep`, no
    password, no database URL. The only API log line for the expiry is `database unavailable`
    with `error: TransactionDeadlineExceeded`.
16. `git diff --name-only origin/main...` lists only allowed paths. `apps/api/pyproject.toml`,
    `uv.lock`, `Makefile` and `packages/api-contracts` are unchanged, and `make contract-check`
    passes.
17. `make verify` passes with the stack up. The output is in the Build log, with the integration
    stage's added run time noted (criteria 9 to 13 add about 20 s).

### Files likely touched

- `apps/api/src/aibos_api/core/db.py`
- `apps/api/src/aibos_api/modules/identity/service.py`
- `apps/api/src/aibos_api/modules/identity/_auth_context.py` (comment only, optional)
- `apps/api/tests/test_user_transaction_deadline.py` (new: criteria 1, 3 to 7)
- `apps/api/tests/test_db.py` (criterion 2: classifier rows)
- `apps/api/tests/test_identity_database_outage.py` (criterion 8: the 20-user limit)
- `tests/integration/test_user_transaction_deadline.py` (new: criteria 9 to 13, 15)
- `tasks/T036-txn-deadline.md` (Build log)

Parallel safety: `core/db.py` is shared with T025 only (not in flight). There is no overlap with
T053 (`core/jobs`, `apps/workers`), T010 (`businesses.py`, migrations, `tests/tenant-isolation`)
or T063 (`apps/web`, `packages/ui`). Expected size: about 80 lines of source and docstrings and
about 300 lines of tests. That fits one session.

### Test plan

Layers from `docs/process/testing.md`:

- **Unit** (`apps/api/tests`): the helper's semantics with injected short values (3 to 6), the
  constants (1), the classifier (2), the route through real FastAPI with a fake session (7), and
  the tightened silent-listener cases (8). No stack needed.
- **Integration** (`tests/integration`, the real local Postgres through the existing
  `FreezableProxy`, connecting as the API does, `aibos_api`, RLS on): criteria 9 to 13 with the
  real constants.

"A pooled connection is not reused after expiry" is tested at the **integration** layer
(criterion 12), not the unit layer: only the real pool and driver can show it, and testing.md
says not to mock deep inside a library. Open question 3 asks the orchestrator to confirm.

There are no tenant-isolation, contract, replay, e2e or eval changes: the task adds no table, no
route and no model call.

Flake guard: wait for conditions (`pg_stat_activity`, events), never fixed sleeps, before the
freeze. Hard stops on every scenario. The assertion is 5.0 s against a 4.5 s worst case. Run the
integration file three times in a row and record all three sets of numbers in the Build log.

### Review panel

One round, all in parallel (`docs/process/workflow.md`, "The review panel").

- `reviewer`: the brief is met, the cancellation semantics of the nested timeouts are right, the
  scope stays inside the allowed paths, and the simplest design was taken.
- `security-reviewer`: tagged `security`. A connection checked back in mid-transaction would
  carry one user's `role` and claims into another user's request (tenant isolation, invariants 2
  and 3). The classification must stay narrow so a bug is not hidden as a 503 (ADR-017's
  fail-closed signal). No SQL or parameters in the logs.
- `qa-reviewer`: tagged `security`. Real-network timing tests: do they bite on `main`, are they
  free of flakes on CI, do they have hard stops, and is every unhappy path (external cancel, the
  route's own `TimeoutError`, commit, pre-ping) covered at the right layer.

### Risks and invariants at stake

- **Invariants 2 and 3 (tenant isolation) and ADR-017.** The context is transaction-local. A
  connection returned to the pool before its transaction ended would run the next request inside
  the old one, as the old user. The design relies on SQLAlchemy invalidating a connection
  interrupted by a cancellation. Criterion 12 proves it with a pool of one. Do not add a shielded
  rollback or anything else that keeps the connection.
- **Fail-closed classification (ADR-017, T030).** Mapping every `TimeoutError` to 503 would make
  a provider timeout or a bug read as "database unavailable". Hence the typed exception and the
  `expired()` check (criteria 2 and 6).
- **Ambiguous commit.** A deadline that fires during the commit gives 503 while the server may
  still commit. The frozen proxy can deliver the held `COMMIT` after `thaw()`, just as a real
  network can deliver a retransmission later. A 503 never claims success, so invariant 8 holds.
  But a client retry of a non-idempotent mutation (`POST /v1/businesses` has no idempotency key
  yet) can create a duplicate. T030's lost-connection-during-commit case already has this
  problem; it is documented here, not fixed (follow-up row).
- **Orphaned server backend.** After the client closes on a silent network, the backend runs its
  statement up to the 8 s `statement_timeout`, then sits in an aborted transaction, holding its
  locks until the server notices the client is gone (server-side keepalive, about 2 h by default).
  Nothing in this task makes it worse than today's keepalive path. Follow-up row:
  `idle_in_transaction_session_timeout` in the context statement.
- **Driver behaviour dependency.** The second stage relies on psycopg 3.3's documented
  "interrupted again, close the connection" path (#1435). Criteria 9 to 11 pin it. A psycopg
  upgrade that changes it fails those tests, which is the intended alarm.
- **Cancellation across `yield`.** It is sound only while the scope is entered and exited in one
  task (FastAPI does this; PEP 789 describes the hazard). Say so in the docstring.
- **Legitimate long work in a user transaction** is now cut at 4 s, a new product limit for any
  later route. It matches the API rules ("request handlers stay fast"). Say so in the docstring.
- **Timing flakiness on CI.** The margin is 0.5 s. See design point 6 for the fallback (lower the
  cleanup value, never loosen the assertion).
- **No hard-coded user strings** (the web maps the error code), and the existing envelope text is
  reused.

### Read first

- `CLAUDE.md`; `docs/architecture/overview.md` §6 (invariants 2, 3, 8); `docs/process/testing.md`.
- `tasks/T030-identity-resilience.md`: Out of scope "A wall-clock deadline", Open question 2, the
  outage criteria and the silent-listener tests.
- `tasks/T008-businesses.md`: criteria 17 and 18 (the statement timeout).
  `tasks/T044-session-user-check.md`: the connect-time guard that runs inside the bound.
- `docs/decisions/ADR-017-rls-app-role-and-transaction-auth-context.md` (Decision 2: the
  transaction-local context and the statement timeout).
- `docs/references/rls-from-fastapi.md` (line 44: a cancelled statement drops the connection;
  line 55: `statement_timeout`); `docs/references/python-api-stack.md` (SQLAlchemy asyncio).
- Code: `apps/api/src/aibos_api/core/db.py`, `core/health.py` (the 4 s own-task pattern and its
  comment on the driver's 10 s cleanup), `modules/identity/service.py`, `_auth_context.py`,
  `router.py`.
- Tests to model on: `apps/api/tests/test_identity_database_outage.py` (silent listener, fake
  session, the 503 body), `tests/integration/test_database.py` (`run_bounded`, the frozen-proxy
  health test), `tests/integration/test_identity.py` (`with_probes`, waiting on
  `pg_stat_activity` before acting), `tests/integration/test_user_statement_timeout.py`
  (`one_connection`, log assertions), `tests/integration/conftest.py` (`FreezableProxy`,
  `settings_via`).
- Library source to read rather than recall: psycopg 3.3.9 `psycopg/connection_async.py`
  (`wait`, `cancel_safe`, `_try_cancel`); SQLAlchemy 2.1.9 `engine/base.py`
  (`_handle_dbapi_exception`) and `util/concurrency.py` (`is_exit_exception`); FastAPI 0.165
  `fastapi/routing.py` (the exit stacks), all in the workspace `.venv`.

### Open questions

Work can start around all of them. None is a product question for the owner.

1. **For the orchestrator: docs outside the allowed paths.** These describe the old behaviour and
   need a line. May this pull request edit them, or should they go in a docs follow-up?
   - `apps/api/README.md`, the "Timeouts" bullet (about lines 79 to 86), which says the OS
     notices a dead peer through TCP keepalive: add the 4 s user-transaction deadline, the two
     stages, and that the connection is discarded.
   - `apps/api/README.md`, the "Every user transaction has a statement timeout (T008)" paragraph
     (about line 121): add that the client deadline is shorter, and that the statement timeout is
     the server-side backstop.
   - `docs/references/rls-from-fastapi.md` line 44: add psycopg 3.3's measured cancel behaviour
     (a cancel request with a 5 s timeout plus 5 s of waiting; a second interruption closes the
     connection at once).

   `docs/architecture/overview.md` and ADR-017 need no change. No ADR is needed: the decision is
   easy to reverse (one helper, two constants).
2. **For the orchestrator: no edit to `tests/integration/conftest.py`.** The brief reuses
   `FreezableProxy` as it is. If the builder finds it cannot express a scenario (for example
   freezing only one direction), it writes a small proxy inside the new test file instead of
   editing `conftest.py`.
3. **For the orchestrator: the layer for "not reused after expiry".** The brief places it at
   integration (criterion 12), with the reason given in the Test plan. Confirm, or name the unit
   test you want.

### Proposed follow-up rows (for the Outcome draft)

- **Orphaned backend after a client deadline** (`security`; depends on T036): set
  `idle_in_transaction_session_timeout` transaction-locally in the context statement (or decide
  another server-side bound), so a backend whose client gave up releases its locks. Before M4.
- **Ambiguous commit on a 503** (`security`; depends on T036, T010): `POST /v1/businesses` and
  later mutations take an idempotency key (`.claude/rules/api.md`), so a retry after a 503 during
  the commit creates nothing twice. Check whether an existing row already covers this before
  adding one.
- **Optional: `/health` on the shared helper** (no tag): replace health's own-task pattern with
  `transaction_deadline`, if review finds the two-stage helper sound.

### Orchestrator answers (take effect with the owner's yes)

- Q1: fix both docs in this pull request (`apps/api/README.md` Timeouts bullet and T008 paragraph; `docs/references/rls-from-fastapi.md` line 44). These two files become allowed paths once approved.
- Q2: follow-ups go in the Outcome draft as proposed rows.
- Q3: "not reused after expiry" tested at the integration layer (criterion 12) is accepted.

### Owner approval

Needed? yes (`security` tag) · Given on: 2026-11-29, relayed by the Lane B orchestrator ("Approve T036 (Recommended)": build as briefed, both stale docs fixed in this PR, the 503-at-commit ambiguity becomes follow-up rows). Q1–Q3 answers above are in effect.

---

## Build log — written by `builder`

### What was built

- `core/db.py`: `TransactionDeadlineExceeded` (a `RuntimeError`, not an `OSError` or `TimeoutError`),
  `DEADLINE_CLEANUP_SECONDS = 0.25` (the gap between interruptions), `transaction_deadline(seconds,
  cleanup_seconds=None)` (first built as two nested `asyncio.timeout`s; replaced in the fix pass, see below),
  `is_database_unavailable` extended with the typed error. Module docstring updated.
- `modules/identity/service.py`: `USER_TRANSACTION_DEADLINE_SECONDS = 4.0`; `user_session_scope` runs inside
  `transaction_deadline`; `user_session_scope` and `get_user_session` docstrings fixed (limits stated:
  one task, long work, ambiguous commit). `get_user_session` needed no new branch.
- `modules/identity/_auth_context.py`: comment only (statement timeout is the server-side backstop).
- Unit tests: `apps/api/tests/test_user_transaction_deadline.py` (new: criteria 1, 3 to 7), classifier row in
  `test_db.py` (criterion 2), `POOLED_LIMIT_SECONDS` 8 to 5 in `test_identity_database_outage.py` (criterion 8).
- Integration: `tests/integration/test_user_transaction_deadline.py` (new: criteria 9 to 13, 15).
- Docs (Q1, allowed by the orchestrator): `apps/api/README.md` (new "Every user transaction has a deadline"
  bullet, Timeouts keepalive sentence, T008 paragraph), `docs/references/rls-from-fastapi.md` line 44.

### Fix pass (review panel round 1)

**R1 / S1 / Q2: option (a), keep interrupting until the block exits.** The two nested `asyncio.timeout`s
(4.0 s and 4.5 s) gave 14.5 s when the first cancel landed in a wait that is not the database: the rollback
then met the silent network, and the second cancel was the first interruption psycopg saw on it (it ran its
whole 5 s + 5 s clean-up), with no third. `transaction_deadline` is now a `call_later` timer that cancels the
task at `seconds` and every `DEADLINE_CLEANUP_SECONDS` (0.25 s) after, until the block exits. It counts its own
cancellations, gives them back with `Task.uncancel()` and only then decides: a `CancelledError` becomes
`TransactionDeadlineExceeded` when it sent at least one and no cancellation request from outside remains.
Worst case 4.0 + 2 * 0.25 = 4.5 s (statement path: 4.25 s). The gap went from 0.5 to 0.25 s so that three
interruptions still fit under 5 s; the unit test asserts `deadline + 2 * gap < 5`.
Why (a) and not (b), invalidate the connection when the deadline fires: (b) has to run inside the scope's
`except CancelledError`, before the rollback, and needs the session's connection without opening one (a
cancel during checkout has none). `AsyncSession.invalidate()` closes the session, so the `session.begin()`
context then fails on exit ("closed transaction"), which would hide the deadline behind another error;
`session.connection()` may open a connection on the silent network. That is more coupling to SQLAlchemy
internals than a timer in one helper. (a) also covers every other unwinding step (a provider client's own close),
not only the rollback. The cost: a body that unwinds slowly on a healthy network is interrupted repeatedly, and an
interruption in the middle of a rollback invalidates that connection (safe, never leaks).
Bonus: R5 is closed structurally. A `TimeoutError` the body raises itself (even after it swallowed the cancel)
stays a `TimeoutError`, because only a `CancelledError` is converted. A unit test pins it.
S4: `TransactionDeadlineExceeded.interruptions` and a log field `interruptions` (1: the first was enough; 2 or
more: a wait did not let go; 3 or more: the outside-a-statement path on a silent network).

**R2.** The docstrings (`service.py`, `core/db.py`) and the README now say what happens: inside a driver wait the
connection is invalidated and never checked in; outside the database on a healthy network the transaction is rolled
back and the same connection goes back clean (a test pins it).

**Q1.** The pool-of-one tests now watch the pool's own events (`checkout`, `checkin`, `invalidate` on the
engine's pool, class `OneConnection`). Criterion 12 asserts the expired connection was invalidated and not checked
in; a new test, stage 1 alone on a HEALTHY network (`pg_sleep(6)`, pool of one), asserts the same plus a different
backend pid afterwards. Mutant run: a pytest plugin (`-p t036_mutant`, kept in the scratchpad, not in the repo) that
sets `sqlalchemy.util.is_exit_exception = lambda e: False` before the tests: `PYTHONPATH=<scratchpad> uv run
--locked --all-packages pytest -p t036_mutant tests/integration/test_user_transaction_deadline.py`. Result: six of
eight tests red, including both pool-of-one tests on their own assertion ("invalidated False", same backend pid
715806 -> 715806); the plain fix is green (8 passed).

**S3.** New test, expiry outside a statement on a healthy network, pool of one: the same backend is handed out
again (pid 726719 -> 726719), with `current_user = aibos_api`, empty claims, `statement_timeout = 0`, and user B's
request on that backend sees only B's `sub`. Pool events: not invalidated, checked in.

**Q2.** New test, `select 1`, freeze, `await asyncio.sleep(10)`: 503 in 4.50 s from the freeze, checked out 0, the
connection invalidated, a new pid after the thaw, log `interruptions >= 3`, under a hard stop. Red on the previous
HEAD (`18d4510`): 14.51 s, `assert 14.51 < 5.0` (run by putting the two source files back to HEAD with
`git checkout HEAD -- ...`, then restoring them from a copy).

**R3.** Unit test: an outside `task.cancel()` after the deadline fired, while the body is cleaning up, comes out
as `CancelledError` (and `task.cancelled()`). It already passed on the old code: it pins existing behaviour, as the
reviewer said.

**R4 / Q6.** The helper timing assertions are `deadline <= elapsed < 5.0` plus flags (the body saw one interruption /
two / three), not 0.1 s of slack.

**Q3.** The unit route test is parametrized (statement, not-a-statement, commit) with a fake whose `begin()` exit and
`execute` wait like the driver (first interruption swallowed, second ends it), runs under a hard stop (8 s thread
join) and asserts how many interruptions the fake saw. Mutant: `user_session_scope` with the deadline inside
`session_scope` turns the `not-a-statement` and `commit` cases red (run once by editing `service.py`, restored from a
copy). `not-a-statement` and `commit` also hit the hard stop on the previous HEAD.

**Q4.** Kept the 0.3 s settle; the comment in the test says why it can only cause a false red: a pump thread that
holds longer than the settle forwards the COMMIT and its answer, the response is 200, and `assert_unavailable`
fails. A 200 can only mean the network was not silent, never that a bound was missed.

**Q5.** Criterion 9 warms the token keys with one `GET /v1/me` before it starts the clock; the number printed and
asserted (< 5.0 s) is from the request start of the probe, not loosened.

**S2 / Q9.** Fixed inside `core/db.py`, not `core/logs.py`: `CancelFailureFilter` on the `psycopg` logger, installed
once by `create_engine`, keeps only `query cancellation failed` when psycopg's cancel request cannot connect (the
libpq text after it names the host and port). Unit test with `caplog`; `assert_clean_log` now also forbids
`127.0.0.1` and `port <proxy port>` in stdout and stderr. The other psycopg cancel warnings hold no host and are
unchanged. A general rule in `core/logs.py` (a filter for any third-party logger that carries a host) stays a
possible follow-up.

**Q7.** Bite check on pre-change code (`identity/service.py` from `aa285eb`): four of the five original integration
tests fail at the 25 s hard stop; criterion 13 fails fast on `assert 200 == 503` after about 6 s (on a healthy network
the old code waits for the 6 s statement to finish). The first Build log said all five hit the hard stop; that was
wrong.

### Measured timings after the fix pass (real constants: 4.0 s deadline, 0.25 s gap; assertion under 5.0 s)

Three runs of the integration file in a row, 8 passed each time (34.5 to 34.7 s per run):

| Scenario | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| 9 silent mid-statement, from request start (keys warm) | 4.26 s | 4.26 s | 4.26 s |
| 9 same, from the freeze | 4.21 s | 4.21 s | 4.21 s |
| 10 silent pooled connection (pre-ping) | 4.25 s | 4.26 s | 4.25 s |
| 11 silent at commit, from the freeze | 4.25 s | 4.25 s | 4.25 s |
| 12 not reused: 503 time | 4.25 s | 4.25 s | 4.26 s |
| 12 checked out after / invalidated / pid | 0 / yes / 726090 to 726603 | 0 / yes / 729064 to 729673 | 0 / yes / 731928 to 732426 |
| Q1 healthy, pool of one: invalidated / pid | yes / 726612 to 726705 | yes / 729682 to 730296 | yes / 732435 to 733033 |
| Q2 expiry outside a statement, silent, from the freeze | 4.50 s | 4.50 s | 4.50 s |
| S3 expiry outside a statement, healthy: pid, user, claims, timeout | 726719 same, aibos_api, empty, 0 | 730831 same | 733229 same |
| 13 healthy network, 6 s statement: 503 | 4.02 s | 4.02 s | 4.02 s |
| 13 statement gone after the answer | 0.05 s | 0.05 s | 0.05 s |

Unit, scaled constants (0.3 s deadline, 0.2 s gap, limit 1.5 s): statement 0.51 s, outside a statement 0.70 s,
commit 0.51 s. Criterion 8: slowest of 20 callers on a silent listener 4.01 s (limit 5 s).

### Decisions and deviations from the brief

- Criterion 9 uses `pg_sleep(3)`, not 2: the freeze comes after a `docker exec` poll of `pg_stat_activity` (up to
  a few hundred ms), and a statement that ends before the freeze would give a 200. Criterion 13 keeps 6 s; its
  "gone" check waits at most 1.0 s (stricter than the brief's 2 s): a 6 s statement that was not cancelled would
  end 2 s after the answer, so a 2 s window could not tell.
- Criterion 11 needs a 0.3 s settle after `proxy.freeze()` (`PROXY_SETTLE_SECONDS`). `FreezableProxy._pump` checks
  its flag once per pass of a 0.1 s `select`, so a chunk that arrives during that wait is still forwarded; the
  COMMIT and its answer went straight through (200). Not edited (conftest is off limits); noted for the owner of
  conftest. Criteria 9, 10 and 12 are not affected (the first byte after the freeze arrives seconds later).
- The pool-of-one tests build their own engine (`OneConnection`: as `one_connection`, plus `pool_pre_ping`,
  `pool_timeout`, `connect_timeout` like `create_engine`, and pool event listeners) and swap it into
  `app.state.session_factory` after the lifespan starts; they dispose it through `client.portal.call`.
- The helper's gap argument is `None` by default and read from the module constant at call time, so unit tests
  patch `db.DEADLINE_CLEANUP_SECONDS`; the unit route test (7) uses scaled values (0.3 s + 0.2 s, bound 1.5 s);
  the real constants are measured only on the real network.
- Criterion 1's third check (deadline not shorter than `/health`'s 4 s) is kept: it ties the two bounds together.
- `asyncio.TimeoutError` is the same class as `TimeoutError` on Python 3.12 (ruff UP041), so no separate classifier
  row for it; the bare `TimeoutError` row covers it.
- `tests/integration` output: `FreezableProxy._pump` raises `ValueError: file descriptor cannot be a negative
  integer` in a daemon thread when `stop()` closes sockets under a pump (pytest warning, in criterion 12's teardown
  and in older tests too). Pre-existing, not changed.
- No new dependency, no new stage, no role or grant, no rows written. `packages/api-contracts` unchanged.

### `make verify` output

Run after the fix pass from this worktree, Node 24, `CI` unset, stack up:

```
== lint ==  All checks passed! / 85 files already formatted / eslint / prettier
== typecheck ==  mypy and tsc: pass
== imports ==  pass
== test ==  777 passed, 1 warning in 63.76s (pytest); vitest: api-contracts 5, ui 12, web 699 passed
== secrets-guard ==, == secrets ==  pass
== integration ==  548 passed, 1 skipped, 2 warnings in 115.55s (0:01:55)
== tenant-isolation ==  109 passed, 1 warning in 20.14s
== contract-check ==  pass
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==  pass
RESULT: pass
```

The new integration file adds about 35 s to the integration stage (the first build: 771 unit, 545 integration, 23 s).

### Not done / open questions

- Nothing from the brief or the fix pass is left undone. Not pushed, not merged, board and handoff untouched.
- Follow-ups for the Outcome draft:
  - orphaned backend after a client deadline (`idle_in_transaction_session_timeout`, `security`, before M4);
  - ambiguous commit on a 503: idempotency key for `POST /v1/businesses` (`security`; check for an existing row)
    (S6: a "try again" after a 503 during the commit can create a second business for the same owner, within one
    tenant);
  - S5, connection churn: a user who can make a statement run over 4 s now costs one cancel connection plus one
    discarded pooled connection and a fresh connect per request; before this task the 8 s 57014 kept the
    connection. No rate limit on user routes yet. Options: a statement timeout under the deadline (for example 3 s,
    as the brief's rejected alternative) or a per-user rate limit (`security`, when the first route with a
    user-controlled slow query lands);
  - Q8, a concurrent real-network case (one stuck request next to a healthy one on another pooled connection);
    nice-to-have, an expiry on one connection is isolated by construction;
  - optional `/health` on `transaction_deadline` (no tag): health's own-task pattern could use the helper, now that it
    interrupts until the block exits;
  - a general log rule in `core/logs.py` for a third-party logger that carries a host (`core/logs.py` is outside this
    task's paths; the psycopg cancel warning itself is handled in `core/db.py`);
  - for conftest's owner: `FreezableProxy` forwards one chunk after `freeze()` (see Decisions), so a "frozen and
    quiescent" signal would remove the 0.3 s settle.
- Disputed: nothing. Q3's hint that a `wait_for` hard stop would do: a thread join is used, as in the integration file.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Reviewed `git diff origin/main...HEAD` at `18d4510`. While I worked, another session left a short-lived
uncommitted edit in this worktree's `identity/service.py`, which moved the deadline inside `session_scope`. Two of my
early probe runs hung for about 50 s because of it. Every number below comes from an exported copy of HEAD's
`apps/api/src` (`git archive HEAD`, put first on `PYTHONPATH`). Scratch probes (read-only: `select`, `pg_sleep`, no
rows, no roles) are `/private/tmp/claude-501/-Users-giladmeidan-ai-recepcionist--claude-worktrees-t036-txn-deadline-a08984/b16aa9cb-a9be-464e-952e-f5fb784b8b71/scratchpad/probe/gap.py`
and `.../scratchpad/probe/reuse.py`. They call HEAD's `user_session_scope` through `conftest.FreezableProxy`.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `apps/api/src/aibos_api/core/db.py:222-260` (two stages, both timed from the start of the block); `apps/api/README.md:98` ("The worst case is 4.5 s"); `core/db.py:225` docstring ("End the block within `seconds` plus `cleanup_seconds`") | **The 4.5 s bound holds only when stage 1 lands inside a driver wait.** If stage 1 cancels a non-database await in the route body (a provider call, `asyncio.sleep`, any other await), the body unwinds and `session.begin().__aexit__` sends `ROLLBACK`. On a silent network that `ROLLBACK` hangs. Stage 2 at 4.5 s is then the **first** interruption psycopg sees on that wait, so it runs its whole clean-up (cancel request 5 s, then a 5 s wait), and no third interruption comes. The result is 14.5 s, the same as the one-timeout design the brief rejected. The docstring and README promise "the whole transaction" within 4.5 s, and the brief's Goal says "every user transaction". The design's two stages assume the first cancel always reaches the driver. No route in the code today awaits non-database work inside `UserSessionDep`, so this is latent. It is the first thing a later route will hit, and the brief already proposes reusing the helper for `/health`. Fix direction: either keep interrupting until the block exits (re-arm a cancel every `cleanup` after stage 2, with the `uncancel` bookkeeping), or invalidate the session's connection instead of rolling back when the deadline fired. Or, at minimum, state the limit exactly in the docstring and README and add a test that pins whatever is chosen. Same root cause as security S1. | `PYTHONPATH=<head>/apps/api/src .venv/bin/python scratchpad/probe/gap.py nondb` (body: `select 1`, `proxy.freeze()`, `await asyncio.sleep(30)`) → `TransactionDeadlineExceeded after 14.51 s` twice, with psycopg logging `cancellation timeout expired` at about +5 s and `query not terminated after cancellation` at about +10 s. Control `gap.py late_stmt` (stage 1 lands in a statement) → `4.50 s` four times out of four. | fixed in 494c961 (option a: interrupt every 0.25 s until the block exits) |
| R2 | minor | `apps/api/src/aibos_api/modules/identity/service.py:109-110` ("the connection it held is discarded, never reused"); `apps/api/README.md:98-100` | **The docstring claims more than the code does.** The connection is discarded only when the cancel lands inside a driver call. When stage 1 lands outside a statement on a healthy network, SQLAlchemy rolls back and checks the **same** backend back into the pool. That is safe, because the `role`, the claims and `statement_timeout` are transaction-local and the rollback clears them. But the docstring tells the next reader that reuse cannot happen, and isolation rests on the rollback, not on a discard. Correct both texts. Security S3 asks for the test that pins this path. | `scratchpad/probe/reuse.py` (pool of one, `select pg_backend_pid()`, then `await asyncio.sleep(10)` in the body, no freeze) → `raised TransactionDeadlineExceeded`, `pid before 688366 after (688366, 'aibos_api', '')`: the same backend is reused, with the context cleared. | fixed in 494c961 (service.py, core/db.py, README) |
| R3 | minor | `apps/api/tests/test_user_transaction_deadline.py` (criterion 6 cases) | **One unhappy path that criterion 6 names is untested.** "A cancellation from outside the task comes out as `CancelledError`" is tested only before any deadline has expired (`transaction_deadline(5, 1)`, cancelled at 50 ms). The case that needs the `uncancel` counting is a client disconnect or shutdown that arrives **during stage 1's clean-up**, after `inner` has expired. Reading Python 3.12's `Timeout.__aexit__` and the helper, it comes out as `CancelledError` (inner's `uncancel()` returns 1, so there is no conversion; outer never expired), which is correct. Nothing pins it, though, so a later "simplification" of the `except TimeoutError` branch could turn a client disconnect into a 503 without any test failing. Add a case where the body swallows the first cancel, keeps awaiting, and `task.cancel()` arrives from another task before `seconds + cleanup`; assert `CancelledError` and `task.cancelled()`. | Not failing today: a missing test, from reading the code. | fixed in 494c961 (unit test added; it already passed, it pins existing behaviour) |
| R4 | minor | `apps/api/tests/test_user_transaction_deadline.py:122` | **A timing assertion that can flake on a loaded CI runner.** `assert DEADLINE <= elapsed < DEADLINE + CLEANUP` leaves 0.1 s for the event loop to wake and unwind after the 0.2 s timer. The other helper tests allow 0.5 s of slack (line 146). A CI pause of more than 100 ms fails this test even when the code is right. Either loosen the upper bound (the test's point is "stage 1 was enough": assert the body never saw a second cancel), or scale the values up. | A CPU-starved run, for example `stress`, or a parallel `make verify` on a 2-core runner. I have not reproduced it locally: it passed in my run. | fixed in 494c961 |
| R5 | note | `apps/api/src/aibos_api/core/db.py:258` | **A body's own `TimeoutError` can be read as a deadline.** `inner.expired() or outer.expired()` counts a body's own `TimeoutError` as a deadline if stage 1 already fired and the body swallowed that cancel. This is a narrow corner with no route today. Recorded so nobody relies on "only a deadline this block caused" literally. It overlaps security S4. | From reading the code. | fixed in 494c961 (structural: only a CancelledError is converted; unit test) |

What I checked and found sound:

- **Criteria 1 to 8:** each one maps to a unit test that would fail if the behaviour broke.
  - Constants: the sum is under 5, the deadline is under the 8 s statement timeout and not under `/health`'s 4 s.
  - Classifier: the `TransactionDeadlineExceeded` row. The existing `TimeoutError` and `OSError` rows are still `False`. It is not an `OSError` subclass.
  - The helper: untouched result and own exception; stage 1 alone; stage 2 reaching the clean-up; `cancelling() == 0`; not chained; the body's own `TimeoutError`; an external cancel; a shorter outer timeout.
  - The FastAPI route: exact body, scaled bound, `cancelled_twice`, a single log line naming the class, no sentinels.
  - `POOLED_LIMIT_SECONDS = 5`, and the slowest of the 20 is printed.
  - My run of `test_user_transaction_deadline.py`, `test_db.py` and `test_identity_database_outage.py` against HEAD: **84 passed** in 15.0 s.
- **Criteria 9 to 13 and 15:** these are in the new integration file.
  - It waits on `pg_stat_activity` and events, not fixed sleeps, except the documented 0.3 s proxy settle.
  - It has hard stops.
  - Criterion 12 uses a pool of one, checks `checkedout() == 0`, a new pid and `/v1/me` 200.
  - Criterion 13's "gone" window is 1 s, which is tighter than the brief's 2 s and properly so.
  - My run against HEAD: **5 passed** in 22.97 s, mid-statement 4.53 s from the request and 4.48 s from the freeze.
  - The `ValueError: file descriptor cannot be a negative integer` warning comes from `FreezableProxy` and was already there before this task.
- **Order of the two context managers in `user_session_scope`:** the deadline is outermost, so the commit and rollback are inside it.
  - The transient reorder described above hung for about 50 s in my probe, so the order matters.
  - Criterion 11 (silent at commit) would catch a reorder at the hard stop.
- **Cancellation semantics on Python 3.12:** I traced both stages through `Timeout.__aexit__`.
  - Stage 1 alone: inner converts the cancel.
  - Stage 2: inner sees `uncancel() == 1` and passes the cancel through, then outer converts it.
  - An external cancel and a shorter enclosing timeout both pass through.
- **psycopg 3.3.9 `AsyncConnection.wait`:** a second interruption calls `finish()` and re-raises. A successful server cancel swallows `QueryCanceled` and re-raises the original cancel, which is why criterion 13 logs `TransactionDeadlineExceeded` and not `QueryCanceled`.
- **SQLAlchemy 2.1.9:** an exit exception invalidates the connection on the statement, commit and pre-ping paths (`_checkin_failed` invalidates). `AsyncSession.__aexit__` runs `close()` shielded, but after the unshielded rollback, so it does no network work on an invalidated connection.
- **Scope:** `git diff --name-only origin/main...HEAD` lists only the allowed paths, plus the two docs Q1 allowed.
  - No change to `pyproject.toml`, `uv.lock`, `Makefile` or `packages/api-contracts`.
  - No new dependency, environment variable, role or grant.
  - No edits to other modules' tables.
- **Logs:** our code logs only class names. The message is `transaction deadline of 4 s exceeded`, raised `from None`. Security S2 covers psycopg's own warning, which carries the host.
- **Not run by me:** `make verify` (the verifier's stage), and the bite check against `main`.

Verdict: **changes needed**. R1 is a gap in the bound the task exists to provide: the docstring, the README and the brief's Goal all promise more than the code delivers. Either fix it, or have the orchestrator explicitly accept it as a documented limit with a follow-up row. R2 to R4 are small fixes. No blocker: no invariant is breached, and I found no path that returns a connection to the pool with a user's context still set.

### Security — security-reviewer

Reviewed `git diff origin/main...HEAD` at `18d4510`. I ran it against an exported copy of HEAD's
`apps/api/src` because the worktree had an uncommitted edit to `identity/service.py` that I did
not make: it moves `transaction_deadline` inside `session_scope`. I did not touch that edit.
Scratch probe: `/private/tmp/claude-501/-Users-giladmeidan-ai-recepcionist--claude-worktrees-t036-txn-deadline-a08984/b16aa9cb-a9be-464e-952e-f5fb784b8b71/scratchpad/scripts/probe.py`.
It uses the real stack through its own freezable proxy, a pool of one, HEAD's `user_session_scope`
and random user ids. It reads only `current_setting`, and it writes no rows and creates no roles.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `apps/api/src/aibos_api/core/db.py:254-258` | **The bound breaks (14.5 s, not 4.5 s) when stage 1 fires outside a statement.** If stage 1 lands while the route awaits something that is not the database, the rollback in `session.begin().__aexit__` is the first database await to meet a silent network. Stage 2 is then the first interruption psycopg sees on that `ROLLBACK`. psycopg does its full cancel (5 s) and wait (5 s), and nothing interrupts it again. The connection is invalidated (new pid afterwards), so nothing leaks. This is availability only: the web's "503 within 5 s" contract fails. No route today awaits non-database work inside `UserSessionDep`, so nothing reaches it yet. | `probe.py <worktree> nondb_silent`: body `select 1`, freeze, `await asyncio.sleep(10)` → `TransactionDeadlineExceeded after 14.5 s`, psycopg logs `cancellation timeout expired` and `query not terminated after cancellation`, `checkedout: 0`, new pid after thaw. | fixed in 494c961 |
| S2 | minor | `apps/api/src/aibos_api/core/db.py:254` (path that triggers it), `core/logs.py` (root handler) | **A deadline path puts the database host and port in the JSON logs.** Every expiry during an active statement makes psycopg send a cancel request on a new connection. If that connection is refused or fails fast (for example, the existing flow is silent but the port rejects new connections), psycopg logs `query cancellation failed: <libpq message>` at WARNING. The root JSON handler prints it. The brief forbids the host in logs. No user, password or SQL appears. `/health`'s cancel already has this path; T036 adds it to every user route. | `probe.py <worktree> refuse_cancel` (freeze plus close the proxy listener during `pg_sleep(3)`) → `{"logger": "psycopg", "message": "query cancellation failed: cancellation failed: connection to server at \"127.0.0.1\", port 51059 failed: ... Connection refused"}`, `host in logs: True port in logs: True`. Criterion 15's `assert_clean_log` checks for the password and `postgresql://`, not the host, so it cannot catch this. | fixed in 494c961 (filter in core/db.py, unit test, host and port forbidden in the integration log check; core/logs.py untouched) |
| S3 | minor | `tests/integration/test_user_transaction_deadline.py` (missing case) | **Test gap on the one path where a connection that hit the deadline is reused.** Every integration case expires inside a statement, so the connection is invalidated (criterion 12: new pid). When stage 1 fires outside a statement on a healthy network, SQLAlchemy rolls back and checks the **same** backend back in. Here "no cross-tenant leak" rests on that rollback undoing the transaction-local `role`, claims and `statement_timeout`. I checked it and it holds, but nothing pins it. Fix direction: add an integration case that pins it (pool of one: expiry in `asyncio.sleep`, then the same pid with `current_user = aibos_api` and empty claims, then user B sees only B's `sub`). | `probe.py <worktree> nondb_healthy` → `A raised TransactionDeadlineExceeded 4.01`, `checkedout: 0`, then `after, no ctx: (664380, 'aibos_api', '', '', '0')` on the same pid 664380, and user B gets only B's `sub`. Safe today. Only a test would catch a regression, for example a later `reset_on_return=None` or a shielded "rescue". | fixed in 494c961 (integration test, healthy network, pool of one) |
| S4 | note | `apps/api/src/aibos_api/core/db.py:257-258`, `modules/identity/service.py:215` | **Any expiry reads as "database unavailable".** Every expiry becomes `TransactionDeadlineExceeded`, which is 503 `database_unavailable`: slow non-database work, a hung app-level lock or await (a bug), or the body's own `TimeoutError` raised after it swallowed stage 1's cancellation (`inner.expired()` is then True). The log line cannot tell these apart from a silent database. The classification itself stays narrow: a bare `TimeoutError`, `OSError`, an external cancel and a shorter outer timeout pass through (unit tests and my reading of 3.12 `Timeout.__aexit__` agree). Fix direction: optional log field (`stage: 1/2`, or whether the session's connection was invalidated) so a bug is visible. | Reasoning and the unit tests. Not exploitable. | fixed in 494c961 (log field `interruptions`) |
| S5 | note | `modules/identity/service.py:119-124`, `_auth_context.py` | **Connection churn on slow statements.** An authenticated user who can make a statement run over 4 s on a healthy network now costs one cancel connection plus one discarded pooled connection and a fresh connect (with the T044 role check) per request. Before this change, the 8 s 57014 kept the connection. There is no rate limit on user routes yet. The brief's alternative (statement timeout below the deadline, for example 3 s) avoids the churn. | Criterion 13's numbers show the cancel and the discard. Not exploitable with today's routes (none has a user-controlled slow query). | not fixed: follow-up row in the Build log (statement timeout under the deadline, or a rate limit) |
| S6 | note | `modules/identity/service.py:119-124` | **Ambiguous commit and orphaned backend, as briefed.** A 503 at commit can still commit server-side (the held `COMMIT` is delivered on thaw). `POST /v1/businesses` has no idempotency key, so a "try again" after a 4.5 s 503 can create a second business for the same owner. That is within one tenant, not cross-tenant. Make sure both proposed follow-up rows (idempotency key; `idle_in_transaction_session_timeout`) are filed. | Brief, Risks. | not fixed: follow-up rows in the Build log (idempotency key, `idle_in_transaction_session_timeout`) |

**What I checked and found sound, with evidence:**
- **A connection never returns to the pool with a user's role or claims set.** I traced every path in SQLAlchemy 2.1.9 and psycopg 3.3.9:
  - A cancel during a statement, pre-ping, the context statement, commit or rollback: `_handle_dbapi_exception` treats it as `is_exit_exception`, which sets `_is_disconnect` and invalidates.
  - psycopg's `wait` always re-raises the interruption, and `finish()`es on the second one.
  - A failure in the pool's reset on return: `_finalize_fairy` calls `_checkin_failed`, which invalidates.
  - A normal check-in either rolled back first (`transaction_was_reset`) or runs rollback-on-return.
  - `AsyncSession.__aexit__` runs `close()` through `_run_to_completion` (shielded). It runs after the transaction's own (unshielded) commit or rollback, so it does no network work on an invalidated connection, and the request does not return before the check-in.
  - The real-network results agree: criterion 12 (new pid, `checkedout() == 0`) and S3's probe (same pid, clean state).
- **Route code that swallows the cancellation.** If a statement was interrupted, the connection is already invalidated. The next use or the commit raises `PendingRollbackError` (a 500, fail-closed) and does not silently reconnect without the context. If the cancel landed outside a statement, the route keeps its own transaction on its own connection: the bound is lost, but nothing leaks. `TransactionDeadlineExceeded` is raised in the dependency's teardown, so route code cannot catch it.
- **Cancellation across the `yield`.** In FastAPI 0.165, the function-scope `AsyncExitStack` and the endpoint run in one coroutine (`routing.py:159,196`). `RequestContextMiddleware` is plain ASGI, not `BaseHTTPMiddleware`. The only callers are `UserSessionDep` routes in `identity/router.py`.
- **Logs from our code.** `get_user_session` logs class names only. The exception message is `transaction deadline of 4 s exceeded` and is raised `from None`. `hide_parameters=True` is unchanged.
- **Tests at HEAD (exported copy).** `test_user_transaction_deadline.py`, `test_db.py` and `test_identity_database_outage.py`: 84 passed. `tests/integration/test_user_transaction_deadline.py`: 5 passed in 22.8 s (4.53 / 4.50 / 4.50 / 4.50 / 4.02 s, pid 669560 → 669820).

Verdict: **ready** from security. No blocker or major. S1 to S3 are minor: fix them in this task or file them as follow-ups. S1 is a bound problem, not a leak. S3 is the only tenant-isolation-relevant one, and it is a missing regression test, not a defect.

### Tests — qa-reviewer

Reviewed `git diff origin/main...HEAD` at `18d4510`. Source files were only touched temporarily for
mutation runs (reverted with `git checkout -- <file>`; `git status` was clean afterwards apart from this
file). If the security reviewer saw an uncommitted `identity/service.py` edit, that was mine (the
"deadline inside `session_scope`" mutant below). Two scratch test files were created in `tests/integration`
and deleted again.

| # | Severity | Where | What is missing or weak | Input that slips through | Status |
|---|---|---|---|---|---|
| Q1 | major | `tests/integration/test_user_transaction_deadline.py:301-308` (criterion 12) | **"Not reused" is not proven.** `checkedout() == 0` is also true when a connection is checked back in (it counts connections out, not discarded ones), and `pid_after != pid_before` is also true when the old connection was physically closed. Here psycopg `finish()`es the connection on the second interruption, so the next request needs a new connection whatever SQLAlchemy does. Mutant: `sqlalchemy.util.is_exit_exception = lambda e: False` (a cancellation is no longer a disconnect, so the connection is returned to the pool). Under it the test's `checked_out == 0` and `pid_after != pid_before` assertions both still pass, with `pool_pre_ping=True` and also with it off; the test goes red only on the incidental log assertion (`OperationalError` instead of `TransactionDeadlineExceeded`). | The only path where invalidation is the sole barrier is stage 1 only on a healthy network (the cancel works, the connection stays usable). No test checks that. Scratch run, pool of one, `pg_sleep(6)` route then `probe-pid`: unmutated `503 664490 -> 664493 different`; mutated `503 664517 -> 664517 same`. Criterion 13 uses the default pool and never checks a pid, so it stays green. Add to criterion 13 (or a sixth test): a pool-of-one engine, no freeze, the 6 s statement, then `probe-pid` must give a different pid; and assert directly on the pool (`checkedin() == 0`, or an `invalidate` pool event seen once, or `DBAPIConnection.closed`), not on `checkedout()`. Overlaps S3 (security), but the claim that criterion 12 "proves" it is the gap. | fixed in 494c961 (pool events; mutant run described in the Build log) |
| Q2 | major | `tests/integration/test_user_transaction_deadline.py` (missing case) | **No test of an expiry outside a statement on a silent network.** Every real-network case expires inside a statement, pre-ping or commit, so stage 1 always lands on an await psycopg is already running. S1 (security) shows the bound is 14.5 s when stage 1 lands in non-database work and the rollback is the first database await to meet the silent socket. The brief's "unhappy path" list (commit, pre-ping, external cancel) does not name it, but criterion 11's own design (a route that waits, then commits) is one edit away from it. It is also the case the helper's docstring warns about. | Probe route: `select 1`, then the test freezes, then `await asyncio.sleep(10)`. Expect 503 in under 5 s. Today it is about 14.5 s (S1's probe). If S1 is fixed, this test is the regression guard; if S1 is accepted as a limit, the limit should be pinned by a test or a documented xfail-style assertion, not left silent. | fixed in 494c961 (new test, red on the previous HEAD at 14.51 s) |
| Q3 | minor | `apps/api/tests/test_user_transaction_deadline.py:206-278` (criterion 7) | The unit route test passes under a mutant that puts the deadline **inside** `session_scope` (so the commit/rollback is outside the bound): all 13 unit tests green. Only integration 11 caught it (red). That is acceptable under the brief's layering (`StuckSession.__aexit__` is a no-op), but the unit test cannot be cited as proof of "covers the commit". Also no hard stop: with the single-stage mutant the fake sleeps 60 s before the test fails (10 s for the helper test). Bounded, not a hang. | Mutant order swap in `identity/service.py:user_session_scope`: unit 13 passed, integration 11 and 12 red. A one-line `@pytest.mark.timeout` is not available (no plugin); a `wait_for`/thread hard stop around the client call would do. | fixed in 494c961 (parametrized route test with a hard stop; red under the reorder mutant) |
| Q4 | minor | `tests/integration/test_user_transaction_deadline.py:228-236` (criterion 11, `PROXY_SETTLE_SECONDS = 0.3`) | A fixed sleep after the freeze, against the proxy's `select(..., 0.1)` poll. Failure direction is a false **red** (COMMIT forwarded, answer 200), never a false green, so it cannot hide a bug. Margin is 3x the 0.1 s poll; a descheduled pump thread on a 2-vCPU CI runner with Docker running could exceed it. The brief's flake guard says "never fixed sleeps"; the deviation is explained in the build log and is the least bad option without editing `conftest.py` (off limits). | Heavy CI load: a pump thread held for more than 0.3 s after `freeze()`. Cheap hardening without editing `conftest.py`: have the test assert the proxy really went silent before releasing, for example by sending nothing and checking `proxy`'s upstream byte flow is idle through two `pg_stat_activity` reads, or retry the scenario once on a 200. Otherwise leave it and record the flake risk in the Outcome (the owner of `conftest.py` should add a "frozen and quiescent" signal; it is already in the build log's note). | fixed in 494c961 (documented in the test: a false red only) |
| Q5 | minor | `tests/integration/test_user_transaction_deadline.py:187` (criterion 9, `elapsed < 5.0` from request start) | The 5.0 s limit is measured from the request start, but the deadline starts after the token check. A cold app (`create_app` per test, so a new verifier fetches the keys from local Auth on its first request) adds a variable amount before the 4.0 s clock starts. Measured here: 4.53 s to 4.54 s, so 0.46 s of margin, of which about 0.04 s is overhead. A slow CI runner (key fetch, TestClient thread start, JSON log writes) can eat 0.3 s of it. The assertion is the product promise, so do not loosen it; but if it ever flakes, the cause is that overhead, not the deadline. Criteria 10 and 11 measure with warm keys / from the freeze and have more room. | Slow runner with a cold key fetch of 400 ms or more. Optional hardening: warm the keys with one `GET /v1/me` before the scenario (as criterion 10 does), so the number measures the deadline. | fixed in 494c961 (keys warmed before timing) |
| Q6 | minor | `apps/api/tests/test_user_transaction_deadline.py:100-106` | `DEADLINE <= elapsed < DEADLINE + CLEANUP` is 0.2 s to 0.3 s: a 100 ms upper margin on wall-clock time, unpinned. A GC pause or a busy CI core can push `asyncio.sleep(0.2)` past 0.3 s. A false red only. The sibling swallow test has 0.5 s of slack and is fine. Use `DEADLINE + CLEANUP + 0.2`, or assert that stage 2 did not fire (a flag set in the body's `except CancelledError` that must stay unset), which is what the assertion is really for. | Loaded runner: a loop stall over 100 ms. | fixed in 494c961 |
| Q7 | minor | `tasks/T036-txn-deadline.md` Build log, "Bite check" | The claim "all five integration tests fail at the 25 s hard stop" on pre-change code is not exact. I repeated it (`service.py` from `aa285eb`): four fail at the hard stop (25.0 s each), but criterion 13 fails fast on `assert 200 == 503` after 6.06 s, because on a healthy network the old code just waits for the 6 s statement to finish. The test still bites; the log should say so. | Re-run the bite check; read `--durations=0`. | fixed in the Build log of this pass |
| Q8 | note | `tests/integration/test_user_transaction_deadline.py` | No concurrent real-network case (one stuck request next to a healthy one on another pooled connection, or two stuck at once). Criterion 8's 20-caller unit test covers the silent listener only. Not in the brief's criteria; an expiry on one connection is isolated by construction, so this is a nice-to-have. | Not applicable today. | not fixed: follow-up row in the Build log (nice-to-have) |
| Q9 | note | `tests/integration/test_user_transaction_deadline.py:278` | `assert_clean_log` forbids the password, `postgresql://`, SQL and sentinels in stdout+stderr, but not the database host or port. S2 (security) shows psycopg's `query cancellation failed: ... connection to server at "127.0.0.1", port N failed` reaches the JSON log when the cancel connection is refused. Criterion 15 as written ("no database URL") is arguably met; if S2 is fixed, add `proxy`'s port and host to `forbidden` so it stays fixed. | Cancel connection refused during a freeze. | fixed in 494c961 (host and port forbidden in `assert_clean_log`) |

**What I checked and found sound.**
- **Coverage map.** Criteria 1, 2 -> `test_deadline_constants_*`, `test_deadline_exceeded_is_an_outage_*`, plus the classifier row in `test_db.py`. 3 to 6 -> eight helper tests (own result and own exception unchanged, blocked await, swallowed first cancel with `["first","second"]`, not chained, own `TimeoutError`, external `task.cancel()`, shorter outer timeout), each ending with `cancelling() == 0`. 7 -> the route test (exact 503 body, `cancelled_twice`, log class, no SQL/param/`pg_sleep`/traceback). 8 -> `POOLED_LIMIT_SECONDS = 5`. 9 to 13 and 15 -> the five integration tests. 14 -> the existing files, which I ran: `test_user_statement_timeout.py`, `test_identity.py`, `test_auth_context.py`: 129 passed, 1 skipped (the skip is the T052 window-flag case, not this task's).
- **The suites pass here.** Unit (`test_user_transaction_deadline.py`, `test_db.py`, `test_identity_database_outage.py`): 84 passed. Integration file: 5 passed in 23.0 s with 4.53 / 4.50 / 4.50 / 4.51 / 4.03 s, statement gone 0.07 s after the answer in 13.
- **Real network is silent, not closed.** `FreezableProxy.freeze()` stops forwarding and keeps sockets open, and new connections (psycopg's cancel request) are accepted and held. The 4.50 s figures (4.0 s + 0.5 s) show stage 2 acts; the single-stage mutant (`seconds + extra + 100`) gives 14.0 s on tests 9, 10, 11 and 12 (all red) and leaves 13 green (healthy, cancel works), and unit helper test 5 red. So stage 2 is pinned at both layers.
- **Do the tests bite on the pre-change code?** Yes: `service.py` from `aa285eb` -> 5 failed (four at the 25 s hard stop, one on `200 == 503`), 106 s total. The "deadline inside `session_scope`" mutant: integration 11 and 12 red. The 20-caller test with old `service.py`: `slowest of 20: 6.02 s`, `assert 6.02 < 5` red, so the tightened limit is a real check.
- **Hard stops.** `run_bounded` wraps every real-network scenario in a daemon thread with a 25 s join, and the inner joins (`HARD_STOP_SECONDS - 5` and `- 10`) are shorter than the outer. A broken bound costs at most 25 s per test (about 100 s for the file), under the stage's five minutes. Same pattern as `test_database.py`.
- **Shared-stack safety.** Each test makes its own proxy (fixture), its own unique sentinel, and an `aibos_api` connection with RLS on; `pg_stat_activity` filters on sentinel and `pid <> pg_backend_pid()`, so concurrent worktrees do not interfere. No rows written, no role or grant, `auth_users` reused. Criterion 12 disposes its own engine in a `finally`.
- **Gate.** `pyproject` uses `--import-mode=importlib`, so the two files that share a basename (`apps/api/tests/` and `tests/integration/`) do not collide; `make test` collects `apps/api/tests` (testpaths) and `make integration` runs `pytest tests/integration`. No `SKIP` is introduced by this task.
- **Timing margins.** The real-constant margin is 0.5 s (4.5 s against 5.0 s) and the three recorded runs show spread under 0.02 s, so the deadline itself is stable; Q5 is about the overhead outside it. The 0.3 s settle can only produce a false red (Q4). Criterion 13's 1 s "gone" window against a statement that would end 2.0 s after the answer separates "cancelled" from "ran on" with a 1 s margin each way.

Verdict: **changes needed** (no blocker). Q1 and Q2 are the two tests the brief asks for in spirit ("not reused", every unhappy path) that do not yet discriminate. Q3 to Q9 are minor or notes.

---

## Verification — written by `verifier`

Two verifier runs were stopped before they wrote anything: the first for T010's merge window, the
second because a wait loop hung on an empty output file. The checks below were run by the task
session itself, in the foreground with bounded timeouts, on **ee50e5b** (the branch with
`origin/main` 82f19c6 merged in, on the orchestrator's word, after T010's window). Node 24,
`CI` unset, the shared stack up and not restarted, nothing granted to `aibos_api`.

**Criteria 9 to 13 and 15: real silent connection** (`uv run --locked --all-packages pytest
tests/integration/test_user_transaction_deadline.py -s -v`), two runs, **8 passed** in each
(34.99 s and 34.86 s):

| Test | Run 1 | Run 2 |
|---|---|---|
| 9 silent mid-statement (keys warmed) | 503 4.27 s from request start, 4.21 s from freeze | 4.26 s / 4.22 s |
| 10 silent pooled connection (pre-ping) | 503 4.26 s | 4.26 s |
| 11 silent at commit | 503 4.25 s from freeze | 4.25 s |
| 12 not reused (pool of one, frozen) | 503 4.27 s, checked out 0, pid 841198 → 841215 | 4.26 s, pid 841294 → 841304 |
| 12b healthy network, pool of one | invalidated True, pid 841217 → 841219 | invalidated True, pid 841306 → 841315 |
| Q2 expiry outside a statement, silent | 503 4.50 s from freeze, checked out 0 | 4.50 s |
| S3 expiry outside a statement, healthy | same pid 841225, user `aibos_api`, claims `''`, `statement_timeout` 0 | same pid 841321, same clean context |
| 13 healthy network, 6 s statement | 503 4.03 s, statement gone 0.09 s after | 4.03 s, gone 0.20 s after |

Every time is under the 5.0 s limit. The only warnings are the existing `FreezableProxy._pump`
teardown thread warning (conftest, not this task) and Starlette's httpx deprecation.

**The tests fail on the old code.** `git checkout 82f19c6 -- apps/api/src/aibos_api/core/db.py
apps/api/src/aibos_api/modules/identity/service.py`, then the same file: **8 failed** in 148 s.
Five hit the 25 s hard stop: mid-statement, pre-ping, commit, not reused, and outside a
statement while silent. Three fail on their own assertions: outside a statement while healthy
(10.07 s), the healthy pool of one (6.08 s), and the slow statement (6.05 s, `200 == 503`).
Restored with `git checkout HEAD -- <files>`; `git status` is clean.

**Criteria 1 to 8, unit tests** (`pytest apps/api/tests/test_user_transaction_deadline.py
apps/api/tests/test_db.py apps/api/tests/test_identity_database_outage.py -s`): **90 passed**.
- Scaled route 503s: 0.51 s on a statement, 0.71 s elsewhere and 0.51 s at commit (limit 1.5 s).
- The 20 concurrent callers on a silent listener: slowest 4.08 s (limit 5 s).

**Criterion 14, existing behaviour:** included in `make verify` below (integration 632 passed,
1 skipped: the T052 window-flag case, not this task's).

**Criterion 16, scope:** `git diff origin/main...HEAD --name-only` lists only these:
- `apps/api/README.md` and `docs/references/rls-from-fastapi.md`
- `core/db.py`, and `identity/_auth_context.py` and `identity/service.py`
- `apps/api/tests/test_db.py`, `test_identity_database_outage.py` and `test_user_transaction_deadline.py`
- `tests/integration/test_user_transaction_deadline.py`
- this task file

Nothing touches pyproject, `uv.lock`, the Makefile, `packages/api-contracts`, `businesses.py` or
T010's test files. (`origin/main` has gained #59, docs, since the merge; the orchestrator brings it
in.)

**Criterion 17, `env -u CI /usr/bin/make verify`:** exit 0, `RESULT: pass`.
- Doctor: all checks ok.
- Lint and ruff: all checks passed.
- Unit: 854 passed. Vitest: api-contracts 5, ui 107 and web 746 passed.
- Integration: 632 passed and 1 skipped in 182 s. Tenant-isolation: 127 passed.
- `SKIP LLM replay` (T104) is the only skip.

Definition-of-done lines not met: none found. The pull request's CI run is still to come.

---

## Outcome — written by the orchestrator

- Merged as: bade3db (squash), 2026-11-29, https://github.com/giladmeidan/ai_recepcionist/pull/60.
- The Lane B orchestrator read the `core/db.py` and `identity/service.py` diff, merged `origin/main`
  (#59) in as dc405c4 and ran `env -u CI make verify` there (Node 24): `RESULT: pass` with only
  `SKIP LLM replay` (integration `632 passed, 1 skipped`, tenant-isolation `127 passed`). CI `verify`
  green on dc405c4: https://github.com/giladmeidan/ai_recepcionist/actions/runs/46305408412.
  The verifier subagent's runs were stopped twice (T010's window, then a hung wait loop of its own);
  the task session ran the criteria itself in the foreground and recorded them under Verification.
- Board: orphaned backend, slow-statement churn, `/health` and the concurrent case became T068;
  the ambiguous commit became T069; the `FreezableProxy` freeze is a note on T049; the third-party
  log rule is a HANDOFF pre-deployment item.
- Follow-up tasks created: proposed rows for the orchestrator (draft; not yet on the board):
  - **Orphaned backend after a client deadline** (`security`; after T036): set
    `idle_in_transaction_session_timeout` transaction-locally in the context statement, or decide
    another server-side bound, so a backend whose client gave up releases its locks. Before M4.
  - **Ambiguous commit on a 503** (`security`; after T036 and T010; S6): `POST /v1/businesses` and
    later mutations take an idempotency key, so a retry after a 503 during the commit creates
    nothing twice. Check first whether an existing row covers it.
  - **Connection churn on slow statements** (`security`; S5): every statement over 4 s now costs a
    cancel connection plus a discarded pooled connection. Either set the user statement timeout
    under the deadline (for example 3 s) or rate-limit user routes. It could join the
    orphaned-backend row (same `_auth_context.py` area).
  - **`FreezableProxy` quiescent freeze** (test infra; Q4): `freeze()` still forwards one chunk
    (a 0.1 s `select` poll), so T036's commit test sleeps 0.3 s. Give the proxy a "frozen and
    quiescent" signal in `tests/integration/conftest.py`. It could join T049 (shared-stack test
    reliability).
  - **Third-party logs that carry a host** (`security`; S2): T036 filters psycopg's `query
    cancellation failed` in `core/db.py`. Write a general rule in `core/logs.py` for library logs
    that may name a host or port.
  - Optional, no tag: **`/health` on `transaction_deadline`**, replacing health's own-task pattern.
  - Nice-to-have, no tag (Q8): **a concurrent real-network deadline case**: one stuck request next
    to a healthy one.
- Handoff lines (draft): "T036 merged: every user transaction (`UserSessionDep`) ends within about
  4.5 s. A silent database answers 503 `database_unavailable` in under 5 s, measured on a real
  frozen connection (4.03 to 4.50 s). `core.db.transaction_deadline` cancels at the deadline,
  then again every 0.25 s until the block exits. A connection cancelled mid-statement is
  invalidated; one that expires outside a statement on a healthy network is rolled back and
  reused clean (tested)."

- Docs, rules or skills changed because of what we learned:

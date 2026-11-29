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
  `DEADLINE_CLEANUP_SECONDS = 0.5`, `transaction_deadline(seconds, cleanup_seconds=None)` (two nested
  `asyncio.timeout`s, turned into the typed error only when `inner.expired() or outer.expired()`, raised
  `from None`), `is_database_unavailable` extended with the typed error. Module docstring updated.
- `modules/identity/service.py`: `USER_TRANSACTION_DEADLINE_SECONDS = 4.0`; `user_session_scope` runs inside
  `transaction_deadline`; `user_session_scope` and `get_user_session` docstrings fixed (limits stated:
  one task, long work, ambiguous commit). `get_user_session` needed no new branch.
- `modules/identity/_auth_context.py`: comment only (statement timeout is the server-side backstop).
- Unit tests: `apps/api/tests/test_user_transaction_deadline.py` (new: criteria 1, 3 to 7), classifier row in
  `test_db.py` (criterion 2), `POOLED_LIMIT_SECONDS` 8 to 5 in `test_identity_database_outage.py` (criterion 8).
- Integration: `tests/integration/test_user_transaction_deadline.py` (new: criteria 9 to 13, 15).
- Docs (Q1, allowed by the orchestrator): `apps/api/README.md` (new "Every user transaction has a deadline"
  bullet, Timeouts keepalive sentence, T008 paragraph), `docs/references/rls-from-fastapi.md` line 44.

### Measured timings (real constants: 4.0 s deadline + 0.5 s clean-up; assertion is under 5.0 s)

Three runs of the integration file in a row, all 5 passed each time (22.8 s per run):

| Scenario | Run 1 | Run 2 | Run 3 |
|---|---|---|---|
| 9 silent mid-statement, from request start | 4.54 s | 4.53 s | 4.53 s |
| 9 same, from the freeze | 4.49 s | 4.48 s | 4.47 s |
| 10 silent pooled connection (pre-ping) | 4.50 s | 4.50 s | 4.50 s |
| 11 silent at commit, from the freeze | 4.50 s | 4.50 s | 4.50 s |
| 12 not reused: 503 time | 4.51 s | 4.51 s | 4.51 s |
| 12 checked out after / backend pid | 0 / 580905 to 580958 | 0 / 581790 to 582046 | 0 / 584733 to 584840 |
| 13 healthy network, 6 s statement: 503 | 4.02 s | 4.01 s | 4.03 s |
| 13 statement gone after the answer | 0.06 s | 0.05 s | 0.08 s |

Unit, scaled constants (0.3 s + 0.2 s, limit 1.5 s): about 0.5 s. Criterion 8: slowest of 20 callers on a
silent listener 4.01 s (limit now 5 s; one caller 3.01 s, the connect timeout).

Bite check (criterion 9): with `identity/service.py` put back to `aa285eb` (no deadline), all five integration
tests fail at the 25 s hard stop ("the scenario did not finish: a deadline is missing"); the file was restored
with `git checkout HEAD -- ...` and the tree was clean after. The verifier can repeat it.

### Decisions and deviations from the brief

- Criterion 9 uses `pg_sleep(3)`, not 2: the freeze comes after a `docker exec` poll of `pg_stat_activity` (up to
  a few hundred ms), and a statement that ends before the freeze would give a 200. Criterion 13 keeps 6 s; its
  "gone" check waits at most 1.0 s (stricter than the brief's 2 s): a 6 s statement that was not cancelled would
  end 2 s after the answer, so a 2 s window could not tell.
- Criterion 11 needs a 0.3 s settle after `proxy.freeze()` (`PROXY_SETTLE_SECONDS`). `FreezableProxy._pump` checks
  its flag once per pass of a 0.1 s `select`, so a chunk that arrives during that wait is still forwarded; the
  COMMIT and its answer went straight through (200). Not edited (conftest is off limits); noted for the owner of
  conftest. Criteria 9, 10 and 12 are not affected (the first byte after the freeze arrives seconds later).
- Criterion 12 builds its own pool-of-one engine (as `one_connection`, plus `pool_pre_ping`, `pool_timeout`,
  `connect_timeout` like `create_engine`) and swaps it into `app.state.session_factory` after the lifespan starts;
  it disposes it through `client.portal.call`.
- The helper's cleanup argument is `None` by default and read from the module constant at call time, so unit tests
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

Run from this worktree, Node 24, `CI` unset, stack up (after `make setup`; the first run failed at lint only
because `pnpm install` had not run in the new worktree):

```
== lint ==  All checks passed! / 85 files already formatted / eslint / prettier
== typecheck ==  mypy and tsc: pass
== imports ==  pass
== test ==  771 passed, 1 warning in 65.15s (pytest); vitest: api-contracts 5, ui 12, web 699 passed
== secrets-guard ==, == secrets ==  pass
== integration ==  545 passed, 1 skipped, 3 warnings in 105.09s (0:01:45)
== tenant-isolation ==  109 passed, 1 warning in 20.09s
== contract-check ==  pass
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==  pass
RESULT: pass
```

The new integration file adds about 23 s to the integration stage.

### Not done / open questions

- Nothing from the brief is left undone. Not pushed, not merged, board and handoff untouched.
- Follow-ups for the Outcome draft (Q2): orphaned backend after a client deadline
  (`idle_in_transaction_session_timeout`, `security`, before M4); ambiguous commit on a 503 (idempotency key for
  `POST /v1/businesses`, `security`, check for an existing row); optional `/health` on `transaction_deadline`;
  and a note for conftest's owner: `FreezableProxy` forwards one chunk after `freeze()` (see Decisions).
- Whether psycopg's own warnings on the second interruption appear was not checked; the tests assert only that
  stdout and stderr hold no sentinel, `pg_sleep`, password or URL. Nothing is silenced.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Definition-of-done lines not met:

---

## Outcome — written by the orchestrator

- Merged as:
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:

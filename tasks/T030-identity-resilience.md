# T030 — Identity API resilience: database outage is a 503, stale keys while Auth is down, clock-skew check tested

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `security` |
| Depends on | T007 |
| Branch | `task/T030-identity-resilience` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal

A signed-in user's request answers honestly when a dependency is down. A database outage on a user
route gives 503 `database_unavailable` within a bounded time, not 500 `internal_error`. An Auth
outage longer than 5 minutes no longer gives 503 to every user who holds a valid token. The
integration suite's clock-skew hint has a test. This serves the Phase 0 exit criterion "the owner
signs up, creates a business and sees the dashboard": T028 (identity web) shows an error state for a
503 and must never sign a user out for one. The three items come from T007 (Build log "Not done",
Fix pass Q8, review Q8).

### Decision: serving known keys past `KEY_LIFETIME_SECONDS` while Auth is down (item 2)

**Decided: stale-if-error with a hard cap of 3600 s.** This is not escalated. The board row asks
for the decision, no invariant in overview §6 covers caching keys, and it changes no product scope.
`security-reviewer` checks it.

How it works (copy age `a` = now minus the last successful fetch; `L` = `KEY_LIFETIME_SECONDS`
= 300; `M` = new `KEY_MAX_STALE_SECONDS` = 3600):

- `a < L`: unchanged.
- `L ≤ a < M`, `kid` in the copy: if no fetch is running and the back-off is not active, this
  caller refreshes (with today's bounds). If the refresh works, the answer comes from the new copy
  only. If it fails, this caller is served from the stale copy and the 5 s back-off starts. If a
  fetch is running or the back-off is active, the caller is served from the stale copy at once,
  without waiting.
- `L ≤ a < M`, `kid` not in the copy: never served from the stale copy. Today's refresh path
  applies (a failure, a running fetch or the back-off gives 503 `auth_unavailable`).
- `a ≥ M`: the copy is never served. This is today's past-lifetime behaviour (refresh, and a
  failure gives 503).
- A successful fetch replaces the copy whole, so a key removed from the JWKS stops working on the
  next lookup.
- Each stale serve logs one warning, with no URL, `kid` or token.

**Why.** Rotation is not the threat. Supabase keeps a rotated key in the "previously used" state
and still trusts it, so tokens signed with it stay valid until they expire. Only revocation removes
a key from the JWKS. Supabase advises revoking after the tokens have expired, or "sooner" in an
emergency, that is, when the key is compromised.
([Signing keys](https://supabase.com/docs/guides/auth/signing-keys), opened 2026-11-28: "Rotation
only changes the key used by Supabase Auth to create new JWTs, but the trust relationship with both
keys remains"; the discovery endpoint is edge-cached for 10 minutes and client libraries may cache
for 10 more, so third-party verifiers already lag a revocation by up to about 20 minutes.)

So the real threat is this: a signing key is compromised and revoked while our API cannot reach
Auth. The attacker can mint tokens with any `iat` and `exp`, so token expiry does not bound forged
tokens. The cap is the only bound. With a 3600 s cap, an emergency revocation that happens during
an outage of our path to Auth can take up to an hour to reach us. Today it takes 5 minutes, and
after that everyone is refused.

The availability side: if Auth is down, nobody can sign in or refresh. The tokens that exist were
minted before the outage, and they all expire within `jwt_expiry` = 3600 s locally
(`docs/references/supabase-local.md`). A cap longer than one token lifetime buys nothing. A cap of
one token lifetime keeps every user with a valid token working through the outage.

The operator has a lever: restarting the API drops the in-memory copy, which makes key lookups fail
closed until Auth is reachable again. Write this lever in the `_jwt.py` docstring and in the README.
Before Phase 5, Auth and the API run on one laptop, so the exposure is small. Re-check the cap when
the hosted JWKS arrives (M4/Phase 5); that review is out of scope here.

**Rejected options.**
- Keep failing closed after 300 s: simplest, but every valid user gets 503 for any Auth outage
  longer than 5 minutes, and T028 shows them an error page for something we could answer.
- A shorter cap (for example 900 s): it is a reasonable choice, but it still fails users with
  valid tokens partway through an outage, while the extra protection it buys covers only one rare
  combination (a compromised key, revoked, during our outage).
- A background refresh thread (stale-while-revalidate): no caller would ever wait for a fetch. But
  it adds a second thread lifecycle and a second code path. It saves only the one caller per
  back-off cycle that does the refresh itself while Auth is stalled (slow, not refusing); that
  caller can hit the 4 s verify deadline and get 503. Accepted as a known cost; say so in the
  docstring.

### In scope

- **Database outage on a user route → 503.** One classifier, `is_database_unavailable(exc) ->
  bool`, in `aibos_api/core/db.py`. The mapping goes in `identity.service.get_user_session`, around
  the whole `user_session_scope(...)` block. That covers opening the scope (pool, connect, the role
  check on a new connection, the context statement), the statements the route runs, and the
  commit or rollback on exit. A database-unavailable exception becomes
  `AppError(DATABASE_UNAVAILABLE, 503, "The database is unavailable.")` raised `from None`. Any other
  exception is re-raised unchanged. `user_session_scope` itself does not change: non-HTTP callers
  still get the raw exception.
- **What counts as "database unavailable"** (verified against the installed psycopg 3.3.9 and
  SQLAlchemy 2.1.9):
  - **Yes:** `UnsafeDatabaseRole`. `sqlalchemy.exc.TimeoutError` (pool checkout; not the builtin
    `TimeoutError`). Any `sqlalchemy.exc.DBAPIError` with `connection_invalidated` true (SQLAlchemy
    decided the connection is broken or closed). A `sqlalchemy.exc.OperationalError` whose
    `orig.sqlstate` (read with `getattr`, `None` if absent) is one of:
    - `None`: a client-side failure, such as a connect that was refused, timed out or rejected at
      login, or a connection that was lost or closed;
    - starts with `08`: connection exception;
    - starts with `53`: insufficient resources, such as `too_many_connections`;
    - starts with `57`: operator intervention, such as `query_canceled` 57014 (a
      `statement_timeout`), `admin_shutdown`, `crash_shutdown` or `cannot_connect_now`.
  - **No (behaviour unchanged, today 500 `internal_error`):**
    - an `OperationalError` with any other SQLSTATE. psycopg classes `serialization_failure` 40001,
      `deadlock_detected` 40P01 and `lock_not_available` 55P03 as `OperationalError`, which is why
      "every `OperationalError`" is too wide;
    - `ProgrammingError`, including `insufficient_privilege` 42501. That is ADR-017's fail-closed
      signal and means a bug, not an outage;
    - `IntegrityError`, `DataError`, `InternalError`;
    - an `InterfaceError` that is not `connection_invalidated`. psycopg raises it for driver
      misuse, such as a closed cursor or a missing dumper;
    - any exception that is not from the database: a bare `OSError`, `ConnectionError` or
      `TimeoutError`, `AppError`, `HTTPException`, `CancelledError`. The mapping wraps the route
      body, so a later route's provider call that fails with `ConnectionError` must not be called
      a database outage.
  - If the builder finds a raw `OSError` coming out of the driver (none is expected: psycopg wraps
    connect failures in `OperationalError`), map it only while the scope is opening, never from the
    route body, and record that in the Build log.
- **Logs** for a mapped outage: one warning on `aibos_api.identity`, `database unavailable`, with
  fields `error` (the outer exception's class name) and, for a `DBAPIError`, `driver_error` (the
  `orig` class name, for example `QueryCanceled`). No traceback, no driver message (it names host
  and user), no SQL, no parameters.
- **OpenAPI.** `AUTH_RESPONSES[503]`'s description names both codes, for example "Sign-in or the
  database is temporarily unavailable; error.code is auth_unavailable or database_unavailable." Then
  run `make contracts`, which regenerates `packages/api-contracts`. The `ErrorCode` enum already has
  `database_unavailable`, so no schema change is expected.
- **Stale keys** as decided above, in `modules/identity/_jwt.py`: the `KEY_MAX_STALE_SECONDS =
  3600.0` constant, the rules, the log line, and the docstring with the threat, the cap and the
  restart lever.
- **Clock-skew check (Q8).** In `tests/integration/conftest.py`, a pure function next to `sign_up`,
  for example `token_clock_skew(token: str, now: float) -> str | None`. It returns the existing
  "clock skew ... restart Docker Desktop (make down, make up)" message, or `None` when
  `abs(iat - now) <= LEEWAY_SECONDS`. `sign_up` asserts it with `now=time.time()`. A small fixture
  exposes the function, because test files cannot import `conftest.py` under `--import-mode=importlib`.
  Keep the conftest change to these lines.
- **README** (`apps/api/README.md`): the access-token paragraph ("After the 5 minutes, with Auth
  down…"), the `database_unavailable` row in the error-code table, and the `GET /v1/me` paragraph
  (it may now also answer 503 `database_unavailable`). Change only those lines; see Open question 1.

### Out of scope

- `/health` (`core/health.py`): unchanged. Its question is "does `SELECT 1` work", so every
  `SQLAlchemyError` or `OSError` is rightly a 503 there. Rejected: reusing the narrow classifier in
  `/health`. That changes a merged, tested contract for no gain.
- A global exception handler for database errors (rejected). Starlette runs the `Exception` handler
  in `ServerErrorMiddleware`, which re-raises after it answers, so the traceback, with the driver's
  text naming host and user, would still be logged. It would also label code paths that are not
  user routes.
- A wall-clock deadline on user transactions. A connection that goes silent after it is
  established (a frozen network mid-statement) has no bound from this task. TCP keepalive notices
  it after about a minute, and `tcp_user_timeout` works on Linux only. T008's `statement_timeout`
  is enforced by the server, so it does not help when the network is silent. See Open question 2.
- `Retry-After` headers, retries, circuit breakers, mapping deadlocks or serialization failures to
  409 or a retry.
- Any change to the token checks themselves (algorithm, claims, leeway, cooldown, back-off, fetch
  bounds), to `bypass_refusal` or `refuse_bypass_role` (T019 imports both; names and signatures stay
  as they are), to `core/jobs`, `apps/workers`, `supabase/`, `apps/web`, the `Makefile`, or
  `apps/api/tests/test_correlation_and_logs.py` (T022).
- Checking at the API whether a session or key was revoked, re-checking the cap for the hosted
  JWKS (M4/Phase 5), and the web handling of the new 503 (T028).
- New board rows, ADRs, `docs/references/` edits (Open question 5).

### Acceptance criteria

Unit tests live in `apps/api/tests/`; the new files are `test_identity_database_outage.py` (D) and
additions to `test_identity_keys.py` (K), `test_db.py` (classifier), `test_openapi.py` (G1).
Integration tests go in `tests/integration/test_identity.py` and reuse the session `auth_users`
fixture: **no new sign-ups** (local Auth allows 30 per 5 minutes per IP).

**Database outage (D)**

1. **Classifier table.** `test_db_database_unavailable_classifier[...]` is parametrized over
   exceptions built with `sqlalchemy.exc.DBAPIError.instance(stmt, None, <psycopg error>,
   psycopg.Error)`, so they are wrapped the way the real driver path wraps them. Plus
   `UnsafeDatabaseRole`, `sqlalchemy.exc.TimeoutError`, and a `DBAPIError` with
   `connection_invalidated=True`.
   - True for: plain `psycopg.OperationalError` (sqlstate `None`), `ConnectionFailure` 08006,
     `TooManyConnections` 53300, `QueryCanceled` 57014, `AdminShutdown` 57P01, `CannotConnectNow`
     57P03, an invalidated `InterfaceError`, `UnsafeDatabaseRole`, the pool `TimeoutError`.
   - False for: `DeadlockDetected` 40P01, `SerializationFailure` 40001, `LockNotAvailable` 55P03,
     `InsufficientPrivilege` 42501, `UndefinedTable` 42P01, `UniqueViolation` 23505,
     `DivisionByZero` 22012, `IdleInTransactionSessionTimeout` 25P03, a non-invalidated
     `InterfaceError`, the builtin `TimeoutError`, `ConnectionError`, `OSError`, `RuntimeError`,
     `AppError`.
   - Mutation: `isinstance(exc, SQLAlchemyError)` → the false rows go red. Dropping the
     `sqlstate is None` branch → the plain `OperationalError` row goes red.
2. **Refused database → 503.** A valid token, with the app on `UNREACHABLE_URL` (port 1): `/v1/me`
   is 503 with exactly `{"error": {"code": "database_unavailable", "message": "The database is
   unavailable.", "request_id": <header>}}`, the same body as `/health` gives. This must be red on
   `main` today (500). Captured stdout holds the warning with fields exactly `ts, level, logger,
   message, request_id, error, driver_error`. Neither the response nor the logs contain the
   password sentinel, the user, `127.0.0.1` or `port 1`, and no traceback line is logged for it.
3. **Bounded time.**
   - One request against a listener that accepts and never answers: 503 `database_unavailable`, in
     under 5 s.
   - 20 concurrent requests, more than the pool's 5 + 10: every one gets 503 `database_unavailable`
     (none 500, none 200), each within 8 s (3 s pool wait plus 3 s connect, plus margin).
   - Both run under a hard stop (a thread join of 15 s), so a missing bound fails instead of hangs.
     Record the measured maximum in the Build log.
4. **Route body and commit.** A fake session factory:
   - a statement that raises an invalidated `OperationalError` → 503;
   - a commit that raises the same → 503, never 200;
   - a statement that raises `InsufficientPrivilege` or `DeadlockDetected` → 500 `internal_error`;
   - a probe route under `UserSessionDep` that raises `AppError(NOT_FOUND, 404, ...)` → 404
     unchanged;
   - a probe route that raises `ConnectionError` → 500.
   - Mutation: catching only around `apply_user_context` (not the yield) → the statement and
     commit cases go red. Adding `OSError` to the classifier → the `ConnectionError` case goes red.
5. **Token first.** While the database is unreachable, a refused token is still 401 and a key
   outage is still 503 `auth_unavailable` (the existing
   `test_token_every_refusal_is_a_401_while_the_database_is_unreachable` stays green, unedited).
6. **Integration, real stack, real token** (`auth_users[0]`, app built with `settings_via(port)`):
   - a. Database down (the proxy port is not listening): `/v1/me` is 503 `database_unavailable`
     within 5 s. After `proxy.start(port)`, the same token gets 200 with its id.
   - b. The connection is dropped while the route's statement runs: a test app gains a probe route
     under `UserSessionDep` that runs `select pg_sleep(3)`. The test waits until the statement is in
     flight (for example by polling `pg_stat_activity` through `admin_sql`, not by a bare sleep),
     then calls `proxy.kill_connections()`. The answer is 503 `database_unavailable`, and the next
     request gets 200.
   - c. A real `permission denied` (42501) inside a user transaction (a probe route running, for
     example, `select set_config('role', 'postgres', true)`; the builder records the SQLSTATE seen)
     is 500 `internal_error`, not 503.
   - d. In `test_identity_database_down_at_startup_the_app_starts_then_refuses`, tighten
     `me.status_code in (500, 503)` to `== 503` with code `database_unavailable` (the
     `UnsafeDatabaseRole` path).

**Keys while Auth is down (K)** (`test_identity_keys.py`, fake fetch and fake clock unless stated)

7. `test_keys_the_stale_cap_is_one_token_lifetime`: `KEY_LIFETIME_SECONDS < KEY_MAX_STALE_SECONDS
   <= 3600`.
8. Rename and rewrite `test_keys_after_their_lifetime_with_auth_down_nothing_can_be_said`:
   - at `a = L + 1`, Auth down, the known `kid` is served;
   - 20 more lookups inside the back-off make no new fetch;
   - at `a = M + 1` the known `kid` raises `KeysUnavailable`.
   - Mutation: remove the cap → red.
9. An unknown `kid` on a stale copy (Auth down) raises `KeysUnavailable` and is never served.
   Inside the back-off it makes no new fetch.
10. **Whole replacement.** The copy holds `key-one` and `key-two`, the copy goes stale, and the
    next fetch succeeds with only `key-two`: `key-one` is refused right after (`TokenInvalid`), and
    `key-two` is served.
    - Mutation: merge the new keys into the old copy → red.
11. **No wait behind a fetch.** Over the raw TCP server, with the copy stale (`L < a < M`) and the
    server trickling (the existing `trickle` behaviour): one lookup starts the refresh; a known-`kid`
    lookup on another thread returns from the stale copy in under 0.1 s.
    - Mutation: a blocking acquire in the stale path → red.
12. **Logging.** Each stale serve logs exactly one `aibos_api.identity` warning. Its fields are a
    fixed set with no URL, `kid` or token text; the copy's age in whole seconds is allowed. Assert
    the field set.
13. **At the route.** A token minted by the test key through a `JwksKeySource` with a fake fetch and
    clock: `/v1/me` is 200 at `a = L + 1` with Auth down, and 503 `auth_unavailable` at `a = M + 1`.
14. The existing key tests for `a < L`, the cooldown, the back-off, bad bodies, the silent server and
    the forged-`kid` trickle stay green without edits (apart from 8).

**Clock-skew check (C)** (`tests/integration/test_identity.py`, through the fixture; no network, no
sign-up)

15. A token whose `iat` is `now + 60` gives a message containing `clock skew`, `+60 s`, `10 s
    leeway` and `restart Docker Desktop`. `now - 60` gives a message with `-60 s`. Exactly
    `±LEEWAY_SECONDS` and `+9` give `None`.
    - Mutation: drop `abs()` → the `-60` case goes red.
16. `sign_up` uses the function. The real run still passes, and the Build log shows the skew seen.

**General (G)**

17. `test_the_identity_route_declares_its_errors_and_a_bearer_scheme` also asserts that the `/v1/me`
    503 description names `auth_unavailable` and `database_unavailable`. After `make contracts`,
    `make contract-check` prints `in sync`. `git diff packages/api-contracts` shows only description
    text.
18. The README lines listed in scope match the behaviour. `grep -n "even a known"
    apps/api/README.md` no longer finds the old sentence.
19. `make verify` passes, and the Build log quotes its stage lines. The `SKIP` lines for T009 and
    T104 are not passes. Every mutation named above was run once and reverted, with the failing test
    name quoted. `git diff main -- apps/api/src/aibos_api/core/health.py` is empty, and
    `bypass_refusal` and `refuse_bypass_role` have the same signatures.

### Files likely touched

- `apps/api/src/aibos_api/core/db.py`: the classifier only.
- `apps/api/src/aibos_api/modules/identity/service.py`: the mapping in `get_user_session`.
- `apps/api/src/aibos_api/modules/identity/_jwt.py`: the stale cap, the rules, the log, the docstring.
- `apps/api/src/aibos_api/core/openapi.py`: the `AUTH_RESPONSES[503]` description.
- `packages/api-contracts/openapi.json`, `packages/api-contracts/src/schema.ts`: regenerated.
- `apps/api/tests/test_db.py`, `apps/api/tests/test_identity_database_outage.py` (new),
  `apps/api/tests/test_identity_keys.py`, `apps/api/tests/test_openapi.py`.
- `tests/integration/test_identity.py`; `tests/integration/conftest.py` (only `sign_up`, the new
  function and its fixture).
- `apps/api/README.md`: three passages; see Open question 1.

Size: about 120 lines of code, 330 of tests and 20 of docs. If the build passes about 450 changed
lines, stop after D and C, and propose the K criteria (7–14) as their own row:
"T031 — Identity keys: stale-if-error with a 3600 s cap while Auth is down".

### Test plan

- **Unit** (`make test`): the classifier table (1), outages at the route with a refused database, a
  silent database and a fake session (2–5), the key-source rules with a fake clock and fetch and the
  raw TCP server (7–14), the OpenAPI description (17).
- **Integration** (`make verify`'s integration stage, real local Postgres as `aibos_api`, real
  Auth tokens from the existing two sign-ups): the database down then back, the connection dropped
  mid-statement, a real 42501 staying 500, the tightened startup test (6), the clock-skew function
  (15–16).
- **Contract:** `make contracts` and `make contract-check` (17).
- **Evidence for each mutation** in the Build log (1, 4, 8, 10, 11, 15).
- No tenant-isolation, replay, e2e or eval layer applies. No real model calls.

### Review panel

- `reviewer`: always; the brief is met, the mapping wraps exactly the user scope, nothing else
  changes, and the size holds.
- `security-reviewer`: tagged `security`. It signs off on the stale-key decision and its cap, checks
  that a 42501 (ADR-017 fail-closed) is never turned into a 503, and checks that no driver text,
  host or user reaches a response or a log.
- `qa-reviewer`: tagged `security`. Every timing bound has a hard stop, the mutations really turn
  the named tests red, the integration test detects the in-flight statement without racing, and
  there are no extra sign-ups.

### Risks and invariants at stake

- **ADR-017 fail closed.** If a `permission denied` were treated as "unavailable", a missing context
  would look like an outage and could hide a bypass bug. Criteria 1 and 6c guard this.
- **Invariant 3 (no bypass role on a user path).** `UnsafeDatabaseRole` must still refuse the
  connection. Only its HTTP answer changes, from 500 to 503. Criterion 6d.
- **Token verification is the auth boundary.** The stale path must never accept an unknown `kid`
  or a copy past the cap, and a fetch that works must drop a removed key at once (criteria 8–11).
- **Error envelope and logs carry no driver text** (`core/errors.py` rule). Raise `from None` so no
  chain reaches a handler that logs tracebacks (criterion 2).
- **Masking real bugs.** A wide classifier turns bugs into "try again later". The SQLSTATE
  allowlist plus the 500 rows of criterion 1 keep it narrow. A statement that hits a
  `statement_timeout` (57014) does become 503, so a slow-query bug shows up as `driver_error:
  QueryCanceled` in the log; that is intended.
- **Flakiness.** The timing tests run against local sockets. Use the bounds above, not tighter
  ones, and run the integration file twice.
- **Parallel sessions.** T019 imports `bypass_refusal` and `refuse_bypass_role`, so do not touch
  them. Keep the `core/db.py` change an addition at the end of the file to avoid merge conflicts.

### Read first

- `CLAUDE.md`; `docs/process/workflow.md`; `docs/process/testing.md`;
  `docs/process/definition_of_done.md`.
- `docs/architecture/overview.md` §6; `docs/decisions/ADR-017-rls-app-role-and-transaction-auth-context.md`.
- `tasks/T007-identity.md`: Build log (Decisions, Not done, Fix pass), and the Review sections
  (C1, S1, Q5, Q6, Q8).
- `docs/references/supabase-local.md` (the real token facts, `jwt_expiry` 3600);
  `docs/references/rls-from-fastapi.md`;
  [Supabase signing keys](https://supabase.com/docs/guides/auth/signing-keys).
- Code: `modules/identity/{service,_jwt}.py`, `core/{db,health,errors,openapi}.py`; tests:
  `test_identity_keys.py`, `test_identity_tokens.py`, `test_health.py`, `test_db.py`,
  `tests/integration/{conftest,test_database,test_identity}.py` (`FreezableProxy`,
  `settings_via`, `run_bounded`).
- `.claude/rules/api.md`.

### Open questions

For the orchestrator. None block the start of work.

1. **`apps/api/README.md` is not in T030's file list for this batch.** The docs must match the
   behaviour, and T019 may edit the same file near line 107 (the worker pool line). T030's hunks
   are around lines 131–136, 149, 177 and 233. Allow them, or defer them to the merge.
2. **Follow-up row?** A wall-clock deadline for user transactions, so a connection that goes
   silent mid-statement gets 503 within about 5 s (like `/health`'s 4 s check). T008's
   `statement_timeout` does not cover a silent network.
3. **For T028's brief:** treat 503 `database_unavailable` from `/v1/me` exactly like
   `auth_unavailable`, that is, show the localized error state and never sign the user out.
4. **For T008's brief:** with this classifier, a `statement_timeout` (57014) on a user route answers
   503 `database_unavailable`.
5. Optional: add the signing-key rotation, revocation and cache facts quoted above to
   `docs/references/supabase-local.md`. T020 may be editing it, so it is left out here.

### Owner approval

Tagged `security`. The owner said to build this task straight away, with no brief gate; the
orchestrator relayed that and holds the record. Item 2 was decided here, not escalated, and the
decision is in "Decision" above for `security-reviewer` and the owner to see. Given on: —
(the brief gate was waived, as recorded by the orchestrator).

---

## Build log — written by `builder`

### What was built

- `core/db.py` (end of file): `is_database_unavailable(exc)`. `UnsafeDatabaseRole`, the pool
  `TimeoutError`, any `DBAPIError` with `connection_invalidated`, and an `OperationalError` whose
  `orig.sqlstate` is `None` or starts with 08, 53 or 57. Everything else is False.
  `bypass_refusal` and `refuse_bypass_role` are untouched.
- `identity/service.py`: `get_user_session` wraps the whole `user_session_scope(...)` block. A
  database-unavailable exception becomes `AppError(DATABASE_UNAVAILABLE, 503, "The database is
  unavailable.")` `from None`, with one `aibos_api.identity` warning `database unavailable` (fields
  `error`, and `driver_error` for a `DBAPIError`). `user_session_scope` is unchanged.
- `identity/_jwt.py`: `KEY_MAX_STALE_SECONDS = 3600.0`; `signing_key` serves a known `kid` from a
  copy older than `KEY_LIFETIME_SECONDS` and younger than the cap when the refresh fails, a fetch is
  running or the back-off is active (`_refresh_or_serve_stale`, `wait=False`, one warning
  `token keys served stale` with `age_seconds` only). Docstrings carry the threat, the cap, the
  restart lever and the accepted cost (no background refresh).
- `core/openapi.py`: `AUTH_RESPONSES[503]` description names both codes. `make contracts` ran; the
  diff in `packages/api-contracts` is that description text, twice.
- `tests/integration/conftest.py`: `token_skew_seconds`, `token_clock_skew(token, now)`, fixture
  `clock_skew`; `sign_up` uses them. Skew seen in the real run: -0.0 s and -0.1 s.
- `apps/api/README.md`: the access-token paragraph, the `database_unavailable` row and the
  `GET /v1/me` paragraph, nothing else (the old sentence "even a known" is gone).
- Tests: `test_db.py` (classifier table, 23 rows), `test_identity_database_outage.py` (new, 14
  tests, criteria 2 to 5), `test_identity_keys.py` (criteria 7 to 13), `test_openapi.py` (17),
  `tests/integration/test_identity.py` (6a to 6d, 15) .

Size: 1082 lines added, 30 removed over 13 files; about 140 lines of source, 900 of tests, 30 of
docs and generated contracts. Over the 450-line mark in the brief, but the orchestrator said to
build D, K and C together, so K was not split out.

Timing, criterion 3 (unit, silent listener, hard stop 15 s): one request 3.01 s; 20 concurrent
requests, slowest 6.02 s (limits 5 s and 8 s). The 6 s is the 5 requests that waited 3 s on the pool
and then got a freed slot and a 3 s connect of their own. Integration 6a: database refused answered
503 in 0.01 s.

SQLSTATE seen in 6c (`select set_config('role', 'postgres', true)` as `authenticated`): `42501`
(`permission denied to set role "postgres"`), answered 500 `internal_error`.

Mutations, each run once and reverted (the failing tests are named):

| # | Mutation | Red tests |
|---|---|---|
| 1a | classifier: `isinstance(exc, SQLAlchemyError)` returns True | `test_db_database_unavailable_classifier[...]` for 40P01, 40001, 55P03, 42501, 42P01, 23505, 22012, 25P03 and interface-error-not-invalidated (9 failed) |
| 1b | drop the `sqlstate is None` branch | `test_db_database_unavailable_classifier[operational-no-sqlstate]` |
| 4a | catch only around `apply_user_context` | `test_outage_a_failure_at_any_point_of_the_user_scope_is_503[route-statement]` and `[commit]` (and `[open]`, `[pool]`) |
| 4b | add `OSError` to the classifier | `test_outage_a_provider_error_in_a_route_body_is_not_a_database_outage`, and the classifier rows `connection-error`, `os-error`, `builtin-timeout-error` |
| 8 | remove the cap | `test_keys_after_their_lifetime_with_auth_down_a_known_key_is_served_until_the_cap` (the `KeysUnavailable` at the cap) and `test_keys_at_the_route_a_stale_copy_serves_until_the_cap_then_503` |
| 10 | merge new keys into the old copy | `test_keys_a_successful_fetch_replaces_the_copy_whole` (and the older `test_keys_a_rotated_key_is_found_after_the_cooldown_with_one_more_fetch`) |
| 11 | blocking acquire in the stale path | `test_keys_a_stale_copy_is_served_at_once_while_another_caller_refreshes` |
| 15 | drop `abs()` in the skew check | `test_clock_skew_a_token_from_the_past_names_the_skew_with_its_sign` and `test_clock_skew_just_past_the_leeway_is_skew` |

Criterion 2 was red before the mapping existed (500 on the refused database). The integration file
was run twice after the last change: 23 passed, 1 skipped (the existing `JWT_SECRET` skip), both times.
`git diff 647d8ef HEAD -- apps/api/src/aibos_api/core/health.py` is empty.

### Decisions and deviations from the brief

- No raw `OSError` came out of the driver on any path tested (connect refused, silent server, proxy
  down, connection killed), so nothing maps `OSError`.
- The stale serve re-checks the copy's age after the failed refresh and refuses it if the fetch
  itself took the copy past the cap. Not in the brief; it keeps the cap strict.
- An unknown `kid` on a stale copy goes through today's `_refresh(wait=True)` path, as the brief says
  "today's refresh path applies".
- Criterion 1 builds the pool `TimeoutError` as `sqlalchemy.exc.TimeoutError("x")`; criterion 4 adds
  a table of failure points (open, pool, context statement, route statement, commit) beyond the
  brief's list, and a control test that the fake session itself gives 200.
- `conftest.py` has two small pure functions, not one: `token_skew_seconds` (so the real run can
  print the skew it saw) and `token_clock_skew`, plus the fixture `clock_skew`. `sign_up` prints one
  line `token clock skew: ...`.
- A 500 for a non-outage still logs the full traceback (the existing `aibos_api.errors` handler),
  including the driver's text for a 42501 (`permission denied to set role "postgres"`; it holds no
  host or user). That is unchanged behaviour and out of scope.
- Orchestrator decisions applied: README edits limited to the three passages plus the restart-lever
  sentence; K not split into its own row.

### `make verify` output

```
== doctor ==  ... ok
== lint ==  All checks passed!
== typecheck ==  (mypy api/workers/tests, tsc for packages and web) ok
== imports ==  Contracts kept (lint-imports)
== test ==  459 passed, 1 warning (pytest); api-contracts 5 passed, ui 7 passed, web 125 passed
== secrets ==  no leaks found (59 commits scanned)
== integration ==  137 passed, 1 skipped, 1 warning in 13.13s
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==  contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==  next build ok
RESULT: pass
```

The two SKIP lines are not passes.

### Not done / open questions

- Nothing in the acceptance list is left undone. Not verified: the stale-key cap against a real
  Auth outage (the tests use a fake fetch and clock, and a raw TCP server that trickles); I did not
  stop the local Auth container.
- For the orchestrator: open questions 2 to 5 of the brief are untouched.

### Fix pass

Commit 703e33f (code, tests, README). Tests were written first; the ones for new behaviour were
red before the code (R1, S2, S1, S4 failed on the old code; Q1, Q2, R2, Q3 pin behaviour that was
already right, so their evidence is the mutation).

| Finding | What changed | Mutation, then reverted: the red test |
|---|---|---|
| R1 | `_parse_key_set` raises `_NoUsableKeys` for a well-formed set with no usable ES256 key (`{"keys": []}`, an RSA-only set). `_refresh` then drops a stale copy, so the known kid is refused as `KeysUnavailable` (503) with the back-off; a garbled body, `{}`, a non-list `keys`, transport failure and timeout still serve stale. A fresh copy (under 300 s) is kept, as before. Docstring and README reworded. | no drop: `test_keys_an_answer_with_no_usable_key_is_not_an_outage_so_the_copy_is_dropped[empty-keys]` and `[rsa-only]`. New control: `test_keys_a_garbled_answer_is_still_auth_down_and_the_stale_copy_serves` (5 bodies) |
| R2 | The route test goes to exactly `a = M + 1` (`clock.now += KEY_MAX_STALE_SECONDS - KEY_LIFETIME_SECONDS`) | cap widened by L in both checks: `test_keys_at_the_route_a_stale_copy_serves_until_the_cap_then_503` (plus 4 unit tests). Widening only one check stays green: the other check still refuses, so the two are redundant at the cap |
| S1 / R3 | After a refresh that raised `KeysUnavailable`, `_refresh_or_serve_stale` re-reads `self._keys`; a newer copy answers (missing kid is `TokenInvalid`); a dropped copy is a 503. A lookup that arrives while a fetch is still running can still get the old copy (docstring and README say so, so "stops working at once" became "on the next lookup"). | no re-read: `test_keys_a_lookup_that_lost_the_race_to_a_replacing_fetch_gets_the_new_copy`. The test overrides `_refresh` so the lock-busy refusal and the replacing fetch (a real call of the fake fetch) land in the order a thread race cannot be made to hit |
| S2 | `JwksKeySource(wall_clock=time.time)`; `_KeySet.fetched_wall`; the cap uses `max(monotonic age, wall age)`. Lifetime, cooldown and back-off stay monotonic. | monotonic-only cap: `test_keys_the_cap_counts_wall_time_too_so_a_sleeping_host_cannot_stretch_it`. Also `test_keys_a_wall_clock_that_runs_backwards_does_not_shorten_the_cap` |
| S3 | Docstring: the key holder has a reason to cause the outage; the cap must be re-checked and re-decided for the hosted JWKS. README says the same. No board edit. | doc only |
| S4 | `UnsafeDatabaseRole` on a user route keeps the 503 and the fixed body, and logs `database login can bypass RLS; connection refused` at ERROR with `error` only (no role text, no `database unavailable` line). | `_log.error` to `_log.warning`: `test_outage_a_login_that_can_bypass_rls_is_503_but_logged_as_an_error` |
| Q1 | `test_keys_a_fetch_that_runs_past_the_cap_does_not_serve_the_copy` (the fake fetch advances the clock past M before it fails). | drop the re-check after a failed fetch: that test |
| Q2 | `test_keys_the_edges_of_the_stale_window_are_exactly_l_and_m`: below L no fetch; at L the stale path; below M served; at M refused. | `<=` at L: that test. `<=` at M in `signing_key` alone survives, because the re-check after the failed fetch also refuses at M (equivalent); `<=` at M together with `>` in the re-check: that test |
| Q3 | `test_outage_the_503_carries_no_exception_chain` drives the `get_user_session` generator and asserts `__cause__ is None` and `__suppress_context__ is True`. | remove `from None`: that test |
| Q4, Q5, Q6, Q7 | not changed, as instructed | |

Disputes: none. One thing to know: the R2 and Q2 mutations of a single cap check do not turn
anything red, because `signing_key` and the re-check in `_refresh_or_serve_stale` both enforce the
cap. The tests go red when both move, which is the case that would let a copy past the cap out.

`make verify` after the fix pass (the shared-DB `aibos_queue` failure did not occur):

```
== test ==  473 passed, 1 warning (pytest); api-contracts 5, ui 7, web 125 passed
== secrets ==  no leaks found
== integration ==  137 passed, 1 skipped, 1 warning in 16.88s
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==  contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==  next build ok
RESULT: pass
```
(doctor, lint, typecheck and imports passed as before.)

---

## Review — written by the review panel (one round)

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | minor | `apps/api/src/aibos_api/modules/identity/_jwt.py:210` (with `:239`, `:287`); `apps/api/README.md:139-141` | The stale path treats every `KeysUnavailable` as "Auth is down", and that includes a fetch where Auth answered 200 with a well-formed JWKS that holds no usable ES256 key. `_parse_key_set` raises `ValueError("no ES256 signing key")`. Examples: `{"keys": []}` after the only asymmetric key is revoked (with the project moved back to the legacy HS256 secret, which the JWKS does not publish), or a set that holds only an RSA key. Auth is reachable and has said "trust none of these", yet the revoked key keeps being served for up to 3600 s. Before T030 it was refused (503) once the copy passed 300 s. This is outside the brief's threat model, which bounds the exposure to "revoked while our API cannot reach Auth". It also contradicts the README ("a fetch that works replaces the copy whole, so a key Auth no longer publishes stops working at once"; "revoked while the API cannot reach Auth"). The builder did follow the brief's literal wording: the existing docstring counts "no usable ES256 key" as a failure. So this needs a decision from `security-reviewer` or the orchestrator: either the stale path refuses when the body parsed as a JWKS but held no usable key, or the README and docstring name this case. | Scratch script `/private/tmp/claude-501/-Users-giladmeidan-ai-recepcionist--claude-worktrees-t030-identity-resilience-f67fcc/a6465d77-ffb5-4a8c-9f4c-34232197674b/scratchpad/stale_demo.py`: copy with `k1`, clock at `L + 1`, fetch now returns `b'{"keys": []}'` → `signing_key("k1")` returns the key (log: `token keys fetch failed`, `token keys served stale`). It keeps doing so on every lookup until `a = 3600`. Expected: refused, or at least documented. | fixed in 703e33f (orchestrator checked: `_NoUsableKeys` drops a stale copy, known kid → 503 never 401; fresh copy kept as before T030, bounded by the 300 s lifetime) |
| R2 | minor | `apps/api/tests/test_identity_keys.py:625` | Criterion 13 asks for 503 `auth_unavailable` at `a = M + 1`. The route test reaches `L + 1 + M` (3901 s) instead, because it adds `KEY_MAX_STALE_SECONDS` on top of `L + 1`. The route-level test therefore does not pin the cap. | Mutate the cap check in `signing_key` / `_refresh_or_serve_stale` to `age < KEY_MAX_STALE_SECONDS + KEY_LIFETIME_SECONDS`: `test_keys_at_the_route_a_stale_copy_serves_until_the_cap_then_503` stays green (only the unit test of criterion 8 goes red). The fix is `clock.now += KEY_MAX_STALE_SECONDS - KEY_LIFETIME_SECONDS`. | fixed in 703e33f (orchestrator checked: route test at exactly M+1) |
| R3 | note | `apps/api/src/aibos_api/modules/identity/_jwt.py:202-218`; `apps/api/README.md:140` | Consider a lookup that read the stale copy before a concurrent refresh finished. If its non-blocking acquire then fails, it is served from the old copy, even when that refresh has already replaced the copy without the key. This is the brief's "a fetch is running → serve stale" rule, and the docstring's "on the next lookup" is accurate. The README's "stops working at once" is slightly stronger than the code: lookups that are in flight during the replacing fetch can still succeed. A wording fix is enough, or none. | Same scratch script, second part: thread B blocks inside a fetch that will return only `k2`; thread A calls `signing_key("k1")` → served from the stale copy. | fixed in 703e33f with S1 (README now says "on the next lookup") |

Checked with nothing found:
- The brief criterion by criterion (1–19). Every one has code and a test, apart from R2's precision gap.
- The classifier against the brief's yes and no lists. Login refusals were confirmed against the real local Postgres to come out as `OperationalError` with `sqlstate None`, which matches the README row "the login was refused".
- `get_user_session`. It wraps open, context, route body and commit. `except Exception` lets `CancelledError` through. `AppError`, `HTTPException` and `RequestValidationError` are re-raised unchanged. The 503 is raised `from None`, and the log carries only class names.
- 42501 stays 500 (ADR-017). `UnsafeDatabaseRole` still refuses the connection (invariant 3); only its status changes, and 6d proves it.
- `_jwt.py`. The lock is non-blocking in the stale path. The cap is re-checked after a failed fetch. An unknown `kid` never takes the stale path. A successful fetch replaces the copy whole. The back-off gates further fetches.
- Scope. `core/health.py` is unchanged. `bypass_refusal` and `refuse_bypass_role` are untouched. The contracts diff is description text only. There are no new dependencies or env vars.
- Tests run by me: `uv run pytest tests/test_db.py tests/test_identity_database_outage.py tests/test_identity_keys.py tests/test_openapi.py tests/test_identity_tokens.py` gave 186 passed. `uv run pytest tests/integration/test_identity.py` gave 23 passed, 1 skipped.

Verdict: ready for verification. There are no blockers or majors. R1 and R2 are minor: the orchestrator decides whether R1 is fixed or documented, and R2 is a one-line test fix.

### Security — `security-reviewer`

| # | Severity | Where | Attack or failure | Fix | Status |
|---|---|---|---|---|---|
| S1 | minor | `apps/api/src/aibos_api/modules/identity/_jwt.py:208-218` | A successful fetch does not drop a removed key for lookups that start while that fetch is running. The copy is stale and caller B is mid-fetch with a JWKS that no longer has `key-one`. A concurrent `key-one` lookup fails the non-blocking acquire, gets `KeysUnavailable` and is served `key-one` from the stale snapshot it captured on entry. Reproduced with a fake fetch held on an event: "revoked key-one while successful fetch in flight -> served", then "after fetch -> TokenInvalid". The window is one fetch (at most about 5 s, milliseconds when Auth answers), once per revocation. Before T030 that caller waited on the lock and was refused. Small next to the existing 300 s fresh-copy lag, but README line 140 and the docstring say "stops working at once". | In `_refresh_or_serve_stale`, before serving from `stale`, re-read `self._keys`. If it is not `stale` (a newer copy landed), answer from the newer copy only (`TokenInvalid` if the `kid` is absent). Otherwise say in the docstring and README that lookups concurrent with the replacing fetch may still get the old copy. Test: the held-fetch scenario above. | fixed in 703e33f (orchestrator checked: re-reads `self._keys` after a refused refresh; a lookup during a still-running fetch may get the old copy, documented) |
| S2 | minor | `apps/api/src/aibos_api/modules/identity/_jwt.py:177`, `:190`, `:211` | The cap counts awake time, not wall time. `time.monotonic` on macOS is `mach_absolute_time()` (checked: `time.get_clock_info('monotonic')`), and it stops while the host sleeps (Linux `CLOCK_MONOTONIC` also excludes suspend). If a laptop sleeps with Auth down, a copy fetched hours ago reads as minutes old. It is served stale, or even as fresh with no fetch (the second is pre-existing for `L`), past the "up to an hour" the docstring and README promise for a forged-token window. No remote trigger: it needs host suspend. | Bound the stale serve by wall time as well. Record `time.time()` at fetch and refuse a stale serve if either clock says `>= KEY_MAX_STALE_SECONDS`, with a fake for both in tests. Or state in the docstring that the cap is measured in awake time. | fixed in 703e33f (orchestrator checked: cap = max(monotonic, wall) age; note: the 300 s fresh window stays monotonic, so a sleep can add at most 300 s before the stale path is reached) |
| S3 | minor | `apps/api/src/aibos_api/modules/identity/_jwt.py:149-160`; `apps/api/README.md:137-142`; `tasks/BOARD.md` (nothing) | The condition this sign-off rests on is not tracked. "Re-check the cap when the hosted JWKS arrives" exists only in a docstring and this brief, with no board row and no risk row in `docs/plan/mvp_dev_plan.md`. The threat model also calls the outage a coincidence ("one rare combination"). But whoever holds a stolen signing key is the party with a motive to cut our API off from Auth, and doing so stretches revocation from 5 min to 60 min. Before Phase 5 Auth is on loopback, so no remote attacker can do this. Once hosted, the API-to-Auth path crosses a network. | Orchestrator: add a follow-up row or a risk row tied to the hosted JWKS (M4/Phase 5): "re-decide `KEY_MAX_STALE_SECONDS`; consider an operator switch that drops the copy without a restart and a shorter cap". Builder: in the docstring "Why" paragraph, say the outage may be caused on purpose by the key holder, not only by chance. | fixed in 703e33f (docstring and README); follow-up row proposed in the Outcome draft |
| S4 | minor | `apps/api/src/aibos_api/modules/identity/service.py:169-179` | A login that can bypass RLS (`UnsafeDatabaseRole`, for example after someone runs `ALTER ROLE aibos_api BYPASSRLS` on a running stack) is still refused: verified, 6d passes and no user data is served. But the operator now sees only a `WARNING` "database unavailable" with `error: UnsafeDatabaseRole`, the same line as a refused port. Before, it was an `ERROR` from `aibos_api.errors` with the message naming the role and saying to run `make up`. An alert on `level=ERROR` no longer fires for an invariant-3 violation, and it reads as an outage. | Keep the 503 and the fixed body. For `UnsafeDatabaseRole` only, log at `ERROR` with a distinct message, for example `database login refused: it can bypass RLS`, and the class name only. Assert the level in the 6d or criterion-4 tests. | fixed in 703e33f (orchestrator checked: ERROR "database login can bypass RLS; connection refused", same 503) |

What I tested and found sound (commit `c2b352d`):
- **Stale rules, with a fake fetch and clock** (scratch script outside the worktree). Known `kid` at `L+1` with Auth down is served. Unknown `kid` on a stale copy gives `KeysUnavailable` and is never served. After the 5 s back-off the known `kid` is still served. `M-0.5` is served. `M` exactly and `M+100` give `KeysUnavailable`. After a successful fetch without `key-one`, `key-one` is `TokenInvalid`. A copy past the cap goes to `_refresh(wait=True)` and nothing on that path reads the stale copy. The post-fetch re-check at `_jwt.py:213` keeps the cap strict. Ages use `time.monotonic`, so wall-clock jumps cannot stretch the cap (see S2 for suspend).
- **Forcing the stale path.** An attacker cannot make our fetch fail. Unknown-`kid` floods take the lock and fetch, and a fetch that works makes the copy fresh. Redirects, non-2xx, bad JSON and an empty key set are failures (stale or 503), never a merge. There is no new outage oracle: a valid token gets the same 200 whether served fresh or stale, and only the log differs.
- **ADR-017 fail-closed.** psycopg maps 42501 to `InsufficientPrivilege(ProgrammingError)`, and SQLAlchemy keeps it a `ProgrammingError`, never an `OperationalError`. SQLAlchemy's psycopg `is_disconnect` is state-based (`connection.closed or connection.broken`, `sqlalchemy/dialects/postgresql/psycopg.py:596-600`), not a match on message text, so attacker-influenced error text cannot set `connection_invalidated`. The real stack (6c) gives `42501` → 500, and its traceback is the existing `aibos_api.errors` line: no host or user, only `permission denied to set role "postgres"`. Login-time failures (bad password, missing database) have `sqlstate None`, so they give 503. That is consistent with `/health` and is not ADR-017's signal.
- **Leaks.** I ran 6a, 6b, 6c and 6d with `-s`. The outage lines carry only `error` and `driver_error` class names. There is no `sqlalchemy.pool` traceback when the connection is killed mid-statement, and no host, port, user or URL. The `AppError` handler does not log, so the retained `__context__` goes nowhere. The stale warning carries only `age_seconds` (criterion 12 asserts the exact field set).
- **Ordering.** `get_user_session` depends on `get_current_user`, so the token check (and a 401 or `auth_unavailable`) still comes before any connection. Criterion 5 is green unedited. `UnsafeDatabaseRole` still closes and refuses the connection, and only the HTTP code changed.
- **Tests:** `test_identity_keys.py`, `test_identity_database_outage.py`, `test_db.py`, `test_identity_tokens.py`: 170 passed. Integration, the T030 subset: 4 passed.
- **Note (not a finding):** a connection lost during commit is now a 503 "unavailable", but the commit may have landed. `/v1/me` only reads. The first mutating user route must rely on its idempotency key, not on the 503, before a client retries.

Verdict: **ready** (0 blocker, 0 major, 4 minor). **I accept the stale-key decision (item 2, stale-if-error capped at `KEY_MAX_STALE_SECONDS = 3600`) as decided.** It does not need to go to the owner. It breaks no invariant in overview §6. It is one constant and easy to reverse. It is bounded: an unknown `kid` is never served, nothing past the cap is served, and a fetch that works replaces the copy whole (with S1's window). Before Phase 5, Auth is on loopback, so no remote party can cause the outage it depends on. This acceptance holds only until the hosted JWKS. S3 asks that the re-check be tracked, and it should be re-decided then. The orchestrator should still mention the trade (revocation lag during an outage goes from 5 min to up to 60 min) in its report to the owner.

### Tests — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | minor | `_jwt.py` `_refresh_or_serve_stale`, `age >= KEY_MAX_STALE_SECONDS` after a failed refresh (no test in `test_identity_keys.py`) | The builder-added re-check ("the fetch itself took the copy past the cap") has no test. It guards the cap, the one bound on a forged token, and nothing turns red if it is deleted. Input that slips through: a copy at age `M - 1`, a failing fetch whose clock advance takes the copy to `M` or more, which would be served once past the cap. | In a scratch copy, change `if key is None or age >= KEY_MAX_STALE_SECONDS:` to `if key is None:`. All 118 tests in `test_identity_keys.py`, `test_identity_database_outage.py`, `test_db.py`, `test_openapi.py` stay green. A test needs a `Fetches` whose call moves `FakeClock` past the cap before it raises. | fixed in 703e33f (orchestrator checked: `test_keys_a_fetch_that_runs_past_the_cap_does_not_serve_the_copy`) |
| Q2 | minor | `test_identity_keys.py` stale-cap tests and `test_keys_at_the_route_a_stale_copy_serves_until_the_cap_then_503` | The two edges of the stale window are never hit exactly. The tests jump from `L + 1` to `M + 1` (the route test to `L + 1 + M`), so `<` vs `<=` at `M` and at `L` is not pinned. The brief's rule is `a < M` served, `a >= M` refused. | Scratch copy: `age < KEY_MAX_STALE_SECONDS and kid in current.keys` to `age <= KEY_MAX_STALE_SECONDS ...`, then separately `age < KEY_LIFETIME_SECONDS:` to `<=` in `signing_key`. Both stay green. Add lookups at `a = M - 1` (served), `a = M` (refused), `a = L` (stale path). | fixed in 703e33f (edges test; both cap checks must move to turn it red, recorded in the Fix pass) |
| Q3 | minor | `service.py` `raise AppError(...) from None`; `test_identity_database_outage.py` | The brief says to raise `from None` so no chain reaches a handler that logs tracebacks. No test observes it: the AppError handler does not log the chain, so the criterion-2 "no traceback" check cannot see it. A later handler change would start logging the driver text (host, user) with no test going red. | Scratch copy: remove `from None` in `get_user_session`. Every test stays green. A direct test would drive the `get_user_session` generator with a fake session factory and assert `exc.__cause__ is None and exc.__suppress_context__`. | fixed in 703e33f (`test_outage_the_503_carries_no_exception_chain`) |
| Q4 | minor | `tests/integration/conftest.py` `sign_up` | Criterion 16 says `sign_up` uses the check. The pure function is well tested (mutations below), but the wiring is not: if `assert message is None, message` were dropped or inverted, only the real clock-skew case would notice, and no test creates one. This is by design (no extra sign-ups), so it is a known limit, not a defect. | Inspect: nothing in `tests/integration` fails if `sign_up` stops asserting. The Build log's `-0.0 s`/`-0.1 s` lines show the call runs, not that it asserts. | accepted as is (no extra sign-ups, by design) |
| Q5 | minor | `test_identity_database_outage.py:249` (20 concurrent, `POOLED_LIMIT_SECONDS = 8`); `test_identity_keys.py` `test_keys_a_stale_copy_is_served_at_once_while_another_caller_refreshes` | Margins. The measured slowest request is about 6.0 s against 8 s: 3 s pool wait plus 3 s connect, so the margin is about 2 s on a loaded laptop (CI shares the runner with the web build). The key test uses `time.sleep(0.2)` to let the refresh start and asserts `< 0.1` s for a dict lookup. Both fail in the safe direction (false red, not false green) and have hard stops (15 s thread join), but they are the likeliest flakes in this change. | Run the unit suite under load (`stress`, or several `pytest -n` runs) and watch the 20-concurrent test. Consider 10 s for the pooled bound and a `threading.Event` set from inside the fake fetch instead of the 0.2 s sleep. | accepted as is (fails safe, hard stops exist) |
| Q6 | note | `_jwt.py` `signing_key`, unknown `kid` on a stale copy | The unknown-`kid` path on a stale copy still calls `_refresh(wait=True)`: a forged-`kid` caller waits behind a running fetch (up to about 7 s) rather than getting 503 at once. The brief (item 2 and criterion 9) says "a running fetch ... gives 503 `auth_unavailable`". The outcome is the same after the wait, and it was the behaviour for every past-lifetime copy before T030. Criterion 9's test covers failing fetch and back-off only, not the running-fetch case, and no test mixes a forged `kid` with a stalled fetch on a stale copy (the existing forged-`kid` trickle test uses a fresh copy). Not a regression; recorded so the orchestrator can decide whether the brief or the code is right. | Scratch copy: `kid in current.keys` removed from the stale condition, and the test run is still green (the two paths are equivalent for an unknown `kid`; that mutation is harmless). | accepted as is (predates T030) |
| Q7 | note | integration layer | The classifier table builds its exceptions by hand. I checked the premise against the real driver on the local stack: a `statement_timeout` is `OperationalError` 57014 (not invalidated) and a `pg_terminate_backend` is `OperationalError` 57P01 (invalidated); a wrong password, user or database each give `OperationalError` with `sqlstate None`. All map to 503. No automated integration test covers 57014 or a login rejection, but the brief did not ask for one. | Run `set statement_timeout = 100; select pg_sleep(2)` as `aibos_api` through `create_engine`, then `is_database_unavailable(exc)` is `True`. | note, no change |

What I checked and found sound:

- **Coverage of criteria 1 to 17.** Each criterion has a test at the layer `testing.md` assigns: classifier table (23 rows, built with `DBAPIError.instance`), the route with a refused port, a silent listener and a fake session, key tests with a fake clock and fetch plus the raw TCP server, real-stack integration for 6a to 6d, the skew function, and the OpenAPI description. The new unit file is under `apps/api/tests`, in `testpaths`, so `make test` collects it (459 passed in the Build log). `tests/integration` is run by the `integration` stage.
- **Mutations I ran myself in a scratch copy, all went red where the builder said or better.** Red: stale log adds `kid` or `age` fields (`test_keys_each_stale_serve_logs_one_warning_with_fixed_fields`); stale serve log removed (same test); stale path with `wait=True` (`test_keys_a_stale_copy_is_served_at_once_while_another_caller_refreshes`); stale path goes straight to `_refresh(wait=True)` (4 tests); service log gains `detail` or `exc_info=True`, or the driver's text replaces its class name (`test_outage_a_refused_database_is_503_with_the_health_body_and_a_clean_log`); `ProgrammingError` classified unavailable (the 42501 and 42P01 rows, plus `test_outage_a_permission_denied_or_a_deadlock_stays_a_500[42501-permission-denied]`); dropping 57, 53, `UnsafeDatabaseRole`, the pool `TimeoutError` or `connection_invalidated` each turns exactly the matching rows red; skew sign flipped and `<=` to `<` (`test_clock_skew_*`). Survivors are Q1 to Q3 plus two equivalent mutations (`kid in current.keys` dropped; returning the stale key after a successful refresh, which cannot differ because `_refresh` raises for a removed key first).
- **42501 stays 500.** Covered at three levels: the classifier row, the fake-session route test, and 6c against the real database, which asserts the SQLSTATE seen is `['42501']` and a 500 `internal_error`. I saw the SQLSTATE in the run output.
- **6b does not race.** It polls `pg_stat_activity` (admin connection, `usename = 'aibos_api'`, `state = 'active'`, query text holding the unique literal) until exactly one row, with a 10 s deadline, then kills the proxy. The polling query cannot match itself because of the `usename` filter. The statement is `pg_sleep(3)`, so there is a 3 s window and the kill cannot land after it ended. The follow-up request gets 200 (`pool_pre_ping`). The whole scenario has a 25 s hard stop. Output of my run: the `/v1/probe-slow` request logged `database unavailable`, `error: OperationalError`, 503.
- **Hard stops.** Criterion 3 unit tests use a 15 s thread join; the integration scenarios use `run_bounded` (25 s). A missing timeout fails instead of hanging.
- **Shared stack.** No new sign-ups (the new integration tests use `auth_users`, and the skew tests use `jwt.encode`); no superuser on a user path (probe routes run as `aibos_api` through `create_app`); no real provider or model calls; the new tests need no cleanup because they write no rows.
- **Not edited.** `git diff 4af59f3..c2b352d` removes only: the renamed key test (criterion 8), the `in (500, 503)` line (6d), the skew lines in `sign_up`, and a `typing` import. `test_token_every_refusal_is_a_401_while_the_database_is_unreachable` and the other existing key tests are untouched. The conftest change is confined to `sign_up`, `token_skew_seconds`, `token_clock_skew` and the `clock_skew` fixture, as the brief allows.
- **Runs.** Unit files (118 tests) passed in the scratch copy; `tests/integration/test_identity.py` passed once in the worktree: 23 passed, 1 skipped (the existing `JWT_SECRET` skip). I did not run `make verify` in full and ran the integration file once, so the Build log's second run is its own evidence.

Verdict: **ready** (0 blocker, 0 major, 5 minor, 2 note). The tests would catch the bugs that matter here (a 42501 turned into a 503, a wide classifier, a leaked driver message or field, a missing bound, a blocking stale path, a merged key set, a skew sign error). The gaps are the untested cap re-check (Q1), the unpinned cap edges (Q2) and the unobserved `from None` (Q3); none needs more than one small unit test.

---

## Verification — written by `verifier`

Verified at head `20aa8f9` on 2026-11-28. Node 24.22.3 via `nvm use 24` (the default shell had Node 20, so the first `make verify` stopped at doctor with "Node 24 is required"; that is the environment, not the task). Integration runs used: 2 (the one inside `make verify`, then `tests/integration/test_identity.py` once). Scratch copies for mutations are outside the worktree; the worktree is untouched.

### `make verify` (second attempt, Node 24)

```
$ make verify
== doctor ==      all required tools present (node v24.22.3, pnpm 12.23.0, docker, supabase 3.4.0)
== lint ==        All checks passed!
== typecheck ==   (no errors)
== imports ==     (pass)
== test ==        473 passed, 1 warning in 56.23s      (api unit)
                  packages/api-contracts 5 passed; packages/ui 7 passed; apps/web 125 passed
== secrets ==     (pass)
== integration == 137 passed, 1 skipped, 1 warning in 16.48s
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==     contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==         SKIP LLM replay - not implemented yet, delivered by T104
== build ==       next build ok (routes /he, /en)
RESULT: pass
```

The two `SKIP` lines are not passes. The 1 integration skip is the existing `JWT_SECRET` skip in `test_identity_an_hs256_token_signed_with_the_stacks_real_jwt_secret_is_refused` (not T030). No `aibos_queue` failure occurred.

### Per criterion

| # | Result | How it was run, and what it showed |
|---|---|---|
| 1 | PASS | `pytest tests/test_db.py`: all 23 `test_db_database_unavailable_classifier[...]` ids PASSED (9 true rows, 14 false rows, as listed in the brief). Mutation "classifier widened to `SQLAlchemyError`" (scratch): red on `[40P01-deadlock]`, `[40001-serialization]`, `[55P03-lock-not-available]`, `[42501-insufficient-privilege]`, `[42P01-undefined-table]`, `[23505-unique-violation]`, `[22012-division-by-zero]`, `[25P03-...]`, `[interface-error-not-invalidated]`, and `test_outage_a_permission_denied_or_a_deadlock_stays_a_500[42501...]`/`[40P01...]`. Mutation "drop the `sqlstate is None` branch": red on `[operational-no-sqlstate]` plus the three outage tests (refused, never-answers, 20 concurrent). Mutation "add `OSError` to classifier": red on `[builtin-timeout-error]`, `[connection-error]`, `[os-error]`, `test_outage_a_provider_error_in_a_route_body_is_not_a_database_outage`. |
| 2 | PASS | `test_outage_a_refused_database_is_503_with_the_health_body_and_a_clean_log` PASSED. Red on `main` (scratch copy of `4af59f3` src + this branch's tests): `AssertionError: {"error":{"code":"internal_error","message":"Internal server error.",...}}` with 500, and the log shows the traceback with `connection to server at "127.0.0.1", port 1 failed`. Mutation "remove `from None`": red on `test_outage_the_503_carries_no_exception_chain`. I did not separately read the printed warning line (my `-s` grep caught nothing); the field set, the sentinel/host/port absence and "no traceback" are asserted inside that test, which passes. |
| 3 | PASS | `test_outage_a_database_that_never_answers_is_503_in_under_five_seconds` and `test_outage_twenty_concurrent_users_against_a_silent_database_each_get_503_in_time` PASSED. On `main` the same tests show 500 after 3.02 s and 20 concurrent 500s, so they bite. I did not re-measure the maximum latency; it is in the Build log. |
| 4 | PASS | `test_outage_a_failure_at_any_point_of_the_user_scope_is_503[open,pool,context-statement,route-statement,commit]`, `..._stays_a_500[42501,40P01]`, `..._routes_own_app_error_is_not_changed`, `..._provider_error_in_a_route_body_...` PASSED. Mutation "catch only around opening the scope" (scratch): red on `[route-statement]`, `[commit]` (plus the bypass-log and exception-chain tests, which my hand-written mutation also changed). Mutation "OSError in classifier": see 1, the `ConnectionError` route case goes red. |
| 5 | PASS | `test_outage_a_refused_token_is_still_401_while_the_database_is_down` PASSED; the existing `test_token_every_refusal_is_a_401_while_the_database_is_unreachable` is in `test_identity_tokens.py` and passes (200 passed across the five unit files). It is unedited (diff `4af59f3..HEAD` of that file is empty: the file is not in the changed list). |
| 6a | PASS | `tests/integration/test_identity.py::test_identity_database_down_gives_503_within_5_seconds_and_200_once_it_is_back` PASSED (real stack, real token). |
| 6b | PASS | `..._a_connection_dropped_while_the_routes_statement_runs_is_503` PASSED. |
| 6c | PASS | `..._a_real_permission_denied_in_the_transaction_stays_a_500` PASSED. |
| 6d | PASS | `..._database_down_at_startup_the_app_starts_then_refuses`: source now asserts `me.status_code == 503` and code `database_unavailable`; test PASSED. |
| 7 | PASS | `test_keys_the_stale_cap_is_one_token_lifetime` PASSED. |
| 8 | PASS | `test_keys_after_their_lifetime_with_auth_down_a_known_key_is_served_until_the_cap` PASSED (renamed). Mutation "cap removed" (`< 1e12`, no `>= M` check): red on that test, `..._edges_of_the_stale_window_are_exactly_l_and_m`, `..._a_fetch_that_runs_past_the_cap_...`, `..._cap_counts_wall_time_too_...`, `..._wall_clock_that_runs_backwards_...`, `..._at_the_route_a_stale_copy_serves_until_the_cap_then_503`. |
| 9 | PASS | `test_keys_an_unknown_kid_is_never_served_from_a_stale_copy` PASSED. |
| 10 | PASS | `test_keys_a_successful_fetch_replaces_the_copy_whole` PASSED. Mutation "merge new keys into the old copy": red on it, on `..._a_rotated_key_is_found_after_the_cooldown_with_one_more_fetch` and `..._lost_the_race_to_a_replacing_fetch_...`. Mutation R1 no-drop (keep the copy when Auth answers with no usable key): red on `test_keys_an_answer_with_no_usable_key_is_not_an_outage_so_the_copy_is_dropped[empty-keys]` and `[rsa-only]`. |
| 11 | PASS | `test_keys_a_stale_copy_is_served_at_once_while_another_caller_refreshes` PASSED. Mutation "blocking acquire in the stale path" (`wait=True`): red on it and on `..._lost_the_race_to_a_replacing_fetch_...`. |
| 12 | PASS | `test_keys_each_stale_serve_logs_one_warning_with_fixed_fields` PASSED. |
| 13 | PASS | `test_keys_at_the_route_a_stale_copy_serves_until_the_cap_then_503` PASSED (red under the cap-removed mutation). |
| 14 | PASS | The existing key, token, cooldown, back-off, bad-body, silent-server and forged-`kid` tests all pass (`test_identity_keys.py` + `test_identity_tokens.py` in the 200-passed run). |
| 15 | PASS | Five `test_clock_skew_*` tests PASSED in the real run (23 passed, 1 skipped, 1.50 s). Mutation "drop `abs()`" in a scratch copy of `tests/integration`: 2 failed, 5 passed: `test_clock_skew_a_token_from_the_past_names_the_skew_with_its_sign` and `test_clock_skew_just_past_the_leeway_is_skew`. |
| 16 | PASS | `sign_up` calls `token_clock_skew(token, now)` (`tests/integration/conftest.py:302`); the sign-up using tests in the 23-passed run and the 137-passed integration stage pass. I did not read the Build log's recorded skew value. |
| 17 | PASS | `test_the_identity_route_declares_its_errors_and_a_bearer_scheme` PASSED. `make contract-check`: `in sync (openapi.json, src/schema.ts)`. `git diff 4af59f3..HEAD -- packages/api-contracts` changes exactly two lines, both the 503 description text: "Sign-in or the database is temporarily unavailable; error.code is auth_unavailable or database_unavailable." |
| 18 | PASS | `grep -n "even a known" apps/api/README.md` finds nothing (exit 1). README diff has exactly three hunks (access-token paragraph, `database_unavailable` row, `GET /v1/me` paragraph). |
| 19 | PASS | `make verify` pass (above). `git diff 4af59f3..HEAD -- apps/api/src/aibos_api/core/health.py` is empty (0 lines). `bypass_refusal(facts: RoleFacts) -> str | None` and `refuse_bypass_role(dbapi_connection: Any, connection_record: Any) -> None` unchanged; the `core/db.py` diff only adds imports and `is_database_unavailable` at the end. Mutations 1, 4, 8, 10, 11, 15 re-run by me: all red as named above. Changed files are the brief's list plus the task file. |

### Live demo

Not done against a running API with a real token. Local Auth tokens exist only for the two sign-ups the integration fixture makes and deletes at the end of a run, and making another sign-up would spend the shared 30-per-5-minutes budget. What I saw instead is the integration test `test_identity_database_down_gives_503_within_5_seconds_and_200_once_it_is_back`, which uses a real token and the real stack and passed: `/v1/me` is 503 `database_unavailable` with the database unreachable, 200 after it is back.

### Two unlisted things a user would do

1. Ran the brief's outage tests against the `main` source (`4af59f3`): they fail with 500 `internal_error` and a logged traceback that names `127.0.0.1` port 1. This proves the new tests are not vacuous and shows the leak the change closes.
2. Re-ran the whole unit set for the changed files together (`test_db`, `test_identity_database_outage`, `test_identity_keys`, `test_openapi`, `test_identity_tokens`): 200 passed, so the new outage and stale-key code did not disturb the neighbouring token tests.

### Not verified

- A running API served live with a real token (see Live demo).
- The measured maximum latency of the 20-concurrent test and the recorded clock-skew value (read from the Build log only).
- Flakiness across repeated runs of the timing tests: the integration file ran once in `make verify` and once alone (both green); the unit timing tests ran in `make verify` and twice more with the mutation runs (all green when unmutated).
- Task tag `security`: I did not check the security-reviewer's sign-off beyond the Review section existing; that is the orchestrator's DoD line.

### Definition-of-done lines not met

- Every acceptance criterion shown working with evidence: met (criteria 1 to 19 above).
- `make verify` passes: met (`RESULT: pass`).
- Tests, review panel, scope, no secrets, docs updated: met per the Review section and the diff.
- Still open, as expected before merge: "Pull request merged with green CI", "board row moved to `done`", and the Outcome section. These are the orchestrator's and are not met yet.
- Tag `security`: "Authorization is checked server-side and tested for wrong user / wrong business" and "untrusted input abuse test" are not part of this task's scope (no new authorization surface; the existing T007 tests cover them). I did not re-run the tenant-isolation suite, which is a `SKIP` (T009).

---

## Outcome — written by the orchestrator

Draft by the T030 task session. The orchestrator owns the board, `HANDOFF.md`, row numbers and
the merge; nothing below has been applied to `tasks/BOARD.md` or `HANDOFF.md`.

- Merged as: (to be filled in by the orchestrator)
- Follow-up tasks created: none yet. Proposed rows (numbers are the orchestrator's):
  - **User-transaction deadline** (`security`, depends on T030): a wall-clock bound on a user
    transaction, so a connection that goes silent mid-statement answers 503
    `database_unavailable` within about 5 s, like `/health`'s 4 s check. Today only TCP keepalive
    (about a minute) and `tcp_user_timeout` (Linux only) notice it; T008's `statement_timeout` is
    server-side and does not help on a silent network. (Brief open question 2.)
  - **Re-decide the stale-key cap for the hosted JWKS** (`security`, Phase 5 / M4, before the
    hosted Auth goes live): `KEY_MAX_STALE_SECONDS = 3600` was accepted only because Auth is on
    loopback before Phase 5. Whoever holds a stolen key has a reason to cause the outage. Could be
    a risk row in `docs/plan/mvp_dev_plan.md` instead of a board row. (Security S3.)
  - Minor, optional: an unknown `kid` on a stale copy waits behind a running fetch instead of an
    instant 503 (QA Q6; behaviour predates T030, result is the same).
- Notes for other briefs (not rows):
  - T028: treat 503 `database_unavailable` from `/v1/me` exactly like `auth_unavailable`: show
    the localized error state, never sign the user out.
  - T008: a `statement_timeout` (57014) on a user route now answers 503 `database_unavailable`
    (logged with `driver_error: QueryCanceled`).
  - First route that writes: a connection lost during commit answers 503, but the commit may have
    landed. Such a route needs its idempotency key before a client retries on that 503 (security
    review note).
  - Optional docs: add Supabase's signing-key rotation, revocation and cache facts (brief
    "Decision") to `docs/references/supabase-local.md`; left out because T020 may edit it.
- Docs, rules or skills changed because of what we learned: `apps/api/README.md` (access-token
  paragraph with the stale-key rules, the cap and the restart lever; the `database_unavailable`
  row; `GET /v1/me` may answer 503 `database_unavailable`). No rule or skill changed.
- Proposed `HANDOFF.md` lines:
  - T030 done: a database outage on a user route is 503 `database_unavailable` (narrow
    classifier `core.db.is_database_unavailable`; 42501 and other bugs stay 500). While Auth is
    down, a known signing key is served from a stale copy for up to 1 hour (wall and monotonic
    clock), never an unknown `kid`; Auth answering "no usable key" drops the copy. Restarting the
    API makes key lookups fail closed until Auth is back.
  - Owner-visible trade: during an outage of our path to Auth, a key revocation can take up to
    60 minutes to reach the API, instead of 5. Re-decide before hosted Auth (Phase 5).
  - The clock-skew hint in `tests/integration/conftest.py` is now a tested pure function.

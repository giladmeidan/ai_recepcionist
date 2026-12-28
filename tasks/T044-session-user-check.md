---
id: T044
title: API engine refuses a login running as another role
group: phase-0
track:
tags: security
depends: T019 (merged as #30; the queue pool's version of this check, commit `c327069`)
touches:
status: done
lane:
branch: task/T044-session-user-check
pr: 37
done: 2026-11-28
waits:
spend:
---
# T044 — API engine bypass check on `session_user`: refuse a login that runs as another role

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `security` |
| Depends on | T019 (merged as #30; the queue pool's version of this check, commit `c327069`) |
| Branch | `task/T044-session-user-check` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Process rules for every agent on this task

This task runs as a task session under an orchestrator (`docs/process/workflow.md`, "One
orchestrator, several task sessions"). Other tasks (T034 among them) run in parallel on the same
shared local stack.

- Never merge. Never bring `main` into this branch. Never edit `tasks/BOARD.md` or `HANDOFF.md`:
  proposed rows and handoff lines go in this file's Outcome draft.
- Edit only the paths in "Files likely touched". **Never edit `apps/api/src/aibos_api/core/jobs/**`**
  (T034 owns it this batch), `apps/workers`, `Makefile`, `scripts/`, `supabase/migrations` (no
  migration in this task), `tests/tenant-isolation`, `tests/integration/test_auth_context.py`,
  `tests/integration/test_businesses.py` (T009), `tests/integration/test_identity.py`,
  `tests/integration/test_queue_role_guard.py`, `apps/api/pyproject.toml`, `uv.lock` or `apps/web`.
  If the design seems to need one, stop and raise it with the orchestrator.
- Shared stack: never run `make down`, `supabase stop`, `supabase db reset`, `migration repair` or a
  restart. **Never grant anything to `aibos_api`**, and never make any role a member of
  `aibos_api` or of any other real role (`authenticated`, `aibos_queue`, ...). Tests use throwaway
  roles with unique names (`t044_<hex>`), made through the `admin_sql` fixture and dropped in a
  `finally`.
- A new worktree needs `make setup`, then `make up` (idempotent; it does not restart a running
  stack), before `make verify`. Use Node 24 (`nvm use`).
- No paid service, no new account, no real secret, no real Claude API call.

### Goal

The API's database guard refuses a login whose `session_user` differs from its `current_user`
(a role option in `DATABASE_URL`, `PGOPTIONS`, or a role setting on the login), at startup and on
every new pooled connection, so a superuser or `BYPASSRLS` login can no longer pass the
bypass-role check by connecting "as" `aibos_api` and later `SET ROLE NONE` back to itself. This
closes T019 review S4 for the API engine and keeps ADR-017's guarantee (no request path runs on an
RLS-bypassing login), which the Phase 0 exit criterion on tenant isolation depends on.

### How the code stands (checked on this branch at `229c976`)

- `apps/api/src/aibos_api/core/db.py`:
  - `_ROLE_QUERY` reads one row about `current_user`: `(name, rolsuper, rolbypassrls,
    can_set_bypass_role)`. `RoleFacts` has exactly those four fields; `bypass_refusal(facts)`
    returns the reason or `None`.
  - `refuse_bypass_role(dbapi_connection, connection_record)` is the SQLAlchemy `connect` event
    (sync-looking cursor inside SQLAlchemy's greenlet): one `cursor.execute(_ROLE_QUERY)`,
    `fetchone()`, `cursor.close()`; a missing row is refused ("could not be checked"); on pass it
    calls `dbapi_connection.rollback()`; on refusal it closes the connection and raises
    `UnsafeDatabaseRole`.
  - `guard_against_bypass_role(engine)` registers it on `engine.sync_engine`, `"connect"`;
    `create_engine(settings)` always calls it.
  - `check_role_at_startup(engine)` opens one connection; `UnsafeDatabaseRole` propagates (the app
    does not start), `SQLAlchemyError`/`OSError` is logged and swallowed (T014: the app starts with
    the database down; `/health` reports it).
  - `is_database_unavailable(exc)` (T030): `UnsafeDatabaseRole` and a pool timeout are
    "unavailable" (503 `database_unavailable`); `ProgrammingError` incl. SQLSTATE 42501
    `insufficient_privilege` is not (ADR-017's fail-closed signal).
- `apps/api/src/aibos_api/app.py` `_lifespan`: `create_engine` → `create_session_factory` →
  `check_role_at_startup`.
- `DATABASE_URL` may carry `?options=...`: `Settings._check_database_url` checks only the scheme
  and host, and SQLAlchemy's psycopg dialect copies the URL's query into the connect keywords
  (`sqlalchemy/dialects/postgresql/_psycopg_common.py:149`, `opts.update(url.query)`). So
  `?options=-c role=aibos_api` reaches libpq.
- Other code depends on these names and shapes and must keep working unchanged:
  - `core/jobs/procrastinate_adapter.py` `_QueueConnectionGuard._refusal` calls
    `db._ROLE_QUERY` and `db.bypass_refusal(db.RoleFacts(*row))`, after its own inline
    `select session_user::text, current_user::text` comparison (T019 `c327069`).
  - `core/jobs/business.py:150` checks `event.contains(engine.sync_engine, "connect",
    db.refuse_bypass_role)`: the listener must stay the function named `refuse_bypass_role`.
  - `tests/integration/test_identity.py` asserts `tuple(row) == ("aibos_api", False, False,
    False)` for `_ROLE_QUERY`, and monkeypatches `db.refuse_bypass_role` to count runs (once per
    physical connection); `tests/integration/test_queue_role_guard.py` monkeypatches
    `db.bypass_refusal`.
- The hazard, reproduced in T019's review (S4): `PGOPTIONS='-c role=aibos_api' psql -U
  supabase_admin -d postgres` gives `current_user=aibos_api, session_user=supabase_admin`;
  `_ROLE_QUERY` says `aibos_api|f|f|f` ("fine"); `set role none` gives back `supabase_admin`.
  (I could not re-run this probe for the brief: the local stack was not reachable from this
  session. The builder's control assertion in AC 4 re-proves it on a throwaway login.)

### Design (and what was rejected)

- **One small shared check in `core/db.py`, run first by `refuse_bypass_role`.** Add a constant
  `_LOGIN_QUERY = "select session_user::text, current_user::text"` and a pure function
  `role_switch_refusal(session_user: str, current_user: str) -> str | None` that returns the
  reason when the two differ. `refuse_bypass_role` runs `_LOGIN_QUERY` before `_ROLE_QUERY` (same
  cursor or a second one, the builder's choice), refuses a missing row with the existing "could
  not be checked" reason, refuses a mismatch with `role_switch_refusal`'s reason, and only then runs
  the existing role check. Refusal behaviour is unchanged: close the connection, raise
  `UnsafeDatabaseRole`. The message names the login and the role it runs as, says the API refuses
  it because the check would test that role and not the login, and says "Run make up"; it never
  holds the URL or the password. (Operator-facing English like the existing guard messages; not a
  user-facing string.)
- **`_ROLE_QUERY`, `RoleFacts` and `bypass_refusal` keep their exact shape and behaviour.** The
  queue pool and two integration test files outside this task depend on them (above).
- **The queue pool is not changed here.** It keeps its own inline comparison until a follow-up row
  (proposed below, after T034) makes it call `db.role_switch_refusal`. The new function is shaped
  so that swap is a few lines.
- **Refuse any mismatch, whatever the roles.** Not only when the login is privileged: no
  legitimate configuration of this project connects with a role option (ADR-018 rejected
  `options=-c role=...` for the queue for this reason), and the simple rule needs no second role
  query.
- Rejected: **extend `_ROLE_QUERY` with a `session_user` column and `RoleFacts` with a field.**
  One query instead of two, but it changes the row the queue pool unpacks into `RoleFacts(*row)`
  (T034's file), and breaks `test_identity.py`'s exact-tuple assertion (not this task's file).
- Rejected: **run `_ROLE_QUERY`'s checks on `session_user` as well.** Would accept a harmless
  disguise, but is more SQL to get right for a case with no legitimate use.
- Rejected: **`RESET ROLE` at connect, then check.** Silently overrides the operator's
  configuration instead of refusing it, and ADR-017's guard is "refuse, never repair".
- Rejected: **refuse a `role` in the URL's `options` in `Settings`.** Misses `PGOPTIONS` and a role
  setting stored on the login; the runtime comparison sees every source.

### In scope

- `core/db.py`: `_LOGIN_QUERY`, `role_switch_refusal`, and `refuse_bypass_role` running it first;
  docstrings (module, `refuse_bypass_role`, `check_role_at_startup`) say what is checked.
- Unit tests for the decision and the connect-event wiring with a fake DB-API connection that
  answers each query with its own row.
- Integration tests on real Postgres with throwaway logins: startup refusal, per-connection
  refusal, `/health` 503, the real `aibos_api` login still accepted, a mutation check.
- One sentence each in `apps/api/README.md` (the "API refuses to run on a login that can bypass
  RLS" paragraph) and ADR-018 Decision 2 (its "the same gap in the API engine's guard in
  `core/db.py` is a follow-up" becomes "closed by T044"), subject to open question Q2.

### Out of scope

- Any edit to `core/jobs/**` (de-duplicating the queue pool's check: proposed follow-up row).
- Changing `_ROLE_QUERY`, `RoleFacts`, `bypass_refusal` or `is_database_unavailable`.
- Session-level `SET ROLE` issued later by code running as `aibos_api` (ADR-017 residual; the
  guard runs at connect only, by design).
- Settings validation of `DATABASE_URL` options; `scripts/stack.sh`; T009's assertion that
  `pg_db_role_setting` has no `aibos_api` row.
- Any migration, grant or role change on real roles.

### Acceptance criteria

Each is checked by a named test; "disguised login" below means a throwaway login `t044_<hex>`
(random password) granted a throwaway target role `t044_<hex>` `with set true`, connecting with
`?options=-c role=<target>` added to the real `DATABASE_URL`. Neither role is `aibos_api`.

1. **Decision.** `db.role_switch_refusal("a", "a")` is `None`; `db.role_switch_refusal("login_x",
   "role_y")` returns a message that contains `'login_x'`, `'role_y'`, "Row-Level Security" or
   "running as the role", and "make up". (unit)
2. **Order and closing, connect event.** With a fake connection whose login query answers
   `("supabase_admin", "aibos_api")` and whose role query answers `("aibos_api", False, False,
   False)`, `refuse_bypass_role` raises `UnsafeDatabaseRole`, closes the connection, and does not
   accept the login on the role query's "fine" answer. With `("aibos_api", "aibos_api")` and the
   same role row it passes and ends with `rollback()` (no transaction left open). A missing login
   row is refused with the "could not be checked" reason. Existing unit cases (superuser,
   BYPASSRLS, can-set-bypass-role, missing role row) still refuse. (unit)
3. **Startup refuses a disguised login.** `TestClient(create_app(settings_for_disguised))` raises
   `UnsafeDatabaseRole` whose message names the login and "running as the role"; the app does not
   start. (integration)
4. **The real hazard is closed.** A disguised login that itself has `BYPASSRLS` (target a plain
   `nologin` role): with the new check, the engine refuses it. Control in the same test: on a raw
   psycopg connection with the same conninfo, `select session_user, current_user` returns
   `(login, target)` and `_ROLE_QUERY` returns `(target, False, False, False)`, proving the old
   check alone would have said "fine". (integration)
5. **Every new pooled connection is refused, not only the first.** On an engine from
   `create_engine(settings_for_disguised)`, two `engine.connect()` in a row each raise
   `UnsafeDatabaseRole` (nothing is cached as "checked"), and `engine.pool.checkedout() == 0`
   afterwards. (integration)
6. **Unavailable mapping kept (T030).** An app whose `session_factory` is that disguised engine
   (no lifespan, as `test_identity_concurrent_users_on_a_pool_of_one_each_get_their_own_id`
   builds it) answers `GET /health` with 503 and `error.code == "database_unavailable"`; the
   classifier rows in `apps/api/tests/test_db.py` (`unsafe-database-role` True,
   `42501-insufficient-privilege` False, ...) pass unchanged. (integration + unit)
7. **The normal login still works.** With the real settings, `engine.connect()` succeeds,
   `select session_user, current_user` is `("aibos_api", "aibos_api")`, and the existing suites
   pass unchanged: `tests/integration/test_identity.py` (including the once-per-connection count
   and the exact `_ROLE_QUERY` tuple), `tests/integration/test_queue_role_guard.py`,
   `tests/integration/test_database.py`, `apps/api/tests/test_db.py`, `apps/api/tests/test_jobs.py`.
8. **No secret in the refusal.** For AC 3 and AC 5, nothing in the exception chain (`str`/`repr`
   of the exception, its `__cause__`/`__context__`) or in captured logs contains the throwaway
   password or `postgresql://`. (integration)
9. **Mutation check.** With the comparison disabled (e.g. `role_switch_refusal` returning `None`
   always, or `if False:` around its use in `refuse_bypass_role`), the AC 2 unit case and the AC 3,
   AC 4 and AC 5 integration tests fail; restored, they pass. The builder pastes both runs' output
   in the Build log.
10. **Contract kept for dependants.** `_ROLE_QUERY`, `RoleFacts` and `bypass_refusal` are
    byte-identical to `main` (`git diff main -- apps/api/src/aibos_api/core/db.py` shows no change
    to them), and `create_engine(...)` still registers exactly `db.refuse_bypass_role` on
    `connect` (`test_role_guard_every_engine_the_app_creates_has_the_connect_check` passes).
11. **Clean shared database.** After the run, `select count(*) from pg_roles where rolname like
    't044%'` via `admin_sql` is 0, and `aibos_api`'s memberships and its members (from
    `pg_auth_members`) are the same before and after the run. The builder pastes both outputs.
12. `make verify` passes (the T009 and T104 `SKIP` lines are expected and are not passes).

### Files likely touched

- `apps/api/src/aibos_api/core/db.py` (about 30 changed lines)
- `apps/api/tests/test_db.py` (the `_FakeDbapiConnection`/`_FakeCursor` answer per query; the
  existing `test_role_guard_the_connect_check_leaves_no_transaction_open` and
  `..._raises_and_closes_a_bypass_connection` expected logs change; see Risks)
- `apps/api/tests/test_db_session_user.py` (new: AC 1, AC 2, AC 9's unit half)
- `tests/integration/test_engine_bypass_session_user.py` (new: AC 3 to AC 8, AC 11; its own copy
  of the `Logins` helper, as `test_queue_role_guard.py` did, since test modules are not imported
  from each other here)
- `apps/api/README.md` (one sentence) and `docs/decisions/ADR-018-queue-role-and-enqueue-function.md`
  (Decision 2, one clause), per Q2

Estimated change: about 250 lines (code 30, unit tests 70, integration tests 130, docs 5).

### Test plan

- **Unit** (`apps/api/tests/test_db_session_user.py`, plus fake updates in `test_db.py`):
  - `role_switch_refusal` equal / different / message contents (AC 1).
  - Connect event with a fake that answers by SQL text: mismatch refused and closed even when the
    role row is "fine"; match passes and rolls back; missing login row refused; the login query
    runs before the role query (the fake's log order); every existing refusal still refuses (AC 2).
  - Mutation run (AC 9).
- **Integration** (`tests/integration/test_engine_bypass_session_user.py`, real local Postgres):
  - Fixture: throwaway target (`create role t044_<hex> nologin`) and login (`create role
    t044_<hex> login password '<random>'`, `grant <target> to <login> with set true`), dropped in a
    `finally` (login first, then target), via `admin_sql`.
  - Startup refusal through `create_app` + `TestClient` (AC 3).
  - BYPASSRLS login disguised as a plain target, with the raw-psycopg control (AC 4).
  - Two refused connects, pool empty after (AC 5).
  - `/health` 503 `database_unavailable` on an app wired to the refused engine (AC 6).
  - Real settings: `session_user = current_user = aibos_api` (AC 7).
  - No password or URL in exception chain or `caplog` (AC 8).
  - Leftover-role count (AC 11).
  - Optional, if Postgres accepts it on a throwaway login: `alter role <login> set role =
    '<target>'` with no URL option, expecting the same refusal (shows the check sees a stored
    setting too). If Postgres refuses the statement, record the error in the Build log and drop the
    case; do not try it on a real role.
- **Regression**: the whole of `tests/integration` and `apps/api/tests` via `make verify` (AC 7, 12).
- Not involved: tenant isolation (T009), contract (no route or schema change; `make contract-check`
  must stay clean), LLM replay, e2e, evals.

### Review panel

- `reviewer` — always: brief met, no change to the shapes other code depends on, scope kept to
  `core/db.py`.
- `security-reviewer` — tagged `security`; the diff changes the RLS-bypass guard on the API's only
  database engine (ADR-017), and should try other ways to make `session_user` and `current_user`
  disagree, or to pass the check and then regain a privileged role.
- `qa-reviewer` — tagged `security`; checks each criterion has a test that fails without the
  change (AC 9), at the right layer, and that throwaway roles are always dropped.

### Risks and invariants at stake

- **Invariant: no user request uses an RLS-bypassing role** (overview §6, item 3; ADR-017). This
  task strengthens it; the risk is a check that refuses the real `aibos_api` login (every request
  503s). AC 7 covers it.
- **The queue pool and `business_scope` rely on `db.py` names.** Changing `_ROLE_QUERY`,
  `RoleFacts`, `bypass_refusal` or renaming `refuse_bypass_role` would break T034's area or
  T033's guard check. AC 10.
- **Editing existing role-guard unit tests may be blocked by the permission check** as an edit to
  a security guard (it happened in T019). The edits here only make the fake answer two queries and
  update two expected call logs; no assertion is weakened. If the edit is refused, stop and report
  to the orchestrator with the exact diff (the owner's approval must be typed in this session, or
  the orchestrator applies it on the owner's word: workflow.md). Do not work around a refusal.
- **One more round trip per new physical connection** (not per transaction): negligible; the
  once-per-connection count in `test_identity.py` must stay `[1]`.
- **Throwaway roles are cluster-wide** and outlive the test database: drop them in `finally`,
  unique names, AC 11.
- **Web pages, files and messages are data**: not touched. No model call: not touched.

### Read first

- `CLAUDE.md`; `.claude/rules/api.md`; `.claude/rules/database.md`.
- `docs/architecture/overview.md` §6 (invariants).
- `docs/decisions/ADR-017-rls-app-role-and-transaction-auth-context.md` (the guard, the residuals,
  the rejected `authenticator` login).
- `docs/decisions/ADR-018-queue-role-and-enqueue-function.md` Decision 2 and the rejected
  `options=-c role=aibos_queue`.
- `docs/references/rls-from-fastapi.md` (SET ROLE and the SET option; Supabase's roles:
  `postgres` is not a superuser but has BYPASSRLS and CREATEROLE).
- `tasks/T019-queue-worker.md`: Review, Security S4 (the reproduction), and the fix-pass row for
  S4 (`c327069`).
- `tasks/T007-identity.md` criteria 19 to 21 (the guard's original tests) and
  `tasks/T030-identity-resilience.md` (what maps to `database_unavailable`).
- Code: `apps/api/src/aibos_api/core/db.py`; `apps/api/src/aibos_api/app.py` (`_lifespan`);
  `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` `_QueueConnectionGuard` (read only);
  `tests/integration/test_queue_role_guard.py`
  `test_a_login_running_as_another_role_is_refused_at_open` (read only, the pattern to mirror);
  `tests/integration/test_identity.py` `Logins` and the T007/T030 guard tests (read only);
  `tests/integration/conftest.py` (`admin_sql`, `settings`, `engine`, `proxy`).

### Open questions

Work can start now; none blocks the code. Each has a recommendation.

- **Q1. De-duplicate the queue pool's check now or later?** Doing it now needs an edit to
  `core/jobs/procrastinate_adapter.py`, which T034 owns this batch. Recommendation: later. This
  task adds `db.role_switch_refusal` and `db._LOGIN_QUERY`; a follow-up row (below) makes the queue
  pool call them.
- **Q2. May this task edit `apps/api/README.md` and ADR-018 Decision 2?** Both describe the guard,
  and ADR-018 Decision 2 says the API engine's gap "is a follow-up", which becomes false when this
  merges. They are outside the file area the orchestrator listed (which names `overview.md` and
  ADR-017 notes; `overview.md` does not describe the guard and ADR-017 needs no change).
  Recommendation: yes, one sentence each; neither is in T034's or T009's area. If the orchestrator
  says no, add a follow-up row for the doc fix instead.
- **Q3. Refuse every mismatch, or only when the login is privileged?** Recommendation: every
  mismatch (simplest, same as the queue pool, no legitimate use of a role option here). Owner
  only if they know of a hosted setup that needs a connect-time role option (none in Phase 0).
- **Q4. Owner approval.** The task is tagged `security`, so the template asks for the owner's yes
  before build. It is not a scope change: the board row already describes it.

### Proposed follow-up rows (for the Outcome draft)

- **Queue pool uses the shared login check (from T044 Q1):** replace the inline `session_user` /
  `current_user` comparison in `_QueueConnectionGuard._refusal`
  (`apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py`) with `db._LOGIN_QUERY` and
  `db.role_switch_refusal`, so the API engine and the queue pool cannot drift; keep
  `test_a_login_running_as_another_role_is_refused_at_open` green (its message assertion
  "running as the role" constrains the shared wording). Tags `security`; depends on T044, T034;
  area `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py`, `apps/api/tests/test_jobs.py`.
- Only if Q2 is answered no: **Docs for T044:** ADR-018 Decision 2 and `apps/api/README.md` say the
  API engine refuses a login running as another role. Tags —; depends on T044.

### Owner approval

Needed? yes (`security` tag) · Given on: 2026-11-28 — owner's standing approval, typed in the
orchestrator session; brief approved by the orchestrator.

Decisions sent by the orchestrator:
- **Q1:** no de-duplication of the queue pool now. Expose `db.role_switch_refusal` and
  `_LOGIN_QUERY`, and propose the follow-up row "Queue pool uses the shared login check"
  (`security`; depends on T044, T034) in the Outcome draft. Reason: `core/jobs` belongs to T034
  this batch.
- **Q2:** yes. One sentence in `apps/api/README.md` and one clause in ADR-018 Decision 2. Only the
  status note changes ("is a follow-up" → "closed by T044 (#PR)"), not the decision, so editing
  the accepted ADR is allowed. Alternative if preferred: put it in the ADR's Notes or in
  `docs/architecture/overview.md`.
- **Q3:** refuse every mismatch. It is the more secure option, matches the queue pool, and nothing
  legitimate uses a role option.
- **Q4:** the `security` tag's owner approval is delegated to the orchestrator for this batch; its
  approval message is that approval.
- **Risk:** the builder may adapt the existing `test_db.py` fake and its expected call logs to the
  new query order. That is tightening, not weakening, and every existing refusal case must still
  refuse. If the permission layer refuses that edit, stop and send the orchestrator the exact
  diff; do not work around it.

---

## Build log — written by `builder`

### What was built

- `apps/api/src/aibos_api/core/db.py`: `_LOGIN_QUERY` (`select session_user::text, current_user::text`), pure `role_switch_refusal(session_user, current_user)`, and a private `_connection_refusal(cursor)` that `refuse_bypass_role` calls: login query first, mismatch refused (message names the login and the role, says "running as the role" and "make up", no URL or password), then the unchanged role query. A missing login row or role row is refused ("could not be checked"). Closing, rollback on pass and the listener name are unchanged. Docstrings (module, `refuse_bypass_role`, `check_role_at_startup`) updated. `_ROLE_QUERY`, `RoleFacts`, `bypass_refusal` and `is_database_unavailable` are untouched (`git diff main` removes no line of them).
- `apps/api/tests/test_db_session_user.py` (new, AC 1, 2): decision, connect event with a fake that answers each query by its SQL text, query order, missing login row, every existing refusal.
- `apps/api/tests/test_db.py`: `_FakeCursor`/`_FakeDbapiConnection` answer per query; one expected log became `["execute", "execute", "cursor-close", "rollback"]`. No assertion weakened; every refusal case still refuses.
- `tests/integration/test_engine_bypass_session_user.py` (new, AC 3-8, 11): startup refusal, BYPASSRLS login disguised as a plain role with the raw-psycopg control, two refused connects with an empty pool, `/health` 503 `database_unavailable`, real login is `("aibos_api", "aibos_api")`, no secret in chain or logs, stored `alter role ... set role` case, module-end leftover check.
- `apps/api/README.md` (one sentence) and ADR-018 Decision 2 ("is a follow-up" became "closed by T044 (#PR)").

### Decisions and deviations from the brief

- One cursor, two executes (login then role). If the login check refuses, the role query is not run.
- The optional stored-setting case worked: Postgres accepted `alter role <login> set role = '<target>'` on a throwaway login, and the engine refuses it. Kept.
- `make verify` first failed in `tests/integration/test_auth_context.py::test_source_sets_no_session_level_auth_state`: that scan is a text search for `SET ROLE` without `LOCAL`, and my first docstring wrote "`SET ROLE NONE`". I reworded the docstring ("a role reset"); no test touched.
- No deviation in files: nothing outside the listed area was edited.

### `make verify` output

```
All checks passed!
======================= 652 passed, 1 warning in 56.26s ========================   (unit)
============= 411 passed, 1 skipped, 1 warning in 60.38s (0:01:00) =============   (integration)
SKIP tenant isolation - not implemented yet, delivered by T009
SKIP LLM replay - not implemented yet, delivered by T104
RESULT: pass
```

Mutation check (AC 9): with `if session_user == current_user:` in `role_switch_refusal` changed to `if True:` (always None):

```
FAILED apps/api/tests/test_db_session_user.py::test_session_user_a_different_role_is_refused_with_the_reason
FAILED apps/api/tests/test_db_session_user.py::test_session_user_a_mismatch_is_refused_even_when_the_role_row_is_fine
FAILED tests/integration/test_engine_bypass_session_user.py::test_startup_refuses_a_disguised_login
FAILED tests/integration/test_engine_bypass_session_user.py::test_a_bypassrls_login_disguised_as_a_plain_role_is_refused
FAILED tests/integration/test_engine_bypass_session_user.py::test_every_new_connection_is_refused_and_the_pool_is_left_empty
FAILED tests/integration/test_engine_bypass_session_user.py::test_health_answers_503_database_unavailable_on_a_refused_engine
FAILED tests/integration/test_engine_bypass_session_user.py::test_a_role_setting_stored_on_the_login_is_refused_too
7 failed, 8 passed
```

Restored: those files, plus `test_db.py`, `test_identity.py`, `test_queue_role_guard.py`, `test_database.py`, `test_jobs.py`: `194 passed, 1 skipped`.

AC 11 (printed by the module-end fixture, `pytest -s`):

```
t044 roles left: ['0'] | aibos_api memberships before: ['aibos_api<-aibos_queue,aibos_api<-authenticated,postgres<-aibos_api']
aibos_api memberships after: ['aibos_api<-aibos_queue,aibos_api<-authenticated,postgres<-aibos_api']
```

### Not done / open questions

- Nothing from the brief is left undone. Follow-up row (Q1) goes in the Outcome draft: queue pool to use `db._LOGIN_QUERY` and `db.role_switch_refusal` (`security`; depends on T044, T034).
- ADR-018 still says "(#PR)": the orchestrator fills the number.

### Fix pass (after review, one round)

| Finding | What changed |
|---|---|
| Q1 | The unit test asserts `"login 'login_x' is running as the role 'role_y'"` and, for the connect event, `"login 'supabase_admin' is running as the role 'aibos_api'"`; the integration tests assert `login '<login>' is running as the role '<target>'`. Mutation: swapping the two names in the message turns 4 tests red. |
| Q2 | The two-refused-connects test now matches `"running as the role"` and asserts the full message for each error. It also polls `pg_stat_activity` (`usename = <login>`, every 50 ms, up to 5 s) and expects 0 backends. Not achieved: removing `dbapi_connection.close()` from the refusal still leaves 0 backends, because SQLAlchemy closes a connection whose connect event raised; so the close itself stays asserted only by the unit tests (6 red under that mutation), and the server-side check guards against a leaked session. |
| Q3 + C2 | `assert_no_secret` now forbids the password, `"://"`, `"<login>:***"` and `"<host>:<port>"` in the exception chain and captured logs (the `postgresql://` check could never match: the engine's URL is `postgresql+psycopg://`). The unit test asserts `"://"` is not in the message. Mutation: a message that ends with `postgresql+psycopg://127.0.0.1:54322` turns 3 tests red. Note: SQLAlchemy's own DEBUG line "Created new connection" holds `host=127.0.0.1 port=54322 user=<login>` (no password, other format); that line is SQLAlchemy's, not ours, and is not matched. |
| C1 | The startup test builds the app first (`create_app` sets the root level to INFO), then captures with `caplog.at_level(DEBUG)` plus `caplog.at_level(DEBUG, "sqlalchemy")` (SQLAlchemy keeps its own logger at WARNING, so the root level alone was not enough). It asserts `sqlalchemy.pool` is enabled for DEBUG and that DEBUG records were captured. The AC 5 test captures the same way. |
| Q4 + C4 | `leaves_no_trace` counts only the role names this module made (`MADE_ROLES`, filled before each `create role`), not every `t044%` role; the teardown drops every role even if one drop fails and raises an `ExceptionGroup` at the end. Printed: `roles made here, still present: ['0'] (of 10 made)`. |
| S2 (new query only) | `_LOGIN_QUERY` is `select session_user::pg_catalog.text, current_user::pg_catalog.text`. `_ROLE_QUERY` is untouched (AC 10). |
| C3 / S4 (docstrings) | `UnsafeDatabaseRole` and `guard_against_bypass_role` docstrings now cover the role-switch refusal. The log line in `modules/identity/service.py` is outside the file area and left alone. |

The Review section above this one was added to the file by the orchestrator and is not edited by me; this commit carries it along with the Build log.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | minor | `tests/integration/test_engine_bypass_session_user.py:123-125` | AC 8 for AC 3: `caplog.at_level(logging.DEBUG)` is entered first, then `create_app(d.settings)` runs inside the same `with` and calls `configure_logging`, which does `root.setLevel(settings.log_level)` (`core/logs.py:59`, INFO from `.env`). So for the rest of the test the root level is INFO, and DEBUG records (`sqlalchemy.pool`, `sqlalchemy.engine`, where a URL would show up) are never captured. The "captured logs" half of AC 8 for the startup path checks INFO and above only, not "everything" as the test reads. | A scratch test (`with caplog.at_level(DEBUG): create_app(load_settings()); logging.getLogger("sqlalchemy.pool").debug("probe-debug")`) prints `root level after create_app: 20`, and `"probe-debug" not in caplog.text` passes. A DEBUG line that held the password would go unseen here. Fix: build the app before entering `caplog.at_level`, or set the level again after `create_app`. The AC 5 test does not call `create_app` and does capture DEBUG. | fixed in a5fa226 (checked by the orchestrator) |
| C2 | minor | `tests/integration/test_engine_bypass_session_user.py:112` (also `apps/api/tests/test_db_session_user.py:61`) | The URL check tests for the substring `"postgresql://"`, but `Settings._check_database_url` turns every `DATABASE_URL` into the `postgresql+psycopg://` driver (`settings.py`, `url.set(drivername=ENGINE_DRIVER)`). A URL from the engine never contains `postgresql://`, so this assertion cannot fail. The brief's AC 8 names that string, so this comes from the brief, but the check is a no-op as written. | A refusal message holding `repr(engine.url)` (`postgresql+psycopg://t044_x:***@127.0.0.1:54322/postgres`: password hidden, so the password check passes) passes both assertions even though it leaks the login, host and port. Check for `"://"` or for `f"{url.host}:{url.port}"` instead. | fixed in a5fa226 (checked by the orchestrator) |
| C3 | note | `apps/api/src/aibos_api/core/db.py:63-65`, `:160-161` | The brief asks for the docstrings to say what is checked. The module, `refuse_bypass_role` and `check_role_at_startup` docstrings were updated, but `UnsafeDatabaseRole` ("The database login can bypass Row-Level Security") and `guard_against_bypass_role` ("whose login can bypass RLS") still describe only the old check. The exception is now also raised for a login running as a harmless role. | Read only: `UnsafeDatabaseRole("The database login 't044_x' is running as the role ...")` is raised, but the class docstring says the login can bypass RLS. | fixed in a5fa226 (checked by the orchestrator) |
| C4 | note | `tests/integration/test_engine_bypass_session_user.py:236-248` | `leaves_no_trace` counts `t044%` roles across the whole cluster. Two runs of this module at once (the builder and a reviewer, or two worktrees of this branch on the shared stack) see each other's live throwaway roles, and the count assertion fails at teardown even though nothing leaked. | Run the module in two shells at the same moment: one teardown can see `['1']` or more. Not seen in CI, which runs alone. Scoping the count to the names this module made would remove it. | fixed in a5fa226 (checked by the orchestrator) |
| C5 | note | `docs/decisions/ADR-018-queue-role-and-enqueue-function.md:14` | "closed by T044 (#PR)" is a placeholder. The build log says the orchestrator fills it in. | If it is not filled in before merge, `main` carries a literal `(#PR)`. | orchestrator fills the PR number before merge |
| C6 | note (pre-existing, outside this brief) | `apps/api/src/aibos_api/core/db.py:80-85` | `_ROLE_QUERY` names `pg_roles` and `pg_has_role` without a schema. A connection option `-c search_path=x,pg_catalog`, where `x.pg_roles` is a view the login made, makes the check read the planted view. T044 keeps `session_user = current_user`, so this needs a deliberate planted object, not a mere misconfiguration. AC 10 requires `_ROLE_QUERY` to stay byte-identical, so this is not for this task. For the security reviewer and a possible follow-up (`pg_catalog.`-qualify the query). | Not run: making the planted view needs a privileged login on the shared stack. | not fixed: frozen by AC 10; follow-up row (with S1, S2) |

What I checked:
- Each AC against the code and tests.
  - AC 1, 2: the unit tests in `test_db_session_user.py` plus the updated fake in `test_db.py`. The login query runs first (`log[0] == "login"`), a mismatch is closed and never rolled back, a missing login row is refused, and the four existing refusals still refuse.
  - AC 3 to AC 7 and AC 11: the integration tests.
  - AC 10: the diff only adds code after `bypass_refusal`. `_ROLE_QUERY`, `RoleFacts`, `bypass_refusal` and `is_database_unavailable` are unchanged, and the listener is still `refuse_bypass_role`.
- Scope: only the listed files changed. Nothing in `core/jobs`, no migration, no new dependency, no new env var.
- Ran the targeted suites myself: `test_db.py`, `test_db_session_user.py`, `test_engine_bypass_session_user.py`, `test_identity.py`, `test_queue_role_guard.py`, `test_database.py` and `test_jobs.py` gave `194 passed, 1 skipped`. The new files alone gave `69 passed`, twice.
  - One earlier run failed 3 of these tests with the message "login 't044_X' is running as the role 't044_X'", the same name twice. That cannot come from the committed code, and `git status` was clean before and after. It matches another panel agent's mutation run (an inverted comparison) in this shared worktree at the same moment, and it did not happen again.
- `make verify`: the first run failed 9 tests in `tests/integration/test_job_queue.py` (job status `todo` vs `failed`) while pytest from another worktree (t050) was running on the shared stack. `test_job_queue.py` alone then passed (`48 passed`). The second `make verify` passed: `652 passed` unit, `411 passed, 1 skipped` integration, SKIP T009/T104, `RESULT: pass`.
- Another way to make the two roles disagree, probed read-only through `docker exec` on `supabase_admin`: `PGOPTIONS='-c session_authorization=aibos_api'` is ignored at startup (`session_user = current_user = supabase_admin`). So a startup option cannot set `session_user` to `aibos_api`, and the T044 comparison is not bypassed that way.
- Unhappy paths: a refused connection is closed and the pool is left with 0 checked out, a second connect is refused again (nothing cached), and `/health` answers 503 `database_unavailable`. No secret in the message (apart from C1 and C2, which are about how the test checks this).

Verdict: ready for verification. No blocker or major. C1 and C2 are worth fixing in the fix pass, because they are the checks behind AC 8.

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor (existing gap, not a regression) | `apps/api/src/aibos_api/core/db.py:80-85` (`_ROLE_QUERY`, unchanged by this diff and frozen by AC 10) | A login that holds `ADMIN OPTION` on a BYPASSRLS (or superuser) role, with `SET FALSE`, passes both checks: `pg_has_role(..., 'SET')` is false, but on PostgreSQL 16+ the login can grant that role to itself `with set true` and then `set role` to it. Reaching it takes an operator pointing `DATABASE_URL` at such a login, plus code (or an injection) that runs `grant` and `set role`. | I ran this with throwaway roles, all dropped afterwards. `create role T nologin bypassrls; create role L login ...; grant T to L with admin true, inherit false, set false`. As L, `_LOGIN_QUERY` gives `L\|L` and `_ROLE_QUERY` gives `L\|f\|f\|f` ("fine"). Then `grant T to L with set true; set role T` succeeds, and `rolbypassrls` = `t`. | not fixed: pre-existing, frozen by AC 10; follow-up row |
| S2 | note | `apps/api/src/aibos_api/core/db.py:101`, `:80-85` | The guard SQL names `text`, `pg_roles` and `pg_has_role` without a schema. If the URL or a role setting carries `-c search_path=<schema>,pg_catalog` and that schema holds a look-alike view, function or type, the queries can be shadowed and give a fake "fine" answer. This is theoretical: the objects have to be planted first. I checked that `aibos_api`, `authenticated`, `anon` and `aibos_queue` have no CREATE on `public`. `session_user` and `current_user` are SQL keywords, so they cannot be shadowed. | Not exploited. Fix: qualify the names (`pg_catalog.text`, `pg_catalog.pg_roles`, `pg_catalog.pg_has_role`) in the follow-up row that already touches these queries. | fixed for `_LOGIN_QUERY` in a5fa226; `_ROLE_QUERY` part goes to the follow-up row |
| S3 | note | `apps/api/src/aibos_api/core/db.py:141-157` (design) | The check runs once per physical connection. Behind a transaction-mode pooler (for example Supavisor on 6543, on a hosted setup later), each transaction can land on a server connection the guard never checked. A per-server-connection role setting or option would then go unseen. Not reachable in Phase 0: the stack is local and connects directly. | Record it in ADR-017's residuals when a hosted pooler is introduced. | not fixed: not reachable in Phase 0; note for ADR-017 when a hosted pooler arrives |
| S4 | note | `apps/api/src/aibos_api/modules/identity/service.py:178-182`, `core/db.py:63-65`, `core/db.py:161` | The log line "database login can bypass RLS", the `UnsafeDatabaseRole` docstring and the `guard_against_bypass_role` docstring describe only the bypass case. A role-switch refusal is now logged with that same wording. This only affects operator diagnostics. | Wording only. | docstrings fixed in a5fa226; the `modules/identity/service.py` log line is outside the file area, follow-up row |

What I tested and found sound:
- **`SET SESSION AUTHORIZATION` at connect cannot disguise a login.** I tried `PGOPTIONS='-c session_authorization=aibos_api'` as `supabase_admin`, and the same option plus `alter role L set session_authorization = T` on a throwaway superuser login. PostgreSQL 17.12 silently ignores both: `session_user` stays the login. So `session_user` is the authenticated login when the check runs, and comparing it with `current_user` covers every way a role can be set at startup: the URL `options`, `PGOPTIONS`, and a role or database setting. The stored `set role` case is covered by the builder's test. A database-level `set role` would also make the real `aibos_api` fail closed, which is a 503 and not a bypass.
- **Once `session_user = current_user` and the role is not privileged, the login cannot gain more later.** It cannot `SET SESSION AUTHORIZATION`, because only a superuser authenticated user may, and the check runs before `SET ROLE`. A later session-level `SET ROLE` by code running as `aibos_api` remains ADR-017's documented residual.
- **The owner exemption does not open a path.** `public.businesses` and `public.business_members` have `relforcerowsecurity = t`, so a login that inherits `postgres`'s ownership still gets RLS applied.
- **No other path skips the check.**
  - The only engine is `create_engine`, which always registers `refuse_bypass_role`.
  - `apps/api/src` and `apps/workers` contain no other `psycopg.connect`, pool or `create_async_engine`.
  - The queue pool's `configure` guard covers its pool and its LISTEN connection with the same `session_user` comparison.
  - A connection replaced after `pool_pre_ping` or invalidation is a new physical connection, so the check runs again. AC 5 shows refusals are not cached.
- **The refusal leaks nothing.**
  - The message holds only the two role names.
  - `/health` and `UserSessionDep` return a generic 503 "The database is unavailable." and log only the exception class name.
  - The AC 8 test walks the cause and context chain and the captured logs.
  - The throwaway password reaches `psql` on stdin, not in argv.
- **The tests prove the guard.**
  - AC 4's raw-psycopg control shows the old check alone answers "fine" for a BYPASSRLS login.
  - The builder's mutation run fails seven tests.
  - Roles are dropped in `finally`, logins before their targets. `DROP ROLE` also removes the stored setting.
  - The only grant is `target to login`. Nothing is granted to `aibos_api` or to any real role.
- **My run:** `uv run pytest -q apps/api/tests/test_db_session_user.py apps/api/tests/test_db.py tests/integration/test_engine_bypass_session_user.py` gave `69 passed`. Afterwards, `select count(*) from pg_roles where rolname like 't044%'` gave `0`, including my own probe roles `t044sr_*`, which were all dropped.

Verdict: ready. There is no blocker or major. S1 is an existing gap in `_ROLE_QUERY`, which this task must keep byte-identical. Proposed follow-up row: "Role guard counts ADMIN OPTION on a bypass role and qualifies its catalog names" (`security`; area `core/db.py`, `core/jobs/procrastinate_adapter.py`; depends on T044 and T034; it touches the frozen `_ROLE_QUERY`, so the two dependent test files need updating). It could merge with the queue-pool de-duplication row.

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | minor | `apps/api/tests/test_db_session_user.py:57-63`; `tests/integration/test_engine_bypass_session_user.py:129` | The message tests only check that both names appear somewhere (`'login_x' in m and 'role_y' in m`). A message that says the login `role_y` is running as the role `login_x` (arguments swapped) passes everywhere. The operator-facing text would then blame the wrong role. | In `role_switch_refusal` swap `{session_user}` and `{current_user}` in the f-string: the three affected files give `69 passed`. Assert the order, e.g. `"login 'login_x' is running as the role 'role_y'"`. | fixed in a5fa226 (checked by the orchestrator) |
| Q2 | minor | `tests/integration/test_engine_bypass_session_user.py:172-176` (AC 5) | The two refused connects only assert `UnsafeDatabaseRole`, not the reason, and the test never checks that the refused physical connection was closed at the server. With the `close()` call removed from `refuse_bypass_role` the real-database tests still pass (only the unit tests catch it): a leaked, never-closed session per refused connect would slip through the integration layer. `pool.checkedout() == 0` does not see it. | Replace `dbapi_connection.close()` at `db.py:156` with `pass`: 7 unit tests fail, 0 integration tests fail. Add `match="running as the role"` to the AC 5 raise, and count the login's rows in `pg_stat_activity` via `admin_sql` after the two connects (expect 0). | fixed in a5fa226 for the reason and the server-side session check; the `close()` call itself stays asserted by the unit tests only (SQLAlchemy closes a connection whose connect event raised) |
| Q3 | minor | `tests/integration/test_engine_bypass_session_user.py:112` (AC 8) | `"postgresql://" not in part` is the only URL check. SQLAlchemy's own text carries `postgresql+psycopg://`, which does not contain that substring, and a URL printed with the password masked (`hide_password`) passes the password check as well. A refusal that echoed the URL would not turn the test red. | Make the refusal message or a log line include `postgresql+psycopg://t044_x:***@127.0.0.1:54322/postgres`: `assert_no_secret` still passes. Check for `"://"` (or `"postgresql"`) and for the login's host and port as well. | fixed in a5fa226 (checked by the orchestrator) |
| Q4 | minor | `tests/integration/test_engine_bypass_session_user.py:237-248` (AC 11) and `:97-98` | (a) The module-end check counts every `t044%` role cluster-wide. Two runs of this file on the shared stack at once (a builder run and a verifier run, or two worktrees) see each other's in-flight roles, so the fixture fails with `leftovers == ['1'..]` although nothing leaked. Scope it to the names this run made, by a per-run tag, as the `auth_users` fixture does. (b) A run killed with SIGKILL leaves `t044_*` roles, and nothing sweeps them (`auth_users` sweeps old rows; this does not): every later run then fails this fixture until someone drops them by hand. (c) The teardown loop `drop role if exists` stops at the first failing `admin_sql` (it asserts on a non-zero exit), so one failed drop leaves the remaining roles; the module-end check then fails, but the roles stay. Wrap each drop so the loop continues and re-raises at the end. | (a) Run the file from two shells at once. (b) `admin_sql("create role t044_dead login")`, then run the file: the module fixture fails. (c) Not reproduced; read from the code. The normal and the failing-test paths drop correctly: the `finally` in `make_disguised` runs on a failed test (I checked all six tests pass and `select count(*) from pg_roles where rolname like 't044%'` is `0` afterwards). | (a) and (c) fixed in a5fa226; (b) a SIGKILL leftover no longer fails later runs, since the check counts only this run's names |

Checked and sound (no finding):
- AC 1, 2: unit fakes answer by SQL text, so a mismatch with a "fine" role row is the real hazard case; order (`log[0] == "login"`), no `rollback` on refusal, close, missing login row, and the four existing refusals are all asserted. `test_db.py`'s fake change only makes it answer per query; every assertion still holds and the one log became `["execute","execute","cursor-close","rollback"]`. No refusal test was weakened and none removed. `_ROLE_QUERY`, `RoleFacts`, `bypass_refusal` are untouched in the diff (AC 10).
- AC 3, 4, 5, 6 and the stored `alter role ... set role` case run on real Postgres with throwaway logins, not mocks; all use a target that is not `aibos_api` and nothing is granted to a real role. AC 4 has the raw-psycopg control that proves the old check alone says "fine" on a `bypassrls` login, and asserts the plain login really is privileged, so the refusal cannot come from the old check. It matches `"running as the role"`, so only the new check satisfies it.
- Mutation proof (AC 9) is real. I re-ran it on a scratch edit of `db.py` (restored with `git checkout -- <file>`; tree clean): `if True:` in `role_switch_refusal` gives exactly the builder's 7 failures (2 unit, 5 integration). Two more mutations of mine: `_LOGIN_QUERY` returning `current_user` twice gives 5 integration failures (the unit tests cannot see this, since the fake is keyed on the constant, and the integration tests do); removing the role query call gives 8 failures. The listed existing suites (`test_identity`, `test_queue_role_guard`, `test_database`, `test_jobs`) give `125 passed, 1 skipped` (the skip is the unrelated `JWT_SECRET` case at `test_identity.py:125`).
- Reliability: no sleeps, no wall-clock, no real provider or model calls, unique role names from `secrets.token_hex`, roles dropped in a `finally` and the test run leaves `t044%` roles at 0. Both new files are collected (`testpaths` includes `apps/api/tests`; `make` runs `pytest tests/integration`). Nothing is a SKIP stage.

Verdict: ready. No blockers, no majors; 4 minors (Q1 to Q4) that tighten the tests and do not leave a bug that matters undetected.

---

## Verification — written by `verifier`

Verified at commit 10b75f4 (code a5fa226), Node 24, shared local stack up (`make up` ended `STACK: up`).
All commands run from the worktree with `uv run` / `/usr/bin/make`.

`make verify` (full log read, not just the tail):

```
All checks passed!
======================= 652 passed, 1 warning in 57.54s ========================   (unit)
apps/web test:       Tests  372 passed (372)
============= 411 passed, 1 skipped, 1 warning in 67.46s (0:01:07) =============   (integration)
SKIP tenant isolation - not implemented yet, delivered by T009
SKIP LLM replay - not implemented yet, delivered by T104
... next build compiled, 8 static pages ...
RESULT: pass
```

The two `SKIP` lines are NOT passes: tenant isolation (T009) and LLM replay (T104) did not run. No
cross-worktree interference was seen (no failure in `test_job_queue.py` or elsewhere).

| AC | Evidence | Result |
|---|---|---|
| 1 Decision | `uv run pytest -v apps/api/tests/test_db_session_user.py`: `test_session_user_the_same_role_is_accepted` PASSED, `test_session_user_a_different_role_is_refused_with_the_reason` PASSED (asserts login/role names, "running as the role", "make up"). | pass |
| 2 Order, closing, connect event | Same file, 9 PASSED: `a_mismatch_is_refused_even_when_the_role_row_is_fine`, `a_match_passes_with_no_transaction_left_open`, `a_missing_login_row_is_refused`, and `every_existing_refusal_still_refuses[superuser / bypassrls / can-set-bypass-role / missing-role-row]`. | pass |
| 3 Startup refuses disguised login | `tests/integration/test_engine_bypass_session_user.py::test_startup_refuses_a_disguised_login` PASSED. | pass |
| 4 Real hazard closed | `::test_a_bypassrls_login_disguised_as_a_plain_role_is_refused` PASSED (includes the raw-psycopg control showing `_ROLE_QUERY` alone says fine). | pass |
| 5 Every new connection refused | `::test_every_new_connection_is_refused_and_the_pool_is_left_empty` PASSED. | pass |
| 6 Unavailable mapping | `::test_health_answers_503_database_unavailable_on_a_refused_engine` PASSED (log shows `database check failed ... UnsafeDatabaseRole`); `test_db.py::test_db_database_unavailable_classifier[unsafe-database-role]` and `[42501-insufficient-privilege]` PASSED. | pass |
| 7 Normal login works, suites unchanged | `::test_the_real_login_runs_as_itself` PASSED. `uv run pytest apps/api/tests/test_db.py apps/api/tests/test_jobs.py tests/integration/test_identity.py tests/integration/test_queue_role_guard.py tests/integration/test_database.py`: `179 passed, 1 skipped`, incl. `test_identity_the_role_check_runs_once_per_connection_not_per_transaction`. | pass |
| 8 No secret in refusal | The no-secret assertions run inside the AC 3 and AC 5 tests above (PASSED). Not independently mutated by me; the builder's fix-pass mutation claim is not re-run here. | pass |
| 9 Mutation check | Scratch edit `if session_user == current_user:` to `if True:` in `core/db.py`, then `uv run pytest apps/api/tests/test_db_session_user.py tests/integration/test_engine_bypass_session_user.py`: `7 failed, 8 passed` (FAILED: unit `a_different_role_is_refused_with_the_reason`, `a_mismatch_is_refused_even_when_the_role_row_is_fine`; integration `startup_refuses_a_disguised_login`, `a_bypassrls_login_disguised...`, `every_new_connection_is_refused...`, `health_answers_503...`, `a_role_setting_stored_on_the_login...`). Restored with `git checkout -- apps/api/src/aibos_api/core/db.py` (tree clean), re-run: `15 passed`. | pass |
| 10 Contract kept | `git diff 229c976 -U0 -- core/db.py` hunks: lines 15, 62-64 (UnsafeDatabaseRole docstring), 96-101 (new code inserted after `bypass_refusal`), 100-124 (`refuse_bypass_role` body), 124-130 (docstrings). Extracting the `_ROLE_QUERY`, `class RoleFacts` and `def bypass_refusal` blocks from 229c976 and from HEAD gives identical md5 for all three. `git diff main --stat` equals the 229c976 diff (58+/17-). `test_role_guard_every_engine_the_app_creates_has_the_connect_check` PASSED; `event.listen(engine.sync_engine, "connect", refuse_bypass_role)` at db.py:166. Removed lines are docstrings and the old inline body of `refuse_bypass_role`, none inside the three definitions. | pass |
| 11 Clean shared DB | Test module output (`pytest -s`): `roles made here, still present: ['0'] (of 10 made)` and `aibos_api memberships before: [...] \| after: [...]` identical. Independent check by me after all runs via `docker exec supabase_db_ai_recepcionist psql`: `select count(*) from pg_roles where rolname like 't044%'` = `0`; `aibos_api` memberships `aibos_api<-postgres, authenticated<-aibos_api, aibos_queue<-aibos_api` (same three edges as the builder's before/after, different notation; no `t044` role, nothing added). My own runs created no extra roles. | pass |
| 12 `make verify` | RESULT: pass (above), with the T009/T104 SKIPs stated as not passes. | pass |

Criteria: 12 passed, 0 failed, 0 unverified.

Unlisted things tried: (a) ran the new integration module twice in a row and once with the mutation
restored: no leftover `t044%` roles either time (count 0); (b) a run of the module with `-s` to read
the leftover-role and membership prints. No UI in this task, so no browser/RTL checks apply.

Definition-of-done lines not met: none that apply (security task, no UI, no migration). The
tenant-isolation stage (T009) and LLM replay stage (T104) are SKIPs, not passes, and are outside this
task's scope.

---

## Outcome — written by the orchestrator

Draft by the T044 task session; the batch orchestrator fills "Merged as" and edits `tasks/BOARD.md`
and `HANDOFF.md`.

- Merged as: pull request #37 (squash), by the orchestrator, 2026-11-29, after bringing in `main` at 2118479 (T024).
- What works now: the API engine refuses, at startup and on every new pooled connection, a login
  whose `session_user` differs from its `current_user` (a `role` option in `DATABASE_URL`,
  `PGOPTIONS`, or a role setting stored on the login), before the existing bypass-role check.
  A superuser or BYPASSRLS login can no longer pass the guard disguised as `aibos_api`.
- Proposed board row change: T044 → `done`.
- Follow-up tasks proposed (rows for `tasks/BOARD.md`):
  - **Queue pool uses the shared login check** (T044 Q1): replace the inline `session_user` /
    `current_user` comparison in `_QueueConnectionGuard._refusal` with `db._LOGIN_QUERY` and
    `db.role_switch_refusal`; keep `test_a_login_running_as_another_role_is_refused_at_open` green.
    Tags `security`; depends on T044, T034; area `core/jobs/procrastinate_adapter.py`,
    `apps/api/tests/test_jobs.py`.
  - **Role guard counts ADMIN OPTION on a bypass role and qualifies its catalog names** (T044
    review S1, S2, C6): `_ROLE_QUERY` passes a login that holds ADMIN OPTION with SET FALSE on a
    BYPASSRLS or superuser role (on PostgreSQL 16+ it can grant itself SET and switch; reproduced
    with throwaway roles), and it names `pg_roles` / `pg_has_role` without `pg_catalog.`. Change
    the shared query (API engine and queue pool together), with tests. Tags `security`; depends on
    T044, T034; area `core/db.py`, `core/jobs/procrastinate_adapter.py`, their tests. Could merge
    with the row above.
  - **Refusal log line names both refusal kinds** (T044 review S4): the log line in
    `modules/identity/service.py` still says "database login can bypass RLS" for a role-switch
    refusal too. Wording only. Tags —; depends on T044; area `modules/identity/service.py`.
- Follow-up tasks created (orchestrator, 2026-11-29): T055 (rows 1 and 2 merged: shared role guard, ADMIN OPTION, `pg_catalog.`), T056 (log line). The S3 pooler note went into HANDOFF's pre-deployment list.
- Proposed `HANDOFF.md` line: "T044 merged as #N: the API engine also refuses a login running as
  another role (`session_user <> current_user`); no migration, no stack change."
- Notes for later: a transaction-mode pooler (hosted Supavisor) would bypass a once-per-connection
  check (review S3) — record it in ADR-017's residuals when a hosted pooler is introduced.
- Docs, rules or skills changed because of what we learned: `apps/api/README.md` (one sentence),
  ADR-018 Decision 2 status note. The brief's AC 8 named `postgresql://`, which the engine's URL
  (`postgresql+psycopg://`) never contains; the tests now forbid `://`, the masked `login:***`
  form and `host:port`.

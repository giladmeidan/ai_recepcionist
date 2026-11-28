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

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### QA — `qa-reviewer`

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

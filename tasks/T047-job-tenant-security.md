# T047 — Job tenant security: the job principal, the handler session guard, the enqueue prefix refusal

| | |
|---|---|
| Phase | 0 — Foundation (M0), hardening row (not on the Phase 0 exit path) |
| Tags | `schema` `security` |
| Depends on | T008, T033 (done); builds on T019, T034, T052, T053, T010 (done) |
| Branch | `task/T047-job-tenant-security` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

The board row merges T047, T045 and T048, plus notes from T009, T052, T053 and T010. **The owner
decided (2026-12-01, Q1) to keep it as one task and one pull request.** This brief covers every part:

| Part | Board source | Where in this brief |
|---|---|---|
| The NOLOGIN job role, reached per transaction inside `business_scope` | T047, T053 S2 | Design 1, 2, 6 |
| Tenant policies `to` the job role, keyed on the job's business and its marker | T047 | Design 3 |
| Tenant-isolation cases: a job of business A against B's rows | T047, T009 | Design 5, criteria 10-12 |
| Self-check rule T5 widened, explicitly, for the job principal | T009 | Design 4 |
| The role migration pinned in `CLUSTER_WIDE_PINS` | T052 | Design 1, 7 |
| `aibos_enqueue_v1` refuses a `procrastinate.`-prefixed task name | T045 | Design 8 |
| A wrapper session that refuses `commit`, `rollback`, `close`; the ADR-018 Decision 5 residual re-checked | T048 | Design 6 |
| The `businesses.id` oracle for any new tenant table | T052 | not applicable: no tenant table, no job INSERT (recorded) |
| Delete T010's gate; does a job write audit events; `absent_on` | T010 | Design 9; Q4; criterion 23 |

### Goal

A background job reads tenant data as its own database principal, and only for its own business. The
worker switches every handler transaction to a NOLOGIN role, `aibos_job`, transaction-locally, so the
worker login's own attributes never apply to tenant rows. Row-Level Security lets that role see a row
only when the row's business is the job's business, set in the same transaction with that
transaction's marker. A job for business A cannot read or change business B's rows, and the
tenant-isolation suite proves it for every tenant table, now and for every table added later. A
handler cannot commit, roll back or close the transaction it was given. An attempt whose role or
business was changed mid-handler is rolled back. The enqueue function refuses Procrastinate's own
task names.

**Why it matters.** Product plan §9.4 says: "Workers run each job under its `business_id` tenant
context". Today a job carries its business but runs as the login and fails closed on every tenant
table (ADR-017 Decision 3, T033). The first job that reads tenant data (T207, the website crawl) needs
this principal. ADR-017 Decision 8 proposed its shape. The board says the principal "must land before
the first job that reads tenant data". It is not on the Phase 0 exit path.

### Owner decisions (all given 2026-12-01, relayed by the orchestrator)

- **Q1 (owner, 2026-12-01): one task, one pull request.** No split.
- **Q2 (owner, 2026-12-01): approved.** The role is `aibos_job`, granted to `aibos_api` (today also the
  worker's login) with SET only. The owner accepts the residual until T043. `SET ROLE` checks the
  *session* user, so code on an `aibos_api` connection, the API included, can switch to `aibos_job`
  and set a business with its marker. From this task on, that reaches what `aibos_job` may read for
  that business. This is the same class as ADR-017's and ADR-018 Decision 3's residuals.
- **Q3, approved.** A job may SELECT its own `businesses` row and nothing else. It gets nothing on
  `business_members` or `audit_events`. Every later tenant table grants the job role what its jobs
  need, in its own migration, and the job matrix forces a case for it.
- **Q4, approved.** Jobs write no audit events yet. `audit_events.actor_user_id default auth.uid()`
  is unchanged. The first job that must record an event decides the actor model.
- **Q5, approved as "A: plain grant".** `aibos_job` gets EXECUTE on
  `procrastinate.aibos_enqueue_v1(text, jsonb)`, so a handler enqueues as the job role. A follow-up job
  (T033 S5) and `--enqueue-sample` keep working, and the adapter is unchanged.
  - The function's marker check is what ties a job's enqueue to its own business, exactly as for
    `aibos_api`.
  - A user session (`authenticated`) still has no EXECUTE, so it still fails closed (ADR-018
    Decision 8 stays undecided).
  - **One addition the grant cannot work without:** USAGE on schema `procrastinate`. A function in a
    schema the caller has no USAGE on cannot be called. This is the same pair `aibos_api` holds, and
    it gives no right on any queue table, sequence or library function.
  - The builder may widen `acl_violation` in `tests/integration/test_queue_schema.py` for exactly
    this pair, as well as editing the exact-membership function there.
- **Q6, approved.** The ADR-018 Decision 5 residual widens with the principal. A handler that sets `aibos.job_business_id` to business B itself, with a fresh marker,
  could read the rows of B that the job role may read, within its own transaction.
  - In-process SQL cannot be fenced: `SET ROLE NONE` is open to anyone.
  - Mitigation: before committing, the scope checks that `current_user` is still the job role, and
    that the business and marker are still the scope's own. If not, it rolls back and fails the job
    without a retry. A tampering or buggy handler's writes therefore never commit.
  - Reads during the handler remain a residual, which ADR-020 records.

### Facts this brief relies on (read in the code on 2026-12-01)

- **Logins and roles.** The worker's login is `aibos_api` (`DATABASE_URL`). Its handler engine runs
  as that login (`core/jobs/business.py`: "The role is not changed"). Its queue pool switches to
  `aibos_queue` (ADR-018).
- **What `business_scope` does today.** Per call it:
  1. checks that `current_user = session_user`, and otherwise invalidates the connection
     (`UnsafeJobConnection`);
  2. runs `apply_job_business`, one statement that sets `aibos.job_business_id` and
     `aibos.job_xact = pg_current_xact_id()`, both transaction-local;
  3. yields a plain `AsyncSession` and refuses to commit an aborted transaction
     (`JobTransactionAborted`);
  4. commits on return and rolls back on raise.
- **Callers.** `apply_job_business` is also what an API enqueue transaction runs, as `aibos_api`.
  It must therefore **never** switch role, or API code would get tenant reach without a user.
- **Who builds the scope.** Only `aibos_workers/worker.py` (via `open_business_scope`) and
  `core/jobs/business.py` may build it (`apps/workers/tests/test_entrypoint.py`).
  `worker.run_process(..., queue_role=...)` already threads a throwaway queue role for test children.
- **`--enqueue-sample` enqueues inside the scope**: `worker.py`,
  `async with scope(DEV_SAMPLE_BUSINESS_ID) as session: await queue.enqueue(session, PING, ...)`.
- **T049's file stays green unchanged.** `tests/integration/test_job_queue.py` (T049's) builds
  `job_scope = business_scope(engine)` on a throwaway `t019l_` login and asserts that the handler's
  `current_user == session_user == login` (T033 S2 probe). If `business_scope` switched to
  `aibos_job` by default, every scope test there would fail, because `t019l_` is not a member of
  `aibos_job`. Design 6 keeps that file green unchanged.
- **The membership tests.** `aibos_api`'s memberships are pinned exactly in
  `tests/integration/test_auth_context.py` (around line 253) and in `tests/integration/test_queue_schema.py`
  `test_the_api_login_may_set_role_to_the_queue_role_and_nothing_more` (the `real` target). Both
  would go red once the window adds `aibos_job`.
- **The self-check today.** `tests/tenant-isolation/test_schema_self_check.py`:
  - T4 allows only `authenticated` and the owner on tenant tables;
  - T5 requires every policy to be `to` exactly `authenticated`;
  - F3 lets `private` hold only `is_business_member`;
  - S4 pins `private`'s ACL;
  - S9 `MEMBERSHIPS_ALLOWED` is an allowlist;
  - `API_REACHABLE` and `SETTING_ROLES` are literals.
- **`switch_names` rewrites inside literals.** `later_queue_migrations()` installs every
  `*_procrastinate_*.sql` after the first into each throwaway queue schema. It runs them through
  `switch_names`, which rewrites `\bprocrastinate\b`, `\baibos_queue\b` and `\baibos_api\b`
  everywhere, string literals included.
- **The throwaway-database fixture.** `tests/support/throwaway_db.py` applies every migration file to
  a fresh database on the shared cluster. It checks that a cluster snapshot is unchanged, but it drops
  only the database. Roles and memberships are cluster-wide. Applied as written, a new role migration
  would put the real `aibos_job` and its membership on the shared cluster before the window, and leave
  them there (the problem Design 7 solves).
- **PostgreSQL 17 facts** (docs opened 2026-12-01):
  - `SET ROLE`: "The current session user must have the SET option for the specified role_name".
  - `SET ROLE NONE` reverts to the session user and "can be executed by any user".
  - `pg_current_xact_id_if_assigned()` returns the top-level transaction id, or NULL if none is
    assigned, and does not assign one.
- **T010's gate** (`REQUIRE_AUDIT_SCHEMA`, `audit_schema_required`, `require_audit_events`,
  `AUDIT_ABSENT`) is used only in `test_audit_events.py` and `test_businesses.py`, and documented in
  `docs/process/testing.md`. `audit_events` has been on the shared database since 2026-11-29.
  `REGISTRY` has no `absent_on` today.

### Design

1. **Migration `<ts>_job_role.sql`**, made with `supabase migration new job_role`. It copies
   `20261128164213_queue_role.sql` statement for statement:
   - It is re-runnable.
   - If the role is absent: `create role aibos_job nologin nosuperuser nobypassrls nocreatedb
     nocreaterole noreplication noinherit`.
   - Always: `alter role aibos_job nologin nocreatedb nocreaterole noinherit`.
   - It raises on `rolsuper`, `rolbypassrls` or `rolreplication`.
   - `grant aibos_job to aibos_api` three times: `with inherit false`, `with set true` and
     `with admin false`.
   - It raises if the role has a member other than `aibos_api` and the migration role.
   - It holds nothing else: no password, no object grant.

   Pin the file in `CLUSTER_WIDE_PINS` (name and SHA-256) and in a new `PINNED_ROLES`
   (`{file: ("aibos_job",)}`). Any later edit to the file, review fixes included, needs a new hash.
2. **The policy helper and the grants, migration `<ts>_job_principal.sql`.** It holds nothing
   cluster-wide and is not pinned.
   - **The helper.** `create function private.job_business_id() returns pg_catalog.uuid`:
     - `language sql`, `stable`, SECURITY INVOKER (not a definer: it reads only the caller's own
       settings), `set search_path = ''`, every name `pg_catalog`-qualified;
     - it returns `nullif(current_setting('aibos.job_business_id', true), '')::uuid` **only when**
       `current_setting('aibos.job_xact', true)` equals
       `pg_current_xact_id_if_assigned()::text`, and NULL otherwise;
     - a value that is not a UUID raises 22P02 (an error, never a row);
     - `revoke all ... from public`, then EXECUTE to `aibos_job` only, and
       `grant usage on schema private to aibos_job`.
   - `grant select on public.businesses to aibos_job`.
   - A policy `businesses_select_job on public.businesses for select to aibos_job using (id = (select private.job_business_id()))`.
   - (Q5) `grant usage on schema procrastinate to aibos_job` and
     `grant execute on function procrastinate.aibos_enqueue_v1(text, jsonb) to aibos_job`.
     - These go in this file, **not** in a `*_procrastinate_*` file. The seam installs those files
       through `switch_names`, which does not rename `aibos_job`. In every seam schema the grant would
       then name the real role, which does not exist before the window, so `test_job_queue.py` would
       break.
     - Tests that need the grant in a seam schema (H3, `test_worker_process.py`) make the same two
       grants to their own throwaway job role on their own schema, in their fixture.
     - The T045 file comes after this one and uses `create or replace`, which keeps the ACL. That is
       checked in criterion 19.
   - Nothing else for `aibos_job` (Q3, Q4). No change to any `authenticated` grant or policy.

   **Rejected simpler option:** writing the marker expression inline in each policy, with no
   function. Every later tenant table (T101 onwards) would copy a security-critical expression, and
   the self-check could only pattern-match it. One helper gives one definition, one behaviour test,
   and an exact shape for T5 to check.
3. **Policy shape, for this and every later table.** A job policy is `to aibos_job` only, its
   expression is exactly `<key> = (select private.job_business_id())` (`id` on the root, `business_id`
   elsewhere), and it names no `auth.uid()`, no `request.jwt` and no raw `aibos.job_` setting.
   A user policy (`to authenticated`) never names the helper or an `aibos.job_` setting. Any role can
   set those settings, so a user policy keyed on them would be a hole.
4. **Self-check widening** (`test_schema_self_check.py`). Each rule takes the target's job-role name
   (`aibos_job`, or the throwaway name of Design 7), and each gets a plant:
   - **T4:** a literal map `JOB_GRANTS = {"public.businesses": ("SELECT",)}`. Any other privilege
     for the job role on a tenant table is a finding. Where the T047 migrations are applied, a missing
     entry is a finding too. The login (`aibos_api`) holding anything on a tenant table stays a
     finding (T053 S2).
   - **T5:** a policy is `to` exactly `authenticated` or exactly the job role; PUBLIC or a mixed list
     is a finding. A job policy must have the shape of Design 3. A user policy that names
     `job_business_id` or `aibos.job_` is a finding.
   - **F3 and S4:** `private` holds exactly `is_business_member` and `job_business_id`. The helper
     must be: not a definer, `stable`, `search_path=""`, owned by `postgres`, with an ACL of exactly
     postgres EXECUTE and job role EXECUTE. `private`'s ACL adds the job role's USAGE.
   - **F2 and Q:** the enqueue function's expected ACL becomes exactly {postgres, `aibos_api`, job
     role} EXECUTE. In `test_queue_schema.py`, `acl_violation` allows the job role exactly USAGE on the
     schema and EXECUTE on `aibos_enqueue_v1`; any other queue entry for it is a finding. Take the
     job-role name as a keyword with default `aibos_job`, so the self-check can pass the mode-B name.
     Nothing else in that function changes.
   - **S9:** `MEMBERSHIPS_ALLOWED` adds `("aibos_job", "aibos_api")`. `API_REACHABLE` and
     `SETTING_ROLES` add `aibos_job`.
5. **The job isolation matrix**, a new file `tests/tenant-isolation/test_job_isolation.py`. It is
   parametrized over `REGISTRY` through the existing `entry` hook, so every tenant table, current and
   future, is covered. It runs on both targets and connects as the target's job login (Design 7).
   For each table, a job for business A:
   - sees only A's rows, or gets 42501 where the job role has no SELECT;
   - gets 0 rows for B's key;
   - gets 42501 for INSERT, UPDATE and DELETE.

   A guard fails the test until a granted-branch case is written for any table where `JOB_GRANTS`
   gives the job role INSERT, UPDATE or DELETE, as the user matrix already does. The file also holds
   the marker and context cases (criteria 11 and 12).
6. **The scope uses the principal** (`core/jobs/business.py`, `port.py`, `procrastinate_adapter.py`).
   - **Signatures.** `business_scope(engine, *, job_role: str | None = None)`;
     `open_business_scope(settings, *, job_role: str = JOB_ROLE)`, where `JOB_ROLE = "aibos_job"`;
     `aibos_workers.worker.run_process(..., job_role: str = JOB_ROLE)`, threaded the way `queue_role`
     is.
     - A `job_role` that is not a plain identifier is a `ValueError` before any connection.
     - **`job_role=None` is today's behaviour exactly** (no principal, fails closed on tenant tables).
       Only tests reach it: `open_business_scope` always passes a role, and `test_entrypoint.py`
       already keeps every other module from building a scope. It exists so that T049's
       `test_job_queue.py` stays green unchanged. The Outcome draft proposes a follow-up row, after
       T049, that moves those tests to principal mode and deletes the `None` mode.
   - **Principal mode, per call:**
     1. refuse a switched role (as today);
     2. `apply_job_business` (unchanged, never switches role);
     3. `select set_config('role', :role, true)`, as a bound parameter;
     4. yield the session;
     5. after the handler returns: refuse an aborted transaction (as today), then the end-of-attempt
        check (Q6): `current_user` = the job role, the business setting = the scope's business, and
        the marker = this transaction's id. If any differs, raise `JobPrincipalChanged` (a
        `PermanentJobError`, with a message that holds no value) so the scope rolls back;
     6. commit.
   - **Wrapper session (T048).** In both modes the yielded session is a session class of the scope's
     own (its own `async_sessionmaker(..., class_=...)`; `core/db.py` is not edited). Its `commit()`,
     `rollback()` and `close()` raise `HandlerSessionMisuse`, a `PermanentJobError`, without sending
     SQL while the handler runs. The scope lifts that before its own commit, rollback and close.
     Savepoints (`begin_nested`) keep working. Like the walker, this guards against mistakes, not
     against a handler that reaches `session.sync_session` or the connection.

     Which T033 tests could the wrapper break in `None` mode? None, as checked: no handler in
     `test_job_queue.py` calls `commit`, `rollback` or `close`. The builder confirms this by running
     that file.
   - **Enqueue from a job session (Q5)** needs no adapter change. The handler's session runs as the
     job role, which holds EXECUTE on the function (Design 2). The function reads the business and
     marker the scope set. `procrastinate_adapter.py` is not edited, except perhaps a docstring.
7. **Throwaway names for everything role-dependent** (`tests/support/throwaway_db.py`). This is
   constraint 1: the unmerged role never reaches the shared cluster. The fixture gets two modes,
   picked by whether the `PINNED_ROLES` roles exist on the cluster.
   - **Mode A, the role exists** (CI's fresh stack; the shared stack after the window). Every file is
     applied unmodified. The job principal is `aibos_job`, logged in as `aibos_api`.
   - **Mode B, the role is absent** (any checkout before the window):
     - The pinned role file is **left out** as written, with one printed line naming it.
     - The fixture creates two throwaway roles: `t047j_<hex>` (the job role) by running the role
       file's own text with `aibos_job` → `t047j_<hex>` and `aibos_api` → `t047l_<hex>`, and
       `t047l_<hex>` (a LOGIN with a random password, playing `aibos_api` for jobs; it is made first).
     - Every later file is applied with `\baibos_job\b` → `t047j_<hex>`.
     - The fixture exposes the principal (job role, login, password) to the tests that need it.
       Callers that do not, such as `test_businesses.py`, keep their current signature.
     - It drops both throwaway roles after the database is dropped.
     - The rewrite runs on the scanned text: the scanner and the pin see the original bytes, and the
       only change is that word substitution, which the module docstring states.
   - **Under `CI` or `REQUIRE_JOB_ROLE`, mode B is refused.** The fixture raises before `create
     database` and creates nothing. This is the fixture guard of constraint 2.
   - The `^t[0-9]{3}` snapshot exclusion already covers both throwaway roles and their memberships, so
     the before/after snapshot stays equal in both modes.
   - **Rejected simpler option:** applying the pinned role file as written in every checkout. That
     would create the real role and the real `aibos_api` membership on the shared cluster before the
     window (workflow.md: "An unmerged migration never stays on the shared database").
8. **T045, migration `<ts>_procrastinate_enqueue_task_prefix.sql`.** Its name matches the seam's glob.
   - `create or replace function procrastinate.aibos_enqueue_v1(task_name text, payload jsonb)`, with
     the same signature, definer, `search_path = ''` and body.
   - One more refusal: a task name that starts with `procrastinate.`, giving the same 22023
     `job rejected`.
   - `create or replace` keeps the owner and the ACL, so no grant statement is needed.
   - **Trap:** `switch_names` would rewrite a plain `'procrastinate.%'` literal in the seam's schemas.
     Write the check so that the rewrite leaves it intact, and add a comment that says why.
   - This file does not name `aibos_job`.
9. **The `REQUIRE_JOB_ROLE` gate and the T010 cleanup** (`tests/support/migration_window.py`).
   - `job_role_required()` is true under `CI` or `REQUIRE_JOB_ROLE`, with the T008 flag rule.
   - `t047_state(database)` reads a database as `postgres` and returns one of:
     - `applied`: the role, the helper, the policy and the prefix refusal are all present;
     - `absent`: none of them is present;
     - anything else fails the test (partly applied) and never skips.
   - `require_t047(database)` returns on `applied`, and otherwise skips or fails as T052's gate does.
     The skip text is "the T047 migrations are not applied to this database (a skip is not a pass)".
   - In `tests/tenant-isolation`, the `real` job cases use the same state:
     - `absent` gives a skip that `pytest_sessionfinish` accepts by this exact text, and only while
       `job_role_required()` is false;
     - `applied` runs them;
     - so no edit is needed in the window, and no static `absent_on` is added.
   - Delete T010's gate (`AUDIT_ABSENT`, `audit_schema_required`, `require_audit_events`), its uses
     and its flag tests.
10. **Docs.**
    - **ADR-020 "The job principal"** (`new-adr` skill): the role and its residual (Q2), the helper
      and the policy shape, mode B, the scope switch and the `None` mode, the wrapper session, the
      end-of-attempt check and the remaining read residual (Q6), and the job role's EXECUTE on the
      enqueue function, with USAGE on its schema (Q5).
    - Dated Status notes on ADR-017 (Decision 8 confirmed) and on ADR-018 (Decision 2: a third
      membership; Decision 4: the prefix refusal; Decision 5: the residual widened and mitigated).
      Do not edit any existing Decision text.
    - `docs/decisions/README.md` row.
    - `docs/process/testing.md`: mode B and `PINNED_ROLES`, `REQUIRE_JOB_ROLE`, the job matrix, T4 and
      T5 as widened, and the T010 paragraph removed.
    - `docs/runbooks/job-queue.md`: the job role, the task-name rule, and "Residual: connections
      opened before the change" closed for handler connections.

### In scope

Everything in Design 1-10, and the tests in "Test plan".

### Out of scope

- **Applying any migration to the shared database, or creating `aibos_job` on the shared cluster.**
  The builder never runs `supabase migration up`, `db reset`, `migration repair` or `make down`,
  never runs DDL against the shared database, and never grants anything to `aibos_api` or to any real
  role. The orchestrator applies the three files in its merge window.
- A worker login of its own (T043). `aibos_job` stays granted to `aibos_api`.
- Grants for the job role beyond Q3, audit events from jobs (Q4), and user-route enqueue (ADR-018
  Decision 8).
- Moving `test_job_queue.py` to principal mode and deleting the `None` mode: a follow-up row, after
  T049.
- `tests/integration/conftest.py` and `tests/integration/test_job_queue.py` (T049's): no edit. Import
  their helpers only.
- In `tests/integration/test_queue_schema.py`, anything except two functions: the exact-membership test
  function, and `acl_violation` (widened for the Q5 pair only).
- `core/db.py`, `apps/web`, `packages/`, `Makefile`, `scripts/`, `.github/`, `pyproject.toml`,
  `uv.lock`, `.claude/**` (propose rule and skill text in the Outcome draft), `tasks/BOARD.md`,
  `HANDOFF.md`.
- Merging `origin/main` into the branch, and merging the pull request.

### Acceptance criteria

"Throwaway names" means the mode-B principal of Design 7, or roles a test makes itself with a `t047`
prefix. Every test that makes a role drops it and ends with a leftover check: no `t047` role remains.
"Both targets" means `throwaway` and `real`. On `real` before the window, the job cases skip with the
T047 text, and they fail under `CI` or `REQUIRE_JOB_ROLE`.

**Migrations and the pin**

1. Three new migrations sort after `20261129165422_audit_events.sql`, in this order: `_job_role`,
   `_job_principal`, `_procrastinate_enqueue_task_prefix`. A test reads each with `normalize_sql`:
   - the role file holds only Design 1's statements;
   - the principal file holds only Design 2's objects and no cluster-wide statement;
   - the T045 file holds only the `create or replace`.

   Ordering checks compare with the previous file only, never "last" (T010 Q1).
2. `CLUSTER_WIDE_PINS` holds the role file's name and SHA-256, and `PINNED_ROLES` maps it to
   `("aibos_job",)`. The existing pin tests in `test_throwaway_db.py` pass unchanged. A new test
   appends one byte to a copy of the file, and `check_migrations` then raises `ClusterWideStatement`,
   naming the file and `create role`. Neither of the other two files is pinned.
3. **The role, under throwaway names.** With the role file's text run as `postgres`, with
   `aibos_job`/`aibos_api` renamed to `t047j_`/`t047l_`:
   - the role's `rolcanlogin, rolsuper, rolbypassrls, rolinherit, rolcreatedb, rolcreaterole,
     rolreplication` are all false;
   - its only member besides `postgres` is the login, with SET true, INHERIT false and ADMIN false;
   - it owns nothing, and the login does not inherit from it.
4. **The role file refuses what it must, under throwaway names.**
   - Running it twice leaves identical `pg_roles` and `pg_auth_members` rows.
   - A job role made beforehand with LOGIN ends up NOLOGIN.
   - A third member granted beforehand makes the run fail with "has a member other than", and
     nothing is left behind.

**The fixture (constraints 1 and 2)**

5. **Mode B builds a faithful database and leaves the cluster as it found it.** With the role absent
   and both flags unset, `throwaway_database`:
   - prints the left-out line;
   - creates the throwaway job role and login;
   - applies the principal file with the job role renamed;
   - leaves the cluster snapshot unchanged before and after;
   - drops both throwaway roles at the end.

   On the built database, `has_table_privilege('<t047j>', 'public.businesses', 'SELECT')` is true and
   the policy names the throwaway role. On the shared cluster,
   `select count(*) from pg_roles where rolname = 'aibos_job'` prints `0` both before and after the
   builder's full `make verify`. Both outputs are pasted in the Build log.
6. **The fixture guard.**
   - With a planted pinned role file and its role absent, under `REQUIRE_JOB_ROLE=1` and again under
     `CI=true`: the fixture raises before `create database`, `database_names()` is unchanged, and no
     role is created.
   - With the planted role created beforehand (standing in for mode A), the planted file is applied
     unmodified and the snapshot is unchanged.
   - The fixture takes test-only pins as parameters; the module defaults are unchanged.

**The principal's schema (throwaway database, mode B locally; mode A in CI)**

7. **The helper's behaviour.** As the job role, inside a transaction:
   - after the scope's own statements, `private.job_business_id()` returns the business, including
     inside a savepoint;
   - it returns NULL when there is no business, when the value is session-level and was set in an
     earlier transaction, for a copied old marker, for a made-up marker, and when no transaction id
     is assigned;
   - a non-UUID value with a valid marker raises 22P02.

   Its catalog shape: not a definer, `stable`, `search_path=""`, owner `postgres`, ACL exactly
   {postgres, job role} EXECUTE, no PUBLIC entry, and every type and function in the body
   `pg_catalog`-qualified (a regex test like `test_the_enqueue_function_has_the_shape_the_design_says`).
8. **The grants are exactly Q3 and Q5.**
   - The job role holds SELECT on `public.businesses`, USAGE on `private`, EXECUTE on the helper,
     USAGE on `procrastinate`, and EXECUTE on `procrastinate.aibos_enqueue_v1(text, jsonb)`.
   - It holds no other ACL entry on any table, sequence, function or schema in `public`, `private` or
     `procrastinate`. In particular it holds nothing on the queue tables, the sequences or the
     `procrastinate_*` functions.
   - `businesses_select_job` is `for select to <job role> using (id = (select private.job_business_id()))`.
   - `authenticated`'s grants and policies on all three tenant tables are byte-identical to `main`'s
     (`pg_policies` and the ACLs, compared).
   - The job login holds no privilege on any tenant table.

**The self-check**

9. `make tenant-isolation` passes on both targets, locally before the window (mode B; `real` without
   the T047 objects) and in CI (mode A). Each new rule has a plant in a rolled-back transaction, and
   each plant gives exactly its own finding:
   - `grant insert on public.businesses to <job role>` → T4;
   - `grant select on public.business_members to <job role>` → T4;
   - `grant select on public.businesses to aibos_api` → T4;
   - a policy `to <job role>` with `using (true)` → T5;
   - a policy `to authenticated, <job role>` → T5;
   - a policy `to <job role>` keyed on `auth.uid()` → T5;
   - a policy `to authenticated` that names `private.job_business_id()` → T5;
   - the helper made a definer, or given EXECUTE for `authenticated` → F3;
   - `grant create on schema private to <job role>` → S4;
   - `grant select on procrastinate.procrastinate_jobs to <job role>`, and
     `grant execute on function procrastinate.procrastinate_defer_jobs_v2(...) to <job role>` → Q,
     one each;
   - the enqueue function's EXECUTE revoked from the job role (where applied) → F2.

   A pure-Python test of `membership_findings` checks `("aibos_job", "aibos_api")`, which gives no
   finding, and `("aibos_job", "authenticated")`, `("aibos_job", "anon")` and
   `("aibos_queue", "aibos_job")`, which give one finding each.

**Isolation of a job (both targets)**

10. **The job matrix over `REGISTRY`** (`test_job_isolation.py`). For each of `businesses`,
    `business_members` and `audit_events`, a job for business A:
    - selecting everything sees only A's rows, or gets 42501 where the job role has no SELECT;
    - selecting by B's key gives 0 rows, or 42501;
    - INSERT naming B, UPDATE and DELETE of B's rows each give 42501.

    The positive path on `businesses` goes through `business_scope(engine, job_role=...)` itself, and
    returns exactly `[A]`. The granted-branch guard fails if `JOB_GRANTS` gives a write privilege
    with no granted-branch case. That is shown on doctored data.
11. **Marker and context cases** (on `businesses`, as the job role). Each of these sees no row:
    - a business set at session level in an earlier transaction, then only the role switched;
    - the marker copied from an earlier transaction;
    - a made-up marker;
    - no business;
    - B's business with A's marker transaction ended.

    A non-UUID business raises an error and returns no row.
12. **Users and the login are unaffected.**
    - A user transaction of user B (`authenticated`, through `user_session_scope`) that also sets
      both job settings for A still sees only B's businesses: user policies ignore the job settings.
    - The job login without the switch gets 42501 on every tenant table for select, insert, update
      and delete.
    - `has_table_privilege(<login>, t, p)` is false for every tenant table and privilege.

    This is T053 S2: the login never gets a tenant right.

**The scope (integration under throwaway names; unit tests in `apps/api/tests/test_jobs.py`)**

13. **Principal mode switches the role per transaction.**
    - Inside a handler, `current_user` is the job role and `session_user` the login, and
      `rolbypassrls` of `current_user` is false.
    - The queue table gives 42501.
    - The next transaction on the same backend (same `pg_backend_pid()`) runs as the login, with no
      business and no marker.
    - `apply_job_business` is still one bound, transaction-local statement that never names `role`
      (unit).
    - `business_scope(engine, job_role="x; drop")` raises `ValueError` before any connection (unit).
    - `open_business_scope` passes `JOB_ROLE` (a unit spy), and `run_process` passes its `job_role`
      through.
14. **End to end, a job reads its own business only.** With the queue in a seam schema on the shared
    database (the `t019l_` login) and the scope on a mode-B throwaway database (the `t047l_` login,
    the `t047j_` role), jobs for A and for B each read `businesses` and see exactly their own row.
    This runs through `run_worker`.
15. **Enqueue from a job session runs as the job role (Q5).** In principal mode, inside a handler:
    - `current_user` is the job role when it enqueues;
    - a follow-up for its own business is accepted and gets an id;
    - a follow-up for another business is refused (`JobRejected`, no row added);
    - an enqueue inside a user session (`authenticated`) is still refused (`JobRejected`, no row).

    This uses the H3 throwaway job role on its seam schema, with the fixture's USAGE and EXECUTE grant.
    A follow-up from a handler that then fails is discarded.
16. **The wrapper session (T048).**
    - `context.session.commit()`, `.rollback()` and `.close()` each raise `HandlerSessionMisuse`
      without sending SQL.
    - A handler that inserts a row, calls `commit()` and then raises leaves no row, and the job ends
      `failed` with one attempt. This is the T033 verifier's probe 1, which kept the row before.
    - A handler that uses `begin_nested()` around a failing statement still succeeds.
    - Both modes behave this way.
17. **The end-of-attempt check (Q6), principal mode.** Each of these handlers has its writes rolled
    back, and its job ends `failed` after one attempt with `JobPrincipalChanged`, whose message holds
    no UUID:
    - one that sets `aibos.job_business_id` to B with a fresh marker;
    - one that runs `set local role none`;
    - one that switches to another throwaway role;
    - one that clears the marker.

    A handler that does none of these commits. T033's next-job switched-role refusal still holds in
    principal mode. A handler runs `set role <other throwaway role>` (session level), then
    `set local role <job role>`, so it passes the end check and commits with the session-level role
    left behind. The next job on that backend is refused before its handler runs
    (`UnsafeJobConnection`), and it succeeds on a new connection.
18. **Nothing that exists breaks.**
    - `tests/integration/test_job_queue.py` is unchanged and passes (`None` mode).
    - `tests/integration/test_worker_process.py` passes with its children given a throwaway job role.
      The sample job runs, and so do the probe jobs (marks written by the job role).
    - The `test_entrypoint.py` and `test_handler_imports.py` guards pass unchanged.

**T045**

19. The prefix refusal is shown on a throwaway database (the real schema name `procrastinate`, as the
    API login in a transaction that ran `apply_job_business`) and in a seam schema
    (`install_queue_schema`, which shows the check survived `switch_names`):
    - `procrastinate.builtin_tasks.remove_old_jobs` and `procrastinate.x` give 22023 `job rejected`,
      and `JobRejected` through the adapter, with no row;
    - `sample.ping`, `procrastinatex.y` and `test.procrastinate` are accepted;
    - every earlier refusal in `test_queue_schema.py` still holds;
    - `test_the_enqueue_function_has_the_shape_the_design_says` and F1, F2 and Q pass;
    - after the `create or replace`, the function's ACL still holds the job role's EXECUTE.

**The real database (gated by `require_t047`; run in CI and in the window)**

20. **Gated `real` checks** in `tests/integration/test_job_role.py`:
    - `aibos_job` has the attributes of criterion 3, and its members are exactly `aibos_api` and
      `postgres`;
    - `aibos_api`'s memberships are exactly `authenticated`, `aibos_queue` and `aibos_job`, each with
      SET true, INHERIT false and ADMIN false;
    - no `pg_db_role_setting` row exists for `aibos_job`;
    - `db._ROLE_QUERY`, run as `aibos_api`, still finds no bypass, so the API and the worker still
      start;
    - the helper, the grants (including Q5) and the policy are as in criteria 7 and 8;
    - the builtin task name is refused.

    Locally before the window, these skip with the T047 text. Under `REQUIRE_JOB_ROLE=1` or
    `CI=true`, they fail. A partly-applied database fails and never skips. A parametrized test pins
    the flag rule.
21. **The exact-membership tests follow the role.** `test_auth_context.py` and the one function in
    `test_queue_schema.py` pass with the role absent (flags unset) and with it present (CI, window).
    Where `job_role_required()` holds and the role is absent, they fail with a message that names
    T047.

**T010, T052, scope, gates**

22. **T010's gate is gone.**
    `git grep -n -e REQUIRE_AUDIT_SCHEMA -e require_audit_events -e audit_schema_required -e AUDIT_ABSENT -- . ':!tasks'`
    prints nothing. On the shared stack,
    `pytest tests/integration/test_audit_events.py tests/integration/test_businesses.py -rs` shows
    no T010 skip and passes.
23. **No new tenant table, no `absent_on`, no oracle.** `REGISTRY` entries are unchanged, and there is
    no `absent_on=` anywhere. The job role has no INSERT on any table, so the T052 `businesses.id`
    oracle question does not arise; the Build log says so.
24. **The diff stays inside the agreed files.** `git diff --stat origin/main...HEAD` lists only paths
    under "Files likely touched". `tests/integration/conftest.py` and
    `tests/integration/test_job_queue.py` show no change. The `test_queue_schema.py` diff touches two
    functions only: `test_the_api_login_may_set_role_to_the_queue_role_and_nothing_more` and
    `acl_violation`. The `acl_violation` change allows the job role USAGE on the schema and EXECUTE on
    `aibos_enqueue_v1`, and nothing more.
25. **The gates.**
    - The builder's `make verify` on the shared stack, `CI` unset, before the window, ends
      `RESULT: pass` with only `SKIP LLM replay`. Every skip in the integration and tenant-isolation
      stages names T047 or an older known reason, and is listed in the Build log.
    - CI's `verify` on the latest push is green, with no T047 skip (mode A, the real role). The run
      URL goes in the Build log.
    - The orchestrator's window run adds `REQUIRE_JOB_ROLE=1` to the existing `REQUIRE_*` flags, shows
      zero skips, and then `make worker` with the sample runs the job as `aibos_job` (evidence: the
      log line, and `pg_stat_activity` or a probe during the run).

### Test approach: how each role-dependent criterion is proven under throwaway names

Nothing in this task needs the real `aibos_job` on the shared cluster before the window. Three
harnesses carry the role-dependent proofs:

- **H1, the role file's text with names rewritten** (`t047j_`, `t047l_`), run as `postgres` on the
  admin path, the way T019's `create_queue_roles` runs `queue_role.sql`. It proves the role and its
  membership.
- **H2, the mode-B throwaway database** (Design 7). It has every migration, with the principal file's
  `aibos_job` renamed to the fixture's throwaway job role. Tests connect as the throwaway login
  `t047l_` and switch to `t047j_`. This proves the helper, the grants, the policy, the self-check and
  the job matrix on the `throwaway` target, and the scope against tenant tables.
- **H3, the seam's throwaway queue schema** on the shared database, with its `t019l_` login (imported
  from `test_job_queue.py`, as `test_worker_process.py` does), plus a throwaway job role `t047j_`. The
  role is granted to that login with SET only, and given the Q5 pair on the seam schema (USAGE on the
  schema, EXECUTE on its `aibos_enqueue_v1`) by the fixture, the same two statements as Design 2. It
  proves the scope's role switch, the wrapper, the end-of-attempt check and enqueue as the job role,
  through the real worker loop. A worker run
  can also use the H3 queue with an H2 scope (criterion 14): the queue and the scope are separate
  engines.

| Criterion | Proven under throwaway names by | What CI's fresh stack and the window run add |
|---|---|---|
| 3, 4 role attributes, membership, re-run, refusals | H1 | Criterion 20 on the real role (CI: `supabase start` created it; window: `migration up`) |
| 5, 6 fixture modes and guard | H2 (mode B) plus a planted pinned file with a throwaway role | Mode A runs for real in CI and after the window (the real file re-applied as a no-op, snapshot equal) |
| 7, 8 helper, grants, policy | H2 | Criterion 20 on the real database, with real names |
| 9 self-check | H2 on `throwaway`; `real` has no T047 objects, and the self-check must pass that way too | The `real` target with the objects present (CI, window) |
| 10-12 job matrix, marker, users, login | H2 on `throwaway`; `real` skips with the T047 text | The `real` target: zero skips under `REQUIRE_JOB_ROLE=1` |
| 13, 15, 16, 17 scope switch, enqueue, wrapper, end check | H3 (unit tests for the statement shapes) | Nothing new; CI repeats them on its own stack |
| 14 end to end, a job reads its own business | H3 queue plus H2 scope | `make worker` as `aibos_job` in the window (criterion 25) |
| 18 existing suites | `None` mode for `test_job_queue.py`; H3 job role for `test_worker_process.py` | CI repeats |
| 19 T045 | H2 (real schema name) and an H3 seam schema | `real` refusal (criterion 20) |
| 20, 21 real role and memberships | — (see the next section) | CI and the window |

### Cannot be proven under throwaway names

These pieces depend on the real names on the real cluster. Each is proven only by CI's fresh stack
(where `supabase start` creates the role from the migration) and by the orchestrator's window run with
zero skips. None is worked around.

1. **The real `aibos_api` with its third membership.** Its memberships being exactly `authenticated`,
   `aibos_queue` and `aibos_job` (criteria 20 and 21), and the API's startup bypass guard
   (`_ROLE_QUERY`) still passing for that real login. H1 proves the same text with a throwaway login.
   The real login cannot be given a membership before the window: that is a change to a real role on
   the shared cluster.
2. **The fixture's mode A**: the pinned role file applied unmodified as a no-op while the role exists,
   with an equal snapshot. It runs only where the real role exists. Criterion 6 proves the mechanism
   with a planted throwaway role.
3. **The real worker process as `aibos_job`**: `python -m aibos_workers` / `make worker` with real
   `procrastinate` and real `aibos_job`. The test children run `run_process` with throwaway roles, and
   the two real-entry tests never fetch a job. This is proven by the window step in criterion 25.
4. **The `real` targets of the job matrix, the self-check with the objects present, and the T045
   refusal on the shared database.** These are the same tests with real names, and they run in CI and
   in the window.
5. **Older checkouts after the window.** A checkout without this change fails its exact-membership
   tests once `aibos_api` has three memberships. Nothing can prove this away. The orchestrator tells
   every session to bring `main` in, as after every window.

### Files likely touched

Owned in this batch:
- `supabase/migrations/<ts>_job_role.sql`, `<ts>_job_principal.sql`,
  `<ts>_procrastinate_enqueue_task_prefix.sql` (all new)
- `apps/api/src/aibos_api/core/jobs/business.py` (the role switch, `JOB_ROLE`, the wrapper session
  class, the end-of-attempt check, the new errors) and `port.py` (docstrings, `JobContext`).
  `procrastinate_adapter.py` changes in its docstrings at most.
- `tests/support/throwaway_db.py` (`CLUSTER_WIDE_PINS`, `PINNED_ROLES`, modes A and B, the guard,
  parameters, exposing the principal)
- `tests/support/migration_window.py` (`REQUIRE_JOB_ROLE`, `t047_state`, `require_t047`; the T010 gate
  removed)
- `tests/tenant-isolation/test_schema_self_check.py` (Design 4), `tests/tenant-isolation/conftest.py`
  (the principal fixture, and the T047 skip text accepted while not required),
  `tests/tenant-isolation/test_job_isolation.py` (new)

Cleared by the orchestrator (2026-12-01):
- `tests/integration/test_job_role.py` (new: H1, the fixture modes and guard, the gated `real`
  checks, T045)
- `tests/integration/test_job_principal.py` (new: H3 and criterion 14)
- `tests/integration/test_auth_context.py` (the exact-membership assertion, about 10 lines)
- `tests/integration/test_queue_schema.py`, two functions only:
  `test_the_api_login_may_set_role_to_the_queue_role_and_nothing_more` (about 10 lines) and
  `acl_violation` (the Q5 pair for the job role, about 5 lines)
- `tests/integration/test_audit_events.py`, `tests/integration/test_businesses.py` (the T010 gate
  removal, mostly deletions)
- `apps/workers/src/aibos_workers/worker.py` (about 6 lines). `run_process` gains
  `job_role: str = JOB_ROLE` and passes it to `open_business_scope`, as it does `queue_role`.
- `tests/integration/test_worker_process.py` (about 25 lines), for two reasons: the children call
  `open_business_scope`, which must switch to a role, and their throwaway login cannot be a member of
  the real role. The edits:
  - a module fixture makes a throwaway job role, grants it to the module's `t019l_` login with SET
    only, and gives it the Q5 pair on the module's seam schemas;
  - `CHILD` and `PROBE_CHILD` pass the role as `job_role=`;
  - the probe's marks table is also granted to the job role.
- `apps/api/tests/test_jobs.py` (unit tests). The `engine_spy` fixture's `scoped(engine)` takes
  `**kwargs`, and new unit tests cover the statement shapes, the identifier check and the wrapper.

T049 may also touch `test_worker_process.py` and `test_jobs.py`, for its `aibos_jobs_test_*`
cleanup. Keep the edits to exactly what this brief describes; the orchestrator resolves the merge.
- Docs: `docs/decisions/ADR-020-job-principal.md` (new), ADR-017 and ADR-018 (Status notes only),
  `docs/decisions/README.md`, `docs/process/testing.md`, `docs/runbooks/job-queue.md`.

**T049's files, unchanged by design:** `tests/integration/test_job_queue.py` and
`tests/integration/conftest.py`. The `None` mode (Design 6) is what makes that possible.
*Rejected alternative:* make the job role required, or default it to `aibos_job`. Then
`test_job_queue.py` would need these edits:
- the `job_scope` fixture, passing a throwaway job role granted to `t019l_`;
- the `writes` fixture, granting the job role;
- `test_the_handler_session_is_the_api_login_and_cannot_read_the_queue`, expecting the job role;
- `test_a_role_switch_in_one_job_is_refused_for_the_next_one`, whose first job would now fail the
  end-of-attempt check;
- `test_a_scope_that_cannot_open_retries_the_job_and_leaks_no_secret`, passing `job_role`.

That is about 30 lines, in the file T049 is editing now. The proposed follow-up row does exactly this
after T049 merges.

### Test plan

- **Unit** (`apps/api/tests/test_jobs.py`):
  - the scope's statements in order (role check, `apply_job_business`, role switch, end check);
  - `apply_job_business` never names `role`;
  - the identifier check on `job_role`;
  - `open_business_scope` passes `JOB_ROLE`;
  - the wrapper's three refusals with no SQL;
  - `JobPrincipalChanged` and `HandlerSessionMisuse` are permanent.
- **Integration:**
  - `test_job_role.py`: H1, criteria 1-6, 19 and 20, and the flag rule;
  - `test_job_principal.py`: H3 and H2+H3, criteria 13-17;
  - edited: `test_worker_process.py` (criterion 18), the two exact-membership tests (criterion 21)
    and the T010 removal (criterion 22).
- **Tenant isolation:** the self-check widening and plants (criterion 9), `test_job_isolation.py`
  (criteria 7, 8 and 10-12, both targets).
- **Contract, replay, e2e, eval:** not applicable. There is no route or schema change visible to the
  API contract.
- **Order of work, which matters.** Commit at each step, so the orchestrator can resume:
  1. Write the fixture's modes and the guard with their tests (criteria 5 and 6). Do this **before**
     the role file is placed in `supabase/migrations`.
  2. The three migrations, the pin and H1.
  3. The self-check and the job matrix.
  4. The scope, the wrapper, the end check and the adapter, with the unit tests and H3.
  5. `worker.py` and `test_worker_process.py`.
  6. T010, then the docs.

  Never run a test that builds a throwaway database while the role file is there and the guard is
  not. If `aibos_job` ever appears on the shared cluster, stop and tell the orchestrator; do not drop
  it yourself.

### Review panel

One round, all in parallel.

- `reviewer`: always. The brief is met. The scope stays out of T049's files, and the `None` mode is
  justified and reachable only from tests. The design is as simple as it can be (helper vs inline,
  modes A and B).
- `security-reviewer`: tagged `security`. A new cluster role and an API-login membership, with the Q2
  residual. RLS policies for a non-user principal keyed on settings any role can set (the marker, the
  helper, user policies that must not read them). The role switch per transaction (T053 S2). The job
  role's EXECUTE on the definer enqueue function, and USAGE on its schema (Q5). A redefined
  `SECURITY DEFINER` function, with the `switch_names` trap. The fixture that protects the shared
  cluster.
- `qa-reviewer`: tagged `schema` and `security`. A new window gate, a new test mode in the fixture and
  a new matrix. Every criterion has a test that fails when the thing breaks (each plant, each marker
  case, the wrapper and end-check cases). No criterion holds only on this branch (T010 Q1), and the
  mode A and mode B split leaves no gap.

### Risks and invariants at stake

- **Inv. 2: B cannot read or change A's rows**, now for a job principal too. Guarded by criteria 7 and
  10-12, and by T5's job-policy shape for every later table.
- **Inv. 3: no user-serving path uses an RLS-bypassing role.** `aibos_job` is NOBYPASSRLS, and
  `_ROLE_QUERY` (can the login SET to a bypass role?) still passes (criterion 20).
- **A user policy reading the job settings would be a hole**, because any role can set them. T5
  forbids it, and a plant proves it (criterion 9).
- **`apply_job_business` must never switch role**, or the API's enqueue transaction (as `aibos_api`)
  would gain tenant reach with no user. Unit-tested (criterion 13).
- **The job role can call the enqueue function (Q5).** Only the function's marker check ties an
  enqueue to the job's own business, exactly as for `aibos_api` (ADR-018 Decision 5). The USAGE on
  `procrastinate` that the call needs must stay the only other queue right; the widened
  `acl_violation` and rule Q fail on anything more (criterion 9's plants). The grant must not land in
  a `*_procrastinate_*` file (Design 2), or the seam would name the absent real role.
- **Residuals, worded as the real capability:**
  - (Q2) any code on an `aibos_api` connection can become `aibos_job` with any business and its
    marker, until T043;
  - (Q6) a handler can read another business's rows that the job role may read, within its
    transaction, before the end check rolls it back.

  ADR-020 records both.
- **Mode B differs from production by one word**, the role name. Mode A in CI runs the same tests with
  the real names, so a name-dependent bug cannot hide (Cannot-be-proven item 4).
- **The fixture trap.** Built in the wrong order, the fixture puts the real role on the shared cluster
  (order of work; criterion 5's `pg_roles` count).
- **Branch-only assertions** (T010 Q1). Ordering and narrowness tests compare with the previous file
  only.
- **Size.** About 4 times the guide (see "Size"). The owner chose one task. The order of work keeps
  each step a commit with its own tests.
- **Parallel sessions.** T049 runs alongside. This task imports from its two files and edits neither.
  This is the only migration-writing task.

### Read first

- `CLAUDE.md`, and `docs/process/workflow.md` ("Working in parallel").
- ADR-016, ADR-017 (Decision 8), ADR-018 (Decisions 2-5, 8, 9), ADR-019.
- `.claude/rules/database.md`, `.claude/skills/db-migration/SKILL.md`, `.claude/rules/api.md`.
- The migrations `20261128164213_queue_role.sql` and `20261128164214_procrastinate_schema.sql`
  (lines 700-770), `20261128190330_businesses.sql` (the `private` schema and the definer pattern),
  and `20261129165422_audit_events.sql`.
- `apps/api/src/aibos_api/core/jobs/*.py`, `apps/workers/src/aibos_workers/worker.py`,
  `apps/workers/tests/test_entrypoint.py`.
- `tests/support/throwaway_db.py`, `tests/support/migration_window.py`,
  `tests/integration/test_throwaway_db.py`, and `tests/integration/test_rls_probe_dropped.py` (the
  gate tests to copy).
- `tests/integration/test_job_queue.py`: lines 165-520 (the seam) and 1120-1640 (the T033 tests), for
  import only. `tests/integration/test_worker_process.py` lines 1-130.
- `tests/tenant-isolation/*`, and `docs/process/testing.md` (the tenant-isolation and throwaway
  sections).
- `tasks/T033-business-scope.md` (verifier probes, Outcome), `tasks/T019-queue-worker.md` (S6, P8),
  `tasks/T053-worker-shutdown.md` (Security S2), `tasks/T010-audit-module.md` (Q1, Outcome),
  `tasks/T052-drop-rls-probe.md` (S1, Q8).
- PostgreSQL 17: `SET ROLE`, and `pg_current_xact_id_if_assigned` (system information functions).

### Open questions

None open. All answered on 2026-12-01:
- **Q1-Q6:** the owner's answers are under "Owner decisions". For Q5 this brief adds the schema
  USAGE that the EXECUTE grant cannot work without (it is stated there).
- **O1:** the extra files are cleared.
- **O2:** the window applies the three files, then runs `make worker` with the sample.
- **O3:** every worktree contains T010, so removing its gate is safe.

### Owner approval

Needed: yes (`schema`, `security`). · Given on: 2026-12-01, by the owner (relayed by the
orchestrator). The build is approved, with Q1-Q6 as recorded under "Owner decisions".

### Size

| Part | What | Lines |
|---|---|---|
| A | Three migrations: role 55, principal 45, T045 65 | 165 |
| B | `core/jobs`: the scope switch, `JOB_ROLE`, the wrapper session, the end check, errors (110); docstrings (10) | 120 |
| C | `worker.py` threading | 8 |
| D | `throwaway_db.py`: pins, `PINNED_ROLES`, modes A and B, the guard, exposing the principal | 90 |
| E | `migration_window.py`: the T047 gate added (40), the T010 gate removed (30) | 70 |
| F | Self-check widening, plants, membership test; tenant-isolation conftest | 170 |
| G | `test_job_isolation.py` (new) | 220 |
| H | `test_job_role.py` (new) | 260 |
| I | `test_job_principal.py` (new) | 300 |
| J | `test_jobs.py` unit tests | 80 |
| K | `test_worker_process.py`; the two exact-membership tests; `acl_violation` | 50 |
| L | T010 gate uses removed (mostly deletions) | 50 |
| M | Docs: ADR-020, Status notes, index, `testing.md`, runbook | 130 |

That is about 1,600 lines of code and tests plus about 130 of docs: **about four times the guide of
roughly 400**. The owner chose one task (Q1). Expect more than one builder session. The order of work
gives six commit points with their own tests, and the Build log records which step each session
reached.

---

## Build log — written by `builder`

Branch `task/T047-job-tenant-security`, nine commits after the brief (`86f38e9`), in the brief's
order of work. All six steps are done. Not pushed, no pull request (orchestrator's rule).

| Step | Commit | What |
|---|---|---|
| 1 | `e7572bf` | Fixture modes A and B and the guard (`tests/support/throwaway_db.py`, `migration_window.job_role_required`), tested with a planted pinned file, **before** the role file existed |
| 2 | `40af9c5` | The three migrations, the pin (`CLUSTER_WIDE_PINS`, `PINNED_ROLES`), `t047_state` / `require_t047`, `test_job_role.py` (H1, H2, T045 in a seam, gated real checks) |
| 3 | `460da93` | Self-check widening and 18 plants, `test_job_isolation.py`, tenant-isolation `conftest.py`, the two exact-membership tests, `acl_violation` |
| 4 | `93e6d81` | `business.py` (role switch, wrapper session, end check, errors), `port.py` docstring, unit tests, `test_job_principal.py` (H3 and H2+H3) |
| 5 | `ab97aea` | `worker.py` (`job_role`), `test_worker_process.py` (children run as a throwaway job role) |
| 6 | `4d671e7` | T010's gate removed, ADR-020, Status notes on ADR-017 and ADR-018, `testing.md`, runbook |
| fixes | `7e49a8c`, `893b99c`, `97ff4bc` | Local import in `test_queue_schema.py` (diff stays in two functions); matrix positive path through `business_scope`; a docstring phrase that the session-level-auth-state scanner flagged |

### What was built

- **Migrations** (`supabase/migrations/20261201144440_job_role.sql`, `...144442_job_principal.sql`,
  `...144443_procrastinate_enqueue_task_prefix.sql`). The role file copies `queue_role.sql`
  statement for statement and is pinned (SHA-256 `b2b3a29b...c399ce`). The principal file holds the
  helper `private.job_business_id()` (invoker, stable, `search_path=''`, `pg_catalog`-qualified),
  `grant select on public.businesses`, the policy `businesses_select_job`, and the Q5 pair. The
  T045 file is the `create or replace` with `task_name ~ '^procrastinat[e]\.'`.
- **Fixture** (`tests/support/throwaway_db.py`): `PINNED_ROLES`, `JobPrincipal`,
  `throwaway_database_with_principal` (yields name and principal; `throwaway_database` wraps it
  and keeps its signature), `login_connection`, `JobRoleAbsent`. Mode A applies every file as
  written; mode B leaves the pinned role file out, prints one line, makes `t047j_<hex>` and
  `t047l_<hex>` and applies later files with the one word `aibos_job` replaced; both roles are
  dropped after the database. Under `CI` or `REQUIRE_JOB_ROLE` mode B raises before `create
  database`. `pins`, `pinned_roles` and `job_role` are keyword parameters (test-only).
- **Scope** (`core/jobs/business.py`): `business_scope(engine, *, job_role=None)`,
  `open_business_scope(settings, *, job_role=JOB_ROLE)`, `JOB_ROLE`, `JobPrincipalChanged`,
  `HandlerSessionMisuse`, the wrapper `_HandlerSession`. `worker.run_process(..., job_role=...)`.
- **Self-check and matrix**: T4, T5, F2, F3, S4, Q, S9 widened; `JOB_GRANTS`; `facts["job"]`
  (role name, helper present); 18 plants each giving exactly one finding; pure tests on doctored
  facts; `test_job_isolation.py` over `REGISTRY`.
- **Docs**: ADR-020, Status notes (ADR-017, ADR-018), `docs/decisions/README.md`,
  `docs/process/testing.md`, `docs/runbooks/job-queue.md`.

### Acceptance criteria, with the tests that prove them

| AC | Tests |
|---|---|
| 1 | `test_job_role.py`: `test_the_three_migrations_sort_after_the_audit_one_in_the_order_of_the_design`, `test_the_role_file_holds_the_statements_of_the_design_and_nothing_else`, `test_the_principal_file_holds_only_the_objects_of_the_design`, `test_the_prefix_file_holds_only_the_create_or_replace_and_no_grant` |
| 2 | `test_the_role_file_is_pinned_and_a_changed_byte_is_refused`; the existing pin tests in `test_throwaway_db.py` pass unchanged |
| 3, 4 | `test_h1_*` (attributes and membership, re-run, LOGIN role made beforehand, third member, BYPASSRLS role) |
| 5 | `test_mode_b_builds_a_faithful_database_and_leaves_the_cluster_as_it_found_it` (planted, prints the line, snapshot equal, roles dropped), `test_the_real_migrations_build_a_faithful_database_and_never_make_the_real_role`, `test_the_shared_cluster_has_no_real_job_role_unless_the_window_made_it` |
| 6 | `test_the_guard_refuses_mode_b_before_create_database_under_the_flags[REQUIRE_JOB_ROLE\|CI]`, `test_mode_a_applies_the_pinned_file_as_written_and_changes_nothing_cluster_wide`, `test_a_pinned_file_whose_roles_are_only_partly_there_is_refused`, `test_the_fixture_takes_test_only_pins_...` |
| 7, 8 | `test_the_helper_returns_the_business_only_with_this_transactions_marker`, `test_the_helper_raises_for_a_value_that_is_not_a_uuid_...`, `test_the_helper_has_the_shape_the_design_says`, `test_the_job_role_holds_exactly_the_grants_and_the_policy_of_the_design`, `test_authenticated_has_the_same_grants_and_policies_as_before_this_task` (compared with a build without the three files) |
| 9 | `test_schema_self_check.py`: `test_each_job_plant_gives_exactly_its_own_finding[...]` (18), `test_membership_findings_know_the_job_role`, the T4 and T5 doctored-facts tests |
| 10 | `test_job_isolation.py`: `test_a_job_for_a_sees_only_a_s_rows_or_gets_42501`, `test_a_job_for_a_cannot_insert_update_or_delete_b_s_rows`, `test_the_scope_itself_shows_a_job_exactly_its_own_business_row`, the granted-branch guard tests (one on doctored data) |
| 11, 12 | `test_the_marker_and_context_cases_each_see_no_row`, `test_a_user_transaction_ignores_the_job_settings`, `test_the_job_login_without_the_switch_gets_42501_...`, `test_the_job_login_holds_no_privilege_...` |
| 13 | `test_a_handler_runs_as_the_job_role_and_the_next_transaction_as_the_login`; unit: `test_the_principal_scope_runs_its_statements_in_order`, `test_a_job_role_that_is_not_a_plain_identifier_...`, `test_open_business_scope_passes_the_job_role`, `test_run_process_passes_its_job_role_down_...` |
| 14 | `test_a_job_reads_its_own_business_only_through_the_real_worker_loop` |
| 15 | `test_a_handler_enqueues_a_follow_up_for_its_own_business_as_the_job_role`, `..._another_business_is_refused_...`, `test_an_enqueue_inside_a_user_session_is_still_refused`, `..._that_then_fails_is_discarded` |
| 16 | `test_a_handler_cannot_commit_roll_back_or_close_its_session[principal\|none]`, `test_a_handler_that_commits_midway_leaves_no_row_and_fails_once`, the savepoint test; unit tests with no SQL |
| 17 | `test_a_handler_that_changes_its_principal_is_rolled_back_and_failed_once` (4 tampers), `test_a_handler_that_changes_nothing_commits`, `test_a_session_level_role_switch_is_still_refused_for_the_next_job`. Mutation-checked: with the end check removed, the four tamper tests fail |
| 18 | `test_job_queue.py` and `conftest.py` untouched and green; `test_worker_process.py` green (36 tests, children as the throwaway job role); `apps/workers/tests` green |
| 19 | `test_the_enqueue_function_refuses_the_library_s_own_task_names`, `..._keeps_the_acl_of_the_first_version`, `test_the_seam_schema_keeps_the_bracketed_prefix_check_after_switch_names`, `test_the_adapter_turns_a_library_task_name_into_job_rejected_and_no_row` |
| 20 | `test_real_*` in `test_job_role.py` (5 gated tests; skip before the window with the T047 text; fail under the flags: `test_the_window_gate_knows_applied_absent_and_partly_applied`) |
| 21 | `test_the_app_role_has_the_attributes_and_the_one_membership_adr_017_says`, `test_the_api_login_may_set_role_to_the_queue_role_and_nothing_more` |
| 22 | `git grep` of the four T010 names prints nothing outside `tasks/`; `pytest test_audit_events.py test_businesses.py -rs` = 116 passed, no skip |
| 23 | `REGISTRY` untouched; no `absent_on=` in code. The job role has no INSERT on any table, so the T052 `businesses.id` oracle question does not arise (recorded) |
| 24 | `git diff --stat origin/main...HEAD`: only the brief's files plus this task file; `test_job_queue.py` and `integration/conftest.py` not touched; `test_queue_schema.py` diff in the two functions only |
| 25 | below (first bullet done; CI and window not mine) |

### Decisions and deviations from the brief

1. **A leak of mine onto the shared cluster, found and fixed (finding).** Mode B runs the pinned
   role file's text on the shared `postgres` database (roles are cluster-wide: there is nowhere
   else). My first planted role file, in `test_job_role.py`, also held a `create table`, which
   therefore landed in `postgres` as `public.t047_planted_role_file_applied`; it made T049's
   tenant-isolation run report an "unclassified relation" (the orchestrator caught it and I was
   told). Cause: a planted file that does more than make roles, applied by a fixture that, by
   design, applies the role file to `postgres`. Fix: the plant makes its marker table only when
   `current_database()` is a `t047f_` throwaway; the `planted_role` fixture drops the plant and
   fails the test if it was ever on the shared database; an autouse fixture compares `t047`
   roles and `t047` relations before and after every test; roles are dropped in `finally`. After
   the fix the shared cluster had no `t047*` role, relation or database, and `aibos_job` count 0.
2. **`test_businesses.py` was edited beyond the T010 deletions**: the exact policy list and the
   exact `businesses` ACL assertion of T008 failed once the job role has a policy and a grant on
   `businesses`. Both now ignore the job role's own entry (the policy `to` it, an ACL entry
   matching `aibos_job` or `t047j_`); the entry itself is pinned by `test_job_role.py` and the
   self-check. Not in the brief; the brief lists this file for the T010 gate only.
3. **`test_schema_self_check.py` existing plant text**: the F3 plant "invoker function in
   private" now expects "private holds only is_business_member and job_business_id" (the message
   had to change). The brief's plant for `grant create on schema private` says S4; the code tags
   `private`'s ACL finding F3 (as it always did), so the plant checks the text "schema private:
   ACL is".
4. **Where `JOB_GRANTS` lives**: in `test_schema_self_check.py` as the brief says. The job matrix
   (a different file in a hyphenated directory, so no import) reads the catalog instead
   (`has_any_column_privilege` etc.) for its granted-branch guard; T4 keeps the two in step.
5. **`login_connection` is in `tests/support/throwaway_db.py`**, not in a test file, so both
   directories can use it. As `postgres` one cannot `SET ROLE` to a role it created (the
   creator's membership row has `SET false`), so every job-role probe connects as the principal's
   login, like the worker.
6. **Test children get the job role through the environment** (`T047_JOB_ROLE` in the child's
   env, read by `CHILD` and `PROBE_CHILD`), not through `child_argv`'s signature, to keep the
   edit small. `queue_login` (per-test `t034_` logins) also grants the job role.
7. **`_serve` has `job_role` with a default** (`JOB_ROLE`), so `apps/workers/tests/test_worker_process.py`,
   which calls `_serve` directly, needed no edit.
8. **Existing `apply_job_business` test** (`"'role'" not in sql`) already covers "never names
   `role`" and was not changed.
9. **`pytest tests/integration` started in the background by a shell `&`** ignores SIGINT and
   makes 7 signal tests fail; this is an artefact of how I started it, not of the code (they pass
   in the foreground and in `make verify`). Noted for anyone who runs the suite that way.
10. **Outcome draft** (the brief asks the task session for it) is at the end of this section, so
    that no other section is edited.

### `make verify` output

Shared stack, `CI` unset, before the window. `aibos_job` on the shared cluster:

```
$ select count(*) from pg_roles where rolname = 'aibos_job'      -- before make verify
0
$ select count(*) from pg_roles where rolname = 'aibos_job'      -- after make verify
0
(and: no t047 role, no t047 relation, no t047 database left)
```

```
$ make verify
== doctor ==  ok (uv 0.12.16, Python 3.12.14, Node v24.22.3, pnpm 12.23.0, gitleaks, pre-commit, docker, supabase 3.4.0)
== lint ==  ruff, ruff format, eslint, prettier: pass
== typecheck ==  mypy (strict) and tsc: pass
== imports ==  pass
== test ==  874 passed (pytest); vitest: api-contracts 5, ui 107, web 746 passed
== secrets-guard ==, == secrets ==  pass
== integration ==  684 passed, 6 skipped
== tenant-isolation ==  186 passed, 21 skipped
== contract-check ==  pass
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==  pass
RESULT: pass
```

Every skip, by name:

- integration (6): `test_job_role.py` 5 gated `real` checks, each "the T047 migrations are not applied
  to this database (a skip is not a pass)" (T047); `test_identity.py:125` "JWT_SECRET is not in the
  environment or .env" (older, known).
- tenant-isolation (21): the `real` cases of `test_job_isolation.py`, all with the same T047 text
  (accepted by `pytest_sessionfinish` only while `CI` and `REQUIRE_JOB_ROLE` are unset).

### Not done / open questions

- **CI on the latest push (AC 25, second bullet)**: nothing was pushed, so there is no run URL.
  Mode A (the real role, `CI` set) runs only there and in the window; I could not run it. The
  gated `real` checks, the real-name self-check and job matrix, and `aibos_api`'s real three
  memberships are therefore unproven until then (the brief's "cannot be proven" list).
- **The window run (AC 25, third bullet)** and `make worker` as `aibos_job` are the orchestrator's.
- Nothing from the brief was left out. `tests/integration/test_job_role.py` is 1,370 lines and
  `test_job_principal.py` 750: well over the brief's size estimate; the brief expected that.
- Open point for the reviewer: `test_businesses.py` edit (deviation 2) is outside the brief's
  description of that file.

### Outcome draft — task session (for the orchestrator)

- **Window steps**: apply the three files with `supabase migration up` (never a reset); run the
  suite with `REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1
  REQUIRE_JOB_ROLE=1` and expect zero skips (the 5 gated `real` checks, the `real` job matrix, the
  `real` self-check with the T047 objects, `aibos_api` with three memberships); run `make verify`;
  `make worker` with the sample and check the job ran as `aibos_job` (the log line, and
  `pg_stat_activity` or `select current_user` in a probe during the run); then tell every session
  to bring `main` in (older checkouts fail their exact-membership tests once `aibos_api` has
  three memberships).
- **Follow-up row, after T049**: move `tests/integration/test_job_queue.py` to principal mode
  (`job_scope` with a throwaway job role granted to `t019l_`; the `writes` fixture grants it; the
  handler-session test expects the job role; `test_a_role_switch_in_one_job...` first job would
  now fail the end check; `test_a_scope_that_cannot_open...` passes `job_role`) and delete the
  `job_role=None` mode of `business_scope`.
- **Proposed `HANDOFF.md` lines**: T047 built on `task/T047-job-tenant-security` (nine commits); the
  three migrations are unapplied on the shared database; `aibos_job` count 0 before and after
  `make verify`; CI mode A and the window run are the remaining proof; the fixture now has modes A
  and B (`docs/process/testing.md`).
- **Proposed rule text**: `.claude/rules/database.md`, "Policies are `to authenticated`": add
  "a job policy is `to aibos_job` only and exactly `<key> = (select private.job_business_id())`;
  a user policy never names the helper or an `aibos.job_` setting (any role can set them)". The
  db-migration skill, step 6: "a pinned role file is applied by the fixture only once its role
  exists, and otherwise under throwaway names (mode B); a planted file in a test must make roles
  only, because the fixture runs a role file on the shared `postgres` database".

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

### Outcome draft — task session (for the orchestrator)

The task session writes this. It contains:
- the window steps: apply the three files with `supabase migration up`; run the zero-skip suite with
  `REQUIRE_JOB_ROLE=1` added; run `make verify`; run `make worker` with the sample and check it runs
  as `aibos_job`; then tell every session to bring `main` in;
- the proposed follow-up row, after T049: move `test_job_queue.py` to principal mode and delete the
  `None` mode of `business_scope`;
- the proposed `HANDOFF.md` lines;
- the proposed rule and skill text:
  - `.claude/rules/database.md`, "Policies are `to authenticated`": add the job-policy shape;
  - db-migration skill step 6: a pinned role file is applied by the fixture only once its role
    exists, and otherwise under throwaway names.

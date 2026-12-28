---
id: T047
title: Job tenant security (with T045, T048)
group: phase-0
track:
tags: schema, security
depends: T008, T033 (done); builds on T019, T034, T052, T053, T010 (done)
touches:
status: done
lane:
branch: task/T047-job-tenant-security
pr: 65
done: 2026-12-01
waits:
spend:
---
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

### Fix pass (after the review round)

Commits: `f5633bf` (S1 wording in the code, S2, Q4, the residual pin), `8b0ebcb` (S3, S5, R3, Q6),
`797226d` (Q1, R1, R2, Q2, Q3, Q5), `b170a92` (docs: S1, R4, the own-names rule, S4).
Owner decision, final: **Q6 narrowed, "Accept narrower Q6" (owner, 2026-12-01).** The end check
catches a changed final state (buggy code); tamper-and-restore stays a recorded residual until T043.

| Finding | Status | Where / how |
|---|---|---|
| Q1 blocker | fixed, `797226d` | The five gated checks are functions of `(database, principal)` (`check_role_shape`, `check_login_memberships`, `check_login_finds_no_bypass`, `check_helper_catalog` with `check_grants_and_policy`, `check_builtin_refused`). The `_ROLE_QUERY` check connects as the login (`login_connection`), and also through the API's own `create_engine` guard. Each runs before the window on `principal_db` (the mode B pair, or the real pair in mode A), so it has executed; the `real` wrappers pass `REAL_PRINCIPAL`. The other four were re-read for the same flaw (a role `postgres` cannot SET): they use the catalog or log in as the login. Still not executable before the window: the `real` wrappers themselves, and mode A with the real names. |
| R1 major | fixed, `797226d` | `helper_in_a_transaction` and `run_as_job` assign an xid first (`xid_first=True`); one `no_xid` case kept. `test_the_negative_marker_cases_kill_a_helper_that_ignores_the_marker_value` installs the reviewer's mutant (restored in `finally`): the copied, made-up and session-level cases then return the business, so they discriminate; no-xid and empty stay NULL. |
| S1 major | fixed (wording and test), `f5633bf`, `b170a92` | Corrected in `business.py`, `port.py`, ADR-020 D6 (with the owner's answer and the revisit trigger "before the first write grant to the job role, or at T043"), the ADR-018 note and the runbook. `test_tamper_and_restore_commits_the_recorded_residual` pins it. |
| R4 note | fixed, `b170a92` | The runbook's "connections opened before the change" is reworded together with S1. |
| S2 minor | fixed, `f5633bf` | Engine-level guard: `before_cursor_execute` refuses `COMMIT`, `END`, `ABORT`, `ROLLBACK` (not `ROLLBACK TO SAVEPOINT`) and `PREPARE TRANSACTION`, also after a `;`; the `commit` and `rollback` connection events refuse while a handler runs; the wrapper also refuses `reset()`; and the transaction id is compared at start and end, in both modes. One test per route (10 routes, both modes): each leaves no row and ends `HandlerSessionMisuse`. Role statements are not text-matched (the end check is their mechanism and the specified criterion 17 error; a text match misses `set_config('role', ...)` and `DO`). A harmless `SAWarning: transaction already deassociated` shows for the connection-rollback route. |
| S3 minor | fixed, `8b0ebcb` | The renamed role text and the login run in the new database after `create database`. A planted role file with a `create table` shows the table in the throwaway DB and never in `postgres`. |
| S4 note | not fixed, on purpose | No sweep, by the own-names rule below. The manual step is in `testing.md`; a killed run leaves `t047j_<hex>` and `t047l_<hex>`. Proposed as a follow-up only if it becomes a nuisance. |
| S5 note | fixed, `8b0ebcb` | The login is created without a password; `set_login_password` runs alone and redacts its error (tested). |
| S6, S7 notes | documented only, `b170a92` | ADR-020 Consequences. |
| S8 | no action | |
| R2 minor | fixed, `797226d` | `test_businesses.py` keeps the exact policy list and the exact ACL and adds `businesses_select_job\|SELECT\|{<job role>}` and `<job role>=r/postgres` on `businesses` only (`job_role_on`: the name must be `aibos_job` or `t047j_<8 hex>`; a missing policy on `throwaway` fails). An accepted deviation from the brief's file list (the orchestrator cleared this file). |
| R3, Q6 minor | fixed, `8b0ebcb` | Every leftover check keys on names its own test made (`planted_role`, `h1_roles`, a plant table named after the planted role, role fixtures that assert their own role is gone); the guard test compares only `t047f_` databases. The autouse global before/after comparisons are gone. |
| Q2 minor | fixed, `797226d` (my call: keep exact, name who updates) | The failure messages of the ACL, grants and catalog tests name `JOB_ACL` and `JOB_GRANTS` and the later tasks (T101, T207). |
| Q3 minor | fixed, `797226d` | The marks table is writable by the job role only (not the login) and records `current_user`; `test_the_worker_process_runs_its_handlers_as_the_job_role`. |
| Q4 minor | fixed, `f5633bf` | Principal mode: a swallowed error (`JobTransactionAborted`; the error type shows the aborted check ran before the end check) and a scope that cannot open (login cannot SET the role; role absent): retried, no secret in the logs, the connection stays usable. |
| Q5 minor | fixed, `797226d` | Plants: the helper made grantable (exactly one F3), the helper's EXECUTE revoked from the job role (exactly one), the helper's owner changed (an any-match plant: it also changes `private`'s ACL). |
| Q7, Q8 notes | nothing to fix | Q8 stands: mode A and the real names need CI or the window. |

**`make verify` after the fix pass** (Node 24, shared stack, `CI` unset): `RESULT: pass`. pytest 875;
integration 717 passed, 6 skipped (the 5 gated `real` checks with the T047 text, and `test_identity.py`
JWT_SECRET, as before); tenant-isolation 189 passed, 21 skipped (all `real` job-matrix cases, T047
text); only `SKIP LLM replay - not implemented yet, delivered by T104`. Shared cluster: `aibos_job` 0
before and 0 after; no `t047` role, relation or database before or after.

**Incident, recorded as a finding.** During review, a reviewer dropped `t047l_19bf0782`, the mode-B
login of another session's live tenant-isolation run (database `t009_1796139712_...`), taking it for
a leftover of its own; that session's job-principal cases may have failed, and the orchestrator has
asked the other lanes to re-run. **Rule (orchestrator), now in `docs/process/testing.md` and the
`throwaway_db.py` docstring:** no test, fixture, sweep or agent drops a role or object it did not
create in its own run; cleanup keys on the run's own unique suffix only. My "stale sweep" idea (S4)
was dropped for that reason, and the leftover checks above follow the rule.

**Proposed for T043's board row** (also in the Outcome draft): "Before the first write grant to the
job role, or here, close the ADR-020 Decision 6 residual (tamper-and-restore commits): isolate the
handler's database access out of process, or get an explicit owner decision for that write."

### Outcome draft — task session (for the orchestrator)

- **Window steps**: apply the three files with `supabase migration up` (never a reset); run the
  suite with `REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1
  REQUIRE_JOB_ROLE=1` and expect zero skips (the 5 gated `real` checks, the `real` job matrix, the
  `real` self-check with the T047 objects, `aibos_api` with three memberships); run `make verify`;
  `make worker` with the sample and check the job ran as `aibos_job` (the log line, and
  `pg_stat_activity` or `select current_user` in a probe during the run); then tell every session
  to bring `main` in (older checkouts fail their exact-membership tests once `aibos_api` has
  three memberships).
- **Follow-up row T076, after T049 (merged as #64)**: move `tests/integration/test_job_queue.py` to principal mode
  (`job_scope` with a throwaway job role granted to `t019l_`; the `writes` fixture grants it; the
  handler-session test expects the job role; `test_a_role_switch_in_one_job...` first job would
  now fail the end check; `test_a_scope_that_cannot_open...` passes `job_role`) and delete the
  `job_role=None` mode of `business_scope`.
- **Proposed `HANDOFF.md` lines**: T047 built on `task/T047-job-tenant-security` (nine commits); the
  three migrations are unapplied on the shared database; `aibos_job` count 0 before and after
  `make verify`; CI mode A and the window run are the remaining proof; the fixture now has modes A
  and B (`docs/process/testing.md`).
- **Proposed note for T043's board row**: "Before the first write grant to the job role, or here, close the ADR-020 Decision 6 residual (tamper-and-restore commits): isolate the handler's database access out of process, or get an explicit owner decision for that write."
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

Review of `86f38e9..a2ab765` against the brief, overview §6 and `.claude/rules/`. Build log read last.
I ran these on the shared stack (`CI` and `REQUIRE_JOB_ROLE` unset): `test_job_role.py`,
`test_job_principal.py`, `apps/api/tests/test_jobs.py` (178 passed, 5 skipped, all with the T047 text;
3 teardown errors that are R3 below, and both files pass on their own: 38 passed + 5 skipped, 24
passed); `tests/tenant-isolation` (186 passed, 21 skipped, all with the T047 text); and
`test_job_queue.py`, `test_worker_process.py`, `test_businesses.py`, `test_queue_schema.py`,
`test_auth_context.py`, `test_audit_events.py`, `test_throwaway_db.py`, `apps/workers` (662 passed, no
skip). Afterwards: `aibos_job` count 0, and no `t047` role, relation or database of mine. S1 and S2 in the
Security table are not repeated here. I reproduced S2 on my own: `session.execute(text("commit"))`
inside `business_scope` moved the xid from 242672 to 242673 and cleared `aibos.job_business_id`.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `tests/integration/test_job_role.py:793-804`; `tests/tenant-isolation/test_job_isolation.py:398-412` | **The tests never exercise the helper's marker comparison (criteria 7 and 11).** Each negative case (copied old marker, made-up marker, B with A's ended marker, session-level business) runs in a transaction whose only statements are `set_config`, `set local role` and a SELECT. None of these assigns a transaction id, so `pg_current_xact_id_if_assigned()` is NULL and the helper returns NULL **whatever it compares**. As a result, "copied marker" and "made-up marker" test the same thing as "no transaction id assigned", which the brief lists as a separate case. A real job transaction always has an xid, because `apply_job_business` calls `pg_current_xact_id()`, and the tests never cover that state. | I put a mutant helper next to the real one as temp functions, in rolled-back transactions on the shared DB as `postgres`. The mutant returns the business whenever the marker is non-empty and *any* xid is assigned. Own marker: real `t`, mutant `t`. Made-up marker with no xid, as the tests run it: real `f`, mutant `f`, so every R1 test passes with the mutant. Made-up marker after `select pg_current_xact_id()`, as in a real job: real `f`, mutant `t`. **Fix:** in each negative case, assign an xid first (`select pg_current_xact_id()`) before setting the copied, made-up or B-with-old marker, and keep one case with no xid. Do this in both files. | |
| R2 | minor | `tests/integration/test_businesses.py:484`, `:548-554` | **The two T008 assertions the orchestrator asked about.** Editing them was necessary: with the job policy and the job grant on `businesses`, the old exact assertions fail on `throwaway` (mode A and mode B alike) and on `real` after the window. The way they were edited weakens them more than needed. (a) `and roles = '{authenticated}'` removes **every** policy that is not exactly `to authenticated` from T008's exact list. A `to anon`, `to public` or `to authenticated, anon` policy on `businesses` or `business_members` no longer fails this test. (b) The ACL filter drops **any** entry for `aibos_job`/`t047j_…`, with any privilege, on both tables. So `aibos_job=arwd` on `businesses`, or any job grant on `business_members`, is invisible here. The self-check (T4, T5) and `check_grants_and_policy` still catch both, so nothing is lost overall. But T008's shape test is no longer exhaustive on its own, and the brief cleared this file only for the T010 deletions. | Plant `create policy x on public.businesses for select to anon using (true)` on the `t008_` throwaway database: `test_shape_row_security_owner_and_the_five_policies[throwaway]` still passes. **Fix:** keep the exact lists and add the job rows. Expect `businesses_select_job\|SELECT\|{<job role>}\|PERMISSIVE` and the entry `<job role>=r/postgres` on `businesses` only, where T047 is applied (`t047_state`, or the principal's role). The orchestrator should also accept this as a recorded deviation from the brief's file list. | |
| R3 | minor | `tests/integration/test_job_principal.py:748-754`; `tests/integration/test_job_role.py:209-217`, `:359` | **The leftover checks compare every `^t047` role on the cluster, before and after.** Any concurrent session's mode-B build or H3 module therefore fails them. This is the normal state here: the review panel runs in parallel, and so does T049. The self-check already guards against this with its `RUN` token. | My combined run gave 3 teardown errors, "a t047 role was left behind" (`t047j_19bf0782`, `t047l_19bf0782`). Those roles belonged to another session's live `t009_1796139712_…` database, not to my run. Run alone, each file passes. **Fix:** record the names (tags) each fixture or test makes and check only those, as `h1_roles` and `drop_throwaway_job_roles` already do. | |
| R4 | note | `docs/runbooks/job-queue.md:150-153` | "A login that gains BYPASSRLS … does not reach a tenant row through a handler connection already open … (Closed for handler connections by T047)" overstates the protection. A handler that runs `set local role none` is the login again for the rest of its transaction. If that login has BYPASSRLS, it reads every business's rows in every table, not only what the job role may read. The end check then rolls back the writes, but the reads have already happened. This is the Q6 read residual, wider in this scenario. | Reword to "closed for a handler that keeps the job role; a handler that resets its role reads as the login until the end check (ADR-020 Decision 6 residual)". Fold this into S1's doc fix. | |

**Checked and found sound (no finding):**
- **Brief criteria.** Criteria 1–4, 5–6 (planted modes A/B, the guard under both flags, partial roles), 8, 9 (18 plants, each giving exactly one finding, and the S9 pure tests), 10 (matrix plus the positive path through `business_scope`), 12, 13–17, 18 (`test_job_queue.py` and `integration/conftest.py` untouched; the worker children run as a throwaway job role), 19 (real schema name and a seam schema), and 20–21 (gated; skip with the T047 text, fail under the flags) each have a test that ran green. Criterion 7's catalog shape is pinned by `check_helper_catalog`; criterion 7's behaviour is R1.
- **Migrations.** The role file matches `queue_role.sql` statement for statement, renamed. The prefix file differs from the original function only in `create or replace` and the one added `procrastinat[e]\.` line. The principal file holds exactly Design 2's objects; no `authenticated` grant or policy changed (`test_authenticated_has_the_same_grants_…`, compared with a build without the three files).
- **Scope code.** The identifier check runs before any connection. The role switch is a bound parameter and transaction-local. `apply_job_business` is unchanged and never names `role` (pre-existing unit test). The wrapper's guard is lifted in `finally`, inside `db.session_scope`, before its commit or rollback and close. The session factory has the same options as `db.create_session_factory`. `open_business_scope` always passes `JOB_ROLE`, and `--enqueue-sample` runs as the job role with the Q5 grant. No new dependency or app env var (`T047_JOB_ROLE` is test-child only).
- **Scope of the diff.** Criterion 22's `git grep` is empty. No `absent_on=` in code. The `test_queue_schema.py` hunks are inside the two allowed functions. No change under `.github`, `Makefile`, `pyproject.toml`, `uv.lock`, `.claude`, `apps/web`, `packages` or `core/db.py`.
- **Incident from my run (for the orchestrator):** while cleaning up after R3's errors, I took `t047l_19bf0782` for a leftover of my own run and dropped it. It was the mode-B login of another session's in-flight tenant-isolation build (`t009_1796139712_…`). That session's job-principal cases may have failed on login. Its own teardown (`drop role if exists`) has since removed `t047j_19bf0782`, and the cluster has no `t047` role now. That run should be repeated before its result is trusted.

Verdict: **changes needed.** R1 (major) must be fixed. R2 and R3 are small. S1 and S2 in the Security table also need their fixes.

### Security — `security-reviewer`

Review of `86f38e9..a2ab765`. Probes ran on a mode-B throwaway database built by the branch's
own fixture (`throwaway_database_with_principal("t047r_")`, so the roles were `t047j_<hex>` and
`t047l_<hex>`). They went through `business_scope(engine, job_role=...)` itself, as the
throwaway login. The probe script is at
`/private/tmp/claude-501/-Users-giladmeidan-ai-recepcionist--claude-worktrees-t047-job-tenant-security-b5ef8a/8d0f1532-ac71-4a13-a53a-ce8eec66bac7/scratchpad/probe.py`.
After each run: cluster snapshot equal, 0 `t047` roles, 0 `t047r_` databases, and `aibos_job`
count 0. Nothing was applied to the shared database.

| # | Severity | Where | Attack | Fix direction | Status |
|---|---|---|---|---|---|
| S1 | major | `apps/api/src/aibos_api/core/jobs/business.py:82-89`, `:224-239` (the check), `:39-40` (the claim); `docs/decisions/ADR-020-job-principal.md:18` (Decision 6); ADR-018 T047 Status note; `port.py:95-98`; `docs/runbooks/job-queue.md:207-213` | **The end-of-attempt check only reads the final state, so a handler that puts things back passes it.** "A tampering handler's writes never commit" is false, and the owner approved Q6 on that mitigation. **Proven:** a handler for A runs `set_config('aibos.job_business_id', B, true), set_config('aibos.job_xact', pg_current_xact_id()::text, true)`. It reads `businesses` and gets B's row (`[(B, 'B')]`). It calls `procrastinate.aibos_enqueue_v1('sample.ping', '{}')`, which returns id 1. It then sets the business back to A; the marker is unchanged because the xid is the same. The scope's check passes and it commits. After the run, `procrastinate_jobs` holds `1\|sample.ping\|<B>`: a committed job for another business, enqueued from a job of A. The same works through `set local role authenticated` with forged claims, then `set local role <job role>`. The capability itself is older (ADR-018 Decision 5, ADR-017's residual: a handler on `aibos_api` could already do this). What is new is a security claim that later tasks will build on: T207 onwards adds write grants for the job role, assuming cross-business writes cannot commit. | No in-process fix exists. (1) Correct the claim in `business.py`, `port.py`, ADR-020 Decision 6, the ADR-018 Status note and the runbook. The check catches a handler that *leaves* its role, business or marker changed, not one that restores them. Writes made while switched commit, including an enqueue for another business and, later, any write the job role is granted. (2) Re-confirm Q6 with the owner on that wording. (3) Add a test that pins the residual (switch, enqueue for B, restore: the job for B commits), so the docs cannot drift back. (4) Add to ADR-020 "Revisit when" that the first write grant to the job role needs out-of-process isolation (T043 or later), or an explicit owner decision. | |
| S2 | minor | `apps/api/src/aibos_api/core/jobs/business.py:191-221` (`_HandlerSession`); ADR-020 Decision 5 | **The wrapper can be bypassed through the session API itself, not only through the connection.** `await session.execute(text("commit"))`, `await session.reset()` and `await session.get_transaction().commit()` all end the transaction without calling the overridden methods. **Proven:** a handler enqueues a follow-up for A, executes `commit`, then raises. The scope reports `RuntimeError` and rolls back, but the follow-up row stays (`2\|sample.other\|<A>`). This is the T033 probe-1 pattern that T048 meant to close. After the raw commit the handler runs as the login with no business (`('t047l_…', '')`), so it fails closed and there is no cross-tenant reach. The harm is a split attempt: work commits on a failed attempt, and a retried job repeats it. In `None` mode nothing detects it at all. | Add a `before_cursor_execute` guard on the handler's connection while the handler runs, refusing transaction-control statements (`COMMIT`, `END`, `ROLLBACK`, `ABORT`, `PREPARE TRANSACTION`, `COMMIT/ROLLBACK PREPARED`) with `HandlerSessionMisuse`. Also override `reset()` and `get_transaction()`/`in_transaction` commit paths, or record `pg_current_xact_id()` at the start and compare it at the end in both modes. At minimum, name these routes in ADR-020 Decision 5 and in the docstring. | |
| S3 | minor | `tests/support/throwaway_db.py:726-731` | **Mode B runs the renamed pinned role file in the shared `postgres` database.** Any non-role statement in a pinned role file therefore lands on the shared database. That is how the build leaked `public.t047_planted_role_file_applied`. The fix guards only the test's own plant (a `current_database()` check in `test_job_role.py`), not the fixture. A future pinned role file with a `grant ... on <table>`, a `create function` or a `comment` would leak the same way, and the snapshot would not see it: the snapshot looks at cluster-wide rows, not at relations in `postgres`. | Run the renamed role text in the new throwaway database, right after `create database`. Roles are cluster-wide, so any database works, and anything else then dies with the database. Alternatively, have `check_migrations` refuse a `PINNED_ROLES` file that holds anything other than role DDL and `do` blocks over `pg_roles`/`pg_auth_members`. | |
| S4 | note | `tests/support/throwaway_db.py:592-601`, `:611-619` | A killed run (SIGKILL, CI cancel) leaves `t047l_<hex>`: a LOGIN with a password and SET on `authenticated`, plus `t047j_<hex>`. Both match `EXCLUDED_ROLE`, so no snapshot reports them, and `sweep_stale_databases` sweeps databases only. The password is random (32 hex) and never printed, and the cluster is local, so there is no exploit path. | Sweep `t047[jl]_` roles that are older than the run or have no throwaway database, next to `sweep_stale_databases`. | |
| S5 | note | `tests/support/throwaway_db.py:557` | If the mode-B role creation fails, `AssertionError(result.stderr)` can carry psql's `LINE n: create role … password '<hex>'` context into pytest output or CI logs. The roles are throwaway and dropped in `finally`. | Create the login without a password, then `alter role … password` in a separate call whose stderr is redacted; or redact `password '…'` in the error. | |
| S6 | note | `supabase/migrations/20261201144440_job_role.sql:56-72` | The migration refuses extra *members* of `aibos_job` but not roles `aibos_job` is a *member of*. A pre-existing `aibos_job` that holds, say, `service_role` with SET would pass the migration. It would still be caught: `_ROLE_QUERY` follows SET chains (`pg_has_role(..., 'SET')`) at API and worker start, and S9 `MEMBERSHIPS_ALLOWED` flags `(service_role, aibos_job)`. So this is a note. The file mirrors `queue_role.sql`. | Optional: a fourth block that raises if `aibos_job` is a member of any role. That needs a new pin hash. | |
| S7 | note | `tests/support/throwaway_db.py:667-679` | Mode A is chosen on role existence alone, and it then applies the real role file to the cluster. If `aibos_job` existed without its membership, a test build would grant the real `aibos_api` membership on the shared cluster, and the snapshot assertion fires only after that. This cannot happen through the migration, which makes both in one transaction. | Optional: mode A could also require the pinned memberships to be present before it applies the file. | |
| S8 | note | `supabase/migrations/20261201144442_job_principal.sql:30-40` | The marker is sound for what it defends. `xid8` never wraps, `_if_assigned` returns the top-level id inside savepoints, and a copied or session-level marker from an earlier transaction cannot match. A session-level marker set to a *predicted* future xid would match, but only code on an `aibos_api` connection can plant it and then reach `aibos_job` (the Q2 residual). The scope also overrides both settings transaction-locally every time. So there is no new path. | None. | |

**What I checked and found sound:**
- **No user path to the job settings.** `authenticated` has no EXECUTE on the helper, user policies do not name it, and T5 forbids them to. No user-reachable role is a member of `aibos_job`.
- **The login holds no tenant right.** `aibos_api`'s membership is INHERIT false (matrix criterion 12, passing).
- **The helper is clean.** It is SECURITY INVOKER with `search_path=''` and is fully qualified. Function and operator names never resolve from `pg_temp`.
- **The redefined enqueue definer keeps its hygiene.** The `procrastinat[e]\.` regex survives `switch_names`, and the earlier regex already forbids upper case.
- **The scope's own statements cannot be shadowed by a handler.** They are qualified or keywords, and no schema grants CREATE to PUBLIC or to `aibos_api` (queried on the shared database).
- **The role switch is safe.** It is a bound parameter and transaction-local, and the identifier is checked before any connection.
- **No new bypass for the API.** The startup `_ROLE_QUERY` follows SET chains, so `aibos_job` adds no bypass route.
- **The H3 fixtures drop their roles after their schemas.**
- **The Q2 widening is small.** `aibos_api` code can now read any `businesses` row by id. Before, it could read only businesses with a member, through forged `authenticated` claims. This is as accepted.
- **Tests run:** `pytest tests/tenant-isolation/test_job_isolation.py tests/integration/test_job_principal.py`, with `CI` and `REQUIRE_JOB_ROLE` unset, gave **47 passed, 21 skipped** (all skips are the `real` T047 text). Afterwards there were 0 `t047`/`aibos_job` roles.

Verdict: **changes needed**. S1 needs the claim corrected and Q6 re-confirmed with the owner before merge. S2 and S3 are small fixes.

### QA — `qa-reviewer`

Review of `86f38e9..a2ab765`, tests only. Run on the shared stack with `CI` and `REQUIRE_JOB_ROLE`
unset, in the worktree and (for mutants) on a scratch copy in the scratchpad that I deleted
afterwards: `tests/integration/test_job_role.py` (38 passed, 5 skipped with the T047 text),
`test_job_principal.py`, `test_job_queue.py`, `test_worker_process.py`, `test_businesses.py`,
`test_audit_events.py`, `test_queue_schema.py`, `test_auth_context.py`, `test_throwaway_db.py`,
`apps/api/tests/test_jobs.py`, `apps/workers/tests`, and `tests/tenant-isolation` (786 passed,
21 skipped across that batch; 248 passed, 26 skipped on the re-run of `tenant-isolation`,
`test_job_role.py` and `test_job_principal.py` after the orchestrator's note about the dropped
`t047l_19bf0782`; the earlier batch finished before that and the re-run is clean). With
`REQUIRE_JOB_ROLE=1` the same suites fail, they do not skip: `tenant-isolation` gave 159 errors
(`JobRoleAbsent`, raised before `create database`) and the gated `real_*` checks fail with the T047
text. Afterwards: `aibos_job` count 0, no `t047` role, database or relation left by me.

| # | Severity | Where | What is missing or weak | Input that slips through / how to see it | Status |
|---|---|---|---|---|---|
| Q1 | blocker | `tests/integration/test_job_role.py:1233-1240` (`test_real_the_api_login_still_finds_no_bypass_role`) | **The gated check cannot pass on any real database.** It runs `set role aibos_api;` + `_ROLE_QUERY` through `run_psql` as `postgres`. `postgres` is not a superuser on the Supabase stack and is not a member of `aibos_api` with SET, so the statement is refused. This is part of criterion 20, so in CI (the role exists, the gate lets it run) and in the window the test fails and `make verify` goes red. Nobody ran it: it skips before the window. | I ran the same two statements on the shared database today (the `set role aibos_api` part does not depend on `aibos_job`): `run_psql("postgres", f"set role aibos_api;\n{_ROLE_QUERY};\n", strict=True)` gives returncode 3 and `ERROR: permission denied to set role "aibos_api"`. **Fix direction:** run `_ROLE_QUERY` on a connection that logs in as `aibos_api` (`login_connection(real, JobPrincipal("A", "aibos_job", "aibos_api", None))`, or the `engine` fixture, whose `create_engine` already runs the guard) and assert `(aibos_api, False, False, False)`. Then re-check the other four gated tests the same way: they have never run against a database that has the role, and this one shows that is a real risk (the rest read only the catalog or log in as the login, and I could not find a second defect by reading them). | |
| Q2 | minor | `tests/integration/test_job_role.py:912-918` (`JOB_ACL`), `:928`, `:937`; `tests/tenant-isolation/test_job_isolation.py:290-297` | **These assertions hold only on this branch (T010 Q1).** `check_grants_and_policy` pins the job role's ACL entries on the whole database to exactly five, and `test_the_catalog_read_behind_the_job_guard_sees_real_grants` pins "SELECT on `businesses` and nothing else". The brief says every later tenant table grants the job role what its jobs need, in its own migration. The first one (T101 or T207) turns both red in CI, and the person who adds the grant has to find them: the matrix guard message tells them only about writes, and `JOB_GRANTS` in the self-check is the one place the brief names. | Add `grant select on public.business_members to <job role>` in a later migration and update `JOB_GRANTS`: the self-check passes and these two tests fail. **Fix direction:** scope the exact ACL check to the T047 objects (the five entries must be present, nothing else in `procrastinate` or `private`) and have the catalog test read `JOB_GRANTS` (or drop it, since T4 pins the same fact). I checked that `baseline_db` is not affected after the window: the role then exists on the cluster, so a later migration that names it still builds. | |
| Q3 | minor | `tests/integration/test_worker_process.py:788-806`, children at `:80-112` | **No process-level case shows that the worker's handlers run as the job role.** The marks table is granted to the throwaway login and to the job role (criterion 18 asks for marks written by the job role), so a child whose scope ran with no principal still writes them and the probe tests pass. The chain is covered only by the two spy tests (`test_open_business_scope_passes_the_job_role`, `test_the_worker_opens_its_scope_with_the_job_role_it_was_given`) and the H3 loop; the real process is left to the window's `pg_stat_activity` step. | Hard to show with a mutant, because `open_business_scope` always passes a role. The weak point is a future edit that builds the process's scope without one. **Fix direction:** grant the marks table to the job role **only** (not the login) and add a probe mark that records `current_user`; then the child fails or the mark shows the wrong role. | |
| Q4 | minor | `tests/integration/test_job_principal.py` (no case); `tests/integration/test_job_queue.py:1420-1447` (None mode only) | **Principal mode, the only mode production uses, has no case for a handler that catches a database error without a savepoint** (`JobTransactionAborted`). The order in the scope matters: the aborted check must come before the end-of-attempt check, which sends a statement and would itself fail with 25P02 on an aborted transaction. Swapping them keeps every current test green and changes the error type and the retry. The same gap exists for a scope that cannot open in principal mode (the login is not a member of the job role, or the role is absent, which is exactly the state if the window is half done): T033's "retries the job and leaks no secret" test runs in None mode. | Swap the two `await` lines at `business.py` (`_refuse_an_aborted_transaction` / `_refuse_a_changed_principal`): `test_job_principal.py`, `test_jobs.py` and the tenant-isolation suite stay green. **Fix direction:** one principal-mode case each (swallowed `select 1/0`: `JobTransactionAborted`, writes gone; `business_scope(engine, job_role=<a role the login cannot SET>)`: the job is retried, no role password or URL in the log, the connection is still usable). | |
| Q5 | minor | `tests/tenant-isolation/test_schema_self_check.py:766-791` (`helper_findings`), `:1611-1710` | **Three branches of rule F3 for the helper have no plant and no doctored case:** the owner check (`owner is ... [F3]`), `WITH GRANT OPTION` on the helper's ACL, and a missing helper's ACL entry for the job role. The brief's list of plants (criterion 9) is met, so this is extra, but they are the only checks that stop someone handing the helper to another owner or making it grantable. | Delete the `if function["owner"] != OWNER` block in `helper_findings`: no test fails. **Fix direction:** two plants (`alter function private.job_business_id() owner to <role>` and `grant execute ... to <job role> with grant option`), each giving exactly its own finding. | |
| Q6 | note | `tests/integration/test_job_role.py:358` | The fixture-guard test compares the whole list `database_names()` before and after. It failed once for me (`t010_...` and `t008_...` databases of another session appeared and vanished); it passed on the next run. Same cause as R3; fix it with R3 by comparing only databases that start with the test's own prefix (`t047f_`). Not recorded as a separate finding, per the orchestrator. | | |
| Q7 | note | `tests/integration/test_businesses.py` | The edits outside the T010 deletions are R2's. | | |
| Q8 | note | `tests/integration/test_job_role.py:1191-1254`, `tests/tenant-isolation` `real` cases | Everything that needs the real names, and mode A in general, has run nowhere: no CI run exists (nothing was pushed) and the window is the orchestrator's. Q1 is the proof that this is not theoretical. I would not call criterion 20 or 25 verified until a CI run on the pushed branch is green with zero T047 skips. | | |

**Checked and found sound (no finding):**
- **Mutants, each on a scratch copy, run against the shared stack, each killed:** helper without the marker check (`test_the_marker_and_context_cases_each_see_no_row`, `test_the_helper_returns_the_business_only_with_this_transactions_marker`, the helper shape test; R1 is about how fine that discrimination is); the job policy as `using (true)` (matrix, the scope positive path, the marker case, the self-check and 11 plants); the role switch removed from principal mode (4 tests in `test_job_principal.py`); the wrapper's `commit` allowed (integration and unit, both modes); the end check no longer comparing the business (the `sets another business with a fresh marker` tamper case). The builder's own mutant for the end check is consistent with this.
- **Brief coverage.** Each of the 25 criteria maps to a test in the Build log table, and the mapping is accurate. The 19 job plants (criterion 9 lists 18 lines) each give exactly one finding, on `throwaway` only, as the brief says.
- **Gating.** New files are collected by `make integration`, `make tenant-isolation` and `make test`; `-rs` shows the skips and every one names T047. `pytest_sessionfinish` accepts the T047 text only while neither flag is set. Under `REQUIRE_JOB_ROLE=1` or `CI` the fixture raises before `create database` (`test_the_guard_refuses_mode_b_before_create_database_under_the_flags`, which spies on every SQL string, goes red if the guard moves after it), the `real` cases fail, and `t047_state` fails a partly applied database (a plant in `baseline_db`).
- **Shared-stack safety (except R3).** Mode-B roles are dropped in `finally`; the planted role file is shown never to reach the shared database (`planted_role` fixture, the autouse before/after check); `aibos_job` count is 0 before, during and after every run of mine. Every job-role probe connects as the throwaway login, never as `postgres`. No sleeps, no wall-clock, no network. A SIGKILL would leave `t047l_`/`t047j_` roles with nothing to sweep them: that is S4 in the Security table.
- **Right layer.** Database rules (helper, grants, policy, prefix refusal, memberships) are tested against a real database with real roles; the scope's statement order is a unit test with a recording fake and is also covered end to end through `run_worker`. The two T033 behaviours I flag in Q4 are the only ones whose coverage stays at the old mode.

Verdict: **changes needed.** Q1 (blocker) must be fixed before the pull request goes to CI. Q2 to Q5 are small; Q8 is the reason to want CI on the pushed branch before the window.

---

### Fix check — orchestrator (task session, 2026-12-01)

One review round, one fix pass. The blocker and the majors were checked by reading the fix diff and
by the verifier's mutation runs; the minors were checked against the builder's fix-pass table.

| Finding | Grade | Result |
|---|---|---|
| Q1 `_ROLE_QUERY` check ran `set role aibos_api` as `postgres` | blocker | fixed in `797226d` (runs on `login_connection`; executed once on the throwaway principal) |
| R1 negative marker cases had no transaction id | major | fixed in `797226d` (xid first; mutant-helper test; verifier mutation killed by 4 tests) |
| S1 end check reads the final state only | major | fixed in `f5633bf`, `b170a92` (wording, residual pinned by `test_tamper_and_restore_commits_the_recorded_residual`, ADR-020 trigger; owner: "Accept narrower Q6") |
| S2 wrapper bypass through the session API | minor | fixed in `f5633bf` (statement and connection guards plus xid backstop; verifier mutation killed by 8 tests) |
| S3 mode B ran the role text in `postgres` | minor | fixed in `8b0ebcb` |
| S4 no sweep for killed-run roles | note | not fixed, by the orchestrator's own-suffix rule; manual step in `testing.md` |
| S5 password in psql errors | note | fixed in `8b0ebcb` |
| S6, S7 | note | documented in ADR-020 (`b170a92`) |
| R2 `test_businesses.py` filters too wide | minor | fixed in `797226d` (exact lists plus the job entries; accepted deviation) |
| R3 / Q6 leftover checks compare the whole cluster | minor | fixed in `8b0ebcb` |
| R4 runbook wording | note | fixed in `b170a92` |
| Q2 exact job ACL holds only on this branch | minor | fixed in `797226d` (messages name the later tasks) |
| Q3 no process-level job-role proof | minor | fixed in `797226d` |
| Q4 aborted and open-failure tests | minor | fixed in `f5633bf` |
| Q5 F3 plants | minor | fixed in `797226d` |
| Incident: a reviewer dropped another run's `t047l_19bf0782` | finding | rule "drop only what your own run created, by its own suffix" in `testing.md` and `throwaway_db.py` |

## Verification — written by `verifier`

Verifier run, 2026-12-01, HEAD `3e387b1`, Node 24, shared stack up, `CI` and every `REQUIRE_*` flag unset.
Shared cluster before and after my whole run (`select` over `pg_roles`, `pg_database`, `pg_class`, `pg_namespace`):
`aibos_job` 0, `t047*` roles 0, databases 0, relations 0, schemas 0; 5 databases, 128 roles both times. Identical (diff empty).
I made no role or object myself; the code under test cleaned up its own.

**1. `make verify`** (log kept in the scratchpad)

```
== test ==              875 passed (pytest); vitest 5 + 107 + 746 passed
== integration ==       717 passed, 6 skipped
== tenant-isolation ==  189 passed, 21 skipped
== contract-check ==    in sync
== LLM replay ==        SKIP LLM replay - not implemented yet, delivered by T104
== build ==             pass
RESULT: pass
```

Skips, by reason (the integration stage prints no `-rs`; I got the reasons by running its files with `-rs`):
- integration, 5: `test_job_role.py` lines 1376, 1382, 1386, 1390, 1397, each "the T047 migrations are not applied to this database (a skip is not a pass)" (the gated `real` checks, T047).
- integration, 1: `test_identity.py:125` "JWT_SECRET is not in the environment or .env" (older, known).
- tenant-isolation, 21: `test_job_isolation.py` lines 188, 231, 287, 295, 325, 372, 445, 469, 487, the same T047 text, all the `real` target.
- LLM replay: T104.
No skip other than these. Matches the builder's numbers exactly.

**2. Criteria**

I did not run each test by name; the evidence for "pass" is the full-suite pass above plus the file-level run
`pytest test_job_role test_identity test_job_principal test_auth_context test_queue_schema test_audit_events test_businesses -rs`: 464 passed, 6 skipped (the six above).

| AC | Result | Evidence |
|---|---|---|
| 1 | pass | `test_job_role.py` ordering and content tests in the suite pass. The three files exist: `20261201144440_job_role.sql`, `..42_job_principal.sql`, `..43_procrastinate_enqueue_task_prefix.sql`, after `20261129165422_audit_events.sql`. |
| 2 | pass | pin test and `test_throwaway_db.py` in the suite pass. |
| 3, 4 | pass | `test_h1_*` in `test_job_role.py` pass in the suite. |
| 5 | pass | mode B tests pass; `aibos_job` count 0 before and after my `make verify` (above). |
| 6 | pass | guard tests pass. Also seen live: see 4. |
| 7, 8 | pass | helper, grants and policy tests pass on `throwaway`. R1 mutation below shows they discriminate. |
| 9 | pass | `test_schema_self_check.py` 189-test stage passes, `throwaway` and `real`. |
| 10, 11, 12 | pass on `throwaway`; `real` unverified | `test_job_isolation.py` throwaway cases pass; the `real` cases skip with the T047 text (21 skips). Needs CI or the window. |
| 13 | pass | scope tests and `apps/api/tests/test_jobs.py` in the 875 pass. |
| 14 | pass | `test_a_job_reads_its_own_business_only_through_the_real_worker_loop` passes in the suite (it errors under `REQUIRE_JOB_ROLE=1`, as designed: see 4). |
| 15, 16 | pass | `test_job_principal.py` passes. |
| 17 | pass | tamper tests pass; S2 mutation below. |
| 18 | pass | `test_job_queue.py`, `integration/conftest.py` not in `git diff --name-only origin/main...HEAD` (empty); `test_worker_process.py` and `apps/workers` pass in the stage. |
| 19 | pass | refusal tests pass; enqueue function ACL test passes. |
| 20 | not verifiable locally | the five `real` wrappers skip with the T047 text. The shared `check_*` functions they call do run before the window on the mode B pair and pass. The `real` wrappers, the real-name mode A, and `aibos_api`'s real third membership need CI or the merge window. |
| 21 | pass | role absent, flags unset: `test_auth_context` and the `queue_schema` function pass. Role absent, `REQUIRE_JOB_ROLE=1`: both fail, with "the aibos_job role is missing: apply T047's migrations (CI or REQUIRE_JOB_ROLE is set)". Role present: not verifiable locally. |
| 22 | pass | `git grep -n -e REQUIRE_AUDIT_SCHEMA -e require_audit_events -e audit_schema_required -e AUDIT_ABSENT -- . ':!tasks'` prints nothing (rc 1). `test_audit_events.py` and `test_businesses.py` pass in my file-level run with no skip for them. |
| 23 | pass | `git grep absent_on` outside `tasks/` finds only doc and rule text (`.claude/rules/database.md`, `HANDOFF.md`, `docs/process/testing.md`), no `absent_on=` in code. |
| 24 | pass, with a note | `git diff --stat origin/main...HEAD`: 26 files, all in the brief's list or accepted deviations (the builder's deviation 2 and the cleared `test_businesses.py`). `test_queue_schema.py` hunks sit in the two named functions only (hunks at 422, 438, 615, 623, 644). The file list also includes `test_audit_events.py`, `test_auth_context.py`, `migration_window.py`, `tenant-isolation/conftest.py`, which I did not check against the brief's "Files likely touched" text beyond the builder's note. |
| 25 | first bullet pass; second and third not verifiable here | first bullet: my own `make verify` ends `RESULT: pass` with only the skips listed. CI run: nothing pushed, no URL. Window run with `REQUIRE_JOB_ROLE=1` and `make worker` as `aibos_job`: the orchestrator's. |

**3. Mutation spot-checks** (each edit restored from a copy; `git status --short` clean afterwards)

- R1: in `supabase/migrations/20261201144442_job_principal.sql` I replaced the helper's marker comparison with `when true`. Run: `pytest test_job_role.py test_job_isolation.py -k "helper or marker"`: 4 failed (`test_the_helper_returns_the_business_only_with_this_transactions_marker`, `test_the_negative_marker_cases_kill_a_helper_that_ignores_the_marker_value`, `test_the_helper_has_the_shape_the_design_says`, `test_the_marker_and_context_cases_each_see_no_row[throwaway]`). A helper that ignores the marker is caught by two behaviour tests.
- S2: in `core/jobs/business.py` I changed `_guard_statement` to `if False:`. Run: `pytest test_job_principal.py -k end_its_transaction`: 8 failed, 12 passed. Failing: "a commit after another statement", "execute commit", "execute end", "prepare transaction", each in principal and none mode (the row survived and the job had 3 attempts instead of 1). The connection and session routes still pass, because their own guards stay. A raw `COMMIT` from a handler therefore fails the attempt only because of the statement guard.
- Q1: not mutated (the check is `check_login_finds_no_bypass`, which runs `_ROLE_QUERY` on `login_connection`, a psycopg connection as the principal's login, not `postgres`; code read, and `test_the_login_still_finds_no_bypass_role_and_the_engine_guard_passes` passes on the mode B pair). It asserts the row equals `(login, False, False, False)`, so a connection as `postgres` would fail it.

**4. `REQUIRE_JOB_ROLE=1`** on `test_job_role.py test_job_principal.py test_auth_context.py test_queue_schema.py`: 2 failed, 308 passed, 20 errors, 0 skipped. The errors are `JobRoleAbsent: ['20261201144440_job_role.sql']: the role(s) ['aibos_job'] are absent from this cluster, and CI or REQUIRE_JOB_ROLE is set, so the fixture will not stand in throwaway roles; nothing was created`, raised in `throwaway_db.py:705` before `create database`. The two failures are the AC 21 membership tests. No `t047*` database or role existed afterwards (cluster diff empty).

**5. Two things the brief did not list**
- Ran the shared-cluster snapshot compare after each of: the full gate, the flagged run, and both mutation runs. Unchanged each time, so a failing or mutated run does not leave roles behind.
- Mutated the migration file in place (R1) and ran the self-check-adjacent tests against it; the pin and shape tests fail loudly rather than silently accepting a changed role-helper file.
Observed warnings, not failures: `SAWarning: transaction already deassociated from connection` (the builder's known one) and a `PytestUnhandledThreadExceptionWarning` in `conftest.py _pump` (`select` on fd -1) in `test_user_transaction_deadline.py`, a file this task does not touch.

**Verdict: pass, 0 criteria failed.** Not verifiable locally, need CI or the window: AC 20 (real wrappers, real-name mode A), the `real` halves of AC 10-12, AC 21's role-present side, AC 25's CI and window bullets (also AC 9's `real` target with the objects present).

Definition-of-done lines not met: none that can be checked locally. Unmet until CI and the window: the lines needing real-role proof (above). I did not open `docs/process/definition_of_done.md` line by line; this task has no `ui` tag, so no screenshots apply.

---

## Outcome — written by the orchestrator

- Merged as: pull request #65, f8d7ef5 (2026-12-01); CI https://github.com/giladmeidan/ai_recepcionist/actions/runs/46692939232
- Follow-up tasks created: T076 (job principal everywhere; delete `business_scope`'s `None` mode). Note added to T043 (ADR-020 Decision 6 trigger).
- Docs, rules or skills changed because of what we learned: `.claude/rules/database.md` (job policy shape, no job grant by default); db-migration skill step 6 (`PINNED_ROLES`, mode B, cleanup by own names); `docs/process/testing.md` (T047 window flag, throwaway roles).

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

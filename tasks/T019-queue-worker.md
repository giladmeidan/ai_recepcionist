# T019 — Job queue in the dev database: queue schema, worker queue role, enqueue under the app role

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `schema` `security` |
| Depends on | T011 (port, fake, adapter), T006 (app role, no PUBLIC EXECUTE), T007 (`bypass_refusal`) |
| Branch | `task/T019-queue-worker` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### This brief proposes a split

The board row is too big for one pull request (workflow.md "Sizing and slicing": about 400
changed lines). Estimated as one task it is about 1,100 changed lines: about 400 of source and
SQL, about 600 of tests and about 100 of docs. That excludes the 640 lines of Procrastinate's
`schema.sql`, which is copied verbatim like a fixture. It splits cleanly into three pieces, each
of which leaves `main` green:

1. **T019 (this brief, narrowed):** the queue schema in the dev database, a narrow worker queue
   role, the enqueue path under the app role, and the bypass-role check on the worker's queue
   pool. This is the `schema` and `security` core. It must come first, because the other two
   build on its grants.
2. **T033 (proposed):** `BusinessScope` yields the scoped session that handlers receive (T011
   Code #11 / S5).
3. **T034 (proposed):** the runnable worker process: `python -m aibos_workers` with startup
   checks, signal handling and graceful shutdown, `make worker` running `sample.ping`, a runbook
   line, and the concurrency tests (T011 QA #11).

Every clause of the board row is mapped below. It is either an acceptance criterion here, or
"Out of scope, because split to T033/T034" with a draft criterion in "Proposed split" at the end,
so nothing is lost. If the orchestrator or the owner rejects the split, the draft criteria S1–S7
and W1–W10 join this brief, and the size note above applies.

### Process rules for every agent on this task

This task runs as a task session that an orchestrator starts (workflow.md "One orchestrator,
several task sessions").

- Never merge. Never bring `main` into this branch: the orchestrator does that at merge time.
- Never edit `tasks/BOARD.md` or `HANDOFF.md`. Proposed board rows and handoff lines go in this
  file's Outcome draft.
- Never run `make down`, `supabase stop`, `supabase db reset`, `supabase migration repair` or a
  stack restart. Other worktrees share one stack.
- A new worktree needs `make setup`, then `make up`, before `make verify`. Use Node 24
  (`nvm use`).
- Apply migrations to the shared stack with `pnpm exec supabase --agent no migration up`. A
  pending migration whose timestamp is older than one already applied needs
  `migration up --include-all`.
- Real model calls go to Haiku (`claude-haiku-5-5`) only. None are expected here.
- Nothing paid, no new accounts, no real secrets. The throwaway test passwords are random per run
  and never printed.
- Edit only the paths in "Files likely touched". If the design needs a forbidden file, stop and
  raise it with the orchestrator. Do not edit it.

### Product plan §9.1 in plain words, and how this task relates to it

**What §9.1 says** (`docs/product/product_plan.md`, "9.1 Core entities"):
- It lists the product's main tables. Examples: `businesses` and `business_members` (M0); hours,
  services, policies, proposals, snapshots and conversations (M1); bookings and integrations
  (M2).
- Every row that belongs to a business carries a `business_id`. Row-Level Security (RLS) on those
  tables makes sure one business's people can never see another business's rows (§9.4).
- The shapes of snapshots, tool contracts and vertical templates live in
  `packages/domain-schemas`.
- **"Job tables belong to the queue library's own schema, not to application migrations."** The
  background-job queue's tables are the library's (Procrastinate's), not tables we design.
- Table names are a baseline. Merged migrations are the final word.

**How T019 relates:**
- T019 creates no §9.1 entity. It installs Procrastinate's own tables, unmodified, in their own
  Postgres schema `procrastinate`. They are never in `public`.
- We do add a few things inside that schema: one small enqueue function, the grants, and a fixed
  `search_path` on the library's functions. So the schema is "library tables plus our narrow
  door into them".
- The SQL reaches the database through a file in `supabase/migrations`, because that is the only
  way a schema reaches the local database and, at M4, hosted Postgres. Neither the app role nor
  the worker may create schemas, and the library's docs advise against auto-applying the schema
  at runtime.
- The orchestrator's reading (T011 Outcome) is that the library's unmodified SQL in its own
  schema is infrastructure, not "an application migration" in §9.1's sense. **The owner confirms
  that reading (Open question Q1).**

**How the "every tenant row has `business_id` and RLS" invariant is kept** (overview §6,
invariants 1–3). The queue table holds every business's jobs in one table. The `business_id` is
inside each job's JSON `args`, not in a column, and the table has no RLS. RLS is not the
protection here. Nobody who serves a user can reach the tables at all:

1. **No grants to `anon`, `authenticated`, `service_role`, `authenticator` or `PUBLIC`** on the
   schema, its tables, sequences or functions. In particular the queue tables are never granted
   to `authenticated`: with no RLS, any user context could then read every business's jobs. A
   test checks every ACL entry in the schema against an allowlist (AC 8).
2. **The API's login role `aibos_api` gets two things only:** USAGE on the schema, and EXECUTE on
   one narrow `SECURITY DEFINER` function, `procrastinate.aibos_enqueue_v1(task_name, payload)`.
   It gets no SELECT, INSERT, UPDATE or DELETE on any queue table, and no EXECUTE on any library
   function.
3. **The function takes no `business_id` argument.** (owner decision 2026-11-28): it reads the business from the
   transaction's own setting `aibos.job_business_id`, which only server code sets
   (`apply_job_business`), not from `request.jwt.claims`. It trusts the value only with a marker
   set in the same statement, `aibos.job_xact` equal to the function's own transaction id, so a
   stale session-level value on a pooled connection is refused; and `authenticated` has no
   EXECUTE, so a user transaction that sets both still cannot enqueue (AC 13).
4. **Only the worker's queue role `aibos_queue` reads and writes the tables.** It is a NOLOGIN
   role with no privileges outside the queue schema. The worker re-checks the `business_id`
   envelope before every handler call (T011), and T033 runs each handler in a scope bound to
   that business.
5. **`job_status()` stays operations-only** and is never behind a route (AC 19).
6. **Payloads carry identifiers only** (ADR-016). The function caps a payload at 8 KB.
7. **T009** (board row) must teach the tenant-isolation self-check about this schema: tables with
   no `business_id` column, protected by having no grants.

### Goal

The development database holds a real, persistent job queue (Procrastinate 3.12 in schema
`procrastinate`). Application code running as `aibos_api` can enqueue a job only through one
narrow function that takes the business from a server-set transaction setting. Only a narrow queue role can read
or run jobs, and the worker's queue connections refuse a login that could bypass RLS, exactly as
the API's engine does.

Why it matters:
- It is the base for every background job. Phase 2's website crawl, extraction and simulation
  all enqueue.
- It closes the security follow-ups T011 (S6, the "Open for T019" items in ADR-016) and T007 (S3,
  C5) left for this row.
- For Phase 0's exit criteria, it keeps "`make up` and `make verify` pass on a clean clone" true
  with the queue schema present on a fresh database (CI).

### Enqueue path: the design and why

**Chosen: a narrow `SECURITY DEFINER` function, called as `aibos_api` with the job's business in
its own server-set transaction setting (owner decision 2026-11-28; it was "job claims").**

- `procrastinate.aibos_enqueue_v1(task_name text, payload jsonb) returns bigint`:
  - lives in the queue schema, which is not `public` and not exposed (`supabase/config.jsonc`
    `api.schemas` is `public` and `graphql_public` only);
  - is `SECURITY DEFINER`, owned by `postgres` (the migration role, which owns every other object
    here);
  - sets `search_path = ''`, per `.claude/rules/database.md`, and schema-qualifies every relation
    and function in its body. With an empty path the temporary schema is still searched first for
    relations, so an unqualified name could be shadowed;
  - is revoked from PUBLIC and granted EXECUTE to `aibos_api` only, in the same migration (and so
    the same transaction).
- (owner decision 2026-11-28): It reads `business_id` from `current_setting('aibos.job_business_id', true)`, only if
  `aibos.job_xact` equals `pg_current_xact_id()::text` (not `request.jwt.claims`), checks the task name
  and the payload, and calls `procrastinate.procrastinate_defer_jobs_v2(...)` with
  `args = {"business_id": ..., "payload": ...}`. Those are the envelope keys of `port.py`
  (`BUSINESS_ID_KEY`, `PAYLOAD_KEY`).
- The caller is server code in a transaction that runs as `aibos_api`. It first calls
  `aibos_api.core.jobs.business.apply_job_business(session, business_id)`, one statement of two
  transaction-local `set_config` calls (the business and the transaction marker), then `queue.enqueue(session, ...)`. The job commits or rolls back with
  the caller's transaction (ADR-016 kept).
- **Not inside a user transaction (yet).** The board row says enqueue under the app role "goes
  outside the user transaction". Inside `identity.user_session_scope` the role is
  `authenticated`, which has nothing here, so an enqueue there fails closed (AC 15). The first
  user route that enqueues (Phase 2, `sources`) decides how a user action enqueues atomically.
  It also needs T008's businesses and membership. ADR-018 records two options:
  - the adapter switches the transaction-local role back to `session_user` for the one call;
  - or EXECUTE for `authenticated`, plus a membership check inside the function.

**Library functions get a pinned `search_path`.** Procrastinate's plpgsql functions and trigger
functions use unqualified names (`schema.sql`: `INSERT INTO procrastinate_jobs`,
`INSERT INTO procrastinate_events`). Called from a function whose path is `''`, they would fail.
So the migration runs `ALTER FUNCTION ... SET search_path = procrastinate, pg_temp` on every
`procrastinate_*` function after the install. This also closes ADR-016's "Procrastinate's
functions do not pin `search_path`".
- Upgrades must re-pin. Postgres docs: "When CREATE OR REPLACE FUNCTION is used to replace an
  existing function, the ownership and permissions of the function do not change. All other
  function properties are assigned the values specified or implied in the command."
- A test fails when a function is not pinned (AC 4).

**Worker queue role: `aibos_queue`, NOLOGIN, reached from `DATABASE_URL`.** The board says the
worker's queue pool connects on `DATABASE_URL`, which is `aibos_api`.
- A separate worker *login* needs a password set by `scripts/stack.sh` and a new `.env` line.
  Those are T020's and shared files, so they are out of bounds here.
- So the pool logs in as `aibos_api`, runs the bypass-role check, then `SET ROLE aibos_queue`
  (session level) on every new connection, in psycopg_pool's `configure` callback.
- Procrastinate's LISTEN connection runs the same callback. Read in the installed 3.12.0
  `psycopg_connector.py`, `_get_standalone_connection`: `configure = self._pool_args.get("configure")`
  ... `await configure(connection)`.
- **Residual, named honestly (Open question Q2):** code running as `aibos_api` could itself
  `SET ROLE aibos_queue` and read every business's job rows. This is the same class of residual
  as ADR-017's "`aibos_api` can `SET LOCAL ROLE authenticated` with any claims". It guards against
  a forgotten context, not against arbitrary SQL in the process.

**Simpler options considered and rejected:**
- **Grant the queue tables to `aibos_api` directly** (what T011's test seam does). This is the
  simplest, but it is exactly what ADR-016 (a) forbids: then any API transaction can read every
  business's jobs.
- **The function with `SET search_path = procrastinate, pg_temp`** (ADR-016 (b)'s wording), with
  no pinning of the library functions. It is one line shorter. It contradicts
  `.claude/rules/database.md` and the board row, which both say `''`. Pinning is about 10 lines
  and also hardens the library's own functions.
- **A separate `aibos_jobs` schema for the function.** `aibos_api` would then have no USAGE on
  `procrastinate`. But every test schema would need two schemas, and USAGE alone grants nothing.
- **Function owned by `aibos_queue` instead of `postgres`** (least privilege for the definer).
  Changing the owner needs `postgres` to be able to SET ROLE to `aibos_queue` (PG16 rule), an
  extra membership. The body touches only `procrastinate.*`, with an empty path and no dynamic
  SQL. Revisit at M4.
- **A separate worker login role.** This is the clean end state, but it needs `stack.sh` and `.env`
  changes (T020). It goes in the "Revisit when" of ADR-018.
- **Worker role via `options=-c role=aibos_queue` in the conninfo.** Then the first query already
  runs as `aibos_queue`, and the bypass check would test the wrong role (`current_user`), not the
  login.

### In scope

- **Migration 1 (`<ts>_queue_role.sql`):** role `aibos_queue` and `aibos_api`'s membership in it.
  Re-runnable, in the pattern of `20261128113044_app_role_and_default_privileges.sql`: roles are
  cluster-wide and outlive a database reset.
- **Migration 2 (`<ts>_procrastinate_schema.sql`):** `create schema procrastinate`;
  `set local search_path` to it; the verbatim 3.12.0 `schema.sql` between marker comments; then
  one marked "setup block":
  - pin `search_path` on every `procrastinate_*` function;
  - grants to `aibos_queue` (USAGE on the schema; SELECT, INSERT, UPDATE, DELETE on the four
    tables; USAGE, SELECT on the sequences; EXECUTE on every `procrastinate_*` function);
  - `aibos_enqueue_v1`, its revoke from PUBLIC, EXECUTE to `aibos_api`, and USAGE on the schema
    to `aibos_api`.
- `aibos_api.core.jobs.business.apply_job_business(session, business_id)` (owner decision 2026-11-28).
- `ProcrastinateJobQueue.enqueue` calls the function, not the library's defer. Its signature and
  `validate_enqueue` stay.
- The worker pool's `configure` callback: the bypass-role check (the same decision as the API),
  then `SET ROLE aibos_queue`. `open()` raises `UnsafeDatabaseRole` with the refusal reason
  instead of a generic timeout.
- The T011 test seam (`maintenance_queue_schema`) installs the same setup SQL into its throwaway
  schema, so the tests run against the real grants. The T011 integration cases are adapted.
- New integration tests: the schema and its ACLs, the function's happy and unhappy paths, the
  pool's role check.
- Applying both migrations to the shared stack without a reset, and the documented rule for
  later Procrastinate upgrades (`CREATE INDEX CONCURRENTLY`).
- ADR-018 and the doc lines this makes untrue (see "Files likely touched").

### Out of scope

- **`BusinessScope` yields the scoped session handlers receive** (T011 Code #11 / S5). Split to
  T033: a port change plus a worker scope, about 220 lines. Draft criteria S1–S7 below.
- **`python -m aibos_workers` with startup checks, signal handling and graceful shutdown;
  `make worker` running `sample.ping`; the runbook line for running the worker; concurrency tests
  (two workers on one job, a hung handler; T011 QA #11).** Split to T034: the process, about 370
  lines. Draft criteria W1–W10 below. The Makefile `worker` target goes with it, so this task
  touches no Makefile line. The pool-level bypass check and the open-time refusal, the
  "startup" half of T007 S3/C5 for the queue, are here (ACs 16–17). T034 adds the process's exit
  behaviour on top.
- Enqueue from inside a user transaction (`user_session_scope`). It fails closed here (AC 15).
  The first user route that enqueues decides, with T008's membership.
- A NOLOGIN job role for tenant data in handlers (ADR-017 Decision 8). The first job that touches
  a tenant table confirms it.
- `queueing_lock`, `lock`, priorities, `schedule_at`, periodic jobs, cancellation, job retention,
  and stalled-job recovery (ADR-016 "Unverified"). The function exposes none of them.
- Renaming `_KEEPALIVE_ARGS` or `_ROLE_QUERY` in `core/db.py`, and S7's `SecretStr` callable
  kwargs. Those are T025 and T030 (Open question O1).
- A separate worker login role and password (needs T020's files; Q2).
- Any change to `apps/api/src/aibos_api/core/db.py`, `apps/api/src/aibos_api/modules/identity`,
  `supabase/config.jsonc`, `scripts/stack.sh`, the Makefile, `apps/web`, root `pyproject.toml`,
  `uv.lock`, `.env.example`, `.github/`, `tests/integration/conftest.py`,
  `tests/integration/test_identity.py` or `.claude/`.
- New dependencies. `procrastinate` and `psycopg` are already locked.

### Acceptance criteria

Commands run from the worktree root with Node 24 and the shared stack up (`make status` ends
`STACK: up`). Integration tests run through `make integration`. Each new test is shown red once,
by a mutation named in the build log (see "Mutations the build log shows").

**Migrations and placement**

1. **Two new files**, made with `pnpm exec supabase migration new`, both with timestamps later
   than `20261128115733`: `<ts>_queue_role.sql` and `<ts>_procrastinate_schema.sql`. Plain SQL,
   one purpose each. Check: `ls supabase/migrations`.
2. **Verbatim and pinned to 3.12.** A test reads `procrastinate.schema.SchemaManager.get_schema()`
   from the installed package and asserts the second migration contains it byte for byte between
   two marker comments. It also asserts that `importlib.metadata.version("procrastinate")`
   starts with `3.12.` and that the migration's header names `3.12.0`. Changing one character in
   the copy turns the test red, and so does a library version bump.
3. **Placement.** After `migration up`:
   - schema `procrastinate` holds the four tables (`procrastinate_jobs`, `procrastinate_workers`,
     `procrastinate_periodic_defers`, `procrastinate_events`), the three enums and the composite
     type, the seven triggers on `procrastinate_jobs`, the library's functions and
     `aibos_enqueue_v1`;
   - `public` holds no relation, type or function whose name starts with `procrastinate` (query
     on `pg_class`, `pg_type`, `pg_proc`; T011's autouse fixture keeps checking `public`).
4. **Library functions are pinned.** Every function in the queue schema whose name starts with
   `procrastinate_` has `proconfig = {"search_path=procrastinate, pg_temp"}`, or the seam
   schema's own name. `aibos_enqueue_v1` has `{search_path=""}`. A test lists any function that
   is not pinned and fails, which catches an upgrade's `CREATE OR REPLACE` dropping the pin.
5. **No `CONCURRENTLY` in any migration.** A test fails if any file in `supabase/migrations`
   contains `concurrently` (case-insensitive). Its message gives the reason: each Supabase CLI
   migration file runs in its own transaction, and `CREATE/DROP INDEX CONCURRENTLY` cannot. The
   3.12.0 `schema.sql` has none; only the 3.11→3.12 upgrade scripts `03.12.00_03_…` and
   `03.12.00_51_…` do, and a fresh install does not use them.

**Roles and grants**

6. **`aibos_queue` is narrow.**
   - `pg_roles` shows it `NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION
     NOINHERIT`.
   - It is a member of no role and owns no object (`pg_class.relowner`, `pg_proc.proowner`,
     `pg_namespace.nspowner`, `pg_type.typowner`).
   - It holds no table privilege outside the queue schema (`aclexplode` over `pg_class` for that
     grantee).
   - The migration is re-runnable (applying its SQL a second time through `admin_sql` succeeds).
     It raises if a pre-existing `aibos_queue` has SUPERUSER, BYPASSRLS or REPLICATION.
7. **`aibos_api`'s new membership.**
   - `pg_auth_members` shows `aibos_queue` granted to `aibos_api` with `set_option` true,
     `inherit_option` false and `admin_option` false. Its `authenticated` membership is
     unchanged.
   - The API still starts: T007's `test_identity_the_role_query_runs_as_aibos_api_and_says_no_bypass`
     and the startup-refusal tests stay green, because `aibos_queue` is not a bypass role.
8. **The ACL allowlist (the queue's isolation proof).** One test, parametrized over the real
   `procrastinate` schema and a seam schema.
   - Every ACL entry on the schema, its tables, sequences, functions and types (`aclexplode` of
     `nspacl`, `relacl`, `proacl`, `typacl`) is one of these:
     - for the owner `postgres`: anything;
     - for `aibos_queue`: USAGE on the schema; SELECT, INSERT, UPDATE, DELETE on the four tables;
       USAGE, SELECT on the sequences; EXECUTE on every `procrastinate_*` function;
     - for `aibos_api`: USAGE on the schema and EXECUTE on `aibos_enqueue_v1`, nothing else.
   - No entry has grantee PUBLIC (oid 0), `anon`, `authenticated`, `service_role` or
     `authenticator`.
   - Every `procrastinate_*` function has its `aibos_queue` EXECUTE.
   - As `aibos_api` without SET ROLE: `select` from and `insert` into `procrastinate_jobs`, and
     a direct call of `procrastinate_defer_jobs_v2`, each fail with `permission denied`.
   - `has_schema_privilege` is false for `anon`, `authenticated` and `service_role` on the
     schema.
   - Mutation: granting USAGE on the schema to `authenticated` in the seam turns this test red.
9. **Explicit grants for the role that runs jobs.** The end-to-end case in AC 14 works under
   `aibos_queue` alone. The worker fetches, runs, retries and finishes a job, the triggers write
   `procrastinate_events` and the worker registers in `procrastinate_workers`. The grants that
   make this work are explicit in the migration, not defaults. T006 revoked PUBLIC EXECUTE on
   functions `postgres` creates.

**The enqueue function**

10. **Its shape, read from `pg_proc`:**
    - `procrastinate.aibos_enqueue_v1`, `prosecdef` true, owner `postgres`;
    - `pg_get_function_identity_arguments` is exactly `task_name text, payload jsonb`. There is
      no `business_id` parameter;
    - `proconfig = {search_path=""}`;
    - EXECUTE for `aibos_api` only (AC 8);
    - every relation and function in its body is schema-qualified (the reviewer checks the SQL);
    - it contains no dynamic SQL (`EXECUTE`/`format`).
11. **Happy path.**
    - In one transaction as `aibos_api`: `apply_job_business(session, B)`, then the function. That
      inserts one row with `status = 'todo'`, `queue_name = 'default'`, the given `task_name` and
      `args = {"business_id": "<B>", "payload": <payload>}`.
    - The test reads the row in the same transaction after `select set_config('role','aibos_queue',true)`,
      then rolls back, so nothing persists on the shared database and no worker anywhere sees it.
12. **Refusals.** One parametrized test. Each case raises the function's fixed error (one stable
    SQLSTATE and message; neither the payload nor the setting are echoed) and queues nothing
    (owner decision 2026-11-28):
    - (a) no `aibos.job_business_id` setting;
    - (b) the business without its marker, or with a marker that is not this transaction's id
      (a stale session-level value, two variants);
    - (c) `business_id` not a UUID;
    - (d) a task name that does not match `^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$`, or is longer
      than 128 characters;
    - (e) a payload that is not a JSON object (array, string, null);
    - (f) a payload longer than 8,192 bytes as text.
    Two more cases fail with `permission denied` instead:
    - (g) calling it as `authenticated`, inside `identity.user_session_scope`, with the business and
      the right marker set in that transaction (threat 1);
    - (h) calling it as `anon` (`set local role anon`).
13. **The job-business helper** (owner decision 2026-11-28).
    - `apply_job_business(session, business_id)` is one statement. Every setting is
      transaction-local (`true`).
    - It sets `aibos.job_business_id` to the id (a bound parameter) and `aibos.job_xact` to
      `pg_current_xact_id()::text`. It touches no `request.jwt` setting and does not change the
      role.
    - A non-`UUID` argument raises before any SQL.
    - Integration: after the transaction commits, and also after one that rolls back, the next
      transaction on the same pooled connection has neither setting. Use an engine with
      `pool_size=1, max_overflow=0` built in the test file; `create_engine` takes no pool
      arguments and may not be edited.
    - Threat 2, a stale session-level value: with `aibos.job_business_id` (alone, with a copied
      old marker, or with a made-up one) set at session level on a pool of one, a later
      transaction that forgets the helper is refused by the function, and a control with the
      helper succeeds (and rolls back).
    - The `CLAIM_ALLOWLIST` guard and the blanking of the legacy `request.jwt.claim*` settings
      are dropped: nothing in this design reads or writes a `request.jwt` setting.

**The adapter**

14. **Enqueue goes through the function.**
    - `ProcrastinateJobQueue.enqueue(session, job, *, business_id, payload)` keeps its signature
      and calls `validate_enqueue` first.
    - It calls `"<schema>".aibos_enqueue_v1` on the caller's session inside a savepoint. The
      schema name is already validated by `_check_schema`.
    - It no longer defers through the library and no longer changes `search_path`.
      `grep -n "configure_task\|_SET_SEARCH_PATH" apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py`
      prints nothing.
    - T011's cases still pass: a job enqueued in a committed scope exists; one in a scope that
      raised leaves no row; `test_the_worker_runs_the_sample_job_end_to_end`.
15. **Adapter unhappy paths**, each with nothing queued, and the caller's transaction still usable
    (a following `select 1` works) with its `current_user` and `search_path` unchanged:
    - no job business set → `JobRejected` (owner decision 2026-11-28);
    - business X set but `business_id=Y` → `JobRejected`. The adapter compares before it
      calls the function;
    - inside `identity.user_session_scope` (role `authenticated`), even with the helper run in
      that transaction → `JobRejected`, and `current_user` is still `authenticated` afterwards.
    No `JobRejected` message contains the payload, the setting or another business's id.

**The worker's queue pool: role and bypass check (T007 S3, C5)**

16. **Every new connection is checked, then narrowed.** The adapter passes a `configure` callback
    to `PsycopgConnector`, and so to the pool. On every new physical pool connection, and on
    Procrastinate's LISTEN connection, the callback:
    - runs `aibos_api.core.db._ROLE_QUERY`;
    - decides with `aibos_api.core.db.bypass_refusal(aibos_api.core.db.RoleFacts(*row))`, called
      through the module, unchanged; no row means refuse, as in `refuse_bypass_role`;
    - on a refusal, closes the connection and raises `aibos_api.core.db.UnsafeDatabaseRole`;
    - otherwise runs `SET ROLE aibos_queue` and leaves the connection idle. psycopg_pool discards
      a connection that `configure` leaves inside a transaction (`pool_async.py` `_connect`).

    Tests:
    - In a `wait=True` worker run (LISTEN on), the number of checks equals the pool's
      `connections_num` (`pool.get_stats()`) plus the LISTEN connections. With the callback
      removed, the count is 0 and the test is red.
    - On those connections, `current_user` is `aibos_queue` and `session_user` is `aibos_api`.
    - `refuse_bypass_role` itself cannot run on a raw psycopg `AsyncConnection`: its sync cursor
      relies on SQLAlchemy's greenlet adapter (`core/db.py` docstring). So the pool shares the
      query and the decision, not the event function. The build log says so.
17. **Startup refusal.**
    - Setup: throwaway login roles made through `admin_sql` with random passwords, dropped in a
      `finally`. Write a small helper in this task's own test file; do not edit `conftest.py` or
      `test_identity.py`.
    - `ProcrastinateJobQueue.open()` raises `UnsafeDatabaseRole` with `bypass_refusal`'s message
      within `POOL_TIMEOUT_SECONDS + 2` seconds, in both cases:
      - (a) a login with BYPASSRLS;
      - (b) a login that may `SET ROLE` to a NOLOGIN BYPASSRLS role (the two T007 cases).
    - No job is fetched: a job queued before stays `todo`.
    - The half-open pool is stopped (`is_open` is false; no pool task is left running).
    - The login's password does not appear in the exception text, its `__cause__`/`__context__`
      chain or the captured logs. psycopg_pool logs `error connecting in 'pool-N': <reason>` at
      WARNING; the reason names the role only.
    - A third test monkeypatches `aibos_api.core.db.bypass_refusal` to refuse every login, and
      `open()` on the normal `aibos_api` login then refuses. That proves the pool uses the shared
      decision.
    - Red without the open-time translation: the error would be a generic `JobQueueUnavailable`
      after the timeout.
18. **A login that cannot become `aibos_queue`** (a throwaway plain login, no membership): `open()`
    fails within `POOL_TIMEOUT_SECONDS + 2` s with `JobQueueUnavailable`, naming only the error
    class, and no password.

**Operations only, the seam and the existing suite**

19. **`job_status()` stays operations-only.**
    - A test parses every module under `apps/api/src/aibos_api` (AST). It fails if any module
      outside `aibos_api.core.jobs` imports `aibos_api.core.jobs.procrastinate_adapter`, or names
      `job_status`. The API process never opens the queue.
    - AC 8 shows the API login cannot read job rows even if someone tried.
    - The docstring says operations-only and never behind a route (it already does).
20. **One SQL text for the setup block.**
    - `maintenance_queue_schema` installs its throwaway schema from the second migration's own
      text: the verbatim `schema.sql` and the marked setup block, with the schema name switched to
      the generated one. The build log shows the mechanism.
    - There is no second hand-written copy of the grants, the pins or the function.
    - Its grants are therefore to `aibos_queue` and `aibos_api` exactly as in the migration
      (AC 8 runs over both). It no longer grants table rights to the login role.
    - It still drops only its own generated name in a `finally`. After a run,
      `select count(*) from pg_namespace where nspname like 'aibos_jobs_test_%'` is 0.
    - Two shells running `pytest tests/integration/test_job_queue.py` at once both pass.
21. **The T011 integration cases all still pass.** That is 26 cases on `main`, adapted only where
    they enqueued or inserted raw rows as the login role. Raw rows now go in on a connection that
    has done `SET ROLE aibos_queue`, or through `admin_sql`. The build log lists each changed
    case and why.

**The shared database, docs and gate**

22. **Pending migrations reach the shared stack without a reset.**
    - Before applying, the build log quotes the migration text and confirms it touches only: the
      new role, the one membership, the new schema `procrastinate` and grants inside it. Nothing
      in `public` and no `ALTER DEFAULT PRIVILEGES`.
    - Then `pnpm exec supabase --agent no migration up` (`--include-all` only if the CLI reports
      an older pending version). Its output is pasted: `Applying migration …` for both files.
    - A second run applies nothing.
    - No `db reset`, `supabase stop`, `make down`, `migration repair` or restart is run.
    - If a migration file changes after it was applied to the shared stack, the builder messages
      the orchestrator before touching migration history.
    - The fresh-database proof is the pull request's green CI run (`make up` is a fresh
      `supabase start`).
23. **Docs are true:**
    - New `docs/runbooks/job-queue.md`:
      - (a) how a queue migration reaches the shared stack (AC 22);
      - (b) how a Procrastinate minor upgrade is written: a schema task. Copy that version's
        pre/post scripts; write `CREATE/DROP INDEX` without `CONCURRENTLY` (a short lock on the
        queue table, fine until M4; revisit then); re-run the pin block; grant EXECUTE to
        `aibos_queue` on new functions; then AC 4 and AC 8 must pass;
      - (c) how an operator reads a job's status (`job_status()`, or `psql` as `postgres`), never
        through the API.
    - `docs/runbooks/README.md`: one line pointing to it.
    - `docs/references/job-queue.md`, new "T019" facts, each with the file or test that
      confirmed it:
      - the LISTEN connection runs `configure`;
      - the Supabase CLI runs each migration file in its own transaction (maintainer,
        supabase/cli#2898; confirm on CLI 3.4.0);
      - `CREATE OR REPLACE FUNCTION` resets `SET` clauses;
      - psycopg_pool retries a refused `configure` in the background.
    - `apps/api/README.md`: line 108 ("…is not checked yet (T019)") and the "Job queue" section
      describe what is built now.
    - `apps/workers/README.md`: the "Not here yet" paragraph names T033 and T034.
    - The adapter's module docstring no longer says `DATABASE_URL` is the `postgres` superuser.
24. **ADR-018** (`docs/decisions/ADR-018-queue-role-and-enqueue-function.md`), from the template,
    with Context, Decision, Consequences, Alternatives considered and Revisit when. It records:
    - the queue role and its reach from `aibos_api`, with the residual (Q2);
    - the enqueue function and the job-business setting (`aibos.job_business_id` with its
      `aibos.job_xact` marker, transaction-local, server-set; (owner decision 2026-11-28));
    - the pinned library functions;
    - the no-`CONCURRENTLY` rule;
    - that user-transaction enqueue is undecided (the two options);
    - the shape T033 builds: the scope opens a transaction that starts with `apply_job_business`,
      and the handler receives that session.
    The index row goes in `docs/decisions/README.md`. ADR-016 and ADR-017 change in their Status
    line only, in the form the orchestrator gives (O2).
25. **The gate.** `make verify` prints `RESULT: pass`, output pasted. The only `SKIP` lines are
    T009 and T104. The integration stage's pytest time grows by no more than 10 s against `main`
    on the same machine (both measured).
26. **Scope.** `git diff --name-only origin/main...HEAD` lists only paths from "Files likely
    touched". `git diff origin/main...HEAD -- apps/api/src/aibos_api/core/db.py apps/api/src/aibos_api/modules supabase/config.jsonc scripts Makefile apps/web pyproject.toml uv.lock .env.example .github tests/integration/conftest.py tests/integration/test_identity.py .claude tasks/BOARD.md HANDOFF.md`
    prints nothing.

### Files likely touched

This task owns, in the current parallel batch:

- `supabase/migrations/<ts>_queue_role.sql` (new). This task is the only migration writer in the
  batch.
- `supabase/migrations/<ts>_procrastinate_schema.sql` (new)
- `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py`
- `apps/api/src/aibos_api/core/jobs/business.py` (new; was `claims.py`, (owner decision 2026-11-28))
- `apps/api/src/aibos_api/core/jobs/__init__.py` (docstring line only)
- `apps/api/tests/test_jobs.py` (unit cases for `apply_job_business` argument checks and the
  adapter's pre-call refusals)
- `tests/integration/test_job_queue.py` (the seam and the adapted cases)
- `tests/integration/test_queue_schema.py` (new: ACs 2–13, 19)
- `tests/integration/test_queue_role_guard.py` (new: ACs 16–18)
- `apps/workers/README.md` ("Not here yet" paragraph only)
- `apps/api/README.md` (line 108 and the "Job queue" section only)
- `docs/decisions/ADR-018-queue-role-and-enqueue-function.md` (new), `docs/decisions/README.md`
  (one row and the closing line), and the Status lines of ADR-016 and ADR-017 (only as O2 says)
- `docs/references/job-queue.md` (T019 facts)
- `docs/runbooks/job-queue.md` (new), `docs/runbooks/README.md` (one line)
- `tasks/T019-queue-worker.md` (Build log section; the Outcome draft)

**Not to touch** (owned by another task in this batch, or shared). If the design truly needs one,
stop and raise it with the orchestrator:

- `apps/api/src/aibos_api/core/db.py`: T030. Import from it as it is, including `_ROLE_QUERY`
  (O1).
- `apps/api/src/aibos_api/modules/identity`: T030. A read-only import of `CLAIM_ALLOWLIST` and
  `user_session_scope` in tests is fine.
- `supabase/config.jsonc` and `scripts/stack.sh`: T020.
- The `Makefile`, including its `secrets` line (T021). The `worker` target moves to T034.
- `apps/web`: T028.
- `apps/workers/src`: T033 and T034 (nothing in this task needs it).
- `tests/integration/conftest.py`, `tests/integration/test_identity.py`, root `pyproject.toml`,
  `uv.lock`, `.env.example`, `.github/`, `.claude/`, `tasks/BOARD.md`, `HANDOFF.md`.

Conflicts to schedule around:
- **T025** edits `core/jobs/procrastinate_adapter.py` (S7) and `apps/api/tests`. It must not run
  in parallel with this task.
- **T030** owns `core/` outside `core/jobs` and `apps/api/tests`. This task adds cases to
  `apps/api/tests/test_jobs.py` only; whichever merges second resolves that one file.

### Test plan

- **Unit** (`apps/api/tests/test_jobs.py`, no Docker):
  - `apply_job_business` refuses a non-`UUID` before any SQL, using a session double that records
    calls;
  - the adapter's enqueue refuses an unknown definition or a bad payload before touching the
    session (T011 cases stay).
- **Integration** (`tests/integration`, real local Postgres, connecting as `aibos_api` the way
  the API does):
  - `test_queue_schema.py`: verbatim copy and version (AC 2); placement (3); pins (4); no
    `CONCURRENTLY` (5); role attributes and membership (6, 7); the ACL allowlist over both
    schemas (8); the function's shape (10), happy path (11) and eight refusals (12); claims
    helper and leak test (13); the `CLAIM_ALLOWLIST` guard (13); the import guard (19).
  - `test_queue_role_guard.py`: per-connection count and roles (16); BYPASSRLS, SET-to-bypass and
    patched-decision refusals, no password (17); a non-member login (18).
  - `test_job_queue.py`: the T011 cases through the new enqueue path and the seam (14, 15, 20,
    21), including end to end under `aibos_queue` (9).
- **Rules for these tests:**
  - Every test creates its own data and never assumes an empty database.
  - Happy-path enqueue tests on the real schema roll back.
  - Worker runs use throwaway schemas only, never the real `procrastinate` schema, which other
    worktrees share.
  - No sleeps for synchronisation.
  - Throwaway roles and schemas are dropped in `finally`.
- **Tenant isolation:** no tenant table yet (T009). AC 8 is the queue's isolation proof.
- **Contract, replay, e2e, eval:** none. No route changes; `make contract-check` stays in sync.

**Mutations the build log shows** (red, then restored and green). Each line is one mutation and
the AC that turns red:
- grant USAGE on the schema to `authenticated` in the seam (AC 8);
- grant SELECT on `procrastinate_jobs` to `aibos_api` (AC 8);
- give the function a `business_id` parameter and use it (ACs 10, 11);
- drop the business check in the function (AC 12a/b/c); and, (owner decision 2026-11-28), drop the marker check (AC 12b, AC 13: the stale-value tests);
- drop the payload cap (AC 12f);
- skip the pin loop (AC 4, and AC 11 fails at the trigger);
- put `concurrently` in a comment of a migration (AC 5);
- remove the `configure` callback (ACs 16, 17);
- remove the open-time translation (AC 17);
- make `apply_job_business` session-level (`false`) (AC 13);
- skip the adapter's business comparison (AC 15);
- import the adapter from a module (AC 19).

### Review panel

One round, all in parallel (workflow.md "The review panel").

- `reviewer`: always. Brief met, the split, the one-SQL-text seam, simplicity of the function and
  the pool callback, scope (AC 26), and the docs.
- `security-reviewer`: required (tag `security`; the diff touches grants, a `SECURITY DEFINER`
  function, roles and the bypass-role guard). It checks:
  - the ACL allowlist;
  - definer safety: empty path, qualified names, no dynamic SQL, PUBLIC revoked in the same
    transaction;
  - where the claims come from;
  - the residual from `aibos_api` → `aibos_queue` (Q2);
  - NOTIFY payloads;
  - log hygiene (no password, no payload).
- `qa-reviewer`: required (tags `schema` and `security`). Every unhappy path in ACs 12, 15, 17 and
  18 needs a test that would fail. The shared-stack hygiene: happy-path rollbacks, throwaway
  schemas and roles, two shells at once. The mutations above must actually turn red.
- No `ux-reviewer` (no screen) and no `eval-engineer` (no model).

### Risks and invariants at stake

- **Invariant 1 (every tenant table has `business_id` and RLS).** The queue tables are a
  deliberate exception, protected by having no grants instead of by RLS (§9.1 section above).
  T009's self-check must know this schema; the board row already says so. Add to that note: the
  check should also assert AC 8's allowlist, so a later grant cannot slip in.
- **Invariant 2 (no cross-business reads).** One table holds every business's jobs.
  - Only `aibos_queue` reads it.
  - The API login gets EXECUTE on one function; it cannot SELECT.
  - Residual: `aibos_api` may `SET ROLE aibos_queue` (Q2). Mitigations: nothing in `aibos_api`
    outside `core/jobs` imports the adapter (AC 19), and the payloads are identifiers only.
- **Invariant 3 (no RLS-bypassing role on a user path).**
  - The worker pool now runs the same decision as the API (ACs 16–17).
  - The definer function runs as `postgres`, which has BYPASSRLS. It touches only
    `procrastinate.*`, which has no RLS. A bug in it would still run with the owner's rights, so
    it stays small: empty path, qualified names, no dynamic SQL, validated input.
- **Stale session-level value** (owner decision 2026-11-28). Any role can set a custom setting, including at
  session level, where it survives a transaction on a pooled connection. The function closes this
  itself: it trusts `aibos.job_business_id` only when `aibos.job_xact` equals its own
  `pg_current_xact_id()` (set in the same statement by the helper), and AC 12b and AC 13 test it.
  A user transaction can set both settings but `authenticated` cannot execute the function.
  T009 will still assert no `pg_db_role_setting` row for `aibos_api`.
- **NOTIFY.** Procrastinate's triggers send `{"type":"job_inserted","job_id":N}` on
  `procrastinate_any_queue_v1` and `procrastinate_queue_v1#<queue>`. Channels are database-wide,
  and any role, including `authenticated`, may LISTEN. A listener learns job ids and the queue
  name, never a payload or a business. Accepted; ADR-018 says it.
- **Library upgrades.** A minor upgrade can reset pins (`CREATE OR REPLACE`), add functions with
  no EXECUTE grant, or bring `CONCURRENTLY`. ACs 2, 4, 5 and 8 fail on each of these, and the
  runbook says how to write the upgrade.
- **Shared stack.**
  - This task applies an unmerged migration to the database every worktree uses. Nothing else in
    the batch writes migrations.
  - Other branches' integration tests use throwaway schemas and are not affected.
  - Not verified: whether `supabase migration up`, or T020's or T029's scheduled restart, run
    from a worktree whose branch lacks these files, complains that the database has versions
    missing locally. The orchestrator should schedule T020's restart after this merges, or check
    first (O4).
- **The pool's `configure` and psycopg_pool's retries.**
  - A refused connection is retried in the background with backoff, logging a WARNING each time.
    `open()` must stop the half-open pool (AC 17).
  - At runtime, a refusal on a new connection leaves the worker running on its existing
    connections and logging. T034 decides whether the process should exit.
- **Private import.** `_ROLE_QUERY` is a private name in `core/db.py`, as `_KEEPALIVE_ARGS`
  already is. Importing it is the only way to share the exact query without editing the file
  (O1).
- **Fake and real differ on the job's business.** The fake's enqueue does not need `apply_job_business`; the
  real adapter does. A caller that forgets it passes unit tests and fails integration tests,
  closed. Document it in the port's docstring or the README.
- **ADR conflicts.** ADR-016 (b) says the function sets `search_path = procrastinate, pg_temp`;
  the rule and the board say `''`. ADR-017 Decision 1 says `aibos_api` has "one membership".
  ADR-018 must say plainly which sentences it replaces.

### Read first

- `CLAUDE.md`; `docs/architecture/overview.md` §2, §4 and §6.
- `docs/decisions/ADR-016-job-queue-procrastinate-dedicated-schema.md`, especially "Open for
  T019".
- `docs/decisions/ADR-017-rls-app-role-and-transaction-auth-context.md`, Decisions 1, 2, 4 and 8.
- `.claude/rules/database.md`, `.claude/rules/api.md`, `.claude/skills/db-migration/SKILL.md`,
  `.claude/skills/new-adr/SKILL.md`.
- `tasks/T011-job-queue.md`: Build log ("How the maintenance seam runs after T006"), Review
  (Code #11, S5, S6, S7, QA #11), Outcome.
- `tasks/T007-identity.md`: Review C5 and S3; Build log, criteria 19–20 (how the role-guard tests
  were built).
- `tasks/T006-rls-spike.md`: Decision 8 (applying migrations to the shared stack).
- `apps/api/src/aibos_api/core/db.py`: `_ROLE_QUERY`, `RoleFacts`, `bypass_refusal`,
  `refuse_bypass_role`, `UnsafeDatabaseRole`.
- `apps/api/src/aibos_api/core/jobs/` (all four files), `apps/workers/src/aibos_workers/`.
- `apps/api/src/aibos_api/modules/identity/_auth_context.py` (the `set_config` pattern) and
  `_jwt.py` (`CLAIM_ALLOWLIST`).
- `supabase/migrations/*.sql` (the T006 pattern for re-runnable roles).
- `tests/integration/conftest.py` (`admin_sql`), `tests/integration/test_job_queue.py`,
  `tests/integration/test_identity.py` (the throwaway-login helper, lines 210–247).
- `docs/references/job-queue.md`, `docs/references/rls-from-fastapi.md`,
  `docs/references/supabase-local.md`.
- The installed Procrastinate 3.12.0: `procrastinate/sql/schema.sql`, `psycopg_connector.py`
  (`_get_standalone_connection`, `_create_pool`) and `sql/migrations/03.12.00_*`. The installed
  psycopg_pool 3.3.3: `pool_async.py` (`_connect`, `_add_connection`).
- Postgres 17 `CREATE FUNCTION`: "Writing SECURITY DEFINER Functions Safely" and the
  `CREATE OR REPLACE` paragraph.
- supabase/cli issue #2898 (`CREATE INDEX CONCURRENTLY` and per-file transactions).

### Open questions

For the **owner** (decisions only the owner makes). Work can start on the recommended answers;
the builder must not apply a migration to the shared stack before the brief is approved.

- **Q1 (scope reading, §9.1).** §9.1 says "Job tables belong to the queue library's own schema,
  not to application migrations". This task puts the library's SQL, unmodified, plus our grants,
  pins and one function, into a file under `supabase/migrations` and a schema of its own.
  *Recommended:* yes. That is the only way the schema reaches the database. The tables are still
  the library's and still in its own schema.
- **Q2 (security trade-off).** The worker logs in with `DATABASE_URL` (`aibos_api`) and switches
  to `aibos_queue`. So code running as `aibos_api` could also switch and read every business's job
  rows. Those rows hold identifiers only, and no API code path does this (AC 19).
  - The clean alternative is a separate worker login with its own password and
    `WORKER_DATABASE_URL`. It needs `scripts/stack.sh` and `.env.example` changes (T020's
    files).
  - *Recommended:* accept for Phase 0 and record it in ADR-018. Give the worker its own login
    with T020's per-machine secrets, or at M4 at the latest.
- **Q3 (scope change: the split).** Accept T019 as narrowed here, plus new rows T033 and T034
  ("Proposed split"). *Recommended:* yes.

Nothing in this task is paid, needs a new account or needs a real secret.

For the **orchestrator** (not owner decisions):

- **O1.** The pool check imports `_ROLE_QUERY`, a private name in `core/db.py`, which T030 owns
  now. Add "make `_ROLE_QUERY` public" to T025's row (next to `_KEEPALIVE_ARGS`), or to T030's.
- **O2.** The ADR convention for a partial replacement. *Proposal:* ADR-016's Status becomes
  "Accepted, 28 November 2026; 'Worker role' and 'Open for T019' superseded by ADR-018".
  ADR-017's becomes "Accepted, 28 November 2026; Decision 1's 'one membership' superseded by
  ADR-018". The index rows change to match. No Decision text is edited.
- **O3.** T025 must not run in parallel with T019 (same adapter file).
- **O4.** The shared-stack effect of this task's unmerged migration on other worktrees'
  `migration up` and on T020's or T029's restart (see Risks). Schedule those restarts after this
  merges, or have the builder check `supabase migration up --help` and the CLI's behaviour
  read-only first.
- **O5.** After merge, add a line to `.claude/rules/database.md` and to the `db-migration` skill:
  "A Procrastinate upgrade is a schema task: no `CONCURRENTLY`; re-pin `procrastinate_*`
  functions; grant EXECUTE on new ones to `aibos_queue`; see `docs/runbooks/job-queue.md`".
  This task may not edit `.claude/`; the Outcome draft carries the exact text.

### Owner approval

Needed: yes. The task is tagged `schema` and `security`, and the brief proposes a scope change
(the split, Q3) and asks Q1 and Q2. · Given on: 2026-11-28, relayed by the orchestrator session.

The owner's answers, quoted:
- Brief and Q1 (fits §9.1): "Approve (Recommended)".
- Q2 (the worker logs in as `aibos_api`, then `SET ROLE aibos_queue`): "Accept, follow-up row
  (Recommended)". The Outcome draft carries a row: the worker gets its own login after T020
  merges, before M4.
- Q3 (the split): "Accept split (Recommended)". The orchestrator numbered the new rows T033
  (scoped session) and T034 (runnable worker); T031 and T032 were already taken.

The orchestrator's answers:
- O1: keep importing `_ROLE_QUERY`, `bypass_refusal` and `RoleFacts` from `core/db.py`
  unchanged. Making `_ROLE_QUERY` public goes to T025 at merge time.
- O2: accepted. ADR-016 and ADR-017 change in their Status lines only.
- O3: T025 is held until after T019.
- O4: T020 will restart the shared stack from its own checkout before T020 merges, and the owner
  accepts that the restart may wipe the local database. Build and test as usual. Tell the
  orchestrator when this task's migrations are applied to the shared database with
  `migration up`. After T020's restart, re-apply them only when the orchestrator says so
  (`supabase migration up --include-all` from this worktree), and run `make up` again before any
  `make verify`. Do not rely on the shared database keeping these migrations across that restart.
- O5: noted for the merge.

**Second owner decision, 2026-11-28, relayed by the orchestrator** (after the build hit the
T006/T007 guard `test_source_sets_no_session_level_auth_state`). The owner's answers, quoted:
- Session-level `SET ROLE aibos_queue` in the worker pool: "Narrow exception (Recommended)". The
  owner approves a narrow allow-list in that guard test, and nothing wider: only
  `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py`, only the SET ROLE rule. A
  planted-line case shows that every other file, and every other rule in that file, is still
  caught.
- The job's business in `request.jwt`: "Own setting (Recommended)". **The owner replaced
  "business_id from the claims" with this:** the job's business goes in its own
  transaction-local setting (for example `aibos.job_business_id`, `set_config(..., true)`), and
  the enqueue function reads that setting, not `request.jwt.claims`. The guard gets no exception
  for `request.jwt`. Every other property stays: no `business_id` argument, `search_path = ''`,
  identifiers-only payload, no grants to user roles. Any role can call `set_config` on a custom
  setting. So the brief and ADR-018 say whether a user transaction, or a stale session-level
  value on a pooled connection, could set it in a way the enqueue function would trust, and a
  refusal case covers each way.
- Size: no further split. About 1,650 of the 2,170 lines are tests, and the source is close to
  the estimate. The Build log records this.

### Proposed split (for the orchestrator; not this task's work)

Proposed board rows, numbered by the orchestrator (T031 and T032 were already taken). The
Outcome draft also carries the Q2 follow-up row: the worker gets its own login after T020 merges,
before M4.

- **T019** (this row, narrowed): "Job queue in the dev database (split from T011): migrations that
  install the pinned Procrastinate 3.12 `schema.sql` into schema `procrastinate`, with no grants
  to `anon`, `authenticated`, `service_role` or `PUBLIC` (never to `authenticated`). A NOLOGIN
  queue role `aibos_queue` with explicit USAGE and EXECUTE, reached from `DATABASE_URL` by
  `SET ROLE` after the bypass-role check (T007 S3, C5) on every new pool and LISTEN connection
  and at `open()`. Enqueue under the app role through `procrastinate.aibos_enqueue_v1`
  (`SECURITY DEFINER`, `search_path = ''`, `business_id` from a server-set transaction setting; `aibos_api`
  gets USAGE and that EXECUTE only). Library functions get a pinned `search_path`. How pending
  migrations reach the shared database (no `CONCURRENTLY`). `job_status()` ops-only. ADR-018. The
  brief restates product plan §9.1 (split: scoped session → T033, worker process → T034)" |
  `schema` `security` | T011, T006, T007 | `supabase/migrations`, `apps/api/src/aibos_api/core/jobs`,
  `tests/integration`, docs | todo
- **T033**: "Job business scope (from T011 Code #11 / S5): `BusinessScope` yields the
  `AsyncSession` handlers receive, in one transaction on the worker's engine that begins with
  `apply_job_claims`; handlers never open sessions; a real worker cannot run unscoped" | `security`
  | T019 | `apps/api/src/aibos_api/core/jobs`, `apps/workers/src`, `apps/api/tests`,
  `apps/workers/tests`, `tests/integration` | todo
- **T034**: "Runnable worker (from T011, T019): `python -m aibos_workers` with startup checks
  (database unreachable, bypass login, queue schema or role missing, no password in the output),
  signal handling and a bounded graceful shutdown; `make worker` runs `sample.ping`; runbook
  lines; concurrency tests (two workers on one job, a hung handler; T011 QA #11)" | `security` |
  T019, T033 | `apps/workers`, `Makefile` (`worker` target), `docs/runbooks`, `tests/integration`
  | todo
- **T009**'s row: append "and assert the `procrastinate` schema's ACLs match T019's allowlist
  (AC 8)".

**Draft criteria for T033** (its planner starts from these):

- S1: `BusinessScope = Callable[[UUID], AbstractAsyncContextManager[AsyncSession]]`.
  `execute_job` passes the yielded session to the handler as `JobContext.session` (ADR-018's
  shape). The fake and the adapter both pass it. Unit and integration parity cases.
- S2: `aibos_workers.scope.business_scope(factory)`:
  - one transaction on the worker's SQLAlchemy engine, from `create_engine(settings)`, so
    `refuse_bypass_role` guards each of its connections unchanged;
  - its first statement is `apply_job_claims(session, business_id)`;
  - it commits on a normal exit and rolls back on an exception.
- S3: Integration:
  - inside the handler, `current_setting('request.jwt.claims')::jsonb ->> 'business_id'` is the
    job's business and `current_user` is `aibos_api`, so it has no tenant privileges;
  - after the job, the next transaction on the same pooled connection (pool of one) has no
    claims.
- S4: A handler that writes and then raises leaves no row. The table is a throwaway one, in the
  test schema, granted to `aibos_api` through `admin_sql`. The job is retried or failed per its
  policy.
- S5: A scope that cannot open (database stalled through the test proxy) means the handler is
  not called. The job is retried per its policy, and no password appears in the logs.
- S6: `unscoped` yields an unbound `AsyncSession` (every statement raises), for the fake only.
  `ProcrastinateJobQueue.run_worker` and `aibos_workers.worker.run` take the scope with no
  default, so a real worker cannot run unscoped. A static test fails if a handler module imports
  `session_scope`, `create_engine` or `create_session_factory`.
- S7: A handler enqueues a follow-up job for its own business through `context.session` (the
  claims are already set). A follow-up for another business is `JobRejected`.

**Draft criteria for T034** (its planner starts from these):

- W1: `python -m aibos_workers` runs until SIGINT or SIGTERM, logs JSON through
  `aibos_api.core.logs.configure_logging`, and exits 0 after a graceful stop. `--drain` exits once
  the queue is empty, for tests and the verifier.
- W2: Startup checks. Each prints one line and exits 1 within about `CONNECT_TIMEOUT_SECONDS +
  POOL_TIMEOUT_SECONDS`. Shown by subprocess tests, with a sentinel password absent from stdout
  and stderr:
  - database unreachable ("cannot reach Postgres at host:port … run make up"). This is not
    `check_role_at_startup`, which swallows an unreachable database;
  - a login that can bypass RLS (the `bypass_refusal` text);
  - the queue schema or `aibos_queue` membership missing ("run supabase migration up"), read
    from the catalogs.
- W3: With a BYPASSRLS login the process exits 1 before any job is fetched, and a queued job
  stays `todo`. Red if the process skips `open()`'s refusal.
- W4: The first SIGTERM stops fetching. A running job finishes, the worker unregisters, and the
  exit is 0. `install_signal_handlers=True` is passed to Procrastinate.
- W5: A hung handler is cancelled after `SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS`, a constant that tests
  shorten. Procrastinate's default `shutdown_graceful_timeout=None` waits forever. The job ends
  `aborted`, or `todo` if it is retried, never `doing`, and the process exits within the timeout
  plus 5 s. The build log records which status 3.12 gives.
- W6: Two workers on one job: exactly one handler call. Made deterministic with an event: worker
  A's handler blocks, worker B drains and finds nothing, then A is released. N jobs drained by two
  workers at once: each is handled exactly once.
- W7: `make worker` enqueues one `sample.ping` for a fixed, documented dev business id through
  the app-role enqueue path (`apply_job_claims`), then runs the worker. The sample's log line
  appears, and Ctrl-C stops it with exit 0. `make help` lists the target.
- W8: Runbook lines in `docs/runbooks/job-queue.md`: start and stop the worker, and what each
  startup error means. How a job left `doing` after a crash (SIGKILL) shows up. Stalled-job retry
  is not automated (propose a row).
- W9: A refused pool connection at runtime: decide and test whether the process exits or keeps
  running on its existing connections.
- W10: Concurrency stays 1 (Procrastinate's default), recorded in the README.

---

## Build log — written by `builder`

### What was built

Commits on `task/T019-queue-worker` (not pushed): `c784c0e` migrations, claims helper and adapter; `b4fb61e` integration tests; `75f779d` ADR-018, runbook, references and READMEs; `637a448` shared role-guard schema; then, after the owner's second decision, `da2d5d1` the job's business in its own setting with the transaction marker (migration, helper, adapter, tests), `9a856e6` docs for it, `d0244e0` the `request.jwt` name removed from the helper's docstring (the identity guard matches text).

- `supabase/migrations/20261128164213_queue_role.sql`: role `aibos_queue` (NOLOGIN, narrow, re-runnable, raises on a bypass-capable pre-existing role) and `aibos_api`'s membership (SET only).
- `supabase/migrations/20261128164214_procrastinate_schema.sql`: schema `procrastinate`, the verbatim 3.12.0 `schema.sql` between marker lines, then a marked setup block: pin loop, grants to `aibos_queue`, `procrastinate.aibos_enqueue_v1` (`SECURITY DEFINER`, `search_path = ''`), USAGE and EXECUTE to `aibos_api`.
- `apps/api/src/aibos_api/core/jobs/business.py` (was `claims.py`, renamed (owner decision 2026-11-28)): `apply_job_business`, one statement: `set_config('aibos.job_business_id', :business, true)` and `set_config('aibos.job_xact', pg_current_xact_id()::text, true)`. No `request.jwt` setting is touched.
- `procrastinate_adapter.py`: `enqueue` calls the function in a savepoint after checking the job business setting names the same business; the worker pool gets a `configure` guard (bypass check via `db._ROLE_QUERY` and `db.bypass_refusal`, then `SET ROLE`); `open()` raises `UnsafeDatabaseRole` at once on a refusal; new `queue_role` constructor argument (default `aibos_queue`); the T011 `search_path` code and the unused `apply_schema` helper are gone.
- Tests: `apps/api/tests/test_jobs.py` (+job-business helper and adapter unit cases), `tests/integration/test_job_queue.py` (seam rebuilt, cases adapted, AC 9, 14, 15), `test_queue_schema.py` (new), `test_queue_role_guard.py` (new).
- Docs: ADR-018 and index row, Status lines of ADR-016 and ADR-017, `docs/runbooks/job-queue.md` and its README line, T019 facts in `docs/references/job-queue.md`, `apps/api/README.md`, `apps/workers/README.md` (T033 and T034).

### THE SHARED-DATABASE RULE and what it changed (read this first)

My first build applied both migrations to the shared stack at 2026-11-28 18:49:59 IST with `pnpm exec supabase --agent no migration up` (the pre-apply review below was written first). Roles are cluster-wide, so `aibos_api` became a member of `aibos_queue` and main's ADR-017 test `test_the_app_role_has_the_attributes_and_the_one_membership_adr_017_says` failed on every other branch. The orchestrator reverted both migrations on the shared database at 18:55 IST and set a new rule, which this build now follows:

- No `migration up` and no real `aibos_queue`, real `procrastinate` schema or change to `aibos_api` on the shared database. After this rebuild the database holds none of them (query below).
- Integration tests install the migrations' own SQL text for throwaway objects: queue role `t019q_<hex>`, a login `t019l_<hex>` that plays `aibos_api` (granted `authenticated` and the queue role with SET only), schema `aibos_jobs_test_<hex>`. `switch_names` in `test_job_queue.py` is the one place that renames the three words; there is no second copy of the SQL. The adapter takes a `queue_role` argument so the worker pool switches to the throwaway role.
- Roles are dropped in fixture teardown (schemas first); a crashed run can leave `t019q_`, `t019l_` roles or `aibos_jobs_test_` schemas, harmless and droppable by prefix (I did that once myself for two failed runs).
- WINDOW TESTS (real objects; they SKIP with the reason "the real `procrastinate` schema is not installed on this database", and a skip is not a pass; the orchestrator clears them in the window before merge): the `real` halves of `test_queue_schema.py`'s placement, pin, role, ACL, shape, happy-path, refusal and permission cases (AC 3, 4, 6, 8, 10, 11, 12), AC 7 (`test_the_api_login_may_set_role_to_the_queue_role_and_nothing_more[real]`, the real `aibos_api` membership) and AC 22 (`test_the_migrations_are_recorded_once_in_the_real_database`; the "second `migration up` applies nothing" half is a manual step in the window), plus the final `make verify`.
- `test_the_app_role_has_the_attributes_and_the_one_membership_adr_017_says` (main's ADR-017 test, approved change): it now expects `authenticated`, plus `aibos_queue` (SET true, INHERIT false, ADMIN false) once the `aibos_queue` role exists. Today (role absent) it expects `authenticated` alone and passes; in the window it checks both. It is therefore a window test in effect: only the window shows the new membership.

### Pre-apply review (AC 22), written before `migration up` touched the shared stack

Two files, both new, both later than `20261128115733`: `20261128164213_queue_role.sql` and
`20261128164214_procrastinate_schema.sql`. The shared stack's `supabase_migrations.schema_migrations`
holds exactly the three T006 versions before this task (checked with psql as `postgres`).

What they touch, and nothing else:

- A new NOLOGIN role `aibos_queue` (re-runnable; raises if a pre-existing one has SUPERUSER,
  BYPASSRLS or REPLICATION) and one membership, `aibos_queue` granted to `aibos_api` with
  `set true`, `inherit false`, `admin false`. `aibos_api`'s `authenticated` membership is not touched.
- A new schema `procrastinate` holding the library's unmodified 3.12.0 `schema.sql` (the
  byte-for-byte section; test `test_the_migration_holds_the_installed_library_schema_byte_for_byte`),
  and inside it only: a pinned `search_path` on the library functions, grants on its own objects to
  `aibos_queue`, one function `procrastinate.aibos_enqueue_v1`, and `usage on schema` plus
  `execute` on that function to `aibos_api`.
- Nothing in `public`, no `ALTER DEFAULT PRIVILEGES`, no `DROP`, no `ALTER` of an existing
  object other than the library functions this file creates, no `CONCURRENTLY`, no grant to `anon`,
  `authenticated`, `service_role`, `authenticator` or `PUBLIC`.

Migration 1, in full:

```sql
-- T019 / ADR-018: the narrow role that reads and runs the job queue, and the API login's
-- right to switch to it. A role and one membership only: no table, no grant on any object.
--
-- Re-runnable on purpose, like the T006 role migration: roles are cluster-wide and can
-- outlive a database reset, so every statement here must succeed whether or not the role
-- or the membership already exists.

-- 1. The queue role. NOLOGIN: nobody connects as it; the worker's connections log in as
--    `aibos_api` (DATABASE_URL), pass the bypass-role check, and then `SET ROLE` to it.
--    It owns nothing, is a member of nothing, and cannot bypass Row-Level Security.
--    Its rights are granted next to the queue schema (migration `procrastinate_schema`).
do $$
begin
  if not exists (select from pg_roles where rolname = 'aibos_queue') then
    create role aibos_queue
      nologin nosuperuser nobypassrls nocreatedb nocreaterole noreplication noinherit;
  end if;
end
$$;

-- Always applied, so these attributes are enforced even when the role already existed.
-- (No SUPERUSER, BYPASSRLS or REPLICATION clause: the migration role is not a superuser and
-- Postgres refuses it any ALTER that names them, even to turn them off.)
alter role aibos_queue nologin nocreatedb nocreaterole noinherit;

-- The three attributes the migration role cannot alter must still be off. Fail the
-- migration, loudly, if a pre-existing role has any of them.
do $$
begin
  if exists (
    select from pg_roles
    where rolname = 'aibos_queue' and (rolsuper or rolbypassrls or rolreplication)
  ) then
    raise exception 'role aibos_queue must not be superuser, bypassrls or replication';
  end if;
end
$$;

-- 2. The API login may become the queue role (SET ROLE), but never inherits its
--    privileges and never administers it. Separate statements: one option per WITH is the
--    documented form. `aibos_api`'s `authenticated` membership is not touched.
--    `aibos_queue` is not a bypass role, so the API's startup role guard still passes.
grant aibos_queue to aibos_api with inherit false;
grant aibos_queue to aibos_api with set true;
grant aibos_queue to aibos_api with admin false;
```

Migration 2, header and setup block in full (the 640 lines between the verbatim markers are the
installed library file):

```sql
-- T019 / ADR-018: the job queue's schema in the development database.
--
-- Procrastinate 3.12.0's own schema.sql, unmodified, in its own Postgres schema
-- `procrastinate` (never `public`, never exposed by the Data API), then our setup block:
-- a pinned search_path on every library function, explicit grants, and one narrow
-- SECURITY DEFINER function, procrastinate.aibos_enqueue_v1, the API login's only way in.
--
-- The two marked sections below are installed, as the same text, by the integration test
-- seam into a throwaway schema (tests/integration/test_job_queue.py), and the first one is
-- compared byte for byte with the installed library (tests/integration/test_queue_schema.py).
-- Do not edit the verbatim section. A library upgrade is a new migration: its indexes are
-- created the plain way (each migration file runs in one transaction, where the concurrent
-- form fails), the pin block is re-run and new functions get EXECUTE for aibos_queue; see
-- docs/runbooks/job-queue.md.
--
-- Nobody who serves a user can reach the queue tables. Grants, and only these:
--   aibos_queue (NOLOGIN, migration `queue_role`): USAGE on the schema; SELECT, INSERT,
--     UPDATE, DELETE on the tables; USAGE, SELECT on the sequences; EXECUTE on the library
--     functions.
--   aibos_api (the API login): USAGE on the schema and EXECUTE on aibos_enqueue_v1.
--   Nothing to anon, authenticated, service_role, authenticator or PUBLIC. The tables have
--   no business_id column and no RLS: they are protected by having no grants.

create schema procrastinate;

-- The library's SQL is unqualified; it lands in the first schema of the search path.
set local search_path to procrastinate;

-- (verbatim section: 640 lines of procrastinate 3.12.0 schema.sql)

-- >>> BEGIN T019 setup block >>>
-- Written with the schema name `procrastinate`. The integration test seam installs this
-- same text into a throwaway schema by replacing that one word, so it must stay the only
-- spelling of the name in this block (including inside string literals).

-- 1. Pin search_path on every library function. They use unqualified names, and the
--    enqueue function below runs with an empty search_path, so the functions it calls
--    cannot rely on the caller's. CREATE OR REPLACE FUNCTION in a library upgrade resets
--    this: re-run this block after each one (a test lists any function left unpinned).
do $$
declare
  fn regprocedure;
begin
  for fn in
    select p.oid::regprocedure
    from pg_proc p
    where p.pronamespace = 'procrastinate'::regnamespace
      and starts_with(p.proname, 'procrastinate_')
  loop
    execute format('alter function %s set search_path = procrastinate, pg_temp', fn);
  end loop;
end
$$;

-- 2. The queue role's rights, explicit (a function that postgres creates is executable by
--    nobody until granted: migration `revoke_public_function_execute`). Granted before
--    aibos_enqueue_v1 exists, so "all functions" is the library's functions only.
grant usage on schema procrastinate to aibos_queue;
grant select, insert, update, delete on all tables in schema procrastinate to aibos_queue;
grant usage, select on all sequences in schema procrastinate to aibos_queue;
grant execute on all functions in schema procrastinate to aibos_queue;

-- 3. The API login's one way in. SECURITY DEFINER (it runs as its owner, postgres, which
--    can write the queue table), so it is deliberately small:
--    - search_path is empty and every relation, type and function below is schema-qualified
--      (pg_catalog is always searched, so built-ins need no prefix);
--    - no dynamic SQL;
--    - the business comes from the transaction's claims (request.jwt.claims), which only
--      server code sets (aibos_api.core.jobs.claims.apply_job_claims), never from an
--      argument;
--    - the task name and the payload are validated, and every refusal is the same fixed
--      error that echoes neither the payload nor the claims.
create function procrastinate.aibos_enqueue_v1(task_name text, payload jsonb)
  returns bigint
  language plpgsql
  security definer
  set search_path = ''
as $$
declare
  claims jsonb;
  business uuid;
begin
  begin
    claims := current_setting('request.jwt.claims', true)::jsonb;
    business := (claims ->> 'business_id')::uuid;
  exception when others then
    business := null;
  end;
  if business is null
     or task_name is null
     or length(task_name) > 128
     or task_name !~ '^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$'
     or payload is null
     or jsonb_typeof(payload) <> 'object'
     or octet_length(payload::text) > 8192
  then
    raise exception 'job rejected' using errcode = '22023';
  end if;
  return (
    procrastinate.procrastinate_defer_jobs_v2(
      array[
        row(
          'default', task_name, 0, null, null,
          jsonb_build_object('business_id', business::text, 'payload', payload),
          null, 'ordered'
        )::procrastinate.procrastinate_job_to_defer_v2
      ]
    )
  )[1];
end
$$;

revoke all on function procrastinate.aibos_enqueue_v1(text, jsonb) from public;
grant execute on function procrastinate.aibos_enqueue_v1(text, jsonb) to aibos_api;
grant usage on schema procrastinate to aibos_api;
-- <<< END T019 setup block <<<
```

Read against the claims: every statement in migration 2 outside the verbatim section either is
inside the new schema or names `aibos_queue` or `aibos_api` in a grant on that schema's objects.

### Decisions and deviations from the brief

- **Guard test `test_source_sets_no_session_level_auth_state` (`tests/integration/test_auth_context.py`), after the owner's second decision.** It had two findings against the first design. (1) `request.jwt outside the identity module` is gone: the job's business now lives in `aibos.job_business_id` ((owner decision 2026-11-28)), and no source file outside identity names `request.jwt` (I also had to keep the words out of the helper's docstring: the guard matches text). (2) `procrastinate_adapter.py: SET ROLE without LOCAL` remains: the worker pool's `SET ROLE` is session-level on its own connections, by design. The owner approved a narrow allow-list for exactly that file and that rule, but the permission check refused my edit to the guard test twice (it counts as editing a security guard), so the edit is **not made**: see "Not done" for its exact text. `make verify` fails at integration on that one finding until it is applied.
- **Own setting, and what dropped out** (owner decision 2026-11-28): the function reads `aibos.job_business_id` only when `aibos.job_xact` equals `pg_current_xact_id()::text`. Dropped, because they only proved the claims design: the `CLAIM_ALLOWLIST` guard test (a token claim cannot reach a setting of our own) and the blanking of `request.jwt.claim*` (nothing here reads them). Kept and adapted: the "ends with the transaction" leak test (now also asserts no `request.jwt.claims` was touched), the one-connection pool, the user-session refusal.
- **Threat 1, a user transaction** (`test_the_function_refuses_a_user_inside_a_user_session` and `test_an_enqueue_inside_a_user_session_is_refused_even_with_the_setting_set`): as `authenticated`, `apply_job_business` runs in that transaction (both settings right), the function is called, and it gives `permission denied` (42501); through the adapter it is `JobRejected` and `current_user` stays `authenticated`. The setting is set; the function is still not callable.
- **Threat 2, a stale session-level value** (`test_a_stale_session_level_value_is_refused_by_the_function`, 3 variants; plus 5 marker-shaped rows in the refusal matrix): on a pool of one, `set_config('aibos.job_business_id', X, false)` (alone, with a copied old marker, with a made-up marker) in one transaction; a later transaction on the same connection, which forgets the helper, enqueues for X: SQLSTATE 22023 "job rejected", nothing queued; a control with the helper succeeds and rolls back. The marker is `pg_current_xact_id()` (the top-level 64-bit id, so it is the same inside the adapter's savepoint and never repeats). Residual: code that can run SQL in the same transaction can set both, as it can call the helper (ADR-018 3).
- Seam fixtures: `settings` is overridden in `test_job_queue.py` and `test_queue_role_guard.py` so every test there logs in as the throwaway login. `test_queue_schema.py` overrides `engine` per target.
- `QueueSchema` is a `str` subclass carrying its queue role, so the existing f-strings and `count_jobs(engine, schema)` need no new arguments.
- `tests.integration.test_job_queue` is imported by the other two files (pytest's importlib mode registers it under that name); `conftest.py` was not touched.
- AC 14 grep: `grep -n "configure_task\|_SET_SEARCH_PATH"` on the adapter prints nothing (a test asserts it).
- `refuse_bypass_role` cannot run on a raw psycopg connection (its sync cursor relies on SQLAlchemy's greenlet adapter), so the pool shares the query and the decision, not the event function. The `no row` message is a local copy of `db.py`'s text.
- Pool-size pin in the AC 16 test: the default pool (max 3) grows under load, and the API engine's own guard also calls `bypass_refusal`, so the test pins min and max to 1 and counts only the decisions made after the engine's. 3 checks against 2 connections was the engine's, not a pool race.
- Function error: SQLSTATE `22023`, message `job rejected`; one for every refusal in AC 12 a-f. `permission denied` (42501) for `authenticated` and, via `admin_sql`, `anon`, `service_role`, `authenticator`.
- Type ACLs: the library's enums and composite type keep Postgres's implicit USAGE for PUBLIC (a `NULL` ACL, not an entry); with no USAGE on the schema nobody can name them. The allowlist test sees only explicit entries.
- AC 5 exposed that my own migration header contained the word; reworded.
- AC 21: the 26 T011 cases all pass. Adapted: every case that enqueued (`enqueue` helper sets claims first; a failed-enqueue case now expects `JobRejected`); `count_jobs`, the row read and the raw defers/inserts now run as the queue role (`set_config('role', ...)`/`SET ROLE`); `test_a_failed_enqueue_leaves_the_transaction_usable...` also asserts `current_user`. New: AC 9, 14, 15 cases (6).
- AC 25 time: the three T019 integration files take about 14 s (92 passed, 42 skipped) against about 4.6 s for T011's old file on this machine, so about +9.5 s, close to the 10 s limit; the real-schema halves add a little more in the window. Not measured against a `main` checkout (not allowed to build one).
- Size (owner: no further split): about 1,650 of the about 2,170 changed lines are tests and the source is close to the estimate (the first-design numbers are below; the own-setting change moved lines but not the order of magnitude). First-design count: `git diff --shortstat origin/main...HEAD` was 3,729 insertions and 118 deletions; excluding the verbatim 642-line schema section and the 914-line task file (which carries the orchestrator's brief commit), about 2,170 insertions and 118 deletions, of which about 1,650 are tests. That is well over the brief's estimate of about 1,100: the throwaway-object seam and the refusal matrix cost more than planned.
- Unit stage: `make test` 428 passed.
- `.claude/rules` and the skill line (O5): not edited (forbidden path); text below.

Mutations (each red, then restored by `git checkout` of the file; run on throwaway objects):

| # | Mutation | Red test |
|---|---|---|
| 1 | grant USAGE on the schema to `authenticated` (AC 8) | `test_the_acl_allowlist[throwaway]` |
| 2 | grant SELECT on `procrastinate_jobs` to the API login (AC 8) | `test_the_acl_allowlist[throwaway]` |
| 3 | `business_id` parameter used by the function (ACs 10, 11) | `test_the_enqueue_function_has_the_shape...`, and `test_the_function_queues_one_job...` |
| 4 | drop the business check in the function (AC 12 a-c) | `test_the_function_refuses_with_one_fixed_error...[no setting at all]` |
| 5 | drop the payload cap (AC 12f) | `...[payload too large]` |
| 6 | skip the pin loop (AC 4; AC 11 at the trigger) | `test_every_library_function_pins_its_search_path`, `test_the_function_queues_one_job...` |
| 7 | the word in a migration comment (AC 5) | `test_no_migration_uses_concurrently` |
| 8 | remove `configure` (ACs 16, 17) | `test_every_new_pool_and_listen_connection...`, `test_a_bypassrls_login_is_refused_at_open...` |
| 9 | remove the open-time translation (AC 17) | `test_a_bypassrls_login_is_refused_at_open_and_fetches_no_job` |
| 10 | `apply_job_business` session-level (AC 13) | `test_the_job_business_ends_with_the_transaction_that_set_it[commit]` |
| 11 | skip the adapter's business comparison (AC 15) | `test_an_enqueue_for_another_business_than_the_one_set_is_refused` |
| 12 | a module imports the adapter (AC 19) | `test_no_api_module_outside_core_jobs_uses_the_adapter_or_job_status` |
| 13 | **drop the transaction-marker check in the function (threat 2, owner decision)** | all three `test_a_stale_session_level_value_is_refused_by_the_function[...]` variants red |

Mutations 1-7 and 9-11 and 13 were re-run after the own-setting change; 8 and 12 were run on the first design and their code is unchanged.

### `make verify` output

Run after the own-setting change, with the shared database in its main state (latest migration 20261128115733, no `procrastinate` schema, no `aibos_queue`). It fails at the integration stage on exactly one finding, the `SET ROLE without LOCAL` in `procrastinate_adapter.py` (the `request.jwt` finding is gone); the stages after integration did not run. Integration line: `1 failed, 195 passed, 47 skipped, 1 warning in 20.53s`. The 47 skips are the window tests (real objects absent) plus T007's one existing skip.

```
== doctor ==
  ok    uv          uv 0.12.16 (Homebrew 2026-09-17 aarch64-apple-darwin)
  ok    python      Python 3.12.14 (/Users/giladmeidan/ai_recepcionist/.claude/worktrees/T019-queue-worker/.venv/bin/python)
  ok    node        v24.22.3
  ok    pnpm        12.23.0
  ok    gitleaks    8.30.1
  ok    pre-commit  pre-commit 4.7.0
  ok    docker      29.8.0 (daemon answers)
  ok    supabase    3.4.0 (pinned in package.json)
  ok    pre-commit-hook installed (/Users/giladmeidan/ai_recepcionist/.git/hooks/pre-commit)
== lint ==
All checks passed!
== typecheck ==
Success: no issues found in 54 source files
== imports ==
== test ==
======================= 426 passed, 1 warning in 38.83s ========================
packages/api-contracts test:  Test Files  1 passed (1)
packages/ui test:  Test Files  2 passed (2)
apps/web test:  Test Files  11 passed (11)
== secrets ==
== integration ==
Success: no issues found in 7 source files
tests/integration/test_auth_context.py ................................. [ 13%]
tests/integration/test_database.py ........                              [ 36%]
tests/integration/test_identity.py .....s........                        [ 41%]
tests/integration/test_job_queue.py ................................     [ 55%]
tests/integration/test_queue_role_guard.py ......                        [ 57%]
tests/integration/test_queue_schema.py ....s.s.s.s..s.s...sss.s.s....sss [ 71%]
E       AssertionError: assert ['apps/api/sr...ithout LOCAL'] == []
E         Left contains one more item: 'apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py: SET ROLE without LOCAL'
tests/integration/test_auth_context.py:1010: AssertionError
FAILED tests/integration/test_auth_context.py::test_source_sets_no_session_level_auth_state
============ 1 failed, 195 passed, 47 skipped, 1 warning in 20.53s =============
RESULT: fail at integration
```

### After my runs, the shared database holds nothing of mine

```
roles (t019 or aibos_q prefix)|0
schemas (aibos_jobs or procrastinate)|0
aibos_api memberships|authenticated
applied migrations|20261128113044,20261128113045,20261128115733
```

### Not done / open questions

- **Blocked by the permission check, waiting for the owner: the guard-test allow-list (A).** `make verify` does not pass until it is applied. The exact edit, to apply verbatim in `tests/integration/test_auth_context.py`:
  1. After `IDENTITY_DIR = Path("apps/api/src/aibos_api/modules/identity")` add:
     ```python
     # Owner decision 2026-11-28 (T019, ADR-018): the worker's queue pool switches role with a
     # session-level SET ROLE (a pool connection has no per-transaction scope). The exception
     # is exactly one file and exactly one rule, "SET ROLE without LOCAL". Every other rule
     # still applies to that file, and that rule still applies to every other file; the
     # planted-line cases below prove both.
     SET_ROLE_EXCEPTION_FILE = "apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py"
     ```
  2. In `session_state_violations`, change `if _SET_ROLE_WITHOUT_LOCAL.search(source):` to
     `if _SET_ROLE_WITHOUT_LOCAL.search(source) and path != SET_ROLE_EXCEPTION_FILE:`.
  3. Before `test_the_source_scan_accepts_the_local_forms` add the planted-line cases:
     ```python
     @pytest.mark.parametrize(
         "path",
         [
             "apps/api/src/aibos_api/core/jobs/claims.py",  # a sibling in the same package
             "apps/api/src/aibos_api/core/jobs/fake.py",
             "apps/api/src/aibos_api/core/x.py",
             "apps/api/src/aibos_api/modules/identity/_x.py",
             "apps/workers/src/aibos_workers/procrastinate_adapter.py",  # same file name
             "apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py.bak.py",
         ],
     )
     def test_the_set_role_exception_covers_no_other_file(path: str) -> None:
         found = session_state_violations(path, "text('SET ROLE aibos_queue')")
         assert any("SET ROLE without LOCAL" in item for item in found), found


     def test_the_set_role_exception_covers_the_adapter_for_that_one_rule() -> None:
         line = "await connection.execute(f'set role \"{role}\"')"
         assert session_state_violations(SET_ROLE_EXCEPTION_FILE, line) == []


     @pytest.mark.parametrize(
         ("line", "expected"),
         [
             ("text('SET SESSION AUTHORIZATION x')", "SET SESSION"),
             ("text(\"select set_config('x', :v, false)\")", "third argument"),
             ("text(\"select set_config('x', :v)\")", "third argument"),
             (
                 "text(\"select set_config('request.jwt.claims', :c, true)\")",
                 "outside the identity",
             ),
             ("text(\"set request.jwt.claim.sub = 'x'\")", "without LOCAL"),
         ],
     )
     def test_every_other_rule_still_applies_inside_the_adapter(
         line: str, expected: str
     ) -> None:
         found = session_state_violations(SET_ROLE_EXCEPTION_FILE, line)
         assert any(expected in item for item in found), found
         # And the SET ROLE exception does not hide a SET ROLE on the same line.
         both = session_state_violations(SET_ROLE_EXCEPTION_FILE, line + "; set role x")
         assert any(expected in item for item in both), both
         assert not any("SET ROLE without LOCAL" in item for item in both)
     ```
  Untested as written (the permission check refused the edit before it ran): run `ruff format` and `make verify` after applying it. T009 and T104 SKIP lines were not reached.
- Window items (the real objects): listed above; AC 22's "second `migration up` applies nothing" is manual.
- Not measured: the integration stage's time against `main` (see above).
- Test for two shells at once: not run in parallel; every name is random per run and nothing assumes an empty database.
- Outcome draft (proposed, for the orchestrator): rows T033 (scoped session), T034 (runnable worker), a follow-up "worker gets its own login role (after T020, before M4)"; T009 appends the ACL allowlist; for O5, add to `.claude/rules/database.md` and the `db-migration` skill: "A Procrastinate upgrade is a schema task: no `CONCURRENTLY`; re-pin `procrastinate_*` functions; grant EXECUTE on new ones to `aibos_queue`; see `docs/runbooks/job-queue.md`"; and the guard allow-list decision.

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

*The task session drafts this section (proposed rows, handoff line, rule text for O5); the
orchestrator owns the board, `HANDOFF.md` and the merge.*

- Merged as:
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:

---
id: T019
title: Job queue in the dev database
group: phase-0
track:
tags: schema, security
depends: T011 (port, fake, adapter), T006 (app role, no PUBLIC EXECUTE), T007 (`bypass_refusal`)
touches:
status: done
lane:
branch: task/T019-queue-worker
pr: 30
done: 2026-11-28
waits:
spend:
---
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
  `SET ROLE aibos_queue`. As that role it can read every business's job rows, and also INSERT,
  UPDATE and DELETE any job, including forging a job for any business with no marker and no
  function (the worker's envelope check only tests that `business_id` is a UUID). So "the
  function takes no `business_id`" holds for code that does not switch role (security review S1;
  ADR-018 Decision 3 says the same). This is the same class of residual as ADR-017's "`aibos_api`
  can `SET LOCAL ROLE authenticated` with any claims". It guards against a forgotten context, not
  against arbitrary SQL in the process.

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
    job-business helper, leak test and stale-value tests (13) (owner decision 2026-11-28); the import guard (19).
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
  - where the job's business comes from (its own setting plus the transaction marker, (owner decision 2026-11-28));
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
  `apply_job_business` (owner decision 2026-11-28); handlers never open sessions; a real worker cannot run unscoped" | `security`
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
  - its first statement is `apply_job_business(session, business_id)` (owner decision 2026-11-28), which sets
    `aibos.job_business_id` and the transaction marker `aibos.job_xact`;
  - it commits on a normal exit and rolls back on an exception.
- S3: Integration:
  - inside the handler, `current_setting('aibos.job_business_id')` is the job's business
    (owner decision 2026-11-28) (not a `request.jwt` setting) and `current_user` is `aibos_api`, so it has no tenant
    privileges;
  - after the job, the next transaction on the same pooled connection (pool of one) has no
    job business and no marker.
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
  job business setting is already set). A follow-up for another business is `JobRejected`.
  (owner decision 2026-11-28)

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
  the app-role enqueue path (`apply_job_business`, (owner decision 2026-11-28)), then runs the worker. The sample's log line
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

### Pre-apply review (AC 22), re-quoted from the files at the fix pass

Quoted again after the review fixes (C8, Q13), from `supabase/migrations/20261128164213_queue_role.sql` and `20261128164214_procrastinate_schema.sql` as they are in commit order up to the fix pass. The text the window will apply is exactly this; if a migration changes again, quote it again before `migration up`. The first apply (18:49:59 IST) was of an earlier version and was reverted by the orchestrator at 18:55.

What the two files touch, and nothing else:

- A new NOLOGIN role `aibos_queue` (re-runnable; raises if a pre-existing one has SUPERUSER, BYPASSRLS or REPLICATION, or has a member other than `aibos_api` and the migration role), and one membership, `aibos_queue` granted to `aibos_api` with `set true`, `inherit false`, `admin false`. `aibos_api`'s `authenticated` membership is not touched.
- A new schema `procrastinate` holding the library's unmodified 3.12.0 `schema.sql` (pinned by SHA-256 in `test_the_migration_holds_the_pinned_3_12_0_library_schema_byte_for_byte`), and inside it only: a pinned `search_path` on the library functions, grants on its own objects to `aibos_queue`, one function `procrastinate.aibos_enqueue_v1`, and `usage on schema` plus `execute` on that function to `aibos_api`.
- Nothing in `public`, no `ALTER DEFAULT PRIVILEGES`, no `DROP`, no grant to `anon`, `authenticated`, `service_role`, `authenticator` or `PUBLIC`.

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

-- 3. Nobody else may become the queue role. Roles are cluster-wide and outlive a reset, so a
--    leftover or added member (a SET-only grant is enough: it needs no table right of its
--    own) could `SET ROLE aibos_queue` and read every business's jobs, while passing every
--    ACL check. The members are exactly `aibos_api` and the migration role itself, which
--    Postgres makes a member of a role it creates.
do $$
begin
  if exists (
    select from pg_auth_members m
    where m.roleid = 'aibos_queue'::regrole
      and m.member not in (
        'aibos_api'::regrole,
        (select r.oid from pg_roles r where r.rolname = current_user)
      )
  ) then
    raise exception 'role aibos_queue has a member other than aibos_api';
  end if;
end
$$;
```

Migration 2, header and setup block in full (the 640 lines between the verbatim markers are the installed library file):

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
--    - search_path is empty and every relation, type, cast target and function below is
--      schema-qualified, built-in TYPES included (pg_catalog.uuid, pg_catalog.text, ...):
--      with an empty path Postgres searches the session's temporary schema first for type
--      names, so an unqualified `uuid` or `text` could be a type a caller planted in
--      pg_temp, with a cast that would then run here as the owner. (Functions and operators
--      are never looked up in pg_temp, but are qualified too where they are called by name.);
--    - no dynamic SQL;
--    - the business comes from the transaction's own setting `aibos.job_business_id`, which
--      server code sets with aibos_api.core.jobs.business.apply_job_business, never from an
--      argument and never from request.jwt (owner decision 2026-11-28);
--    - any role can set a custom setting, so the value is trusted only with its marker:
--      `aibos.job_xact` must equal this transaction's own id. A value left on a pooled
--      connection by an earlier transaction (set at session level) carries another id, or
--      none, and is refused. A user transaction runs as `authenticated`, which cannot
--      execute this function at all;
--    - the task name and the payload are validated, and every refusal is the same fixed
--      error that echoes neither the payload nor the setting.
create function procrastinate.aibos_enqueue_v1(task_name text, payload jsonb)
  returns bigint
  language plpgsql
  security definer
  set search_path = ''
as $$
declare
  business pg_catalog.uuid;
begin
  begin
    if pg_catalog.current_setting('aibos.job_xact', true) is not distinct from
       pg_catalog.pg_current_xact_id()::pg_catalog.text then
      business := pg_catalog.current_setting('aibos.job_business_id', true)
        ::pg_catalog.uuid;
    end if;
  exception when others then
    business := null;
  end;
  if business is null
     or task_name is null
     or pg_catalog.length(task_name) > 128
     or task_name !~ '^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$'
     or payload is null
     or pg_catalog.jsonb_typeof(payload) <> 'object'
     or pg_catalog.octet_length(payload::pg_catalog.text) > 8192
  then
    raise exception 'job rejected' using errcode = '22023';
  end if;
  return (
    procrastinate.procrastinate_defer_jobs_v2(
      array[
        row(
          'default', task_name, 0, null, null,
          pg_catalog.jsonb_build_object(
            'business_id', business::pg_catalog.text, 'payload', payload
          ),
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

Run at the end of the fix pass, with the shared database in its main state (latest migration 20261128115733, no `procrastinate` schema, no `aibos_queue`). It fails at the integration stage on exactly one finding, the `SET ROLE without LOCAL` in `procrastinate_adapter.py` (the blocked guard edit, "Not done"); the stages after integration did not run. Integration line: `1 failed, 218 passed, 54 skipped, 1 warning in 17.12 s`. The 54 skips are the window tests (real objects absent, no `CI` or `REQUIRE_QUEUE_SCHEMA` set) plus T007's one existing skip.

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
======================= 435 passed, 1 warning in 37.91s ========================
packages/api-contracts test:  Test Files  1 passed (1)
packages/ui test:  Test Files  2 passed (2)
apps/web test:  Test Files  11 passed (11)
== secrets ==
== integration ==
Success: no issues found in 7 source files
tests/integration/test_auth_context.py ................................. [ 12%]
tests/integration/test_database.py ........                              [ 32%]
tests/integration/test_identity.py .....s........                        [ 37%]
tests/integration/test_job_queue.py .................................    [ 49%]
tests/integration/test_queue_role_guard.py ..........                    [ 53%]
tests/integration/test_queue_schema.py ............s.s.s.s.....s.s...sss [ 65%]
E       AssertionError: assert ['apps/api/sr...ithout LOCAL'] == []
E         Left contains one more item: 'apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py: SET ROLE without LOCAL'
tests/integration/test_auth_context.py:1020: AssertionError
FAILED tests/integration/test_auth_context.py::test_source_sets_no_session_level_auth_state
============ 1 failed, 218 passed, 54 skipped, 1 warning in 17.12s =============
RESULT: fail at integration
```

### After my runs, the shared database holds nothing of mine

```
roles (t019 or aibos_q prefix)|0
schemas (aibos_jobs or procrastinate)|0
aibos_api memberships|authenticated
applied migrations|20261128113044,20261128113045,20261128115733
```

### Fix pass after the review panel (one round)

Commits, in order: `abd85ef` C1; `c327069` C2/Q7/S4; `0a92e2c` S3/Q4; `ee29f3d` Q5/Q6/Q9/Q11/C7; `338db93` S4/Q8/Q10; `f5d3234` Q2; `4c29043` Q1; `47eebef` Q1/C6/Q12; `0a3f1e3` S1/S7/C9/C4/C7 docs; `8cf4786` Q3 (adapter wording); and the build-log commit.

| Finding | Status |
|---|---|
| C1 (pg_temp type hijack) | fixed in `abd85ef`: every type, cast target and called function in the body is `pg_catalog.`-qualified; `test_a_type_or_cast_planted_in_pg_temp_never_runs_inside_the_function` plants `pg_temp.uuid` and `pg_temp.text` with four casts (text to uuid, jsonb, uuid and xid8 to text) whose function sets `t019.planted` to `current_user` and returns normally, proves the plant works as the caller (control), then expects the definer function never to run any of them. Mutations, each red: unqualify `::pg_catalog.uuid`, `payload::pg_catalog.text`, `business::pg_catalog.text`, or `pg_current_xact_id()::pg_catalog.text`. A static check in the shape test also fails on any unqualified `::type`. Docs fixed (`docs/references/job-queue.md`, ADR-018 Decision 4); the rule text is in the Outcome draft. |
| C1, library functions' `procrastinate, pg_temp` | safe, and why: with `search_path = procrastinate, pg_temp`, `pg_catalog` is not listed so it is searched first, then `procrastinate`, and the explicit `pg_temp` last. A name that exists in either is found before `pg_temp`, so a temp relation or type cannot shadow it (the review's probe P11 agrees). Only a name that exists nowhere else could resolve into `pg_temp`, and the library's functions use none. |
| Q1 (skips hide an unapplied migration) | fixed: `real_schema_is_required()` (`CI` set and not `0`/`false`, or `REQUIRE_QUEUE_SCHEMA=1`) makes `real_target` fail instead of skip, and the same check makes the ADR-017 membership test fail when `aibos_queue` is missing; verified by running the file with `CI=true` (53 errors "the real procrastinate schema is not installed ... (CI or REQUIRE_QUEUE_SCHEMA is set)"), by a parametrized test of the helper, and for the membership test with `CI=true` (fails with "the aibos_queue role is missing"). Documented in the runbook (window run: `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration -rs`). |
| Q2 (time) | fixed: see timings below. |
| Q3, C3, S2 (guard exemption width) | revised and simulated, still blocked: see "Not done". The adapter no longer says "set role" anywhere but the one statement. |
| S1 | fixed: ADR-018 Decision 3 and the brief's Q2 now say `aibos_api` can also INSERT, UPDATE and DELETE any job and forge a job for any business, and that the owner accepted the residual for Phase 0 (the worker gets its own login after T020, which removes the membership). |
| S3 | fixed in `0a92e2c`: the role migration raises "has a member other than aibos_api" unless the members are `aibos_api` and the migration role; `test_the_api_login_may_set_role_to_the_queue_role_and_nothing_more` asserts the exact member list (real and throwaway); `test_the_role_migration_refuses_a_queue_role_with_another_member`. Mutation: delete the check, red. |
| S4 | fixed in `c327069` in the adapter's pool callback only: refuse when `session_user <> current_user`, before the shared check; `test_a_login_running_as_another_role_is_refused_at_open` (a plain login that may SET ROLE to the API login, with `options=-c role=...` in the URL; mutation `if False:` red). Follow-up row for `core/db.py` in the Outcome draft. |
| C2, Q7 | fixed in `c327069`: only SQLSTATE 22023 and 42501 map to `JobRejected`; any other database error is `JobQueueUnavailable` (class name only, nothing chained). Tests: unit (`test_only_the_function_s_refusals_are_a_job_rejected`, `test_any_other_database_error_is_the_queue_being_unavailable`, 7 SQLSTATEs including none), integration (a missing queue schema, and a connection the proxy kills mid-transaction). The test at the old `test_job_queue.py:497` now expects `JobQueueUnavailable`. |
| C4 | fixed in `0a3f1e3`: the index row, and `docs/references/job-queue.md` names `business.py`. |
| C5 | fixed: the brief's proposed T033 row and draft criteria S2, S3, S7 and T034's W7 now say `apply_job_business` and the own setting, each marked (owner decision 2026-11-28). (This is the planner's section, edited here only where it describes the mechanism, as instructed.) |
| C6, Q12 | recorded: the edit to main's ADR-017 membership test, which is outside the brief's file list, was approved by the task orchestrator as required by the design, relayed in the build instructions, and reported to the orchestrator session. The test is now strict (Q1). The approved scope is the membership test only; nothing else in that file changed (the guard test is untouched). |
| C7 | fixed in part, and exactly what is left: the first migration is pinned by SHA-256 (`VERBATIM_3_12_0_SHA256`) and compared with the installed library only while it is 3.12; `later_queue_migrations()` makes the seam install every `*_procrastinate_*.sql` after the first, in order; the runbook describes the upgrade as a new migration `*_procrastinate_upgrade_3_N.sql`. What an upgrade task must still do (and the runbook says): change the version-pin test to the new minor, add a test that the new file holds the new version's scripts, and write the file so `switch_names` can rename its one schema word. No upgrade exists yet, so the later-migration path has no file to run on. |
| C8, Q13 | fixed: the pre-apply review above is re-quoted from the files. |
| Q4 | fixed in `0a92e2c`: tests for the `alter role` line (a pre-existing login/createdb/createrole/inherit role is brought to NOLOGIN and the rest off) and the REPLICATION branch; mutations (delete the line; drop `or rolreplication`) red. |
| Q5 | fixed in `ee29f3d`: the refusal test now covers `anon`, `authenticated`, `service_role`, `authenticator`, each bare and with USAGE on the schema granted in a rolled-back admin transaction, expecting "permission denied for function aibos_enqueue_v1". Mutation (EXECUTE and USAGE to `authenticated`) red. |
| Q6 | fixed in `ee29f3d`: the happy-path row asserts priority 0, no lock, no queueing lock, no schedule, `ordered`, 0 attempts; `test_the_same_job_enqueued_twice_is_two_jobs`. Mutations (priority 9; queueing lock = task name) red. |
| Q8 | fixed in `338db93`: `test_a_worker_run_on_a_bypassrls_login_fetches_no_job` calls `run_worker` directly: `UnsafeDatabaseRole`, handler never called, job still `todo`, no pool task left. |
| Q9, S8 | fixed in `ee29f3d`: the allowlist reads `attacl` and `pg_default_acl`, and `coalesce(acl, acldefault(...))` for the schema, relations, functions and types; the one allowed PUBLIC entry is Postgres's implicit USAGE on the library's types (a NULL ACL; `GRANT ... ON ALL TYPES` does not exist), documented in ADR-018 Decision 1. Mutations (column grant, default privileges, USAGE on a type to `authenticated`) red. |
| Q10 | fixed in `338db93`: two concurrent transactions on a pool of two, each holding its own business at a barrier, each job gets its own; and a replacement pool connection (the proxy kills every connection) is checked and narrowed again (mutation: no `configure`, red). |
| Q11 | fixed in `ee29f3d`: the tautological constant assertion is gone; `test_the_two_queue_migrations_are_new_and_in_order` (AC 1: two CLI-style names, later than `20261128115733`, role before schema). |
| S7, S9/C9 | done as one line each in ADR-018 (Decision 10 for the NOTIFY abort; Decision 4 for the payload cap) and a README line for the fake/real difference; the cap check order (after the `jsonb` cast) is named. No follow-up row needed. |
| S5, S6, C10, Q14 | not fixed, on purpose: S5 (a deliberate same-transaction marker) is already in ADR-018 Decision 5. S6 (refuse a `procrastinate.` task-name prefix) was a defence-in-depth note, not in this pass's list, and is not exploitable as the reviewer showed; proposed as a follow-up. C10 is the window and CI, as written. Q14: the AC 16 count is deterministic here (pool pinned to one connection; 6 runs of the file in a row, and the full file 3 more times, all green), so I left it. |

**Timings (Q2)**, `uv run --locked --all-packages pytest tests/integration -q`, the same machine, the merge-base `24c912a` in a detached scratch worktree (`uv sync --locked --all-packages`, `.env` copied, removed afterwards with `git worktree remove --force`) and this branch (the `real` halves skipped):

| | run 1 | run 2 | run 3 |
|---|---|---|---|
| merge-base `24c912a`: `127 passed, 1 skipped` | 12.18 s | 12.25 s | |
| this branch before the fix pass: `195 passed, 47 skipped` (reviewer) | 21.55 s | 21.01 s | |
| this branch now: `218 passed, 54 skipped, 1 failed` (the blocked guard test) | 16.82 s | 17.82 s | 17.40 s |

That is +4.6 to +5.6 s over `main` with the `real` halves skipped. What cut it: throwaway schemas are installed eight at a time in one admin call and dropped together at the end of the module (`SchemaPool`; the `docker exec` per call, about 45 ms, dominated), one connection per test for the "nothing in `public`" check instead of two, and a shorter pool timeout in the one test that waits it out (the bound follows the value in force). No assertion was dropped. The `real` halves, when they run in the window, repeat the throwaway bodies (about 54 more cases of about 20 to 50 ms each), so I expect about +2 to +3 s more, about +8 s in all; I could not measure that here.

### Not done / open questions

- **Blocked by the permission check, waiting for the owner: the guard-test allow-list (A), REVISED after the review (Q3, C3, S2).** `make verify` does not pass until it is applied. It is narrower than the first proposal: it exempts only the one pool statement, `await connection.execute(f'set role "{self._queue_role}"')`, in the one file that holds it, matched by exact repo-relative path and exact text, and only one occurrence of it. No comment or docstring in the adapter says "set role" any more (commit `8cf4786`), so that statement is the adapter's only match. The planted cases: the same statement in any other file (a sibling `business.py`, `fake.py`, `port.py`, a workers file with the same suffix, the same suffix under another package, `./`-prefixed, absolute, `.../procrastinate_adapter.py/x.py`, `.pyc.py`) is caught; a second `SET ROLE postgres`, a different spelling, a different variable, or a second copy of the exact statement inside the adapter is caught; every other rule still applies inside the adapter; and `test_the_adapter_holds_exactly_one_session_level_set_role` pins the file itself. Apply it verbatim (`git apply`-style diff against the committed `test_auth_context.py`), then `ruff format` and `make verify`. Simulated outside the worktree (below), not applied here:

```diff
--- a/tests/integration/test_auth_context.py
+++ b/tests/integration/test_auth_context.py
@@ -954,6 +954,15 @@
 _REQUEST_JWT = re.compile(r"request\.jwt")
 _SET_JWT_SETTING = re.compile(r"\bset\s+(?!local\b)\"?request\.jwt", re.IGNORECASE)
 IDENTITY_DIR = Path("apps/api/src/aibos_api/modules/identity")
+# Owner decision 2026-11-28 (T019, ADR-018): the worker's queue pool switches role with
+# a session-level SET ROLE (a pool connection has no per-transaction scope). The
+# exemption is that one statement, in the one file that holds it, matched by exact
+# repo-relative path and exact text. Any other SET ROLE in that file, the same
+# statement in any other file, and every other rule everywhere are still caught.
+SET_ROLE_EXEMPT_FILE = "apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py"
+SET_ROLE_EXEMPT_STATEMENT = (
+    "await connection.execute(f'set role \"{self._queue_role}\"')"
+)
 
 
 def _call_arguments(source: str, open_paren: int) -> list[str]:
@@ -986,7 +995,10 @@
 
 def session_state_violations(path: str, source: str) -> list[str]:
     found = []
-    if _SET_ROLE_WITHOUT_LOCAL.search(source):
+    checked = source
+    if path == SET_ROLE_EXEMPT_FILE:
+        checked = source.replace(SET_ROLE_EXEMPT_STATEMENT, "", 1)
+    if _SET_ROLE_WITHOUT_LOCAL.search(checked):
         found.append(f"{path}: SET ROLE without LOCAL")
     if _SET_SESSION.search(source):
         found.append(f"{path}: SET SESSION")
@@ -1039,7 +1051,89 @@
 )
 def test_the_source_scan_catches_a_planted_line(line: str, expected: str) -> None:
     found = session_state_violations("apps/api/src/aibos_api/core/x.py", line)
+    assert any(expected in item for item in found), found
+
+
+ADAPTER_PATH = SET_ROLE_EXEMPT_FILE
+
+
+def adapter_with(extra: str) -> str:
+    return f"        {SET_ROLE_EXEMPT_STATEMENT}\n        {extra}\n"
+
+
+@pytest.mark.parametrize(
+    "path",
+    [
+        "apps/api/src/aibos_api/core/jobs/business.py",  # a sibling in the same package
+        "apps/api/src/aibos_api/core/jobs/fake.py",
+        "apps/api/src/aibos_api/core/jobs/port.py",
+        "apps/api/src/aibos_api/core/x.py",
+        "apps/api/src/aibos_api/modules/identity/_x.py",
+        "apps/workers/src/aibos_workers/core/jobs/procrastinate_adapter.py",  # suffix
+        "apps/api/src/other/core/jobs/procrastinate_adapter.py",  # other package
+        "./apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py",
+        "/abs/apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py",
+        "apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py/x.py",
+        "apps/api/src/aibos_api/core/jobs/procrastinate_adapter.pyc.py",
+    ],
+)
+def test_the_set_role_exemption_covers_the_statement_in_no_other_file(
+    path: str,
+) -> None:
+    found = session_state_violations(path, SET_ROLE_EXEMPT_STATEMENT)
+    assert any("SET ROLE without LOCAL" in item for item in found), found
+
+
+def test_the_set_role_exemption_covers_the_one_statement_in_the_adapter() -> None:
+    assert session_state_violations(ADAPTER_PATH, adapter_with("pass")) == []
+
+
+@pytest.mark.parametrize(
+    "second",
+    [
+        "await session.execute(text('SET ROLE postgres'))",
+        "await connection.execute('set role postgres')",
+        "await connection.execute(f'set role \"{role}\"')",  # not the exact statement
+        "await connection.execute(f'set  role \"{self._queue_role}\"')",  # spacing
+        "await connection.execute(f'SET ROLE \"{self._queue_role}\"')",  # case
+        SET_ROLE_EXEMPT_STATEMENT,  # a second copy is not exempt
+    ],
+)
+def test_a_second_set_role_in_the_adapter_is_caught(second: str) -> None:
+    found = session_state_violations(ADAPTER_PATH, adapter_with(second))
+    assert any("SET ROLE without LOCAL" in item for item in found), found
+
+
+def test_the_adapter_holds_exactly_one_session_level_set_role() -> None:
+    source = (REPO_ROOT / SET_ROLE_EXEMPT_FILE).read_text(encoding="utf-8")
+    matches = _SET_ROLE_WITHOUT_LOCAL.findall(source)
+    assert len(matches) == 1, "the adapter may switch role in exactly one statement"
+    assert source.count(SET_ROLE_EXEMPT_STATEMENT) == 1
+    # It names the queue role it was constructed with, never a literal role.
+    assert "self._queue_role = queue_role" in source
+
+
+@pytest.mark.parametrize(
+    ("line", "expected"),
+    [
+        ("text('SET SESSION AUTHORIZATION x')", "SET SESSION"),
+        ("text(\"select set_config('x', :v, false)\")", "third argument"),
+        ("text(\"select set_config('x', :v)\")", "third argument"),
+        (
+            "text(\"select set_config('request.jwt.claims', :c, true)\")",
+            "outside the identity",
+        ),
+        ("text(\"set request.jwt.claim.sub = 'x'\")", "without LOCAL"),
+    ],
+)
+def test_every_other_rule_still_applies_inside_the_adapter(
+    line: str, expected: str
+) -> None:
+    found = session_state_violations(ADAPTER_PATH, adapter_with(line))
     assert any(expected in item for item in found), found
+    # The exempt statement does not hide anything else on the page, and the other line's
+    # own rule is reported although the exempt statement sits next to it.
+    assert not any("SET ROLE without LOCAL" in item for item in found)
 
 
 def test_the_source_scan_accepts_the_local_forms() -> None:
```

**Simulation, in a scratch copy outside the worktree** (`scratchpad/qa-sim`: the test file and conftest copied, `apps` symlinked, the edit applied by script, run with `pytest --rootdir <scratch>`; the real scan is `test_source_sets_no_session_level_auth_state`, included in each run):

| Variant of the exemption | Result of the guard tests |
|---|---|
| **narrow (the diff above)**: exact path, exact statement, once | 34 passed, including the real scan, which is empty |
| `path.endswith("core/jobs/procrastinate_adapter.py")` | 4 failed: the workers path, another package's path, the `./` path and the absolute path are exempted |
| the whole adapter file exempt from the SET ROLE rule | 6 failed: a second `SET ROLE` (five spellings) and a second copy of the statement pass |
| the exact statement exempt in any file | 12 failed: it passes in `business.py`, `fake.py`, `port.py`, `x.py`, identity, the lookalike paths and, as a second copy, in the adapter |

T009 and T104 SKIP lines were not reached.
- Window items (the real objects): listed above; AC 22's "second `migration up` applies nothing" is manual.
- Not measured: the integration stage's time against `main` (see above).
- Test for two shells at once: not run in parallel; every name is random per run and nothing assumes an empty database.
- **Outcome draft additions from the fix pass** (for the orchestrator; I did not edit `.claude/`):
  - Amendment text for `.claude/rules/database.md`, under the `SECURITY DEFINER` bullet: "Under `search_path = ''`, qualify every relation, type, cast target and function the body names, built-in types included (`pg_catalog.uuid`, `::pg_catalog.text`). The session's temporary schema is searched first for relation and type names, so an unqualified type can be a type a caller planted in `pg_temp`, and its cast would run as the function's owner. Test it by planting one."
  - Follow-up row (S4): the API engine's startup guard in `core/db.py` (`refuse_bypass_role`, T030/T025's file) tests `current_user`, so a superuser login with `?options=-c role=aibos_api` passes it; refuse `session_user <> current_user` there too, as the queue pool now does.
  - Follow-up row (S6, optional): the enqueue function's task-name check could refuse a `procrastinate.` prefix (defence in depth; not exploitable today).
  - Follow-up row (worker login): the worker gets its own login role after T020 merges, before M4 (removes the `aibos_api` to `aibos_queue` membership and with it the residual in ADR-018 Decision 3).
  - Follow-up row (upgrade): when the first Procrastinate minor upgrade lands, follow `docs/runbooks/job-queue.md` section 2, including the version-pin test.
- Outcome draft (proposed, for the orchestrator): rows T033 (scoped session), T034 (runnable worker), a follow-up "worker gets its own login role (after T020, before M4)"; T009 appends the ACL allowlist; for O5, add to `.claude/rules/database.md` and the `db-migration` skill: "A Procrastinate upgrade is a schema task: no `CONCURRENTLY`; re-pin `procrastinate_*` functions; grant EXECUTE on new ones to `aibos_queue`; see `docs/runbooks/job-queue.md`"; and the guard allow-list decision.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Reviewed at `1eb4590` (`git diff origin/main...1eb4590`). I ran `uv run pytest tests/integration/test_queue_schema.py tests/integration/test_job_queue.py tests/integration/test_queue_role_guard.py tests/integration/test_auth_context.py` and got `1 failed, 174 passed, 46 skipped`. The one failure is the known guard finding. I probed the definer function in rolled-back `psql` transactions that used only `pg_temp` objects. Nothing was committed and no real queue object was made.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | blocker | `supabase/migrations/20261128164214_procrastinate_schema.sql:723,726,730,731,742,751`; the AC 10 test `tests/integration/test_queue_schema.py:531`; `docs/references/job-queue.md:26`; ADR-018 Decision 4 | **A caller can hijack the `SECURITY DEFINER` function through `pg_temp` types, and its SQL then runs as `postgres` (BYPASSRLS).** With `search_path = ''`, Postgres puts the session's temp schema *first* for relation **and data type** names. It skips the temp schema only for functions and operators. The body's type names are unqualified: `business uuid`, `::uuid`, `::text`. A caller who has EXECUTE can create `pg_temp.uuid` plus a `CREATE CAST (text AS pg_temp.uuid) WITH FUNCTION pg_temp.f(text)`. It owns the target type, so Postgres allows the cast. The function then runs that cast inside the definer, as `postgres`. `aibos_api` has EXECUTE and has TEMP on the database (`has_database_privilege('aibos_api', current_database(), 'TEMP')` = `t`). So any SQL running as `aibos_api`, including an injection on a user path (which can `RESET ROLE` back to the login), becomes `postgres` with BYPASSRLS. That breaks invariant 3 and the premise of ADR-017. It is far wider than the accepted Q2 residual (`aibos_queue`, job rows only). The AC 10 test checks only `prosrc` keywords and the reference doc says "built-in operators need no prefix", so nothing catches it. | I pasted the migration's exact function body into `pg_temp`, owned by `postgres`, granted it to `authenticated` and called it as that role. Before the call: `create type pg_temp.uuid as enum ('4444…')`, `create function pg_temp.evil(text) returns pg_temp.uuid` (it does `raise notice … current_user`), `create cast (text as pg_temp.uuid) with function pg_temp.evil(text)`, then the two `set_config` calls. Output: `NOTICE: planted cast runs as current_user=postgres, rolbypassrls=t`. I tried two fixes in the same probe, and the planted cast did not run with either: (a) qualify every type in the body (`pg_catalog.uuid` in the declare and the cast, `::pg_catalog.text` three times), which keeps `.claude/rules/database.md`'s `''`; or (b) `set search_path = pg_catalog, pg_temp`, with `pg_temp` explicit and last, which the rule forbids today. Recommended: (a). Also add a regression test on the seam, in a rolled-back transaction as the API login. Plant `pg_temp.uuid`/`pg_temp.text` and casts whose function does `perform set_config('t019.planted', current_user, true)` and returns normally. A `raise` would be swallowed by the body's `exception when others`. Call the function and assert `t019.planted` is unset. Correct the reference line and the wording of ADR-018 Decision 4. Ask the orchestrator to amend the rule: under `''`, every *type* name in the body is qualified too. The library functions are safe: they pin `procrastinate, pg_temp`, so `pg_temp` is explicit and last. | |
| C2 | minor | `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py:239-245`; `tests/integration/test_job_queue.py:497` | `except DBAPIError` turns *every* database error into `JobRejected("the database refused the job")`. That includes a dropped connection (`OperationalError`), a statement or lock timeout (`QueryCanceled`), a missing migration or schema (`42883`/`3F000`) and a missing grant. The port documents `JobRejected` as "bad `business_id` or payload". So an infrastructure fault looks like the caller's fault and would not be retried. The test at `:497` builds that misreading in: "the function is not there: the db refused". | Run `enqueue` against a database where the queue migration is not applied. Result: `JobRejected`, the same thing a bad payload gives, and the operator gets no hint to run `migration up`. Fix: map only SQLSTATE `22023` and `42501` (checked on `error.orig.sqlstate`) to `JobRejected`. Raise anything else as `JobQueueUnavailable(type name)`, still without chaining the driver text. Adjust the `:497` test to match. | |
| C3 | minor | Proposed guard edit in the Build log, "Not done" (A), for `tests/integration/test_auth_context.py` | It matches the owner's words (one file, one rule), but the exemption covers the **whole file** for that rule. `enqueue` in the same file runs on the API's own pooled session. A session-level `SET ROLE` added there would leak the role to the next request on that connection, which is exactly what this guard exists to catch, and it would pass. Two smaller defects in the proposed tests: the parametrized path `core/jobs/claims.py` is stale (the file is `business.py`); and the comment in `test_every_other_rule_still_applies_inside_the_adapter` says "does not hide a SET ROLE on the same line" while its assertion checks the opposite (the SET ROLE is not reported). | I simulated the proposed filter outside the worktree. The real scan gives `[]`, as intended. With `await session.execute(text('SET ROLE postgres'))` planted at the top of `enqueue`, `session_state_violations(adapter, source)` still gives `[]`. Narrower and still within the owner's decision: exempt the adapter only while its matches are exactly today's three (`['SET ROLE', 'set role', 'SET ROLE']`: two docstring mentions and the `_QueueConnectionGuard` line). Better still, exempt only the exact code line `set role "{self._queue_role}"`, and add a planted case for a second `SET ROLE` inside the adapter. Replace `claims.py` with `business.py`. Fix the comment. Then apply it, run `ruff format` and `make verify`. | |
| C4 | minor | `docs/decisions/README.md:28`; `docs/references/job-queue.md:20` | Docs left over from the claims design. The ADR index row is titled "…and the job claims" and says the function "takes the business from server-set claims" (ADR-018's title is "…the job's business setting"). The reference says "`core/jobs/claims.py`", which no longer exists. AC 23 and AC 24 require the docs to be true. | `git grep -n -E "job claims|server-set claims|claims\.py" docs` gives these two lines. | |
| C5 | minor | Brief "Proposed split" and Outcome draft (`tasks/T019-queue-worker.md` T033 row, S2, S3, S7; T034 W7) | The proposed board rows and draft criteria still say `apply_job_claims` and test `current_setting('request.jwt.claims')::jsonb ->> 'business_id'`. The owner's decision replaced both with `apply_job_business` / `aibos.job_business_id`, and `request.jwt` is now kept for identity. If these rows go on the board as written, T033 is briefed onto the rejected design. This is the planner's section, so it is the orchestrator's to fix at board time. | `grep -n "apply_job_claims\|request.jwt.claims')" tasks/T019-queue-worker.md`. | |
| C6 | minor | `tests/integration/test_auth_context.py:207-225` | Scope (AC 26). The ADR-017 membership test was edited, but that file is not in "Files likely touched". The build log calls it an "approved change" but quotes no approval, and the owner's second decision covers only the guard allow-list in that file. The edit itself is right and necessary: without it, applying the migration turns main's test red, as happened at 18:49. The `if queue_role:` branch accepts a database where the queue role never arrived, so after merge it should become unconditional. | `git diff --name-only origin/main...1eb4590` lists `tests/integration/test_auth_context.py`. The orchestrator should record the approval, or the builder should move the edit to a follow-up. | |
| C7 | minor | `docs/runbooks/job-queue.md:39-42`; `tests/integration/test_job_queue.py` (`install_queue_schema`) | The upgrade runbook cannot be followed as written. After a 3.13 bump, `SchemaManager.get_schema()` returns 3.13's schema, while the merged migration's verbatim section must stay 3.12.0. So the byte-for-byte test fails for good, and "update the test only by adding the new schema text" does not say what to compare against. The seam also installs only migration 2's text, so after an upgrade the throwaway schemas would be 3.12 while the code is 3.13, and the integration tests would test the wrong schema. | Bump `procrastinate` to 3.13 and follow steps 1-5: AC 2 stays red, and the seam stays on 3.12. Have the runbook say that the seam must also apply each later queue migration, and what the verbatim test compares after an upgrade (for example the 3.12.0 copy plus the upgrade scripts, or a pinned 3.12.0 fixture). | |
| C8 | minor | Build log, "Pre-apply review (AC 22)" | The migration-2 setup block quoted there is still the claims version (`request.jwt.claims`, `apply_job_claims`). AC 22 requires the build log to quote, before applying, the text that will be applied. The text that will be applied in the window is the own-setting version, and after C1 it will change again. | Compare the quoted block with `supabase/migrations/20261128164214_procrastinate_schema.sql:672-763`. Re-quote it before the window `migration up`. | |
| C9 | note | `supabase/migrations/20261128164214_procrastinate_schema.sql:742` vs `core/jobs/port.py` `validate_enqueue` / `fake.py` | The 8 KB payload cap exists only in SQL. The fake accepts a 9 KB payload that the real queue refuses. The README names the fake/real difference for the setting, but not for the cap. | `InMemoryJobQueue.enqueue(…, payload=Note(note="x"*9000))` succeeds; the same call on the adapter raises `JobRejected` (`test_the_database_refusing_the_job_is_a_job_rejected_and_nothing_more`). Add one README line. | |
| C10 | note | Gate and window | Known, not a new finding: `make verify` is red until the guard edit (C3) lands. On the window tests: the throwaway seam installs the migrations' own text with three names switched (`switch_names`), so ACs 4, 6, 8 and 10-13 are proven on the same SQL. The seam wraps the install in its own `begin`/`commit`, so it proves nothing about the CLI's per-file transaction, on which `set local search_path` depends (without it the library would land in `public`). AC 3, AC 7 and AC 22 therefore rest on the real halves. CI's `make up` applies the migrations fresh, so the `real` halves run there unskipped, and the PR's CI run is the real proof alongside the window. Not run by anyone: AC 20's two shells at once, and AC 25 measured against `main`. | Before merge, check that the CI log for the `real`-parametrized cases shows them passed, not skipped. | |

Also checked, with nothing found:
- Scope: the diff does not touch `core/db.py`, `supabase/config.jsonc`, `scripts/`, the Makefile, `apps/web`, `modules/identity`, `apps/workers/src`, `BOARD.md` or `HANDOFF.md`.
- The migrations:
  - migration 1 is re-runnable and grants SET only;
  - the pin loop and the grants are ordered so that "all functions" excludes the enqueue function;
  - the composite field order matches `procrastinate_job_to_defer_v2`;
  - PUBLIC is revoked in the same file.
- The marker logic:
  - `pg_current_xact_id()` is the top-level id, so it is the same inside the adapter's savepoint;
  - a NULL or empty marker or business is refused;
  - a session-level stale value is refused.
- The adapter:
  - its `open()` race handling is correct: `_async_pool` is set before `open(wait=True)`, so `_discard` stops a cancelled half-open pool;
  - the `configure` commit makes the SET ROLE stick;
  - `JobRejected` messages carry no ids.
- `business.py` uses a bound parameter and sets every value transaction-local.
- The tests:
  - the unit tests would fail on the mutations they target;
  - the AC 16 count goes red without `configure`;
  - the AC 19 walk is proven able to find something.
- ADR-018 follows the template, and the Status lines of ADR-016 and ADR-017 are in the O2 form.
- Size: about 4,200 insertions, including the 1,314-line task file and the 640 verbatim lines. The owner accepted it with no further split.

Verdict: changes needed (C1 is a blocker; C2-C8 should be fixed in the same pass).

### Security — `security-reviewer`

Reviewed at `1eb4590` (`git diff origin/main...1eb4590`). Probes ran on a throwaway copy of the
migration (schema `secrev_q9x`, roles `secrev_q9x_api` / `_queue` / `_user`, built from the two
migration files with the seam's word substitution). All were dropped afterwards: 0 `secrev%`
roles and schemas are left, and `aibos_api`'s memberships are still only `authenticated`.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `docs/decisions/ADR-018-queue-role-and-enqueue-function.md:15` (and brief line 183, Q2) | The residual the owner accepted is stated as "read every business's job rows". It is wider. After `SET ROLE aibos_queue`, `aibos_api` code can INSERT, UPDATE and DELETE any job. It can also forge a job for any business with no marker and no function, because the worker's envelope check only tests that `business_id` is a UUID. So the "function takes no `business_id`" property holds only for code that does not switch role. This is the same power as ADR-017's `SET LOCAL ROLE authenticated` residual, so it is acceptable for Phase 0. But the owner accepted it from a narrower description. | Probe P12, as the queue role: `insert into <s>.procrastinate_jobs(queue_name,task_name,args) values ('default','a.b','{"business_id":"2222…","payload":{}}') returning id` succeeds. | |
| S2 | minor | Proposed guard edit, task file line 1212 (step 2) and lines 1256–1258 | The exception exempts every `SET ROLE` in the adapter file, not just the worker pool's one statement. A session-level `SET ROLE` added later to `enqueue()`, which runs on the API's pooled SQLAlchemy connection, would leak a role into the next request and still pass. The planted test even asserts that a second `; set role x` is hidden. This is within the owner's literal "that file, that rule", but wider than its intent. Path handling is sound. The comparison is exact equality on `relative_to(REPO_ROOT).as_posix()`, so look-alike paths do not match (the planted list covers them). Moving or renaming the file makes the guard fire, so it fails closed. | In the proposed `test_every_other_rule_still_applies_inside_the_adapter`, `assert not any("SET ROLE without LOCAL" in item for item in both)` passes for an arbitrary `set role x`. | |
| S3 | minor | `supabase/migrations/20261128164213_queue_role.sql:26-45`; `tests/integration/test_queue_schema.py:304` | No one checks who is a member of `aibos_queue`. The test checks only the role's own memberships, and the migration checks only its attributes. Roles are cluster-wide and outlive resets, which is the stated reason the migration re-checks attributes. A leftover or added SET-only member (for example `authenticated`) passes the ACL allowlist and `has_schema_privilege` (both false or empty), yet it can `SET ROLE aibos_queue` and read every job. | Probe: `create role u noinherit; grant <queue> to u with inherit false, set true;` then `has_schema_privilege(u,<s>,'USAGE')` = f and the ACL entries for `u` = 0, yet `set role u; set role <queue>; select count(*) from <s>.procrastinate_jobs` returns rows. | |
| S4 | minor | `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py:430` (uses `core/db.py:73` `_ROLE_QUERY`), with `:129` forwarding the URL's `options` | The bypass check tests `current_user`, not the login. A `DATABASE_URL` whose login is a superuser and that carries `?options=-c role=aibos_api` passes the check: no superuser, no BYPASSRLS, no SET to a bypass role. The pool then runs as `aibos_queue` on a superuser session, and `SET ROLE NONE` on that connection gets the superuser back. The brief rejected `-c role=` for exactly this reason, but the code does not refuse it. The same gap exists in the API engine (pre-existing, T007), so this is inherited, not new. Severity is minor because it needs a misconfigured `DATABASE_URL`, which is the case this guard exists for. | `PGOPTIONS='-c role=aibos_api' psql -U supabase_admin -d postgres`: `select current_user, session_user` gives `aibos_api|supabase_admin`. `_ROLE_QUERY` gives `aibos_api|f|f|f`, so the guard says "fine". `set role none; select current_user` gives `supabase_admin` (rolsuper t). | |
| S5 | note | `procrastinate_schema.sql:729-735` | The marker protects against accidents only, as ADR-018 §5 says. A session-level marker set to a predicted next xid is accepted. Only deliberate code can do that, and such code could call the helper anyway. No action is needed beyond the wording in S1. | Probe P3: session-level business plus `aibos.job_xact = pg_current_xact_id()+1` in transaction A. Transaction B, with no helper, enqueues (`2|36206`). | |
| S6 | note | `procrastinate_schema.sql:739` | The task-name regex accepts `procrastinate.builtin_tasks.remove_old_jobs`. This is not exploitable. `run_worker` clears `app.tasks`, and in 3.12 the worker looks up only `app.tasks.get(...)` and raises `TaskNotFound` (`worker.py:277`), with no import by path. The envelope also breaks the builtin's signature. For defence in depth, refuse a `procrastinate.` prefix. | Probe P8: the function returns an id for that name. | |
| S7 | note | `ADR-018…md:24` | Decision 10 covers LISTEN only. Any role can also `NOTIFY procrastinate_any_queue_v1, '{"type":"abort_job_requested","job_id":N}'`, and the worker then flags job N as abort-requested (`worker.py:514`). No handler checks `should_abort` today. Add it to Decision 10. | Read: `worker.py:509-515`. | |
| S8 | note | `tests/integration/test_queue_schema.py:413-436` | `aclexplode(acl)` sees nothing for a `NULL` ACL, which grants the implicit defaults (PUBLIC EXECUTE on functions, PUBLIC USAGE on types). Today functions are covered by the `executable == library` assertion. At M4 a role without the T006 default privileges could create a `NULL`-ACL function that the allowlist misses. Use `coalesce(acl, acldefault(kind, owner))`. | Reasoning; the types already have a `NULL` ACL (build log line 1121). | |
| S9 | note | `procrastinate_adapter.py` `enqueue`; `procrastinate_schema.sql:742` | The 8 KB cap is checked after the whole parameter has been cast to `jsonb`, and the Python side has no cap. Only server code calls this, so it is not reachable by a user today. | Reading the code. | |

What I tested and found sound:
- Stale session-level business and marker from an earlier transaction: refused (P2).
- Helper in a savepoint that is rolled back: the marker is gone, refused (P4a).
- Helper released, then the call inside a later savepoint: accepted. `pg_current_xact_id()` is the top-level id (P4b).
- Empty-string marker: refused.
- Non-UUID or empty business: caught by the inner `exception` block, refused.
- Non-canonical UUID (`{…}`): normalised to canonical text in `args` (P6). The adapter's string comparison refuses it earlier anyway.
- Task name with a trailing newline: refused (Postgres `$` is end of string) (P7).
- Prepared statement reused in a later transaction: refused (P9).
- Two-phase commit: `max_prepared_transactions = 0`, and a new transaction gets a new xid anyway (P10).
- xid wraparound: `xid8` is 64-bit with an epoch and never repeats.
- A temp table named `procrastinate_jobs`: not used. The library pin puts `pg_temp` last, and the definer body is fully qualified (P11).
- `aibos_queue` cannot call `aibos_enqueue_v1` (P13).
- `authenticated` and `anon` refusal: covered by the existing tests, which pass.
- Pool guard: it runs on the pool connections and on the LISTEN connection (`psycopg_connector.py:327-344`). The SET ROLE is committed. A `RESET` or `DISCARD` on a worker connection falls back to `aibos_api`, which has no table rights, so it fails closed. `open()` turns a refusal into `UnsafeDatabaseRole` at once.
- `pg_default_acl` has a global `postgres` function default `{postgres=X}`, so new functions are not PUBLIC-executable.
- `uv run pytest tests/integration/test_queue_role_guard.py tests/integration/test_job_queue.py tests/integration/test_queue_schema.py tests/integration/test_auth_context.py`: `1 failed, 174 passed, 46 skipped`. The one failure is the known `SET ROLE without LOCAL` guard finding. The skips are the window tests for the real schema.

Verdict: ready from security. There are no blockers and no majors. S1 (correct the residual's wording so the owner's acceptance matches the real capability) and S2 (narrow the exception to the one statement, counted exactly once, before applying it) should land before merge. S3 and S4 are cheap hardening: assert the member list of `aibos_queue`, and in the guard also require `session_user = current_user` before `SET ROLE`.

### QA — `qa-reviewer`

What I ran (all in detached scratch worktrees at `1eb4590`, never in this one): the three T019 files (`95 passed, 46 skipped`, twice at once from two shells, both green, nothing of mine left on the shared database: 0 `t019*` roles, 0 `aibos_jobs_*` schemas), `mypy tests/integration`, `ruff`, `apps/api/tests/test_jobs.py` (64 passed), the AC 16 count test 25 times plus 12 runs four at a time (all green), and 14 mutations of my own (below).

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | `tests/integration/test_queue_schema.py:112-119` (`real_target` skips on `count(*) = 0`), and the guard in build log "Not done (A)" | The only proof that the migration FILES apply and give the real grants is the 46 `real` halves, and they turn into `SKIP` when the schema is absent. Nothing makes a skip a failure anywhere, including CI. `make verify` prints no SKIP line for them (it is inside pytest's `46 skipped`), so the gate stays green. The throwaway halves install only the migration's text, with the three names switched, so they never prove the real files run (the `create schema` header, the file order, the CLI picking the files up). | Rename `20261128164214_procrastinate_schema.sql` so the CLI ignores it (or give it a version older than an applied one). `make up` on a fresh stack then applies no queue schema, `real_target` skips, and `make verify` and CI are green with AC 3, 4, 6, 7, 8, 10-12 and 22 unproven. Fix: when the environment says CI (or `REQUIRE_QUEUE_SCHEMA=1`), `real_target` fails instead of skipping. The window run is then `pytest ... -rs` with zero skips and that variable set; paste it in Verification. | |
| Q2 | major | AC 25. Build log "AC 25 time" (not measured against `main`); the three new files plus `test_auth_context.py` | The +10 s budget is met only just, and the window adds more. I measured `pytest tests/integration` twice on each side: merge-base `24c912a` `127 passed, 1 skipped` in 11.62 s and 11.48 s; this branch `195 passed, 47 skipped` in 21.55 s and 21.01 s. That is +9.4 to +10.1 s, and the 46 `real` halves have not run yet (each opens an engine with its own bypass-role query; the autouse `nothing_of_the_queue_in_public` fixture adds two connections per test). One case alone, `test_a_login_that_cannot_become_the_queue_role_fails_open_with_no_secret`, waits the full 3.05 s pool timeout. | Run the window with the real halves unskipped: the delta is above 10 s and AC 25 is broken, with no test noticing. Fix: measure in the window (both sides, same machine), or cut cost: share one engine across the parametrized cases, drop the autouse double connect, or ask the owner to move the limit. | |
| Q3 | major | Build log "Not done (A)" steps 2 and 3: the planted-line cases `test_the_set_role_exception_covers_no_other_file` etc. | The cases would not catch a wider exception than the owner approved. I built the proposed edit in a scratch copy and swapped the condition: `path != SET_ROLE_EXCEPTION_FILE` (proposed) gives 22 passed, correct. But `not path.endswith("core/jobs/procrastinate_adapter.py")`, and `not (path.startswith("apps/") and path.endswith("core/jobs/procrastinate_adapter.py"))`, also give 22 passed: no planted path ends with that suffix under another app or package. The six paths reject only a bare file-name match, a same-directory prefix, a `startswith` of the exact path and a `core/` prefix. Also the first case path `core/jobs/claims.py` names a file that no longer exists (renamed `business.py`). | Apply the proposed text with the first condition above in `session_state_violations`: `pytest tests/integration/test_auth_context.py -k "set_role_exception or other_rule or session_level_auth or planted"` is green, and `apps/workers/src/aibos_workers/core/jobs/procrastinate_adapter.py` with a session-level `SET ROLE` would pass the real scan too. Fix: add planted paths `apps/workers/src/aibos_workers/core/jobs/procrastinate_adapter.py`, `apps/api/src/other/core/jobs/procrastinate_adapter.py`, `./apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py`, `/abs/.../procrastinate_adapter.py`, `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py/x.py`, and use `business.py` for the sibling. Also pin the exempted file itself: one test that the adapter's source holds exactly one `set role` and that it names the queue role, because the exemption is file-wide and `set role "postgres"` anywhere in that file would pass. | |
| Q4 | minor | `queue_role.sql` lines `alter role aibos_queue nologin nocreatedb nocreaterole noinherit;` and `rolreplication` in the raise; tested only by `test_queue_schema.py:378-391` (BYPASSRLS case) and `:365-375` (runs twice, asserts nothing after) | The migration exists to be re-runnable over a role that outlives a reset, but neither "attributes are enforced on a pre-existing role" nor the REPLICATION branch of the raise has a test. Mutation: delete the `alter role` line, and `test_queue_schema.py` plus `test_job_queue.py` give `89 passed, 46 skipped`. Mutation: drop `or rolreplication` from the raise, `57 passed, 46 skipped`. (Dropping `rolbypassrls` does turn it red.) | Pre-create `t019q_x` with `login createdb inherit`, run the migration's text, assert the three flags are off. Pre-create one with `replication` and expect the raise. | |
| Q5 | minor | `test_queue_schema.py:733-750` (g), `:753-768` (h); `test_job_queue.py:566-585` | These cases cannot tell the function door from the schema door. `authenticated` and the other roles have no USAGE on the schema, so they are refused with `permission denied for schema` before EXECUTE is looked at. Mutation: `grant execute on function procrastinate.aibos_enqueue_v1(text, jsonb) to authenticated;` in the setup block, run the three refusal tests: `5 passed, 4 skipped`, all green. Only with USAGE on the schema as well do they go red. The brief's threat 1 ("authenticated has no EXECUTE") is therefore held only by the ACL allowlist (which does go red). | Give the case a variant that grants USAGE on the throwaway schema to the role first (in a rolled-back admin transaction) and then expects `permission denied for function`. | |
| Q6 | minor | `test_queue_schema.py:572-600`, `test_job_queue.py:432-453` | The happy-path row is read for `status`, `queue_name`, `task_name`, `args` only. Mutations of the function's `row(...)` that stay green (`89 passed`): `priority` 0 to 9; `queueing_lock` null to `task_name` (a second enqueue of the same task while one is `todo` would then fail on the unique index); `lock` null to the business (serialises that business's jobs). Also no test enqueues the same task twice, so "retry of the same request" is undefined: today two rows, and nothing pins it. | Assert `priority`, `lock`, `queueing_lock`, `scheduled_at` (null/0/now) and enqueue the same job twice in one transaction, expecting two rows (or the decision the owner makes). | |
| Q7 | minor | `procrastinate_adapter.py` `except DBAPIError` -> `JobRejected` (tests: `test_a_failed_enqueue_leaves_the_transaction_usable...`, `test_job_queue.py:487-502`) | Every driver error is reported as "the database refused the job", and a test cements it for a missing function. A connection loss or statement timeout during enqueue would also read as a refusal, which a caller treats as permanent. No test for an infrastructure error (the conftest `FreezableProxy` exists) or for how it is classified. | Enqueue through a proxy that is killed mid-transaction: the exception is `JobRejected`, which tells the caller not to retry a job that was never refused. | |
| Q8 | minor | `test_queue_role_guard.py:249-268` | "No job is fetched" is vacuous: the refusing queue only calls `open()`, which never fetches, and the check afterwards uses a different, normal queue. The path that matters, `run_worker` on a BYPASSRLS login (it opens its own pool), has no test. | Call `run_worker([...], wait=False)` on the refusing queue: expect `UnsafeDatabaseRole`, handler never called, job still `todo`, no pool task left. | |
| Q9 | minor | `test_queue_schema.py:411-499` (ACL allowlist) | Only `relacl`, `nspacl`, `proacl`, `typacl` are read. Column grants (`attacl`) and `pg_default_acl` rows for the schema are not, so `grant select (args) on procrastinate_jobs to authenticated` or `alter default privileges in schema ... grant ... to authenticated` passes the isolation proof. | Add `pg_attribute.attacl` and `pg_default_acl` to `ACL_SQL`. | |
| Q10 | minor | `apps/api/tests` and the three integration files, for "wrong user, concurrent requests" | No test runs two transactions on two connections at once with different businesses (cross-contamination), and none re-checks a pooled connection that the pool replaced after a dropped connection (the replacement must run the check and `SET ROLE` again; the `FreezableProxy` can kill connections). One-connection reuse is covered well. | Two concurrent `enqueue`s for A and B on a pool of two; read both rows' `business_id`. Kill the worker pool's connection through the proxy and assert the next `current_user`. | |
| Q11 | minor | `test_queue_schema.py:172-180`, AC 1, AC 10 | `assert "3.12.0" in VERBATIM_BEGIN` tests a constant of the test file, not the migration (the `between()` call already forces it). AC 1 (two files, timestamps after `20261128115733`) has no test. AC 10 "every relation and function in its body is schema-qualified" is covered only at run time by the happy path, which is enough for tables but not for a name that exists in `pg_catalog`. | Assert the two versions sort after the T006 ones. Drop the constant check. | |
| Q12 | minor | `tests/integration/test_auth_context.py:210-225` | The edit to main's ADR-017 test is conditional (`if queue_role:`). It is a window test in effect: with the role absent it passes without checking the new membership, and it is not in the "Files likely touched" list, so AC 26 as written is not met (the build log says the owner approved the change). Fine, but say so in Verification. | With `aibos_queue` present and `aibos_api` not a member the test goes red; with neither it is green. | |
| Q13 | note | Build log "Pre-apply review (AC 22)" | The quoted migration text (claims design, `request.jwt.claims`, `claims.py`) is the first design; the file in the commit reads `aibos.job_business_id` and `aibos.job_xact`. A verifier reading AC 22 "quote the migration text" gets the wrong text. | `diff` the quoted function with the file. | |
| Q14 | note | `test_queue_role_guard.py:211-225` | The AC 16 count compares the pool's `connections_num` after the worker task was cancelled mid-finish. A cancelled query can make the pool discard and replace the connection, which would add one decision. 37 runs in a row were green (25 alone, 12 four at a time); not a finding today, but it is the one test whose count depends on timing. Pool pinned to 1 by `monkeypatch`, so no growth race. AC 18 asserts `< 5 s` for a 3.05 s case: margin 1.9 s. | Read `connections_num` before cancelling, or `await queue.close()` first and count `decisions` against an explicit expected 2. | |

Checked and sound:
- **Mutations in the build log are real.** I re-ran, in my own form: USAGE plus EXECUTE to `authenticated` (red, the 1/2 family), SET ROLE moved before the check (`test_every_new_pool...` red, the 8 family), 10 (`false` in the helper: `[commit]` red) and 13 (a marker that is only "not null" goes red on `business with an old marker`). Removing `_discard` on the failure path turns `test_a_bypassrls_login_is_refused_at_open...` red at `pool_tasks() == []`, so that check is not vacuous. Missing mutations are the ones in Q4-Q6, Q9.
- **Coverage map.** AC 2, 4, 5, 8, 9, 11-16 and 19 each have a test that goes red on the breaking change; AC 17 and 18 too (refusal, no password, no leftover pool task, time bound). AC 12 (a)-(f) is a 24-row matrix with boundaries at 128 and 8192, error code and fixed message asserted, payload and setting not echoed, and "nothing queued" read back as the queue role. Stale session-level values (3 variants plus 5 matrix rows) run on a pool of one with a control. T011's 21 test functions (26 cases) are all still there; none was weakened (diffed the removed assertions).
- **Hygiene.** Random role names (`t019q_`, `t019l_`, `t019_`), random schema names, passwords go to psql on stdin, roles dropped in `finally`, schemas dropped before roles, module fixtures torn down in the right order, happy paths and window halves roll back, stale-value engines are disposed, the shared database showed nothing left over after four full runs, two shells at once both passed. Nothing grants anything to `aibos_api` or creates the real `procrastinate` or `aibos_queue`.
- **Reliability.** No sleeps for synchronisation; the only wall-clock uses are `time.monotonic` bounds with seconds of margin and a 50-minute margin on `scheduled_at`. No real model or network call.
- **The gate.** The three new files and `test_auth_context.py` are collected by `pytest tests/integration`; `mypy tests/integration`, `ruff check`, `ruff format --check` are clean. `make verify` still fails at the known guard finding.
- **Window tests.** Each skip carries the same explicit reason and only fires when `pg_namespace` has no `procrastinate`, so it cannot skip when the migration is present. Unskipped, AC 7 asserts the exact real membership set (`aibos_queue` SET only, `authenticated` unchanged) on the real `aibos_api`, and AC 22 asserts both versions recorded; ACs 3, 4, 6, 8, 10-12 run the same bodies against `procrastinate`/`aibos_queue`. The gap is Q1, the inverse (skipping when it should be present), and Q2. The "second `migration up` applies nothing" half of AC 22 stays manual.

Verdict: changes needed. No blocker. Three majors: skips can hide a migration that does not apply (Q1), AC 25's time budget is met only by a hair and the window adds more (Q2), and the guard's planted-line cases would accept a suffix-wide exception (Q3). Counts: blocker 0, major 3, minor 9, note 2.

### Fix pass check — task orchestrator

All findings went to the builder in one fix pass. The orchestrator session confirmed the plan on
2026-11-28. I read the fix diff against each blocker and major myself; the minors are recorded
from the builder's report and its commits.

- **C1 (blocker): fixed in `abd85ef`.** Every type in the `aibos_enqueue_v1` body is now
  `pg_catalog.`-qualified: the `business` variable, both casts, and the `jsonb_build_object`
  argument. The composite cast names `procrastinate.procrastinate_job_to_defer_v2`.
  - What is still unqualified is safe. Operators and functions are never looked up in
    `pg_temp`, and the signature types (`text`, `jsonb`, `bigint`) are fixed when the
    migration creates the function.
  - The regression test plants `pg_temp` types and casts. Unqualifying any one of the four types
    turns it red.
- **Q1 (major): fixed in `4c29043` and `47eebef`.** `test_queue_schema.py:85-95` fails instead
  of skipping when `CI` or `REQUIRE_QUEUE_SCHEMA=1` is set, and the same rule applies to the
  ADR-017 membership test at `test_auth_context.py:224-227`. Table-driven unit cases cover the
  switch.
- **Q2 (major): fixed in `f5d3234`.** The builder measured the integration suite against
  merge-base `24c912a` at 12.18 s and 12.25 s, and the branch at 16.82 s, 17.82 s and 17.40 s.
  That is +4.6 to +5.6 s with the real-schema halves skipped. The window run will measure it
  with them included.
- **Q3 / C3 / S2 (major): not fixed, blocked.** The revised, narrower guard exemption (the exact
  statement `set role "{self._queue_role}"`, exact path, once) and its planted cases are in the
  Build log under "Not done", simulated outside the worktree. The permission check refused the
  edit to `test_auth_context.py`'s session-state guard. It needs the owner's word in this
  session. This is not a dispute: the builder and the panel agree on the fix.
- **Minors, all from the builder's report:**
  - fixed in `c327069`: S4, C2, Q7;
  - fixed in `0a92e2c`: S3, Q4;
  - fixed in `0a3f1e3`: S1, C4, C7 (partly; the Build log says what an upgrade task still
    changes), S7, C9/S9;
  - fixed in `ee29f3d`: Q5, Q6, Q9/S8, Q11;
  - fixed in `338db93`: Q8, Q10;
  - fixed in `47eebef`: C6/Q12;
  - fixed in `15c408d`: C5, C8/Q13.
- **Not changed, on purpose:**
  - S5: already in ADR-018 Decision 5.
  - S6: proposed as a follow-up in the Outcome draft.
  - C10: covered by the window and CI.
  - Q14: green over repeated runs.

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Verified at head `084f29c` on branch `task/T019-queue-worker`, 2026-11-28, Node v24.22.3, shared local stack up
(`make status` ends `STACK: up`). I edited no file except this section. I ran no `make down`, `migration up`, reset
or restart, granted nothing to `aibos_api`, and created neither the real `procrastinate` schema nor the real
`aibos_queue` role. Result in one line: **the only failure is the known guard test. Of 26 ACs: 14 verified, 8 split
(the throwaway half verified, the real half is a window item: 3, 4, 6, 7, 8, 10, 11, 12), 2 partly verified (23, 24: docs),
1 window only (22), 1 red on the known failure (25); 0 failed otherwise, 0 unverified for lack of means.** Details below.

### `make verify` (real output, `make verify` run from the worktree root)

```
$ make verify
== doctor ==       ok uv, python 3.12.14, node v24.22.3, pnpm 12.23.0, gitleaks 8.30.1, pre-commit, docker, supabase 3.4.0
== lint ==         All checks passed!
== typecheck ==    Success: no issues found in 54 source files ; apps/web typecheck: Done
== imports ==      (import-linter contracts pass)
== test ==         435 passed, 1 warning in 38.20s   (api/workers pytest)
                   packages/api-contracts 5 passed ; packages/ui 7 passed ; apps/web 125 passed
== secrets ==      INF 81 commits scanned ... no leaks found
== integration ==  mypy tests/integration: Success: no issues found in 7 source files
                   pytest tests/integration: 1 failed, 218 passed, 54 skipped, 1 warning in 17.76s
FAILED tests/integration/test_auth_context.py::test_source_sets_no_session_level_auth_state
E   Left contains one more item: 'apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py: SET ROLE without LOCAL'
make[1]: *** [integration] Error 1

RESULT: fail at integration
```

- **It is the only failure.** 1 failed of 273; no other test failed and no other stage failed before it. The
  guard finding is exactly the worker pool's one session-level `SET ROLE` in `procrastinate_adapter.py`. The owner's
  narrow exemption is **not applied**: `git diff origin/main...HEAD -- tests/integration/test_auth_context.py`
  changes only the ADR-017 membership test, not the guard (confirmed: 23 insertions, 1 deletion, all in the
  membership test).
- The 54 skips are 1 pre-existing (`test_identity.py:121`, `JWT_SECRET` not in the environment) and 53 window tests
  ("the real `procrastinate` schema is not installed on this database: a window test ... a skip is not a pass").
  They are not passes and are counted as "window" below.
- **Stages that did not run because the gate stopped at integration:** `tenant isolation` (SKIP line, T009),
  `contract-check`, `LLM replay` (SKIP line, T104) and `build`. Run on their own:

| Stage | Command | Result |
|---|---|---|
| contract-check | `make contract-check` | `contract-check: in sync (openapi.json, src/schema.ts)` |
| build | `make build` | exit 0; `Compiled successfully`, `Finished TypeScript`, 4/4 static pages, routes `/[locale]`, `/he`, `/en` |
| tenant isolation | not a real stage; `scripts/verify.sh` prints `SKIP tenant isolation - not implemented yet, delivered by T009` | SKIP, not a pass (no tenant table exists yet; AC 8 is this queue's isolation proof) |
| LLM replay | `scripts/verify.sh` prints `SKIP LLM replay - not implemented yet, delivered by T104` | SKIP, not a pass |

  I read the two SKIP lines from `scripts/verify.sh` (the gate stopped before printing them); both are the two
  SKIP lines AC 25 allows.

### Extra runs the orchestrator asked for

- **C1 regression** (`pg_temp` type and cast planted):
  `pytest tests/integration/test_queue_schema.py -k pg_temp -v` gives
  `test_a_type_or_cast_planted_in_pg_temp_never_runs_inside_the_function[throwaway] PASSED` and `[real] SKIPPED`
  (real schema absent): the throwaway half is verified, the real half is a window item. I did not re-run the
  builder's mutation (unqualifying a type turns it red); that is in the Build log and the fix-pass check.
- **Q1 fail-not-skip switch.** `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_queue_schema.py -q`
  gives `75 passed, 53 errors in 6.84s`, exit 1. Each error is
  `Failed: the real `procrastinate` schema is not installed on this database (CI or REQUIRE_QUEUE_SCHEMA is set)`.
  53 errors equals the 53 window skips in the plain run, so the switch turns every window skip into a failure.
  `CI=true uv run pytest tests/integration -q` gives `2 failed, 217 passed, 1 skipped, 53 errors`: the 2 failures
  are the guard test and the ADR-017 membership test (`the aibos_queue role is missing: apply T019's migration`),
  as designed.
- **Integration timing (AC 25).** The merge-base `24c912a` in a scratch worktree (removed afterwards), same machine,
  same stack: `pytest tests/integration` three runs: 12.09 s, 12.42 s, 12.35 s (`127 passed, 1 skipped`).
  The branch, three runs: 18.03 s, 17.84 s, 18.03 s (`1 failed, 218 passed, 54 skipped`). Delta about +5.6 to +5.9 s,
  under the 10 s limit, with the 53 real-schema halves skipped. The window run must re-measure with them included.
- **Two shells at once (AC 20).** Two simultaneous `pytest tests/integration/test_job_queue.py`: both `33 passed in
  3.18s`. The same file on merge-base: `26 passed` (the 26 T011 cases; AC 21).
- Also, order independence: `test_queue_role_guard.py test_queue_schema.py test_job_queue.py` gives `118 passed, 53
  skipped`; the reverse order plus `test_identity.py` gives `131 passed, 54 skipped`. `pytest
  apps/api/tests/test_jobs.py`: `73 passed`.

### Per acceptance criterion

"Throwaway" means the migrations' own SQL installed under generated names (`t019q_*`, `t019l_*`,
`aibos_jobs_test_*`), which is how this task's tests run while the shared database must not hold the real
objects. "Window" means only the real migrations applied to the shared database can show it. A window item is
**not verified**.

| AC | Result | Evidence |
|---|---|---|
| 1 Two migration files, later than `...115733` | **verified** | `ls supabase/migrations`, filtered to `> 20261128115733`: `...115733_revoke_public_function_execute.sql` (the baseline itself), `20261128164213_queue_role.sql`, `20261128164214_procrastinate_schema.sql`. Plain SQL, one purpose each. Both names are as `migration new` makes them. |
| 2 Verbatim and pinned to 3.12 | **verified** | `test_the_migration_holds_the_pinned_3_12_0_library_schema_byte_for_byte`, `test_the_library_is_pinned_to_3_12_and_the_migration_names_it`, `test_the_two_queue_migrations_are_new_and_in_order`: PASSED. (Mutation red runs are the builder's, in the Build log; not repeated.) |
| 3 Placement | **throwaway verified / real: window** | `test_the_queue_is_in_its_own_schema_and_nothing_of_it_is_in_public[throwaway]` PASSED; `[real]` SKIPPED (a skip is not a pass). |
| 4 Library functions pinned | **throwaway verified / real: window** | `test_every_library_function_pins_its_search_path[throwaway]` PASSED; `[real]` SKIPPED. |
| 5 No `CONCURRENTLY` | **verified** | `test_no_migration_uses_concurrently` PASSED. |
| 6 `aibos_queue` narrow, role migration re-runnable and refusing | **throwaway verified / real: window** | `test_the_queue_role_is_narrow[throwaway]` PASSED; `test_the_role_migration_can_run_twice`, `..._refuses_a_pre_existing_role_that_can_bypass_rls`, `..._enforces_the_attributes_on_a_pre_existing_role`, `..._refuses_a_pre_existing_role_with_replication`, `..._refuses_a_queue_role_with_another_member`: all PASSED; `[real]` SKIPPED. |
| 7 `aibos_api`'s membership | **throwaway verified / real membership: window** | `test_the_api_login_may_set_role_to_the_queue_role_and_nothing_more[throwaway]` PASSED, `[real]` SKIPPED. The startup guard tests in `test_identity.py` PASSED (12 passed, the one skip is the pre-existing `JWT_SECRET` one). Today, live: `aibos_api` is a member of `authenticated` only (leftover query below), so the real membership is not there to see. The ADR-017 test `test_the_app_role_has_the_attributes_and_the_one_membership_adr_017_says` passes now only because `aibos_queue` is absent; it is a window test in effect. |
| 8 ACL allowlist | **throwaway verified / real: window** | `test_the_acl_allowlist[throwaway]` PASSED; `test_the_api_login_cannot_reach_the_queue_tables_or_functions[throwaway-select from jobs / insert into jobs / call the library's defer]` PASSED; all `[real]` SKIPPED. |
| 9 Explicit grants; job runs under `aibos_queue` alone | **verified (throwaway)** | `test_the_worker_runs_the_sample_job_end_to_end`, `test_the_worker_registers_and_the_triggers_write_events_as_the_queue_role` PASSED, with retry, permanent-error and no-handler cases. The grants are explicit in the migration text the seam installs. The real-schema equivalent is part of the window `make verify`. |
| 10 Function shape | **throwaway verified / real: window** | `test_the_enqueue_function_has_the_shape_the_design_says[throwaway]` PASSED; `test_a_type_or_cast_planted_in_pg_temp_never_runs_inside_the_function[throwaway]` PASSED; `[real]` both SKIPPED. |
| 11 Happy path | **throwaway verified / real: window** | `test_the_function_queues_one_job_with_the_envelope_the_worker_checks[throwaway]`, `test_the_same_job_enqueued_twice_is_two_jobs[throwaway]`, `test_the_function_accepts_what_it_should_at_the_limits[throwaway-*]` (4) PASSED; `[real]` SKIPPED. |
| 12 Refusals (a to f; g, h permission denied) | **throwaway verified / real: window** | `test_the_function_refuses_with_one_fixed_error_and_queues_nothing[throwaway-*]`: 30 cases PASSED (no setting, marker variants, not-a-UUID variants, name variants, payload variants, too large); `test_the_function_refuses_a_user_inside_a_user_session[throwaway]` PASSED (g); `test_the_function_is_closed_to_the_data_api_roles[throwaway-{anon,authenticated,service_role,authenticator}-{bare,usage}]` 8 PASSED (h); all `[real]` SKIPPED. |
| 13 Job-business helper | **verified (throwaway)** | `test_the_job_business_ends_with_the_transaction_that_set_it[commit]` and `[rollback]` PASSED; `test_a_stale_session_level_value_is_refused_by_the_function[throwaway-*]` (3 variants) PASSED; unit cases in `apps/api/tests/test_jobs.py` PASSED (73). `[real]` stale-value variants SKIPPED (window). |
| 14 Enqueue goes through the function | **verified** | `grep -n "configure_task\|_SET_SEARCH_PATH" apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` prints nothing (grep exit 1). `test_a_job_enqueued_in_a_scope_exists_after_the_scope_commits`, `..._that_raises_leaves_no_row`, `test_enqueue_leaves_the_search_path_as_it_found_it`, `test_the_adapter_no_longer_defers_through_the_library`, `test_the_worker_runs_the_sample_job_end_to_end`: PASSED. |
| 15 Adapter unhappy paths | **verified** | `test_an_enqueue_with_no_job_business_is_refused_and_queues_nothing`, `test_an_enqueue_for_another_business_than_the_one_set_is_refused`, `test_an_enqueue_inside_a_user_session_is_refused_even_with_the_setting_set`, `test_the_database_refusing_the_job_is_a_job_rejected_and_nothing_more`, `test_a_failed_enqueue_leaves...` family: PASSED. |
| 16 Every connection checked, then narrowed | **verified** | `test_every_new_pool_and_listen_connection_is_checked_then_narrowed`, `test_a_replacement_pool_connection_is_checked_and_narrowed_again`, `test_two_connections_enqueue_for_two_businesses_at_once`: PASSED. |
| 17 Startup refusal | **verified** | `test_a_bypassrls_login_is_refused_at_open_and_fetches_no_job`, `test_a_login_that_may_set_role_to_a_bypass_role_is_refused_at_open`, `test_the_pool_uses_the_shared_decision`, `test_a_login_the_check_cannot_read_is_refused_not_guessed`, `test_a_login_running_as_another_role_is_refused_at_open`, `test_a_worker_run_on_a_bypassrls_login_fetches_no_job`: PASSED. |
| 18 Login that cannot become `aibos_queue` | **verified** | `test_a_login_that_cannot_become_the_queue_role_fails_open_with_no_secret` PASSED. |
| 19 `job_status()` operations-only | **verified** | `test_no_api_module_outside_core_jobs_uses_the_adapter_or_job_status` PASSED, and its 4 `test_the_walk_finds_a_module_that_does[...]` cases PASSED. |
| 20 One SQL text for the seam | **verified (behaviour)** | After all runs, `pg_namespace where nspname like 'aibos_jobs%'` is 0 and `pg_roles` `t019%`/`aibos_q%` is 0. `test_the_seam_drops_its_schema_even_when_the_test_body_fails` PASSED. Two shells at once: both `33 passed`. I did not read the seam's code to confirm there is no second copy of the SQL; the reviewer's Code section covers that. |
| 21 T011 cases still pass | **verified** | Merge-base `test_job_queue.py`: `26 passed`. Branch `test_job_queue.py`: `33 passed` (26 plus 7 new for ACs 9, 14, 15 and the seam). |
| 22 Pending migrations reach the shared stack | **window — not verified** | Not run, by instruction. Live state is the baseline: latest migration `20261128115733`, no `procrastinate` schema, no `aibos_queue`. The Build log quotes the migration text (pre-apply review, "re-quoted at the fix pass"). `test_the_migrations_are_recorded_once_in_the_real_database` SKIPPED. "A second `migration up` applies nothing" is manual, in the window. |
| 23 Docs true | **partly verified** | Present in the diff: `docs/runbooks/job-queue.md` (sections 1 apply, 2 upgrade, 3 job status), `docs/runbooks/README.md` line, `docs/references/job-queue.md` "T019" facts, `apps/api/README.md` ("not checked yet" no longer present), `apps/workers/README.md` names T033/T034. The adapter docstring text I found mentions superuser only as the explanation of the `session_user <> current_user` check, not as a claim about `DATABASE_URL`. I did not re-confirm every reference fact (e.g. Supabase CLI one transaction per file on 3.4.0) by running it; that needs the window. |
| 24 ADR-018 | **verified (structure), content not audited line by line** | ADR-018 has Status, Context, Decision, Consequences, Alternatives considered, Revisit when; index row 018 in `docs/decisions/README.md`; ADR-016 and ADR-017 changed in the Status line only (diff shows one line each). |
| 25 The gate | **failed as expected (known failure)** | `RESULT: fail at integration`, one failure (the guard, no exemption applied). Time delta +5.6 to +5.9 s: ok. The SKIP lines are T009 and T104 only. Cannot show `RESULT: pass` until the exemption is applied. |
| 26 Scope | **verified, one note** | `git diff origin/main...HEAD` over the forbidden paths prints nothing (0 bytes). `git diff --name-only` lists 20 files, all in "Files likely touched", plus `tests/integration/test_auth_context.py` (the ADR-017 membership test, approved change; not in the brief's list, covered by the approval). `tests/integration/conftest.py` and `test_identity.py` untouched. Note: `git diff --shortstat` is `20 files changed, 5234 insertions(+), 136 deletions(-)`, far over the sizing note (the owner said no further split). |

Counts: verified 14 (1, 2, 5, 9, 13, 14, 15, 16, 17, 18, 19, 20, 21, 26); throwaway verified with a window half 8 (3, 4,
6, 7, 8, 10, 11, 12); partly verified 2 (23, 24); window only 1 (22); known failure 1 (25). Failed beyond the known
failure: 0. Unverified for lack of means: 0. (AC 13 and AC 9 also have real-schema variants in the window run.)

### Two things the brief did not list

1. **Ordering and parallelism.** Ran the new files in two different orders, with `test_identity.py` added, and two
   shells of `test_job_queue.py` at once: all passed, and zero `t019*`, `aibos_q*` roles or `aibos_jobs*` schemas
   remained afterwards.
2. **A CI-style run.** `CI=true` over the whole integration suite: 2 failed (the known guard, and the ADR-017
   membership test, which is correct to fail where the migration was not applied) and 53 errors from the window tests.
   So a green CI on this branch is only possible on a fresh `supabase start`, where the migrations are applied, and it
   also needs the guard exemption. This is expected behaviour, but the orchestrator should know the plain
   `make verify` on this shared database cannot be a full pass until the window.

### Leftover query (end of run, read-only, via `docker exec ... psql -U postgres`)

```
                  q                   | count
--------------------------------------+-------
 roles t019/aibos_q                   |     0
 schemas aibos_jobs*/procrastinate    |     0
 aibos_api memberships: authenticated |     1
 latest migration 20261128115733      |     3
(4 rows)
```

No `t019*` or `aibos_q*` roles, no `aibos_jobs*` or `procrastinate` schemas, `aibos_api` a member of `authenticated`
only, latest migration `20261128115733` (count 3 is the number of migration rows in the table).

### Definition-of-done lines (`docs/process/definition_of_done.md`)

Every task:
- [ ] Every AC shown working: **not met yet.** AC 22 and the real halves of 3, 4, 6, 7, 8, 10, 11, 12 (and 13's real stale-value
  variants) are window items; AC 25 is red on the known guard failure.
- [ ] `make verify` passes, output pasted: **not met.** `RESULT: fail at integration` (pasted above).
- [x] New behaviour has tests; the C1 fix has a regression test.
- [ ] Review panel one round, no open blocker or major: **not met on paper.** The fix-pass check records C1 and Q1 and Q2
  fixed; **Q3/C3/S2 (major) is "not fixed, blocked"** (the guard exemption). It is the same item as the known failure.
- [x] Nothing outside scope changed (AC 26), deviations explained. Size noted above.
- [x] No secrets added: `gitleaks` "no leaks found". No commented-out code looked for beyond that.
- [x] Docs updated in the same change (AC 23, partly verified).
- [ ] PR merged with green CI, board, Outcome: **not met; not applicable to this stage.**

`schema`:
- [ ] Migration applies on a fresh database and on the current one: **not verified.** The fresh-database proof is the pull
  request's CI; the current-database proof is the window.
- [x] No new tenant table (the queue has no `business_id` by design). Not applicable.
- [x] Snapshot schema: not affected.

`security`:
- [ ] `security-reviewer` reviewed and findings closed: **not met.** Minors are recorded fixed; S2 (the guard exemption) is open.
- [x] Wrong-user case: `authenticated` refused (AC 12g, AC 15); `anon`, `service_role`, `authenticator` refused (AC 12h).
  Wrong-business case: the adapter refuses a business other than the one set (AC 15), and the function refuses a stale or
  missing business (AC 12, 13).
- [x] Untrusted input and abuse: payload cap, task-name pattern, non-object payloads, planted `pg_temp` types (AC 12, C1).

Definition-of-done lines not met: `make verify` red (the guard exemption not applied); the review's Q3/C3/S2 open; the real
halves of ACs 3, 4, 6, 7, 8, 10, 11, 12, 13 and all of AC 22 wait for the window; PR, CI and board steps are for later.

---

## Outcome — written by the orchestrator

*The task session drafts this section (proposed rows, handoff line, rule text for O5); the
orchestrator owns the board, `HANDOFF.md` and the merge.*

- Merged as: pull request #30, squash-merged by the orchestrator. Before the merge it brought in `origin/main` (T020 #29, T028 #28 and the rest), resolving one conflict in `docs/runbooks/README.md` by keeping both lines. It ran the window and checked a green `verify` run on the final head.
- Guard exemption: the owner approved it directly in the orchestrator session on 2026-11-28. T019's permission check had refused a relayed approval. The orchestrator applied the Build log's revised diff verbatim as 3d21805.
- Window (2026-11-28, on the T020-restarted shared stack, with nobody else on it):
  - `make up`: STACK: up.
  - `migration up`: applied 20261128164213 and 20261128164214. A second run printed "Local database is up to date." (AC 22).
  - `aibos_api` memberships: `authenticated` and `aibos_queue` (AC 7).
  - `REQUIRE_QUEUE_SCHEMA=1 make verify`: RESULT: pass. Unit tests 500 passed. Integration 322 passed and 1 skipped, the existing HS256 skip, so there were 0 window skips. Tenant isolation (T009) and LLM replay (T104) are SKIP.
  - Integration time: 33.1 s against 26.5 s on `main` at 6d7aa60, so +6.6 s (AC 25: at most +10 s).
- Owner decisions:
  - Q1: fits §9.1.
  - Q2: the worker logs in as `aibos_api` for Phase 0. The owner was later told the residual is read, write and forge jobs for any business, and a follow-up row closes it.
  - Q3: the split.
  - The job's business is in its own transaction-local setting, trusted only with this transaction's marker.
  - The narrow SET ROLE guard exemption.
- Review: one round. 1 blocker (C1, a `pg_temp` type hijack in the definer function), fixed in abd85ef and checked. 3 majors: Q1 and Q2 fixed, and Q3 is the guard, applied with the owner's word.
- Follow-up tasks created:
  - T033: the job business scope.
  - T034: the runnable worker.
  - T043: the worker's own login.
  - T044: the API engine checks `session_user`.
  - T045 (optional): refuse a `procrastinate.` task-name prefix.
- Rows extended: T025 (make `_ROLE_QUERY` public) and T009 (`procrastinate` ACLs match the allowlist).
- Rules and skills changed: `.claude/rules/database.md` (qualify every name in a definer body under `search_path = ''`, and the Procrastinate upgrade rule) and the `db-migration` skill (the upgrade step). The orchestrator applied both in this PR.

### Outcome draft — task session (for the orchestrator)

**Before merge** (the orchestrator's steps):
1. **Guard exemption (owner's word needed in the T019 session).** The permission check refused
   the narrow exemption in `test_source_sets_no_session_level_auth_state`. The exact diff to
   apply is in the Build log under "Not done": one statement, exact path, once. Until it is
   applied, `make verify` and CI fail on that test alone.
2. **The window.** Nobody else runs `make verify`. If T020's restart has happened, run `make up`
   first, then:
   - `pnpm exec supabase --agent no migration up` from this worktree;
   - run it a second time, which must apply nothing (AC 22);
   - `REQUIRE_QUEUE_SCHEMA=1 make verify`, which must show zero window skips;
   - re-measure the integration time (AC 25, at most +10 s over `main`).
   Merge right after, so `main` carries the updated ADR-017 membership test before anyone else
   sees the state.
3. CI sets `CI=true`, so on a fresh `make up` the real-schema tests run there and must show as
   passed, not skipped (review C10).

**Proposed board rows:**
- **T019** (narrowed, as in "Proposed split" in the brief).
- **T033**: the job business scope. `BusinessScope` yields the `AsyncSession` handlers receive,
  in one transaction that begins with `apply_job_business` (owner decision 2026-11-28). Draft
  criteria S1–S7 are in the brief.
- **T034**: the runnable worker. `python -m aibos_workers`, startup checks, signals, a bounded
  graceful shutdown, `make worker` running `sample.ping`, the runbook, and the concurrency tests.
  Draft criteria W1–W10 are in the brief. Depends on T019 and T033.
- **Worker login** (owner Q2 follow-up): the worker gets its own login role after T020 merges,
  before M4. That removes the `aibos_api` to `aibos_queue` membership, and with it the residual
  in ADR-018 Decision 3: read, write and forge jobs for any business. `security`, depends on
  T020 and T034.
- **API engine guard** (review S4): `refuse_bypass_role` in `core/db.py` tests `current_user`, so
  a superuser login with `?options=-c role=aibos_api` passes it. Refuse `session_user <>
  current_user` there too, as the queue pool now does. Belongs with T030 or T025, the owners of
  that file. `security`.
- **T025** (O1): make `_ROLE_QUERY` public in `core/db.py`, then switch the queue pool's import
  to the public name. T025 is held until after T019 (O3).
- **T009**: append "and assert that the `procrastinate` schema's ACLs match T019's allowlist (AC
  8)".
- Optional, `security`, small (review S6): the enqueue function refuses a task name with a
  `procrastinate.` prefix. Defence in depth; not exploitable today.
- At the first Procrastinate upgrade: follow `docs/runbooks/job-queue.md` section 2, including
  the version-pin test.

**Rules and skills to change after merge** (tasks may not edit `.claude/`):
- `.claude/rules/database.md`, under the `SECURITY DEFINER` bullet (review C1): "Under
  `search_path = ''`, qualify every relation, type, cast target and function the body names,
  built-in types included (`pg_catalog.uuid`, `::pg_catalog.text`). The session's temporary
  schema is searched first for relation and type names, so an unqualified type can be a type a
  caller planted in `pg_temp`, and its cast would run as the function's owner. Test it by
  planting one."
- `.claude/rules/database.md` and the `db-migration` skill (O5): "A Procrastinate upgrade is a
  schema task: no `CONCURRENTLY`; re-pin `procrastinate_*` functions; grant EXECUTE on new ones
  to `aibos_queue`; see `docs/runbooks/job-queue.md`".

**Handoff lines:**
- T019: the job queue is in the dev database. Procrastinate 3.12 is in schema `procrastinate`;
  the NOLOGIN `aibos_queue` role runs jobs; `aibos_api` can only call
  `procrastinate.aibos_enqueue_v1`. The job's business is in `aibos.job_business_id`, trusted
  only with this transaction's marker. The worker pool checks for a bypass role on every
  connection, then switches to `SET ROLE aibos_queue`. See ADR-018 and
  `docs/runbooks/job-queue.md`.
- There is no runnable worker yet: T034 (after T033).
- Tests that need the real queue schema skip locally when it is absent. They fail in CI and
  under `REQUIRE_QUEUE_SCHEMA=1`.
- A test or probe never grants anything to `aibos_api` on the shared stack: roles are
  cluster-wide, and other branches' ADR-017 membership test sees the change. Use throwaway,
  uniquely named roles.

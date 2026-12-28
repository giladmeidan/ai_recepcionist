---
id: T009
title: Tenant-isolation harness (part A)
group: phase-0
track:
tags: security, schema, security
depends: T008 (done). T019 (done) for the queue allowlist it reuses
touches:
status: done
lane:
branch: task/T009-tenant-isolation
pr: 39
done: 2026-11-29
waits:
spend:
---
# T009 — Tenant-isolation harness: schema self-check, two-tenant isolation matrix, `make verify` stage

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `security` (this brief, Part A). Part B, proposed as T052, is `schema` `security` |
| Depends on | T008 (done). T019 (done) for the queue allowlist it reuses |
| Branch | `task/T009-tenant-isolation` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### This brief proposes a split

The board row asks for six things. Estimated sizes, test code included (this whole task is test
code), not counting lines that only move between files:

| Part | What | Lines (estimate) |
|---|---|---|
| A1 | Schema self-check: catalog inventory, classification, tenant-table rules, function inventory, queue allowlist, role settings | 200 |
| A2 | Mutation cases that prove each self-check rule can fail | 80 |
| A3 | Isolation registry and the two-tenant, four-operation matrix (SQL, through the API's session path) | 130 |
| A4 | Route walk: every route with a path parameter has a wrong-business case | 50 |
| A5 | `tenant isolation` stage in `scripts/verify.sh`, conftest, docs | 60 |
| B1 | Migration that drops `rls_probe`; absence tests; window flag | 50 |
| B2 | T006 auth-context tests moved from `rls_probe.notes` onto `public.businesses` | 150 |
| B3 | Throwaway-database fixture moved into a shared module and hardened (T008 S4: refuse cluster-wide statements before applying; full role snapshot; grantor no longer filtered) | 140 changed, plus about 170 moved |

**Part A is about 520 lines; Part B is about 340, plus the moved lines.** Together they are about
860, against a limit of about 400 (workflow.md, "Sizing and slicing").

**Recommended:**
- **T009 is Part A.** It is the harness, the self-check and the `make verify` stage, and it is
  what the Phase 0 exit criterion needs. It writes **no migration**, so it is `security` only
  and needs no merge window. Its real-database cases run now, because `businesses` and
  `procrastinate` are already applied to the shared database. It may run in parallel with a
  migration task (see Risks).
- **Part B becomes a new row, proposed as T052.** It holds the one migration, the move of the
  T006 tests and the fixture hardening. It depends on T009. Its draft criteria are below
  ("Part B"), so if the orchestrator turns the split down, the builder does both parts from this
  file and the estimate is about 860 lines.
- **If Part A must come down to 400 lines,** move A4 (the route walk, criteria 19 and 20) to
  T052 first.

Until T052 lands, Part A's self-check exempts `rls_probe` by name (criterion 6), with T052 named
as the task that removes the exemption.

### Goal

`make verify` runs a real tenant-isolation stage. That stage fails the build in these cases:
- a table holding a business's data lacks `business_id`, RLS, `FORCE ROW LEVEL SECURITY`, a safe
  owner, the allowed grants or the allowed policies;
- the table has no isolation case;
- any other object in our schemas is unaccounted for. This covers the queue tables, which have no
  `business_id` and are protected by their grants alone;
- for each registered tenant table, user B can read, insert, update or delete business A's rows
  through the API's own database path, or can reach business A through a route by changing an ID.

This serves the Phase 0 exit criterion "the tenant-isolation suite proves user B cannot read or
change business A's rows by changing an ID". It also serves invariants 1 and 2 (overview §6) and
the testing.md rule "the tenant-isolation suite is self-policing".

### Facts this brief relies on (read on the shared database 2026-11-28, read-only)

- Schemas: `public`, `private`, `procrastinate`, `rls_probe` (ours). Supabase's own: `auth`,
  `storage`, `realtime`, `_realtime`, `extensions`, `graphql`, `graphql_public`, `pgbouncer`,
  `vault`, `supabase_functions`, `supabase_migrations`.
- Relations in our schemas:
  - `public.businesses` and `public.business_members` (RLS on, FORCE on, owner `postgres`);
  - `procrastinate.procrastinate_jobs`, `_events`, `_periodic_defers` and `_workers` (no RLS,
    owner `postgres`);
  - `rls_probe.notes` (RLS on, FORCE on).
  - `public.business_members` is the only table anywhere with a `business_id` column.
    `businesses` has `id`.
- `SECURITY DEFINER` functions in our schemas: exactly `private.is_business_member(uuid)` and
  `procrastinate.aibos_enqueue_v1(text, jsonb)`, both with `search_path=""`.
- `pg_db_role_setting` has no row for `aibos_api` or `aibos_queue`.
- `postgres` is a LOGIN role with BYPASSRLS, and it owns every table. See Open question 3.
- `tests/integration/test_job_queue.py` creates schemas `aibos_jobs_test_<32 hex>` on the shared
  database, including a table with `business_id` and no RLS (`t033_writes`). They live as long
  as a test does. See Open question 7.
- `tests/tenant-isolation` contains a hyphen, so it cannot be a Python package. Checked
  2026-11-28 with a throwaway file:
  - a test file there can import `tests.integration.test_queue_schema`;
  - a `conftest.py` there that re-exports fixtures from `tests.integration.conftest` works;
  - `mypy tests/tenant-isolation` runs cleanly next to `tests/integration`.
  - So shared non-test code cannot live in that directory as an importable module. It goes in
    `conftest.py` as fixtures, or is imported from `tests.integration.*`.
- `scripts/verify.sh` runs each stage as a `make` target (`run_stage <target>`). The `Makefile`
  is outside this task's file area this batch. See Open question 2.

### In scope (Part A)

1. **`tests/tenant-isolation/conftest.py`.**
   - It re-exports, without copying, the fixtures the harness needs:
     - `admin_sql`, `anyio_backend`, `settings`, `stack_is_up` and `auth_users` from
       `tests.integration.conftest`;
     - `throwaway_db`, `target`, `factory` and `http` from `tests.integration.test_businesses`.
   - So the harness runs on the same two targets as T008: `throwaway` (a fresh database with
     every migration applied) and `real` (the shared `postgres` database).
   - Users A and B are the two real users from `auth_users`.
2. **The schema self-check** (`tests/tenant-isolation/test_schema_self_check.py`). It reads the
   catalog as `postgres` (`Target.sql`) and turns it into a list of findings. Each finding is a
   plain sentence naming the object and the rule it breaks. The test asserts that the list is
   empty, on both targets.
   - **Our schemas** are every schema except:
     - the system ones: `pg_catalog`, `information_schema`, `pg_toast`, and `pg_temp_*` and
       `pg_toast_temp_*`;
     - a pinned list of Supabase-managed schemas (the eleven above).
   - A schema that is in neither list is a finding ("unknown schema: classify it").
   - **Classification.** Every relation of kind `r`, `p`, `v`, `m` or `f` in our schemas is
     exactly one of the following:
     - **Tenant:** it has a column `business_id`, or it is `public.businesses`. `businesses` is
       named in the code as the tenant root, with key column `id` (ADR-019).
     - **Listed non-tenant, with its guard:**
       - the four `procrastinate` tables, guarded by the queue allowlist (rule Q below);
       - `rls_probe.notes`, "test-only, dropped by T052". Until then it must still have RLS and
         FORCE on, and nothing granted to `anon`, `service_role` or PUBLIC.
     - Anything else is a finding ("unclassified relation").
     - Kinds `p`, `v`, `m` and `f` in our schemas are always a finding ("not supported by the
       harness yet"). A view runs with its owner's rights unless it is `security_invoker`; see
       Open question 6.
     - A table with a `business_id` column in a schema that is not ours is a finding.
   - **Tenant rules**, for every tenant table:
     - **T1.** `relrowsecurity` and `relforcerowsecurity` are both true.
     - **T2.** The owner is exactly `postgres`. No role in `API_REACHABLE` (`aibos_api`,
       `authenticated`, `anon`, `service_role`, `authenticator`, `aibos_queue`) is a member of
       the owner (`pg_has_role(r, owner, 'MEMBER')` is false). T007 S7; see Open question 3.
     - **T3.** For a table other than the root:
       - `business_id` is `uuid not null`;
       - it has a single-column foreign key to `public.businesses(id)`;
       - a primary key or index has `business_id` as its first column.
       - For the root: `id uuid` is its primary key.
     - **T4.** Table ACL entries are only for `postgres` (the owner) and `authenticated`. There
       are no column-level grants (`attacl`) and no entry for PUBLIC.
     - **T5.** Policies:
       - every policy's `polroles` is exactly `{authenticated}`;
       - no `qual` or `with_check` is the literal `true`;
       - every `auth.uid()` in the deparsed text appears as `( SELECT auth.uid() AS uid)`. This
         is the `(select auth.uid())` rule; T008 QA Q5 found it untested;
       - no policy text contains `email` or `phone` (T007 S6).
     - **T6.** The table has no user trigger (`tgisinternal = false`). No business rules live in
       triggers (`.claude/rules/database.md`).
     - **T7.** It has an entry in the isolation registry (item 3). Every registry entry names a
       table that exists, except where the entry is marked as absent from a target.
   - **Function rules:**
     - **F1.** The `SECURITY DEFINER` functions found in our schemas, plus every definer owned
       by `postgres` in any schema, are exactly `private.is_business_member(uuid)` and
       `procrastinate.aibos_enqueue_v1(text, jsonb)`.
     - **F2.** Each of those two:
       - is outside `public`;
       - has `proconfig = {search_path=""}` and owner `postgres`;
       - has EXECUTE for the owner and one expected grantee only, read with `acldefault` for a
         NULL ACL. The grantee is `authenticated` for `is_business_member` and `aibos_api` for
         `aibos_enqueue_v1`. There is no PUBLIC entry.
     - **F3.** `public` holds no function. `private` holds no relation and only that one
       function, and its schema ACL is `postgres` plus USAGE for `authenticated`. The
       `procrastinate_*` functions are covered by rule Q.
   - **Queue rule Q** (T011, T019 AC 8):
     - the `procrastinate` tables are exactly the four names;
     - none of them has `business_id`;
     - none of `anon`, `authenticated`, `service_role` or `authenticator` holds SELECT, INSERT,
       UPDATE, DELETE or TRUNCATE on any of them;
     - T019's `acl_violation` over T019's `ACL_SQL`, both **imported** from
       `tests.integration.test_queue_schema` (never copied), reports nothing for schema
       `procrastinate` with queue role `aibos_queue` and API role `aibos_api`.
     - So the queue tables are neither mistaken for tenant data nor ignored.
   - **Role-settings rule R** (T006 S6, ADR-017 residual): `pg_db_role_setting` has no row
     whose role is `aibos_api` or `aibos_queue`, for any database. This is cluster-wide, so it is
     one test, not one per target.
   - **Real-target tolerance** (Open question 7). On `real` only:
     - schemas matching `^aibos_jobs_test_[0-9a-f]{32}$` are left out of the checks above;
     - their names and number are printed;
     - with `CI` set, any such schema is a finding.
     - `throwaway` tolerates nothing.
3. **The isolation registry and matrix** (`tests/tenant-isolation/test_isolation_matrix.py`;
   the registry is exposed to the self-check through a conftest fixture, or by whichever
   importable route works).
   - **Registry.** One entry per tenant table, saying:
     - its key column (`id` for the root, `business_id` otherwise);
     - how to seed business A's row as `postgres` (reusing T008's `seed`);
     - how B would insert a row that names a given business.
   - Entries today: `public.businesses` and `public.business_members`.
   - **The matrix.** It runs on both targets, through `identity.user_session_scope` on an engine
     from `aibos_api.core.db.create_engine` (T008's `factory`), as `aibos_api`. So it connects
     exactly as the API does (dev plan risk table). A owns business A, and B owns business B.
     - **select:** A sees its own seeded row (the positive control). B sees none of A's rows,
       including `where <key> = <A's id>`.
     - **insert:** B's insert of a row naming A's business is refused with 42501. So is the
       same insert naming a random business id: 42501, not 23503 or 23505, so the error does not
       tell whether a business exists (`rls-from-fastapi.md`: key checks bypass RLS).
     - **update and delete:** where `authenticated` lacks the privilege (both tables today), the
       attempt by B on A's rows, and by A on A's own rows, raises 42501. Where `authenticated`
       holds the privilege, the test **fails**. The message tells the task that added the grant
       to add the granted-branch case first: B's update or delete matches 0 rows, and a
       hand-over to A's business is refused by `with check`. See Open question 5.
     - **no context:** in `session_scope` (no user), select, insert, update and delete each
       raise 42501, and `current_user` is `aibos_api` with no bypass.
     - **after each case:** A's rows, read back as `postgres` by id only (never "all rows", T008
       QA Q3), are unchanged.
4. **Route walk.**
   - Every route of `create_app()` whose path has a path parameter must be in `ROUTE_CASES`.
     `ROUTE_CASES` has no entry for a route that no longer exists. Today the list is
     `GET /v1/businesses/{business_id}`.
   - The case, on both targets, with T008's `http` fixture:
     - A gets 200 (the positive control);
     - B on A's id gets 404 `not_found`;
     - B on a random UUID gets 404;
     - the two 404 bodies are identical apart from `request_id`.
5. **The `tenant isolation` stage.**
   - `skip_stage "tenant isolation" T009` in `scripts/verify.sh` is replaced by a real stage.
     It runs `mypy tests/tenant-isolation`, then `pytest tests/tenant-isolation -rs`, both through
     `uv run --locked --all-packages`.
   - If Open question 2 is answered "Makefile target", it is `run_stage tenant-isolation` with a
     `tenant-isolation` target that mirrors `integration`.
   - Otherwise it is a small `run_command_stage` in `verify.sh` with the same output shape and
     the same `RESULT: fail at tenant-isolation` line. This fallback stays inside the file area.
   - Delete `tests/tenant-isolation/.gitkeep`.
6. **Docs.**
   - `docs/process/testing.md`:
     - "What exists now" says stage 7 runs (T009);
     - a short "Tenant-isolation harness" section covers:
       - what the self-check classifies;
       - how a new tenant table gets its registry entry, and that the build fails without one;
       - the real-target tolerance;
       - that a policy role other than `authenticated` (T047's job role) is an explicit
         one-line change to rule T5.
   - Proposed lines for files this task does not own go in the Build log's "Not done" list:
     - the `db-migration` skill, step 4: "register the table in the isolation registry";
     - `.claude/rules/database.md`: "views and partitioned tables need the harness taught first";
     - the T010, T047 and T101 board rows.

### Out of scope (Part A)

- Any migration, and dropping `rls_probe` (Part B / T052).
- Editing `tests/integration/test_auth_context.py`, `test_businesses.py` or `test_queue_schema.py`.
  Part A imports from them and changes none of them.
- Moving T008's isolation cases out of `test_businesses.py` (Open question 4).
- The throwaway fixture's cluster-wide prevention (T008 S4) and its snapshot changes (Part B).
- The granted-UPDATE and granted-DELETE branch of the matrix. It arrives with the first table
  that grants them, which is T101 (Open question 5).
- A job principal's policies (T047), and audit's table (T010). Each registers its own table.
- Supabase-managed schemas' grants (T041). The self-check pins their names only.
- `Makefile` (unless Open question 2 says yes), `apps/**`, `apps/api/pyproject.toml`, `uv.lock`,
  root `pyproject.toml`. No config change is expected: `make test`'s `testpaths` already leave
  out `tests/`, and ruff and prettier already cover the directory. `.claude/**`,
  `tasks/BOARD.md` and `HANDOFF.md` are also out.

### Acceptance criteria (Part A)

"Both" means the case is parametrized over `throwaway` and `real`. Each criterion names the test
that proves it. The builder may rename a test; the Build log then maps the new name to the
criterion.

**Self-check**

1. **Clean today (both).** `test_the_schema_self_check_finds_nothing` passes. It prints the
   classification, which shows:
   - tenant: `public.businesses` (root, `id`) and `public.business_members`;
   - queue: four tables;
   - test-only: `rls_probe.notes`;
   - and on `real`, the number of tolerated `aibos_jobs_test_*` schemas.
2. **Every relation is classified.** `test_every_relation_in_our_schemas_is_classified` (both).
   A mutation (criterion 10) shows that an unlisted table in `public` is a finding.
3. **Tenant rules T1 to T6 hold (both),** in `test_every_tenant_table_follows_the_tenant_rules`.
4. **Registry and schema agree (T7)** in `test_every_tenant_table_has_an_isolation_case`. It is
   a pure-Python check over the classification:
   - with the real registry it is green;
   - with a registry missing `public.business_members` it reports "no isolation case";
   - with an extra entry `public.nothing_here` it reports a stale entry.
5. **Function inventory (F1 to F3, both)** in `test_the_definer_functions_are_exactly_the_two_expected`
   and `test_public_and_private_hold_no_other_function`.
6. **Queue (rule Q, both)** in `test_the_queue_schema_is_not_tenant_data_and_its_acls_match_t019`.
   It imports `ACL_SQL` and `acl_violation` from `tests.integration.test_queue_schema`, and
   `grep -n "def acl_violation\|ACL_SQL =" tests/tenant-isolation` prints nothing (no copy).
   The `rls_probe` exemption is a named entry with the reason "dropped by T052".
7. **No persistent role setting for the API's roles (rule R)**
   in `test_no_role_setting_for_aibos_api_or_aibos_queue`. The query takes the role names as
   parameters. Its mutation: `create role t009s_<hex> nologin`, then `alter role t009s_<hex> set
   statement_timeout = '1s'`, and the same query reports that role. The role is dropped in
   `finally`, and the shared `aibos_api` is never touched.
8. **Unknown schema (both).** A schema in neither list is a finding (mutation, criterion 10).
   The pinned Supabase list is one constant, and on `throwaway` the `auth` stub is in it.
9. **Real-target tolerance.** `test_real_target_tolerates_only_the_named_throwaway_schemas`:
   - with `CI` unset, a schema named `aibos_jobs_test_<32 hex>`, created and dropped by the test
     as `postgres`, is left out and printed;
   - `aibos_jobs_test_x` (wrong shape) is a finding;
   - with `CI=true` (monkeypatched) the well-formed one is a finding too.

**Self-check mutations** (throwaway only. Each case plants one violation as `postgres` inside a
transaction that is rolled back, runs the inventory in that same transaction, and asserts the
expected finding. Afterwards the database is unchanged.)

10. `test_each_planted_violation_is_found` is parametrized. Each plant gives a finding that names
    the object:
    - a `public` table with `business_id`, RLS off;
    - the same with RLS on, FORCE off;
    - `business_id` nullable;
    - `business_id` without a foreign key to `businesses`;
    - no index starting with `business_id`;
    - owner changed to a throwaway role `t009o_<hex>`, created in the same transaction;
    - `grant select on <tenant table> to anon`;
    - a column-level grant to `authenticated`;
    - a policy `to public`;
    - a policy using bare `auth.uid()`;
    - a policy using `auth.jwt() ->> 'email'`;
    - a policy `using (true)`;
    - a trigger on a tenant table;
    - a view in `public`;
    - a second `SECURITY DEFINER` function in `private`;
    - the definer function's `search_path` reset;
    - `grant execute on function private.is_business_member(uuid) to anon`;
    - a function in `public`;
    - a fifth table in `procrastinate`;
    - `grant usage on schema procrastinate to authenticated`;
    - a new schema `t009_unknown`.
11. **No leftovers.** After the parametrized run, the throwaway database's inventory equals its
    inventory before, and no `t009o_*` or `t009s_*` role exists (`pg_roles`).
12. **Each mutation can fail.** The Build log shows one run with a rule's check removed: the
    matching mutation case goes red. Pick T1 and T5's `auth.uid()` rule, and paste the output.

**Isolation matrix** (both, through `user_session_scope` as `aibos_api`, users A and B)

13. `test_b_cannot_select_a_s_rows[<table>]`: A's seeded row is visible to A, and B sees 0 of A's
    rows, with and without `where <key> = <A's id>`.
14. `test_b_cannot_insert_into_a_s_business[<table>]`: 42501 for A's business id and for a random
    business id. A's rows are unchanged.
15. `test_update_and_delete_are_refused_while_not_granted[<table>]`: for B on A's rows and for A on
    its own rows, update and delete raise 42501, and A's rows are unchanged.
16. `test_a_table_that_grants_update_or_delete_needs_its_granted_case` is pure Python over the
    catalog facts. Given a fake fact "authenticated holds UPDATE on public.x", it raises the
    failure message that names the table and the missing case. Today it runs over the real facts
    and passes.
17. `test_without_a_context_every_operation_is_refused[<table>]`: in `session_scope`, the four
    operations each give 42501, and `select current_user` is `aibos_api`.
18. **Registry covers the matrix.** The matrix is parametrized from the registry, so a registered
    table cannot skip the matrix. Shown by the collected test IDs in the Build log (two tables ×
    two targets per case).

**Route walk**

19. `test_every_route_with_a_path_parameter_has_a_wrong_business_case`:
    - green today with one case;
    - adding a fake route `GET /v1/businesses/{business_id}/things` to a test app built from
      `create_app()` makes it report the missing case;
    - a stale entry is reported.
20. `test_b_gets_the_same_404_for_a_s_business_as_for_a_missing_one` (both): A gets 200, and B gets
    404 `not_found` for A's id and for a random UUID, with bodies identical apart from
    `request_id`.

**Stage and gate**

21. **Wired.** `grep -n "tenant isolation\|tenant-isolation" scripts/verify.sh` shows a real
    stage and no `skip_stage` line for T009. `make verify` prints `== tenant-isolation ==` (or
    the same header the fallback prints) followed by the pytest summary. The only `SKIP` line
    left is `LLM replay` (T104).
22. **Fails, never skips, without the stack.** The stage is run alone with `DATABASE_URL` pointing
    at a closed port, for example `DATABASE_URL=postgresql://aibos_api:x@127.0.0.1:1/postgres`
    on the stage's pytest command. It exits non-zero with the "Run make up" message
    (`stack_is_up`). Never `make down` on the shared stack.
23. **A failing harness fails the gate.** One run with a planted failure: a temporary local edit
    that drops `public.business_members` from the registry. That run's `make verify` ends
    `RESULT: fail at tenant-isolation` (or the fallback's equivalent). Paste it, then revert.
24. **Zero skips.** `REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 uv run --locked
    --all-packages pytest tests/tenant-isolation -rs` shows 0 skipped. CI's run of the stage
    shows 0 skipped.
25. **Time.** The stage takes at most 30 s wall on the laptop (paste `time`), and `make verify`
    stays under about 5 minutes.
26. **Shared-stack hygiene.**
    - After a run, no `t008_*` or `t009_*` database remains.
    - No `t009o_*` or `t009s_*` role remains.
    - `select count(*) from public.businesses where created_by in (<run's user ids>)` is 0 on
      `real`.
    - `supabase migration list` shows nothing new.
    - Two runs of the stage at once (two shells) both pass.
27. **Docs.** `testing.md` says what in-scope item 6 lists. The Build log's "Not done" list carries
    the proposed lines for the skill, the rules and the board rows.

### Part B — proposed as T052 (draft criteria; they join this brief if the split is refused)

Title: "Drop `rls_probe`, move the T006 auth-context tests onto `public.businesses`, harden the
throwaway-database fixture". Tags `schema` `security`. Depends on T009. Touches:
- `supabase/migrations/<ts>_drop_rls_probe.sql`
- `tests/integration/test_auth_context.py`
- `tests/integration/test_businesses.py`
- one new shared module (proposed `tests/support/throwaway_db.py`)
- `tests/tenant-isolation/*` (removing the exemption)
- `docs/process/testing.md`
- the Status line of ADR-017

Not in parallel with another migration task.

- **B1. The migration.**
  - Created with `pnpm exec supabase --agent no migration new drop_rls_probe` (Node 24). Its
    timestamp sorts after every file in `supabase/migrations` on `main` when the build starts.
  - The body is a header comment, then `drop table rls_probe.notes;` and `drop schema rls_probe;`.
  - No `cascade` and no `if exists`: an unexpected object or a missing schema fails the
    migration loudly.
  - It contains no cluster-wide statement (B6's scanner accepts it without a pin).
  - Test: `test_the_drop_migration_is_new_last_and_narrow` reads the file.
- **B2. Gone on a fresh database.** On `throwaway`, `test_rls_probe_is_gone` finds:
  - no `rls_probe` in `pg_namespace`;
  - no `pg_policy` row on a table in it;
  - no ACL entry naming it.
  - T008's `test_fresh_database_every_migration_applied_and_no_cluster_change` stays green.
- **B3. Gone on the real database: window flag `REQUIRE_RLS_PROBE_DROPPED`.**
  - The `real` half of `test_rls_probe_is_gone` skips with the reason "the T052 migration is not
    applied to this database (a skip is not a pass)".
  - With `CI` set or `REQUIRE_RLS_PROBE_DROPPED` on, it fails instead. "On" means any value
    other than empty, `0` and `false`, like T008's `flag_is_on`.
  - A parametrized flag test covers `1`, `true`, `yes`, `0`, `false`, empty and `CI`.
- **B4. Exemption removed.**
  - The self-check's `rls_probe.notes` entry is deleted, so `rls_probe` is an unknown schema
    wherever it exists.
  - The `real` self-check case skips or fails with the same flag while the schema is present.
  - `throwaway` passes.
- **B5. T006 tests on a real tenant table.**
  - `grep -n rls_probe tests/integration/test_auth_context.py` prints nothing, and the module
    docstring says what replaced the probe.
  - Each test that used `rls_probe.notes` now uses `public.businesses`. The user is a random
    UUID: `created_by` has no foreign key, and the `created_by` clause of `businesses_select`
    shows the creator their row. Cleanup deletes by id as `postgres` in `finally`
    (`authenticated` has no DELETE).
  - The DDL cases target `public.businesses`, `public` and `private`.
  - The grant-to-anon case grants on `public.businesses` inside a rolled-back transaction.
  - The default-privilege case reads `public.businesses`' owner.
  - The two tests built on UPDATE and DELETE are removed:
    `test_a_user_sees_and_changes_only_their_own_rows` (its update and delete half) and
    `test_a_user_can_change_and_delete_their_own_row_but_not_hand_it_over`. There is no table
    with those grants, so criterion 15 (42501) and criterion 16's guard replace them. The Build
    log maps every old test name to its new name, or to "removed, covered by …".
  - After a run, `public.businesses` holds no row whose `created_by` is one of the run's random
    ids.
- **B6. Prevent, not detect (T008 S4, QA Q10).**
  - Before the fixture creates any database, it scans every migration file with SQL comments
    stripped and string literals kept, so `execute 'create role …'` inside a `DO` block counts.
  - The scan looks for: `create`, `alter` or `drop` `role`, `user` or `group`; `grant <name> to`
    and `revoke <name> from` without `on` (role membership); `alter database`; `create database`
    and `drop database`; `alter system`; `tablespace`; `reassign owned`; `drop owned`;
    `comment on role` or `comment on database`; `security label on role`.
  - A match is refused unless the file's name and SHA-256 are in `CLUSTER_WIDE_PINS`. The pins
    are the two merged role migrations, `20261128113044_app_role_and_default_privileges.sql` and
    `20261128164213_queue_role.sql`.
  - A refusal fails the run and names the file and the matched text. In that case no database
    was created and no SQL ran.
  - Tests:
    - each pattern is caught;
    - `grant select on public.t to authenticated`, `grant usage on schema s to aibos_queue` and
      `revoke all on function f() from public` are not caught;
    - a `-- create role x` comment is not caught;
    - a pinned file changed by one byte is refused;
    - a temporary migrations directory with a planted file raises before `create database`,
      shown by `pg_database` and the cluster snapshot being unchanged.
- **B7. Full snapshot.** The cluster snapshot covers:
  - every role's attributes;
  - every `pg_auth_members` row, with the grantor never filtered;
  - every `pg_db_role_setting` row.
  - Rows are left out only when their role or member matches the documented throwaway-name
    pattern of other tests (one constant). The fixture prints how many it left out.
  - A unit test shows that the exclusion applies to role and member only, never to the grantor.
- **B8. One shared fixture.**
  - The throwaway-database helpers move out of `test_businesses.py` into the shared module. Both
    `test_businesses.py` and the harness import from it.
  - Each caller passes its prefix (`t008_`, `t009_`) and sweeps only its own.
  - One machine-wide lock serves both.
  - T008's tests pass unchanged in behaviour.
- **B9. ADR-017.** One Status-line sentence: "`rls_probe` was dropped by T052." The Consequences
  bullet is not edited.

### Files likely touched (Part A)

- `tests/tenant-isolation/conftest.py` (new)
- `tests/tenant-isolation/test_schema_self_check.py` (new)
- `tests/tenant-isolation/test_isolation_matrix.py` (new)
- `tests/tenant-isolation/.gitkeep` (deleted)
- `scripts/verify.sh` (the tenant-isolation stage line, plus a helper function if the fallback
  is used)
- `docs/process/testing.md`
- `Makefile`: only if Open question 2 is answered yes, and then only a `tenant-isolation` target
  and its `.PHONY` entry.

Read, not changed: `tests/integration/conftest.py`, `tests/integration/test_businesses.py`,
`tests/integration/test_queue_schema.py`.

### Test plan

- Layer: **tenant isolation** (new, `tests/tenant-isolation`), against the local Supabase Postgres,
  through the API's own engine and `user_session_scope`. The pure-Python parts are the registry
  check, the granted-branch guard and the route-walk diff. They live in the same directory
  because they need the catalog facts.
- Targets: `throwaway` (strict, fresh, all migrations) and `real` (the shared database; catches
  drift and CI's CLI-applied state).
- Mutations: criterion 10's plants, each rolled back; criteria 4, 9, 16 and 19's fake inputs; and
  criteria 12 and 23's one-time red runs, pasted into the Build log.
- No unit-layer change, no contract change (no route added), no replay, no e2e, no eval.

### Review panel

- `reviewer`: always. Brief met, the simplest classification that works, imports without copying,
  no edit to the files Part A only reads.
- `security-reviewer`: tagged `security`. The self-check is now the guard for invariants 1 and 2.
  It should check the rules' completeness: owner, FORCE, column grants, policy roles, definer
  inventory, the queue tables. It should also check the real-target tolerance, and whether
  anything in our schemas could hold a business's data and pass unclassified.
- `qa-reviewer`: tagged `security`, adds a test layer and a `make verify` stage. Every rule needs
  a mutation that turns it red. Both targets must actually run (zero skips). Hygiene on the shared
  stack, and two shells at once.
- No `ux-reviewer` (no screen) and no `eval-engineer` (no model).

### Risks and invariants at stake

- **Invariant 1 (business_id and RLS) and invariant 2 (no cross-business access).** If this
  harness is wrong, it gives false confidence to every later tenant table. So every rule has a
  mutation case, and the self-check fails closed: unknown schema, unclassified relation, view or
  extra definer function are all findings.
- **Invariant 3 (no bypass role on a user path).** The matrix must connect as `aibos_api` through
  `create_engine`, which refuses a bypass login (`core/db.py`, `refuse_bypass_role`). Criterion 17
  asserts `current_user`.
- **Parallel migration tasks (T010, T047, T101).** A table merged after T009 without a registry
  entry turns `make verify` red, and that is the intent. Whoever merges second must register the
  table. The orchestrator should add "register the table in the tenant-isolation registry" to
  those rows (proposed in the Build log). T047's job-role policies need rule T5's allowed roles
  widened, explicitly.
- **Supabase CLI upgrade.** A new managed schema fails the self-check until someone adds it to
  the pinned list on purpose (Open question 8).
- **Shared stack.**
  - The harness reuses T008's throwaway fixture. That fixture re-applies the merged migrations'
    cluster-wide statements, which are no-ops today (T008 S4); Part B hardens it.
  - The mutations create roles only inside rolled-back transactions, except `t009s_*` (criterion
    7), which is created, used and dropped in `finally`.
  - Never `make down`, `db reset` or `migration up` from this task.
- **Local Auth rate limit** (30 sign-ups per 5 minutes per IP). The stage adds one `auth_users`
  pair (2 sign-ups) per run.
- **Fixture reuse across directories.**
  - Importing fixtures from `tests.integration.test_businesses` ties the harness to that file's
    names. Part B (B8) moves them to a shared module.
  - If `conftest.py` re-exports turn out to break under pytest's importlib mode, stop and report.
    Do not copy the fixtures.
- **Real-target tolerance** could hide a real problem in a schema named like a test seam. That is
  why it applies to that exact name shape only, prints every name, and is off under CI.

### Read first

- `docs/process/testing.md` (layers, "self-policing"), `docs/process/workflow.md` ("An unmerged
  migration never stays on the shared database", "The review panel")
- `docs/architecture/overview.md` §6, invariants 1 to 3
- `.claude/rules/database.md`, `.claude/skills/db-migration/SKILL.md`
- ADR-017 (role, context, residuals), ADR-018 (queue role, enqueue function), ADR-019 (membership
  policies, the tenant root, the one definer function)
- `docs/references/rls-from-fastapi.md` (verified facts, especially that key checks bypass RLS)
- `tasks/T008-businesses.md` ("How the migration is tested", review S4, Q2, Q3, Q5, Q10),
  `tasks/T019-queue-worker.md` (AC 8), `tasks/T007-identity.md` (review S6, S7),
  `tasks/T006-rls-spike.md` (scope 6, review S6)
- Code: `tests/integration/conftest.py`, `tests/integration/test_businesses.py` (fixture, `Target`,
  `seed`, `target`, `http`), `tests/integration/test_queue_schema.py` (`ACL_SQL`, `acl_violation`),
  `scripts/verify.sh`, `apps/api/src/aibos_api/core/db.py` (bypass refusal),
  `apps/api/src/aibos_api/modules/identity/router.py`

### Outcome expectations (for the orchestrator)

- **Part A (no migration, no window).** Record in the Outcome:
  - `REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 uv run --locked --all-packages pytest
    tests/tenant-isolation -rs` with **0 skipped**;
  - `make verify` with `RESULT: pass`, where the only SKIP line is `LLM replay` (T104);
  - the PR's CI run URL, showing the tenant-isolation stage with 0 skipped.
- **Part B (T052, or here if the split is refused)**, in the orchestrator's window right before
  the merge, from this worktree with Node 24:
  1. `pnpm exec supabase --agent no migration up`. Add `--include-all` if a migration with a
     later timestamp is already applied.
  2. `REQUIRE_RLS_PROBE_DROPPED=1 REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 uv run --locked
     --all-packages pytest tests/integration -rs`. Expect 0 skips other than the existing HS256
     skip in `test_identity.py` (T042).
  3. The same flags with `pytest tests/tenant-isolation -rs`. Expect **0 skipped**.
  4. A second `migration up`, which must say "Local database is up to date".
  5. `REQUIRE_RLS_PROBE_DROPPED=1 REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 make verify`,
     which must end `RESULT: pass`.
  6. Merge straight after.
- Proposed follow-ups:
  - T052 (Part B);
  - notes on T010, T047 and T101 ("register the table"; T047: "widen T5's policy roles"; T101:
    "add the matrix's granted UPDATE and DELETE branch with the first table that grants them").

### Open questions

Work can start on Part A now, around all of these. Each has a recommendation, the more secure
option where they differ.

1. **The split.** Part A here; Part B as a new row T052 (`schema` `security`, depends on T009).
   *Recommended: yes.* Part A then needs no migration window and stays near the size limit. If
   the split is refused, Part B's criteria join this brief, the tags become `schema` `security`,
   and the estimate is about 860 lines.
2. **`Makefile` target or a `verify.sh`-only stage.** Every other stage is a `make` target, so it
   can be run alone (`make integration`). The `Makefile` belongs to another task this batch.
   *Recommended: a 3-line `tenant-isolation` target plus its `.PHONY` entry, which the
   orchestrator coordinates (a trivial merge).* The fallback, inside the file area, is a
   `run_command_stage` in `verify.sh`. It works but breaks that file's "each stage is a make
   target" rule.
3. **"Not owned by a login role" (board) against "not owned by `aibos_api`, `authenticated`, or
   a role either can switch to" (T007 S7).** `postgres` is a LOGIN role and owns every table, so
   the board's wording cannot hold as written. *Recommended: rule T2 as written above.* The owner
   must be exactly `postgres`, an allowlist that is stricter than T007's denylist, and no
   API-reachable role may be a member of the owner. `postgres` also has BYPASSRLS, so FORCE does
   not constrain it. FORCE matters for any other owner, and T2 rules any other owner out.
4. **Move T008's isolation cases here?** *Recommended: no.* They pass, they test T008-specific
   rules (only `owner`, only yourself, only a business you created), and moving them costs about
   300 diff lines for no new coverage. The harness's generic matrix covers both tables in addition.
5. **Granted UPDATE and DELETE.** No table grants them today. *Recommended: fail loudly
   (criterion 16) instead of building an untested branch.* The first table to grant them (T101)
   must add the granted-branch case: 0 rows for B, and a hand-over refused by `with check`. The
   more thorough alternative is a test-only tenant table created inside the throwaway database. It
   was rejected because it re-creates `rls_probe` in another form and costs about 60 lines.
6. **Views, materialized views, partitioned and foreign tables are always findings.**
   *Recommended: yes.* A view bypasses RLS unless it is `security_invoker`. The first task that
   needs one teaches the harness the rule.
7. **Real-target tolerance for `aibos_jobs_test_<32 hex>` schemas.** Other worktrees' queue tests
   create them on the shared database, and one holds a `business_id` table with no RLS.
   *Recommended:* tolerate that exact name shape on `real` only, print the names, and make it a
   finding under CI. The stricter alternative is to run the self-check on `throwaway` only. It
   would lose the check of CI's CLI-applied database, which is what found ownership questions
   before (T006 S3).
8. **Pin the Supabase-managed schema list.** *Recommended: yes.* A CLI upgrade that adds a schema
   then fails the stage until someone classifies it on purpose. The cost is one edit per such
   upgrade.
9. **(Part B) How to stop cluster-wide statements.** *Recommended: refuse before applying, with
   the two merged role migrations pinned by name and SHA-256.* The alternative is to not
   re-apply the role migrations on the throwaway at all. It was rejected because migration 1 also
   sets per-database default privileges that the throwaway needs, and skipping it would make the
   fresh-database proof untrue.
10. **(Part B) The destructive migration.** It drops a schema with test rows only (`rls_probe` was
    test-only from the start; T006 scope 6, ADR-017). workflow.md asks the owner about destructive
    migrations. *Recommended:* the owner's approval of T052 (or of this brief, if the split is
    refused) covers it explicitly. No product data is involved.

### Owner approval

Needed? Yes. Part A is tagged `security`. Part B is `schema` `security` and drops a test-only
schema (Open question 10). · Given on: 2026-11-28 — owner's standing approval, typed in the
orchestrator session; brief approved by the orchestrator.

Decisions sent by the orchestrator:
- **Q1 — split approved.** T009 = Part A, no migration. Part B becomes T052 (`schema` `security`,
  depends on T009); the Part B section stays here as T052's draft. The orchestrator writes T052's
  row and task file and runs it after T009 merges, in this batch, with the batch's one migration
  slot. Reason: ~860 lines is about twice the limit; Part A keeps the route walk (AC 19–20) since
  it is the Phase 0 exit criterion. Q10 (dropping `rls_probe`) is covered by the owner's batch
  message and recorded in T052's file.
- **Q2 — no Makefile edit.** Use a `run_command_stage` helper inside `scripts/verify.sh`, named so
  the fail line reads `RESULT: fail at tenant-isolation` (the Makefile belongs to T034 this batch).
  Outcome draft proposes a follow-up row: "add a `make tenant-isolation` target and switch
  verify.sh to it (after T034)".
- **Q3 — accepted.** Owner is exactly `postgres`, and none of `aibos_api`, `authenticated`,
  `anon`, `service_role`, `authenticator`, `aibos_queue` is a member of it. The Build log notes why
  "not a login role" cannot hold literally.
- **Q4 — no move** of T008's isolation cases.
- **Q5 — fail loudly now** (AC 16); T101 builds the granted branch; no test-only tenant table.
- **Q6 — yes**, views/matviews/partitioned/foreign tables are always findings.
- **Q7 — accepted.** Tolerate only the exact `aibos_jobs_test_<32hex>` shape, only on `real`,
  printed, a finding under CI. Outcome draft proposes a follow-up row: "find why
  `aibos_jobs_test_*` schemas (one holding `t033_writes` with business_id and no RLS) are left on
  the shared DB, and make those tests clean up", with the count seen.
- **Q8 — yes**, pin the Supabase-managed schema list.
- **Q9, Q10 — go to T052.**
- Follow-up rows (register-in-registry for T010/T047/T101, T047's T5 policy roles, T101's granted
  branch) are listed in the Outcome draft; the orchestrator writes them on the board.
- Shared-stack rules stand: no migration, no grants to `aibos_api`, throwaway roles only, never
  `make down`.

---

## Build log — written by `builder`

### What was built

Part A only, no migration, no `Makefile`/`apps/**` edit.

- `tests/tenant-isolation/conftest.py`: re-exports `admin_sql`, `anyio_backend`, `auth_users`,
  `settings`, `stack_is_up` (from `tests.integration.conftest`) and `factory`, `http`, `target`,
  `throwaway_db` (from `tests.integration.test_businesses`); holds `REGISTRY` (`public.businesses`,
  `public.business_members`), a `pytest_generate_tests` hook that parametrizes any test with an
  `entry` argument over it, and the `registry_names` fixture for the self-check. Importing the
  fixtures from the integration files works under `--import-mode=importlib` (no copy needed).
- `tests/tenant-isolation/test_schema_self_check.py`: one catalog query (`FACTS_SQL`, run as
  `postgres` through `run_psql`) returns JSON facts; the rules are pure functions over those facts
  (classification, T1-T6, T7, F1-F3, Q, `rls_probe` exemption, schema list, real-target tolerance).
  `load_facts(database, plant)` runs `begin; <plant>; <facts>; rollback;` so a mutation case plants a
  violation, reads the inventory in the same transaction and keeps nothing. 30 planted cases, a
  persistent-role-setting case, the tolerance case on `real`, the `throwaway` no-tolerance case, and
  two rules tried on doctored facts (owner membership, root primary key).
- `tests/tenant-isolation/test_isolation_matrix.py`: select, insert, update/delete refusal and the
  no-context case per registered table (both targets), the granted-branch guard (pure function +
  per-table), the route walk (`ROUTE_CASES`, `iter_route_contexts`) and the identical-404 case.
- `scripts/verify.sh`: `run_command_stage` helper and a `tenant_isolation` function (mypy, then
  pytest `-rs`, both `uv run --locked --all-packages`); the `skip_stage "tenant isolation" T009` line is
  now `run_command_stage tenant-isolation tenant_isolation`. The only `SKIP` left is LLM replay.
- `docs/process/testing.md`: stage 7 runs; "Tenant-isolation harness" section.
- `.gitkeep` deleted.

Criterion to test map (names as in the brief unless noted):

| AC | Test |
|---|---|
| 1 | `test_the_schema_self_check_finds_nothing` (prints the classification; tolerated count on `real`) |
| 2 | `test_every_relation_in_our_schemas_is_classified`; plants `an unlisted table`, `view in public` |
| 3 | `test_every_tenant_table_follows_the_tenant_rules` |
| 4 | `test_every_tenant_table_has_an_isolation_case` (real registry) and `test_the_registry_check_reports_a_missing_and_a_stale_entry` (fake registries) |
| 5 | `test_the_definer_functions_are_exactly_the_two_expected`, `test_public_and_private_hold_no_other_function` |
| 6 | `test_the_queue_schema_is_not_tenant_data_and_its_acls_match_t019` (`ACL_SQL`, `acl_violation` imported; `grep "def acl_violation\|ACL_SQL =" tests/tenant-isolation` prints nothing) |
| 7 | `test_no_role_setting_for_aibos_api_or_aibos_queue`; mutation `test_a_persistent_role_setting_is_reported` (`t009s_<hex>`, dropped in `finally`) |
| 8 | plant `unknown schema` (`t009_unknown`); `SUPABASE_MANAGED` is one constant |
| 9 | `test_real_target_tolerates_only_the_named_throwaway_schemas` (planted in a rolled-back transaction, not created for real) and `test_the_throwaway_target_tolerates_nothing` |
| 10 | `test_each_planted_violation_is_found[...]` (30 ids: every plant of the brief, plus extras below) |
| 11 | `test_the_plants_left_nothing_behind` (runs after the plants; catalog clean, no `t009[os]_*` role, no `t009*` schema); the plants are rolled back, so nothing can remain |
| 13 | `test_b_cannot_select_a_s_rows[<target>-<table>]` |
| 14 | `test_b_cannot_insert_into_a_s_business[...]` |
| 15 | `test_update_and_delete_are_refused_while_not_granted[...]` |
| 16 | `test_the_granted_branch_guard_names_the_table_and_the_missing_case` and `test_a_table_that_grants_update_or_delete_needs_its_granted_case[...]` |
| 17 | `test_without_a_context_every_operation_is_refused[...]` (asserts `current_user = aibos_api`, no bypass, not superuser) |
| 18 | `test_every_matrix_case_is_parametrized_from_the_registry` + collected ids below |
| 19 | `test_every_route_with_a_path_parameter_has_a_wrong_business_case` |
| 20 | `test_b_gets_the_same_404_for_a_s_business_as_for_a_missing_one[<target>-GET /v1/businesses/{business_id}]` |

AC 18, collected ids (5 cases x 2 tables x 2 targets; excerpt):

```
test_b_cannot_select_a_s_rows[throwaway-public.businesses]
test_b_cannot_select_a_s_rows[throwaway-public.business_members]
test_b_cannot_select_a_s_rows[real-public.businesses]
test_b_cannot_select_a_s_rows[real-public.business_members]
(the same four ids for: test_b_cannot_insert_into_a_s_business, test_update_and_delete_are_refused_while_not_granted,
 test_without_a_context_every_operation_is_refused, test_a_table_that_grants_update_or_delete_needs_its_granted_case)
```

### Decisions and deviations from the brief

- **Q2 fallback.** `run_command_stage` in `verify.sh`; the header is `== tenant-isolation ==` and a failure
  prints `RESULT: fail at tenant-isolation`. Proposed follow-up row: add `make tenant-isolation` and switch
  `verify.sh` to `run_stage` (after T034).
- **Q3 and "not owned by a login role".** Cannot hold literally: `postgres` is `LOGIN` + `BYPASSRLS` and
  owns every table (`select rolcanlogin, rolbypassrls from pg_roles where rolname = 'postgres'` gives `t|t`; it
  is not a superuser). T2 is therefore an allowlist: owner exactly `postgres`, and none of `aibos_api`,
  `authenticated`, `anon`, `service_role`, `authenticator`, `aibos_queue` is a member of it. FORCE does not
  bind `postgres`; it matters for any other owner, which T2 rules out. The membership half has no SQL plant
  (`postgres` cannot grant itself membership, and granting anything to the shared `aibos_api` is forbidden), so
  it is tried on doctored facts (`test_an_api_role_that_can_act_as_the_owner_is_found`).
- **Tightening beyond the brief (T4).** `authenticated` may hold only SELECT, INSERT, UPDATE, DELETE on a
  tenant table. TRUNCATE (ignores RLS), REFERENCES (key checks bypass RLS) and TRIGGER/MAINTAIN are findings.
  Extra plants: `grant to public`, `authenticated truncate`, `business_id in a managed schema`, a definer
  function in a managed schema (F1 covers every definer owned by `postgres` in any schema), `queue table with
  business_id`, `grant on a queue table`, `rls_probe loses force`, `rls_probe granted to anon`.
- **Q5.** AC 16 fails loudly; no test-only tenant table. The matrix's `forged_insert` for `businesses` claims A
  as `created_by` (a fresh id with the attacker as creator would simply be allowed, and an insert that names
  A's own id with B as creator gives 23505, not 42501; that existence oracle is not in the brief's scope).
- **Q7.** On `real` only, exact `aibos_jobs_test_<32hex>`, printed, a finding when `CI` is set. The test plants
  such a schema (with a `t033_writes`-like `business_id` table) inside a rolled-back transaction instead of
  creating and dropping it for real, so no other worktree's run can see it. Count seen on the shared DB:
  **0** at the start of the work, between runs, and at the end (checked with `select count(*) from pg_namespace
  where nspname ~ '^aibos_jobs_test_'`). For the follow-up row: "find why `aibos_jobs_test_*` schemas (one holding
  `t033_writes`) can be left on the shared DB" - I could not observe one, so the evidence is only the brief's.
- `rls_probe` is exempted by name (`TEST_ONLY`, "test-only, dropped by T052"); it must still have RLS+FORCE and
  nothing for `anon`, `service_role`, PUBLIC.
- **Files.** The registry and the facts code live in `conftest.py` and one test file, as the brief says; the
  hyphenated directory means test files cannot import each other, so the matrix uses a small `Protocol` for a
  registry entry instead of importing conftest. No file outside the area was touched. `ruff format` makes the
  planted-case table long: the three files are about 1,400 lines in total, well over the brief's ~520
  estimate (the brief's own estimate did not count the SQL inventory and the 30 plants). If the reviewer wants
  it smaller, the cheapest cut is the route walk and the doctored-facts cases.
- No new dependency, no `pyproject.toml` change (`pytest tests/tenant-isolation` runs by path; `testpaths`
  unchanged). `make typecheck` still does not cover `tests/`; the stage runs `mypy tests/tenant-isolation`.

### `make verify` output

Clean run (Node 24, stack up, `/usr/bin/make verify`, 2m36s wall):

```
== integration ==
================== 405 passed, 1 skipped, 1 warning in 59.62s ==================
== tenant-isolation ==
Success: no issues found in 3 source files
collected 77 items
======================== 77 passed, 1 warning in 12.22s ========================
== contract-check ==
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
RESULT: pass
```

(The one integration skip is the existing HS256 skip in `test_identity.py`, T042.)

AC 24, zero skips:
`REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 uv run --locked --all-packages pytest tests/tenant-isolation -rs`
ends `77 passed, 1 warning in 12.40s` (no `SKIPPED` line). CI's run is not available from this worktree (not pushed).

AC 25: the stage takes about 14 s wall (`real 14.06`).

AC 22 (closed port, stack untouched):
`DATABASE_URL=postgresql://aibos_api:x@127.0.0.1:1/postgres uv run --locked --all-packages pytest tests/tenant-isolation -rs`
prints `! _pytest.outcomes.Exit: integration: cannot reach Postgres at 127.0.0.1:1 (OperationalError). Run make up
(the stack must be running). !` and exits 1.

AC 23 (planted failure: `public.business_members` deleted from `REGISTRY`, then reverted with `git checkout`):

```
== tenant-isolation ==
collected 67 items
FAILED (5): test_the_schema_self_check_finds_nothing[throwaway], [real],
 test_every_tenant_table_has_an_isolation_case[throwaway], [real], test_the_plants_left_nothing_behind
 ("public.business_members: no isolation case in the registry [T7]")
5 failed, 62 passed, 1 warning in 9.22s

RESULT: fail at tenant-isolation
make: *** [verify] Error 1
```

AC 12 (rules' checks removed: `if False and not rel["rls"]` for T1 and `if False and len(AUTH_UID...)` for the
`auth.uid()` rule; reverted):

```
$ pytest tests/tenant-isolation/test_schema_self_check.py -q -k each_planted
FAILED ...::test_each_planted_violation_is_found[bare auth.uid()]
FAILED ...::test_each_planted_violation_is_found[rls off]
2 failed, 28 passed, 22 deselected
```

AC 26 hygiene, after the runs: no `t008_*`/`t009_*` database (`pg_database`), no `t009o_*`/`t009s_*` role,
`select count(*) from public.businesses` is 0, no `t007-*` user left, 0 `aibos_jobs_test_*` schemas;
`supabase migration list` shows the six existing migrations, all applied, nothing new (no migration, no
`db reset`, no grant to `aibos_api`, no `make down` from this task). Two runs of the stage in two shells at
the same time: both `77 passed`.

### Not done / open questions

- CI's tenant-isolation run (0 skipped) and the PR's run URL: not pushed, as instructed.
- AC 11 as worded ("the database's inventory equals its inventory before") is shown by the plants being
  rolled-back transactions plus the clean-catalog and no-leftover-role checks; there is no byte-for-byte
  before/after snapshot.
- Proposed lines for files this task does not own:
  - `.claude/skills/db-migration/SKILL.md`, step 4: "register the table in the isolation registry
    (`REGISTRY` in `tests/tenant-isolation/conftest.py`); `make verify` fails without it".
  - `.claude/rules/database.md`: "views, materialized views and partitioned tables need the tenant-isolation
    harness taught first; they are findings until then".
  - Board rows: T010 and T047 and T101 "register the table in the tenant-isolation registry"; T047 "widen the
    policy-role rule T5 explicitly for the job principal"; T101 "add the matrix's granted UPDATE/DELETE branch
    with the first table that grants them"; follow-up "add `make tenant-isolation` and switch `verify.sh` to it
    (after T034)"; follow-up "find why `aibos_jobs_test_*` schemas are left on the shared DB (count seen: 0)".
- The real-target self-check ran with `CI` unset; with `CI=true` the tolerance test shows the finding, but the
  full suite was not run with `CI=true` here (it would also turn the integration-style requirement flags on).

### Fix pass (after the review round)

Commit `30bea47` (code, `verify.sh` comment, `testing.md`); this log is in the commit after it.
Evidence (Node 24, stack up, `/usr/bin/make verify`):

```
== integration ==  405 passed, 1 skipped (the existing HS256 skip, T042)
== tenant-isolation ==  Success: no issues found in 3 source files
======================= 104 passed, 1 warning in 18.73s ========================
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
RESULT: pass
```

(A first `make verify` failed at integration: six `test_job_queue.py` retry cases, with another worktree's
tests running on the shared stack. They are not in this task's files; run alone they gave `48 passed`, and the
second `make verify` passed. I did not touch them.) Zero-skip run:
`REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 uv run --locked --all-packages pytest tests/tenant-isolation -rs`
ends `104 passed, 1 warning in 18.79s`, no `SKIPPED` line. Two shells at once: both `104 passed`. Afterwards no
`t009*` role or database, 0 rows in `public.businesses`.

Mutation evidence for the new rules (one check removed at a time, then restored): `and false` in place of the
owner-membership test gives `FAILED ...[authenticated can act as the owner]`; `'id_is_uuid_pk', true or exists`
gives `FAILED ...[root primary key moved off id]`; the rewrite-rule inventory switched off gives
`FAILED ...[rewrite rule on a tenant table]`; the managed-schema ownership check removed gives
`FAILED ...[table in a managed schema]` and `[view in a managed schema]`.

C2 proof: with a temporary (uncommitted) third table `public.t009_x`, created in the throwaway database and
registered with an entry only (`forged_insert`, `own_insert`, `seed_row`, `absent_on={"real"}`), the whole matrix
and the self-check passed on `throwaway` and the `real` half skipped with the declared reason
(`110 passed, 6 skipped`, no other edit).

AC 1 classification output (`pytest tests/tenant-isolation/test_schema_self_check.py -s -k finds_nothing`):

```
tenant isolation inventory on throwaway:
  tenant: public.business_members (business_id)
  tenant: public.businesses (root, id)
  queue: procrastinate.procrastinate_events / _jobs / _periodic_defers / _workers
  test-only: rls_probe.notes (test-only, dropped by T052)
tenant isolation inventory on real:
  (the same lines)
  tolerated aibos_jobs_test_* schemas: 0
```

Per finding:

| ID | Result | What was done |
|---|---|---|
| C1 | fixed | `test_pinned_b_naming_a_s_business_id_on_insert_gets_23505_a_residual_oracle`: B inserts a `businesses` row with A's id and B as creator and gets 23505, asserted on purpose and named PINNED. A control with a fresh id succeeds, so the 23505 is the key and not a policy. The `created_by = A` forge stays as the RLS leg in `test_b_cannot_insert_into_a_s_business`. The reason is in the test's docstring and in `testing.md`. **Residual for the orchestrator**: `authenticated` chooses `public.businesses.id` on insert, so a held UUID can be tested for existence (not exploitable today: server `uuid4()`, no route takes a client id, PostgREST off). Proposed row: "authenticated cannot choose `public.businesses.id` on insert (server-side default or a definer function)"; when it lands, T009's pinned test flips from 23505 to 42501. |
| C2, QA4 | fixed | `IsolationEntry` has `seed_row`, `touch`, `own_insert` and `absent_on`; the matrix seeds through them and compares a per-row hash of each business's rows (generic, by key); B's full select must be exactly its own row. The finds-nothing test takes the tenant set from the registry (queue and test-only stay literals, with a comment). Proved with a temporary third table (above). |
| S1 | fixed | In managed schemas any relation or function owned by `postgres` or an API-reachable role is a finding, except `supabase_migrations.schema_migrations` (the only such object on the shared database, checked read-only) and the three stub objects of the throwaway `auth` schema (`auth.users`, `auth.uid()`, `auth.jwt()`, owned by `postgres` only there). Plants: view, table, function. `testing.md` says what "fails closed" covers. |
| S1 (follow-up) | fixed | The three `auth` stub objects are allowed on `throwaway` only (`MANAGED_ALLOWED_THROWAWAY`); `supabase_migrations.schema_migrations` stays allowed on both. `test_a_postgres_owned_auth_object_is_a_finding_on_real_only` plants a postgres-owned `extensions` function on `real` (rolled back; `postgres` cannot create in the real `auth` schema) and doctors `auth.uid()` to be postgres-owned: a finding on `real`, none on `throwaway`. |
| S2, C3(a) | fixed | `pg_rewrite` (not `_RETURN`) in the facts; a rule on any relation we police is a finding [T6]. Plant. |
| QA1 | fixed | Plants `authenticated can act as the owner` and `root primary key moved off id` (the reviewer's recipes; rolled back; nothing granted to `aibos_api`). The doctored-facts tests were removed. |
| S3, C3(b) | fixed | `is_grantable` is carried in every ACL; a grant option for any grantee but the owner is a finding on tables [T4], the two definers [F2] and schemas. Plants: table, definer. |
| S4, C3(c) | fixed | `public`: only USAGE for PUBLIC, `postgres`, `anon`, `authenticated`, `service_role`; no CREATE but the owner's. `rls_probe`: pinned. `private`: pinned (F3). Plant: `grant create on schema public to authenticated`. |
| C4, QA2 | fixed | Plants for F2 owner, F1 missing definer, F3 private ACL, F3 private relation, F3 private non-definer function, F3 rls_probe function, T3 wrong type. `testing.md`'s "each rule has a mutation case" is now true. |
| C5 | fixed | The unreachable "is in public" branch of F2 is deleted. |
| QA3 | fixed | `held_by_authenticated` takes the privileges; `test_the_catalog_read_behind_the_guard_sees_real_grants` asserts SELECT and INSERT are seen and TRUNCATE is not, for both tables on both targets. |
| QA5 | fixed | `test_every_matrix_case_is_parametrized_from_the_registry` derives the cases (every `test_*` in the module that takes `target` must take `entry`, except a two-name list). |
| QA6 | fixed | The insert case first makes B insert its own row through the entry's `own_insert` and read it back. |
| C6 | fixed | `test_the_plants_left_nothing_behind` compares `load_facts` after the plants with a module-scoped baseline read before the first plant, and runs the findings. |
| C7 | fixed | Per-run token in the `t009o_`/`t009s_` names; the leftovers check looks only for this run's names. |
| QA8 | fixed (wording) | The harness creates no database; the check asserts no `t009*` database, and the leftover `t008_*` database belongs to T008's fixture. AC 26 reads "none left from this run". |
| QA9 | partly | The baseline fixture removes the file-order dependence of the plants' own check; `test_the_plants_left_nothing_behind` alone is vacuous (it compares a clean database with itself), and exact after the plants. |
| S5 | fixed | Sequences are inventoried (kind `S`): a grant beyond the owner is a finding outside `procrastinate`. Publications: only `supabase_realtime` is allowed, and none may publish all tables, a table of ours or one of our schemas. Plants for both. |
| S6 | fixed | `rls_probe.notes` is pinned to its columns, grants (`postgres` and `authenticated` SELECT/INSERT/UPDATE/DELETE), policies and no column grants. Plants: column grant, a `business_id` column, a grant to `authenticator`. |
| S8 | fixed | `pytest_sessionfinish` in `conftest.py` fails the run on any skip in `tests/tenant-isolation` that is not a declared absence (`absent_on`). Shown with a temporary test (`exit=1`, "1 undeclared skip(s) fail the run"). |
| QA7 | fixed | `testing.md` says `CI=true` on the shared laptop stack flakes while other worktrees run queue tests. |
| C8 | fixed | `verify.sh` comment says T034. |
| C9 | fixed | The classification output is above. |
| S9 | fixed | The memberships among the six API roles are pinned (five rows, read on the shared database); `grant authenticated to anon` is a finding (plant, rolled back). |
| C10 | note | Size: the harness is now about 1,950 test lines in three files against the brief's ~520 estimate. The orchestrator accepted this without a further split (one harness of test code, the reviewer judged it warranted, splitting mid-review would cost a second review round). |
| S7 | follow-up | Not built. Proposed row: "route walk: also walk query, body and header parameters typed `UUID` or named `*_id`, and list WebSocket and Mount routes instead of dropping them". |
| S10 | follow-up | Not built. Proposed row: "T5 beyond the literal `true`: `using (1 = 1)` and `business_id is not null` pass; T101's granted-branch case must include 'B's update matches 0 rows'". |
| S11 | recorded | See C1. |

### CI fix (after the PR opened; written by the task session)

CI run 46204068924 on head f413ae6 ended `RESULT: fail at tenant-isolation`: two `real`-target
self-check tests found `supabase_migrations.seed_files: owned by postgres in a Supabase-managed
schema [S1]`. Locally the same suite gave 105 passed.

- **Why laptop and CI differed:** the Supabase CLI creates that table itself. The pinned CLI (3.4.0)
  binary holds `CREATE TABLE IF NOT EXISTS supabase_migrations.schema_migrations (...)` (run when
  it applies migrations) and `CREATE TABLE IF NOT EXISTS supabase_migrations.seed_files (path text
  NOT NULL PRIMARY KEY, hash text NOT NULL)` (run the first time it seeds). CI's fresh `supabase
  start` seeds, so it has both. The laptop's shared volume is older and lacks `seed_files`. The S1
  allowlist was read only from the laptop, so it missed it.
- **Fix:** `CLI_MIGRATION_TABLES` = exactly those two tables, by name, allowed on both targets
  (absence is fine). Not the whole schema: `test_a_postgres_owned_table_beside_the_cli_tables_is_a_finding`
  plants a third postgres-owned table in `supabase_migrations` (rolled back) and finds it. The S1
  plants in `extensions` are unchanged and still red.
- **So the laptop cannot hide it again:** `test_the_cli_owned_allowlist_matches_the_installed_cli`
  reads the installed CLI binary (`node_modules/.pnpm/@supabase+cli-*/…/bin/supabase`) and asserts
  the set of `CREATE TABLE IF NOT EXISTS supabase_migrations.*` statements equals the allowlist. It
  fails, never skips, when no binary is found. With `seed_files` removed from the allowlist it fails
  on the laptop: "… creates ['supabase_migrations.schema_migrations',
  'supabase_migrations.seed_files'] in supabase_migrations; the allowlist is
  ['supabase_migrations.schema_migrations']". A CLI upgrade that adds a table now fails on every
  machine. Building the `throwaway` target with the CLI instead was not done: T008's fixture applies
  migrations with psql, and switching it belongs to T052's fixture work.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, …), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `tests/tenant-isolation/conftest.py:69-80`, `test_isolation_matrix.py:157-173` | AC 14 ("42501 for A's business id and for a random business id ... so the error does not tell whether a business exists") is not tested for the root. `forge_business` ignores its `business` argument, so both legs make the same insert: a fresh id with a creator other than the caller, which RLS refuses. The leg AC 14 is about, an insert that names A's business id, never runs. The Build log (Decisions, Q5) says that insert gives **23505**, an existence oracle through the primary key, and calls it "not in the brief's scope". AC 14 says it is in scope. The builder changed what the criterion means without asking the orchestrator. | As B, `insert into public.businesses (id, name, time_zone, category, created_by) values (<A's id>, 'x', 'UTC', 'other', <B>)` gives 23505. With a random id it succeeds. The test is still green. | Fix: keep the `created_by = A` forge as an extra case. Add the case AC 14 names (`id = business`, `created_by = attacker`) and assert what really happens. An RLS policy cannot stop a key check, so either assert 23505 on purpose for the root, with the reason the orchestrator records (ids come from `uuid4()` on the server, `identity/businesses.py:158`, and no route takes an id from the client), or send it to the owner as a residual. Do not keep a forge that cannot reach the case. **Status:** fixed in 30bea47 (checked by orchestrator: pinned 23505 test + fresh-id control; RLS forge leg kept) |
| C2 | major | `tests/tenant-isolation/conftest.py:52-66`; `test_isolation_matrix.py:131, 142-144, 188` | The registry entry has no "how to seed business A's row" (in-scope item 3 asks for it). The matrix seeds with T008's `seed`, which writes `businesses` and `business_members` only. It also hard-codes `update ... set created_at = now()` and expects B's full select to be exactly `[business_b]`. So adding a registry entry does not give a new table its matrix, although `testing.md:82` says it does ("the task that adds a tenant table adds its entry"). The next tenant table makes the matrix fail for the wrong reason, and that task has to rewrite the test bodies. | Register a third table, for example T010's `audit_events`, with `key="business_id"`. `seed` writes no row into it, so the positive control at `:135-140` gets `[]` instead of `[business_a]`, and `:142` gets `[]` instead of `[business_b]`. | Fix: add to `IsolationEntry` a seeding hook (`seed_row: Callable[[Target, uuid.UUID], None]` or seed SQL) and the column to touch in the update case, and call the hook after `seed`. For a generic table, B's full select should assert that no returned key equals A's id, alongside the positive control. The two current tables keep their stricter `== [business_b]` check. **Status:** fixed in 30bea47 (checked by orchestrator: IsolationEntry seed_row/touch/own_insert/absent_on; finds-nothing tenant set from registry) |
| C3 | minor | `test_schema_self_check.py:112-120, 180, 196-199` (FACTS_SQL), `:386-398` (T4) | The self-check is meant to fail closed, but three paths around a tenant table produce no finding. I checked each with a rolled-back plant on top of a fully compliant `public.t009_t`; each gave `[]`. (a) **Rules** (`pg_rewrite`): rule actions run with the table owner's rights (`postgres`, which has BYPASSRLS), the same hazard T6 blocks for triggers. (b) **`WITH GRANT OPTION`**: `acl_sql` drops `is_grantable`, so `authenticated` holding SELECT with grant option passes T4. (c) **Schema ACLs of `public` and `rls_probe`** are never read (only `private`'s and, through T019, `procrastinate`'s). These go beyond the brief's rule list; the security reviewer should judge them. | `create rule t009_r as on insert to public.t009_t do also notify t009;` gives no finding. So do `grant select on public.t009_t to authenticated with grant option;` and `grant create on schema public to authenticated;`. | Fix: add `'rules'` (`pg_rewrite where ev_class = c.oid and rulename <> '_RETURN'`) to the facts and treat a rule like a trigger in T6. Carry `is_grantable` in `acl_sql` and flag it for any grantee except the owner. Check `public`'s schema ACL (owner, plus USAGE for the expected roles; no CREATE for anyone else) the way `private`'s is checked. One plant each. |
| C4 | minor | `test_schema_self_check.py:376, 450-453, 463-464, 478-492`; `docs/process/testing.md:77` | `testing.md` says "Each rule has a mutation case". Several checks have none, so deleting them keeps the suite green: F2 owner (`:463`), F1 "expected definer missing" (`:450`), F3 `private` schema ACL (`:483-492`), F3 "private holds no relation" (`:480`), F3 "rls_probe holds no function" (`:478`), and T3's type-is-not-`uuid` branch (`:376`; only the nullability half is planted). | Replace `if function["owner"] != OWNER:` with `if False:` and run `pytest tests/tenant-isolation`: 77 passed. | Fix: add plants. `alter function private.is_business_member(uuid) owner to {owner}` (with the `t009o_` role, as in "owner changed"); `alter function private.is_business_member(uuid) security invoker`; `grant create on schema private to authenticated`; `create table private.t009_r (x int)`; `create function rls_probe.t009_f() returns int language sql as 'select 1'`; a `public.t009_t` whose `business_id` is `text not null`. Or reword the doc line. |
| C5 | minor | `test_schema_self_check.py:459-460` | Dead code. The loop only reaches sigs in `DEFINERS`, and those are all `private.` or `procrastinate.`, so `function["schema"] == "public"` can never be true. A definer in `public` is already caught by F1 and F3. | No plant can reach this line. | Remove it, or move the check to run over every definer, not just the listed ones. |
| C6 | minor | `test_schema_self_check.py:939-952` | AC 11 asks that the throwaway database's inventory equal its inventory from before the plants. The test only checks that the findings are empty and that no `t009*` schema or role exists, so a leftover that breaks no rule is missed. The Build log admits this ("no byte-for-byte before/after snapshot"). | Suppose a plant leaked `grant update on public.business_members to authenticated`. T4 allows UPDATE, so the findings stay `[]` and this test passes. A comparison of the facts would catch it, because the `acl` field changes. | Fix: read `load_facts(throwaway_db)` once before the plants (a module-scoped fixture, or the first test in the file), then assert `load_facts(throwaway_db) == before` here. The cost is about 5 lines. |
| C7 | minor | `test_schema_self_check.py:945-948` vs `:706-713` | The leftovers check matches every `^t009[os]_` role in the cluster. `test_a_persistent_role_setting_is_reported` creates a `t009s_<hex>` role **outside a transaction** and drops it a moment later. When two runs overlap (AC 26, two shells), one run's leftovers check can see the other run's committed role and fail without cause. | Start two runs about 1 s apart. Run 2's `test_the_plants_left_nothing_behind` can run while run 1 is between `create role` and `drop role`. It fails rarely and depends on timing. | Fix: give each run a module-level token, use it in both prefixes (`t009s_<token>_...`, `t009o_<token>_...`), and have the leftovers query look only for this run's names. |
| C8 | minor | `scripts/verify.sh:18` | The comment says "the Makefile belongs to another task (T009)". The Owner-approval note gives that task as T034. | Read the line. | Change it to `(T034)`. |
| C9 | minor | `test_schema_self_check.py:626`; Build log "make verify output" | AC 1 says the test "prints the classification". pytest captures the print on a pass, so it shows neither in the stage output nor in the Build log, and the criterion has no evidence. | `pytest tests/tenant-isolation -rs` shows no `tenant isolation inventory on ...` lines. | Paste the output of `pytest tests/tenant-isolation/test_schema_self_check.py -s -k finds_nothing` (both targets) into the Build log. No code change is needed. |
| C10 | note | whole diff | **Size:** about 1,400 test lines against the brief's estimate of about 520. Most of it is warranted. The 30 plants come to about 140 lines after `ruff format`, the one catalog query is about 100, and the per-rule tests carry the names the brief asks for. Small redundancy: the six per-rule tests each read the catalog again and re-assert subsets of `test_the_schema_self_check_finds_nothing`, as the brief asked. `held_by_authenticated` takes a list but always gets one table. `absent_on` has no user yet, though the brief's T7 asks for it. None of this is worth cutting. **Scope:** only the brief's files were touched (`git diff --name-only`). No new dependency or env var, and no edit to `tests/integration/*`. **Checked and fine:** fixtures are re-exported, not copied; `ACL_SQL` and `acl_violation` are imported (the grep prints nothing); the matrix runs through `create_engine` and `user_session_scope` as `aibos_api`, and the no-context case asserts `aibos_api` with no bypass and no superuser; mutations run in `begin … rollback` and roles live only inside them, except `t009s_*`, which is dropped in `finally`; the route walk uses a fake route and a stale entry; the 404 bodies are compared without `request_id`; the stage is wired with `== tenant-isolation ==` and `RESULT: fail at tenant-isolation`. No invariant is breached. | My runs: `REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 uv run --locked --all-packages pytest tests/tenant-isolation -rs` gave **77 passed, 0 skipped**, 21 s wall, with about 10 other pytest processes on the stack and 35 live `aibos_jobs_test_*` schemas, which the tolerance handled. `mypy tests/tenant-isolation` is clean, and `ruff check` is clean. With `DATABASE_URL=...@127.0.0.1:1/...` the run exits 1 with the "Run make up" message. | — |

Verdict: **changes needed.** There are two majors: C1 (AC 14 is not tested for the root, and the 23505 oracle was ruled out of scope without a decision) and C2 (the registry cannot seed a new table, so "add an entry" does not give that table its matrix). The minors should be fixed in the same pass. C3 also goes to the security reviewer.

### Security — `security-reviewer`

What I tested. I ran `uv run --locked --all-packages pytest tests/tenant-isolation -rs` and got
`77 passed`, with no skips. I ran read-only catalog queries on the shared database: role
memberships, `pg_db_role_setting`, schema ACLs, `pg_default_acl`, `pg_rewrite`, publications,
and the objects that `postgres` owns in managed schemas. I wrote a probe script
(`/private/tmp/claude-501/-Users-giladmeidan-ai-recepcionist--claude-worktrees-t009-tenant-isolation-49ec5b/cfba7742-076e-469a-9a1c-01f41ac3bc51/scratchpad/probe.py`).
It loads this module and calls `load_facts("postgres", plant)`, the harness's own
`begin; plant; inventory; rollback;`, on `real`. Each plant touches only new objects or rows it
seeds itself. Afterwards no `t009sec*` relation is left, and `public.businesses` holds 0 rows. I
granted nothing to `aibos_api` and ran no migration, reset or `make down`.

These parts held: T1 to T7, F1 to F3, Q and R as briefed, and every plant's finding. The
tolerance is as narrow as decided: exact `^aibos_jobs_test_[0-9a-f]{32}$`, `real` only, and a
finding under `CI`. On `throwaway` the same name is a finding.

These cannot pass vacuously:
- zero collected tests make pytest exit 5;
- an empty registry gives T7 findings;
- `mypy && pytest` returns pytest's status through `run_command_stage`;
- the matrix's positive controls stop "0 rows" from passing a broken query.

The dangerous role switches are caught outside the self-check. `grant service_role to aibos_api`
or `to authenticated` makes `refuse_bypass_role` (`apps/api/src/aibos_api/core/db.py:79`,
`pg_has_role(..., 'SET')`) refuse every connection, so the matrix goes red. `alter database
postgres set "request.jwt.claim.sub" = ...` fails as `postgres` ("permission denied to set
parameter"), so it is not a path.

On C3, which the code reviewer passed to me: I confirm all three paths, and I list them below
with the severities I would give them. (a) rules is S2, a major, because I showed it bypasses RLS.
(b) grant option is S3. (c) schema ACLs is S4.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | major | `tests/tenant-isolation/test_schema_self_check.py:212`, `:226-227`, `:322`; `docs/process/testing.md` ("fails closed") | In a managed schema, the self-check sees only a relation with a column literally named `business_id`, and only a function that is both `SECURITY DEFINER` and owned by `postgres`. `postgres` owns `extensions`, `_realtime` and `supabase_migrations`, holds CREATE on them, and `authenticated` and `anon` have USAGE on `extensions`. A migration can add `create view extensions.v as select business_id as b, user_id from public.business_members; grant select on extensions.v to authenticated`. The view runs as `postgres` (BYPASSRLS), so it hands every business's members to any signed-in user, and the harness stays green. "Fails closed" and "every relation is exactly one of" are untrue for these schemas. | Probe: the plant gives `new findings = []`. In the same rolled-back transaction, as `authenticated` with a stranger's claims, `select count(*) from public.business_members` is `0`, but `extensions.t009sec_v` returns the seeded business's row (`1`). A table (`extensions.t009sec_t (tenant uuid)` granted to `anon`) and an invoker function give no finding either. **Fix:** in managed schemas, make any relation, view or function owned by `postgres` (or by any role in `API_REACHABLE`) a finding, except a pinned allowlist. Today that allowlist is exactly `supabase_migrations.schema_migrations`, the only such object (checked with `relowner = 'postgres'` and `proowner = 'postgres'` across the eleven schemas). Add plants: a view in `extensions` and a function in `extensions`. Correct the `testing.md` wording. | fixed in 30bea47 + 73911fa (checked by orchestrator: managed-schema ownership finding; schema_migrations allowed on both targets, auth stubs on throwaway only) |
| S2 | major | `test_schema_self_check.py:196-199` (triggers only), `:414-416` (T6). Same as C3(a) | Rewrite rules (`pg_rewrite`) are not in the inventory. A rule's actions run with the table owner's rights, and RLS on the tables they touch is checked as the owner (`postgres`, BYPASSRLS). `create rule ... as on insert to <tenant table> do also\|instead ...` can read or write any business's rows when an ordinary user writes. The matrix does not see it, because the rule fires on A's legitimate writes, not on B's refused ones. | Probe: a tenant-shaped table gives identical findings with and without `create rule t009sec_r as on insert to public.t009sec_t do also insert into public.t009sec_log select count(*) from public.business_members`. As `authenticated` with a stranger's claims, a direct `count(*)` on `business_members` is `0`, yet after one insert the rule had written `1`: it saw every row, as the owner. **Fix:** add `'rules'` to the facts (`pg_rewrite` with `ev_class = c.oid` and `rulename <> '_RETURN'`). Make any rule on any relation in our schemas a finding (T6), with a plant. | fixed in 30bea47 (checked by orchestrator: pg_rewrite in facts, any rule a T6 finding, plant) |
| S3 | minor | `test_schema_self_check.py:112-120` (`acl_sql` drops `is_grantable`); T4 `:386-394`; F2 `:465-470`; `:535-539`. Same as C3(b) | WITH GRANT OPTION is invisible. With `grant select on public.business_members to authenticated with grant option`, any code running as `authenticated` could re-grant the table to `anon` or PUBLIC at runtime, outside migrations. EXECUTE on `is_business_member` has the same gap. | Probe: the `grant option` plant gives `new findings = []`. **Fix:** carry `a.is_grantable` in `acl_sql`, and make a grantable entry for any grantee except the owner a finding (T4, F2, X), with a plant. | |
| S4 | minor | `test_schema_self_check.py:483-492` (only `private`'s ACL is pinned). Same as C3(c) | The ACLs of the `public` and `rls_probe` schemas are not checked. After `grant create on schema public to authenticated` (or to `anon` or `aibos_api`), that role can create functions or tables in `public`. That is the start of a search-path or shadowing attack, and it widens ADR-017's "arbitrary SQL" residual. | Probe: the `public CREATE` plant gives `new findings = []`. **Fix:** pin `public`'s ACL to today's entries: `pg_database_owner` UC, and USAGE for PUBLIC, `postgres`, `anon`, `authenticated` and `service_role`. At the least, make CREATE for anyone but the owner a finding. Pin `rls_probe`'s ACL the same way until T052. | |
| S5 | minor | `test_schema_self_check.py:211` (the relkind list has no `S`); no publication facts | Two objects are not seen. A sequence in `public` granted to `anon` leaks counters (row counts). `alter publication supabase_realtime add table public.business_members` streams tenant changes to Realtime, and from then on Realtime's own authorization is a tenant boundary. | Probe: the `sequence to anon` and `publication` plants both give `new findings = []`. **Fix:** inventory sequences in our schemas outside `procrastinate` (rule Q's `ACL_SQL` already covers those), and make any grant beyond `postgres` a finding. Make "a table of ours in a publication" a finding (`pg_publication_rel`, plus `puballtables`). | |
| S6 | minor | `test_schema_self_check.py:333` (the name match comes before the `business_id` test), `:525-540` | The `rls_probe.notes` exemption is looser than the decision. It matches by name only, so a `business_id` column added to the table keeps it "test-only", out of T2 to T6. `probe_findings` ignores column grants, table grants to `aibos_api`, `authenticator` and `aibos_queue`, and the policies. | Probe: `grant select (id) on rls_probe.notes to anon` gives `new findings = []`. **Fix:** in `probe_findings`, also fail on any `column_acl`, on any grantee other than `postgres` and `authenticated`, and on a `business_id` column. Or classify a table with `business_id` as tenant before the exemption is checked. | |
| S7 | minor | `tests/tenant-isolation/test_isolation_matrix.py:249-257` | The route walk only knows path parameters, and only routes with HTTP methods. A future route that takes a business or conversation id in the query, the body or a header passes the walk silently. So does a WebSocket route such as `/v1/businesses/{business_id}/ws`: `methods` is `None`, so the comprehension drops it. The Phase 0 criterion is "by changing an ID", not "by changing a path segment". | Add to the test app either `app.add_api_websocket_route("/v1/businesses/{business_id}/ws", ...)` or a GET that takes `business_id: UUID` as a query parameter. `route_walk_failures` stays `[]` for both. **Fix:** walk `route.dependant`'s query, body and header params, and require a `ROUTE_CASES` entry for any param typed `uuid.UUID` or named `*_id`. List WebSocket and Mount routes instead of dropping them. | |
| S8 | minor | `scripts/verify.sh:32-35`; `test_isolation_matrix.py:63-69`; the `target` fixture in `tests/integration/test_businesses.py` | Locally the stage can pass with the whole `real` half skipped. That happens when `public.businesses` is absent from the shared database, or when an entry is `absent_on` real. `-rs` prints the skips but the exit is 0, so AC 24's "0 skipped" is only checked by hand. CI sets `CI` and fails instead, so this is local only. | Run the stage on a shared database that lacks the T008 migration, with no flags: it ends `RESULT: pass` with skips. **Fix:** a `pytest_sessionfinish` hook in this directory's `conftest.py` that turns any skip into a non-zero exit unless a named window flag is set. Or export `REQUIRE_BUSINESS_SCHEMA=1` inside `tenant_isolation()`. | |
| S9 | note | `test_schema_self_check.py:147-152` (T2 only checks membership of the owner) | Role memberships are not checked. `grant authenticated to anon` would give `anon` every grant and policy of `authenticated`. Limited today, because `auth.uid()` is null for anon and the Data API is off (`supabase/config.jsonc`, `api.enabled = false`). A switch to a bypass role is already refused by `refuse_bypass_role`. Suggest pinning the `pg_auth_members` rows among `API_REACHABLE`. Today: `aibos_api` belongs to `authenticated` and `aibos_queue`, and `authenticator` to `anon`, `authenticated` and `service_role`. T052's B6 and B7 cover part of this. | n/a | |
| S10 | note | `test_schema_self_check.py:351-352` | The T5 literal-true check is narrow: `using (1 = 1)` and `using (business_id is not null)` pass it. On registered tables the matrix catches a permissive SELECT or INSERT. A permissive UPDATE or DELETE is not exercised until T101's granted branch, so that branch must include "B's update matches 0 rows", as the guard's message already says. | n/a | |
| S11 | note | C1 (root insert gives 23505) | Security view of C1: the only thing it reveals is whether a UUID the attacker already holds names a business, through the primary key. No path takes a client-chosen business id into SQL: `identity/businesses.py` uses `uuid4()` on the server, and PostgREST is off. So it is not exploitable today. Record it as a residual and assert 23505 on purpose for the root, as C1 proposes. Do not try to fix it with a policy, because a key check cannot be stopped by RLS. It becomes a real oracle on the day any path accepts a client id (for example, PostgREST turned back on). | n/a | |

C2 (the registry has no seed hook) is a correctness gap that fails loud, not a hole. The fix is
needed, but the review of the T010 change must make sure the positive control is not weakened
to get a new table to pass.

Hygiene: as briefed. Mutation plants run on `throwaway` inside rolled-back transactions, and so
do the `real` tolerance plants. `t009s_*` is the only real cluster role, and it is dropped in
`finally`. Nothing is granted to `aibos_api`. C7 (the overlap race) is a flake, not a safety
problem.

Verdict: **changes needed.** S1 and S2 are two proven ways a migration can expose every
business's rows while the self-check stays green. Each minor is a small addition to
`FACTS_SQL`, with one plant.

### Tests — `qa-reviewer`

What I ran, and found sound:
- `uv run --locked --all-packages pytest tests/tenant-isolation -rs`: 77 passed, 0 skipped. With
  `REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1`: 77 passed, 0 skipped, twice. Two shells at
  once, one with the flags: both 77 passed in 13-14 s. Afterwards: no `t009*` role, database or
  schema, `public.businesses` holds 0 rows. The stage wall time is 11-20 s (AC 25 holds). I did not
  re-run the whole `make verify` (about 2.5 min, and another worktree is using the stack).
- `ruff check`, `ruff format --check` and `mypy tests/tenant-isolation` are clean. `grep -n "def
  acl_violation\|ACL_SQL =" tests/tenant-isolation` prints nothing (AC 6).
- AC 22: with `DATABASE_URL=...@127.0.0.1:1/postgres` the run exits 1 with the "Run make up"
  message. AC 23's gate: I ran `run_command_stage` (lines 17-36 of `verify.sh`) with a failing
  command: it prints `RESULT: fail at tenant-isolation` and exits 1. AC 21: no `skip_stage` line
  for T009; the only `SKIP` left is LLM replay. All 30 plants of AC 10 exist (30 collected ids).
- **Mutation run (the main check).** I deleted one rule at a time from the self-check, on a copy
  restored after each run (`git diff` is clean apart from this file), and ran the plant cases. Each of
  these turns a plant red: T1 RLS, T1 FORCE, T2 owner, T3 `uuid not null`, T3 foreign key, T3 index,
  T4 grantee, T4 privilege list, T4 column grants, T5 roles, T5 literal true, T5 `auth.uid()`, T5
  email or phone, T6 triggers, F1 extra definer, F2 `search_path`, F2 ACL, F3 function in `public`,
  Q table list, Q `business_id`, Q forbidden grants, Q `acl_violation`, probe RLS and FORCE, probe
  grants, managed-schema `business_id`, relation kind, unclassified relation, unknown schema, T7
  missing and stale entries, T2 membership and T3 root key (both only on doctored facts, see QA1),
  and the two tolerance rules (name shape, and the `CI` finding). AC 12's evidence (T1 and
  `auth.uid()` red) reproduces.
- The matrix runs as `aibos_api` through `create_engine`, has positive controls, and reads A's
  rows back by id as `postgres`. The pooled-connection leak is covered elsewhere
  (`test_auth_context.py:526-657`), so I did not ask for it here.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| QA1 | major | `test_schema_self_check.py:147-152` (`owner_members` SQL), `:161-166` (`id_is_uuid_pk` SQL); tests at `:965-983` | Two rules are proved only on doctored facts (`rel["owner_members"] = [...]`, `rel["id_is_uuid_pk"] = False`), so the SQL that produces those facts has no negative control. A broken query makes the rule dead and nothing goes red. T2's "no API-reachable role can act as the owner" is the T007 S7 rule, so this matters. The Build log says the membership half "has no SQL plant"; that is not so. | I replaced `and pg_has_role(m.oid, c.relowner, 'MEMBER')` with `and false`: `pytest tests/tenant-isolation/test_schema_self_check.py` gives **52 passed**. I replaced `'id_is_uuid_pk', exists (` with `'id_is_uuid_pk', true or exists (`: **52 passed**. | fixed in 30bea47 (checked by orchestrator: two real SQL plants, doctored tests removed) |
| | | | **Fix, both plants verified on a throwaway database in a rolled-back transaction:** add to `PLANTS` (a) `grant create on schema public to authenticated; alter table public.business_members owner to authenticated;`, expecting `public.business_members: aibos_api, authenticated, authenticator can act as its owner [T2]`. This plant needs no grant to `aibos_api`: the finding comes from role membership, and the plant is rolled back. (b) `alter table public.businesses drop constraint businesses_pkey cascade; alter table public.businesses add primary key (name);`, expecting `public.businesses: \`id uuid\` is not its primary key [T3]`. Then the two doctored-facts tests can go, or stay as extras. | | |
| QA2 | minor | `test_schema_self_check.py:459-460, 463, 476-478, 480-482, 483-492`; `docs/process/testing.md` ("Each rule has a mutation case") | Confirms and extends C4 by deleting the checks (no plant reaches them). All of these stay green with the check replaced by `if False:`: F2 owner, F2 "is in public" (dead code, C5), F3 "private holds only is_business_member" (a non-definer function in `private`), F3 "rls_probe holds no function", F3 "private holds no relation", and F3 `private` schema ACL. The ACL one is named in the brief (F3: "its schema ACL is `postgres` plus USAGE for `authenticated`"). | Each of the six replacements gives `37 passed` on the plant cases (with `-k "not real"`), so `grant usage on schema private to anon` is never reported by any test. | Fix: C4's plants, plus `grant usage on schema private to anon` (expect `schema private: ACL is`). Either add them or reword the doc line to say which rules have a mutation. |
| QA3 | minor | `test_isolation_matrix.py:90-103`, `:115-120`, `:181` | AC 16's guard is proved on fake facts only. The catalog read that feeds it (`held_by_authenticated`, a `has_table_privilege` query) never returns a non-empty set in any test. If that query is broken, the day T101 grants UPDATE the guard stays silent and the granted branch is never required. | I changed `if target.sql(` to `if False and target.sql(` in `held_by_authenticated`: the 14 non-`real` matrix cases stay green (`14 passed`). | Fix: let `held_by_authenticated` take the privilege tuple as a parameter, and add a test that calls it with `("SELECT", "INSERT")` for both registered tables and asserts both are held. That shows the query sees real grants, without granting anything. |
| QA4 | minor | `test_schema_self_check.py:628-633` | The clean-today test hard-codes the tenant set (`businesses`, `business_members`) and the test-only set (`rls_probe.notes`). The brief, the docs and the `conftest.py` docstring say a task that adds a tenant table adds a registry entry; they do not say this test must change too. T010 adds a table, so the next merge turns `test_the_schema_self_check_finds_nothing` red for two reasons at once (the registry entry and this set). T052 also has to edit the third assertion. Related to C2. | Add a registered third tenant table: the test fails on the first set even when the registry entry is right. | Fix: assert `{tenant tables} == set(registry_names)` instead of a literal (T7 already does the work), and keep the queue and test-only literals with a comment saying which task changes them. Or document the extra edit in `testing.md`. |
| QA5 | minor | `test_isolation_matrix.py:226-238` (AC 18) | `test_every_matrix_case_is_parametrized_from_the_registry` checks a hand-written tuple of five functions. A sixth matrix case added without an `entry` parameter, or left out of the tuple, is not noticed. The registry-to-matrix link is the point of AC 18. | Add `async def test_x(target, factory): ...` to the file: nothing fails. | Fix: collect every `test_*` function in the module that takes `target`, and require `entry` in its signature unless its name is in a short allow-list (the route case). |
| QA6 | minor | `test_isolation_matrix.py:157-173` | The insert case has no positive control. 42501 is also what a revoked INSERT grant or a `with check (false)` policy gives, so "B cannot insert into A" stays green even when nobody can insert, and the app is broken. The select case has the control; the insert case should have it too. | Not run, by reasoning: with INSERT revoked from `authenticated` (or `with check (false)`), B's attack gets 42501 and the matrix stays green. (T008's `test_businesses.py` has its own create cases, so this is only about what the harness proves on its own.) | Fix: add, per entry, the insert B is allowed to make (its own business or membership) and assert it works (rolled back or deleted by id), before the attack. |
| QA7 | minor | `test_schema_self_check.py:298-302`, `docs/process/testing.md` (tolerance paragraph); Build log "Not done" | Observed flake: `CI=true uv run ... pytest tests/tenant-isolation` failed 2 of 77 (`test_the_schema_self_check_finds_nothing[real]` and `test_every_relation_in_our_schemas_is_classified[real]`: "a tolerated test schema exists, and CI is set") while another worktree's queue tests held about 38 `aibos_jobs_test_*` schemas on the shared stack. The next run passed. This is the rule as briefed and GitHub's stack is private, so it is not a defect, but the builder's note only says the suite was "not run with `CI=true`". | `CI=true` while another worktree runs `tests/integration/test_job_queue.py`. | Fix: state in `testing.md` that `CI=true` on the shared laptop stack is expected to flake while other worktrees run queue tests, and that the tolerance is meant for the laptop. No code change. |
| QA8 | note | Build log AC 26; `tests/integration/test_businesses.py:67` (`DB_PREFIX = "t008_"`) | The harness reuses T008's `t008_` database prefix, so "no `t008_*` or `t009_*` database remains" cannot hold on the shared stack while any other worktree runs T008 tests (I saw `t008_...` databases from another run during my review). The check is only true on a stack nobody else uses. Part B (B8) gives each caller its own prefix. | `select datname from pg_database where datname ~ '^t00'` during another worktree's run. | None for T009. Reword AC 26 to "none left from this run" in the verification step. |
| QA9 | note | Build log AC 1, 11 | Agree with C6 and C9 (no before/after snapshot; the classification print is not in the stage output). Also `test_the_plants_left_nothing_behind` relies on file order and passes vacuously under `-k` or random order; it is a note because the plants are rolled back by construction (I read `load_facts`: `begin; plant; facts; rollback;` under `ON_ERROR_STOP`, so a broken plant fails loudly instead of leaving a half-open transaction). S8 (a local pass with skips) is also a QA concern; I agree with its fix. | n/a | |

Not found, checked: no sleeps, no wall-clock assertions and no network calls to a provider in the
new tests (the stage uses `docker exec psql` and the local Auth stack only); every plant runs in
a rolled-back transaction, and the only committed cluster object is `t009s_<hex>`, dropped in
`finally` (C7 covers the overlap flake). The `real` tolerance plant uses fixed and random schema
names inside a rolled-back transaction, and two simultaneous runs did not clash. Every plant's
expected text names its rule tag, and each mutation above turned its own plant red, so the plants
are not passing by another rule.

Verdict: **changes needed.** One major (QA1: two rules have SQL that no test can fail). The
minors are small additions of plants or one assertion each. The mutation run shows the other
rules, and the matrix's select, insert, update, delete and no-context cases, would go red if
broken; the gaps are QA1 to QA3 above.

---

## Verification — written by `verifier`

Verified at head `cf6b4fd` on 2026-11-29, Node 24, shared stack up and used by other worktrees at the
same time (a `t034` pytest run was live). Part A only (AC 1 to 27). Nothing was fixed, pushed or
merged. Raw logs: `/private/tmp/claude-501/v1.log` (green gate), `v2.log` (planted failure).

**Gate**
```
$ /usr/bin/make verify        (2:27 wall)
== test ==            643 passed, 1 warning in 54.81s   (web: 372 passed, ui: 12, api-contracts: 5)
== secrets ==         no leaks found
== integration ==     405 passed, 1 skipped, 1 warning in 55.66s
== tenant-isolation == Success: no issues found in 3 source files
                       105 passed, 1 warning in 17.56s
== contract-check ==  in sync
== LLM replay ==      SKIP LLM replay - not implemented yet, delivered by T104
== build ==           (next build ok)
RESULT: pass
```
The one integration skip is the existing HS256 skip (T042, as the Build log says), not this task's.
The only `SKIP` stage line is LLM replay (T104). `make verify` was run twice; run 2 was the planted
failure (AC 23); no `test_job_queue.py` flake appeared in either.

```
$ REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 uv run --locked --all-packages pytest tests/tenant-isolation -rs -v
======================= 105 passed, 1 warning in 17.49s ========================    (0 skipped, no SKIP lines; 19.0 s wall)
```

**Per criterion** (collected IDs are in `tests/tenant-isolation/test_schema_self_check.py` and `test_isolation_matrix.py`)

- AC1 pass: `test_the_schema_self_check_finds_nothing[throwaway]` and `[real]` pass; the printed classification is
  tenant `public.businesses (root, id)` and `public.business_members (business_id)`, queue x4 (`procrastinate_events`,
  `_jobs`, `_periodic_defers`, `_workers`), test-only `rls_probe.notes (test-only, dropped by T052)`, and on real
  `tolerated aibos_jobs_test_* schemas: 0`.
- AC2 pass: `test_every_relation_in_our_schemas_is_classified[throwaway|real]`; plant `an unlisted table` is found.
- AC3 pass: `test_every_tenant_table_follows_the_tenant_rules[throwaway|real]`.
- AC4 pass: `test_every_tenant_table_has_an_isolation_case[throwaway|real]` and
  `test_the_registry_check_reports_a_missing_and_a_stale_entry`. Re-shown by AC23 below: a registry without
  `public.business_members` gives `public.business_members: no isolation case in the registry [T7]`.
- AC5 pass: `test_the_definer_functions_are_exactly_the_two_expected[x2]`, `test_public_and_private_hold_no_other_function[x2]`.
- AC6 pass: `test_the_queue_schema_is_not_tenant_data_and_its_acls_match_t019[x2]`.
  `grep -n "def acl_violation\|ACL_SQL =" tests/tenant-isolation` prints nothing (exit 1); line 46 of
  the self-check file imports `ACL_SQL, acl_violation` from `tests.integration.test_queue_schema`.
- AC7 pass: `test_no_role_setting_for_aibos_api_or_aibos_queue` and `test_a_persistent_role_setting_is_reported`.
  After all runs `pg_roles` has no `t009*` role.
- AC8 pass: plant `unknown schema` found; `test_the_throwaway_target_tolerates_nothing`.
- AC9 pass: `test_real_target_tolerates_only_the_named_throwaway_schemas`.
- AC10 pass: `test_each_planted_violation_is_found` has 53 plants, all pass, a superset of the brief's 21
  (for example `rls off`, `force off`, `business_id nullable`, `no foreign key`, `no index`, `owner changed`,
  `grant to anon`, `column grant`, `policy to public`, `bare auth.uid()`, `email policy`, `using true`, `trigger`,
  `view in public`, `second definer in private`, `search_path reset`, `execute to anon`, `function in public`,
  `fifth queue table`, `usage on procrastinate`, `unknown schema`).
- AC11 pass: `test_the_plants_left_nothing_behind` passes; after the runs no `t009*` role, no `t009*` or `t008*`
  database of ours, no `t009_unknown` schema (queries under AC26). Not a byte-for-byte snapshot, as the Build log says.
- AC12 pass, reproduced by me. Check removed at `test_schema_self_check.py:528` (`if False and len(AUTH_UID...`):
  `FAILED ...test_each_planted_violation_is_found[bare auth.uid()]`. Check removed at line 737
  (`if False and not (rel["rls"] and rel["force"])`): `FAILED ...[rls_probe loses force]`. That is the rls_probe
  copy of the rule, not T1 on tenant tables; T1 itself was shown red by the AC23 run's different mutation
  and by the Build log's own T1 paste, which I did not re-run. Result `2 failed, 72 passed`; reverted, `git status` clean.
- AC13 pass: `test_b_cannot_select_a_s_rows[throwaway|real-public.businesses|public.business_members]` (4).
- AC14 pass: `test_b_cannot_insert_into_a_s_business[...]` (4). Also `test_pinned_b_naming_a_s_business_id_on_insert_gets_23505_a_residual_oracle` (2) pins a known residual.
- AC15 pass: `test_update_and_delete_are_refused_while_not_granted[...]` (4).
- AC16 pass: `test_a_table_that_grants_update_or_delete_needs_its_granted_case` (4) and
  `test_the_granted_branch_guard_names_the_table_and_the_missing_case`.
- AC17 pass: `test_without_a_context_every_operation_is_refused[...]` (4).
- AC18 pass: the 4 matrix cases above are each collected as 2 targets x 2 tables, from the registry
  (`test_every_matrix_case_is_parametrized_from_the_registry`).
- AC19 pass: `test_every_route_with_a_path_parameter_has_a_wrong_business_case`.
- AC20 pass: `test_b_gets_the_same_404_for_a_s_business_as_for_a_missing_one[throwaway|real]`.
- AC21 pass: `scripts/verify.sh:49` is `run_command_stage tenant-isolation tenant_isolation`; the only `skip_stage` is
  `"LLM replay" T104`. The gate printed `== tenant-isolation ==` then the mypy line and the pytest summary.
- AC22 pass:
  ```
  $ DATABASE_URL=postgresql://aibos_api:x@127.0.0.1:1/postgres uv run --locked --all-packages pytest tests/tenant-isolation -rs -q
  ! _pytest.outcomes.Exit: integration: cannot reach Postgres at 127.0.0.1:1 (OperationalError). Run make up (the stack must be running). !
  exit=1
  ```
  Stack was not touched. Extra: a wrong password on the live port (`...:wrong@127.0.0.1:54322/postgres`) gives the same
  "cannot reach Postgres ... Run make up" line, which is misleading for an auth failure (minor, not a criterion).
- AC23 pass: deleted the `IsolationEntry("public.business_members", ...)` line from `conftest.py`, ran `/usr/bin/make verify`:
  ```
  == tenant-isolation ==
  E  Left contains one more item: 'public.business_members: no isolation case in the registry [T7]'
  =================== 5 failed, 88 passed, 1 warning in 13.23s ===================
  RESULT: fail at tenant-isolation
  ```
  Reverted with `git checkout`; `git diff` is 0 lines.
- AC24 pass: 105 passed, 0 skipped (above). CI's run of the stage: not verified, nothing was pushed.
- AC25 pass: stage alone 19.0 s wall (`time`), 23.1 s and 22.6 s with two at once; whole `make verify` 2:27.
- AC26 pass, with one note:
  - Databases: no `t009*` database. One `t008_1795909952_ab9c06cb` database existed right after my runs; its name timestamp is 01:52:32, 33 s before
    I looked, with a `t034` worktree pytest running, and it was gone on the later check. It is another worktree's, not a leftover of this run.
  - Roles: `select rolname from pg_roles where rolname ~ '^t009|^t008'` returned no rows (twice).
  - Businesses: `select count(*) from public.businesses` is 0 (and `auth.users` 0) on the real database after the runs.
  - Migrations: `pnpm exec supabase migration list` shows six migrations, local equal to remote, newest `20261128190330`; the branch diff has no `supabase/` file.
  - Two runs at once: both `105 passed` (`rc1=0`, `rc2=0`).
  - Observation: while other worktrees ran queue tests, 41 live `aibos_jobs_test_*` schemas were on the shared database
    (the Q7 tolerance case); my tenant-isolation runs still passed and later the count was back to 0 and 1.
- AC27 pass: `docs/process/testing.md` has a "Tenant-isolation harness (T009)" section (self-check, stage wiring, tolerance); the Build log "Not done" list carries the proposed lines for the skill, the rule and the board rows.

**Two things the brief did not list**
1. Two stage runs at once on the shared stack (above): both green, 21 s each.
2. A wrong database password on the live port (above): it fails, never skips, but the message blames the stack being down.

**Totals:** 27 criteria: 27 pass, 0 fail. Unverified pieces inside them: CI's own 0-skip run (AC24, nothing pushed) and
the Build log's T1 mutation paste (AC12, I reproduced a different pair of mutations instead).

Definition-of-done lines not met (those that depend on later steps, not on the code):
- Pull request merged with green CI, board row `done`, Outcome section: not yet, by design.
- `security-reviewer` findings closed: the Review section records the fixes in `30bea47`; I did not re-review them.
- Every other line that applies (criteria shown with evidence, `make verify` pass pasted, tests added, nothing outside
  scope: the branch touches only `docs/process/testing.md`, `scripts/verify.sh`, `tests/tenant-isolation/*` and this
  file; no secrets: `make secrets` found no leaks; docs updated): met.

---

## Outcome — written by the orchestrator

*Draft by the T009 task session (workflow.md "One orchestrator, several task sessions"). The
orchestrator fills "Merged as", the CI run URL, and writes the board rows and handoff lines.*

- Merged as: pull request #39 (squash), by the orchestrator, 2026-11-29, after bringing in `main` at 09a5929 (T024, T044, T034).
- Follow-up tasks created (orchestrator): T052 (Part B), T057 (`businesses.id` on insert), T058 (`make tenant-isolation`), T059 (`aibos_jobs_test_*` schemas), T060 (route walk, S7); notes added to T010, T047 and T101 (registry; T5 roles; granted branch and S10). The proposed `db-migration` skill step and `database.md` line were applied, and the skill's step 6 now matches the throwaway-database rule.
- What works now: `make verify` runs a real `tenant-isolation` stage (no SKIP; the only SKIP left is
  LLM replay, T104). It fails the build when a business-data table breaks the tenant rules (RLS +
  FORCE, owner exactly `postgres` with no API role a member of it, `business_id` NOT NULL + FK +
  leading index, ACL, policies, no triggers or rewrite rules), when a table has no isolation case in
  the registry, when anything in our schemas or the Supabase-managed schemas is unaccounted for
  (incl. the `procrastinate` queue tables and T019's ACL allowlist, `private.is_business_member`,
  sequences, publications, role memberships, `pg_db_role_setting`), or when user B can read or change
  business A's rows through the API's database path or a route by changing an ID. 53 planted
  violations are each found. Stage: ~19 s; 105 passed, 0 skipped.
- No migration in this task; nothing to apply to the shared DB. **Real-DB pass** (from this worktree,
  stack up, Node 24): `REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 uv run --locked --all-packages
  pytest tests/tenant-isolation -rs` → `105 passed`, 0 skipped (an undeclared skip fails the run);
  then `/usr/bin/make verify` → `RESULT: pass` (integration's one skip is the existing HS256 skip,
  T042). Under `CI=true` on the shared laptop stack, the `real` self-check fails while another
  worktree's `aibos_jobs_test_*` schemas are live — by design (Q7); run it with `CI` unset locally.
- **Merge-order note:** any task that adds a tenant table and merges after T009 (T010, T047, T101)
  must add its entry to `REGISTRY` in `tests/tenant-isolation/conftest.py`, or `make verify` goes red.
  That is intended.
- Residual recorded: `authenticated` can choose `public.businesses.id` on insert, so a duplicate-id
  insert returns 23505 and reveals that a UUID the caller already holds names a business. Not
  exploitable today (server-generated `uuid4()`, no route takes a client id, PostgREST off). Pinned by
  `test_pinned_b_naming_a_s_business_id_on_insert_gets_23505_a_residual_oracle`, which goes red when
  it is closed.
- Proposed follow-up rows (for the orchestrator to write on the board):
  - **T052** — Part B of this brief (drop `rls_probe` migration, T006 auth-context tests onto
    `public.businesses`, throwaway fixture refuses cluster-wide statements before applying, full
    cluster snapshot incl. `pg_db_role_setting`, shared fixture module, ADR-017 status). `schema`
    `security`, depends on T009. It removes the self-check's `rls_probe` exemption.
  - **New** — "`authenticated` cannot choose `public.businesses.id` on insert (column-level INSERT
    grant without `id`, or a narrow create function), so a duplicate-id insert can't reveal that a
    business exists; T009's pinned 23505 test flips to 42501". `schema` `security`, depends on T009.
  - **New** — "add a `make tenant-isolation` target and switch `verify.sh` to `run_stage` (after
    T034)".
  - **New** — "find why `aibos_jobs_test_*` schemas (one holding `t033_writes` with `business_id` and
    no RLS) are left on the shared DB, and make those tests clean up". Counts seen: 0 by the builder
    at its checks; 35 (reviewer) and 41 (verifier) live at moments while other worktrees ran, back to
    0–1 later — so they may be in-flight rather than leaked; the row should confirm.
  - **New** — "route walk: also walk query, body and header parameters typed `UUID` or named `*_id`,
    and list WebSocket and Mount routes instead of dropping them" (security S7).
  - **New / into T101** — "T5 beyond the literal `true` (`using (1 = 1)`, `business_id is not null`
    pass today); T101's granted UPDATE/DELETE branch must include 'B's update matches 0 rows'"
    (security S10).
  - **Notes on existing rows:** T010, T047, T101 — "register the table in the tenant-isolation
    registry"; T047 — "widen rule T5's policy roles explicitly for the job principal"; T101 — "add the
    matrix's granted UPDATE/DELETE branch with the first table that grants them".
- Proposed HANDOFF line: "T009 merged: `make verify` now runs the tenant-isolation stage (105 tests,
  ~19 s). A task adding a tenant table must register it in `tests/tenant-isolation/conftest.py`
  `REGISTRY`. Next: T052 (drop `rls_probe`, fixture hardening) holds the batch's migration slot."
- Docs, rules or skills changed because of what we learned: `docs/process/testing.md` ("Tenant-
  isolation harness (T009)"). Proposed, not edited (outside this task's area): `db-migration` skill
  step 4 "register the table in the isolation registry; `make verify` fails without it";
  `.claude/rules/database.md` "views, materialized views and partitioned tables are findings until
  the harness is taught them".
- Size: ~1,950 test lines against the ~520 estimate; accepted by the orchestrator without a further
  split.
- Minor seen in verification, not fixed: a wrong DB password on the live port gives the same
  "cannot reach Postgres … Run make up" message (fails, never skips; wording only).

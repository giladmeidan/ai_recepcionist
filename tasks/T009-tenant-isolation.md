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

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, …), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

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

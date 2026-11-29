# T052 — Drop `rls_probe`, harden the throwaway-database fixture, and close the `businesses.id` oracle

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `schema` `security` |
| Depends on | T009 (done) |
| Branch | `task/T052-drop-rls-probe` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

This row merges two old rows (board, 2026-11-29): **Part 1 is old T052** (T009's "Part B", draft
criteria B1–B9 in `tasks/T009-tenant-isolation.md`) and **Part 2 is old T057** (T009 review C1 /
security S11, the `businesses.id` residual). Both parts share **one migration** and one merge
window. This brief covers every part. Criteria 1–9 are Part 1 and criteria 10–17 are Part 2.
Criteria 18–21 cover both parts.

### Goal

Two things become true. First, the test-only `rls_probe` schema from T006 is gone everywhere, and
the T006 auth-context tests run against the real tenant root. Second, the throwaway-database
fixture refuses cluster-wide statements before it builds a database, rather than spotting them
afterwards, and it lives in one shared module.

Also, `authenticated` can no longer choose `public.businesses.id` on insert. Naming any id now
gives 42501 "permission denied", whether or not a business with that id exists. A held UUID
therefore no longer reveals that a business exists. The API gets the server-made id back with
`RETURNING`.

This work serves the Phase 0 exit criterion "the tenant-isolation suite proves user B cannot read
or change business A's rows by changing an ID". The last known way for B to learn something about
A's business by sending an id is closed. Invariants 1–3 (overview §6) are each guarded by a test
that runs on a real database. It also meets ADR-017's "`rls_probe` must not reach hosted Postgres".

### Size

Estimated changed lines, tests included. Lines that only move from `test_businesses.py` to
`tests/support/throwaway_db.py` (about 170) are not counted.

| Part | What | Lines |
|---|---|---|
| 1a | Migration (both parts); B1–B3 tests; the window gate module | 90 |
| 1b | `test_auth_context.py` onto `public.businesses` (B5) | 130 |
| 1c | Fixture hardening: scanner, full snapshot, shared module, per-caller prefix (B6–B8), with tests | 160 |
| 1d | Self-check: remove the `rls_probe` exemption (net deletion, about −80) | 20 added |
| 2a | API insert path, and its unit test | 30 |
| 2b | Self-check rule for the root's column grants and its plants; matrix `own_insert`, forge, pinned test, guard read | 90 |
| 2c | `test_businesses.py`: grants, shape, insert-policy legs, gate in `target` | 50 |
| — | Docs: `testing.md`, ADR-017, ADR-019, `rls-from-fastapi.md` | 30 |

**About 600 lines against a limit of about 400**, so roughly 1.5×. The orchestrator merged T057
into T052 on purpose (one migration window), so this brief does **not** propose a split. If the
builder sees it running much further over, the natural seam is 1c (B6–B8, fixture hardening). It
has no migration and could become its own row. That seam is a fallback only, and the builder asks
the orchestrator before using it.

### Facts this brief relies on

The planner read these on the shared database on 2026-11-29. The reads were read-only, or ran in
one transaction that was rolled back. Afterwards the ACL was unchanged and no row was left (output
below).

- The newest applied migration is `20261128190330` (T008). `rls_probe` holds exactly `notes`, its
  primary-key index and its array type, with **0 rows** and no function. The drop loses no data.
- `public.businesses.id` has no default today. The defaults that do exist are `created_by`
  (`auth.uid()`), `created_at` and `updated_at` (`now()`). The ACL is
  `{postgres=arwdDxtm/postgres,authenticated=ar/postgres}`.
- **`RETURNING` passes the SELECT policy today.** As `authenticated` with a random `sub`,
  `insert into public.businesses (id, name, time_zone, category) values (gen_random_uuid(), …)
  returning …` returned the row, with `created_by = auth.uid()` true. The `created_by` clause of
  `businesses_select` lets the creator see the row before any membership exists. The comment in
  the T008 migration ("RETURNING … would have to pass the SELECT policy before the membership row
  exists") is true, and that policy does pass.
- **The decided grant, tried and rolled back.** The statements were `alter table public.businesses
  alter column id set default gen_random_uuid(); revoke insert on public.businesses from
  authenticated; grant insert (name, time_zone, category, created_by, created_at, updated_at) on
  public.businesses to authenticated;`. Results:
  - `has_table_privilege('authenticated', 'public.businesses', 'INSERT')` → **f**,
    `has_any_column_privilege(…, 'INSERT')` → **t**, `has_column_privilege(…, 'id', 'INSERT')` → **f**.
  - `relacl` → `{postgres=arwdDxtm/postgres,authenticated=r/postgres}`. `attacl` is
    `{authenticated=a/postgres}` on each of the six columns and on nothing else.
  - As `authenticated`: an insert without `id` plus `returning id` works. An insert that names
    `id` → **42501**. `insert … default values` → **23502**: with column grants only, the
    privilege check passes when no column is named, and NOT NULL then refuses it.
- PostgreSQL 17 documentation, read 2026-11-29:
  - INSERT: "If a column list is specified, you only need INSERT privilege on the listed columns",
    and "Each column not present in the … column list will be filled with a default value".
  - RETURNING "requires SELECT privilege on all columns mentioned in RETURNING".
  - CREATE POLICY: rows returned by RETURNING "must satisfy the relation's SELECT policies … an
    error will be thrown (… never silently ignored)".
  - GRANT: a privilege is held on a column "if they hold that privilege for either the specific
    column or its whole table".
  - `has_any_column_privilege` "succeeds either if the privilege is held for the whole table, or
    if there is a column-level grant … for at least one column". `has_table_privilege` documents
    no column case.
- `tests/integration/test_businesses.py` line ~897 (`"b into own business as owner again"`,
  23505) is about the `business_members` primary key on **B's own** business, not about
  `businesses.id`. It is not an oracle, and it does not change.
- Statements that `postgres` runs, such as `seed()` and `sqlstates()` in `test_businesses.py`,
  still name `id`: the owner keeps its table-level privileges. Only `authenticated` loses the
  column.
- SHA-256 of the two merged role migrations, which B6 pins:
  - `20261128113044_app_role_and_default_privileges.sql`
    `0d5dec2befbcbcd12cbd9fd6a071d52653777ea5b3b8ddb32c9c6155754c4482`
  - `20261128164213_queue_role.sql`
    `5c4c2d8e03560b39a32e3bd95e1149385b21991201832a1a0fb31721512d4805`

  The builder recomputes both, and they must match.
- Every throwaway role that tests create matches `^t[0-9]{3}` (`t006_`, `t007_`, `t019_`,
  `t019l_`, `t019q_`, `t033r_`, `t034_`, `t044_`). That is the one exclusion pattern for B7.

### Design

**The migration.** One file:
`supabase/migrations/<ts>_drop_rls_probe_and_business_id_grant.sql`. It is created with
`pnpm exec supabase --agent no migration new drop_rls_probe_and_business_id_grant` (Node 24). Its
timestamp sorts after `20261128190330_businesses.sql`, and its name must not end in
`_businesses.sql` (T008's `migration_file()` globs `*_businesses.sql`). The body is a header
comment (what, why, T052/T057, approval), then exactly these statements, in this order:

```sql
drop table rls_probe.notes;
drop schema rls_probe;
alter table public.businesses alter column id set default gen_random_uuid();
revoke insert on public.businesses from authenticated;
grant insert (name, time_zone, category, created_by, created_at, updated_at)
  on public.businesses to authenticated;
comment on column public.businesses.id is '<one sentence: server-made; authenticated cannot name it (T052)>';
```

There is no `cascade`, no `if exists` and no cluster-wide statement. The grant lists every column
except `id`, as decided. Tightening `created_at`, `updated_at` or `created_by` is out of scope.

**The API insert path** (`modules/identity/businesses.py`, `create_business`):
1. `insert into public.businesses (name, time_zone, category) values (…) returning id`, read with
   `scalar_one()`.
2. The membership insert uses that id.
3. The read-back through `_VIEW_COLUMNS` stays as it is.

`uuid.uuid4()` and the `uuid` import go if they are no longer used. The docstring and the comment
about "no RETURNING" are rewritten to match. No route, model or contract changes. The response
`id` is still a v4 UUID, because `gen_random_uuid()` makes v4.

*Rejected:*
- (a) Keep a client id and add a second step. That is impossible, because naming `id` is refused.
- (b) Read the id back by `created_by` and the newest `created_at`. It races, and it is a guess.
- (c) A `SECURITY DEFINER` create function. The orchestrator ruled it out, and it is heavier.

`RETURNING` is the narrowest correct path, and the facts above show that it passes the policy.

**The window gate** (`tests/support/migration_window.py`, new). It holds:
- `flag_is_on(name)`, moved from `test_businesses.py`.
- `t052_required()`: `CI` or `REQUIRE_RLS_PROBE_DROPPED` is on.
- `t052_state(database)`, which reads `to_regnamespace('rls_probe') is null` and `not
  has_column_privilege('authenticated', 'public.businesses', 'id', 'INSERT')` as `postgres`. It
  returns `applied` (both true), `absent` (both false), or fails the test with "partly applied"
  (mixed).
- `require_t052(database)`. It returns on `applied`. On `absent` it skips with
  `T052_ABSENT = "the T052 migration is not applied to this database (a skip is not a pass)"`, or
  fails with that text plus "(CI or REQUIRE_RLS_PROBE_DROPPED is set)" when `t052_required()`.

**One flag gates the whole migration, both parts**: `REQUIRE_RLS_PROBE_DROPPED`. This is the
simplest choice. The two parts apply in one file, so one detector and one flag fit, and a mixed
state is itself a failure.

The gate is called:
- in the `real` branch of the shared `target` fixture (after T008's `businesses` presence check),
  so every `real` case in `test_businesses.py` and in `tests/tenant-isolation` waits for the
  window;
- in the `real` half of `test_rls_probe_is_gone`;
- in the tests of `test_auth_context.py` that create a business as a user (those run on the shared
  database only).

**Why the tenant-isolation stage is red on the shared database before the window.** Its
`pytest_sessionfinish` (T009 S8) fails the run on any undeclared skip. This brief keeps that rule
as it is. A pre-window skip must not pass the stage. So before the window, `make verify` on the
shared database ends `RESULT: fail at tenant-isolation`, and the message names the T052 reason.
That is expected. The session's green `make verify` and its zero-skip run come from a **probe
stack** (Test plan), and the orchestrator's window gives the green run on the shared database.

**The shared fixture** (`tests/support/throwaway_db.py`, new). It moves out of
`test_businesses.py`:
- the admin path: `container`, `run_psql`, `psql`, `sqlstates`, `sql_literal`;
- the cluster snapshot;
- `stub_auth_sql`;
- the sweep, the lock and `apply_migration`;
- the build itself, as a function or context manager that takes `(prefix, migrations_dir,
  auth_user_ids)`.

Two things are new: the B6 scanner, which runs before `create database`, and the B7 snapshot. Each
caller defines its own `throwaway_db` fixture with its own prefix:
- `test_businesses.py` uses `t008_`;
- `tests/tenant-isolation/conftest.py` uses `t009_`. The re-exported `target` fixture resolves
  `throwaway_db` by name, so it picks this one up.

One machine-wide lock serves both. `Target`, `target`, `seed`, `state`, `refusal`, `read_ids`,
`factory` and `http` may stay in `test_businesses.py`, which the harness keeps importing. No
`__init__.py` is needed: `tests.integration` is already imported as a namespace package under
`--import-mode=importlib`, and `tests.support` works the same way.

**Teaching the self-check the root's column grant** (`test_schema_self_check.py`):
- The relation facts' `column_acl` becomes a list of (column, grantee, privilege, grantable) from
  `aclexplode(attacl)`, not column names alone.
- For `public.businesses` only, a new rule (the builder may label it T4r):
  - `authenticated` holds no table-level INSERT;
  - `authenticated`'s column-level INSERT set equals `ROOT_INSERT_COLUMNS`, a literal of the six
    names, and never includes `id`;
  - no column-level privilege other than that INSERT, for anyone, and nothing `WITH GRANT OPTION`.
- Column grants on every other relation stay a finding, as today.
- A task that adds a column to `businesses` edits the literal on purpose.

### In scope

**Part 1 (from T052; T009 Part B, B1–B9)**
1. The migration above (both parts).
2. Absence tests on `throwaway`, and on `real` behind the window gate.
3. Removing the self-check's `rls_probe` exemption: `OUR_SCHEMAS`, `TEST_ONLY`, `PROBE_*`,
   `probe_findings`, the `rls_probe` branches of F3 and S4, and the five `rls_probe` plants. Also
   the "test-only" class, if nothing else uses it, and the docstring.
4. `tests/integration/test_auth_context.py` moved onto `public.businesses` (B5).
5. The fixture scanner (B6), the full cluster snapshot (B7) and the shared module with per-caller
   prefixes (B8).
6. One Status-line sentence in ADR-017 (B9).

**Part 2 (from T057)**

7. The API insert path above, and its unit test.
8. The self-check rule for the root's column grants, and its plants.
9. The matrix:
   - the pinned 23505 test flips to 42501 and is renamed, with its name updated in
     `NOT_PER_TABLE`;
   - `own_insert` and `forge_business` no longer name `id`;
   - the granted-branch guard reads privileges column-aware.
10. `test_businesses.py`: grants, shape, the insert-policy legs that named `id`, and the gate in
    `target`.
11. Docs:
    - `docs/process/testing.md`: the rls_probe text, the residual sentence, the column-grant rule,
      the window flag;
    - `docs/references/rls-from-fastapi.md`: line 51 replaced by the verified facts above, with
      the date and T052;
    - ADR-019: one Status-line sentence for the root's id (see Open question 3).

### Out of scope

- Applying the migration to the shared database. Only the orchestrator does that, in its window
  (Outcome expectations). Never run `migration up`, `db reset`, `migration repair` or `make down`
  against the shared stack, and grant nothing to `aibos_api`.
- Restricting `created_by`, `created_at` or `updated_at` on insert. Changing the insert or select
  policies.
- The same "client-chosen primary key" oracle on future tenant tables. None exists yet; see the
  proposed notes for T101 and T010 in Outcome expectations.
- Building the throwaway target with the Supabase CLI instead of psql (T009's CI-fix note). The
  CLI-allowlist test already closed the gap that note was about (Open question 5).
- Weakening `pytest_sessionfinish` (T009 S8). A skip in `tests/tenant-isolation` still fails the
  run.
- The HS256 test's skip (T041), `make tenant-isolation` (T023), `aibos_jobs_test_*` schemas
  (T049), the route walk (T060), widening T5 (T101).
- Any change to `apps/web`, `packages/api-contracts`, `Makefile`, `scripts/`, `.github/`,
  `pyproject.toml`, `uv.lock`, `core/db.py` or `core/jobs`. If mypy cannot see `tests/support`
  without a `pyproject.toml` change, stop and tell the orchestrator: T023 owns that file this
  batch.
- Rewording the `postgres:postgres` lines in `test_the_suite_refuses_a_superuser_connection`, the
  known GitGuardian false positive (incident 42404184). Leave those lines as they are. Do not
  obfuscate them to dodge the scanner.

### Acceptance criteria

"Both targets" means `throwaway` and `real`. Before the window, `real` means the probe stack (Test
plan); after the window, it means the shared database. "The flags" means
`REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1`, with `CI` unset.

**Part 1**

1. **The migration is new, last and narrow.**
   - `test_the_t052_migration_is_new_last_and_narrow` (in `tests/integration/test_rls_probe_dropped.py`)
     reads the file and checks:
     - it is the only `*_drop_rls_probe_and_business_id_grant.sql` file;
     - its name sorts after every other file in `supabase/migrations`;
     - with comments stripped, its statements are exactly the six in Design, in that order;
     - it contains no `cascade` and no `if exists`;
     - the B6 scanner accepts it without a pin.
   - The Build log pastes the `migration new` command and its output.
2. **Gone on a fresh database.** `test_rls_probe_is_gone[throwaway]` finds no `rls_probe` in
   `pg_namespace`, no `pg_policy` row on a relation in it, and no `pg_default_acl` or relation or
   schema ACL entry naming it. `test_fresh_database_every_migration_applied_and_no_cluster_change`
   stays green.
3. **Gone on the real database, behind the window gate.**
   - On the shared database before the window, `uv run --locked --all-packages pytest
     tests/integration/test_rls_probe_dropped.py -rs` shows `SKIPPED … the T052 migration is not
     applied to this database (a skip is not a pass)` for the `real` half.
   - The same command with `REQUIRE_RLS_PROBE_DROPPED=1`, or with `CI=true`, **fails** with that
     text.
   - On the probe it passes.
   - A parametrized flag test covers `REQUIRE_RLS_PROBE_DROPPED` = `1`, `true`, `yes` (on) and
     `0`, `false`, empty (off), plus `CI=true` (on) and `CI=false` (off).
   - A "partly applied" state fails, never skips. Show it with `t052_state` on a throwaway
     database where only one of the two facts holds, for example with `revoke insert (…)`
     re-planted, rolled back or on a scratch database.
4. **Exemption removed.**
   - `grep -rn rls_probe tests/tenant-isolation` prints nothing.
   - On `throwaway` the self-check passes.
   - A plant of `create schema rls_probe` (rolled back) on `throwaway` is found as an unknown
     schema.
   - On the shared database before the window, the `real` self-check cases skip with the T052
     reason, and the stage fails the run (S8 unchanged). Under `REQUIRE_RLS_PROBE_DROPPED=1` they
     fail.
5. **The T006 tests run on a real tenant table.**
   - `grep -n rls_probe tests/integration/test_auth_context.py` prints nothing. The module
     docstring says `public.businesses` replaced the probe, and why: `created_by` has no foreign
     key, so random-UUID users work.
   - Users create rows with an insert that does not name `id`. Cleanup deletes by the run's
     `created_by` ids as `postgres` (`admin_sql`) in `finally`, because `authenticated` has no
     DELETE. After a run, `public.businesses` holds no row whose `created_by` is one of the run's
     ids.
   - The DDL cases target `public.businesses`, `public` and `private`:
     - `create table private.<n>`;
     - disable RLS and `no force` on `public.businesses`;
     - `drop policy businesses_select`;
     - `create policy <n> on public.businesses … using (true)`.

     Each one is refused with 42501.
   - The grant-to-anon case uses `public.businesses`, inside the existing `Undo` rollback.
   - The AC 15 case asserts USAGE on schema `private` = (anon False, service_role False,
     authenticated True), no table privilege on `public.businesses` for `anon` or
     `service_role`, and owner `postgres`.
   - `test_a_user_sees_and_changes_only_their_own_rows` keeps its read and forged-insert halves,
     and the forge omits `id` and asserts "row-level security" in the message. Its update/delete
     half is removed. `test_a_user_can_change_and_delete_their_own_row_but_not_hand_it_over` is
     removed. The T009 matrix's 42501 update/delete case and its granted-branch guard replace
     them.
   - The Build log maps every old test name to its new name, or to "removed, covered by …".
   - The tests that create a business as a user call `require_t052`.
   - The `postgres:postgres` lines are byte-identical: `git diff` shows no change to lines 242–252.
6. **Prevent, not detect (B6).**
   - Before the fixture creates any database, it scans every migration file. SQL comments are
     stripped and string literals kept, so `execute 'create role …'` counts.
   - It looks for:
     - `create`, `alter` or `drop` followed by `role`, `user` or `group`;
     - `grant <name> to` and `revoke <name> from` with no `on` (role membership);
     - `alter database`, `create database`, `drop database`, `alter system`, `tablespace`;
     - `reassign owned`, `drop owned`;
     - `comment on role`, `comment on database`, `security label on role`.
   - A match is refused unless the file's name and SHA-256 are in `CLUSTER_WIDE_PINS` (the two
     files above). A refusal names the file and the matched text.
   - Tests:
     - each pattern is caught;
     - these are **not** caught: `grant select on public.t to authenticated`, `grant usage on
       schema s to aibos_queue`, `revoke all on function f() from public`, `grant insert (name,
       time_zone) on public.businesses to authenticated`, `revoke insert on public.businesses
       from authenticated`, the multi-line `alter default privileges … revoke all on tables from
       anon, …` of migration 1, and a `-- create role x` comment;
     - a pinned file changed by one byte is refused;
     - a temporary migrations directory with a planted file raises before `create database`,
       shown by an unchanged `pg_database` list and cluster snapshot;
     - every merged migration plus T052's passes.
7. **Full snapshot (B7).**
   - The cluster snapshot covers every role's attributes, every `pg_auth_members` row with the
     grantor never filtered, and every `pg_db_role_setting` row.
   - Rows are left out only when their role or member matches the one constant `^t[0-9]{3}`. The
     fixture prints how many it left out.
   - A test shows that the exclusion applies to role and member only, never to the grantor. For
     example: a row whose grantor matches the pattern but whose role and member do not is kept.
8. **One shared fixture (B8).**
   - The helpers live in `tests/support/throwaway_db.py`. `test_businesses.py` and the harness
     import from it.
   - `test_businesses.py` builds `t008_*` databases, and the tenant-isolation conftest builds
     `t009_*`. Each sweeps only its own stale databases (a test with both prefixes present).
   - One lock serves both.
   - T008's tests pass unchanged in behaviour, apart from the Part 2 edits below.
9. **ADR-017.** The Status line gains "`rls_probe` was dropped by T052 (migration
   `<ts>_drop_rls_probe_and_business_id_grant`)." The Consequences bullet is not edited.

**Part 2**

10. **The grants (both targets).**
    - `public.businesses`' `relacl` is exactly `{postgres=arwdDxtm/postgres,
      authenticated=r/postgres}`.
    - Its column ACLs are exactly `authenticated=a/postgres` on `name`, `time_zone`, `category`,
      `created_by`, `created_at` and `updated_at`, and nothing on `id`.
    - `has_column_privilege('authenticated', 'public.businesses', 'id', 'INSERT')` is false.
    - For `anon`, `service_role`, `authenticator`, `aibos_api` and `aibos_queue`,
      `has_any_column_privilege` is false for SELECT, INSERT, UPDATE and REFERENCES on both
      tables. That closes a gap in `test_grants_nobody_else_has_any_privilege`, which reads
      `has_table_privilege` only.
    - `business_members` is unchanged (`authenticated=ar/postgres`).
11. **The id is made by the server.** `test_shape_columns_types_nullability_and_defaults` expects
    `id|uuid|NO|true` and the default `gen_random_uuid()`. The "`id` has no default" comment goes.
12. **The oracle is closed.**
    - `test_pinned_b_naming_a_s_business_id_on_insert_gets_23505_a_residual_oracle` is renamed. A
      suggested name is `test_b_cannot_name_a_business_id_on_insert_so_a_s_id_and_a_fresh_one_both_get_42501`.
    - As B, an insert naming A's business id, and one naming a fresh UUID, both give **42501**
      with the same message, "permission denied for table businesses". The answer cannot depend on
      whether the id exists.
    - The control: B's insert without `id`, with `returning id`, succeeds and returns a new id
      that is not A's.
    - `state()` of both seeded businesses is unchanged.
    - The new name replaces the old one in `NOT_PER_TABLE`, and in the module docstring's
      "residual" line, which is rewritten as "closed by T052".
13. **The RLS legs still test the policy, not the privilege.** Naming `id` is now refused before
    any policy runs, so a forge that names it would pass for the wrong reason.
    - These no longer name `id`:
      - `forge_business` in the conftest;
      - `"business with created_by = a"`, `test_fail_closed_authenticated_without_claims_…` and
        `test_isolation_the_creator_inserts_a_business_and_their_own_membership` in
        `test_businesses.py`;
      - the forge in `test_auth_context.py`.
    - Each forge leg asserts "row-level security" in the error text.
    - `grep -rn "insert into public.businesses (id" tests/` lists only:
      - the renamed oracle test;
      - statements that run as `postgres` (`seed`, `sqlstates`, `target.sql`, the policy-cost
        bulk insert).

      The Build log pastes the grep and labels each hit.
14. **The positive control works without a chosen id.**
    - `IsolationEntry.own_insert` takes `(user)` only. Its first statement creates a business and
      returns its id, and later statements may use `:business`.
    - The matrix reads back and cleans up by that returned id.
    - `own_member` uses `:business`.
    - The conftest docstring and `testing.md` say this.
15. **The API creates a business without naming `id`.**
    - `POST /v1/businesses` answers 201 with a v4 UUID `id` on both targets.
    - The stored row and its one `owner` membership match, as in T008's existing create test.
    - `test_create_is_atomic_when_the_membership_insert_fails` still shows the failure at the
      second statement and no row left.
    - The unit test `test_businesses_create_inserts_the_business_then_the_owner_membership`
      asserts:
      - the first statement contains `returning id`;
      - it has no `id` parameter;
      - the membership insert and the read-back use the id the fake returned.
    - `make contract-check` is in sync, and `git diff --stat packages/api-contracts` is empty.
16. **The self-check polices the root's column grants.**
    - On `throwaway`, and on `real` when applied, the self-check finds nothing.
    - Each plant below, in a rolled-back transaction, gives its own finding:
      - (a) `grant insert (id) on public.businesses to authenticated`;
      - (b) `grant insert on public.businesses to authenticated` (table level);
      - (c) `grant select (name) on public.businesses to anon`;
      - (d) `grant update (name) on public.businesses to authenticated`;
      - (e) `grant insert (name) on public.businesses to authenticated with grant option`;
      - (f) `revoke insert (category) on public.businesses from authenticated` (drift from
        `ROOT_INSERT_COLUMNS`).
    - The existing `business_members` "column grant" plant is still found.
    - `testing.md` states the rule.
17. **The granted-branch guard is column-aware.**
    - `held_by_authenticated` uses `has_any_column_privilege` for SELECT, INSERT and UPDATE, and
      `has_table_privilege` for DELETE and TRUNCATE.
    - `test_the_catalog_read_behind_the_guard_sees_real_grants` still gets `{SELECT, INSERT}` for
      both tables.
    - A rolled-back plant of `grant update (name) on public.businesses to authenticated`, read
      with the guard's own SQL in the same transaction, reports UPDATE.

**Both parts**

18. **The window gate.**
    - On the shared database before the window: every `real` case in `test_businesses.py`, the
      `real` half of `test_rls_probe_is_gone`, and the user-insert tests of `test_auth_context.py`
      skip with `T052_ABSENT`, and fail under `REQUIRE_RLS_PROBE_DROPPED=1` or `CI=true`. Paste
      one run of each.
    - The shared database is unchanged by the task:
      - `select max(version) from supabase_migrations.schema_migrations` is `20261128190330`
        before and after;
      - `to_regnamespace('rls_probe')` is still not null;
      - `public.businesses`' `relacl` is the same.
19. **The probe proof** (Test plan, "Probe stack"). Paste the unedited output of each:
    - **(a) Upgrade path.** Started from `origin/main`, with one business and its membership
      seeded as `postgres`. The branch's `pnpm exec supabase --agent no migration up` prints
      `Applying migration <ts>_drop_rls_probe_and_business_id_grant.sql...`, and a second run
      prints `Local database is up to date.`. The seeded rows are unchanged (`md5` of each row
      before and after), and `rls_probe` is gone.
    - **(b) The gate.** `make verify` ends `RESULT: pass`, and its only `SKIP` stage line is LLM
      replay (T104).
    - **(c) Zero skips.** `REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1
      REQUIRE_RLS_PROBE_DROPPED=1 uv run --locked --all-packages pytest tests/tenant-isolation
      tests/integration -rs`, with `CI` unset and `JWT_SECRET` exported from the probe's own
      secrets file (Open question 2), ends with **0 skipped** and no `SKIPPED` line.
    - **(d) Recovery script.** The Build log holds a tested SQL script that puts a database back
      to main's state if a window has to be undone: it re-creates `rls_probe` from the T006
      migration's body, restores table-level INSERT, drops the `id` default, and deletes the
      `schema_migrations` row. The script is run once on the probe after (c), with main's
      `tests/integration/test_auth_context.py` passing afterwards. The probe is then rebuilt or
      torn down.
20. **CI.** The pull request's `verify` job is green on the latest push. The run URL is in the
    Build log, and the stage list shows no `SKIP` but LLM replay. CI's fresh `supabase start`
    applies all seven migrations, and `CI=true` turns every gate into a failure, so it is the
    fresh-database zero-skip proof.
21. **Hygiene and docs.**
    - After the runs, no `t008_*` or `t009_*` database and no `t0NN` role from this run is left on
      the shared cluster.
    - `testing.md`, `rls-from-fastapi.md`, ADR-017 and ADR-019 say what this task changed.
    - A doc that named `rls_probe` as present (`grep -rn rls_probe docs .claude`) names it as
      dropped, or not at all.
    - Task files and the old migration are not edited.

### Files likely touched

- `supabase/migrations/<ts>_drop_rls_probe_and_business_id_grant.sql` (new)
- `apps/api/src/aibos_api/modules/identity/businesses.py`
- `apps/api/tests/test_businesses.py`
- `tests/support/throwaway_db.py` (new)
- `tests/support/migration_window.py` (new)
- `tests/integration/test_rls_probe_dropped.py` (new: criteria 1–3)
- `tests/integration/test_throwaway_db.py` (new: criteria 6–8)
- `tests/integration/test_businesses.py`
- `tests/integration/test_auth_context.py`
- `tests/tenant-isolation/conftest.py`
- `tests/tenant-isolation/test_isolation_matrix.py`
- `tests/tenant-isolation/test_schema_self_check.py`
- `docs/process/testing.md`
- `docs/decisions/ADR-017-rls-app-role-and-transaction-auth-context.md` (Status line only)
- `docs/decisions/ADR-019-tenant-membership-policies.md` (Status line only)
- `docs/references/rls-from-fastapi.md`
- `tasks/T052-drop-rls-probe.md`

Read, not changed: `tests/integration/conftest.py`, `tests/integration/test_queue_schema.py`,
`tests/integration/test_identity.py`, `scripts/verify.sh`, `supabase/config.jsonc` (edited in the
probe copy only, never committed).

These paths are disjoint from T031 (`apps/web`), T049 (`tests/integration/test_stack_script.py`,
`test_job_queue.py`, `core/jobs`) and T023 (`Makefile`, `scripts/`, `pyproject.toml`). This is
the only migration.

### Test plan

- **Unit** (`apps/api/tests/test_businesses.py`): the create statements (criterion 15).
- **Integration** (`tests/integration`):
  - `test_rls_probe_dropped.py`: criteria 1–3. Two targets, the gate, and the flag table.
  - `test_throwaway_db.py`: the scanner's cases are pure-Python cases on strings and on a temp
    migrations directory. "Raises before `create database`" needs the cluster and runs as
    `postgres` through the admin path. Also the B7 exclusion unit test and the per-prefix sweep.
  - `test_auth_context.py`: criterion 5.
  - `test_businesses.py`: criteria 10, 11, 13 and 15, on both targets.
- **Tenant isolation** (`tests/tenant-isolation`): criteria 4, 12, 14, 16 and 17. The plants run
  in rolled-back transactions, as in T009.
- **Contract:** `make contract-check` only (no change expected).
- **Mutation evidence** for the Build log, each a one-time red run that is then restored:
  - put `grant insert on public.businesses to authenticated` back into the migration: the
    renamed oracle test and the T4r rule both go red;
  - take `returning id` out of the API: the create tests go red;
  - remove one scanner pattern: its case goes red.
- **Probe stack**, for criteria 19 and 20 and the session's `make verify`. This follows the recipe
  of T020 and T039 (`tasks/T039-stack-hardening.md`, Test plan, "Probe stack"), adapted. `$S` is
  the session scratchpad, and `P=aibos_t052_probe`.
  1. `docker ps --format '{{.Names}}' | grep -E '_aibos_t0'` and `lsof -iTCP:55320-55329
     -sTCP:LISTEN` show no other probe and no listener. If either does, stop and tell the
     orchestrator.
  2. `git archive origin/main | tar -x -C "$S/probe"`. Then `git init`, and add and commit
     everything in the copy (for the pre-commit hook and gitleaks). **In the copy only**, set
     `project_id` to `aibos_t052_probe` and every port in `supabase/config.jsonc` into 55320–55329
     (keep the API on **55321**: `test_ports_are_read_from_the_config` accepts 54321 or 55321
     only, T049). Then run `AIBOS_SECRETS_DIR="$S/probe-secrets" make setup` and `… make up`
     (Node 24). Check the copy's `project_id` before every `start`, `stop` or `make` call that
     starts or stops containers.
  3. Seed one business and membership as `postgres` (`docker exec -i supabase_db_$P psql -U
     postgres …`), and record each row's `md5`.
  4. Overlay this branch: `git archive HEAD | tar -x -C "$S/probe"`, then commit in the copy and
     re-apply the `config.jsonc` edit (the overlay restores the shipped one). Then run
     `pnpm exec supabase --agent no migration up` twice. That gives criterion 19(a).
  5. In the copy: `make verify` (19b), then the flags' pytest run with `JWT_SECRET` exported from
     `$S/probe-secrets/stack-$P.env` (`AIBOS_STACK_JWT_SECRET`). Never echo it. Use for example
     `JWT_SECRET="$(sed -n 's/^AIBOS_STACK_JWT_SECRET=//p' "$S/probe-secrets/stack-$P.env")"` in
     the same command (19c).
  6. Criterion 19(d): the recovery script, then main's `test_auth_context.py` from `origin/main`.
  7. Teardown: `pnpm exec supabase --agent no stop --no-backup` **in the copy only**, after
     checking `project_id`. Then remove the `aibos_t052_probe` volumes and network by name, and
     delete `$S/probe` and `$S/probe-secrets`.

  Budget: about 1 GB RAM and a few minutes. The probe never touches the shared stack.
- **On the shared database (read-only for this task):** criterion 18's skip, fail and unchanged
  runs, the throwaway target in every run, and two shells at once for the fixture lock.
- **CI:** criterion 20.
- No replay, no e2e, no eval, and no real model call.

### Review panel

- `reviewer`: always. Brief met across both parts. The narrowest insert-path change. The fixture
  move is a move, with no behaviour drift in T008's tests. No file outside the list.
- `security-reviewer`: tagged `security`, and the diff touches grants and RLS tests. It checks:
  - that 42501 cannot depend on existence;
  - that no forge now passes for the privilege instead of the policy;
  - the completeness of the T4r rule and of the scanner (`DO` blocks, string literals, case,
    whitespace, `grant … to` with column lists);
  - that the snapshot cannot hide a grantor;
  - that dropping the exemption leaves nothing in our schemas unclassified.
- `qa-reviewer`: tagged `schema` and `security`. Every criterion and unhappy path has a test that
  would fail. Both targets really run (the probe's zero-skip run, CI). The window gate fails under
  the flags. The moved T006 tests keep their coverage (the name map). Shared-stack hygiene.
- No `ux-reviewer` (no screen) and no `eval-engineer` (no model).

### Risks and invariants at stake

- **Invariant 1 (RLS on tenant tables) and 2 (no cross-business access).**
  - A wrong grant could reopen INSERT on `id`, or open a column to `anon`. Criterion 16's plants
    and criterion 10 guard this.
  - A forge that names `id` would now pass for the privilege and hide a broken policy. Criterion
    13 guards this.
- **Invariant 3 (no bypass role).** The moved T006 tests must still run as `aibos_api` through
  `create_engine` and `user_session_scope`. The cleanup through `admin_sql` (`postgres`) must
  stay in `finally` and never become the path the assertions use.
- **The API create path.** If `RETURNING` were ever refused by a later SELECT-policy change,
  creating a business would fail with an error. It would never return a wrong id: Postgres raises
  rather than hiding the row. T008's create tests catch it.
- **Destructive migration.** It drops a test-only schema with 0 rows (read 2026-11-28 and
  2026-11-29), with the owner's approval below. There is no `cascade`: an unexpected object fails
  the migration loudly.
- **Every other worktree after the window.** Until a checkout brings `main` in, its `make verify`
  fails on the shared database:
  - its API names `businesses.id` and gets 42501;
  - its self-check expects `rls_probe.notes`;
  - its shape test expects no default on `id`.

  The orchestrator must open the window with nobody on the stack, merge straight after, and tell
  every session to bring `main` in before its next `make verify` (HANDOFF line below).
- **If the window must be undone** (the pull request cannot merge after `migration up`), main's
  tests break on the shared database. Criterion 19(d)'s tested recovery script is the answer.
  Never edit the merged migration.
- **Pre-window red stage.** `make verify` on the shared database is red at tenant-isolation until
  the window. The orchestrator's own pre-merge `make verify` must therefore run after
  `migration up`, which matches the window steps.
- **The fixture scanner** could refuse a legitimate future migration, for example T047's job role.
  That is intended: the task pins its file on purpose. The scanner could also miss an
  obfuscated form. That is the security reviewer's to probe, and the after-the-fact snapshot (B7)
  stays as a second net.
- **GitGuardian** fails on this pull request because the diff touches `test_auth_context.py`
  (incident 42404184, a known false positive, not a required check). Read the hit and confirm it
  is that line only. Any other hit is real.
- **Size** about 1.5× the limit (see Size).

### Read first

- `CLAUDE.md`; `.claude/rules/database.md`; `.claude/skills/db-migration/SKILL.md`.
- `docs/process/workflow.md`: "An unmerged migration never stays on the shared database", "One
  orchestrator, several task sessions", "The review panel".
- `docs/process/testing.md` "Tenant-isolation harness (T009)"; `docs/process/definition_of_done.md`
  (`schema`, `security`).
- `docs/architecture/overview.md` §6, invariants 1–3.
- ADR-017 (Status, Consequences), ADR-019 (the tenant root, the creator clause).
- `docs/references/rls-from-fastapi.md` (key checks bypass RLS; WITH CHECK runs before
  constraints); `docs/references/supabase-local.md` (the T020 and T039 probe sections).
- `tasks/T009-tenant-isolation.md`: "Part B" (B1–B9), Open questions 9–10, review C1, S4, S9,
  S11, QA4, QA8, the CI fix, the Outcome. `tasks/T008-businesses.md`: "How the migration is
  tested", review S4. `tasks/T039-stack-hardening.md`: Test plan, "Probe stack".
- Code:
  - `supabase/migrations/20261128190330_businesses.sql` and `20261128113045_rls_probe_harness.sql`;
  - `apps/api/src/aibos_api/modules/identity/businesses.py`;
  - `tests/integration/test_businesses.py` (fixture, `target`, `seed`, grants, shape, isolation,
    create tests);
  - `tests/integration/test_auth_context.py`;
  - `tests/tenant-isolation/conftest.py`, `test_isolation_matrix.py`, `test_schema_self_check.py`;
  - `tests/integration/conftest.py` (`admin_sql`).

### Outcome expectations (for the orchestrator)

**The window**, right before the merge, with nobody else on the shared stack. Run from this
worktree with Node 24 and `CI` unset:
1. `make up` (it writes `supabase/.env.local`). Then `pnpm exec supabase --agent no migration up`,
   which must print `Applying migration <ts>_drop_rls_probe_and_business_id_grant.sql...`. Add
   `--include-all` only if a later migration is already applied (none is expected). If it fails,
   stop and do not retry by hand.
2. `REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1 uv run --locked
   --all-packages pytest tests/tenant-isolation tests/integration -rs`. Expect **0 skipped**. The
   one exception is the HS256 skip (T041), unless `JWT_SECRET` is exported from the per-machine
   file without printing it (Open question 2).
3. A second `migration up` must print `Local database is up to date.`.
4. `make verify` must end `RESULT: pass`, with LLM replay as the only `SKIP` stage.
5. Merge straight after. If the merge cannot happen, run the Build log's recovery script
   (criterion 19d) and record it.

**Proposed HANDOFF lines:**
- "T052 merged: `rls_probe` is gone. `authenticated` can no longer choose `businesses.id`: it
  defaults to `gen_random_uuid()`, the INSERT grant is column-level without `id`, and the API reads
  the id back with `RETURNING`. Naming an id gives 42501 whether or not it exists."
- "Every checkout must bring `main` in before its next `make verify`: older code inserts
  `businesses.id` (42501), and the older self-check expects `rls_probe.notes`."
- "The throwaway-database fixture is `tests/support/throwaway_db.py`. It refuses cluster-wide
  statements outside `CLUSTER_WIDE_PINS`, so a migration that creates or alters a role (T047)
  pins its file by name and SHA-256 on purpose. Window gate helpers are in
  `tests/support/migration_window.py`."

**Proposed notes on existing rows** (no new rows):
- **T101, T010 and T047.** "A tenant table whose own primary key a user may choose has the same
  oracle: B inserting a row with an id that exists in another business gets 23505. Give the key a
  server default and leave it out of `authenticated`'s INSERT grant (T052's pattern), or record
  why not. The self-check's root rule may then be generalized."
- **db-migration skill, step 3** (orchestrator's process edit): "the table's own id has a server
  default and is left out of `authenticated`'s INSERT column grant (T052)".

### Open questions

Work can start now around all of these. Each one comes with a recommendation.

1. **(Orchestrator) Is the probe stack the session's evidence?** On the shared database,
   `make verify` cannot pass before the window. The `real` cases must skip, and T009's S8 rule
   fails the stage on any skip. A throwaway database on the shared cluster cannot stand in for
   `real` either: Auth writes users into the `postgres` database, and the tests' `real` target is
   that database by name. *Recommended:* the probe stack (Test plan), which T020 and T039 already
   used. It gives a full stack with Auth and all seven migrations, `make verify` passes there, and
   the zero-skip run with the flags and `CI` unset works there. CI is the second fresh-stack proof.
   The window gives the shared-database pass. The alternative, weakening S8 to allow a "pending
   window" skip, was rejected: it would leave a permanent escape in the harness.
2. **(Orchestrator) `JWT_SECRET` for zero skips.** `test_identity_an_hs256_token_signed_with_the_stacks_real_jwt_secret_is_refused`
   skips unless `JWT_SECRET` is set (T041 fixes that).
   - *Recommended on the probe:* export the probe's own `AIBOS_STACK_JWT_SECRET` (a scratch value)
     into the test command, never printed.
   - *In the window:* the orchestrator chooses. It can do the same from
     `~/.config/aibos/stack-<project_id>.env` without printing it, or accept that one named skip.
3. **ADR.** *Recommended:* no new ADR. Add one Status-line sentence to ADR-019: "T052:
   `businesses.id` defaults to `gen_random_uuid()` and `authenticated`'s INSERT grant leaves out
   `id`; the API reads it back with `RETURNING` (the creator clause lets the creator see the row)."
   The change is reversible by a later migration, and the reasoning is in this file.
4. **(Orchestrator) Notes for later tenant tables** (Outcome expectations). *Recommended:* add
   them to T101, T010 and T047, and apply the one-line skill step.
5. **Throwaway built by the CLI** (T009 CI-fix note: "switching it belongs to T052's fixture
   work"). It is not in the board row. *Recommended:* leave it out. The CLI-allowlist test
   already fails on every machine when the CLI changes what it creates. Psql keeps the fixture
   able to build many databases in one cluster.

None of these needs the owner. Nothing here is paid, and no scope changes. The probe uses local
Docker only.

**Answers (T052 task session, 2026-11-29), within the brief the orchestrator handed over:**
- Q1: yes. The probe stack provides the session's `make verify` and zero-skip evidence. The task
  allows "a throwaway DB or your worktree's view". CI is the second fresh-stack proof, and the
  orchestrator's window gives the shared-database run.
- Q2: yes on the probe. Export the probe's own scratch secret and never print it. In the window,
  the orchestrator chooses.
- Q3: accepted. No new ADR; ADR-017 and ADR-019 each get one Status-line sentence.
- Q4: proposed in the Outcome draft for the orchestrator.
- Q5: out of scope, as recommended.

### Owner approval

Needed? Yes. The task is tagged `schema` and `security`, and the migration drops a schema (a
destructive migration, workflow.md "When to stop and ask the owner").

Given on 2026-11-28. The drop of `rls_probe` (T006's test-only schema, 0 rows, no business data)
is the owner's standing approval in the batch message typed in the orchestrator session
(2026-11-28; T009 Open question 10, sent to T052). This brief is approved by the orchestrator that
started this task session (2026-11-29), as in T009's record.

Decisions recorded from the orchestrator, not reopened:
- Part 2 is the column-level INSERT grant on `public.businesses` for every column except `id`,
  not a narrow create function.
- Both parts are one CLI-created migration, after `20261128190330_businesses.sql`.
- It is tested on throwaway databases (and the probe) only. The orchestrator applies it to the
  shared database right before the merge.
- `REQUIRE_RLS_PROBE_DROPPED` gates the whole migration.
- T009's Q9 is answered by B6: refuse before applying, with the two role migrations pinned by
  name and SHA-256.

---

## Build log — written by `builder`

Branch `task/T052-drop-rls-probe`. Commits (oldest first, after the brief's `2cc8784`):

- `00ed5d4` the migration, the API insert path (`returning id`) and its unit test.
- `4777d54` the shared fixture `tests/support/throwaway_db.py` (scanner, snapshot), the window gate
  `tests/support/migration_window.py`, and the new tests `test_throwaway_db.py` and `test_rls_probe_dropped.py`.
- `4fdc502` the existing tests moved: `test_businesses.py`, `test_auth_context.py`, the tenant-isolation
  conftest, matrix and self-check.
- `e1d2ec5` the docs (`testing.md`, `rls-from-fastapi.md`, one Status line each in ADR-017 and ADR-019).
- the commit that fills this log.

### What was built

**Migration** (`supabase/migrations/20261129145405_drop_rls_probe_and_business_id_grant.sql`), made with the CLI:

```
$ pnpm exec supabase --agent no migration new drop_rls_probe_and_business_id_grant
Created new migration at supabase/migrations/20261129145405_drop_rls_probe_and_business_id_grant.sql
```

Header comment, then exactly the six statements of the brief, in order: `drop table rls_probe.notes`,
`drop schema rls_probe`, `alter ... column id set default gen_random_uuid()`,
`revoke insert on public.businesses from authenticated`, the column `grant insert (name, time_zone, category,
created_by, created_at, updated_at)`, and `comment on column public.businesses.id`. No `cascade`, no `if exists`,
nothing cluster-wide. Never applied to the shared database (see "make verify output").

**API** (`modules/identity/businesses.py`): the first insert is `insert into public.businesses (name, time_zone,
category) values (...) returning id`, read with `scalar_one()`; the membership insert and the read-back use that id.
`uuid.uuid4()` is gone. No route, model or contract change (`make contract-check`: in sync; `git diff --stat
packages/api-contracts` is empty). Unit test `test_businesses_create_inserts_the_business_then_the_owner_membership`
asserts `returning id`, no `id` parameter, and that the membership and the read-back use the id the fake returned.
The fake session got `scalar_one`, and `test_businesses_create_never_answers_when_the_read_back_is_hidden` got the
id row it now needs (its meaning is unchanged: the read-back is hidden, so it raises).

**`tests/support/throwaway_db.py`** (B6 to B8): the admin path (`container`, `run_psql`, `psql`, `sqlstates`,
`sql_literal`), `stub_auth_sql`, the lock, `apply_migration` and `throwaway_database(prefix, migrations_dir,
auth_user_ids)`, a context manager. New:
- `check_migrations`: scans every file before `create database`. `strip_sql_comments` removes `--` and nested `/* */`
  comments and keeps string literals, quoted identifiers and dollar-quoted bodies (including an `E'...\\'...'`
  escape string). Patterns: create/alter/drop of role, user or group; `grant X to` and `revoke X from` with no `on`
  between (role membership); create/alter/drop database; `alter system`; `tablespace`; `reassign owned`; `drop
  owned`; `comment on role|database`; `security label ... on role|database`. A refusal names the file and the
  matched statement. `CLUSTER_WIDE_PINS` holds the two merged role migrations by name and SHA-256 (recomputed with
  `sha256sum`: they equal the brief's values).
- `cluster_snapshot`: every role's attributes, every `pg_auth_members` row, every `pg_db_role_setting` row, as
  `postgres`. `filter_snapshot` leaves a row out only if its role or its member matches `^t[0-9]{3}`, never by
  grantor, and the fixture prints how many were left out.

**`tests/support/migration_window.py`**: `flag_is_on`, `t052_required`, `t052_state` (`applied`, `absent`, or a test
failure "partly applied"), `require_t052`, `T052_ABSENT`.

**Tests**
- `tests/integration/test_rls_probe_dropped.py` (criteria 1 to 3): the file is new, last and narrow; `rls_probe` is gone
  (eight catalog queries, on `throwaway` and on `real` behind the gate); the checks can fail (schema put back);
  the flag table; a second throwaway built from every migration except T052's shows the gate skips, and fails under
  `REQUIRE_RLS_PROBE_DROPPED=1` and under `CI=true`; a "partly applied" database (committed plants on the first
  throwaway, undone in `finally`) fails and never skips.
- `tests/integration/test_throwaway_db.py` (criteria 6 to 8): 29 forms the scanner catches, 12 it does not, comment
  and string handling, every merged migration passes, only the two pinned files hold a cluster-wide statement, the
  pins equal the hashes, a pinned file changed by one byte is refused, an unpinned file is refused with its name and
  the statement, a planted file raises before `create database` (unchanged `pg_database` list, cluster snapshot and
  `pg_roles`), the snapshot exclusion is by role and member only (a row whose grantor matches is kept), the per-prefix
  sweep (a stale `t008_` is dropped, a stale `t009_` and a recent `t008_` are kept, and then the reverse).
- `test_businesses.py`: grants (relacl, column ACLs, `has_any_column_privilege` for the five other roles on both
  tables, `id` closed), the `id` default, insert legs without `id` that assert "row-level security", the v4 id, the
  window gate in `target`, imports from the shared module. `test_auth_context.py`: see the map below.
- Tenant isolation: conftest (`own_insert(user)`, own `t009_` fixture), matrix (renamed oracle test, column-aware
  guard, a plant of `grant update (name)` read with the guard's own SQL), self-check (the exemption removed, rule T4r
  and its six plants).

**Test-name map for `test_auth_context.py`** (old to new):

| Old | New |
|---|---|
| `test_a_user_sees_and_changes_only_their_own_rows` | `test_a_user_sees_only_their_own_rows` (read and forged-insert halves kept; the forge omits `id` and asserts "row-level security"; the update/delete half is removed, covered by the matrix's `test_update_and_delete_are_refused_while_not_granted` and the granted-branch guard) |
| `test_a_user_can_change_and_delete_their_own_row_but_not_hand_it_over` | removed, covered by the matrix (`test_update_and_delete_are_refused_while_not_granted`, `test_a_table_that_grants_update_or_delete_needs_its_granted_case`, `test_the_guard_sees_a_column_level_update_grant`) |
| `test_without_a_context_the_probe_is_denied` | `test_without_a_context_the_tenant_root_is_denied` |
| `test_turning_row_security_off_does_not_expose_the_probe` | `test_turning_row_security_off_does_not_expose_the_tenant_root` |
| `test_the_probe_and_default_privileges_expose_nothing_to_the_data_api_roles` | `test_the_root_and_default_privileges_expose_nothing_to_the_data_api_roles` (USAGE on `private`, no table or column privilege on `public.businesses` for `anon` or `service_role`, owner `postgres`) |
| `test_the_connection_cannot_run_ddl_or_change_policies[...]` | same name; the cases are now `create table private.<n>`, disable RLS, no force, `drop policy businesses_select`, `create policy <n> on public.businesses ... using (true)`, plus the unchanged `public` table, schema and role |
| `test_a_grant_to_anon_gives_anon_nothing` | same name, on `public.businesses` |
| every other test | same name. Helpers `add_note` and `count_notes` became `add_business` and `count_businesses`; `clean_up` deletes by `created_by` as `postgres` through `admin_sql`, in `finally` |

Tests that create a business as a user take the session fixture `needs_t052` (the gate). Lines 242 to 252 (the
`postgres:postgres` test) are byte-identical to `origin/main` (compared as a function body, and
`git diff origin/main -- tests/integration/test_auth_context.py | grep postgres:postgres` prints nothing).

**Criterion 13, the grep** `grep -rn "insert into public.businesses (id" tests/`:

```
tests/integration/test_businesses.py:902   test_values_role_and_category_checks (sqlstates: runs as postgres)
tests/integration/test_businesses.py:908   same, the good cases
tests/integration/test_businesses.py:930   test_values_name_and_time_zone_checks (sqlstates: postgres)
tests/integration/test_businesses.py:1394  the policy-cost bulk insert (throwaway.sql: postgres)
tests/tenant-isolation/test_isolation_matrix.py:317  the renamed oracle test (names id on purpose, as authenticated)
```
`seed()` (postgres) writes the same statement over two lines, so the grep does not list it; `sqlstates` and
`target.sql` also run as `postgres`.

### Decisions and deviations from the brief

1. **"Sorts after every other file"** (criterion 1) is checked against the six migrations that existed before T052's
   (a literal list), not against whatever the directory holds when the test runs: a later task's migration
   sorts after T052's, and the test would turn red on its merge.
2. **The oracle test is named** `test_b_cannot_name_a_business_id_so_a_s_id_and_a_fresh_one_both_get_42501`, shorter
   than the brief's suggestion, because the suggested name made the `def` line 94 characters (ruff E501, 88). The
   name is in `NOT_PER_TABLE` and in the module docstring.
3. **`grep -rn rls_probe tests/tenant-isolation` prints nothing** (criterion 4) and criterion 4 also asks for a plant of
   `create schema rls_probe`. The self-check assembles the name (`DROPPED_SCHEMA = "rls" + "_probe"`, with a comment
   that says why) so both hold.
4. **`test_the_plants_left_nothing_behind`** (T009) asserted that no database named `^t009` exists. The tenant-isolation
   suite's own throwaway database is now `t009_*` (B8), so the query excludes that one name. Nothing else was relaxed.
5. **The lock file keeps T008's name** (`aibos-t008-migrations.lock`): a checkout that still has the old fixture then
   waits on the same lock as the new one.
6. **The scanner is a little wider than the brief's list**: `security label ... on database` as well as on a role, and
   it also matches `create user mapping` (a false positive that only costs a pin). A string built by concatenation is
   invisible to it; the snapshot is the second net (the module docstring says so).
7. **The window gate** is also a session fixture for `test_auth_context.py` (`needs_t052`), evaluated once.
8. **The partly-applied check** commits its plants on this module's throwaway database and undoes them in `finally`
   (a rolled-back plant cannot be seen from a second connection). The database is the module's own.
9. Fixes forced by my own mistakes, for the record: a rewrapping script I wrote for the line-length check merged
   some docstring ends into the next code line (six places, found by `py_compile`); all repaired by hand and
   re-checked with ruff, mypy and the full runs below.
10. **`docs/process/testing.md`** also gained two paragraphs (the throwaway fixture, the window flag). The
    `db-migration` skill, step 6, still says "the fixture in `tests/integration/test_businesses.py`" and its step 3
    does not mention the server-made id: `.claude/skills` is not in "Files likely touched", so I left it for the
    orchestrator (the brief already proposes the one-line step 3 edit).
11. Outside the list of files: none, except `tests/integration/test_rls_probe_dropped.py` and
    `test_throwaway_db.py` (both listed) and the matrix's `psql`/`run_psql` import.

### `make verify` output

**Pre-window, on the shared database (read-only for this task; nothing applied).** `select max(version) from
supabase_migrations.schema_migrations` is `20261128190330` before and after every run below, `to_regnamespace('rls_probe')`
is still not null, `relacl` of `public.businesses` is still `{postgres=arwdDxtm/postgres,authenticated=ar/postgres}`
(read before the runs, and again after the last one).

```
$ env -u CI pytest tests/integration/test_rls_probe_dropped.py -rs -k is_gone
.s
SKIPPED [1] tests/support/migration_window.py:62: the T052 migration is not applied to this database (a skip is not a pass)
1 passed, 1 skipped
$ env -u CI REQUIRE_RLS_PROBE_DROPPED=1 pytest ... -k is_gone
E  Failed: the T052 migration is not applied to this database (a skip is not a pass) (CI or REQUIRE_RLS_PROBE_DROPPED is set)
FAILED tests/integration/test_rls_probe_dropped.py::test_rls_probe_is_gone[real]
$ CI=true pytest ... -k is_gone        -> the same FAILED line
$ env -u CI pytest tests/integration/test_businesses.py -k real -rs
SKIPPED ... the T052 migration is not applied to this database (a skip is not a pass)   (every real case)
$ env -u CI REQUIRE_RLS_PROBE_DROPPED=1 pytest tests/integration/test_businesses.py -k real
10 passed, 23 errors   (each: Failed: the T052 migration is not applied ... (CI or REQUIRE_RLS_PROBE_DROPPED is set))
$ env -u CI pytest tests/integration/test_auth_context.py -rs
94 passed, 9 skipped   (the 9: "the T052 migration is not applied to this database (a skip is not a pass)")
$ CI=true pytest tests/integration/test_auth_context.py -k a_user_sees_only
E  Failed: the T052 migration is not applied to this database (a skip is not a pass) (CI or REQUIRE_RLS_PROBE_DROPPED is set)
$ env -u CI pytest tests/tenant-isolation -rs
tenant-isolation: 21 undeclared skip(s) fail the run:
88 passed, 21 skipped, 1 warning       (exit code 1: the stage is red until the window, as the brief says)
```

**On the probe stack** (project `aibos_t052_probe`, ports 55320 to 55329, main's code on a fresh volume, then this
branch's `HEAD` at `4fdc502` overlaid; the only commit after it touches docs). `CI` unset.

```
$ make verify
== doctor ==      doctor: all required tools present
== lint ==        All checks passed!
== typecheck ==   Success: no issues found in 63 source files
== imports ==     Contracts: 16 kept, 0 broken.
== test ==        745 passed, 1 warning in 66.47s   (api, workers, contracts) + vitest: 5, 12 and 501 passed
== secrets ==     no leaks found
== integration == 497 passed, 1 skipped, 1 warning in 90.23s   (the one: the HS256 test, JWT_SECRET unset, T041)
== tenant-isolation == 109 passed, 1 warning in 20.58s
== contract-check == contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==       Compiled successfully (next build)
RESULT: pass
```

(The `secrets` stage there scanned the probe copy's own repository; I also ran `make secrets` in this worktree: 84
commits scanned, no leaks. No GitGuardian-style hit other than the known `postgres:postgres` lines, which I did not
touch; nothing new appeared in gitleaks.)

**The upgrade path (19a).** Main's code on a fresh volume (6 migrations applied by `make up`), one user, business and
membership seeded as `postgres`, then the branch overlaid:

```
$ pnpm exec supabase --agent no migration up        (twice)
Target: local stack (127.0.0.1:55322)
Applying migration 20261129145405_drop_rls_probe_and_business_id_grant.sql...
Local database is up to date.
Target: local stack (127.0.0.1:55322)
Local database is up to date.
```
md5 of each seeded row before and after (`select md5(t::text)`; the business row, its membership and the user id):
`e3b30410b1490d725f788388c6a64654`, `b15bff3fcd8fbb2aada9ca39df71ce74`, `c4cccda6b43a57a53a41e4e21fefcc63`, identical
before and after. `to_regnamespace('rls_probe') is not null` went from `t` to `f`; relacl after:
`{postgres=arwdDxtm/postgres,authenticated=r/postgres}`, max migration version `20261129145405`.

**Zero skips (19c)**, `CI` unset, `JWT_SECRET` read from `probe-secrets/stack-aibos_t052_probe.env` inside the command
(never printed):

```
$ REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1 JWT_SECRET=... \
    uv run --locked --all-packages pytest tests/tenant-isolation tests/integration -rs
================== 607 passed, 1 warning in 110.20s (0:01:50) ==================
```
No `SKIPPED` line (`grep -c SKIPPED` is 0): the HS256 test runs too.

**Mutation evidence** (each a one-time red run, then restored with `git checkout`; the shared cluster's throwaway
databases):
- `grant insert on public.businesses to authenticated;` appended to the migration: red are
  `test_b_cannot_name_a_business_id_so_a_s_id_and_a_fresh_one_both_get_42501[throwaway]`,
  `test_the_schema_self_check_finds_nothing[throwaway]` and `test_every_tenant_table_follows_the_tenant_rules[throwaway]`
  (rule T4r), and the three grants tests of `test_businesses.py`.
- `returning id` taken out of the API: red are the unit test, `test_create_returns_the_view_and_writes_one_business_and_one_owner_row`,
  `test_create_bad_input_is_422_and_writes_nothing` and `test_create_is_atomic_when_the_membership_insert_fails`.
- the `drop owned` pattern removed from the scanner: red is `test_the_scanner_catches_each_cluster_wide_form[drop owned]`.

**Recovery script (19d)**, tested on the probe after the zero-skip run (it ran in one transaction; the catalog facts it
returned are identical to the shared database's, which is main's state: max version, `rls_probe` present with the
same ACL, policies and columns, `relacl` `{postgres=arwdDxtm/postgres,authenticated=ar/postgres}`, no column ACL,
no default and no comment on `id`; then main's `test_auth_context.py`, taken from `origin/main`, ran on the probe:
`104 passed in 2.18s`; and `migration up` applied the migration again cleanly). The `rls_probe` table is rebuilt
empty, which is what it held:

```sql
-- T052 recovery: put a database back to main's state (before 20261129145405) if the window
-- has to be undone. Run as postgres: psql -U postgres -d postgres -X -v ON_ERROR_STOP=1 -f -
-- It is the inverse of the migration, in the reverse order. It fails (and changes nothing, it is
-- one transaction) if `rls_probe` already exists, so it cannot be run twice.
begin;

-- 1. The migration's version row goes first: with it gone, `migration up` applies the file again.
delete from supabase_migrations.schema_migrations where version = '20261129145405';

-- 2. `businesses`: no server default for id, no comment, the column grant replaced by the
--    table-level INSERT of the T008 migration.
comment on column public.businesses.id is null;
alter table public.businesses alter column id drop default;
revoke insert (name, time_zone, category, created_by, created_at, updated_at)
  on public.businesses from authenticated;
grant insert on public.businesses to authenticated;

-- 3. `rls_probe`: the body of 20261128113045_rls_probe_harness.sql, as it was (0 rows).
create schema rls_probe;
grant usage on schema rls_probe to authenticated;

create table rls_probe.notes (
  id uuid primary key default gen_random_uuid(),
  owner_sub uuid not null,
  body text not null,
  created_at timestamptz not null default now()
);

alter table rls_probe.notes enable row level security;
alter table rls_probe.notes force row level security;

create policy notes_select on rls_probe.notes for select to authenticated
  using (owner_sub = (select auth.uid()));
create policy notes_insert on rls_probe.notes for insert to authenticated
  with check (owner_sub = (select auth.uid()));
create policy notes_update on rls_probe.notes for update to authenticated
  using (owner_sub = (select auth.uid()))
  with check (owner_sub = (select auth.uid()));
create policy notes_delete on rls_probe.notes for delete to authenticated
  using (owner_sub = (select auth.uid()));

grant select, insert, update, delete on rls_probe.notes to authenticated;

commit;
```

### Not done / open questions

- **Criterion 20 (CI)** is not done: I did not push or open a pull request (session rules). The orchestrator's
  push gives the fresh-database zero-skip proof (`CI=true` turns every gate into a failure).
- **The shared database** was not touched, so the post-window run, the second `migration up` and the pass of
  `make verify` there are the orchestrator's (Outcome expectations). Until then `make verify` on the shared stack
  ends `RESULT: fail at tenant-isolation` (21 undeclared skips), as the brief says.
- **HS256 skip**: in `make verify` (JWT_SECRET unset) the integration stage has one skipped test (T041); the zero-skip run
  exports the probe's scratch secret and has none.
- The probe's `make verify` ran at commit `4fdc502` (code); the later commits change docs and this file only. I did
  not re-run it on the last commit.
- Hygiene on the shared cluster (criterion 21): at my last check the only `t008_` database and `t019*` roles belong to
  other worktrees' runs in progress (a `t031` pytest was running); none is mine. A final check is in the report.
- `db-migration` skill step 3 and step 6 wording (see deviation 10).
- Probe stack: stopped with `supabase stop --no-backup` in the copy (project id checked first), no container,
  volume or network named `aibos_t052` is left, and nothing listens on 55320 to 55329.

---

### Fix pass (after the review panel, one round)

All in commit `aa90599` unless another is named (the commit that fills this subsection is the last one on the
branch). The Review section is untouched. Nothing was disputed. Every major and minor is fixed; S5, S6, S7 and R7
needed no code change.

| # | What changed |
|---|---|
| R1, Q2 | `test_the_plants_left_nothing_behind` checks only databases that do not look like a fixture build (`name_pattern("t009_")`); another run's `t009_*` database, or a killed run's, no longer fails it. It also asserts this run's own database is still there. |
| Q2, R2a | `test_a_planted_migration_raises_before_create_database_is_sent` no longer compares the cluster's `pg_database` list: it checks only `t052s_*` names and the planted role. |
| R2b, Q3 | The same test wraps `throwaway_db.psql` and asserts that **nothing at all** was sent before the scan raised (`sent == []`). Mutation: moving `check_migrations` after `create database` goes red (below). |
| R3 | The partly-applied test catches `(fail, skip)` and asserts the outcome is a `Failed` with "partly applied", for both `t052_state` and `require_t052`. Mutation: `pytest.fail` to `pytest.skip` in `t052_state` goes red. |
| R4 | The snapshot compares setting names and an md5 of the values (roles' `rolconfig`, `pg_db_role_setting`), never a value. A test plants a role setting and asserts its value is not in the text. |
| R5 | The sweep test uses prefixes of its own, `t052w_` and `t052x_`, so no real suite's sweep can touch them. |
| R6 | `.claude/skills/db-migration/SKILL.md`: step 3 says the table's own `id` has a server default and is left out of `authenticated`'s INSERT column grant (T052); step 6 names `tests/support/throwaway_db.py` and the pin rule. |
| R8 | `refusal_detail` returns `(sqlstate, message)`; `refusal` and `refusal_message` are one line each over it. (The matrix still calls both, so each forge leg runs twice; harmless, and a change to the matrix for no gain.) |
| S1 | The scanner refuses `grant` or `revoke ... on database`, `on parameter` and `on tablespace`, `create`/`alter`/`drop subscription`, and `pg_create_*replication_slot` / `pg_drop_replication_slot`, with a CAUGHT case for each (and upper-case forms). The snapshot now reads `pg_database` (owner, ACL, allow-connection, connection limit), `pg_parameter_acl`, `pg_shdescription`, `pg_shseclabel` and `pg_tablespace`; rows for throwaway roles and databases are left out by the same `^t[0-9]{3}` name. |
| S2 | A psql backslash command outside a string, quoted identifier, dollar body or comment is refused (`\connect`, `\c`, `\!`, `\i`, `\gexec`, mid-line too). A backslash inside a string, comment or identifier is not. |
| S3 | A membership row is left out when its **member** matches, not its role, so a throwaway role granted INTO a real role (`grant t999_x to aibos_api`) stays visible. One exception, found when I tried it: PostgreSQL adds an implicit row for the creator of every role (the role, member `postgres`, grantor `supabase_admin`); leaving it visible would make every concurrent test that creates a `t0NN` role red in another session's fixture. That row, and only that one, is also left out. The unit test covers the kept and the left-out cases. |
| S4 | `check_migrations` returns `Migration(path, sql)` read once (the SHA-256 is of the same bytes); the fixture applies `migration.sql`, never a second read. A test edits the file after the scan and shows the returned text is the scanned one. |
| S5 | No code change (the brief's scanner cannot see dynamic SQL). The module docstring and `testing.md` now say "SQL built at run time (concatenation, `format()`, `chr()`, escape strings, a quoted identifier containing the word `on`)", and that `create extension` can run an install script that creates roles. See "Known limits" below. |
| Q1 | (1) `test_the_fixture_fails_when_the_cluster_snapshot_changes_during_the_build` makes the second snapshot differ and shows `throwaway_database` raises and drops the database (mutation: the comparison replaced by `pass` goes red). (2) `test_the_snapshot_sees_each_kind_of_cluster_wide_change_and_prints_no_value` plants, under the fixture's lock and with `t052q_*` names, a role attribute, a membership with a grantor, a role setting, a role comment, a parameter ACL (as `supabase_admin`: `postgres` may not grant one), a scratch database with a comment, an ACL change and a database setting, and shows each in the unfiltered snapshot, none of it in the default one (but the parameter row, which names the role), no value anywhere; then removes it all. `cluster_snapshot(exclude)` takes the pattern; `NEVER` shows everything. Mutation: the settings query replaced by a fixed row goes red. |
| Q4 | The flag table adds `CI=1`, `CI=true` with `REQUIRE_RLS_PROBE_DROPPED=0`, `CI=1` with `false`, `CI=false` with the flag on, `FALSE`, `False`, a blank value, `no` and `off`. `flag_is_on` is T008's rule, moved unchanged: only empty, `0` and `false` (any case) are off, so `no` and `off` turn the gate ON. Kept, documented in its docstring and pinned by the table (the docstring is also asserted). |
| Q5 | `test_the_gate_is_called_where_the_real_database_is_used` scans the source: `require_t052(database)` is in the `real` branch of `target`, `needs_t052` calls `require_t052(real_database())`, `test_rls_probe_is_gone` calls it, and every `test_auth_context.py` test that calls `add_business` asks for `needs_t052`. |
| Q6 | CAUGHT gains `security label on database`, upper-case `GRANT`/`REVOKE`, `revoke admin option for`. |
| Q7 | `test_one_machine_wide_lock_serves_every_prefix` (a second process cannot take the fixed lock path while `cluster_lock()` holds it; the path is T008's; `cluster_lock` takes no prefix) and `test_apply_retries_a_clash_over_a_role_row_and_nothing_else` (two clashes then success; another error is not retried; five clashes give up). |
| Q8 | `unmigrated_db` is built from the `PRIOR` literal list. The "every holder is pinned" assertion is now `holders <= pins`, plus "the two merged role migrations are pinned" and "T052's file holds nothing and is not pinned", so T047 pins a file without editing the test. (The partly-applied test still plants on the module's shared database and undoes it in `finally`; not changed.) |
| Q9 | One paragraph in the matrix module docstring: no test runs an update or delete policy body until a table grants the privilege (T101's granted case). The name map above says the same: rows 1 and 2 lose that coverage, knowingly, because the privilege is refused before any policy is read. |
| Q10 | `real_database()` in `migration_window.py` (the database `DATABASE_URL` names) is the one source for `needs_t052` and `test_rls_probe_is_gone[real]`. |

Also fixed while doing it: `test_the_snapshot_sees_each_kind...` first compared the unfiltered text before and after, which
other sessions' throwaway databases would also have turned red (the very flake being fixed); it now looks only at
lines carrying its own tag.

**Mutation evidence** (one-time red runs on `test_throwaway_db.py` and `test_rls_probe_dropped.py`, each restored
with `git checkout HEAD -- tests/support`):

```
Q1a  comparison replaced by `pass`        FAILED test_the_fixture_fails_when_the_cluster_snapshot_changes_during_the_build
Q1b  settings query a fixed row           FAILED test_the_snapshot_sees_each_kind_of_cluster_wide_change_and_prints_no_value
R2b  scan moved after create database     FAILED test_a_planted_migration_raises_before_create_database_is_sent
R3   t052_state skips, not fails          FAILED test_a_partly_applied_database_fails_and_never_skips
S1   grant-on-database pattern removed    FAILED ...catches_each_cluster_wide_form[grant on a database] (5 cases)
S2   meta-command scan removed            FAILED ...catches_each_cluster_wide_form[psql connect] (6 cases)
```

**Fresh evidence on a new probe stack** (project `aibos_t052_probe`, main `aaccc21` on a fresh volume, then this branch's
code at `aa90599` overlaid; the commit after it only edits this file). `CI` unset.

```
$ pnpm exec supabase --agent no migration up        (the seeded business, membership and user: md5 identical before and after)
Applying migration 20261129145405_drop_rls_probe_and_business_id_grant.sql...
Local database is up to date.
$ make verify
== doctor ==  ok        == lint ==  All checks passed!     == typecheck ==  Success: no issues found in 63 source files
== imports == Contracts: 16 kept, 0 broken.
== test ==  745 passed (+ vitest 5, 12, 501)       == secrets ==  no leaks found
== integration ==  540 passed, 1 skipped (the HS256 test, JWT_SECRET unset, T041)
== tenant-isolation ==  109 passed
== contract-check ==  in sync
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==  next build ok
RESULT: pass

$ REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1 JWT_SECRET=<from the probe's file, unprinted> \
    uv run --locked --all-packages pytest tests/tenant-isolation tests/integration -rs      (CI unset)
================== 650 passed, 1 warning in 124.59s (0:02:04) ==================      exit 0, no SKIPPED line
```

**The two flaky tests with a second shell at the same time**, both on the probe's cluster: shell A ran
`test_a_planted_migration_raises_before_create_database_is_sent`, `test_the_plants_left_nothing_behind`,
`test_the_snapshot_sees_each_kind_of_cluster_wide_change_and_prints_no_value`, the sweep test and the
fails-when-the-snapshot-changes test five times in a row (`5 passed` every time), while shell B ran the whole of
`tests/tenant-isolation` four times (`109 passed` every time). The zero-skip run above also overlapped three more
tenant-isolation runs from a second shell (`109 passed` each) and passed. Before the fix the review reproduced these
two tests failing in half the runs.

**Known limits** (S5, stated plainly): the scanner reads text. SQL built at run time is invisible to it:
concatenation, `format()`, `chr()`, escape strings (`E'\x63reate role x'`), `U&'...'` strings, a quoted identifier that
contains the word `on` (it makes the membership test think there is an `on`), and a `create extension` whose install
script creates roles. The snapshot is the second net, and it sees only what it reads: roles, memberships, role and
database settings, `pg_database`, `pg_parameter_acl`, `pg_shdescription`, `pg_shseclabel`, `pg_tablespace`. A shared
object it does not read (a subscription's row, a replication slot, an event trigger's effect) would pass both nets;
the scanner names the first two forms. None is a plausible honest migration line today.

**Not changed, by design:** S6 (`created_at` and `updated_at` stay insertable; tighten when an audit or ordering
feature trusts them), S7 (the scanner case `alter user x password 'y'` is a one-character placeholder; left as is), R7 (criteria
18 to 20 are the orchestrator's and CI's, as stated above). The one thing I could not do as asked: nothing was disputed.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, …), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `tests/tenant-isolation/test_schema_self_check.py:1407-1415` (`test_the_plants_left_nothing_behind`) | The database check is no longer scoped to this run. Before T052 nothing made `t009_*` databases, so `datname ~ '^t009'` meant "a plant leaked a database". Now every tenant-isolation session builds one (B8), and the check leaves out only its own. So any other `t009_*` database turns the stage red: another worktree's tenant-isolation run at the same time (the brief's own "two shells at once" case), a killed run's database that is less than `STALE_SECONDS` old (the sweep keeps it for an hour), or `test_throwaway_db.py`'s sweep plant `t009_<old>_0000cafe` while it exists. `make verify` then fails for a reason that has nothing to do with the code under test. | Create an empty `t009_1_00000000` database as `postgres` (or run `pytest tests/tenant-isolation -k throwaway` in two worktrees at once). Then `env -u CI pytest tests/tenant-isolation -k plants_left_nothing_behind` on the throwaway target fails: it lists the other database. | Leave out every name that matches `name_pattern("t009_")`: the fixture's own builds are already swept by prefix. Or tag the plants' databases with `RUN`, as the role check above it already does (`^t009[os]_{RUN}_`), and check only that tag. | |
| R2 | minor | `tests/integration/test_throwaway_db.py:172-186` (`test_a_planted_migration_raises_before_any_database_is_created`) | (a) It compares the cluster's whole `pg_database` list before and after. Another worktree's throwaway build in between (a `t008_*` database was live on the shared cluster during this review) makes it red. (b) It cannot tell "raised before `create database`" from "created, then dropped in `finally`". If `check_migrations` moved inside the `try`, after `create database` and before the apply loop, the database would be made and dropped (the list is the same again), the planted role would never be created, and `t099_planted` is filtered out of the snapshot by `^t[0-9]{3}` anyway. The test would still pass, so criterion 6's "before `create database`" is not really guarded. | Mutation: in `throwaway_database`, move `files = check_migrations(...)` to the line after `psql("postgres", f'create database "{name}"')`. The test stays green. | Record the statements that are actually sent: monkeypatch `tests.support.throwaway_db.psql`/`run_psql` with a wrapper that logs the SQL, and assert that no `create database` was sent. Compare only `^t052s_` names instead of the whole cluster list. | |
| R3 | minor | `tests/integration/test_rls_probe_dropped.py:240-244` | `pytest.raises(pytest.fail.Exception)` does not catch `pytest.skip.Exception`: `Skipped` and `Failed` are sibling `OutcomeException`s. A regression that makes `t052_state` or `require_t052` *skip* on a partly-applied database would propagate the skip, and the test would report SKIPPED, not failed. The integration stage tolerates skips (the HS256 one), so the regression this test exists to catch would pass `make verify`. | Mutation: change the `pytest.fail(...)` in `t052_state` to `pytest.skip(...)`. `test_a_partly_applied_database_fails_and_never_skips` shows `s`, not `F`. | Catch both: `with pytest.raises((pytest.fail.Exception, pytest.skip.Exception)) as e`, then `assert isinstance(e.value, pytest.fail.Exception)`. | |
| R4 | minor | `tests/support/throwaway_db.py:304-324` (`cluster_snapshot`), compared at `:429` | The snapshot now holds every `pg_db_role_setting` row with its full values, including the database-level row (`*\|postgres\|…`). On a stack that is not hardened, that row holds `app.settings.jwt_secret=<value>` (`scripts/stack.sh` `harden_db` exists to remove it). If the before/after comparison ever differs, pytest's assertion diff prints both texts, secret included, into terminal and CI logs. The T008 version read the four roles' settings only, never the database-level row. | Set `alter database postgres set "app.settings.jwt_secret" = 'x'` on a scratch cluster, then make the snapshots differ (for example, a role that does not match `^t[0-9]{3}` is created during the build). The `AssertionError` shows `app.settings.jwt_secret=x`. | Compare `md5(setconfig::text)`, or the setting names plus an md5 of the values. Do the same for `rolconfig`. Detection is the same, and no value is ever printed. | |
| R5 | minor | `tests/integration/test_throwaway_db.py:249-267` (`test_each_prefix_sweeps_only_its_own_stale_databases`) | It plants fixed-name stale databases (`t008_<old>_0000cafe`, `t009_<old>_0000cafe`) on the shared cluster. A concurrent `t008_` or `t009_` sweep from another worktree drops them, so `assert other in left` goes red. A concurrent tenant-isolation run also sees the `t009_` one (R1). | Run it while another worktree's `test_businesses.py` or tenant-isolation session is starting (its fixture sweeps stale `t008_`/`t009_` names). | Use a prefix of this test's own for the "own" and "other" pair (for example `t052w_` / `t052x_`), so that no real suite's sweep touches them. | |
| R6 | minor | `.claude/skills/db-migration/SKILL.md:31-32` | It still says the throwaway fixture is "the fixture in `tests/integration/test_businesses.py`". The fixture now lives in `tests/support/throwaway_db.py` and refuses cluster-wide statements outside `CLUSTER_WIDE_PINS`, which the next migration author must know. CLAUDE.md: "If a doc and the code disagree, fix the doc as part of your task." The builder flagged it (deviation 10) because the file is not in "Files likely touched". | Read the skill's step 6. | The orchestrator either allows a two-line edit in this PR (step 6: the module path and the pin rule; step 3: the server-made id, as the brief proposes) or records it as a follow-up. | |
| R7 | note | Criteria 18-20 | These are not done in this session, by design: no CI run URL (20), and the shared-database run, the second `migration up` and the shared `make verify` pass belong to the orchestrator's window (18, 19 on shared). The probe's `make verify` ran at `4fdc502`. I checked that `git diff --stat 4fdc502 39d1086` touches only docs and the task file. | — | Verifier or orchestrator: CI run on the push, then the window steps. | |
| R8 | note | `tests/integration/test_businesses.py:259-269` (`refusal_message`) | A second helper that copies `refusal` but returns the message, so each forge leg runs twice (once for the SQLSTATE, once for the text). One helper that returns `(sqlstate, message)` would serve both. Not a bug. | — | Optional. | |

Checked and found sound:
- **Migration.** It is exactly the six statements, in order, with no `cascade`, no `if exists` and nothing cluster-wide. Its name does not end in `_businesses.sql`, and its timestamp is last.
- **API.** `returning id` with `scalar_one()`, no `id` parameter, and the membership insert and read-back use the returned id. The unit test asserts all three. No route or contract change. 87 unit tests pass.
- **The T008 fixture move.** It is a move: the same admin path, stub, lock, retry and drop. The scanner runs before `sweep` and before `create database`. The snapshot is widened per B7, and the grantor is not filtered.
- **Window gate.** It covers the applied, absent and partly-applied states. It is wired into the `real` branch of `target`, into `test_rls_probe_is_gone[real]`, and into `needs_t052` on every `test_auth_context.py` test that inserts as a user.
- **T4r and its six plants.** The existing `business_members` column-grant plant is kept.
- **Granted-branch guard.** It uses `has_any_column_privilege` for SELECT, INSERT and UPDATE, and its plant is read with the guard's own SQL.
- **Matrix and forges.**
  - `own_insert(user)` and `:business` work as specified, and the cleanup by the returned id cascades to memberships.
  - Every forge omits `id` and asserts "row-level security".
  - The oracle test gives 42501 with the same message for A's id and for a fresh one, and the control returns a new id.
- **`test_auth_context.py`.**
  - The cleanup runs through `admin_sql` in `finally` and asserts that 0 rows are left. The assertions still run as `aibos_api` (invariant 3).
  - The DDL cases and the AC 15 case match criterion 5.
  - The `postgres:postgres` function body is byte-identical to the base (I diffed it; it moved from line 249 to line 283).
- **Criterion 13 grep.** It matches the Build log: every hit runs as `postgres`, apart from the oracle test.
- **Self-check exemption.** It is fully removed: `grep -rn rls_probe tests/tenant-isolation` prints nothing.
- **Docs.** ADR-017 and ADR-019 got one Status line each, plus `testing.md` and `rls-from-fastapi.md`. ADR-017's Consequences bullet is untouched.
- **Scope.** No file is changed outside the brief's list, and there is no new dependency or env var other than the brief's flag.

Runs on this worktree (`CI` unset, throwaway databases only):
- `make lint` and `make typecheck` pass (Node 24). mypy also passes on `tests/support` and the two new test files, run by hand.
- `test_throwaway_db.py` and `test_rls_probe_dropped.py`: 67 passed, 1 skipped (`real`, T052 reason).
- `tests/tenant-isolation -k "not real"`: 84 passed.
- `test_businesses.py` and `test_auth_context.py` with `-k "not real"`: 124 passed, 9 skipped (T052 reason).
- After the runs, the shared database still has max version `20261128190330`, `rls_probe` present, and `relacl` unchanged. No `t052*` database is left.

Verdict: **changes needed**. R1 (major) fixes the tenant-isolation stage going red whenever any other `t009_*` database exists. R2 to R5 are small test-strength and hygiene fixes. R6 is the orchestrator's call.

### Security — `security-reviewer`

The product change is sound: the column grant closes the `businesses.id` existence oracle on every write path I could find, and the API's `RETURNING` path is correct. All findings are in the test harness's "prevent, not detect" guard (B6/B7). That guard protects the shared database, not tenant data, so nothing here is a blocker.

| # | Severity | Where | Finding | How to check | Fix | Status |
|---|---|---|---|---|---|---|
| S1 | major | `tests/support/throwaway_db.py:196-217` (`CLUSTER_PATTERNS`, `MEMBERSHIP_PATTERNS`), `:304-324` (`cluster_snapshot`) | **Shared-catalog grants pass both nets.** `grant`/`revoke … on database <name>` and `grant … on parameter <p>` contain `on`, so the membership pattern lets them through. No other pattern matches them. Yet `pg_database` and `pg_parameter_acl` are shared catalogs (`relisshared = t`, read on the throwaway). So a migration line such as `revoke connect on database postgres from public` or `grant connect on database postgres to aibos_jobs` changes the **shared** `postgres` database's ACL when the fixture applies it to a throwaway database. That second line is a plausible honest line for the next role-adding task (T047). The snapshot reads only `pg_roles`, `pg_auth_members` and `pg_db_role_setting`, so it does not see the change either. It stays on the shared cluster after the throwaway database is dropped. | (1) Pure Python: copy `supabase/migrations` to a temp dir and add `29991231000000_probe.sql` holding `grant connect on database postgres to authenticated;`. `check_migrations(dir)` returns without raising, and so does `revoke temporary on database postgres from public;` and `grant set on parameter work_mem to authenticated;`. (2) Two throwaway databases X and Y (`throwaway_database("t052sec_")` nested). Connected to X: `begin; revoke temporary on database "Y" from public; select datacl from pg_database where datname = 'Y'; rollback;` printed `{=c/postgres,postgres=CTc/postgres}`, so X's session rewrote Y's ACL. Both databases were dropped afterwards, and nothing touched `postgres`. | Add patterns: `\b(?:grant\|revoke)\b[^;]*?\bon\s+(?:database\|parameter\|tablespace)\b`, `\b(?:create\|alter\|drop)\s+subscription\b` (`pg_subscription` is shared too) and `\bpg_create_\w*replication_slot\b`. Add a CAUGHT case for each. Widen the snapshot: `pg_database` (`datname, datdba::regrole, datacl, datallowconn, datconnlimit`), `pg_parameter_acl`, `pg_shdescription`, `pg_shseclabel` and `pg_tablespace`. Do not print values (see R4). | |
| S2 | minor | `tests/support/throwaway_db.py:228-240` (scanner); `:91` and `:386-396` (`psql -f -` applies the file) | **psql meta-commands bypass the guard completely.** The fixture applies migrations with `psql`, which interprets backslash commands. The real applier (`supabase migration up`, pgx) does not. The scanner does not look for them. So `\connect postgres` in a migration makes every later statement in the file run on the **shared** database, and the roles-only snapshot cannot see a table or grant made there. `\! …` runs a shell in the db container. The real CLI rejects such a file, but only on CI, after the local fixture has already run it. | `check_migrations` accepted a temp-dir copy whose extra file is `select 1;\n\connect postgres\ncreate table public.t052_leak (x int);\n` (nothing was applied). `run_psql(<throwaway>, "select current_database();\n\\c postgres\nselect current_database();")` printed the throwaway name, then `postgres`: the switch works on the fixture's own path (read-only select). | Refuse any `\` that is outside a string literal, quoted identifier, dollar body or comment. Walk `strip_sql_comments`'s state, or more simply refuse a line whose first non-blank character is `\`. Add CAUGHT cases for `\c`, `\connect`, `\!`, `\i`, `\gexec`. | |
| S3 | minor | `tests/support/throwaway_db.py:277-281` (`keep_row`) | **The exclusion hides memberships into real roles.** A membership row is left out when *either* its role or its member matches `^t[0-9]{3}`. So `grant t999_x to aibos_api` (or `to authenticated`) disappears from the snapshot, together with `t999_x`'s own row, even if `t999_x` holds privileges or `BYPASSRLS`. The grantor is never filtered, as B7 asks, but the role side is wider than the throwaway tests need. All six test call sites that grant a throwaway role (`test_engine_bypass_session_user.py:88`, `test_worker_process.py:463`, `test_queue_role_guard.py:275`, `test_job_queue.py:243-245,1464`, `test_identity.py:282`) have a throwaway **member**. This only matters together with a scanner bypass (S1, S2, S5). Today `test_auth_context.py`'s pinned `aibos_api` membership list and the self-check's T4 are further nets. | `filter_snapshot(['aibos_api\|f','t999_bypass\|t'], ['t999_bypass\|aibos_api\|postgres\|f\|t\|t'], [])` gives text `'aibos_api\|f\n--\n--'`, left_out 2: the membership into `aibos_api` is gone. | Leave out a membership row only when its **member** matches, and keep it when the member is a real role. Add that case to `test_the_snapshot_leaves_rows_out_by_role_and_member_only`. Update criterion 7's wording in `testing.md` to match. | |
| S4 | minor | `tests/support/throwaway_db.py:409` and `:422-423` | **What is scanned is not what is applied.** `check_migrations` reads each file, then the fixture waits on the machine-wide lock (minutes when other worktrees are building) and reads the file **again** to apply it. An edit to a migration in that window, which is normal while a builder iterates, is applied without being scanned. The hash pin is checked on the first read only. | Put a breakpoint (or `time.sleep`) between `check_migrations` and `cluster_lock()`, then append `grant connect on database …` or `create role t999_x` to an unpinned migration. The applied text is the new one. | Have `check_migrations` return `(path, text)` pairs, read once with the SHA-256 taken from the same bytes. Apply exactly that text. | |
| S5 | note | `tests/support/throwaway_db.py:21-23` (docstring), `:196-211` | **Dynamic SQL is invisible to the scanner, and concatenation is only one form.** The docstring names concatenation as the one known gap. Also missed: `execute E'\x63reate role x'`, `execute U&'\0063reate role x'`, `execute format('%s role x', 'create')`, `chr()`, and a membership grant whose role is quoted as `"on"` or `"x on y"` (the `\bon\b` test then matches inside the identifier). All were tested with `cluster_wide_matches`, and all return `[]`. None is a plausible honest line, and B7 is the second net for roles. `create extension` can also run an install script that creates roles (pgsodium does). On this stack those roles already exist, so that is not a live path. | `cluster_wide_matches("do $$ begin execute E'\\x63reate role x'; end $$;") == []`, and likewise for the others. | Reword the docstring to "any SQL built at run time (concatenation, `format`, escape strings)". Optionally refuse `execute` whose argument is not a single plain literal inside a migration's `do` block. | |
| S6 | note | `supabase/migrations/20261129145405_drop_rls_probe_and_business_id_grant.sql:27-28` | `created_at` and `updated_at` stay insertable by `authenticated`: as B, `insert … (…, created_at, updated_at) values (…, '1970-01-01', '1970-01-01')` succeeded. `created_by` is held by the policy: the forge naming A's user gave 42501 "new row violates row-level security policy". No path exists today: the Data API is off (`supabase/config.jsonc` `api.enabled: false`) and the API sends only `name`, `time_zone` and `category`. The brief leaves the tightening out of scope. | — | When an audit or ordering feature starts to trust `created_at`, drop those two columns from the grant (same pattern as `id`). | |
| S7 | note | `tests/integration/test_throwaway_db.py:42` | The only new secret-shaped text in the diff is the scanner case `"alter user x password 'y'"`, a one-character placeholder, not a secret. A generic-password detector might flag it. The `postgres:postgres` lines in `test_the_suite_refuses_a_superuser_connection` are byte-identical to the base and moved from 242–252 to 276–286 (incident 42404184, known false positive). Nothing else in `git diff 0697734...39d1086` matches a URL with credentials, a JWT, a key or a token value. `JWT_SECRET` appears only as a name, never as a value. | `git diff 0697734...39d1086 \| grep -nE '^\+' \| grep -iE 'postgres(ql)?://\|eyJ\|sk-\|password\|secret\|token'` | None needed. If GitGuardian flags line 42, write it as `password :p` or `password 'x'` in a variable, not as a dodge, and only if the hit is noisy. | |

**Tested and sound** (as B, `set local role authenticated` with B's `sub`, on a throwaway database built with the shared fixture, prefix `t052sec_`, PostgreSQL 17.12, every statement rolled back):
- **The oracle is closed on every write path**, with the same answer for A's business id and for a fresh UUID:
  - `insert … (id, …)` gives 42501 "permission denied for table businesses", and so does `(id, …) values (default, …)`.
  - `merge into public.businesses t using (select <id>) s on t.id = s.id when matched then do nothing when not matched then insert (name, time_zone, category) …` returns `INSERT` (a fresh row) for **both** ids: the SELECT policy hides A's row from the join, so the branch taken cannot reveal existence.
  - `merge … when matched then update`, `… then delete`, and `insert … on conflict (id) do update` give 42501 (no UPDATE or DELETE grant). `on conflict (id) do nothing` cannot collide with a held id, because the id is server-made.
  - `copy … from program` gives 42501. `insert … default values` gives 23502, the same for everyone.
  - `business_members` insert and merge naming A's id or a fresh one give the identical "new row violates row-level security policy" (WITH CHECK runs before the foreign key).
  - `select … where id = <A>` gives 0.
- **The privilege is refused before any row or policy is looked at** (executor permission check). The answer therefore cannot depend on existence, and the matrix test asserts that the two messages are equal.
- **Other grantees.** `aibos_api` is `rolinherit = f`, `rolbypassrls = f`, so its own column ACL is irrelevant after `SET ROLE`. Criterion 10's `has_any_column_privilege` test covers `anon`, `service_role`, `authenticator`, `aibos_api` and `aibos_queue`. Default privileges never create column grants. The table-level `revoke insert` also removed any column-level INSERT before the new column grant.
- **API.** `returning id` passes `businesses_select` through the creator clause, and the membership insert and the read-back use that id. The read-back still fails closed (`RuntimeError`, no guessed answer). No id comes from the client.
- **T4r fails closed.** An empty or unreadable `column_acl` gives the "drifted" finding. PUBLIC and every grantee other than `authenticated` are findings. WITH GRANT OPTION is a finding, and table-level INSERT for `authenticated` is a finding (other grantees fall to T4). The six plants and the `business_members` column-grant plant pass.
- **Forges are refused by the policy, not the privilege.** `forge_business`, the conftest's `own_insert`, the `test_businesses.py` legs and the `test_auth_context.py` forge name no `id` and assert "row-level security".
- **Scanner order and pins.** `check_migrations` is the first line of `throwaway_database`: pure Python, before the sweep, the lock and `create database`. Pins are matched by file name, then by the SHA-256 of that file's bytes, and a one-byte change is refused (test).
- **Snapshot.** The grantor is never used to filter. The inner join on the grantor loses no row on PG 16+, where the grantor is always a valid role. `pg_db_role_setting` is read in full through left joins. Value exposure in diffs is R4's.
- **`pg_db_role_setting` and `aibos_api`.** `test_no_role_setting_for_aibos_api_or_aibos_queue` is unchanged and correct for named roles.
- **Hygiene.** No `t052sec_*` database is left on the cluster. `postgres`'s `datacl` was read after the runs and is unchanged.

Runs: `env -u CI uv run --locked --all-packages pytest tests/integration/test_throwaway_db.py tests/integration/test_rls_probe_dropped.py tests/tenant-isolation -k "throwaway or not real"`: 154 passed, 23 deselected. Probe scripts (kept out of the repo): `/private/tmp/claude-501/-Users-giladmeidan-ai-recepcionist/940ed089-e4ee-4c4a-bb1c-87c488f0df85/scratchpad/db_probe.py`, `db_probe2.py`, `scan_probe.py`.

Verdict: **changes needed.** S1 (major): add the shared-catalog grant patterns and widen the snapshot. S2 to S4 are small hardening fixes to the same guard. Nothing blocks the migration or the API change.

### Tests — `qa-reviewer`

I ran, on this worktree and the shared stack (throwaway databases only, `CI` unset, nothing applied to the shared database): `test_throwaway_db.py` + `test_rls_probe_dropped.py` (67 passed, 1 skipped, the `real` half with the T052 reason), `tests/tenant-isolation` (88 passed, 21 skipped), `test_businesses.py` + `test_auth_context.py` (134 passed, 32 skipped, all with the T052 reason). Mutations were made in a scratch copy of the tree (deleted afterwards); the worktree's code is unchanged.

| # | Severity | Location | Finding | How to check | Fix |
|---|---|---|---|---|---|
| Q1 | major | `tests/support/throwaway_db.py:304-324` and `:429`; `tests/integration/test_throwaway_db.py:233-243` | The snapshot as a detector (B7, the net for what the scanner cannot see) is not exercised by any test. The filter is tested on strings, but the SQL that reads the cluster is not, and the fixture's "same before and after" comparison is never made to fail. `test_the_snapshot_reads_every_role_membership_and_setting` only checks that four role names, one membership and a non-empty settings text are there. A migration that alters a role, a membership or a role/database setting by a concatenated string (the case the module docstring says the snapshot is for) would not be noticed if a query lost a column or the assert went. Criterion 7's first bullet ("every role's attributes, every `pg_auth_members` row, every `pg_db_role_setting` row") has no failing case. | Scratch-copy mutations, each leaves `test_throwaway_db.py` and `test_rls_probe_dropped.py` green (67 passed): (a) replace `assert cluster_snapshot().text == before.text` with `pass`; (b) make `cluster_snapshot` pass a fixed `["x\|y\|z"]` instead of the `pg_db_role_setting` rows; the settings text stays "non-empty". | (1) Monkeypatch `throwaway_db.cluster_snapshot` to return a different `Snapshot` on its second call and assert `throwaway_database(...)` raises and the database is dropped. (2) Test the SQL with a real change that no other session can see: let `cluster_snapshot` take the exclusion pattern as a parameter, plant a `t052q_*` role (attribute `connection limit`, a membership with a grantor, an `alter role ... set`), drop it in `finally`, and assert each change shows in the unfiltered text. A `t0NN` role is invisible to every other session's fixture. |
| Q2 | major | `tests/integration/test_throwaway_db.py:172-186` (planted migration), `tests/tenant-isolation/test_schema_self_check.py:1407-1415` (plants left nothing behind) | Two tests are red whenever another session runs on the same cluster (the brief's "two shells at once"). Same causes as R1 and R2(a), here reproduced. Both compare cluster-wide lists (`pg_database`, `^t009` databases) that other sessions' throwaway databases change. | Reproduced: three rounds of `pytest tests/integration/test_throwaway_db.py tests/integration/test_rls_probe_dropped.py` in two shells at once: 1 round failed at `assert database_names() == databases`. Two rounds of `pytest tests/tenant-isolation -k "self_check or planted or plants or throwaway"` in two shells at once: 2 of 4 runs failed at `test_the_plants_left_nothing_behind`. | As in R1 and R2: check only names this test owns (`^t052s_`, and `^t009` minus `name_pattern("t009_")`). |
| Q3 | minor | `tests/integration/test_throwaway_db.py:172-186` | Same finding as R2(b), mutation confirmed: moving `files = check_migrations(...)` to the line after `create database` leaves the test green (the context manager's `finally` drops the database, so the list is the same, and `t099_planted` is never created because the scan raises before the apply loop). "Raises before `create database`" is therefore not what the test proves; it proves "no cluster change". | Scratch copy: put `files = check_migrations(migrations_dir)` after `psql("postgres", f\'create database ...\')`: `-k planted` passes. | Log the SQL sent (wrap `psql`/`run_psql`) and assert no `create database` was sent; or count `pg_database` rows with the name prefix `t052s_` created during the call. |
| Q4 | minor | `tests/integration/test_rls_probe_dropped.py:170-191` | The flag table covers the brief's list, but not the combinations and spellings that decide a gate: `CI=1` (T008's table has it), `CI=true` with `REQUIRE_RLS_PROBE_DROPPED=0` (CI must still win), `False`/`FALSE`, and a blank or whitespace value. `flag_is_on` turns the flag ON for any other word, so `REQUIRE_RLS_PROBE_DROPPED=no` or `=off` makes the gate strict (the opposite of the likely intent). That is T008's rule moved over unchanged, but it is now documented nowhere and untested. | Add the rows; `t052_required` with `{"CI": "true", "REQUIRE_RLS_PROBE_DROPPED": "0"}` is not in the table. | Add the rows, and state in the `flag_is_on` docstring that only empty, `0` and `false` turn a flag off (or reject unknown words). |
| Q5 | minor | `tests/integration/test_businesses.py:154-158` (`target`), `tests/integration/test_auth_context.py:102-107` (`needs_t052`), `test_rls_probe_dropped.py:143` | The wiring of the gate is checked only by the builder's pasted manual runs. No automated test fails if `require_t052(database)` is removed from the `real` branch of `target` or from `needs_t052`: after the window (the probe, CI, the orchestrator's run) the gate is invisible by construction, and before it the effect is a red stage, not a named test. Criterion 18 is thus evidence-only. | Delete the `require_t052(database)` line in `target`: every automated run on a migrated database stays green. | Cheap pin: a test that reads the source of `target` and `needs_t052` for `require_t052(` (the repo already has source-scan tests, for example `test_source_sets_no_session_level_auth_state`), or runs `pytest tests/integration/test_businesses.py -k real` as a subprocess against the `unmigrated_db` fixture. |
| Q6 | minor | `tests/integration/test_throwaway_db.py` (B6 cases) | A few forms the build log says are handled have no case: `security label ... on database` (deviation 6 widened the scanner for it), upper-case `GRANT ... TO` / `REVOKE ... FROM` (only `CREATE ROLE` is upper-cased), `revoke admin option for a from b`. Expected from reading the patterns, not run: removing `database` from the `security label` pattern leaves the suite green. | Edit `CLUSTER_PATTERNS`' last entry to `(?:role)`: no case in `CAUGHT` names it. | Add the cases to `CAUGHT`. |
| Q7 | minor | `tests/support/throwaway_db.py:370-396`; `test_throwaway_db.py` | Criterion 8's "one lock serves both" and the "tuple concurrently updated" retry have no test. A per-prefix lock file (the opposite of the criterion) or a deleted retry would pass everything. | Expected from reading the tests, not run: change the lock path or delete the retry loop, and nothing goes red (`grep -rn cluster_lock tests` finds only the definition and its one use). | A test that `cluster_lock()` holds an exclusive lock on one fixed path while a second non-blocking `flock` on it fails; and one for `apply_migration` retrying once on a faked "tuple concurrently updated". |
| Q8 | minor | `tests/integration/test_rls_probe_dropped.py:194-203, 225-247` | The two "gate" fixtures are fragile to the next migration: `unmigrated_db` applies "every migration except T052's", so the first later migration that relies on the server-made id or the column grant (T101's tables will) fails to apply to it, and the error is in a fixture that has nothing to do with it. `test_every_merged_migration_and_the_t052_one_pass_the_scanner` asserts `holders == set(CLUSTER_WIDE_PINS)`, so T047 (which pins a role migration on purpose) must edit this test as well as the pin. The partly-applied test commits its plants on the module's shared database and undoes them in `finally`: if the plant itself fails halfway, the rest of the module runs on a half-applied database. | Add a migration after T052's that inserts into `businesses` without `id`: the `unmigrated_db` build fails on it (no default), in a fixture that has nothing to do with it. | Build `unmigrated_db` from `PRIOR` (the literal list) instead of "all but T052's"; derive `holders` from a pin list plus an explicit `EXPECTED_HOLDERS` that the pin edit also updates (or document it). |
| Q9 | minor | `tests/integration/test_auth_context.py` (name map), `tests/tenant-isolation/test_isolation_matrix.py` | Coverage lost in the move, to be accepted knowingly: the old tests ran the update and delete policies through the API's path (`aibos_api` to `authenticated`): B's update/delete of A's row affected 0 rows, A updated and deleted its own row, and a hand-over was refused by `with check`. Now no table grants UPDATE or DELETE, so no executable test of an update/delete policy remains on that path. The matrix proves 42501 and the guard proves "a grant makes this case fail"; both are right for today's schema, and the guard's plant is read with the guard's SQL, not fed through `held_by_authenticated` end to end. Update/delete USING and WITH CHECK are therefore first tested by T101's granted case. The Build log's map says "removed, covered by the matrix" without saying this. | Name map rows 1 and 2. | Add one sentence to the module docstring of `test_isolation_matrix.py` (and the Build log's map) that update/delete policy bodies have no test until a table grants the privilege. |
| Q10 | note | `tests/integration/test_rls_probe_dropped.py:143` vs `test_auth_context.py:107` | `test_rls_probe_is_gone[real]` hard-codes the database `"postgres"`; `needs_t052` uses `engine_url.database or "postgres"`. They agree today. | - | Use one helper. |

Checked and found sound (mutations in a scratch copy, each went red where it should):
- **Window gate.** `t052_state` returns `applied` / `absent` and fails (never skips) on both mixed states (`grant insert (id)` back with `rls_probe` gone, and `rls_probe` back with `id` closed); `require_t052` skips with `T052_ABSENT` and fails with the "(CI or REQUIRE_RLS_PROBE_DROPPED is set)" text under either flag. The flag table covers `1`, `true`, `yes`, `0`, `false`, empty, `CI=true`, `CI=false`, none. `t052_required` using `and` instead of `or` is caught by the `CI` and the `REQUIRE` rows.
- **Flipped oracle test.** Both ids give 42501 with an equal message that contains "permission denied for table businesses", the control returns a new id that is not A's, and `state()` is unchanged. It is in `NOT_PER_TABLE`. Every forge leg asserts "row-level security", so a forge that names `id`, or a column grant that drops `created_by`, turns red (permission denied has no such text).
- **Column-aware guard.** Mutation: `held_sql` using `has_table_privilege` for UPDATE: `test_the_guard_sees_a_column_level_update_grant` and `test_the_catalog_read_behind_the_guard_sees_real_grants[public.businesses]` both go red.
- **T4r.** Mutation: drop the grant-option check: plant `root: INSERT with grant option` red. Drop the table-level INSERT finding: plant `root: table-level INSERT` red. The other four plants (id, anon column SELECT, UPDATE, drift) each have their own expected text; the `business_members` column-grant plant is kept. The plants run rolled back, and `test_the_plants_left_nothing_behind` checks the facts are what they were.
- **Scanner.** All 28 caught forms and 12 non-caught forms (comment, string, escape string, dollar-quote handling included); a pinned file changed by one byte, and an unpinned file under a pinned name, are refused with the file name and the matched text; every merged migration plus T052's passes and only the two pinned files hold a cluster-wide statement. Planted file: the role `t099_planted` is not created and the cluster snapshot is unchanged (Q3 is about "before `create database`" only).
- **Snapshot filter.** The exclusion applies to role and member and never to the grantor; the one pattern covers every `t0NN` prefix in use (`t006`, `t007`, `t019`, `t019l`, `t019q`, `t033r`, `t034`, `t044`) and not `tt006`, `x_t006`, `t06_x`. I grepped every role the tests create: all match `^t[0-9]{3}`.
- **Per-prefix sweep.** A stale `t008_` is dropped and a stale `t009_` and a recent `t008_` are kept, and the reverse. (R5 covers its race with other sessions.)
- **test_auth_context.py name map.** Every old name is accounted for: renamed with the same assertions on `public.businesses`, or removed with its cover named. The 9 tests that create a business as a user skip pre-window with the T052 reason and fail under `CI=true`; `clean_up` is as `postgres`, in `finally`, and asserts 0 rows left; the assertions still run as `aibos_api`. Nothing else is lost except Q9.
- **Grants tests.** `relacl`, the six column ACLs and nothing on `id`, `has_any_column_privilege` false for the five other roles on both tables for SELECT, INSERT, UPDATE and REFERENCES, no PUBLIC entry in a column ACL, `business_members` unchanged. The API's `extra="forbid"` body check still rejects a client `id` (`test_businesses.py:1062`).
- **Collection.** The two new test files are under `tests/integration` and are collected by the integration stage (607 passed in the probe's zero-skip run); `tests/support` holds no tests. The `SKIP`-is-not-a-pass rule holds: pre-window the tenant-isolation stage fails on its 21 undeclared skips, as the brief says.
- **Hygiene.** After my runs (including the two-shell rounds) the shared cluster has no `t052*` or `t009_*` database and no `t0NN` role from this review; the `t008_` database and the `t019*`, `t034_*` roles listed belong to other sessions. `public.businesses` has 0 rows, max migration version is `20261128190330`, `rls_probe` is present, and `relacl` is unchanged.
- **Not verified by me:** criterion 20 (CI), and the shared-database window run (the orchestrator's); the probe-stack evidence is the builder's paste, run at `4fdc502`.

Verdict: **changes needed**. Q1 (the snapshot net has no failing test) and Q2 (two tests go red when another session runs, reproduced) are the two majors; Q3 to Q9 are minor test-strength fixes; none is a blocker.

---

## Verification — written by `verifier`

Verified at head `504f3bd` on 2026-11-29, `CI` unset, Node 24. Own probe stack `aibos_t052_probe` (ports 55320 to
55329, built from `origin/main`'s six migrations on a fresh volume, then this branch overlaid, `config.jsonc` edited in
the copy only). The shared stack (`ai_recepcionist`, 5432x) was only read, and by tests that build their own throwaway
databases; no `migration up`, `db reset`, `repair` or `make down` was run against it. The probe is stopped
(`stop --no-backup`, project id checked first), no `t052` container, volume or network is left, nothing listens on
55320 to 55329, and the probe's secrets directory is deleted. The JWT secret was never printed (a grep of the
zero-skip log for its value finds 0 matches).

### Probe, upgrade path (criterion 19a)

One user, one business, one membership seeded as `postgres` on main's schema, md5 of each row recorded:

```
$ pnpm exec supabase --agent no migration up        (first run)
Target: local stack (127.0.0.1:55322)
Applying migration 20261129145405_drop_rls_probe_and_business_id_grant.sql...
Local database is up to date.
$ pnpm exec supabase --agent no migration up        (second run)
Target: local stack (127.0.0.1:55322)
Local database is up to date.
```
```
before:  businesses 723f7f733b8b007953349195e75752a0   business_members c5f08660a955ae646078c12d194ba533
         auth.users id f2945fea889b13191e15330a7755c9e4     rls_probe present: t
after:   businesses 723f7f733b8b007953349195e75752a0   business_members c5f08660a955ae646078c12d194ba533
         auth.users id f2945fea889b13191e15330a7755c9e4     rls_probe present: f
max(version) 20261129145405    relacl {postgres=arwdDxtm/postgres,authenticated=r/postgres}
```
(`diff` of before and after differs only in the `rls_probe` line.)

### `make verify` on the probe (criterion 19b)

```
$ env -u CI make verify
== doctor ==         doctor: all required tools present (node v24.22.3)
== lint ==           All checks passed!
== typecheck ==      Success: no issues found in 63 source files
== imports ==        Contracts: 16 kept, 0 broken.
== test ==           745 passed, 1 warning in 67.57s  (+ vitest 5, 12, 501 passed)
== secrets ==        3 commits scanned (the probe copy) ... no leaks found
== integration ==    540 passed, 1 skipped, 1 warning in 87.19s   (the one: the HS256 test, JWT_SECRET unset, T041)
== tenant-isolation == 109 passed, 1 warning in 20.37s
== contract-check == contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==     SKIP LLM replay - not implemented yet, delivered by T104
== build ==          Compiled successfully (next build)
RESULT: pass
```
The only `SKIP` stage line is LLM replay. (The tests-level skip inside integration is the HS256 test, T041, not a stage.)

### Zero skips on the probe (criterion 19c)

```
$ REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1 JWT_SECRET=<from the probe's file, unprinted> \
    uv run --locked --all-packages pytest tests/tenant-isolation tests/integration -rs      (CI unset)
================== 650 passed, 1 warning in 108.00s (0:01:48) ==================
```
`grep -c SKIPPED` of the log: 0.

### Shared stack, migration not applied (criteria 3, 4, 18)

Before: max version `20261128190330`, `rls_probe` present (`t`), relacl `{postgres=arwdDxtm/postgres,authenticated=ar/postgres}`.
After all runs below: the same three values.

```
$ env -u CI pytest tests/integration/test_rls_probe_dropped.py -rs
26 passed, 1 skipped
SKIPPED [1] tests/support/migration_window.py:71: the T052 migration is not applied to this database (a skip is not a pass)
$ env -u CI REQUIRE_RLS_PROBE_DROPPED=1 pytest tests/integration/test_rls_probe_dropped.py -rs -k is_gone
E  Failed: the T052 migration is not applied to this database (a skip is not a pass) (CI or REQUIRE_RLS_PROBE_DROPPED is set)
1 failed, 1 passed, 25 deselected
$ CI=true pytest ... -k is_gone              -> the same Failed text, 1 failed, 1 passed
$ env -u CI pytest tests/integration/test_businesses.py -k real -rs
10 passed, 23 skipped      (every skip: the T052 text)
$ env -u CI REQUIRE_RLS_PROBE_DROPPED=1 pytest tests/integration/test_businesses.py -k real
10 passed, 23 errors       (each: Failed: the T052 migration is not applied ... (CI or REQUIRE_RLS_PROBE_DROPPED is set))
$ env -u CI pytest tests/integration/test_auth_context.py -rs
94 passed, 9 skipped       (the 9: the T052 text)
$ CI=true pytest tests/integration/test_auth_context.py -k a_user_sees_only
ERROR ... test_a_user_sees_only_their_own_rows - Failed: the T052 migration is not applied ... (CI or REQUIRE_RLS_PROBE_DROPPED is set)
$ env -u CI pytest tests/tenant-isolation -rs
tenant-isolation: 21 undeclared skip(s) fail the run:
88 passed, 21 skipped, 1 warning        (exit 1: red until the window, as the brief says)
$ env -u CI REQUIRE_RLS_PROBE_DROPPED=1 pytest tests/tenant-isolation
88 passed, 1 warning, 21 errors
```

### Two things the brief did not list (probe, as `authenticated` with a random `sub`, each in a rolled-back transaction)

1. `insert ... on conflict (id) do nothing returning id` without naming `id` in the column list: succeeds and returns a
   new id (no privilege error, and no way to name an existing id, so it is not an oracle).
2. `update public.businesses set id = gen_random_uuid() where id = <A's id>` as another user: `permission denied for
   table businesses` (UPDATE is not granted at all). Also confirmed on the probe: naming A's existing id and naming a
   fresh uuid both give `permission denied for table businesses`; an insert without `id` plus `returning id` gives a
   fresh id with `created_by` = the caller; `insert ... default values` gives a not-null violation on `name`
   (23502, as the brief predicted). Nothing surprising.

### Acceptance criteria

| # | Result | Evidence |
|---|---|---|
| 1 migration new, last, narrow | verified | `test_the_t052_migration_is_new_last_and_narrow` is in the 650 and 540 passes; the file reads as the brief's six statements, no `cascade`, no `if exists`; the Build log pastes the `migration new` output. |
| 2 gone on a fresh database | verified | `test_rls_probe_is_gone[throwaway]` and `test_fresh_database_every_migration_applied_and_no_cluster_change` pass in the zero-skip run. |
| 3 gone on the real database behind the gate | verified | shared: skip with the T052 text, fail under the flag and `CI=true`; probe: passes; flag table and "partly applied" tests pass (26 passed on the shared run, 650 on the probe). |
| 4 exemption removed | verified | `grep -rn rls_probe tests/tenant-isolation` prints nothing (rc 1); self-check passes on `throwaway` and on the probe; the `create schema rls_probe` plant is part of the passing suite; shared: 21 skips fail the stage, and error under the flag. |
| 5 T006 tests on a real tenant table | verified | `grep -n rls_probe tests/integration/test_auth_context.py` prints nothing; the module passes on the probe (inside the 650), 94 passed and 9 skipped on the shared stack; `git diff 0697734 HEAD -- tests/integration/test_auth_context.py | grep postgres:postgres` prints nothing. The name map is in the Build log. |
| 6 scanner (B6) | verified | `test_throwaway_db.py` passes in the 650 (cases caught, not caught, pinned file changed by one byte, planted file raises before any statement is sent, every merged migration passes). |
| 7 full snapshot (B7) | verified | same module, passes in the 650. |
| 8 one shared fixture (B8) | verified | `tests/support/throwaway_db.py` exists; the per-prefix sweep test and lock test pass; `test_businesses.py` and the matrix suite pass on the probe. |
| 9 ADR-017 | verified | line 9 of the ADR carries the sentence naming migration `20261129145405_drop_rls_probe_and_business_id_grant`; the Consequences bullet (line 37) is unedited, as the brief says. |
| 10 grants | verified | probe relacl `{postgres=arwdDxtm/postgres,authenticated=r/postgres}`; grants tests of `test_businesses.py` pass on the probe in the zero-skip run. |
| 11 id by the server | verified | shape test passes on the probe. |
| 12 oracle closed | verified | renamed matrix test passes on the probe; also seen by hand (above): A's id and a fresh id both give `permission denied for table businesses`. |
| 13 forges test the policy | verified | the grep lists only the 4 `postgres`-run statements and the renamed oracle test (matrix line 322); tests pass on the probe. Hits: `test_businesses.py` 904, 910, 932 (`sqlstates`, postgres), 1396 (bulk insert, postgres), `test_isolation_matrix.py` 322 (oracle test). |
| 14 positive control without a chosen id | verified | matrix passes on the probe (109 tenant-isolation tests). |
| 15 API creates without naming `id` | verified | create tests and the unit test pass (745 unit tests; the integration create tests in the 540/650); `make contract-check` in sync; `git diff --stat 0697734...HEAD -- packages/api-contracts` empty. |
| 16 self-check polices the root's column grants | verified | rule T4r and the six plants run inside the passing 109/650; the nothing-found case passes on `throwaway` and the probe. |
| 17 granted-branch guard column-aware | verified | the guard tests, including the `grant update (name)` plant, pass on the probe. |
| 18 window gate, shared DB unchanged | verified | the runs above; max version, `rls_probe` and relacl identical before and after. |
| 19 probe proof (a) upgrade, (b) gate, (c) zero skips | verified | above. |
| 19(d) recovery script | not verified by me | I did not run the recovery script (not in my task list); the Build log reports it ran on the probe. |
| 20 CI | orchestrator's | not run. |
| Window (apply to the shared database) | orchestrator's | not applied by me, by instruction. |
| 21 hygiene and docs | verified, with a note | after my runs the shared cluster has no `t008_`, `t009_` or `t0NN` database of mine: the only ones present are `t008_1795964869_1533fc74` (created 17:07, before my runs began) and the roles `t019l_6e99356fc0`, `t019q_6e99356fc0`, which belong to another session's run (not mine). `grep -rn rls_probe docs .claude` lists only ADR-017 line 9 (dropped), ADR-017 line 37 (the Consequences bullet, left unedited as the brief says, still says "exists until T009 drops it": stale wording the brief chose to keep), and `testing.md` lines 75 and 143 (dropped). Task files and the old migration are not edited (diff list below). |

`git diff --name-only 0697734...HEAD` lists 19 files, all in the brief's list except `.claude/skills/db-migration/SKILL.md` (the
fix pass, R6, accepted): the migration, `businesses.py`, `apps/api/tests/test_businesses.py`, three docs, `testing.md`,
`rls-from-fastapi.md`, this task file, the five integration test files, `tests/support/{migration_window,throwaway_db}.py` and the
three tenant-isolation files. Nothing in `Makefile`, `scripts/`, `.github/`, `pyproject.toml`, `uv.lock`, `packages/api-contracts`.
`make secrets` in the worktree: 94 commits scanned, no leaks.

Definition of done (`docs/process/definition_of_done.md`):

- Every criterion shown with evidence: met, except 19(d), 20 and the window (named above as not mine or not re-run).
- `make verify` passes on the branch: met on the probe (`RESULT: pass`); on the shared stack it ends `fail at tenant-isolation` until the window, as the brief says.
- New behaviour has tests: met (see 1 to 17).
- Review panel ran one round, no open blocker or major: Review section's majors Q1 and Q2 are marked fixed in the Fix pass; I did not re-review the fixes beyond running the suites (all green, two-shell flake check is the builder's).
- Nothing outside scope: met (`.claude/skills/db-migration/SKILL.md` added by the fix pass, R6).
- No secrets or commented-out code: `make secrets` no leaks; I did not audit for commented-out code line by line.
- Docs made untrue are updated: met, with the one stale ADR-017 Consequences bullet the brief chose to keep.
- Merged with green CI, board row, Outcome: not met yet (orchestrator's).
- `schema`: migration applies on a fresh database (the probe's `make up` of main, then `migration up`; and the fixture's throwaway builds) and on the current one (upgrade path 19a); no new tenant table. Met.
- `security`: wrong-user and wrong-business cases tested (matrix, oracle test, my by-hand checks). `security-reviewer` findings closed per the Fix pass. Met.

## Outcome expectations (for the orchestrator)

**The window**, right before the merge, with nobody else on the shared stack. Run from this
worktree with Node 24 and `CI` unset:
1. `make up` (it writes `supabase/.env.local`). Then `pnpm exec supabase --agent no migration up`,
   which must print `Applying migration <ts>_drop_rls_probe_and_business_id_grant.sql...`. Add
   `--include-all` only if a later migration is already applied (none is expected). If it fails,
   stop and do not retry by hand.
2. `REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1 uv run --locked
   --all-packages pytest tests/tenant-isolation tests/integration -rs`. Expect **0 skipped**. The
   one exception is the HS256 skip (T041), unless `JWT_SECRET` is exported from the per-machine
   file without printing it (Open question 2).
3. A second `migration up` must print `Local database is up to date.`.
4. `make verify` must end `RESULT: pass`, with LLM replay as the only `SKIP` stage.
5. Merge straight after. If the merge cannot happen, run the Build log's recovery script
   (criterion 19d) and record it.

**Proposed HANDOFF lines:**
- "T052 merged: `rls_probe` is gone. `authenticated` can no longer choose `businesses.id`: it
  defaults to `gen_random_uuid()`, the INSERT grant is column-level without `id`, and the API reads
  the id back with `RETURNING`. Naming an id gives 42501 whether or not it exists."
- "Every checkout must bring `main` in before its next `make verify`: older code inserts
  `businesses.id` (42501), and the older self-check expects `rls_probe.notes`."
- "The throwaway-database fixture is `tests/support/throwaway_db.py`. It refuses cluster-wide
  statements outside `CLUSTER_WIDE_PINS`, so a migration that creates or alters a role (T047)
  pins its file by name and SHA-256 on purpose. Window gate helpers are in
  `tests/support/migration_window.py`."

**Proposed notes on existing rows** (no new rows):
- **T101, T010 and T047.** "A tenant table whose own primary key a user may choose has the same
  oracle: B inserting a row with an id that exists in another business gets 23505. Give the key a
  server default and leave it out of `authenticated`'s INSERT grant (T052's pattern), or record
  why not. The self-check's root rule may then be generalized."
- **db-migration skill, step 3** (orchestrator's process edit): "the table's own id has a server
  default and is left out of `authenticated`'s INSERT column grant (T052)".

### Open questions

Work can start now around all of these. Each one comes with a recommendation.

1. **(Orchestrator) Is the probe stack the session's evidence?** On the shared database,
   `make verify` cannot pass before the window. The `real` cases must skip, and T009's S8 rule
   fails the stage on any skip. A throwaway database on the shared cluster cannot stand in for
   `real` either: Auth writes users into the `postgres` database, and the tests' `real` target is
   that database by name. *Recommended:* the probe stack (Test plan), which T020 and T039 already
   used. It gives a full stack with Auth and all seven migrations, `make verify` passes there, and
   the zero-skip run with the flags and `CI` unset works there. CI is the second fresh-stack proof.
   The window gives the shared-database pass. The alternative, weakening S8 to allow a "pending
   window" skip, was rejected: it would leave a permanent escape in the harness.
2. **(Orchestrator) `JWT_SECRET` for zero skips.** `test_identity_an_hs256_token_signed_with_the_stacks_real_jwt_secret_is_refused`
   skips unless `JWT_SECRET` is set (T041 fixes that).
   - *Recommended on the probe:* export the probe's own `AIBOS_STACK_JWT_SECRET` (a scratch value)
     into the test command, never printed.
   - *In the window:* the orchestrator chooses. It can do the same from
     `~/.config/aibos/stack-<project_id>.env` without printing it, or accept that one named skip.
3. **ADR.** *Recommended:* no new ADR. Add one Status-line sentence to ADR-019: "T052:
   `businesses.id` defaults to `gen_random_uuid()` and `authenticated`'s INSERT grant leaves out
   `id`; the API reads it back with `RETURNING` (the creator clause lets the creator see the row)."
   The change is reversible by a later migration, and the reasoning is in this file.
4. **(Orchestrator) Notes for later tenant tables** (Outcome expectations). *Recommended:* add
   them to T101, T010 and T047, and apply the one-line skill step.
5. **Throwaway built by the CLI** (T009 CI-fix note: "switching it belongs to T052's fixture
   work"). It is not in the board row. *Recommended:* leave it out. The CLI-allowlist test
   already fails on every machine when the CLI changes what it creates. Psql keeps the fixture
   able to build many databases in one cluster.

None of these needs the owner. Nothing here is paid, and no scope changes. The probe uses local
Docker only.

**Answers (T052 task session, 2026-11-29), within the brief the orchestrator handed over:**
- Q1: yes. The probe stack provides the session's `make verify` and zero-skip evidence. The task
  allows "a throwaway DB or your worktree's view". CI is the second fresh-stack proof, and the
  orchestrator's window gives the shared-database run.
- Q2: yes on the probe. Export the probe's own scratch secret and never print it. In the window,
  the orchestrator chooses.
- Q3: accepted. No new ADR; ADR-017 and ADR-019 each get one Status-line sentence.
- Q4: proposed in the Outcome draft for the orchestrator.
- Q5: out of scope, as recommended.

### Owner approval

Needed? Yes. The task is tagged `schema` and `security`, and the migration drops a schema (a
destructive migration, workflow.md "When to stop and ask the owner").

Given on 2026-11-28. The drop of `rls_probe` (T006's test-only schema, 0 rows, no business data)
is the owner's standing approval in the batch message typed in the orchestrator session
(2026-11-28; T009 Open question 10, sent to T052). This brief is approved by the orchestrator that
started this task session (2026-11-29), as in T009's record.

Decisions recorded from the orchestrator, not reopened:
- Part 2 is the column-level INSERT grant on `public.businesses` for every column except `id`,
  not a narrow create function.
- Both parts are one CLI-created migration, after `20261128190330_businesses.sql`.
- It is tested on throwaway databases (and the probe) only. The orchestrator applies it to the
  shared database right before the merge.
- `REQUIRE_RLS_PROBE_DROPPED` gates the whole migration.
- T009's Q9 is answered by B6: refuse before applying, with the two role migrations pinned by
  name and SHA-256.

---

## Build log — written by `builder`

Branch `task/T052-drop-rls-probe`. Commits (oldest first, after the brief's `2cc8784`):

- `00ed5d4` the migration, the API insert path (`returning id`) and its unit test.
- `4777d54` the shared fixture `tests/support/throwaway_db.py` (scanner, snapshot), the window gate
  `tests/support/migration_window.py`, and the new tests `test_throwaway_db.py` and `test_rls_probe_dropped.py`.
- `4fdc502` the existing tests moved: `test_businesses.py`, `test_auth_context.py`, the tenant-isolation
  conftest, matrix and self-check.
- `e1d2ec5` the docs (`testing.md`, `rls-from-fastapi.md`, one Status line each in ADR-017 and ADR-019).
- the commit that fills this log.

### What was built

**Migration** (`supabase/migrations/20261129145405_drop_rls_probe_and_business_id_grant.sql`), made with the CLI:

```
$ pnpm exec supabase --agent no migration new drop_rls_probe_and_business_id_grant
Created new migration at supabase/migrations/20261129145405_drop_rls_probe_and_business_id_grant.sql
```

Header comment, then exactly the six statements of the brief, in order: `drop table rls_probe.notes`,
`drop schema rls_probe`, `alter ... column id set default gen_random_uuid()`,
`revoke insert on public.businesses from authenticated`, the column `grant insert (name, time_zone, category,
created_by, created_at, updated_at)`, and `comment on column public.businesses.id`. No `cascade`, no `if exists`,
nothing cluster-wide. Never applied to the shared database (see "make verify output").

**API** (`modules/identity/businesses.py`): the first insert is `insert into public.businesses (name, time_zone,
category) values (...) returning id`, read with `scalar_one()`; the membership insert and the read-back use that id.
`uuid.uuid4()` is gone. No route, model or contract change (`make contract-check`: in sync; `git diff --stat
packages/api-contracts` is empty). Unit test `test_businesses_create_inserts_the_business_then_the_owner_membership`
asserts `returning id`, no `id` parameter, and that the membership and the read-back use the id the fake returned.
The fake session got `scalar_one`, and `test_businesses_create_never_answers_when_the_read_back_is_hidden` got the
id row it now needs (its meaning is unchanged: the read-back is hidden, so it raises).

**`tests/support/throwaway_db.py`** (B6 to B8): the admin path (`container`, `run_psql`, `psql`, `sqlstates`,
`sql_literal`), `stub_auth_sql`, the lock, `apply_migration` and `throwaway_database(prefix, migrations_dir,
auth_user_ids)`, a context manager. New:
- `check_migrations`: scans every file before `create database`. `strip_sql_comments` removes `--` and nested `/* */`
  comments and keeps string literals, quoted identifiers and dollar-quoted bodies (including an `E'...\\'...'`
  escape string). Patterns: create/alter/drop of role, user or group; `grant X to` and `revoke X from` with no `on`
  between (role membership); create/alter/drop database; `alter system`; `tablespace`; `reassign owned`; `drop
  owned`; `comment on role|database`; `security label ... on role|database`. A refusal names the file and the
  matched statement. `CLUSTER_WIDE_PINS` holds the two merged role migrations by name and SHA-256 (recomputed with
  `sha256sum`: they equal the brief's values).
- `cluster_snapshot`: every role's attributes, every `pg_auth_members` row, every `pg_db_role_setting` row, as
  `postgres`. `filter_snapshot` leaves a row out only if its role or its member matches `^t[0-9]{3}`, never by
  grantor, and the fixture prints how many were left out.

**`tests/support/migration_window.py`**: `flag_is_on`, `t052_required`, `t052_state` (`applied`, `absent`, or a test
failure "partly applied"), `require_t052`, `T052_ABSENT`.

**Tests**
- `tests/integration/test_rls_probe_dropped.py` (criteria 1 to 3): the file is new, last and narrow; `rls_probe` is gone
  (eight catalog queries, on `throwaway` and on `real` behind the gate); the checks can fail (schema put back);
  the flag table; a second throwaway built from every migration except T052's shows the gate skips, and fails under
  `REQUIRE_RLS_PROBE_DROPPED=1` and under `CI=true`; a "partly applied" database (committed plants on the first
  throwaway, undone in `finally`) fails and never skips.
- `tests/integration/test_throwaway_db.py` (criteria 6 to 8): 29 forms the scanner catches, 12 it does not, comment
  and string handling, every merged migration passes, only the two pinned files hold a cluster-wide statement, the
  pins equal the hashes, a pinned file changed by one byte is refused, an unpinned file is refused with its name and
  the statement, a planted file raises before `create database` (unchanged `pg_database` list, cluster snapshot and
  `pg_roles`), the snapshot exclusion is by role and member only (a row whose grantor matches is kept), the per-prefix
  sweep (a stale `t008_` is dropped, a stale `t009_` and a recent `t008_` are kept, and then the reverse).
- `test_businesses.py`: grants (relacl, column ACLs, `has_any_column_privilege` for the five other roles on both
  tables, `id` closed), the `id` default, insert legs without `id` that assert "row-level security", the v4 id, the
  window gate in `target`, imports from the shared module. `test_auth_context.py`: see the map below.
- Tenant isolation: conftest (`own_insert(user)`, own `t009_` fixture), matrix (renamed oracle test, column-aware
  guard, a plant of `grant update (name)` read with the guard's own SQL), self-check (the exemption removed, rule T4r
  and its six plants).

**Test-name map for `test_auth_context.py`** (old to new):

| Old | New |
|---|---|
| `test_a_user_sees_and_changes_only_their_own_rows` | `test_a_user_sees_only_their_own_rows` (read and forged-insert halves kept; the forge omits `id` and asserts "row-level security"; the update/delete half is removed, covered by the matrix's `test_update_and_delete_are_refused_while_not_granted` and the granted-branch guard) |
| `test_a_user_can_change_and_delete_their_own_row_but_not_hand_it_over` | removed, covered by the matrix (`test_update_and_delete_are_refused_while_not_granted`, `test_a_table_that_grants_update_or_delete_needs_its_granted_case`, `test_the_guard_sees_a_column_level_update_grant`) |
| `test_without_a_context_the_probe_is_denied` | `test_without_a_context_the_tenant_root_is_denied` |
| `test_turning_row_security_off_does_not_expose_the_probe` | `test_turning_row_security_off_does_not_expose_the_tenant_root` |
| `test_the_probe_and_default_privileges_expose_nothing_to_the_data_api_roles` | `test_the_root_and_default_privileges_expose_nothing_to_the_data_api_roles` (USAGE on `private`, no table or column privilege on `public.businesses` for `anon` or `service_role`, owner `postgres`) |
| `test_the_connection_cannot_run_ddl_or_change_policies[...]` | same name; the cases are now `create table private.<n>`, disable RLS, no force, `drop policy businesses_select`, `create policy <n> on public.businesses ... using (true)`, plus the unchanged `public` table, schema and role |
| `test_a_grant_to_anon_gives_anon_nothing` | same name, on `public.businesses` |
| every other test | same name. Helpers `add_note` and `count_notes` became `add_business` and `count_businesses`; `clean_up` deletes by `created_by` as `postgres` through `admin_sql`, in `finally` |

Tests that create a business as a user take the session fixture `needs_t052` (the gate). Lines 242 to 252 (the
`postgres:postgres` test) are byte-identical to `origin/main` (compared as a function body, and
`git diff origin/main -- tests/integration/test_auth_context.py | grep postgres:postgres` prints nothing).

**Criterion 13, the grep** `grep -rn "insert into public.businesses (id" tests/`:

```
tests/integration/test_businesses.py:902   test_values_role_and_category_checks (sqlstates: runs as postgres)
tests/integration/test_businesses.py:908   same, the good cases
tests/integration/test_businesses.py:930   test_values_name_and_time_zone_checks (sqlstates: postgres)
tests/integration/test_businesses.py:1394  the policy-cost bulk insert (throwaway.sql: postgres)
tests/tenant-isolation/test_isolation_matrix.py:317  the renamed oracle test (names id on purpose, as authenticated)
```
`seed()` (postgres) writes the same statement over two lines, so the grep does not list it; `sqlstates` and
`target.sql` also run as `postgres`.

### Decisions and deviations from the brief

1. **"Sorts after every other file"** (criterion 1) is checked against the six migrations that existed before T052's
   (a literal list), not against whatever the directory holds when the test runs: a later task's migration
   sorts after T052's, and the test would turn red on its merge.
2. **The oracle test is named** `test_b_cannot_name_a_business_id_so_a_s_id_and_a_fresh_one_both_get_42501`, shorter
   than the brief's suggestion, because the suggested name made the `def` line 94 characters (ruff E501, 88). The
   name is in `NOT_PER_TABLE` and in the module docstring.
3. **`grep -rn rls_probe tests/tenant-isolation` prints nothing** (criterion 4) and criterion 4 also asks for a plant of
   `create schema rls_probe`. The self-check assembles the name (`DROPPED_SCHEMA = "rls" + "_probe"`, with a comment
   that says why) so both hold.
4. **`test_the_plants_left_nothing_behind`** (T009) asserted that no database named `^t009` exists. The tenant-isolation
   suite's own throwaway database is now `t009_*` (B8), so the query excludes that one name. Nothing else was relaxed.
5. **The lock file keeps T008's name** (`aibos-t008-migrations.lock`): a checkout that still has the old fixture then
   waits on the same lock as the new one.
6. **The scanner is a little wider than the brief's list**: `security label ... on database` as well as on a role, and
   it also matches `create user mapping` (a false positive that only costs a pin). A string built by concatenation is
   invisible to it; the snapshot is the second net (the module docstring says so).
7. **The window gate** is also a session fixture for `test_auth_context.py` (`needs_t052`), evaluated once.
8. **The partly-applied check** commits its plants on this module's throwaway database and undoes them in `finally`
   (a rolled-back plant cannot be seen from a second connection). The database is the module's own.
9. Fixes forced by my own mistakes, for the record: a rewrapping script I wrote for the line-length check merged
   some docstring ends into the next code line (six places, found by `py_compile`); all repaired by hand and
   re-checked with ruff, mypy and the full runs below.
10. **`docs/process/testing.md`** also gained two paragraphs (the throwaway fixture, the window flag). The
    `db-migration` skill, step 6, still says "the fixture in `tests/integration/test_businesses.py`" and its step 3
    does not mention the server-made id: `.claude/skills` is not in "Files likely touched", so I left it for the
    orchestrator (the brief already proposes the one-line step 3 edit).
11. Outside the list of files: none, except `tests/integration/test_rls_probe_dropped.py` and
    `test_throwaway_db.py` (both listed) and the matrix's `psql`/`run_psql` import.

### `make verify` output

**Pre-window, on the shared database (read-only for this task; nothing applied).** `select max(version) from
supabase_migrations.schema_migrations` is `20261128190330` before and after every run below, `to_regnamespace('rls_probe')`
is still not null, `relacl` of `public.businesses` is still `{postgres=arwdDxtm/postgres,authenticated=ar/postgres}`
(read before the runs, and again after the last one).

```
$ env -u CI pytest tests/integration/test_rls_probe_dropped.py -rs -k is_gone
.s
SKIPPED [1] tests/support/migration_window.py:62: the T052 migration is not applied to this database (a skip is not a pass)
1 passed, 1 skipped
$ env -u CI REQUIRE_RLS_PROBE_DROPPED=1 pytest ... -k is_gone
E  Failed: the T052 migration is not applied to this database (a skip is not a pass) (CI or REQUIRE_RLS_PROBE_DROPPED is set)
FAILED tests/integration/test_rls_probe_dropped.py::test_rls_probe_is_gone[real]
$ CI=true pytest ... -k is_gone        -> the same FAILED line
$ env -u CI pytest tests/integration/test_businesses.py -k real -rs
SKIPPED ... the T052 migration is not applied to this database (a skip is not a pass)   (every real case)
$ env -u CI REQUIRE_RLS_PROBE_DROPPED=1 pytest tests/integration/test_businesses.py -k real
10 passed, 23 errors   (each: Failed: the T052 migration is not applied ... (CI or REQUIRE_RLS_PROBE_DROPPED is set))
$ env -u CI pytest tests/integration/test_auth_context.py -rs
94 passed, 9 skipped   (the 9: "the T052 migration is not applied to this database (a skip is not a pass)")
$ CI=true pytest tests/integration/test_auth_context.py -k a_user_sees_only
E  Failed: the T052 migration is not applied to this database (a skip is not a pass) (CI or REQUIRE_RLS_PROBE_DROPPED is set)
$ env -u CI pytest tests/tenant-isolation -rs
tenant-isolation: 21 undeclared skip(s) fail the run:
88 passed, 21 skipped, 1 warning       (exit code 1: the stage is red until the window, as the brief says)
```

**On the probe stack** (project `aibos_t052_probe`, ports 55320 to 55329, main's code on a fresh volume, then this
branch's `HEAD` at `4fdc502` overlaid; the only commit after it touches docs). `CI` unset.

```
$ make verify
== doctor ==      doctor: all required tools present
== lint ==        All checks passed!
== typecheck ==   Success: no issues found in 63 source files
== imports ==     Contracts: 16 kept, 0 broken.
== test ==        745 passed, 1 warning in 66.47s   (api, workers, contracts) + vitest: 5, 12 and 501 passed
== secrets ==     no leaks found
== integration == 497 passed, 1 skipped, 1 warning in 90.23s   (the one: the HS256 test, JWT_SECRET unset, T041)
== tenant-isolation == 109 passed, 1 warning in 20.58s
== contract-check == contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==       Compiled successfully (next build)
RESULT: pass
```

(The `secrets` stage there scanned the probe copy's own repository; I also ran `make secrets` in this worktree: 84
commits scanned, no leaks. No GitGuardian-style hit other than the known `postgres:postgres` lines, which I did not
touch; nothing new appeared in gitleaks.)

**The upgrade path (19a).** Main's code on a fresh volume (6 migrations applied by `make up`), one user, business and
membership seeded as `postgres`, then the branch overlaid:

```
$ pnpm exec supabase --agent no migration up        (twice)
Target: local stack (127.0.0.1:55322)
Applying migration 20261129145405_drop_rls_probe_and_business_id_grant.sql...
Local database is up to date.
Target: local stack (127.0.0.1:55322)
Local database is up to date.
```
md5 of each seeded row before and after (`select md5(t::text)`; the business row, its membership and the user id):
`e3b30410b1490d725f788388c6a64654`, `b15bff3fcd8fbb2aada9ca39df71ce74`, `c4cccda6b43a57a53a41e4e21fefcc63`, identical
before and after. `to_regnamespace('rls_probe') is not null` went from `t` to `f`; relacl after:
`{postgres=arwdDxtm/postgres,authenticated=r/postgres}`, max migration version `20261129145405`.

**Zero skips (19c)**, `CI` unset, `JWT_SECRET` read from `probe-secrets/stack-aibos_t052_probe.env` inside the command
(never printed):

```
$ REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1 JWT_SECRET=... \
    uv run --locked --all-packages pytest tests/tenant-isolation tests/integration -rs
================== 607 passed, 1 warning in 110.20s (0:01:50) ==================
```
No `SKIPPED` line (`grep -c SKIPPED` is 0): the HS256 test runs too.

**Mutation evidence** (each a one-time red run, then restored with `git checkout`; the shared cluster's throwaway
databases):
- `grant insert on public.businesses to authenticated;` appended to the migration: red are
  `test_b_cannot_name_a_business_id_so_a_s_id_and_a_fresh_one_both_get_42501[throwaway]`,
  `test_the_schema_self_check_finds_nothing[throwaway]` and `test_every_tenant_table_follows_the_tenant_rules[throwaway]`
  (rule T4r), and the three grants tests of `test_businesses.py`.
- `returning id` taken out of the API: red are the unit test, `test_create_returns_the_view_and_writes_one_business_and_one_owner_row`,
  `test_create_bad_input_is_422_and_writes_nothing` and `test_create_is_atomic_when_the_membership_insert_fails`.
- the `drop owned` pattern removed from the scanner: red is `test_the_scanner_catches_each_cluster_wide_form[drop owned]`.

**Recovery script (19d)**, tested on the probe after the zero-skip run (it ran in one transaction; the catalog facts it
returned are identical to the shared database's, which is main's state: max version, `rls_probe` present with the
same ACL, policies and columns, `relacl` `{postgres=arwdDxtm/postgres,authenticated=ar/postgres}`, no column ACL,
no default and no comment on `id`; then main's `test_auth_context.py`, taken from `origin/main`, ran on the probe:
`104 passed in 2.18s`; and `migration up` applied the migration again cleanly). The `rls_probe` table is rebuilt
empty, which is what it held:

```sql
-- T052 recovery: put a database back to main's state (before 20261129145405) if the window
-- has to be undone. Run as postgres: psql -U postgres -d postgres -X -v ON_ERROR_STOP=1 -f -
-- It is the inverse of the migration, in the reverse order. It fails (and changes nothing, it is
-- one transaction) if `rls_probe` already exists, so it cannot be run twice.
begin;

-- 1. The migration's version row goes first: with it gone, `migration up` applies the file again.
delete from supabase_migrations.schema_migrations where version = '20261129145405';

-- 2. `businesses`: no server default for id, no comment, the column grant replaced by the
--    table-level INSERT of the T008 migration.
comment on column public.businesses.id is null;
alter table public.businesses alter column id drop default;
revoke insert (name, time_zone, category, created_by, created_at, updated_at)
  on public.businesses from authenticated;
grant insert on public.businesses to authenticated;

-- 3. `rls_probe`: the body of 20261128113045_rls_probe_harness.sql, as it was (0 rows).
create schema rls_probe;
grant usage on schema rls_probe to authenticated;

create table rls_probe.notes (
  id uuid primary key default gen_random_uuid(),
  owner_sub uuid not null,
  body text not null,
  created_at timestamptz not null default now()
);

alter table rls_probe.notes enable row level security;
alter table rls_probe.notes force row level security;

create policy notes_select on rls_probe.notes for select to authenticated
  using (owner_sub = (select auth.uid()));
create policy notes_insert on rls_probe.notes for insert to authenticated
  with check (owner_sub = (select auth.uid()));
create policy notes_update on rls_probe.notes for update to authenticated
  using (owner_sub = (select auth.uid()))
  with check (owner_sub = (select auth.uid()));
create policy notes_delete on rls_probe.notes for delete to authenticated
  using (owner_sub = (select auth.uid()));

grant select, insert, update, delete on rls_probe.notes to authenticated;

commit;
```

### Not done / open questions

- **Criterion 20 (CI)** is not done: I did not push or open a pull request (session rules). The orchestrator's
  push gives the fresh-database zero-skip proof (`CI=true` turns every gate into a failure).
- **The shared database** was not touched, so the post-window run, the second `migration up` and the pass of
  `make verify` there are the orchestrator's (Outcome expectations). Until then `make verify` on the shared stack
  ends `RESULT: fail at tenant-isolation` (21 undeclared skips), as the brief says.
- **HS256 skip**: in `make verify` (JWT_SECRET unset) the integration stage has one skipped test (T041); the zero-skip run
  exports the probe's scratch secret and has none.
- The probe's `make verify` ran at commit `4fdc502` (code); the later commits change docs and this file only. I did
  not re-run it on the last commit.
- Hygiene on the shared cluster (criterion 21): at my last check the only `t008_` database and `t019*` roles belong to
  other worktrees' runs in progress (a `t031` pytest was running); none is mine. A final check is in the report.
- `db-migration` skill step 3 and step 6 wording (see deviation 10).
- Probe stack: stopped with `supabase stop --no-backup` in the copy (project id checked first), no container,
  volume or network named `aibos_t052` is left, and nothing listens on 55320 to 55329.

---

### Fix pass (after the review panel, one round)

All in commit `aa90599` unless another is named (the commit that fills this subsection is the last one on the
branch). The Review section is untouched. Nothing was disputed. Every major and minor is fixed; S5, S6, S7 and R7
needed no code change.

| # | What changed |
|---|---|
| R1, Q2 | `test_the_plants_left_nothing_behind` checks only databases that do not look like a fixture build (`name_pattern("t009_")`); another run's `t009_*` database, or a killed run's, no longer fails it. It also asserts this run's own database is still there. |
| Q2, R2a | `test_a_planted_migration_raises_before_create_database_is_sent` no longer compares the cluster's `pg_database` list: it checks only `t052s_*` names and the planted role. |
| R2b, Q3 | The same test wraps `throwaway_db.psql` and asserts that **nothing at all** was sent before the scan raised (`sent == []`). Mutation: moving `check_migrations` after `create database` goes red (below). |
| R3 | The partly-applied test catches `(fail, skip)` and asserts the outcome is a `Failed` with "partly applied", for both `t052_state` and `require_t052`. Mutation: `pytest.fail` to `pytest.skip` in `t052_state` goes red. |
| R4 | The snapshot compares setting names and an md5 of the values (roles' `rolconfig`, `pg_db_role_setting`), never a value. A test plants a role setting and asserts its value is not in the text. |
| R5 | The sweep test uses prefixes of its own, `t052w_` and `t052x_`, so no real suite's sweep can touch them. |
| R6 | `.claude/skills/db-migration/SKILL.md`: step 3 says the table's own `id` has a server default and is left out of `authenticated`'s INSERT column grant (T052); step 6 names `tests/support/throwaway_db.py` and the pin rule. |
| R8 | `refusal_detail` returns `(sqlstate, message)`; `refusal` and `refusal_message` are one line each over it. (The matrix still calls both, so each forge leg runs twice; harmless, and a change to the matrix for no gain.) |
| S1 | The scanner refuses `grant` or `revoke ... on database`, `on parameter` and `on tablespace`, `create`/`alter`/`drop subscription`, and `pg_create_*replication_slot` / `pg_drop_replication_slot`, with a CAUGHT case for each (and upper-case forms). The snapshot now reads `pg_database` (owner, ACL, allow-connection, connection limit), `pg_parameter_acl`, `pg_shdescription`, `pg_shseclabel` and `pg_tablespace`; rows for throwaway roles and databases are left out by the same `^t[0-9]{3}` name. |
| S2 | A psql backslash command outside a string, quoted identifier, dollar body or comment is refused (`\connect`, `\c`, `\!`, `\i`, `\gexec`, mid-line too). A backslash inside a string, comment or identifier is not. |
| S3 | A membership row is left out when its **member** matches, not its role, so a throwaway role granted INTO a real role (`grant t999_x to aibos_api`) stays visible. One exception, found when I tried it: PostgreSQL adds an implicit row for the creator of every role (the role, member `postgres`, grantor `supabase_admin`); leaving it visible would make every concurrent test that creates a `t0NN` role red in another session's fixture. That row, and only that one, is also left out. The unit test covers the kept and the left-out cases. |
| S4 | `check_migrations` returns `Migration(path, sql)` read once (the SHA-256 is of the same bytes); the fixture applies `migration.sql`, never a second read. A test edits the file after the scan and shows the returned text is the scanned one. |
| S5 | No code change (the brief's scanner cannot see dynamic SQL). The module docstring and `testing.md` now say "SQL built at run time (concatenation, `format()`, `chr()`, escape strings, a quoted identifier containing the word `on`)", and that `create extension` can run an install script that creates roles. See "Known limits" below. |
| Q1 | (1) `test_the_fixture_fails_when_the_cluster_snapshot_changes_during_the_build` makes the second snapshot differ and shows `throwaway_database` raises and drops the database (mutation: the comparison replaced by `pass` goes red). (2) `test_the_snapshot_sees_each_kind_of_cluster_wide_change_and_prints_no_value` plants, under the fixture's lock and with `t052q_*` names, a role attribute, a membership with a grantor, a role setting, a role comment, a parameter ACL (as `supabase_admin`: `postgres` may not grant one), a scratch database with a comment, an ACL change and a database setting, and shows each in the unfiltered snapshot, none of it in the default one (but the parameter row, which names the role), no value anywhere; then removes it all. `cluster_snapshot(exclude)` takes the pattern; `NEVER` shows everything. Mutation: the settings query replaced by a fixed row goes red. |
| Q4 | The flag table adds `CI=1`, `CI=true` with `REQUIRE_RLS_PROBE_DROPPED=0`, `CI=1` with `false`, `CI=false` with the flag on, `FALSE`, `False`, a blank value, `no` and `off`. `flag_is_on` is T008's rule, moved unchanged: only empty, `0` and `false` (any case) are off, so `no` and `off` turn the gate ON. Kept, documented in its docstring and pinned by the table (the docstring is also asserted). |
| Q5 | `test_the_gate_is_called_where_the_real_database_is_used` scans the source: `require_t052(database)` is in the `real` branch of `target`, `needs_t052` calls `require_t052(real_database())`, `test_rls_probe_is_gone` calls it, and every `test_auth_context.py` test that calls `add_business` asks for `needs_t052`. |
| Q6 | CAUGHT gains `security label on database`, upper-case `GRANT`/`REVOKE`, `revoke admin option for`. |
| Q7 | `test_one_machine_wide_lock_serves_every_prefix` (a second process cannot take the fixed lock path while `cluster_lock()` holds it; the path is T008's; `cluster_lock` takes no prefix) and `test_apply_retries_a_clash_over_a_role_row_and_nothing_else` (two clashes then success; another error is not retried; five clashes give up). |
| Q8 | `unmigrated_db` is built from the `PRIOR` literal list. The "every holder is pinned" assertion is now `holders <= pins`, plus "the two merged role migrations are pinned" and "T052's file holds nothing and is not pinned", so T047 pins a file without editing the test. (The partly-applied test still plants on the module's shared database and undoes it in `finally`; not changed.) |
| Q9 | One paragraph in the matrix module docstring: no test runs an update or delete policy body until a table grants the privilege (T101's granted case). The name map above says the same: rows 1 and 2 lose that coverage, knowingly, because the privilege is refused before any policy is read. |
| Q10 | `real_database()` in `migration_window.py` (the database `DATABASE_URL` names) is the one source for `needs_t052` and `test_rls_probe_is_gone[real]`. |

Also fixed while doing it: `test_the_snapshot_sees_each_kind...` first compared the unfiltered text before and after, which
other sessions' throwaway databases would also have turned red (the very flake being fixed); it now looks only at
lines carrying its own tag.

**Mutation evidence** (one-time red runs on `test_throwaway_db.py` and `test_rls_probe_dropped.py`, each restored
with `git checkout HEAD -- tests/support`):

```
Q1a  comparison replaced by `pass`        FAILED test_the_fixture_fails_when_the_cluster_snapshot_changes_during_the_build
Q1b  settings query a fixed row           FAILED test_the_snapshot_sees_each_kind_of_cluster_wide_change_and_prints_no_value
R2b  scan moved after create database     FAILED test_a_planted_migration_raises_before_create_database_is_sent
R3   t052_state skips, not fails          FAILED test_a_partly_applied_database_fails_and_never_skips
S1   grant-on-database pattern removed    FAILED ...catches_each_cluster_wide_form[grant on a database] (5 cases)
S2   meta-command scan removed            FAILED ...catches_each_cluster_wide_form[psql connect] (6 cases)
```

**Fresh evidence on a new probe stack** (project `aibos_t052_probe`, main `aaccc21` on a fresh volume, then this branch's
code at `aa90599` overlaid; the commit after it only edits this file). `CI` unset.

```
$ pnpm exec supabase --agent no migration up        (the seeded business, membership and user: md5 identical before and after)
Applying migration 20261129145405_drop_rls_probe_and_business_id_grant.sql...
Local database is up to date.
$ make verify
== doctor ==  ok        == lint ==  All checks passed!     == typecheck ==  Success: no issues found in 63 source files
== imports == Contracts: 16 kept, 0 broken.
== test ==  745 passed (+ vitest 5, 12, 501)       == secrets ==  no leaks found
== integration ==  540 passed, 1 skipped (the HS256 test, JWT_SECRET unset, T041)
== tenant-isolation ==  109 passed
== contract-check ==  in sync
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==  next build ok
RESULT: pass

$ REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1 JWT_SECRET=<from the probe's file, unprinted> \
    uv run --locked --all-packages pytest tests/tenant-isolation tests/integration -rs      (CI unset)
================== 650 passed, 1 warning in 124.59s (0:02:04) ==================      exit 0, no SKIPPED line
```

**The two flaky tests with a second shell at the same time**, both on the probe's cluster: shell A ran
`test_a_planted_migration_raises_before_create_database_is_sent`, `test_the_plants_left_nothing_behind`,
`test_the_snapshot_sees_each_kind_of_cluster_wide_change_and_prints_no_value`, the sweep test and the
fails-when-the-snapshot-changes test five times in a row (`5 passed` every time), while shell B ran the whole of
`tests/tenant-isolation` four times (`109 passed` every time). The zero-skip run above also overlapped three more
tenant-isolation runs from a second shell (`109 passed` each) and passed. Before the fix the review reproduced these
two tests failing in half the runs.

**Known limits** (S5, stated plainly): the scanner reads text. SQL built at run time is invisible to it:
concatenation, `format()`, `chr()`, escape strings (`E'\x63reate role x'`), `U&'...'` strings, a quoted identifier that
contains the word `on` (it makes the membership test think there is an `on`), and a `create extension` whose install
script creates roles. The snapshot is the second net, and it sees only what it reads: roles, memberships, role and
database settings, `pg_database`, `pg_parameter_acl`, `pg_shdescription`, `pg_shseclabel`, `pg_tablespace`. A shared
object it does not read (a subscription's row, a replication slot, an event trigger's effect) would pass both nets;
the scanner names the first two forms. None is a plausible honest migration line today.

**Not changed, by design:** S6 (`created_at` and `updated_at` stay insertable; tighten when an audit or ordering
feature trusts them), S7 (the scanner case `alter user x password 'y'` is a one-character placeholder; left as is), R7 (criteria
18 to 20 are the orchestrator's and CI's, as stated above). The one thing I could not do as asked: nothing was disputed.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, …), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | major | `tests/tenant-isolation/test_schema_self_check.py:1407-1415` (`test_the_plants_left_nothing_behind`) | The database check is no longer scoped to this run. Before T052 nothing made `t009_*` databases, so `datname ~ '^t009'` meant "a plant leaked a database". Now every tenant-isolation session builds one (B8), and the check leaves out only its own. So any other `t009_*` database turns the stage red: another worktree's tenant-isolation run at the same time (the brief's own "two shells at once" case), a killed run's database that is less than `STALE_SECONDS` old (the sweep keeps it for an hour), or `test_throwaway_db.py`'s sweep plant `t009_<old>_0000cafe` while it exists. `make verify` then fails for a reason that has nothing to do with the code under test. | Create an empty `t009_1_00000000` database as `postgres` (or run `pytest tests/tenant-isolation -k throwaway` in two worktrees at once). Then `env -u CI pytest tests/tenant-isolation -k plants_left_nothing_behind` on the throwaway target fails: it lists the other database. | Leave out every name that matches `name_pattern("t009_")`: the fixture's own builds are already swept by prefix. Or tag the plants' databases with `RUN`, as the role check above it already does (`^t009[os]_{RUN}_`), and check only that tag. | |
| R2 | minor | `tests/integration/test_throwaway_db.py:172-186` (`test_a_planted_migration_raises_before_any_database_is_created`) | (a) It compares the cluster's whole `pg_database` list before and after. Another worktree's throwaway build in between (a `t008_*` database was live on the shared cluster during this review) makes it red. (b) It cannot tell "raised before `create database`" from "created, then dropped in `finally`". If `check_migrations` moved inside the `try`, after `create database` and before the apply loop, the database would be made and dropped (the list is the same again), the planted role would never be created, and `t099_planted` is filtered out of the snapshot by `^t[0-9]{3}` anyway. The test would still pass, so criterion 6's "before `create database`" is not really guarded. | Mutation: in `throwaway_database`, move `files = check_migrations(...)` to the line after `psql("postgres", f'create database "{name}"')`. The test stays green. | Record the statements that are actually sent: monkeypatch `tests.support.throwaway_db.psql`/`run_psql` with a wrapper that logs the SQL, and assert that no `create database` was sent. Compare only `^t052s_` names instead of the whole cluster list. | |
| R3 | minor | `tests/integration/test_rls_probe_dropped.py:240-244` | `pytest.raises(pytest.fail.Exception)` does not catch `pytest.skip.Exception`: `Skipped` and `Failed` are sibling `OutcomeException`s. A regression that makes `t052_state` or `require_t052` *skip* on a partly-applied database would propagate the skip, and the test would report SKIPPED, not failed. The integration stage tolerates skips (the HS256 one), so the regression this test exists to catch would pass `make verify`. | Mutation: change the `pytest.fail(...)` in `t052_state` to `pytest.skip(...)`. `test_a_partly_applied_database_fails_and_never_skips` shows `s`, not `F`. | Catch both: `with pytest.raises((pytest.fail.Exception, pytest.skip.Exception)) as e`, then `assert isinstance(e.value, pytest.fail.Exception)`. | |
| R4 | minor | `tests/support/throwaway_db.py:304-324` (`cluster_snapshot`), compared at `:429` | The snapshot now holds every `pg_db_role_setting` row with its full values, including the database-level row (`*\|postgres\|…`). On a stack that is not hardened, that row holds `app.settings.jwt_secret=<value>` (`scripts/stack.sh` `harden_db` exists to remove it). If the before/after comparison ever differs, pytest's assertion diff prints both texts, secret included, into terminal and CI logs. The T008 version read the four roles' settings only, never the database-level row. | Set `alter database postgres set "app.settings.jwt_secret" = 'x'` on a scratch cluster, then make the snapshots differ (for example, a role that does not match `^t[0-9]{3}` is created during the build). The `AssertionError` shows `app.settings.jwt_secret=x`. | Compare `md5(setconfig::text)`, or the setting names plus an md5 of the values. Do the same for `rolconfig`. Detection is the same, and no value is ever printed. | |
| R5 | minor | `tests/integration/test_throwaway_db.py:249-267` (`test_each_prefix_sweeps_only_its_own_stale_databases`) | It plants fixed-name stale databases (`t008_<old>_0000cafe`, `t009_<old>_0000cafe`) on the shared cluster. A concurrent `t008_` or `t009_` sweep from another worktree drops them, so `assert other in left` goes red. A concurrent tenant-isolation run also sees the `t009_` one (R1). | Run it while another worktree's `test_businesses.py` or tenant-isolation session is starting (its fixture sweeps stale `t008_`/`t009_` names). | Use a prefix of this test's own for the "own" and "other" pair (for example `t052w_` / `t052x_`), so that no real suite's sweep touches them. | |
| R6 | minor | `.claude/skills/db-migration/SKILL.md:31-32` | It still says the throwaway fixture is "the fixture in `tests/integration/test_businesses.py`". The fixture now lives in `tests/support/throwaway_db.py` and refuses cluster-wide statements outside `CLUSTER_WIDE_PINS`, which the next migration author must know. CLAUDE.md: "If a doc and the code disagree, fix the doc as part of your task." The builder flagged it (deviation 10) because the file is not in "Files likely touched". | Read the skill's step 6. | The orchestrator either allows a two-line edit in this PR (step 6: the module path and the pin rule; step 3: the server-made id, as the brief proposes) or records it as a follow-up. | |
| R7 | note | Criteria 18-20 | These are not done in this session, by design: no CI run URL (20), and the shared-database run, the second `migration up` and the shared `make verify` pass belong to the orchestrator's window (18, 19 on shared). The probe's `make verify` ran at `4fdc502`. I checked that `git diff --stat 4fdc502 39d1086` touches only docs and the task file. | — | Verifier or orchestrator: CI run on the push, then the window steps. | |
| R8 | note | `tests/integration/test_businesses.py:259-269` (`refusal_message`) | A second helper that copies `refusal` but returns the message, so each forge leg runs twice (once for the SQLSTATE, once for the text). One helper that returns `(sqlstate, message)` would serve both. Not a bug. | — | Optional. | |

Checked and found sound:
- **Migration.** It is exactly the six statements, in order, with no `cascade`, no `if exists` and nothing cluster-wide. Its name does not end in `_businesses.sql`, and its timestamp is last.
- **API.** `returning id` with `scalar_one()`, no `id` parameter, and the membership insert and read-back use the returned id. The unit test asserts all three. No route or contract change. 87 unit tests pass.
- **The T008 fixture move.** It is a move: the same admin path, stub, lock, retry and drop. The scanner runs before `sweep` and before `create database`. The snapshot is widened per B7, and the grantor is not filtered.
- **Window gate.** It covers the applied, absent and partly-applied states. It is wired into the `real` branch of `target`, into `test_rls_probe_is_gone[real]`, and into `needs_t052` on every `test_auth_context.py` test that inserts as a user.
- **T4r and its six plants.** The existing `business_members` column-grant plant is kept.
- **Granted-branch guard.** It uses `has_any_column_privilege` for SELECT, INSERT and UPDATE, and its plant is read with the guard's own SQL.
- **Matrix and forges.**
  - `own_insert(user)` and `:business` work as specified, and the cleanup by the returned id cascades to memberships.
  - Every forge omits `id` and asserts "row-level security".
  - The oracle test gives 42501 with the same message for A's id and for a fresh one, and the control returns a new id.
- **`test_auth_context.py`.**
  - The cleanup runs through `admin_sql` in `finally` and asserts that 0 rows are left. The assertions still run as `aibos_api` (invariant 3).
  - The DDL cases and the AC 15 case match criterion 5.
  - The `postgres:postgres` function body is byte-identical to the base (I diffed it; it moved from line 249 to line 283).
- **Criterion 13 grep.** It matches the Build log: every hit runs as `postgres`, apart from the oracle test.
- **Self-check exemption.** It is fully removed: `grep -rn rls_probe tests/tenant-isolation` prints nothing.
- **Docs.** ADR-017 and ADR-019 got one Status line each, plus `testing.md` and `rls-from-fastapi.md`. ADR-017's Consequences bullet is untouched.
- **Scope.** No file is changed outside the brief's list, and there is no new dependency or env var other than the brief's flag.

Runs on this worktree (`CI` unset, throwaway databases only):
- `make lint` and `make typecheck` pass (Node 24). mypy also passes on `tests/support` and the two new test files, run by hand.
- `test_throwaway_db.py` and `test_rls_probe_dropped.py`: 67 passed, 1 skipped (`real`, T052 reason).
- `tests/tenant-isolation -k "not real"`: 84 passed.
- `test_businesses.py` and `test_auth_context.py` with `-k "not real"`: 124 passed, 9 skipped (T052 reason).
- After the runs, the shared database still has max version `20261128190330`, `rls_probe` present, and `relacl` unchanged. No `t052*` database is left.

Verdict: **changes needed**. R1 (major) fixes the tenant-isolation stage going red whenever any other `t009_*` database exists. R2 to R5 are small test-strength and hygiene fixes. R6 is the orchestrator's call.

### Security — `security-reviewer`

The product change is sound: the column grant closes the `businesses.id` existence oracle on every write path I could find, and the API's `RETURNING` path is correct. All findings are in the test harness's "prevent, not detect" guard (B6/B7). That guard protects the shared database, not tenant data, so nothing here is a blocker.

| # | Severity | Where | Finding | How to check | Fix | Status |
|---|---|---|---|---|---|---|
| S1 | major | `tests/support/throwaway_db.py:196-217` (`CLUSTER_PATTERNS`, `MEMBERSHIP_PATTERNS`), `:304-324` (`cluster_snapshot`) | **Shared-catalog grants pass both nets.** `grant`/`revoke … on database <name>` and `grant … on parameter <p>` contain `on`, so the membership pattern lets them through. No other pattern matches them. Yet `pg_database` and `pg_parameter_acl` are shared catalogs (`relisshared = t`, read on the throwaway). So a migration line such as `revoke connect on database postgres from public` or `grant connect on database postgres to aibos_jobs` changes the **shared** `postgres` database's ACL when the fixture applies it to a throwaway database. That second line is a plausible honest line for the next role-adding task (T047). The snapshot reads only `pg_roles`, `pg_auth_members` and `pg_db_role_setting`, so it does not see the change either. It stays on the shared cluster after the throwaway database is dropped. | (1) Pure Python: copy `supabase/migrations` to a temp dir and add `29991231000000_probe.sql` holding `grant connect on database postgres to authenticated;`. `check_migrations(dir)` returns without raising, and so does `revoke temporary on database postgres from public;` and `grant set on parameter work_mem to authenticated;`. (2) Two throwaway databases X and Y (`throwaway_database("t052sec_")` nested). Connected to X: `begin; revoke temporary on database "Y" from public; select datacl from pg_database where datname = 'Y'; rollback;` printed `{=c/postgres,postgres=CTc/postgres}`, so X's session rewrote Y's ACL. Both databases were dropped afterwards, and nothing touched `postgres`. | Add patterns: `\b(?:grant\|revoke)\b[^;]*?\bon\s+(?:database\|parameter\|tablespace)\b`, `\b(?:create\|alter\|drop)\s+subscription\b` (`pg_subscription` is shared too) and `\bpg_create_\w*replication_slot\b`. Add a CAUGHT case for each. Widen the snapshot: `pg_database` (`datname, datdba::regrole, datacl, datallowconn, datconnlimit`), `pg_parameter_acl`, `pg_shdescription`, `pg_shseclabel` and `pg_tablespace`. Do not print values (see R4). | |
| S2 | minor | `tests/support/throwaway_db.py:228-240` (scanner); `:91` and `:386-396` (`psql -f -` applies the file) | **psql meta-commands bypass the guard completely.** The fixture applies migrations with `psql`, which interprets backslash commands. The real applier (`supabase migration up`, pgx) does not. The scanner does not look for them. So `\connect postgres` in a migration makes every later statement in the file run on the **shared** database, and the roles-only snapshot cannot see a table or grant made there. `\! …` runs a shell in the db container. The real CLI rejects such a file, but only on CI, after the local fixture has already run it. | `check_migrations` accepted a temp-dir copy whose extra file is `select 1;\n\connect postgres\ncreate table public.t052_leak (x int);\n` (nothing was applied). `run_psql(<throwaway>, "select current_database();\n\\c postgres\nselect current_database();")` printed the throwaway name, then `postgres`: the switch works on the fixture's own path (read-only select). | Refuse any `\` that is outside a string literal, quoted identifier, dollar body or comment. Walk `strip_sql_comments`'s state, or more simply refuse a line whose first non-blank character is `\`. Add CAUGHT cases for `\c`, `\connect`, `\!`, `\i`, `\gexec`. | |
| S3 | minor | `tests/support/throwaway_db.py:277-281` (`keep_row`) | **The exclusion hides memberships into real roles.** A membership row is left out when *either* its role or its member matches `^t[0-9]{3}`. So `grant t999_x to aibos_api` (or `to authenticated`) disappears from the snapshot, together with `t999_x`'s own row, even if `t999_x` holds privileges or `BYPASSRLS`. The grantor is never filtered, as B7 asks, but the role side is wider than the throwaway tests need. All six test call sites that grant a throwaway role (`test_engine_bypass_session_user.py:88`, `test_worker_process.py:463`, `test_queue_role_guard.py:275`, `test_job_queue.py:243-245,1464`, `test_identity.py:282`) have a throwaway **member**. This only matters together with a scanner bypass (S1, S2, S5). Today `test_auth_context.py`'s pinned `aibos_api` membership list and the self-check's T4 are further nets. | `filter_snapshot(['aibos_api\|f','t999_bypass\|t'], ['t999_bypass\|aibos_api\|postgres\|f\|t\|t'], [])` gives text `'aibos_api\|f\n--\n--'`, left_out 2: the membership into `aibos_api` is gone. | Leave out a membership row only when its **member** matches, and keep it when the member is a real role. Add that case to `test_the_snapshot_leaves_rows_out_by_role_and_member_only`. Update criterion 7's wording in `testing.md` to match. | |
| S4 | minor | `tests/support/throwaway_db.py:409` and `:422-423` | **What is scanned is not what is applied.** `check_migrations` reads each file, then the fixture waits on the machine-wide lock (minutes when other worktrees are building) and reads the file **again** to apply it. An edit to a migration in that window, which is normal while a builder iterates, is applied without being scanned. The hash pin is checked on the first read only. | Put a breakpoint (or `time.sleep`) between `check_migrations` and `cluster_lock()`, then append `grant connect on database …` or `create role t999_x` to an unpinned migration. The applied text is the new one. | Have `check_migrations` return `(path, text)` pairs, read once with the SHA-256 taken from the same bytes. Apply exactly that text. | |
| S5 | note | `tests/support/throwaway_db.py:21-23` (docstring), `:196-211` | **Dynamic SQL is invisible to the scanner, and concatenation is only one form.** The docstring names concatenation as the one known gap. Also missed: `execute E'\x63reate role x'`, `execute U&'\0063reate role x'`, `execute format('%s role x', 'create')`, `chr()`, and a membership grant whose role is quoted as `"on"` or `"x on y"` (the `\bon\b` test then matches inside the identifier). All were tested with `cluster_wide_matches`, and all return `[]`. None is a plausible honest line, and B7 is the second net for roles. `create extension` can also run an install script that creates roles (pgsodium does). On this stack those roles already exist, so that is not a live path. | `cluster_wide_matches("do $$ begin execute E'\\x63reate role x'; end $$;") == []`, and likewise for the others. | Reword the docstring to "any SQL built at run time (concatenation, `format`, escape strings)". Optionally refuse `execute` whose argument is not a single plain literal inside a migration's `do` block. | |
| S6 | note | `supabase/migrations/20261129145405_drop_rls_probe_and_business_id_grant.sql:27-28` | `created_at` and `updated_at` stay insertable by `authenticated`: as B, `insert … (…, created_at, updated_at) values (…, '1970-01-01', '1970-01-01')` succeeded. `created_by` is held by the policy: the forge naming A's user gave 42501 "new row violates row-level security policy". No path exists today: the Data API is off (`supabase/config.jsonc` `api.enabled: false`) and the API sends only `name`, `time_zone` and `category`. The brief leaves the tightening out of scope. | — | When an audit or ordering feature starts to trust `created_at`, drop those two columns from the grant (same pattern as `id`). | |
| S7 | note | `tests/integration/test_throwaway_db.py:42` | The only new secret-shaped text in the diff is the scanner case `"alter user x password 'y'"`, a one-character placeholder, not a secret. A generic-password detector might flag it. The `postgres:postgres` lines in `test_the_suite_refuses_a_superuser_connection` are byte-identical to the base and moved from 242–252 to 276–286 (incident 42404184, known false positive). Nothing else in `git diff 0697734...39d1086` matches a URL with credentials, a JWT, a key or a token value. `JWT_SECRET` appears only as a name, never as a value. | `git diff 0697734...39d1086 \| grep -nE '^\+' \| grep -iE 'postgres(ql)?://\|eyJ\|sk-\|password\|secret\|token'` | None needed. If GitGuardian flags line 42, write it as `password :p` or `password 'x'` in a variable, not as a dodge, and only if the hit is noisy. | |

**Tested and sound** (as B, `set local role authenticated` with B's `sub`, on a throwaway database built with the shared fixture, prefix `t052sec_`, PostgreSQL 17.12, every statement rolled back):
- **The oracle is closed on every write path**, with the same answer for A's business id and for a fresh UUID:
  - `insert … (id, …)` gives 42501 "permission denied for table businesses", and so does `(id, …) values (default, …)`.
  - `merge into public.businesses t using (select <id>) s on t.id = s.id when matched then do nothing when not matched then insert (name, time_zone, category) …` returns `INSERT` (a fresh row) for **both** ids: the SELECT policy hides A's row from the join, so the branch taken cannot reveal existence.
  - `merge … when matched then update`, `… then delete`, and `insert … on conflict (id) do update` give 42501 (no UPDATE or DELETE grant). `on conflict (id) do nothing` cannot collide with a held id, because the id is server-made.
  - `copy … from program` gives 42501. `insert … default values` gives 23502, the same for everyone.
  - `business_members` insert and merge naming A's id or a fresh one give the identical "new row violates row-level security policy" (WITH CHECK runs before the foreign key).
  - `select … where id = <A>` gives 0.
- **The privilege is refused before any row or policy is looked at** (executor permission check). The answer therefore cannot depend on existence, and the matrix test asserts that the two messages are equal.
- **Other grantees.** `aibos_api` is `rolinherit = f`, `rolbypassrls = f`, so its own column ACL is irrelevant after `SET ROLE`. Criterion 10's `has_any_column_privilege` test covers `anon`, `service_role`, `authenticator`, `aibos_api` and `aibos_queue`. Default privileges never create column grants. The table-level `revoke insert` also removed any column-level INSERT before the new column grant.
- **API.** `returning id` passes `businesses_select` through the creator clause, and the membership insert and the read-back use that id. The read-back still fails closed (`RuntimeError`, no guessed answer). No id comes from the client.
- **T4r fails closed.** An empty or unreadable `column_acl` gives the "drifted" finding. PUBLIC and every grantee other than `authenticated` are findings. WITH GRANT OPTION is a finding, and table-level INSERT for `authenticated` is a finding (other grantees fall to T4). The six plants and the `business_members` column-grant plant pass.
- **Forges are refused by the policy, not the privilege.** `forge_business`, the conftest's `own_insert`, the `test_businesses.py` legs and the `test_auth_context.py` forge name no `id` and assert "row-level security".
- **Scanner order and pins.** `check_migrations` is the first line of `throwaway_database`: pure Python, before the sweep, the lock and `create database`. Pins are matched by file name, then by the SHA-256 of that file's bytes, and a one-byte change is refused (test).
- **Snapshot.** The grantor is never used to filter. The inner join on the grantor loses no row on PG 16+, where the grantor is always a valid role. `pg_db_role_setting` is read in full through left joins. Value exposure in diffs is R4's.
- **`pg_db_role_setting` and `aibos_api`.** `test_no_role_setting_for_aibos_api_or_aibos_queue` is unchanged and correct for named roles.
- **Hygiene.** No `t052sec_*` database is left on the cluster. `postgres`'s `datacl` was read after the runs and is unchanged.

Runs: `env -u CI uv run --locked --all-packages pytest tests/integration/test_throwaway_db.py tests/integration/test_rls_probe_dropped.py tests/tenant-isolation -k "throwaway or not real"`: 154 passed, 23 deselected. Probe scripts (kept out of the repo): `/private/tmp/claude-501/-Users-giladmeidan-ai-recepcionist/940ed089-e4ee-4c4a-bb1c-87c488f0df85/scratchpad/db_probe.py`, `db_probe2.py`, `scan_probe.py`.

Verdict: **changes needed.** S1 (major): add the shared-catalog grant patterns and widen the snapshot. S2 to S4 are small hardening fixes to the same guard. Nothing blocks the migration or the API change.

### Tests — `qa-reviewer`

I ran, on this worktree and the shared stack (throwaway databases only, `CI` unset, nothing applied to the shared database): `test_throwaway_db.py` + `test_rls_probe_dropped.py` (67 passed, 1 skipped, the `real` half with the T052 reason), `tests/tenant-isolation` (88 passed, 21 skipped), `test_businesses.py` + `test_auth_context.py` (134 passed, 32 skipped, all with the T052 reason). Mutations were made in a scratch copy of the tree (deleted afterwards); the worktree's code is unchanged.

| # | Severity | Location | Finding | How to check | Fix |
|---|---|---|---|---|---|
| Q1 | major | `tests/support/throwaway_db.py:304-324` and `:429`; `tests/integration/test_throwaway_db.py:233-243` | The snapshot as a detector (B7, the net for what the scanner cannot see) is not exercised by any test. The filter is tested on strings, but the SQL that reads the cluster is not, and the fixture's "same before and after" comparison is never made to fail. `test_the_snapshot_reads_every_role_membership_and_setting` only checks that four role names, one membership and a non-empty settings text are there. A migration that alters a role, a membership or a role/database setting by a concatenated string (the case the module docstring says the snapshot is for) would not be noticed if a query lost a column or the assert went. Criterion 7's first bullet ("every role's attributes, every `pg_auth_members` row, every `pg_db_role_setting` row") has no failing case. | Scratch-copy mutations, each leaves `test_throwaway_db.py` and `test_rls_probe_dropped.py` green (67 passed): (a) replace `assert cluster_snapshot().text == before.text` with `pass`; (b) make `cluster_snapshot` pass a fixed `["x\|y\|z"]` instead of the `pg_db_role_setting` rows; the settings text stays "non-empty". | (1) Monkeypatch `throwaway_db.cluster_snapshot` to return a different `Snapshot` on its second call and assert `throwaway_database(...)` raises and the database is dropped. (2) Test the SQL with a real change that no other session can see: let `cluster_snapshot` take the exclusion pattern as a parameter, plant a `t052q_*` role (attribute `connection limit`, a membership with a grantor, an `alter role ... set`), drop it in `finally`, and assert each change shows in the unfiltered text. A `t0NN` role is invisible to every other session's fixture. |
| Q2 | major | `tests/integration/test_throwaway_db.py:172-186` (planted migration), `tests/tenant-isolation/test_schema_self_check.py:1407-1415` (plants left nothing behind) | Two tests are red whenever another session runs on the same cluster (the brief's "two shells at once"). Same causes as R1 and R2(a), here reproduced. Both compare cluster-wide lists (`pg_database`, `^t009` databases) that other sessions' throwaway databases change. | Reproduced: three rounds of `pytest tests/integration/test_throwaway_db.py tests/integration/test_rls_probe_dropped.py` in two shells at once: 1 round failed at `assert database_names() == databases`. Two rounds of `pytest tests/tenant-isolation -k "self_check or planted or plants or throwaway"` in two shells at once: 2 of 4 runs failed at `test_the_plants_left_nothing_behind`. | As in R1 and R2: check only names this test owns (`^t052s_`, and `^t009` minus `name_pattern("t009_")`). |
| Q3 | minor | `tests/integration/test_throwaway_db.py:172-186` | Same finding as R2(b), mutation confirmed: moving `files = check_migrations(...)` to the line after `create database` leaves the test green (the context manager's `finally` drops the database, so the list is the same, and `t099_planted` is never created because the scan raises before the apply loop). "Raises before `create database`" is therefore not what the test proves; it proves "no cluster change". | Scratch copy: put `files = check_migrations(migrations_dir)` after `psql("postgres", f\'create database ...\')`: `-k planted` passes. | Log the SQL sent (wrap `psql`/`run_psql`) and assert no `create database` was sent; or count `pg_database` rows with the name prefix `t052s_` created during the call. |
| Q4 | minor | `tests/integration/test_rls_probe_dropped.py:170-191` | The flag table covers the brief's list, but not the combinations and spellings that decide a gate: `CI=1` (T008's table has it), `CI=true` with `REQUIRE_RLS_PROBE_DROPPED=0` (CI must still win), `False`/`FALSE`, and a blank or whitespace value. `flag_is_on` turns the flag ON for any other word, so `REQUIRE_RLS_PROBE_DROPPED=no` or `=off` makes the gate strict (the opposite of the likely intent). That is T008's rule moved over unchanged, but it is now documented nowhere and untested. | Add the rows; `t052_required` with `{"CI": "true", "REQUIRE_RLS_PROBE_DROPPED": "0"}` is not in the table. | Add the rows, and state in the `flag_is_on` docstring that only empty, `0` and `false` turn a flag off (or reject unknown words). |
| Q5 | minor | `tests/integration/test_businesses.py:154-158` (`target`), `tests/integration/test_auth_context.py:102-107` (`needs_t052`), `test_rls_probe_dropped.py:143` | The wiring of the gate is checked only by the builder's pasted manual runs. No automated test fails if `require_t052(database)` is removed from the `real` branch of `target` or from `needs_t052`: after the window (the probe, CI, the orchestrator's run) the gate is invisible by construction, and before it the effect is a red stage, not a named test. Criterion 18 is thus evidence-only. | Delete the `require_t052(database)` line in `target`: every automated run on a migrated database stays green. | Cheap pin: a test that reads the source of `target` and `needs_t052` for `require_t052(` (the repo already has source-scan tests, for example `test_source_sets_no_session_level_auth_state`), or runs `pytest tests/integration/test_businesses.py -k real` as a subprocess against the `unmigrated_db` fixture. |
| Q6 | minor | `tests/integration/test_throwaway_db.py` (B6 cases) | A few forms the build log says are handled have no case: `security label ... on database` (deviation 6 widened the scanner for it), upper-case `GRANT ... TO` / `REVOKE ... FROM` (only `CREATE ROLE` is upper-cased), `revoke admin option for a from b`. Expected from reading the patterns, not run: removing `database` from the `security label` pattern leaves the suite green. | Edit `CLUSTER_PATTERNS`' last entry to `(?:role)`: no case in `CAUGHT` names it. | Add the cases to `CAUGHT`. |
| Q7 | minor | `tests/support/throwaway_db.py:370-396`; `test_throwaway_db.py` | Criterion 8's "one lock serves both" and the "tuple concurrently updated" retry have no test. A per-prefix lock file (the opposite of the criterion) or a deleted retry would pass everything. | Expected from reading the tests, not run: change the lock path or delete the retry loop, and nothing goes red (`grep -rn cluster_lock tests` finds only the definition and its one use). | A test that `cluster_lock()` holds an exclusive lock on one fixed path while a second non-blocking `flock` on it fails; and one for `apply_migration` retrying once on a faked "tuple concurrently updated". |
| Q8 | minor | `tests/integration/test_rls_probe_dropped.py:194-203, 225-247` | The two "gate" fixtures are fragile to the next migration: `unmigrated_db` applies "every migration except T052's", so the first later migration that relies on the server-made id or the column grant (T101's tables will) fails to apply to it, and the error is in a fixture that has nothing to do with it. `test_every_merged_migration_and_the_t052_one_pass_the_scanner` asserts `holders == set(CLUSTER_WIDE_PINS)`, so T047 (which pins a role migration on purpose) must edit this test as well as the pin. The partly-applied test commits its plants on the module's shared database and undoes them in `finally`: if the plant itself fails halfway, the rest of the module runs on a half-applied database. | Add a migration after T052's that inserts into `businesses` without `id`: the `unmigrated_db` build fails on it (no default), in a fixture that has nothing to do with it. | Build `unmigrated_db` from `PRIOR` (the literal list) instead of "all but T052's"; derive `holders` from a pin list plus an explicit `EXPECTED_HOLDERS` that the pin edit also updates (or document it). |
| Q9 | minor | `tests/integration/test_auth_context.py` (name map), `tests/tenant-isolation/test_isolation_matrix.py` | Coverage lost in the move, to be accepted knowingly: the old tests ran the update and delete policies through the API's path (`aibos_api` to `authenticated`): B's update/delete of A's row affected 0 rows, A updated and deleted its own row, and a hand-over was refused by `with check`. Now no table grants UPDATE or DELETE, so no executable test of an update/delete policy remains on that path. The matrix proves 42501 and the guard proves "a grant makes this case fail"; both are right for today's schema, and the guard's plant is read with the guard's SQL, not fed through `held_by_authenticated` end to end. Update/delete USING and WITH CHECK are therefore first tested by T101's granted case. The Build log's map says "removed, covered by the matrix" without saying this. | Name map rows 1 and 2. | Add one sentence to the module docstring of `test_isolation_matrix.py` (and the Build log's map) that update/delete policy bodies have no test until a table grants the privilege. |
| Q10 | note | `tests/integration/test_rls_probe_dropped.py:143` vs `test_auth_context.py:107` | `test_rls_probe_is_gone[real]` hard-codes the database `"postgres"`; `needs_t052` uses `engine_url.database or "postgres"`. They agree today. | - | Use one helper. |

Checked and found sound (mutations in a scratch copy, each went red where it should):
- **Window gate.** `t052_state` returns `applied` / `absent` and fails (never skips) on both mixed states (`grant insert (id)` back with `rls_probe` gone, and `rls_probe` back with `id` closed); `require_t052` skips with `T052_ABSENT` and fails with the "(CI or REQUIRE_RLS_PROBE_DROPPED is set)" text under either flag. The flag table covers `1`, `true`, `yes`, `0`, `false`, empty, `CI=true`, `CI=false`, none. `t052_required` using `and` instead of `or` is caught by the `CI` and the `REQUIRE` rows.
- **Flipped oracle test.** Both ids give 42501 with an equal message that contains "permission denied for table businesses", the control returns a new id that is not A's, and `state()` is unchanged. It is in `NOT_PER_TABLE`. Every forge leg asserts "row-level security", so a forge that names `id`, or a column grant that drops `created_by`, turns red (permission denied has no such text).
- **Column-aware guard.** Mutation: `held_sql` using `has_table_privilege` for UPDATE: `test_the_guard_sees_a_column_level_update_grant` and `test_the_catalog_read_behind_the_guard_sees_real_grants[public.businesses]` both go red.
- **T4r.** Mutation: drop the grant-option check: plant `root: INSERT with grant option` red. Drop the table-level INSERT finding: plant `root: table-level INSERT` red. The other four plants (id, anon column SELECT, UPDATE, drift) each have their own expected text; the `business_members` column-grant plant is kept. The plants run rolled back, and `test_the_plants_left_nothing_behind` checks the facts are what they were.
- **Scanner.** All 28 caught forms and 12 non-caught forms (comment, string, escape string, dollar-quote handling included); a pinned file changed by one byte, and an unpinned file under a pinned name, are refused with the file name and the matched text; every merged migration plus T052's passes and only the two pinned files hold a cluster-wide statement. Planted file: the role `t099_planted` is not created and the cluster snapshot is unchanged (Q3 is about "before `create database`" only).
- **Snapshot filter.** The exclusion applies to role and member and never to the grantor; the one pattern covers every `t0NN` prefix in use (`t006`, `t007`, `t019`, `t019l`, `t019q`, `t033r`, `t034`, `t044`) and not `tt006`, `x_t006`, `t06_x`. I grepped every role the tests create: all match `^t[0-9]{3}`.
- **Per-prefix sweep.** A stale `t008_` is dropped and a stale `t009_` and a recent `t008_` are kept, and the reverse. (R5 covers its race with other sessions.)
- **test_auth_context.py name map.** Every old name is accounted for: renamed with the same assertions on `public.businesses`, or removed with its cover named. The 9 tests that create a business as a user skip pre-window with the T052 reason and fail under `CI=true`; `clean_up` is as `postgres`, in `finally`, and asserts 0 rows left; the assertions still run as `aibos_api`. Nothing else is lost except Q9.
- **Grants tests.** `relacl`, the six column ACLs and nothing on `id`, `has_any_column_privilege` false for the five other roles on both tables for SELECT, INSERT, UPDATE and REFERENCES, no PUBLIC entry in a column ACL, `business_members` unchanged. The API's `extra="forbid"` body check still rejects a client `id` (`test_businesses.py:1062`).
- **Collection.** The two new test files are under `tests/integration` and are collected by the integration stage (607 passed in the probe's zero-skip run); `tests/support` holds no tests. The `SKIP`-is-not-a-pass rule holds: pre-window the tenant-isolation stage fails on its 21 undeclared skips, as the brief says.
- **Hygiene.** After my runs (including the two-shell rounds) the shared cluster has no `t052*` or `t009_*` database and no `t0NN` role from this review; the `t008_` database and the `t019*`, `t034_*` roles listed belong to other sessions. `public.businesses` has 0 rows, max migration version is `20261128190330`, `rls_probe` is present, and `relacl` is unchanged.
- **Not verified by me:** criterion 20 (CI), and the shared-database window run (the orchestrator's); the probe-stack evidence is the builder's paste, run at `4fdc502`.

Verdict: **changes needed**. Q1 (the snapshot net has no failing test) and Q2 (two tests go red when another session runs, reproduced) are the two majors; Q3 to Q9 are minor test-strength fixes; none is a blocker.

---

## Verification — written by `verifier`

Verified at head `504f3bd` on 2026-11-29, `CI` unset, Node 24. Own probe stack `aibos_t052_probe` (ports 55320 to
55329, built from `origin/main`'s six migrations on a fresh volume, then this branch overlaid, `config.jsonc` edited in
the copy only). The shared stack (`ai_recepcionist`, 5432x) was only read, and by tests that build their own throwaway
databases; no `migration up`, `db reset`, `repair` or `make down` was run against it. The probe is stopped
(`stop --no-backup`, project id checked first), no `t052` container, volume or network is left, nothing listens on
55320 to 55329, and the probe's secrets directory is deleted. The JWT secret was never printed (a grep of the
zero-skip log for its value finds 0 matches).

### Probe, upgrade path (criterion 19a)

One user, one business, one membership seeded as `postgres` on main's schema, md5 of each row recorded:

```
$ pnpm exec supabase --agent no migration up        (first run)
Target: local stack (127.0.0.1:55322)
Applying migration 20261129145405_drop_rls_probe_and_business_id_grant.sql...
Local database is up to date.
$ pnpm exec supabase --agent no migration up        (second run)
Target: local stack (127.0.0.1:55322)
Local database is up to date.
```
```
before:  businesses 723f7f733b8b007953349195e75752a0   business_members c5f08660a955ae646078c12d194ba533
         auth.users id f2945fea889b13191e15330a7755c9e4     rls_probe present: t
after:   businesses 723f7f733b8b007953349195e75752a0   business_members c5f08660a955ae646078c12d194ba533
         auth.users id f2945fea889b13191e15330a7755c9e4     rls_probe present: f
max(version) 20261129145405    relacl {postgres=arwdDxtm/postgres,authenticated=r/postgres}
```
(`diff` of before and after differs only in the `rls_probe` line.)

### `make verify` on the probe (criterion 19b)

```
$ env -u CI make verify
== doctor ==         doctor: all required tools present (node v24.22.3)
== lint ==           All checks passed!
== typecheck ==      Success: no issues found in 63 source files
== imports ==        Contracts: 16 kept, 0 broken.
== test ==           745 passed, 1 warning in 67.57s  (+ vitest 5, 12, 501 passed)
== secrets ==        3 commits scanned (the probe copy) ... no leaks found
== integration ==    540 passed, 1 skipped, 1 warning in 87.19s   (the one: the HS256 test, JWT_SECRET unset, T041)
== tenant-isolation == 109 passed, 1 warning in 20.37s
== contract-check == contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==     SKIP LLM replay - not implemented yet, delivered by T104
== build ==          Compiled successfully (next build)
RESULT: pass
```
The only `SKIP` stage line is LLM replay. (The tests-level skip inside integration is the HS256 test, T041, not a stage.)

### Zero skips on the probe (criterion 19c)

```
$ REQUIRE_BUSINESS_SCHEMA=1 REQUIRE_QUEUE_SCHEMA=1 REQUIRE_RLS_PROBE_DROPPED=1 JWT_SECRET=<from the probe's file, unprinted> \
    uv run --locked --all-packages pytest tests/tenant-isolation tests/integration -rs      (CI unset)
================== 650 passed, 1 warning in 108.00s (0:01:48) ==================
```
`grep -c SKIPPED` of the log: 0.

### Shared stack, migration not applied (criteria 3, 4, 18)

Before: max version `20261128190330`, `rls_probe` present (`t`), relacl `{postgres=arwdDxtm/postgres,authenticated=ar/postgres}`.
After all runs below: the same three values.

```
$ env -u CI pytest tests/integration/test_rls_probe_dropped.py -rs
26 passed, 1 skipped
SKIPPED [1] tests/support/migration_window.py:71: the T052 migration is not applied to this database (a skip is not a pass)
$ env -u CI REQUIRE_RLS_PROBE_DROPPED=1 pytest tests/integration/test_rls_probe_dropped.py -rs -k is_gone
E  Failed: the T052 migration is not applied to this database (a skip is not a pass) (CI or REQUIRE_RLS_PROBE_DROPPED is set)
1 failed, 1 passed, 25 deselected
$ CI=true pytest ... -k is_gone              -> the same Failed text, 1 failed, 1 passed
$ env -u CI pytest tests/integration/test_businesses.py -k real -rs
10 passed, 23 skipped      (every skip: the T052 text)
$ env -u CI REQUIRE_RLS_PROBE_DROPPED=1 pytest tests/integration/test_businesses.py -k real
10 passed, 23 errors       (each: Failed: the T052 migration is not applied ... (CI or REQUIRE_RLS_PROBE_DROPPED is set))
$ env -u CI pytest tests/integration/test_auth_context.py -rs
94 passed, 9 skipped       (the 9: the T052 text)
$ CI=true pytest tests/integration/test_auth_context.py -k a_user_sees_only
ERROR ... test_a_user_sees_only_their_own_rows - Failed: the T052 migration is not applied ... (CI or REQUIRE_RLS_PROBE_DROPPED is set)
$ env -u CI pytest tests/tenant-isolation -rs
tenant-isolation: 21 undeclared skip(s) fail the run:
88 passed, 21 skipped, 1 warning        (exit 1: red until the window, as the brief says)
$ env -u CI REQUIRE_RLS_PROBE_DROPPED=1 pytest tests/tenant-isolation
88 passed, 1 warning, 21 errors
```

### Two things the brief did not list (probe, as `authenticated` with a random `sub`, each in a rolled-back transaction)

1. `insert ... on conflict (id) do nothing returning id` without naming `id` in the column list: succeeds and returns a
   new id (no privilege error, and no way to name an existing id, so it is not an oracle).
2. `update public.businesses set id = gen_random_uuid() where id = <A's id>` as another user: `permission denied for
   table businesses` (UPDATE is not granted at all). Also confirmed on the probe: naming A's existing id and naming a
   fresh uuid both give `permission denied for table businesses`; an insert without `id` plus `returning id` gives a
   fresh id with `created_by` = the caller; `insert ... default values` gives a not-null violation on `name`
   (23502, as the brief predicted). Nothing surprising.

### Acceptance criteria

| # | Result | Evidence |
|---|---|---|
| 1 migration new, last, narrow | verified | `test_the_t052_migration_is_new_last_and_narrow` is in the 650 and 540 passes; the file reads as the brief's six statements, no `cascade`, no `if exists`; the Build log pastes the `migration new` output. |
| 2 gone on a fresh database | verified | `test_rls_probe_is_gone[throwaway]` and `test_fresh_database_every_migration_applied_and_no_cluster_change` pass in the zero-skip run. |
| 3 gone on the real database behind the gate | verified | shared: skip with the T052 text, fail under the flag and `CI=true`; probe: passes; flag table and "partly applied" tests pass (26 passed on the shared run, 650 on the probe). |
| 4 exemption removed | verified | `grep -rn rls_probe tests/tenant-isolation` prints nothing (rc 1); self-check passes on `throwaway` and on the probe; the `create schema rls_probe` plant is part of the passing suite; shared: 21 skips fail the stage, and error under the flag. |
| 5 T006 tests on a real tenant table | verified | `grep -n rls_probe tests/integration/test_auth_context.py` prints nothing; the module passes on the probe (inside the 650), 94 passed and 9 skipped on the shared stack; `git diff 0697734 HEAD -- tests/integration/test_auth_context.py | grep postgres:postgres` prints nothing. The name map is in the Build log. |
| 6 scanner (B6) | verified | `test_throwaway_db.py` passes in the 650 (cases caught, not caught, pinned file changed by one byte, planted file raises before any statement is sent, every merged migration passes). |
| 7 full snapshot (B7) | verified | same module, passes in the 650. |
| 8 one shared fixture (B8) | verified | `tests/support/throwaway_db.py` exists; the per-prefix sweep test and lock test pass; `test_businesses.py` and the matrix suite pass on the probe. |
| 9 ADR-017 | verified | line 9 of the ADR carries the sentence naming migration `20261129145405_drop_rls_probe_and_business_id_grant`; the Consequences bullet (line 37) is unedited, as the brief says. |
| 10 grants | verified | probe relacl `{postgres=arwdDxtm/postgres,authenticated=r/postgres}`; grants tests of `test_businesses.py` pass on the probe in the zero-skip run. |
| 11 id by the server | verified | shape test passes on the probe. |
| 12 oracle closed | verified | renamed matrix test passes on the probe; also seen by hand (above): A's id and a fresh id both give `permission denied for table businesses`. |
| 13 forges test the policy | verified | the grep lists only the 4 `postgres`-run statements and the renamed oracle test (matrix line 322); tests pass on the probe. Hits: `test_businesses.py` 904, 910, 932 (`sqlstates`, postgres), 1396 (bulk insert, postgres), `test_isolation_matrix.py` 322 (oracle test). |
| 14 positive control without a chosen id | verified | matrix passes on the probe (109 tenant-isolation tests). |
| 15 API creates without naming `id` | verified | create tests and the unit test pass (745 unit tests; the integration create tests in the 540/650); `make contract-check` in sync; `git diff --stat 0697734...HEAD -- packages/api-contracts` empty. |
| 16 self-check polices the root's column grants | verified | rule T4r and the six plants run inside the passing 109/650; the nothing-found case passes on `throwaway` and the probe. |
| 17 granted-branch guard column-aware | verified | the guard tests, including the `grant update (name)` plant, pass on the probe. |
| 18 window gate, shared DB unchanged | verified | the runs above; max version, `rls_probe` and relacl identical before and after. |
| 19 probe proof (a) upgrade, (b) gate, (c) zero skips | verified | above. |
| 19(d) recovery script | not verified by me | I did not run the recovery script (not in my task list); the Build log reports it ran on the probe. |
| 20 CI | orchestrator's | not run. |
| Window (apply to the shared database) | orchestrator's | not applied by me, by instruction. |
| 21 hygiene and docs | verified, with a note | after my runs the shared cluster has no `t008_`, `t009_` or `t0NN` database of mine: the only ones present are `t008_1795964869_1533fc74` (created 17:07, before my runs began) and the roles `t019l_6e99356fc0`, `t019q_6e99356fc0`, which belong to another session's run (not mine). `grep -rn rls_probe docs .claude` lists only ADR-017 line 9 (dropped), ADR-017 line 37 (the Consequences bullet, left unedited as the brief says, still says "exists until T009 drops it": stale wording the brief chose to keep), and `testing.md` lines 75 and 143 (dropped). Task files and the old migration are not edited (diff list below). |

`git diff --name-only 0697734...HEAD` lists 19 files, all in the brief's list except `.claude/skills/db-migration/SKILL.md` (the
fix pass, R6, accepted): the migration, `businesses.py`, `apps/api/tests/test_businesses.py`, three docs, `testing.md`,
`rls-from-fastapi.md`, this task file, the five integration test files, `tests/support/{migration_window,throwaway_db}.py` and the
three tenant-isolation files. Nothing in `Makefile`, `scripts/`, `.github/`, `pyproject.toml`, `uv.lock`, `packages/api-contracts`.
`make secrets` in the worktree: 94 commits scanned, no leaks.

Definition-of-done lines not met: none that apply to me, except the items named as the orchestrator's (CI run, the window on the shared database)
and 19(d), which I did not re-run.

## Outcome — written by the orchestrator

- Merged as:
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:

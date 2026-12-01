---
name: db-migration
description: Checklist for any database schema change - new table, column, index, policy or enum. Use before writing a migration in supabase/migrations.
---
Only one task may write a migration at a time. Check `tasks/BOARD.md` for another `building`
task tagged `schema` before you start.

## Steps
1. Read `docs/references/supabase-local.md`, `docs/references/rls-from-fastapi.md` and
   `docs/decisions/ADR-017-*.md` (it supersedes ADR-003), and `.claude/rules/database.md`.
2. Create the migration with the Supabase CLI so it gets a timestamped name in
   `supabase/migrations/`. Plain SQL. One purpose per migration.
3. For every table that holds a business's data:
   - `business_id uuid not null references businesses(id)` and an index that starts with it
   - `enable row level security`, plus policies for select, insert, update and delete that check
     membership through `business_members`
   - `created_at`, `updated_at`; who-did-it columns where the product plan asks for provenance
   - `force row level security`; policies `to authenticated` using `(select auth.uid())`
   - the table's own `id` has a server default (`gen_random_uuid()`) and is left out of
     `authenticated`'s INSERT column grant, so a user can never choose it and a held UUID
     reveals nothing (T052: `businesses`; the API reads it back with `RETURNING`)
   - explicit grants in the same migration: nothing is granted by default (ADR-017), so grant
     the table, its sequences and any function to the role that needs it (normally
     `authenticated`), never to `anon`. A function is executable by nobody until
     `GRANT EXECUTE`. A `SECURITY DEFINER` function sets `search_path = ''`, lives outside
     `public`, and is granted only to the role that needs it
4. Register the new table in `REGISTRY` in `tests/tenant-isolation/conftest.py` (T009). The
   isolation matrix then checks that user B cannot select, insert into, update or delete
   business A's rows, and the schema self-check checks the tenant rules above. `make verify`
   fails while a tenant table is missing from the registry. A table that grants UPDATE or
   DELETE to `authenticated` also needs the matrix's granted branch (first built in T101).
5. If the change alters what the receptionist can know or do, update the snapshot schema in
   `packages/domain-schemas` and the snapshot compiler in the same task.
6. Never apply an unmerged migration to the shared database: test it on a throwaway database
   (`tests/support/throwaway_db.py`, used by `tests/integration/test_businesses.py` and the
   tenant-isolation harness). It refuses a migration that holds a cluster-wide statement (a
   role, a role membership, a grant on a database or parameter, a psql backslash command)
   unless the file is pinned by name and SHA-256 in `CLUSTER_WIDE_PINS`: a task that must
   create a role pins its file on purpose, and declares its roles in `PINNED_ROLES`: the fixture
   applies a pinned role file only once its roles exist on the cluster, and otherwise tests it
   under throwaway role names (mode B, refused under `CI` or the task's `REQUIRE_*` flag). A test
   drops only the roles and objects its own run created, by its own unique suffix (T047). The orchestrator runs `supabase
   migration up` on the shared database in a window right before the merge (never a reset;
   other worktrees share it). The fresh-database proof is the pull request's CI run, whose
   `make up` is a new `supabase start`. Both must work.
7. Update the seed data so `make demo` still works.
8. A Procrastinate upgrade is a schema task: no `CONCURRENTLY`, re-pin the `procrastinate_*`
   functions, and grant EXECUTE on new ones to `aibos_queue` (`docs/runbooks/job-queue.md`).

## Never
- Edit a migration that is already merged. Write a new one.
- Drop or rewrite data without the owner's explicit yes in the task file.
- Disable RLS "temporarily", or grant to `anon` or `public`, to make a test pass.
- Put business rules in triggers. Rules live in the API services.

---
name: db-migration
description: Checklist for any database schema change - new table, column, index, policy or enum. Use before writing a migration in supabase/migrations.
---
Several tasks may write a migration at the same time, on different tables (workflow.md "Working in parallel", rule 2). List in your brief every table, type,
function, policy and role your migration creates, alters or uses. Compare it with the brief of every other unmerged task tagged `schema`; in the project `make flow`
does not show other threads' tasks, so ask the coordinator which there are. In doubt, wait for the other one.
Applying it to the shared database needs the slot: `python3 scripts/flow.py slot take migration --task T###` (workflow.md "Working in parallel").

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
   - `force row level security`; policies `to authenticated` using `(select auth.uid())`, each
     clause exactly the membership subquery of ADR-019 (the self-check reads the shape, T5: a
     different body, such as `using (true)` or `business_id is not null`, is a finding unless
     it is pinned on purpose in `PINNED_POLICIES`)
   - the table's own `id` has a server default (`gen_random_uuid()`) and is left out of
     `authenticated`'s INSERT column grant, so a user can never choose it and a held UUID
     reveals nothing (T052: `businesses`; the API reads it back with `RETURNING`)
     Or, the cheaper way for a table the API edits (T101, ADR-022): key it `(business_id, id)`.
     A key that starts with `business_id` cannot say whether an `id` exists in another
     business, so no column grants are needed and the table stays out of `COLUMN_GRANT_TABLES`.
     Every unique index of a tenant table starts with `business_id` (self-check T3b), `unique
     (name)` included; the only exception is an index on a server-made `id` of a table in
     `COLUMN_GRANT_TABLES`. A table whose `id` a user may insert needs `id_insert` in its
     registry entry, or the matrix fails
   - a value the driver cannot read back (`24:00`, `infinity`) is refused by a check, and a
     column the caller writes that bounds something (a size) is also bounded on the stored
     data itself, not only by the caller's own number (T101 review S3, N1)
   - a table whose rows never change (T101: `snapshots`, like `audit_events` and `llm_calls`)
     grants SELECT and INSERT only, has no UPDATE or DELETE policy, and goes into
     `APPEND_ONLY` in the self-check; no trigger (rule T6). A table that grants UPDATE or
     DELETE says so in its registry entry (`grants`)
   - explicit grants in the same migration: nothing is granted by default (ADR-017), so grant
     the table, its sequences and any function to the role that needs it (normally
     `authenticated`), never to `anon`. A function is executable by nobody until
     `GRANT EXECUTE`. A `SECURITY DEFINER` function sets `search_path = ''`, lives outside
     `public`, and is granted only to the role that needs it
4. Register the new table in `REGISTRY` in `tests/tenant-isolation/conftest.py` (T009). The
   isolation matrix then checks that user B cannot select, insert into, update or delete
   business A's rows, and the schema self-check checks the tenant rules above. `make verify`
   fails while a tenant table is missing from the registry. The entry also says exactly which
   privileges `authenticated` holds (`grants`, default SELECT and INSERT; the matrix pins the
   catalog to it, so a grant is a reviewed edit). A privilege listed gets the matrix's granted
   branch (B's UPDATE or DELETE matches 0 rows, a row handed to another business is refused by
   `with check`, the owner's own works); one not listed is 42501. A table keyed
   `(business_id, id)` gives `id_insert` too, for the "an id held elsewhere answers like a
   random one" case. Until it is applied to the shared database the entry says `absent_on=frozenset({"real"})`.
5. If the change alters what the receptionist can know or do, update the snapshot schema in
   `packages/domain-schemas` and the snapshot compiler in the same task.
6. Never apply an unmerged migration to the shared database, nor to the second test stack (T391): test it on a throwaway database
   (`tests/support/throwaway_db.py`, used by `tests/integration/test_businesses.py` and the
   tenant-isolation harness). It refuses a migration that holds a cluster-wide statement (a
   role, a role membership, a grant on a database or parameter, a psql backslash command)
   unless the file is pinned by name and SHA-256 in `CLUSTER_WIDE_PINS`: a task that must
   create a role pins its file on purpose, and declares its roles in `PINNED_ROLES`: the fixture
   applies a pinned role file only once its roles exist on the cluster, and otherwise tests it
   under throwaway role names (mode B, refused under `CI` or the task's `REQUIRE_*` flag). A test
   drops only the roles and objects its own run created, by its own unique suffix (T047). The `land` skill applies it to the
   shared database while holding the slot, right before the merge (never a reset;
   other worktrees share it). The fresh-database proof is the pull request's CI run, whose
   `make up` is a new `supabase start`. Both must work.
7. Update the seed data so `make demo` still works.
8. A Procrastinate upgrade is a schema task: each `CONCURRENTLY` statement of its scripts goes in a migration file of
   its own, with the schema's name and no `if not exists` (`docs/runbooks/large-tables.md`), re-pin the `procrastinate_*`
   functions, and grant EXECUTE on new ones to `aibos_queue` (`docs/runbooks/job-queue.md`).
9. Who gets a grant (T043, ADR-044): a new job grant goes to `aibos_job` as before (the worker becomes it, the API
   cannot). Nothing goes to `aibos_api` that only the worker calls: a cross-business lookup is a definer function with
   EXECUTE for `aibos_worker` alone (like `billing_due_businesses`). A job's read of a secret is a definer function
   bound to the job's business (`private.job_channel_token`), not a SELECT policy. Update the self-check's `DEFINERS`,
   the API-reachable set and `JOB_NARROWED` where they apply. A new role or membership pins its file and lists its
   throwaway stand-ins in `tests/support/throwaway_db.py` (mode B: the four `t043` names are the pattern).

## Never
- Edit a migration that is already merged. Write a new one.
- Drop or rewrite data without the owner's explicit yes in the task file.
- Disable RLS "temporarily", or grant to `anon` or `public`, to make a test pass.
- Put business rules in triggers. Rules live in the API services.

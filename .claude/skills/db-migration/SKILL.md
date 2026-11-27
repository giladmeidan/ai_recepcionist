---
name: db-migration
description: Checklist for any database schema change - new table, column, index, policy or enum. Use before writing a migration in supabase/migrations.
---
Only one task may write a migration at a time. Check `tasks/BOARD.md` for another `building`
task tagged `schema` before you start.

## Steps
1. Read `docs/references/supabase-local.md`, `docs/references/rls-from-fastapi.md` and
   `docs/decisions/ADR-003-*.md`.
2. Create the migration with the Supabase CLI so it gets a timestamped name in
   `supabase/migrations/`. Plain SQL. One purpose per migration.
3. For every table that holds a business's data:
   - `business_id uuid not null references businesses(id)` and an index that starts with it
   - `enable row level security`, plus policies for select, insert, update and delete that check
     membership through `business_members`
   - `created_at`, `updated_at`; who-did-it columns where the product plan asks for provenance
4. Add an isolation test in `tests/tenant-isolation` for the new table: user B cannot select,
   insert into, update or delete business A's rows. The suite fails the build if you forget.
5. If the change alters what the receptionist can know or do, update the snapshot schema in
   `packages/domain-schemas` and the snapshot compiler in the same task.
6. Apply on a fresh database (reset) and on top of the current one. Both must work.
7. Update the seed data so `make demo` still works.

## Never
- Edit a migration that is already merged. Write a new one.
- Drop or rewrite data without the owner's explicit yes in the task file.
- Disable RLS "temporarily", or grant to `anon` or `public`, to make a test pass.
- Put business rules in triggers. Rules live in the API services.

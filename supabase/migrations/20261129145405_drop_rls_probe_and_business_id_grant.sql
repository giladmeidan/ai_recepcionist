-- T052 (with T057): two small changes that belong in one migration window.
--
-- 1. Drop `rls_probe`, T006's TEST-ONLY schema (ADR-017: it must not reach hosted Postgres).
--    It holds `notes` and nothing else, and no row (read 2026-11-28 and 2026-11-29), so the
--    drop loses no data. There is no `cascade` on purpose: an object nobody expected makes the
--    migration fail loudly instead of disappearing. The T006 auth-context tests now run on
--    `public.businesses`. Approved by the owner in the batch message of 2026-11-28 (T009 open
--    question 10).
--
-- 2. `authenticated` can no longer choose `public.businesses.id` on insert (T009 review C1,
--    security S11). Before, B could insert a row naming A's business id: the policy passed (B is
--    the creator) and the primary key answered 23505, so a held UUID revealed that a business
--    exists. Now `id` has a server default, the table-level INSERT grant is replaced by a column
--    grant that leaves `id` out, and naming `id` gives 42501 whether or not it exists. The API
--    reads the id back with RETURNING (the creator clause of `businesses_select` lets the creator
--    see the row before any membership exists). `postgres`, the owner, keeps its privileges.
--    `created_by`, `created_at` and `updated_at` stay insertable: tightening them is not this
--    change.
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement.

drop table rls_probe.notes;
drop schema rls_probe;

alter table public.businesses alter column id set default gen_random_uuid();
revoke insert on public.businesses from authenticated;
grant insert (name, time_zone, category, created_by, created_at, updated_at)
  on public.businesses to authenticated;

comment on column public.businesses.id is
  'Made by the server (gen_random_uuid). authenticated cannot name it on insert (T052).';

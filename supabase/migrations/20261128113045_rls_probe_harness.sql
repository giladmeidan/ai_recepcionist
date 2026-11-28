-- T006 / ADR-017: TEST-ONLY harness for the auth-context tests. T009 drops this schema.
-- It is not a tenant table (no business_id, no foreign key to auth.users), so tests can use
-- random UUIDs as users. It must not reach hosted Postgres (M4): T009 removes it first.

create schema rls_probe;
-- Only `authenticated` may look inside. anon, service_role and PUBLIC get nothing.
grant usage on schema rls_probe to authenticated;

create table rls_probe.notes (
  id uuid primary key default gen_random_uuid(),
  owner_sub uuid not null,
  body text not null,
  created_at timestamptz not null default now()
);

alter table rls_probe.notes enable row level security;
alter table rls_probe.notes force row level security;

-- `(select auth.uid())` is evaluated once per statement. A missing user gives NULL, and
-- `owner_sub = NULL` is never true, so no context means no rows.
create policy notes_select on rls_probe.notes for select to authenticated
  using (owner_sub = (select auth.uid()));
create policy notes_insert on rls_probe.notes for insert to authenticated
  with check (owner_sub = (select auth.uid()));
create policy notes_update on rls_probe.notes for update to authenticated
  using (owner_sub = (select auth.uid()))
  with check (owner_sub = (select auth.uid()));
create policy notes_delete on rls_probe.notes for delete to authenticated
  using (owner_sub = (select auth.uid()));

-- Explicit, and only to `authenticated`: the default privileges no longer grant anything.
grant select, insert, update, delete on rls_probe.notes to authenticated;

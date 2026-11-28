-- T006 / ADR-017: the API's login role, and no automatic grants on new public objects.
-- Roles and grants only: no table, no password.
--
-- Re-runnable on purpose. Roles are cluster-wide and can outlive a database reset, so every
-- statement here must succeed whether or not the role, the membership or the revokes
-- already exist.

-- 1. The application role: the one the API logs in as. It cannot bypass Row-Level Security,
--    owns nothing and inherits nothing. Its only power is to SET ROLE authenticated, and the
--    API does that inside a transaction (identity.user_session_scope). With no context set,
--    every tenant table answers "permission denied" to it.
--    No PASSWORD here: migrations reach hosted Postgres at M4. `make up` sets the local one.
do $$
begin
  if not exists (select from pg_roles where rolname = 'aibos_api') then
    create role aibos_api
      login nosuperuser nobypassrls nocreatedb nocreaterole noreplication noinherit
      password null;
  end if;
end
$$;

-- Always applied, so these attributes are enforced even when the role already existed.
-- (No PASSWORD clause: a re-run must not wipe a password that `make up` has set. No
-- SUPERUSER, BYPASSRLS or REPLICATION clause either: the migration role is not a superuser
-- and Postgres refuses it any ALTER that names them, even to turn them off.)
alter role aibos_api login nocreatedb nocreaterole noinherit;

-- The three attributes the migration role cannot alter must still be off. Fail the
-- migration, loudly, if a pre-existing role has any of them.
do $$
begin
  if exists (
    select from pg_roles
    where rolname = 'aibos_api' and (rolsuper or rolbypassrls or rolreplication)
  ) then
    raise exception 'role aibos_api must not be superuser, bypassrls or replication';
  end if;
end
$$;

-- 2. The one membership: SET ROLE authenticated, but never inherit its privileges and
--    never administer it. Separate statements: one option per WITH is the documented form.
grant authenticated to aibos_api with inherit false;
grant authenticated to aibos_api with set true;
grant authenticated to aibos_api with admin false;

-- 3. Nothing a role creates in `public` is granted to the Data API roles by default.
--    Every table grants explicitly, and only to `authenticated`.
--    `postgres` is the role the Supabase CLI runs migrations as.
alter default privileges for role postgres in schema public
  revoke all on tables from anon, authenticated, service_role;
alter default privileges for role postgres in schema public
  revoke all on sequences from anon, authenticated, service_role;
alter default privileges for role postgres in schema public
  revoke all on functions from anon, authenticated, service_role;

-- 4. Same end state for anything that already exists in `public`. A no-op today (public
--    holds no table); it keeps the result identical whichever task merges first.
revoke all on all tables in schema public from anon, authenticated, service_role;
revoke all on all sequences in schema public from anon, authenticated, service_role;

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

-- T047 / ADR-020: the role a background job reads tenant data as, and the API login's right
-- to switch to it. A role and one membership only: no table, no grant on any object (the
-- grants live in migration `job_principal`, which is not cluster-wide).
--
-- Re-runnable on purpose, like `queue_role`: roles are cluster-wide and can outlive a
-- database reset, so every statement here must succeed whether or not the role or the
-- membership already exists. This file is pinned by name and SHA-256 in
-- `tests/support/throwaway_db.py` (`CLUSTER_WIDE_PINS`, `PINNED_ROLES`): an edit to it
-- needs a new hash on purpose.

-- 1. The job role. NOLOGIN: nobody connects as it. The worker's connections log in as
--    `aibos_api` (DATABASE_URL), pass the bypass-role check, and the business scope then
--    switches to this role for one transaction (`SET LOCAL ROLE`, through set_config). It
--    owns nothing, is a member of nothing, and cannot bypass Row-Level Security.
do $$
begin
  if not exists (select from pg_roles where rolname = 'aibos_job') then
    create role aibos_job
      nologin nosuperuser nobypassrls nocreatedb nocreaterole noreplication noinherit;
  end if;
end
$$;

-- Always applied, so these attributes are enforced even when the role already existed.
-- (No SUPERUSER, BYPASSRLS or REPLICATION clause: the migration role is not a superuser and
-- Postgres refuses it any ALTER that names them, even to turn them off.)
alter role aibos_job nologin nocreatedb nocreaterole noinherit;

-- The three attributes the migration role cannot alter must still be off. Fail the
-- migration, loudly, if a pre-existing role has any of them.
do $$
begin
  if exists (
    select from pg_roles
    where rolname = 'aibos_job' and (rolsuper or rolbypassrls or rolreplication)
  ) then
    raise exception 'role aibos_job must not be superuser, bypassrls or replication';
  end if;
end
$$;

-- 2. The API login may become the job role (SET ROLE), but never inherits its privileges and
--    never administers it. Separate statements: one option per WITH is the documented form.
--    `aibos_api`'s other memberships are not touched. `aibos_job` is not a bypass role, so
--    the API's startup role guard still passes.
--
--    Residual (owner decision 2026-12-01, ADR-020): SET ROLE checks the session user, so any
--    code on an `aibos_api` connection can switch to this role, set a business and its
--    marker, and read what the role may read for that business. The same class as ADR-017's
--    and ADR-018 Decision 3's residuals, closed by a worker login of its own (T043).
grant aibos_job to aibos_api with inherit false;
grant aibos_job to aibos_api with set true;
grant aibos_job to aibos_api with admin false;

-- 3. Nobody else may become the job role. Roles are cluster-wide and outlive a reset, so a
--    leftover or added member (a SET-only grant is enough) could `SET ROLE aibos_job` and
--    read what it may read. The members are exactly `aibos_api` and the migration role
--    itself, which Postgres makes a member of a role it creates.
do $$
begin
  if exists (
    select from pg_auth_members m
    where m.roleid = 'aibos_job'::regrole
      and m.member not in (
        'aibos_api'::regrole,
        (select r.oid from pg_roles r where r.rolname = current_user)
      )
  ) then
    raise exception 'role aibos_job has a member other than aibos_api';
  end if;
end
$$;

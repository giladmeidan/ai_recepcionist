-- T043 / ADR-044: the worker's own database login, `aibos_worker`, and the end of the API
-- login's right to become the job role or the queue role. Roles and memberships only: no
-- table, no grant on any object (the grants are in `..._worker_login_grants.sql`, which is
-- not cluster-wide).
--
-- Until now the worker connected as `aibos_api` and switched to `aibos_queue` and
-- `aibos_job` (ADR-018, ADR-020), so code serving a signed-in owner could switch too. From
-- here the chain is the same and only its member changes: the worker logs in as
-- `aibos_worker` (`WORKER_DATABASE_URL`), and `aibos_api` is back to ADR-017's one
-- membership, `authenticated`.
--
-- Re-runnable on purpose, like `job_role` and `queue_role`: roles are cluster-wide and can
-- outlive a database reset, so every statement must succeed whether or not the role or a
-- membership already exists. This file is pinned by name and SHA-256 in
-- `tests/support/throwaway_db.py` (`CLUSTER_WIDE_PINS`, `PINNED_ROLES`): an edit to it needs
-- a new hash on purpose. Before the merge window the role is absent from the shared
-- cluster, and the fixture then tests this file under throwaway names (mode B, ADR-020
-- decision 8, ADR-044 decision 9): it never reaches the real roles.

-- 1. The worker's login. LOGIN, no password here (migrations reach hosted Postgres at M4;
--    `make up` makes the local one). It owns nothing, inherits nothing, cannot bypass
--    Row-Level Security, and is a member of nothing but the two roles below.
do $$
begin
  if not exists (select from pg_roles where rolname = 'aibos_worker') then
    create role aibos_worker
      login nosuperuser nobypassrls nocreatedb nocreaterole noreplication noinherit
      password null;
  end if;
end
$$;

-- Always applied, so these attributes are enforced even when the role already existed.
-- (No PASSWORD clause: a re-run must not wipe a password that `make up` has set. No
-- SUPERUSER, BYPASSRLS or REPLICATION clause: the migration role is not a superuser and
-- Postgres refuses it any ALTER that names them, even to turn them off.)
alter role aibos_worker login nocreatedb nocreaterole noinherit;

-- The three attributes the migration role cannot alter must still be off. Fail the
-- migration, loudly, if a pre-existing role has any of them.
do $$
begin
  if exists (
    select from pg_roles
    where rolname = 'aibos_worker' and (rolsuper or rolbypassrls or rolreplication)
  ) then
    raise exception 'role aibos_worker must not be superuser, bypassrls or replication';
  end if;
end
$$;

-- 2. The worker may become the queue role and the job role (SET ROLE), but never inherits
--    their privileges and never administers them. Separate statements: one option per WITH
--    is the documented form. `aibos_worker` is not a member of `authenticated`: it cannot
--    act as a user, and a process holding it has no user session to forge.
grant aibos_queue to aibos_worker with inherit false;
grant aibos_queue to aibos_worker with set true;
grant aibos_queue to aibos_worker with admin false;
grant aibos_job to aibos_worker with inherit false;
grant aibos_job to aibos_worker with set true;
grant aibos_job to aibos_worker with admin false;

-- 3. The API login no longer may become either. It keeps `authenticated` only.
revoke aibos_queue from aibos_api;
revoke aibos_job from aibos_api;

-- 4. Nobody else may become the job role or the queue role, and the worker is a member of
--    nothing else. Roles are cluster-wide and outlive a reset, so a leftover or added
--    member (a SET-only grant is enough: it needs no table right of its own) could
--    `SET ROLE aibos_job` and read what it may read. The members of each are exactly
--    `aibos_worker` and the migration role itself, which Postgres makes a member of a role
--    it creates. A grant by another grantor is not removed by the revokes above, so it
--    shows here too. The same for `aibos_worker` itself: SET ROLE follows a chain, so a
--    role granted the worker can become the job role and the queue role through it.
do $$
begin
  if exists (
    select from pg_auth_members m
    where m.roleid = 'aibos_job'::regrole
      and m.member not in (
        'aibos_worker'::regrole,
        (select r.oid from pg_roles r where r.rolname = current_user)
      )
  ) then
    raise exception 'role aibos_job has a member other than aibos_worker';
  end if;
  if exists (
    select from pg_auth_members m
    where m.roleid = 'aibos_queue'::regrole
      and m.member not in (
        'aibos_worker'::regrole,
        (select r.oid from pg_roles r where r.rolname = current_user)
      )
  ) then
    raise exception 'role aibos_queue has a member other than aibos_worker';
  end if;
  if exists (
    select from pg_auth_members m
    where m.member = 'aibos_worker'::regrole
      and m.roleid not in ('aibos_job'::regrole, 'aibos_queue'::regrole)
  ) then
    raise exception 'role aibos_worker is a member of a role other than aibos_job and aibos_queue';
  end if;
  if exists (
    select from pg_auth_members m
    where m.roleid = 'aibos_worker'::regrole
      and m.member not in (
        (select r.oid from pg_roles r where r.rolname = current_user)
      )
  ) then
    raise exception 'role aibos_worker has a member other than the migration role';
  end if;
end
$$;

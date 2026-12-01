-- T047 / ADR-020: what the job role may do, and the one helper its policies share. Nothing
-- here is cluster-wide (the role and its membership are in migration `job_role`, pinned),
-- so this file is applied to every throwaway database as written, with the role's name
-- switched to a throwaway name when the real role is not on the cluster yet.
--
-- 1. THE HELPER. `private.job_business_id()` is the business of the job that runs this
--    transaction, or NULL. The worker's scope sets two transaction-local settings in one
--    statement (`apply_job_business`): `aibos.job_business_id` and `aibos.job_xact`, the
--    id of the transaction it ran in. Any role can set a custom setting, so the business
--    is trusted only together with that marker: a business left on a pooled connection at
--    session level carries an older id (or none) and gives NULL. `pg_current_xact_id_if_
--    assigned()` returns the top-level id, savepoints included, and never assigns one; with
--    no id assigned the comparison is NULL and so is the answer. A value that is not a UUID
--    raises 22P02: an error, never a row.
--
--    SECURITY INVOKER on purpose (it reads only the caller's own settings, so a definer
--    would add power and no need), `search_path = ''`, and every name `pg_catalog`-qualified
--    (an unqualified type name would resolve in the caller's `pg_temp` first). EXECUTE for
--    the job role only.
--
--    The policy shape for this and every later table (ADR-020 Decision 2): `to aibos_job`
--    only, and the expression exactly `<key> = (select private.job_business_id())`. A user
--    policy (`to authenticated`) never names the helper or an `aibos.job_` setting: any role
--    can set those, so a user policy keyed on them would be a hole. The self-check (T4, T5,
--    F3, S4) pins all of it.
create function private.job_business_id()
returns pg_catalog.uuid
language sql
stable
set search_path = ''
as $$
  select case
    when pg_catalog.current_setting('aibos.job_xact', true)
         = pg_catalog.pg_current_xact_id_if_assigned()::pg_catalog.text
    then nullif(pg_catalog.current_setting('aibos.job_business_id', true), '')
           ::pg_catalog.uuid
  end
$$;

revoke all on function private.job_business_id() from public;
grant usage on schema private to aibos_job;
grant execute on function private.job_business_id() to aibos_job;

-- 2. THE TENANT ROOT. A job reads its own `businesses` row and nothing else (owner decision
--    2026-12-01): nothing on `business_members` or `audit_events`, no INSERT, UPDATE or
--    DELETE anywhere. Every later tenant table grants the job role what its jobs need, in
--    its own migration, and the job isolation matrix forces a case for it.
grant select on public.businesses to aibos_job;

create policy businesses_select_job on public.businesses
  for select to aibos_job
  using (id = (select private.job_business_id()));

-- 3. ENQUEUE FROM A JOB. A handler enqueues a follow-up as the job role: EXECUTE on the
--    definer enqueue function, and USAGE on its schema, which a call cannot work without.
--    That pair is all the job role holds in `procrastinate`: no table, no sequence, no
--    library function. The function's own marker check ties the enqueue to the job's
--    business, exactly as for `aibos_api` (ADR-018 Decision 5). These two grants are here
--    and not in a `*_procrastinate_*` file on purpose: the queue seam installs those files
--    into throwaway schemas without renaming this role.
grant usage on schema procrastinate to aibos_job;
grant execute on function procrastinate.aibos_enqueue_v1(text, jsonb) to aibos_job;

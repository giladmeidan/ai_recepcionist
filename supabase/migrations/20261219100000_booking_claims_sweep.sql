-- T331 step 3 (ADR-030 "Bad", ADR-034 decision 12, ADR-044): what the worker's calendar
-- reconciler needs to delete old booking claims and to know which businesses to look at.
-- Two things, and nothing else.
--
-- 1. DELETE ON `booking_claims` FOR THE JOB ROLE (`aibos_job`), the ADR-020 shape
--    (`business_id = (select private.job_business_id())`). T303 never let anyone delete a
--    claim ("Settling is an UPDATE, never a DELETE; a clean-up of old claims waits"); this
--    is that clean-up. The job for business A deletes A's claims and no other business's
--    (a policy of the one shape; the matrix in `tests/tenant-isolation` attacks it). What
--    the reconciler deletes, and when, is code (`modules/tools/claims.py`, `claims_store.py`):
--    claims whose key has a `bookings` row, its own `reconcile:` leftovers and a key's claims
--    after it removed or found gone an orphan event, all older than the grace (more than
--    `BOOKING_SECONDS`), and any claim past the keep age. `authenticated` still has no DELETE
--    (an owner included), `anon` nothing: the table's other grants and policies are untouched.
--
-- 2. THE TICK'S ONE CROSS-BUSINESS LOOKUP, `private.calendar_claims_due(min_age_seconds,
--    keep_age_seconds, max)`, as `billing_due_businesses`: SECURITY DEFINER (owner
--    `postgres`, which reads the forced tables), `search_path = ''`, every name qualified,
--    arguments bounded INSIDE the function (a bad one is 22023, never an unbounded scan or
--    an unbounded answer), business ids only, EXECUTE for the worker's login `aibos_worker`
--    alone (revoked from PUBLIC; `aibos_api`, `authenticated`, `anon` and the job role cannot
--    call it: the job role would see other businesses' ids). NOTE ON THE SIGNATURE: the brief
--    names `(min_age_seconds, max)`; the keep age is a third bounded argument because
--    "past the keep age" is a due condition of its own (below) and the lookup must not read
--    a setting it does not have.
--
--    WHICH BUSINESSES ARE DUE. The lookup must neither miss work nor hand back, tick after
--    tick, a business whose claims the worker cannot touch (those would sit at the head of
--    the list and starve the others under `max`). A business is due when it has a claim
--    that is:
--      (a) older than the keep age, any claim (the sweep deletes it with no calendar call);
--      (b) older than `min_age_seconds` (the grace) AND either keyed `reconcile:` (a leftover
--          of the reconciler's own, deleted with no call) or its key has a `bookings` row
--          (settled and booked: deleted with no call);
--      (c) older than the grace, keyed `create_booking:`, with no `bookings` row, whose slot
--          has NOT ended (`ends_at > now()`: an orphan in the past blocks nothing, so the
--          worker leaves its event alone and its claim waits for (a)), in a business that has
--          a CONNECTED Google Calendar (`integrations.provider = 'google_calendar'` and
--          `status = 'connected'`): an orphan candidate the worker can look at.
--    A business whose only claims are unreached (no Google connection, or `needs_reconnect`:
--    no call can be made) is NOT due until its claims pass the keep age, when (a) takes them
--    and the sweep deletes them. After a reconnect (c) holds again and the orphan check runs
--    on what is still there. The lookup reads no `outcome`: a `released` claim can still
--    have an orphan event (a create that timed out and happened).
--
--    WHAT THIS ORDER DOES AND DOES NOT PROMISE (T331 review S4). The order is the oldest due
--    claim first and `max` is at most 1000, so a business whose claims the worker cannot
--    finish stays at the head until they leave at the keep age. That is NOT starvation-proof:
--    one user who owns many businesses (the database does not limit them) and fills each
--    with old `reconcile:` claims (an owner may insert a claim with any key) can occupy the
--    head and delay other businesses' cleanup by many ticks. It is a DELAY of cleanup only:
--    nothing here deletes anything wrong, because every decision to delete an event stays
--    with the reconciler's own conditions, per business. A fair order or a bulk sweep apart
--    from the per-run limit is left for before the pilot (tasks/BEFORE_PILOT.md).
--
--    Bounds: `min_age_seconds` 61 to 86400 (more than the 60-second lease, which the table's
--    own check pins; at most a day), `keep_age_seconds` more than `min_age_seconds` and at most
--    365 days, `max` 1 to 1000. Settings in code (step 4) are at least as tight.
--
-- 3. AN INDEX on `created_at`, as `llm_calls_created_at_idx`: the lookup (and the sweep) read
--    claims by age across businesses; without it every tick scans the table.
--
-- No table, no column, no data touched. Nothing here is cluster-wide (the roles exist). Nothing
-- is granted to `anon`, `service_role` or `public`. The job role's file for this table
-- (`..._integrations_job_policy.sql`) stays as merged; this one adds the policy and the grant.

create policy booking_claims_delete_job on public.booking_claims
  for delete to aibos_job
  using (business_id = (select private.job_business_id()));

grant delete on public.booking_claims to aibos_job;

create index booking_claims_created_at_idx on public.booking_claims (created_at);

create function private.calendar_claims_due(
  min_age_seconds pg_catalog.int4,
  keep_age_seconds pg_catalog.int4,
  max pg_catalog.int4
)
returns table (business_id pg_catalog.uuid)
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  if calendar_claims_due.min_age_seconds is null
     or calendar_claims_due.min_age_seconds < 61
     or calendar_claims_due.min_age_seconds > 86400 then
    raise exception 'min_age_seconds must be between 61 and 86400' using errcode = '22023';
  end if;
  if calendar_claims_due.keep_age_seconds is null
     or calendar_claims_due.keep_age_seconds <= calendar_claims_due.min_age_seconds
     or calendar_claims_due.keep_age_seconds > 31536000 then
    raise exception 'keep_age_seconds must be more than min_age_seconds and at most 31536000'
      using errcode = '22023';
  end if;
  if calendar_claims_due.max is null
     or calendar_claims_due.max < 1 or calendar_claims_due.max > 1000 then
    raise exception 'max must be between 1 and 1000' using errcode = '22023';
  end if;
  return query
    select c.business_id
    from public.booking_claims c
    where c.created_at
            < pg_catalog.now()
              - pg_catalog.make_interval(secs => calendar_claims_due.keep_age_seconds)
      or (
        c.created_at
          < pg_catalog.now()
            - pg_catalog.make_interval(secs => calendar_claims_due.min_age_seconds)
        and (
          pg_catalog.starts_with(c.booking_key, 'reconcile:')
          or exists (
            select
            from public.bookings k
            where k.business_id = c.business_id and k.booking_key = c.booking_key
          )
          or (
            pg_catalog.starts_with(c.booking_key, 'create_booking:')
            and c.ends_at > pg_catalog.now()
            and exists (
              select
              from public.integrations i
              where i.business_id = c.business_id
                and i.provider = 'google_calendar'
                and i.status = 'connected'
            )
          )
        )
      )
    group by c.business_id
    order by pg_catalog.min(c.created_at), c.business_id
    limit calendar_claims_due.max;
end
$$;

revoke all on function private.calendar_claims_due(
  pg_catalog.int4, pg_catalog.int4, pg_catalog.int4) from public;
grant execute on function private.calendar_claims_due(
  pg_catalog.int4, pg_catalog.int4, pg_catalog.int4) to aibos_worker;

comment on function private.calendar_claims_due(
  pg_catalog.int4, pg_catalog.int4, pg_catalog.int4) is
  'The calendar reconciler''s one lookup (T331, ADR-030): the ids of businesses with a booking claim the worker can act on (past the keep age; past the grace and either a reconcile leftover, settled and booked, or an orphan candidate of a connected Google calendar whose slot has not ended), at most max (1 to 1000), oldest first. Ids only. Executable by aibos_worker only.';
comment on table public.booking_claims is
  'A slot held while create_booking reaches a calendar that does not refuse overlaps (T303, ADR-030): an overlapping claim of the same business with another booking key is refused while both leases (at most 60 s) run. Settled by UPDATE (kept or released). Only the job principal deletes (T331: the worker''s sweep of old claims, scoped to its own business); an owner and an administrator never do.';

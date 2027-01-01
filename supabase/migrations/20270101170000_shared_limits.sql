-- T383 (ADR-050): the limits that protect one user's or one salon's allowance are counted
-- in the database, so two copies of the server share them and a restart forgets none.
--
-- 1. `private.limit_uses`: one row per hit or per held place, with a user's or a salon's
--    id, the kind and the time it stops counting. Nothing else. It is not a tenant table
--    (no `business_id`, no foreign key: `subject_id` is a user or a salon, and a row
--    lives minutes, a day at most). RLS is on and forced with no policy, and no role is
--    granted anything: only the functions below, as their owner, reach it.
-- 2. Three SECURITY DEFINER functions, executable by `authenticated` alone:
--    `take_allowance` (the caller's own hit in a sliding window; the user comes from the
--    claims, never from the caller), `take_place` (one of a salon's places, for a member,
--    for a lease) and `leave_place` (gives a place back). No function takes a time: the
--    copies' clocks may differ, so time is the database's.
--
-- A take holds one advisory lock on (kind, subject) to its end and waits for nothing
-- after it, so the count is exact and two takes cannot deadlock. Old rows go as new ones
-- come: a successful take removes at most 50 expired rows of anyone and skips any another
-- transaction holds. No new job.
--
-- The numbers (how many, how long) are the caller's; the functions only refuse numbers
-- outside the bounds of the settings. No existing table or data is touched.

create table private.limit_uses (
  id pg_catalog.uuid primary key default pg_catalog.gen_random_uuid(),
  kind pg_catalog.text not null check (
    kind in ('brain_write', 'diary_write', 'publish', 'draft_start', 'turn',
             'preferences_suggest')
  ),
  subject_id pg_catalog.uuid not null,
  expires_at pg_catalog.timestamptz not null
);

create index limit_uses_subject_idx on private.limit_uses (kind, subject_id, expires_at);
create index limit_uses_expires_idx on private.limit_uses (expires_at);

alter table private.limit_uses enable row level security;
alter table private.limit_uses force row level security;

comment on table private.limit_uses is
  'Hits and held places of the limits shared by every copy of the server (T383). No role is granted anything: reached only through private.take_allowance, take_place and leave_place.';

-- 0: allowed and counted. Above 0: refused, nothing counted, and that many whole seconds
-- until a hit is free. Never null.
create function private.take_allowance(
  p_kind pg_catalog.text,
  p_limit pg_catalog.int4,
  p_window_seconds pg_catalog.float8
)
returns pg_catalog.int4
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_user pg_catalog.uuid;
  v_now pg_catalog.timestamptz;
  v_free pg_catalog.timestamptz;
begin
  if p_kind is null
     or p_kind not in ('brain_write', 'diary_write', 'publish', 'draft_start') then
    raise exception 'the kind is not an allowance' using errcode = '22023';
  end if;
  if p_limit is null or p_limit < 1 or p_limit > 100000 then
    raise exception 'the limit is out of range' using errcode = '22023';
  end if;
  -- NaN sorts above every number, so the upper bound refuses it.
  if p_window_seconds is null or p_window_seconds < 1 or p_window_seconds > 86400 then
    raise exception 'the window is out of range' using errcode = '22023';
  end if;
  -- The signed-in user, read as `private.is_business_member` reads it.
  v_user := coalesce(
    nullif(pg_catalog.current_setting('request.jwt.claim.sub', true), ''),
    (
      nullif(pg_catalog.current_setting('request.jwt.claims', true), '')
        ::pg_catalog.jsonb ->> 'sub'
    )
  )::pg_catalog.uuid;
  if v_user is null then
    raise exception 'no signed-in user' using errcode = '42501';
  end if;

  perform pg_catalog.pg_advisory_xact_lock(
    pg_catalog.hashtextextended('limits:' || p_kind || ':' || v_user::pg_catalog.text, 0)
  );
  -- After the lock: now() would be the time before the wait.
  v_now := pg_catalog.clock_timestamp();
  -- The p_limit-th newest live hit exists only when the limit is reached, and it is the
  -- one whose leaving frees a hit, also after the limit was lowered.
  select u.expires_at into v_free
  from private.limit_uses u
  where u.kind = p_kind and u.subject_id = v_user and u.expires_at > v_now
  order by u.expires_at desc
  offset p_limit - 1
  limit 1;
  if found then
    return greatest(
      1, pg_catalog.ceil(pg_catalog.date_part('epoch', v_free - v_now))
    )::pg_catalog.int4;
  end if;

  insert into private.limit_uses (kind, subject_id, expires_at)
  values (p_kind, v_user, v_now + pg_catalog.make_interval(secs => p_window_seconds));
  delete from private.limit_uses d
  where d.id = any (array(
    select e.id from private.limit_uses e
    where e.expires_at <= v_now
    order by e.expires_at
    limit 50
    for update skip locked
  ));
  return 0;
end
$$;

-- The place's id, or null when all are taken.
create function private.take_place(
  p_kind pg_catalog.text,
  p_business_id pg_catalog.uuid,
  p_limit pg_catalog.int4,
  p_lease_seconds pg_catalog.float8
)
returns pg_catalog.uuid
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare
  v_now pg_catalog.timestamptz;
  v_place pg_catalog.uuid;
begin
  if p_kind is null or p_kind not in ('turn', 'preferences_suggest') then
    raise exception 'the kind is not a place' using errcode = '22023';
  end if;
  if p_business_id is null then
    raise exception 'no business' using errcode = '22023';
  end if;
  if p_limit is null or p_limit < 1 or p_limit > 100000 then
    raise exception 'the limit is out of range' using errcode = '22023';
  end if;
  if p_lease_seconds is null or p_lease_seconds < 1 or p_lease_seconds > 600 then
    raise exception 'the lease is out of range' using errcode = '22023';
  end if;
  -- Before the lock: a stranger neither takes a place nor makes a member wait.
  if not private.is_business_member(p_business_id) then
    raise exception 'not a member of the business' using errcode = '42501';
  end if;

  perform pg_catalog.pg_advisory_xact_lock(
    pg_catalog.hashtextextended(
      'limits:' || p_kind || ':' || p_business_id::pg_catalog.text, 0
    )
  );
  v_now := pg_catalog.clock_timestamp();
  perform 1
  from private.limit_uses u
  where u.kind = p_kind and u.subject_id = p_business_id and u.expires_at > v_now
  offset p_limit - 1
  limit 1;
  if found then
    return null;
  end if;

  insert into private.limit_uses (kind, subject_id, expires_at)
  values (
    p_kind, p_business_id, v_now + pg_catalog.make_interval(secs => p_lease_seconds)
  )
  returning id into v_place;
  delete from private.limit_uses d
  where d.id = any (array(
    select e.id from private.limit_uses e
    where e.expires_at <= v_now
    order by e.expires_at
    limit 50
    for update skip locked
  ));
  return v_place;
end
$$;

-- Gives a place back. Only a place, so nobody gives themselves an allowance back; only
-- for a member of its salon, so nobody gives back another salon's. Anything else, an
-- unknown id too, does nothing.
create function private.leave_place(p_place pg_catalog.uuid)
returns void
language plpgsql
volatile
security definer
set search_path = ''
as $$
begin
  if p_place is null then
    raise exception 'no place' using errcode = '22023';
  end if;
  delete from private.limit_uses u
  where u.id = p_place
    and u.kind in ('turn', 'preferences_suggest')
    and private.is_business_member(u.subject_id);
end
$$;

revoke all on function private.take_allowance(
  pg_catalog.text, pg_catalog.int4, pg_catalog.float8
) from public;
revoke all on function private.take_place(
  pg_catalog.text, pg_catalog.uuid, pg_catalog.int4, pg_catalog.float8
) from public;
revoke all on function private.leave_place(pg_catalog.uuid) from public;
grant execute on function private.take_allowance(
  pg_catalog.text, pg_catalog.int4, pg_catalog.float8
) to authenticated;
grant execute on function private.take_place(
  pg_catalog.text, pg_catalog.uuid, pg_catalog.int4, pg_catalog.float8
) to authenticated;
grant execute on function private.leave_place(pg_catalog.uuid) to authenticated;

comment on function private.take_allowance(
  pg_catalog.text, pg_catalog.int4, pg_catalog.float8
) is
  'Counts one hit of the signed-in user in a sliding window (T383): 0 is allowed and counted, above 0 is refused with that many seconds to wait. Executable by authenticated.';
comment on function private.take_place(
  pg_catalog.text, pg_catalog.uuid, pg_catalog.int4, pg_catalog.float8
) is
  'Holds one of a salon''s places for a lease (T383), for a member of it: the place''s id, or null when all are taken. Executable by authenticated.';
comment on function private.leave_place(pg_catalog.uuid) is
  'Gives a place back (T383): a place only, and only for a member of its salon. Executable by authenticated.';

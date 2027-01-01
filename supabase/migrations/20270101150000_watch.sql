-- T381 (ADR-050): the watch. Somebody is told when the receptionist stops working, and a
-- customer's message that was left behind gets its job again. Additive: three tables in
-- `private`, bounded definer functions, one index on the queue's events. No column, row or
-- grant of an existing table changes here (the job role's two "last check" columns are in
-- `..._watch_job_grants.sql`).
--
-- 1. WHAT IS STORED. Lane names, times, codes, counts, and the ids of a connection, a
--    business, a contact and a message. Never a name, a phone number, a message's text, a
--    key or an error's text.
--      - `private.watch_beats`: each lane's last sign of life, one row per lane.
--      - `private.watch_incidents`: one row per fault and time, kept as the history. A
--        partial unique index allows ONE OPEN row per kind and connection, so two watching
--        processes cannot open the same fault twice, and 200 customers hit by one fault are
--        one row. `mail_pending` is the mail still owed (the mail server may be down) and
--        `mail_claimed_at` the short lease of the process that is sending it.
--      - `private.watch_pickups`: how many times the oldest waiting message of a contact got
--        its job again (at most 10, by default 3), so a message that breaks its job cannot
--        loop for ever.
--    None of the three is reachable by any role: no grant, no policy, Row-Level Security
--    forced. The functions below, owned by `postgres`, are the only way in.
--
-- 2. WHO CALLS WHAT. The watch runs before any business is chosen and across businesses, so
--    it is definer functions for the worker's login (`aibos_worker`) alone, like the billing
--    and calendar lookups (ADR-044). `private.service_health` is for the API's login
--    (`aibos_api`) alone and answers part names only: no number, id or name.
--    `private.watch_unanswered` is the one definition the functions share; no role but the
--    owner may call it. Every argument is bounded inside the function (22023), and every
--    read is bounded by time.
--
-- 3. UNANSWERED is the worker's own rule (`modules/channels/inbox.py`, NOT_TAKEN_SQL): a
--    message no turn took, where a turn that ended `interrupted` without `skipped`, or
--    `turn_failed` with `retry: true`, took nothing. Left out, because nobody is meant to
--    answer them now: a blocked contact and what she wrote before her unblock; a connection
--    that is not active; a business with no published version; a chat that waits for a person
--    (handed off, not given back, active in the last day); a message older than WhatsApp's 24
--    hours; and a message no turn has seen yet whose job was put off by over half a
--    minute and is not overdue (the per-customer limit making her wait). A message being retried in an outage counts.
--
-- 4. THE INDEX on `procrastinate.procrastinate_events (at) where type = 'failed'`: the watch
--    asks every minute for the jobs that failed in the last hour, and the events table holds
--    every event of every job. Partial, so it costs nothing until a job fails. The messages
--    are read through T380's `channel_messages_answerable_idx` and the model calls through
--    `llm_calls_created_at_idx`, so no other index is needed.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

create index aibos_events_failed_at_idx
  on procrastinate.procrastinate_events (at)
  where type = 'failed';

create table private.watch_beats (
  lane text primary key
    constraint watch_beats_lane_check check (lane in ('customers', 'background')),
  beat_at timestamptz not null default now()
);

create table private.watch_incidents (
  id uuid primary key default gen_random_uuid(),
  kind text not null
    constraint watch_incidents_kind_check check (kind in (
      'customers_lane_silent', 'background_lane_silent', 'message_unanswered',
      'model_failing', 'spend_cap_reached', 'connection_refused', 'job_failed')),
  business_id uuid references public.businesses (id) on delete cascade,
  connection_id uuid,
  count integer not null default 0
    constraint watch_incidents_count_check check (count >= 0),
  opened_at timestamptz not null default now(),
  -- When the start or the last reminder was raised.
  last_alerted_at timestamptz not null default now(),
  closed_at timestamptz,
  mail_pending text
    constraint watch_incidents_mail_check check (
      mail_pending in ('started', 'reminder', 'ended')),
  mail_claimed_at timestamptz,
  constraint watch_incidents_connection_check check (
    (kind = 'connection_refused') = (connection_id is not null)
    and (connection_id is null) = (business_id is null))
);

create unique index watch_incidents_one_open_key
  on private.watch_incidents (
    kind, (coalesce(connection_id, '00000000-0000-0000-0000-000000000000'::uuid)))
  where closed_at is null;
create index watch_incidents_mail_idx
  on private.watch_incidents (opened_at) where mail_pending is not null;

create table private.watch_pickups (
  business_id uuid not null references public.businesses (id) on delete cascade,
  contact_id uuid not null,
  message_id uuid not null,
  attempts integer not null
    constraint watch_pickups_attempts_check check (attempts between 1 and 10),
  picked_at timestamptz not null default now(),
  constraint watch_pickups_pkey primary key (business_id, contact_id)
);

alter table private.watch_beats enable row level security;
alter table private.watch_beats force row level security;
alter table private.watch_incidents enable row level security;
alter table private.watch_incidents force row level security;
alter table private.watch_pickups enable row level security;
alter table private.watch_pickups force row level security;

revoke all on private.watch_beats, private.watch_incidents, private.watch_pickups
  from public, anon, authenticated, service_role;

-- The one definition of a message that waits for an answer (decision 3).
create function private.watch_unanswered(p_older_seconds pg_catalog.int4)
returns table (
  business_id pg_catalog.uuid,
  connection_id pg_catalog.uuid,
  contact_id pg_catalog.uuid,
  message_id pg_catalog.uuid,
  received_at pg_catalog.timestamptz
)
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  if p_older_seconds is null or p_older_seconds < 60 or p_older_seconds > 3600 then
    raise exception 'the age is out of range' using errcode = '22023';
  end if;
  return query
    select c.business_id, c.id, m.contact_id, m.id, m.received_at
    from public.channel_connections c
    -- `offset 0` keeps the messages read one business at a time, by the day's range of
    -- `channel_messages_answerable_idx`, however long the history is.
    cross join lateral (
      select i.business_id, i.contact_id, i.id, i.received_at, i.provider_message_id
      from public.channel_messages i
      where i.business_id = c.business_id and i.connection_id = c.id
        and i.direction = 'inbound'
        and i.handled_as in ('turn', 'fixed_reply')
        and i.received_at > pg_catalog.now() - pg_catalog.make_interval(hours => 24)
        and i.received_at
              <= pg_catalog.now() - pg_catalog.make_interval(secs => p_older_seconds)
        and i.provider_timestamp
              > pg_catalog.now() - pg_catalog.make_interval(hours => 24)
      offset 0
    ) m
    where c.channel = 'whatsapp'
      and c.status = 'active'
      and exists (
        select from public.active_snapshots a where a.business_id = c.business_id)
      -- blocked now, or written before her latest unblock
      and not exists (
        select from public.contact_blocks k
        where k.business_id = m.business_id and k.contact_id = m.contact_id
          and k.unblocked_at is null)
      and m.received_at > coalesce(
        (select pg_catalog.max(k.unblocked_at) from public.contact_blocks k
         where k.business_id = m.business_id and k.contact_id = m.contact_id),
        '-infinity'::pg_catalog.timestamptz)
      -- no turn has taken it
      and not exists (
        select from public.conversations v
        join public.conversation_events e
          on e.business_id = v.business_id and e.conversation_id = v.id
        where v.business_id = m.business_id and v.contact_id = m.contact_id
          and e.kind = 'customer_message'
          and (e.payload -> 'sources') @> pg_catalog.to_jsonb(m.provider_message_id)
          and not exists (
            select from public.conversation_events x
            where x.business_id = e.business_id
              and x.conversation_id = e.conversation_id and x.turn = e.turn
              and x.kind = 'turn_failed'
              and ((x.payload ->> 'code' = 'interrupted' and x.payload ->> 'skipped' is null)
                   or x.payload ->> 'retry' = 'true')))
      -- her chat waits for a person
      and not exists (
        select from (
          select v.id, v.business_id, v.created_at from public.conversations v
          where v.business_id = m.business_id and v.contact_id = m.contact_id
            and v.channel = 'whatsapp'
          order by v.created_at desc, v.id desc
          limit 1
        ) chat
        where exists (
            select from public.handoffs h
            where h.business_id = chat.business_id and h.conversation_id = chat.id)
          and not exists (
            select from public.conversation_resumes r
            where r.business_id = chat.business_id and r.conversation_id = chat.id)
          and coalesce(
                (select pg_catalog.max(e.created_at) from public.conversation_events e
                 where e.business_id = chat.business_id and e.conversation_id = chat.id),
                chat.created_at)
              > pg_catalog.now() - pg_catalog.make_interval(hours => 24))
      -- the limit makes her wait: never seen by a turn, and her job was put off on
      -- purpose (set to run well after it was queued, unlike one queued to run now)
      and not (
        exists (
          select from procrastinate.procrastinate_jobs j
          where j.status = 'todo'
            and j.queueing_lock = m.business_id::pg_catalog.text || ':whatsapp_turn:'
                                  || m.contact_id::pg_catalog.text
            and j.scheduled_at > pg_catalog.now() - pg_catalog.make_interval(secs => 60)
            and j.scheduled_at > (
              select pg_catalog.min(e.at) from procrastinate.procrastinate_events e
              where e.job_id = j.id and e.type = 'deferred')
              + pg_catalog.make_interval(secs => 30))
        and not exists (
          select from public.conversations v
          join public.conversation_events e
            on e.business_id = v.business_id and e.conversation_id = v.id
          where v.business_id = m.business_id and v.contact_id = m.contact_id
            and e.kind = 'customer_message'
            and (e.payload -> 'sources') @> pg_catalog.to_jsonb(m.provider_message_id)));
end
$$;

-- A process serving these lanes is alive.
create function private.watch_beat(p_lanes pg_catalog.text[])
returns void
language plpgsql
security definer
set search_path = ''
as $$
begin
  if p_lanes is null or pg_catalog.cardinality(p_lanes) not between 1 and 2
     or not p_lanes <@ array['customers', 'background']::pg_catalog.text[] then
    raise exception 'the lanes are not valid' using errcode = '22023';
  end if;
  insert into private.watch_beats as b (lane)
  select distinct l.lane from pg_catalog.unnest(p_lanes) as l (lane)
  on conflict (lane) do update set beat_at = pg_catalog.now();
end
$$;

-- What the watch decides on: ages, counts and codes, and the refused connections' ids.
create function private.watch_numbers(
  p_unanswered_seconds pg_catalog.int4,
  p_job_failed_seconds pg_catalog.int4,
  p_model_window_seconds pg_catalog.int4,
  p_model_quiet_seconds pg_catalog.int4
)
returns pg_catalog.jsonb
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_lanes pg_catalog.jsonb;
  v_unanswered pg_catalog.jsonb;
  v_model pg_catalog.jsonb;
  v_jobs pg_catalog.int8;
  v_connections pg_catalog.jsonb;
  v_found pg_catalog.int8;
begin
  if p_job_failed_seconds is null or p_job_failed_seconds < 60
     or p_job_failed_seconds > 86400
     or p_model_window_seconds is null or p_model_window_seconds < 60
     or p_model_window_seconds > 3600
     or p_model_quiet_seconds is null or p_model_quiet_seconds < p_model_window_seconds
     or p_model_quiet_seconds > 86400 then
    raise exception 'a window is out of range' using errcode = '22023';
  end if;

  select coalesce(
      pg_catalog.jsonb_object_agg(
        b.lane, extract(epoch from pg_catalog.now() - b.beat_at)),
      '{}'::pg_catalog.jsonb)
    into v_lanes
    from private.watch_beats b;

  select pg_catalog.jsonb_build_object(
      'count', pg_catalog.count(*),
      'contacts', pg_catalog.count(distinct (u.business_id, u.contact_id)),
      'oldest_seconds',
        coalesce(extract(epoch from pg_catalog.now() - pg_catalog.min(u.received_at)), 0))
    into v_unanswered
    from private.watch_unanswered(p_unanswered_seconds) u;

  with recent as (
    select
      c.created_at,
      c.outcome,
      c.outcome in ('auth_error', 'rate_limited', 'spend_limit', 'overloaded',
                    'unavailable', 'timeout', 'rejected', 'spend_check_failed',
                    'internal_error') as failed,
      c.created_at > pg_catalog.now()
        - pg_catalog.make_interval(secs => p_model_window_seconds) as in_window
    from public.llm_calls c
    where c.created_at
            > pg_catalog.now() - pg_catalog.make_interval(secs => p_model_quiet_seconds)
  ), last as (
    select
      pg_catalog.max(r.created_at) filter (where r.failed) as failure,
      pg_catalog.max(r.created_at) filter (where r.outcome = 'auth_error') as refusal
    from recent r
  )
  select pg_catalog.jsonb_build_object(
      'calls', pg_catalog.count(*) filter (
        where r.in_window
          and (r.failed or r.outcome in ('ok', 'refused', 'truncated', 'invalid_output'))),
      'failures', pg_catalog.count(*) filter (where r.in_window and r.failed),
      'auth_failures', pg_catalog.count(*) filter (
        where r.in_window and r.outcome = 'auth_error'),
      'cap_refusals', pg_catalog.count(*) filter (
        where r.in_window and r.outcome = 'budget_exceeded'),
      'recent_failure', pg_catalog.count(*) filter (where r.failed) > 0,
      'ok_since_failure', coalesce(pg_catalog.bool_or(
        r.outcome = 'ok' and r.created_at > l.failure), false),
      'ok_since_auth_failure', coalesce(pg_catalog.bool_or(
        r.outcome = 'ok' and r.created_at > l.refusal), false))
    into v_model
    from recent r cross join last l;

  select pg_catalog.count(distinct j.id)
    into v_jobs
    from procrastinate.procrastinate_events e
    join procrastinate.procrastinate_jobs j on j.id = e.job_id
    where e.type = 'failed'
      and e.at > pg_catalog.now() - pg_catalog.make_interval(secs => p_job_failed_seconds)
      and j.status = 'failed';

  select
      coalesce(pg_catalog.jsonb_agg(pg_catalog.jsonb_build_object(
        'business_id', x.business_id, 'connection_id', x.id)), '[]'::pg_catalog.jsonb),
      pg_catalog.count(*)
    into v_connections, v_found
    from (
      select c.business_id, c.id
      from public.channel_connections c
      where c.status = 'active' and not c.simulated
        and c.last_check_code is not null and c.last_check_code <> 'ok'
      order by c.id
      limit 500
    ) x;

  return pg_catalog.jsonb_build_object(
    'lanes', v_lanes,
    'unanswered', v_unanswered,
    'model', v_model,
    'jobs_failed', v_jobs,
    'connections', v_connections,
    'connections_cut', v_found >= 500);
end
$$;

-- The contacts whose waiting message gets its job again, counted as it is answered: at
-- most `p_max_attempts` times for one waiting message, and not twice within the age.
create function private.watch_pickup(
  p_older_seconds pg_catalog.int4,
  p_max_attempts pg_catalog.int4,
  p_limit pg_catalog.int4
)
returns table (
  business_id pg_catalog.uuid,
  connection_id pg_catalog.uuid,
  contact_id pg_catalog.uuid
)
language plpgsql
security definer
set search_path = ''
as $$
begin
  if p_older_seconds is null or p_older_seconds < 60 or p_older_seconds > 3600
     or p_max_attempts is null or p_max_attempts < 1 or p_max_attempts > 10
     or p_limit is null or p_limit < 1 or p_limit > 1000 then
    raise exception 'an argument is out of range' using errcode = '22023';
  end if;
  delete from private.watch_pickups k
  where k.picked_at < pg_catalog.now() - pg_catalog.make_interval(days => 2);
  return query
    with waiting as (
      select
        u.business_id as business,
        u.contact_id as contact,
        (pg_catalog.array_agg(u.message_id order by u.received_at, u.message_id))[1]
          as oldest_message,
        (pg_catalog.array_agg(u.connection_id
          order by u.received_at desc, u.message_id desc))[1] as connection,
        pg_catalog.min(u.received_at) as since
      from private.watch_unanswered(p_older_seconds) u
      group by u.business_id, u.contact_id
    ), due as (
      select w.business, w.contact, w.oldest_message, w.connection
      from waiting w
      where not exists (
          select from procrastinate.procrastinate_jobs j
          where j.status = 'todo'
            and j.queueing_lock = w.business::pg_catalog.text || ':whatsapp_turn:'
                                  || w.contact::pg_catalog.text)
        and not exists (
          select from procrastinate.procrastinate_jobs j
          where j.status = 'doing'
            and j.queueing_lock = w.business::pg_catalog.text || ':whatsapp_turn:'
                                  || w.contact::pg_catalog.text)
        and not exists (
          select from private.watch_pickups k
          where k.business_id = w.business and k.contact_id = w.contact
            and (k.picked_at > pg_catalog.now()
                   - pg_catalog.make_interval(secs => p_older_seconds)
                 or (k.message_id = w.oldest_message and k.attempts >= p_max_attempts)))
      order by w.since
      limit p_limit
    ), claimed as (
      insert into private.watch_pickups as k (business_id, contact_id, message_id, attempts)
      select d.business, d.contact, d.oldest_message, 1 from due d
      on conflict on constraint watch_pickups_pkey do update
        set message_id = excluded.message_id,
            attempts = case when k.message_id = excluded.message_id
                            then k.attempts + 1 else 1 end,
            picked_at = pg_catalog.now()
        -- read again under the row's lock: a second watching process claims nothing
        where k.picked_at
                <= pg_catalog.now() - pg_catalog.make_interval(secs => p_older_seconds)
          and (k.message_id <> excluded.message_id or k.attempts < p_max_attempts)
      returning k.business_id as business, k.contact_id as contact
    )
    select d.business, d.connection, d.contact
    from claimed c
    join due d on d.business = c.business and d.contact = c.contact;
end
$$;

create function private.watch_incidents()
returns table (
  kind pg_catalog.text,
  business_id pg_catalog.uuid,
  connection_id pg_catalog.uuid
)
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  return query
    select i.kind, i.business_id, i.connection_id
    from private.watch_incidents i
    where i.closed_at is null;
end
$$;

-- True when this call opened the incident; false when it was open already.
create function private.watch_open(
  p_kind pg_catalog.text,
  p_business pg_catalog.uuid,
  p_connection pg_catalog.uuid,
  p_count pg_catalog.int4
)
returns pg_catalog.bool
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into private.watch_incidents (kind, business_id, connection_id, count, mail_pending)
  values (p_kind, p_business, p_connection, p_count, 'started')
  on conflict do nothing;
  if found then
    return true;
  end if;
  update private.watch_incidents i set count = greatest(i.count, p_count)
  where i.kind = p_kind and i.connection_id is not distinct from p_connection
    and i.closed_at is null;
  return false;
end
$$;

-- The incident this call closed (no row when none was open): the caller says it ended.
create function private.watch_close(
  p_kind pg_catalog.text, p_connection pg_catalog.uuid
)
returns table (
  business_id pg_catalog.uuid,
  count pg_catalog.int4,
  opened_at pg_catalog.timestamptz
)
language plpgsql
security definer
set search_path = ''
as $$
begin
  return query
    update private.watch_incidents i
    set closed_at = pg_catalog.now(), mail_pending = 'ended', mail_claimed_at = null
    where i.kind = p_kind and i.connection_id is not distinct from p_connection
      and i.closed_at is null
    returning i.business_id, i.count, i.opened_at;
end
$$;

-- The open incidents whose reminder is due, marked as raised by this call.
create function private.watch_remind(p_reminder_seconds pg_catalog.int4)
returns table (
  kind pg_catalog.text,
  business_id pg_catalog.uuid,
  connection_id pg_catalog.uuid,
  count pg_catalog.int4,
  opened_at pg_catalog.timestamptz
)
language plpgsql
security definer
set search_path = ''
as $$
begin
  if p_reminder_seconds is null or p_reminder_seconds < 600
     or p_reminder_seconds > 86400 then
    raise exception 'the reminder is out of range' using errcode = '22023';
  end if;
  return query
    update private.watch_incidents i
    set last_alerted_at = pg_catalog.now(),
        mail_pending = case when i.mail_pending = 'started' then 'started'
                            else 'reminder' end,
        mail_claimed_at = null
    where i.closed_at is null
      and i.last_alerted_at
            <= pg_catalog.now() - pg_catalog.make_interval(secs => p_reminder_seconds)
    returning i.kind, i.business_id, i.connection_id, i.count, i.opened_at;
end
$$;

-- The mails owed, leased to this caller so that two processes never send the same one.
-- One older than a day is not sent any more: the log lines and the rows hold it.
create function private.watch_claim_mail(
  p_lease_seconds pg_catalog.int4, p_max pg_catalog.int4
)
returns table (
  id pg_catalog.uuid,
  phase pg_catalog.text,
  kind pg_catalog.text,
  count pg_catalog.int4,
  opened_at pg_catalog.timestamptz,
  closed_at pg_catalog.timestamptz
)
language plpgsql
security definer
set search_path = ''
as $$
begin
  if p_lease_seconds is null or p_lease_seconds < 30 or p_lease_seconds > 3600
     or p_max is null or p_max < 1 or p_max > 100 then
    raise exception 'an argument is out of range' using errcode = '22023';
  end if;
  return query
    update private.watch_incidents i
    set mail_claimed_at = pg_catalog.now()
    where i.id in (
      select x.id from private.watch_incidents x
      where x.mail_pending is not null
        and (x.mail_claimed_at is null
             or x.mail_claimed_at
                  < pg_catalog.now() - pg_catalog.make_interval(secs => p_lease_seconds))
        and coalesce(x.closed_at, x.last_alerted_at)
              > pg_catalog.now() - pg_catalog.make_interval(days => 1)
      order by x.opened_at
      limit p_max
      for update skip locked
    )
    returning i.id, i.mail_pending, i.kind, i.count, i.opened_at, i.closed_at;
end
$$;

-- The end of one send: sent, the mail is no longer owed (unless a newer one is); not sent,
-- the lease is given back for the next tick.
create function private.watch_mail_done(
  p_id pg_catalog.uuid, p_phase pg_catalog.text, p_sent pg_catalog.bool
)
returns void
language plpgsql
security definer
set search_path = ''
as $$
begin
  if p_id is null or p_phase is null or p_sent is null then
    raise exception 'an argument is missing' using errcode = '22023';
  end if;
  update private.watch_incidents i
  set mail_pending = case when p_sent and i.mail_pending = p_phase then null
                          else i.mail_pending end,
      mail_claimed_at = null
  where i.id = p_id;
end
$$;

-- For the address an outside monitor asks: the names of the parts that are not ok, and
-- nothing else. A lane is read from its beats, so it says so when every process is down
-- and nobody is left to open an incident. A refused connection is one salon's own (it is
-- on its "חיבורים" card and was alerted once), so it does not turn the whole service red.
create function private.service_health(p_lane_silent_seconds pg_catalog.int4)
returns setof pg_catalog.text
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  if p_lane_silent_seconds is null or p_lane_silent_seconds < 30
     or p_lane_silent_seconds > 3600 then
    raise exception 'the age is out of range' using errcode = '22023';
  end if;
  return query
    select l.lane || '_lane_silent'
    from (values ('customers'), ('background')) as l (lane)
    where not exists (
      select from private.watch_beats b
      where b.lane = l.lane
        and b.beat_at > pg_catalog.now()
              - pg_catalog.make_interval(secs => p_lane_silent_seconds))
    union
    select i.kind from private.watch_incidents i
    where i.closed_at is null
      and i.kind in ('message_unanswered', 'model_failing', 'spend_cap_reached',
                     'job_failed')
    order by 1;
end
$$;

revoke all on function private.watch_unanswered(pg_catalog.int4) from public;
revoke all on function private.watch_beat(pg_catalog.text[]) from public;
revoke all on function private.watch_numbers(
  pg_catalog.int4, pg_catalog.int4, pg_catalog.int4, pg_catalog.int4) from public;
revoke all on function private.watch_pickup(
  pg_catalog.int4, pg_catalog.int4, pg_catalog.int4) from public;
revoke all on function private.watch_incidents() from public;
revoke all on function private.watch_open(
  pg_catalog.text, pg_catalog.uuid, pg_catalog.uuid, pg_catalog.int4) from public;
revoke all on function private.watch_close(pg_catalog.text, pg_catalog.uuid) from public;
revoke all on function private.watch_remind(pg_catalog.int4) from public;
revoke all on function private.watch_claim_mail(pg_catalog.int4, pg_catalog.int4)
  from public;
revoke all on function private.watch_mail_done(
  pg_catalog.uuid, pg_catalog.text, pg_catalog.bool) from public;
revoke all on function private.service_health(pg_catalog.int4) from public;

grant execute on function private.watch_beat(pg_catalog.text[]) to aibos_worker;
grant execute on function private.watch_numbers(
  pg_catalog.int4, pg_catalog.int4, pg_catalog.int4, pg_catalog.int4) to aibos_worker;
grant execute on function private.watch_pickup(
  pg_catalog.int4, pg_catalog.int4, pg_catalog.int4) to aibos_worker;
grant execute on function private.watch_incidents() to aibos_worker;
grant execute on function private.watch_open(
  pg_catalog.text, pg_catalog.uuid, pg_catalog.uuid, pg_catalog.int4) to aibos_worker;
grant execute on function private.watch_close(pg_catalog.text, pg_catalog.uuid)
  to aibos_worker;
grant execute on function private.watch_remind(pg_catalog.int4) to aibos_worker;
grant execute on function private.watch_claim_mail(pg_catalog.int4, pg_catalog.int4)
  to aibos_worker;
grant execute on function private.watch_mail_done(
  pg_catalog.uuid, pg_catalog.text, pg_catalog.bool) to aibos_worker;
grant execute on function private.service_health(pg_catalog.int4) to aibos_api;

comment on table private.watch_beats is
  'Each worker lane''s last sign of life (T381, ADR-050).';
comment on table private.watch_incidents is
  'One row per fault the watch saw (T381, ADR-050): kind, connection and business ids, a count and times. No name, phone, text or key.';
comment on table private.watch_pickups is
  'How often a contact''s waiting message got its job again (T381): ids and a count.';
comment on function private.service_health(pg_catalog.int4) is
  'The names of the parts that are not ok, and nothing else (T381). Executable by aibos_api only.';

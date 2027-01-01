-- T384 (the owner's yes of 2027-01-01; ADR-053): old data is deleted on time, and one
-- customer can be erased on request. OFF until somebody turns it on, database by database.
--
-- 1. THE SWITCH is the row of `private.retention_switch` (no row: off). No role of ours can
--    write or read it: only the database's owner, through `scripts/retention.py on|off`.
--    Every function that deletes for the daily clean-up refuses without it (55000), so no
--    setting turns it on. Off, the clean-up only counts.
--
-- 2. WHAT IS DUE is said once for each kind, by one owner-only function that the count and
--    the deletion both read (`retention_chats`, `_messages`, `_simulations`, `_snapshots`,
--    `_appointments`, `_contacts`, `_suggestions`, `_sources`, `_finished_jobs`). A period is
--    days, by kind, in one jsonb; `retention_since` refuses one under 30 or over 3650
--    (22023), whoever asks. What is due counts what will be gone by then: a customer whose
--    last chat is due is due too.
--      - A chat (WhatsApp): nothing of it is newer than the period, and no booking made in it
--        ended within it. It goes whole, in one transaction, with the messages its turns took,
--        except one that another chat of hers names: that one goes with the other.
--      - A practice chat: the same by its own period; also a simulation's chat that no result
--        names (its job died).
--      - A simulation run with its results, chats and their bookings, when nothing of it, nor
--        of a run before it, is newer. Kept: for each kind (full, short) and prompt version,
--        the newest that finished on the live version's content, and the newest that finished
--        or has a failure, because a failed full test must not be forgotten; and, with its
--        version, the full run a short test builds on (`retention_base`;
--        `simulation/service.py` `_BASE`, `short.py` SHORT_MARK; a test holds them together).
--      - An appointment: a booking or a row of our diary that ended. A booking's row keeps the
--        time first booked, so one whose diary appointment was moved is not due while that one
--        is not.
--      - A customer: made before the chats' period, with nothing left of hers, not blocked.
--      - A rejected suggestion; and every decided row of a fact that is no longer in the
--        Brain, by the newest of them.
--      - A published version: not live, not the highest number, used by nothing that stays, not
--        what a short test builds on, and replaced before the period by what the audit log
--        says. Not known: kept.
--      - An uploaded file that was read, and sent, before the period. The worker deletes it
--        from storage, then `retention_file_deleted` marks it, so a stop in between repeats
--        safely. A member may write `finished_at` (reading a file again clears it), so the day
--        it was sent counts too: UPDATE on `knowledge_sources` is now by column, for what the
--        app writes as a user, without `created_at` and `file_deleted_at`.
--      - A finished job of the queue (never `todo`, `doing` or `aborting`).
--    Bills, usage, the audit log and `llm_calls` lose no row; a kept booking's and a model
--    call's `conversation_id` becomes null when its chat goes.
--
-- 3. WHO CALLS WHAT. A salon's own: EXECUTE for the job role alone, the salon only from
--    `private.job_business_id()`, never an argument. Across salons (`retention_due`,
--    `retention_jobs`): the worker's login alone. Everything else, `erase_customer` included:
--    nobody but the owner. No role gets a DELETE on any table.
--
-- 4. RACES. A row is locked with `skip locked` and looked at again after the lock, so the
--    clean-up waits for nobody who uses a chat or a customer (only, at most, for the mark of
--    one late delivery report): what is in use goes another day. A new message needs
--    a key lock on her contact and chat, which that lock excludes. Three advisory locks of
--    the app are tried, never waited for: an identity's (`receptionist/contacts.py`: a
--    message that arrives while its contact goes waits, then makes a new one), the Brain's
--    writes, and the publish's. `snapshots.drafts` is new: whoever pins a snapshot takes it
--    shared (`snapshots/service.py`), so a draft is never deleted under a new chat.
--
-- 5. ERASING ONE CUSTOMER (`private.erase_customer`) is the one path below 30 days, and works
--    with the switch off: a request cannot wait for the daily clean-up to be turned on. It
--    refuses while she has an appointment to come or is blocked. An appointment in an outside
--    calendar stays in our table when it is cancelled there, so the owner may say that it was
--    (`p_calendar_cancelled`); for our own diary nobody can. What she booked with another
--    number goes with its row in our diary (found by `retention_diary_links`: no key joins the
--    two tables in SQL). What others left under that number stays, as it may be her
--    daughter's: the count `other_numbers` says that there are such numbers. It writes one
--    audit row `customer.erased`, actor null, target the salon, counts only: the second exception to
--    "nothing but `record` writes `audit_events`" (`record` needs a signed-in member).
--
-- 6. NO NEW INDEX. Deleting a chat makes the database look for its rows in every table that
--    could name it, and `tool_invocations` and `simulation_results` have no index that look-up
--    can use, so it reads the salon's rows there. Measured with 300,000 old messages in 10,000
--    chats of one salon (`tests/load/retention.py`): 41 s with an index on each, 45 s without.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

-- A booking outlives its chat (12 months against 24).
alter table public.bookings alter column conversation_id drop not null;
comment on column public.bookings.conversation_id is
  'The chat the booking was made in; null once that chat was deleted as old (T384).';

alter table public.knowledge_sources add column file_deleted_at timestamptz;
comment on column public.knowledge_sources.file_deleted_at is
  'When the uploaded file itself was deleted from storage as old (T384); its text stays. Written by private.retention_file_deleted; the app writes it nowhere.';

-- No member may say that a file is gone, or change when it was sent. These are the columns
-- `sources/service.py` writes as a user (`finish_upload`, `queue_again`).
revoke update on public.knowledge_sources from authenticated;
grant update (
  status, failure_code, started_at, finished_at, suggested_count, known_count, dropped_count,
  over_cap_count, rejected_before_count, suggested_kinds, updated_at
) on public.knowledge_sources to authenticated;

create table private.retention_switch (
  id boolean primary key default true
    constraint retention_switch_one_row_check check (id),
  turned_on_at timestamptz not null default now()
);

-- The last look at each salon, and (business null) at the queue's finished jobs.
create table private.retention_runs (
  business_id uuid references public.businesses (id) on delete cascade,
  mode text not null
    constraint retention_runs_mode_check check (mode in ('count', 'delete')),
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  counts jsonb not null default '{}'
    constraint retention_runs_counts_check check (jsonb_typeof(counts) = 'object'),
  constraint retention_runs_business_key unique nulls not distinct (business_id)
);

alter table private.retention_switch enable row level security;
alter table private.retention_switch force row level security;
alter table private.retention_runs enable row level security;
alter table private.retention_runs force row level security;
revoke all on private.retention_switch, private.retention_runs
  from public, anon, authenticated, service_role;

-- What is due ------------------------------------------------------------------------------

-- The moment before which `p_kind` is old. The floor of 30 days is here.
create function private.retention_since(p_days pg_catalog.jsonb, p_kind pg_catalog.text)
returns pg_catalog.timestamptz
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_days pg_catalog.numeric;
begin
  if pg_catalog.jsonb_typeof(p_days -> p_kind) = 'number' then
    v_days := (p_days ->> p_kind)::pg_catalog.numeric;
  end if;
  if v_days is null or v_days < 30 or v_days > 3650 then
    raise exception 'a period is not between 30 and 3650 days' using errcode = '22023';
  end if;
  return pg_catalog.now()
    - pg_catalog.make_interval(hours => (pg_catalog.trunc(v_days) * 24)::pg_catalog.int4);
end
$$;

-- `p_kind`: 'chats' (WhatsApp) or 'practice'. `p_only`: of these ones; null: of all.
create function private.retention_chats(
  p_business pg_catalog.uuid,
  p_days pg_catalog.jsonb,
  p_kind pg_catalog.text,
  p_only pg_catalog.uuid[] default null,
  p_max pg_catalog.int4 default null
)
returns table (id pg_catalog.uuid)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_before pg_catalog.timestamptz := private.retention_since(p_days, p_kind);
begin
  return query
    select v.id
    from public.conversations v
    where v.business_id = p_business
      and (p_only is null or v.id = any (p_only))
      and v.created_at < v_before
      and case p_kind
            when 'chats' then v.channel = 'whatsapp'
            else v.channel = 'playground'
              or (v.channel = 'simulation' and not exists (
                    select from public.simulation_results y
                    where y.business_id = v.business_id and y.conversation_id = v.id))
          end
      and not exists (
        select from public.conversation_events e
        where e.business_id = v.business_id and e.conversation_id = v.id
          and e.created_at >= v_before)
      and not exists (
        select from public.staff_replies t
        where t.business_id = v.business_id and t.conversation_id = v.id
          and t.created_at >= v_before)
      and not exists (
        select from public.channel_messages m
        where m.business_id = v.business_id and m.conversation_id = v.id
          and m.created_at >= v_before)
      and not exists (
        select from public.bookings b
        where b.business_id = v.business_id and b.conversation_id = v.id
          and b.ends_at >= v_before)
    order by v.created_at, v.id
    limit p_max;
end
$$;

-- What the turns of these chats took: the contact and the provider's id of each message.
-- (A lone value counts as a list of one, as `@>` counts it in NOT_TAKEN_SQL.)
create function private.retention_taken(
  p_business pg_catalog.uuid, p_chats pg_catalog.uuid[]
)
returns table (contact_id pg_catalog.uuid, wamid pg_catalog.text)
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  return query
    select distinct v.contact_id, s.wamid
    from public.conversations v
    join public.conversation_events e
      on e.business_id = v.business_id and e.conversation_id = v.id
    cross join lateral pg_catalog.jsonb_array_elements_text(
      case when pg_catalog.jsonb_typeof(e.payload -> 'sources') = 'array'
           then e.payload -> 'sources'
           else pg_catalog.jsonb_build_array(e.payload -> 'sources') end) as s (wamid)
    where v.business_id = p_business and v.id = any (p_chats)
      and v.contact_id is not null
      and e.kind = 'customer_message' and s.wamid is not null;
end
$$;

-- Her old messages that no chat which stays names.
create function private.retention_messages(
  p_business pg_catalog.uuid,
  p_days pg_catalog.jsonb,
  p_max pg_catalog.int4 default null
)
returns table (id pg_catalog.uuid)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_before pg_catalog.timestamptz := private.retention_since(p_days, 'chats');
  v_kept pg_catalog.uuid[];
begin
  -- the chats that stay, of customers who have an old message
  v_kept := array(
    select v.id from public.conversations v
    where v.business_id = p_business and v.channel = 'whatsapp'
      and v.contact_id in (
        select m.contact_id from public.channel_messages m
        where m.business_id = p_business and m.direction = 'inbound'
          and m.received_at < v_before)
      and v.id not in (
        select h.id from private.retention_chats(p_business, p_days, 'chats') h));
  return query
    select m.id
    from public.channel_messages m
    where m.business_id = p_business and m.direction = 'inbound'
      and m.received_at < v_before
      and not exists (
        select from private.retention_taken(p_business, v_kept) k
        where k.contact_id = m.contact_id and k.wamid = m.provider_message_id)
    limit p_max;
end
$$;

-- What a short test builds on, for each prompt version: the newest published version whose
-- latest finished full run passed, and that run. The first row of `_BASE` in
-- `simulation/service.py`; without it the publish gate asks for a full test again.
create function private.retention_base(p_business pg_catalog.uuid)
returns table (version pg_catalog.uuid, run pg_catalog.uuid)
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  return query
    with latest as (
      select distinct on (r.prompt_version, s.content_hash)
             r.id, r.prompt_version as prompt, s.content_hash as content,
             x.unsafe = 0 and x.passed * 100 >= r.scenario_count * 90 as good
      from public.simulation_runs r
      join public.snapshots s on s.business_id = r.business_id and s.id = r.snapshot_id
      cross join lateral (
        select pg_catalog.count(*) as finished,
               pg_catalog.count(*) filter (where y.passed) as passed,
               pg_catalog.count(*) filter (where exists (
                 select from pg_catalog.jsonb_array_elements(y.checks) c
                 where (c ->> 'safety')::pg_catalog.bool
                   and not (c ->> 'passed')::pg_catalog.bool)) as unsafe
        from public.simulation_results y
        where y.business_id = r.business_id and y.run_id = r.id) x
      where r.business_id = p_business
        and pg_catalog.strpos(r.generator_version, '-short-') = 0
        and x.finished >= r.scenario_count
      order by r.prompt_version, s.content_hash, r.created_at desc, r.id
    )
    select distinct on (l.prompt) v.id, l.id
    from latest l
    join public.snapshots v on v.business_id = p_business
      and v.content_hash = l.content and v.version is not null
    where l.good
    order by l.prompt, v.version desc;
end
$$;

-- The oldest first: an older run that passed is never left where a newer one that failed went.
create function private.retention_simulations(
  p_business pg_catalog.uuid,
  p_days pg_catalog.jsonb,
  p_max pg_catalog.int4 default null
)
returns table (id pg_catalog.uuid)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_before pg_catalog.timestamptz := private.retention_since(p_days, 'practice');
begin
  return query
    with runs as materialized (
      select r.id as run, r.created_at as made, r.prompt_version as prompt,
             pg_catalog.strpos(r.generator_version, '-short-') > 0 as short,
             x.finished >= r.scenario_count as finished,
             x.finished > x.passed as has_failure,
             exists (
               select from public.active_snapshots a
               join public.snapshots l
                 on l.business_id = a.business_id and l.id = a.snapshot_id
               where a.business_id = r.business_id
                 and l.content_hash = s.content_hash) as of_live,
             pg_catalog.max(greatest(r.created_at, x.last_at))
               over (order by r.created_at, r.id desc) as quiet_since
      from public.simulation_runs r
      join public.snapshots s on s.business_id = r.business_id and s.id = r.snapshot_id
      cross join lateral (
        select pg_catalog.count(*) as finished,
               pg_catalog.count(*) filter (where y.passed) as passed,
               pg_catalog.max(y.created_at) as last_at
        from public.simulation_results y
        where y.business_id = r.business_id and y.run_id = r.id) x
      where r.business_id = p_business
    ), kept as (
      (select distinct on (k.short, k.prompt) k.run from runs k
       where k.finished and k.of_live
       order by k.short, k.prompt, k.made desc, k.run)
      union all
      (select distinct on (k.short, k.prompt) k.run from runs k
       where k.finished or k.has_failure
       order by k.short, k.prompt, k.made desc, k.run)
      union all
      select b.run from private.retention_base(p_business) b
    )
    select r.run from runs r
    where r.quiet_since < v_before and r.run not in (select k.run from kept k)
    order by r.made, r.run desc
    limit p_max;
end
$$;

-- `p_kind`: 'drafts' (no version, by the practice period) or 'versions'.
create function private.retention_snapshots(
  p_business pg_catalog.uuid, p_days pg_catalog.jsonb, p_kind pg_catalog.text
)
returns table (id pg_catalog.uuid)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_before pg_catalog.timestamptz := private.retention_since(
    p_days, case p_kind when 'drafts' then 'practice' else p_kind end);
begin
  return query
    with runs as materialized (
      select h.id from private.retention_simulations(p_business, p_days) h
    ), chats as materialized (
      select h.id from private.retention_chats(p_business, p_days, 'chats') h
      union all
      select h.id from private.retention_chats(p_business, p_days, 'practice') h
      union all
      select y.conversation_id from public.simulation_results y
      where y.business_id = p_business and y.conversation_id is not null
        and y.run_id in (select r.id from runs r)
    ), used as materialized (
      -- by a chat or a run that stays
      select v.snapshot_id from public.conversations v
      where v.business_id = p_business and v.id not in (select c.id from chats c)
      union
      select r.snapshot_id from public.simulation_runs r
      where r.business_id = p_business and r.id not in (select k.id from runs k)
    ), moves as materialized (
      select e.target_id as snapshot, e.created_at as at
      from public.audit_events e
      where e.business_id = p_business
        and e.action in ('snapshot.published', 'snapshot.rolled_back')
    )
    select s.id
    from public.snapshots s
    where s.business_id = p_business
      and s.id not in (select u.snapshot_id from used u)
      and case p_kind
            when 'drafts' then s.version is null and s.created_at < v_before
            else s.version < (
                select pg_catalog.max(n.version) from public.snapshots n
                where n.business_id = p_business)
              and not exists (
                select from public.active_snapshots a
                where a.business_id = p_business and a.snapshot_id = s.id)
              and s.id not in (select b.version from private.retention_base(p_business) b)
              -- replaced: the first move after it last went live
              and (
                select pg_catalog.min(m.at) from moves m
                where m.at > (
                  select pg_catalog.max(w.at) from moves w where w.snapshot = s.id)
              ) < v_before
          end;
end
$$;

-- Which row of our diary a booking made. The diary's `request_key` is made from the
-- booking's `event_id` with SHA-1 (`request_key_of` in `diary/calendar_adapter.py`), which
-- PostgreSQL has only in an extension that no migration of ours makes. So it is a match: one
-- of the receptionist's (its key is of version 5, the screen's are not), with the same number,
-- made within an hour. `nearest`: no other booking was made closer to it in time.
create function private.retention_diary_links(p_business pg_catalog.uuid)
returns table (booking pg_catalog.uuid, appointment pg_catalog.uuid, nearest pg_catalog.bool)
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  return query
    select b.id, d.id,
           pg_catalog.row_number() over (
             partition by d.id
             order by pg_catalog.abs(extract(epoch from b.created_at - d.created_at)), b.id
           ) = 1
    from public.bookings b
    join public.diary_appointments d
      on d.business_id = b.business_id and d.phone = b.phone
    where b.business_id = p_business and b.calendar_provider = 'diary' and not b.simulated
      and pg_catalog.uuid_extract_version(d.request_key) = 5
      and d.created_at between b.created_at - pg_catalog.make_interval(hours => 1)
                           and b.created_at + pg_catalog.make_interval(hours => 1);
end
$$;

-- Bookings and the rows of our diary (an id is of one or the other).
create function private.retention_appointments(
  p_business pg_catalog.uuid,
  p_days pg_catalog.jsonb,
  p_max pg_catalog.int4 default null
)
returns table (id pg_catalog.uuid)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_before pg_catalog.timestamptz := private.retention_since(p_days, 'appointments');
begin
  return query
    with moved as materialized (
      -- in our diary since (any it may have made: in doubt it stays)
      select k.booking as id
      from private.retention_diary_links(p_business) k
      join public.diary_appointments d
        on d.business_id = p_business and d.id = k.appointment
      where d.status = 'booked' and d.ends_at >= v_before
    )
    select b.id
    from public.bookings b
    where b.business_id = p_business and not b.simulated and b.ends_at < v_before
      and b.id not in (select m.id from moved m)
    union all
    select d.id
    from public.diary_appointments d
    where d.business_id = p_business and d.ends_at < v_before
    limit p_max;
end
$$;

create function private.retention_contacts(
  p_business pg_catalog.uuid,
  p_days pg_catalog.jsonb,
  p_only pg_catalog.uuid[] default null,
  p_max pg_catalog.int4 default null
)
returns table (id pg_catalog.uuid)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_before pg_catalog.timestamptz := private.retention_since(p_days, 'chats');
begin
  return query
    with chats as materialized (
      select h.id from private.retention_chats(p_business, p_days, 'chats') h
    ), messages as materialized (
      select h.id from private.retention_messages(p_business, p_days) h
    ), ended as materialized (
      select h.id from private.retention_appointments(p_business, p_days) h
    ), phones as materialized (
      -- of an appointment that stays
      select b.phone from public.bookings b
      where b.business_id = p_business and not b.simulated
        and b.id not in (select a.id from ended a)
      union
      select d.phone from public.diary_appointments d
      where d.business_id = p_business and d.id not in (select a.id from ended a)
    )
    select c.id
    from public.contacts c
    where c.business_id = p_business
      and (p_only is null or c.id = any (p_only))
      and c.created_at < v_before
      and not exists (
        select from public.contact_blocks k
        where k.business_id = c.business_id and k.contact_id = c.id
          and k.unblocked_at is null)
      and not exists (
        select from public.conversations v
        where v.business_id = c.business_id and v.contact_id = c.id
          and v.id not in (select h.id from chats h))
      -- (a message we sent goes with its chat)
      and not exists (
        select from public.channel_messages m
        where m.business_id = c.business_id and m.contact_id = c.id
          and m.direction = 'inbound' and m.id not in (select h.id from messages h))
      and not exists (
        select from public.bookings b
        where b.business_id = c.business_id and b.contact_id = c.id
          and b.id not in (select a.id from ended a))
      and (c.phone is null or c.phone not in (select p.phone from phones p))
    order by c.created_at, c.id
    limit p_max;
end
$$;

-- Rejected suggestions, and the decided rows of a fact that is gone from the Brain.
create function private.retention_suggestions(
  p_business pg_catalog.uuid,
  p_days pg_catalog.jsonb,
  p_max pg_catalog.int4 default null
)
returns table (id pg_catalog.uuid)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_before pg_catalog.timestamptz := private.retention_since(p_days, 'suggestions');
begin
  return query
    with gone as materialized (
      select p.kind, p.entry_id
      from public.proposals p
      where p.business_id = p_business and p.entry_id is not null
        and p.entry_id not in (
          select t.id from public.business_hours t where t.business_id = p_business
          union all
          select t.id from public.services t where t.business_id = p_business
          union all
          select t.id from public.employees t where t.business_id = p_business
          union all
          select t.id from public.policies t where t.business_id = p_business
          union all
          select t.id from public.faqs t where t.business_id = p_business)
      group by p.kind, p.entry_id
      having pg_catalog.max(greatest(p.created_at, p.decided_at)) < v_before
    )
    select p.id
    from public.proposals p
    where p.business_id = p_business and p.status <> 'proposed'
      and ((p.status = 'rejected' and p.decided_at < v_before)
           or (p.kind, p.entry_id) in (select g.kind, g.entry_id from gone g))
    limit p_max;
end
$$;

-- The sources whose uploaded file is due. (`created_at` too: see the grant above.)
create function private.retention_sources(
  p_business pg_catalog.uuid,
  p_days pg_catalog.jsonb,
  p_max pg_catalog.int4 default null
)
returns table (id pg_catalog.uuid, path pg_catalog.text)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_before pg_catalog.timestamptz := private.retention_since(p_days, 'files');
begin
  return query
    select k.id, k.storage_path
    from public.knowledge_sources k
    where k.business_id = p_business and k.kind = 'file' and k.status = 'done'
      and k.finished_at < v_before and k.created_at < v_before
      and k.file_deleted_at is null
    order by k.finished_at, k.id
    limit p_max;
end
$$;

-- Jobs of every salon. One with no event at all says nothing of its age: it stays.
create function private.retention_finished_jobs(
  p_days pg_catalog.jsonb, p_max pg_catalog.int4 default null
)
returns table (id pg_catalog.int8)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_before pg_catalog.timestamptz := private.retention_since(p_days, 'jobs');
begin
  return query
    select j.id
    from procrastinate.procrastinate_jobs j
    where j.status in ('succeeded', 'failed', 'cancelled', 'aborted')
      and (select pg_catalog.max(e.at) from procrastinate.procrastinate_events e
           where e.job_id = j.id) < v_before
    order by j.id
    limit p_max;
end
$$;

-- How many of each kind are due in one salon.
create function private.retention_counts(
  p_business pg_catalog.uuid, p_days pg_catalog.jsonb
)
returns pg_catalog.jsonb
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  return pg_catalog.jsonb_build_object(
    'chats', (select pg_catalog.count(*)
              from private.retention_chats(p_business, p_days, 'chats')),
    'messages', (select pg_catalog.count(*)
                 from private.retention_messages(p_business, p_days)),
    'practice', (select pg_catalog.count(*)
                 from private.retention_chats(p_business, p_days, 'practice')),
    'simulations', (select pg_catalog.count(*)
                    from private.retention_simulations(p_business, p_days)),
    'drafts', (select pg_catalog.count(*)
               from private.retention_snapshots(p_business, p_days, 'drafts')),
    'appointments', (select pg_catalog.count(*)
                     from private.retention_appointments(p_business, p_days)),
    'contacts', (select pg_catalog.count(*)
                 from private.retention_contacts(p_business, p_days)),
    'versions', (select pg_catalog.count(*)
                 from private.retention_snapshots(p_business, p_days, 'versions')),
    'suggestions', (select pg_catalog.count(*)
                    from private.retention_suggestions(p_business, p_days)),
    'files', (select pg_catalog.count(*)
              from private.retention_sources(p_business, p_days)));
end
$$;

-- The deletion -------------------------------------------------------------------------------

-- The salon of the job that calls. `p_deletes`: refused while the switch is off.
create function private.retention_salon(p_deletes pg_catalog.bool)
returns pg_catalog.uuid
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_business pg_catalog.uuid := private.job_business_id();
begin
  if v_business is null then
    raise exception 'there is no job here' using errcode = '42501';
  end if;
  if p_deletes and not exists (select from private.retention_switch) then
    raise exception 'deleting old data is off' using errcode = '55000';
  end if;
  return v_business;
end
$$;

-- These chats with everything of theirs, and their customers' messages that they took and no
-- other chat names, if older than `p_before`. Returns how many such messages went.
create function private.retention_drop_chats(
  p_business pg_catalog.uuid, p_chats pg_catalog.uuid[], p_before pg_catalog.timestamptz
)
returns pg_catalog.int4
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_others pg_catalog.uuid[];
  v_messages pg_catalog.int4;
begin
  v_others := array(
    select v.id from public.conversations v
    where v.business_id = p_business and v.id <> all (p_chats)
      and v.contact_id in (
        select c.contact_id from public.conversations c
        where c.business_id = p_business and c.id = any (p_chats)));
  delete from public.channel_messages m
    using private.retention_taken(p_business, p_chats) t
    where m.business_id = p_business and m.direction = 'inbound'
      and m.provider_message_id = t.wamid and m.contact_id = t.contact_id
      and m.received_at < p_before
      and not exists (
        select from private.retention_taken(p_business, v_others) o
        where o.contact_id = t.contact_id and o.wamid = t.wamid);
  get diagnostics v_messages = row_count;
  delete from public.channel_messages x
    where x.business_id = p_business and x.conversation_id = any (p_chats);
  delete from public.staff_replies x
    where x.business_id = p_business and x.conversation_id = any (p_chats);
  delete from public.conversation_resumes x
    where x.business_id = p_business and x.conversation_id = any (p_chats);
  delete from public.handoffs x
    where x.business_id = p_business and x.conversation_id = any (p_chats);
  delete from public.leads x
    where x.business_id = p_business and x.conversation_id = any (p_chats);
  delete from public.messages_taken x
    where x.business_id = p_business and x.conversation_id = any (p_chats);
  delete from public.tool_invocations x
    where x.business_id = p_business and x.conversation_id = any (p_chats);
  delete from public.conversation_events x
    where x.business_id = p_business and x.conversation_id = any (p_chats);
  delete from public.bookings x
    where x.business_id = p_business and x.conversation_id = any (p_chats) and x.simulated;
  update public.bookings x set conversation_id = null
    where x.business_id = p_business and x.conversation_id = any (p_chats);
  update public.llm_calls x set conversation_id = null
    where x.business_id = p_business and x.conversation_id = any (p_chats);
  delete from public.conversations x
    where x.business_id = p_business and x.id = any (p_chats);
  return v_messages;
end
$$;

-- At most `p_max` of what is due, of one kind, in the job's salon. Returns how many went: 0
-- when nothing is left, or when the rest is in use.
create function private.retention_delete(
  p_kind pg_catalog.text, p_days pg_catalog.jsonb, p_max pg_catalog.int4
)
returns pg_catalog.int4
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_business pg_catalog.uuid := private.retention_salon(true);
  v_ids pg_catalog.uuid[];
  v_found pg_catalog.int4;
  v_gone pg_catalog.int4 := 0;
  v_messages pg_catalog.int4 := 0;
begin
  if p_max is null or p_max < 1 or p_max > 5000 then
    raise exception 'the number is not between 1 and 5000' using errcode = '22023';
  end if;
  -- (here, because a query that finds nothing may never ask for its period)
  perform private.retention_since(p_days, k.kind)
    from pg_catalog.unnest(array[
      'chats', 'practice', 'appointments', 'suggestions', 'versions']) as k (kind);
  case p_kind
  when 'chats', 'practice' then
    v_ids := array(
      select h.id from private.retention_chats(v_business, p_days, p_kind, null, p_max) h);
    v_ids := array(
      select v.id from public.conversations v
      where v.business_id = v_business and v.id = any (v_ids)
      order by v.id for update skip locked);
    v_ids := array(
      select h.id from private.retention_chats(v_business, p_days, p_kind, v_ids) h);
    v_gone := pg_catalog.cardinality(v_ids);
    v_messages := private.retention_drop_chats(
      v_business, v_ids, private.retention_since(p_days, 'chats'));

  when 'messages' then
    delete from public.channel_messages m
      where m.business_id = v_business
        and m.id = any (array(
          select h.id from private.retention_messages(v_business, p_days, p_max) h));
    get diagnostics v_gone = row_count;

  when 'simulations' then
    v_ids := array(
      select h.id from private.retention_simulations(v_business, p_days, p_max) h);
    v_found := pg_catalog.cardinality(v_ids);
    v_ids := array(
      select r.id from public.simulation_runs r
      where r.business_id = v_business and r.id = any (v_ids)
      order by r.id for update skip locked);
    v_ids := array(
      select h.id from private.retention_simulations(v_business, p_days) h
      where h.id = any (v_ids));
    -- all or none: a newer run must not go while an older one stays
    if pg_catalog.cardinality(v_ids) < v_found then
      return 0;
    end if;
    declare
      v_chats pg_catalog.uuid[] := array(
        select y.conversation_id from public.simulation_results y
        where y.business_id = v_business and y.run_id = any (v_ids)
          and y.conversation_id is not null);
    begin
      delete from public.simulation_results y
        where y.business_id = v_business and y.run_id = any (v_ids);
      perform private.retention_drop_chats(v_business, v_chats, '-infinity');
    end;
    delete from public.simulation_runs r
      where r.business_id = v_business and r.id = any (v_ids);
    get diagnostics v_gone = row_count;

  when 'drafts', 'versions' then
    if not pg_catalog.pg_try_advisory_xact_lock(
         pg_catalog.hashtext('snapshots.drafts'),
         pg_catalog.hashtext(v_business::pg_catalog.text))
       or not pg_catalog.pg_try_advisory_xact_lock(
         pg_catalog.hashtext('snapshots.publish'),
         pg_catalog.hashtext(v_business::pg_catalog.text)) then
      return 0;
    end if;
    delete from public.snapshots s
      where s.business_id = v_business
        and s.id in (
          select h.id from private.retention_snapshots(v_business, p_days, p_kind) h
          limit p_max)
        -- (a chat or a run that is due and not gone yet: the next time)
        and not exists (
          select from public.conversations v
          where v.business_id = v_business and v.snapshot_id = s.id)
        and not exists (
          select from public.simulation_runs r
          where r.business_id = v_business and r.snapshot_id = s.id);
    get diagnostics v_gone = row_count;

  when 'appointments' then
    v_ids := array(
      select h.id from private.retention_appointments(v_business, p_days, p_max) h);
    v_ids := array(
        select b.id from public.bookings b
        where b.business_id = v_business and b.id = any (v_ids)
        order by b.id for update skip locked)
      || array(
        select d.id from public.diary_appointments d
        where d.business_id = v_business and d.id = any (v_ids)
        order by d.id for update skip locked);
    v_ids := array(
      select h.id from private.retention_appointments(v_business, p_days) h
      where h.id = any (v_ids));
    delete from public.bookings b
      where b.business_id = v_business and b.id = any (v_ids);
    delete from public.diary_appointments d
      where d.business_id = v_business and d.id = any (v_ids);
    v_gone := pg_catalog.cardinality(v_ids);

  when 'contacts' then
    v_ids := array(
      select h.id from private.retention_contacts(v_business, p_days, null, p_max) h);
    v_ids := array(
      select p.id from pg_catalog.unnest(v_ids) as p (id)
      where private.retention_hold_identities(v_business, p.id));
    v_ids := array(
      select c.id from public.contacts c
      where c.business_id = v_business and c.id = any (v_ids)
      order by c.id for update skip locked);
    v_ids := array(
      select h.id from private.retention_contacts(v_business, p_days, v_ids) h
      -- (what is due and not gone yet: the next time)
      where not exists (
          select from public.conversations v
          where v.business_id = v_business and v.contact_id = h.id)
        and not exists (
          select from public.channel_messages m
          where m.business_id = v_business and m.contact_id = h.id)
        and not exists (
          select from public.bookings b
          where b.business_id = v_business and b.contact_id = h.id));
    perform private.retention_drop_contacts(v_business, v_ids);
    v_gone := pg_catalog.cardinality(v_ids);

  when 'suggestions' then
    if not pg_catalog.pg_try_advisory_xact_lock(
         pg_catalog.hashtext('brain.write'),
         pg_catalog.hashtext(v_business::pg_catalog.text)) then
      return 0;
    end if;
    delete from public.proposals p
      where p.business_id = v_business
        and p.id = any (array(
          select h.id from private.retention_suggestions(v_business, p_days, p_max) h));
    get diagnostics v_gone = row_count;

  else
    raise exception 'there is no such kind' using errcode = '22023';
  end case;
  perform private.retention_add(v_business, p_kind, v_gone);
  perform private.retention_add(v_business, 'messages', v_messages);
  return v_gone;
end
$$;

-- No message of hers makes a contact again until this transaction ends. False: one is being
-- taken in right now.
create function private.retention_hold_identities(
  p_business pg_catalog.uuid, p_contact pg_catalog.uuid
)
returns pg_catalog.bool
language plpgsql
security definer
set search_path = ''
as $$
begin
  return coalesce((
    select pg_catalog.bool_and(pg_catalog.pg_try_advisory_xact_lock(
      pg_catalog.hashtext('contacts.identity'),
      pg_catalog.hashtext(i.business_id::pg_catalog.text || ':' || i.channel || ':'
                          || i.provider_user_id)))
    from public.contact_identities i
    where i.business_id = p_business and i.contact_id = p_contact), true);
end
$$;

create function private.retention_drop_contacts(
  p_business pg_catalog.uuid, p_contacts pg_catalog.uuid[]
)
returns void
language plpgsql
security definer
set search_path = ''
as $$
begin
  delete from public.contact_identities x
    where x.business_id = p_business and x.contact_id = any (p_contacts);
  delete from public.contact_blocks x
    where x.business_id = p_business and x.contact_id = any (p_contacts);
  delete from private.watch_pickups x
    where x.business_id = p_business and x.contact_id = any (p_contacts);
  delete from public.contacts x
    where x.business_id = p_business and x.id = any (p_contacts);
end
$$;

-- Adds to the counts of the salon's run.
create function private.retention_add(
  p_business pg_catalog.uuid, p_kind pg_catalog.text, p_gone pg_catalog.int4
)
returns void
language plpgsql
security definer
set search_path = ''
as $$
begin
  if p_gone > 0 then
    update private.retention_runs r
      set counts = r.counts || pg_catalog.jsonb_build_object(
        p_kind, coalesce((r.counts ->> p_kind)::pg_catalog.int8, 0) + p_gone)
      where r.business_id = p_business;
  end if;
end
$$;

-- The look at the job's salon begins. Off: it is counted, and that is all of it. On: a run
-- that was cut goes on, with its counts. Returns the mode and the counts so far.
create function private.retention_start(p_days pg_catalog.jsonb)
returns pg_catalog.jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_business pg_catalog.uuid := private.retention_salon(false);
  v_answer pg_catalog.jsonb;
begin
  if exists (select from private.retention_switch) then
    insert into private.retention_runs as r (business_id, mode) values (v_business, 'delete')
    on conflict on constraint retention_runs_business_key do update
      set mode = 'delete', started_at = pg_catalog.now(), finished_at = null, counts = '{}'
      where r.mode <> 'delete' or r.finished_at is not null;
  else
    insert into private.retention_runs as r (business_id, mode, finished_at, counts)
    values (v_business, 'count', pg_catalog.now(),
            private.retention_counts(v_business, p_days))
    on conflict on constraint retention_runs_business_key do update
      set mode = excluded.mode, started_at = excluded.started_at,
          finished_at = excluded.finished_at, counts = excluded.counts;
  end if;
  select pg_catalog.jsonb_build_object('mode', r.mode, 'counts', r.counts)
    into v_answer
    from private.retention_runs r where r.business_id = v_business;
  return v_answer;
end
$$;

-- Everything due is gone. Returns what went.
create function private.retention_finish()
returns pg_catalog.jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_business pg_catalog.uuid := private.retention_salon(true);
  v_counts pg_catalog.jsonb;
begin
  update private.retention_runs r set finished_at = pg_catalog.now()
    where r.business_id = v_business
    returning r.counts into v_counts;
  return v_counts;
end
$$;

-- The uploaded files to delete from storage now: the source and the path of each.
create function private.retention_files(
  p_days pg_catalog.jsonb, p_max pg_catalog.int4
)
returns table (source_id pg_catalog.uuid, path pg_catalog.text)
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
  v_business pg_catalog.uuid := private.retention_salon(true);
begin
  if p_max is null or p_max < 1 or p_max > 1000 then
    raise exception 'the number is not between 1 and 1000' using errcode = '22023';
  end if;
  return query
    select h.id, h.path from private.retention_sources(v_business, p_days, p_max) h;
end
$$;

-- The file of this source is gone from storage. False, and nothing written: it was not due.
create function private.retention_file_deleted(
  p_source pg_catalog.uuid, p_days pg_catalog.jsonb
)
returns pg_catalog.bool
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_business pg_catalog.uuid := private.retention_salon(true);
  v_marked pg_catalog.bool;
begin
  perform private.retention_since(p_days, 'files');
  update public.knowledge_sources k set file_deleted_at = pg_catalog.now()
    where k.business_id = v_business and k.id = p_source
      and k.id in (select h.id from private.retention_sources(v_business, p_days) h);
  v_marked := found;
  perform private.retention_add(v_business, 'files', v_marked::pg_catalog.int4);
  return v_marked;
end
$$;

-- Across salons: the worker's login ----------------------------------------------------------

-- The salons nobody has looked at for 23 hours, whose run was cut, or which were only
-- counted before the switch was turned on.
create function private.retention_due(p_max pg_catalog.int4)
returns table (business_id pg_catalog.uuid)
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  if p_max is null or p_max < 1 or p_max > 1000 then
    raise exception 'the number is not between 1 and 1000' using errcode = '22023';
  end if;
  return query
    select b.id
    from public.businesses b
    left join private.retention_runs r on r.business_id = b.id
    where r.finished_at is null
      or (r.mode = 'count' and exists (select from private.retention_switch))
      or r.finished_at < pg_catalog.now() - pg_catalog.make_interval(hours => 23)
    order by r.started_at nulls first, b.id
    limit p_max;
end
$$;

-- The queue's finished jobs, once in 23 hours: counted while the switch is off, else at most
-- `p_max` deleted. Returns the mode, how many so far, and whether this look is over; null
-- when none is due, or another process is at it.
create function private.retention_jobs(
  p_days pg_catalog.jsonb, p_max pg_catalog.int4
)
returns pg_catalog.jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_on pg_catalog.bool := exists (select from private.retention_switch);
  v_run private.retention_runs;
  v_jobs pg_catalog.int8;
  v_over pg_catalog.bool := true;
begin
  perform private.retention_since(p_days, 'jobs');
  if p_max is null or p_max < 1 or p_max > 5000 then
    raise exception 'the number is not between 1 and 5000' using errcode = '22023';
  end if;
  if not pg_catalog.pg_try_advisory_xact_lock(
       pg_catalog.hashtext('private.retention_jobs')) then
    return null;
  end if;
  select * into v_run from private.retention_runs r where r.business_id is null;
  if v_run.finished_at >= pg_catalog.now() - pg_catalog.make_interval(hours => 23)
     and (v_run.mode = 'delete' or not v_on) then
    return null;
  end if;
  if v_on then
    delete from procrastinate.procrastinate_jobs j
      where j.id = any (array(
        select k.id from procrastinate.procrastinate_jobs k
        where k.id = any (array(
          select h.id from private.retention_finished_jobs(p_days, p_max) h))
        for update skip locked));
    get diagnostics v_jobs = row_count;
    v_over := v_jobs < p_max;
    if v_run.mode = 'delete' and v_run.finished_at is null then
      v_jobs := v_jobs + coalesce((v_run.counts ->> 'jobs')::pg_catalog.int8, 0);
    end if;
  else
    select pg_catalog.count(*) into v_jobs from private.retention_finished_jobs(p_days);
  end if;
  insert into private.retention_runs as r (business_id, mode, finished_at, counts)
  values (null, case when v_on then 'delete' else 'count' end,
          case when v_over then pg_catalog.now() end,
          pg_catalog.jsonb_build_object('jobs', v_jobs))
  on conflict on constraint retention_runs_business_key do update
    set mode = excluded.mode, started_at = excluded.started_at,
        finished_at = excluded.finished_at, counts = excluded.counts;
  return pg_catalog.jsonb_build_object(
    'mode', case when v_on then 'delete' else 'count' end, 'jobs', v_jobs, 'over', v_over);
end
$$;

-- One customer, on request -------------------------------------------------------------------

-- Everything of the customer with this number (and, if given, of the contact that has it or
-- has none): her chats, messages, bookings and diary appointments, and what was left with her
-- number in another chat. Returns the counts; `other_numbers` is how many other numbers stood
-- on her bookings. It never waits for what is in use (55P03: she is being answered now).
-- Not reached: free text in somebody else's chat, and what was left under another number.
-- `p_calendar_cancelled`: the owner says that what is to come in an outside calendar is
-- cancelled there.
create function private.erase_customer(
  p_business pg_catalog.uuid, p_contact pg_catalog.uuid, p_phone pg_catalog.text,
  p_calendar_cancelled pg_catalog.bool default false
)
returns pg_catalog.jsonb
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_contacts pg_catalog.uuid[];
  v_chats pg_catalog.uuid[];
  v_bookings pg_catalog.uuid[];
  v_diary pg_catalog.uuid[];
  v_numbers pg_catalog.int4;
  v_counts pg_catalog.jsonb;
  v_left pg_catalog.int4;
  v_leads pg_catalog.int4;
  v_messages pg_catalog.int4;
begin
  if p_phone is null or p_phone !~ '^\+[1-9][0-9]{6,14}$' then
    raise exception 'the number is not a full phone number' using errcode = '22023';
  end if;
  if p_contact is not null and not exists (
    select from public.contacts c
    where c.business_id = p_business and c.id = p_contact
      and (c.phone is null or c.phone = p_phone)
  ) then
    raise exception 'that customer is not of this business, or has another number'
      using errcode = '22023';
  end if;
  v_contacts := array(
    select c.id from public.contacts c
    where c.business_id = p_business and (c.id = p_contact or c.phone = p_phone)
    order by c.id for update nowait);
  if not (select coalesce(pg_catalog.bool_and(
            private.retention_hold_identities(p_business, c.id)), true)
          from pg_catalog.unnest(v_contacts) as c (id)) then
    raise exception 'a message of hers is arriving now' using errcode = '55P03';
  end if;
  if exists (
    select from public.contact_blocks k
    where k.business_id = p_business and k.contact_id = any (v_contacts)
      and k.unblocked_at is null
  ) then
    raise exception 'she is blocked: unblock her first' using errcode = '55000';
  end if;
  -- Hers by number, and what she booked with another number (an old one, or her daughter's).
  v_bookings := array(
    select b.id from public.bookings b
    where b.business_id = p_business
      and (b.contact_id = any (v_contacts) or b.phone = p_phone)
    order by b.id for update nowait);
  v_diary := array(
    select d.id from public.diary_appointments d
    where d.business_id = p_business
      and (d.phone = p_phone or d.id in (
            select k.appointment from private.retention_diary_links(p_business) k
            where k.nearest and k.booking = any (v_bookings)))
    order by d.id for update nowait);
  -- Of our own diary only the diary says what is to come: the booking's row keeps the time
  -- first booked.
  if exists (
    select from public.diary_appointments d
    where d.business_id = p_business and d.id = any (v_diary)
      and d.status = 'booked' and d.ends_at > pg_catalog.now()
  ) then
    raise exception 'she has an appointment to come: cancel it first'
      using errcode = '55000';
  end if;
  if not coalesce(p_calendar_cancelled, false) and exists (
    select from public.bookings b
    where b.business_id = p_business and b.id = any (v_bookings) and not b.simulated
      and b.calendar_provider <> 'diary' and b.ends_at > pg_catalog.now()
  ) then
    raise exception 'she has an appointment to come in an outside calendar'
      using errcode = '55000',
            hint = 'Cancel it there, then run this again with --calendar-cancelled.';
  end if;
  v_chats := array(
    select v.id from public.conversations v
    where v.business_id = p_business and v.contact_id = any (v_contacts)
    order by v.id for update nowait);
  select pg_catalog.count(distinct b.phone) into v_numbers from public.bookings b
    where b.business_id = p_business and b.id = any (v_bookings) and b.phone <> p_phone;

  delete from public.bookings b
    where b.business_id = p_business and b.id = any (v_bookings);
  delete from public.diary_appointments d
    where d.business_id = p_business and d.id = any (v_diary);
  delete from public.messages_taken x
    where x.business_id = p_business
      and (x.phone = p_phone or x.conversation_id = any (v_chats));
  get diagnostics v_left = row_count;
  delete from public.leads x
    where x.business_id = p_business
      and (x.phone = p_phone or x.conversation_id = any (v_chats));
  get diagnostics v_leads = row_count;
  select pg_catalog.count(*) into v_messages from public.channel_messages m
    where m.business_id = p_business and m.contact_id = any (v_contacts);
  perform private.retention_drop_chats(p_business, v_chats, 'infinity');
  delete from public.channel_messages m
    where m.business_id = p_business and m.contact_id = any (v_contacts);
  perform private.retention_drop_contacts(p_business, v_contacts);

  v_counts := pg_catalog.jsonb_build_object(
    'contacts', pg_catalog.cardinality(v_contacts),
    'chats', pg_catalog.cardinality(v_chats),
    'messages', v_messages, 'bookings', pg_catalog.cardinality(v_bookings),
    'diary_appointments', pg_catalog.cardinality(v_diary),
    'messages_taken', v_left, 'leads', v_leads, 'other_numbers', v_numbers);
  if exists (
    select from pg_catalog.jsonb_each_text(v_counts) as n (kind, number)
    where n.number <> '0'
  ) then
    insert into public.audit_events (
      business_id, actor_user_id, action, target_type, target_id, payload)
    values (p_business, null, 'customer.erased', 'business', p_business, v_counts);
  end if;
  return v_counts;
end
$$;

-- Who may call what (decision 3) -------------------------------------------------------------

revoke all on function
  private.retention_since(pg_catalog.jsonb, pg_catalog.text),
  private.retention_chats(pg_catalog.uuid, pg_catalog.jsonb, pg_catalog.text, pg_catalog.uuid[], pg_catalog.int4),
  private.retention_taken(pg_catalog.uuid, pg_catalog.uuid[]),
  private.retention_messages(pg_catalog.uuid, pg_catalog.jsonb, pg_catalog.int4),
  private.retention_base(pg_catalog.uuid),
  private.retention_simulations(pg_catalog.uuid, pg_catalog.jsonb, pg_catalog.int4),
  private.retention_snapshots(pg_catalog.uuid, pg_catalog.jsonb, pg_catalog.text),
  private.retention_diary_links(pg_catalog.uuid),
  private.retention_appointments(pg_catalog.uuid, pg_catalog.jsonb, pg_catalog.int4),
  private.retention_contacts(pg_catalog.uuid, pg_catalog.jsonb, pg_catalog.uuid[], pg_catalog.int4),
  private.retention_suggestions(pg_catalog.uuid, pg_catalog.jsonb, pg_catalog.int4),
  private.retention_sources(pg_catalog.uuid, pg_catalog.jsonb, pg_catalog.int4),
  private.retention_finished_jobs(pg_catalog.jsonb, pg_catalog.int4),
  private.retention_counts(pg_catalog.uuid, pg_catalog.jsonb),
  private.retention_salon(pg_catalog.bool),
  private.retention_drop_chats(pg_catalog.uuid, pg_catalog.uuid[], pg_catalog.timestamptz),
  private.retention_delete(pg_catalog.text, pg_catalog.jsonb, pg_catalog.int4),
  private.retention_hold_identities(pg_catalog.uuid, pg_catalog.uuid),
  private.retention_drop_contacts(pg_catalog.uuid, pg_catalog.uuid[]),
  private.retention_add(pg_catalog.uuid, pg_catalog.text, pg_catalog.int4),
  private.retention_start(pg_catalog.jsonb),
  private.retention_finish(),
  private.retention_files(pg_catalog.jsonb, pg_catalog.int4),
  private.retention_file_deleted(pg_catalog.uuid, pg_catalog.jsonb),
  private.retention_due(pg_catalog.int4),
  private.retention_jobs(pg_catalog.jsonb, pg_catalog.int4),
  private.erase_customer(pg_catalog.uuid, pg_catalog.uuid, pg_catalog.text, pg_catalog.bool)
  from public;

grant execute on function
  private.retention_start(pg_catalog.jsonb),
  private.retention_delete(pg_catalog.text, pg_catalog.jsonb, pg_catalog.int4),
  private.retention_files(pg_catalog.jsonb, pg_catalog.int4),
  private.retention_file_deleted(pg_catalog.uuid, pg_catalog.jsonb),
  private.retention_finish()
  to aibos_job;
grant execute on function
  private.retention_due(pg_catalog.int4),
  private.retention_jobs(pg_catalog.jsonb, pg_catalog.int4)
  to aibos_worker;

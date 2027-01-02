-- T394 (ADR-046): the salon's waiting list, beside our own diary.
-- Additive: one table, one column with its grant, three functions, and `private.erase_customer` in
-- a new version. No row is written, and no column, policy or grant that was there changes. Owned by
-- the module `diary` (`diary/waitlist.py`).
--
-- 1. `diary_waitlist` HOLDS OPEN REQUESTS ONLY. One that ends is deleted at once: there is no
--    state column and no history, so a name and a number stay no longer than the wait.
--    Nothing about a match is stored: code compares the requests with the diary on every read.
--
-- 2. ONE OPEN REQUEST for each number and treatment (the unique constraint); a new one replaces
--    the old one in the same transaction. `service_id` is the Brain's id without a foreign key,
--    as `diary_appointments.service_id` is. `staff_id` null: anybody who does the treatment.
--
-- 3. THE DAYS are the salon's local days, the hours wall-clock in its zone; weekday 0 = Sunday, as
--    `diary_staff_hours`. `any_time` says which of the two kinds the customer asked for: both have
--    their days. `called_times` are the free stretches the customer was already phoned about.
--    A member may write a row past our code, so every date and instant the code reads is held to
--    2020 to 2100: a year it cannot read would break the list.
--
-- 4. WHO. Any member reads; owner, administrator and operator write, as they write
--    `diary_appointments`. What was asked for never changes (it is asked for again): UPDATE names
--    the two columns of a phone call and `updated_at`. NOTHING ON THE TABLE FOR THE WORKER:
--    `aibos_job` and `aibos_api` are refused it.
--
-- 5. `diary_settings.waitlist` turns the list on, off at first. Any member and the job role read it
--    with the rest of the row; owner and administrator write it (the table's own policies).
--
-- 6. HOW A REQUEST ENDS FROM THE WORKER (the owner's yes to T394-2): EXECUTE for the job role alone
--    on three functions, the salon only from `private.job_business_id()`.
--      - `waitlist_asks(appointment)`: when the same number waits for the same treatment as that
--        appointment of the receptionist's, for which days and hours. No name, no number.
--      - `waitlist_end(appointment, ids)`: deletes those of them that are named. CODE decides which
--        (`waitlist_match.answers`), so the rule is in one place; the database holds whose they are.
--      - `waitlist_clean()`: deletes what is over and nobody lists any more. It names no period and
--        takes no argument, so it needs neither T384's switch nor its floor of 30 days (the owner's
--        yes to T394-1). It skips a row that is in use; that one goes the next day.
--
-- 7. ERASING A CUSTOMER (T384, as T354 left it) deletes her number's requests too, and counts them
--    (`waitlist`). The rest of the body is word for word; `create or replace` keeps the owner and
--    the grants (no role but the owner runs it).
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

alter table public.diary_settings
  add column waitlist boolean not null default false;
grant update (waitlist) on public.diary_settings to authenticated;

create table public.diary_waitlist (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  id uuid not null default gen_random_uuid(),
  customer_name text not null
    constraint diary_waitlist_customer_name_check check (
      char_length(customer_name) between 1 and 100),
  phone text not null
    constraint diary_waitlist_phone_check check (phone ~ '^\+[1-9][0-9]{6,14}$'),
  service_id uuid not null,
  -- Null: anybody.
  staff_id uuid,
  any_time boolean not null,
  first_day date not null,
  last_day date not null,
  -- The start is at or after the first and before the second; null: no limit.
  from_time time,
  until_time time,
  -- Null: every day.
  weekdays smallint[]
    constraint diary_waitlist_weekdays_check check (
      array_ndims(weekdays) = 1
      and cardinality(weekdays) between 1 and 7
      and array_position(weekdays, null) is null
      and weekdays <@ array[0, 1, 2, 3, 4, 5, 6]::smallint[]),
  called_at timestamptz
    constraint diary_waitlist_called_at_check check (
      called_at >= timestamptz '2020-01-01 00:00:00+00'
      and called_at < timestamptz '2101-01-01 00:00:00+00'),
  called_times tstzmultirange not null default '{}'
    constraint diary_waitlist_called_times_check check (
      called_times <@ tstzmultirange(
        tstzrange('2020-01-01 00:00:00+00', '2101-01-01 00:00:00+00'))),
  created_at timestamptz not null default now()
    constraint diary_waitlist_created_at_check check (
      created_at >= timestamptz '2020-01-01 00:00:00+00'
      and created_at < timestamptz '2101-01-01 00:00:00+00'),
  updated_at timestamptz not null default now(),
  primary key (business_id, id),
  -- Decision 2. It also finds a number's requests when an appointment is made.
  constraint diary_waitlist_one_open unique (business_id, phone, service_id),
  constraint diary_waitlist_staff_fkey
    foreign key (business_id, staff_id)
    references public.diary_staff (business_id, id) on delete cascade,
  constraint diary_waitlist_days_check check (
    first_day >= date '2020-01-01' and last_day <= date '2100-12-31'
    and last_day between first_day and first_day + 31),
  constraint diary_waitlist_hours_check check (
    from_time < until_time and from_time < time '24:00' and until_time < time '24:00')
);

alter table public.diary_waitlist enable row level security;
alter table public.diary_waitlist force row level security;

create policy diary_waitlist_select on public.diary_waitlist
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy diary_waitlist_insert on public.diary_waitlist
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator', 'operator')
    )
  );
create policy diary_waitlist_update on public.diary_waitlist
  for update to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator', 'operator')
    )
  )
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator', 'operator')
    )
  );
create policy diary_waitlist_delete on public.diary_waitlist
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator', 'operator')
    )
  );

grant select, insert, delete on public.diary_waitlist to authenticated;
grant update (called_at, called_times, updated_at) on public.diary_waitlist to authenticated;

comment on column public.diary_settings.waitlist is
  'Whether the salon keeps a waiting list in our diary (T394). Off: nothing of it is shown or written, and open requests are kept.';
comment on table public.diary_waitlist is
  'Customers who wait for a time that is not free (T394): open requests only, deleted when they end. Names and numbers never go to audit_events.';
comment on column public.diary_waitlist.called_times is
  'The free stretches the customer was already phoned about: a start inside one is not shown again.';

-- How a request ends from the worker (decision 6) ---------------------------------------------

-- The open requests of the number and treatment of this appointment, which the receptionist made
-- and which is booked. One at most, by the unique constraint.
create function private.waitlist_asks(p_appointment pg_catalog.uuid)
returns table (
  id pg_catalog.uuid, any_time pg_catalog.bool,
  first_day pg_catalog.date, last_day pg_catalog.date,
  from_time pg_catalog.time, until_time pg_catalog.time, weekdays pg_catalog.int2[]
)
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
  return query
    select w.id, w.any_time, w.first_day, w.last_day, w.from_time, w.until_time, w.weekdays
    from public.diary_appointments a
    join public.diary_waitlist w
      on w.business_id = a.business_id and w.phone = a.phone and w.service_id = a.service_id
    where a.business_id = v_business and a.id = p_appointment
      and a.status = 'booked' and a.by_receptionist;
end
$$;

-- Of those, the ones named here end. How many did.
create function private.waitlist_end(p_appointment pg_catalog.uuid, p_ids pg_catalog.uuid[])
returns pg_catalog.int4
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_business pg_catalog.uuid := private.job_business_id();
  v_ended pg_catalog.int4;
begin
  if v_business is null then
    raise exception 'there is no job here' using errcode = '42501';
  end if;
  delete from public.diary_waitlist w
    where w.business_id = v_business and w.id = any (p_ids)
      and w.id in (select k.id from private.waitlist_asks(p_appointment) k);
  get diagnostics v_ended = row_count;
  return v_ended;
end
$$;

-- What is over and not listed (`waitlist_match.is_open` says the same): from the salon's own
-- midnight after the last day, and, of who waited for any time, once a booked appointment of that
-- number and treatment has started since. A time zone this database does not know counts as the last
-- place on earth where that day ends, so a request is never deleted early.
create function private.waitlist_clean()
returns pg_catalog.int4
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_business pg_catalog.uuid := private.job_business_id();
  v_today pg_catalog.date;
  v_over pg_catalog.uuid[];
  v_gone pg_catalog.int4;
begin
  if v_business is null then
    raise exception 'there is no job here' using errcode = '42501';
  end if;
  begin
    select pg_catalog.timezone(b.time_zone, pg_catalog.now())::pg_catalog.date into v_today
      from public.businesses b where b.id = v_business;
  exception when invalid_parameter_value then
    v_today := pg_catalog.timezone('Etc/GMT+12', pg_catalog.now())::pg_catalog.date;
  end;
  v_over := array(
    select w.id from public.diary_waitlist w
    where w.business_id = v_business
      and (w.last_day < v_today or (w.any_time and exists (
            select from public.diary_appointments a
            where a.business_id = w.business_id and a.phone = w.phone
              and a.service_id = w.service_id and a.status = 'booked'
              and a.starts_at >= w.created_at and a.starts_at <= pg_catalog.now())))
    for update skip locked);
  delete from public.diary_waitlist w
    where w.business_id = v_business and w.id = any (v_over);
  get diagnostics v_gone = row_count;
  return v_gone;
end
$$;

revoke all on function
  private.waitlist_asks(pg_catalog.uuid),
  private.waitlist_end(pg_catalog.uuid, pg_catalog.uuid[]),
  private.waitlist_clean()
  from public;
grant execute on function
  private.waitlist_asks(pg_catalog.uuid),
  private.waitlist_end(pg_catalog.uuid, pg_catalog.uuid[]),
  private.waitlist_clean()
  to aibos_job;

-- Everything of one customer, as T354 wrote it, and her number's waiting requests (decision 7).
create or replace function private.erase_customer(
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
  v_waits pg_catalog.int4;
  v_own pg_catalog.bool;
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
  v_own := exists (
    select from public.diary_settings s
    where s.business_id = p_business and s.mode = 'own');
  -- Of our own diary only the diary says what is to come: the booking's row keeps the time
  -- first booked.
  if v_own and exists (
    select from public.diary_appointments d
    where d.business_id = p_business and d.id = any (v_diary)
      and d.status = 'booked' and d.ends_at > pg_catalog.now()
  ) then
    raise exception 'she has an appointment to come: cancel it first'
      using errcode = '55000';
  end if;
  if not coalesce(p_calendar_cancelled, false) and (exists (
    select from public.bookings b
    where b.business_id = p_business and b.id = any (v_bookings) and not b.simulated
      and b.calendar_provider <> 'diary' and b.ends_at > pg_catalog.now()
  ) or exists (
    -- back on Google: what is ahead here was copied there, or is only to be read
    select from public.diary_appointments d
    where d.business_id = p_business and d.id = any (v_diary) and not v_own
      and d.status = 'booked' and d.ends_at > pg_catalog.now()
  ) or exists (
    -- ours again after a copy, and cancelled here: its event may still stand in Google, and
    -- once the appointment goes, its link goes with it and nothing of ours can remove it
    select from public.diary_appointments d
    join public.diary_copies c on c.business_id = d.business_id and c.appointment_id = d.id
    where d.business_id = p_business and d.id = any (v_diary)
      and d.ends_at > pg_catalog.now()
  )) then
    raise exception 'she has an appointment to come in an outside calendar'
      using errcode = '55000',
            hint = 'Cancel it there, then run this again with --calendar-cancelled.';
  end if;
  v_chats := array(
    select v.id from public.conversations v
    where v.business_id = p_business and v.contact_id = any (v_contacts)
    order by v.id for update nowait);
  perform 1 from public.diary_waitlist w
    where w.business_id = p_business and w.phone = p_phone
    order by w.id for update nowait;
  select pg_catalog.count(distinct b.phone) into v_numbers from public.bookings b
    where b.business_id = p_business and b.id = any (v_bookings) and b.phone <> p_phone;

  delete from public.bookings b
    where b.business_id = p_business and b.id = any (v_bookings);
  delete from public.diary_appointments d
    where d.business_id = p_business and d.id = any (v_diary);
  delete from public.diary_waitlist w
    where w.business_id = p_business and w.phone = p_phone;
  get diagnostics v_waits = row_count;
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
    'messages_taken', v_left, 'leads', v_leads, 'other_numbers', v_numbers,
    'waitlist', v_waits);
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

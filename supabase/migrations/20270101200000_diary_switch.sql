-- T354 step 2 (ADR-046): what a salon's move to our own diary, and back to Google, must remember.
-- Additive: one nullable column on each of two diary tables, one new table, and two of T384's
-- functions in a new version (5). No existing column, policy or grant is changed or removed.
-- Owned by the module `diary` (`diary/switch.py`).
--
-- 1. `diary_settings.paused_at` is THE STORED PAUSE of the way back (step 3): while it is set, every
--    path that books or changes an appointment refuses, and it survives a closed page. Null: no
--    pause. Any member and the job role read it, as the rest of the row (the table's own SELECT
--    grants); owner and administrator write it (the table's own policies).
--
-- 2. `diary_time_off.event_id` names the Google event that a block was made from; null: typed by
--    hand. Google is the record while a salon is back on it, so a second move to our diary replaces
--    the blocks of the first. AN ID ONLY: the event's title is never stored (T347 decision 7).
--
-- 3. `diary_copies` says WHICH APPOINTMENT WAS COPIED TO GOOGLE UNDER WHICH EVENT ID (step 3). The
--    row is written before Google is called, so a lost answer is looked up by its id and never
--    copied twice; `version` is Google's own (`etag`), null until the copy was read back, and is
--    what a conditional delete names. One appointment may have more than one over time (Google does
--    not take a deleted event's id again), so the key is the event id. The copies of one attempt are
--    those made since `paused_at`, by this database's clock. No customer, time or title is here.
--    `account` says WHICH GOOGLE ACCOUNT holds the event: a digest of its address with the
--    business's id, never the address. An event that another account does not know is not deleted.
--
-- 4. ONLY OWNER AND ADMINISTRATOR read or write `diary_copies`, as only they switch (the owner's
--    answer 5). A copy that "stay" removed from Google is deleted here too, so DELETE is granted.
--    The ids never change (column grants). Nothing for `anon`, `service_role` or `aibos_job`.
--
-- 5. ERASING A CUSTOMER (T384) KNOWS THE SWITCH. Two of T384's functions are replaced, the
--    rest of their bodies word for word; `create or replace` keeps their owner and grants
--    (no role but the owner runs them).
--      - `retention_diary_links`: a booking and a row of our diary that `diary_copies` joins by
--        the event's id are one appointment FOR CERTAIN, whatever calendar took the booking.
--        T384's match by number and hour saw none of Google's, and stays for what was never
--        copied; it is no longer the `nearest` for a booking or a row that is known, so nobody
--        else's row goes with hers.
--      - `erase_customer`: with the salon back on Google, a copied appointment ahead stands
--        here as `booked` and nobody can cancel it here. Google is the record, so the owner's
--        word that it was cancelled there (`p_calendar_cancelled`) covers it. In our own diary
--        the diary's word alone counts, as before.
--
-- Nothing here is cluster-wide.

alter table public.diary_settings
  add column paused_at timestamptz
    constraint diary_settings_paused_at_check check (isfinite(paused_at));
grant update (paused_at) on public.diary_settings to authenticated;

alter table public.diary_time_off
  add column event_id text
    constraint diary_time_off_event_id_check check (char_length(event_id) between 1 and 1024);

create table public.diary_copies (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  -- An id our code made (`event_id_from_key`), the form `bookings.event_id` has.
  event_id text not null
    constraint diary_copies_event_id_check check (event_id ~ '^[a-v0-9]{5,255}$'),
  appointment_id uuid not null,
  account text not null
    constraint diary_copies_account_check check (account ~ '^[0-9a-f]{64}$'),
  version text
    constraint diary_copies_version_check check (char_length(version) between 1 and 200),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, event_id),
  constraint diary_copies_appointment_fkey
    foreign key (business_id, appointment_id)
    references public.diary_appointments (business_id, id) on delete cascade
);
create index diary_copies_appointment_idx
  on public.diary_copies (business_id, appointment_id);

alter table public.diary_copies enable row level security;
alter table public.diary_copies force row level security;

create policy diary_copies_select on public.diary_copies
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy diary_copies_insert on public.diary_copies
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy diary_copies_update on public.diary_copies
  for update to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  )
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy diary_copies_delete on public.diary_copies
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );

grant select, insert, delete on public.diary_copies to authenticated;
grant update (version, updated_at) on public.diary_copies to authenticated;

comment on column public.diary_settings.paused_at is
  'Since when booking is paused for the copy back to Google (T354); null: no pause.';
comment on column public.diary_time_off.event_id is
  'The Google event this block was made from when the salon moved to our diary (T354); null: added by hand. Never its title.';
comment on table public.diary_copies is
  'Which appointment of our diary was copied to Google under which event id (T354); version is Google''s own, null until the copy was read back.';

-- Which row of our diary a booking made, or became. Known, where a switch wrote it down in
-- `diary_copies`. Else T384's match, because the diary's `request_key` is made with SHA-1,
-- which PostgreSQL has only in an extension that no migration of ours makes: one of the
-- receptionist's (its key is of version 5, the screen's are not), with the same number, made
-- within an hour. `nearest`: it is that booking's row, known or the best match.
create or replace function private.retention_diary_links(p_business pg_catalog.uuid)
returns table (booking pg_catalog.uuid, appointment pg_catalog.uuid, nearest pg_catalog.bool)
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  return query
    with known as materialized (
      select b.id as booked, c.appointment_id as made
      from public.diary_copies c
      join public.bookings b on b.business_id = c.business_id and b.event_id = c.event_id
      where c.business_id = p_business and not b.simulated
    )
    select w.booked, w.made, true from known w
    union all
    select b.id, d.id,
           pg_catalog.row_number() over (
             partition by d.id
             order by pg_catalog.abs(extract(epoch from b.created_at - d.created_at)), b.id
           ) = 1
           and not exists (
             select from known w where w.booked = b.id or w.made = d.id)
    from public.bookings b
    join public.diary_appointments d
      on d.business_id = b.business_id and d.phone = b.phone
    where b.business_id = p_business and b.calendar_provider = 'diary' and not b.simulated
      and pg_catalog.uuid_extract_version(d.request_key) = 5
      and d.created_at between b.created_at - pg_catalog.make_interval(hours => 1)
                           and b.created_at + pg_catalog.make_interval(hours => 1)
      and not exists (select from known w where w.booked = b.id and w.made = d.id);
end
$$;

-- Everything of one customer, as T384 wrote it. `p_calendar_cancelled`: the owner says that
-- what is to come in an outside calendar is cancelled there; where the salon books in Google
-- now, so is what our diary still holds.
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

-- T394 (ADR-046): the salon's waiting list, beside our own diary.
-- Additive: one table and one column with its grant. No row is written, and no column, policy or
-- grant that was there changes. Owned by the module `diary` (`diary/waitlist.py`).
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
--    the two columns of a phone call and `updated_at`. NOTHING FOR THE WORKER: `aibos_job` and
--    `aibos_api` get nothing on the table.
--
-- 5. `diary_settings.waitlist` turns the list on, off at first. Any member and the job role read it
--    with the rest of the row; owner and administrator write it (the table's own policies).
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role`, `public` or
-- `aibos_job`.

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

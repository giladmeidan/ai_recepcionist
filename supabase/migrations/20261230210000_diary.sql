-- T347 (ADR-046): our own appointment diary: a business's booking settings, its staff with
-- their treatments and weekly hours, the time off, and the appointments.
-- Owned by the module `diary` (overview section 3). Google Calendar stays the default: no row
-- here changes how a business that books through Google works.
--
-- Decisions. Each is pinned by a test in `tests/integration/test_diary_tables.py` or the
-- tenant-isolation suite.
--
-- 1. THE DATABASE REFUSES A DOUBLE BOOKING: `diary_appointments_no_overlap`, an exclusion
--    constraint on the business, the person and the half-open time range, over `booked` rows.
--    Two requests at once make one appointment, whatever the code checked before. `btree_gist`
--    is already installed (20261212120000). A cancelled or a no-show row holds no time.
--
-- 2. AN APPOINTMENT IS NEVER DELETED: no DELETE is granted. It is cancelled. A user updates the
--    person, the two times, the status and `updated_at`, never the customer, the treatment or
--    the business (column grants).
--
-- 3. WHO WRITES. Every member reads. Owner, administrator and operator write appointments; only
--    owner and administrator write settings, staff, their treatments and hours, and time off
--    (the owner's answer of 2026-12-30). The policies say the same as the routes.
--
-- 4. KEYS START WITH `business_id` (ADR-022 decision 2), and every reference to a person carries
--    it, so a row cannot name another business's staff. `service_id` and `employee_id` are the
--    Brain's ids without a foreign key, as `bookings.service_id` is: a Brain row that is deleted
--    and brought back by an undo keeps its meaning here, and the service checks the id on write.
--
-- 5. A ROW IN `diary_settings` IS OPTIONAL: none means `google` with the default rules. The
--    switch to `own` is refused by the API outside the local setup until the add-on is sold.
--
-- 6. WEEKLY HOURS are wall-clock times in the business's zone, weekday 0 = Sunday, as
--    `business_hours`. A break is the space between two rows. Midnight as an end is 23:59, as in
--    the Brain (`24:00` is a value the driver cannot read back).
--
-- 7. NO NOTE ANYWHERE. Time off and appointments have no free-text field: a reason or a note is
--    where a health detail would be written. Names and phones never go to `audit_events`.
--
-- Nothing is granted to `anon`, `service_role` or `aibos_job`: the worker does not book here yet
-- (T352 asks for that). Nothing here is cluster-wide.

create table public.diary_settings (
  business_id uuid primary key
    references public.businesses (id) on delete cascade,
  mode text not null default 'google'
    constraint diary_settings_mode_check check (mode in ('google', 'own')),
  -- The template it started from: a name in a data file, never a branch in code.
  template text
    constraint diary_settings_template_check check (template ~ '^[a-z][a-z0-9_]{0,39}$'),
  min_notice_minutes integer not null default 120
    constraint diary_settings_notice_check check (min_notice_minutes between 0 and 10080),
  horizon_days integer not null default 30
    constraint diary_settings_horizon_check check (horizon_days between 1 and 180),
  gap_minutes integer not null default 0
    constraint diary_settings_gap_check check (gap_minutes between 0 and 120),
  step_minutes integer not null default 15
    constraint diary_settings_step_check check (step_minutes in (5, 10, 15, 20, 30, 60)),
  cancel_until_minutes integer not null default 1440
    constraint diary_settings_cancel_check check (cancel_until_minutes between 0 and 20160),
  customer_picks_staff boolean not null default true,
  approval text not null default 'never'
    constraint diary_settings_approval_check check (
      approval in ('never', 'first_visit', 'always')),
  questions text[] not null default '{}'
    constraint diary_settings_questions_check check (
      cardinality(questions) <= 3
      and array_position(questions, null) is null
      and char_length(array_to_string(questions, '')) <= 600),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.diary_staff (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  name text not null
    constraint diary_staff_name_check check (char_length(name) between 1 and 120),
  is_active boolean not null default true,
  employee_id uuid,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, id)
);

create table public.diary_staff_services (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  staff_id uuid not null,
  service_id uuid not null,
  created_at timestamptz not null default now(),
  primary key (business_id, staff_id, service_id),
  constraint diary_staff_services_staff_fkey
    foreign key (business_id, staff_id)
    references public.diary_staff (business_id, id) on delete cascade
);

create table public.diary_staff_hours (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  staff_id uuid not null,
  weekday smallint not null
    constraint diary_staff_hours_weekday_check check (weekday between 0 and 6),
  starts_at time not null,
  ends_at time not null
    constraint diary_staff_hours_end_check check (ends_at < time '24:00'),
  created_at timestamptz not null default now(),
  primary key (business_id, staff_id, weekday, starts_at),
  constraint diary_staff_hours_staff_fkey
    foreign key (business_id, staff_id)
    references public.diary_staff (business_id, id) on delete cascade,
  constraint diary_staff_hours_range_check check (starts_at < ends_at)
);

create table public.diary_time_off (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  -- Null: everyone.
  staff_id uuid,
  starts_at timestamptz not null,
  ends_at timestamptz not null,
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint diary_time_off_staff_fkey
    foreign key (business_id, staff_id)
    references public.diary_staff (business_id, id) on delete cascade,
  constraint diary_time_off_range_check check (
    isfinite(starts_at) and isfinite(ends_at)
    and ends_at > starts_at and ends_at - starts_at <= interval '366 days')
);
create index diary_time_off_ends_at_idx on public.diary_time_off (business_id, ends_at);

create table public.diary_appointments (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  staff_id uuid not null,
  service_id uuid not null,
  service_name text not null
    constraint diary_appointments_service_name_check check (
      char_length(service_name) between 1 and 200),
  starts_at timestamptz not null,
  ends_at timestamptz not null,
  customer_name text not null
    constraint diary_appointments_customer_name_check check (
      char_length(customer_name) between 1 and 100),
  phone text not null
    constraint diary_appointments_phone_check check (phone ~ '^\+[1-9][0-9]{6,14}$'),
  status text not null default 'booked'
    constraint diary_appointments_status_check check (
      status in ('booked', 'cancelled', 'no_show')),
  -- The caller's own key: the same add sent twice makes one appointment.
  request_key uuid not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint diary_appointments_staff_fkey
    foreign key (business_id, staff_id)
    references public.diary_staff (business_id, id),
  constraint diary_appointments_range_check check (
    isfinite(starts_at) and isfinite(ends_at)
    and ends_at > starts_at and ends_at - starts_at <= interval '24 hours'),
  -- Decision 1.
  constraint diary_appointments_no_overlap exclude using gist (
    business_id with =,
    staff_id with =,
    tstzrange(starts_at, ends_at) with &&
  ) where (status = 'booked')
);
create unique index diary_appointments_request_key
  on public.diary_appointments (business_id, request_key);
create index diary_appointments_starts_at_idx
  on public.diary_appointments (business_id, starts_at);

alter table public.diary_settings enable row level security;
alter table public.diary_settings force row level security;
alter table public.diary_staff enable row level security;
alter table public.diary_staff force row level security;
alter table public.diary_staff_services enable row level security;
alter table public.diary_staff_services force row level security;
alter table public.diary_staff_hours enable row level security;
alter table public.diary_staff_hours force row level security;
alter table public.diary_time_off enable row level security;
alter table public.diary_time_off force row level security;
alter table public.diary_appointments enable row level security;
alter table public.diary_appointments force row level security;

-- Decision 3.
create policy diary_settings_select on public.diary_settings
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy diary_settings_insert on public.diary_settings
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy diary_settings_update on public.diary_settings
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

create policy diary_staff_select on public.diary_staff
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy diary_staff_insert on public.diary_staff
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy diary_staff_update on public.diary_staff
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

create policy diary_staff_services_select on public.diary_staff_services
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy diary_staff_services_insert on public.diary_staff_services
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy diary_staff_services_delete on public.diary_staff_services
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );

create policy diary_staff_hours_select on public.diary_staff_hours
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy diary_staff_hours_insert on public.diary_staff_hours
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy diary_staff_hours_delete on public.diary_staff_hours
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );

create policy diary_time_off_select on public.diary_time_off
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy diary_time_off_insert on public.diary_time_off
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy diary_time_off_delete on public.diary_time_off
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );

create policy diary_appointments_select on public.diary_appointments
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy diary_appointments_insert on public.diary_appointments
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator', 'operator')
    )
  );
create policy diary_appointments_update on public.diary_appointments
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

-- Decisions 2 and 3: the grants. A key and a customer never change after the insert.
grant select, insert on public.diary_settings to authenticated;
grant update (mode, template, min_notice_minutes, horizon_days, gap_minutes, step_minutes,
  cancel_until_minutes, customer_picks_staff, approval, questions, updated_at)
  on public.diary_settings to authenticated;
grant select, insert on public.diary_staff to authenticated;
grant update (name, is_active, employee_id, updated_at)
  on public.diary_staff to authenticated;
grant select, insert, delete on public.diary_staff_services to authenticated;
grant select, insert, delete on public.diary_staff_hours to authenticated;
grant select, insert, delete on public.diary_time_off to authenticated;
grant select, insert on public.diary_appointments to authenticated;
grant update (staff_id, starts_at, ends_at, status, updated_at)
  on public.diary_appointments to authenticated;

comment on table public.diary_settings is
  'How a business books (T347, ADR-046): mode google (the default, also with no row) or own (our diary), the template it started from and its booking rules.';
comment on table public.diary_staff is
  'A person whose time can be booked in our diary (T347): name, active, and the Brain employee it stands for, if any. Never deleted: made inactive.';
comment on table public.diary_staff_services is
  'Which treatments (the Brain''s service ids) a person does (T347).';
comment on table public.diary_staff_hours is
  'A person''s weekly working hours, wall-clock in the business''s zone, 0 = Sunday (T347); a break is the space between two rows.';
comment on table public.diary_time_off is
  'Time a person, or everyone when staff_id is null, cannot be booked (T347). No reason is kept.';
comment on table public.diary_appointments is
  'An appointment in our diary (T347, ADR-046). Two booked ones of the same person never overlap (exclusion constraint). Never deleted: cancelled.';

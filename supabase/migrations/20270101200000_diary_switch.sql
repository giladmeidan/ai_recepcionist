-- T354 step 2 (ADR-046): what a salon's move to our own diary, and back to Google, must remember.
-- Additive: one nullable column on each of two diary tables and one new table. No existing column,
-- policy or grant is changed or removed. Owned by the module `diary` (`diary/switch.py`).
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

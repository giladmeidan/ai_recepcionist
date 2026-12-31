-- T351 (ADR-046): the draft of our diary that the setup offers, and the remembered "no".
-- Owned by the module `diary` (overview section 3). The draft is not the diary: nothing here
-- is bookable, and confirming writes staff, hours and rules through the diary's own services.
--
-- Decisions. Each is pinned by a test in `tests/integration/test_diary_draft.py` or the
-- tenant-isolation suite.
--
-- 1. ONE ROW A BUSINESS, or none. No row: the offer may be made. `declined` is the
--    remembered "no"; `open`, `confirmed` and `discarded` are a draft's life.
--
-- 2. THE ITEMS are one jsonb document that a Pydantic model checks on every write and read
--    (`diary/draft_models.py`). The database keeps it an object of at most 1 MiB, above what
--    50 people and 200 treatments can fill. It may hold the owner's own words (quotes from
--    notes and the cancellation policy); "no", discard and confirm clear every one.
--
-- 3. ONLY OWNER AND ADMINISTRATOR read or write it, as the routes say. No DELETE, and
--    nothing for `anon`, `service_role` or `aibos_job`. Nothing here is cluster-wide.

create table public.diary_drafts (
  business_id uuid primary key
    references public.businesses (id) on delete cascade,
  state text not null
    constraint diary_drafts_state_check check (
      state in ('declined', 'open', 'confirmed', 'discarded')),
  -- The booking template it starts from: a name in a data file.
  template text
    constraint diary_drafts_template_check check (template ~ '^[a-z][a-z0-9_]{0,39}$'),
  reading text not null default 'nothing'
    constraint diary_drafts_reading_check check (
      reading in ('done', 'nothing', 'failed', 'spend_limit')),
  items jsonb not null default '{}'
    constraint diary_drafts_items_check check (
      jsonb_typeof(items) = 'object' and octet_length(items::text) <= 1048576),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.diary_drafts enable row level security;
alter table public.diary_drafts force row level security;

create policy diary_drafts_select on public.diary_drafts
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy diary_drafts_insert on public.diary_drafts
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy diary_drafts_update on public.diary_drafts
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

grant select, insert on public.diary_drafts to authenticated;
grant update (state, template, reading, items, updated_at)
  on public.diary_drafts to authenticated;

comment on table public.diary_drafts is
  'The draft of our diary the setup offers (T351, ADR-046), one row a business: declined, open, confirmed or discarded, the template it starts from, and its items with their marks. Nothing here is bookable.';

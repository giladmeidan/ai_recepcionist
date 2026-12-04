-- T201 step 1: `proposals` (ADR-024, ADR-004, ADR-010) and the wider `source` of the seven
-- Brain tables. One row per suggestion, and one per Brain row an owner's save changed, so
-- the Brain can say where each fact came from and an owner's change can be undone.
--
-- Decisions (the brief's, and what they mean here). Each is pinned by a test in
-- `tests/integration/test_proposals.py` or the tenant-isolation suite.
--
-- 1. THE KEY STARTS WITH `business_id` (ADR-022 decision 2): `(business_id, id)`, so an
--    `id` held in another business answers nothing and no column grants are needed. `id`
--    has a server default. `entry_id` has NO foreign key: the Brain row it names may be
--    deleted, and the proposal then stays the record of it.
--
-- 2. SELECT, INSERT AND UPDATE to `authenticated`; no DELETE grant and no DELETE policy:
--    a proposal is the history of a fact and is never removed (only the cascade from
--    `businesses` removes it). Nothing for `anon`, `aibos_job` or the service role: a job
--    that writes suggestions gets its grant and policy in its own task's migration (T206,
--    ADR-020). UPDATE is table-wide, like the Brain tables'. LIMIT, said plainly: a CHECK
--    sees only the new row, never the old one, so a member's own SQL through the API's role
--    could rewrite `source`, `suggested` or `quote` of a row and stay inside every check.
--    Only our API runs SQL as the member, and the service never sets those columns on an
--    existing row; the audit events are the record.
--
-- 3. AN EXTRACTED FACT CANNOT TAKE THE OWNER'S PATH (brief decision 7c), by checks that
--    hold for every role and for UPDATE as well as INSERT:
--    - `owner` is only `approved` or `undone`; any other source is never `undone`
--    - any other source always has `suggested`; an owner's change never has one
--    - `approved` always names `decided_by`. The check accepts ANY uuid there (no foreign
--      key, nothing ties it to the caller), so it stops a job that has no user only
--      together with the grant. T206's `aibos_job` policy and column grant must themselves
--      require status `proposed`, a source that is not `owner`, and no `decided_by`,
--      `change_id`, `before` or `after` (and the `superseded` case, if a job needs it).
--      `status` defaults to `proposed` so that such a grant can leave it out.
--    - `change_id` is on an owner's row and only there, and always there.
--    `superseded` is the one decision a job may make (no user): its `decided_by` is free.
--    `created_by` and `decided_by` are written by the caller, like `updated_by` on the
--    Brain tables; `audit_events` is the record of who did what.
--
-- 4. NULL IS NEVER A WAY AROUND A CHECK. Every check below is written over columns that
--    are NOT NULL or over `is null` tests, so it is true or false, never unknown (a CHECK
--    whose result is NULL passes). The nullable columns (`suggested`, `before`, `after`,
--    `confidence`, the texts) pass a value check only when they are NULL, on purpose.
--
-- 5. EVERY CALLER-WRITTEN TEXT AND JSON IS BOUNDED ON THE STORED DATA ITSELF. The texts by
--    length and shape (trimmed, no blank), `suggested`, `before` and `after` as JSON
--    objects, not empty, of at most 32,768 bytes of text. The largest legal entry is preferences (2,600
--    characters in four texts), then a FAQ (2,300): with every character one that JSON
--    writes as six bytes (`\u001b`, which the Brain's checks allow) they are about 15,900
--    and 13,900 bytes with their keys, an `id` and a date, half of the bound. A test
--    builds the worst entry of every kind and keeps it. `kind` is the Brain's
--    `EntryKind`, written out here.
--
-- 6. `before` AND `after` ARE THE WHOLE ENTRY WITH ITS `source`, before and after the
--    change. NULL `before` means the change made a new row, NULL `after` that it deleted
--    one. Both are NULL until something was applied: `proposed`, `rejected` and
--    `superseded` never apply anything, so they hold neither. An approved or undone
--    owner's row has at least one of them (a save that changes nothing leaves no row,
--    and approving what the Brain already says records the entry as both). An approved
--    suggestion always has `after`: approving only sets fields, it never deletes a row.
--    An approved or undone row of a kind with ids has `entry_id`; the two one-row kinds
--    (`location`, `preferences`) never do.
--
-- 7. WHAT THE LATER TASKS DO IS ALLOWED: T203 may keep the words said (`quote`) on an
--    owner's row; T206 inserts as the job with no user; T209 moves `entry_id` and
--    `match_key` and marks `superseded`, by UPDATE. No check forbids any of it. `confidence`
--    is a hint and no rule reads it.
--
-- The seven Brain tables change in one way: their `source` check lists the three new
-- sources besides `owner` (ADR-022 decision 1 left this to T201). Existing rows are all
-- `owner` and stay as they are; the new constraint is checked against them while the
-- table is locked, which is short on tables of this size.
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement.

create table public.proposals (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  -- The Brain table the proposal is about (the Brain's `EntryKind`), and the row it was
  -- applied to. The two one-row kinds (`location`, `preferences`) have no row id.
  kind text not null
    constraint proposals_kind_check check (
      kind in ('location', 'hours', 'service', 'employee', 'policy', 'faq',
               'preferences')),
  entry_id uuid,
  status text not null default 'proposed'
    constraint proposals_status_check check (
      status in ('proposed', 'approved', 'rejected', 'superseded', 'undone')),
  source text not null
    constraint proposals_source_check check (
      source in ('owner', 'website', 'file', 'interview')),
  -- Only the fields suggested, never edited later; null on an owner's change.
  suggested jsonb
    constraint proposals_suggested_json_check check (
      jsonb_typeof(suggested) = 'object' and suggested <> '{}'::jsonb
      and octet_length(suggested::text) <= 32768),
  -- The whole entry with its `source` before and after the change (decision 6).
  before jsonb
    constraint proposals_before_json_check check (
      jsonb_typeof(before) = 'object' and before <> '{}'::jsonb
      and octet_length(before::text) <= 32768),
  after jsonb
    constraint proposals_after_json_check check (
      jsonb_typeof(after) = 'object' and after <> '{}'::jsonb
      and octet_length(after::text) <= 32768),
  -- Groups the rows of one owner save (a week, all policies); undo takes the group.
  change_id uuid,
  -- What a person and T209 compare: the entry's key, normalised by the service. The
  -- longest key is 300 characters, and normalising can lengthen text (NFC splits the
  -- pointed Hebrew presentation forms, lower-casing doubles some letters), so the bound
  -- is twice that; T209 has no migration to widen it.
  match_key text
    constraint proposals_match_key_check check (
      match_key ~ '^\S([^\r\n]*\S)?$' and char_length(match_key) <= 600),
  source_name text
    constraint proposals_source_name_check check (
      source_name ~ '^\S([^\r\n]*\S)?$' and char_length(source_name) <= 300),
  source_place text
    constraint proposals_source_place_check check (
      source_place ~ '^\S([^\r\n]*\S)?$' and char_length(source_place) <= 2000),
  quote text
    constraint proposals_quote_check check (
      quote ~ '^\S([\s\S]*\S)?$' and char_length(quote) <= 2000),
  -- The date of the source: the document's own date, or the day it was read (retro P8).
  -- `infinity` is refused: the driver cannot read it back.
  source_date date
    constraint proposals_source_date_check check (
      source_date between date '2000-01-01' and date '2100-12-31'),
  source_date_kind text
    constraint proposals_source_date_kind_check check (
      source_date_kind in ('document', 'read')),
  -- A hint, shown and never read by a rule.
  confidence text
    constraint proposals_confidence_check check (confidence in ('high', 'check')),
  created_by uuid default auth.uid(),
  -- `clock_timestamp()`, not `now()`: `now()` is the start of the transaction, before the
  -- Brain's write lock is taken, so two saves at once could be ordered the wrong way
  -- round and several changes of one transaction would tie. "The newest change" and
  -- "the last five" read this column. `infinity` is refused: the driver cannot read it.
  created_at timestamptz not null default clock_timestamp()
    constraint proposals_created_at_check check (isfinite(created_at)),
  decided_by uuid,
  -- NULL passes `isfinite`, on purpose; `proposals_decided_check` ties it to the status.
  decided_at timestamptz
    constraint proposals_decided_at_check check (isfinite(decided_at)),
  primary key (business_id, id),

  -- 7c: an extracted fact cannot take the owner's path.
  constraint proposals_owner_status_check check (
    source <> 'owner' or status in ('approved', 'undone')),
  constraint proposals_undone_owner_check check (
    status <> 'undone' or source = 'owner'),
  constraint proposals_owner_suggested_check check (
    (source = 'owner') = (suggested is null)),
  constraint proposals_approved_decider_check check (
    status <> 'approved' or decided_by is not null),
  constraint proposals_change_check check (
    (source = 'owner') = (change_id is not null)),

  -- Who and when. A proposed row is undecided. Every decision has its time. A person
  -- stands behind an approval, a rejection and an undo; only `superseded` may have been
  -- decided by a job, so its `decided_by` is free.
  constraint proposals_decided_check check (
    (status = 'proposed') = (decided_at is null)),
  constraint proposals_proposed_decider_check check (
    status <> 'proposed' or decided_by is null),
  constraint proposals_decider_check check (
    status not in ('rejected', 'undone') or decided_by is not null),

  -- Nothing is applied until it is approved (or undone, which keeps what it applied).
  constraint proposals_applied_check check (
    status in ('approved', 'undone') or (before is null and after is null)),
  -- What an applied row holds (decision 6): an owner's row has `before` or `after`; an
  -- approved suggestion has `after`.
  constraint proposals_applied_shape_check check (
    status not in ('approved', 'undone')
    or (source = 'owner' and (before is not null or after is not null))
    or (source <> 'owner' and after is not null)),
  -- The row it was applied to: every kind with ids has one, the one-row kinds none.
  constraint proposals_entry_check check (
    status not in ('approved', 'undone')
    or ((kind in ('location', 'preferences')) = (entry_id is null))),

  -- A date and its kind go together.
  constraint proposals_source_date_pair_check check (
    (source_date is null) = (source_date_kind is null))
);

-- The waiting suggestions of a business, and the open ones with a given key.
create index proposals_open_idx
  on public.proposals (business_id, kind, match_key)
  where status = 'proposed';
-- The rows of one owner save.
create index proposals_change_idx
  on public.proposals (business_id, change_id)
  where change_id is not null;
-- Where a Brain row came from.
create index proposals_entry_idx
  on public.proposals (business_id, kind, entry_id)
  where entry_id is not null;
-- The last changes the owner made.
create index proposals_owner_recent_idx
  on public.proposals (business_id, created_at desc, id)
  where source = 'owner';

alter table public.proposals enable row level security;
alter table public.proposals force row level security;

create policy proposals_select on public.proposals
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy proposals_insert on public.proposals
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy proposals_update on public.proposals
  for update to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  )
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

grant select, insert, update on public.proposals to authenticated;

comment on table public.proposals is
  'Suggested facts and the owner''s changes to the Brain (T201, ADR-024): where each fact came from, what it was and became, and who decided. Never deleted; the owner''s rows can be undone.';

-- The Brain's `source`: who stands behind a row's present values (T201 decision 1).
alter table public.business_locations
  drop constraint business_locations_source_check,
  add constraint business_locations_source_check
    check (source in ('owner', 'website', 'file', 'interview'));
alter table public.business_hours
  drop constraint business_hours_source_check,
  add constraint business_hours_source_check
    check (source in ('owner', 'website', 'file', 'interview'));
alter table public.services
  drop constraint services_source_check,
  add constraint services_source_check
    check (source in ('owner', 'website', 'file', 'interview'));
alter table public.employees
  drop constraint employees_source_check,
  add constraint employees_source_check
    check (source in ('owner', 'website', 'file', 'interview'));
alter table public.policies
  drop constraint policies_source_check,
  add constraint policies_source_check
    check (source in ('owner', 'website', 'file', 'interview'));
alter table public.faqs
  drop constraint faqs_source_check,
  add constraint faqs_source_check
    check (source in ('owner', 'website', 'file', 'interview'));
alter table public.preferences
  drop constraint preferences_source_check,
  add constraint preferences_source_check
    check (source in ('owner', 'website', 'file', 'interview'));

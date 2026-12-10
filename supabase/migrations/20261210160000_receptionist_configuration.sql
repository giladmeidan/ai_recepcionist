-- T301 step 1: the receptionist's typed configuration (BB-6, phase-3-plan section 5, ADR-030).
-- What she may do (take a message, hand off, capture a lead, book), whether she may suggest
-- another service, what happens outside opening hours, and the typed handoff rules. One row
-- per business, a Brain entry of its own kind (`configuration`): written only through the
-- owner's path (`proposals.owner`, with undo and audit), never suggested.
--
-- Decisions. Each is pinned by a test in `tests/integration/test_receptionist_configuration.py`
-- or the tenant-isolation suite.
--
-- 1. A TABLE OF ITS OWN, not columns on `preferences`: T211's suggestion approval and
--    `PUT /brain/preferences` replace the whole `preferences` row and would reset them.
--
-- 2. THE KEY IS `business_id` (one row), like `preferences`. The four standard policies, all
--    `to authenticated`, all the membership subquery of ADR-019. The role that may edit
--    (owner, administrator) is checked by the service. No column grants, no `anon`, no
--    `aibos_job` grant or policy: a job never reads or writes it.
--
-- 3. `take_message` IS A COLUMN THAT CAN ONLY BE TRUE: the fallback of every refusal and
--    failure (RC-5) is not switchable. The database refuses a row without it.
--
-- 4. `source` IS ONLY `owner`: a configuration is never a suggestion. Beyond this table,
--    `proposals` refuses a row of the kind `configuration` from any source but `owner`
--    (`proposals_configuration_owner_check`), and the job role's insert policy refuses the
--    kind outright, so no extracted fact reaches it (ADR-024 decision 7).
--
-- 5. THE HANDOFF RULES ARE A JSON ARRAY WITH THE LIST CLOSED BY CHECKS: at most 10 rules,
--    each exactly `condition` and `action`, from the closed lists (the list of conditions
--    is in Python and here), one rule per condition. Written with `jsonb_path_*` only
--    (immutable, no function of ours): a rule that misses a key, has a value of another
--    type, an extra key or an unknown code is refused, and so is the same condition twice.
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement.

create table public.receptionist_configuration (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  take_message boolean not null default true
    constraint receptionist_configuration_take_message_check check (take_message),
  handoff boolean not null default true,
  capture_lead boolean not null default false,
  book boolean not null default false,
  upselling boolean not null default false,
  outside_hours text not null default 'as_usual'
    constraint receptionist_configuration_outside_hours_check check (
      outside_hours in ('as_usual', 'message_only')),
  handoff_rules jsonb not null default
    '[{"condition":"asks_for_person","action":"hand_off"},{"condition":"complaint","action":"hand_off"}]'::jsonb
    constraint receptionist_configuration_handoff_rules_check check (
      jsonb_typeof(handoff_rules) = 'array'
      and jsonb_array_length(handoff_rules) <= 10
      -- every element is an object with exactly the two keys and codes of the lists
      and jsonb_array_length(jsonb_path_query_array(handoff_rules,
        '$[*] ? (@.type() == "object") ? (exists(@.condition) && exists(@.action))
           ? (@.condition == "asks_for_person" || @.condition == "complaint"
              || @.condition == "unknown_answer" || @.condition == "booking_failed")
           ? (@.action == "hand_off" || @.action == "take_message")
           ? (!exists(@.keyvalue() ? (@.key != "condition" && @.key != "action")))'
        )) = jsonb_array_length(handoff_rules)
      -- one rule per condition
      and jsonb_array_length(jsonb_path_query_array(handoff_rules,
        '$[*] ? (@.condition == "asks_for_person")')) <= 1
      and jsonb_array_length(jsonb_path_query_array(handoff_rules,
        '$[*] ? (@.condition == "complaint")')) <= 1
      and jsonb_array_length(jsonb_path_query_array(handoff_rules,
        '$[*] ? (@.condition == "unknown_answer")')) <= 1
      and jsonb_array_length(jsonb_path_query_array(handoff_rules,
        '$[*] ? (@.condition == "booking_failed")')) <= 1),
  source text not null default 'owner'
    constraint receptionist_configuration_source_check check (source = 'owner'),
  updated_by uuid default auth.uid(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id)
);

alter table public.receptionist_configuration enable row level security;
alter table public.receptionist_configuration force row level security;

create policy receptionist_configuration_select on public.receptionist_configuration
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy receptionist_configuration_insert on public.receptionist_configuration
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy receptionist_configuration_update on public.receptionist_configuration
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

create policy receptionist_configuration_delete on public.receptionist_configuration
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

grant select, insert, update, delete on public.receptionist_configuration to authenticated;

comment on table public.receptionist_configuration is
  'What the receptionist may do, upselling, outside-hours behaviour and typed handoff rules (T301, ADR-030). One row per business; no row means the defaults. Owner path only: never suggested.';

-- `proposals` learns the kind. The kind has no row id (one row per business), like
-- `location` and `preferences`, and only the owner's path ever writes it.
alter table public.proposals
  drop constraint proposals_kind_check,
  add constraint proposals_kind_check check (
    kind in ('location', 'hours', 'service', 'employee', 'policy', 'faq',
             'preferences', 'configuration'));
alter table public.proposals
  drop constraint proposals_entry_check,
  add constraint proposals_entry_check check (
    status not in ('approved', 'undone')
    or ((kind in ('location', 'preferences', 'configuration')) = (entry_id is null)));
alter table public.proposals
  add constraint proposals_configuration_owner_check check (
    kind <> 'configuration' or source = 'owner');

-- The job role may insert suggestions of a file or a website; never of this kind. The
-- table check above already makes it impossible for any role; the policy says it where
-- the job's rules are read (ADR-020, ADR-024 decision 7).
alter policy proposals_insert_job on public.proposals
  with check (
    business_id = (select private.job_business_id())
    and source in ('file', 'website')
    and kind <> 'configuration'
    and status = 'proposed'
    and created_by is null and decided_by is null
    and before is null and after is null
  );

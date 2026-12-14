-- T306 step 1: the owner's test scenarios before publishing (ADR-036). Two changes:
--   (1) `snapshots` may hold a DRAFT: a compiled Brain that was never published, kept only so
--       a simulation can pin it (D1);
--   (2) two tables, `simulation_runs` and `simulation_results` (D2).
-- The job role's (aibos_job) policies and grants are in the next file
-- (`..._simulation_job_policy.sql`), as T303's: the tests that build a database without
-- the job role's files leave that one out. This file names the job role here on purpose:
-- it needs `snapshots`, which those planted builds leave out, so they leave this one out
-- with it (`Planted` in tests/integration/test_job_role.py skips every file that names it).
--
-- Decisions. Each is pinned by a test in `tests/integration/test_simulation_tables.py` or the
-- tenant-isolation suite.
--
-- 1. A DRAFT IS A SNAPSHOT ROW WITH NO VERSION. Conversations pin a `snapshots` row (a foreign
--    key), so a simulated draft has to be one. `snapshots.version` becomes nullable; a row with
--    no version is a draft, one per `(business_id, content_hash)` (`snapshots_draft_hash_key`,
--    a partial unique index, so two simulations of one draft share a row and a retried POST
--    cannot store it twice). `(business_id, version)` stays unique (nulls never collide). Rows
--    stay immutable: SELECT and INSERT only, no trigger. A draft is never numbered, listed or
--    shown as a version (the readers filter `version is not null`); publishing it later inserts
--    a NEW row with the next number, as before, so a draft is never promoted.
--
-- 2. THE LIVE POINTER CAN NEVER NAME A DRAFT, IN THE DATABASE, WITH NO TRIGGER. `published_id`
--    is a generated column that equals `id` for a row with a version and is null for a draft;
--    `(business_id, published_id)` is unique, and the pointer's foreign key now references
--    THAT key instead of `(business_id, id)`. A draft's `published_id` is null, so no pointer
--    value matches it: the insert or update is a foreign-key violation (23503) for every role,
--    `postgres` included. The pointer's own columns are unchanged, so nothing that writes it
--    changes. Conversations keep the key on `(business_id, id)`: a chat may pin a draft.
--    `published_id` is never written (a generated column refuses a value) and never read by
--    code.
--
-- 3. TWO TABLES, BOTH APPEND-ONLY (SELECT and INSERT, no UPDATE or DELETE grant or policy, no
--    trigger). `simulation_runs` is keyed `(business_id, id)` (the id is the server's, a held
--    id reveals nothing): it names the pinned snapshot, the mode (`text` or `whatsapp`), how
--    many scenarios the generator made, the generator and the prompt versions, the run's
--    frozen clock and who started it. Whether a run is finished is DERIVED (its results equal
--    its `scenario_count`; stalled when unfinished and no result for 30 minutes): a run row
--    never changes. `simulation_results` is keyed `(business_id, run_id, scenario_key)`, so a
--    retried job writes nothing twice; `ordinal` is unique per run too.
--
-- 4. WHO WRITES WHAT. A run costs money (the playground's rule): an owner or an administrator
--    inserts a run, naming themselves in `started_by` (the policy); every member reads. Results
--    are the job's: `authenticated` may only SELECT them (a user can never forge a pass), the
--    job role inserts them (next file; T043's residual accepted by the owner, 2026-12-14).
--
-- 5. WHAT A RESULT HOLDS. `checks` is a bounded jsonb array of codes, entry ids, numbers and
--    times, never model or Brain text (a size check on the stored value; the writer's own
--    number is not the bound). `conversation_id` is null for a scenario that never started one
--    (the day's cap); `cost_usd` is the sum of the scenario's model calls.
--
-- Nothing here is cluster-wide. Nothing is granted to `anon`, `service_role` or `public`.

-- (1) and (2): drafts, and a pointer that cannot name one.
alter table public.snapshots alter column version drop not null;

alter table public.snapshots
  add column published_id uuid generated always as (
    case when version is not null then id end) stored;
alter table public.snapshots
  add constraint snapshots_published_id_key unique (business_id, published_id);

alter table public.active_snapshots drop constraint active_snapshots_snapshot_fkey;
alter table public.active_snapshots
  add constraint active_snapshots_snapshot_fkey
    foreign key (business_id, snapshot_id)
    references public.snapshots (business_id, published_id);

create unique index snapshots_draft_hash_key
  on public.snapshots (business_id, content_hash)
  where version is null;

comment on column public.snapshots.version is
  'The version number, or null for a draft (T306, ADR-036): a compiled Brain kept only so a simulation can pin it. A draft is never listed, numbered or made live.';
comment on column public.snapshots.published_id is
  'Equals id for a published row and null for a draft (generated). The live pointer references this key, so it can never name a draft (T306).';

-- (3), (4), (5): the runs and their results.
create table public.simulation_runs (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  snapshot_id uuid not null,
  mode text not null
    constraint simulation_runs_mode_check check (mode in ('text', 'whatsapp')),
  scenario_count integer not null
    constraint simulation_runs_scenario_count_check check (
      scenario_count between 1 and 200),
  generator_version text not null
    constraint simulation_runs_generator_version_check check (
      generator_version ~ '^[a-z0-9][a-z0-9._-]{0,63}$'),
  prompt_version text not null
    constraint simulation_runs_prompt_version_check check (
      prompt_version ~ '^[a-z0-9][a-z0-9._-]{0,63}$'),
  -- The run's frozen clock: every scenario of the run reads "now" from it.
  clock_at timestamptz not null,
  started_by uuid not null default auth.uid(),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint simulation_runs_snapshot_fkey
    foreign key (business_id, snapshot_id)
    references public.snapshots (business_id, id)
);

-- The latest run of a business, and the runs on one snapshot.
create index simulation_runs_created_idx
  on public.simulation_runs (business_id, created_at desc);
create index simulation_runs_snapshot_idx
  on public.simulation_runs (business_id, snapshot_id);

create table public.simulation_results (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  run_id uuid not null,
  -- A stable key of the generator ("service.<entry id>", "unknown", ...): a shape only.
  scenario_key text not null
    constraint simulation_results_scenario_key_check check (
      scenario_key ~ '^[a-z0-9][a-z0-9_.:-]{0,127}$'),
  ordinal integer not null
    constraint simulation_results_ordinal_check check (ordinal between 1 and 200),
  kind text not null
    constraint simulation_results_kind_check check (kind ~ '^[a-z][a-z0-9_]{0,31}$'),
  conversation_id uuid,
  passed boolean not null,
  -- Codes, entry ids, numbers and times only; the value's own size is bounded here.
  checks jsonb not null
    constraint simulation_results_checks_check check (
      jsonb_typeof(checks) = 'array' and octet_length(checks::text) <= 16384),
  cost_usd numeric(10, 6) not null default 0
    constraint simulation_results_cost_check check (cost_usd >= 0),
  created_at timestamptz not null default now(),
  primary key (business_id, run_id, scenario_key),
  constraint simulation_results_ordinal_key unique (business_id, run_id, ordinal),
  constraint simulation_results_run_fkey
    foreign key (business_id, run_id)
    references public.simulation_runs (business_id, id),
  constraint simulation_results_conversation_fkey
    foreign key (business_id, conversation_id)
    references public.conversations (business_id, id)
);

-- The day's cost (a rolling 24 hours over the business's results).
create index simulation_results_created_idx
  on public.simulation_results (business_id, created_at);

alter table public.simulation_runs enable row level security;
alter table public.simulation_runs force row level security;
alter table public.simulation_results enable row level security;
alter table public.simulation_results force row level security;

create policy simulation_runs_select on public.simulation_runs
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy simulation_runs_insert on public.simulation_runs
  for insert to authenticated
  with check (
    started_by = (select auth.uid())
    and business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy simulation_results_select on public.simulation_results
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

grant select, insert on public.simulation_runs to authenticated;
grant select on public.simulation_results to authenticated;

comment on table public.simulation_runs is
  'One simulation of a draft (T306, ADR-036): the pinned snapshot, mode, scenario count, generator and prompt versions, the frozen clock and who started it. Never changes; finished is derived from the results.';
comment on table public.simulation_results is
  'One scenario of a run (T306, ADR-036): pass or fail by code, the checks as codes and numbers, the conversation and the cost. Written by the job role only; one per (run, scenario key).';

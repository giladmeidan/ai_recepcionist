-- T453 (billing row B3, ADR-038): the usage ledger. One table, `usage_events`: every billable
-- thing a customer causes leaves one immutable row, written in the same transaction as the
-- event, so a statement (B5) can be computed from the ledger alone. The job role's policy and
-- grant are in the next file (`..._usage_events_job_policy.sql`), so a database built without
-- the job role's files can still apply this one.
--
-- Decisions. Each is pinned by a test in `tests/integration/test_billing_usage.py` or the
-- tenant-isolation suite.
--
-- 1. ONE ROW PER SOURCE. The primary key is `(business_id, metric, source_kind, source_id)`:
--    the metric (a catalog code, `billing/catalog.py`), what kind of thing caused it
--    (`channel_message`, `conversation_turn`, `booking`) and that thing's own unique id as text.
--    A retried job or a repeated webhook writes the same key again and the writer's
--    `on conflict do nothing` keeps the first. The key starts with `business_id` (ADR-022
--    decision 2), so a held id says nothing about another business.
--
-- 2. THE DATABASE'S CLOCK. `recorded_at` defaults to `now()` and is not a column anyone may
--    write, so a period's usage is the rows whose `recorded_at` falls in `[start, end)` and
--    a late or retried event never lands in a period that has closed.
--
-- 3. WHO READS AND WHO WRITES. Every member reads (membership shape, as the subscription).
--    No `authenticated` privilege writes: no INSERT, no UPDATE, no DELETE, and no policy for
--    any of them. Only the job principal inserts, five named columns (next file). Nobody
--    updates or deletes a row: the table is in the self-check's `APPEND_ONLY`, with no trigger
--    (rule T6). A correction is a later adjustment row (`billing_adjustments`, B4), never an
--    edit here. A business that is deleted takes its rows with it (`on delete cascade`).
--
-- 4. THE SHAPE IS BOUNDED. The metric has the shape of a catalog code and at most 64 characters;
--    that it names a catalog metric is checked in code (`billing/usage.py`), as a price id is.
--    The quantity is a whole number from 1 to 1,000,000; the source id is 1 to 128 characters
--    (a uuid, or `<conversation>:<turn>`, or a booking key). `recorded_at` must be finite
--    (the driver cannot read `infinity` back).
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement. Nothing is
-- granted to `anon`, `service_role` or `public`.

create table public.usage_events (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  metric text not null
    constraint usage_events_metric_check check (
      char_length(metric) <= 64
      and metric ~ '^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_-]*)+$'),
  quantity integer not null
    constraint usage_events_quantity_check check (quantity between 1 and 1000000),
  source_kind text not null
    constraint usage_events_source_kind_check check (source_kind ~ '^[a-z][a-z0-9_]{0,31}$'),
  source_id text not null
    constraint usage_events_source_id_check check (char_length(source_id) between 1 and 128),
  recorded_at timestamptz not null default now()
    constraint usage_events_recorded_at_check check (isfinite(recorded_at)),
  primary key (business_id, metric, source_kind, source_id)
);

-- A statement's read: one business, one period `[start, end)` by `recorded_at`.
create index usage_events_recorded_idx
  on public.usage_events (business_id, recorded_at);

alter table public.usage_events enable row level security;
alter table public.usage_events force row level security;

create policy usage_events_select on public.usage_events
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

grant select on public.usage_events to authenticated;

comment on table public.usage_events is
  'The usage ledger (T453, ADR-038): one immutable row per billable event, unique by (business, metric, source kind, source id), written in the transaction of the event. Members read; only the job principal inserts; nobody updates or deletes.';

-- T455 (billing rows B4b and B5, ADR-038 and ADR-040): adjustments, closed statements and the
-- lookup the period close is found by. Three tables, one column and one function. The job
-- role's policies and grants are in the next file (`..._billing_statements_job_policy.sql`),
-- so a database built without the job role's files can still apply this one.
--
-- Decisions. Each is pinned by a test in `tests/integration/test_billing_close.py` or the
-- tenant-isolation suite.
--
-- 1. MONEY IS READ BY AN OWNER OR AN ADMINISTRATOR ONLY (plan section 2 rule 8; the roles of
--    `billing_accounts`): the three tables are readable by those two roles and nobody else, in
--    the database as in the routes. No `authenticated` privilege writes any of them (no INSERT,
--    no UPDATE, no DELETE, no policy for any), so no user request writes a money amount.
--
-- 2. `billing_adjustments` is what an operator gives a business: a `credit` (an amount and its
--    currency) or a `percent` (basis points), with a reason of at most 200 characters, no
--    control character in it, and a source (`operator`, or `carry_forward` for the credit a
--    close could not use). APPEND-ONLY: there is no status column and no update. An adjustment
--    is PENDING until a statement lists its id in `adjustment_ids`; the close consumes every
--    pending one. A reversal is a later row, never an edit (BEFORE_PILOT). No target period per
--    row: that would race with the close.
--
-- 3. `billing_statements` is one closed period of one subscription, immutable. It pins what the
--    rating read (the period's number, days and instants; the catalog version; the usage per
--    metric inside and, for a trial, before the paid window; the trial's last day; the ids of
--    the adjustments consumed) and what it produced (net, VAT at its rate, gross, the credit
--    carried forward, the limits exceeded, the fingerprint of the lines and totals), so the
--    fingerprint can be recomputed from the stored inputs years later (`rating.rate`). One
--    statement per `(business, subscription, period number)`: the key that makes a second run
--    of a close write nothing. `gross = net + vat`, `period_days = end_day - first_day` are
--    checked here.
--
-- 4. `billing_statement_lines` are its lines, `position` 1.., each with its kind (`base`,
--    `proration`, `overage`, `trial_overage`, `adjustment`), its price id, the metric of an
--    overage, a quantity, an amount in minor units WITH ITS CURRENCY (an adjustment is
--    negative) and, for an adjustment, its reason. The shape of each kind is a check.
--
-- 5. `billing_subscriptions.next_close_at` is when the oldest unclosed period ends; null means
--    "due now" (a subscription nobody has looked at yet). It is set by the close, never by a
--    user. Only the period arithmetic of `billing/periods.py` computes it (rejected: periods
--    again in SQL).
--
-- 6. THE LOOKUP. `private.billing_due_businesses(max)` returns the ids of businesses with a
--    live (not canceled) subscription whose `next_close_at` is null or has passed, the oldest
--    first, at most `max` of them (1 to 1000, anything else is refused with 22023). It returns
--    BUSINESS IDS AND NOTHING ELSE, no status, no amount, no date. It is a SECURITY DEFINER
--    function because the worker has no business when it asks (ADR-032's shape, ADR-040), and
--    EXECUTE is granted to `aibos_api` only (the worker's login, as the webhook's lookup).
--    It follows `.claude/rules/database.md`: `search_path = ''`, every name qualified.
--
-- 7. KEYS START WITH `business_id` (ADR-022 decision 2). A date is refused when it is not finite.
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement. Nothing is
-- granted to `anon`, `service_role` or `public`.

alter table public.billing_subscriptions
  add column next_close_at timestamptz
    constraint billing_subscriptions_next_close_check check (isfinite(next_close_at));

create table public.billing_adjustments (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  kind text not null
    constraint billing_adjustments_kind_check check (kind in ('credit', 'percent')),
  amount_minor bigint
    constraint billing_adjustments_amount_check check (
      amount_minor between 1 and 1000000000000),
  currency char(3)
    constraint billing_adjustments_currency_check check (currency in ('ILS', 'USD', 'EUR')),
  basis_points integer
    constraint billing_adjustments_basis_points_check check (
      basis_points between 1 and 10000),
  reason text not null
    constraint billing_adjustments_reason_check check (
      char_length(reason) between 1 and 200
      and btrim(reason) <> ''
      and reason !~ '[[:cntrl:]]'),
  source text not null
    constraint billing_adjustments_source_check check (
      source in ('operator', 'carry_forward')),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  -- A credit has an amount and a currency and no percent; a percent only basis points.
  constraint billing_adjustments_shape_check check (
    (kind = 'credit' and amount_minor is not null and currency is not null
      and basis_points is null)
    or (kind = 'percent' and basis_points is not null and amount_minor is null
      and currency is null))
);

create table public.billing_statements (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  subscription_id uuid not null,
  period_number integer not null
    constraint billing_statements_period_number_check check (
      period_number between 0 and 100000),
  period_first_day date not null
    constraint billing_statements_first_day_check check (
      period_first_day between date '2000-01-01' and date '2200-01-01'),
  period_end_day date not null
    constraint billing_statements_end_day_check check (
      period_end_day between date '2000-01-01' and date '2200-01-01'),
  period_days integer not null
    constraint billing_statements_period_days_check check (period_days between 1 and 400),
  period_start timestamptz not null
    constraint billing_statements_period_start_check check (isfinite(period_start)),
  period_end timestamptz not null
    constraint billing_statements_period_end_check check (isfinite(period_end)),
  catalog_version integer not null
    constraint billing_statements_catalog_version_check check (catalog_version >= 1),
  currency char(3) not null
    constraint billing_statements_currency_check check (currency in ('ILS', 'USD', 'EUR')),
  net_minor bigint not null
    constraint billing_statements_net_check check (net_minor >= 0),
  vat_minor bigint not null
    constraint billing_statements_vat_check check (vat_minor >= 0),
  gross_minor bigint not null
    constraint billing_statements_gross_check check (gross_minor >= 0),
  vat_basis_points integer not null
    constraint billing_statements_vat_rate_check check (vat_basis_points between 0 and 10000),
  -- The credit that did not fit under the net: it became a pending adjustment of source
  -- `carry_forward`, which the next statement consumes.
  carry_forward_minor bigint not null
    constraint billing_statements_carry_check check (carry_forward_minor >= 0),
  limits_exceeded text[] not null default '{}',
  -- Units per metric: `usage` in the paid window of the period, `trial_usage` in the trial
  -- window (period 0 only). A trial's last day is `trial_end_day`, the first day billed.
  usage jsonb not null
    constraint billing_statements_usage_check check (
      jsonb_typeof(usage) = 'object' and octet_length(usage::text) <= 4096),
  trial_usage jsonb not null default '{}'::jsonb
    constraint billing_statements_trial_usage_check check (
      jsonb_typeof(trial_usage) = 'object' and octet_length(trial_usage::text) <= 4096),
  trial_end_day date
    constraint billing_statements_trial_end_check check (
      trial_end_day between date '2000-01-01' and date '2200-01-01'),
  -- The adjustments this statement consumed: every one pending when it closed.
  adjustment_ids uuid[] not null default '{}',
  fingerprint text not null
    constraint billing_statements_fingerprint_check check (fingerprint ~ '^[0-9a-f]{64}$'),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint billing_statements_subscription_fkey
    foreign key (business_id, subscription_id)
    references public.billing_subscriptions (business_id, id) on delete cascade,
  constraint billing_statements_gross_sum_check check (gross_minor = net_minor + vat_minor),
  constraint billing_statements_days_sum_check check (
    period_days = period_end_day - period_first_day),
  constraint billing_statements_instants_check check (period_end > period_start)
);

-- Decision 3: one statement per period of a subscription.
create unique index billing_statements_period_key
  on public.billing_statements (business_id, subscription_id, period_number);

create table public.billing_statement_lines (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  statement_id uuid not null,
  position integer not null
    constraint billing_statement_lines_position_check check (position between 1 and 200),
  kind text not null
    constraint billing_statement_lines_kind_check check (
      kind in ('base', 'proration', 'overage', 'trial_overage', 'adjustment')),
  price_id text
    constraint billing_statement_lines_price_id_check check (
      char_length(price_id) <= 80
      and price_id ~ '^(plan|addon)\.[a-z0-9-]+\.(monthly|yearly)\.[a-z]{3}\.v[0-9]+$'),
  metric text
    constraint billing_statement_lines_metric_check check (
      char_length(metric) <= 64
      and metric ~ '^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_-]*)+$'),
  quantity integer not null
    constraint billing_statement_lines_quantity_check check (
      quantity between 1 and 1000000000),
  amount_minor bigint not null,
  currency char(3) not null
    constraint billing_statement_lines_currency_check check (
      currency in ('ILS', 'USD', 'EUR')),
  reason text
    constraint billing_statement_lines_reason_check check (
      char_length(reason) between 1 and 200 and reason !~ '[[:cntrl:]]'),
  created_at timestamptz not null default now(),
  primary key (business_id, statement_id, position),
  constraint billing_statement_lines_statement_fkey
    foreign key (business_id, statement_id)
    references public.billing_statements (business_id, id) on delete cascade,
  -- The shape of each kind: a charge has a price (an overage also a metric) and no reason;
  -- an adjustment is negative, has a reason and neither a price nor a metric.
  constraint billing_statement_lines_shape_check check (
    (kind in ('base', 'proration') and price_id is not null and metric is null
      and amount_minor >= 0 and reason is null)
    or (kind in ('overage', 'trial_overage') and price_id is not null
      and metric is not null and amount_minor >= 0 and reason is null)
    or (kind = 'adjustment' and price_id is null and metric is null
      and amount_minor < 0 and reason is not null))
);

alter table public.billing_adjustments enable row level security;
alter table public.billing_adjustments force row level security;
alter table public.billing_statements enable row level security;
alter table public.billing_statements force row level security;
alter table public.billing_statement_lines enable row level security;
alter table public.billing_statement_lines force row level security;

-- Decision 1: owner and administrator read; nobody writes as a user.
create policy billing_adjustments_select on public.billing_adjustments
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy billing_statements_select on public.billing_statements
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy billing_statement_lines_select on public.billing_statement_lines
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );

grant select on public.billing_adjustments, public.billing_statements,
  public.billing_statement_lines to authenticated;

-- Decision 6: the close's one cross-business lookup. Business ids only.
create function private.billing_due_businesses(max pg_catalog.int4)
returns table (business_id pg_catalog.uuid)
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  if billing_due_businesses.max is null
     or billing_due_businesses.max < 1 or billing_due_businesses.max > 1000 then
    raise exception 'max must be between 1 and 1000' using errcode = '22023';
  end if;
  return query
    select s.business_id
    from public.billing_subscriptions s
    where s.status <> 'canceled'
      and (s.next_close_at is null or s.next_close_at <= pg_catalog.now())
    order by coalesce(s.next_close_at, s.created_at), s.business_id
    limit billing_due_businesses.max;
end
$$;

revoke all on function private.billing_due_businesses(pg_catalog.int4) from public;
grant execute on function private.billing_due_businesses(pg_catalog.int4) to aibos_api;

comment on table public.billing_adjustments is
  'What an operator gives a business, or a credit a close carried forward (T455, ADR-040): a credit or a percent, a reason, a source. Append-only; pending until a statement lists it. Owner and administrator read; only the job principal writes.';
comment on table public.billing_statements is
  'One closed billing period of a subscription (T455): its inputs, totals and fingerprint, immutable, one per period. Owner and administrator read; only the job principal writes.';
comment on table public.billing_statement_lines is
  'The lines of a closed statement (T455): kind, price, metric, quantity, amount with its currency. Owner and administrator read; only the job principal writes.';
comment on function private.billing_due_businesses(pg_catalog.int4) is
  'The period close''s one lookup (T455, ADR-040): the ids of businesses whose oldest unclosed period has ended, at most max (1 to 1000). Ids only. Executable by aibos_api only.';

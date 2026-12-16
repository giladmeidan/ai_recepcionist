-- T452 (billing row B2, ADR-038): a business's billing account and its subscription. Three
-- tables. The job role's policies and grants are in the next file
-- (`..._billing_job_policy.sql`), so a database built without the job role's files can still
-- apply this one. The catalog (what a price id means) is a checked-in file, not a table
-- (ADR-038 decision 6): a price id is stored here as text and checked in code.
--
-- Decisions. Each is pinned by a test in `tests/integration/test_billing_*.py` or the
-- tenant-isolation suite.
--
-- 1. `billing_accounts` is the buyer's legal details for a tax invoice: one row per business
--    (primary key `business_id`), every field null until the owner fills it. Only an owner or an
--    administrator reads or writes it, in the database too (the tax id and the address are not
--    for an operator or a viewer). Column grants, as the root's (T052): a user inserts the four
--    detail columns and `business_id` only, updates the four details and `updated_at` only; the
--    currency is the server's default (`ILS`) and changes by a later row, never by a form. No
--    DELETE.
--
-- 2. `billing_subscriptions` is the one live subscription of a business: a status that moves
--    along the state machine in `billing/subscriptions.py` (the database only keeps the status
--    inside its five values, and the dates and the status consistent), the cycle, the anchor
--    date (the local date its first period starts), the catalog version it was sold from, when
--    the trial ends and when it was canceled. ONE LIVE ROW PER BUSINESS: a partial unique index
--    on `business_id` where the status is not `canceled`; a canceled one stays as history.
--
-- 3. `billing_subscription_items` are the price ids on a subscription, with a quantity of at
--    least one and the local dates `[active_from, active_to)`; `active_to` null is open. An item
--    is closed with `active_to`, never deleted, so a period's price can be recomputed later.
--    One open item per price per subscription (partial unique index).
--
-- 4. WHO WRITES WHAT. Every member reads the subscription and its items (membership shape). No
--    `authenticated` privilege writes either: no member sets a status or a price (T452
--    criterion 2). Only the job principal does (next file), and a service function called by
--    an owner action will do so in a later row, as the job. The self-check pins all of it.
--
-- 5. KEYS START WITH `business_id` (ADR-022 decision 2): the subscription and its items are
--    keyed `(business_id, id)`, so a held id says nothing about another business. A date is
--    refused when it is not finite (`infinity` cannot be read back by the driver).
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement. Nothing is
-- granted to `anon`, `service_role` or `public`.

create table public.billing_accounts (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  legal_name text
    constraint billing_accounts_legal_name_check check (
      char_length(legal_name) between 1 and 200),
  -- ח.פ. or ע.מ.: eight or nine digits (a leading zero is part of it).
  tax_number text
    constraint billing_accounts_tax_number_check check (tax_number ~ '^[0-9]{8,9}$'),
  address text
    constraint billing_accounts_address_check check (
      char_length(address) between 1 and 300),
  billing_email text
    constraint billing_accounts_billing_email_check check (
      char_length(billing_email) between 3 and 320 and billing_email like '%_@_%'),
  currency char(3) not null default 'ILS'
    constraint billing_accounts_currency_check check (currency in ('ILS', 'USD', 'EUR')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id)
);

create table public.billing_subscriptions (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  status text not null default 'trialing'
    constraint billing_subscriptions_status_check check (
      status in ('trialing', 'active', 'past_due', 'suspended', 'canceled')),
  cycle text not null
    constraint billing_subscriptions_cycle_check check (cycle in ('monthly', 'yearly')),
  -- The local date the first period starts (`billing/periods.py`).
  anchor_date date not null
    constraint billing_subscriptions_anchor_check check (
      anchor_date between date '2000-01-01' and date '2200-01-01'),
  -- The version of `billing-catalog.v1.json` the prices were sold from.
  catalog_version integer not null
    constraint billing_subscriptions_catalog_version_check check (catalog_version >= 1),
  trial_ends_at timestamptz
    constraint billing_subscriptions_trial_ends_check check (isfinite(trial_ends_at)),
  canceled_at timestamptz
    constraint billing_subscriptions_canceled_at_check check (isfinite(canceled_at)),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, id),
  -- A trial has an end; a canceled subscription has a cancel time, and only it.
  constraint billing_subscriptions_trial_check check (
    status <> 'trialing' or trial_ends_at is not null),
  constraint billing_subscriptions_canceled_check check (
    (status = 'canceled') = (canceled_at is not null))
);

-- Decision 2: one live subscription per business.
create unique index billing_subscriptions_one_live
  on public.billing_subscriptions (business_id)
  where status <> 'canceled';

create table public.billing_subscription_items (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  subscription_id uuid not null,
  -- The shape of a catalog price id (`billing/catalog.py`); that it names a price is checked in
  -- code against the file.
  price_id text not null
    constraint billing_subscription_items_price_id_check check (
      char_length(price_id) <= 80
      and price_id ~ '^(plan|addon)\.[a-z0-9-]+\.(monthly|yearly)\.[a-z]{3}\.v[0-9]+$'),
  quantity integer not null default 1
    constraint billing_subscription_items_quantity_check check (quantity between 1 and 10000),
  active_from date not null
    constraint billing_subscription_items_from_check check (
      active_from between date '2000-01-01' and date '2200-01-01'),
  active_to date
    constraint billing_subscription_items_to_check check (
      active_to between date '2000-01-01' and date '2200-01-01'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint billing_subscription_items_subscription_fkey
    foreign key (business_id, subscription_id)
    references public.billing_subscriptions (business_id, id) on delete cascade,
  constraint billing_subscription_items_range_check check (
    active_to is null or active_to > active_from)
);

create unique index billing_subscription_items_one_open
  on public.billing_subscription_items (business_id, subscription_id, price_id)
  where active_to is null;

alter table public.billing_accounts enable row level security;
alter table public.billing_accounts force row level security;
alter table public.billing_subscriptions enable row level security;
alter table public.billing_subscriptions force row level security;
alter table public.billing_subscription_items enable row level security;
alter table public.billing_subscription_items force row level security;

-- Decision 1: the account, owner and administrator only; no DELETE.
create policy billing_accounts_select on public.billing_accounts
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy billing_accounts_insert on public.billing_accounts
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy billing_accounts_update on public.billing_accounts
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

-- Decision 4: every member reads the subscription and its items; nobody writes them here.
create policy billing_subscriptions_select on public.billing_subscriptions
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy billing_subscription_items_select on public.billing_subscription_items
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

grant select on public.billing_accounts to authenticated;
grant insert (business_id, legal_name, tax_number, address, billing_email)
  on public.billing_accounts to authenticated;
grant update (legal_name, tax_number, address, billing_email, updated_at)
  on public.billing_accounts to authenticated;
grant select on public.billing_subscriptions to authenticated;
grant select on public.billing_subscription_items to authenticated;

comment on table public.billing_accounts is
  'The buyer''s legal details for a tax invoice (T452, ADR-038): one row per business, every field null until the owner fills it. Owner and administrator only, to read and to write.';
comment on table public.billing_subscriptions is
  'A business''s subscription (T452): status along billing/subscriptions.py''s state machine, cycle, anchor date, catalog version, trial end. One live (not canceled) row per business. Members read; only the job principal writes.';
comment on table public.billing_subscription_items is
  'The catalog price ids on a subscription, with a quantity and the local dates they apply (T452). Closed with active_to, never deleted. Members read; only the job principal writes.';

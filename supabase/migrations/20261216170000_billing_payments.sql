-- T457 (billing row B6b, ADR-041): the card on file, the charges on a closed statement and the
-- column that says when a business is next due for collection. Two tables, one column and one
-- function. The job role's policies and grants are in the next file
-- (`..._billing_payments_job_policy.sql`), so a database built without the job role's files can
-- still apply this one.
--
-- Decisions. Each is pinned by a test in `tests/integration/test_billing_charges.py` or the
-- tenant-isolation suite.
--
-- 1. THE CARD (`billing_payment_methods`). One row is the card on file: the provider, the last
--    four digits and the expiry (what the owner sees), the status (`active`, or `replaced` when a
--    newer card took its place), and the provider's token SEALED by `core/credentials.py`
--    (ADR-033): `key_id`, a 12-byte `nonce` and the AES-256-GCM `ciphertext`, bound in code to
--    `<business>|<method id>|billing.card_token`, so a row copied to another business or method
--    does not open. Nothing derived from the token is stored. ONE ACTIVE CARD PER BUSINESS (a
--    partial unique index). Owner and administrator read the table (ciphertext opaque, as
--    `integration_credentials`); no `authenticated` privilege writes it, because the only way a
--    card is added in T457 is a local script standing in for the provider's hosted page.
--
-- 2. THE CHARGE (`billing_charges`). One row per attempt to charge one statement: attempt 1 to 10,
--    its idempotency key `<statement id>:<attempt>` (a check: the key can only be the one
--    the columns say, so no job can charge under another key), the card used, the amount and
--    currency, the status (`pending`, `succeeded`, `failed`, `unknown`), a reason (a stable code),
--    the provider's reference, the tax document number and the allocation number, when the next
--    try is due (`retry_at`), how many lookups of an unknown result were made and when the next
--    is due. THE ROW IS WRITTEN `pending` BEFORE THE PROVIDER IS CALLED, in a committed
--    transaction, and the result is written in another (ADR-030, ADR-031): a crash between the two
--    leaves a `pending` row that a lookup under the SAME key resolves; a second charge is never
--    made. A settled row (`succeeded`, `failed`) is final: the job's UPDATE policy reaches only a
--    `pending` or `unknown` row. A statement's payment state is read from its charges; the
--    statement itself never changes.
--
-- 3. KEYS START WITH `business_id` (ADR-022 decision 2): both tables are keyed `(business_id, id)`;
--    a charge is unique per `(business, statement, attempt)` and per `(business, key)`. A date is
--    refused when it is not finite.
--
-- 4. WHO READS, WHO WRITES. Owner and administrator read both tables (money is theirs alone, as
--    the statements). No `authenticated` privilege writes either: only the job principal does
--    (next file; ADR-020 decision 6, the owner's go of 2026-12-16).
--
-- 5. `billing_subscriptions.next_collect_at` is when the business is next due for collection: a
--    statement to charge, a retry, a lookup. Null means nothing is due. The close sets it for a
--    statement with an amount; the collection job sets it from what is left; a new card sets it
--    to now. Never by a user.
--
-- 6. THE LOOKUP. `private.billing_collect_due(max)` returns the ids of businesses with a live
--    (not canceled) subscription whose `next_collect_at` has passed, the oldest first, at most
--    `max` of them (1 to 1000, anything else is refused with 22023). BUSINESS IDS AND NOTHING
--    ELSE. A SECURITY DEFINER function, `search_path = ''`, EXECUTE for `aibos_api` only (the
--    worker's login), exactly as `private.billing_due_businesses` (ADR-040 decision 4).
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement. Nothing is
-- granted to `anon`, `service_role` or `public`.

alter table public.billing_subscriptions
  add column next_collect_at timestamptz
    constraint billing_subscriptions_next_collect_check check (isfinite(next_collect_at));

create table public.billing_payment_methods (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  provider text not null
    constraint billing_payment_methods_provider_check check (
      provider ~ '^[a-z][a-z0-9_-]{0,31}$'),
  key_id text not null
    constraint billing_payment_methods_key_id_check check (key_id ~ '^[A-Za-z0-9_-]{1,32}$'),
  nonce bytea not null
    constraint billing_payment_methods_nonce_check check (octet_length(nonce) = 12),
  -- The ciphertext with its 16-byte tag: at least one byte of token.
  ciphertext bytea not null
    constraint billing_payment_methods_ciphertext_check check (
      octet_length(ciphertext) between 17 and 4096),
  last_four char(4) not null
    constraint billing_payment_methods_last_four_check check (last_four ~ '^[0-9]{4}$'),
  expiry_month integer not null
    constraint billing_payment_methods_expiry_month_check check (expiry_month between 1 and 12),
  expiry_year integer not null
    constraint billing_payment_methods_expiry_year_check check (
      expiry_year between 2000 and 2200),
  status text not null default 'active'
    constraint billing_payment_methods_status_check check (status in ('active', 'replaced')),
  created_at timestamptz not null default now(),
  replaced_at timestamptz
    constraint billing_payment_methods_replaced_at_check check (isfinite(replaced_at)),
  primary key (business_id, id),
  constraint billing_payment_methods_replaced_check check (
    (status = 'replaced') = (replaced_at is not null))
);

-- Decision 1: one active card per business.
create unique index billing_payment_methods_one_active
  on public.billing_payment_methods (business_id)
  where status = 'active';

create table public.billing_charges (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  statement_id uuid not null,
  attempt integer not null
    constraint billing_charges_attempt_check check (attempt between 1 and 10),
  idempotency_key text not null
    constraint billing_charges_key_check check (
      idempotency_key = statement_id::text || ':' || attempt::text),
  -- Null for an attempt that never reached a card (none on file, or a control row).
  payment_method_id uuid,
  amount_minor bigint not null
    constraint billing_charges_amount_check check (amount_minor between 1 and 1000000000000),
  currency char(3) not null
    constraint billing_charges_currency_check check (currency in ('ILS', 'USD', 'EUR')),
  status text not null default 'pending'
    constraint billing_charges_status_check check (
      status in ('pending', 'succeeded', 'failed', 'unknown')),
  reason text
    constraint billing_charges_reason_check check (
      char_length(reason) <= 64 and reason ~ '^[a-z][a-z0-9_]*$'),
  provider_reference text
    constraint billing_charges_reference_check check (
      char_length(provider_reference) between 1 and 200 and provider_reference !~ '[[:cntrl:]]'),
  document_number text
    constraint billing_charges_document_check check (
      char_length(document_number) between 1 and 100 and document_number !~ '[[:cntrl:]]'),
  allocation_number text
    constraint billing_charges_allocation_check check (
      char_length(allocation_number) between 1 and 100 and allocation_number !~ '[[:cntrl:]]'),
  retry_at timestamptz
    constraint billing_charges_retry_at_check check (isfinite(retry_at)),
  lookups integer not null default 0
    constraint billing_charges_lookups_check check (lookups between 0 and 1000000),
  next_lookup_at timestamptz
    constraint billing_charges_next_lookup_check check (isfinite(next_lookup_at)),
  settled_at timestamptz
    constraint billing_charges_settled_at_check check (isfinite(settled_at)),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint billing_charges_statement_fkey
    foreign key (business_id, statement_id)
    references public.billing_statements (business_id, id) on delete cascade,
  -- The card's FK is NO ACTION, not cascade: a card a charge names is never deleted on its own (not
  -- RESTRICT: that is checked at once, and deleting a business cascades to both tables in no set order).
  constraint billing_charges_method_fkey
    foreign key (business_id, payment_method_id)
    references public.billing_payment_methods (business_id, id) on delete no action,
  -- The shape of each status. A paid row has what the provider gave and when; a failed one says
  -- why; one that is not settled holds no provider answer yet.
  constraint billing_charges_shape_check check (
    (status = 'succeeded' and provider_reference is not null and document_number is not null
      and settled_at is not null and reason is null)
    or (status = 'failed' and reason is not null and provider_reference is null
      and document_number is null)
    or (status in ('pending', 'unknown') and provider_reference is null
      and document_number is null and allocation_number is null and settled_at is null))
);

-- Decision 2: one row per attempt, and one per key.
create unique index billing_charges_attempt_key
  on public.billing_charges (business_id, statement_id, attempt);
create unique index billing_charges_idempotency_key
  on public.billing_charges (business_id, idempotency_key);

alter table public.billing_payment_methods enable row level security;
alter table public.billing_payment_methods force row level security;
alter table public.billing_charges enable row level security;
alter table public.billing_charges force row level security;

-- Decision 4: owner and administrator read; nobody writes as a user.
create policy billing_payment_methods_select on public.billing_payment_methods
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy billing_charges_select on public.billing_charges
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );

grant select on public.billing_payment_methods, public.billing_charges to authenticated;

-- Decision 6: the collection's one cross-business lookup. Business ids only.
create function private.billing_collect_due(max pg_catalog.int4)
returns table (business_id pg_catalog.uuid)
language plpgsql
stable
security definer
set search_path = ''
as $$
begin
  if billing_collect_due.max is null
     or billing_collect_due.max < 1 or billing_collect_due.max > 1000 then
    raise exception 'max must be between 1 and 1000' using errcode = '22023';
  end if;
  return query
    select s.business_id
    from public.billing_subscriptions s
    where s.status <> 'canceled'
      and s.next_collect_at is not null
      and s.next_collect_at <= pg_catalog.now()
    order by s.next_collect_at, s.business_id
    limit billing_collect_due.max;
end
$$;

revoke all on function private.billing_collect_due(pg_catalog.int4) from public;
grant execute on function private.billing_collect_due(pg_catalog.int4) to aibos_api;

comment on table public.billing_payment_methods is
  'The card on file (T457, ADR-041): provider, last four, expiry, and the provider token SEALED (ADR-033). One active per business. Owner and administrator read; only the job principal writes.';
comment on table public.billing_charges is
  'One attempt to charge a closed statement (T457, ADR-041): written pending before the provider is called, settled once, never changed after. Owner and administrator read; only the job principal writes.';
comment on function private.billing_collect_due(pg_catalog.int4) is
  'The collection''s one lookup (T457, ADR-041): the ids of businesses whose next_collect_at has passed, at most max (1 to 1000). Ids only. Executable by aibos_api only.';

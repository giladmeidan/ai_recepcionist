-- T303 step 2: a business's Google Calendar connection (ADR-033, ADR-034). Four tables:
-- `integrations` (the connection, no secret), `integration_credentials` (its sealed refresh
-- token), `integration_connect_attempts` (a pending OAuth connect) and `booking_claims` (a slot
-- held while a booking reaches a calendar that does not refuse overlaps; ADR-030's residual).
-- The job role's policies and grants are in the next file (`..._integrations_job_policy.sql`),
-- so a database built without the job role's files can still apply this one.
--
-- Decisions. Each is pinned by a test in `tests/integration/test_google_booking.py` or the
-- tenant-isolation suite.
--
-- 1. NO SECRET IN `integrations`. It holds the provider, the status (`connected`,
--    `needs_reconnect`), the granted scopes, the capabilities (what she can do with it), the
--    connected account's address (the owner's Q2), who connected it and when, and the last check
--    and its code. One connection per provider per business (`integrations_provider_key`).
--    Every member reads it (an operator or a viewer sees the card); only an owner or an
--    administrator writes it, in the database too.
--
-- 2. THE SECRET IS SEALED AND KEPT APART (ADR-033). `integration_credentials` holds a key id, a
--    12-byte nonce and the AES-256-GCM ciphertext with its tag, bound in code to the business,
--    the connection and the purpose; nothing derived from the secret. PostgREST exposes `public`,
--    so even the ciphertext is readable only by an owner or an administrator of the business
--    (and the job role, next file): a viewer or an operator cannot select it. Deleting the
--    connection deletes its secret (cascade).
--
-- 3. A CONNECT ATTEMPT (ADR-034 decision 3) is the SHA-256 of its random `state` (never the state
--    itself), the PKCE verifier sealed like a secret (purpose `google_calendar.pkce_verifier`, the
--    attempt's id standing for the connection), the user who started it, the return locale, an
--    expiry at most 10 minutes after it was made, and when it was used. One per provider per
--    business: a new start replaces the earlier one. Owner and administrator only, and a row
--    always names the caller as its user. The callback finds it by the state's hash in the
--    caller's own scope (an index on `state_hash`, not unique: a 256-bit value does not collide,
--    and a unique index that does not start with `business_id` could answer "taken").
--
-- 4. A BOOKING CLAIM (ADR-030 "Bad", the BEFORE_PILOT row of T301). Phase A of `create_booking`
--    inserts a claim for the slot's range before it reads free/busy again and calls the calendar;
--    phase C settles it. The database refuses a claim that overlaps a LIVE claim of the same
--    business with another booking key (exclusion constraint `booking_claims_no_overlap`, with
--    `btree_gist` for the equality on `business_id` and the inequality on `booking_key`, so a
--    retry of the same booking never collides with its own claim).
--    "Live" is a lease, `[created_at, lease_ends_at)`, written into the row, so the rule needs no
--    clock in the database: two claims collide only if their slots AND their leases overlap. A
--    lease is at most 60 seconds, the bound of `create_booking`'s calendar call
--    (`BOOKING_SECONDS` in `tools/booking.py`; a test pins the two together), and that is the
--    default: a claim older than the bound no longer blocks anyone, and nothing has to sweep it.
--    Settling is an UPDATE, never a DELETE: `released` (no event was made) also ends the lease
--    (`lease_ends_at = created_at` makes it empty, so it blocks nothing at once); `kept` (the
--    event was made) leaves the lease to run out, which covers the moment before Google's
--    free/busy shows the new event. Rows are never deleted by a user or the job; a clean-up of
--    old claims waits (BEFORE_PILOT).
--
-- 5. KEYS START WITH `business_id` (ADR-022 decision 2): `integrations`, the attempts and the
--    claims are keyed `(business_id, id)`, the credentials `(business_id, integration_id,
--    purpose)`. The API chooses an attempt's id before it seals the verifier (the id is part of
--    the binding).
--
-- 6. WHO WRITES WHAT (`authenticated`). The role check of owner or administrator is in the
--    policies (pinned in the self-check's `PINNED_POLICIES`): `integrations` insert, update and
--    delete (an insert names its caller as `connected_by`); all four on the credentials and the
--    attempts; insert and update of the claims. Every member reads the claims (no secret in
--    them), but only an owner or an administrator takes or settles one: they are the only
--    members whose playground turn books into a calendar that needs a claim (ADR-034 decision
--    11), and a viewer who could write claims could release a live one or plant enough to make
--    every booking `slot_taken` (T303 review S1). No DELETE. Column grants: an insert names
--    `business_id`, `booking_key`, `starts_at` and `ends_at` only (the id, `created_at` and the
--    lease come from their defaults, so nobody chooses a lease), and an update sets `outcome`,
--    `settled_at` and `lease_ends_at` only (settling; the slot and the key never move).
--
-- `btree_gist` is created in `extensions` (Supabase's place for extensions; its objects belong to
-- `supabase_admin`, so no function of ours appears). `create schema if not exists extensions`
-- only matters on the tests' throwaway database, which has no such schema.
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement. Nothing is
-- granted to `anon`, `service_role` or `public`.

create schema if not exists extensions;
create extension if not exists btree_gist with schema extensions;

create table public.integrations (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  -- The service names its providers (`google_calendar` today); the shape only, as
  -- `channel_connections.provider`.
  provider text not null
    constraint integrations_provider_check check (provider ~ '^[a-z][a-z0-9_]{0,63}$'),
  status text not null default 'connected'
    constraint integrations_status_check check (
      status in ('connected', 'needs_reconnect')),
  -- What Google's token answer granted, as it said it (granular consent may leave one out).
  scopes text[] not null
    constraint integrations_scopes_check check (
      cardinality(scopes) between 1 and 16
      and array_position(scopes, null) is null
      and char_length(array_to_string(scopes, ' ')) <= 2048),
  -- What she can do with it (IN-2, BB-7); cancel and move are not supported.
  capabilities text[] not null default '{}'
    constraint integrations_capabilities_check check (
      array_position(capabilities, null) is null
      and capabilities <@ array['check_availability', 'create_booking']::text[]),
  -- The connected Google account's address (the owner's Q2): shown on the card, never used to
  -- authorize anything.
  account_email text
    constraint integrations_account_email_check check (
      char_length(account_email) between 3 and 320),
  connected_by uuid not null default auth.uid(),
  connected_at timestamptz not null default now(),
  last_checked_at timestamptz,
  last_check_code text
    constraint integrations_last_check_code_check check (
      last_check_code ~ '^[a-z][a-z0-9_]{0,63}$'),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint integrations_provider_key unique (business_id, provider),
  constraint integrations_last_check_check check (
    (last_checked_at is null) = (last_check_code is null))
);

create table public.integration_credentials (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  integration_id uuid not null,
  -- A fixed name such as `google_calendar.refresh_token` (ADR-033 decision 3).
  purpose text not null
    constraint integration_credentials_purpose_check check (
      char_length(purpose) <= 64 and purpose ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'),
  key_id text not null
    constraint integration_credentials_key_id_check check (
      key_id ~ '^[A-Za-z0-9_-]{1,32}$'),
  nonce bytea not null
    constraint integration_credentials_nonce_check check (octet_length(nonce) = 12),
  -- The ciphertext with its 16-byte tag: at least one byte of secret.
  ciphertext bytea not null
    constraint integration_credentials_ciphertext_check check (
      octet_length(ciphertext) between 17 and 8192),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, integration_id, purpose),
  constraint integration_credentials_integration_fkey
    foreign key (business_id, integration_id)
    references public.integrations (business_id, id) on delete cascade
);

create table public.integration_connect_attempts (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  provider text not null
    constraint integration_connect_attempts_provider_check check (
      provider ~ '^[a-z][a-z0-9_]{0,63}$'),
  user_id uuid not null default auth.uid(),
  -- SHA-256 of the random `state`; the state itself is never stored.
  state_hash bytea not null
    constraint integration_connect_attempts_state_hash_check check (
      octet_length(state_hash) = 32),
  verifier_key_id text not null
    constraint integration_connect_attempts_key_id_check check (
      verifier_key_id ~ '^[A-Za-z0-9_-]{1,32}$'),
  verifier_nonce bytea not null
    constraint integration_connect_attempts_nonce_check check (
      octet_length(verifier_nonce) = 12),
  verifier_ciphertext bytea not null
    constraint integration_connect_attempts_ciphertext_check check (
      octet_length(verifier_ciphertext) between 17 and 1024),
  return_locale text not null
    constraint integration_connect_attempts_locale_check check (
      return_locale in ('he', 'en')),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  used_at timestamptz,
  primary key (business_id, id),
  constraint integration_connect_attempts_provider_key unique (business_id, provider),
  constraint integration_connect_attempts_expiry_check check (
    expires_at > created_at and expires_at <= created_at + interval '10 minutes'),
  constraint integration_connect_attempts_used_check check (
    used_at is null or used_at >= created_at)
);

create index integration_connect_attempts_state_idx
  on public.integration_connect_attempts (state_hash);

create table public.booking_claims (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  -- The booking key of `create_booking` (`bookings.booking_key`): a retry of the same booking
  -- does not collide with its own claim.
  booking_key text not null
    constraint booking_claims_booking_key_check check (
      char_length(booking_key) between 1 and 128),
  starts_at timestamptz not null,
  ends_at timestamptz not null,
  -- Decision 4: the lease runs from `created_at`, at most the 60 seconds of
  -- `BOOKING_SECONDS`.
  created_at timestamptz not null default now(),
  lease_ends_at timestamptz not null default now() + interval '60 seconds',
  outcome text
    constraint booking_claims_outcome_check check (outcome in ('kept', 'released')),
  settled_at timestamptz,
  primary key (business_id, id),
  constraint booking_claims_range_check check (
    ends_at > starts_at and ends_at - starts_at <= interval '24 hours'),
  constraint booking_claims_lease_check check (
    lease_ends_at >= created_at and lease_ends_at <= created_at + interval '60 seconds'),
  constraint booking_claims_settled_check check (
    (outcome is null) = (settled_at is null)),
  constraint booking_claims_no_overlap exclude using gist (
    business_id with =,
    tstzrange(starts_at, ends_at) with &&,
    tstzrange(created_at, lease_ends_at) with &&,
    booking_key with <>
  )
);

alter table public.integrations enable row level security;
alter table public.integrations force row level security;
alter table public.integration_credentials enable row level security;
alter table public.integration_credentials force row level security;
alter table public.integration_connect_attempts enable row level security;
alter table public.integration_connect_attempts force row level security;
alter table public.booking_claims enable row level security;
alter table public.booking_claims force row level security;

-- Decision 1: every member reads the connection; an owner or an administrator writes it.
create policy integrations_select on public.integrations
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy integrations_insert on public.integrations
  for insert to authenticated
  with check (
    connected_by = (select auth.uid())
    and business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy integrations_update on public.integrations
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
create policy integrations_delete on public.integrations
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );

-- Decision 2: the sealed secret, owner and administrator only, all four.
create policy integration_credentials_select on public.integration_credentials
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy integration_credentials_insert on public.integration_credentials
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy integration_credentials_update on public.integration_credentials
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
create policy integration_credentials_delete on public.integration_credentials
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );

-- Decision 3: the attempts, owner and administrator only; a row written names its writer.
create policy integration_connect_attempts_select on public.integration_connect_attempts
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy integration_connect_attempts_insert on public.integration_connect_attempts
  for insert to authenticated
  with check (
    user_id = (select auth.uid())
    and business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy integration_connect_attempts_update on public.integration_connect_attempts
  for update to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  )
  with check (
    user_id = (select auth.uid())
    and business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy integration_connect_attempts_delete on public.integration_connect_attempts
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );

-- Decision 4 and 6: every member reads the claims; an owner or an administrator takes and
-- settles one (no DELETE).
create policy booking_claims_select on public.booking_claims
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy booking_claims_insert on public.booking_claims
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy booking_claims_update on public.booking_claims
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

grant select, insert, update, delete on public.integrations to authenticated;
grant select, insert, update, delete on public.integration_credentials to authenticated;
grant select, insert, update, delete on public.integration_connect_attempts to authenticated;
grant select on public.booking_claims to authenticated;
grant insert (business_id, booking_key, starts_at, ends_at) on public.booking_claims
  to authenticated;
grant update (outcome, settled_at, lease_ends_at) on public.booking_claims to authenticated;

comment on table public.integrations is
  'A business''s connection to an external provider (T303, ADR-034): Google Calendar, its status, granted scopes, capabilities, the connected address, who connected it and the last check. No secret: the sealed token is in integration_credentials.';
comment on table public.integration_credentials is
  'A connection''s secret sealed with AES-256-GCM (T303, ADR-033): key id, nonce and ciphertext, bound in code to business, connection and purpose. Readable only by owner and administrator members and the job role.';
comment on table public.integration_connect_attempts is
  'A pending OAuth connect (T303, ADR-034 decision 3): the SHA-256 of its state, the sealed PKCE verifier, its user, return locale, expiry (at most 10 minutes) and use. One per provider per business; owner and administrator only.';
comment on table public.booking_claims is
  'A slot held while create_booking reaches a calendar that does not refuse overlaps (T303, ADR-030): an overlapping claim of the same business with another booking key is refused while both leases (at most 60 s) run. Settled by UPDATE (kept or released), never deleted.';

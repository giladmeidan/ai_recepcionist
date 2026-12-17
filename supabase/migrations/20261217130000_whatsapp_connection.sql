-- T318 step 2: connecting the owner's own WhatsApp number (ADR-031, ADR-032, ADR-033). The access
-- token is sealed in a table of its own; `channel_connections` gains what the card shows and the
-- health of the connection; who may write them moves from "any member, and the service checks the
-- role" (T315 decision 3) to the database. The job role's policy is in the next file
-- (`..._whatsapp_connection_job_policy.sql`), so a database built without the job role's files can
-- still apply this one.
--
-- Decisions. Each is pinned by the tenant-isolation suite and `tests/integration/test_channel_tables.py`.
--
-- 1. THE TOKEN IS SEALED AND KEPT APART (ADR-033), as `integration_credentials`: a key id, a
--    12-byte nonce and the AES-256-GCM ciphertext with its tag, bound in code to the business,
--    the connection and the purpose (`whatsapp.access_token`); nothing derived from the token (no
--    hash, no last four characters). `channel_credentials` is readable and writable by an owner or
--    an administrator of the business (the role is in the policy, every verb), by nobody else:
--    PostgREST exposes `public`, so a viewer or an operator must not get even the ciphertext. The
--    job role reads it (next file) and never writes it. It is deleted with its connection
--    (cascade) and by "ניתוק", which deletes the row and sets the connection `disabled`.
--
-- 2. WHAT THE CARD SHOWS AND THE CONNECTION'S HEALTH are four nullable columns of
--    `channel_connections`: the number as Meta shows it (`display_phone_number`), the verified
--    name, the time of the last check (`last_checked_at`) and its code (`last_check_code`: `ok`,
--    `token_refused`, `number_not_found`, `unreadable`; the service names them, the shape only
--    here, as `integrations.last_check_code`). Both or neither of the last two. `status` stays
--    `active` or `disabled`: whether a connection needs a new token is its last check, not a
--    status, so the webhook's lookup (`status = 'active'`) is unchanged.
--
-- 3. WHO WRITES `channel_connections`. Every member still reads. INSERT narrows from any member
--    to an owner or an administrator (the role in the policy, as `integrations`). UPDATE is new:
--    an owner or an administrator, and by column grant only `status`, the four columns of
--    decision 2 and `updated_at`; the provider, the account id and the business never move. No
--    DELETE: "ניתוק" is a status. T315's INSERT grant on the whole table stays (a connection
--    is made with its card columns in one statement).
--
-- 4. A REAL CONNECTION IS TOLD FROM THE SIMULATOR'S BY A COLUMN EVERY MEMBER AND THE JOB CAN
--    READ: `simulated`, generated and stored from the account id (`sim.` is the id the simulator
--    makes, `ensure_simulated_connection`; a Meta number id is digits), as T306's
--    `conversations.simulated`. Nobody writes it (a generated column refuses a value on insert,
--    and no UPDATE grant names it). The card, the publish gate, the worker's choice of adapter
--    and the simulator's own lookup all use this one column. A sealed token is no such sign: an
--    operator or a viewer cannot see `channel_credentials`, yet reads the card.
--
-- 5. ONE ACTIVE REAL CONNECTION PER BUSINESS, IN THE DATABASE: a partial unique index on
--    `(business_id)` where `status = 'active' and not simulated`. Two connects racing for a
--    second number cannot both win; the service maps the unique violation to its "second number"
--    refusal. A disconnected (`disabled`) row does not count, so connecting again works, and the
--    simulator's connection never counts, so both live side by side.
--
-- 6. UNCHANGED: `private.channel_connection_for_webhook`, the job role's (`aibos_job`) SELECT on
--    `channel_connections`, and every write grant of the job role (no write on a connection or
--    its token: a dead token is marked by the owner's check, not by the worker).
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement. Nothing is
-- granted to `anon`, `service_role` or `public`.

create table public.channel_credentials (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  connection_id uuid not null,
  -- A fixed name such as `whatsapp.access_token` (ADR-033 decision 3).
  purpose text not null
    constraint channel_credentials_purpose_check check (
      char_length(purpose) <= 64 and purpose ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'),
  key_id text not null
    constraint channel_credentials_key_id_check check (
      key_id ~ '^[A-Za-z0-9_-]{1,32}$'),
  nonce bytea not null
    constraint channel_credentials_nonce_check check (octet_length(nonce) = 12),
  -- The ciphertext with its 16-byte tag: at least one byte of secret.
  ciphertext bytea not null
    constraint channel_credentials_ciphertext_check check (
      octet_length(ciphertext) between 17 and 8192),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, connection_id, purpose),
  constraint channel_credentials_connection_fkey
    foreign key (business_id, connection_id)
    references public.channel_connections (business_id, id) on delete cascade
);

alter table public.channel_connections
  add column display_phone_number text
    constraint channel_connections_display_number_check check (
      char_length(display_phone_number) between 1 and 32),
  add column verified_name text
    constraint channel_connections_verified_name_check check (
      char_length(verified_name) between 1 and 256),
  add column last_checked_at timestamptz,
  add column last_check_code text
    constraint channel_connections_last_check_code_check check (
      last_check_code ~ '^[a-z][a-z0-9_]{0,63}$'),
  add column simulated boolean generated always as (provider_account_id like 'sim.%')
    stored,
  add constraint channel_connections_last_check_check check (
    (last_checked_at is null) = (last_check_code is null));

create unique index channel_connections_one_active_real_key
  on public.channel_connections (business_id)
  where status = 'active' and not simulated;

-- A disconnected number is nobody's: the global unique index of T315 (a provider's account id
-- resolves to one business) now holds only among ACTIVE connections, so another business can
-- connect a number its owner disconnected (the connect needs Meta's proof for that number
-- anyway). The webhook's lookup (private.channel_connection_for_webhook) already answers only
-- `active` rows, so it still finds at most one business for an account id and is not changed.
drop index public.channel_connections_provider_account_key;
create unique index channel_connections_provider_account_key
  on public.channel_connections (provider, provider_account_id)
  where status = 'active';

alter table public.channel_credentials enable row level security;
alter table public.channel_credentials force row level security;

-- Decision 3: the insert of a connection narrows to an owner or an administrator.
drop policy channel_connections_insert on public.channel_connections;
create policy channel_connections_insert on public.channel_connections
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy channel_connections_update on public.channel_connections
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

-- Decision 1: the sealed token, owner and administrator only, all four.
create policy channel_credentials_select on public.channel_credentials
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy channel_credentials_insert on public.channel_credentials
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy channel_credentials_update on public.channel_credentials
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
create policy channel_credentials_delete on public.channel_credentials
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );

grant update (
  status, display_phone_number, verified_name, last_checked_at, last_check_code, updated_at
) on public.channel_connections to authenticated;
grant select, insert, update, delete on public.channel_credentials to authenticated;

comment on table public.channel_credentials is
  'A channel connection''s secret sealed with AES-256-GCM (T318, ADR-033): key id, nonce and ciphertext, bound in code to business, connection and purpose (whatsapp.access_token). Readable only by owner and administrator members and the job role; deleted with its connection.';
comment on column public.channel_connections.display_phone_number is
  'The number as Meta shows it, read with the token at connect and at each check (T318). Shown on the card; never used to route.';
comment on column public.channel_connections.simulated is
  'True for the simulator''s connection (account id sim.<business>), false for a real number (T318). Generated: nobody writes it. The one sign of a real connection every member and the job can read.';
comment on column public.channel_connections.last_check_code is
  'The result of the last "בדיקת חיבור" (T318): ok, token_refused, number_not_found or unreadable. A connection whose last check is not ok needs reconnecting; status stays active.';

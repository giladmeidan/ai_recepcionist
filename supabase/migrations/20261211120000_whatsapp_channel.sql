-- T315 step 2: the WhatsApp channel's tables (ADR-021, ADR-031, ADR-032): `channel_connections`,
-- `channel_messages`, `contacts`, `contact_identities`, `conversations.contact_id` and the
-- channel `whatsapp`, the job role's writes for the webhook and the worker (the owner's Q1,
-- 2026-12-11), and the one lookup the webhook runs before it knows a business.
--
-- Decisions. Each is pinned by a test in `tests/integration/test_channel_tables.py` or the
-- tenant-isolation suite.
--
-- 1. NO CREDENTIAL COLUMN. A connection is the provider's account id (the WhatsApp
--    `phone_number_id`) and a status. The access token comes with T318 under the scheme T303
--    sets; the app secret and the verify token are settings, never rows (ADR-031 decision 2).
--
-- 2. THE PROVIDER ACCOUNT ID IS UNIQUE PER PROVIDER, ACROSS BUSINESSES, because the webhook
--    resolves it to one business. It is the one unique index of a tenant table that does not
--    start with `business_id` (self-check T3b pins it by name). Residual: a member who
--    inserts a connection with an id that another business holds learns it is taken. The id
--    is the provider's own number id, not a secret.
--
-- 3. WHO WRITES WHAT. `authenticated` reads all four tables and inserts `channel_connections`
--    only (as every table here, the policy checks membership; the service checks that the
--    member is an owner or an administrator, ADR-019). Messages, contacts and identities are
--    written by the webhook and the worker as `aibos_job` (ADR-032): a user has no INSERT
--    grant on them.
--
-- 4. THE JOB ROLE'S GRANTS (ADR-032 decision 3, the owner's Q1 and his two follow-ups):
--    INSERT on ten tables, SELECT on those and on `snapshots`, `active_snapshots`,
--    `channel_connections` and `llm_calls`, UPDATE of four columns of `channel_messages` (the
--    provider's id of a sent message, and the delivery status, its time and its error code)
--    and of two columns of `contacts` (the phone and whether WhatsApp said it): so a phone
--    learnt later stays on the same contact. No DELETE, no UPDATE of anything else, no grant to
--    `aibos_api` on any table. Every job policy is the one shape of ADR-020 decision 2.
--    Residual until T043: code on an `aibos_api` connection can switch to the job role and
--    write these rows for any business.
--
-- 5. `conversations.started_by` DEFAULTS TO `auth.uid()`, which the job role cannot run (no
--    USAGE on schema `auth`); its default is now the same text spelled with `pg_catalog`
--    names, as `audit_events.actor_user_id` got in T206. A job's row has no one behind it.
--
-- 6. A MESSAGE IS STORED ONCE. `(business_id, provider_message_id)` is unique, and so is an
--    outbound part: `(business_id, conversation_id, turn, part)`. The outbound row is written
--    before the send (ADR-031 decision 4); it has no provider id until the provider answers.
--    An INBOUND row also holds what the customer wrote (`body`, and for a tap the id of the
--    button or row, `reply_id`): the webhook stores it once, before any conversation or turn
--    exists, and the worker's turn reads it (T315 step 3; step 2 had left the text out and
--    nothing else could carry it from the webhook to the turn). The turn copies it into
--    `conversation_events`; nothing here is ever updated. An OUTBOUND row holds no text: her
--    words are in `conversation_events`.
--
-- 7. THE LOOKUP. `private.channel_connection_for_webhook(provider, account_id)` returns the
--    business and connection ids of an ACTIVE connection and nothing else. SECURITY DEFINER,
--    `search_path = ''`, every name qualified, executable by `aibos_api` only (the webhook
--    runs it before any business is known), which needs USAGE on schema `private`: that is
--    the only grant on a schema this file makes.
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement. Nothing
-- is granted to `anon`, `service_role` or `public`.

create table public.channel_connections (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  channel text not null
    constraint channel_connections_channel_check check (channel in ('whatsapp')),
  provider text not null
    constraint channel_connections_provider_check check (
      provider ~ '^[a-z][a-z0-9_]{0,63}$'),
  provider_account_id text not null
    constraint channel_connections_account_check check (
      provider_account_id ~ '^[A-Za-z0-9_.:-]{1,128}$'),
  status text not null default 'active'
    constraint channel_connections_status_check check (
      status in ('active', 'disabled')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id, id)
);

create unique index channel_connections_provider_account_key
  on public.channel_connections (provider, provider_account_id);

create table public.contacts (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  phone text
    constraint contacts_phone_check check (phone ~ '^\+[1-9][0-9]{6,14}$'),
  -- True only when WhatsApp itself sent the number (ADR-031 decision 3).
  phone_verified boolean not null default false
    constraint contacts_phone_verified_check check (
      not phone_verified or phone is not null),
  created_at timestamptz not null default now(),
  primary key (business_id, id)
);

create table public.contact_identities (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  channel text not null
    constraint contact_identities_channel_check check (channel in ('whatsapp')),
  provider_user_id text not null
    constraint contact_identities_user_id_check check (
      char_length(provider_user_id) between 1 and 128),
  contact_id uuid not null,
  created_at timestamptz not null default now(),
  primary key (business_id, channel, provider_user_id),
  constraint contact_identities_contact_fkey
    foreign key (business_id, contact_id)
    references public.contacts (business_id, id)
);

create index contact_identities_contact_idx
  on public.contact_identities (business_id, contact_id);

-- A conversation may belong to a contact (WhatsApp); the playground's has none.
alter table public.conversations drop constraint conversations_channel_check;
alter table public.conversations
  add constraint conversations_channel_check check (
    channel in ('playground', 'simulation', 'whatsapp'));
alter table public.conversations add column contact_id uuid;
alter table public.conversations
  add constraint conversations_contact_fkey
  foreign key (business_id, contact_id)
  references public.contacts (business_id, id);
alter table public.conversations
  add constraint conversations_contact_channel_check check (
    contact_id is null or channel = 'whatsapp');
create index conversations_contact_idx
  on public.conversations (business_id, contact_id, created_at);
-- Decision 5: `auth.uid()` written out with `pg_catalog` names only (the same text as
-- `audit_events.actor_user_id`).
alter table public.conversations alter column started_by set default (
  coalesce(
    nullif(pg_catalog.current_setting('request.jwt.claim.sub', true), ''),
    (nullif(pg_catalog.current_setting('request.jwt.claims', true), '')
       ::pg_catalog.jsonb ->> 'sub')
  )::pg_catalog.uuid
);

create table public.channel_messages (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  connection_id uuid not null,
  contact_id uuid not null,
  conversation_id uuid,
  direction text not null
    constraint channel_messages_direction_check check (
      direction in ('inbound', 'outbound')),
  -- The provider's id: always on an inbound message; on an outbound one once it answered.
  provider_message_id text
    constraint channel_messages_provider_id_check check (
      char_length(provider_message_id) between 1 and 256),
  -- What it is: `text`, `audio`, `image`, `reaction`, `unsupported`; `buttons`, `list`.
  kind text not null
    constraint channel_messages_kind_check check (kind ~ '^[a-z][a-z0-9_]{0,31}$'),
  -- Inbound only: how the webhook classified it (`turn`, `fixed_reply`, `ignored`).
  handled_as text
    constraint channel_messages_handled_as_check check (
      handled_as ~ '^[a-z][a-z0-9_]{0,63}$'),
  -- Inbound only: the text the customer wrote, or a tap's title (null for voice, image,
  -- reaction). Never logged. At most the provider's own text limit.
  body text
    constraint channel_messages_body_check check (char_length(body) between 1 and 4096),
  -- Inbound only, a tap on a button or a list row: the id we gave it (null otherwise).
  reply_id text
    constraint channel_messages_reply_id_check check (
      char_length(reply_id) between 1 and 256),
  -- Inbound: the provider's timestamp. Outbound: null.
  provider_timestamp timestamptz,
  received_at timestamptz not null default now(),
  -- Outbound only: the turn and the part of the reply this row is.
  turn integer
    constraint channel_messages_turn_check check (turn between 1 and 1000),
  part integer
    constraint channel_messages_part_check check (part between 1 and 20),
  -- Outbound only. `pending` before the call; `sent` after a 2xx; `unknown` after an
  -- outcome that may have reached the provider (never resent); `failed` after a refusal;
  -- then what the provider's statuses say, forward only (`delivered`, `read`).
  delivery_status text
    constraint channel_messages_delivery_status_check check (
      delivery_status in (
        'pending', 'sent', 'unknown', 'failed', 'delivered', 'read')),
  delivery_status_at timestamptz,
  delivery_error_code text
    constraint channel_messages_delivery_error_check check (
      char_length(delivery_error_code) between 1 and 64),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint channel_messages_connection_fkey
    foreign key (business_id, connection_id)
    references public.channel_connections (business_id, id),
  constraint channel_messages_contact_fkey
    foreign key (business_id, contact_id)
    references public.contacts (business_id, id),
  constraint channel_messages_conversation_fkey
    foreign key (business_id, conversation_id)
    references public.conversations (business_id, id),
  constraint channel_messages_shape_check check (
    (direction = 'inbound'
      and provider_message_id is not null and provider_timestamp is not null
      and turn is null and part is null and delivery_status is null
      and delivery_status_at is null and delivery_error_code is null)
    or (direction = 'outbound'
      and conversation_id is not null and turn is not null and part is not null
      and delivery_status is not null and provider_timestamp is null
      and handled_as is null and body is null and reply_id is null))
);

-- Decision 6: stored once by the provider's id, and an outbound part once.
create unique index channel_messages_provider_id_key
  on public.channel_messages (business_id, provider_message_id)
  where provider_message_id is not null;
create unique index channel_messages_outbound_part_key
  on public.channel_messages (business_id, conversation_id, turn, part)
  where direction = 'outbound';
create index channel_messages_contact_idx
  on public.channel_messages (business_id, contact_id, received_at);
create index channel_messages_conversation_idx
  on public.channel_messages (business_id, conversation_id);

alter table public.channel_connections enable row level security;
alter table public.channel_connections force row level security;
alter table public.contacts enable row level security;
alter table public.contacts force row level security;
alter table public.contact_identities enable row level security;
alter table public.contact_identities force row level security;
alter table public.channel_messages enable row level security;
alter table public.channel_messages force row level security;

create policy channel_connections_select on public.channel_connections
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy channel_connections_insert on public.channel_connections
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy contacts_select on public.contacts
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy contact_identities_select on public.contact_identities
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy channel_messages_select on public.channel_messages
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

grant select, insert on public.channel_connections to authenticated;
grant select on public.contacts to authenticated;
grant select on public.contact_identities to authenticated;
grant select on public.channel_messages to authenticated;

-- Decision 4: the job role. One policy shape, ADR-020 decision 2.
create policy channel_connections_select_job on public.channel_connections
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy contacts_select_job on public.contacts
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy contacts_insert_job on public.contacts
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));
create policy contacts_update_job on public.contacts
  for update to aibos_job
  using (business_id = (select private.job_business_id()))
  with check (business_id = (select private.job_business_id()));
create policy contact_identities_select_job on public.contact_identities
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy contact_identities_insert_job on public.contact_identities
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));
create policy channel_messages_select_job on public.channel_messages
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy channel_messages_insert_job on public.channel_messages
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));
create policy channel_messages_update_job on public.channel_messages
  for update to aibos_job
  using (business_id = (select private.job_business_id()))
  with check (business_id = (select private.job_business_id()));

create policy conversations_select_job on public.conversations
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy conversations_insert_job on public.conversations
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));
create policy conversation_events_select_job on public.conversation_events
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy conversation_events_insert_job on public.conversation_events
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));
create policy tool_invocations_select_job on public.tool_invocations
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy tool_invocations_insert_job on public.tool_invocations
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));
create policy messages_taken_select_job on public.messages_taken
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy messages_taken_insert_job on public.messages_taken
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));
create policy handoffs_select_job on public.handoffs
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy handoffs_insert_job on public.handoffs
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));
create policy bookings_select_job on public.bookings
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy bookings_insert_job on public.bookings
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));
create policy leads_select_job on public.leads
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy leads_insert_job on public.leads
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));

create policy snapshots_select_job on public.snapshots
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy active_snapshots_select_job on public.active_snapshots
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy llm_calls_select_job on public.llm_calls
  for select to aibos_job
  using (business_id = (select private.job_business_id()));

grant insert on
  public.channel_messages, public.contacts, public.contact_identities,
  public.conversations, public.conversation_events, public.tool_invocations,
  public.messages_taken, public.handoffs, public.bookings, public.leads
  to aibos_job;
grant select on
  public.channel_messages, public.contacts, public.contact_identities,
  public.conversations, public.conversation_events, public.tool_invocations,
  public.messages_taken, public.handoffs, public.bookings, public.leads,
  public.snapshots, public.active_snapshots, public.channel_connections,
  public.llm_calls
  to aibos_job;
grant update (provider_message_id, delivery_status, delivery_status_at, delivery_error_code)
  on public.channel_messages to aibos_job;
grant update (phone, phone_verified) on public.contacts to aibos_job;

-- Review fix S1: the same EXECUTE the job role already holds on `aibos_enqueue_v1`
-- (`job_principal.sql` section 3), on the delayed, deduplicated variant the quiet gap uses
-- (`..._procrastinate_enqueue_once.sql`). Nothing else is added to the job role.
grant execute on function procrastinate.aibos_enqueue_v2(
  text, jsonb, text, double precision) to aibos_job;

-- Decision 7: the webhook's lookup. It returns an active connection's business and connection
-- ids and nothing else.
create function private.channel_connection_for_webhook(
  provider pg_catalog.text, account_id pg_catalog.text
)
returns table (business_id pg_catalog.uuid, connection_id pg_catalog.uuid)
language sql
stable
security definer
set search_path = ''
as $$
  select c.business_id, c.id
  from public.channel_connections c
  where c.provider = channel_connection_for_webhook.provider
    and c.provider_account_id = channel_connection_for_webhook.account_id
    and c.status = 'active'
  limit 1
$$;

revoke all on function private.channel_connection_for_webhook(
  pg_catalog.text, pg_catalog.text) from public;
grant usage on schema private to aibos_api;
grant execute on function private.channel_connection_for_webhook(
  pg_catalog.text, pg_catalog.text) to aibos_api;

comment on table public.channel_connections is
  'A business''s account at a messaging provider (T315, ADR-031): the WhatsApp phone_number_id and a status. No credential column: the token comes with T318.';
comment on table public.contacts is
  'One customer of one business (T315, ADR-021 decision 5): an optional E.164 phone, verified only when WhatsApp sent it. Written by the webhook and the worker.';
comment on table public.contact_identities is
  'A contact''s id at a channel (T315): the WhatsApp BSUID, unique per business. Written by the webhook.';
comment on table public.channel_messages is
  'What crossed the channel (T315, ADR-031): the provider''s message id, direction, kind, time and, for what she sent, the turn, the part and the delivery status. An inbound row holds what the customer wrote until the turn copies it into conversation_events; an outbound row holds no text.';
comment on function private.channel_connection_for_webhook(pg_catalog.text, pg_catalog.text) is
  'The webhook''s one lookup (T315, ADR-032): the business and connection ids of an active connection, nothing else. Executable by aibos_api only.';

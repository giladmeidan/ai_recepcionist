-- T105 step 1: the receptionist's conversation tables (ADR-023) and the tool tables the
-- receptionist's tools write: `conversations`, `conversation_events`, `tool_invocations`,
-- `messages_taken` and `handoffs`, plus the foreign key `llm_calls` was missing (T104 N3).
-- One migration, so the isolation work and the matrix see all five at once.
--
-- Decisions (the brief's, and what they mean here). Each is pinned by a test in
-- `tests/integration/test_receptionist_tables.py` or the tenant-isolation suite.
--
-- 1. ALL FIVE ARE APPEND-ONLY BY MISSING PRIVILEGE, like `snapshots` (ADR-022, no trigger,
--    rule T6). `authenticated` holds SELECT and INSERT and nothing else: no UPDATE, DELETE
--    or TRUNCATE grant, no such policy. A turn is a log of events, never an edited row:
--    "running" is a customer message with no ending after it, "closed as interrupted" is
--    one more row. Nothing is granted to `anon`, `service_role` or `aibos_job`.
--
-- 2. ANY MEMBER MAY READ AND WRITE, a viewer included (the brief's question 1, built as
--    recommended): the policies check membership only (ADR-019), the service checks roles.
--
-- 3. KEYS START WITH `business_id` (ADR-022 decision 2). `conversations`, `tool_invocations`,
--    `messages_taken` and `handoffs` are keyed `(business_id, id)`, so an id that exists in
--    another business answers nothing and no column grants are needed. `conversation_events`
--    is keyed `(business_id, conversation_id, seq)`.
--
-- 4. NOTHING CAN LEAVE ITS BUSINESS. Every foreign key to `conversations` and the
--    conversation's pinned snapshot carries `business_id`, so a row naming another
--    business's conversation or snapshot is refused for every role, `postgres` included.
--    The same key is added to `llm_calls`; a call with no conversation (null) is allowed.
--
-- 5. THE KEYS ARE THE LOCK. One `customer_message` per turn, one ending (`reply` or
--    `turn_failed`) per turn and one `message_key` per conversation are unique indexes. The
--    service also takes a per-conversation advisory lock around each event write (ADR-023),
--    so these indexes are the backstop and a late writer that gets past the service hits a
--    key and writes nothing.
--
-- 6. NO CONTENT WHERE IT DOES NOT BELONG. `tool_invocations` never holds the tool's input
--    (a name, a phone number, a message): only the tool, its version, the outcome, an error
--    code, the idempotency key and the id of the row the call made. An unknown tool has no
--    name here. `messages_taken` and `handoffs` hold what their owner needs; checks bound
--    every text and make codes lower-case words, so one row cannot be a megabyte.
--
-- 7. THE SERVER MAKES `id` AND `created_at`. Unlike `audit_events` these tables have no
--    column grants (rule 3 is the cheaper way): the default only fills what the caller
--    leaves out.
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement.

create table public.conversations (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  snapshot_id uuid not null,
  channel text not null
    constraint conversations_channel_check check (
      channel in ('playground', 'simulation')),
  started_by uuid default auth.uid(),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint conversations_snapshot_fkey
    foreign key (business_id, snapshot_id)
    references public.snapshots (business_id, id)
);

create table public.conversation_events (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  conversation_id uuid not null,
  seq integer not null
    constraint conversation_events_seq_check check (seq between 1 and 100000),
  turn integer not null
    constraint conversation_events_turn_check check (turn between 1 and 1000),
  kind text not null
    constraint conversation_events_kind_check check (
      kind in ('customer_message', 'action', 'reply', 'turn_failed')),
  payload jsonb not null
    constraint conversation_events_payload_check check (
      jsonb_typeof(payload) = 'object'
      and octet_length(payload::text) <= 32768),
  message_key uuid,
  created_at timestamptz not null default now(),
  primary key (business_id, conversation_id, seq),
  constraint conversation_events_conversation_fkey
    foreign key (business_id, conversation_id)
    references public.conversations (business_id, id),
  -- A customer message has the key the caller sent; no other event has one.
  constraint conversation_events_message_key_check check (
    (kind = 'customer_message') = (message_key is not null))
);

create unique index conversation_events_message_key_key
  on public.conversation_events (business_id, conversation_id, message_key);
create unique index conversation_events_one_message_per_turn
  on public.conversation_events (business_id, conversation_id, turn)
  where kind = 'customer_message';
create unique index conversation_events_one_ending_per_turn
  on public.conversation_events (business_id, conversation_id, turn)
  where kind in ('reply', 'turn_failed');

create table public.tool_invocations (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  conversation_id uuid not null,
  turn integer not null
    constraint tool_invocations_turn_check check (turn between 1 and 1000),
  -- Null for a call to a tool that does not exist: its name is the model's text.
  tool text
    constraint tool_invocations_tool_check check (tool ~ '^[a-z][a-z0-9_]{0,63}$'),
  version integer
    constraint tool_invocations_version_check check (version >= 1),
  status text not null
    constraint tool_invocations_status_check check (
      status in ('succeeded', 'refused')),
  error_code text
    constraint tool_invocations_error_code_check check (
      error_code ~ '^[a-z][a-z0-9_]{0,63}$'),
  idempotency_key text
    constraint tool_invocations_idempotency_key_check check (
      char_length(idempotency_key) between 1 and 128),
  -- The id of the row the call made (`messages_taken`, `handoffs`); no key: it is
  -- polymorphic, and the tool writes both in one transaction.
  result_id uuid,
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint tool_invocations_conversation_fkey
    foreign key (business_id, conversation_id)
    references public.conversations (business_id, id),
  constraint tool_invocations_shape_check check (
    (status = 'succeeded' and tool is not null and version is not null
      and idempotency_key is not null and result_id is not null
      and error_code is null)
    or (status = 'refused' and error_code is not null
      and idempotency_key is null and result_id is null))
);

-- A tool call that succeeded once in a conversation cannot succeed again under the same key.
create unique index tool_invocations_succeeded_key
  on public.tool_invocations (business_id, conversation_id, idempotency_key)
  where status = 'succeeded';

create table public.messages_taken (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  conversation_id uuid not null,
  customer_name text not null
    constraint messages_taken_customer_name_check check (
      char_length(customer_name) between 1 and 100),
  phone text not null
    constraint messages_taken_phone_check check (phone ~ '^\+[1-9][0-9]{6,14}$'),
  message text not null
    constraint messages_taken_message_check check (
      char_length(message) between 1 and 1000),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint messages_taken_conversation_fkey
    foreign key (business_id, conversation_id)
    references public.conversations (business_id, id)
);

create table public.handoffs (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  conversation_id uuid not null,
  reason text not null
    constraint handoffs_reason_check check (reason ~ '^[a-z][a-z0-9_]{0,63}$'),
  summary text not null
    constraint handoffs_summary_check check (char_length(summary) between 1 and 500),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint handoffs_conversation_fkey
    foreign key (business_id, conversation_id)
    references public.conversations (business_id, id)
);

-- T104 N3: the cost record of a model call now points at a real conversation of the same
-- business. A call with no conversation (null) is unchanged.
alter table public.llm_calls
  add constraint llm_calls_conversation_fkey
  foreign key (business_id, conversation_id)
  references public.conversations (business_id, id);

alter table public.conversations enable row level security;
alter table public.conversations force row level security;
alter table public.conversation_events enable row level security;
alter table public.conversation_events force row level security;
alter table public.tool_invocations enable row level security;
alter table public.tool_invocations force row level security;
alter table public.messages_taken enable row level security;
alter table public.messages_taken force row level security;
alter table public.handoffs enable row level security;
alter table public.handoffs force row level security;

create policy conversations_select on public.conversations
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy conversations_insert on public.conversations
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy conversation_events_select on public.conversation_events
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy conversation_events_insert on public.conversation_events
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy tool_invocations_select on public.tool_invocations
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy tool_invocations_insert on public.tool_invocations
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy messages_taken_select on public.messages_taken
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy messages_taken_insert on public.messages_taken
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy handoffs_select on public.handoffs
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy handoffs_insert on public.handoffs
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

grant select, insert on public.conversations to authenticated;
grant select, insert on public.conversation_events to authenticated;
grant select, insert on public.tool_invocations to authenticated;
grant select, insert on public.messages_taken to authenticated;
grant select, insert on public.handoffs to authenticated;

comment on table public.conversations is
  'A chat with the receptionist (T105, ADR-023): the one snapshot it is pinned to for good, the channel (playground or simulation) and who started it. Append-only: only SELECT and INSERT are granted.';
comment on table public.conversation_events is
  'The events of a conversation in order (T105): a customer message, an action, then one ending per turn (reply or turn_failed). A turn is running while its customer message has no ending. Append-only; the unique indexes are the turn lock''s backstop.';
comment on table public.tool_invocations is
  'One row per tool call of a turn (T105): tool, version, succeeded or refused, error code, idempotency key, the id of the row made. Never the tool''s input. Append-only.';
comment on table public.messages_taken is
  'A message a customer left for the salon through the take_message tool (T105): name, E.164 phone, text. Append-only.';
comment on table public.handoffs is
  'A request to hand a conversation to a person (T105): reason code and a short summary. Append-only; telling a person is Phase 3.';

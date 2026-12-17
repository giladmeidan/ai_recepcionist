-- T309 step 1 (ADR-042): "שיחות", the owner's inbox of WhatsApp chats and what lets a person take
-- part in one. Two tables (`staff_replies`, `conversation_resumes`), one column
-- (`channel_messages.staff_reply_id`), the job role's reads of the two tables, and four indexes
-- for the reads the pause and the inbox make by conversation.
--
-- Decisions. Each is pinned by a test in `tests/integration/test_channel_tables.py` or the
-- tenant-isolation suite.
--
-- 1. THE PAUSE HAS NO STATE COLUMN. A WhatsApp chat is paused when it has a `handoffs` row and no
--    `conversation_resumes` row (ADR-042). Nothing is updated, so both tables stay append-only by
--    missing privilege (rule T6, ADR-022): `authenticated` holds SELECT and INSERT and nothing
--    else, no UPDATE or DELETE policy exists, and the self-check's `APPEND_ONLY` lists both. The
--    reasons `contact_limit` and `owner_took_over` need no change to `handoffs`: its reason is a
--    code shape, not a closed list (`handoffs_reason_check`).
--
-- 2. WHO MAY WRITE (the owner's Q1, 2026-12-17). An owner or an administrator inserts a staff
--    reply or a resume, naming themselves (`author_id` / `resumed_by` default to `auth.uid()` and
--    the policy checks they are the caller): an operator or a viewer is refused BY THE DATABASE,
--    not only by the service. Every member reads both (the inbox keeps today's rule for who may
--    read chats, BEFORE_PILOT "Who may read chats").
--
-- 3. A STAFF REPLY IS A REQUEST TO SEND, NOT A SEND. The row holds the text a person wrote, once
--    per `(business, chat, client key)`: the same key again is the same reply (the route's
--    idempotency). The worker sends it as the job role and records what the provider said in a
--    `channel_messages` row of its own (decision 4); a reply with no such row is unsent. The text
--    is 1 to 4,096 characters (the provider's limit) with no control character but the line
--    break (U+000A): not a tab, not a carriage return (the service folds `\r\n` into `\n` before
--    it writes). Never logged, never audited (ids only).
--
-- 4. AN OUTBOUND ROW IS EITHER A TURN'S PART OR A STAFF REPLY. `channel_messages.staff_reply_id`
--    is set only on an outbound row that has neither a turn nor a part, and such a row has the
--    id (the shape check says so, both ways); it is unique when set, so one reply is sent at
--    most once whatever retries. The foreign key carries the business AND the conversation, so a
--    row cannot name another business's reply or another chat's. The outbound-part unique index
--    is on `(business, conversation, turn, part)`: a null turn never collides with another, so a
--    staff reply never takes a turn's part number. No grant changes: the job role's INSERT on
--    `channel_messages` already covers the new column and its UPDATE columns are the same four.
--
-- 5. ONE RESUME PER CHAT. `conversation_resumes` is keyed `(business_id, conversation_id)`: a second
--    resume is `on conflict do nothing` and changes nothing. After a resume the customer's next
--    message starts a NEW chat (ADR-042), so a chat is never paused twice.
--
-- 6. KEYS START WITH `business_id` (ADR-022 decision 2): `staff_replies` is keyed `(business_id,
--    id)` with a server-made id, so no column grants are needed and an id from another business
--    answers like a random one. Every foreign key carries `business_id`.
--
-- 7. THE JOB ROLE reads both tables (the worker sends the unsent replies; the turn reads the
--    resumes) and writes neither: no new write grant. Residual until T043 (ADR-018, ADR-020): code
--    on an `aibos_api` connection can switch to the job role and read them for any business.
--
-- 8. INDEXES. `handoffs`, `messages_taken` and `llm_calls` have none by conversation; the pause
--    reads `handoffs` in every WhatsApp turn and the inbox sums the other two per chat.
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement. Nothing is
-- granted to `anon`, `service_role` or `public`. A column default of `auth.uid()` is run by
-- `authenticated` only; the job role never inserts into the two new tables.

create table public.staff_replies (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  conversation_id uuid not null,
  author_id uuid not null default auth.uid(),
  body text not null
    constraint staff_replies_body_check check (
      char_length(body) between 1 and 4096
      -- Decision 3: a line break only; no NUL (text cannot hold one), tab, CR or other control.
      and body !~ E'[\\x01-\\x09\\x0b-\\x1f\\x7f]'),
  client_key text not null
    constraint staff_replies_client_key_check check (client_key ~ '^[A-Za-z0-9_-]{1,64}$'),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint staff_replies_conversation_fkey
    foreign key (business_id, conversation_id)
    references public.conversations (business_id, id),
  -- The key a channel message's foreign key needs (decision 4): the reply and its chat.
  constraint staff_replies_chat_key unique (business_id, conversation_id, id),
  constraint staff_replies_client_key_key unique (business_id, conversation_id, client_key)
);

-- The worker reads a chat's replies oldest first.
create index staff_replies_conversation_idx
  on public.staff_replies (business_id, conversation_id, created_at, id);

create table public.conversation_resumes (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  conversation_id uuid not null,
  resumed_by uuid not null default auth.uid(),
  created_at timestamptz not null default now(),
  primary key (business_id, conversation_id),
  constraint conversation_resumes_conversation_fkey
    foreign key (business_id, conversation_id)
    references public.conversations (business_id, id)
);

-- Decision 4.
alter table public.channel_messages add column staff_reply_id uuid;
alter table public.channel_messages
  add constraint channel_messages_staff_reply_fkey
  foreign key (business_id, conversation_id, staff_reply_id)
  references public.staff_replies (business_id, conversation_id, id);
create unique index channel_messages_staff_reply_key
  on public.channel_messages (business_id, staff_reply_id)
  where staff_reply_id is not null;

alter table public.channel_messages drop constraint channel_messages_shape_check;
alter table public.channel_messages
  add constraint channel_messages_shape_check check (
    (direction = 'inbound'
      and provider_message_id is not null and provider_timestamp is not null
      and turn is null and part is null and staff_reply_id is null
      and delivery_status is null and delivery_status_at is null
      and delivery_error_code is null)
    or (direction = 'outbound'
      and conversation_id is not null and delivery_status is not null
      and provider_timestamp is null and handled_as is null and body is null
      and reply_id is null
      and ((turn is not null and part is not null and staff_reply_id is null)
        or (turn is null and part is null and staff_reply_id is not null))));

-- Decision 8.
create index handoffs_conversation_idx
  on public.handoffs (business_id, conversation_id);
create index messages_taken_conversation_idx
  on public.messages_taken (business_id, conversation_id);
create index llm_calls_conversation_idx
  on public.llm_calls (business_id, conversation_id);

alter table public.staff_replies enable row level security;
alter table public.staff_replies force row level security;
alter table public.conversation_resumes enable row level security;
alter table public.conversation_resumes force row level security;

-- Decision 2: every member reads; an owner or an administrator inserts, naming themselves.
create policy staff_replies_select on public.staff_replies
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy staff_replies_insert on public.staff_replies
  for insert to authenticated
  with check (
    author_id = (select auth.uid())
    and business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
create policy conversation_resumes_select on public.conversation_resumes
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy conversation_resumes_insert on public.conversation_resumes
  for insert to authenticated
  with check (
    resumed_by = (select auth.uid())
    and business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );

grant select, insert on public.staff_replies to authenticated;
grant select, insert on public.conversation_resumes to authenticated;

-- Decision 7: the job role reads both, in its own business, and writes neither.
create policy staff_replies_select_job on public.staff_replies
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy conversation_resumes_select_job on public.conversation_resumes
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
grant select on public.staff_replies, public.conversation_resumes to aibos_job;

comment on table public.staff_replies is
  'What a person of the business wrote to a customer from the inbox (T309, ADR-042): the text, who and a client key that makes a retry the same reply. A request to send, not a send: the worker sends it and records it in channel_messages.staff_reply_id. Append-only; owner and administrator insert.';
comment on table public.conversation_resumes is
  'The owner gave a paused chat back to the receptionist (T309, ADR-042): one row per chat, who and when. A chat is paused while it has a handoff and no resume. Append-only; owner and administrator insert.';
comment on column public.channel_messages.staff_reply_id is
  'T309: the staff reply this outbound row sent (then it has no turn and no part); null for a turn''s part and for an inbound row.';

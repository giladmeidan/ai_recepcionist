-- T301 step 3: what the receptionist's booking tools write: `bookings` (a booking the
-- calendar confirmed) and `leads` (a customer who wants a service and did not book).
-- Owned by `tools` (overview section 3). Written by `create_booking` and `capture_lead`
-- in the caller's session, never by the model (invariant 1).
--
-- Decisions. Each is pinned by a test in `tests/integration/test_bookings_tables.py` or
-- the tenant-isolation suite.
--
-- 1. APPEND-ONLY BY MISSING PRIVILEGE, like `messages_taken` and `handoffs` (ADR-022, no
--    trigger, rule T6): `authenticated` holds SELECT and INSERT and nothing else. A booking
--    is written once, after the calendar confirmed it. Cancel and move are out of scope
--    (ADR-014); the migration that adds them adds a status then.
--
-- 2. ANY MEMBER MAY READ AND WRITE, a viewer included, as for the other tool tables: the
--    policies check membership only (ADR-019). The tool runs for the chat's own business
--    and the service checks what the business allows (the pinned configuration).
--
-- 3. KEYS START WITH `business_id` (ADR-022 decision 2): both tables are keyed
--    `(business_id, id)`, so an id from another business answers like a random one and no
--    column grants are needed. The conversation's foreign key carries `business_id`: a row
--    naming another business's conversation is refused for every role, `postgres` too.
--
-- 4. THE BOOKING KEY IS THE IDEMPOTENCY, IN THE DATABASE TOO. `booking_key` is made by
--    code from (conversation, service, start) and never from model text; it is unique per
--    business, and so is `event_id`, the calendar event's id made from it. A retry that
--    reaches the insert twice makes one row. The key and the event id are shapes, not
--    secrets.
--
-- 5. NO CONTENT WHERE IT DOES NOT BELONG. A name and a phone are what a booking and a lead
--    are, bounded by checks, a phone only in E.164 (as `messages_taken`); they never go to
--    `audit_events` or `tool_invocations`. A booking holds the service's id and its name
--    as the pinned version said it (the Brain may change later), and the times in UTC.
--
-- 6. NO OVERLAP CONSTRAINT, on purpose. The calendar refuses an overlapping event (the fake
--    and the demo calendar do), and the tool re-reads free/busy right before it creates.
--    A row is written only after the calendar confirmed its event, so a database refusal
--    there would leave an event with no booking; the real adapter (T303) decides how to
--    claim a slot first (ADR-030).
--
-- Nothing is granted to `anon`, `service_role` or `aibos_job`: a job never reads or writes
-- either table (like the conversation tables they hang off, which the job-role tests also
-- leave out of a baseline database, so this file is left out with them).
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement.

create table public.bookings (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  conversation_id uuid not null,
  booking_key text not null
    constraint bookings_booking_key_check check (
      char_length(booking_key) between 1 and 128),
  event_id text not null
    constraint bookings_event_id_check check (event_id ~ '^[a-v0-9]{5,255}$'),
  calendar_provider text not null
    constraint bookings_calendar_provider_check check (
      calendar_provider ~ '^[a-z][a-z0-9_]{0,63}$'),
  service_id uuid not null,
  service_name text not null
    constraint bookings_service_name_check check (
      char_length(service_name) between 1 and 200),
  starts_at timestamptz not null,
  ends_at timestamptz not null,
  customer_name text not null
    constraint bookings_customer_name_check check (
      char_length(customer_name) between 1 and 100),
  phone text not null
    constraint bookings_phone_check check (phone ~ '^\+[1-9][0-9]{6,14}$'),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint bookings_conversation_fkey
    foreign key (business_id, conversation_id)
    references public.conversations (business_id, id),
  -- A booking lasts, and not longer than a day (a service's duration is at most 1440).
  constraint bookings_range_check check (
    ends_at > starts_at and ends_at - starts_at <= interval '24 hours')
);

create unique index bookings_booking_key_key
  on public.bookings (business_id, booking_key);
create unique index bookings_event_id_key
  on public.bookings (business_id, event_id);
-- The owner's list of bookings by time (T309) and the conversation's own.
create index bookings_starts_at_idx on public.bookings (business_id, starts_at);
create index bookings_conversation_idx
  on public.bookings (business_id, conversation_id);

create table public.leads (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  conversation_id uuid not null,
  customer_name text not null
    constraint leads_customer_name_check check (
      char_length(customer_name) between 1 and 100),
  phone text not null
    constraint leads_phone_check check (phone ~ '^\+[1-9][0-9]{6,14}$'),
  -- The service the customer wanted, or none: both columns or neither.
  service_id uuid,
  service_name text
    constraint leads_service_name_check check (
      char_length(service_name) between 1 and 200),
  note text not null
    constraint leads_note_check check (char_length(note) between 1 and 500),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint leads_conversation_fkey
    foreign key (business_id, conversation_id)
    references public.conversations (business_id, id),
  constraint leads_service_check check ((service_id is null) = (service_name is null))
);

create index leads_created_at_idx on public.leads (business_id, created_at);
create index leads_conversation_idx on public.leads (business_id, conversation_id);

alter table public.bookings enable row level security;
alter table public.bookings force row level security;
alter table public.leads enable row level security;
alter table public.leads force row level security;

create policy bookings_select on public.bookings
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy bookings_insert on public.bookings
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy leads_select on public.leads
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy leads_insert on public.leads
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

grant select, insert on public.bookings to authenticated;
grant select, insert on public.leads to authenticated;

comment on table public.bookings is
  'An appointment the calendar confirmed, made by the create_booking tool (T301): the booking key and the calendar event id made from it, the service as the pinned version named it, the times in UTC, the customer''s name and E.164 phone. Append-only: only SELECT and INSERT are granted.';
comment on table public.leads is
  'A customer who wanted a service and did not book, captured by the capture_lead tool (T301): name, E.164 phone, the service if any and a short note. Append-only.';

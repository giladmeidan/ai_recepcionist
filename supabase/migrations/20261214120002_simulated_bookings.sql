-- T306 step 2 (the orchestrator's addition, 2026-12-14): a simulated customer's booking shares
-- `public.bookings` with a real one, so the database itself, not a reader's guess, says which is
-- which. Decisions (each pinned by a test in tests/integration/test_bookings_tables.py):
--
--   1. `conversations.simulated` is a GENERATED column (`channel = 'simulation'`): nobody writes it,
--      and it can never disagree with the channel.
--   2. `bookings.simulated` is NOT NULL with NO default: a writer must say. A foreign key on
--      `(business_id, conversation_id, simulated)` to the conversation's `(business_id, id,
--      simulated)` makes the booking's flag equal its chat's, whoever writes it and however
--      (the same no-trigger pattern as `snapshots.published_id`, T306 step 1).
--   3. Existing rows are backfilled from their conversation (none is a simulation yet).
--   4. Nothing is granted or opened: both tables keep their grants and policies; `bookings`' table-level
--      grants already cover the new column; the job role (aibos_job) needs nothing new, since its
--      chat writes already go through `bookings`' own grants.
--      (Naming the job role here is on purpose: the planted-role builds of `test_job_role.py` skip every
--      file that does, and this one needs the tables of files they skip.)
--
-- Readers of bookings use the column (`tools.booking.booked_events`); the simulation's own calendar
-- refuses an overlap itself, so a simulated booking writes no `booking_claims` row (ADR-036).

alter table public.conversations
  add column simulated boolean generated always as (channel = 'simulation') stored;

alter table public.conversations
  add constraint conversations_simulated_key unique (business_id, id, simulated);

alter table public.bookings add column simulated boolean;

update public.bookings b
set simulated = c.simulated
from public.conversations c
where c.business_id = b.business_id and c.id = b.conversation_id;

alter table public.bookings alter column simulated set not null;

alter table public.bookings drop constraint bookings_conversation_fkey;
alter table public.bookings
  add constraint bookings_conversation_fkey
    foreign key (business_id, conversation_id, simulated)
    references public.conversations (business_id, id, simulated);

comment on column public.conversations.simulated is
  'True exactly for a simulation chat (generated from channel, T306). A booking''s flag must equal its chat''s.';
comment on column public.bookings.simulated is
  'True for a booking a simulated customer made on the simulation''s own calendar (T306): never a real slot, never in a real read. Equal to the chat''s flag by foreign key; no default.';

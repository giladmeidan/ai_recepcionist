-- T324 step 1 (ADR-037 decision 1): a booking belongs to a contact, so a returning WhatsApp
-- customer's bookings can be found in a later chat by code, from the contact the chat's own row
-- names, never from a phone, a message or the model. Decisions (each pinned by a test in
-- tests/integration/test_bookings_tables.py or the tenant-isolation suite):
--
--   1. `bookings.contact_id` is nullable: null for a playground or simulation chat's booking,
--      which has no contact (`conversations.contact_id` is null there, T315).
--   2. THE DATABASE REFUSES ANY CONTACT BUT THE CHAT'S OWN, for every role, `postgres` too, with no
--      trigger: a foreign key on `(business_id, conversation_id, contact_id)` to the conversation's
--      `(business_id, id, contact_id)` (T306's `simulated` pattern), beside one on `(business_id,
--      contact_id)` to `contacts`, so another business's contact is refused twice. A null contact
--      is not checked (MATCH SIMPLE): the database refuses a wrong contact, not a missing one.
--      `create_booking` writes the chat's own in the same statement (`c.contact_id` of the
--      conversation row it inserts from), never a value from a request, a tool input or the model.
--   3. Existing rows are backfilled from their conversation (the plan of 2026-12-14, approved by
--      the owner: no real customers yet). Only a WhatsApp chat's booking gets a contact; no other
--      column of any row changes.
--   4. Index `(business_id, contact_id, starts_at)`: a contact's upcoming bookings, nearest first
--      (ADR-037 decision 2's read).
--   5. Nothing is granted or opened: `bookings`' table-level grants to `authenticated` and the
--      job role (aibos_job) already cover the new column; no policy changes.
--      (Naming the job role here is on purpose, as in T306's `simulated_bookings.sql`: the
--      planted-role builds of `test_job_role.py` skip every file that does, and this one needs
--      the tables of files they skip.)
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement.

alter table public.conversations
  add constraint conversations_contact_key unique (business_id, id, contact_id);

alter table public.bookings add column contact_id uuid;

update public.bookings b
set contact_id = c.contact_id
from public.conversations c
where c.business_id = b.business_id
  and c.id = b.conversation_id
  and c.contact_id is not null;

alter table public.bookings
  add constraint bookings_contact_fkey
    foreign key (business_id, contact_id)
    references public.contacts (business_id, id);
alter table public.bookings
  add constraint bookings_conversation_contact_fkey
    foreign key (business_id, conversation_id, contact_id)
    references public.conversations (business_id, id, contact_id);

create index bookings_contact_idx
  on public.bookings (business_id, contact_id, starts_at);

comment on column public.bookings.contact_id is
  'The contact of the WhatsApp chat the booking was made in (T324, ADR-037); null for a playground or simulation booking. Equal to its chat''s contact by foreign key; written by code from the conversation row, never from model output.';

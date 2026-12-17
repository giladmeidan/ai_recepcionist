-- T321 step 1 (ADR-043): block a contact in "שיחות". One table, `contact_blocks`, one row per
-- block period; the job role's read of it; and the narrowing of the `handoffs` insert policy
-- (the owner's Q1 of 2026-12-17, the brief's S3).
--
-- Decisions. Each is pinned by a test in `tests/integration/test_contact_blocks.py` or the
-- tenant-isolation suite.
--
-- 1. ONE ROW PER BLOCK PERIOD, NEVER DELETED. Blocking inserts a row; unblocking fills the two
--    unblock columns of that open row, once, from empty; blocking again inserts a new row. A
--    partial unique index allows one open block per contact (`contact_blocks_one_open_key`).
--    The plan asked for "a trigger refuses any other update"; a trigger on a tenant table is
--    refused by the self-check (rule T6, `.claude/rules/database.md`), so the same guarantees
--    come from privileges and one policy instead (the `booking_claims` pattern):
--      - `authenticated` holds UPDATE on `unblocked_at` and `unblocked_by` only, so the contact,
--        the reason, the source and the block's own time and author can never change;
--      - the UPDATE policy sees only an OPEN row (`unblocked_at is null`), so a lifted block is
--        final: an UPDATE of it matches no row;
--      - its `with check` makes the unblock the caller's own and at the time it is written:
--        `unblocked_by = auth.uid()` and `unblocked_at` between the transaction's start
--        (`now()`) and the clock (`clock_timestamp()`). The service stamps it with
--        `clock_timestamp()` AFTER it holds the contact's lock, so a message the webhook
--        stored while the unblock waited for that lock (its `received_at` is its own
--        transaction's start, later than this one's) is before the unblock, as it was held;
--      - two checks keep the pair whole (both null or both set) and in order (not before the
--        block);
--      - no DELETE grant and no DELETE policy for any role: rows go only with the business, by
--        cascade.
--
-- 2. WHO WRITES. An owner or an administrator inserts and unblocks, naming themselves; an
--    operator or a viewer is refused BY THE DATABASE, not only by the service. Every member
--    reads (a blocked contact's badge, her history and her held messages follow today's rule
--    for who may read chats, BEFORE_PILOT "Who may read chats").
--
-- 3. THE DATABASE MAKES WHEN AND WHO. `authenticated`'s INSERT names three columns
--    (`business_id`, `contact_id`, `reason`): `id`, `blocked_at` (default `now()`),
--    `blocked_by` (default `auth.uid()`) and `source` are the server's, so a writer cannot
--    choose a time or another person. The insert policy still checks `blocked_by =
--    auth.uid()`, which the default satisfies, so the rule stays readable in the catalog.
--
-- 4. A BLOCK IS ON A CONTACT, NEVER ON A PHONE (plan section 2.2): the foreign key is
--    `(business_id, contact_id)`, so a block cannot name another business's contact, and the
--    same person writing to another salon is another contact there. The key is `(business_id,
--    id)` (ADR-022): an id held in another business answers like a random one.
--
-- 5. THE REASON IS A FIXED LIST OR NOTHING: `spam`, `abuse`, `not_a_customer`, `other`, or
--    null. No free text, so nothing here can hold a customer's words. `source` is `manual`
--    only: automatic blocks are out of scope (plan section 2.6), and a later one widens the
--    check on purpose.
--
-- 6. THE JOB ROLE READS, AND WRITES NOTHING. The webhook (stores the message, queues no job for
--    a blocked contact) and the worker's claim (answers nothing) read the open block and the
--    latest unblock as the job role; a block is the owner's act, never the worker's. Residual
--    until T043 (ADR-018, ADR-020): code on an `aibos_api` connection can switch to the job
--    role and read the table for any business.
--
-- 7. S3: THE `handoffs` INSERT POLICY. Until now any member could insert a handoff (the
--    playground's tool writes as the signed-in user). A handoff on a WhatsApp chat PAUSES it
--    (ADR-042), so for those chats the insert is now owner or administrator only (the job role
--    has its own policy, unchanged: the model's tool and the contact limit write as the job).
--    A handoff on a playground or simulation chat keeps any member, so an operator's test chat
--    still works. The membership clause is the one of ADR-019; the extra clause reads the
--    chat's channel through `conversations` (readable by every member).
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement. Nothing is
-- granted to `anon`, `service_role` or `public`.

create table public.contact_blocks (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  contact_id uuid not null,
  reason text
    constraint contact_blocks_reason_check check (
      reason in ('spam', 'abuse', 'not_a_customer', 'other')),
  source text not null default 'manual'
    constraint contact_blocks_source_check check (source = 'manual'),
  blocked_at timestamptz not null default now()
    constraint contact_blocks_blocked_at_check check (isfinite(blocked_at)),
  blocked_by uuid not null default auth.uid(),
  unblocked_at timestamptz
    constraint contact_blocks_unblocked_at_check check (isfinite(unblocked_at)),
  unblocked_by uuid,
  primary key (business_id, id),
  constraint contact_blocks_contact_fkey
    foreign key (business_id, contact_id)
    references public.contacts (business_id, id),
  -- Decision 1: the two unblock columns are both empty (an open block) or both set.
  constraint contact_blocks_unblock_pair_check check (
    (unblocked_at is null) = (unblocked_by is null)),
  constraint contact_blocks_unblock_order_check check (
    unblocked_at is null or unblocked_at >= blocked_at)
);

-- Decision 1: one open block per contact.
create unique index contact_blocks_one_open_key
  on public.contact_blocks (business_id, contact_id)
  where unblocked_at is null;

-- A contact's history, newest first (the detail's fold and the claim's "latest unblock").
create index contact_blocks_contact_idx
  on public.contact_blocks (business_id, contact_id, blocked_at desc);

alter table public.contact_blocks enable row level security;
alter table public.contact_blocks force row level security;

-- Decision 2: every member reads; an owner or an administrator inserts, naming themselves.
create policy contact_blocks_select on public.contact_blocks
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy contact_blocks_insert on public.contact_blocks
  for insert to authenticated
  with check (
    blocked_by = (select auth.uid())
    and business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );
-- Decision 1: only an open row, only the caller's own unblock, stamped between the
-- transaction's start and the clock (see the comment above).
create policy contact_blocks_update on public.contact_blocks
  for update to authenticated
  using (
    unblocked_at is null
    and business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  )
  with check (
    unblocked_by = (select auth.uid())
    and unblocked_at >= now()
    and unblocked_at <= clock_timestamp()
    and business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
    )
  );

-- Decision 3: three named columns on insert; the two unblock columns on update; no DELETE.
grant select on public.contact_blocks to authenticated;
grant insert (business_id, contact_id, reason) on public.contact_blocks to authenticated;
grant update (unblocked_at, unblocked_by) on public.contact_blocks to authenticated;

-- Decision 6: the job role reads, in its own business, and writes nothing.
create policy contact_blocks_select_job on public.contact_blocks
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
grant select on public.contact_blocks to aibos_job;

-- Decision 7: a handoff on a WhatsApp chat is written by an owner or an administrator (or the
-- job role); on any other chat, by any member, as before.
drop policy handoffs_insert on public.handoffs;
create policy handoffs_insert on public.handoffs
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
    and (
      not exists (
        select 1 from public.conversations c
        where c.business_id = handoffs.business_id
          and c.id = handoffs.conversation_id
          and c.channel = 'whatsapp'
      )
      or business_id in (
        select m.business_id from public.business_members m
        where m.user_id = (select auth.uid())
          and m.role in ('owner', 'administrator')
      )
    )
  );

comment on table public.contact_blocks is
  'One block period of a WhatsApp contact (T321, ADR-043): reason code (a fixed list or none), source (manual), who and when it was placed, and who and when it was lifted. One row per period, never deleted; one open row per contact. Owner and administrator insert and unblock (the two unblock columns of an open row, once); every member reads.';
comment on column public.contact_blocks.unblocked_at is
  'T321: when the block was lifted; null while it is open. Set once, at the transaction''s time, by the caller named in unblocked_by.';

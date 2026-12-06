-- T203 step 2: the setup agent's three tables. `brain_nones` ("the owner said there is
-- none", owned by `brain`, retro P1 option C), `onboarding_sessions` and
-- `onboarding_messages` (owned by `onboarding`, product plan 8.1). One migration, so the
-- isolation work and the matrix see all three at once.
--
-- Decisions (the brief's, and what they mean here). Each is pinned by a test in
-- `tests/integration/test_onboarding.py` or the tenant-isolation suite.
--
-- 1. KEYS START WITH `business_id` (ADR-022 decision 2). `brain_nones` is keyed
--    `(business_id, id)`, so an id held in another business answers nothing and no column
--    grants are needed. A business has ONE session, so `onboarding_sessions` is keyed by
--    `business_id` alone and `onboarding_messages` by `(business_id, seq)`; a message's
--    foreign key to its session is the business itself.
--
-- 2. WHAT EACH ROLE HOLDS. Nothing for `anon`, `service_role` or `aibos_job`: no job
--    writes or reads these tables (a job that needs one gets its grant in its own task,
--    ADR-020). `authenticated`, with the membership policies of ADR-019 (the service
--    checks roles: owner and administrator write, every member reads):
--    - `brain_nones`: SELECT, INSERT and DELETE. A none is said or taken back (undo deletes
--      it), never edited. No UPDATE grant and no UPDATE policy.
--    - `onboarding_sessions`: SELECT, INSERT and UPDATE (the state moves, the skipped
--      requirements, whether there is a website or a price list). Never deleted.
--    - `onboarding_messages`: SELECT and INSERT only, APPEND-ONLY BY MISSING PRIVILEGE as
--      the conversation events (ADR-023 decision 1; the brief's decision 8): a turn is a
--      log, "running" is an owner's message with no ending after it, the ending is one
--      more row. In the self-check's `APPEND_ONLY`.
--
-- 3. A NONE IS NEVER BRAIN TEXT IN DISGUISE. `kind` is one of the five kinds a none can
--    be about: a weekday is open or closed and a policy is a statement ("אין מקדמה"), so
--    `hours` and `policy` have no none (step 1's coverage); a price is an amount or "on
--    consultation", so a service's `price_kind` and `price_amount` have none either.
--    `field` is a column name (the service checks it is a real, optional field of the
--    kind); `entry_id` names one
--    entry of a list and has NO foreign key, like `proposals.entry_id`: the entry may be
--    deleted and the none is then about nothing, which coverage ignores. A one-row kind
--    (`location`, `preferences`) always names a field and never an entry; a whole section
--    (`field` null) names no entry. One none per thing: the unique index treats nulls as
--    equal. `quote` is the owner's words, bounded like `proposals.quote` (the owner's path
--    requires it); every member of the business can read it (no route returns it yet),
--    and it never reaches a snapshot, a log or an audit payload.
--
-- 4. THE STATE IS PRODUCT PLAN 8.1, lower case, as the catalog's `AskedIn` names it.
--    `created` is not stored: it is the state of a business with no session row, and
--    starting the setup is the move `created -> discovery`, so the column holds the other
--    five. The service allows one step forward or any step back (decision 7); a move is a
--    conditional UPDATE on the state it was made from, so of two moves at once one
--    applies. `skipped` holds requirement ids, at most 100; each once is the service's.
--    The check makes every element a well-formed catalog id (`group.name`, lower case,
--    at most 100 characters): none is null or empty, and none carries a comma, so the
--    joined form is exact.
--
-- 5. A TURN'S ROWS (`onboarding_messages`), by `kind`:
--    - `owner_message`: the owner's text (1 to 2,000 characters, decision 8) and the
--      caller's `message_key`; nothing else.
--    - `reply`: the agent's text, the requirement it asked (`asked`, a catalog id) and what
--      the turn recorded: the `proposals.change_id` of each owner's change, the ids of the
--      nones written, the ids of the `interview` suggestions, and how many writes were
--      refused (decision 3: a count, never the refused text). A reply whose question the
--      model could not give (a claim of a record, two questions, an error) has no text and
--      a `fallback` code instead: the screen shows the catalog's own hint for `asked`, and
--      what the answer recorded stays (step 3's recording).
--    - `turn_failed`: a stable `failure_code`, and what was recorded before the failure.
--    The keys are the lock's backstop (ADR-023 decision 4): one `message_key` per
--    session, one owner's message and one ending per turn.
--
-- 6. NULL IS NEVER A WAY AROUND A CHECK (as `proposals`, decision 4). Every shape check is
--    written over NOT NULL columns or `is null` tests; a nullable column passes its own
--    value check only when it is null, on purpose.
--
-- 7. THE SERVER MAKES `id`, `created_by` AND `created_at` (`clock_timestamp()`, so two
--    rows of one transaction are ordered). The defaults only fill what the caller leaves
--    out; the audit events are the record of who did what.
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement.

create table public.brain_nones (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  kind text not null
    constraint brain_nones_kind_check check (
      kind in ('location', 'service', 'employee', 'faq', 'preferences')),
  field text
    constraint brain_nones_field_check check (field ~ '^[a-z][a-z0-9_]{0,62}$'),
  entry_id uuid,
  quote text
    constraint brain_nones_quote_check check (
      quote ~ '^\S([\s\S]*\S)?$' and char_length(quote) <= 2000),
  created_by uuid default auth.uid(),
  created_at timestamptz not null default clock_timestamp()
    constraint brain_nones_created_at_check check (isfinite(created_at)),
  primary key (business_id, id),
  -- A one-row kind: a field of it, never an entry.
  constraint brain_nones_one_row_check check (
    kind not in ('location', 'preferences')
    or (field is not null and entry_id is null)),
  -- A whole section names no entry.
  constraint brain_nones_section_check check (field is not null or entry_id is null),
  -- A price is an amount or "on consultation", never "none".
  constraint brain_nones_price_check check (
    kind <> 'service' or field is null
    or field not in ('price_kind', 'price_amount'))
);

-- One none per thing; a null field or entry is equal to another null.
create unique index brain_nones_target_key
  on public.brain_nones (business_id, kind, field, entry_id) nulls not distinct;

create table public.onboarding_sessions (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  state text not null default 'discovery'
    constraint onboarding_sessions_state_check check (
      state in ('discovery', 'sources', 'review', 'preferences', 'ready')),
  -- Whether the owner has a website or a price list; null until asked (decision 5).
  has_sources boolean,
  -- The requirements the owner put off ("לא עכשיו"); still missing, asked last.
  skipped text[] not null default '{}'
    constraint onboarding_sessions_skipped_check check (
      coalesce(array_ndims(skipped), 1) = 1
      and cardinality(skipped) <= 100
      and array_position(skipped, null) is null
      and array_position(skipped, '') is null
      and array_to_string(skipped, ',')
        ~ '^([a-z][a-z0-9_]*(\.[a-z0-9_]+)+(,[a-z][a-z0-9_]*(\.[a-z0-9_]+)+)*)?$'
      and array_to_string(skipped, ',') !~ '[^,]{101}'
      and char_length(array_to_string(skipped, ','))
        - char_length(replace(array_to_string(skipped, ','), ',', ''))
        = greatest(cardinality(skipped) - 1, 0)),
  started_by uuid default auth.uid(),
  created_at timestamptz not null default clock_timestamp()
    constraint onboarding_sessions_created_at_check check (isfinite(created_at)),
  updated_by uuid default auth.uid(),
  updated_at timestamptz not null default clock_timestamp()
    constraint onboarding_sessions_updated_at_check check (isfinite(updated_at)),
  primary key (business_id)
);

create table public.onboarding_messages (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  seq integer not null
    constraint onboarding_messages_seq_check check (seq between 1 and 100000),
  turn integer not null
    constraint onboarding_messages_turn_check check (turn between 1 and 10000),
  kind text not null
    constraint onboarding_messages_kind_check check (
      kind in ('owner_message', 'reply', 'turn_failed')),
  message_key uuid,
  -- The owner's text or the agent's reply.
  body text
    constraint onboarding_messages_body_check check (
      body ~ '\S' and char_length(body) <= 4000),
  -- The requirement the reply asks (a catalog id).
  asked text
    constraint onboarding_messages_asked_check check (
      asked ~ '^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$' and char_length(asked) <= 100),
  change_ids uuid[] not null default '{}'
    constraint onboarding_messages_change_ids_check check (
      coalesce(array_ndims(change_ids), 1) = 1 and cardinality(change_ids) <= 50
      and array_position(change_ids, null) is null),
  none_ids uuid[] not null default '{}'
    constraint onboarding_messages_none_ids_check check (
      coalesce(array_ndims(none_ids), 1) = 1 and cardinality(none_ids) <= 50
      and array_position(none_ids, null) is null),
  suggestion_ids uuid[] not null default '{}'
    constraint onboarding_messages_suggestion_ids_check check (
      coalesce(array_ndims(suggestion_ids), 1) = 1
      and cardinality(suggestion_ids) <= 50
      and array_position(suggestion_ids, null) is null),
  refused smallint not null default 0
    constraint onboarding_messages_refused_check check (refused between 0 and 100),
  failure_code text
    constraint onboarding_messages_failure_code_check check (
      failure_code ~ '^[a-z][a-z0-9_]{0,63}$'),
  -- Why a reply has no text (the model's question was refused); null on every other row.
  fallback text
    constraint onboarding_messages_fallback_check check (
      fallback ~ '^[a-z][a-z0-9_]{0,63}$'),
  created_by uuid default auth.uid(),
  created_at timestamptz not null default clock_timestamp()
    constraint onboarding_messages_created_at_check check (isfinite(created_at)),
  primary key (business_id, seq),
  constraint onboarding_messages_session_fkey
    foreign key (business_id)
    references public.onboarding_sessions (business_id) on delete cascade,
  -- An owner's message has the key the caller sent; no other row has one.
  constraint onboarding_messages_message_key_check check (
    (kind = 'owner_message') = (message_key is not null)),
  -- An owner's message is its text, at most 2,000 characters, and nothing else.
  constraint onboarding_messages_owner_check check (
    kind <> 'owner_message'
    or (body is not null and char_length(body) <= 2000 and asked is null
        and change_ids = '{}' and none_ids = '{}' and suggestion_ids = '{}'
        and refused = 0)),
  -- A reply has its text; a failed turn has a code and no text or question.
  constraint onboarding_messages_failure_check check (
    (kind = 'turn_failed') = (failure_code is not null)),
  -- A reply has its text, or a fallback code and no text; no other row has a fallback.
  constraint onboarding_messages_reply_check check (
    case when kind = 'reply' then (body is null) = (fallback is not null)
         else fallback is null end),
  constraint onboarding_messages_failed_check check (
    kind <> 'turn_failed' or (body is null and asked is null))
);

create unique index onboarding_messages_message_key_key
  on public.onboarding_messages (business_id, message_key);
create unique index onboarding_messages_one_message_per_turn
  on public.onboarding_messages (business_id, turn)
  where kind = 'owner_message';
create unique index onboarding_messages_one_ending_per_turn
  on public.onboarding_messages (business_id, turn)
  where kind in ('reply', 'turn_failed');

alter table public.brain_nones enable row level security;
alter table public.brain_nones force row level security;
alter table public.onboarding_sessions enable row level security;
alter table public.onboarding_sessions force row level security;
alter table public.onboarding_messages enable row level security;
alter table public.onboarding_messages force row level security;

create policy brain_nones_select on public.brain_nones
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy brain_nones_insert on public.brain_nones
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy brain_nones_delete on public.brain_nones
  for delete to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy onboarding_sessions_select on public.onboarding_sessions
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy onboarding_sessions_insert on public.onboarding_sessions
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy onboarding_sessions_update on public.onboarding_sessions
  for update to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  )
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy onboarding_messages_select on public.onboarding_messages
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy onboarding_messages_insert on public.onboarding_messages
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

grant select, insert, delete on public.brain_nones to authenticated;
grant select, insert, update on public.onboarding_sessions to authenticated;
grant select, insert on public.onboarding_messages to authenticated;

comment on table public.brain_nones is
  'What the owner said there is none of (T203, retro P1): a field, a whole section, or a field of one entry, with the owner''s words. Outside the snapshot. Written and undone only through the owner''s path; never edited.';
comment on table public.onboarding_sessions is
  'The setup agent''s session, one per business (T203, product plan 8.1): its state, whether the owner has a website or a price list, and the requirements put off. Never deleted.';
comment on table public.onboarding_messages is
  'The turns of the setup interview in order (T203): the owner''s message, then one ending (reply or turn_failed) with what the turn recorded. A turn is running while its message has no ending. Append-only; the unique indexes are the turn lock''s backstop.';

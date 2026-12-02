-- T101: `public.snapshots` and `public.active_snapshots` (ADR-005, ADR-022): the immutable
-- compiled copies of the Brain, and the one pointer per business that says which is live.
-- The Brain tables are the migration before this one; nothing here references them.
--
-- Decisions (the brief's, and what they mean here). Each is pinned by a test in
-- `tests/integration/test_snapshots.py` or the tenant-isolation suite.
--
-- 1. IMMUTABLE BY MISSING PRIVILEGE, NOT BY A TRIGGER. `authenticated` holds SELECT and
--    INSERT on `snapshots` and nothing else: no UPDATE, DELETE or TRUNCATE grant, and no
--    UPDATE or DELETE policy. ADR-005 also asked for a guard trigger; it is not built, for
--    the reasons in `audit_events` (self-check rule T6, `.claude/rules/database.md`, and a
--    trigger would block the `on delete cascade` from `businesses`). The self-check's
--    `APPEND_ONLY` reads the grants and the policies instead.
--
-- 2. KEYS START WITH `business_id`, as the Brain tables. `snapshots` is keyed
--    `(business_id, id)` and `(business_id, version)` is unique: versions are 1, 2, 3, ...
--    inside a business and never reused (a rollback moves the pointer, it does not delete).
--    `active_snapshots` is keyed `business_id`: one pointer per business. No column grants,
--    so these two tables do not join the self-check's `COLUMN_GRANT_TABLES`.
--
-- 3. A POINTER CANNOT LEAVE ITS BUSINESS. The foreign key `(business_id, snapshot_id)` to
--    `snapshots (business_id, id)` refuses a pointer at another business's snapshot, for any
--    role, `postgres` included (a conversation pinning a snapshot, T105, uses the same key).
--    The key has no `on delete` action: nothing deletes a snapshot except the cascade from
--    `businesses`, which removes the pointer in the same statement.
--
-- 4. NO STATUS COLUMN. Live is the pointer, superseded is every other row, history is the
--    audit events. Drafts wait for Phase 3.
--
-- 5. SIZE, NOT TOKENS. `size_chars` is the length of the compiled document in characters,
--    at most 60,000; an exact token count needs a provider call, which `snapshots` may not
--    make (amends ADR-009). T105 compares it with the real input tokens in `llm_calls`.
--
-- 5b. THE SIZE IS CHECKED ON THE DOCUMENT ITSELF. `size_chars` is written by the caller
--    (no trigger, rule T6), so a member's own SQL could store 20 MB beside a size of 2.
--    `snapshots_document_size_check` bounds the stored document in bytes of its text form:
--    at most 500,000. That is generous on purpose: a legal document of 60,000 characters
--    is at most 240,000 bytes (4 bytes for an emoji, 2 for a Hebrew letter), and jsonb's
--    text form adds a space after each colon and comma (at most half as many bytes again
--    on a document made of nothing but short numbers), so a legal document always fits.
--
-- 6. WHO MAY PUBLISH is the service's rule (only the owner publishes and rolls back,
--    product plan 12.4), not the policies': like every tenant table, the policies check
--    membership (ADR-019). `published_by` defaults to `auth.uid()`; with no column grants a
--    member's own SQL could name another user, so it is a convenience and `audit_events`
--    (whose `actor_user_id` the server makes) is the record.
--
-- 7. HOW TWO PUBLISHES OF ONE BUSINESS ARE SERIALISED. The publisher holds SELECT and
--    INSERT on `snapshots` and SELECT, INSERT and UPDATE on `active_snapshots`; it cannot
--    lock a row it may not update, and the first publish has no pointer row to lock. So the
--    publish and the rollback of one business each begin with
--    `select pg_advisory_xact_lock(<namespace>, hashtext(<business id>))`, a function every
--    role may execute, which waits until the transaction that holds the same key ends. After
--    it, every statement sees the other publish's committed rows: the next version is
--    `max(version) + 1`, the pointer is inserted if there is none and updated otherwise. The
--    unique `(business_id, version)` stays as the backstop and is never expected to fire.
--
-- No grant to `aibos_job` or any role but `authenticated`. Nothing here is cluster-wide.

create table public.snapshots (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  version integer not null
    constraint snapshots_version_check check (version >= 1),
  schema_version integer not null
    constraint snapshots_schema_version_check check (schema_version >= 1),
  -- The compiled document. Its shape is the typed model in `aibos_api.modules.snapshots`
  -- and the JSON Schema in `packages/domain-schemas`; here it must be an object.
  document jsonb not null
    constraint snapshots_document_check check (jsonb_typeof(document) = 'object'),
  -- SHA-256 of the compiled document, 64 lower-case hex characters.
  content_hash text not null
    constraint snapshots_content_hash_check check (content_hash ~ '^[0-9a-f]{64}$'),
  size_chars integer not null
    constraint snapshots_size_chars_check check (size_chars between 1 and 60000),
  published_by uuid not null default auth.uid(),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint snapshots_version_key unique (business_id, version),
  -- The stored document, whatever `size_chars` says (see 5b).
  constraint snapshots_document_size_check check (
    octet_length(document::text) <= 500000)
);

create table public.active_snapshots (
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  snapshot_id uuid not null,
  updated_by uuid default auth.uid(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  primary key (business_id),
  constraint active_snapshots_snapshot_fkey
    foreign key (business_id, snapshot_id)
    references public.snapshots (business_id, id)
);

alter table public.snapshots enable row level security;
alter table public.snapshots force row level security;
alter table public.active_snapshots enable row level security;
alter table public.active_snapshots force row level security;

-- `snapshots`: SELECT and INSERT policies only. With no UPDATE or DELETE policy a role
-- that somehow held the privilege would still be refused (default deny).
create policy snapshots_select on public.snapshots
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy snapshots_insert on public.snapshots
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

-- `active_snapshots`: SELECT, INSERT and UPDATE. The pointer is never deleted (a rollback
-- moves it), so there is no DELETE policy.
create policy active_snapshots_select on public.active_snapshots
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy active_snapshots_insert on public.active_snapshots
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy active_snapshots_update on public.active_snapshots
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

grant select, insert on public.snapshots to authenticated;
grant select, insert, update on public.active_snapshots to authenticated;

comment on table public.snapshots is
  'Immutable compiled copies of a business''s Brain (T101, ADR-005). A row never changes: only SELECT and INSERT are granted. Versions are 1, 2, 3 per business and never reused. The audit payload of a publish holds versions and codes, never Brain text.';
comment on table public.active_snapshots is
  'The one live snapshot of a business (T101): the only mutable state of publishing. The foreign key keeps the pointer inside its business. Publish and rollback move it; nothing deletes it.';

-- T010: `public.audit_events`, the append-only security and change history of a business.
--
-- Decisions (brief "Design", 1 to 8). Each is pinned by a test in
-- `tests/integration/test_audit_events.py` or the tenant-isolation suite.
--
-- 1. APPEND-ONLY THROUGH GRANTS, NOT A TRIGGER. `authenticated` holds SELECT and INSERT and
--    nothing else: no UPDATE, DELETE or TRUNCATE grant, and no UPDATE or DELETE policy. So every
--    user role is refused with 42501 before any row is read, and FORCE ROW LEVEL SECURITY with
--    no such policy is a second wall (default deny). A trigger was rejected: the self-check
--    reports user triggers on tenant tables (rule T6), `.claude/rules/database.md` says no
--    business rules in triggers, it would protect only against `postgres` (which can drop it),
--    and it would block the `on delete cascade` from `businesses`. A privilege pin test catches
--    a future grant instead.
--
-- 2. THE SERVER MAKES `id`, `actor_user_id` AND `created_at`. `authenticated`'s INSERT is a
--    column grant on the five other columns (the T052 pattern), so naming `id` gives 42501
--    whether or not that id exists: a held id reveals nothing. `actor_user_id` defaults to
--    `auth.uid()`, so the actor is always the caller; the insert policy repeats the check as a
--    second wall, and it also refuses a context with no claims. `created_at` defaults to
--    `now()`, so a user cannot backdate an event, and rows written in one transaction share one
--    `created_at`. A table-level INSERT grant with policy checks was rejected: a policy cannot
--    tell a defaulted `id` from a chosen one.
--
-- 3. NO `updated_at`. A row never changes, so the column would always equal `created_at`.
--    (Step 3 of the db-migration skill asks for one on a table whose rows change.)
--
-- 4. `authenticated` MAY SELECT, LIMITED TO MEMBERS OF THE BUSINESS (the ADR-019 membership
--    subquery, no role check in the policy, as on every tenant table). No route reads audit
--    events in M0. Write-only was rejected: it would need a "no SELECT" branch in the isolation
--    matrix, and the owner's later history screen (product plan 9.1) would reopen it.
--
-- 5. `action` AND `target_type` ARE CHECKED BY FORMAT here, and by enum in Python (`AuditAction`,
--    `AuditTarget` in `modules/audit/service.py`). `noun.verb` and `noun`, lower case, at most 64
--    characters. A closed list in a check constraint was rejected: every later module adds
--    actions, and each would need a migration to alter it.
--
-- 6. THE PAYLOAD IS SMALL AND MEANT FOR CODES ONLY. It never carries secrets, tokens, names,
--    contact details or any message text: only codes, ids, counts and flags. `record` checks
--    the FORMAT before any SQL (flat, at most 8 keys, ASCII codes and ids, no spaces or
--    non-ASCII). That is a format guard, not a content check: a phone number or a short token
--    still looks like a code and passes, so every caller's reviewer must check what goes in.
--    This check is the database's backstop only: a JSON object of at most 2,048 bytes.

-- 7. `target_id uuid not null`. Both first events have a uuid target. A later event with none
--    relaxes this in its own migration.
--
-- 8. THE FOREIGN KEY IS `on delete cascade`, like `business_members`. Nothing deletes a business
--    in M0 except test cleanup and `postgres`. Deleting one deletes its history. Retention and
--    deletion controls are M4 (product plan 11); the owner confirmed this for now.
--
-- Policies read `business_members`, whose SELECT policy reads only its own `user_id`, so there
-- is no policy cycle (ADR-019 1). Do not add a creator clause or a `businesses` lookup here.
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement.

create table public.audit_events (
  id uuid primary key default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  actor_user_id uuid not null default auth.uid(),
  action text not null
    constraint audit_events_action_check check (
      char_length(action) <= 64 and action ~ '^[a-z][a-z_]*\.[a-z][a-z_]*$'),
  target_type text not null
    constraint audit_events_target_type_check check (
      char_length(target_type) <= 64 and target_type ~ '^[a-z][a-z_]*$'),
  target_id uuid not null,
  payload jsonb not null default '{}'::jsonb
    constraint audit_events_payload_check check (
      jsonb_typeof(payload) = 'object' and octet_length(payload::text) <= 2048),
  created_at timestamptz not null default now()
);

create index audit_events_business_id_created_at_idx
  on public.audit_events (business_id, created_at);

alter table public.audit_events enable row level security;
alter table public.audit_events force row level security;

create policy audit_events_select on public.audit_events
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy audit_events_insert on public.audit_events
  for insert to authenticated
  with check (
    actor_user_id = (select auth.uid())
    and business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

grant select on public.audit_events to authenticated;
grant insert (business_id, action, target_type, target_id, payload)
  on public.audit_events to authenticated;

comment on table public.audit_events is
  'Append-only history of a business (T010). Rows are written by the audit module in the '
  'caller''s transaction and never change: no UPDATE, DELETE or TRUNCATE is granted. The '
  'server makes id, actor_user_id and created_at. A payload holds codes, ids, counts and '
  'flags only, never names, contact details, secrets or message text.';

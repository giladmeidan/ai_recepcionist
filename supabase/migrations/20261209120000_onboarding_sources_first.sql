-- T223: the setup starts with the owner's website and files, and how the receptionist
-- speaks is set on its own screen, no longer in a step (`docs/plan/setup-ux-plan.md`
-- 4.1; owner decisions 1 and 4, approved 2026-12-09, including the rewrite of existing
-- sessions below). One purpose: the states of `onboarding_sessions`.
--
-- 1. THE STATES, in order: `sources`, `discovery`, `review`, `ready` (`created` is not
--    stored). `preferences` goes; a new session starts in `sources` (the column default,
--    and the API's `FIRST`).
--
-- 2. EXISTING SESSIONS ARE REWRITTEN, before the check is narrowed:
--    - `preferences` -> `review`: one step before publish, where the owner reviews what
--      is still missing (the preferences are now set on the settings screen);
--    - `discovery` with no row in `onboarding_messages` (the owner never answered a
--      question) -> `sources`: the sources step comes first now, and nothing was said;
--    - every other session keeps its state. An old `sources` is after discovery in the
--      old order: it stays, and "ממשיכים" there goes to `discovery`, which asks only what
--      is missing.
--    `updated_by` is cleared (no person made the change) and `updated_at` moves, so an
--    open question that was standing is read again.
--
-- 3. THE AUDIT ROW IS WRITTEN HERE, BY AN INSERT, AND THIS IS THE ONE EXCEPTION to "every
--    audit event is written by the audit module's `record()`" (`.claude/rules/database.md`).
--    `record()` runs in a caller's user transaction with `auth.uid()` and a membership
--    that the policy checks; a migration is SQL as `postgres` with neither, and a Python
--    backfill would be a deploy step of its own. So each moved session gets ONE
--    `audit_events` row with the five columns `record()` writes (`business_id`, `action`,
--    `target_type`, `target_id`, `payload`), the actor NULL (allowed since T206, for work
--    no person did), and a payload that obeys `record()`'s format rules (at most 8 keys,
--    snake_case keys, a value that is a short ASCII code, an integer or a boolean, never
--    text): `{"from": <state>, "to": <state>, "migration": true}`, as `onboarding.state_moved`
--    on target `onboarding_session` whose id is the business's. A session that is not
--    moved gets no row. `created_at` is the server's.
--
-- No grant changes: `onboarding_sessions` stays as T203 made it, with nothing for
-- `aibos_job` (no job reads or writes it). Nothing here is cluster-wide: no role, no
-- membership, no database-level statement.

with moved as (
  select
    s.business_id,
    s.state as from_state,
    case s.state when 'preferences' then 'review' else 'sources' end as to_state
  from public.onboarding_sessions s
  where s.state = 'preferences'
    or (
      s.state = 'discovery'
      and not exists (
        select 1 from public.onboarding_messages m
        where m.business_id = s.business_id
      )
    )
),
changed as (
  update public.onboarding_sessions s
  set state = moved.to_state,
      updated_by = null,
      updated_at = clock_timestamp()
  from moved
  where s.business_id = moved.business_id
  returning s.business_id
)
insert into public.audit_events
  (business_id, actor_user_id, action, target_type, target_id, payload)
select
  moved.business_id,
  null,
  'onboarding.state_moved',
  'onboarding_session',
  moved.business_id,
  jsonb_build_object(
    'from', moved.from_state, 'to', moved.to_state, 'migration', true)
from moved
join changed using (business_id);

alter table public.onboarding_sessions
  drop constraint onboarding_sessions_state_check;

alter table public.onboarding_sessions
  add constraint onboarding_sessions_state_check check (
    state in ('sources', 'discovery', 'review', 'ready'));

alter table public.onboarding_sessions
  alter column state set default 'sources';

-- T224: the setup runs in chapters (`docs/plan/setup-ux-plan.md` section 2). One purpose:
-- two columns on `onboarding_sessions`, `chapter` and `passed`. Approved by the
-- orchestrator under the owner's standing approval of 2026-12-10 for T224 (it only adds
-- columns and backfills existing setup sessions), including the backfill below.
--
-- 1. `chapter` is STORED, never guessed: the chapter the owner is in. One of the eight
--    keys, not null, default `sources` (a new session starts there, like the state). It
--    always agrees with `state` (a check): `sources`, `review` and `ready` are their own
--    states, and the five asking chapters (`business`, `hours`, `services`, `policies`,
--    `later`) are all in `discovery`. The rule that says which chapter asks which
--    requirement is code (`modules/onboarding/chapters.py`), not SQL.
--
-- 2. EXISTING SESSIONS get their chapter from their state: `sources` -> `sources`,
--    `discovery` -> `business`, `review` -> `review`, `ready` -> `ready`. Rejected: "the
--    first chapter that still has something to ask": coverage is Python, and a Python
--    backfill is a deploy step of its own. A discovery session lands in `business`, which
--    shows its question or its end card, and "ממשיכים" skips the chapters that are done.
--    The backfill writes every existing row; it moves nothing (no state changes), so it
--    writes no audit row, and leaves `updated_at` and `updated_by` alone.
--
-- 3. `passed` holds the requirements the owner went past on purpose with "ממשיכים" (the
--    optional questions of a chapter): never asked again, still missing, listed on the
--    publish chapter. It has `skipped`'s shape checks (a well-formed catalog id each, at
--    most 100, no null, none empty, none with a comma) and NEVER OVERLAPS `skipped`: a
--    requirement is put off or passed, not both.
--
-- No grant or policy changes: `onboarding_sessions` keeps its table-level SELECT, INSERT
-- and UPDATE for `authenticated` and its per-row membership policies, and nothing for
-- `aibos_job`. Nothing here is cluster-wide: no role, no membership, no database-level
-- statement.

alter table public.onboarding_sessions
  add column chapter text not null default 'sources'
    constraint onboarding_sessions_chapter_check check (
      chapter in (
        'sources', 'business', 'hours', 'services', 'policies', 'later', 'review',
        'ready')),
  add column passed text[] not null default '{}'
    constraint onboarding_sessions_passed_check check (
      coalesce(array_ndims(passed), 1) = 1
      and cardinality(passed) <= 100
      and array_position(passed, null) is null
      and array_position(passed, '') is null
      and array_to_string(passed, ',')
        ~ '^([a-z][a-z0-9_]*(\.[a-z0-9_]+)+(,[a-z][a-z0-9_]*(\.[a-z0-9_]+)+)*)?$'
      and array_to_string(passed, ',') !~ '[^,]{101}'
      and char_length(array_to_string(passed, ','))
        - char_length(replace(array_to_string(passed, ','), ',', ''))
        = greatest(cardinality(passed) - 1, 0));

update public.onboarding_sessions
set chapter = case state
  when 'discovery' then 'business'
  when 'review' then 'review'
  when 'ready' then 'ready'
  else 'sources'
end;

alter table public.onboarding_sessions
  add constraint onboarding_sessions_chapter_state_check check (
    case chapter
      when 'sources' then state = 'sources'
      when 'review' then state = 'review'
      when 'ready' then state = 'ready'
      else state = 'discovery'
    end),
  add constraint onboarding_sessions_passed_skipped_check check (
    not (passed && skipped));

comment on column public.onboarding_sessions.chapter is
  'The chapter the owner is in (T224): sources, business, hours, services, policies, later, review or ready. Always agrees with `state`.';
comment on column public.onboarding_sessions.passed is
  'The requirements the owner passed on purpose with "ממשיכים" (T224): never asked again, still missing. Never overlaps `skipped`.';

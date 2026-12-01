-- T104 stage 2: `public.llm_calls`, one row per model call a business caused.
--
-- The columns are `LLMCallRecord` (apps/api/src/aibos_api/modules/llm/calls.py), which is
-- what ADR-008 asks the table to hold: provider, model asked for and model reported, prompt
-- version, purpose, business and conversation, token counts, cost, latency, outcome, stop
-- reason, provider request id. NO prompt text, message, tool input, response text or error
-- body is stored, here or anywhere (the record never has them); a column for them would
-- put customer and business text in a table with no retention control (M4).
--
-- Decisions (owner and orchestrator answers to Open question 3, 2026-12-01). Each is pinned
-- by `tests/integration/test_llm_calls.py` or the tenant-isolation suite.
--
-- 1. SAME SHAPE AS `audit_events` (T010). Append-only through grants: `authenticated`
--    holds SELECT and a column-level INSERT and nothing else (no UPDATE, DELETE or
--    TRUNCATE grant, and no such policy). A trigger was rejected for the reasons in
--    `audit_events`' migration (self-check rule T6, no business rules in triggers).
--
-- 2. ANY MEMBER MAY INSERT, A `viewer` INCLUDED, because any member can cause a model call
--    (Q3a). The insert policy checks membership only, no role: a role check would make a
--    viewer's chat turn fail to record its cost. SELECT is limited to members, as on every
--    tenant table (ADR-019 membership subquery; no cycle, `business_members` reads only
--    its own `user_id`).
--
-- 3. THE SERVER MAKES `id` AND `created_at` (T052's pattern). `authenticated`'s INSERT is a
--    column grant on every other column, so naming `id` is 42501 whether or not the id
--    exists, and a held id reveals nothing; `created_at` cannot be backdated. There is no
--    `actor_user_id`: who triggered a call is not part of the record ADR-008 asks for, and
--    a column nothing reads is surface (audit_events holds the actor of a change).
--
-- 4. NO GRANT AND NO POLICY FOR `aibos_job`. A job reaches a tenant table only with a
--    grant its task asks for (ADR-020, `.claude/rules/database.md`); a job that calls a
--    model is a follow-up row. The job matrix and the self-check classify the table for
--    that role as "holds nothing".
--
-- 5. THE FOREIGN KEY IS `on delete cascade`, like `audit_events`: deleting a business
--    deletes its cost rows. Retention and deletion controls are M4 (product plan 11).
--
-- 6. `conversation_id` HAS NO FOREIGN KEY: there is no conversations table yet (T105). The
--    task that adds it may add the constraint in its own migration.
--
-- 7. CHECKS ARE FORMAT AND RANGE, not a closed list: `outcome` is a lower-case code (the
--    Python `Outcome` literal is the list; a new code needs no migration), the counts, the
--    cost and the latency are not negative, the text columns are short.
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement.

create table public.llm_calls (
  id uuid primary key default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  conversation_id uuid,
  provider text not null
    constraint llm_calls_provider_check check (
      char_length(provider) between 1 and 64),
  requested_model text not null
    constraint llm_calls_requested_model_check check (
      char_length(requested_model) between 1 and 128),
  reported_model text
    constraint llm_calls_reported_model_check check (
      char_length(reported_model) between 1 and 128),
  prompt_version text not null
    constraint llm_calls_prompt_version_check check (
      char_length(prompt_version) between 1 and 128),
  purpose text not null
    constraint llm_calls_purpose_check check (
      char_length(purpose) between 1 and 128),
  input_tokens integer not null
    constraint llm_calls_input_tokens_check check (input_tokens >= 0),
  output_tokens integer not null
    constraint llm_calls_output_tokens_check check (output_tokens >= 0),
  cache_read_tokens integer not null
    constraint llm_calls_cache_read_tokens_check check (cache_read_tokens >= 0),
  cache_creation_tokens integer not null
    constraint llm_calls_cache_creation_tokens_check check (cache_creation_tokens >= 0),
  cost_usd numeric not null
    constraint llm_calls_cost_usd_check check (cost_usd >= 0),
  latency_ms integer not null
    constraint llm_calls_latency_ms_check check (latency_ms >= 0),
  outcome text not null
    constraint llm_calls_outcome_check check (
      char_length(outcome) <= 64 and outcome ~ '^[a-z][a-z_]*$'),
  stop_reason text
    constraint llm_calls_stop_reason_check check (
      char_length(stop_reason) between 1 and 64),
  provider_request_id text
    constraint llm_calls_provider_request_id_check check (
      char_length(provider_request_id) between 1 and 128),
  created_at timestamptz not null default now()
);

create index llm_calls_business_id_created_at_idx
  on public.llm_calls (business_id, created_at);

alter table public.llm_calls enable row level security;
alter table public.llm_calls force row level security;

create policy llm_calls_select on public.llm_calls
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

create policy llm_calls_insert on public.llm_calls
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

grant select on public.llm_calls to authenticated;
grant insert (
  business_id, conversation_id, provider, requested_model, reported_model,
  prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens,
  cache_creation_tokens, cost_usd, latency_ms, outcome, stop_reason, provider_request_id
) on public.llm_calls to authenticated;

comment on table public.llm_calls is
  'One row per model call a business caused (T104, ADR-008): provider, models, prompt '
  'version, purpose, conversation, token counts, cost, latency, outcome, stop reason and '
  'provider request id. Never any prompt, message, tool input or response text. Written '
  'by the llm module''s database sink in its own short transaction under the caller''s '
  'RLS session; append-only: no UPDATE, DELETE or TRUNCATE is granted. The server makes '
  'id and created_at.';

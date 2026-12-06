-- T206 step 2: `knowledge_sources` and `documents` (what the owner uploaded and its text), the
-- job role's first writes (ADR-020 decision 6, the owner's yes of 2026-12-06: exactly these
-- grants, residual accepted until T043), a nullable actor on `audit_events` for the job, and
-- `proposals.note`. The bytes themselves are in Storage (migration `documents_storage`).
--
-- Decisions (the brief's and ADR-026's). Each is pinned by a test in
-- `tests/integration/test_sources_routes.py` or the tenant-isolation suite.
--
-- 1. KEYS START WITH `business_id` (ADR-022 decision 2): `(business_id, id)`, so an `id` held in
--    another business answers nothing and no column grants are needed for `authenticated`.
--
-- 2. `knowledge_sources`, ONE ROW PER UPLOAD (`website` is allowed for T207). `authenticated`
--    holds SELECT, INSERT and UPDATE (UPDATE: queue it again), never DELETE: deleting a document
--    is KA-9, out of scope. The API only ever inserts `queued`; like `proposals` (ADR-024
--    decision 2) the database cannot tell a caller's role, so the service is the other guard.
--    `storage_path` is GENERATED (`<business id>/<source id>`): nobody chooses it, so a row
--    never points at another business's object, and the Storage policy and this column agree
--    by construction. The same bytes are one source: `(business_id, sha256)` is unique.
--
-- 3. `documents`, THE TEXT OF ONE PAGE, kept for provenance (KA-4): its number (or a URL, T207)
--    and its position. Rows never change: SELECT and INSERT only, no UPDATE or DELETE policy
--    (`APPEND_ONLY` in the self-check). A page with no text at all is not stored; the source
--    counts it in `pages_without_text`.
--
-- 4. THE JOB ROLE'S GRANTS ARE EXACTLY QUESTION 1's (owner, 2026-12-06), and nothing else:
--    SELECT on `knowledge_sources`, `documents`, the seven Brain tables and `proposals`;
--    UPDATE of status, failure, counts and times on `knowledge_sources`; INSERT into
--    `proposals` and UPDATE of `status` and `decided_at` (the `superseded` decision, no
--    person); INSERT into `llm_calls`; INSERT into `audit_events`. Every job policy is the
--    one shape of ADR-020 decision 2, `business_id = (select private.job_business_id())`,
--    EXCEPT the two on `proposals`, which add what the owner approved (review fix R2, S3;
--    ADR-020 note, ADR-026):
--    - INSERT: source `file` or `website` only, `status` `proposed`, and no person
--      (`created_by`, `decided_by`) and no `before` or `after`. The column grant leaves
--      out `status`, `created_by`, `decided_by`, `before`, `after` and `change_id` as well.
--    - UPDATE: only a row that is `proposed` and from `file` or `website`, and only to
--      `superseded` with no `decided_by`. So a person's `rejected`, `approved` or `undone`
--      row can never be touched, a `superseded` row cannot be reopened, and the
--      `decided_at` of a decided row cannot be rewritten.
--    - a job INSERT or UPDATE names the same columns a user does for `audit_events` and
--      `llm_calls`; `id` and `created_at` are the server's.
--    The residual stays: code on an `aibos_api` connection can `SET ROLE aibos_job`, set a
--    business and its marker, and do exactly this for any business (ADR-020 decision 6).
--
-- 5. `audit_events.actor_user_id` MAY BE NULL, for the job only (ADR-020 decision 3): a job has
--    no `auth.uid()`, so its column default is NULL (the defaults of `actor_user_id` and
--    `proposals.created_by` are `auth.uid()` spelled out, see below). A user's insert policy is unchanged and
--    still demands `actor_user_id = auth.uid()`, which is never true for NULL.
--
-- 6. `proposals.note`: a short code a file suggestion may carry (`policy_without_topic`).
--
-- Nothing here is cluster-wide: no role, no membership, no database-level statement.

create table public.knowledge_sources (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  kind text not null
    constraint knowledge_sources_kind_check check (kind in ('file', 'website')),
  -- A cleaned file name (no path, control or bidi marks) or, for a website, its host.
  name text not null
    constraint knowledge_sources_name_check check (
      name ~ '^\S([^\r\n]*\S)?$' and char_length(name) <= 300),
  file_type text
    constraint knowledge_sources_file_type_check check (
      file_type in ('pdf', 'docx', 'txt', 'csv')),
  size_bytes bigint
    constraint knowledge_sources_size_bytes_check check (
      size_bytes between 1 and 10485760),
  sha256 text
    constraint knowledge_sources_sha256_check check (sha256 ~ '^[0-9a-f]{64}$'),
  storage_path text generated always as (
    case when kind = 'file' then business_id::text || '/' || id::text end) stored,
  status text not null default 'queued'
    constraint knowledge_sources_status_check check (
      status in ('queued', 'reading', 'done', 'failed')),
  failure_code text
    constraint knowledge_sources_failure_code_check check (
      failure_code ~ '^[a-z][a-z_]*$' and char_length(failure_code) <= 64),
  pages integer not null default 0
    constraint knowledge_sources_pages_check check (pages between 0 and 100000),
  characters integer not null default 0
    constraint knowledge_sources_characters_check check (
      characters between 0 and 10000000),
  pages_without_text integer not null default 0
    constraint knowledge_sources_pages_without_text_check check (
      pages_without_text >= 0),
  -- What the reading found: new suggestions, facts the Brain or a waiting suggestion
  -- already holds, facts dropped by the code's checks, facts over the caps, and facts
  -- an owner rejected before.
  suggested_count integer not null default 0
    constraint knowledge_sources_suggested_count_check check (
      suggested_count between 0 and 100000),
  known_count integer not null default 0
    constraint knowledge_sources_known_count_check check (
      known_count between 0 and 100000),
  dropped_count integer not null default 0
    constraint knowledge_sources_dropped_count_check check (
      dropped_count between 0 and 100000),
  over_cap_count integer not null default 0
    constraint knowledge_sources_over_cap_count_check check (
      over_cap_count between 0 and 100000),
  rejected_before_count integer not null default 0
    constraint knowledge_sources_rejected_before_count_check check (
      rejected_before_count between 0 and 100000),
  created_by uuid default auth.uid(),
  created_at timestamptz not null default clock_timestamp()
    constraint knowledge_sources_created_at_check check (isfinite(created_at)),
  -- Moved by whoever changes the row; "stalled" is a queued or reading row that this has
  -- not moved for 15 minutes.
  updated_at timestamptz not null default clock_timestamp()
    constraint knowledge_sources_updated_at_check check (isfinite(updated_at)),
  started_at timestamptz
    constraint knowledge_sources_started_at_check check (isfinite(started_at)),
  finished_at timestamptz
    constraint knowledge_sources_finished_at_check check (isfinite(finished_at)),
  primary key (business_id, id),
  constraint knowledge_sources_sha256_key unique (business_id, sha256),
  constraint knowledge_sources_failed_check check (
    (status = 'failed') = (failure_code is not null)),
  constraint knowledge_sources_pages_without_text_le_check check (
    pages_without_text <= pages),
  -- A file has its type, size and hash and at least a page and a character (the limits of
  -- KA-3 are the API's; the bounds here hold on the stored data); a website has none of
  -- the three.
  constraint knowledge_sources_file_check check (
    (kind = 'file') = (file_type is not null and size_bytes is not null
                       and sha256 is not null)
    and (kind = 'file' or (file_type is null and size_bytes is null
                           and sha256 is null))
    and (kind <> 'file' or (pages between 1 and 60000
                            and characters between 1 and 60000)))
);

-- The list of a business, newest first.
create index knowledge_sources_newest_idx
  on public.knowledge_sources (business_id, created_at desc, id);

create table public.documents (
  id uuid not null default gen_random_uuid(),
  business_id uuid not null
    references public.businesses (id) on delete cascade,
  source_id uuid not null,
  -- The order of the pages in the source, from 1.
  position integer not null
    constraint documents_position_check check (position between 1 and 100000),
  -- A file's page number, or the address of a page of a website (T207), never both.
  page_number integer
    constraint documents_page_number_check check (page_number between 1 and 100000),
  page_url text
    constraint documents_page_url_check check (
      page_url ~ '^\S+$' and char_length(page_url) <= 2000),
  text text not null
    constraint documents_text_check check (char_length(text) between 1 and 60000),
  created_at timestamptz not null default now(),
  primary key (business_id, id),
  constraint documents_source_fkey foreign key (business_id, source_id)
    references public.knowledge_sources (business_id, id) on delete cascade,
  constraint documents_position_key unique (business_id, source_id, position),
  constraint documents_place_check check (
    (page_number is not null) <> (page_url is not null))
);

alter table public.knowledge_sources enable row level security;
alter table public.knowledge_sources force row level security;
alter table public.documents enable row level security;
alter table public.documents force row level security;

-- Users: the ADR-019 membership shape, on every policy.
create policy knowledge_sources_select on public.knowledge_sources
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy knowledge_sources_insert on public.knowledge_sources
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy knowledge_sources_update on public.knowledge_sources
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
create policy documents_select on public.documents
  for select to authenticated
  using (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );
create policy documents_insert on public.documents
  for insert to authenticated
  with check (
    business_id in (
      select m.business_id from public.business_members m
      where m.user_id = (select auth.uid())
    )
  );

grant select, insert, update on public.knowledge_sources to authenticated;
grant select, insert on public.documents to authenticated;

-- Decision 6.
alter table public.proposals
  add column note text
    constraint proposals_note_check check (
      note ~ '^[a-z][a-z_]*$' and char_length(note) <= 64);

-- The job role (decision 4). One policy shape, ADR-020 decision 2.
create policy knowledge_sources_select_job on public.knowledge_sources
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy knowledge_sources_update_job on public.knowledge_sources
  for update to aibos_job
  using (business_id = (select private.job_business_id()))
  with check (business_id = (select private.job_business_id()));
create policy documents_select_job on public.documents
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy business_locations_select_job on public.business_locations
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy business_hours_select_job on public.business_hours
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy services_select_job on public.services
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy employees_select_job on public.employees
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy policies_select_job on public.policies
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy faqs_select_job on public.faqs
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy preferences_select_job on public.preferences
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
create policy proposals_select_job on public.proposals
  for select to aibos_job
  using (business_id = (select private.job_business_id()));
-- `proposals` is the one table whose job policies are NARROWER than the one shape
-- (decision 4): a suggestion from a file or a website, `proposed`, with no person and no
-- before or after; and an open one of the same two sources closed as `superseded`.
create policy proposals_insert_job on public.proposals
  for insert to aibos_job
  with check (
    business_id = (select private.job_business_id())
    and source in ('file', 'website')
    and status = 'proposed'
    and created_by is null and decided_by is null
    and before is null and after is null
  );
create policy proposals_update_job on public.proposals
  for update to aibos_job
  using (
    business_id = (select private.job_business_id())
    and status = 'proposed' and source in ('file', 'website')
  )
  with check (
    business_id = (select private.job_business_id())
    and status = 'superseded' and source in ('file', 'website')
    and decided_by is null
  );
create policy llm_calls_insert_job on public.llm_calls
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));
create policy audit_events_insert_job on public.audit_events
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));

grant select on
  public.knowledge_sources, public.documents, public.business_locations,
  public.business_hours, public.services, public.employees, public.policies,
  public.faqs, public.preferences, public.proposals
  to aibos_job;
grant update (
  status, failure_code, suggested_count, known_count, dropped_count, over_cap_count,
  rejected_before_count, started_at, finished_at, updated_at
) on public.knowledge_sources to aibos_job;
grant insert (
  business_id, id, kind, entry_id, source, suggested, match_key, source_name,
  source_place, quote, source_date, source_date_kind, confidence, note
) on public.proposals to aibos_job;
grant update (status, decided_at) on public.proposals to aibos_job;
grant insert (
  business_id, conversation_id, provider, requested_model, reported_model,
  prompt_version, purpose, input_tokens, output_tokens, cache_read_tokens,
  cache_creation_tokens, cost_usd, latency_ms, outcome, stop_reason, provider_request_id
) on public.llm_calls to aibos_job;
grant insert (business_id, action, target_type, target_id, payload)
  on public.audit_events to aibos_job;

-- Decision 5. The two defaults below are `auth.uid()` written out with `pg_catalog`
-- names only: a default is run with the INSERTING role's privileges, the job role has no
-- USAGE on schema `auth` (it cannot be granted: the schema is Supabase's), so with
-- `default auth.uid()` a job's insert would be refused before it started. The text is the
-- function's own body (Supabase Auth, `auth.uid()`), so a user's row gets the same value.
alter table public.audit_events alter column actor_user_id drop not null;
alter table public.audit_events alter column actor_user_id set default (
  coalesce(
    nullif(pg_catalog.current_setting('request.jwt.claim.sub', true), ''),
    (nullif(pg_catalog.current_setting('request.jwt.claims', true), '')
       ::pg_catalog.jsonb ->> 'sub')
  )::pg_catalog.uuid
);
alter table public.proposals alter column created_by set default (
  coalesce(
    nullif(pg_catalog.current_setting('request.jwt.claim.sub', true), ''),
    (nullif(pg_catalog.current_setting('request.jwt.claims', true), '')
       ::pg_catalog.jsonb ->> 'sub')
  )::pg_catalog.uuid
);

comment on table public.knowledge_sources is
  'One row per uploaded document (T206) or, later, per website (T207): its type, size, hash, '
  'status and what reading it found. The bytes are in Storage, bucket documents, at '
  'storage_path. Never deleted by a route (KA-9).';
comment on table public.documents is
  'The text of one page of a source, kept for provenance (T206, KA-4). Rows never change.';

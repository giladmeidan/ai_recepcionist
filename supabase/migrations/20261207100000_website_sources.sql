-- T207 step 2: a website as a knowledge source (ADR-027), and the job role's second set of
-- writes (ADR-020 decision 6, the owner's yes of 2026-12-07, question 2: exactly these
-- grants, residual accepted until T043). Nothing here is cluster-wide: no role, no
-- membership, no database-level statement.
--
-- 1. `knowledge_sources` gains three columns:
--    - `address`: the normal address the owner gave (`https://host/path`), a website's only
--      (the check below says kind and address go together). The job reads it; the queue's
--      payload never holds it (ADR-016: the library logs a job's arguments).
--    - `pages_not_read`: pages the reading found in scope and did not read (limits,
--      errors, robots.txt). A file's is 0.
--    - `suggested_kinds`: what a done reading suggested, kind to count (`{"service": 4}`),
--      for the setup chat's bubble. `{}` until the source is done. Bounded on the stored
--      data, not only by the job's own numbers.
--    A website's `pages` counts every page it read, as a file's does, including the ones
--    with no text, which are not stored (`pages_without_text`, the same check).
--
-- 2. The job role may now INSERT the pages of a website into `documents` (column grant:
--    business, source, position, page address and text; a job names no `page_number`) and
--    UPDATE `pages`, `characters`, `pages_without_text`, `pages_not_read` and
--    `suggested_kinds` on `knowledge_sources`, besides T206's columns. It still cannot
--    UPDATE or DELETE a document, nor DELETE or INSERT a source. Both policies are the one
--    shape of ADR-020 decision 2. The residual grows by exactly this: code on an
--    `aibos_api` connection can `SET ROLE aibos_job`, name a business and write these two
--    things for it.
--    A job's page always names a source of its own business: the foreign key
--    `(business_id, source_id)` of T206 decides that, not the policy.

alter table public.knowledge_sources
  add column address text
    constraint knowledge_sources_address_check check (
      address ~ '^https?://[^\s/]+(/\S*)?$' and char_length(address) <= 2000),
  add column pages_not_read integer not null default 0
    constraint knowledge_sources_pages_not_read_check check (
      pages_not_read between 0 and 100000),
  add column suggested_kinds jsonb not null default '{}'::jsonb
    constraint knowledge_sources_suggested_kinds_check check (
      jsonb_typeof(suggested_kinds) = 'object'
      and octet_length(suggested_kinds::text) <= 500);

-- A website has an address and a file has none.
alter table public.knowledge_sources
  add constraint knowledge_sources_address_kind_check check (
    (kind = 'website') = (address is not null));

create policy documents_insert_job on public.documents
  for insert to aibos_job
  with check (business_id = (select private.job_business_id()));

grant insert (business_id, source_id, position, page_url, text)
  on public.documents to aibos_job;
grant update (pages, characters, pages_without_text, pages_not_read, suggested_kinds)
  on public.knowledge_sources to aibos_job;

comment on column public.knowledge_sources.address is
  'A website source''s address, normal form (T207). Null for a file.';
comment on column public.knowledge_sources.suggested_kinds is
  'What a done reading suggested: Brain kind to count (T207). {} until done.';

-- T378 step 3: a document goes from the browser straight to file storage of any vendor that
-- speaks the S3 protocol (ADR-049, which replaces ADR-026 decision 5). The API writes the
-- source as `uploading` and signs one upload; the worker measures, hashes and reads the file.
-- Nothing here is cluster-wide: no role, no membership, no database-level statement.
--
-- 1. `knowledge_sources.status` also takes `uploading`: a file whose upload was started and not
--    said to be finished.
--
-- 2. A file's hash, pages and characters are known only after the worker has read it, so
--    `knowledge_sources_file_check` asks for type, size, hash and at least a page and a
--    character of a file only when it is `done`. The upper bounds hold in every state. A
--    website never has type, size or hash, and is never `uploading`.
--
-- 3. The same bytes are one LIVE source: `(business_id, sha256)` is unique only where the
--    source has not failed, so a failed document is read again as a new row. The index keeps
--    the constraint's name, which the API's code reads from the error.
--
-- 4. The job role (ADR-020; the owner's yes of 2027-01-01 for `page_number`): the worker now
--    writes what it measured on the source (`file_type`, `size_bytes`, `sha256`) and the pages
--    of a file, so it may also name `documents.page_number`. Policies are unchanged.
--
-- 5. The old way in is closed: nobody uploads into Supabase's bucket `documents` any more.
--    Originals already there stay, and nothing reads them.

alter table public.knowledge_sources
  drop constraint knowledge_sources_status_check,
  add constraint knowledge_sources_status_check check (
    status in ('uploading', 'queued', 'reading', 'done', 'failed'));

alter table public.knowledge_sources
  drop constraint knowledge_sources_file_check,
  add constraint knowledge_sources_file_check check (
    case kind
      when 'file' then
        pages <= 60000 and characters <= 60000
        and (status <> 'done'
             or (file_type is not null and size_bytes is not null and sha256 is not null
                 and pages >= 1 and characters >= 1))
      else
        file_type is null and size_bytes is null and sha256 is null
        and status <> 'uploading'
    end);

alter table public.knowledge_sources drop constraint knowledge_sources_sha256_key;
create unique index knowledge_sources_sha256_key
  on public.knowledge_sources (business_id, sha256) where status <> 'failed';

grant update (file_type, size_bytes, sha256) on public.knowledge_sources to aibos_job;
grant insert (page_number) on public.documents to aibos_job;

drop policy documents_objects_insert on storage.objects;

comment on table public.knowledge_sources is
  'One row per uploaded document (T206) or website (T207): its type, size, hash, status and '
  'what reading it found. A file''s bytes are in the file storage at storage_path (T378). '
  'Never deleted by a route (KA-9).';

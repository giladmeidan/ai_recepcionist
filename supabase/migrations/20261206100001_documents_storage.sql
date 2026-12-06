-- T206 step 2: the private Storage bucket `documents` and the policies on `storage.objects`
-- that guard it (KA-4, ADR-026 decision 5). The originals of uploaded documents live at
-- `<business id>/<source id>`; the API writes them WITH THE CALLER'S OWN TOKEN, never a
-- service key (invariant 3), so these policies are the second wall behind the API's role
-- check: Storage is reachable through the gateway directly, and ADR-019's tables are not.
--
-- 1. INSERT only by an owner or administrator of the business named by the path's first
--    segment, and only a path of exactly two uuid segments. NOTHING ELSE: no SELECT, no
--    UPDATE and no DELETE policy. Nothing in the product reads an original yet, and a
--    SELECT right lets a user mint signed addresses (`object/sign`) that outlive their
--    membership (review S2), so reading comes with the task that serves originals from
--    the server (KA-9). No UPDATE means an object is never overwritten (an upsert needs
--    it) and no DELETE that a user never removes one. The first segment is compared as
--    text with `business_members.business_id`, so a path that is not a uuid is simply no
--    match, never a cast error. `objects.name` is written in full: inside the subquery a
--    bare `name` would silently be a column of `business_members` the day one is added.
-- 2. Policies are `to authenticated` and use `(select auth.uid())` (ADR-017). `anon` has
--    none, so it reads and writes nothing even though Supabase grants it table privileges.
-- 3. The bucket is private, limited to 10 MiB and to the four types we sniff.
--
-- Storage's tables belong to Supabase (`supabase_storage_admin`); `postgres` may add policies
-- and a bucket row (checked on the local stack, CLI 3.4.0). The throwaway database the tests
-- build has a stand-in `storage` schema (tests/support/throwaway_db.py), so this file is
-- applied as written everywhere. Nothing here is cluster-wide.

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'documents', 'documents', false, 10485760,
  array[
    'application/pdf',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'text/plain',
    'text/csv'
  ]
)
on conflict (id) do nothing;

create policy documents_objects_insert on storage.objects
  for insert to authenticated
  with check (
    bucket_id = 'documents'
    and objects.name ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    and exists (
      select 1 from public.business_members m
      where m.user_id = (select auth.uid())
        and m.role in ('owner', 'administrator')
        and m.business_id::text = split_part(objects.name, '/', 1)
    )
  );

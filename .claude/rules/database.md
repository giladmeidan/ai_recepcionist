---
paths:
  - "supabase/**"
---
# Database rules

Follow the `db-migration` skill for every change here.

- Every table holding a business's data has `business_id`, RLS enabled, membership-based
  policies for all four operations, and a test in `tests/tenant-isolation`.
- Merged migrations are never edited. Fix forward with a new migration.
- Typed tables are the source of truth for the Business Brain. `proposals` hold suggested
  changes; `knowledge_facts` is only for facts that fit no typed table (ADR-004).
- `snapshots` rows are immutable. Publishing and rollback move a pointer.
- `audit_events` is append-only: no update or delete policy.
- No business rules in triggers or database functions beyond integrity constraints.
- No grants to `anon` or `public` on tenant tables.
- Migrations run as `postgres`, and new tables, sequences and functions are granted to no one
  by default (ADR-017). Grant each one explicitly, in the same migration, to the role that
  needs it (normally `authenticated`), never to `anon`.
  - A new function is executable by nobody until `GRANT EXECUTE`.
  - An extension that `postgres` creates needs its function grants checked.
- A `SECURITY DEFINER` function sets `search_path = ''`, lives outside `public`, and is
  granted only to the role that needs it.
  - Under `search_path = ''`, qualify every relation, type, cast target and function the body
    names, built-in types included (`pg_catalog.uuid`, `::pg_catalog.text`). The session's
    temporary schema is searched first for relation and type names, so an unqualified type can be
    a type a caller planted in `pg_temp`, and its cast would run as the function's owner (T019
    review C1). Test it by planting one.
  - A definer body calls no function that is not itself fully qualified inside, such as
    Supabase's `auth.uid()` and `auth.jwt()` (no `SET search_path`, unqualified `::jsonb` and
    `::uuid`). Read the caller's claims with `pg_catalog.current_setting` and `pg_catalog` types,
    matching `auth.uid()`'s precedence, and test it with a planted `pg_temp` type (T008 review S1).
- Never authorize on `auth.jwt() ->> 'email'` or `phone`: local email confirmation is off, so anyone
  can sign up as any address. Authorize by `auth.uid()` only; match a future invitation by a
  server-issued token (T007 S6).
- Tenant membership policies follow ADR-019: membership through `business_members` by plain
  subquery, and a `SECURITY DEFINER` helper only where a policy cycle (42P17) forces one.
- A Procrastinate upgrade is a schema task: each `CONCURRENTLY` statement of its scripts goes in a migration file of its
  own (`docs/runbooks/large-tables.md`), re-pin the `procrastinate_*` functions, and grant EXECUTE on new ones to
  `aibos_queue`. See `docs/runbooks/job-queue.md`.
- Policies are `to authenticated` and use `(select auth.uid())`. `FORCE ROW LEVEL SECURITY` is
  the default.
- A job reaches a tenant table only through a policy `to aibos_job using (business_id = (select
  private.job_business_id()))` (on `businesses`: `id = ...`), and only with a grant the table's task
  asks for: no job role grant by default (T047, ADR-020). Writes need the owner's yes first: the end
  check does not catch a handler that tampers and restores (ADR-020 Decision 6; since T043 only code on the
  worker's login can, ADR-044 D6).
- Who may call what (T043, ADR-044): a new job grant goes to `aibos_job` as above. Nothing goes to `aibos_api` that only
  the worker calls: a lookup that runs before a business is chosen or across businesses (the period close's, the
  collection's, the webhook's) is a `SECURITY DEFINER` function with EXECUTE for `aibos_worker`, revoked from PUBLIC and
  `aibos_api`, and the self-check pins it. `aibos_api` holds `authenticated` and nothing else; never grant it, or
  `authenticated`, either job role. A secret the job reads is never a table SELECT policy: use a definer function bound to
  `private.job_business_id()` that names the connection and the purpose (`private.job_channel_token`, ADR-044 D7;
  `integration_credentials` is next).
- Old data is deleted only by the `private.retention_*` functions and `private.erase_customer` (T384, ADR-053): no role gets
  DELETE for it. A migration that adds a table with a customer's data adds it there too. Code that pins a snapshot (a chat, a
  run) calls `snapshots.hold_snapshots` first, in the same transaction.
- A waiting request that is over goes by `private.waitlist_*` (T394): the job roles get no right on `diary_waitlist`, and
  members delete by their own policy.
- User data access goes through `identity.user_session_scope`. `session_scope` alone has no
  privilege on tenant tables.
- Temporary tables only `ON COMMIT DROP`. No large objects, and no tenant data in `NOTIFY`.
- Apply migrations to the shared local stack with `supabase migration up`, never a reset. A
  migration from a branch whose timestamp is older than one already applied needs
  `supabase migration up --include-all`. A fresh-database proof is the pull request's CI run.
- Several tasks may write a migration at the same time, on different tables. They are applied and merged one at a time. What counts as
  different, and who compares: `docs/process/workflow.md`, "Working in parallel", rule 2.
- `audit_events` is written only through `aibos_api.modules.audit.record`; no module writes it
  with its own SQL. A payload holds codes, ids, counts and flags only; `record`'s format check does
  not keep out phone numbers, names or tokens, so the caller's reviewer checks what goes in (T010).
  One exception: a migration that rewrites rows no person changed inserts its audit rows itself
  (`record` needs `auth.uid()` and a membership, which SQL as `postgres` lacks): `record`'s five
  columns, actor null, a payload within its format, commented in the file as the exception
  (T223, `20261209120000_onboarding_sources_first.sql`). The second exception:
  `private.erase_customer` (T384, ADR-053), one row `customer.erased` with counts only, as no member asks for it in the app.
  Nothing else writes `audit_events` by hand.
- A tenant-isolation `REGISTRY` entry with `absent_on` means the table must be absent on that
  target. Remove the tolerance in the same change that the merge window applies (T010).
- Views, materialized views, partitioned tables and foreign tables in our schemas are findings of the tenant-isolation self-check (T009) until the harness is taught them. Rewrite rules on a tenant table are findings too.

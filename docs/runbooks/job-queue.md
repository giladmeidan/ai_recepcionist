# Runbook: the job queue's schema, migrations and status (T019, ADR-018)

For whoever changes the queue's database objects or looks at a job. The code side is in
`apps/api/README.md` ("Job queue") and `docs/references/job-queue.md`.

## 1. How a queue migration reaches the shared local database

The queue lives in the schema `procrastinate` (Procrastinate 3.12.0's own SQL, unmodified) plus
the role `aibos_queue`. Both arrive through two files in `supabase/migrations`:
`*_queue_role.sql` and `*_procrastinate_schema.sql`.

- **A fresh database** (CI's `make up` is a fresh `supabase start`) applies them in order. That is
  the proof that a clean clone works.
- **The shared local stack** (every worktree uses one) is never reset. Apply a new migration with
  `pnpm exec supabase --agent no migration up`, from the worktree that holds the file, with Node 24.
  If the file's timestamp is older than one already applied, use `migration up --include-all`.
  A second `migration up` must say "Local database is up to date" and apply nothing.
- **Roles are cluster-wide.** `aibos_api` becomes a member of `aibos_queue` the moment the
  migration is applied, and every branch's tests see it. Apply it only in the window the
  orchestrator grants right before merge; tests until then use throwaway roles and schemas
  (`tests/integration/test_job_queue.py`). Never `make down`, `db reset` or `migration repair`.
- **The window run.** After `migration up` in the window, run
  `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration -rs` and expect zero skips from the
  queue tests. Without that variable the cases that need the real objects skip (with a reason)
  while the real `procrastinate` schema is absent; with it, or with `CI` set (GitHub does), a
  missing schema is a failure, so a migration that did not apply cannot hide behind a skip.
- **If a migration file changes after it was applied**, stop and tell the orchestrator before
  touching migration history. A merged migration is never edited: fix forward.

## 2. How a Procrastinate minor upgrade is written

A minor upgrade is a schema task: a NEW migration, never an edit of a merged one. The merged
`*_procrastinate_schema.sql` keeps Procrastinate 3.12.0's `schema.sql` for good, and
`tests/integration/test_queue_schema.py` pins that copy by SHA-256
(`VERBATIM_3_12_0_SHA256`), so it stays green after the library moves on.

1. Bump the pin (`procrastinate>=3.N,<3.N+1`) and read that version's scripts under
   `procrastinate/sql/migrations/` (`procrastinate schema --migrations-path`).
2. Create `<ts>_procrastinate_upgrade_3_N.sql` (any name matching `*_procrastinate_*.sql` that
   sorts after the schema migration; `later_queue_migrations()` in `test_job_queue.py` finds it).
   Copy the version's pre and post scripts into it, in that order, and start it with
   `set local search_path to procrastinate;`. Each migration file runs in one transaction, so
   write every `CREATE INDEX` and `DROP INDEX` without the concurrent option; it takes a short
   lock on the queue table, which is fine until M4 (revisit then). A test fails if the word
   appears in any migration. The word `procrastinate` must stay the only spelling of the
   schema in the file: the seam replaces it.
3. Re-run the pin loop in that file (copy the `do $$ ... $$` block from the schema migration's
   setup block). `CREATE OR REPLACE FUNCTION` resets a function's `SET` clauses and keeps its
   grants, so every replaced function loses its `search_path`.
4. `GRANT EXECUTE` to `aibos_queue` on every new function, and the table, sequence and type
   rights on anything new. A function that `postgres` creates is executable by nobody.
5. The seam installs the first migration, then every later queue migration in order, into
   each throwaway schema, so the integration tests run against the upgraded schema. Update
   `test_the_library_is_pinned_to_3_12_and_the_migration_names_it` to the new minor, and
   add a test that the new file holds the new version's scripts.
6. The ACL allowlist, the pin test and the function-shape test must pass. They fail on a new
   unpinned function, a missing grant or a grant to anyone else.

## 3. Reading a job's status (operations only)

Never through the API: job ids are sequential and the table has no business filter.

- From code run by an operator: `ProcrastinateJobQueue.job_status(job_id)` on an opened adapter.
- From `psql` as `postgres`, in the local container:
  `docker exec -i supabase_db_ai_recepcionist psql -U postgres -c "select id, status, attempts, task_name, scheduled_at from procrastinate.procrastinate_jobs order by id desc limit 20"`.
  The arguments hold a business id and identifiers, never content.

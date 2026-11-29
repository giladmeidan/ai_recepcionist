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

## 4. Running the worker (T034)

`python -m aibos_workers` is the worker process (`apps/workers/src/aibos_workers/worker.py`). It
needs the local stack (`make up`) and the root `.env`.

**Start**

- `make worker` enqueues one `sample.ping` for `DEV_SAMPLE_BUSINESS_ID`
  (`34343434-3434-4343-8343-343434343434`; the sample touches no table, so it need not be a
  `businesses` row), runs it, then keeps waiting for jobs. Output is one JSON object per line:
  `worker started` (schema, job names, `mode`, `concurrency`, `shutdown_timeout_seconds`; logged only once the signal handlers are installed, so a signal after it is a graceful stop), the
  `sample job ran` line with the business id, and after Ctrl-C `worker stopped`.
- `python -m aibos_workers` runs without enqueueing anything. `--drain` runs what is queued, then
  exits 0 instead of waiting. `--enqueue-sample` is refused unless `APP_ENV=local` is set explicitly (the setting defaults to `local`, so an unset one does not count). The command
  line has no flag for the schema, the queue role or the timeout.
- Each `make worker` run leaves one `succeeded` `sample.ping` row in the real
  `procrastinate.procrastinate_jobs` (Procrastinate keeps finished jobs; read it as in section 3).
  Two worktrees running `make worker` at once may run each other's sample job, which is harmless.
- Concurrency is 1: the worker runs one job at a time (`WORKER_CONCURRENCY`).
- After Ctrl-C, `make` reports the interrupt, not the worker's exit code (it may print nothing
  after `worker stopped`). To see the exit code, run `uv run --locked --all-packages python -m aibos_workers --drain; echo $?`.

**Stop**

Ctrl-C (SIGINT) or SIGTERM, once. The worker stops fetching, waits for the running job for up to
`SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS` (20 s, under the common 30 s termination grace of container
hosts), cancels what still runs, deletes its own row in `procrastinate_workers`, logs
`worker stopped` and exits 0. A cancelled job is retried (back to `todo`) while its definition
has attempts left and is `aborted` otherwise. Procrastinate's own default waits forever, so the
bound is passed on every run (`shutdown_graceful_timeout`).

Not covered here, and not proven against a hung handler yet: a second signal during the wait,
SIGKILL (a job left `doing`), and a database that vanishes while running. A follow-up task owns
them. What is proven: an idle worker stops on one SIGINT or SIGTERM with exit 0 and no worker row
left.

A signal that arrives before `worker started` (the startup checks, up to 8 s for the preflight and up
to 3 s for the pool, then Procrastinate's own registration of the worker, before its handlers are
installed) is not a graceful stop. SIGINT reaches Python's own handler: the process ends, usually with exit
130 and the line `interrupted (SIGINT)` (if it lands in the middle of a connection attempt it can
instead end with exit 1 and one of the startup lines below; one such run was seen). SIGTERM terminates it (exit -15 from a shell). Nothing is
held and no job has been fetched at that point, but a SIGTERM in the last instant can leave a row
in `procrastinate_workers` that the next worker prunes after 30 s. A second Ctrl-C while the worker
is already stopping also reaches Python's own handler: the worker still finishes stopping, then the
process ends with exit 130 and the same line (the behaviour of a second signal is a follow-up).

**Startup lines.** Every failure is one JSON line at `ERROR` on stdout, nothing on stderr, no
traceback, and exit 1. The message is our own fixed text, or the class name of an unexpected
error (an exception's own text can hold a URL). The checks run in this order:

| Line (`message`) | Meaning and what to do |
|---|---|
| `DATABASE_URL is required. Run make up to start the local database.` (or another settings message: `SUPABASE_URL is required. ...`, `DATABASE_URL is not a valid postgresql:// URL.`) | The root `.env` is missing or wrong. Run `make up`, which writes it. |
| `--enqueue-sample is for the local stack only: it needs APP_ENV=local set explicitly.` | The sample is not for a hosted database. Drop the flag or set `APP_ENV=local` in the environment or `.env`. No connection was tried. |
| `cannot reach the database at 127.0.0.1:54322 (OperationalError). Run make up.` | Postgres is down, wrong port, or stalled (the check gives up after about 3 to 8 s). Names `host:port` only, never the user or the password. |
| `the job queue could not be checked at 127.0.0.1:54322 (<ClassName>). Run make up.` | The database answered, but a check query failed (a statement timeout, a bad URL parameter). Read the class name; run `make up` if the stack was restarted. |
| `The database login '<name>' can bypass Row-Level Security (it is a superuser, has BYPASSRLS, or can switch to a role that does). The API refuses to use it. Run make up: it points DATABASE_URL at the aibos_api role.` | `DATABASE_URL` is a privileged login. The worker never fetches a job on it. Point it at `aibos_api` (`make up`). |
| `the job queue role 'aibos_queue' does not exist. Apply the queue migrations (docs/runbooks/job-queue.md section 1).` | The queue migrations are not applied. Section 1. |
| `the database login cannot switch to the job queue role 'aibos_queue'. Apply the queue migrations (docs/runbooks/job-queue.md section 1).` | The login is not a member of `aibos_queue` (the role migration grants `aibos_api` the right to `SET ROLE`). Section 1. |
| `the job queue is not installed: the schema 'procrastinate' has no procrastinate_jobs table. Apply the queue migrations (docs/runbooks/job-queue.md section 1).` | The schema migration is not applied. Section 1. |
| `interrupted (SIGINT)` | Ctrl-C reached Python's own handler (see above). Run again. |
| `the worker failed (<ClassName>)` | Anything unexpected (a dropped connection while running, a bug). Run again; if it repeats, read the code path of that class. |

The bypass check runs twice: once in the startup check, with the line above, and again by the pool
on every new connection (the second layer). The business scope's engine refuses a bypass login a
third time, per connection.

`worker.py` is the only module of `aibos_workers` that may open the queue or build the database
door (`open_business_scope`); `apps/workers/tests/test_entrypoint.py` fails any other.

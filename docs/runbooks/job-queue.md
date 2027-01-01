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
- **Roles are cluster-wide.** The queue role's member is the worker's login, `aibos_worker` (T043, ADR-044; until
  then `aibos_api`, which no longer holds it), the moment the migration is applied, and every branch's tests see it. Apply it only in the window the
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
7. Re-check that `procrastinate_fetch_job_v2` still orders by `priority, id` and not by
   `scheduled_at`. A retry with no wait is stamped 1970-01-01 (T070), so a fetch ordered by
   `scheduled_at` would run every retried job before older waiting ones.
   `test_a_retry_stamped_at_the_epoch_does_not_jump_the_queue` in `test_job_queue.py` fails
   if it does.

## 3. Reading a job's status (operations only)

Never through the API: job ids are sequential and the table has no business filter.

- From code run by an operator: `ProcrastinateJobQueue.job_status(job_id)` on an opened adapter.
- From `psql` as `postgres`, in the local container:
  `docker exec -i supabase_db_ai_recepcionist psql -U postgres -c "select id, status, attempts, task_name, scheduled_at from procrastinate.procrastinate_jobs order by id desc limit 20"`.
  The arguments hold a business id and identifiers, never content.
  A job whose last retry had no wait shows `scheduled_at` 1970-01-01 (T070: such a retry is
  stamped at the epoch so it is due at once on any database clock).

## 4. Running the worker (T034)

`python -m aibos_workers` is the worker process (`apps/workers/src/aibos_workers/worker.py`). It
needs the local stack (`make up`) and the root `.env`.

**Start**

- `make worker` enqueues one `sample.ping` for `DEV_SAMPLE_BUSINESS_ID`
  (`34343434-3434-4343-8343-343434343434`; the sample touches no table, so it need not be a
  `businesses` row), runs it, then keeps waiting for jobs. Output is one JSON object per line:
  `worker started` (schema, job names, `mode`, `lane`, `concurrency`, `shutdown_timeout_seconds`; logged only once the signal handlers are installed, so a signal after it is a graceful stop), the
  `sample job ran` line with the business id, and after Ctrl-C `worker stopped`.
- `python -m aibos_workers` runs without enqueueing anything. `--drain` runs what is queued, then
  exits 0 instead of waiting. `--enqueue-sample` is refused unless `APP_ENV=local` is set explicitly (the setting defaults to `local`, so an unset one does not count). The command
  line has no flag for the schema, the queue role or the timeout.
- Each `make worker` run leaves one `succeeded` `sample.ping` row in the real
  `procrastinate.procrastinate_jobs` (Procrastinate keeps finished jobs; read it as in section 3).
  Two worktrees running `make worker` at once may run each other's sample job, which is harmless.
- **Lanes (T379, ADR-047).** `--lane customers` answers customers on WhatsApp and nothing else, `--lane background` does
  the rest (readings, simulations, billing, the calendar clean-up and the ticks), and `--lane all`, also what no flag
  means, does both in one process. Only two processes promise a customer that she never waits behind a reading.
  `make start` runs both lanes and stops everything when one of its parts ends; section 4a says how to run one by hand.
- Jobs at once: `WORKER_CUSTOMER_JOBS` (8) and `WORKER_BACKGROUND_JOBS` (2); `all` runs the sum. Of one business: at most
  `WORKER_TURNS_PER_BUSINESS` (3) turns, and one background job. That value must be the same in every process, the API
  too (section 4a). `--drain` always runs one job at a time.
- After Ctrl-C, `make` reports the interrupt, not the worker's exit code (it may print nothing
  after `worker stopped`). To see the exit code, run `uv run --locked --all-packages python -m aibos_workers --drain; echo $?`.

**Stop**

Ctrl-C (SIGINT) or SIGTERM, once. The worker logs `Stop requested`, stops fetching, waits for
the running job for up to `SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS` (20 s, under the common 30 s
termination grace of container hosts), deletes its own row in `procrastinate_workers`, logs
`worker stopped` and exits 0. Procrastinate's own default waits forever, so the bound is passed on
every run (`shutdown_graceful_timeout`). What the runs show (T053, real child processes and real
signals with a 1 to 3 s bound, `tests/integration/test_worker_process.py`):

- **A job that ends inside the bound finishes.** The worker logs `Waiting for job to finish`, the
  job ends `succeeded` with its writes committed, and a job queued behind it stays `todo`: nothing
  new is fetched after the signal.
- **A job still running at the bound is cancelled and its work rolled back.** The worker logs
  `1 jobs still running after graceful timeout. Aborting them`. The handler's transaction rolls
  back with the cancel, so none of its writes are kept. The job goes back to `todo` (`attempts` 1)
  while its definition has attempts left and ends `aborted` otherwise. The process still exits 0,
  about the bound after the signal.
- **A second Ctrl-C does not cut the wait short.** The wait goes on to the bound, the job is
  cancelled and rolled back as above, the worker row is removed, then the process exits 130 with
  `interrupted (SIGINT)` as its last line (no `worker stopped`).
- **A second SIGTERM kills the process at once** (exit -15 from a shell; the library put the
  default handler back after the first one). There is no `worker stopped`, the running job is left
  `doing`, and the worker row stays. Send one SIGTERM and wait.
- **SIGKILL** (or a crash, or a container host's kill after its grace period) also leaves the
  running job `doing` and the worker row. Postgres rolls back the handler's open transaction. The
  next worker start deletes only worker rows whose heartbeat is older than 30 s (the job's
  `worker_id` then becomes NULL) and fetches only `todo` jobs, so the job would stay `doing`; since
  T207 (T066, ADR-027) the worker **sweeps stalled jobs**: at its start, before it fetches anything,
  and every 60 s while it serves (a `--drain` run sweeps once, at its start), it retries each job
  whose worker's heartbeat is older than 30 s or whose worker row is gone. The lost run counts as an
  attempt; a job already at its `max_attempts` is finished `failed` and not run again. A sweep that
  recovers something logs `stalled jobs recovered` with the ids retried and failed (a quiet one logs
  nothing; a sweep that errors logs `the stalled-job sweep failed (<class>)` and the next one tries
  again). Two workers sweeping at once is
  safe: one takes an advisory lock and the other skips that round. Handlers are idempotent, so a
  job that was only slow (no heartbeat for 30 s) may run twice. Find jobs that are still `doing`
  with the query in section 3 (`status = 'doing'`).

**A signal during startup.** A signal before `worker started` (the startup checks, up to 8 s for
the preflight and up to 3 s for the pool, then Procrastinate's own registration of the worker,
before its handlers are installed) is not a graceful stop. SIGINT reaches Python's own handler:
the process always ends with exit 130 and the one line `interrupted (SIGINT)` (a cancel that a
library turns into another error on its way out is still treated as the Ctrl-C). SIGTERM
terminates it (exit -15 from a shell). Nothing is held and no job has been fetched at that point,
but a SIGTERM in the last instant can leave a row in `procrastinate_workers` that the next worker
prunes after 30 s. A Ctrl-C in the first second, while Python is still loading the code, prints
Python's own `KeyboardInterrupt` traceback on stderr instead: run again.

**While running** (T053, the same runs as above).

- **A failure while running ends the worker with exit 1** and one line of ours at `ERROR` as its
  last line, never `worker stopped`: a side task of the library that failed (it then stops and
  returns as if stopped cleanly; the worker reads its `side_task_failed` record), a fetch that
  failed, or the database gone. The lines are in the table below. Start the worker again once the
  cause is fixed: the restart goes through the startup checks, which say plainly what is wrong.
- **Terminated connections alone are survived.** The library's pool checks a connection before it
  hands it out and its listener reconnects by itself, so a worker whose every backend was
  terminated (a database restart that comes back at once, `pg_terminate_backend`) keeps running
  and runs the next job on new connections. Each new connection goes through the bypass check.
- **A login refused mid-run stops the worker at its next new connection.** If the login gains
  BYPASSRLS (or the right to switch to a role that has it) while the worker runs, the next new
  queue connection (the listener's, or one the pool adds) is refused. The worker then stops the
  library's way (the running job is waited for up to the bound, then cancelled), logs the bypass
  line and exits 1, however the run ended; no job is fetched on a refused connection.
- **Residual: connections opened before the change.** Until the worker reaches a new queue
  connection, it keeps working on the ones it already has. The queue pool's connections run as
  `aibos_queue`, which has no bypass. The worker's engines log in as `aibos_worker` (`WORKER_DATABASE_URL`, T043) and every
  handler transaction runs as `aibos_job` (T047, section 5), which has no bypass either. So a
  login that gains BYPASSRLS while the worker runs does not reach a tenant row through a
  handler connection already open, for a handler that keeps the job role. A handler that
  resets its role (`set local role none`) is the login again for the rest of its transaction
  and reads as the login, bypass included, until the end-of-attempt check rolls the attempt
  back (ADR-020 Decision 6 residual). The handlers' engine refuses the login at a new
  connection. The login itself holds no right on a tenant table (ADR-017 Decision 3).
- **A stale worker row can be left** when the worker cannot unregister (the database is gone, or
  every connection is refused). The next start prunes it once its heartbeat is over 30 s old.
- **Library lines show a class name and `task[id]`.** Procrastinate's and psycopg's own lines
  carry the exception's class name in the `error` field and a job as `t053.probe[12]`, never an
  exception's text, a traceback or a job's arguments. To see a traceback, reproduce the case in a
  local test: the worker never prints one.

**Startup and run lines.** Every failure ends with one JSON line of ours at `ERROR` as the last
line on stdout, nothing on stderr, no traceback, and exit 1. A startup failure is that line
alone. A failure while running comes after the library's own lines about it (for example
`Side task listener failed with exception: ConnectorException, stopping worker`). The message is
our own fixed text, or the class name of an unexpected error (an exception's own text can hold a
URL). The startup checks run in this order:

| Line (`message`) | Meaning and what to do |
|---|---|
| `DATABASE_URL is required. Run make up to start the local database.` (or another settings message: `SUPABASE_URL is required. ...`, `DATABASE_URL is not a valid postgresql:// URL.`) | The root `.env` is missing or wrong. Run `make up`, which writes it. |
| `--enqueue-sample is for the local stack only: it needs APP_ENV=local set explicitly.` | The sample is not for a hosted database. Drop the flag or set `APP_ENV=local` in the environment or `.env`. No connection was tried. |
| `cannot reach the database at 127.0.0.1:54322 (OperationalError). Run make up.` | Postgres is down, wrong port, or stalled (the check gives up after about 3 to 8 s). Names `host:port` only, never the user or the password. |
| `the job queue could not be checked at 127.0.0.1:54322 (<ClassName>). Run make up.` | The database answered, but a check query failed (a statement timeout, a bad URL parameter). Read the class name; run `make up` if the stack was restarted. A server that accepts the connection and then answers nothing ends here with `(TimeoutError)` at the 8 s bound: the check hangs up its connection rather than cancelling the query. |
| `The database login '<name>' can bypass Row-Level Security (it is a superuser, has BYPASSRLS, or can switch to a role that does). The API refuses to use it. Run make up: it points DATABASE_URL at the aibos_api role.` | `DATABASE_URL` is a privileged login. The worker never fetches a job on it. Point it at `aibos_api` (`make up`). |
| `the job queue role 'aibos_queue' does not exist. Apply the queue migrations (docs/runbooks/job-queue.md section 1).` | The queue migrations are not applied. Section 1. |
| `the database login cannot switch to the job queue role 'aibos_queue'. Apply the queue migrations (docs/runbooks/job-queue.md section 1).` | The login is not a member of `aibos_queue` (the T043 role file grants `aibos_worker` the right to `SET ROLE`; before it, `aibos_api`). Section 1. An older checkout's worker, still on `DATABASE_URL` after the window, ends here: bring `main` in. |
| `WORKER_DATABASE_URL is required here. Run make up (it writes the worker login once the aibos_worker role exists, T043).` | The worker (and the webhook listener, and `make eval`) read the worker's own login from `.env`, never `DATABASE_URL`. Run `make up` once the T043 migration is applied; before the migration the role does not exist and `make up` says so in one line. Exit 1, no URL in the line. |
| `The database login '<name>' can switch to the role 'authenticated', which is the API's login (ADR-044). The worker refuses it: ...` | `WORKER_DATABASE_URL` holds the API's login (or any login that can become a user). Point it at `aibos_worker` (`make up`). The reverse, an API with the worker's URL as `DATABASE_URL`, ends at the API's startup with "can switch to the role '<job or queue role>', which only the worker's login may do". |
| `the job queue is not installed: the schema 'procrastinate' has no procrastinate_jobs table. Apply the queue migrations (docs/runbooks/job-queue.md section 1).` | The schema migration is not applied. Section 1. |
| `interrupted (SIGINT)` | Ctrl-C reached Python's own handler (see above). Run again. |
| `the worker stopped while running: its listener side task failed at 127.0.0.1:54322 (ConnectorException from OperationalError). Run make up, then start the worker again.` (or `its update_heartbeats side task`, or `its job queue connection` when the library itself raised) | While running: the database went away or stopped answering. Exit 1. Run `make up`, then start the worker again. A worker row may be left (pruned 30 s later). Read the class name: every exception out of the library gets this line, so a class that is not a connection error (a `TypeError`, say) is a bug, as in the last row. |
| The bypass line above, after `worker started` | While running: the login gained a bypass and the worker's next new connection was refused. No job was fetched on it. Fix the login, then start again. |
| `the worker failed (<ClassName>)` | Anything unexpected (a bug). Run again; if it repeats, read the code path of that class. |

The bypass check runs twice: once in the startup check, with the line above, and again by the pool
on every new connection (the second layer). The business scope's engine refuses a bypass login a
third time, per connection.

### 4a. The two lanes: restart, one by hand, connections, busy salons (T379, ADR-047)

**The order to restart in, when this version replaces an older one.**

1. The migrations (`*_procrastinate_enqueue_lanes.sql`, `*_enqueue_lanes_job_grants.sql`; section 1). Running code does
   not change: the older functions stay.
2. The API and, where it is a process of its own, the webhook listener. They now write each job with its lane.
3. Stop the old worker (one SIGTERM) and start the two lanes.

An old worker may run until step 3, and beside the lanes: it reads every queue and obeys the locks, because they are in
the database. A lane started before the API works too: jobs the old API writes to `default` are moved to their lane at
each start and every 60 s (`old jobs moved to their lane`), so they wait at most a minute. Going back is the same list
with the old code: its worker takes the lanes' jobs. Two small things are seen only while both versions run: a job that
old code queued has no lock until it is moved, so two jobs of one contact can start together (the second sees her open
turn and comes back later; nothing is answered twice), and a job of a name no lane knows waits in `default` until a
process of `all` fails it.

**One lane by hand** (to restart or stop one without the other, or to look at one alone), from the repository's root
with the stack up; start the other lane in another terminal with its own name:

`uv run --locked --all-packages python -m aibos_workers --lane customers`

It takes what `make start` gives a worker from the environment, so for the demo salon put the same values before it
(`APP_ENV=local CALENDAR_DEMO=1 ...`, in `scripts/start.sh`). A lane that is not running loses nothing: its jobs wait, and
the other lane still puts back what it left `doing` when it was killed (up to about 90 s: a heartbeat 30 s old, a sweep
every 60 s). Until then those jobs hold their places, and each place held keeps a third of that salon's customers waiting.

**Connections, at most.** Postgres allows 100 here (`max_connections`) and keeps 3 for superusers, so 97 are for
everyone. With the default settings:

| Process | Jobs | Spend gate | Queue pool + LISTEN | Ticks and watch | Sum |
|---|---|---|---|---|---|
| `customers` (8 jobs) | 2 × 8 + 2 = 18 | 2 | 3 + 4, + 1 | 2 | 30 |
| `background` (2 jobs) | 2 × (1 + 3) + 2 = 10 | 2 | 3 + 1, + 1 | 2 | 19 |
| One copy of the API (T383): requests and answers 12, spend gate 2, webhook 3 | | | | | 17 |
| Supabase's sign-in and storage services (3 seen at rest, counted as 4) | | | | | 4 |
| **One copy of the API and both lanes** | | | | | **70** |
| **Two copies of the API and both lanes** | | | | | **87** |

**For any number of processes**, with A copies of the API, C `customers` and B `background` processes, and 10 kept free
for `psql`, migrations and Supabase's own surprises:

`17 × A + 30 × C + 19 × B + 4 ≤ 87`

Every serving worker keeps the watch (T381, `alerts.md`) on the ticks' two connections.

`all` in one process is 39 instead of 49. One more customer job adds about 2.5, one more background job about 4.5, and a
second `customers` process 30: it fits beside one copy of the API only by eating into the 10 free, and not beside two. A
third copy of the API does not fit either. Both need a higher `max_connections` or smaller numbers.

**The API's three numbers** are `API_DATABASE_CONNECTIONS` (12), `API_SPEND_GATE_CONNECTIONS` (2) and
`API_WEBHOOK_CONNECTIONS` (3), each the most that pool opens (none opens more for a burst). A request that finds its pool
busy waits up to 3 s and then fails (503, or a turn that fails), so measure after changing one. **Every copy of the API
needs the same values, these and the request limits** (`*_RATE_LIMIT*` in `.env.example`): the copies share the counts
in the database, and each judges them by its own numbers.

**The migration goes before the code** (`20270101170000_shared_limits.sql`, T383): a limit that cannot be checked
refuses, so on a database without it every counted change and every answer is 503.

**Measured** with `uv run --all-packages python -m tests.load.two_copies full` (two copies behind a local balancer, 20
answers at once on each, saves, lists, webhooks and both lanes busy; scripted model; T383, `tasks/evidence/T383/`):
76 connections at one moment (17 + 17 for the copies, `customers` 25, `background` 15, sign-in and storage 2), 21 free,
no request or turn failed, and the longest wait for a pooled connection was 0.4 s (webhook 0.14 s). With the pools of before (three of 15
in each copy) the same work took all 97 connections and turns failed. Look at the
moment's count, by login:
`select usename, count(*) from pg_stat_activity where backend_type = 'client backend' group by 1;`

**When three salons are busy at once** they can hold all 8 customer places (3 + 3 + 2), and the next customer of a fourth
salon waits until one of those turns ends, the oldest first. To see it, count the running and the due turns:

`select split_part(lock, ':', 1) as business, status, count(*) from procrastinate.procrastinate_jobs where queue_name =
'customers' and status in ('todo', 'doing') and coalesce(scheduled_at, now()) <= now() group by 1, 2 order by 3 desc;`

Eight `doing` and a `todo` that stays is a full lane. What helps, in this order: a second `--lane customers` process
beside the first (safe: the places are the database's; 8 more at once) or a higher `WORKER_CUSTOMER_JOBS`, each after the
connections above; a lower `WORKER_TURNS_PER_BUSINESS` (2), so that it takes four busy salons, at the price of a slower
answer inside a busy one.

**`WORKER_TURNS_PER_BUSINESS` must be the same in the API, the webhook listener and every worker process:** change it for
all of them and restart them all. Whoever queues a turn chooses its place, so while two processes differ the highest value
is the real limit (a worker alone at 2 changes nothing for the webhook's turns), and two turns of one contact can start
together; her open turn keeps the second one waiting, so nothing is answered twice.

**The numbers** of a run by hand, `python -m tests.load.worker_lanes <scenario>`, are in `tasks/evidence/T379/`.

---

`worker.py` is the only module of `aibos_workers` that may open the queue or build the database
door (`open_business_scope`); `apps/workers/tests/test_entrypoint.py` fails any other.

## 5. The job principal (T047, ADR-020)

Every handler runs as the NOLOGIN role `aibos_job`, reached per transaction: the scope sets the
job's business and marker, then `set_config('role', 'aibos_job', true)`. The role file
(`*_job_role.sql`) is pinned in `tests/support/throwaway_db.py`; the principal file
(`*_job_principal.sql`) holds the helper `private.job_business_id()`, the SELECT on `businesses`
and its policy, and the two grants that let a handler enqueue (USAGE on `procrastinate`,
EXECUTE on `aibos_enqueue_v1`). A job may read its own `businesses` row and nothing else until a
later table grants more.

- **Window.** Apply the three T047 files with `migration up` in the orchestrator's window, run
  the zero-skip suite with `REQUIRE_JOB_ROLE=1` added, then `make worker` with the sample and
  check the job ran as `aibos_job` (the worker's log line, and `pg_stat_activity` during the run).
- **A delayed, one-at-a-time enqueue (T315).** `aibos_enqueue_v2(task, payload, queueing_lock,
  delay_seconds)` (`*_procrastinate_enqueue_once.sql`; `JobQueuePort.enqueue_once`) queues a job
  that waits `delay_seconds` on the database's clock, with at most one `todo` job per business
  and lock (a second call returns nothing and writes nothing). Its only EXECUTE is the job
  role's, in the WhatsApp migration. A job that must wait schedules itself again with it
  instead of sleeping in its place (ADR-032 decision 6).
- **Lane, priority and place (T379).** `aibos_enqueue_v3` is v1 and `aibos_enqueue_v4` is v2, each with three more
  arguments: lane, priority and place, refused when they are not on the fixed lists. They write the job's `lock`
  (`<business>:<lane>:<place>`, mode `mutex`) themselves. The adapter calls these two; v1 and v2 stay for processes of an
  older version and are dropped once none runs (`tasks/BEFORE_PILOT.md`).
- **Task names.** `aibos_enqueue_v1` refuses a name that starts with `procrastinate.` (the
  library's own built-in tasks) with the same fixed error, `job rejected` (22023). Job names
  are `domain.name` and never start with that word.
- **A handler that fails with `JobPrincipalChanged`** left its role, the job's business or its
  marker changed inside its transaction; the attempt was rolled back and the job is failed,
  not retried. Fix the handler. **`HandlerSessionMisuse`**: it tried to end the transaction
  (`commit`, `rollback`, `close`, `reset`, a `COMMIT` statement, a commit of the connection) or
  the transaction id moved; the scope owns the transaction (use `begin_nested()` for a
  savepoint).
- **The worker's own login (T043, ADR-044).** The worker logs in as `aibos_worker`, the only login (with the
  migration role) that is a member of `aibos_job` and `aibos_queue`; `aibos_api` holds `authenticated` only, so code
  serving a signed-in owner cannot become either role. A user route still enqueues, through `aibos_enqueue_v3` (v1 before T379), which
  needs no membership (`core/jobs/user.py`). `WORKER_DATABASE_URL` is written by `make up` once; the worker, the
  webhook listener and the demo scripts (`billing_*`, `demo_salon`, the eval runner) use it for the job scope and the
  lookups that run before a business is chosen (`billing_due_businesses`, `billing_collect_due`,
  `calendar_claims_due` (T331: the calendar reconciler's tick, ids only), `channel_connection_for_webhook`,
  `platform_llm_spend`). A job reads the sealed WhatsApp token only through
  `private.job_channel_token` (ADR-044 D7); a new secret read for jobs takes that shape, never a SELECT policy.
  To see it work: `pg_stat_activity` shows the worker's connections as `usename = 'aibos_worker'`.
- **Residuals** (ADR-020 Decision 6, accepted again by the owner on 2026-12-18, ADR-044 D6): code on the
  worker's login (handlers, the webhook door) can still set any business with its marker. The end check
  reads the final state only: a handler that changes its role, business or marker, acts, and
  restores them is not caught, and its writes (an enqueue for another business today, any
  write the job role is granted later) commit with the job; reads while switched are unseen.
  `test_tamper_and_restore_commits_the_recorded_residual` pins it on the worker login. It is the
  worker's trust boundary: payloads carry ids only, and no handler builds SQL from text. Revisit when the webhook gets
  its own login (W2) or a handler runs code that is not ours.

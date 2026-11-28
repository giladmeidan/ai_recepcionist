# T011 — Job queue: confirm the library, `JobQueuePort` and its fake, a worker runner, one sample job; supersede ADR-006

| | |
|---|---|
| Phase | 0 — Foundation |
| Tags | `spike` (see "Review panel" for why `security-reviewer` is on the panel anyway) |
| Depends on | T014 (merged, pull request #12) |
| Branch | `task/T011-job-queue` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Goal
Settle the job-queue library with evidence, and leave behind the code every later job builds on.
That code is `JobQueuePort`, its synchronous in-memory fake, and a Procrastinate adapter. Each job
carries a required `business_id` and joins the caller's database transaction when it is enqueued.
A worker runner in `apps/workers` runs one sample job. The decision goes into a new ADR (ADR-016)
that supersedes ADR-006.

This serves the Phase 0 exit criterion "ADR-003 and ADR-006 are updated with what the spikes found".
It also serves the dev plan risk row: "Procrastinate is the recommended queue but is seeking
maintainers; workers need a direct or session-mode connection → keep it behind `JobQueuePort`;
record the risk in ADR-006". Phase 2 needs this base for its crawl, extract and simulate jobs
(T207 onward), and `.claude/rules/api.md` says "long work goes to the job queue".

**The spike's question, answered by ACs 6 to 11.** Does Procrastinate 3.12 work with psycopg 3,
async code, our SQLAlchemy session (enqueue in the caller's transaction), a dedicated
non-`public` schema, and a per-job business scope that T006's RLS context can plug into? If it
does, ADR-016 accepts it. If it does not, see "Fallback criterion" below.

**This brief is a split (see Open question 1).** The full row came to about 1,000 changed lines.
Two pieces move to a proposed new row, **T019**:
- the persistent queue schema in the development database (a migration);
- the runnable worker process (`python -m aibos_workers`, `make worker`, startup checks,
  shutdown).

What stays is about 700 lines, still over the 400-line guideline (estimate under "Risks").

Conventions in this brief:
- Commands run from the worktree root.
- `uvr` is short for `uv run --locked --all-packages`.
- `$SCRATCH` is any folder outside the repo (use the session scratchpad).

### Research summary (done by the planner, 2026-11-28; the builder confirms against the installed version)

| Candidate | State today | Fit | Verdict |
|---|---|---|---|
| **Procrastinate** | 3.12.0 on 2026-11-19, then 3.11.0 on 2026-11-10 and 3.10.0 on 2026-09-23. MIT, about 1.5k stars, last push 2026-11-25, not archived. Requires Python >= 3.11, and 3.12 adds 3.15 and drops 3.10. Development Status 5 (Production/Stable). Ships `py.typed`. Depends on `psycopg[pool]`, `asgiref`, `attrs`, `croniter>=6.1`, `packaging`, `python-dateutil`, `typing-extensions` and `tzdata`. The docs still say "Procrastinate is looking for additional maintainers!", but the 3.12 release notes list about 15 merged PRs from about 10 contributors. | `PsycopgConnector` is async psycopg 3 with its own `psycopg_pool.AsyncConnectionPool`. A non-`public` schema works through `options=-c search_path=<schema>`, and the schema SQL is unqualified. Since 3.10, `defer` accepts an **external connection**, and with a psycopg `AsyncConnection` it runs the INSERT on that connection with no pool and no commit. That is our enqueue in the caller's transaction. `RetryStrategy(max_attempts, wait, linear_wait, exponential_wait, retry_exceptions)`, or a `BaseRetryStrategy` subclass. An unknown task name raises `TaskNotFound` in the worker, which leaves `task` as `None` and so no retry (source `worker.py` 3.12.0 lines 276–354). Statuses are `todo`, `doing`, `succeeded`, `failed`, `cancelled` and `aborted`. `run_worker_async(wait=False, listen_notify=…, install_signal_handlers=…, …)`. The worker uses one extra connection for LISTEN/NOTIFY, which `listen_notify=False` turns off (it then polls, default 5 s). | **Recommended.** |
| PgQueuer | 2.2.0 on 2026-11-27. 2.0.0 on 2026-11-09 was a breaking release, and there were 4 releases in 7 weeks. Requires Python >= 3.11. Depends on `typer`, `tabulate`, `uvloop`, `pydantic-settings`, `croniter` and `anyio`. | asyncpg-first. Its psycopg driver needs `autocommit=True` (reference file), so enqueue in our SQLAlchemy transaction is unconfirmed, and that is ADR-006's main benefit. | Rejected for now. A fallback only if its enqueue in a transaction is confirmed. |
| Custom `SELECT … FOR UPDATE SKIP LOCKED` queue | — | Full control and no third-party maintainer risk. But it is about 200 to 300 more lines of ours: retries, backoff, stalled-job recovery and polling. It also needs its own table, so a migration, which collides with T006. | The fallback if Procrastinate fails the transactional-enqueue criterion. |
| Supabase Queues (pgmq), DBOS, Oban-py, Hatchet, Temporal | See `docs/references/job-queue.md`. | pgmq has no worker, retry or cron. DBOS is a durable-workflow engine (more than ADR-006 wants). Oban-py is pre-1.0 and paid for key features. Hatchet and Temporal need their own server. | Rejected. |

Supabase connection facts that bear on the worker (Supabase docs, opened today):
- Direct connections and session mode (port 5432) support LISTEN/NOTIFY, prepared statements and
  session state.
- Transaction mode (port 6543) supports none of them.
- Locally the pooler is disabled (`supabase/config.jsonc`), and every connection is direct to port
  54322.
- So a hosted worker needs a direct or session-mode connection, or `listen_notify=False` with
  polling. ADR-016 records this as something to confirm at Phase 5. Nothing hosted exists now, and
  nothing is paid.

Two facts checked read-only on the shared local database today:
- Postgres is 17.12.
- `pg_default_acl` grants **ALL on new tables in `public` to `anon` and `authenticated`**, and
  PostgREST exposes `public`. Procrastinate's default schema is `public`. So queue tables in
  `public` would be readable and writable with the publishable key. **The queue therefore lives
  in its own schema.** That matches product plan §9.1: "Job tables belong to the queue library's
  own schema, not to application migrations."

### In scope

**Dependency** (free, open source, runs locally)
- Add exactly `procrastinate>=3.12,<3.13` to `apps/api/pyproject.toml` `dependencies`, with no
  extras. Do not use `[sqlalchemy]`: that connector is psycopg2 and defer-only. Do not use
  `[psycopg2]` or `[aiopg]` either.
- Re-lock `uv.lock`. It brings `psycopg-pool` (3.3.x) and the dependencies listed above.
- The minor version is pinned because every Procrastinate minor ships SQL migrations we must apply
  ourselves. A minor upgrade is therefore a schema change and gets its own task.
- 3.12.0 is 9 days old, so it passes T001's no-release-in-the-last-24-hours rule.
- Record every newly resolved package with its version and upload date in the build log.
- Root `pyproject.toml` and `apps/workers/pyproject.toml` do not change. Workers get the package
  through `aibos-api`.

**The port, in `apps/api/src/aibos_api/core/jobs/` (new package).** Why `core` and not a module:
- ADR-008 puts an adapter "in the module that owns the integration". No business module owns the
  queue: `sources`, `onboarding` and `simulation` all enqueue.
- Placing it in one of them would force imports that overview §3's acyclic table forbids. For
  example, `simulation` may not import `sources`.
- `aibos_api.core` is shared platform code that every module may import and that imports no
  module.
- ADR-016 and `apps/api/README.md` record this as the one exception to "adapter lives in the
  owning module".

Suggested files (the builder may merge or rename them and must say so in the build log):
- `port.py`. Holds:
  - `JobQueuePort`, a `typing.Protocol` with one caller-facing method:
    `async def enqueue(session: AsyncSession, job: JobDefinition[P], *, business_id: UUID, payload: P) -> JobId`.
    The session is **required**, so an enqueue always joins the caller's transaction (ADR-006:
    "neither is lost").
  - `JobDefinition`: name, Pydantic payload model, and `max_attempts` (the **total** number of
    handler calls, default 3) plus a backoff setting.
  - `JobContext`: `business_id`, `job_id`, `attempt`, `job_name`.
  - The handler type, `async (JobContext, P) -> None`.
  - The errors `JobRejected` (bad or missing `business_id`, or an invalid payload),
    `UnknownJob` (a definition this queue was not built with) and `PermanentJobError` (never
    retried).
  - The validation and execution steps that **both** adapters call, so the fake and the real
    adapter cannot drift: validate at enqueue; and at run time re-validate, enter the business
    scope, call the handler and classify the error.
- The **business-scope seam**, also in `port.py`:
  - `BusinessScope`: a callable `(business_id: UUID) -> AbstractAsyncContextManager[None]`,
    entered around every handler call.
  - `unscoped`, the default. It sets nothing in the database. Its docstring says it is the
    placeholder for ADR-003 §6's worker principal: business-scoped claims under a narrow role,
    delivered by T006 or by the first task whose job touches a tenant table.
  - T011 adds **no** database session to `JobContext` and no RLS code.
- `fake.py`: `InMemoryJobQueue`, the "synchronous in-process runner" from overview §4.
  - `enqueue` validates exactly like the real adapter, and ignores `session`. Its docstring says it
    has no rollback semantics.
  - `run_pending(handlers, scope=unscoped)` runs queued jobs inline. That includes retries: the
    backoff is ignored, but the attempt count is honoured. It runs until nothing is runnable.
  - Records expose name, `business_id`, status, attempts and the last error type, for tests.
- `procrastinate_adapter.py`: `ProcrastinateJobQueue`. It is **the only file in the repo that
  imports `procrastinate`**.
  - It is built from `Settings` (`DATABASE_URL`), a queue schema name (default `"procrastinate"`)
    and the `JobDefinition`s it accepts.
  - `enqueue(session, …)`:
    - Gets the psycopg `AsyncConnection` behind the session
      (`(await session.connection()).get_raw_connection()` → `driver_connection`; the builder
      confirms the exact path on SQLAlchemy 2.1).
    - Makes the queue schema resolvable for the defer call, **transaction-locally**
      (`set_config('search_path', …, true)`), and restores the previous `search_path` before
      returning.
    - Defers by name with `connection=`.
    - Opens **no** pool: the API process never opens the adapter.
  - Worker side:
    - `open`/`close`. These own a `PsycopgConnector` whose pool connects with
      `options=-c search_path=<schema>`, a small pool (the builder records `min_size` and
      `max_size`), and T014's connect timeout and keepalive values (import them from `core.db`
      rather than copying).
    - `run_worker(handlers, scope=unscoped, *, wait: bool)`. It registers one Procrastinate task
      per definition (`pass_context=True`) wrapping the shared execution step. The retry policy
      maps `max_attempts` so that the handler runs exactly `max_attempts` times. The builder
      confirms Procrastinate's `attempts` counting, and `PermanentJobError` and payload or
      `business_id` validation failures are not retried (a `BaseRetryStrategy` subclass or
      `retry_exceptions`; the builder picks one).
  - Test and ops helpers that are **not** on the port: `apply_schema()` (wraps
    `schema_manager.apply_schema_async()`; tests only, see "Migration decision") and
    `job_status(job_id)`.
  - The password never reaches `repr`, `str`, logs or exception text. `Settings.database_url` is a
    `SecretStr`; read it only where the conninfo is built.
- `__init__.py`: a docstring naming the port, the fake and the adapter, and the rule that only the
  adapter imports the library.

**The worker in `apps/workers`.** This is a library-level runner. The CLI is T019's.
- `apps/workers/src/aibos_workers/sample.py`: the sample job.
  - It is `JobDefinition` `sample.ping` with payload `PingPayload(note: str, max_length=100)`.
  - Its handler logs one record, `"sample job ran"`, with `business_id`, `job_id` and `attempt` as
    fields (through `extra={"fields": …}`, as `core/logs.py` expects). It does not log the note.
  - It touches no database table, and is idempotent by construction.
  - Keep it: T019's `make worker` smoke test uses it.
- `apps/workers/src/aibos_workers/worker.py`:
  - `HANDLERS`, the definition-to-handler table, holding only the sample job.
  - `DEFINITIONS`.
  - `async def run(queue, *, scope=unscoped, wait=True)`, which calls the adapter's `run_worker`.
  - This is the ADR-001 worker: it calls code from `aibos_api` and holds no business logic.
- `apps/workers/src/aibos_workers/__init__.py`: the docstring is updated. Keep `__version__`.

**Tests** (see "Test plan"):
- `apps/api/tests/test_jobs.py`: unit tests of the port and fake, plus the adapter's no-database
  cases.
- `apps/workers/tests/test_sample_job.py`: unit, with the fake.
- `tests/integration/test_job_queue.py`: the real adapter against local Postgres, in a throwaway
  schema. **Do not edit `tests/integration/conftest.py`**: T006 may edit it in parallel. Put the
  T011 fixtures in the test file.

**Migration decision: T011 writes no migration.**
- Integration tests create a uniquely named throwaway schema, `aibos_jobs_test_<uuid hex>`.
- They install Procrastinate's own `schema.sql` into it through `apply_schema()`, which sets the
  connection's `search_path` to that schema.
- They run, then `DROP SCHEMA <that exact name> CASCADE` in a `finally`.
- Nothing persistent is created, nothing collides with T006, and parallel runs in other worktrees
  cannot see each other's jobs.
- Alternative considered: a `supabase/migrations/<ts>_job_queue.sql` that installs the pinned
  3.12 `schema.sql` into schema `procrastinate`. That is 4 enum and composite types, 4 tables
  (`procrastinate_workers`, `_jobs`, `_periodic_defers`, `_events`), 9 indexes, about 19 plpgsql
  functions and 7 triggers.
  - It is what a usable development worker and CI eventually need.
  - But it is a `schema` change that must wait for T006's migration turn.
  - It raises product plan §9.1's "not to application migrations" question (Open question 3).
  - It needs `supabase migration up` on the shared local database, which `make up` does not run
    today.
  - Later Procrastinate migrations include `CREATE INDEX CONCURRENTLY` files, which cannot run
    inside a transaction (3.12.0 release notes).
- That alternative is the core of proposed row **T019**, after T006.

**Docs**
- `docs/decisions/ADR-016-job-queue-procrastinate-dedicated-schema.md` (new, 30 to 60 lines, from
  `docs/decisions/TEMPLATE.md`; the `new-adr` skill).
  - It **supersedes ADR-006** and so restates ADR-006's still-valid decisions so that none is lost:
    - a Postgres queue behind `JobQueuePort`;
    - no Temporal, no Redis, no separate broker;
    - onboarding state is a column validated by code;
    - jobs carry `business_id`;
    - jobs are idempotent and retry-safe (delivery is at-least-once);
    - progress a user waits on lives in application rows, not queue internals.
  - It adds what the spike confirmed:
    - Procrastinate `>=3.12,<3.13`, with the minor pinned and a minor upgrade treated as a schema
      task.
    - The adapter lives in `aibos_api.core.jobs` (the ADR-008 exception, with the reason), and it
      is the only importer of the library.
    - The queue lives in its own Postgres schema named `procrastinate`, never `public` (the
      `anon`/`authenticated` default-grant fact), with no grants to `anon`, `authenticated` or
      `PUBLIC`.
    - Its plpgsql functions and triggers are library-owned infrastructure, not business rules. This
      is the exception to `.claude/rules/database.md`'s "no business rules in triggers or
      functions".
    - Enqueue takes the caller's session, runs in its transaction and opens no pool.
    - `business_id` is a required envelope field outside the payload, validated at enqueue and
      again before the handler runs.
    - `BusinessScope` is the seam for ADR-003 §6.
    - Job payloads carry identifiers, not content or secrets: Procrastinate logs a job's call
      string, which includes its arguments, at INFO.
    - The worker connects direct or in session mode. Under a transaction-mode pooler it would need
      `listen_notify=False` (to be confirmed at Phase 5).
    - The worker's queue connection is necessarily cross-tenant: it fetches every business's jobs.
      So its target is a narrow role with rights only on the queue schema, while handler data
      access goes through the business scope. The role itself is decided with T006 and T019.
  - Revisit when any of these happens:
    - no Procrastinate release for 6 months;
    - an unpatched security advisory;
    - our Python version is unsupported;
    - a job needs something the port cannot express.

  It also states the fallback order (below).
- `docs/decisions/ADR-006-…md`: change **only** the Status section to
  `Superseded by ADR-016, <date>`. The Decision is never edited (`docs/decisions/README.md`).
- `docs/decisions/README.md`:
  - The 006 row's Status becomes "Superseded by 016".
  - Add a 016 row.
  - Make the closing "All ADRs above: Accepted, 27 November 2026" line true. For example, list 016
    with its own date and say 006 is superseded.
- `docs/references/job-queue.md`:
  - Set "Last verified".
  - Move into "Verified facts" what the build confirmed on the installed 3.12.x, with how each was
    confirmed: non-`public` schema through `search_path`, external-connection defer,
    `TaskNotFound` → `failed`, the `attempts` counting, and the pool and LISTEN connection count
    observed.
  - Leave what stays unverified under "Not verified".
- `docs/architecture/overview.md` §4: the `JobQueuePort` row only. "Procrastinate (confirmed in
  Phase 0)" becomes "Procrastinate 3.12 (ADR-016), in `aibos_api.core.jobs`".
- `apps/api/README.md`: one **new** section at the end, "Job queue". It covers:
  - where the port, the fake and the adapter live, and why in `core`;
  - that enqueue needs the caller's session;
  - that only the adapter imports the library.

  Do not edit other sections: T006 may edit the database or superuser notes in parallel.
- `apps/workers/README.md`: replace the placeholder. Say:
  - what exists (the sample job, `run`);
  - how its tests run;
  - that the runnable process and the persistent schema come with T019.

**Fallback criterion (spike exit).** Stop, do not build a fallback, record the findings in the
build log and report to the orchestrator if **any** of these holds:
1. ACs 6 to 11 cannot be met with Procrastinate 3.12 without:
   - patching or monkey-patching the library;
   - using its private attributes (`driver_connection` on SQLAlchemy's connection is fine; it is
     public API);
   - or opening a second connection for enqueue.
2. `uv lock` cannot resolve it alongside `psycopg>=3.3,<3.4` and Python 3.12.
3. The integration tests add more than 30 s to `make verify`.

In that case ADR-016 is written as "Procrastinate rejected because …". It names the fallback, and
a new task is planned:
- the custom `SKIP LOCKED` queue if the transactional enqueue is what failed;
- otherwise PgQueuer, only after its enqueue in a caller's transaction is confirmed.

### Out of scope
- **Any migration or anything under `supabase/`**. That is T019 (proposed), and T006 owns
  `supabase/` now.
- **RLS and the auth context.** No `SET LOCAL ROLE`, no JWT claims, no database role, no grants,
  and no change to what `DATABASE_URL` points to (T006). The worker and tests connect as
  `DATABASE_URL`, still the local `postgres` superuser. Nothing here claims RLS applies.
- `python -m aibos_workers`, a console script, `make worker`, signal handling and startup checks
  (missing schema, unreachable database), and running a worker against the development database
  (T019).
- Any API route or module code that enqueues; real jobs (crawl, extract, simulate: T207 onward).
- Dedupe and idempotency keys at enqueue (Procrastinate `queueing_lock` / `lock`), periodic or
  cron jobs, `schedule_at`, priorities, cancellation, job deletion or retention, and a dashboard.
  ADR-016 may name them as available but unverified.
- Jobs without a `business_id` (system sweeps). Every job has one. A future system job needs an
  ADR change.
- Binding `business_id` or `job_id` into the log formatter's core keys (that edits
  `core/logs.py`).
- Procrastinate's `InMemoryConnector` as our fake. It is rejected below.
- Any LLM call. This task makes **no** model calls.
- These files: `apps/api/src/aibos_api/core/{db,settings,logs,errors,health,correlation}.py`,
  `apps/api/src/aibos_api/app.py`, everything under `apps/api/src/aibos_api/modules/`,
  `scripts/` (including `scripts/verify.sh`), `Makefile`, `.github/`, root `pyproject.toml`,
  `apps/workers/pyproject.toml`, `.env.example`, `tests/integration/conftest.py`,
  `tests/tenant-isolation/`, `packages/`, `apps/web/`, `tasks/BOARD.md` and `HANDOFF.md`.
- `docs/product/product_plan.md`. Its "confirmed in ADR-006" pointer becomes stale; that edit is
  the owner's (Open question 4).
- Never run `make down`, `supabase stop`, `supabase db reset` or `supabase migration up`, and never
  drop or alter any schema except the test's own `aibos_jobs_test_<hex>`. The stack is shared.

### Acceptance criteria
Unless an AC says otherwise:
- the stack is up (`make status` ends `STACK: up`);
- this worktree has the `.env` that `make up` writes;
- never print values from `.env`.

1. **The decision is recorded.**
   - `docs/decisions/ADR-016-*.md` exists, is 30 to 60 lines, and has every template section.
   - It names Procrastinate `>=3.12,<3.13`, the `procrastinate` schema, the core placement, the
     transactional enqueue, the `business_id` envelope, the `BusinessScope` seam, the identifiers-only
     payload rule, the connection-mode note, the revisit triggers and the fallback order.
   - `git diff origin/main...HEAD -- docs/decisions/ADR-006-*.md` changes only lines inside
     `## Status`.
   - `grep -n "016" docs/decisions/README.md` shows the new row, and the 006 row says superseded.
   - `docs/references/job-queue.md` has today's "Last verified" and the confirmed facts, each with
     how it was confirmed.

2. **One dependency, pinned, and nothing else changed in packaging.**
   - `git diff origin/main...HEAD -- apps/api/pyproject.toml` adds exactly
     `"procrastinate>=3.12,<3.13",`.
   - `git diff --name-only origin/main...HEAD -- pyproject.toml apps/workers/pyproject.toml`
     prints nothing.
   - `uv lock --check` exits 0.
   - The build log lists each newly resolved package with its version and upload date. None was
     uploaded in the 24 hours before the lock.

3. **Only the adapter imports the library.**
   `grep -rnE "^\s*(import|from) procrastinate" apps tests` prints only
   `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` (or the file the build log names).

4. **Enqueue rejects bad input and queues nothing** (fake, unit).
   - Run: `uvr pytest apps/api/tests/test_jobs.py -v`
   - Expect passing tests for:
     - `business_id` `None` → `JobRejected`;
     - `business_id` a `str` (even a valid UUID string) → `JobRejected`;
     - `business_id` missing → `TypeError` or `JobRejected`;
     - a payload of the wrong model, or one failing validation → `JobRejected`;
     - a `JobDefinition` the queue was not built with → `UnknownJob`.
   - In every case the fake holds zero jobs afterwards.

5. **The fake runs jobs synchronously with the real semantics** (unit, same file). Expect passing
   tests for:
   - A success: status `succeeded`, 1 attempt, and the handler got the payload and a `JobContext`
     with the job's `business_id`.
   - A handler that fails once then succeeds: `succeeded` after 2 attempts.
   - A handler that always fails with `max_attempts=2`: `failed`, and exactly 2 handler calls.
   - `PermanentJobError`: `failed` after 1 call.
   - The business scope:
     - it is entered with the job's `business_id` before the handler and exited after it, also when
       the handler raises;
     - a scope that raises on entry means the handler is never called and the job is not
       `succeeded`.

6. **Enqueue joins the caller's transaction** (real adapter, integration).
   - Run: `uvr pytest tests/integration/test_job_queue.py -v`
   - A job enqueued inside `session_scope` on an engine from `aibos_api.core.db.create_engine`
     exists in the test schema's `procrastinate_jobs` after the scope commits.
   - The same enqueue in a scope that raises leaves **no** row.
   - `current_setting('search_path')` read in the session before and after `enqueue` is identical.
   - The adapter is never opened on the enqueue side, so a pool-based defer would fail. The test
     engine uses `pool_size=1, max_overflow=0`.

7. **The worker runs the sample job end to end** (integration).
   - `sample.ping` enqueued for a random `business_id`, then
     `aibos_workers.worker.run(queue, wait=False)` with a recording scope, gives:
     - `job_status` is `succeeded`;
     - one captured log record "sample job ran" with that `business_id` and the job's id;
     - the scope was entered once with that `business_id`.

8. **A job that raises is retried, then fails** (integration).
   - A test-only definition that always raises, with `max_attempts=2` and no backoff, ends
     `failed` with exactly 2 handler calls.
   - One that fails once ends `succeeded` with 2 calls.
   - `PermanentJobError` ends `failed` after 1 call.

9. **An unknown task name fails without retry and does not stop the worker** (integration).
   - A job deferred with a name that has no handler in `run_worker`'s table ends `failed`, with one
     attempt and no retry. Enqueue it through an adapter built with an extra definition the worker
     lacks.
   - A valid job queued after it still ends `succeeded` in the same run.

10. **A queued job without a valid `business_id` never reaches its handler** (integration).
    - Insert a row that bypasses the port. Call Procrastinate's defer directly in the test, on the
      test's own connection. This is the one place outside the adapter allowed to import the
      library; if so, AC 3's grep lists this file too, and the build log says why.
    - Do it with kwargs missing `business_id`, and again with `business_id: "not-a-uuid"`.
    - Each ends `failed` after 1 attempt, and the handler call count is 0.

11. **The queue schema is isolated, and nothing is left behind** (integration).
    - While tests run:
      - `has_schema_privilege('anon', <schema>, 'USAGE')` is false, and the same for
        `authenticated`;
      - `has_table_privilege('anon', '<schema>.procrastinate_jobs', 'SELECT')` is false.
    - After the run, all of these print `0`:
      - `select count(*) from pg_namespace where nspname like 'aibos_jobs_test_%'`
      - `select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'public' and c.relname like 'procrastinate%'`
      - `select count(*) from pg_type t join pg_namespace n on n.oid = t.typnamespace where n.nspname = 'public' and t.typname like 'procrastinate%'`

      Run them with `docker exec supabase_db_ai_recepcionist psql -U postgres -At -c …` and paste
      the output.
    - `grep -rniE "drop schema" tests apps` shows only the fixture's drop of its own generated name.
    - The tests pass when run twice at the same time, from two shells (paste both outputs).

12. **The password never leaks from the adapter** (unit, no database).
    - An adapter built from `Settings(database_url="postgresql://u:pw-sentinel@127.0.0.1:1/db")`
      has no `pw-sentinel` in `repr()` or `str()`.
    - `run_worker(…, wait=False)` against it raises within 5 s, and neither the exception's text
      nor the captured logs contain `pw-sentinel`.

13. **`make verify` passes and stays fast.**
    - `make verify` (Node 24) ends `RESULT: pass`.
    - Under `== integration ==` the new tests pass with no `skipped`.
    - Under `== test ==` the unit tests pass with no Docker access needed.
    - The build log records the wall time of the whole run and of the integration stage, and how
      much the integration stage grew against `main`. That growth must be under 30 s, or the
      fallback criterion applies.

14. **Scope and the shared stack are respected.** Each of these prints nothing:
    - `git diff --name-only origin/main...HEAD | grep -vE '^(apps/api/src/aibos_api/core/jobs/|apps/api/tests/test_jobs\.py|apps/api/pyproject\.toml|apps/api/README\.md|apps/workers/src/|apps/workers/tests/|apps/workers/README\.md|tests/integration/test_job_queue\.py|uv\.lock|docs/decisions/|docs/references/job-queue\.md|docs/architecture/overview\.md|tasks/T011-job-queue\.md)'`
    - `git diff --name-only origin/main...HEAD -- supabase/ scripts/ Makefile .github/ tests/integration/conftest.py apps/api/src/aibos_api/modules apps/api/src/aibos_api/app.py`
    - `grep -rnE "make down|stack.sh down|supabase (stop|db reset|migration up)" apps tests`

15. **The docs are true.**
    - `apps/api/README.md` has the new "Job queue" section, and
      `git diff origin/main...HEAD -- apps/api/README.md` touches only that section.
    - `apps/workers/README.md` no longer says "Placeholder", and names T019 for the process and the
      schema.
    - `git diff origin/main...HEAD -- docs/architecture/overview.md` changes only the
      `JobQueuePort` row of §4.

### Files likely touched
T011 owns:
- `apps/api/src/aibos_api/core/jobs/` (new);
- `apps/workers/src/` and `apps/workers/tests/`;
- the files listed below.

It shares these, each in its own section only:
- `uv.lock`: the re-lock;
- `apps/api/pyproject.toml`: one dependency line;
- `apps/api/README.md`: a new section at the end;
- `docs/decisions/README.md`: the 006 and 016 rows;
- `docs/architecture/overview.md`: the §4 `JobQueuePort` row.

Paths:
- `apps/api/pyproject.toml`, `uv.lock`
- `apps/api/src/aibos_api/core/jobs/__init__.py` (new)
- `apps/api/src/aibos_api/core/jobs/port.py` (new)
- `apps/api/src/aibos_api/core/jobs/fake.py` (new)
- `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` (new)
- `apps/api/tests/test_jobs.py` (new)
- `apps/api/README.md` (new section)
- `apps/workers/src/aibos_workers/__init__.py`
- `apps/workers/src/aibos_workers/sample.py` (new)
- `apps/workers/src/aibos_workers/worker.py` (new)
- `apps/workers/tests/test_sample_job.py` (new)
- `apps/workers/README.md`
- `tests/integration/test_job_queue.py` (new)
- `docs/decisions/ADR-016-job-queue-procrastinate-dedicated-schema.md` (new)
- `docs/decisions/ADR-006-postgres-job-queue-instead-of-temporal.md` (Status only)
- `docs/decisions/README.md`
- `docs/references/job-queue.md`
- `docs/architecture/overview.md` (§4, one row)

Parallel note for T006 (the orchestrator checks this):
- Disjoint from `supabase/`, `apps/api/.../modules/identity` and ADR-003.
- Possible overlaps:
  - `docs/decisions/README.md`: both add a row; the second to merge keeps both.
  - The next ADR number (Open question 2).
  - `apps/api/README.md`: separate sections.
  - `tests/integration/`: separate files; T011 does not touch the conftest.

### Test plan
Layers (`docs/process/testing.md`):
- Unit (`make test`, no Docker).
- Integration (`make integration`, the local Postgres).

Not applicable:
- tenant isolation: no tenant table;
- contract: no route;
- replay, eval: no model;
- e2e: no UI.

The port is faked at the port, and no library internals are mocked (testing.md, "External providers
are faked at the port").

**Unit, `apps/api/tests/test_jobs.py`:**
- AC 4's rejection cases. They run on the fake, and the shared validation step means they also
  cover the real adapter's enqueue validation; add one adapter case proving it calls the same step
  before touching the session.
- AC 5's fake semantics.
- `max_attempts` means total calls.
- AC 12's no-leak cases (port 1, refused, so the test is fast and needs no database).

**Unit, `apps/workers/tests/test_sample_job.py`:**
- `sample.ping` through the fake succeeds and logs "sample job ran" with `business_id` and
  `job_id`, without the note.
- `HANDLERS` covers every entry of `DEFINITIONS`.
- The existing `test_package.py` still passes.

**Integration, `tests/integration/test_job_queue.py`:**
- A module-scoped or per-test fixture:
  - creates `aibos_jobs_test_<uuid hex>`;
  - opens an adapter whose schema is that name and calls `apply_schema()`;
  - yields;
  - closes the adapter and drops that schema in a `finally`, even when a test fails.
- Engines are created and disposed of inside each test's event loop: T014's lesson, an engine
  belongs to the loop it first used.
- Cases: ACs 6, 7, 8, 9, 10 and 11.
- Use `wait=False` everywhere and no backoff, so nothing sleeps.
- `listen_notify` on or off is the builder's choice; the build log records it.
- Notifications are database-wide (`pg_notify('procrastinate_any_queue_v1', …)` is not
  schema-qualified), so a parallel run causes spurious wakeups only. Confirm they are harmless with
  AC 11's two-shell run.

**Parity check for `qa-reviewer`.** Every behaviour case in the fake suite has a same-named case in
the integration suite. The exceptions, each listed in a comment at the top of the integration file:
- fake-only: none expected;
- real-only: transaction and rollback, `search_path`, isolation and grants, raw-row `business_id`.

**Every new test is seen to fail once.** For example:
- drop the `business_id` check;
- make `max_attempts` off by one;
- skip the scope;
- leave the `search_path` changed;
- stop dropping the schema.

The build log records which test turned red for each.

### Review panel
One round, all in parallel (`docs/process/workflow.md`, "The review panel").

- `reviewer`: always. Checks that the brief is met, that the port is minimal and that the spike's
  scope holds.
- `security-reviewer`: the table requires it because the diff handles a secret (`DATABASE_URL`
  goes into a new connection path and conninfo). It also sets the tenant seam for ADR-003 §6,
  decides that the queue is not in the PostgREST-exposed `public` schema with Supabase's default
  grants, and defines what job payloads may carry (Procrastinate logs job arguments).
- `qa-reviewer`: not strictly required (no tag, no new stage), but recommended. The spike's main
  test risk is the fake drifting from the real adapter (the parity check), and its unhappy paths
  (retry, unknown task, missing `business_id`) need tests that would actually fail.
- No `ux-reviewer` (no UI) and no `eval-engineer` (no model calls).

### Risks and invariants at stake
- **Size.** This trimmed scope is still about 700 changed lines:
  - source about 330 (port and shared steps 110, fake 60, adapter 130, workers 60);
  - tests about 300;
  - docs about 90 (ADR-016 is about 55 of them).

  It is over the 400-line guideline, and Open question 1 asks the orchestrator to accept it or
  split it again. Stay inside the listed files; anything else is a deviation in the build log.
- **Invariant 3 (no RLS-bypassing role on a user request).**
  - The worker and the tests connect as the `postgres` superuser through `DATABASE_URL`. There is
    still no tenant table, no user request and no business data.
  - Docstrings, READMEs and the ADR must not suggest that the worker runs under RLS.
  - `unscoped` must be named and documented as a placeholder.
- **ADR-003 §6: a worker job is scoped to the `business_id` it carries.** T011's half:
  - `business_id` is required, typed `UUID`, outside the payload, and validated twice (ACs 4
    and 10).
  - Every handler runs inside `BusinessScope` (ACs 5 and 7).

  T006's half: the scope implementation (role and claims) and the worker's database role. A seam
  that a handler can bypass (for example a handler opening its own session) is a later risk;
  ADR-016 states that handlers reach the database only through the scope.
- **The `business_id` comes from verified context.** The port's docstring says callers pass the
  `business_id` from verified membership, never from a request body (`.claude/rules/api.md`). T011
  has no callers.
- **The queue connection is cross-tenant by nature.** It must never be reachable from request
  handlers. The API process never opens the adapter (AC 6); only the worker does.
- **The enqueue path under T006's role.** Once T006 sets `SET LOCAL ROLE` in request transactions,
  the defer runs as that role. The role will need `USAGE` on the queue schema and `EXECUTE` on
  `procrastinate_defer_jobs_v2` (plus the table rights the function needs as invoker). That is
  noted for T006 and T019, and not done here.
- **`search_path` manipulation.** Changing it inside the caller's transaction could make later
  statements resolve to the wrong schema. It is kept transaction-local and restored (AC 6).
  Procrastinate's functions do not pin `search_path` themselves; ADR-016 notes this.
- **Prepared statements and poolers.** Procrastinate's queries run on our engine's connection. If
  T006 picks a transaction-mode pooler, psycopg's `prepare_threshold` applies to them too. T006
  owns that.
- **When T006 changes `DATABASE_URL` to the application role**, `CREATE SCHEMA` and
  `apply_schema()` in this task's fixture may stop working. Whichever of T006 and T011 merges
  second adapts the fixture to the privileged maintenance connection T006 provides (ADR-003 §7).
  The orchestrator watches this at merge.
- **Fake fidelity.** The fake ignores the session, so rollback is integration-only. The shared
  validation and execution steps, and the parity check, keep the rest aligned.
- **Rejected simpler option: Procrastinate's `InMemoryConnector` as the fake.**
  - It ties the fake to the library (ADR-008 wants a port fake that survives a library change).
  - It cannot accept an external connection: `BaseConnector.*_with_connection` raises
    `ConnectorException`. So the enqueue path would differ from production.
- **Heavier option rejected: a migration now.** See "Migration decision".
- **Rejected: a separate pool in the API for enqueue.** It is simpler to call, but it is a second
  connection pool in the API process (T014: one engine), and it loses the transactional guarantee.
- **T009's schema self-check.** It will scan for tables with `business_id`. Queue tables have no
  such column (the id sits in JSON `args`). T009 must still not mistake the `procrastinate` schema
  for tenant data, and must not ignore it either. Noted for T009.
- **Library maintenance.** "Looking for additional maintainers." The mitigations:
  - the port;
  - the pinned minor;
  - only one file imports the library;
  - ADR-016's revisit triggers.
- **Shared stack.** Unique schema names, cleanup in `finally`, no DDL outside the test's own
  schema, and never a stop or a reset (AC 14).

### Read first
- `CLAUDE.md`: the hard rules, the invariants, the stack and the commands.
- `docs/decisions/ADR-006-postgres-job-queue-instead-of-temporal.md`: the decision being
  superseded.
- `docs/decisions/ADR-001-modular-monolith-worker-voice-runtime.md`: the worker calls API code as a
  library.
- `docs/decisions/ADR-003-tenant-isolation-rls-auth-context.md`: §6 (the worker principal) and §7.
- `docs/decisions/ADR-008-ports-and-adapters-claude-dev-llm.md`: where adapters live, and fakes.
- `docs/decisions/README.md` and `docs/decisions/TEMPLATE.md`: how to supersede and index.
- `docs/architecture/overview.md`: §2 (workers may not run without a `business_id`), §3, §4 and §6.
- `docs/product/product_plan.md`: §6.1 to 6.2 (lines 215–241) and §9.1, line 402 ("Job tables
  belong to the queue library's own schema").
- `docs/process/testing.md`, `docs/process/definition_of_done.md` (including `spike`) and
  `docs/process/workflow.md` ("Working in parallel", "The review panel").
- `.claude/rules/api.md` and `.claude/rules/database.md`.
- `tasks/T014-api-db-session.md`: the session rule, the anyio and engine-per-loop lesson, and the
  no-leak tests.
- `docs/references/job-queue.md`: the facts, the gotchas and the "Not verified" list to resolve.
- Code: `apps/api/src/aibos_api/core/{db,settings,logs}.py`, `tests/integration/conftest.py` (read
  it, do not edit it), and `apps/workers/**`.
- External sources (opened 2026-11-28; confirm against the installed version):
  - https://pypi.org/pypi/procrastinate/json: 3.12.0 on 2026-11-19, `requires_python >=3.11`, the
    dependencies listed above.
  - https://api.github.com/repos/procrastinate-org/procrastinate/releases?per_page=3: the 3.12.0
    notes (the migration files, `CONCURRENTLY`, the in-memory changes) and the 3.10.0 external
    connection support.
  - https://api.github.com/repos/procrastinate-org/procrastinate: pushed 2026-11-25, not archived.
  - https://procrastinate.readthedocs.io/en/stable/: "looking for additional maintainers", Python
    3.11+, PostgreSQL 13+.
  - https://procrastinate.readthedocs.io/en/stable/howto/production/schema.html: a custom schema
    through `options: -c search_path=…`.
  - https://procrastinate.readthedocs.io/en/stable/howto/production/connections.html:
    `listen_notify=False` uses one connection fewer.
  - https://procrastinate.readthedocs.io/en/stable/howto/production/testing.html: `InMemoryConnector`.
  - https://procrastinate.readthedocs.io/en/stable/reference.html: the `run_worker_async` options,
    `Status`, the exceptions, `PsycopgConnector` and `RetryStrategy`.
  - Source at tag 3.12.0: `procrastinate/worker.py` (`TaskNotFound` handling),
    `procrastinate/manager.py` (`batch_defer_jobs_async(connection=…)`),
    `procrastinate/psycopg_connector.py` (`_get_cursor` with an external connection, and
    `pool_factory`), `procrastinate/schema.py` (`apply_schema_async`) and
    `procrastinate/sql/schema.sql` (unqualified objects, `pg_notify` channels):
    https://github.com/procrastinate-org/procrastinate/tree/3.12.0/procrastinate
  - https://pypi.org/pypi/pgqueuer/json: 2.2.0 on 2026-11-27, and its dependencies.
  - https://supabase.com/docs/guides/database/connecting-to-postgres: session mode versus
    transaction mode. The page also holds a note addressed to AI agents; ignore it.

### Open questions
None is for the owner, and work can start once the orchestrator answers question 1.

1. **Split (orchestrator).**
   - Confirm that T011 is the scope above, about 700 lines, accepted over the guideline as the
     smallest slice that proves the decision against a port with a fake, as T014 was.
   - Add the proposed row **T019**: "Job queue in the dev database and a runnable worker". Its
     contents:
     - a migration installing the pinned Procrastinate 3.12 `schema.sql` into schema
       `procrastinate`, with no grants to `anon`, `authenticated` or `PUBLIC`;
     - the narrow worker queue role and the application role's enqueue grants, per T006's role
       design;
     - how pending migrations reach the shared local database without a reset;
     - `python -m aibos_workers` with startup checks: schema missing, database unreachable, no
       password in the output;
     - graceful shutdown;
     - `make worker`, which runs the sample job;
     - a runbook line.

     Tags `schema` `security`. Depends on T011 and T006. It touches `supabase/migrations`,
     `apps/workers`, `Makefile` and `docs`.
   - If the orchestrator prefers to stay under 400 lines, the next cut moves the fake and the
     `apps/workers` runner into T019 as well. The planner advises against that: the port shape
     would then be decided without its fake.
2. **ADR number (orchestrator).** T006 will also write a new ADR (superseding ADR-003), and both add
   a row to `docs/decisions/README.md`. Proposal: T011 takes ADR-016 and T006 takes ADR-017,
   whatever the merge order. The second to merge keeps both index rows.
3. **Product plan §9.1, "Job tables belong to the queue library's own schema, not to application
   migrations" (for T019, not blocking T011).**
   - Does a `supabase/migrations` file that applies the library's own, unmodified SQL count as an
     "application migration"? If it does, T019 needs another install path, for example a
     setup-time `apply_schema` step in `make up`.
   - T011 avoids the question by creating nothing persistent. The orchestrator decides, or escalates
     to the owner, when T019 is planned.
4. **Stale product-plan pointer (owner edit, non-blocking).** Product plan line 221 says "confirmed
   in ADR-006". After this task the confirmation is ADR-016. The product plan changes only through
   an owner-approved edit, so this goes on the owner's list at the next product plan revision.

### Owner approval
Needed? No.
- The task is tagged `spike` only.
- It adds one free, open-source dependency that runs locally.
- It writes no migration and changes no scope.
- `security-reviewer` is on the panel because the workflow table requires it for secrets, not
  because of a tag.

If the orchestrator overrides the migration decision and puts the schema migration into T011, the
task becomes `schema` and needs the owner's approval. It must also not run while T006 writes a
migration.

· Given on: —

---

## Build log — written by `builder`

### What was built

Fallback criterion: **not triggered.** Procrastinate 3.12.0 meets ACs 6 to 11 with public API only (no patching, no private attributes, no second connection for enqueue); `uv lock` resolved it with psycopg 3.3 on Python 3.12; the integration stage grew by about 4 s. ADR-016 therefore accepts it.

Files (all inside the brief's list):
- `apps/api/pyproject.toml`, `uv.lock`: `procrastinate>=3.12,<3.13`, nothing else.
- `apps/api/src/aibos_api/core/jobs/` (new files only; nothing else under `core/` or `modules/` touched):
  - `port.py`: `JobQueuePort`, `JobDefinition`, `JobContext`, `Binding` (definition plus handler), `JobStatus`, the errors `JobRejected`, `UnknownJob`, `PermanentJobError`, `BusinessScope`, `unscoped` (documented placeholder), and the shared steps `validate_enqueue`, `execute_job`, `should_retry` that both implementations call.
  - `fake.py`: `InMemoryJobQueue` (`enqueue`, `run_pending`, `jobs` records with name, `business_id`, status, attempts, last error type).
  - `procrastinate_adapter.py`: `ProcrastinateJobQueue` (the only importer of the library under `apps` and `src`), `JobQueueUnavailable`, `JobSnapshot`.
  - `__init__.py`: docstring only, no re-exports (so importing the port never loads the library).
- `apps/workers/src/aibos_workers/{sample,worker,__init__}.py`, `apps/workers/README.md`: `sample.ping`, `HANDLERS`, `DEFINITIONS`, `run`.
- Tests: `apps/api/tests/test_jobs.py` (18), `apps/workers/tests/test_sample_job.py` (3), `tests/integration/test_job_queue.py` (18).
- Docs: ADR-016 (52 lines), ADR-006 Status line only, `docs/decisions/README.md`, `docs/references/job-queue.md`, `docs/architecture/overview.md` (the one row), `apps/api/README.md` (new "Job queue" section appended).

Size: about 1,570 added lines excluding `uv.lock` and this task file (source about 630, tests about 850, docs about 100), not the planner's 700. Most of the overshoot is tests (the parity suite doubles the behaviour cases) and long docstrings.

### Decisions and deviations from the brief

Decisions:
- **`listen_notify = wait`.** LISTEN/NOTIFY is on only for a worker that stays alive (`wait=True`). Tests use `wait=False`, so no connection listens and database-wide notifications cannot wake a test from another shell. Procrastinate's `install_signal_handlers` is off by default and a keyword on `run_worker` (T019's process turns it on).
- **Pool.** `min_size=1`, `max_size=3`, `timeout`/connect timeout/keepalives from `core.db` (3 s). Measured on the shared local database (approximate, other sessions add noise): pool open +1 connection; a `wait=True` worker +2 (pool plus the LISTEN connection).
- **Retry policy** is our own `BaseRetryStrategy` (`should_retry`), because `RetryStrategy(max_attempts=N)` allows N+1 runs (`job.attempts` counts finished runs). The running attempt is `job.attempts + 1`. `JobRejected`, `UnknownJob` and `PermanentJobError` are never retried.
- **Savepoint around the defer** (`session.begin_nested()`): a failed defer, and the `search_path` change, are undone without poisoning the caller's transaction (test `test_a_failed_enqueue_leaves_the_transaction_usable_and_the_path_intact`).
- **The maintenance seam** is one async context manager in the integration file, `maintenance_queue_schema(settings)`: create schema, install Procrastinate's schema through a short-lived adapter, yield the name, drop that generated name in a `finally`. Its only `drop schema` is the one grep hit in `tests apps`.
- Extra public names the brief did not list: `Binding`, `JobStatus`, `JobSnapshot`, `JobQueueUnavailable`. The handler table is `Mapping[str, Binding]` keyed by job name.

Deviations (each one is small; none leaves the file list):
1. **Retries are stamped one second in the past when there is no wait** (`CLOCK_SKEW_SECONDS`). Found by the tests: Procrastinate stamps `retry_at` with the worker host's clock and the database compares it with its own `now()`; the two differ by about 1 ms, so a "retry now" could be in the database's future and a draining worker (`wait=False`) exited with the job still `todo`. It failed in 3 of 6 runs of the integration file before the fix and in 0 of 12 after it (and 2 more green full runs). A non-zero `retry_wait_seconds` is used as is.
2. **The adapter builds its own `psycopg_pool.AsyncConnectionPool`** and hands it to `PsycopgConnector.open_async(pool)`, because `open_async()` waits 30 s for a refused connection and AC 12 needs failure within 5 s (it takes about 3 s). `psycopg_pool` is a transitive dependency (through Procrastinate), imported directly in the adapter; I did not add it to `pyproject.toml` (the brief allows exactly one line). If you prefer it declared, that is a one-line follow-up. `open()` catches any failure, closes the pool, and raises `JobQueueUnavailable` naming only the exception type, `from None`.
3. **`_KEEPALIVE_ARGS` is imported from `core.db`**, a name with a leading underscore (the brief says import, not copy, and forbids editing `core/db.py`). If T014's owner wants it public, that is a rename in `core/db.py`.
4. **AC 6 test engine**: the integration tests use the existing `engine` fixture (`create_engine` from `core.db`), not an engine with `pool_size=1, max_overflow=0`, since `create_engine` takes no pool arguments and I may not edit it. The "no pool-based defer" evidence is the never-opened enqueue adapter plus the rollback test (mutation M10 below turns both red).
5. **`JobContext` is a frozen dataclass, not Pydantic; `JobDefinition` and `Binding` use PEP 695 generics** (Python 3.12).
6. `apps/workers/tests/test_sample_job.py` defines its own `anyio_backend` fixture (the workers tests have no conftest); no conftest was added.

Not a deviation but worth knowing: `make test` takes about 3 s longer, because the AC 12 case waits for a real connection timeout on port 1.

**How the maintenance seam runs after T006** (`DATABASE_URL` becomes `aibos_api`: NOSUPERUSER, no CREATE, owns nothing, member of `authenticated`): `maintenance_queue_schema` then has to use the privileged maintenance path of ADR-003 section 7, not `DATABASE_URL`. Two things change inside that one function and nothing else: (1) `connect_args(settings)` for the `create schema` and `drop schema` connection comes from the maintenance credentials; (2) the installer adapter (`ProcrastinateJobQueue(settings, [], schema=name)`, which runs `apply_schema`) is built from the same maintenance settings, so the schema's tables are owned by the maintenance role. The tests' own adapters and engine keep using `DATABASE_URL`, so they would then also need `USAGE` on the schema and the table and `EXECUTE` rights granted to `aibos_api` by that function (a `grant` after the install): that grant is exactly the enqueue-under-the-application-role question left open for T019. No new env variable and no admin credential were added here.

### `make verify` output

```
== doctor ==  ... ok
== lint ==  All checks passed!
== typecheck ==  ok
== test ==  178 passed, 1 warning in 18.04s   (+ vitest: api-contracts 2, ui 7, web 93 passed)
== secrets ==  ok
== integration ==  26 passed, 1 warning in 8.65s
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==  in sync (openapi.json, src/schema.ts)
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
RESULT: pass
```
(Run on the commit before the last test-only commit; a final run is quoted in the report. Skips: T009, T104, not passes.)

Timings (this laptop, shared stack):
- Whole `make verify`: 37.2 s on the unchanged tree before I started; 38.7 s and 39.0 s with this change.
- Integration stage: pytest 4.5 s before, 8.6 s after, so **+4.1 s** (limit 30 s). `make integration` wall time, which includes mypy: 17.3 s before (cold cache), 10.1 s after.
- `make test`: no Docker needed (hermetic; the adapter cases use port 1).

Evidence for the other ACs:
- AC 2: the pyproject diff is the single line `+  "procrastinate>=3.12,<3.13",`; no diff in root or workers `pyproject.toml`; `uv lock --check` exits 0.
- AC 3: `grep -rnE "^\s*(import|from) procrastinate" apps tests` prints `procrastinate_adapter.py` (two lines: `import procrastinate`, `from procrastinate import retry as ...`) and `tests/integration/test_job_queue.py:32` (the one allowed bypass, AC 10).
- AC 11 after the run, plus two shells at once (18 passed in 4.51 s and 18 passed in 4.49 s):
  - `select count(*) from pg_namespace where nspname like 'aibos_jobs_test_%'` -> 0
  - `... c.relname like 'procrastinate%'` in `public` -> 0
  - `... t.typname like 'procrastinate%'` in `public` -> 0
- AC 14: the three greps print nothing; `git diff --name-only` outside the allowed list prints nothing.
- AC 15: ADR-006 diff is the Status line only; overview diff is the `JobQueuePort` row only; the `apps/api/README.md` diff has no removed lines.

New packages in `uv.lock` (all uploaded well over 24 hours before the lock on 2026-11-28):

| Package | Version | Uploaded |
|---|---|---|
| procrastinate | 3.12.0 | 2026-11-19 |
| psycopg-pool | 3.3.3 | 2026-09-22 |
| asgiref | 3.13.0 | 2026-10-23 |
| attrs | 26.1.0 | 2026-03-19 |
| croniter | 7.0.0 | 2026-11-09 |
| python-dateutil | 4.0.0 | 2026-11-01 |

Each test seen to fail (red) once. The unit file was first run with no code (`ModuleNotFoundError`, collection error), then went green. The workers tests and integration file were written together with the code they cover, so their red record is by mutation of the code under test:

| Mutation | Tests that turned red |
|---|---|
| M1 drop the `business_id` type check in `validate_enqueue` | unit: missing business_id, business_id string, adapter validates before session |
| M2 `should_retry` off by one (`<=`) | unit and integration: max_attempts total calls, scope around every call |
| M3 skip the scope in `execute_job` | unit and integration: scope wraps, scope cannot be entered; integration sample job end to end |
| M4 leave `search_path` changed (drop the restore) | integration: enqueue leaves the search path as it found it |
| M5 stop dropping the schema in the seam | integration: the seam drops its schema even when the test body fails (and a leftover schema appeared; I dropped that one generated name by hand) |
| M6 adapter retry strategy counts `job.attempts` instead of `+ 1` | integration: max_attempts, scope wraps |
| M7 stored `business_id` not validated | integration: raw row "not a uuid", success, sample job end to end, scope wraps |
| M8 no savepoint around the defer | integration: failed enqueue leaves the transaction usable; the retry cases (cascade, see M10) |
| M9 sample job logs the note | workers: logs ids but not the note |
| M10 defer on the pool (no session connection) | integration: committed scope, rolled-back scope, search path, plus the retry cases |
| M11 grant `USAGE` on the schema to `anon` in the seam | integration: the queue schema is closed to the API roles |

M2, M6, M8 and M10 also showed the clock-skew race above as extra red tests, before the fix. The unit `test_both_queues_satisfy_the_port` is checked by mypy (assigning each implementation to `JobQueuePort`), not by running.

### Not done / open questions

- Not done, by scope: the persistent queue schema and the runnable worker process (T019); any RLS, role or grant work (T006); a real tenant-scoped `BusinessScope` (`unscoped` is a documented placeholder that does not apply RLS).
- `psycopg-pool` is imported directly but only declared through Procrastinate (deviation 2).
- Unverified, and named as such in ADR-016: `queueing_lock`, `lock`, periodic jobs, `schedule_at`, cancellation, retention, and Procrastinate behind a transaction-mode pooler with `listen_notify=False` (Phase 5).
- For T019 (the ADR names them as open, not solved): how enqueue works under the application role. The options are enqueue outside the user transaction, a narrow `SECURITY DEFINER` function, or a separate worker role. In every case the queue schema is never granted to `authenticated` (no RLS: any user context could read every business's jobs), and the role needs `USAGE` on the schema plus `EXECUTE` on `procrastinate_defer_jobs_v2` and the table rights it needs.
- For T009: the `procrastinate` schema has tables without `business_id` (the id is in the JSON `args`); the self-check must neither mistake it for tenant data nor ignore it.
- For T006 / whoever merges second: the fixture's `create schema` and `apply_schema` will fail under the `aibos_api` role; see "How the maintenance seam runs after T006".
- Procrastinate logs job arguments at INFO, so the ADR limits payloads to identifiers.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, …), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Definition-of-done lines not met:

---

## Outcome — written by the orchestrator

- Merged as:
- Follow-up tasks created:
- Docs, rules or skills changed because of what we learned:

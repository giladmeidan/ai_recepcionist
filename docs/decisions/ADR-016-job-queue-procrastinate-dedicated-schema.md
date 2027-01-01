# ADR-016: Job queue on Procrastinate, in its own schema, behind `JobQueuePort`

## Status

Accepted, 28 November 2026; 'Worker role' and 'Open for T019' superseded by ADR-018. Supersedes ADR-006.

T207, 7 December 2026 (ADR-027): stalled-job recovery is built, in the worker and not as a Procrastinate periodic task (it has no `business_id`): at start and every 60 s a worker retries the jobs whose worker's heartbeat is 30 s old or gone, under an advisory lock; a lost run counts as an attempt and a job at its `max_attempts` ends `failed`. Handlers stay idempotent; delivery is at-least-once.

T379, 1 January 2027 (ADR-047): the worker no longer runs one job at a time. Two lanes, each its own process, several jobs at once, and a `lock` the database writes (so `lock` and a priority are used now, and `queueing_lock` since T315). The library, the schema and the envelope are unchanged.

## Context

ADR-006 chose a Postgres job queue behind `JobQueuePort`, with Procrastinate as the candidate to confirm in a Phase 0 spike (T011). The spike ran against Procrastinate 3.12.0 on Postgres 17 and psycopg 3.3: enqueue in the caller's transaction, a non-`public` schema, retries, an unknown task and a per-job business scope all work with the public API only (`docs/references/job-queue.md`). The library says it is looking for maintainers; it still had 3 releases in the last 10 weeks. Supabase's default grants give `anon` and `authenticated` ALL on new tables in `public`, and PostgREST exposes `public`.

## Decision

Kept from ADR-006: a Postgres queue in the same database behind `JobQueuePort`; no Temporal, no Redis, no broker; onboarding state is a column validated by code; jobs are idempotent and retry-safe (delivery is at-least-once); progress a user waits on lives in application rows, not queue internals.

New:

- **Library.** `procrastinate>=3.12,<3.13`, no extras. Every minor ships SQL migrations we apply ourselves, so a minor upgrade is a schema task.
- **Placement.** Port, fake and adapter live in `aibos_api.core.jobs`, an exception to ADR-008's "adapter in the owning module": `sources`, `onboarding` and `simulation` all enqueue and may not import each other. Only `procrastinate_adapter.py` imports the library.
- **Schema.** The queue lives in its own Postgres schema, `procrastinate`, never `public`, with no grants to `anon`, `authenticated` or `PUBLIC`; the adapter refuses `public`, `pg_*` and Supabase's own schemas. Its plpgsql functions and triggers are library infrastructure, an exception to "no business rules in triggers" (`.claude/rules/database.md`). Never grant the queue to `authenticated`: it has no RLS, so any user context could read every business's jobs.
- **Enqueue** takes the caller's `AsyncSession`, runs in its transaction and opens no pool. The API process never opens the adapter.
- **Envelope.** `business_id` is a required `UUID` outside the payload, validated at enqueue and again before the handler runs. A job never runs without one: the worker's task table holds only our handlers (Procrastinate's builtin tasks are removed), so a queue row naming one fails.
- **Business scope.** `BusinessScope` wraps every handler call and is the seam for ADR-003 section 6. Today it yields nothing and `JobContext` has no session, so it can only set ambient state; the default `unscoped` sets nothing. T006, or the first job that touches a tenant table, must change it to yield a scoped session or connection that handlers receive. Handlers must not open their own sessions.
- **Payloads** carry identifiers, not content or secrets. Procrastinate logs a job's arguments at INFO and a failure's exception text at ERROR, and nothing here redacts them: the sample payload is a short label, and handlers raise no content in messages.
- **Connections.** The worker connects direct or in session mode. Under a transaction-mode pooler it needs `listen_notify=False` (to be confirmed at Phase 5).
- **Worker role.** The queue connection is cross-tenant by nature. Its target is a narrow role with rights only on the queue schema; the role is decided with T006 and T019.
- **Open for T019:** how enqueue works under the application role (outside the user transaction, a narrow `SECURITY DEFINER` function, or a separate worker role). Whatever is chosen: (a) the API role gets at most EXECUTE on a narrow defer function, never SELECT or INSERT on `procrastinate_jobs`; (b) a `SECURITY DEFINER` function lives in an unexposed schema, sets `search_path = procrastinate, pg_temp` and takes `business_id` from the transaction's claims, not an argument; (c) `job_status()` (sequential ids, no business filter) stays operations-only, never behind a route.
- **Unverified:** `queueing_lock`, `lock`, periodic jobs, `schedule_at`, cancellation. Nothing here uses them.

## Consequences

Good:

- A job and the change that needs it commit or roll back together (proven against Postgres).
- One file to replace if the library is abandoned; the fake keeps tests off the library.

Bad:

- A library that is seeking maintainers, and a library-owned schema we must keep in step with each minor.
- Procrastinate's functions do not pin `search_path`; the adapter sets it transaction-locally.
- The queue adds load to the primary database.

## Alternatives considered

- **Custom `SKIP LOCKED` queue.** The fallback if Procrastinate fails: about 300 more lines of ours (retries, backoff, stalled-job recovery) and its own table.
- **PgQueuer.** Fast-moving (a breaking 2.0 in November) and asyncpg-first; enqueue in the caller's transaction is unconfirmed. Next fallback, only once that is confirmed.
- **Procrastinate's `InMemoryConnector` as the fake.** Ties the fake to the library and cannot take an external connection.
- **A separate pool in the API for enqueue.** A second pool and no transactional guarantee.
- **Supabase Queues (pgmq), DBOS, Oban-py, Hatchet, Temporal.** No worker or retry layer, heavier than needed, pre-1.0 and partly paid, or a server of their own.

## Revisit when

No Procrastinate release for 6 months; an unpatched security advisory; our Python version is unsupported by it; or a job needs something the port cannot express.

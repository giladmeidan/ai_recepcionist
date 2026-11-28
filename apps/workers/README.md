# workers

Job-queue worker (Postgres-backed, behind `JobQueuePort`; Procrastinate, ADR-016): website crawling, file extraction, proposal extraction and simulation runs.

Python package `aibos_workers`, a uv workspace member that depends on `aibos_api`.

## What exists

- `aibos_workers.sample`: the sample job `sample.ping`. It logs one record with the ids and never the note.
- `aibos_workers.worker`: `HANDLERS` and `DEFINITIONS` (the job table; each new job adds a binding) and `run(queue, *, scope, wait=...)`, which calls the Procrastinate adapter in `aibos_api.core.jobs`. `scope` has no default: each handler runs on `context.session`, the session `business_scope(engine)` (`aibos_api.core.jobs.business`) yields, in one transaction that starts with `apply_job_business` and commits when the handler returns or rolls back when it raises. The session runs as `aibos_api`, which has no privilege on a tenant table, so a handler that touched one gets `permission denied`: Row-Level Security does not yet apply to jobs (a job principal is ADR-017 Decision 8). A handler must not commit, roll back or open its own session; `tests/test_handler_imports.py` fails a handler module that imports the database or queue machinery. The fake `unscoped` scope lives in `aibos_api.core.jobs.fake` only.

## Tests

`make test` runs `apps/workers/tests` with the in-memory fake (no Docker). The real adapter, run against Postgres in a throwaway schema, is tested in `tests/integration/test_job_queue.py` (`make integration`).

## Not here yet

The runnable process (`python -m aibos_workers`, `make worker`, startup checks, graceful shutdown) comes with T034, and building `business_scope(create_engine(settings))` in that process (and disposing its engine) with it; the scoped session handlers receive is T033, done. The queue schema and the narrow `aibos_queue` role the worker switches to are T019 (ADR-018, `docs/runbooks/job-queue.md`).

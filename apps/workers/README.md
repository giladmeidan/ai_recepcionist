# workers

Job-queue worker (Postgres-backed, behind `JobQueuePort`; Procrastinate, ADR-016): website crawling, file extraction, proposal extraction and simulation runs.

Python package `aibos_workers`, a uv workspace member that depends on `aibos_api`.

## What exists

- `aibos_workers.sample`: the sample job `sample.ping`. It logs one record with the ids and never the note.
- `aibos_workers.worker`: `HANDLERS` and `DEFINITIONS` (the job table; each new job adds a binding) and `run(queue, scope=..., wait=...)`, which calls the Procrastinate adapter in `aibos_api.core.jobs`. The default scope is a placeholder and does not apply Row-Level Security.

## Tests

`make test` runs `apps/workers/tests` with the in-memory fake (no Docker). The real adapter, run against Postgres in a throwaway schema, is tested in `tests/integration/test_job_queue.py` (`make integration`).

## Not here yet

The runnable process (`python -m aibos_workers`, `make worker`, startup checks, graceful shutdown) comes with T034, and the business-scoped session that handlers receive (so the default `unscoped` placeholder can go) with T033. The queue schema and the narrow `aibos_queue` role the worker switches to are T019 (ADR-018, `docs/runbooks/job-queue.md`).

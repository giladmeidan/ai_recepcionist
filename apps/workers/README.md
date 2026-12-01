# workers

Job-queue worker (Postgres-backed, behind `JobQueuePort`; Procrastinate, ADR-016): website crawling, file extraction, proposal extraction and simulation runs.

Python package `aibos_workers`, a uv workspace member that depends on `aibos_api`.

## What exists

- `aibos_workers.sample`: the sample job `sample.ping`. It logs one record with the ids and never the note.
- `aibos_workers.worker`: `HANDLERS` and `DEFINITIONS` (the job table; each new job adds a binding), `run(queue, *, scope, wait=...)`, which calls the Procrastinate adapter in `aibos_api.core.jobs`, and `main`, the process (below). `scope` has no default: each handler runs on `context.session`, the session `open_business_scope(settings)` (`aibos_api.core.jobs.business`; it builds `business_scope(engine, job_role=JOB_ROLE)` on its own engine and disposes it) yields, in one transaction that starts with `apply_job_business`, switches to the job role and commits when the handler returns or rolls back when it raises. Every handler runs as the NOLOGIN job role `aibos_job`, never as the worker's login (T047, ADR-020; T076 removed the scope without a role): Row-Level Security lets it see only the rows of the job's own business, and today it has SELECT on its own `businesses` row and may enqueue a follow-up for that business. A handler that changes its role, business or marker fails without a retry (`JobPrincipalChanged`). A handler must not commit, roll back or open its own session; `tests/test_handler_imports.py` fails a handler module that imports the database or queue machinery. The fake `unscoped` scope lives in `aibos_api.core.jobs.fake` only.
- The process, `python -m aibos_workers` (`__main__.py` is one call into `worker.main`). At startup it checks that Postgres is reachable, that its login cannot bypass Row-Level Security and that the queue is installed, and fails with one plain line and exit 1 otherwise. Then it runs jobs with concurrency 1 until the first SIGINT or SIGTERM, waits for the running job up to `SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS` (20 s), and exits 0. A failure while running (a side task, the database gone, a login refused at its next new connection) is one line and exit 1. The library's own log lines show an exception's class name and `task[id]`, never exception text or job arguments (T053). `--drain` exits once the queue is empty; `--enqueue-sample` first enqueues one `sample.ping` for `DEV_SAMPLE_BUSINESS_ID` (local stack only). Only `worker.py` may build the database door or open the queue: `tests/test_entrypoint.py` checks it. Lines, exit codes and what to do: `docs/runbooks/job-queue.md` section 4.
- `make worker` runs `python -m aibos_workers --enqueue-sample`: it enqueues one sample job, runs it, and waits until Ctrl-C. It needs `make up`.

## Tests

`make test` runs `apps/workers/tests` with the in-memory fake (no Docker). The real adapter, run against Postgres in a throwaway schema, is tested in `tests/integration/test_job_queue.py` (`make integration`).

## Not here yet

Concurrency above 1. Recovery of a job left `doing` by SIGKILL or a second SIGTERM (proposed row "Stalled-job recovery (from T053)"; what each signal does is in the runbook, section 4). The worker's own database login (T043). The queue schema and the narrow `aibos_queue` role the worker switches to are T019 (ADR-018, `docs/runbooks/job-queue.md`).

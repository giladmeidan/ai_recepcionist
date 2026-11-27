# Postgres-backed Python job queues (Procrastinate vs PgQueuer vs alternatives)

Last verified: 2026-11-27

## Use this when
Choosing or wiring background jobs (LLM pipelines, calendar sync, reminders, cron) in Python 3.12 + FastAPI + psycopg 3 on Supabase Postgres with no extra infra.

## Verified facts
- Procrastinate: latest 3.12.0 (PyPI), released 2026-11-19; prior 3.11.0 on 2026-11-10, 3.10.0 on 2026-09-23; requires Python >=3.11; core dep `psycopg[pool]`; extras `sqlalchemy~=2.0`, `alembic`, `django`. [PyPI JSON](https://pypi.org/pypi/procrastinate/json), [GH releases API](https://api.github.com/repos/procrastinate-org/procrastinate/releases?per_page=4)
- Procrastinate repo: pushed 2026-11-25, not archived, 70 open issues+PRs (API count), ~1.5k stars; docs say the project is "looking for additional maintainers". [GH API](https://api.github.com/repos/procrastinate-org/procrastinate), [docs index](https://procrastinate.readthedocs.io/en/stable/)
- Procrastinate needs PostgreSQL 13+; supports periodic tasks, retries, custom locks; worker needs an async connector. `PsycopgConnector` (psycopg 3, accepts `psycopg_pool.AsyncConnectionPool` args) is the async option; `SyncPsycopgConnector` can defer only; the SQLAlchemy connector is psycopg2 and defer-only. [docs index](https://procrastinate.readthedocs.io/en/stable/), [connector](https://procrastinate.readthedocs.io/en/stable/howto/basics/connector.html)
- Procrastinate retries: `RetryStrategy(max_attempts, wait / linear_wait / exponential_wait, retry_exceptions)`; `retry=5` means 6 attempts; waiting retries persist in DB. [retry](https://procrastinate.readthedocs.io/en/stable/howto/advanced/retry.html)
- Procrastinate periodic: `@app.periodic(cron=...)` (5 fields, optional 6th = seconds), UTC by default, `tzinfo` optional; DB guarantees each period deferred once across workers; on worker start overdue runs are deferred only if <=10 min late (configurable); nothing is scheduled if no worker runs. [cron](https://procrastinate.readthedocs.io/en/stable/howto/advanced/cron.html)
- Procrastinate dedupe: `lock` (serialize jobs with same string; `lock_mode` "ordered" default or "mutex") and `queueing_lock` (at most one `todo` job per string; deferring again raises `AlreadyEnqueued`, can be caught/ignored). [locks](https://procrastinate.readthedocs.io/en/stable/howto/advanced/locks.html), [queueing locks](https://procrastinate.readthedocs.io/en/stable/howto/advanced/queueing_locks.html)
- Procrastinate testing: `testing.InMemoryConnector()` + `app.replace_connector(...)`, inspect `app.connector.jobs`, run with `app.run_worker(wait=False)`. Docs list no limitations. [testing](https://procrastinate.readthedocs.io/en/stable/howto/production/testing.html)
- Procrastinate migrations: pure-SQL scripts in `procrastinate/sql/migrations`, listed via `procrastinate schema --migrations-path`; YOU apply and track them (psql works); filenames `{version}_{serial}_{pre|post}_{desc}.sql`; Alembic extra wraps each as a revision. Initial schema via `procrastinate schema --apply` into search_path schema (default `public`). [migrations](https://procrastinate.readthedocs.io/en/stable/howto/production/migrations.html), [schema](https://procrastinate.readthedocs.io/en/stable/howto/production/schema.html)
- Procrastinate connections: worker uses one extra connection for LISTEN/NOTIFY; can be disabled (`listen_notify=False` / `--no-listen-notify`) and then polls; `AsyncNullConnectionPool` via `pool_factory` is the documented route for use behind an external pooler such as PgBouncer. [connections](https://procrastinate.readthedocs.io/en/stable/howto/production/connections.html), [connector](https://procrastinate.readthedocs.io/en/stable/howto/basics/connector.html)
- PgQueuer: latest 2.2.0 (2026-11-27); 2.1.0 on 2026-11-22; 2.0.0 (major, breaking CLI/settings changes) on 2026-11-09; 1.6.0 on 2026-10-11. Requires Python >=3.11, Postgres 14+, MIT. 11 open issues, pushed 2026-11-27. [GH releases API](https://api.github.com/repos/janbjorge/pgqueuer/releases?per_page=4), [v2.0.0 notes](https://api.github.com/repos/janbjorge/pgqueuer/releases/tags/v2.0.0), [repo](https://github.com/janbjorge/PgQueuer), [GH API](https://api.github.com/repos/janbjorge/pgqueuer)
- PgQueuer drivers: `AsyncpgDriver`, `AsyncpgPoolDriver`, `PsycopgDriver` (async), `SyncPsycopgDriver` (enqueue only), in-memory. LISTEN/NOTIFY required of drivers; psycopg connections must be `autocommit=True`; psycopg notifications can delay queries on that connection up to 50 ms. Extra `psycopg` needs psycopg>=3.2.0 + psycopg-pool>=3.2. [drivers](https://raw.githubusercontent.com/janbjorge/PgQueuer/main/docs/reference/drivers.md), [PyPI JSON](https://pypi.org/pypi/pgqueuer/json)
- PgQueuer features: `FOR UPDATE SKIP LOCKED`, cron-style scheduler, `execute_after` delay, retries with exponential backoff (`RetryRequested`), per-entrypoint concurrency limits, heartbeat, in-memory test mode. Delivery is at-least-once: handlers may re-run (stale recovery); job id stable across retries. [docs index](https://raw.githubusercontent.com/janbjorge/PgQueuer/main/docs/index.md), [retry](https://raw.githubusercontent.com/janbjorge/PgQueuer/main/docs/guides/retry.md)
- PgQueuer schema: `pgq install` (fails if schema exists), `pgq upgrade` (idempotent), offline `pgq sql install|upgrade` prints SQL for Flyway/sqitch/Alembic-style tools; upgrade script depends only on version. [database-setup](https://raw.githubusercontent.com/janbjorge/PgQueuer/main/docs/reference/database-setup.md)
- PgQueuer in-memory: `PgQueuer.in_memory()`, same Queue/Scheduler managers; single process only, no transactions/rollback, lost on exit, `install()` no-op. v2.0.0 notes say in-memory parity with Postgres improved (dedupe conflicts, schedules). [in-memory](https://raw.githubusercontent.com/janbjorge/PgQueuer/main/docs/reference/in-memory.md), [v2.0.0 notes](https://api.github.com/repos/janbjorge/pgqueuer/releases/tags/v2.0.0)
- Supavisor: session mode (port 5432) supports prepared statements and LISTEN/NOTIFY; transaction mode (port 6543) supports neither, nor session advisory locks; direct connection is IPv6 on Free/Pro unless IPv4 add-on. [Supabase connecting](https://supabase.com/docs/guides/database/connecting-to-postgres)
- Supabase Queues = pgmq extension (durable, visibility-timeout "exactly-once within window", archive, RLS, optional PostgREST exposure via `pgmq_public`); needs Postgres >=15.6.1.143; pgmq tables live in `pgmq` schema. It is a message queue only: no worker runtime, cron or retry policy on that page. [Queues](https://supabase.com/docs/guides/queues), [quickstart](https://supabase.com/docs/guides/queues/quickstart)
- pgmq Python client `pgmq` 1.1.5 (2026-11-19), Python >=3.10, depends on `psycopg[binary,pool]`; async extra uses asyncpg. pgmq core repo latest v1.13.2 (2026-11-18). [PyPI JSON](https://pypi.org/pypi/pgmq/json), [pgmq releases API](https://api.github.com/repos/pgmq/pgmq/releases?per_page=3)
- Oban-py (`oban` 0.8.0, 2026-11-16, Python >=3.12, psycopg 3 + psycopg-pool, Apache-2.0, ~300 stars): OSS has cron, unique jobs, testing helpers; global/rate-limited concurrency and durable workflows are Pro. Pre-1.0. [PyPI JSON](https://pypi.org/pypi/oban/json), [repo](https://github.com/oban-bg/oban-py), [releases API](https://api.github.com/repos/oban-bg/oban-py/releases?per_page=3)
- DBOS Transact (`dbos` 3.7.0, 2026-11-24, psycopg 3 + SQLAlchemy async deps): durable workflows + queues in Postgres; queue concurrency, rate limit, priority, `deduplication_id`; cron schedules fire once per tick across workers (idempotency key); tests can use SQLite or Postgres system DB with reset fixture. [PyPI JSON](https://pypi.org/pypi/dbos/json), [releases API](https://api.github.com/repos/dbos-inc/dbos-transact-py/releases?per_page=2), [queues](https://docs.dbos.dev/python/tutorials/queue-tutorial), [scheduled](https://docs.dbos.dev/python/tutorials/scheduled-workflows), [testing](https://docs.dbos.dev/python/tutorials/testing)
- Heavier/non-Postgres: Hatchet Python SDK is at `2.0.0a7` alpha (2026-11-24); Temporal Python SDK 1.37.0 (2026-11-24) - both need their own server. SAQ/arq are Redis-based (not checked today). [Hatchet releases API](https://api.github.com/repos/hatchet-dev/hatchet/releases?per_page=2), [Temporal releases API](https://api.github.com/repos/temporalio/sdk-python/releases?per_page=2)

## Recommended approach for this project
- Default to Procrastinate 3.x with `PsycopgConnector`: documented feature set covering all needs (retries, cron, `queueing_lock`, `lock`, in-memory test connector, SQL migrations).
- Run workers as a separate process on a DIRECT or Supavisor SESSION-mode (5432) connection; keep the FastAPI app on transaction-mode if desired, using a second connector pool for defer. If a worker must use transaction mode, set `listen_notify=False` and accept polling latency (see Not verified).
- Put Procrastinate's SQL into `supabase/migrations/*.sql` (generate from `procrastinate schema` output / `--migrations-path` per upgrade, pin the Procrastinate version, apply pre then post scripts). Do not let the app auto-apply schema in prod.
- Idempotency: use `queueing_lock` per logical unit (e.g. `calendar-sync:{tenant}`), catch `AlreadyEnqueued`, and still make handlers idempotent with a business key (delivery is at-least-once for any of these queues).
- Reminders: defer with `schedule_at`/`schedule_in` (verify API in docs before use) and use `@app.periodic` only for sweeps; all periodic tasks need a worker alive.
- CI: unit tests with `InMemoryConnector` + `run_worker(wait=False)`; add a small number of integration tests against local Supabase Postgres for locks/retry/migrations since the in-memory connector's fidelity is undocumented.
- Fallback if Procrastinate maintenance stalls: PgQueuer (smaller, faster-moving, simpler, asyncpg-first). Choose DBOS instead only if multi-step LLM pipelines need durable resume/replay.

## Gotchas
- Transaction-mode Supavisor (6543) breaks LISTEN/NOTIFY, prepared statements and session advisory locks; Supabase says to disable prepared statements in the driver for transaction mode (for psycopg 3 this is `prepare_threshold=None`; psycopg-side detail from memory, not opened today).
- Procrastinate's SQLAlchemy connector is psycopg2 and defer-only; do not expect it to run workers or share an async psycopg 3 engine. Use `PsycopgConnector` with its own pool.
- Procrastinate periodic: missed runs >10 min late are skipped; DST fold/gap in non-UTC zones can run twice/once - schedule in UTC.
- PgQueuer: psycopg driver needs `autocommit=True`; v2.0.0 was breaking (removed `--dry-run`, `add_prefix`); 4 releases in 7 weeks means pin exact versions. Its docs index claims enqueue in the same transaction as app data; how that interacts with the autocommit requirement is not verified.
- Supabase Queues/pgmq have no worker, cron or retry layer; you would build polling, backoff and DLQ yourself.
- Oban-py is pre-1.0 and rate-limit/global concurrency are paid; PgQueuer in-memory mode has no rollback semantics.
- Fetched Supabase docs pages contained text addressed to AI agents (asking to file feedback reports); it was ignored.

## Cost
- Procrastinate, PgQueuer, DBOS, pgmq: open source, no extra infra beyond Postgres; cost is one worker process plus 2+ DB connections per worker (docs state up to 10 connections per worker for the aiopg connector, pool size configurable via `max_size`; LISTEN uses 1). Oban-py core is Apache-2.0; Pro is paid (price not checked). Hatchet/Temporal need their own server or hosted plans (not priced here).
- Supabase compute connection limits apply; keep worker pool small (`max_size` 2-4).

## Not verified
- Whether Procrastinate's worker functions correctly behind transaction-mode Supavisor with `listen_notify=False` (docs fetched are silent; no source found).
- Whether PgQueuer works through Supavisor in either mode; its docs do not mention pooler/Supavisor/PgBouncer.
- Procrastinate behaviours not opened: `schedule_at` API, `procrastinate schema` full-install dump flags for Supabase migrations, 3.x changelog/breaking changes (changelog pages did not render), CLI usage, Python 3.12 test matrix.
- PgQueuer dedupe key semantics and enqueue-in-transaction details (guide pages did not document them); retry/backoff defaults.
- Fidelity of Procrastinate's InMemoryConnector vs real Postgres (locks, `queueing_lock`, periodic).
- Supabase Queues local dev (Supabase CLI) support and GA/beta status; pgmq Python client behaviour with Supavisor.
- DBOS compatibility with Supavisor/Supabase; Hatchet/Temporal pricing and architecture details; SAQ/arq status; Oban-py retry defaults and pooler support.

## Links
- Procrastinate docs: https://procrastinate.readthedocs.io/en/stable/ | repo https://github.com/procrastinate-org/procrastinate | https://pypi.org/project/procrastinate/
- PgQueuer docs: https://janbjorge.github.io/pgqueuer/ | repo https://github.com/janbjorge/PgQueuer | https://pypi.org/project/pgqueuer/
- Supabase Queues: https://supabase.com/docs/guides/queues | Supavisor/connections: https://supabase.com/docs/guides/database/connecting-to-postgres
- pgmq: https://github.com/pgmq/pgmq | https://pypi.org/project/pgmq/
- Oban-py: https://github.com/oban-bg/oban-py | https://pypi.org/project/oban/
- DBOS: https://docs.dbos.dev/python/ | https://pypi.org/project/dbos/
- Hatchet: https://github.com/hatchet-dev/hatchet | Temporal Python: https://github.com/temporalio/sdk-python

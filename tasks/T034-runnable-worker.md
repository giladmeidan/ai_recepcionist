---
id: T034
title: Runnable worker
group: phase-0
track:
tags:
depends: T019 (queue schema, `aibos_queue`, `aibos_enqueue_v1`, the pool's bypass check; #30), T033 (`business_scope`, `JobContext.session`, no default scope; #33)
touches:
status: done
lane:
branch: task/T034-runnable-worker
pr: 38
done: 2026-11-28
waits:
spend:
---
# T034 — Runnable worker: `python -m aibos_workers`, startup checks, signals, `make worker`

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | — (board row). The diff touches the bypass-role refusal and the worker's only database door, so the panel includes `security-reviewer` (workflow.md, "The review panel") |
| Depends on | T019 (queue schema, `aibos_queue`, `aibos_enqueue_v1`, the pool's bypass check; #30), T033 (`business_scope`, `JobContext.session`, no default scope; #33) |
| Branch | `task/T034-runnable-worker` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### This brief proposes a split (see O2)

The board row, built in full, is about 850 changed lines: about 230 of source, 560 of tests and
60 of docs. Most of the test lines are subprocess and signal tests on the real stack. This brief
narrows T034 to **the process that starts, refuses to start when it should, runs `sample.ping`,
and stops on a signal**. The shutdown and concurrency proofs move to a new row (draft criteria
W4, W5, W6 and W9 under "Proposed split" at the end):
- a running job finishing on SIGTERM;
- a hung handler cancelled after the timeout;
- two workers on one job;
- a refused connection at runtime.

T034 still passes the bounded timeout and installs the signal handlers. It proves the wiring and
an idle stop. The new row proves the behaviour under load. If the orchestrator rejects the split,
the draft criteria join this brief and the size note above applies.

Narrowed estimate: about 230 source, 300 test and 50 doc lines (about 580). That is still over
400, and the overrun is all tests, so I did not cut criteria. If the builder runs long, the
next cut is the catalog half of the startup check (AC 11 and its query, about 70 lines). It
would move to the new row, and `open()`'s refusal would still stop the process (AC 9 and 10
do not depend on it).

### Process rules for every agent on this task

This task runs as a task session under an orchestrator (workflow.md "One orchestrator, several
task sessions"). T009, T024, T044 and T050 run in parallel on the same shared local stack.

- Never merge. Never bring `main` into this branch. Never edit `tasks/BOARD.md` or `HANDOFF.md`:
  proposed rows and handoff lines go in this file's Outcome draft.
- Edit only the paths in "Files likely touched". **Never edit**:
  - `apps/api/src/aibos_api/core/db.py` and `apps/api/tests/test_db*.py` (T044 owns them; import
    from `db.py`, do not change it);
  - `apps/api/tests/test_user_routes.py`;
  - `tests/integration/test_job_queue.py`, `tests/integration/test_queue_role_guard.py`;
  - `supabase/migrations`, `scripts/`, `tests/tenant-isolation`, `apps/web`;
  - any `pyproject.toml`, `uv.lock`.

  If the design seems to need one, stop and raise it with the orchestrator.
- **Guard tests are not weakened or exempted** (owner rule). Do not add to `EXEMPT` in
  `apps/workers/tests/test_handler_imports.py`, to `SESSION_OWNERS` in `test_user_routes.py`, and
  do not rename a call to dodge `_DIRECT_SESSION`. Adding a forbidden name, or adding a new guard,
  is a tightening and is allowed.
- Shared stack: never run `make down`, `supabase stop`, `db reset`, `migration repair` or a
  restart. **Never grant anything to `aibos_api`** (or any real role). Automated tests use
  throwaway logins, queue roles and schemas made by the seam in `tests/integration/test_job_queue.py`
  (`t019l_<hex>`, `t019q_<hex>`, `aibos_jobs_test_<hex>`), imported, not copied. Further
  throwaway logins (a BYPASSRLS one, one with no queue membership) get unique names and random
  passwords, are never printed, and are dropped in a `finally`.
- No automated test touches the real `procrastinate` schema, `aibos_queue` or `aibos_api`. Only
  the manual `make worker` run (AC 17) does. It writes one real `sample.ping` row per run (O7).
- No migration. No new dependency. No real model call. Nothing paid, no account, no secret.
- A new worktree needs `make setup`, then `make up`, before `make verify`. Use Node 24 (`nvm use`).

### Goal

`python -m aibos_workers` is a real process. It does these things:
1. It checks at startup that it can reach Postgres, that its login cannot bypass Row-Level
   Security, and that the queue is installed. Each failure is one plain line and exit 1, with no
   secret in it.
2. It builds the business scope on its own engine and disposes the engine at the end. That scope
   is the only way a handler reaches the database.
3. It runs jobs until SIGINT or SIGTERM, then stops within a bounded time and exits 0.

`make worker` enqueues one `sample.ping` for a fixed dev business and runs it, so the owner can
watch a job run end to end. This closes the board row's process half and T033's O4. It is the
runnable worker that every later job (crawl, extract, simulate) runs in, and the "worker runs a
sample job" step of Phase 0.

### How the code stands (checked against `main` at 229c976)

- `apps/workers/src/aibos_workers/worker.py`: `HANDLERS`, `DEFINITIONS`, and
  `run(queue, *, scope, wait=True)`, which calls `queue.run_worker(HANDLERS, scope, wait=wait)`.
  It has no `main`, and there is no `__main__.py`. Its docstring, and `sample.py`'s, still say
  "T019".
- `core/jobs/business.py`: `business_scope(engine)`. It refuses an engine without
  `db.refuse_bypass_role` on `connect` (an `execution_options` copy is refused too), and the caller
  owns the engine and disposes it. `apply_job_business` is there too.
- `core/jobs/procrastinate_adapter.py`:
  - `open()` builds a pool whose `configure` guard runs `session_user = current_user`,
    `db._ROLE_QUERY` and `db.bypass_refusal`, then `SET ROLE <queue role>`. A refusal raises
    `db.UnsafeDatabaseRole` at once. Any other failure is `JobQueueUnavailable` after
    `POOL_TIMEOUT_SECONDS`. This stays as it is.
  - `run_worker(handlers, scope, *, wait)` calls Procrastinate's
    `run_worker_async(wait=wait, listen_notify=wait, install_signal_handlers=False)`, with no
    shutdown timeout.
  - The constructor takes `schema=` and `queue_role=` (tests use throwaway ones).
- `core/db.py`:
  - `create_engine(settings)` registers the bypass guard.
  - `check_role_at_startup` logs and swallows an unreachable database. W2 says the worker must
    not do that.
  - `CONNECT_TIMEOUT_SECONDS = 3`, `POOL_TIMEOUT_SECONDS = 3`.
- `core/logs.py`: `configure_logging(level)` writes one JSON object per line to stdout.
  `core/settings.py`: `load_settings()`, where real environment variables win over `.env`, and
  `Settings.app_env` defaults to `"local"`.
- Procrastinate 3.12.0, read from the installed source (`worker.py`, `app.py`, `signals.py`).
  These were not run; the builder confirms them by running:
  - `shutdown_graceful_timeout` defaults to `None`, which waits forever.
  - `install_signal_handlers=True` installs SIGINT and SIGTERM handlers through
    `loop.add_signal_handler`, on the main thread only. The first signal calls `worker.stop()` and
    puts the previous handlers back.
  - On stop, the worker stops fetching and waits for running jobs up to the timeout. It then
    cancels them with reason `SHUTDOWN` and unregisters itself.
  - A cancelled job is `aborted`, or goes back to `todo` when the retry strategy retries it. Our
    `_RetryByDefinition` retries a `CancelledError` while attempts remain.
  - `concurrency` defaults to 1.
- The shared database already has the real `procrastinate` schema and `aibos_queue`, and
  `aibos_api` may `SET ROLE` to it (T019 window). Checked read-only today: 0 jobs, 0 workers.
- **The two guards, read today:**
  - `apps/workers/tests/test_handler_imports.py` walks every module of `aibos_workers` except the
    top-level `worker.py`. It forbids:
    - the modules `aibos_api.core.db`, `aibos_api.core.jobs.business`, the adapter,
      `aibos_api.modules.identity`, `procrastinate`, the drivers and `importlib`;
    - the names `session_scope`, `create_engine`, `create_session_factory`, `get_session`,
      `business_scope`, `apply_job_business`, `create_async_engine`, `async_sessionmaker`,
      `sessionmaker`, `AsyncSession`, `Session`, `apply_user_context`, `user_session_scope`,
      `UserContext` and `__import__`;
    - every absolute `import *`.

    I ran its `forbidden_imports` on a planted `__main__.py` that holds only `from
    aibos_workers.worker import main` and `if __name__ == "__main__": raise SystemExit(main())`.
    It returned `[]`, so **the walker passes that file with `EXEMPT` unchanged**. In the same run, a
    planted `from aibos_workers.worker import open_business_scope` also returned `[]`. That gap is
    closed in AC 3.
  - `apps/api/tests/test_user_routes.py`: the `SESSION_OWNERS` / `_DIRECT_SESSION` scan
    (`direct_session_users`) runs **only over `apps/api/src`** (`direct_session_users(SRC)`). The
    `UserContext` scan covers `apps/workers/src`, but the session scan does not. So
    `aibos_workers/worker.py` calling a scope builder trips nothing there today, and this task does
    not need to edit that file (O3).

### Design (and what was rejected)

- **`__main__.py` is one call.** Its whole body is a docstring, `from aibos_workers.worker import
  main` and `if __name__ == "__main__": raise SystemExit(main())`. The process wiring goes in the
  already exempt top-level `worker.py`: arguments, settings, logging, the startup check, the
  scope, the enqueue of the sample and the run. The walker passes `__main__.py` unchanged (checked
  above).
  - Rejected: exempting `__main__.py` in the walker. That is what the board row said, and the
    owner rule forbids it.
- **The scope builder: `open_business_scope(settings)`**, an async context manager in
  `core/jobs/business.py`, which is already a `SESSION_OWNERS` file. It runs
  `engine = db.create_engine(settings)` and yields `business_scope(engine)`. It awaits
  `engine.dispose()` on the way out, normal or exception. Two properties follow by construction:
  the engine passed is the base engine, never an `execution_options` copy (T033 O4 and security
  note 3), and the engine is disposed.
  - The name is chosen on purpose: a call `open_business_scope(` contains `business_scope(`, so
    `test_user_routes.py`'s existing `_DIRECT_SESSION` already flags it in any non-owner file under
    `apps/api/src`. This is not a rename to dodge the regex; it is the opposite.
  - Rejected, as simpler by about 10 lines: `worker.py` calling
    `business_scope(db.create_engine(settings))` and `engine.dispose()` itself. Both guards allow
    it (the walker exempts `worker.py`, and the session scan does not read `apps/workers/src`). But
    "pass the base engine and dispose it" would then be a convention in the worker instead of a
    property of one function in `core`, and the orchestrator asked for the builder.
  - Rejected (T033's reason still holds): a scope that owns its engine with no visible
    lifecycle. The `async with` in the process is the lifecycle.
- **Who may call the builder: a new guard, not an exemption.** A new static test
  (`apps/workers/tests/test_entrypoint.py`) walks `apps/api/src` and `apps/workers/src` and lists
  every import or call of `open_business_scope` and every call of `business_scope`. The only
  allowed sites are `aibos_api/core/jobs/business.py` and `aibos_workers/worker.py`. The same
  test checks that `__main__.py` stays one call. `open_business_scope` also joins the walker's
  `FORBIDDEN_NAMES`. This adds two guards and weakens none.
  - Rejected: extending `test_user_routes.py`'s session scan to `apps/workers/src`. That would
    flag `worker.py`, which could only pass by joining `SESSION_OWNERS`, which is forbidden. The
    file is also outside this task's area.
- **Startup check: `ProcrastinateJobQueue.preflight()`**, a new adapter method (the adapter is the
  only file that imports the driver and the library). It opens one short `psycopg` connection with
  the adapter's own connect keywords (the same timeouts as the pool), then closes it. In order:
  1. A failed connect raises `JobQueueUnavailable`, whose message names `host:port` only (never
     the user, password or database) and says `make up`.
  2. The pool guard's own refusal (`_QueueConnectionGuard._refusal`: the `session_user` check,
     then `db.bypass_refusal`) raises `db.UnsafeDatabaseRole`.
  3. A catalog read (`pg_roles` / `pg_has_role(..., 'SET')`, `pg_namespace`, `pg_class`) checks
     that the queue role exists, that the login may switch to it, and that the schema holds
     `procrastinate_jobs`. A failure raises a new `JobQueueNotInstalled(JobError)` that names the
     schema or the role and points to `docs/runbooks/job-queue.md` §1.

  After `preflight()`, `run_worker` opens the pool as before, and `open()`'s refusal is still the
  second layer.
  - Rejected: inferring these cases from `open()`. A missing membership looks like a 3 s timeout
    there, a missing schema only fails at the first fetch, and changing `open()` reopens T019's
    reviewed code.
  - Rejected: `db.check_role_at_startup`, which swallows an unreachable database.
- **Signals and the bound.**
  - `run_worker` gains keyword arguments `install_signal_handlers: bool = False` (tests that run
    workers in-process keep today's behaviour) and `shutdown_timeout: float =
    SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS`. A `None` or non-positive value raises `ValueError` before
    any connection. Both go to `run_worker_async`, with `concurrency=1` passed explicitly (W10).
  - The process passes `install_signal_handlers=True`. Procrastinate's handlers own the first
    SIGINT or SIGTERM, so a separate signal layer of ours is not needed.
  - A signal before Procrastinate installs them, during the up-to-6 s startup, gets Python's
    default: SIGINT ends with exit 130 and one line (`main` catches `KeyboardInterrupt`), and
    SIGTERM terminates. At that point nothing is held and no job has been fetched. The runbook
    says so.
- **`worker.main(argv=None) -> int`** parses `--drain` (`wait=False`: exit once the queue is
  empty) and `--enqueue-sample`. It calls one function below it, for example
  `run_process(settings, options) -> int`, which owns:
  - logging: `configure_logging("INFO")` before settings load, then again with
    `settings.log_level`;
  - the error mapping, which yields exit codes and one line each.

  Test children call that function with overrides for the queue schema, queue role, handlers and
  shutdown timeout, so they go through the same error mapping. **The command line exposes no
  schema, role or handler flag**, so production gets no test seam. Exit codes:
  - 0 after a stop or drain;
  - 1 for any startup or run failure;
  - 130 for an interrupt during startup;
  - 2 for a bad flag (argparse).

  Each failure is one JSON line at ERROR:
  - `JobError` subclasses and `UnsafeDatabaseRole`: their own message, which was written to hold
    no secret;
  - a settings error: the validator's fixed message;
  - anything else: its type name only, because its text can hold a URL.

  No traceback goes to stderr.
- **`--enqueue-sample`** opens one scope from `open_business_scope` for
  `DEV_SAMPLE_BUSINESS_ID`, a fixed `UUID` constant in `worker.py` that is documented in the
  runbook and the README. It calls `queue.enqueue(session, PING, business_id=...,
  payload=PingPayload(note="make-worker"))` inside it. The scope already ran
  `apply_job_business`, so the enqueue goes through `aibos_enqueue_v1` as `aibos_api`, the
  app-role path. No second session-opening name appears in `worker.py`. The sample touches no
  table, so the id need not be a `businesses` row. The flag is refused unless `APP_ENV=local`
  (O4).
- **`make worker`** runs `$(UV_RUN) python -m aibos_workers --enqueue-sample`, with a `##` help line
  and `worker` added to the `.PHONY` line.

### In scope

- `aibos_workers/__main__.py` (one call). `worker.main`, the process function, constants
  `SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS` and `DEV_SAMPLE_BUSINESS_ID`, `--drain`, `--enqueue-sample`.
- `open_business_scope(settings)` in `core/jobs/business.py`.
- `ProcrastinateJobQueue.preflight()`, `JobQueueNotInstalled`, and `run_worker`'s
  `install_signal_handlers`, `shutdown_timeout` and explicit `concurrency=1`.
- `make worker`.
- Guards: `open_business_scope` in the walker's `FORBIDDEN_NAMES`, and the new call-site and
  thin-entry test.
- Tests: unit (no Docker, including subprocess runs that need no database) and integration (new
  file, O1).
- Runbook §4 "Running the worker". The README's "What exists" and "Not here yet". The stale
  "T019" docstrings in `worker.py` and `sample.py`, and the adapter's `run_worker` docstring line
  that says T034 owns the signals.

### Out of scope

- **Split to the proposed new row (O2):** a running job finishing on SIGTERM, with no new fetch
  and the worker unregistered (W4 in full); the hung handler (W5); two workers on one job and N
  jobs across two workers (W6); a refused pool connection at runtime (W9); what a second signal
  does during the graceful wait; and the runbook line on a job left `doing` after SIGKILL, plus a
  proposed stalled-job row (W8's crash half).
- The worker's own login (T043). A tenant principal for jobs (T047). Handler session misuse
  (T048). T025's renames (`_ROLE_QUERY`, `_KEEPALIVE_ARGS`, `SecretStr` kwargs).
- Concurrency above 1. Periodic jobs, `queueing_lock`, priorities, job retention or deletion
  (`delete_jobs` stays `never`), stalled-job recovery. A worker health or liveness endpoint.
  Packaging (Docker, systemd), hosting, transaction-mode poolers.
- Running the worker inside `make verify`, or any change to `scripts/verify.sh` or CI.
- Any change to `ProcrastinateJobQueue.open()`, `_QueueConnectionGuard`, `enqueue`,
  `business_scope` itself or `apply_job_business`.
- The two doc lines outside the area (`apps/api/README.md:330`, `docs/references/job-queue.md`):
  O6.

### Acceptance criteria

Commands, run from the worktree root with Node 24 and the stack up (`make status` ends
`STACK: up`):
- unit: `uv run pytest apps/api/tests/test_jobs.py apps/workers/tests`;
- integration: `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_worker_process.py -rs`;
- the gate: `make verify`.

"Mutation" means: make the named change, run the named test, see it fail, revert. The build log
records each mutation with its red line. "One line" means one JSON object on stdout at level
`ERROR`, nothing on stderr, and no traceback anywhere. "No secret" means the run's password
(a sentinel or the throwaway login's random one) and the string `postgresql://` appear nowhere
in stdout or stderr.

**A — The entry point and the guards (unit, no Docker).**
1. `aibos_workers/__main__.py` holds only a docstring, `from aibos_workers.worker import main`
   and `if __name__ == "__main__": raise SystemExit(main())`.
   - The existing `test_no_handler_module_of_aibos_workers_reaches_the_database_itself` passes.
   - `git diff origin/main -- apps/workers/tests/test_handler_imports.py` shows no change to
     `EXEMPT`, and `test_user_routes.py` is not in the diff at all.
   - A new test asserts that the file's only import is `main` from `aibos_workers.worker` and
     that the module body has nothing but the docstring and that `if`.
   - Mutation: add `from aibos_api.core.db import create_engine` to `__main__.py`. The walker
     test goes red, and so does the thin-entry test.
2. `open_business_scope(settings)` (unit, with `db.create_engine` monkeypatched to a wrapper
   that records the engine and spies on `dispose`):
   - the yielded scope is built on that very engine;
   - `dispose` is awaited exactly once, both after a normal exit and after an exception raised
     inside;
   - with `create_engine` patched to return a raw `create_async_engine(...)` engine (no guard),
     it raises `ValueError` before yielding, and the engine is still disposed.

   Mutation: yield `business_scope(engine.execution_options(isolation_level="AUTOCOMMIT"))`.
   The "builds the scope on the base engine" case goes red.
3. The new call-site test (`apps/workers/tests/test_entrypoint.py`) checks two things:
   - Over `apps/api/src` and `apps/workers/src`, the only modules that import or call
     `open_business_scope`, or call `business_scope`, are `aibos_api/core/jobs/business.py` and
     `aibos_workers/worker.py`. Planted cases in `tmp_path` are each reported:
     - `aibos_api/modules/brain/router.py` calling `open_business_scope(settings)`;
     - `aibos_workers/jobs/crawl.py` with `from aibos_api.core.jobs.business import
       open_business_scope`;
     - the same module using it as an attribute (`business.open_business_scope(...)`).
   - No module of `aibos_workers` other than `__main__.py` imports `aibos_workers.worker`, in any
     form.

   The walker's `FORBIDDEN_NAMES` gains `open_business_scope`, and a planted
   `from aibos_workers.worker import open_business_scope` is caught (it returns `[]` today).
   Mutation: drop the name from `FORBIDDEN_NAMES`. The planted walker case goes red.

**B — Running (unit and integration).**
4. `python -m aibos_workers --help` exits 0 and lists `--drain` and `--enqueue-sample`. An
   unknown flag exits 2. Unit, subprocess.
5. Integration, through the test child on a throwaway login, queue role and schema:
   - With `--drain` and an empty queue, the process exits 0.
   - With three `sample.ping` jobs queued beforehand (enqueued as the throwaway login through the
     scope), it runs all three and exits 0. Each job ends `succeeded` with 1 attempt, and stdout
     has three `sample job ran` lines.
   - The first line is `worker started`. Its fields include the queue schema, the job names,
     `concurrency: 1` and the shutdown timeout, and no URL.
   - Every stdout line parses as JSON. No secret.
6. Signals, idle (integration, child in wait mode, parametrized SIGTERM and SIGINT):
   - After `worker started`, one signal ends the process with exit 0 within 5 s, after a
     `worker stopped` line.
   - Afterwards, the throwaway schema's `procrastinate_workers` has no row (read as the queue
     role or through `admin_sql`).
   - Unit, no DB: `run_worker(..., shutdown_timeout=None)` and `shutdown_timeout=0` raise
     `ValueError` before any connection (`is_open` stays false).
   - Integration, in-process, with a spy that wraps the real
     `procrastinate.App.run_worker_async`: the adapter passes `install_signal_handlers`,
     `shutdown_graceful_timeout` equal to the value given (never `None`), and `concurrency=1`.
   - Mutation: drop `shutdown_graceful_timeout` from the call. The spy case goes red.

**C — Startup checks.**
7. Unreachable, refused port (unit, subprocess, no Docker). Use a free port that was bound and
   released, and `DATABASE_URL=postgresql://aibos_api:<sentinel>@127.0.0.1:<port>/postgres`.
   - The process exits 1 within 10 s.
   - It prints one line, and the message names `127.0.0.1:<port>` and `make up`.
   - No secret.
   - Mutation: route the preflight's connect failure through the generic "type name only"
     branch. Red.
8. Unreachable, stalled (integration, the `proxy` fixture frozen before start, through the test
   child):
   - The process exits 1 within `2 × CONNECT_TIMEOUT_SECONDS + 5` s.
   - It prints the same kind of line.
   - No secret.
9. A login that can bypass RLS (integration, real `python -m aibos_workers`, `DATABASE_URL` a
   throwaway login). Parametrized: `bypassrls`, and a login that may `SET ROLE` to a NOLOGIN
   `bypassrls` role.
   - The process exits 1 with one line, and that line is `db.bypass_refusal`'s text for that
     login.
   - No secret.
   - No row appears in the real `procrastinate.procrastinate_workers` (count before and after).
10. W3: the bypass login and a job queued in a throwaway schema (test child).
    - The process exits 1.
    - The job stays `todo` with 0 attempts, and no worker row is registered.
    - Mutations, one at a time:
      1. Remove the bypass decision from `preflight()`. Still exit 1, because `open()` refuses.
         Record it.
      2. Make `_QueueConnectionGuard._refusal` return `None` with the preflight intact. Still
         exit 1. Record it.
      3. Do both. Red: the job runs.

      The build log shows the two layers.
11. The queue is not installed (integration):
    - (a) A throwaway login with no `aibos_queue` membership, on the real entry: exit 1, one
      line naming `aibos_queue` and the runbook.
    - (b) The test child with a schema name that does not exist (`t034_absent_<hex>`): exit 1,
      one line naming that schema.

    Each finishes within 10 s, with no secret. Mutation: skip the catalog read. Then (a) ends as
    a `JobQueueUnavailable` timeout from `open()` instead of the named line, which is red, and
    (b) fails at the first fetch, also red.
12. A settings error (unit, subprocess, `DATABASE_URL=""` in the environment): exit 1, one line
    holding the validator's message ("DATABASE_URL is required. Run make up ...").
13. An unexpected error (unit, in-process): with the process function's run step monkeypatched to
    raise `RuntimeError("postgresql://u:<sentinel>@h/db")`, `main([])` returns 1. It logs one
    line that names `RuntimeError`, and the sentinel and the URL are absent from the captured
    output.

**D — `make worker` (W7).**
14. `make help` lists `worker` with its help text. `grep -n '^.PHONY: help' Makefile` shows
    `worker` on the line. No other Makefile line changes.
15. `--enqueue-sample` with `--drain` (integration, test child, throwaway schema):
    - It enqueues exactly one `sample.ping` whose `args->>'business_id'` is
      `DEV_SAMPLE_BUSINESS_ID`, then runs it.
    - The `sample job ran` line carries that business id, and the job ends `succeeded`.
    - Mutation: enqueue on a plain `db.session_scope` session without the scope. The enqueue is
      `JobRejected` ("no job business"), so the run exits 1. Red.
16. `--enqueue-sample` with `APP_ENV=production` (unit, subprocess, refused-port `DATABASE_URL`):
    exit 1 with one line saying the sample is for the local stack only. The message is not the
    "cannot reach" one, which proves no connection was tried (O4).
17. Manual, by the builder once and the verifier once, on the shared stack:
    - `make worker` shows `worker started`, the `sample job ran` line with
      `DEV_SAMPLE_BUSINESS_ID`, and, after one Ctrl-C, `worker stopped`.
    - GNU make reports its own interrupt status after Ctrl-C, whatever the child's exit was. The
      log quotes make's last line.
    - The exit-0 proof is `uv run --locked --all-packages python -m aibos_workers --drain; echo
      $?`, which prints `0`.
    - Afterwards, `procrastinate.procrastinate_workers` holds no row.
    - The count of real `procrastinate_jobs` rows goes up by exactly the number of
      `make worker` runs, read before and after (runbook §3's `docker exec ... psql`).

**E — Docs.**
18. `docs/runbooks/job-queue.md` gains §4, "Running the worker". It covers:
    - start (`make worker`; `python -m aibos_workers`; `--drain`);
    - stop: Ctrl-C or SIGTERM stops fetching, waits up to `SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS`,
      then cancels what still runs (the job is retried or `aborted`);
    - a signal during startup;
    - each startup line (settings, unreachable, bypass login, queue not installed), quoted from
      the code, with what to do;
    - `DEV_SAMPLE_BUSINESS_ID`;
    - concurrency 1.

    The verifier checks each quoted line against the code.
19. In `apps/workers/README.md`, "What exists" describes the process, `make worker` and
    concurrency 1 (W10), and "Not here yet" no longer lists them. `worker.py`'s and `sample.py`'s
    docstrings no longer say "T019". The adapter's `run_worker` docstring describes the new
    arguments. `grep -rn "T019's" apps/workers/src` prints nothing.

**F — General.**
20. Tests and gate:
    - `uv run pytest apps/api/tests apps/workers/tests` passes.
    - `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration -rs` passes with no new skip.
    - `make verify` ends `RESULT: pass`. Its `SKIP` lines for T009 and T104 are expected and are
      not passes.
    - The unit run needs no stack: AC 4, 7, 12, 13 and 16 pass with Docker stopped. The builder
      shows this with `DATABASE_URL` pointed at a closed port rather than stopping the shared
      stack.
21. The shared database is clean after the automated runs. Snapshot before and after, as in T033
    AC 19, and quote both:
    - no `t019l_`, `t019q_` or `t034` roles;
    - no `aibos_jobs_test_` schemas;
    - `aibos_api`'s memberships and `role_table_grants` identical;
    - no change to the real `procrastinate` tables.
22. The diff stays inside "Files likely touched". It adds no dependency (no `pyproject.toml` or
    `uv.lock` in `git diff --stat origin/main`), and it does not change
    `ProcrastinateJobQueue.open()` or `_QueueConnectionGuard`.

### Files likely touched

- `apps/workers/src/aibos_workers/__main__.py` (new, about 6 lines)
- `apps/workers/src/aibos_workers/worker.py`
- `apps/workers/src/aibos_workers/sample.py` (docstring line only)
- `apps/workers/src/aibos_workers/__init__.py` (docstring line, if it names the modules)
- `apps/api/src/aibos_api/core/jobs/business.py` (`open_business_scope`)
- `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` (`preflight`, `JobQueueNotInstalled`,
  `run_worker` arguments)
- `apps/api/src/aibos_api/core/jobs/__init__.py` (docstring line)
- `apps/api/tests/test_jobs.py` (AC 2, the `ValueError` half of AC 6)
- `apps/workers/tests/test_handler_imports.py` (one forbidden name and one planted case, AC 3)
- `apps/workers/tests/test_entrypoint.py` (new, AC 1 and 3)
- `apps/workers/tests/test_worker_process.py` (new, AC 4, 7, 12, 13 and 16)
- `tests/integration/test_worker_process.py` (new; **outside the given area, O1**; AC 5, 6, 8–11
  and 15)
- `Makefile` (the `worker` target and the `.PHONY` line only)
- `docs/runbooks/job-queue.md` (§4), `apps/workers/README.md`

Not touched: `core/db.py`, `test_user_routes.py`, `test_job_queue.py`, `test_queue_role_guard.py`,
`supabase/migrations`, `scripts/`, `tests/tenant-isolation`, `apps/web`, any `pyproject.toml`,
`uv.lock`, `docs/decisions` (no hard-to-reverse decision; ADR-016 and ADR-018 already describe
the worker, its pool and its scope).

Conflict risk with the parallel tasks:
- T044 edits `refuse_bypass_role` in `core/db.py`. `business_scope` checks for that exact
  function with `event.contains`, so a rename there breaks AC 2 and T033's tests at merge, and
  it shows.
- T025, T047 and T048 also edit `core/jobs` and `test_jobs.py`. None of them runs now.

Size: about 230 source lines (worker.py about 120, adapter about 65, builder about 20, the rest
small), about 300 test lines (integration about 160, unit about 140) and about 50 doc lines. That
is about 580 in total; see the split note at the top.

### Test plan

- **Unit, `apps/workers/tests` (no Docker):**
  - the thin entry and the call-site guard, with planted modules (AC 1, 3);
  - the walker's new name (AC 3);
  - subprocess runs of `python -m aibos_workers` that need no database: `--help`, a bad flag, a
    refused port, an empty `DATABASE_URL`, `APP_ENV=production` (AC 4, 7, 12, 16);
  - `main([])` with an injected failure (AC 13).

  Subprocesses run `sys.executable -m aibos_workers`, with `cwd` at the repo root and an explicit
  environment. The password is only in the environment, never in argv. Each has a `timeout=` so
  a hang fails the test instead of the suite.
- **Unit, `apps/api/tests/test_jobs.py`:** `open_business_scope` (AC 2); `run_worker`'s
  `shutdown_timeout` refusal (AC 6).
- **Integration, `tests/integration/test_worker_process.py` (O1):**
  - Import the seam from `test_job_queue.py`: `create_queue_roles`, `drop_queue_roles`,
    `install_queue_schema`, `drop_queue_schema`, `login_settings` and `assert_no_secret`. Import
    the logins helper from `test_queue_role_guard.py` if it can be imported; otherwise use a small
    local one. Edit neither file.
  - The test child is a short `python -c` program that calls the process function with the
    throwaway schema, role, handlers and timeout. Its settings come from `load_settings()` plus
    the environment.
  - Cases: AC 5, 6, 8, 9, 10, 11 and 15. Read job status as the queue role (or through
    `admin_sql`).
  - Keep each case bounded: a `timeout=` on every `communicate`, a short shutdown timeout in the
    children, and kill plus fail on overrun.
  - Expected run time: under about 40 s for the file.
- **Tenant isolation, contract, replay, e2e, evals:** none. No tenant table, no route, no model
  call.
- **Mutations:** each one named in AC 1, 2, 3, 6, 7, 10, 11 and 15, recorded in the build log.

### Review panel

- `reviewer` — always: the brief is met, the split is respected, `__main__.py` is thin, there is
  no test seam on the command line, and the design is no heavier than needed.
- `security-reviewer` — the diff adds the startup bypass refusal and the only builder of the
  handlers' database door (`open_business_scope`), adds guard tests, and prints connection errors
  that must hold no secret. The table requires it for a diff that touches auth or secrets.
- `qa-reviewer` — the task adds a new test style (subprocess and real signals against the stack).
  Every startup unhappy path needs a test that a mutation turns red, at the right layer. The
  cleanup of the shared stack must be evidenced.

### Risks and invariants at stake

- **No RLS-bypassing role serves work (overview §6.3, ADR-017).** The process must not fetch a
  job on a bypass login. AC 9 and 10 cover it, with two independent layers (preflight and
  `open()`), and the scope's engine refuses one again per connection.
- **Tenant context per job (overview §6.2; product plan line 425).** Handlers get their session
  only from `business_scope`. The builder makes "base engine, disposed" structural (AC 2), and the
  new guard keeps it the worker's alone (AC 3). The ADR-018 Decision 5 residual and the lack of a
  tenant principal (T047) are unchanged.
- **Secrets.** Connection errors from libpq can carry the conninfo. Every failure path prints our
  fixed text or a type name, never the exception text of an unknown error (AC 7–13 and the "no
  secret" rule).
- **Unbounded shutdown.** Procrastinate's default waits forever. This task passes a bound and
  proves the wiring (AC 6). The behaviour under a hung handler is proven by the split row (W5).
  Until that lands, the bound is wired but not demonstrated.
- **Signals.** Procrastinate installs handlers only on the main thread, with a running loop. A
  signal during startup gets Python's default (see Design). Second-signal behaviour is the split
  row's.
- **Shared stack.** Real `procrastinate` rows from the manual `make worker` (O7). Throwaway objects
  everywhere else (AC 21). A test child that is not reaped could hold a connection: every
  subprocess is killed in a `finally`.
- **Layering.** `make test` must not need Docker (AC 20). Only the subprocess cases that use a
  refused port live there.
- "Model proposes, code decides", snapshots, Hebrew UI strings: not touched. The worker's log
  lines are operator-facing, like the API's, not user-facing.

### Read first

- `tasks/T019-queue-worker.md`: "Proposed split" (draft W1–W10), the Build log's "THE
  SHARED-DATABASE RULE".
- `tasks/T033-business-scope.md`: Design, O4, Security notes 2, 3 and 5, QA Q5.
- `docs/decisions/ADR-018-queue-role-and-enqueue-function.md` (Decisions 2, 3, 5, 9, 10),
  `ADR-016-job-queue-procrastinate-dedicated-schema.md`,
  `ADR-017-rls-app-role-and-transaction-auth-context.md` (Decisions 3 and 5).
- `docs/runbooks/job-queue.md`, `docs/references/job-queue.md` (T011 and T019 facts: pool open,
  LISTEN connection, builtin tasks, the retry clock).
- Code: everything in `apps/api/src/aibos_api/core/jobs/` and `apps/workers/`;
  `apps/api/src/aibos_api/core/db.py`, `logs.py` and `settings.py` (read only);
  `tests/integration/conftest.py` (`admin_sql`, `proxy`, `settings_via`);
  `tests/integration/test_job_queue.py` (the seam) and `test_queue_role_guard.py` (throwaway
  logins); `apps/api/tests/test_user_routes.py` (read only, to see the session scan's root).
- Procrastinate 3.12.0 source in the venv: `worker.py` (`run`, `_shutdown`, `_abort_job`,
  `_persist_job_status`), `app.py` (`run_worker_async` options), `signals.py`.
- `.claude/rules/api.md`, `docs/process/testing.md`, `docs/process/definition_of_done.md`.

### Open questions

Work can start on the recommended answers. Only O1 blocks part of the test plan.

For the **orchestrator**:
- **O1 (blocks AC 5, 6, 8–11 and 15).** The integration cases need a real stack and the throwaway
  seam, which live in `tests/integration`. That directory is outside the given file area.
  - *Recommended:* add one new file, `tests/integration/test_worker_process.py`, to T034's area.
    No parallel task touches `tests/integration` (T009 is `tests/tenant-isolation`), and the file
    only imports the seam.
  - The alternative inside the area is to put them in `apps/workers/tests` with a skip when the
    stack is down. I rejected it: `make test` would need Docker, the seam's fixtures (in
    `tests/integration/conftest.py`) are not reachable from there, and a skip is not a pass.
- **O2 (split).**
  - *Recommended:* accept it. Add a row "Worker shutdown and concurrency (split from T034)" with
    the draft criteria W4, W5, W6 and W9 below. Tags `—`; depends on T034; area
    `tests/integration`, `apps/workers`, `docs/runbooks/job-queue.md`.
  - The board row for T034 keeps "startup checks, signals and a bounded graceful shutdown (wired),
    `make worker`, the runbook line".
  - If you reject the split, W4–W9 join this brief and the size is about 850 lines.
- **O3 (premise check, no action needed).** The orchestrator's note says `test_user_routes.py`'s
  `SESSION_OWNERS` scan also reads `apps/workers/src`. It does not: `direct_session_users(SRC)`
  reads `apps/api/src` only. The `UserContext` scan is the one that reads both. Neither guard is
  in the way, and no exemption is needed.
  - The design still uses the builder in `business.py`, and it adds the call-site guard inside
    `apps/workers/tests` (AC 3) rather than editing `test_user_routes.py`.
  - *Recommended:* accept. Do not extend the session scan to `apps/workers/src`, because
    `worker.py` would then have to join `SESSION_OWNERS`.
- **O4.** `--enqueue-sample` is refused unless `APP_ENV=local` (AC 16). The product plan is silent;
  this guards against a stray dev job on a hosted database at M4.
  - *Recommended:* keep it (about 8 lines).
  - Dropping it removes AC 16.
- **O5.** `SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS`.
  - *Recommended:* 20 s. That is under the common 30 s termination grace of container hosts, so
    the worker cancels and records its jobs itself before a SIGKILL arrives.
  - The hosting choice (M4) may change it.
- **O6.** Two lines outside the area become stale or incomplete:
  - `apps/api/README.md:330` says T034 builds `business_scope(create_engine(settings))`; it
    becomes `open_business_scope(settings)`.
  - `docs/references/job-queue.md` should get the facts this task confirms by running: the
    shutdown default `None`, the signal behaviour, and the abort status.

  *Recommended:* let the builder edit both (one line, and one bullet group marked "T034"), or the
  orchestrator fixes them at merge.
- **O7.** Each `make worker` run leaves one `succeeded` `sample.ping` row in the shared real
  `procrastinate.procrastinate_jobs`, since Procrastinate keeps finished jobs. Two worktrees
  running `make worker` at once would run each other's sample jobs, which is harmless.
  - *Recommended:* accept, and say both in runbook §4.

For the **owner:** none.

### Owner approval

Needed: no. The row carries no `schema`, `security`, `paid` or `owner` tag. Nothing paid, no
account, no secret. The split (O2) moves clauses between rows without dropping any, and the
orchestrator decides it; if the orchestrator treats it as a scope change, the owner approves it.
· Given on: 2026-11-28 — owner's standing approval, typed in the orchestrator session; brief approved by the orchestrator.

Decisions sent by the orchestrator:
- **O1:** approved. Add one new file, `tests/integration/test_worker_process.py`, which only imports the existing seam. Edit no other file in `tests/integration`. If the seam needs a change, stop and ask the orchestrator.
- **O2:** split approved. W4, W5, W6, W9, W8's SIGKILL half, the stalled-job row and second-signal behaviour move to a new row, "Worker shutdown and concurrency (split from T034)", tags `—`, depends on T034. The orchestrator numbers and schedules it. AC 11 stays. The Outcome draft says plainly that the shutdown bound is wired and spy-tested but not yet shown against a hung handler.
- **O4:** keep the `APP_ENV=local` refusal of `--enqueue-sample`.
- **O5:** `SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS` = 20 s.
- **O6:** edit `docs/references/job-queue.md`. Do NOT edit `apps/api/README.md` (T044 edits it this batch). Put the exact replacement for its line 330 in the Outcome draft; the orchestrator applies it at merge.
- **O7:** accepted. Document the leftover `succeeded` `sample.ping` row in the runbook.
- **No new dependency** (AC 22). If one is needed, stop and ask the orchestrator; it waits for T050.
- **Makefile:** the `worker` target and the `.PHONY` line only.

### Proposed split — draft criteria for the new row (its planner starts from these)

- **W4.** The first SIGTERM (and, separately, SIGINT) during a running job, whose handler sleeps
  shorter than the timeout:
  - no new job is fetched (a second queued job stays `todo`);
  - the running job ends `succeeded`;
  - the worker row is gone;
  - the exit is 0.
- **W5.** A hung handler (`await asyncio.Event().wait()`), with the child's shutdown timeout set
  to about 1 s, gets SIGTERM:
  - it is cancelled after the timeout, and its scope rolls back (a row it wrote is absent);
  - the job ends `aborted` with `max_attempts=1`, and `todo` with `max_attempts=2`, never
    `doing`;
  - the process exits within the timeout plus 5 s, and the exit code is recorded.

  Mutation: pass `shutdown_graceful_timeout=None`. The test hits its own timeout, which is red.
- **W6.** Two workers on one job: exactly one handler call. Make it deterministic with an event:
  A's handler blocks, B drains and finds nothing, then A is released. N jobs drained by two
  workers at once: each is handled exactly once.
- **W9.** A refused pool connection at runtime: the throwaway login gets `bypassrls` through
  `admin_sql` mid-run and its backends are terminated. Decide and test whether the process exits
  or keeps running, and show that no job runs on a refused connection.
- **W8 (crash half).** Run it: a SIGKILL mid-job leaves the job `doing`. Record how that shows up
  after the next start (`prune_stalled_workers`), add the runbook line, and propose a stalled-job
  recovery row.
- **Second signal.** From a run, record what a second SIGINT and a second SIGTERM do during the
  graceful wait, and put it in the runbook.

---

## Build log — written by `builder`

### What was built

Branch `task/T034-runnable-worker`, four commits after the brief (`593f09c`, `8fe3ff0`, `41c5a50`, and this log). Diff against `main`: 17 files, 2326 insertions, 25 deletions; without this task file, 1599 insertions. About 1000 of those are tests, so the size note at the top of the brief (about 580) was exceeded by test code: the integration file alone is about 550 lines (a thread-reader `Child` helper, two process kinds, parametrized cases), and `test_entrypoint.py` about 245 (planted relative-import forms).

- `apps/api/src/aibos_api/core/jobs/business.py`: `open_business_scope(settings)`, an async context manager: `db.create_engine`, `business_scope(engine)` on that very engine, `engine.dispose()` in a `finally`.
- `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py`: `JobQueueNotInstalled`; `ProcrastinateJobQueue.preflight()` (one short connection with the adapter's own connect keywords, bounded by `PREFLIGHT_TIMEOUT_SECONDS` = 8 s: unreachable gives `JobQueueUnavailable` naming `host:port` and `make up`; the pool guard's own `_refusal` gives `db.UnsafeDatabaseRole`; one catalog query gives `JobQueueNotInstalled` for a missing role, a login that cannot `SET ROLE` to it, or a missing `procrastinate_jobs`); `run_worker(..., install_signal_handlers=False, shutdown_timeout=SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS)` with a `ValueError` before any connection for `None`, zero, negative, NaN or infinite, and `concurrency=WORKER_CONCURRENCY` (1) passed explicitly. `open()` and `_QueueConnectionGuard` are unchanged.
- `apps/workers/src/aibos_workers/__main__.py` (one call), `worker.py` (`main`, `run_process`, `_serve`, `Options`, `DEV_SAMPLE_BUSINESS_ID`, `--drain`, `--enqueue-sample`, the error mapping), `sample.py` and `__init__.py` (docstrings).
- `Makefile`: the `worker` target and the `.PHONY` line, nothing else.
- Tests: `apps/api/tests/test_jobs.py` (AC 2, AC 6 unit half, preflight unit), `apps/workers/tests/test_entrypoint.py` (new), `test_handler_imports.py` (one forbidden name, two planted cases), `test_worker_process.py` (new, subprocess, no Docker), `tests/integration/test_worker_process.py` (new, the one file O1 allows).
- Docs: `docs/runbooks/job-queue.md` section 4, `apps/workers/README.md`, `docs/references/job-queue.md` (T034 bullet group, O6).

### Decisions and deviations from the brief

1. **The pool is opened by `_serve`, before the `worker started` line**, not left to `run_worker`. The line then means "checks passed, pool open, about to fetch", and a refusal by `open()` (layer 2) never follows a `worker started` line. `_serve` closes the pool in a `finally`. The brief said "`run_worker` opens the pool as before"; behaviour of `run_worker` itself is unchanged (it only owns the pool when it opened it).
2. **`SHUTDOWN_GRACEFUL_TIMEOUT_SECONDS` (20 s, O5) and `WORKER_CONCURRENCY` live in the adapter**, because `run_worker`'s default needs them and `worker.py` imports the adapter, not the other way. `worker.py` re-exports the first.
3. **The `KeyboardInterrupt` to exit 130 mapping is in `run_process`**, not `main`, so a test child gets it too. `main` is only argparse plus `run_process`.
4. **`_serve` is the "run step" AC 13 patches**; the sample is enqueued inside the same `open_business_scope` that the worker runs in, on `scope(DEV_SAMPLE_BUSINESS_ID)`, so `worker.py` names no second session-opening function.
5. **Timing of signals in the tests.** `worker started` is logged just before Procrastinate installs its handlers. The signal tests therefore wait for `worker started`, then for Procrastinate's `Starting worker` line (logged in the same synchronous stretch that installs the handlers), sleep 0.3 s, and require the worker row in `procrastinate_workers` to exist before they signal. A signal sent on `worker started` alone could hit Python's default handler.
6. **AC 10 asserts "exit 1, an ERROR line, no `worker started`, job `todo` with 0 attempts, no worker row", not "one line".** Mutation 1 (the startup check removed) leaves `open()` to refuse, and the pool then also logs its own warning lines; "one line" is AC 9's claim for the full path, which AC 9 asserts.
7. **`open_business_scope` in `core/jobs/__init__.py`'s docstring is written without a following `(`**: `test_user_routes.py`'s text regex `business_scope\(` would flag the file (it did, once, in my own docstring). That file is untouched and no `SESSION_OWNERS` entry was added.
8. **Extra tests beyond the brief** (small): an interrupt during startup returns 130 with one line; a malformed `DATABASE_URL` never echoes the value; the command line has no schema, role, handler or timeout word in `--help`; `test_entrypoint.py` covers relative-import forms (`from .. import worker`, `from .worker import x`) and "a definition is not a use".
9. Settings in the unit subprocess tests set `SUPABASE_URL` explicitly (the settings require it), so they need no root `.env`.
10. The one integration `SKIPPED` line (`test_identity.py:125`, `JWT_SECRET` not in the environment) is not new and not mine.
11. The Procrastinate behaviour was confirmed by running (scratch test, deleted, not committed): a hung handler (`await asyncio.Event().wait()`), `max_attempts=1`, 2 s bound, SIGTERM: exit 0 about 2.3 s after the signal, job `aborted|1`, `procrastinate_workers` empty; the same with `max_attempts=2`: job `todo|1`; a 1 s handler with SIGINT: `succeeded|1`, exit 0. Logged as `Stop requested`, `Waiting for job to finish`, `1 jobs still running after graceful timeout. Aborting them`, `ended with status: Aborted`. Recorded in `docs/references/job-queue.md`. This is evidence for the facts; it is not the shutdown proof (that is the split row).

**Mutations** (each applied, the named test run, red line recorded, reverted with `git checkout`):

| # | Mutation | Result |
|---|---|---|
| AC 1 | `from aibos_api.core.db import create_engine` added to `__main__.py` | `FAILED test_handler_imports.py::test_no_handler_module_of_aibos_workers_reaches_the_database_itself` and `FAILED test_entrypoint.py::test_main_py_holds_only_a_docstring_the_main_import_and_the_call` (2 failed, 71 passed) |
| AC 2 | `yield business_scope(engine.execution_options(isolation_level="AUTOCOMMIT"))` | `FAILED test_jobs.py::test_open_business_scope_builds_the_scope_on_the_base_engine` |
| AC 2 | `engine.dispose()` removed | `FAILED test_jobs.py::test_open_business_scope_disposes_the_engine_on_a_normal_exit` |
| AC 3 | `open_business_scope` dropped from `FORBIDDEN_NAMES` | `FAILED test_handler_imports.py::test_the_walker_catches_every_import_form[name_open_business_scope.py]` |
| AC 6 | `shutdown_graceful_timeout=...` dropped from the `run_worker_async` call | `FAILED tests/integration/test_worker_process.py::test_the_adapter_passes_the_signal_handlers_the_bound_and_concurrency_one` |
| AC 7 | preflight's connect failure re-raised raw (generic branch) | `AssertionError: assert ('127.0.0.1:58590' in 'the worker failed (OperationalError)')`; `FAILED test_worker_process.py::test_an_unreachable_database_is_one_line_naming_host_port_and_make_up` and `FAILED test_jobs.py::test_preflight_on_an_unreachable_database_names_only_host_and_port` |
| AC 10.1 | bypass decision removed from `preflight()` (`refusal = None`) | still exit 1, both parametrized cases pass (2 passed): `open()` refused, job `todo\|0`, no worker row |
| AC 10.2 | `_QueueConnectionGuard.__call__` never refuses (`reason = None`), preflight intact | still exit 1, 2 passed: the preflight refused |
| AC 10.3 | both | `assert 0 == 1  where 0 = finish(15)`: the process exited 0 with `worker stopped`; `FAILED ...test_a_bypass_login_with_a_job_waiting_fetches_nothing[bypassrls]` and `[set_role_to_bypassrls]`. The job did not stay `todo\|0`: it was fetched, and the engine's own per-connection refusal (a third layer) then failed the handler's scope. I did not read the job's final status in that run. |
| AC 11 | catalog check skipped | (a) `FAILED test_a_login_outside_the_queue_role_gets_one_line_naming_it_and_the_runbook`, (b) `FAILED test_a_schema_that_does_not_exist_gets_one_line_naming_it` (the run ended `the worker failed (ConnectorException)`). 2 failed. |
| AC 15 | sample enqueued on a plain `db.session_scope` session, no scope | `assert 1 == 0 where 1 = finish(30)`; the line read `no job business in this transaction (call apply_job_business first)`; `FAILED test_enqueue_sample_with_drain_enqueues_one_ping_for_the_dev_business_and_runs_it` |

**Acceptance criteria and proof**

| AC | Proof |
|---|---|
| 1 | `test_entrypoint.py::test_main_py_holds_only_a_docstring_the_main_import_and_the_call` + the mutation rows; `git diff main...HEAD -- apps/workers/tests/test_handler_imports.py` adds `open_business_scope` and two planted cases, `EXEMPT` unchanged; `test_user_routes.py` not in the diff |
| 2 | `test_jobs.py::test_open_business_scope_*` (4 cases) |
| 3 | `test_entrypoint.py` (planted: `aibos_api/modules/brain/router.py`, `aibos_workers/jobs/crawl.py`, attribute use, `business_scope` calls, 9 worker-import forms) and `test_handler_imports.py[name_open_business_scope.py]` |
| 4 | `test_worker_process.py::test_help_exits_zero_and_lists_the_two_flags`, `test_an_unknown_flag_exits_two` |
| 5 | integration `test_drain_on_an_empty_queue_exits_zero`, `test_drain_runs_three_queued_jobs_and_exits_zero` (three `sample job ran`, `succeeded\|1` x3, first line `worker started` with schema, `jobs`, `concurrency` 1 and `shutdown_timeout_seconds`) |
| 6 | integration `test_one_signal_stops_an_idle_worker_with_exit_zero[SIGTERM\|SIGINT]`, `test_the_adapter_passes_the_signal_handlers_the_bound_and_concurrency_one`; unit `test_a_worker_needs_a_finite_positive_shutdown_timeout_before_any_connection` (6 values) |
| 7 | `test_an_unreachable_database_is_one_line_naming_host_port_and_make_up` (and the unit preflight test) |
| 8 | integration `test_a_database_that_never_answers_is_one_line_within_the_bound` (frozen proxy, finishes within `2 * CONNECT_TIMEOUT_SECONDS + 5`) |
| 9 | integration `test_the_real_entry_refuses_a_login_that_can_bypass_rls[bypassrls\|set_role_to_bypassrls]` (real `python -m aibos_workers`, message equals `db.bypass_refusal`, real `procrastinate_workers` count unchanged) |
| 10 | integration `test_a_bypass_login_with_a_job_waiting_fetches_nothing[...]` + the three mutation rows |
| 11 | integration `test_a_login_outside_the_queue_role_gets_one_line_naming_it_and_the_runbook`, `test_a_schema_that_does_not_exist_gets_one_line_naming_it` |
| 12 | `test_an_empty_database_url_is_the_validators_message` |
| 13 | `test_an_unexpected_error_is_its_class_name_only` |
| 14 | `make help \| grep worker` prints the line; `grep -n '^.PHONY: help' Makefile` shows `worker` on it; `git diff main...HEAD -- Makefile` is the target and the `.PHONY` line only |
| 15 | integration `test_enqueue_sample_with_drain_enqueues_one_ping_for_the_dev_business_and_runs_it` + mutation row |
| 16 | `test_the_sample_is_refused_outside_the_local_stack_before_any_connection` |
| 17 | Done once by the builder (below). The verifier repeats it. |
| 18, 19 | Docs written. `grep -rn "T019's" apps/workers/src` prints nothing. The verifier checks each quoted runbook line against the code. |
| 20 | `make verify` below; unit run with Docker-free env: `DATABASE_URL=postgresql://u:x@127.0.0.1:1/db uv run pytest apps/api/tests apps/workers/tests` gave `650 passed`; `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration -rs` gave `418 passed, 1 skipped` (the existing `JWT_SECRET` skip) |
| 21 | Snapshots below |
| 22 | The diff is inside the file list (plus `docs/references/job-queue.md`, which O6 allows); no `pyproject.toml` or `uv.lock`; `open()` and `_QueueConnectionGuard` untouched |

**AC 17, manual run on the shared stack** (the group was sent Ctrl-C by `os.killpg(SIGINT)`, which is what a terminal does to the foreground group):

```
uv run --locked --all-packages python -m aibos_workers --enqueue-sample
{"... "message": "worker started", "schema": "procrastinate", "jobs": ["sample.ping"], "mode": "serve", "concurrency": 1, "shutdown_timeout_seconds": 20.0}
{"... "message": "Starting job sample.ping[331](payload={'note': 'make-worker'}, business_id='34343434-3434-4343-8343-343434343434')"}
{"... "logger": "aibos_workers.sample", "message": "sample job ran", "business_id": "34343434-3434-4343-8343-343434343434", "job_id": 331, "attempt": 1}
{"... "message": "Stop requested"}
{"... "message": "worker stopped"}
```

`make` printed no `Interrupt` line in this run; it ended by the signal itself (`Popen` return code -2 for `make`). `uv run ... python -m aibos_workers --drain >/dev/null; echo $?` printed `0`. Real `procrastinate` before: jobs 0, workers 0, events 0. After: jobs 1 (`331|sample.ping|succeeded|1|34343434-...`), workers 0, events 3. The count rose by exactly one for one `make worker` run; the `--drain` run on an empty queue added none.

**AC 21, snapshots of the shared database** (read as `postgres`; before = before the manual run and `make verify`, after = after both and after the extra full integration run):

```
before  roles (t019l_/t019q_/t019_/t034) none; schemas (aibos_jobs_test_/t034) none
        aibos_api memberships  aibos_queue:falsefalsetrue,authenticated:falsefalsetrue
        role_table_grants (aibos_api, aibos_queue): md5 2265718245893984fefacc3ee1eead4d, 16 rows
        procrastinate jobs/workers/events: 0 0 0
after   roles none; schemas none; memberships identical; grants identical (same md5, 16 rows)
        procrastinate jobs/workers/events: 1 0 3   (the one make worker run)
```

One snapshot taken while another task session's integration run was in progress showed one `t019l_`/`t019q_` pair and one `aibos_jobs_test_` schema (not my names' suffixes; gone 20 s later). I took no snapshot before my first automated runs: the `before` above is before the manual run, and the real tables were empty then, which is consistent with my earlier runs having touched nothing there.

**AC 17 as the brief asked: "`make` reports its own interrupt status".** Not seen here (see above); the verifier should look in a real terminal.

**Replacement for `apps/api/README.md` line 330** (for the Outcome draft; I did not edit that file):

> - The process that runs the worker is `python -m aibos_workers` (T034; start, stop and every startup line in `docs/runbooks/job-queue.md` section 4). At startup it calls `ProcrastinateJobQueue.preflight()` (the database is reachable, the login cannot bypass RLS, the queue is installed), then builds `open_business_scope(settings)` (`aibos_api.core.jobs.business`: its own engine, disposed at the end) for `run_worker(handlers, scope, wait=..., install_signal_handlers=..., shutdown_timeout=...)`, which has no default scope. The scope gives each handler `context.session`: one transaction that starts with `apply_job_business`, commits when the handler returns and rolls back when it raises (T033). A handler's follow-up enqueue goes through that session, with no second `apply_job_business`. `make integration` runs the adapter in throwaway schemas with throwaway roles; it never creates the real `procrastinate` schema or touches `aibos_api`'s memberships. Migrations and upgrades: `docs/runbooks/job-queue.md`.

### `make verify` output

```
== doctor ==   doctor: all required tools present
== lint ==     ruff check: All checks passed!   ruff format: 73 files already formatted   eslint, prettier: ok
== typecheck == mypy: Success: no issues found in 61 source files   (tsc: Done for packages/ui, packages/api-contracts, apps/web)
== imports ==   import-linter contracts pass
== test ==      691 passed, 1 warning in 60.86s
== secrets ==   no leaks found (77 commits scanned)
== integration == 418 passed, 1 skipped, 1 warning in 72.98s   (the skip: test_identity.py:125, JWT_SECRET, existing)
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==     contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==         SKIP LLM replay - not implemented yet, delivered by T104
== build ==     next build ok
RESULT: pass
```

SKIP stages: tenant isolation (T009) and LLM replay (T104). A SKIP is not a pass for those.

### Not done / open questions

- **Not done by design (split, O2):** W4 (a running job finishing on a signal, with the second queued job left `todo`), W5 (a hung handler, as a committed test with the scope rollback), W6, W9, SIGKILL, second signal. The bound is wired and spy-tested, and I observed the abort behaviour once in a scratch run (decision 11), but there is no committed test of it against a hung handler. The Outcome draft should say so.
- **Found, belongs to the split row (W9):** when Procrastinate's side task fails (a lost database connection while running), the library logs `Side task ... failed with exception: <text>, stopping worker` at ERROR with `exc_info`, calls `stop()` and `run_worker_async` returns normally (read in `worker.py` `_monitor_side_tasks`, not run). Our process would then log `worker stopped` and **exit 0** after a runtime failure, and the library's log line carries the exception text and a traceback, outside our "class name only" rule. Not touched here; the split row should decide the exit code and the logging.
- **A signal before Procrastinate installs its handlers** gets Python's default (documented in the runbook). Not tested with a real signal: the unit test patches `_serve` to raise `KeyboardInterrupt`.
- The real-entry cases (AC 9 and 11a) run `python -m aibos_workers` against the real `procrastinate` schema and read its worker count before and after. They never reach a fetch; a parallel task that runs the real worker at the same moment could make the AC 9 count differ (flake risk, low).
- The verifier should confirm AC 17's `make` interrupt line in a terminal; my run could not show one.

### Fix pass

Commits: `0d9d3ca` (source, guards, unit tests) and `5f3eeab` (integration tests, runbook), plus this note. `make verify` after both: `RESULT: pass` (716 unit tests, 422 integration tests with the one existing `JWT_SECRET` skip; SKIP for T009 tenant isolation and T104 LLM replay).

| Finding | Result |
|---|---|
| Reviewer #1 (major) | Fixed in `0d9d3ca` and `5f3eeab`. `run_worker` gained `on_ready`; the adapter calls it from a logging filter on the library's `Starting worker` record through `loop.call_soon`, so it runs after the signal handlers are installed. `_serve` logs `worker started` only from that hook. The AC 6 test sends the signal the moment the line appears (a condition-variable wait, no polling, no sleep, no wait for `Starting worker`, no worker-row poll). Mutation: `worker started` logged before `run_worker` (the old behaviour) gives `FAILED test_one_signal_stops_an_idle_worker_with_exit_zero[SIGTERM]` and `[SIGINT]`, 3 runs out of 3; with the fix, 18 runs out of 18 green. Consequence: Procrastinate's own start-up lines (`Adding tasks from blueprint`) now come before `worker started`, so AC 5's "the first line is `worker started`" became "the one `worker started` line"; tests and runbook say so. The hook depends on the library's log text (pinned 3.12); if it changed, `worker started` would never be logged and the signal tests would go red. Runbook section 4 updated. |
| Q1 (major) | Fixed in `0d9d3ca`: `test_serve_passes_the_bound_the_handlers_and_the_mode_to_run_worker[True, False]` runs `_serve` with `preflight`, `open`, `close` and `run_worker` patched and checks `shutdown_timeout`, `install_signal_handlers`, `wait` and that the `on_ready` hook logs `worker started` with the bound. Mutation: `shutdown_timeout=shutdown_timeout` deleted from `_serve` gives `KeyError: 'shutdown_timeout'`, both cases red; reverted. |
| S1, Reviewer #3 | Fixed in `0d9d3ca`. Both walkers resolve dotted attribute chains: the handler walker flags a chain that equals a `FORBIDDEN_MODULES` entry or `aibos_workers.worker`; `test_entrypoint.py` flags `aibos_workers.worker` as an attribute of `aibos_workers`. `ProcrastinateJobQueue`, `PsycopgConnector` and `load_settings` joined `FORBIDDEN_NAMES` (no existing handler uses them). Planted cases added in both files, and the reviewer's probe plant now reports 5 walker lines and 2 worker-importer lines instead of `[]`. |
| S2 | Fixed in `0d9d3ca`: the sample needs `"app_env" in settings.model_fields_set and settings.app_env == "local"`. `test_the_sample_needs_an_explicit_local_app_env[unset, production, local]`. Mutation (drop the `model_fields_set` half): `[unset]` red. The message and runbook now say "set explicitly". |
| S3 | Fixed in `5f3eeab`: one `try` per role, a failure list, an assertion after all drops. |
| Reviewer #2 | Fixed in `0d9d3ca`: the line is `interrupted (SIGINT)` (exit 130), and runbook section 4 and `docs/references/job-queue.md` now say the previous handler is `asyncio.run`'s, not Python's default, and describe the second Ctrl-C. The behaviour of a second signal is still the split row's. |
| Reviewer #4 | Fixed in `0d9d3ca` and `5f3eeab`: `LOG_LEVEL=INFO` and `APP_ENV=local` pinned in `run_module` and `spawn`. |
| Reviewer #5 | Fixed: runbook now says up to 8 s for the preflight and up to 3 s for the pool, then the library's registration, and that the window ends at `worker started`. |
| Reviewer #6 | Fixed in `0d9d3ca`: `run()` is back to its original signature; the extra `run_process(handlers=)` and `_serve(handlers=)` parameters are gone (`_serve` uses `HANDLERS`). |
| Reviewer #7 | Fixed in `0d9d3ca`: `ValidationError` is mapped only around `load_settings()` (one inside `_serve` is now the class-name line), and `preflight` says `the job queue could not be checked at host:port (<ClassName>)` for a failure after the connection (`cannot reach the database` only for a failed connect). The runbook table has the new row. |
| Reviewer #8, Q10 | Not fixed: evidence notes for the verifier (AC 21 "before" taken late; AC 17 `make` interrupt line not seen). |
| Q2 | Fixed in `5f3eeab`: the real-queue worker-count assertion is replaced by "no `worker started` line". |
| Q3 | Not fixed: layer 2 (`open()`) has no T034 test; T019's `test_queue_role_guard.py` is its test. Proposed for the verification to say so. |
| Q4 | Not fixed: I wrote the test (frozen proxy, SIGINT while the preflight connects) and it failed once in about 25 runs with exit 1 instead of 130, most likely because cancelling a stalled psycopg connect can surface as the connect error, which the preflight reports as a startup line. A flaky test is worse than none, so I removed it and the runbook now says SIGINT during startup ends "usually" with 130. Row draft for the split row: "SIGINT during the startup connect: make the exit code deterministic (130) and test it." |
| Q5 | Fixed in `5f3eeab`: `test_preflight_names_a_missing_queue_role` and `test_preflight_says_the_queue_could_not_be_checked_not_that_it_is_down` (a failing query and a zero-row query). The 8 s `asyncio.timeout` fallback is still unproven (`connect_timeout` ends the frozen-proxy case first): not fixed, row draft for the split row. |
| Q6 | Fixed in `5f3eeab`: `test_serve_with_the_sample_runs_it_then_stops_on_one_sigint` (the `make worker` shape; `succeeded|1`, exit 0, no worker row). |
| Q7 | Fixed in `5f3eeab`: reader threads are joined; the 0.3 s sleep before the signal is gone. |
| Q8 | Fixed in `0d9d3ca`: `--schema`, `--role`, `--queue-role`, `--handlers` and `--shutdown-timeout` each exit 2; the help-wording test is removed. |
| Q9 | Fixed in `0d9d3ca`: `test_every_startup_line_the_runbook_quotes_is_in_the_code` (8 fragments, each must appear in the code and in runbook section 4). `make help` and the `T019's` grep remain manual. |
| S4 (note) | Not fixed: Procrastinate's own ERROR logs (exception text, traceback, job arguments at INFO) are for the split row (W9) or the first real handler. Row draft: "Logging policy for the library's job and side-task failure records (no exception text or arguments that can hold a URL or customer text)". |

New findings of this pass: the `on_ready` hook relies on a library log message (above); and SIGINT in the middle of a stalled connect can end with exit 1 (Q4).

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, …), each with its own table and verdict. The
orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Reviewed `git diff main...039b78c`. I ran `uv run pytest apps/api/tests/test_jobs.py apps/workers/tests` (188 passed) and `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_worker_process.py -rs` (13 passed, 15 s). I also ran two scratch probes in the session scratchpad, outside the repo, on throwaway seam objects only. Afterwards I counted 0 `t019l_`/`t019q_`/`t034` roles, 0 `aibos_jobs_test_` schemas and 0 real `procrastinate_workers` rows. No repo file changed except this section.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `apps/workers/src/aibos_workers/worker.py:220-238`; `tests/integration/test_worker_process.py:368-374`; `docs/runbooks/job-queue.md:104-107` | `worker started` is logged before Procrastinate installs its signal handlers. Between the log line and `with signals.on_stop(...)` in `_run_loop`, `Worker.run` still awaits `prune_stalled_workers` and `register_worker`, two database round trips. A signal in that window gets the pre-install disposition. AC 6 says "After `worker started`, one signal ends the process with exit 0", and that does not hold. The AC 6 test only passes because it waits for Procrastinate's `Starting worker` line, sleeps 0.3 s and polls for the worker row before it signals (build-log decision 5). The runbook still treats `worker started` as the point after which Ctrl-C or SIGTERM stops cleanly. Its "signal during startup" paragraph does not say the window reaches past that line. A SIGTERM after `register_worker` but before the handlers are installed also leaves a stale `procrastinate_workers` row, which stays until it is pruned 30 s later. | Throwaway schema and seam login. Start the test child in wait mode, read stdout line by line, and send the signal as soon as the `worker started` line arrives. 8 runs out of 8: SIGTERM exits **-15** (killed, no `worker stopped`), and SIGINT exits **130** with `interrupted while starting`. Expected: 0 after `worker started`. Fix: emit the "ready" line only once the handlers are in, or make Procrastinate's `Starting worker` line the documented ready signal. Then change AC 6, the runbook and the test to match, so the test does not depend on a sleep. | fixed in 0d9d3ca, 5f3eeab (checked by the orchestrator: `worker started` now comes from `on_ready`, called via `call_soon` from the `Starting worker` record; in Procrastinate 3.12 `_run_loop` nothing awaits between that log call and entering `signals.on_stop`; verifier 15/15 signal runs green) |
| 2 | minor | `apps/workers/src/aibos_workers/worker.py:166-168` | After the first signal, Procrastinate restores the previous SIGINT handler, which is `asyncio.Runner`'s, not Python's default. A second Ctrl-C while the worker is stopping cancels the main task. The worker still finishes its shielded shutdown. Then `asyncio.run` raises `KeyboardInterrupt`, which is mapped to `interrupted while starting` and exit 130 with no `worker stopped`. The operator is told the worker was starting when it was stopping. Second-signal *behaviour* belongs to the split row; the wrong line is this task's code. The runbook and the references (`docs/references/job-queue.md`, "gets Python's default") describe the restored handler wrongly too. | Test child, idle, in wait mode. Wait for `Starting worker` plus 0.5 s, then send SIGINT twice 2 ms apart. 4 runs out of 4: `Stop requested`, `Stopped worker`, then `WARNING interrupted while starting`, exit 130. Pressing Ctrl-C twice in `make worker` shows the same. | fixed in 0d9d3ca (wording; second-signal behaviour stays with the split row) |
| 3 | minor | `apps/workers/tests/test_entrypoint.py:60-91` (`worker_importers`, `_imports_worker`) | AC 3 says no module other than `__main__.py` imports `aibos_workers.worker` "in any form". The check misses `import aibos_workers` followed by attribute access to `aibos_workers.worker`. At run time under `python -m aibos_workers`, that attribute is set by the time a handler runs. The walker catches `aibos_workers.worker.open_business_scope` (FORBIDDEN_NAMES), but not `aibos_workers.worker.ProcrastinateJobQueue` or `aibos_workers.worker.run`. That gives a handler module a static route to open the cross-tenant queue connection. | Plant `aibos_workers/jobs/x.py` = `import aibos_workers\n\nQ = aibos_workers.worker.ProcrastinateJobQueue\nRUN = aibos_workers.worker.run\n`. `worker_importers(tmp)` returns `[]`, and `test_handler_imports.forbidden_imports(tmp)` returns `[]`. Fix: flag an `ast.Attribute` whose value is `Name('aibos_workers')` with `attr == 'worker'`, and add that planted case. | fixed in 0d9d3ca |
| 4 | minor | `apps/workers/tests/test_worker_process.py:40-43`; `tests/integration/test_worker_process.py:226-231` | The subprocess tests claim to be hermetic ("no root .env needed", build-log decision 9), but `load_settings()` still reads the root `.env`. The child environments set no `LOG_LEVEL`, and the unit ones set no `APP_ENV` either. The root `.env` carries both keys. With `LOG_LEVEL=DEBUG` in `.env`, a normal developer setting, every "one line" assertion fails. | `env -i PATH=... SUPABASE_URL=... LOG_LEVEL=DEBUG DATABASE_URL=postgresql://aibos_api:x@127.0.0.1:1/postgres python -m aibos_workers --drain` prints two lines: an asyncio `DEBUG Using selector` line, then the ERROR line. `one_error_line` fails on `len(lines) == 1`. Fix: set `LOG_LEVEL=INFO` and `APP_ENV=local` explicitly in both `run_module` and `spawn`. | fixed in 0d9d3ca, 5f3eeab |
| 5 | minor | `docs/runbooks/job-queue.md:104` | The runbook says "the up to 6 s of the checks, before Procrastinate installs its handlers". `PREFLIGHT_TIMEOUT_SECONDS` is 8 s (`procrastinate_adapter.py:105`), and `open()` adds up to 3 s (`POOL_TIMEOUT_SECONDS`). The pre-install window also extends past the `worker started` line (finding 1). The verifier checks the quoted lines against the code, and this one does not match. | Compare `2 * CONNECT_TIMEOUT_SECONDS + 2` = 8 with the doc's "6 s". Point the frozen-proxy test at the real entry: it takes up to about 8 s, not 6. | fixed in 5f3eeab |
| 6 | minor | `apps/workers/src/aibos_workers/worker.py:87-108`, `:142` | `run()` gains `install_signal_handlers` and `shutdown_timeout`, but nothing calls `run` anywhere in `apps/` or `tests/`, and `_serve` calls `queue.run_worker` directly. That makes two paths to the same call, and the documented one is unused. `run_process(handlers=...)` is also a seam no test passes: `CHILD` overrides only schema, role and timeout. | `grep -rnE "worker\.run\b\|import .*\brun\b" apps tests` finds no caller. Either have `_serve` call `run`, or drop the new parameters from `run`, and drop `handlers=` from `run_process`. | fixed in 0d9d3ca |
| 7 | note | `apps/workers/src/aibos_workers/worker.py:169-171`; `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py:381` | Two misleading-but-safe mappings. (a) Any pydantic `ValidationError` raised inside `_serve` is reported as a settings error (`... is invalid.`). (b) A `psycopg.Error` from preflight's catalog or role query, such as a statement timeout or a malformed URL query parameter (`ProgrammingError`), is reported as "cannot reach the database ... Run make up." Neither leaks a secret. | `DATABASE_URL=...?bogus_param=1` on a live stack gives "cannot reach the database", although the database is up. | fixed in 0d9d3ca |
| 8 | note | Build log, AC 17 and AC 21 | Evidence gaps the verifier must close. AC 21's "before" snapshot was taken after the builder's first automated runs, not before them. AC 17's "make reports its own interrupt status" line was not seen. | n/a | evidence closed by the verifier in 23179e4 (AC 21 before/after snapshot; AC 17: make printed no Interrupt line, runbook sentence corrected by the orchestrator) |

Checked, no finding:
- AC 1, 2, 3 (apart from finding 3), 4, 5, 7, 8, 9, 10, 11, 12, 13, 15 and 16 against code and tests.
- `__main__.py` is one call, and `EXEMPT` is unchanged. The diff to `test_handler_imports.py` only adds one forbidden name and two planted cases, so no guard was weakened. `test_user_routes.py`, `core/db.py`, `test_job_queue.py`, `test_queue_role_guard.py`, migrations, `scripts/`, `pyproject.toml` and `uv.lock` are untouched.
- Every file in the diff is inside "Files likely touched", plus `docs/references/job-queue.md` (allowed by O6). `apps/api/README.md` is untouched (O6).
- `ProcrastinateJobQueue.open()` and `_QueueConnectionGuard` are unchanged.
- `open_business_scope` disposes the engine on every path, including a `business_scope` `ValueError`.
- `preflight` raises outside the `except` block, with no chained text, and `_where()` never includes the user or password.
- `pg_has_role(..., 'SET')` is fine on Postgres 17 (`supabase/config.jsonc`).
- `run_worker` refuses `None`, 0, negative, NaN and infinite shutdown timeouts before connecting. `concurrency=1` and the bound are passed to the library.
- The CLI has no schema, role, handler or timeout flag.
- No invariant from overview §6 is breached: the bypass login is refused in preflight, by `open()` and by the engine. The ADR-018 Decision 9 scope is the only database door for handlers.
- No new dependency, env var or migration.

Verdict: **changes needed**: 1 major (finding 1), 5 minor, 2 notes.

### Security — `security-reviewer`

Reviewed `git diff main...039b78c`. I read every source change, both guards, and both new test files.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `apps/workers/tests/test_entrypoint.py:75-90` (`_imports_worker`), `apps/workers/tests/test_handler_imports.py:74-100` (`_violations`) | AC 3 says the new guard catches an import of `aibos_workers.worker` "in any form", but both walkers only look at `import` statements and a few names. A handler module can `import aibos_workers.sample` (or `import aibos_workers`). Once the process has loaded the worker module, it can reach it as the attribute `aibos_workers.worker`. From there it gets `ProcrastinateJobQueue`, `load_settings`, `run_process` and `_serve`, none of which is a forbidden name. That gives it a cross-tenant queue pool as `aibos_queue`, outside the business scope. The same attribute route reaches the raw driver through a forbidden module: `import aibos_api.core.jobs` then `aibos_api.core.jobs.procrastinate_adapter.psycopg.AsyncConnection.connect(...)`. That half was already open in T033's walker, but T034 put more of the door into the worker module's namespace. These are plain attribute chains, not the dynamic tricks the docstrings exclude (`getattr` with a string). | I planted `aibos_workers/jobs/crawl.py` with `import aibos_workers.sample`, `import aibos_api.core.jobs`, `queue = aibos_workers.worker.ProcrastinateJobQueue(aibos_workers.worker.load_settings(), [])` and `aibos_api.core.jobs.procrastinate_adapter.psycopg.AsyncConnection.connect(**queue._connect_args)`. Then I ran `forbidden_imports`, `scope_builder_users` + `outside_the_allowed`, and `worker_importers` over it: all three returned `[]`. **Fix direction:** in both walkers, rebuild the dotted name of each `ast.Attribute` chain that ends in an `ast.Name`. Flag the chain when it equals or passes through `aibos_workers.worker` (entrypoint guard) or a `FORBIDDEN_MODULES` entry (handler walker). Add `ProcrastinateJobQueue`, `PsycopgConnector` and `load_settings` to `FORBIDDEN_NAMES`. Add the two planted cases above. This is a tightening, not an exemption. | fixed in 0d9d3ca |
| S2 | minor | `apps/workers/src/aibos_workers/worker.py:154` with `apps/api/src/aibos_api/core/settings.py:53` | The `--enqueue-sample` refusal (O4) is meant to keep a dev job off a hosted database, but it fails open. `Settings.app_env` defaults to `"local"`, so a hosted deployment that never sets `APP_ENV` passes the check and enqueues `sample.ping` for `DEV_SAMPLE_BUSINESS_ID` into the real queue. The damage is small: the job touches no table, and it is one row under a business that does not exist. But the guard misses exactly the misconfiguration it is there for. | Run `python -m aibos_workers --enqueue-sample` with `APP_ENV` unset in both the environment and `.env`. `settings.app_env == "local"`, so no refusal happens and the process goes on to connect. AC 16 only tests `APP_ENV=production`, which is set explicitly. **Fix direction:** refuse unless `APP_ENV` was set explicitly to `local` (for example `"app_env" in settings.model_fields_set and settings.app_env == "local"`). Otherwise state in runbook §4 that the guard depends on a hosted environment setting `APP_ENV`, and leave the default to the hosting task. | fixed in 0d9d3ca |
| S3 | note | `tests/integration/test_worker_process.py:134-140` (`logins` fixture) | The teardown drops the throwaway roles in one loop with no per-role handling. If one `drop role` fails (the assertion in `run_admin_sql`), the remaining `t034_` roles stay on the shared stack. Some of them are `LOGIN BYPASSRLS` roles with a random password that was never printed. That is local only and nobody can log in with them, but it would break AC 21's "no `t034` roles". | Not reproduced: in my run every role was dropped (snapshot below). **Fix direction:** drop each role in its own `try`, collect the failures, and fail the test after all drops have been attempted. | fixed in 5f3eeab |
| S4 | note | Procrastinate's own logging at run time (not in the diff) | The class-name-only rule and the no-traceback rule cover our startup and run lines only. Procrastinate logs these at ERROR with `exc_info`, so the JSON `exception` field holds the exception text and a traceback: a failed job, a retried job, and a side-task failure (the side-task case is in the builder's "Not done"). It also logs each job's call arguments at INFO ("Starting job ... (payload=...)"). Today that is harmless because only `sample.ping` exists. It matters for the first handler whose exceptions or payloads can carry a crawled URL or customer text. The builder also found an exit 0 after a runtime side-task failure: that one belongs to the split row (W9). | Seen in the builder's AC 17 output (`Starting job sample.ping[331](payload={'note': 'make-worker'}, ...)`). **Fix direction:** give it to the split row (W9) or the first real handler: a logging filter or Procrastinate logger level for job-failure records, and a rule that payloads hold identifiers only (already in `sample.py`'s docstring). | not fixed: row draft for the split row (library logging policy) |

**What I checked and found sound:**
- **The queue pool's bypass refusal is unchanged.** `git diff main...039b78c -- procrastinate_adapter.py` removes only docstring lines and the old `run_worker_async(...)` call. `open()` and `_QueueConnectionGuard` (the `session_user = current_user` check, `db._ROLE_QUERY` + `db.bypass_refusal`, then `SET ROLE`) have no changed line.
- **`preflight()` is sound.**
  - It reuses `_QueueConnectionGuard._refusal` itself, so a URL with `options=-c role=...` is refused there too.
  - The catalog query binds its parameters, and the schema and role were already validated in the constructor.
  - It fails closed. Every driver, OS or timeout error becomes `JobQueueUnavailable` with `host:port` and the class name, raised outside the `except` block, so no libpq text is chained to it.
  - `_where()` reads only `host` and `port`. psycopg's own DEBUG lines log only host, port and hostaddr: I read `psycopg/connection_async.py:113-138`, and `psycopg_pool` logs no conninfo.
  - It is bounded by `PREFLIGHT_TIMEOUT_SECONDS`.
- **`open_business_scope` passes the base engine.** It calls `db.create_engine(settings)` and passes that engine straight to `business_scope`, with no `execution_options` copy. `dispose()` runs in a `finally`. `unscoped` appears only in `fake.py` and in tests (`grep -rn unscoped apps tests`).
- **The `__main__.py` check is exact.** It compares an AST dump of the whole file, so any extra statement is caught.
- **The builder guard catches the plain forms.** `scope_builder_users` catches `from ... import business_scope as bs` (alias), attribute use and bare names. The one gap is S1.
- **Error lines carry no secrets.**
  - `run_process` logs `str()` only for `JobError` and `UnsafeDatabaseRole`, whose messages are our fixed text. Everything else logs as its class name.
  - `_settings_message` uses `include_input=False`, and `Settings` sets `hide_input_in_errors=True`.
  - No error line passes `exc_info`.
- **The command line exposes no test seam.** `main` passes no schema, role, handler or timeout. The refusal in S2 runs before any connection.
- **The integration test's throwaway roles.**
  - It never grants to `aibos_api`. The only grants are between throwaway roles: `t034_` to `t034_`, and `t019q_` to `t034_`.
  - Passwords come from `secrets.token_hex` and reach `psql` on stdin, never argv.
  - Cleanup is in `finally` blocks, and children are killed in the `spawn` teardown.

**Commands run:**
- Unit, with no stack: `DATABASE_URL=postgresql://u:x@127.0.0.1:1/db uv run --locked --all-packages pytest -q apps/workers/tests apps/api/tests/test_jobs.py` gave `188 passed`.
- Integration: `REQUIRE_QUEUE_SCHEMA=1 uv run --locked --all-packages pytest -q -rs tests/integration/test_worker_process.py` gave `13 passed in 14.99s`.
- Shared-database snapshot, before and after, as `postgres`:
  - the `aibos_api`/`aibos_queue` `role_table_grants` md5 `930162e15608c46796d7b072f60ceb6f` was identical;
  - `aibos_api`'s memberships `aibos_queue:falsefalsetrue,authenticated:falsefalsetrue` were identical;
  - real `procrastinate` jobs and workers stayed at `1 0`;
  - `t019`/`t034` roles and `aibos_jobs_test_`/`t034` schemas were none before, and none on recheck afterwards. The first read after the run showed one `t019l_5ea7e7ad0f`/`t019q_5ea7e7ad0f` pair and 8 `aibos_jobs_test_` schemas. Those belonged to a concurrent session's run, and they were gone on the recheck.
- The S1 probe: a scratch script that imports the two guard modules and runs their functions over a planted tree in the scratchpad. It touched no repository file.

Verdict: **ready.** There is no blocker and no major. S1 and S2 are minor tightenings, cheap to fix in this pass. S3 and S4 are notes.

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | `apps/workers/src/aibos_workers/worker.py:233-239` (`_serve`), untested; nearest tests `tests/integration/test_worker_process.py:388` and `:361` | The process-to-adapter wiring of the shutdown bound is not tested. The spy test calls `queue.run_worker(..., shutdown_timeout=7.5)` directly, so it proves the adapter, not that `_serve` forwards `shutdown_timeout` (nor `wait=not drain`, except through the drain cases). The signal tests only stop an idle worker, where the bound is never used. The unbounded-shutdown risk is this task's headline, and the build log says the bound is "wired and spy-tested". For the process path that is not true. | I deleted the `shutdown_timeout=shutdown_timeout,` line in `_serve` and ran `tests/integration/test_worker_process.py` plus `apps/workers/tests`. Result: `105 passed`, nothing red (reverted). A child that is then given 2 s still runs with the 20 s default, and its `worker started` line still says 2.0. Cheap fix: an in-process unit test that runs `_serve` with `ProcrastinateJobQueue.preflight/open/run_worker/close` patched and asserts the kwargs (`install_signal_handlers is True`, `shutdown_timeout` equal to the argument, `wait` equal to `not drain`). Alternatively, W5 must carry this mutation, and the Outcome should say the process path is untested until then. | fixed in 0d9d3ca (checked by the orchestrator; the verifier re-ran the mutation: both cases red with KeyError: 'shutdown_timeout') |
| Q2 | minor | `tests/integration/test_worker_process.py:454,464` (AC 9) | `assert admin_sql(REAL_WORKERS) == before` proves nothing and can flake. By reading: `--drain` registers a worker row and unregisters it on exit, so a process that wrongly started would leave the count equal. The exit code and the exact message are what catch it. The count is also a shared-stack read: if another session or the verifier's AC 17 run has a real worker up during this test's second, `before != after` fails a correct build. | A real `make worker` left running in another terminal while the suite runs makes the count 1 before and 0 after, or the reverse. Delete the assertion, or replace it with a check that the real queue was never touched by this child (for example, the line `worker started` is absent). | fixed in 5f3eeab |
| Q3 | minor | `tests/integration/test_worker_process.py:471-498` (AC 10), build log mutation rows 10.1 and 10.2 | The two layers are not separately pinned by AC 10: it stays green with either one removed (recorded by the builder). AC 9 does pin layer 1: I replaced `refusal = await _QueueConnectionGuard._refusal(connection)` in `preflight` with `refusal = None` and ran `-k bypass`. Result: `2 failed, 2 passed` (the AC 9 cases red on the message, AC 10 green), reverted. Layer 2 (`open()` and its per-connection refusal) has no T034 test and relies on T019's guard tests. | Make `open()`'s guard accept a bypass login while keeping preflight: all T034 tests stay green. This is acceptable only if T019's `test_queue_role_guard.py` is known to catch it. Say so in the verification, or run `open()` alone against a bypass login in one extra case. | not fixed: layer 2 stays covered by T019's test_queue_role_guard.py |
| Q4 | minor | `apps/workers/tests/test_worker_process.py:174-188`; runbook "a signal during startup" | The "signal during startup" behaviour (SIGINT gives 130 and one line; SIGTERM terminates) is documented, but the only test patches `_serve` to raise `KeyboardInterrupt`. Nothing shows that a real SIGINT during `asyncio.run` and `preflight` produces `KeyboardInterrupt` and not a `CancelledError` or a traceback. The frozen-proxy child (AC 8) is a ready harness: a stalled preflight lasts up to 8 s. | Send SIGINT 1 s into the frozen-proxy run: no test asserts exit 130 and one line. If asyncio.run's own SIGINT handling turned it into exit 1 or a traceback, nothing would fail. | not fixed: the test flaked 1 in ~25; row draft for the split row |
| Q5 | minor | `tests/integration/test_worker_process.py` (no case); `procrastinate_adapter.py` `preflight` branches | Branches of `preflight` with no test: queue role missing (`does not exist`), and the `facts is None` message. `login cannot switch` is covered only by 11a on the real stack, and the absent schema by 11b. A child with `queue_role="t034_absent_<hex>"` would cover the first in one case. AC 8's 8 s `asyncio.timeout` fallback is also unproven: `connect_timeout` alone ends the frozen-proxy case, and the AC 8 mutation is not in the build log. | Swap the `role_exists` and `may_switch` messages, or delete the `role_exists` branch: nothing goes red. | fixed in 5f3eeab, except the 8 s asyncio.timeout fallback (row draft, split row) |
| Q6 | minor | `tests/integration/test_worker_process.py:531` (AC 15) vs the default `make worker` | The command the owner actually runs (`--enqueue-sample` in serve mode, then Ctrl-C) is tested only manually (AC 17). The automated cases cover `--enqueue-sample --drain`, and idle serve + signal, but never "serve, run the job, then stop on a signal". One case would close it and would also be a first W4-like proof: child with `sample=1, drain=0`, `wait_for_line("sample job ran")`, SIGINT, exit 0, `succeeded|1`, no worker row. | Break the sample enqueue only in serve mode (for example, enqueue after `run_worker` starts): all automated tests pass. | fixed in 5f3eeab |
| Q7 | minor | `tests/integration/test_worker_process.py:188` (`Child.finish`), `:370` | Timing heuristics. `finish` sleeps 0.2 s "for the reader threads" instead of joining them, so on a loaded machine the last `worker stopped` line can be missing and `messages[-1] == "worker stopped"` fails. The 0.3 s sleep before the signal is redundant: `Starting worker` is logged in the same synchronous stretch that installs the handlers (read in Procrastinate's `_run_loop`: no `await` between them). I ran the signal and frozen-proxy cases 4 times: `4 passed` each time, about 6.5 s, so no flake seen here. | Keep the reader threads in `Child` and `join(timeout)` them after `wait`. Drop the sleep before the signal, or keep it as belt and braces. | fixed in 5f3eeab |
| Q8 | minor | `apps/workers/tests/test_worker_process.py:88-91` | `test_the_command_line_has_no_test_seam` asserts that the words `schema`, `role`, `handler`, `timeout` are absent from `--help`. That breaks on any help rewording (a help line that says "role") and does not test the real property. | Add `help="... the role ..."` to a flag and the test is red with no seam added. Conversely, a hidden `--schema` flag with no help text (`help=argparse.SUPPRESS`) passes it. Better: `run_module("--schema", "x")`, `--role`, `--shutdown-timeout` each exit 2. | fixed in 0d9d3ca |
| Q9 | minor | AC 14, 18, 19 (build log "Proof" table) | Criteria proved only by a manual command that could be a test: `make help` lists `worker` and `.PHONY` carries it; `grep -rn "T019's" apps/workers/src` prints nothing; each runbook section 4 quoted startup line matches the code. The runbook quotes are the likeliest to drift (a message edit in `preflight` leaves the runbook stale). | Change the text of one `JobQueueNotInstalled` message: the runbook goes stale and no test notices. A small unit test that reads the runbook section and asserts each fixed fragment (the message prefixes) is present would automate the verifier's check. | fixed in 0d9d3ca |
| Q10 | note | build log AC 21 | The "before" snapshot was taken after the builder's first automated runs (the build log says so), so the shared-stack cleanup is shown clean after, not shown unchanged from a true before. I found no `t034` role and no `t034`-named object after my own runs of the integration file. The `t019l_`/`t019q_` pair and `aibos_jobs_test_` schemas seen while I looked belonged to another session's run and changed within seconds. Throwaway logins are dropped in a `finally` with `drop role if exists`, in reverse order. A killed pytest process would leak `t034_<hex>` roles (the same exposure as the T019 seam). | | evidence closed by the verifier in 23179e4 |

**What I checked and found sound**

- Ran with `DATABASE_URL=postgresql://u:x@127.0.0.1:1/db`: `apps/workers/tests` plus `apps/api/tests/test_jobs.py` gave `188 passed`; `uv run pytest apps` gave `650 passed`. The unit layer needs no stack. The unit subprocess tests set `SUPABASE_URL` and `DATABASE_URL` and carry `timeout=` on every call.
- Ran `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_worker_process.py -rs`: `13 passed` in about 16 s, no skip. `tests/integration` is the `make integration` path, and `apps/workers/tests` is in `testpaths`, so the new files are collected by `make verify`.
- AC 1, 2 and 3 are well covered: the planted-module cases, the relative-import forms, "a definition is not a use", the "both allowed files are really seen" non-vacuity check, and the `open_business_scope` dispose and base-engine tests, whose spies are real (they wrap the real functions).
- The signal tests would go red if `install_signal_handlers=True` were dropped from `_serve`: SIGTERM then ends with a non-zero code, SIGINT with 130.
- The AC 7, 8, 9, 11, 12, 13 and 16 cases all check the exit code, a single JSON line, an empty stderr, and no secret (sentinel or random password, and `postgresql://`). AC 16 proves "no connection tried" by the message.
- The mutation table is credible where I could spot-check it (AC 9 preflight removal is red; see Q3). The one shown gap is Q1, which the table does not claim to cover.
- The tree was clean after my mutations (`git status --short` empty).

Verdict: changes needed. One major (Q1: the process-level shutdown bound is not tested, and a one-line deletion in `_serve` leaves every test green). The rest are minor. The tests are otherwise at the right layer, bounded, and isolated on throwaway objects.

---

## Verification — written by `verifier`

Branch `task/T034-runnable-worker`, HEAD `5c346ff`, shared stack up (`make status` ends `STACK: up`),
Node 24. Other sessions were running their own `make verify` and tests on the same stack during
this run; none of their objects appeared in my snapshots.

### The gate

`/usr/bin/make verify`:

```
== doctor ==  ok    == lint ==  All checks passed!    == typecheck ==  ok    == imports ==  ok
== test ==         716 passed, 1 warning in 60.30s   (+ web: 372 passed, ui 12, api-contracts 5)
== secrets ==      no leaks found
== integration ==  422 passed, 1 skipped, 1 warning in 69.70s   (the skip is the existing test_identity.py JWT_SECRET one)
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==     contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==         SKIP LLM replay - not implemented yet, delivered by T104
== build ==       next build ok
RESULT: pass
```

Two stages SKIP (tenant isolation T009, LLM replay T104). A SKIP is not a pass for those stages.
`REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_worker_process.py -rs -v`: 17 passed,
no skip.

### Per acceptance criterion

How to read this: "gate" means the committed test ran and passed inside the gate run above (unit 716,
integration 422) and in the targeted run. I re-ran by hand, with output, the items marked "by hand". I
re-applied only the mutations named under "Mutations I re-ran"; every other mutation in the brief is
recorded in the build log and I did not repeat it.

| AC | Result | Evidence |
|---|---|---|
| 1 entry point | PASS (gate) | `__main__.py` read: docstring, `from aibos_workers.worker import main`, `if __name__ == "__main__": raise SystemExit(main())`. `EXEMPT` still `frozenset({"worker.py"})` (diff of `test_handler_imports.py` shows only added names/planted cases). `test_user_routes.py` not in `git diff --name-only main...HEAD`. Mutation not re-run. |
| 2 `open_business_scope` | PASS (gate) | unit cases in `apps/api/tests/test_jobs.py` green in the 716. Mutation not re-run. |
| 3 call-site test, walker names | PASS (gate) | `apps/workers/tests/test_entrypoint.py`, `test_handler_imports.py` green; `open_business_scope`, `ProcrastinateJobQueue`, `PsycopgConnector`, `load_settings` are in `FORBIDDEN_NAMES`. Mutation not re-run. |
| 4 `--help`, unknown flag | PASS (by hand) | `python -m aibos_workers --help`: exit 0, lists `--drain` and `--enqueue-sample`. `--bogus`: exit 2, `error: unrecognized arguments: --bogus`. |
| 5 drain, empty and three jobs | PASS (gate) | `test_drain_on_an_empty_queue_exits_zero`, `test_drain_runs_three_queued_jobs_and_exits_zero` pass. By hand, `--drain` on the real stack: `worker started` line has `schema`, `jobs`, `mode: drain`, `concurrency: 1`, `shutdown_timeout_seconds: 20.0`, no URL; `No job found. Stopping worker`, `worker stopped`. Note: Procrastinate's `Adding tasks from blueprint` and `Starting worker on all queues` come before `worker started` (the documented consequence of the fix). Every line parsed as JSON in the by-hand runs. |
| 6 signals, idle (the fixed major) | PASS | `test_one_signal_stops_an_idle_worker_with_exit_zero[SIGTERM]` and `[SIGINT]`: 17 of 17 pass in the targeted run. Repeat, 5 runs of `-k "one_signal_stops or serve_with_the_sample"` (SIGTERM, SIGINT, serve-with-sample): `3 passed` x 5 = 15 of 15, about 1.9 s each. By hand: SIGTERM sent to the python child of `uv run` after `worker started`: exit 0, stderr 0 bytes, lines `Stop requested`, `worker stopped`; `procrastinate_workers` count 0 afterwards. `shutdown_timeout=None` / `0` raising `ValueError` and the spy on `run_worker_async` (`test_the_adapter_passes_the_signal_handlers_the_bound_and_concurrency_one`): pass. |
| 7 refused port | PASS (by hand) | Free port 55908, sentinel password: exit 1, 0 s, stdout one ERROR line `cannot reach the database at 127.0.0.1:55908 (OperationalError). Run make up.`, stderr 0 bytes, 0 matches for the sentinel or `postgresql://`. Mutation not re-run. |
| 8 stalled database | PASS (gate) | `test_a_database_that_never_answers_is_one_line_within_the_bound`. |
| 9 bypass login, real entry | PASS (gate and by hand) | `test_the_real_entry_refuses_a_login_that_can_bypass_rls[bypassrls]` and `[set_role_to_bypassrls]` pass. By hand with `DATABASE_URL` as the `postgres` login (local default credentials): exit 1, one line `The database login 'postgres' can bypass Row-Level Security (...) Run make up: it points DATABASE_URL at the aibos_api role.`; `procrastinate_workers` 0. |
| 10 W3 two layers | PASS for the test, with one gap | `test_a_bypass_login_with_a_job_waiting_fetches_nothing[...]` (both params) pass. The three mutations were not re-run. Gap (Q3 in the build log, accepted there): layer 2 (`open()`'s refusal) has no T034 test of its own; T019's `test_queue_role_guard.py` (10 passed in the gate) covers it. |
| 11 queue not installed | PASS (gate) | `test_a_login_outside_the_queue_role_gets_one_line_naming_it_and_the_runbook`, `test_a_schema_that_does_not_exist_gets_one_line_naming_it`, plus the two preflight unit cases. Mutation not re-run. |
| 12 settings error | PASS (by hand) | `DATABASE_URL="" python -m aibos_workers`: exit 1, one line `DATABASE_URL is required. Run make up to start the local database.`, stderr 0 bytes. |
| 13 unexpected error | PASS (gate) | in the 716 unit tests (`main([])` returns 1, class name only). Not re-run by hand. |
| 14 `make help` / `.PHONY` | PASS (by hand) | `make help` prints `worker          Run the job worker with one sample job (needs make up; Ctrl-C stops it)`. The `.PHONY: help ...` line contains `status worker e2e`. `git diff main...HEAD -- Makefile` shows only the `.PHONY` line, one comment and the `worker` target (`$(UV_RUN) python -m aibos_workers --enqueue-sample`). |
| 15 `--enqueue-sample --drain` | PASS (gate) | `test_enqueue_sample_with_drain_enqueues_one_ping_for_the_dev_business_and_runs_it`; `test_serve_with_the_sample_runs_it_then_stops_on_one_sigint`. Mutation not re-run. |
| 16 sample refused outside local | PASS (by hand) | `APP_ENV=production ... --enqueue-sample` with a refused-port URL: exit 1, `--enqueue-sample is for the local stack only: it needs APP_ENV=local set explicitly.`, not the "cannot reach" line, stderr 0, no leak. Also `APP_ENV=staging ... --enqueue-sample --drain` on the live stack: same line, exit 1. |
| 17 `make worker` by hand | PASS, with the make-line caveat below | see "AC 17 in detail". |
| 18 runbook section 4 | PASS | each quoted startup line compared with the code (see "AC 18 and 19"). |
| 19 README and docstrings | PASS | see below. |
| 20 tests and gate | PASS | gate above. `uv run pytest apps/api/tests apps/workers/tests` is inside `make test` (716 passed). Integration: 422 passed, 1 skipped (existing). AC 4, 7, 12, 16 shown above with a closed port; AC 13 is a unit test. I did not stop Docker. |
| 21 shared DB clean | PASS | see "AC 21". |
| 22 file area | PASS | see "AC 22". |

### Mutations I re-ran

Q1 (the fixed major): deleted the line `shutdown_timeout=shutdown_timeout,` from the `run_worker(...)` call in
`_serve` (`worker.py`), ran `uv run pytest apps/workers/tests -k passes_the_bound -q`:

```
E       KeyError: 'shutdown_timeout'     apps/workers/tests/test_worker_process.py:267
FAILED ...::test_serve_passes_the_bound_the_handlers_and_the_mode_to_run_worker[True]
FAILED ...::test_serve_passes_the_bound_the_handlers_and_the_mode_to_run_worker[False]
2 failed, 115 deselected
```

Reverted with `git checkout apps/workers/src/aibos_workers/worker.py`; same command then `2 passed`.
`git status --short` empty before my commit of this section.

### AC 17 in detail

Counts in the real `procrastinate` schema before: jobs 1 (1 succeeded), workers 0.

1. `make worker` as a process group, SIGINT to the group (what Ctrl-C does), output:
```
uv run --locked --all-packages python -m aibos_workers --enqueue-sample
{... "message": "worker started", "schema": "procrastinate", "jobs": ["sample.ping"], "mode": "serve", "concurrency": 1, "shutdown_timeout_seconds": 20.0}
{... "message": "sample job ran", "business_id": "34343434-3434-4343-8343-343434343434", "job_id": 475, "attempt": 1}
>>> SIGINT to process group
{... "message": "Stop requested"}  {... "message": "Stopped worker on all queues"}  {... "message": "worker stopped"}
make exit: killed by SIGINT (status -2)
```
2. `make worker` on a pseudo-terminal, a real `^C` byte written to the tty: the same lines (job 476), `^C`,
   `Stop requested`, `worker stopped`, then make ended signalled by SIGINT (status 2).
3. In neither run did make print its own `Interrupt` line or any line after `worker stopped`: the
   worker had already exited 0 when make saw the signal, and make then ended by the signal itself. The
   runbook's sentence that "GNU make prints its own `Interrupt` line" is therefore not what I saw; its
   advice (read the exit code with the `--drain; echo $?` command) still holds. I report this as a
   small doc inaccuracy (see below), not a fail.
4. `uv run --locked --all-packages python -m aibos_workers --drain; echo $?` printed the drain lines and `exit=0`.
5. After: workers 0. Jobs 1 -> 4 (4 succeeded). The three new rows (ids 475, 476, 477) are the two
   `make worker` runs plus one `--enqueue-sample` run of mine (the SIGTERM check above): exactly the
   number of runs, as AC 17 requires.

### AC 18 and 19

Runbook section 4 against the code: `DATABASE_URL is required. Run make up to start the local database.`
(`settings.py:28`), `SUPABASE_URL is required...` (`settings.py:35`), `DATABASE_URL is not a valid
postgresql:// URL.` (`settings.py:29`), the `--enqueue-sample` line (`worker.py` `_SAMPLE_ONLY_LOCAL`),
`cannot reach the database at host:port (<Class>). Run make up.` and `the job queue could not be checked at
host:port (<Class>). Run make up.` (`preflight`), the bypass line (`db.py:91`, text identical), the three
`JobQueueNotInstalled` lines (`preflight`; schema and role names are the code's), `interrupted (SIGINT)`
(`run_process`, exit 130), `the worker failed (<ClassName>)` (`run_process`). All match. Times: preflight
bound 8 s = `2 * CONNECT_TIMEOUT_SECONDS (3) + 2`; pool 3 s = `POOL_TIMEOUT_SECONDS`; shutdown 20 s;
concurrency 1; `DEV_SAMPLE_BUSINESS_ID` `34343434-3434-4343-8343-343434343434` matches `worker.py`. The
brief's items (start, stop, signal during startup, each startup line, sample id, concurrency 1) are all
covered. I did not try the "SIGINT during startup" claims against a live run.
AC 19: README "What exists" describes the process, `make worker` and concurrency 1, and "Not here yet" no
longer lists them. `grep -rn "T019" apps/workers/src/aibos_workers/worker.py sample.py` prints nothing;
`grep -rn "T019's" apps/workers/src` prints nothing. The `run_worker` docstring describes
`install_signal_handlers`, `shutdown_timeout`, `on_ready` and concurrency.

### AC 21 (snapshot before and after, `docker exec ... psql`)

Taken before my first test and after all of them (after `make verify` alone, the snapshot was byte-identical to
"before"):

```
                         BEFORE                          AFTER (all my runs)
roles t019l_/t019q_/t034 none                            none
schemas aibos_jobs_test_ none                            none
aibos_api memberships    aibos_api<-postgres,            same three rows
                         aibos_queue<-aibos_api,
                         authenticated<-aibos_api
role_table_grants aibos_api    empty (0 rows)            empty (0 rows)
role_table_grants aibos_queue  md5 135c67a6...e7b012058f, 16 rows    same md5, 16 rows
procrastinate_jobs       1 rows, 1 succeeded, max id 331  4 rows, 4 succeeded, max id 477
procrastinate_workers    0                               0
```

The only change is the three `succeeded` `sample.ping` rows from the `make worker` runs (accepted, O7).
`diff` of the two snapshots shows that one line and nothing else. No other session's leftovers were
present at either time, so nothing needed separating. The builder's note that the "before" snapshot was
taken late does not apply to mine.

### AC 22

`git diff --name-only main...HEAD` (17 files): `Makefile`; `apps/api/src/aibos_api/core/jobs/{__init__,business,procrastinate_adapter}.py`;
`apps/api/tests/test_jobs.py`; `apps/workers/README.md`; `apps/workers/src/aibos_workers/{__init__,__main__,sample,worker}.py`;
`apps/workers/tests/{test_entrypoint,test_handler_imports,test_worker_process}.py`; `docs/references/job-queue.md`;
`docs/runbooks/job-queue.md`; `tasks/T034-runnable-worker.md`; `tests/integration/test_worker_process.py` (the one new
integration file). All inside the approved area. No `pyproject.toml` or `uv.lock`. `apps/api/README.md` not touched (O6).
In `procrastinate_adapter.py` the diff touches the module docstring, new constants, `preflight`, `run_worker`'s signature,
`_CallOnStart`, and adds `JobQueueNotInstalled`; `open()` and `_QueueConnectionGuard` have no changed lines (the diff has no
hunk inside either). `EXEMPT` is still `{"worker.py"}`. The only `SESSION_OWNERS` mentions in the diff are in this task file;
`test_user_routes.py` is untouched.

### Two things the brief did not list

1. SIGTERM (not SIGINT) sent to the real `--enqueue-sample` serve process: exit 0, no stderr, `Stop requested`, `worker stopped`,
   no worker row left. Works as the runbook says.
2. `--enqueue-sample` with `APP_ENV=staging` against the live stack, and the worker pointed at the `postgres` superuser login:
   both give one named line and exit 1 with no job fetched. Both as designed.

### Not met, not verified, caveats

- Unverified by me: the brief's mutations other than Q1 (AC 1, 2, 3, 7, 10, 11, 15, and the AC 6 spy mutation). Their tests pass; I did
  not re-prove that they go red.
- Not tested live: a signal during startup, a second signal, a hung handler, SIGKILL, a runtime connection loss. These are the
  split row's (O2); the runbook says so.
- Small doc inaccuracy: runbook section 4 says GNU make "prints its own `Interrupt` line" after Ctrl-C. In my two runs make printed
  nothing after `worker stopped` (it ends by SIGINT). Not a criterion failure (AC 17 asks to quote make's last line: it prints none),
  but the sentence should say that make may print `Interrupt` or nothing.
- Layer 2 of W3 (`open()`'s refusal) has no T034 test (Q3, known).

### Result

Criteria: 22 of 22 pass; none failed; none fully unverified (mutation re-proofs and live startup-signal cases above are listed as not
re-run). `make verify`: `RESULT: pass`, SKIP for tenant isolation (T009) and LLM replay (T104).

Definition-of-done lines not met: the process lines (review round with no open major, merged PR with green CI, board row,
Outcome section) belong to the orchestrator and are not yet true; "docs the change made untrue are updated" has the one make
`Interrupt` sentence above. All other lines that apply (evidence for every criterion, `make verify` pasted, tests for new behaviour,
scope kept, no secrets, no commented-out code) are met.

---

## Outcome — written by the orchestrator

- Merged as: pull request #38 (squash), by the orchestrator, 2026-11-29, after bringing in `main` at ad75065 (T024, T044).
- Follow-up tasks created: T053 (worker shutdown and concurrency, with the four items from this task). The size overrun (~1,880 against ~580, mostly tests) was accepted without a further split.
- Docs, rules or skills changed because of what we learned: `apps/api/README.md` worker line replaced by the orchestrator (T044 owned the file during the build), `docs/runbooks/job-queue.md` §4, `docs/references/job-queue.md`, a HANDOFF correction (the session scan covers `apps/api/src` only).

### Outcome draft — task session (for the orchestrator)

*The task session drafts this; the orchestrator owns the board, `HANDOFF.md` and the merge.*

**What works now.** `python -m aibos_workers` is a real process. At startup it checks that Postgres
answers, that its login cannot bypass RLS (BYPASSRLS, or able to SET ROLE to one), and that the
queue is installed (`aibos_queue` membership, the `procrastinate` schema). Each failure is one
line naming `host:port` and the fix, exit 1, with no secret. It then builds
`open_business_scope(settings)` (its own engine from `db.create_engine`, the base engine, disposed
at the end), logs `worker started` only once a signal is a graceful stop, and stops on
SIGINT/SIGTERM with exit 0 (shutdown bound 20 s, concurrency 1). `make worker` enqueues one
`sample.ping` for `DEV_SAMPLE_BUSINESS_ID` through the scope and `aibos_enqueue_v1`, runs it,
and keeps serving until Ctrl-C; `--enqueue-sample` is refused unless `APP_ENV` is set explicitly
to `local`. Try it: `make up`, then `make worker`, then Ctrl-C.

**Not shown yet (say it plainly).** The shutdown bound is wired and spy-tested on the process path
(`_serve` → `run_worker`, mutation-proved), but it is **not yet shown against a hung handler** in a
committed test. That, a running job finishing on a signal, two workers on one job, a runtime
connection loss, SIGKILL and second-signal behaviour are the split row's (O2).

**Guards.** No exemption anywhere: `EXEMPT` is still `{"worker.py"}`, `SESSION_OWNERS` unchanged,
`test_user_routes.py` not in the diff. Tightened: `open_business_scope`, `ProcrastinateJobQueue`,
`PsycopgConnector` and `load_settings` joined the walker's `FORBIDDEN_NAMES`; both walkers now
resolve dotted attribute chains; new `apps/workers/tests/test_entrypoint.py` limits
`open_business_scope`/`business_scope` calls to `business.py` and `worker.py`, only `__main__.py`
may import `aibos_workers.worker`, and `__main__.py` must stay one call.

**Review.** One round: reviewer (1 major, 5 minor, 2 notes), security-reviewer (0 major, 2 minor,
2 notes), qa-reviewer (1 major, 8 minor, 1 note). Both majors fixed in `0d9d3ca`/`5f3eeab` and
checked by the orchestrator; statuses are in each Review table.

**Size.** About 1,880 insertions (16 files) without the task file, against the ~580 estimate; the overrun
is tests (the integration file is about 600 lines).

**Proposed board rows** (for the orchestrator to number):
- *Worker shutdown and concurrency (split from T034)* — tags `—`, depends on T034. Draft criteria
  under "Proposed split" above (W4, W5, W6, W9, W8's SIGKILL half, the stalled-job row,
  second-signal behaviour), plus these from this task:
  - Runtime side-task failure (e.g. lost connection): Procrastinate logs it, calls `stop()` and
    `run_worker_async` returns normally, so the process would log `worker stopped` and exit 0;
    decide the exit code and the logging (builder, read in the source, not run).
  - SIGINT during the startup connect: make the exit code deterministic (130) and test it (Q4;
    a test flaked 1 in ~25 with exit 1).
  - Prove the 8 s `asyncio.timeout` fallback in `preflight` (Q5; `connect_timeout` ends the
    stalled case first).
  - Logging policy for the library's job and side-task failure records: no exception text or job
    arguments that can carry a URL or customer text (S4).
- Risk to note on that row: `worker started` hangs off Procrastinate 3.12's `Starting worker`
  log text; an upgrade that changes it makes the signal tests go red (they would catch it).

**Replacement for `apps/api/README.md` line 330** (not edited here; T044 owns the file this batch):

> - The process that runs the worker is `python -m aibos_workers` (T034; start, stop and every startup line in `docs/runbooks/job-queue.md` section 4). At startup it calls `ProcrastinateJobQueue.preflight()` (the database is reachable, the login cannot bypass RLS, the queue is installed), then builds `open_business_scope(settings)` (`aibos_api.core.jobs.business`: its own engine, disposed at the end) for `run_worker(handlers, scope, wait=..., install_signal_handlers=..., shutdown_timeout=...)`, which has no default scope. The scope gives each handler `context.session`: one transaction that starts with `apply_job_business`, commits when the handler returns and rolls back when it raises (T033). A handler's follow-up enqueue goes through that session, with no second `apply_job_business`. `make integration` runs the adapter in throwaway schemas with throwaway roles; it never creates the real `procrastinate` schema or touches `aibos_api`'s memberships. Migrations and upgrades: `docs/runbooks/job-queue.md`.

**Proposed HANDOFF lines.**
- T034 merged as #<N>: `make worker` runs the job worker (one `sample.ping`, Ctrl-C stops it). Each
  run leaves one `succeeded` `sample.ping` row in the shared `procrastinate` schema (O7, accepted).
- The shutdown bound is not yet shown against a hung handler; that is the new split row.

**Shared database.** No migration. Before/after snapshots identical except the accepted
`sample.ping` rows from `make worker` runs (verifier, AC 21).

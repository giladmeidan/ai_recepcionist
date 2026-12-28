---
id: T053
title: Worker shutdown, concurrency and runtime failure
group: phase-0
track:
tags:
depends: T034 (`python -m aibos_workers`, `preflight`, `run_worker(..., install_signal_handlers, shutdown_timeout, on_ready)`, the integration `Child` helper; #38)
touches:
status: done
lane:
branch: task/T053-worker-shutdown
pr: 54
done: 2026-11-29
waits:
spend:
---
# T053 — Worker shutdown and concurrency (split from T034)

| | |
|---|---|
| Phase | 0 — Foundation (M0), worker hardening |
| Tags | — (board row). Part B touches the queue pool's bypass refusal at runtime and what reaches the logs, so the panel includes `security-reviewer` (workflow.md, "The review panel") |
| Depends on | T034 (`python -m aibos_workers`, `preflight`, `run_worker(..., install_signal_handlers, shutdown_timeout, on_ready)`, the integration `Child` helper; #38) |
| Branch | `task/T053-worker-shutdown` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### This brief proposed a split (O1: not taken; one row, Part A then Part B)

The row, built in full, is about 880 changed lines: about 140 of source, 655 of tests and 85 of
docs. Almost all of it is process tests on the real stack: real children, real signals. That is
twice the 400-line session size. The brief is written in two parts that each fit one session:

- **Part A, shutdown and signals** (about 420 lines): W4, W5, second-signal behaviour, W8's
  SIGKILL half and the stalled-job row, a deterministic 130 for SIGINT during startup (T034 Q4),
  and proof of the 8 s `preflight` fallback (T034 Q5). Source change: about 30 lines in
  `worker.py`.
- **Part B, concurrency, runtime failure and library logs** (about 460 lines): W6, W9, the exit
  code and log line after a runtime side-task failure, the logging policy for library records
  (T034 S4), and the `worker started` hook keyed on Procrastinate's documented `action`
  attribute instead of its log text. Source change: about 110 lines in the adapter.

*Recommended (O1):* T053 keeps Part A, and Part B becomes a new row that runs after it (same
files). If the orchestrator keeps one row, one session builds A, then B, in separate commits.
T034 set the precedent: its overrun was accepted. Part B's criteria stay in this file either way,
so its planner does not start again.

### Process rules for every agent on this task

This task runs as a task session under an orchestrator (workflow.md, "One orchestrator, several
task sessions"). T052, T031 and T023 may run in parallel on the same shared local stack.

- Never merge. Never bring `main` into this branch. Never edit `tasks/BOARD.md` or `HANDOFF.md`.
  Proposed rows and handoff lines go in this file's Outcome draft.
- Edit only the paths in "Files likely touched". The parallel sessions own other areas, so
  **never edit**:
  - `supabase/migrations`, `tests/integration/conftest.py` or any other shared
    `tests/integration` fixture or file except `test_worker_process.py`, `tests/support`,
    `tests/tenant-isolation` (all T052's);
  - `apps/web` (T031's);
  - `Makefile`, `scripts/`, the root `pyproject.toml` and `uv.lock` (T023's);
  - `apps/api/src/aibos_api/core/db.py`, `core/logs.py` and `core/jobs/business.py` (read only.
    A mutation applied there for one run and reverted is fine);
  - `tests/integration/test_job_queue.py` and `test_queue_role_guard.py` (import from them, do not
    edit them);
  - `apps/api/tests/test_jobs.py` (the design does not need it, O4).

  If the design seems to need one of these, stop and ask the orchestrator.
- **Guard tests are never weakened.** `EXEMPT` in `apps/workers/tests/test_handler_imports.py`
  stays `{"worker.py"}`. `open_business_scope` stays called only in `aibos_workers/worker.py`
  (and defined in `core/jobs/business.py`). `aibos_workers/__main__.py` stays one call. Do not
  rename a call to get past a scan. Adding a forbidden name or a new guard is a tightening, and it
  is allowed.
- **Shared stack.** Never run `make down`, `supabase stop`, `db reset`, `migration repair` or a
  restart.
  - **Never grant anything to `aibos_api` or any other real role.** Roles are cluster-wide.
  - Tests use the throwaway seam from `tests/integration/test_job_queue.py`
    (`create_queue_roles`, `SchemaPool`, `login_settings`, `enqueue`; `t019l_`, `t019q_`,
    `aibos_jobs_test_` names), imported, not copied.
  - Per-test logins come from the existing `Logins` helper in `test_worker_process.py`
    (`t034_<hex>`, random password, dropped in `finally`).
  - `alter role ... bypassrls` and `pg_terminate_backend` run only on a per-test login. The
    terminate is filtered by `usename = '<that login>'` and never touches anything else.
- No automated test touches the real `procrastinate` schema, `aibos_queue` or `aibos_api`, except
  through T034's read-only real-entry cases. Every test that needs the real queue schema skips
  locally when it is absent and fails under `REQUIRE_QUEUE_SCHEMA=1`, like the file's existing
  cases.
- No migration. No new dependency. No real model call. Nothing paid, no account, no secret.
- Subagents run on Opus or Sonnet, at medium or high effort.
- A new worktree needs `make setup`, then `make up` (idempotent; it starts nothing that is already
  up), before `make verify`. Use Node 24 (`nvm use`).

### Goal

The worker keeps the promises its runbook makes, and real processes with real signals prove each
one:
- a running job finishes on a stop signal;
- a hung job is cancelled at the bound and its work rolled back;
- a job is run once even with two workers;
- a lost or refused database connection ends the process with exit 1 and one plain line, never
  "stopped, exit 0", and never with a job run on a refused login;
- no worker output carries an exception's text or a job's arguments;
- what SIGKILL and a second signal leave behind is written down, with a recovery row proposed.

No phase-0 exit criterion needs this directly, but `make verify` must stay green with these tests
in it. Phase 1's crawl and extract jobs run in this worker, and product plan SA-3 ("resumes after
browser refresh or worker restart", M1) depends on what a killed worker leaves behind.

### How the code stands (checked against `main` at 0697734)

- **`worker.py`**:
  - `run_process(options, *, schema, queue_role, shutdown_timeout)` runs `asyncio.run(_serve(...))`
    and maps the exit: `KeyboardInterrupt` → 130 and `interrupted (SIGINT)`;
    `JobError`/`UnsafeDatabaseRole` → 1 and their own message; anything else → 1 and
    `the worker failed (<Class>)`.
  - `_serve` runs `preflight`, `open_business_scope`, the optional sample enqueue, `queue.open()`,
    then `run_worker(HANDLERS, ..., install_signal_handlers=True, on_ready=...)`, then logs
    `worker stopped`.
  - **There is no handlers seam.** `_serve` uses the module's `HANDLERS` and `DEFINITIONS`, so a
    test child can only run `sample.ping`. A slow, hung or gated handler needs one (Design D1).
- **Adapter** (`core/jobs/procrastinate_adapter.py`):
  - `preflight()` wraps connect and two queries in `asyncio.timeout(PREFLIGHT_TIMEOUT_SECONDS)`
    (`2 * CONNECT_TIMEOUT_SECONDS + 2` = 8 s).
  - `open()` builds `_QueueConnectionGuard` as a local variable, so nothing can read
    `guard.refusal` after `open()` returns.
  - `run_worker` calls `app.run_worker_async(...)` and adds `_CallOnStart`, a filter on the
    `procrastinate.worker.worker` logger that fires `on_ready` on a message starting with
    `"Starting worker"`.
- **Procrastinate 3.12.0, read in the venv** (`worker.py`, `signals.py`, `app.py`,
  `psycopg_connector.py`, `sql/schema.sql`). This was read, not run; the builder confirms each
  point by running it.
  - **Side-task failure.** `_monitor_side_tasks` logs `Side task {name} failed with exception:
    {exc}, stopping worker` at ERROR with `exc_info` and `extra action="side_task_failed"`, then
    calls `stop()`.
    - If `_shutdown` then succeeds, `run_worker_async` **returns normally**. Our process logs
      `worker stopped` and exits 0.
    - If `_shutdown` raises (for example `unregister_worker` on a dead pool), the exception
      propagates, and we exit 1 with `the worker failed (ConnectorException)`.
  - **Fetch error.** A failing `fetch_job` raises out of `_fetch_and_process_jobs` and `_run_loop`
    (try/finally only). `_shutdown` runs, and `run_worker_async` raises.
  - **The LISTEN connection** reconnects by itself on `psycopg.OperationalError`
    (`_loop_notify` breaks, `listen_notify` loops). Each reconnect runs the pool's `configure`,
    which is our guard. A refusal raises `UnsafeDatabaseRole`, which `wrap_exceptions` does not
    wrap, and the listener side task fails.
  - **Pool connections.** The pool is not given a `check`, so a terminated backend is found by its
    next query. The fetch poll runs every 5 s and the heartbeat every 10 s.
  - **After the first signal**, `signals.on_stop` restores the previous handlers:
    - For SIGINT that is `asyncio.Runner`'s handler. A second SIGINT cancels the main task.
      `Worker.run` catches the `CancelledError`, then awaits the shielded loop task, so the
      graceful wait continues up to the bound. The `CancelledError` is re-raised after it, which
      gives `KeyboardInterrupt` and exit 130.
    - For SIGTERM it is `SIG_DFL`. **A second SIGTERM kills the process at once (-15)**, leaving
      the job `doing` and the worker row in place.
    - Procrastinate's own docs say the same: "Crashes with a second `SIGINT`/`SIGTERM` or
      `SIGKILL` can leave jobs in `doing`". The second SIGINT half is what the builder must
      confirm.
  - **SIGKILL and stalled workers.**
    - `procrastinate_jobs.worker_id` references `procrastinate_workers(id) ON DELETE SET NULL`.
    - `prune_stalled_workers(30)` runs at every worker start and deletes only workers whose
      heartbeat is older than 30 s.
    - `fetch_job` takes only `todo` jobs.
    - So a SIGKILLed job stays `doing` for good. Once its worker is pruned it is `doing` with
      `worker_id` NULL. **Pruning is not recovery.** `docs/references/job-queue.md` line 31 says
      it is "the library's recovery path"; that is wrong, and this task corrects it.
  - **Recovery pattern** (docs, opened today:
    https://procrastinate.readthedocs.io/en/stable/howto/production/retry_stalled_jobs.html).
    A periodic task calls `job_manager.get_stalled_jobs()` (heartbeat based) and
    `job_manager.retry_job(job)`. `procrastinate_retry_job_v2` adds 1 to `attempts`.
  - **Records that carry text** (`_log_job_outcome`, `call_string`):
    - `Starting job {call_string}` (INFO), where `call_string` is
      `task[id](key=value!r, ...)`, the payload included;
    - `Job {call_string} ended with status: ...` with `exc_info` (ERROR when failed, INFO
      otherwise);
    - `utils.cancel_and_capture_errors`: `{task} error: {error!r}` with `exc_info`;
    - `psycopg.pool`: `error connecting in %r: %s`, whose argument is the exception, libpq text
      included.

    Our `JsonFormatter` (`core/logs.py`) prints `message`, `fields` and `exc_info` as
    `exception`. It does not print other extras, so Procrastinate's `extra={"exception":
    str(exc)}` is never printed, but `exc_info` is.
  - **The `action` attribute.** Procrastinate's logging docs (opened today:
    https://procrastinate.readthedocs.io/en/stable/howto/production/logging.html) say every
    record should carry an `action` attribute, and: "You can match on this." The start record
    has `action="start_worker"` and the side-task record `action="side_task_failed"`. That is a
    documented hook, unlike the message text `_CallOnStart` uses today. The docs do not promise
    the values are stable.
- **psycopg 3.3.9.** `AsyncConnection.connect` re-raises `CancelledError`, `KeyboardInterrupt`
  and `SystemExit` without wrapping them (`_NO_TRACEBACK`), and turns only `e.Error` into a
  connect error. Why T034 saw exit 1 for a SIGINT during the stalled connect (1 in about 25) is
  not known. The builder finds out by running it (A5). The fix below does not depend on the
  answer.

### Design (and what was rejected)

- **D1, a handlers seam for test children (Part A).** `run_process` and `_serve` take a
  keyword-only `handlers: Sequence[Binding[Any]] = HANDLERS`, and the definitions are derived from
  it. `main` passes nothing, and the command line still has no `--handlers` flag (T034's
  `test_the_command_line_has_no_flag_for_the_test_seam` stays green).
  - The test child defines a probe job (`t053.probe`, `max_attempts=1`, and `t053.probe_retry`,
    `max_attempts=2`) whose payload picks a mode: `sleep`, `write_then_hang`, `gate` (wait for a
    file), or `raise`. Its handler logs `probe started` and `probe done` with the job id only, and
    writes marks through `context.session` into a throwaway table (D7).
  - Rejected, as simpler by about 8 lines: the child reassigns `worker.HANDLERS` and
    `worker.DEFINITIONS`. Two globals would have to be kept consistent by hand, and the
    `worker started` line would read stale names.
- **D2, SIGINT during startup is always 130 (Part A, T034 Q4).** `_serve` wraps its body in
  `except Exception`. When `asyncio.current_task().cancelling()` is above 0, a cancellation from
  outside is pending: `asyncio.Runner` cancelled the task for a SIGINT. Whatever error the
  cancellation turned into is then re-raised as `asyncio.CancelledError`, so the Runner raises
  `KeyboardInterrupt` and `run_process` returns 130 with `interrupted (SIGINT)`.
  - A genuine `asyncio.timeout` expiry calls `uncancel()` before it raises `TimeoutError`, so it
    is not mistaken for an interrupt.
  - The second-SIGINT path is not touched: it is already a `CancelledError`.
  - About 8 lines.
  - Rejected: our own SIGINT handler for the startup window (`loop.add_signal_handler`). It would
    change what `signals.on_stop` saves and restores, and so the second-signal behaviour. It is
    also heavier.
- **D3, SIGTERM during startup is unchanged.** It keeps the default disposition (-15). Nothing is
  held at that point and no job has been fetched. The runbook says so (O6).
- **D4, a runtime failure is exit 1 (Part B, W9 and the side-task finding).** The worker exits; it
  does not keep running.
  - In `run_worker`:
    1. `_WorkerRecords` replaces `_CallOnStart`. It is one filter on
       `procrastinate.worker.worker` that fires `on_ready` on `action == "start_worker"` and
       records the first `action == "side_task_failed"` (the task name and the exception's
       class name).
    2. `open()` keeps its guard on the adapter (`self._guard`, one line).
    3. After `run_worker_async` returns, a recorded side-task failure raises.
    4. When `run_worker_async` raises an `Exception`, the adapter raises in its place. It never
       maps `CancelledError` or `KeyboardInterrupt`.
  - What it raises in both cases: `db.UnsafeDatabaseRole(guard.refusal)` when the guard refused
    during the run. Otherwise `JobQueueUnavailable`, with a message that names `host:port`, the
    failing part (the side task's name, or "the job queue connection") and the class name, and
    says to run `make up` and start the worker again. The message never holds the exception's
    text.
  - `run_process` already maps both to one ERROR line and exit 1, so `worker.py` needs no change
    for this. `_serve` does not log `worker stopped` after a failure.
  - Rejected: keep running and reconnect. Procrastinate already ends the worker on a fetch error.
    A refused login is permanent, so a retry loop would turn it into a stream of warnings, and a
    loop needs a backoff design. A supervisor's restart goes through `preflight`, which gives the
    plain line.
  - Rejected: a distinct exit code for runtime failures (O7).
  - Rejected: building the Procrastinate `Worker` ourselves and subclassing
    `_monitor_side_tasks`. That is a private method; the `action` attribute is documented.
- **D5, the library log policy (Part B, T034 S4).** `LibraryRecordPolicy(logging.Filter)` lives
  in the adapter, which is the module that knows the library's record shapes. The adapter exports
  `install_library_record_policy()`, which adds the filter to each root handler. `run_process`
  calls it right after its second `configure_logging`.
  - It applies to every record whose logger name does not start with `aibos_` (Procrastinate,
    psycopg, `psycopg.pool`, asyncio). For those records:
    1. It drops `exc_info`, `exc_text` and `stack_info`, and puts the exception's class name in
       `fields["error"]` (keeping any other fields).
    2. It replaces every exception in `record.args`, and every occurrence of `str(exc)` or
       `repr(exc)` in the formatted message, with the class name.
    3. When the record carries Procrastinate's `job` extra, it replaces that job's
       `call_string` in the message with `task_name[id]`.

    It freezes the message (`record.msg = message`, `record.args = ()`).
  - Our own `aibos_*` records pass unchanged: they already follow T034's rule (fixed text or a
    class name).
  - About 45 lines.
  - Rejected: logger-level filters on a fixed list of library loggers. A logger's filter does not
    see its children's records, so any logger not on the list would leak.
  - Rejected: raising Procrastinate's log level to hide its records. Operators would lose the job
    lines.
  - Rejected: changing `core/logs.py`. It is outside the area, and the API process is not this
    task's (O9).
- **D6, stalled jobs: record them, do not recover them (Part A, W8).** A4 records the behaviour;
  the runbook explains it; the Outcome draft proposes a recovery row (O5).
  - It is not tiny. A sweep at worker start misses a worker restarted within 30 s, because its
    old heartbeat is still fresh. `retry_job` ignores `max_attempts`, so a job that crashes the
    worker every time would loop. A periodic recovery task has no `business_id`, so it does not
    fit the envelope, and our task table removes the library's builtin tasks on purpose. And a
    half-done handler runs again, which depends on idempotent handlers.
- **D7, the marks table.** A test fixture in `test_worker_process.py` creates
  `"<queue_schema>".t053_marks (job_id bigint, attempt int, tag text)` through `admin_sql`. It
  grants INSERT and SELECT on it to the module's throwaway login (`queue_roles.login`), plus USAGE
  on the schema if the setup block does not already give it. The table goes with the schema
  (`SchemaPool.close()`, cascade). Each table is per test, because each test takes its own
  schema.
  - The marks show work a handler committed. W5 shows a rolled-back write. W6 counts handler
    calls in the database, not in the logs.

### In scope

**Part A**
- D1, the `handlers` keyword. D2, the startup-interrupt rule. Docstring lines in `worker.py`.
- Tests: W4, W5, second SIGINT and second SIGTERM, SIGKILL and the next start, SIGINT during
  startup (deterministic and real), and the 8 s preflight fallback.
- Runbook §4 "Stop" and "a signal during startup", rewritten from the runs.
  `docs/references/job-queue.md` facts (O2).

**Part B**
- D4, the runtime failure mapping and `_WorkerRecords` (the ready hook on `action`). D5, the log
  policy and its install in `run_process`.
- Tests: W6 (one job and two workers; N jobs and two workers), W9 (refused at runtime, a failed
  side task, a lost connection), the log policy (unit and process), and the ready hook (unit).
- Runbook §4: "While running" and the new lines in the table. References. The ADR-016 sentence
  (O3).

### Out of scope

- Stalled-job recovery (D6, O5). A worker health or liveness endpoint. A supervisor, packaging or
  restart policy. Concurrency above 1. Periodic jobs.
- Changing the second-SIGTERM or the startup-SIGTERM behaviour (D3, O6, O8).
- A log policy for the API process, or any change to `core/logs.py` (O9).
- `_QueueConnectionGuard._refusal` and `_ROLE_QUERY` (T025). The worker's own login (T043). A
  tenant principal for jobs (T047).
- Anything in `core/db.py`, `business.py`, the seam files, `conftest.py`, migrations, the
  Makefile or the scripts.

### Acceptance criteria

The commands run from the worktree root with Node 24 and the stack up (`make status` ends
`STACK: up`):
- unit: `uv run pytest apps/workers/tests apps/api/tests`;
- integration: `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_worker_process.py -rs`;
- the gate: `make verify`.

The words below mean the same as in T034:
- **Mutation:** make the named change, run the named test, see it go red, revert. The build log
  records each mutation with its red line.
- **Clean output:** every stdout line parses as JSON, nothing goes to stderr, and no `Traceback`,
  no `postgresql://` and no password appears anywhere (`Child.assert_clean_output`).
- **Probe:** the D1 test job.

Each process test sends real signals to a real child: the test child
(`python -c CHILD` → `run_process(...)`), or the real entry (`python -m aibos_workers`). The
children's shutdown bound is short, so nothing waits 20 s.

**Part A: shutdown and signals**

1. **W4, a running job finishes on one signal.**
   `test_a_running_job_finishes_on_one_signal_and_nothing_new_is_fetched[SIGTERM|SIGINT]`.
   - Setup: a 2 s bound in the child, in wait mode. Job 1 is a probe in `sleep` mode (1 s, then
     it writes a mark). Job 2 is a probe in `sleep` mode (0 s). Both are queued before the start.
   - Send the signal as the job-1 `probe started` line arrives (the `Child.wait_for_line`
     condition wait, no sleep).
   - Expected:
     - exit 0 within the bound plus 5 s;
     - a `Waiting for job to finish` line, and `worker stopped` as the last line;
     - job 1 `succeeded|1` with its mark present, and job 2 `todo|0`;
     - no row in `procrastinate_workers`;
     - clean output.
   - Mutation: `install_signal_handlers=False` in `_serve`. SIGTERM ends with -15 and SIGINT with
     130, both red.
2. **W5, a hung handler is cancelled at the bound and its work rolled back.**
   `test_a_hung_handler_is_cancelled_at_the_bound_and_its_work_rolled_back[max_attempts_1|max_attempts_2]`.
   - Setup: a 1 s bound in the child. The probe is in `write_then_hang` mode: it inserts a mark,
     then runs `await asyncio.Event().wait()`. SIGTERM goes on `probe started`.
   - Expected:
     - exit 0, recorded and asserted;
     - the exit comes at least 1 s after the signal and within 6 s;
     - a `jobs still running after graceful timeout` line;
     - the job ends `aborted|1` (max_attempts 1) or `todo|1` (max_attempts 2), never `doing`;
     - **the mark is absent** (the scope rolled back on the cancel);
     - no worker row;
     - clean output.
   - Mutations:
     1. `shutdown_graceful_timeout=None` in `run_worker`: the child is still running at 6 s. Red.
     2. In `business_scope`'s inner `scope`, commit instead of rolling back on a `BaseException`
        (a temporary edit of `business.py`, reverted): the mark is present. Red.
3. **Second signal during the graceful wait.**
   `test_a_second_signal_during_the_graceful_wait[SIGINT|SIGTERM]`.
   - Setup: a 3 s bound in the child, a `write_then_hang` probe. The first signal goes on
     `probe started`, the second 0.5 s after the `Stop requested` line.
   - Expected from the source (the run decides; if it differs, the test and the runbook follow the
     run, and the build log says how it differed):
     - **SIGINT twice:** the wait still lasts the bound, and the job is cancelled (`aborted|1`).
       No worker row is left. Exit 130, with `interrupted (SIGINT)` as the last line, at least
       3 s after the first signal.
     - **SIGTERM twice:** the process is killed by the restored default handler
       (`returncode == -15`) within 1 s of the second signal. There is no `worker stopped` line.
       The job stays `doing`, and the worker row stays (1).
   - No mutation in our code: this is asyncio's and the library's behaviour, and the test pins it
     so that an upgrade which changes it goes red. If the run shows a second SIGINT dropping the
     job or skipping the shutdown, stop and tell the orchestrator before writing the runbook.
4. **W8, SIGKILL and what the next start sees.**
   `test_a_sigkilled_job_stays_doing_and_the_next_start_only_prunes_its_worker`.
   - Steps:
     1. Child A is in wait mode with a `write_then_hang` probe. Send SIGKILL on `probe started`.
        The job is `doing`; record its `attempts` (expected 0). One worker row is left.
     2. Child B runs with `--drain`. It exits 0. The job is still `doing`, and A's row is still
        there (its heartbeat is under 30 s old).
     3. Age A's heartbeat through `admin_sql` (`update "<schema>".procrastinate_workers set
        last_heartbeat = now() - interval '1 minute'`; a throwaway schema only).
     4. Child C runs with `--drain`. It exits 0 and logs no `probe started`. No worker row is
        left, and the job is still `doing` with `worker_id` NULL. The mark is absent.
   - This records library behaviour, so there is no mutation.
   - The runbook gets the line (criterion 7). The Outcome draft proposes the recovery row (O5).
5. **SIGINT during startup is always 130 (T034 Q4).**
   - (a) Deterministic: `test_sigint_while_startup_turns_the_cancel_into_another_error_is_still_130`.
     - In this test child only, `ProcrastinateJobQueue.preflight` is replaced by a coroutine that
       logs a marker line, sleeps, and turns its `CancelledError` into
       `JobQueueUnavailable("t053 swallowed")`: the failure T034 saw.
     - SIGINT goes on the marker.
     - Expected: exit 130, with `interrupted (SIGINT)` as the last line, no `t053 swallowed`
       line, and clean output.
     - Mutation: remove D2's `cancelling()` rule. Exit 1 with the `t053 swallowed` line, red on
       every run.
   - (b) Real: `test_sigint_during_a_stalled_startup_connect_is_130[run_0..run_4]`.
     - The real entry `python -m aibos_workers --drain`, with `DATABASE_URL` through the `proxy`
       fixture frozen before the start. SIGINT 1.0 s after the spawn.
     - Expected: exit 130 and one WARNING line `interrupted (SIGINT)`. Nothing on stderr, no
       secret.
   - (c) Build log only: a scratch loop of 100 runs of (b), before D2 and after it, with the count
     of each exit code. After D2 it must be 100 × 130. If the "before" loop shows no exit 1,
     say so; (a) is the proof.
     - Say in one sentence where the cancellation became another error, as found by reading and
       running. It goes into `docs/references/job-queue.md` (O2).
6. **The 8 s preflight fallback is real (T034 Q5).** Unit, no Docker:
   `apps/workers/tests/test_worker_process.py::test_a_database_that_completes_the_handshake_then_never_answers_is_one_line_at_the_preflight_bound`.
   - A fake Postgres server in the test (about 40 lines, a thread on `127.0.0.1:0`). It answers
     an SSLRequest or GSSENCRequest with `N`. To the startup message it answers
     AuthenticationOk, `ParameterStatus` (`server_version`, `client_encoding`, ...),
     `BackendKeyData` and `ReadyForQuery`. After that it reads and never replies.
     `?sslmode=disable&gssencmode=disable` in the URL is allowed, to keep it small.
   - `python -m aibos_workers --drain` runs against it.
   - Expected:
     - exit 1, no earlier than `PREFLIGHT_TIMEOUT_SECONDS - 0.5` and within
       `PREFLIGHT_TIMEOUT_SECONDS + 3` s;
     - one line: `the job queue could not be checked at 127.0.0.1:<port> (TimeoutError). Run make up.`;
     - no secret.

     The "no earlier" bound shows that `connect_timeout` did not end it: the connect succeeded.
   - Mutation: remove `async with asyncio.timeout(PREFLIGHT_TIMEOUT_SECONDS)`. The child runs
     into the test's own subprocess timeout. Red.
   - Cost: about 9 s added to `make test` (the bound is real, not shortened).
7. **Runbook (Part A).** `docs/runbooks/job-queue.md` §4:
   - **"Stop"** says what criteria 1–4 showed, quoting the runs:
     - a running job finishes inside the bound;
     - at the bound it is cancelled and its work rolled back, then retried or `aborted`;
     - a second Ctrl-C: the wait goes on, then exit 130;
     - a second SIGTERM: killed at once, the job left `doing`;
     - SIGKILL: the job stays `doing`. The next start prunes only a worker whose heartbeat is over
       30 s old, and nothing retries the job yet (name the proposed row).
   - **"A signal during startup"**: SIGINT is always 130 (drop "usually" and the "one such run"
     sentence); SIGTERM gives -15.
   - The "Not covered here" paragraph goes. Every claim in it is now covered or moved to the
     proposed row.
   - `apps/workers/README.md` changes only if it states one of these behaviours.

**Part B: concurrency, runtime failure and library logs**

8. **W6, two workers on one job.** `test_two_workers_on_one_job_run_it_once`.
   - Steps:
     1. Queue one probe in `gate` mode: it waits for a file under `tmp_path`, then writes its
        mark.
     2. Start child A in wait mode and wait for its `probe started`.
     3. Start child B with `--drain`. It exits 0 within 15 s and logs no `probe started`.
     4. Create the gate file. Wait for A's `probe done`, then SIGTERM A (exit 0).
   - Expected: exactly one mark for that job id, and the job `succeeded|1`.
   - Test sensitivity, in the build log once: while A holds the job, set it back to `todo` through
     `admin_sql`. B then runs it and the test goes red. This shows the test can see a double run.
9. **W6, N jobs and two workers.** `test_two_workers_drain_twelve_jobs_and_each_runs_once`.
   - Steps:
     1. Queue 12 `gate` probes.
     2. Start two `--drain` children.
     3. Wait until each child has logged one `probe started` (so both take part), then create the
        gate.
   - Expected:
     - both exit 0;
     - 12 marks, 12 distinct job ids, each counted once;
     - every job `succeeded|1`;
     - each child ran at least 1 job, and the two children's job-id sets are disjoint and cover
       all 12.
10. **W9, a side task fails at runtime: exit 1, not "stopped, exit 0".**
    `test_a_failed_side_task_ends_the_worker_with_exit_one`.
    - Setup: a per-test login `L` (from `Logins`) granted the module's throwaway queue role
      `with set true, inherit false`, as T034's AC 10 test does. The child runs on `L` in wait
      mode.
    - After `worker started`:
      1. `alter role L bypassrls`;
      2. terminate only L's LISTEN backend (`pg_stat_activity` where `usename = 'L'` and `query
         ilike 'listen%'`; the builder confirms that this finds exactly one backend).
    - The listener reconnects, our guard refuses the new connection, and the side task fails. The
      pool's open connections still work, so the shutdown can unregister.
    - Expected:
      - exit 1 within 15 s;
      - the last line is ERROR, from `aibos_workers.worker`, and equals
        `db.bypass_refusal(RoleFacts(L, ..., bypasses_rls=True, ...))`;
      - no `worker stopped` line;
      - the library's side-task line is present, with no exception text;
      - clean output;
      - the worker-row count is recorded (expected 0).
    - Mutation: drop the side-task capture from `_WorkerRecords`. Exit 0 and `worker stopped`.
      Red.
11. **W9, a login refused at runtime fetches nothing.**
    `test_a_login_refused_after_start_fetches_nothing_and_exits_one`.
    - Same setup as 10, but **every** backend of `L` is terminated after the `alter role`. Then
      enqueue one probe (`sleep`, 0 s) as the seam login.
    - Expected:
      - exit 1 within 20 s;
      - the last line is the refusal text;
      - the job stays `todo|0`, and there is no mark;
      - clean output;
      - the worker-row count is recorded (expected 1: the unregister fails on the dead pool, and
        the next start prunes the row after 30 s; the runbook says so).
    - Mutation: `_QueueConnectionGuard.__call__` never refuses. The reconnected pool fetches the
      job, and the status is no longer `todo|0`. Red.
12. **W9, a lost connection ends the worker with one plain line.**
    `test_a_lost_queue_connection_ends_the_worker_with_exit_one`.
    - A per-test login `L` with no bypass, in wait mode. Terminate all of L's backends after
      `worker started`.
    - Expected:
      - exit 1 within 20 s (the next fetch poll or heartbeat finds the dead connection);
      - the last line is ERROR, naming `127.0.0.1:<port>`, the class name and "start the worker
        again";
      - no `worker stopped` line;
      - clean output;
      - the worker-row count is recorded.
    - Mutation: let the adapter re-raise the raw exception (no D4 mapping). The line becomes
      `the worker failed (ConnectorException)`, with no `host:port`. Red.
13. **The library log policy, unit.** New file `apps/workers/tests/test_library_log_policy.py`.
    Each record goes through `JsonFormatter` and the policy filter:
    1. a Procrastinate-shaped ERROR record with `exc_info=RuntimeError(SENTINEL)`: no sentinel,
       no `Traceback`, `error == "RuntimeError"`, and the other `fields` kept;
    2. a message that embeds `str(exc)`, like the side-task line: the class name instead;
    3. a `psycopg.pool`-style `%s` argument that is an exception: the class name instead;
    4. a record with a `job` extra whose `call_string` holds a payload sentinel: the message holds
       `task[id]` and no sentinel (build the job with `procrastinate.jobs.Job` so the
       `call_string` is the library's own);
    5. a record from `aibos_workers.x`: unchanged.

    Mutation: skip the `call_string` replacement. Case 4 goes red.
14. **The library log policy, process.**
    `test_a_failing_job_logs_no_exception_text_and_no_arguments`.
    - A probe in `raise` mode, `RuntimeError(<sentinel 1>)`, with payload tag `<sentinel 2>` and
      max_attempts 1, under `--drain`.
    - Expected:
      - exit 0, and the job `failed|1`;
      - neither sentinel appears in stdout or stderr, and there is no `Traceback`;
      - the library's `ended with status: Error` line holds the job id and has
        `error == "RuntimeError"`;
      - the `Starting job` line holds `t053.probe[<id>]` and no payload.
    - Mutation: do not install the policy in `run_process`. Both sentinels appear. Red.
15. **The ready hook keys on `action`, not on log text.**
    - Unit, in `test_library_log_policy.py` or a sibling: a `procrastinate.worker.worker` record
      with `action="start_worker"` and some other message fires `on_ready` exactly once, on the
      loop through `call_soon`. A record whose text is `Starting worker ...` but which has no
      `action` does not fire it.
    - T034's `test_one_signal_stops_an_idle_worker_with_exit_zero[SIGTERM|SIGINT]` stays green.
    - Mutation: match `action == "start_worker_x"`. No `worker started` line, and the T034 signal
      tests go red.
16. **Runbook and docs (Part B).** `docs/runbooks/job-queue.md` §4 gains "While running":
    - runtime failures end with exit 1 and one line (each new line in the table, quoted from the
      code; `test_every_startup_line_the_runbook_quotes_is_in_the_code` gains their fragments);
    - a login refused mid-run stops the worker at its next new connection;
    - a stale worker row can be left; the next start prunes it after 30 s;
    - library lines show the class name and `task[id]`, never exception text or arguments. To see
      a traceback, reproduce in a local test; the worker never prints one.

    `docs/references/job-queue.md` gets the `action` fact and the side-task facts (O2). ADR-016's
    "nothing here redacts them" sentence (O3).

**General (each part, for its own tests)**

17. **Tests and gate.**
    - `uv run pytest apps/api/tests apps/workers/tests` passes.
    - `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration -rs` passes with no new skip.
    - `make verify` ends `RESULT: pass`; its `SKIP` lines are not passes.
    - The unit layer needs no stack: criteria 6, 13 and 15 pass with `DATABASE_URL` pointed at a
      closed port (as T034 AC 20 showed it, without stopping the shared stack).
18. **No flake.** Run the new process tests 5 times in a row:
    `for i in 1 2 3 4 5; do REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_worker_process.py -k "<the new tests>" -q || break; done`.
    All 5 runs are green; quote the five summary lines. Also quote the file's wall-clock time
    (expected: Part A adds about 40 s and Part B about 35 s to the file).
19. **The shared database is clean.** Take a snapshot before the first automated run and after
    the last, as in T034 AC 21, and quote both:
    - no `t019l_`, `t019q_` or `t034_` roles;
    - no `aibos_jobs_test_` schemas;
    - `aibos_api`'s memberships and the `role_table_grants` md5 identical;
    - the real `procrastinate` jobs, workers and events counts unchanged (apart from accepted
      `make worker` runs, if the verifier makes one).
20. **Scope and guards.**
    - The diff stays inside "Files likely touched": no `pyproject.toml`, `uv.lock`, migration,
      `conftest.py`, `core/db.py`, `core/logs.py`, `business.py`, `test_jobs.py`, `Makefile` or
      `scripts/`.
    - `git diff origin/main -- apps/workers/tests/test_handler_imports.py apps/workers/tests/test_entrypoint.py`
      is empty or only tightens.
    - `EXEMPT` is `{"worker.py"}`.
    - `grep -rn open_business_scope apps/workers/src` lists only `worker.py`.
    - `__main__.py` is unchanged.

### Files likely touched

**Part A**
- `apps/workers/src/aibos_workers/worker.py` (D1, D2, docstring; about 30 lines)
- `tests/integration/test_worker_process.py` (a probe child, the marks fixture, criteria 1–5;
  about 290 lines)
- `apps/workers/tests/test_worker_process.py` (the fake server and criterion 6; about 60 lines)
- `docs/runbooks/job-queue.md` (§4), `docs/references/job-queue.md` (O2), `apps/workers/README.md`
  (only if it states the behaviour)

**Part B**
- `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` (D4, D5, `_WorkerRecords`,
  `self._guard`; about 100 lines)
- `apps/workers/src/aibos_workers/worker.py` (installs the policy; about 5 lines)
- `tests/integration/test_worker_process.py` (criteria 8–12 and 14; about 210 lines)
- `apps/workers/tests/test_library_log_policy.py` (new; criteria 13 and 15; about 90 lines)
- `apps/workers/tests/test_worker_process.py` (runbook fragments for the new lines)
- `docs/runbooks/job-queue.md`, `docs/references/job-queue.md` (O2), ADR-016's one sentence (O3)

**Not touched:** `core/db.py`, `core/logs.py`, `core/jobs/business.py`, `core/jobs/port.py`,
`apps/api/tests/test_jobs.py` (O4), `tests/integration/conftest.py`, `test_job_queue.py`,
`test_queue_role_guard.py`, `tests/support`, `tests/tenant-isolation`, `supabase/migrations`,
`Makefile`, `scripts/`, `pyproject.toml`, `uv.lock`, `apps/web`, `tasks/BOARD.md`, `HANDOFF.md`.

**Conflicts.** The board allows one owner at a time for `core/jobs`, so T025, T047 and T049 must
not run beside Part B. T025 will change `_QueueConnectionGuard._refusal`. This task changes only
where the guard is kept, not its decision. Part A does not touch `core/jobs`.

### Test plan

- **Unit, `apps/workers/tests` (no Docker):**
  - the fake-server preflight bound (criterion 6);
  - the log policy and the ready hook (criteria 13 and 15);
  - T034's existing unit tests stay green (`--help`, no seam flag, `_serve` passes the bound, the
    runbook fragments).
- **Integration, `tests/integration/test_worker_process.py` (real stack, real children, real
  signals):**
  - Criteria 1–5 (Part A) and 8–12 and 14 (Part B).
  - Reuse `Child`, `spawn`, `Logins`, `jobs_in`, `workers_in`, `child_argv` and the `proxy` /
    `settings_via` fixtures. A second child program (`PROBE_CHILD`) defines the probe bindings
    and passes `handlers=` (D1); for criterion 5(a) it also replaces `preflight`.
  - Every wait is a condition wait on a line (`wait_for_line`) or a bounded `finish(timeout)`.
    Sleeps are used only where the criterion names a delay (the second signal at 0.5 s, the
    SIGINT at 1.0 s). Every child is killed in a `finally` (the `spawn` fixture already does it).
  - Job status is read through `admin_sql` in the throwaway schema; marks through `admin_sql` or
    the seam login.
- **Expected wall clock:**
  - Part A integration: about 40 s (W4 2 × 2.5 s, W5 2 × 4 s, second signal 2 × 5 s, SIGKILL
    about 6 s, startup SIGINT 5 × 1.5 s + 2 s);
  - Part B integration: about 35 s (W6 about 10 s, W9 8 + 5 + 10 s, policy about 3 s);
  - unit: about 10 s more (the real 8 s bound).
- **Tenant isolation, contract, replay, e2e, evals:** none. No tenant table, no route, no model
  call.
- **Mutations:** each one named in criteria 1, 2, 5, 6, 10–15, recorded in the build log. Plus
  the test-sensitivity check in criterion 8.

### Review panel

One round, all in parallel. If O1 is accepted, each part has its own panel.

- `reviewer`, always: the brief and the split are respected; D1 adds no command-line seam; D2 and
  D4 are no heavier than needed; the tests use condition waits, not sleeps.
- `qa-reviewer`: nearly the whole task is process-level evidence with real signals and timing,
  where T034 had one flake (Q4). Every criterion needs a test that a mutation turns red, at the
  right layer. The 5-run flake check and the shared-stack cleanup must be evidenced.
- `security-reviewer` (Part B; required whenever Part B is in the diff): the diff changes how the
  queue pool's bypass refusal surfaces at runtime (criteria 10 and 11), and what reaches the logs
  (exception text, job payloads, libpq text; D5). The table requires it for a diff that touches
  auth or secrets. For Part A alone it is optional; I do not propose it there.

### Risks and invariants at stake

- **No RLS-bypassing role serves work** (overview §6.3, ADR-017, ADR-018 Decision 2). Criterion 11
  proves that a login refused at runtime fetches nothing.
  - Residual, stated, not new: a login that gains BYPASSRLS mid-run keeps its already open
    connections until they end, because the guard runs per new connection. Criterion 10 shows the
    worker stops at the first new one. Those connections run as `aibos_queue` after `SET ROLE`,
    which has no bypass, and the handlers' engine refuses at connect.
- **Secrets and customer text in logs** (ADR-016 "Payloads"; T034 S4). D5 strips exception text,
  tracebacks and call arguments from every non-`aibos_` record. Risk: a record shape the filter
  does not know (a new library logger, an exception nested in an argument). The rule is generic
  (`exc_info`, exceptions in `args`, `str` or `repr` of the exception in the message), not a list
  of messages.
- **The model proposes, code decides; told success only after confirmation** (overview §6.8). A
  cancelled handler's writes roll back (criterion 2). A job left `doing` by SIGKILL is never
  retried today, and after recovery (O5) a half-done handler runs again. Handlers must be
  idempotent (ADR-016), and the recovery row must restate it.
- **Coupling to the pinned library and to asyncio.** `action` values, the second-signal behaviour
  and `ON DELETE SET NULL` are 3.12 behaviour. The tests pin each one, so an upgrade goes red
  instead of quietly changing the runbook's promises. The `Starting worker` text risk from T034 is
  closed by criterion 15. The docs' "You can match on this" is a weaker promise than an API, so
  it stays a pinned-version fact.
- **Flaky tests on a shared laptop stack.** Mitigations: condition waits, bounded waits,
  per-test schemas and logins, the 5-run check (criterion 18). The LISTEN-backend lookup in
  criterion 10 depends on `pg_stat_activity.query` showing `LISTEN ...` in the first 30 s
  (`LISTEN_TIMEOUT`). The builder confirms it, and the test fails loudly if it finds zero or two
  backends.
- **Shared stack.** `alter role` and `pg_terminate_backend` run only on `t034_` logins. A mistake
  here could kill another session's connections, so the terminate statement always names the
  login, and the test asserts the name's prefix before it runs.
- **Layering.** `make test` must not need Docker. Criterion 6 uses a fake server, not the stack.

### Read first

- `tasks/T034-runnable-worker.md`:
  - "Proposed split" (draft W4–W9);
  - Build log decision 11 (the scratch run of the abort behaviour) and "Not done" (the side-task
    finding);
  - Review: Reviewer #1 and #2, Security S4, QA Q4, Q5 and Q7;
  - the Outcome draft's row text.
- `docs/decisions/ADR-016-job-queue-procrastinate-dedicated-schema.md` ("Payloads"),
  `ADR-018-queue-role-and-enqueue-function.md` (Decisions 2, 3 and 10).
- `docs/runbooks/job-queue.md` §4 and `docs/references/job-queue.md` (the T034 bullets).
- Code:
  - `apps/workers/src/aibos_workers/` (`worker.py`, `__main__.py`, `sample.py`);
  - `apps/workers/tests/` (`test_worker_process.py`, `test_entrypoint.py`,
    `test_handler_imports.py`);
  - `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` (`preflight`, `open`,
    `run_worker`, `_CallOnStart`, `_QueueConnectionGuard`) and `business.py` (read only);
  - `core/logs.py` (read only);
  - `tests/integration/test_worker_process.py` (`Child`, `spawn`, `Logins`, `child_argv`);
  - `tests/integration/test_job_queue.py` (the seam) and `conftest.py` (`admin_sql`, `proxy`,
    `settings_via`), both read only.
- Procrastinate 3.12.0 in `.venv/lib/python3.12/site-packages/procrastinate/`:
  - `worker.py`: `run`, `_run_loop`, `_shutdown`, `_abort_job`, `_monitor_side_tasks`,
    `_log_job_outcome`, `_fetch_job`;
  - `signals.py`, `app.py` (`run_worker_async`), `psycopg_connector.py` (`listen_notify`,
    `_loop_notify`);
  - `sql/schema.sql` (`worker_id ... ON DELETE SET NULL`,
    `procrastinate_prune_stalled_workers_v1`, `procrastinate_retry_job_v2`), `sql/queries.sql`
    (`select_stalled_jobs_by_heartbeat`).
- Procrastinate docs:
  https://procrastinate.readthedocs.io/en/stable/howto/production/logging.html,
  https://procrastinate.readthedocs.io/en/stable/howto/production/retry_stalled_jobs.html.
- `docs/process/testing.md` ("Evidence format"), `docs/process/definition_of_done.md`.

### Open questions

Work can start on the recommended answers. None needs the owner: the row has no tags, and no
answer below changes scope.

For the **orchestrator**:
- **O1 (split).**
  - *Recommended:* T053 keeps Part A (criteria 1–7, 17–20).
  - Add the row "Worker concurrency and runtime failure (split from T053)": draft criteria 8–16
    and 17–20 in this file; tags `—` (panel with `security-reviewer`); depends on T053; area
    `apps/api/src/aibos_api/core/jobs`, `apps/workers`, `tests/integration/test_worker_process.py`,
    `docs/runbooks/job-queue.md`. Not in parallel with T025, T047 or T049 (`core/jobs`).
  - If you keep one row, the builder does Part A, then Part B, in separate commits (about 880
    lines, mostly tests).
- **O2.** `docs/references/job-queue.md` gets the facts this task runs, and line 31's wrong
  "recovery path" is corrected.
  - *Recommended:* allow it. It is the one file outside the given area that the evidence must
    update. The edit is one T053 bullet group and the corrected line.
- **O3.** ADR-016 "Payloads" says "nothing here redacts them". After Part B that sentence is
  untrue.
  - *Recommended:* the builder puts the exact replacement in the Outcome draft, and the
    orchestrator applies it at merge (`docs/decisions` is outside the area).
  - Replacement: "the worker process strips exception text, tracebacks and call arguments from
    library log records (T053); payloads still carry identifiers only".
- **O4.** `apps/api/tests/test_jobs.py`: **not needed.** The new unit tests go in
  `apps/workers/tests`, and nothing there tests `_CallOnStart`. No edit, so there is no conflict
  with T025 or T047.

Decisions this brief makes on the orchestrator's behalf (say if you disagree):
- **O5. Stalled-job recovery: do not build it here** (D6). Proposed row, "Stalled-job recovery
  (from T053)":
  - Scope: retry jobs left `doing` by a crashed worker (SIGKILL, a second SIGTERM, a connection
    lost mid-job). Use Procrastinate's heartbeat-based `get_stalled_jobs` and `retry_job`.
  - Decide in that row:
    - where it runs: a periodic task inside our envelope, or a worker-side sweep on a timer;
    - how `max_attempts` bounds a job that keeps crashing the worker;
    - two workers recovering at once;
    - the at-least-once consequence for handlers.
  - Before M1's crawl job (SA-3). Depends on T053. Tags `—`.
- **O6.** SIGTERM during startup stays at the default (-15) (D3).
  - *Recommended:* no change. Nothing is held, and the runbook says so.
  - The alternative, a clean exit 143 with one line, is about 10 lines on top of D2. It is a
    behaviour change nobody asked for.
- **O7.** A runtime failure exits 1, the same as a startup failure.
  - *Recommended:* 1. Any supervisor restarts on non-zero, and the line says what failed.
  - The alternative is a distinct code (say 3) for "failed while running". Nothing reads it today.
- **O8.** A second SIGTERM kills the process and leaves the job `doing`.
  - *Recommended:* document it (criterion 3) and leave it. An operator's second SIGTERM means
    "now", and a container host sends SIGKILL after its grace period anyway. The recovery row
    (O5) covers the job.
- **O9.** The log policy covers the worker process only. The API process (uvicorn) also logs
  third-party records through the same formatter.
  - *Recommended:* note it in the Outcome draft as a line for the next task that owns
    `core/logs.py`, not as a new row ("Small findings do not become rows").

For the **owner:** none.

### Owner approval

Needed: no. The row carries no `schema`, `security`, `paid` or `owner` tag. Nothing paid, no
account, no secret, no migration. The split (O1) moves criteria between rows without dropping any,
and the orchestrator decides it. · Given on: —

Decisions by the task session (2026-11-29), within the scope the orchestrator gave this session:
- **O1: no split.** The orchestrator's brief for this session names every item of both parts
  (W4, W5, W6, W9, W8's SIGKILL half, the stalled-job row, second signal, the runtime side-task
  failure). The builder does Part A, then Part B, in separate commits; one pull request. The
  security reviewer sits on the panel because Part B is in the diff.
- **O2:** allowed (one T053 bullet group, and the corrected line 31).
- **O3:** the replacement goes in the Outcome draft; the orchestrator applies it at merge.
- **O4:** accepted; `test_jobs.py` is not edited.
- **O5–O9:** accepted as recommended (no recovery built, proposed row in the Outcome draft;
  startup SIGTERM and second SIGTERM unchanged and documented; runtime failure exit 1; log policy
  for the worker process only, O9 as a line in the Outcome draft).

---

## Build log — written by `builder`

### What was built

One branch, O1 "no split": Part A in `e4776d7`, Part B in `ebff3c9`, this log in the next commit.
About 1,400 changed lines (Part A 652+, Part B 752+), mostly process tests.

**Part A (criteria 1 to 7)**
- `apps/workers/src/aibos_workers/worker.py`: D1, the keyword-only `handlers` on `run_process`
  and `_serve` (definitions derived from it; `main` passes nothing, no flag). D2: `_serve` wraps
  the run (`_run`) in `except Exception` and re-raises as `asyncio.CancelledError` when
  `current_task().cancelling() > 0`. Module docstring states the signal behaviour.
- `tests/integration/test_worker_process.py`: the probe (`ProbePayload`, `t053.probe`
  max_attempts 1, `t053.probe_retry` max_attempts 2; modes `sleep`, `write_then_hang`, `gate`,
  `raise`; logs `probe started`, `probe marked`, `probe done` with the job id only), the
  `PROBE_CHILD` program (imports `probe_handlers` from this module, so there is one definition),
  the `marks` fixture (D7), `probe_queue`, `marks_in`, `job_state`, and criteria 1 to 5.
  `Child.secrets_` is now `repr=False` (see decision 9).
- `apps/workers/tests/test_worker_process.py`: `SilentPostgres` (a fake server, about 60 lines)
  and criterion 6.
- `docs/runbooks/job-queue.md` section 4 "Stop" and "A signal during startup" rewritten from the
  runs, the "Not covered here" paragraph removed, the "could not be checked" row extended.
  `docs/references/job-queue.md`: the T053 bullet group, line 31 corrected (O2).
  `apps/workers/README.md` "Not here yet" (it stated the behaviours).

**Part B (criteria 8 to 16)**
- `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py`: `_WorkerRecords` replaces
  `_CallOnStart` (ready hook on `action == "start_worker"`, first `side_task_failed` kept as task
  name and class names); `open()` keeps `self._guard`; `run_worker` maps a recorded side-task
  failure or any `Exception` out of `run_worker_async` through `_run_failure` (D4);
  `LibraryRecordPolicy`, `install_library_record_policy` and helpers (D5).
- `worker.py`: `install_library_record_policy()` right after the second `configure_logging`.
- `tests/integration/test_worker_process.py`: criteria 8 to 12 and 14, plus
  `test_terminated_queue_connections_are_replaced_and_the_worker_keeps_running` (decision 2).
- `apps/workers/tests/test_library_log_policy.py` (new): criterion 13 (five cases plus the
  install), criterion 15 (two cases) and the side-task capture.
- `apps/workers/tests/test_worker_process.py`: four new runbook fragments.
- Docs: runbook "While running" and three table rows; references (the `action` fact, side
  tasks, the pool check correction, the records that carry text, two workers).

**Tests per criterion** (all pass; `make verify` below)

| AC | Test | Result |
|---|---|---|
| 1 | `test_a_running_job_finishes_on_one_signal_and_nothing_new_is_fetched[SIGTERM\|SIGINT]` | pass |
| 2 | `test_a_hung_handler_is_cancelled_at_the_bound_and_its_work_rolled_back[max_attempts_1\|max_attempts_2]` | pass (red on clean output only, in `e4776d7`, until D5) |
| 3 | `test_a_second_signal_during_the_graceful_wait[SIGINT\|SIGTERM]` | pass; behaviour as the brief expected (decision 5) |
| 4 | `test_a_sigkilled_job_stays_doing_and_the_next_start_only_prunes_its_worker` | pass |
| 5a | `test_sigint_while_startup_turns_the_cancel_into_another_error_is_still_130` | pass |
| 5b | `test_sigint_during_a_stalled_startup_connect_is_130[run_0..run_4]` | pass (decision 3) |
| 5c | scratch loop, below | 400 runs |
| 6 | `apps/workers/tests/test_worker_process.py::test_a_database_that_completes_the_handshake_then_never_answers_is_one_line_at_the_preflight_bound` | pass, pinned to the run (decision 1) |
| 7 | runbook section 4, README | done |
| 8 | `test_two_workers_on_one_job_run_it_once` | pass; sensitivity check red (below) |
| 9 | `test_two_workers_drain_twelve_jobs_and_each_runs_once` | pass |
| 10 | `test_a_failed_side_task_ends_the_worker_with_exit_one` | pass; worker rows after: 0 |
| 11 | `test_a_login_refused_after_start_fetches_nothing_and_exits_one` | pass; worker rows after: 1 |
| 12 | `test_a_lost_queue_connection_ends_the_worker_with_exit_one` (+ the terminated-backends test) | pass; worker rows after: 1 (decision 2) |
| 13 | `test_library_log_policy.py` (5 cases + install) | pass |
| 14 | `test_a_failing_job_logs_no_exception_text_and_no_arguments` | pass |
| 15 | `test_the_ready_hook_fires_once_on_the_start_action_through_call_soon`, `test_the_start_text_without_the_action_does_not_fire_it`; T034's idle-signal tests | pass |
| 16 | runbook "While running", table, fragments, references; ADR-016 sentence in the Outcome draft | done |
| 17 to 20 | below | see below |

**Mutations** (each applied, the named test run, reverted; the red line quoted)

| AC | Mutation | Red line |
|---|---|---|
| 1 | `install_signal_handlers=False` in `_serve` | SIGTERM `assert -15 == 0`; SIGINT `assert 130 == 0` |
| 2.1 | `shutdown_graceful_timeout=None` in `run_worker` | both cases `AssertionError: still running after 6 s: [...]` |
| 2.2 | `business_scope`'s scope commits on `BaseException` (`business.py`, reverted with `git checkout`) | both cases `AssertionError: assert ['1\|1\|t053'] == []` (the mark is present) |
| 5a | D2's `cancelling()` rule disabled | `assert 1 == 130`, 3 of 3 runs |
| 6 | `asyncio.timeout(PREFLIGHT_TIMEOUT_SECONDS)` replaced by `contextlib.nullcontext()` | `subprocess.TimeoutExpired: ... timed out after 16 seconds` |
| 8 (sensitivity) | the held job set back to `todo` through `admin_sql` before child B starts | `still running after 15 s`; B logged `Starting job t053.probe[1]` and `probe started` |
| 10 | side-task capture removed from `_WorkerRecords` | `assert 0 == 1` (exit 0, `worker stopped`) |
| 11 | `_QueueConnectionGuard.__call__` never refuses | `still running after 20 s`; the reconnected pool fetched and started the job (`Starting job t053.probe[1]`, `ended with status: Error`: the per-test login has no right on the marks table), so it was no longer `todo\|0` |
| 12 | `raise failure or self._run_failure(...)` (the raw exception) | `assert ('127.0.0.1:59190' in 'the worker failed (ConnectorException)')` |
| 13 | the `call_string` replacement skipped | case 4: `- Starting job t053.probe[7]` / `+ Starting job t053.probe[7](payload={'tag': 't053-payload-sentinel'}, business_id='b')` |
| 14 | `install_library_record_policy()` removed from `run_process` | `assert ('t053-error-sentinel' not in ...)`; the output held the error sentinel (traceback) and the payload sentinel (`Starting job t053.probe[1](payload={'tag': 't053-payload-sentinel'...`) |
| 15 | `action == "start_worker_x"` | T034 `test_one_signal_stops_an_idle_worker_with_exit_zero[SIGTERM\|SIGINT]`: `no 'worker started' line in 20 s`; unit: `assert [] == ['ready']` |

**5(c), the startup SIGINT loop** (scratch, outside the repo: the real entry
`python -m aibos_workers --drain` against a frozen `FreezableProxy`, counting exit codes):

```
before D2, SIGINT 1.0 s after the spawn:                         exit codes: {130: 100}
before D2, after the first proxy connection, then 1.0 s:        exit codes: {130: 100}
after D2,  SIGINT 1.0 s after the spawn:                         exit codes: {130: 100}
after D2,  after the first proxy connection, then 1.0 s:        exit codes: {130: 100}
```

The "before" loops showed no exit 1; 5(a) is the proof of D2. Where the cancellation became
another error: not found. By reading, psycopg 3.3.9 re-raises `CancelledError` from `connect`
(`_NO_TRACEBACK`) and from a cancelled query (`AsyncConnection.wait`, after its own cancel
attempt), and `asyncio.timeout` turns only its own expiry into `TimeoutError`; running showed 0
in 200. One other outcome was seen once, in a 3-run trial on a cold cache before the loops: the
child was still importing at 1.0 s (`KeyboardInterrupt` traceback inside `sqlalchemy/orm`, exit
-2). Imports take 0.5 to 0.8 s here (5 timings).

### Decisions and deviations from the brief

1. **Criterion 6 followed the run: the "8 s fallback" is about 13 s and two lines.** Against a
   server that completes the handshake and then answers nothing, the preflight's
   `asyncio.timeout` cancels the first query at 8 s; psycopg's `AsyncConnection.wait` then sends a
   cancel request, waits up to 5 s more for the server to end the query, logs
   `query not terminated after cancellation: closing connection` (WARNING, logger `psycopg`) and
   closes. Run: exit 1 after 13.41 s, that line, then ours. The test pins exactly that: not before
   `PREFLIGHT_TIMEOUT_SECONDS - 0.5`, a subprocess timeout of `8 + 5 + 3` s, and the two lines in
   order. The brief's "within `PREFLIGHT_TIMEOUT_SECONDS + 3`" and "one line" do not hold. I did not
   change `preflight` (not in the brief); a follow-up is proposed in the Outcome draft. The runbook
   row says what happens. Cost: about 14 s in `make test`, not 9.
2. **Criterion 12 followed the run: terminated backends are survived.** The brief read "the pool
   is not given a `check`". Procrastinate's `PsycopgConnector` passes
   `check=psycopg_pool.AsyncConnectionPool.check_connection`, and the listener reconnects. Run:
   after every backend of the login was terminated, nothing was logged for 20 s, and
   `pg_stat_activity` showed a new LISTEN backend at once and two new pool backends within 7 s.
   So `test_terminated_queue_connections_are_replaced_and_the_worker_keeps_running` pins that
   (the worker runs the next job, then stops with exit 0), and
   `test_a_lost_queue_connection_ends_the_worker_with_exit_one` makes the database go away
   instead: the child connects through the `proxy` fixture, and `proxy.stop()` closes every
   connection and refuses new ones. The line is `the worker stopped while running: its listener
   side task failed at 127.0.0.1:<port> (ConnectorException from OperationalError). Run make up,
   then start the worker again.` One worker row is left (asserted). The terminated-backends test grants the per-test
   login USAGE on the throwaway schema and INSERT/SELECT on the marks table, and revokes both in a
   `finally`.
3. **5(b): the SIGINT waits for the child's first proxy connection, then until 1.0 s after the
   spawn.** A bare 1.0 s can land while the child is still importing (seen once, above), which is
   Python's own traceback, not our code. The first connection to the proxy shows the child is in
   the preflight connect. The loop was run both ways.
4. **Signal points.** Criterion 2 sends SIGTERM on `probe started` as briefed and also asserts
   that `probe marked` was logged, so "the mark is absent" proves the rollback. Criterion 4 sends
   SIGKILL on `probe marked` instead of `probe started`, for the same reason (a kill before the
   insert would make "mark absent" trivially true).
5. **Criterion 3 matched the brief; no stop needed.** SIGINT twice: the wait lasted the bound,
   the job ended `aborted|1`, no worker row, exit 130 with `interrupted (SIGINT)` last, no
   `worker stopped`. SIGTERM twice: -15 within 1 s of the second signal, no `worker stopped`, the
   job `doing|0` with its worker id set, one worker row.
6. **`worker_id` is NULL after a clean stop.** Unregistering deletes the worker row and
   `ON DELETE SET NULL` clears the job's `worker_id`, so `job_state` reads `succeeded|1|null` after
   a clean stop and `...|set` only when the row is left.
7. **Part A's commit has three tests red on clean output only.** The hung-handler cases and the
   second-SIGINT case passed every behavioural assertion in `e4776d7`; their last assertion,
   `assert_clean_output`, failed on the library's `Job ... ended with status: Aborted` line, which
   carried the `CancelledError` traceback as `exc_info`. D5 strips it in `ebff3c9`. I moved that
   check to the end of those tests so a run shows the behaviour first. The commit message says so.
8. **D5 also cleans a call string in a record without the `job` extra.** The library's
   `Waiting for job to finish: worker: {call_string} ...` has no `job` extra, so step 3 as briefed
   would have left the payload in it (seen in the run). The policy remembers each call string it
   learns from a `job` extra (the `Starting job` record comes first), up to 256, and replaces it in
   every later record. Unit case 4 covers both.
9. **`Child.secrets_` is `field(repr=False)`.** The mutation runs printed `secrets_=['bcc1cd8fced...`
   (a throwaway login's random password, truncated) in pytest's assertion message. A tightening in
   this file.
10. **The runtime message.** `the worker stopped while running: <part> failed at <host:port>
    (<classes>). Run make up, then start the worker again.`, where `<part>` is
    `its <name> side task` or `its job queue connection`, and `<classes>` is `Outer` or
    `Outer from Cause`. A bypass refusal during the run wins over either (`UnsafeDatabaseRole`).
11. **Linter.** `# noqa: E501` on the criterion 6 test name, which is the brief's own name and
    longer than 88 characters. Two test constants were renamed from `SECRET` to `ERROR_SENTINEL`
    after gitleaks flagged `SECRET = "t053-..."` as a generic API key (a false positive).
12. **The probe** lives in the integration module and the child imports it
    (`from tests.integration import test_worker_process as probe`), so there is one copy. Its
    logger is `t053.probe`, so its records pass through the library policy too (no exception, no
    `job` extra: unchanged). The error text of `raise` mode comes from the child's environment
    (`T053_ERROR`), so it is in no job argument and the two sentinels of criterion 14 are
    independent.
13. **Shared stack incident, mine, cleaned.** One development run of the terminated-backends test
    (before the `finally` revoke) left the role `t034_f765659c`: the `logins` fixture could not drop
    it while it held a grant on the marks table. After the module dropped its schema I dropped the
    role by hand (`drop role t034_f765659c`; a `drop owned by` was refused for lack of privilege and
    did nothing). The final snapshot shows no `t034_` role. A manual `lint-imports` run also left
    `.import_linter_cache`, which `test_real_tree_keeps_every_contract` caught; I removed it.

### No flake, wall clock, shared database

Five runs in a row of the 20 new process tests (`-k "running_job_finishes or hung_handler or
second_signal or sigkilled or turns_the_cancel or stalled_startup_connect or two_workers or
failed_side_task or refused_after_start or terminated_queue or lost_queue or failing_job"`):

```
20 passed, 17 deselected in 39.84s
20 passed, 17 deselected in 38.54s
20 passed, 17 deselected in 38.12s
20 passed, 17 deselected in 39.25s
20 passed, 17 deselected in 40.57s
```

The whole file: `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_worker_process.py -rs`
gave `37 passed in 54.09s` (`real 54.87`). T034's file was 15 s (13 tests, its review), so T053
adds about 39 s (the brief expected about 75 s for both parts).

`REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration -rs`: `448 passed, 1 skipped`. The skip
is the existing `tests/integration/test_identity.py:125` (JWT_SECRET not in the environment), not
new and not a queue case. The unit layer runs in `make verify`'s test stage: `759 passed` (all
`testpaths`: `apps/api/tests`, `apps/workers/tests`, `packages/api-contracts/tests`). Criteria 6, 13 and 15 with
`DATABASE_URL` pointed at a closed port: `10 passed in 13.97s`.

**Shared database** (read as `postgres` with a read-only script in my scratchpad).
Before was taken at 17:02, before my first automated run; after at 17:52, after my last.

```
before (17:02)
roles t019l_/t019q_/t034_: none
schemas aibos_jobs_test_: none
aibos_api memberships: aibos_api<-postgres:truefalsefalse,aibos_queue<-aibos_api:falsefalsetrue,authenticated<-aibos_api:falsefalsetrue
role_table_grants aibos_api/aibos_queue: md5 2265718245893984fefacc3ee1eead4d, 16 rows
procrastinate jobs/workers/events: 4 0 12, max job id 477

after (17:52)
roles t019l_/t019q_/t034_: t019l_6e99356fc0,t019q_6e99356fc0
schemas aibos_jobs_test_: aibos_jobs_test_a48c38efdb084b76b01853f3dfca158d
aibos_api memberships: (identical)
role_table_grants aibos_api/aibos_queue: md5 2265718245893984fefacc3ee1eead4d, 16 rows (identical)
procrastinate jobs/workers/events: 4 0 12, max job id 477 (identical)
```

No `t034_` role is left, the `aibos_api` memberships and the grants md5 are identical, and the
real `procrastinate` counts did not change (I ran no `make worker`). One `t019l_`/`t019q_` pair and
one `aibos_jobs_test_` schema were present at 17:45 and still at 17:52, with no pytest process
running at 17:52. I did not drop them, because I cannot show they are mine:
- the schema holds no `t053_marks` table and no job, and it is one schema, while this file's
  `SchemaPool` installs eight at a time and my tests create the marks table in theirs;
- they appeared at the end of my full `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration`
  run (448 passed, no error in a teardown), while another worktree's pytest (`t031-sign-up`) and
  another session's scratch probe (`pytest tests/integration`) were also running.

The orchestrator should check whose they are before the merge window; they are throwaway names
(`drop schema ... cascade`, then `drop role t019l_6e99356fc0; drop role t019q_6e99356fc0;`).

### `make verify` output

Run after `ebff3c9` (the code of both parts; only this log changed since), Node 24, stack up:

```
$ make verify
== doctor ==            ok uv, python 3.12.14, node v24.22.3, pnpm, gitleaks, pre-commit, docker, supabase 3.4.0, hook
== lint ==              ruff check: All checks passed! / ruff format: 80 files already formatted / eslint / prettier: All matched files use Prettier code style!
== typecheck ==         mypy: Success: no issues found in 64 source files / tsc (ui, api-contracts, web): Done
== imports ==           Contracts: 16 kept, 0 broken.
== test ==              759 passed, 1 warning in 77.28s; api-contracts 5 passed; ui 12 passed; web 501 passed
== secrets ==           106 commits scanned ... no leaks found
== integration ==       448 passed, 1 skipped, 1 warning in 130.27s
== tenant-isolation ==  107 passed, 1 warning in 19.13s
== contract-check ==    contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==        SKIP LLM replay - not implemented yet, delivered by T104
== build ==             next build: Compiled successfully
RESULT: pass
```

The `SKIP` for LLM replay is not a pass. The integration skip is `test_identity.py:125`
(JWT_SECRET), present before this task.

### Not done / open questions

- ~~`preflight` against a silent server takes about 13 s and prints psycopg's warning (decision 1)~~:
  fixed in the fix pass (below); AC 6 now holds as written.
- ADR-016's sentence (O3) is in the Outcome draft for the orchestrator; `docs/decisions` was not
  edited.
- The second SIGTERM and the startup SIGTERM are unchanged and documented (O6, O8). Stalled-job
  recovery is not built (O5).

### Fix pass

After the one review round, on the branch with `origin/main` merged by the orchestrator
(`bd9b477`). Code in `ae9a39e`; this log in the next commit. Per finding (the orchestrator's
table, "Fix pass — orchestrator's decisions and status"):

| Finding | What changed | Test, and the mutation that turns it red |
|---|---|---|
| Code 1 | `LibraryRecordPolicy.filter` learns and replaces call strings (longest first) **before** exception texts; a `str`/`repr` under 6 characters (`_SHORTEST_TEXT_REPLACED`) is not replaced | `test_an_exception_whose_text_is_a_job_argument_does_not_break_the_call_string`: exceptions first again gives `+ Job crawl[5](payload={'url': 'ValueError', 'note': 't053-payload-sentinel'}) ended ...`. `test_a_short_exception_text_leaves_ids_and_numbers_alone`: threshold 1 gives `+ Job crawl[KeyErrorKeyError] ended with status: Error, lasted 0.00KeyError s` |
| Code 2, QA 6 | `preflight` runs its check as a task (`_within`); at the bound it shuts the connection's socket on a duplicated descriptor (`_hang_up`), waits up to 1 s for the check to end, then cancels it if needed. Still connecting at the bound: cancelled (no query in flight). A Ctrl-C does the same, then re-raises. No cancel request is ever sent | The criterion 6 test, now parametrized `cancel_closes`/`cancel_stalls`: `PREFLIGHT - 0.5 <= elapsed < PREFLIGHT + 3`, exactly one line, 0 cancel requests, subprocess timeout 23 s. Without `_hang_up`: `AssertionError: 14.38... assert 14.38 < (8 + 3)` and `19.36... assert 19.36 < (8 + 3)` |
| Code 3 | Runbook "Startup and run lines" intro (our line is the last line; library lines come first while running), the "could not be checked" row (one line at 8 s), `worker.py` docstring, references (ready hook keyed on `action`; silent-server facts before and after the fix). Runbook l.120's "up to 8 s for the preflight" is now true and stays | docs |
| Code 4, QA 1 | Criterion 12 asserts the exact line `... its listener side task failed at 127.0.0.1:<port> (ConnectorException from OperationalError). Run make up, then start the worker again.` New no-Docker unit tests of `run_worker` (`apps/workers/tests/test_worker_process.py`, `open_queue` fixture, `App.run_worker_async` replaced): a raised `ConnectorException` from `OperationalError(SENTINEL)` (the "its job queue connection" branch), a side task then a normal return, both exact lines, no sentinel in `str`/`repr`, no `__cause__`/`__context__` | `(error)` replaced by `()`: unit `- ... (ConnectorException from OperationalError). Run make up ...` / `+ ... (). Run make up ...`, and the integration test the same. `_class_names` printing the cause's text: unit red on the exact line |
| Code 5, QA 7 | The terminated-backends test asserts one new LISTEN pid that is not the old one | Not mutated: making the listener not reconnect means patching Procrastinate inside the child; the assertion reads `pg_stat_activity` directly |
| Code 6, S3 | `_carried_exceptions` takes `record.msg` when it is an exception (and the message becomes the class name), walks list/tuple/set/frozenset/dict arguments (keys and values, depth 4) and `BaseExceptionGroup.exceptions`, plus causes and contexts as before | `test_an_exception_as_the_message_itself_becomes_its_class_name` (`+ postgresql://u:t053-exception-sentinel@h/db` without the `msg` handling); `test_an_exception_inside_a_container_argument_becomes_its_class_name` (`+ errors: [RuntimeError('postgresql://u:t053-...')]` without the walk); `test_an_exception_group_member_text_becomes_its_class_name` (sentinel in the line without the group walk). Not covered, stated in the class docstring: a text a library cut or rewrote, asyncio's `Exception in callback` argument reprs |
| Code 7, S1 | `_run_until_refused`: the library's run is a task of its own beside a wait on `guard.refused`. On a refusal the run is cancelled, which `Worker.run` answers with its graceful stop (the running job waited for up to the bound, then cancelled; the worker unregisters). `run_worker` raises `UnsafeDatabaseRole` whenever `guard.refusal` is set, however the run ended. A cancel from outside is passed to the run, which finishes its graceful stop, then re-raised (criterion 3 unchanged: 5 runs green) | `test_a_refusal_during_a_run_that_returns_normally_is_still_the_refusal` (without the check: `isinstance(None, UnsafeDatabaseRole)` false). `test_a_refusal_while_running_stops_the_library_run_gracefully` (without the wait: `isinstance(TimeoutError(), UnsafeDatabaseRole)` false, the run never stopped). `test_a_cancel_from_outside_reaches_the_library_run_and_is_not_mapped` (cancel not passed on: `assert [] == ['graceful stop', 'stopped']`). The stop is clean: it is the library's own documented cancel path, so no residual beyond the one in the S2 row |
| Code 8 | The runtime row says every exception out of the library gets that line, so read the class name; a non-connection class is a bug | docs |
| S2 | Runbook "Residual: connections opened before the change": the queue pool runs as `aibos_queue`; the business scope's connections run as the login, so an open one bypasses RLS from the change until it ends (no tenant right today, ADR-017 Decision 3). Outcome draft: the job-principal requirement for T047 | docs |
| S4 | `aibos_*` records lose `exc_info`, `exc_text`, `stack_info` too (class name in `fields.error`); their messages are unchanged | `test_our_own_records_keep_their_message_and_lose_the_traceback` (replaces `test_our_own_records_pass_unchanged`): without it, `KeyError: 'error'` |
| S5 | `run_process` calls `logging.captureWarnings(True)` before installing the policy | `test_a_python_warning_is_a_json_log_line_not_stderr_text`: without it, `ValueError: not enough values to unpack (expected 1, got 0)` (the warning went to stderr). The policy does not rewrite a warning's own text (it is a string, not an exception) |
| S6 | No change; the references say psycopg pins its own logger at WARNING, so its DEBUG libpq text is never printed | docs |
| QA 2 | `test_a_cause_text_in_the_message_becomes_its_class_name`, `test_mapping_arguments_lose_their_exception_text` | No cause walk: `+ failed: RuntimeError (login t034_x t053-exception-sentinel)`. Mapping args untouched: `+ err postgresql://u:t053-exception-sentinel@h/db at here` |
| QA 3 | `test_sigterm_during_startup_keeps_the_default_disposition` (the swallow child, SIGTERM on its marker, -15, the marker the last line) | `signal.signal(SIGTERM, signal.default_int_handler)` in `run_process`: `assert 130 == -<Signals.SIGTERM: 15>` |
| QA 4 | The grants of the terminated-backends test are inside its `try`, so the revoke in `finally` runs whatever fails | — |
| QA 5 | `Lines` saves and restores the logger's handlers, `propagate` and level | — |
| QA 8 | Criterion 1 runs with a 4 s bound (1 s job); criterion 2 sends SIGTERM on `probe marked` | — |
| QA 9 | Criterion 8 asserts child B logged `worker started` | — |

Found in this pass, not in the review: `install_library_record_policy` put the filter on **every**
root handler. Under pytest those include its capture handlers, which live for the session, and
the policy changes the record itself, so after a worker unit test two API tests that read
`exception` from a log line failed (`test_logs_every_record_is_one_json_object`,
`test_error_unexpected_exception_is_a_500_without_internals`: `KeyError: 'exception'`). That was
latent since Part B (it bit once S4 touched `aibos_` records). The policy now goes only on our
JSON handler (`_aibos_json`); `test_the_policy_goes_once_on_our_json_handler_and_on_no_other`
covers it (installing on every handler again: `assert not [<...LibraryRecordPolicy object ...>]`).
In the worker process our handler is the only one, so nothing changes there.

**Runs after the fix pass**

- `uv run pytest apps/workers/tests apps/api/tests`: `744 passed, 1 warning in 67.65s`. The two
  criterion 6 cases now take about 8.4 s each instead of 13.4 s for one.
- `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_worker_process.py`, five runs in a
  row:

```
38 passed in 48.63s
38 passed in 49.88s
38 passed in 48.71s
38 passed in 48.61s
38 passed in 48.67s
```

- `make verify`:

```
$ make verify
== doctor ==            ok
== lint ==              ruff check: All checks passed! / ruff format: 84 files already formatted / eslint / prettier
== typecheck ==         mypy: Success: no issues found in 64 source files / tsc: Done
== imports ==           Contracts: 17 kept, 0 broken.
== test ==              785 passed, 1 warning in 74.57s; api-contracts 5; ui 12; web 699
== secrets-guard ==     secrets-guard: pass
== secrets ==           no leaks found
== integration ==       561 passed, 1 skipped, 1 warning in 119.61s
== tenant-isolation ==  109 passed, 1 warning in 19.65s
== contract-check ==    contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==        SKIP LLM replay - not implemented yet, delivered by T104
== build ==             next build ok
RESULT: pass
```

  The LLM-replay SKIP is not a pass. The one integration skip is
  `tests/integration/test_identity.py:125` (JWT_SECRET not in the environment), the same as before
  the fix pass; `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration -rs` gave the same
  `561 passed, 1 skipped`.

---

## Review — written by the review panel (one round)

One heading per panel agent, each with its own table and verdict. The orchestrator fills Status
after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

Reviewed `git diff 0697734...49834f7` against the brief (incl. Process rules, O1 no split), overview §6 and CLAUDE.md. Ran `uv run pytest apps/workers/tests apps/api/tests` (718 passed, 64.6 s; the AC 6 test took 13.41 s) and two scratch scripts against the policy and a fake server (no stack). No integration run: the coordinator paused shared-stack runs.

| # | Severity | Where | What is wrong | How to see it fail |
|---|---|---|---|---|
| 1 | major | `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` `LibraryRecordPolicy.filter` (about lines 687-707) | Exception texts are replaced **before** call strings. When an exception's `str`/`repr` is a substring of the job's call string, the call string is changed first, the `_calls` replacement no longer matches, and the rest of the payload is printed. This hits the `Job ... ended with status: Error` line, the record D5 exists for. Realistic shapes: `raise ValueError(payload.url)`, `KeyError(payload.service)` (`str` is `'value'`, exactly as `call_string`'s `!r` prints it), or any short text. Short texts also mangle job ids and durations. AC 13/14 do not catch it because their two sentinels are independent. | Job `crawl[5]`, payload `{'url': 'https://shop.example/x', 'note': 'CUSTOMER-SECRET'}`, `exc_info=ValueError('https://shop.example/x')`, gives `Job crawl[5](payload={'url': 'ValueError', 'note': 'CUSTOMER-SECRET'}) ended ...`. Job 11 with `KeyError(1)` and note `SECRET-2` gives `Job crawl[KeyErrorKeyError](payload={'note': 'SECRET-2'}) ... lasted 0.00KeyError s`. Fix: replace learned and current call strings first, then exception texts, and skip (or token-bound) very short texts. Add a unit case where the exception text is a payload value. |
| 2 | major | AC 6; `apps/workers/tests/test_worker_process.py` (silent-server test); build-log deviation 1 | AC 6 is not met as written: "within `PREFLIGHT_TIMEOUT_SECONDS + 3`" and "one line". The run gives 13.4 s and two lines. The 13 s figure (test docstring, runbook row, Outcome row 2) is also only the best case. When the cancel request also stalls (a frozen network, the runbook's "stalled" case), psycopg waits 5 s for `_try_cancel` and then 5 s more, so it takes **18.4 s and three lines**. Judgement: deferring it is acceptable only if the orchestrator formally amends AC 6 and the numbers are corrected to "about 13 to 18 s, one or two psycopg WARNING lines first". Otherwise fix it here: the adapter is in scope, and closing the connection at the deadline instead of cancelling inside `AsyncConnection.wait` is about 10 lines. | Scratch copy of `SilentPostgres` whose CancelRequest connection reads and never closes, `python -m aibos_workers --drain`: `rc 1 elapsed 18.41`, lines: psycopg WARNING `query cancellation failed: CancellationTimeout`, psycopg WARNING `query not terminated after cancellation: closing connection`, then ours. |
| 3 | minor | `docs/runbooks/job-queue.md:120`, `:153`; `apps/workers/src/aibos_workers/worker.py:11`; `docs/references/job-queue.md:29` | Docs disagree with the code and the runs. (a) Runbook l.120 still says "up to 8 s for the preflight", while its own table row says about 13 s (really 13 to 18 s, #2). (b) Runbook l.153 and the worker.py docstring say "Every failure is one JSON line at ERROR". A silent server prints one or two psycopg WARNINGs first, and a runtime failure prints the library's ERROR lines (`Side task ... failed`, `... error: ...`) before ours. "While running" says it correctly ("one line of ours ... as its last line"). (c) The references T034 bullet still says "`worker started` from the `Starting worker` record". It now keys on `action`. | Read the lines. Compare with the AC 6 test's expected two lines and the AC 10 test's `Side task listener failed ...` line. |
| 4 | minor | `tests/integration/test_worker_process.py` `test_a_lost_queue_connection_ends_the_worker_with_exit_one` | AC 12 requires the last line to name "the class name". The test checks only `127.0.0.1:<port>` and "start the worker again". | Mutation: in `_run_failure`, print `()` instead of `({error})`. The test stays green. |
| 5 | minor | `tests/integration/test_worker_process.py` `test_terminated_queue_connections_are_replaced_and_the_worker_keeps_running` | The loop that waits for the listener's new LISTEN backend has no assertion after it. The claim it pins in the runbook ("While running", bullet 2) and in the references ("the listener reconnects") is unproven: the 5 s fetch poll runs the job even if the listener never came back. | Make the listener not reconnect (for example, have `listen_notify` return after the first `OperationalError`). The loop times out silently after 10 s, the job is still fetched by polling, and the test passes. Add `assert new and new != old`. |
| 6 | minor | `procrastinate_adapter.py` `_carried_exceptions` / `_without_exceptions` | The "generic rule" (brief, Risks) misses three shapes: an exception passed as the message itself (`logger.error(exc)`, where `record.msg` is the exception and `args` is empty), an exception inside a container argument, and the members of an `ExceptionGroup`. No logger in the pinned procrastinate, psycopg or psycopg_pool does these today (grep), so the risk is from a future library version or asyncio. | `logging.getLogger("x").error(RuntimeError("postgresql://u:PW@h/db"))` prints the URL. `warning("errors: %s", ([RuntimeError("S")],))` prints `S`. `error("%s / %s", eg, eg.exceptions[0].args[0])` prints the member's text. |
| 7 | note | `procrastinate_adapter.py` `run_worker` / `_run_failure` | A guard refusal during a run that then ends with a clean stop is never reported. Example: the pool's background refill is refused and no side task fails, then SIGTERM. The result is exit 0 and `worker stopped`; the refusal shows only as psycopg.pool WARNINGs `error connecting in 'pool-1': UnsafeDatabaseRole`. This follows the brief's D4, which covers only failure exits. Consider raising when `self._guard.refusal` is set even after a normal return. | Reasoned, not run. |
| 8 | note | `_run_failure`; runbook table | Every `Exception` out of `run_worker_async` is labelled `its job queue connection failed ... Run make up`, including a library bug such as a `TypeError`. The runbook routes bugs to the `the worker failed (<ClassName>)` row. This is per brief D4, and the class name is in the line, but the table could say "read the class name". | Reasoned. |

Checked, with no finding:
- **D2 is correct and cannot mask a real failure.** Python 3.12 `asyncio.timeout.__aexit__` calls `uncancel()` on expiry whatever exception is leaving. `TaskGroup` uncancels its parent. procrastinate and psycopg_pool never cancel the main task: `Worker.run_task` is stored but never cancelled, and `raise_if_cancelling` only reads it. The first SIGINT after `worker started` goes to procrastinate's `add_signal_handler`, not to the Runner. The only effect is that a genuine error arriving while a Ctrl-C is pending exits 130, which is the intent.
- **D4.** A guard refusal takes precedence. Messages hold class names only. The error is raised after the `except` block, so `__context__` is None, and `run_process` logs `str(error)` without `exc_info`. `except Exception` never catches `CancelledError` or `KeyboardInterrupt`. `worker stopped` is skipped on failure.
- **`_WorkerRecords`.** It is a logger filter, so it sees `exc_info` before the handler policy strips it. `LogLevel` tops out at ERROR, so the `side_task_failed` record is always created. The logger name matches the library's default `WORKER_NAME`.
- **D5 cache (deviation 5).** 256 entries with concurrency 1 is bounded and sufficient. The ordering bug (#1) is separate.
- **Deviation 2 is acceptable.** The brief's premise (no pool `check`) was wrong. The proxy-stop test is the right way to lose the database, and the survivor test pins the real behaviour (but see #5).
- **Seam and guards.** The `handlers=` seam adds no CLI flag (`--handlers` is already in the no-flag test). `EXEMPT` is `{"worker.py"}`. `open_business_scope` appears only in worker.py. `__main__.py`, `test_handler_imports.py` and `test_entrypoint.py` are unchanged.
- **Scope.** The diff stays inside "Files likely touched": no dependency, migration, conftest, `core/db.py`, `logs.py`, `business.py` or Makefile change. ADR-016 is left to the Outcome draft (O3).
- **Test waits and cleanup.** Waits are line or deadline conditions. The only sleeps are the named 0.5 s and 1.0 s delays and bounded polls. `terminate` is filtered by the `t034_` login name. Grants on the marks table are revoked in `finally`. Children are killed by the `spawn` fixture.
- **Invariants.** No breach of overview §6 found.

Verdict: changes needed. #1 is a payload leak in the record D5 targets. #2 is an unmet AC 6 that needs either a fix or a formal amendment with correct numbers.

### QA — `qa-reviewer`

Reviewed commit 49834f7 (diff 0697734...49834f7). What I ran: `uv run pytest apps/workers/tests -q --durations=5` gave `131 passed in 18.34s`, with criterion 6 at `13.41s call`. Two policy mutations, applied and reverted (tree clean): removing the cause/context walk in `_carried_exceptions`, and making `_without_exceptions` return dict args unchanged. With both in place, `test_library_log_policy.py` still gave `9 passed`.

Not run, because of the coordinator's migration-window hold on the shared stack: `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_worker_process.py`, any integration mutation, and a fresh criterion-19 catalog snapshot. My judgments on criteria 1–5, 8–12 and 14 come from reading the tests, the adapter and Procrastinate 3.12, plus the Build log's quoted runs.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | major | `tests/integration/test_worker_process.py:1278-1279`; `procrastinate_adapter.py:521-537, 618-626` | Criterion 12 says the last line names "the class name". The test checks only `127.0.0.1:<port>` and "start the worker again". No test checks the `(<Outer> from <Cause>)` part. The "its job queue connection" branch of `_run_failure` is never reached: in the proxy-stop run the listener side task wins. That is the runbook's "when a fetch failed" row (runbook line 168). It has only the fragment grep in `apps/workers/tests/test_worker_process.py:434`. D4's promise "the message never holds the exception's text" has no test that would go red. | Change `_class_names` to `name += f" from {error.__cause__}"`, or the branch to `part, error = ..., repr(failure)`. Every test stays green. The ERROR line from `aibos_workers.worker` is not touched by `LibraryRecordPolicy` (`aibos_` prefix). libpq's refused-connection text has no URL or password, so `assert_clean_output` passes too. Fix: assert the exact message in criterion 12 (`... (ConnectorException from OperationalError). Run make up, then start the worker again.`). Add a no-Docker unit test of `run_worker`: monkeypatch `App.run_worker_async` to raise `ConnectorException` from `OperationalError(SENTINEL)`, then check the message, the class names and that the sentinel is absent, with and without a recorded side task. | |
| 2 | minor | `apps/workers/tests/test_library_log_policy.py` (cases 1-5); `procrastinate_adapter.py:737` (cause walk), `:742-748` (dict args) | Two branches of the policy are untested. (a) Walking `__cause__`/`__context__`: the message holds `str(cause)` while only the outer exception is carried. (b) Mapping-style args. I applied both mutations: still `9 passed`. | Input that would slip through: `logger.error("failed: %s", outer)` where `outer.__cause__` is `OperationalError("...t034_x...")` and the message embeds `str(outer.__cause__)`. Or `logger.warning("err %(e)s", {"e": exc})`. Add one case for each. | |
| 3 | minor | `worker.py` docstring, runbook section 4 "A signal during startup" | "SIGTERM during startup gives -15" (D3, criterion 7) is stated in the runbook and the module docstring, but no test pins it. 5(a)'s swallow child makes it cheap: a SIGTERM variant expecting `returncode == -signal.SIGTERM`. | Add an `except SIGTERM` handler to `_serve` that exits 0 or 1. No test goes red, and the runbook would then be wrong. | |
| 4 | minor | `tests/integration/test_worker_process.py:1220-1245` | Leak path for the per-test login. The schema and table grants run before `try:`. If the revoke in `finally` fails (for example an `admin_sql` docker-exec error), `logins` cannot drop the role, and nothing retries after the schema drop. That is decision 13's incident again. The fixture reports it with `assert not failed`, but the `t034_` role stays in the cluster. | Make the revoke raise once (or kill the run between the grant and `try:`). `t034_<hex>` is left in `pg_roles`. Put the grants inside `try:`, or have `logins` revoke on the test schema before `drop role`. | |
| 5 | minor | `apps/workers/tests/test_library_log_policy.py:39, 47-49` | `Lines` sets the shared library loggers (`procrastinate.worker`, `procrastinate.worker.worker`, `psycopg.pool`) to DEBUG and `close()` never restores the level. That state leaks into later tests in the same `make test` process (`apps/api/tests` shares it). | A later test that checks the exact record list from those loggers through `caplog` sees extra DEBUG records, depending on test order. Save the old level in `Lines` and restore it in `close()`. | |
| 6 | minor | `apps/workers/tests/test_worker_process.py:212-249` (criterion 6) | The test takes 13.41 s against a subprocess timeout of `8 + 5 + 3 = 16` s, about 2.6 s of headroom for interpreter start and imports on a loaded laptop or runner. It also adds about 14 s to the unit stage (the brief said 9 s; deviation 1, accepted). The elapsed time has no explicit upper bound, so a TimeoutExpired is the only signal. | Under load (a parallel `make verify` in another worktree), import plus 13.4 s can get near 16 s and fail with `TimeoutExpired`, which reads like the "no `asyncio.timeout`" mutation. Assert `elapsed < 8 + 5 + 1.5` explicitly, with a larger subprocess timeout, so the two failures read differently. | |
| 7 | minor | `tests/integration/test_worker_process.py:1232-1236` | The terminated-backends test waits up to 10 s for a new LISTEN backend, then carries on without checking that one appeared. Its docstring's claim "the listener reconnects by itself" is never asserted, only implied by exit 0. | Assert that after the loop `backends_of(..., listen_only=True)` is one pid that is not in `old`. | |
| 8 | minor | `tests/integration/test_worker_process.py:866-880` (criterion 2), `:822-828` (criterion 1) | Flake margins on a shared stack. Criterion 2 signals on `probe started` with a 1 s bound and then requires `probe marked`. If the insert takes longer than 1 s it fails (correctly, but as a flake). Criterion 1's 1 s job runs against a 2 s bound. Criterion 4 already signals on `probe marked`. | Under heavy load on the stack, criterion 2 fails at `probe_job_ids(child, "probe marked") == [job]`. Signal criterion 2 on `probe marked` (the brief's intent is unchanged: the job is running). | |
| 9 | note | `tests/integration/test_worker_process.py:1044-1046` (criterion 8) | Child B is not checked to have logged `worker started`, so "B exits 0 and ran nothing" does not show that B was a working worker on that schema. The Build log's sensitivity run (B ran the job once it was set back to `todo`) covers this. | — | |
| 10 | note | `tests/integration/test_worker_process.py:999-1023` (criterion 5b) | 5(b) cannot go red if D2 regresses: the before-D2 loop gave 130 in 200 of 200 runs. It pins the library and asyncio path. 5(a) is the D2 proof, and its mutation went red in 3 of 3 runs. The brief anticipated this. | — | |
| 11 | note | criterion 19, Build log "Shared database" | The after-snapshot is not clean (`t019l_6e99356fc0`/`t019q_6e99356fc0` and one `aibos_jobs_test_` schema). The tests in this diff cannot leave that shape. This file's `SchemaPool` makes schemas in batches of 8 and drops them all at module end (after the schemas, `drop_queue_roles`). The per-test objects are `t034_` logins and `t053_marks` inside pool schemas. A lone schema plus a pair matches the single-schema module seams (`install_queue_schema` in `test_queue_schema.py:140` and `test_queue_role_guard.py:121`) when a run's teardown is skipped. Criterion 19 is still literally unmet: the verifier must take a fresh snapshot. Also, pre-existing from T034: if pytest itself is SIGKILLed, the `spawn` teardown does not run, and serve-mode children keep running on the `t019l_` login (no process group or parent-death watch). | — | |

Also checked, and sound:
- Criterion 1: the signal goes on a line, then `todo|0` and the `[first]` probe ids. Its mutation is plausible.
- Criterion 2: `probe marked` is asserted before the checks, so "mark absent" means a rollback. The bound is asserted in both directions. Both mutations are plausible.
- Criterion 3: the 0.5 s sleep is the delay the criterion names. SIGINT twice checks `>= bound` and exit 130. SIGTERM twice checks -15 within 1 s, `doing|0|set` and one worker row.
- Criterion 4: killed on `probe marked`, with the heartbeat aged only in the throwaway schema.
- Criterion 5(a): deterministic.
- Criteria 8 and 9: double runs are caught through the database marks (count, distinct, attempt 1), not through logs. Both children take part before the gate opens, so the test is deterministic.
- Criteria 10 and 11: `terminate` and `backends_of` assert the `t034_` prefix and filter on both `usename` and pid. The LISTEN lookup requires exactly one backend. The job is enqueued after the terminate.
- Criterion 12's proxy-stop design is sound: `FreezableProxy.stop()` closes both sides, and a connection accepted late exits its pump.
- Criteria 14 and 15: two independent sentinels. The unit tests check `call_soon` (no call before `sleep(0)`) and the fire-once rule.
- Waits are conditions (`wait_for_line`, bounded `finish`, bounded catalog polls). The only bare sleeps are the delays the criteria name.
- The new unit file is collected by `make test` (`testpaths`).
- No real provider or model call. Children log in as throwaway logins, never as a superuser.
- Criterion 18's five runs cover all 20 new tests (100 executions, all green).

Verdict: changes needed. 1 major (criterion 12 / D4: the class name and the "its job queue connection" branch are unasserted, and an exception-text leak into the worker's ERROR line would pass), 7 minor, 3 notes.

### Security — `security-reviewer` (commit 49834f7, diff 0697734...49834f7)

| # | Severity | Where | What is wrong | How to see it fail |
|---|---|---|---|---|
| S1 | minor | `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py:514` (and `_QueueConnectionGuard.refused`, which nothing awaits during a run) | A refusal is read only when the run also failed (`failure` or `side_task`). A refusal recorded during a run that then returns normally is dropped: the process logs `worker stopped` and exits 0, with no bypass line. That happens when a drain finishes on the older connections, or on a graceful SIGTERM after a refused background refill or grow. While running, nothing acts on `guard.refused`, so the worker keeps fetching and running jobs on the connections opened before the change. The runbook's "stops the worker at its next new connection" (`docs/runbooks/job-queue.md:141`) holds only when the worker itself waits on that connection. No job runs on the refused connection: the guard holds. The handler engine's own refusal (`db.refuse_bypass_role`) fails the job, not the worker, so jobs are used up and failed while the worker runs on. | `/private/tmp/claude-501/-Users-giladmeidan-ai-recepcionist--claude-worktrees-t053-worker-shutdown-ee7824/35b7219b-a077-4846-967a-b35c48a2bdfd/scratchpad/probe_swallow.py` (no database): an open adapter whose guard has `refusal` set, and `App.run_worker_async` returning normally. `run_worker` returns with no error, so `_serve` would log `worker stopped` and exit 0. Fix: after a normal return, raise `db.UnsafeDatabaseRole(self._guard.refusal)` if it is set. Also wait on `guard.refused` next to the run and call the worker's stop when it fires. |
| S2 | minor | `tasks/T053-worker-shutdown.md:646-648`, `docs/runbooks/job-queue.md:144-145` | The stated residual is wrong for the handler engine. "They run as `aibos_queue` … and a handler's own engine refuses the login at connect" covers the queue pool only. The business scope's pooled connections run as the login itself (`core/jobs/business.py:18`, "The role is not changed"). Postgres checks BYPASSRLS on `current_user` at each query, so after `alter role … bypassrls` those already-open connections bypass RLS until they end. Through S1 the worker keeps handing them to handlers. No tenant rows are reachable today: `aibos_api` holds no privilege on tenant tables itself (`authenticated` is granted `inherit false`, ADR-017 D3). So this is a wrong statement, not an exploit, but it becomes one if a job principal is ever added without `SET ROLE`. | Not run: the shared-stack hold. From the code: `open_business_scope` uses `db.create_engine` (`pool_pre_ping`, check only on `connect`), and `business_scope` checks only `current_user = session_user`, not bypass. Fix: state the residual for both engines. Record in ADR-017 D8's follow-up that a job principal must run as a role switched to per transaction, so the login's attributes never apply. S1's prompt stop narrows the window. |
| S3 | note | `procrastinate_adapter.py:690` (`_carried_exceptions`, `_without_exceptions`) | Blind spots of the policy, proved but with no call site in the pinned Procrastinate 3.12, psycopg or psycopg_pool. Text passes when: the exception is `record.msg`; it sits inside a container argument (a list or tuple, `ExceptionGroup.exceptions`); its text is truncated or a substring; or it is asyncio's `Exception in callback`, which prints the callback's argument reprs. | `/private/tmp/claude-501/-Users-giladmeidan-ai-recepcionist--claude-worktrees-t053-worker-shutdown-ee7824/35b7219b-a077-4846-967a-b35c48a2bdfd/scratchpad/probe_policy.py`, cases 2, 3, 4, 5 and 7: the secret text appears in the JSON `message`. Fix direction: treat `record.msg` as an argument and walk containers. Or, more robust: for a non-`aibos_` record that carries any exception, keep only the message up to the first `%`/`{` placeholder, plus the class name. |
| S4 | note | `procrastinate_adapter.py:688` | `aibos_*` records pass unchanged, `exc_info` included: the full exception text and traceback are printed (probe case 9). Only convention backs "they hold fixed text or a class name already". No worker-reachable `aibos_` record uses `exc_info` today (grep: only `aibos_api.errors` in the API middleware). The Phase 1 crawl and extract handlers will log under `aibos_api.modules.*` with crawled text in their exceptions. | Probe case 9. Fix: in the worker process, also drop `exc_info` and `stack_info` from `aibos_` records (class name into `fields`). Or add a guard test that forbids `exc_info=` and `.exception(` in modules a handler can reach. |
| S5 | note | `apps/workers/src/aibos_workers/worker.py:167` | Python warnings go to stderr through `warnings.showwarning`, not through logging, so the policy never sees them (probe case 8). No current warning carries a secret. psycopg's `ResourceWarning`, which holds the connection repr, is ignored by the default filters. The tests' `stderr == []` would catch a new one on the paths they exercise. | Probe case 8. Fix: `logging.captureWarnings(True)` before `install_library_record_policy()`, so warnings become `py.warnings` records under the policy. |
| S6 | note | psycopg_pool `pool_async.py:603/613/810/883/897` | `psycopg.pool` WARNING lines (`discarding broken connection: %s`, `rolling back returned connection: %s`) print the connection repr: host, port, login and database, never the password. The login name already appears in our own refusal text, so this is not a secret here. psycopg's DEBUG `connection failed: %s: %s` passes libpq text as a `str` argument, not an exception, so it would pass the policy. It cannot be reached because psycopg pins its logger at WARNING (`psycopg/__init__.py:37`). That depends on psycopg behaviour, not on our code. | Read in the venv. If D5 is meant to cover libpq text in general, also strip text from `psycopg` records at DEBUG, or pin `psycopg` at WARNING in `configure_logging` ourselves. |

What I checked and found sound:
- **(a) Runtime refusal.** `_QueueConnectionGuard` runs on every new physical connection, the LISTEN one included. It checks the login before `SET ROLE`, then closes the connection and raises, so a refused connection is never handed out. `_run_failure` gives the refusal precedence over any later failure. Its error is raised outside the `except`, so nothing is chained. Criterion 11's proof is sound: the job stays `todo|0` and the last line is the refusal text. The new "terminated backends are survived" test shows that the refusal, not the terminate, is what stops the worker. Already-open queue connections run as `aibos_queue`, which cannot bypass RLS. Our SQL never resets the role. The handler engine is the exception (S2).
- **(b) Records.** The policy sits on the root handler, so it sees records propagated from every library logger. No library logger has its own handler, so `logging.lastResort` is never used. It is installed right after the second `configure_logging`, and no library record is emitted before that. Nothing calls `configure_logging` again in the worker. asyncio's `Task exception was never retrieved` loses the exception repr inside the task repr (probe case 6). `exc_info`, `exc_text` and `stack_info` are dropped, so `JsonFormatter` prints no traceback. Procrastinate's `exception=str(exc)` extra and its `job` extra (with the payload) are never printed, because the formatter prints only `fields`. The call string is learned from the `job` extra before replacement. `Waiting for job to finish` (no `job` extra) logs at the same level as `Starting job`, so the call string is always learned first. `handleError` would print the already frozen message. `_WorkerRecords` reads only class names and a side-task name checked against a regex.
- **(c) D4 text.** `_where()` gives only host and port from the connect arguments. `_class_names` gives class names only. The side-task name must match `[a-z_]{1,40}` or becomes `unnamed`. No URL, password or exception text.
- **(d) Tests.** `backends_of` and `terminate` assert the `t034_` prefix. They filter by `usename = '<login>'` and by pid (int-cast). `alter role … bypassrls` runs only on `queue_login` logins. The `logins` fixture drops every role in `finally`, logins first, and fails loudly on a leftover. The one table grant (marks, test 13) is revoked in `finally`. All grants go to `t034_`, `t019l_` or `t019q_` throwaway roles; none goes to `aibos_api`, `aibos_queue` or any other real role. `Child.secrets_` has `repr=False`. `assert_clean_output` checks for the password, `postgresql://` and `Traceback` in stdout and stderr. The children get the URL only through their environment, never in argv. `pytest` has no `--showlocals` in `addopts`.
- `uv run pytest apps/workers/tests`: 131 passed.
- **Not run because of the shared-stack hold:** every integration test in `tests/integration/test_worker_process.py`, including the criterion 10, 11 and 12 tests and the failing-job log test, and a live check of S2 (an already-open business-scope connection after `alter role … bypassrls`). No shared-stack run of mine was in progress when the hold started.

Counts: blocker 0, major 0, minor 2, note 4.

Verdict: ready. No blocker or major. S1 and S2 are worth fixing in this PR: S1 is a two-line check plus an awaited event, S2 is wording.

### Fix pass — orchestrator's decisions and status

One fix pass by the same builder, on the branch after the merge of `origin/main` (bd9b477,
approved by the orchestrator for T052). Every finding is fixed here unless it says otherwise.

| Finding | Decision | Status |
|---|---|---|
| Code 1 (major) call strings replaced after exception texts | Fix: call strings first, then exception texts; skip texts too short to be safe; unit case where the exception text is a payload value, and the `KeyError` short-text case | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| Code 2 (major) AC 6 preflight bound is 13–18 s, two or three lines | Fix in the adapter (in scope): close the connection at the deadline so AC 6 holds as written (8 s + 3, one line); test also the stalled-cancel variant | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| Code 3 (minor) docs disagree with the runs | Fix runbook :120, :153, `worker.py` docstring, references :29 | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| Code 4 / QA 1 (major) class name in the runtime line not tested | Fix: exact line in criterion 12; unit test of `run_worker` with `run_worker_async` raising `ConnectorException` from `OperationalError(SENTINEL)`, with and without a side task | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| Code 5 / QA 7 (minor) listener reconnect not asserted | Fix: assert a new LISTEN pid not in `old` | fixed in ae9a39e (assertion added; no mutation run, it needs the library patched in the child) |
| Code 6 / Security S3 (minor/note) policy misses `msg`-as-exception, containers, `ExceptionGroup` | Fix: treat `msg`, walk list/tuple/set/dict arguments and `ExceptionGroup.exceptions`; unit cases | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| Code 7 / Security S1 (note/minor) a refusal in a run that then ends normally is dropped; nothing acts on it while running | Fix: raise `UnsafeDatabaseRole` whenever the guard refused, also after a normal return; stop the worker when the guard refuses during a run, if Procrastinate allows it cleanly; test it. If stopping is not clean, say why and document the residual | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| Code 8 (note) library bugs reported as "job queue connection failed" | Fix the runbook table wording ("read the class name") | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| Security S2 (minor) residual stated for the queue pool only | Fix the runbook lines; the Outcome draft carries the job-principal requirement for T047 | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| Security S4 (note) `aibos_*` records keep `exc_info` | Fix: the worker strips `exc_info`/`stack_info` from `aibos_*` records too (class name into `fields.error`), messages unchanged | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| Security S5 (note) warnings bypass the policy | Fix: `logging.captureWarnings(True)` before the policy is installed | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| Security S6 (note) psycopg DEBUG libpq text | No change: psycopg pins its own logger at WARNING; recorded in the references | no change, as decided |
| QA 2 (minor) cause walk and dict args untested | Fix: unit cases | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| QA 3 (minor) SIGTERM during startup -15 unpinned | Fix: a SIGTERM variant of 5(a) | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| QA 4 (minor) grants before `try:` | Fix | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| QA 5 (minor) `Lines` never restores logger levels | Fix | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| QA 6 (minor) AC 6 timing headroom | Fix with Code 2: upper-bound assert, larger subprocess timeout | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| QA 8 (minor) flake margins in criteria 1 and 2 | Fix: criterion 2 signals on `probe marked`; widen criterion 1's bound | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| QA 9 (note) child B `worker started` unchecked | Fix: assert it | fixed in ae9a39e (checked by the orchestrator against the fix diff) |
| QA 10, QA 11 (notes) | No change; the verifier takes a fresh criterion-19 snapshot | no change, as decided |

---

Found in the fix pass, not by the panel: the policy was installed on every root handler (pytest's capture handlers included); it now goes only on our `_aibos_json` handler (ae9a39e, test `test_the_policy_goes_once_on_our_json_handler_and_on_no_other`).

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Verified on `task/T053-worker-shutdown` at `02f3470` (includes the orchestrator-approved merge
`bd9b477` of `origin/main` at `ce5e313`), 2026-11-29, 18:33–18:47, Node v24.22.3, stack up
(`make status` ended `STACK: up`). Working tree clean before and after every run.

**Result: 19 criteria pass, 0 fail, 1 partly unverified (5(c), build-log only, not re-run).**

### Shared database snapshot (criterion 19)

Read-only script (`docker exec supabase_db_ai_recepcionist psql -U postgres -Atc ...`):
`pg_roles` names, `pg_namespace` names, `pg_auth_members` rows involving `aibos_api`, md5 of
`grantee.schema.table.privilege` from `information_schema.role_table_grants` for `aibos_api` and
`aibos_queue` (my md5 formula differs from the builder's, so compare my before with my after
only), and row counts of the real `procrastinate` tables.

```
before (18:33:19, before my first automated run)
roles t019l_/t019q_/t034_: t019l_6e99356fc0,t019q_6e99356fc0
schemas aibos_jobs_test_: aibos_jobs_test_a48c38efdb084b76b01853f3dfca158d
aibos_api memberships: aibos_api<-postgres:truefalsefalse,aibos_queue<-aibos_api:falsefalsetrue,authenticated<-aibos_api:falsefalsetrue
role_table_grants aibos_api/aibos_queue: md5 a267383c309fbd6bdcafa51a5d1ead81, 16 rows
procrastinate jobs/workers/events: 4 0 12, max job id 477
pytest processes: 0

after (18:46:32, after my last automated run)
roles t019l_/t019q_/t034_: t019l_6e99356fc0,t019q_6e99356fc0
schemas aibos_jobs_test_: aibos_jobs_test_a48c38efdb084b76b01853f3dfca158d
aibos_api memberships: aibos_api<-postgres:truefalsefalse,aibos_queue<-aibos_api:falsefalsetrue,authenticated<-aibos_api:falsefalsetrue
role_table_grants aibos_api/aibos_queue: md5 a267383c309fbd6bdcafa51a5d1ead81, 16 rows
procrastinate jobs/workers/events: 5 0 15, max job id 783
pytest processes: 0
```

- The `t019l_6e99356fc0`/`t019q_6e99356fc0` pair and schema
  `aibos_jobs_test_a48c38efdb084b76b01853f3dfca158d` were there before my first run and are
  unchanged: the known pre-existing leftover, not from this task. Not dropped. No `t034_` role,
  no other `t019l_`/`t019q_` role and no other `aibos_jobs_test_` schema before or after.
- Memberships and the grants md5 are identical.
- Real `procrastinate`: +1 job, +3 events, 0 workers. All of it is my own `make worker`
  equivalent run (extra check 1 below), the accepted exception:
  `select type, job_id from procrastinate.procrastinate_events where job_id=783` →
  `deferred|783`, `started|783`, `succeeded|783`; job `783|sample.ping|succeeded|1`.
  The job id sequence had moved from 477 to 782 with no rows left behind before that run. I
  cannot attribute it (sequences do not roll back; another test or session may have deferred
  and rolled back on the real schema). The row counts, which the criterion names, are unchanged
  otherwise.

### Part A

AC1, AC2, AC3, AC4, AC5(a), AC5(b) (and QA 3's startup-SIGTERM pin): real children, real
signals.
```
$ REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_worker_process.py -v -rs -p no:cacheprovider | grep -E 'PASSED|FAILED|ERROR|SKIPPED|passed|failed'
...
tests/integration/test_worker_process.py::test_a_running_job_finishes_on_one_signal_and_nothing_new_is_fetched[SIGTERM] PASSED [ 47%]
tests/integration/test_worker_process.py::test_a_running_job_finishes_on_one_signal_and_nothing_new_is_fetched[SIGINT] PASSED [ 50%]
tests/integration/test_worker_process.py::test_a_hung_handler_is_cancelled_at_the_bound_and_its_work_rolled_back[max_attempts_1] PASSED [ 52%]
tests/integration/test_worker_process.py::test_a_hung_handler_is_cancelled_at_the_bound_and_its_work_rolled_back[max_attempts_2] PASSED [ 55%]
tests/integration/test_worker_process.py::test_a_second_signal_during_the_graceful_wait[SIGINT] PASSED [ 57%]
tests/integration/test_worker_process.py::test_a_second_signal_during_the_graceful_wait[SIGTERM] PASSED [ 60%]
tests/integration/test_worker_process.py::test_a_sigkilled_job_stays_doing_and_the_next_start_only_prunes_its_worker PASSED [ 63%]
tests/integration/test_worker_process.py::test_sigint_while_startup_turns_the_cancel_into_another_error_is_still_130 PASSED [ 65%]
tests/integration/test_worker_process.py::test_sigterm_during_startup_keeps_the_default_disposition PASSED [ 68%]
tests/integration/test_worker_process.py::test_sigint_during_a_stalled_startup_connect_is_130[run_0] PASSED [ 71%]
tests/integration/test_worker_process.py::test_sigint_during_a_stalled_startup_connect_is_130[run_1] PASSED [ 73%]
tests/integration/test_worker_process.py::test_sigint_during_a_stalled_startup_connect_is_130[run_2] PASSED [ 76%]
tests/integration/test_worker_process.py::test_sigint_during_a_stalled_startup_connect_is_130[run_3] PASSED [ 78%]
tests/integration/test_worker_process.py::test_sigint_during_a_stalled_startup_connect_is_130[run_4] PASSED [ 81%]
...
============================= 38 passed in 49.05s ==============================
real 49.81
```
The whole file: 38 passed, 0 skipped (the T034 cases also passed, among them
`test_one_signal_stops_an_idle_worker_with_exit_zero[SIGTERM|SIGINT]`, which AC15 needs).

- **AC1 pass, AC2 pass, AC3 pass, AC4 pass, AC5(a) pass, AC5(b) pass.**
- **AC5(c) not re-run by me.** The 100-run loops are scratch work recorded in the Build log
  (`{130: 100}` four times). (a) is the D2 proof and it passed. My 5-run flake loop below adds
  25 more runs of (b), all 130.
- **AC6 pass** (unit, the real 8 s bound, both variants):
```
$ uv run pytest apps/workers/tests apps/api/tests -q -p no:cacheprovider --durations=6 | tail -15
...
8.39s call     apps/workers/tests/test_worker_process.py::test_a_database_that_completes_the_handshake_then_never_answers_is_one_line_at_the_preflight_bound[cancel_stalls]
8.36s call     apps/workers/tests/test_worker_process.py::test_a_database_that_completes_the_handshake_then_never_answers_is_one_line_at_the_preflight_bound[cancel_closes]
...
744 passed, 1 warning in 68.31s (0:01:08)
```
  Both are inside `[8 - 0.5, 8 + 3)`, so AC6 holds as written after the fix pass. Mutation V1
  below turns both red.
- **AC7 pass** (runbook §4, read against the passing tests' assertions):
  - "A second Ctrl-C ... exits 130 with `interrupted (SIGINT)` as its last line (no
    `worker stopped`)" matches the SIGINT case, which asserts `finish(bound + 5) == 130`, elapsed
    `>= bound`, last message `interrupted (SIGINT)`, `aborted|1|null`, and 0 workers.
  - "A second SIGTERM kills the process at once ... the running job is left `doing`, and the
    worker row stays" matches the SIGTERM case: `-SIGTERM` within 1.0 s, `doing|0|set`, 1 worker.
  - "SIGKILL ... the next worker start deletes only worker rows whose heartbeat is older than
    30 s ... nothing retries a job left `doing` yet (proposed row ...)" matches the SIGKILL test:
    `-SIGKILL`, `doing|0|set`, B with `--drain` exits 0 without `probe started` while 1 worker is
    left, and the prune happens only after the aged heartbeat.
  - "A signal during startup": "always ends with exit 130"; "SIGTERM terminates it (exit -15)",
    now pinned by `test_sigterm_during_startup_keeps_the_default_disposition`. The "Not covered
    here" paragraph is gone. The README's "Not here yet" is updated.

### Part B

```
(same run as above)
tests/integration/test_worker_process.py::test_two_workers_on_one_job_run_it_once PASSED [ 84%]
tests/integration/test_worker_process.py::test_two_workers_drain_twelve_jobs_and_each_runs_once PASSED [ 86%]
tests/integration/test_worker_process.py::test_a_failed_side_task_ends_the_worker_with_exit_one PASSED [ 89%]
tests/integration/test_worker_process.py::test_a_login_refused_after_start_fetches_nothing_and_exits_one PASSED [ 92%]
tests/integration/test_worker_process.py::test_terminated_queue_connections_are_replaced_and_the_worker_keeps_running PASSED [ 94%]
tests/integration/test_worker_process.py::test_a_lost_queue_connection_ends_the_worker_with_exit_one PASSED [ 97%]
tests/integration/test_worker_process.py::test_a_failing_job_logs_no_exception_text_and_no_arguments PASSED [100%]
```
- **AC8 pass, AC9 pass, AC10 pass, AC11 pass, AC12 pass** (the terminated-backends test pins
  build deviation 2), **AC14 pass.**
- **AC13 and AC15 pass** (unit; this run also had `DATABASE_URL` on a closed port, see AC17):
```
$ DATABASE_URL='postgresql://nobody:nothing@127.0.0.1:59999/postgres' uv run pytest apps/workers/tests/test_library_log_policy.py apps/workers/tests/test_worker_process.py -k "preflight_bound or ready_hook or start_text or policy or exception or record or call_string or warning or refusal or cancel or side_task or ConnectorException or run_worker" -v -p no:cacheprovider | grep -E 'PASSED|FAILED|ERROR|passed|failed'
apps/workers/tests/test_library_log_policy.py::test_an_exception_record_keeps_its_class_name_and_loses_its_text[procrastinate.worker] PASSED [  3%]
apps/workers/tests/test_library_log_policy.py::test_an_exception_text_inside_the_message_becomes_its_class_name[procrastinate.worker.worker] PASSED [  7%]
apps/workers/tests/test_library_log_policy.py::test_an_exception_passed_as_a_format_argument_becomes_its_class_name[psycopg.pool] PASSED [ 11%]
apps/workers/tests/test_library_log_policy.py::test_a_job_call_string_becomes_task_and_id[procrastinate.worker.worker] PASSED [ 15%]
apps/workers/tests/test_library_log_policy.py::test_our_own_records_keep_their_message_and_lose_the_traceback[aibos_workers.t053] PASSED [ 19%]
apps/workers/tests/test_library_log_policy.py::test_an_exception_whose_text_is_a_job_argument_does_not_break_the_call_string[procrastinate.worker] PASSED [ 23%]
apps/workers/tests/test_library_log_policy.py::test_a_short_exception_text_leaves_ids_and_numbers_alone[procrastinate.worker] PASSED [ 26%]
apps/workers/tests/test_library_log_policy.py::test_an_exception_as_the_message_itself_becomes_its_class_name[procrastinate.x] PASSED [ 30%]
apps/workers/tests/test_library_log_policy.py::test_an_exception_inside_a_container_argument_becomes_its_class_name[procrastinate.x] PASSED [ 34%]
apps/workers/tests/test_library_log_policy.py::test_an_exception_group_member_text_becomes_its_class_name[procrastinate.x] PASSED [ 38%]
apps/workers/tests/test_library_log_policy.py::test_a_cause_text_in_the_message_becomes_its_class_name[procrastinate.x] PASSED [ 42%]
apps/workers/tests/test_library_log_policy.py::test_mapping_arguments_lose_their_exception_text[procrastinate.x] PASSED [ 46%]
apps/workers/tests/test_library_log_policy.py::test_the_policy_goes_once_on_our_json_handler_and_on_no_other PASSED [ 50%]
apps/workers/tests/test_library_log_policy.py::test_the_ready_hook_fires_once_on_the_start_action_through_call_soon PASSED [ 53%]
apps/workers/tests/test_library_log_policy.py::test_the_start_text_without_the_action_does_not_fire_it PASSED [ 57%]
apps/workers/tests/test_library_log_policy.py::test_a_failed_side_task_is_recorded_by_name_and_class_only PASSED [ 61%]
apps/workers/tests/test_worker_process.py::test_a_database_that_completes_the_handshake_then_never_answers_is_one_line_at_the_preflight_bound[cancel_closes] PASSED [ 65%]
apps/workers/tests/test_worker_process.py::test_a_database_that_completes_the_handshake_then_never_answers_is_one_line_at_the_preflight_bound[cancel_stalls] PASSED [ 69%]
apps/workers/tests/test_worker_process.py::test_a_library_exception_while_running_is_one_line_with_class_names_only PASSED [ 73%]
apps/workers/tests/test_worker_process.py::test_a_failed_side_task_then_a_normal_return_is_one_line_naming_the_task PASSED [ 76%]
apps/workers/tests/test_worker_process.py::test_a_refusal_during_a_run_that_returns_normally_is_still_the_refusal PASSED [ 80%]
apps/workers/tests/test_worker_process.py::test_a_refusal_while_running_stops_the_library_run_gracefully PASSED [ 84%]
apps/workers/tests/test_worker_process.py::test_a_cancel_from_outside_reaches_the_library_run_and_is_not_mapped PASSED [ 88%]
apps/workers/tests/test_worker_process.py::test_a_python_warning_is_a_json_log_line_not_stderr_text PASSED [ 92%]
apps/workers/tests/test_worker_process.py::test_serve_passes_the_bound_the_handlers_and_the_mode_to_run_worker[True] PASSED [ 96%]
apps/workers/tests/test_worker_process.py::test_serve_passes_the_bound_the_handlers_and_the_mode_to_run_worker[False] PASSED [100%]
====================== 26 passed, 28 deselected in 17.31s ======================
```
- **AC16 pass on the branch, ADR-016 sentence pending at merge by decision O3.**
  - Runbook "While running" is present: exit 1 and one line; the next new connection is
    refused; the stale row is pruned after 30 s; "Library lines show a class name and
    `task[id]`".
  - The table rows are covered by `test_every_startup_line_the_runbook_quotes_is_in_the_code`
    (it passed, inside the 744 above), which has the `"the worker stopped while running: "`
    fragment.
  - `docs/references/job-queue.md` has the `action` fact (l.40), the side-task and
    `check_connection` corrections (l.42) and the corrected "recovery path" line (l.31).
  - `docs/decisions/ADR-016...md` l.23 still says "nothing here redacts them". Per O3 the
    orchestrator applies the replacement in the Outcome draft at merge.

### General

- **AC17 pass.**
  - Unit layer: `744 passed` (above).
  - Integration: `make verify`'s integration stage gave `561 passed, 1 skipped`. The skip is the
    old one, not new and not a queue case:
    ```
    $ REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_identity.py -q -rs -p no:cacheprovider | grep -E 'SKIPPED|passed|failed'
    SKIPPED [1] tests/integration/test_identity.py:125: JWT_SECRET is not in the environment or .env (make up does not write it; `supabase status -o env` prints it), so the stack's real secret is unknown
    23 passed, 1 skipped, 1 warning in 1.54s
    ```
  - No stack needed for the unit layer: the whole worker unit layer and criteria 6, 13 and 15
    pass with `DATABASE_URL` on a closed port, and the shared stack stayed up:
    ```
    $ (nc -z 127.0.0.1 59999 && echo "59999 OPEN" || echo "port 59999 closed") && DATABASE_URL='postgresql://nobody:nothing@127.0.0.1:59999/postgres' uv run pytest apps/workers/tests -q -p no:cacheprovider -rs | tail -4
    port 59999 closed
    ...
    145 passed in 21.23s
    ```
    The criteria 6, 13 and 15 subset under the same URL: `26 passed` (AC13 block above).
  - `make verify`: `RESULT: pass` (below).
- **AC18 pass**, 5 runs in a row of the 21 new process tests (the 20 the builder named plus
  `sigterm_during_startup`, added in the fix pass):
```
$ K="running_job_finishes or hung_handler or second_signal or sigkilled or turns_the_cancel or sigterm_during_startup or stalled_startup_connect or two_workers or failed_side_task or refused_after_start or terminated_queue or lost_queue or failing_job"; for i in 1 2 3 4 5; do REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_worker_process.py -k "$K" -q -p no:cacheprovider | tail -1 || break; done
21 passed, 17 deselected in 37.85s
21 passed, 17 deselected in 37.62s
21 passed, 17 deselected in 37.77s
21 passed, 17 deselected in 37.71s
21 passed, 17 deselected in 38.97s
```
  Because of the `| tail -1`, `|| break` sees tail's status. Every line shows the result anyway:
  0 failures in 105 executions. The file's wall clock is `38 passed in 49.05s` (`real 49.81`).
  T034's file was 15 s, so T053 adds about 34 s (the brief expected about 75 s).
- **AC19 pass** for this task (snapshot above). The leftover pair and schema are pre-existing
  and named, not this task's.
- **AC20 pass.** Scope and guards:
```
$ git diff origin/main...HEAD --stat     # origin/main 5a04099, merge-base ce5e313 (the merged main)
 .../aibos_api/core/jobs/procrastinate_adapter.py   |  407 +++++-
 apps/workers/README.md                             |    4 +-
 apps/workers/src/aibos_workers/worker.py           |   74 +-
 apps/workers/tests/test_library_log_policy.py      |  345 +++++
 apps/workers/tests/test_worker_process.py          |  330 ++++-
 docs/references/job-queue.md                       |   20 +-
 docs/runbooks/job-queue.md                         |  106 +-
 tasks/T053-worker-shutdown.md                      | 1342 ++++++++++++++++++++
 tests/integration/test_worker_process.py           |  738 ++++++++++-
 9 files changed, 3280 insertions(+), 86 deletions(-)
== files in 0697734...HEAD not in origin/main...HEAD (i.e. from the merge):
     106
== forbidden paths in origin/main...HEAD:
none
== guard files vs origin/main:            (git diff origin/main -- test_handler_imports.py test_entrypoint.py __main__.py | wc -l)
       0
== EXEMPT:
58:EXEMPT = frozenset({"worker.py"})
== open_business_scope in apps/workers/src:
apps/workers/src/aibos_workers/worker.py:4:`aibos_workers` that may build the database door (`open_business_scope`) and open the
apps/workers/src/aibos_workers/worker.py:41:from aibos_api.core.jobs.business import open_business_scope
apps/workers/src/aibos_workers/worker.py:112:    `open_business_scope(settings)` and calls `queue.run_worker` itself, because it
apps/workers/src/aibos_workers/worker.py:263:    async with open_business_scope(settings) as scope:
== __main__.py: (git diff 0697734 -- __main__.py | wc -l)
       0
```
  All 9 files are in "Files likely touched". The 106 extra files in `0697734...HEAD` come from
  the merged `main`. The forbidden-path grep covered `pyproject.toml`, `uv.lock`, migrations,
  `conftest.py`, `core/db.py`, `core/logs.py`, `business.py`, `test_jobs.py`, `Makefile`,
  `scripts/`, `BOARD.md`, `HANDOFF.md`, `apps/web`, `tests/support`, `tenant-isolation`, the two
  seam test files and `docs/decisions`.

### Mutations run by the verifier

Each one: applied, the named tests run, then `git checkout -- <file>`. `git status --short` was
empty after each.

| # | Mutation (`procrastinate_adapter.py`) | Red line |
|---|---|---|
| V1 | `_stop_check`: `_hang_up(opened[0])` replaced by `pass` | AC6, both cases: `AssertionError: 14.401651458989363` / `assert 14.401651458989363 < (8 + 3)` and `AssertionError: 19.579273084003944` / `assert 19.579273084003944 < (8 + 3)`; `2 failed, 36 deselected in 34.59s` |
| V2 | `run_worker`: `refused = guard is not None and guard.refusal is not None` replaced by `refused = False` | `FAILED ...::test_a_refusal_during_a_run_that_returns_normally_is_still_the_refusal` and `FAILED ...::test_a_refusal_while_running_stops_the_library_run_gracefully`, each `where False = isinstance(None, UnsafeDatabaseRole)`; `2 failed, 36 deselected` |
| V3 | `LibraryRecordPolicy.filter`: the exception-text loop moved before the call-string loop (the pre-fix order) | `FAILED ...::test_an_exception_whose_text_is_a_job_argument_does_not_break_the_call_string[procrastinate.worker]`: `- Job crawl[5] ended with status: Error, lasted 0.001 s` / `+ Job crawl[5](payload={'url': 'ValueError', 'note': 't053-payload-sentinel'}) ended with status: Error, lasted 0.001 s`; `1 failed, 15 passed` |

### Two things the brief did not list

I ran the real entry against the real local stack, as a user would
(`uv run python -m aibos_workers` with the root `.env`; scratch driver in my scratchpad that
reads stdout and stderr and sends the signals).

1. **`make worker` (`--enqueue-sample`), then Ctrl-C once the sample job ended.** Result: exit 0,
   no stderr, every line JSON, no payload in any line:
   ```
   SIGINT at 0.56s after spawn
   exit code: 0 after 0.62s
      INFO procrastinate.blueprints | Adding tasks from blueprint |
      INFO procrastinate.worker.worker | Starting worker on all queues |
      INFO aibos_workers.worker | worker started |
      INFO procrastinate.periodic | No periodic task found, periodic deferrer will not run. |
      INFO procrastinate.worker.worker | Starting job sample.ping[783] |
      INFO aibos_workers.sample | sample job ran |
      INFO procrastinate.worker | Job sample.ping[783] ended with status: Success, lasted 0.003 s |
      INFO procrastinate.worker.worker | Stop requested |
      INFO procrastinate.worker.worker | Waiting for job to finish: worker: sample.ping[783] (started 0.004 s ago) |
      INFO procrastinate.worker.worker | Stopped worker on all queues |
      INFO aibos_workers.worker | worker stopped |
   stderr lines: 0 []
   ```
   The library's `Waiting for job to finish` line shows `sample.ping[783]`, not the call
   string (deviation 8 works on the real entry). The job is `783|sample.ping|succeeded|1`, and 0
   worker rows are left.
2. **An idle worker and an impatient double Ctrl-C** (two SIGINTs 0.05 s apart, right after
   `worker started`). Result: exit 0 with `worker stopped`, not 130. The first stop finished
   before the second signal mattered, which fits the runbook (the second Ctrl-C rule is about a
   job still running). No stderr, and 0 worker rows left:
   ```
   two SIGINTs 0.05 s apart at 0.50s after spawn
   exit code: 0 after 0.50s
      INFO procrastinate.worker.worker | Stop requested |
      INFO procrastinate.worker.worker | Stopped worker on all queues |
      INFO aibos_workers.worker | worker stopped |
   stderr lines: 0 []
   ```
   (The four startup lines are as in run 1 and are cut here by whole lines.)

### `make verify`

```
$ source ~/.nvm/nvm.sh && nvm use && make verify     # node v24.22.3; summary lines grepped from the full output; gitleaks' ANSI colour and time prefix removed from "no leaks found"
== doctor ==
doctor: all required tools present
== lint ==
All checks passed!
84 files already formatted
== typecheck ==
Success: no issues found in 64 source files
== imports ==
Contracts: 17 kept, 0 broken.
== test ==
================== 785 passed, 1 warning in 75.35s (0:01:15) ===================
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:       Tests  12 passed (12)
apps/web test:       Tests  699 passed (699)
== secrets-guard ==
secrets-guard: pass
== secrets ==
no leaks found
== integration ==
============ 561 passed, 1 skipped, 1 warning in 119.45s (0:01:59) =============
== tenant-isolation ==
======================= 109 passed, 1 warning in 19.58s ========================
== contract-check ==
contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
✓ Compiled successfully in 429ms
RESULT: pass
make exit: 0
```
The LLM-replay `SKIP` is not a pass, and it is the only one. The integration skip is
`test_identity.py:125` (JWT_SECRET), as above.

### Definition of done

- [x] Every acceptance criterion is shown working, with evidence above. Exception: 5(c) is
  build-log evidence only; I did not re-run the 100-run loops.
- [x] `make verify` passes on the branch (output above).
- [x] New behaviour has tests, and the fix-pass fixes have tests that go red without them
  (V1–V3 here, the rest in the Build log).
- [x] The review panel ran its one round (code, QA, security). The fix-pass table shows every
  blocker and major fixed, and the minors fixed or decided.
- [x] Nothing outside the brief's scope changed (AC20). Deviations are in the Build log.
- [x] No secrets, real customer data or commented-out code added (`make secrets`: no leaks
  found).
- [ ] **Docs made untrue are updated in the same pull request: not yet.** ADR-016 l.23 ("nothing
  here redacts them") is untrue on this branch. Per O3 the orchestrator applies the replacement
  from the Outcome draft at merge, so this line is met only once that edit is in the PR.
- [ ] PR merged with green CI, board row `done`, Outcome section: the orchestrator's step, not
  done yet.
- Tag lines: the row has no tag. `security-reviewer` ran (Part B) and its findings are closed
  per the fix-pass table (S6: no change, as decided).

Definition-of-done lines not met: the ADR-016 sentence (pending the orchestrator's edit at
merge, O3); and PR, CI, board and Outcome (the orchestrator's merge step).

---

## Outcome — written by the orchestrator

- Merged as: e8f143f (squash), 2026-11-29, https://github.com/giladmeidan/ai_recepcionist/pull/54.
  Orchestrator check: no gate files in the diff; merged `origin/main` in (a44a3f5); `make verify`
  (Node 24, `CI` unset) ended `RESULT: pass` with only `SKIP LLM replay`; CI `verify` green on
  a44a3f5, https://github.com/giladmeidan/ai_recepcionist/actions/runs/46286218710. AC 5(c) (the
  100-run startup SIGINT loop) is accepted on the Build log's evidence; the verifier did not re-run it.
- Follow-up tasks created: T066 (stalled-job recovery, under "Hardening with a later deadline",
  before the first crawl job). Security S2 (job principal) added to T047's row.
- Docs, rules or skills changed because of what we learned: none beyond the task's own runbook and
  reference updates.

### Outcome draft — task session (for the orchestrator)

*The task session drafts this; the orchestrator owns the board, `HANDOFF.md` and the merge.*

**Proposed board rows**

1. **Stalled-job recovery (from T053)** (O5). Tags `—`. Depends on T053. Before M1's crawl job
   (product plan SA-3, "resumes after browser refresh or worker restart").
   - Scope: retry jobs left `doing` by a crashed worker: SIGKILL, a second SIGTERM, a container
     host's kill after its grace period, a database lost mid-job. T053 showed each leaves the job
     `doing` for good: the next start only prunes worker rows whose heartbeat is over 30 s old
     (`worker_id` becomes NULL) and `fetch_job` takes only `todo` jobs. Use Procrastinate's
     heartbeat-based `job_manager.get_stalled_jobs()` and `retry_job()`
     (https://procrastinate.readthedocs.io/en/stable/howto/production/retry_stalled_jobs.html).
   - Decide in that row: where it runs (a periodic task inside our envelope, which has no
     `business_id` today, or a worker-side sweep on a timer); how `max_attempts` bounds a job
     that keeps crashing the worker (`retry_job` ignores it, and `procrastinate_retry_job_v2`
     adds 1 to `attempts`); two workers recovering at once; a sweep at start misses a worker
     restarted within 30 s (its old heartbeat is still fresh).
   - Restate the at-least-once rule: a half-done handler runs again, so handlers must be
     idempotent (ADR-016). Its writes were rolled back (T053 criterion 2 and 4), but anything it
     did outside the database was not.
   - Area: `apps/api/src/aibos_api/core/jobs`, `apps/workers`, `tests/integration`,
     `docs/runbooks/job-queue.md`. Not in parallel with T025, T047 or T049 (`core/jobs`).
2. ~~**Preflight: a silent server takes 13 s and two lines (from T053)**~~: withdrawn, fixed in
   the fix pass (`ae9a39e`, Code 2). AC 6 holds as written.

**Job principal requirement, for T047 (Security S2).** The business scope's connections run as
the worker's login itself (`core/jobs/business.py`: "The role is not changed"), and Postgres
checks BYPASSRLS on the current role at each query. If the login gains a bypass while a worker
runs, an already open handler connection bypasses RLS until it ends; the handlers' engine refuses
the login only at a new connection (the queue pool's connections run as `aibos_queue` and are not
affected). Today no tenant row is reachable that way, because the login holds no right on a tenant
table (ADR-017 Decision 3). T047 (a tenant principal for jobs, ADR-017 Decision 8) must keep it so:
the principal is a role switched to per transaction (transaction-local, as the API's user sessions
do with `set_config('role', 'authenticated', true)` in `identity/_auth_context.py`), so the login's own attributes never apply to tenant data; the login itself never gets a
tenant right. Add it to T047's brief.

**Lines for `HANDOFF.md`**

- T053 merged: the worker's runbook promises are proven with real processes and signals. One
  signal finishes the running job; at the bound it is cancelled and rolled back; a second Ctrl-C
  keeps the wait then exits 130; a second SIGTERM or SIGKILL leaves the job `doing` (nothing
  retries it yet: row "Stalled-job recovery (from T053)"). Two workers never run one job twice.
- A failure while the worker runs (a side task, the database gone, a login refused at its next new
  connection) now exits 1 with one line, never "stopped, exit 0". Terminated backends alone are
  survived (the library's pool checks connections; the listener reconnects).
- The worker's library log lines carry an exception's class name (`error`) and `task[id]`, never
  exception text, a traceback or job arguments (`LibraryRecordPolicy`, worker process only).
- `tests/integration/test_worker_process.py` takes about 50 s now (38 tests), and `make test`
  about 17 s more (two cases of the real 8 s preflight bound).
- The worker's preflight hangs up a silent server's connection at the 8 s bound (one line); a
  login refused mid-run stops the worker gracefully with the bypass line and exit 1.

**ADR-016 sentence (O3), for the orchestrator to apply at merge.** In
`docs/decisions/ADR-016-job-queue-procrastinate-dedicated-schema.md` line 23 ("Payloads"),
replace

> Procrastinate logs a job's arguments at INFO and a failure's exception text at ERROR, and
> nothing here redacts them: the sample payload is a short label, and handlers raise no content
> in messages.

with

> Procrastinate logs a job's arguments at INFO and a failure's exception text at ERROR; the
> worker process strips exception text, tracebacks and call arguments from library log records
> (T053); payloads still carry identifiers only.

**O9 note (for the next task that owns `core/logs.py`, not a row).** The library log policy
covers the worker process only (`install_library_record_policy` in `run_process`). The API
process (uvicorn) logs third-party records through the same `JsonFormatter`, so a library
exception there still prints its text and traceback. `LibraryRecordPolicy` lives in the adapter
and can be installed on the API's root handlers as it is.

**Other findings for the orchestrator**

- The brief's reading "the pool is not given a `check`" was wrong (Procrastinate passes
  `check_connection`); `docs/references/job-queue.md` now says so.
- While I worked, other sessions' integration runs held many `aibos_jobs_test_` schemas at once
  (41 at one moment); none were mine at the end (snapshot in the Build log).

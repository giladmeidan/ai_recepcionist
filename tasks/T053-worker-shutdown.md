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
### Decisions and deviations from the brief
### `make verify` output
### Not done / open questions

---

## Review — written by the review panel (one round)

One heading per panel agent, each with its own table and verdict. The orchestrator fills Status
after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### Security — `security-reviewer` (Part B)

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

### Outcome draft — task session (for the orchestrator)

*The task session drafts this; the orchestrator owns the board, `HANDOFF.md` and the merge.*

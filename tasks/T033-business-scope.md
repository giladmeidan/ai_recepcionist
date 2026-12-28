---
id: T033
title: Job business scope
group: phase-0
track:
tags: security
depends: T019 (queue schema, `aibos_queue`, `aibos_enqueue_v1`, `apply_job_business`; merged as #30)
touches:
status: done
lane:
branch: task/T033-business-scope
pr: 33
done: 2026-11-28
waits:
spend:
---
# T033 — Job business scope: handlers receive one session whose transaction starts with `apply_job_business`

| | |
|---|---|
| Phase | 0 — Foundation (M0) |
| Tags | `security` |
| Depends on | T019 (queue schema, `aibos_queue`, `aibos_enqueue_v1`, `apply_job_business`; merged as #30) |
| Branch | `task/T033-business-scope` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Process rules for every agent on this task

This task runs as a task session under an orchestrator (workflow.md "One orchestrator, several
task sessions"). T008 and T039 run in parallel on the same shared local stack.

- Never merge. Never bring `main` into this branch. Never edit `tasks/BOARD.md` or `HANDOFF.md`:
  proposed rows and handoff lines go in this file's Outcome draft.
- Edit only the paths in "Files likely touched". **Never edit `apps/api/src/aibos_api/core/db.py`,
  `supabase/migrations`, `apps/web` or `scripts/stack.sh`** (T008 and T039 own them now). If the
  design seems to need one, stop and raise it with the orchestrator.
- Shared stack: never run `make down`, `supabase stop`, `db reset`, `migration repair` or a
  restart. **Never grant anything to `aibos_api`** (or any real role) on the shared database.
  Tests use the throwaway roles and schemas that `tests/integration/test_job_queue.py` already
  makes (`t019l_<hex>` plays `aibos_api`, `t019q_<hex>` plays `aibos_queue`,
  `aibos_jobs_test_<hex>` is the schema), with unique names, dropped at the end.
- A new worktree needs `make setup`, then `make up`, before `make verify`. Use Node 24 (`nvm use`).
- No paid service, no new account, no real secret. No real model call is involved.

### Goal

A job handler gets its database access from the business scope and nowhere else: the scope
yields one `AsyncSession`, on a bypass-guarded engine, whose single transaction begins with
`apply_job_business(session, business_id)`, commits when the handler returns and rolls back when
it raises; a real worker cannot run without such a scope. This closes T011 Code #11 / S5 (the
scope was decorative: it yielded nothing, so a handler could only open its own unscoped session),
implements ADR-018 Decision 9, and is the base T034's runnable worker (Phase 0 exit: the worker
runs a sample job) and every later job (crawl, extract, simulate; product plan line 230: "each job
carries `business_id` and runs under that tenant context") build on.

What it does not do, stated for the owner: it does not make Row-Level Security apply to jobs. The
handler's session runs as `aibos_api` (ADR-018 Decision 5: "the role is not changed"), which has no
privilege on any tenant table, so a handler that touched one today would get `permission denied`
(fail closed, ADR-017 Decision 3). Giving jobs a tenant principal is ADR-017 Decision 8, deferred to
the first job that reads tenant data (Q1 below).

### How the code stands (checked against `main` at 2ebc1ed)

- `core/jobs/port.py`: `BusinessScope = Callable[[UUID], AbstractAsyncContextManager[None]]`;
  `JobContext(business_id, job_id, attempt, job_name)`, frozen, no session; `execute_job` builds
  the context, then `async with scope(business_id): await binding.handler(context, payload)`;
  `unscoped` (yields `None`, sets nothing, docstring says PLACEHOLDER) lives here.
- `core/jobs/business.py`: `apply_job_business(session, business_id)`, `BUSINESS_SETTING =
  "aibos.job_business_id"`, `XACT_SETTING = "aibos.job_xact"`. The names in the draft are right.
- `core/jobs/fake.py`: `InMemoryJobQueue.run_pending(handlers, scope=unscoped)`.
- `core/jobs/procrastinate_adapter.py`: `run_worker(handlers, scope=unscoped, *, wait)`;
  `enqueue` checks the setting names `business_id` (`_check_business_name`) before calling
  `<schema>.aibos_enqueue_v1` in a savepoint.
- `apps/workers/src/aibos_workers/worker.py`: **`run(queue, *, scope=unscoped, wait=True)` exists**
  (T011), so S6 applies to it in this task. `python -m aibos_workers` does not exist (T034).
- `core/db.py`: `create_engine(settings)` (registers `refuse_bypass_role` on `connect`),
  `create_session_factory(engine)`, `session_scope(factory)`, `SessionFactory`. No pool-size
  parameter, and this task may not add one.
- Tests that call the worker without a scope today: about 18 calls in
  `tests/integration/test_job_queue.py`, 2 in `tests/integration/test_queue_role_guard.py`, 2 in
  `apps/api/tests/test_jobs.py`. They all change (mechanically) when the default goes.

### Design (and what was rejected)

- **The scope.** `business_scope(engine: AsyncEngine) -> BusinessScope` in
  `aibos_api.core.jobs.business`, next to `apply_job_business`. Per call it opens
  `session_scope(create_session_factory(engine))`, runs `apply_job_business(session, business_id)`
  as the first statement, yields the session, commits on normal exit, rolls back on an exception
  (`session_scope` already does both). It refuses, at construction and before any connection, an
  engine without the bypass guard (`sqlalchemy.event.contains(engine.sync_engine, "connect",
  db.refuse_bypass_role)`; `event.contains` exists in SQLAlchemy 2.1.9, checked).
  - Rejected: `aibos_workers.scope.business_scope(factory)` (the draft). A factory cannot be checked
    for the guard, and it would put database imports into `aibos_workers`, which S6's static test
    wants free of them. Keeping it in `core.jobs` also keeps it under import-linter's `core`
    contract.
  - Rejected: `business_scope(settings)` building its own engine. The scope would then own an
    engine's lifecycle (dispose); T034's process owns that.
- **The handler's session.** `JobContext` gains `session: AsyncSession`. `execute_job` builds the
  context inside `async with scope(business_id) as session:`. Rejected: a third handler argument
  (changes every handler signature for no gain; ADR-018 Decision 9 only says the handler receives
  the session).
- **`unscoped`** moves to `fake.py` and yields an unbound `AsyncSession()` (every statement raises
  `sqlalchemy.exc.UnboundExecutionError`, checked), closed on exit. It stays the fake's default
  only. Rejected: a runtime check in the adapter that refuses `unscoped`; with no default and an
  unbound session, a worker given `unscoped` by hand fails closed on the first statement anyway.

### In scope

- `BusinessScope` yields `AsyncSession`; `JobContext.session`; `execute_job` passes it; the fake
  and the adapter both pass it (S1).
- `business_scope(engine)` in `core/jobs/business.py` (S2).
- `unscoped` moved to `fake.py`, yielding an unbound session; no scope default on
  `ProcrastinateJobQueue.run_worker` or `aibos_workers.worker.run` (S6).
- A static test over `aibos_workers` handler modules (S6).
- Updating every existing caller and test helper (`ScopeLog` in both test files) to the new shape.
- Docstrings in `core/jobs` (`__init__`, `port`, `business`, `fake`, adapter) and the two README
  lines that name T033 (`apps/api/README.md` line 304, `apps/workers/README.md` "What exists" and
  "Not here yet").

### Out of scope

- Everything in T034: `python -m aibos_workers`, startup checks, signals, graceful shutdown, `make
  worker`, the runbook, concurrency tests (two workers, a hung handler), building the scope's engine
  in a process and disposing it.
- A tenant principal for jobs (a NOLOGIN job role, `SET LOCAL ROLE`, RLS policies that read the job
  business): ADR-017 Decision 8, the first job on tenant data (Q1).
- The worker's own login (T043). Enqueue from a user transaction (ADR-018 Decision 8).
- Any change to `core/db.py` (no pool-size parameter, no public `_ROLE_QUERY`/`_KEEPALIVE_ARGS`:
  T025, T044), to migrations, to `scripts/stack.sh` or to `apps/web`.
- Stopping a handler from calling `apply_job_business` itself (ADR-018 Decision 5 residual: code
  that can run SQL in the transaction can set both settings); S6's static test makes it visible,
  nothing more.
- Handler-side `should_abort` / NOTIFY handling (ADR-018 Decision 10). Payload or retry policy
  changes. ADR edits (ADR-018 Decision 9 already records this shape; see "Read first").

### Acceptance criteria

Commands: unit `uv run pytest apps/api/tests/test_jobs.py apps/workers/tests`; integration
`uv run pytest tests/integration/test_job_queue.py tests/integration/test_queue_role_guard.py -rs`
(stack up); types `make typecheck`; the gate `make verify`. "Mutation" means: make the named change
locally, run the named test, see it fail, revert; the build log records each one with the failing
output line.

**S1 — The shape (unit and integration).**
1. `BusinessScope` is `Callable[[UUID], AbstractAsyncContextManager[AsyncSession]]` and `JobContext`
   has a `session: AsyncSession` field; `make typecheck` passes with no new `type: ignore` in
   `core/jobs` or `apps/workers/src`.
2. In the fake (`run_pending`) and the adapter (`run_worker`), the handler's `context.session` is
   the very object the scope yielded (`is`), on every attempt, and each attempt enters and exits
   the scope once. Same-named cases in `apps/api/tests/test_jobs.py` and
   `tests/integration/test_job_queue.py` (the parity rule in the integration file's docstring).
3. A stored row with an invalid envelope (bad `business_id` or payload) never enters the scope: the
   existing `test_a_queued_job_without_a_valid_envelope_never_reaches_its_handler` (integration)
   and a fake case also assert the scope recorded no entry. Mutation: move the envelope validation in
   `execute_job` to inside the `async with scope(...)` block → red.

**S2 — The real scope (unit, then integration).**
4. `business_scope(engine)` on an engine made by `create_async_engine(...)` directly (no bypass
   guard) raises `ValueError` at construction, before any connection; on `create_engine(settings)`
   it is accepted. Unit, no database. Mutation: drop the guard check → red.
5. Inside a handler run by the real worker with `business_scope(engine)`:
   `current_setting('aibos.job_business_id')` is the job's business, and
   `current_setting('aibos.job_xact') = pg_current_xact_id()::text` (the marker is this
   transaction's). Mutation: in `business_scope`, run `apply_job_business` in its own
   `session_scope` and yield a fresh session → red.
6. Inside that handler, `current_user = session_user` = the throwaway login (`t019l_<hex>`, playing
   `aibos_api`), not the queue role, and `select count(*) from "<schema>".procrastinate_jobs` raises
   `permission denied` (42501): the handler's session is not the queue pool's connection.
7. After the job, the next transaction on the same engine runs on the same backend
   (`pg_backend_pid()` equal to the one recorded in the handler; the engine made one connection,
   since `create_engine` has no pool-size knob and `core/db.py` is off limits) and reads both
   settings as empty (`current_setting(..., true)` is `''` or `NULL`; the build log records which).
   Mutation: `true` → `false` in `apply_job_business`'s statement → red.

**S3 — Commit and rollback (integration).** The table: `create table "<queue schema>".t033_writes
(id bigint generated always as identity primary key, business_id uuid not null, attempt int not
null)` made through `admin_sql` in the test's own throwaway queue schema, with `grant select, insert`
to **the throwaway login `queue_roles.login`, never `aibos_api`**. The schema is dropped with cascade
by the module's `SchemaPool`, so the table goes with it. (The T019 draft said "granted to
`aibos_api`": that would change a real role on the shared stack, so it is redesigned here.)
8. A handler that inserts a row and returns: the row exists after the run, with the job's business.
9. `TWICE_JOB` (`max_attempts=2`), a handler that inserts then raises on attempt 1 and inserts then
   returns on attempt 2: exactly one row, `attempt = 2`, job `succeeded` with 2 attempts. Mutation:
   make `business_scope` commit in a `finally` around the `yield` → red (two rows).
10. A handler that inserts then raises `PermanentJobError`: no row, job `failed`, 1 attempt.

**S4 — A scope that cannot open (integration).**
11. The scope's engine goes through the `proxy` fixture (`settings_via(proxy.start())`), the queue
    pool goes direct; the proxy is frozen before the run. With `TWICE_JOB`: the handler is never
    called, the job ends `failed` with 2 attempts (retried per its policy, not failed on the first),
    and the throwaway login's password and `postgresql://` appear nowhere in `caplog` text, the
    records' `exc_text` or the error chain (reuse `assert_no_secret` from
    `test_queue_role_guard.py`). Run time stays under about 15 s (two connect timeouts).

**S5 — Follow-up jobs through the handler's session (integration).**
12. A handler for business A enqueues a follow-up job for A through `context.session` and the
    adapter, without calling `apply_job_business` itself: it gets a `JobId`, and after the run the
    follow-up row exists with `args->>'business_id'` = A (read as the queue role).
13. The same handler asking for a follow-up for business B gets `JobRejected`, its transaction stays
    usable (a later statement in the handler succeeds), and no job for B exists after the run.
    Mutation: remove `_check_business_name`'s other-business branch → red (the function would store
    A silently; the test checks for "no new job at all" as well as "none for B").
14. A handler that enqueues a follow-up for A and then raises (`PermanentJobError`): no follow-up
    row exists after the run.

**S6 — A real worker cannot run unscoped.**
15. `ProcrastinateJobQueue.run_worker(handlers, scope, *, wait)` and
    `aibos_workers.worker.run(queue, *, scope, wait=True)` have no default for `scope`: a unit test
    asserts `inspect.signature(...).parameters["scope"].default is inspect.Parameter.empty` for both,
    and calling either without it is a `TypeError` before any connection (`is_open` stays false).
16. `unscoped` is defined in `core/jobs/fake.py` only. Inside it, `await session.execute(text("select
    1"))` raises `UnboundExecutionError`. No module outside `core/jobs/fake.py` and the tests names
    `unscoped` (AST or text check over `apps/api/src` and `apps/workers/src`). Mutation: give
    `worker.run` `scope=unscoped` again → red.
17. A static test (`apps/workers/tests/`) walks every module of `aibos_workers` except `worker.py`
    and fails if one imports `aibos_api.core.db`, `aibos_api.core.jobs.business`,
    `aibos_api.core.jobs.procrastinate_adapter`, `procrastinate`, `psycopg`, or the names
    `session_scope`, `create_engine`, `create_session_factory`, `get_session`, `business_scope`,
    `apply_job_business`, `create_async_engine`, `async_sessionmaker` (any import form, including
    `import x as y` and `from x import *`). The walker takes a directory, and a case runs it on a
    `tmp_path` holding planted modules (one per form) and expects each caught, plus a clean module
    that passes. Today's `sample.py` passes.

**General.**
18. `uv run pytest apps/api/tests apps/workers/tests` and `REQUIRE_QUEUE_SCHEMA=1 uv run pytest
    tests/integration -rs` pass with zero skips from the queue tests; `make verify` passes (its
    `SKIP` lines for T009 and T104 are expected and are not passes).
19. After the runs, the shared database holds nothing of this task's: `admin_sql` (or the `docker
    exec ... psql -U postgres` line from the runbook) shows no `t019l_`/`t019q_` role and no
    `aibos_jobs_test_` schema left, and `aibos_api`'s grants and memberships are unchanged
    (`\du aibos_api` and `select * from information_schema.role_table_grants where grantee =
    'aibos_api'` before and after, identical). The build log quotes both.
20. The two README lines that say "T033" describe what now exists (the scope, no default) and
    point T034 at building `business_scope(create_engine(settings))` in the process.

### Files likely touched

- `apps/api/src/aibos_api/core/jobs/__init__.py` (docstring)
- `apps/api/src/aibos_api/core/jobs/port.py`
- `apps/api/src/aibos_api/core/jobs/business.py`
- `apps/api/src/aibos_api/core/jobs/fake.py`
- `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` (signature and import only)
- `apps/workers/src/aibos_workers/worker.py`
- `apps/workers/src/aibos_workers/sample.py` (only if its docstring or handler needs it)
- `apps/api/tests/test_jobs.py`
- `apps/workers/tests/test_sample_job.py`, `apps/workers/tests/test_handler_imports.py` (new)
- `tests/integration/test_job_queue.py`, `tests/integration/test_queue_role_guard.py`
- `apps/api/README.md` (one line in "Job queue"), `apps/workers/README.md`

Not touched: `core/db.py`, `supabase/migrations`, `apps/web`, `scripts/stack.sh`, `Makefile`,
`docs/decisions`. Conflict risk: T008 or T039 may also edit `apps/api/README.md` (one line here;
O1). T025 edits `core/jobs/procrastinate_adapter.py` and `apps/api/tests/test_jobs.py`: not in
parallel with this task (O2).

Size estimate: about 110 source lines, 280 test lines (about 60 of them the mechanical scope
argument on existing calls), 15 doc lines: about 400, at the limit of one session. If it runs over,
the natural cut is S5 (follow-ups) into its own task; say so in the build log rather than trimming
tests.

### Test plan

- **Unit** (`apps/api/tests/test_jobs.py`, no Docker): S1 shape and identity of the yielded session
  in the fake (AC 1–3); the guard check on `business_scope` (AC 4); signatures and `unscoped`'s
  unbound session (AC 15–16). Update `ScopeLog` to yield a sentinel (an unbound `AsyncSession`) and
  record it.
- **Unit** (`apps/workers/tests`): the static import walker with planted modules (AC 17); the sample
  job test passes a scope.
- **Integration** (`tests/integration/test_job_queue.py`, real Postgres, throwaway login, schema
  and queue role): AC 2, 3, 5–14. Add a `job_scope` fixture, `business_scope(engine)` on the
  module's `engine` (which logs in as the throwaway login), and pass it to every existing
  `run_worker`/`run` call that has none; keep `ScopeLog` where a test checks enter/exit.
  `test_queue_role_guard.py`: pass a scope to its two calls (the guard refuses before the handler,
  so the scope's kind does not matter there).
- **Tenant isolation, contract, replay, e2e, evals:** none. No tenant table, no route, no model call.
- **Mutations:** each one named in the criteria (AC 3, 4, 5, 7, 9, 13, 16), recorded in the build
  log with the red line.

### Review panel

- `reviewer` — always: the brief met, the shape matches ADR-018 Decision 9, scope kept tight.
- `security-reviewer` — tagged `security`: the handler's session must not be the cross-tenant queue
  connection, the job business must not leak to the next transaction, and no unguarded or unscoped
  path to the database may remain for a real worker.
- `qa-reviewer` — tagged `security`: every criterion has a test that fails under its mutation, at the
  right layer (rollback and settings against real Postgres, not the fake), and the shared-stack
  cleanup is evidenced.

### Risks and invariants at stake

- **Tenant isolation (overview §6.2, ADR-003).** The danger is a handler session that is the queue
  pool's connection (`aibos_queue` reads every business's jobs) or an unguarded engine (a BYPASSRLS
  login would later read every business's tenant rows). AC 4 and 6 cover both.
- **Context leakage on a pooled connection (ADR-017 Decision 5).** The job business must not reach
  the next transaction. AC 7.
- **The scope as a seam, not decoration (T011 S5).** A handler that opens its own session would run
  outside the scope. AC 17 catches the imports; it cannot catch arbitrary SQL in a handler (the
  ADR-018 Decision 5 residual).
- **Mid-scope commit.** ADR-017 records that a commit inside a scope succeeds and the next statement
  raises. A handler that commits would split its work across transactions and lose the marker for
  the rest (a later enqueue would be refused, fail closed). Handlers must not commit or roll back:
  the `JobContext.session` and `business_scope` docstrings say so. Not tested here.
- **"Model proposes, code decides" and "external system confirmed"** are not touched: no model call,
  no external action.
- **Retry semantics.** A scope that cannot open is an ordinary error, so it is retried; AC 11 checks
  that a transient database failure is not turned into a permanent one (or the reverse).
- **Shared stack.** The integration tests already make throwaway roles and schemas; AC 3's table
  must go to the throwaway login only. AC 19 evidences that nothing persists.

### Read first

- `tasks/T019-queue-worker.md`: "Proposed split" (draft S1–S7), the Build log's "THE SHARED-DATABASE
  RULE", the review sections (S4, S6).
- `docs/decisions/ADR-018-queue-role-and-enqueue-function.md` (Decisions 2, 3, 5, 9),
  `ADR-017-rls-app-role-and-transaction-auth-context.md` (Decisions 3, 5, 8 and Consequences on
  mid-scope commit), `ADR-016-job-queue-procrastinate-dedicated-schema.md` ("Business scope" bullet,
  now implemented as ADR-018 Decision 9 says; Decision text is not edited).
- `docs/runbooks/job-queue.md` §1 (the shared database, the window run with
  `REQUIRE_QUEUE_SCHEMA=1`).
- `docs/references/job-queue.md`; `apps/api/README.md` "Job queue"; `apps/workers/README.md`.
- Code: everything in `apps/api/src/aibos_api/core/jobs/`, `apps/api/src/aibos_api/core/db.py`
  (read only), `apps/workers/src/aibos_workers/`, `tests/integration/test_job_queue.py` (module
  docstring: the maintenance seam and the parity rule), `tests/integration/conftest.py` (`admin_sql`,
  `proxy`, `settings_via`).
- `.claude/rules/api.md`, `docs/process/testing.md`.

### Open questions

Work can start on the recommended answers; none blocks the build.

For the **owner**:
- **Q1 (what "runs under its tenant context" means now).** Product plan line 425 says "Workers run
  each job under its `business_id` tenant context". After T033 a job runs in a transaction that
  carries its business (`aibos.job_business_id`), as `aibos_api`, with no RLS principal: it cannot
  touch any tenant table at all (permission denied). The principal (a NOLOGIN job role and policies
  that read the job's business, ADR-017 Decision 8) is designed by the first job on tenant data.
  *Recommended:* accept; add a follow-up row (below) so it is not forgotten.

For the **orchestrator**:
- **O1.** `apps/api/README.md` gets a one-line edit; T008 or T039 may edit the same file. Expect a
  trivial conflict at merge, or tell the builder to leave that line and fix it at merge.
- **O2.** T025 touches `procrastinate_adapter.py` and `apps/api/tests/test_jobs.py`, and its row's
  "`unscoped` tests check behaviour" clause is partly done by AC 16. Do not run T025 in parallel;
  narrow its row after this merges.
- **O3.** Proposed follow-up row (for the Outcome draft, not decided here): "Job tenant principal
  (ADR-017 Decision 8, from T033 Q1): a NOLOGIN job role reached with `set_config('role', ..., true)`
  inside `business_scope`, tenant policies `to <job role>` that read the job's business with its
  marker, tenant-isolation cases for a job of business A against B's rows; before the first job
  that reads tenant data" | `schema` `security` | T008, T033.
- **O4.** T034's draft W7 and the T034 brief should build `business_scope(create_engine(settings))`
  in the process (the scope lives in `aibos_api.core.jobs.business`, not `aibos_workers.scope` as
  the T019 draft said), and extend AC 17's allow-list with `__main__`.

### Owner approval

Needed: yes (tagged `security`). No scope change beyond the board row; Q1 is a confirmation of
what the row already implies. Nothing paid, no account, no secret. · Given on: 2026-11-28, typed by
the owner in the orchestrator session: brief "Approve (Recommended)"; Q1 "Accept + follow-up
(Recommended)" (a job fails closed on tenant tables; the follow-up is T047 "Job tenant principal",
`schema` `security`, depends on T008 and T033, before the first job that reads tenant data). O1,
O2, O4 accepted by the orchestrator.

---

## Build log — written by `builder`

### What was built

Commits on `task/T033-business-scope` (none pushed): `43d3425` code and unit tests, `5cb9e23`
integration tests, `5d2c184` README and docstrings, `7ffff3e` allow-list line (see deviations).

- `core/jobs/port.py`: `BusinessScope` yields `AsyncSession`; `JobContext.session`;
  `execute_job` validates the envelope first, then `async with scope(business_id) as session`
  and builds the context from it. `unscoped` removed from here.
- `core/jobs/business.py`: `business_scope(engine)`. Refuses an engine without
  `db.refuse_bypass_role` on `connect` (`ValueError`, before any connection, no URL in the
  message). Per call: `db.session_scope(factory)`, `apply_job_business` first, yield the
  session (commit on return, rollback on raise).
- `core/jobs/fake.py`: `unscoped` lives here, yields an unbound `AsyncSession` (closed on exit).
- `core/jobs/procrastinate_adapter.py`: `run_worker(handlers, scope, *, wait)` has no default.
- `aibos_workers/worker.py`: `run(queue, *, scope, wait=True)` has no default.
- Tests: `apps/api/tests/test_jobs.py` (AC 1-4, 15, 16), new
  `apps/workers/tests/test_handler_imports.py` (AC 17, 25 cases incl. 22 planted forms),
  `apps/workers/tests/test_sample_job.py` (AC 15), `tests/integration/test_job_queue.py`
  (AC 2, 3, 5-14; `job_scope` fixture, `assert_no_secret` moved here from
  `test_queue_role_guard.py` to avoid a circular import, which now imports it),
  `tests/integration/test_queue_role_guard.py` (scope passed to its two calls).
- Docs: `core/jobs/__init__.py` docstring, `apps/api/README.md` line 304,
  `apps/workers/README.md` "What exists" and "Not here yet" (T034 builds
  `business_scope(create_engine(settings))`).

Size: about 140 source lines (with docstrings), about 700 test lines (a third are the
mechanical scope argument and the planted-module table). Over the ~400 estimate; I did not
trim tests. S5 (3 integration tests, about 90 lines) is the natural split if the reviewer
wants a smaller task.

### Decisions and deviations from the brief

- **Deviation, one file outside "Files likely touched":** `apps/api/tests/test_user_routes.py`
  (inside `apps/api/tests`, which is mine, but not named). Its `SESSION_OWNERS` allow-list
  failed `make test` because `business.py` now calls `session_scope(` and
  `create_session_factory`. I added `aibos_api/core/jobs/business.py` to the list with a
  comment, rather than rename imports to dodge the regex. The reviewer should judge this.
- `assert_no_secret` was moved into `test_job_queue.py` (the brief said "reuse from
  `test_queue_role_guard.py`", which would be a circular import). S4 test is in
  `test_job_queue.py` as the brief says.
- S3 table: `grant select, insert` on `t033_writes` to the throwaway login (`t019l_*`, never
  `aibos_api`); it vanishes with the schema (`drop ... cascade`). (The first pass also
  granted `usage on schema` with a wrong reason; the migration's setup block already grants
  it. Removed in the fix pass, review C3.)
- AC 7: after the job the next transaction on the same backend reads both settings as `''`
  (empty string, not NULL); recorded from a run printing `repr`.
- AC 11 wraps the scope in a recorder to capture the real exception chain (the worker
  swallows it), then runs `assert_no_secret` on both attempts' errors and `caplog`. Took
  about 6 s.
- AC 16 "no module names `unscoped`": AST walk over `apps/api/src` and `apps/workers/src`
  excluding `fake.py`.
- AC 17 also flags attribute use of a forbidden name (`sa.create_async_engine(...)`), beyond
  the import forms the brief lists.
- No change to `core/db.py`, migrations, `scripts/stack.sh`, `Makefile`, `apps/web`, the
  board or the handoff. A git-ignored `.env` symlink to the main checkout's `.env` was made
  in this worktree so tests can read the stack settings.

**Mutations** (each made locally, test run, red line recorded, reverted with `git checkout`;
`git status` clean afterwards):

| AC | Mutation | Red |
|---|---|---|
| 3 | `execute_job`: envelope validation moved inside `async with scope(...)` | `FAILED apps/api/tests/test_jobs.py::test_a_stored_row_with_an_invalid_envelope_never_enters_the_scope[stored0]`; integration `FAILED tests/integration/test_job_queue.py::test_a_queued_job_without_a_valid_envelope_never_reaches_its_handler[missing business_id]` |
| 4 | drop the `event.contains` guard check | `FAILED apps/api/tests/test_jobs.py::test_the_business_scope_refuses_an_engine_without_the_bypass_guard` |
| 5 | `apply_job_business` in its own `session_scope`, yield a fresh session | `FAILED tests/integration/test_job_queue.py::test_the_handler_runs_in_a_transaction_that_carries_the_job_business` |
| 7 | `true` to `false` in `_SET_JOB_BUSINESS` | `FAILED tests/integration/test_job_queue.py::test_the_job_business_does_not_reach_the_next_transaction` |
| 9 | `await session.commit()` in a `finally` around the `yield` | `FAILED tests/integration/test_job_queue.py::test_a_retried_job_keeps_only_the_row_of_the_attempt_that_returned` |
| 13 | remove the other-business branch in `_check_business_name` | `FAILED tests/integration/test_job_queue.py::test_a_handler_cannot_enqueue_a_follow_up_for_another_business` (the existing `test_an_enqueue_for_another_business_than_the_one_set_is_refused` also goes red) |
| 16 | `worker.run` given `scope=unscoped` again | `FAILED apps/workers/tests/test_sample_job.py::test_the_worker_run_has_no_default_scope` and `FAILED apps/api/tests/test_jobs.py::test_only_the_fake_names_unscoped` |

**AC 18:** `REQUIRE_QUEUE_SCHEMA=1 pytest tests/integration/test_job_queue.py
tests/integration/test_queue_role_guard.py -rs` gave `54 passed`, no skips. The whole
integration stage: `333 passed, 1 skipped` (the skip is `test_identity.py:125`, JWT_SECRET
not in `.env`; not a queue test, and it was skipped before this task).

**AC 19, `aibos_api` before and after the runs** (via `run_admin_sql`; the queries select
`pg_roles` rows for `aibos_api`, `t019*`, `t033*`, `pg_auth_members` for `aibos_api`,
`information_schema.role_table_grants` for `aibos_api`, and `aibos_jobs_test_%` schemas):

```
before and after (identical, diff empty):
role|aibos_api|f|f|t
member|aibos_api|postgres|t|f|f
member|aibos_queue|aibos_api|f|f|t
member|authenticated|aibos_api|f|f|t
```
No `grant|` rows (aibos_api holds no table privilege), no `t019*`/`t033*` role and no
`aibos_jobs_test_*` schema left.

### `make verify` output

Run with `REQUIRE_QUEUE_SCHEMA=1` (Node 24); the last stage lines:

```
== lint ==       All checks passed!
== typecheck ==  Success: no issues found in 56 source files
== imports ==    Contracts: 16 kept, 0 broken.
== test ==       538 passed, 1 warning in 55.27s  (+ vitest: api-contracts 5, ui 12, web 372 passed)
== secrets ==    (gitleaks clean)
== integration == Success: no issues found in 9 source files; 333 passed, 1 skipped in 44.06s
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==     in sync (openapi.json, src/schema.ts)
== LLM replay ==         SKIP LLM replay - not implemented yet, delivered by T104
== build ==      next build ok
RESULT: pass
```

### Not done / open questions

- Nothing from the brief is left undone. The two `SKIP` stages are not passes.
- Not tested, as the brief says: a handler that commits mid-scope; SQL a handler runs
  itself (ADR-018 Decision 5 residual).
- Size is about 1.7x the estimate; S5 is the split point if wanted.
- Outcome draft items (O3, O4) are unchanged and not edited here.

### Fix pass

Commits (none pushed): `797efb0` walker and scan tests, `6108d12` scope behaviour and
integration tests, `eb39fa8` a docstring reworded so the existing `SET ROLE` source scan in
`test_auth_context.py` stays green (my new docstring contained the words "set role"; found
by the first `make verify` of this pass).

| Finding | Result | Commit |
|---|---|---|
| C1 star import / bare name | Fixed. The walker refuses every absolute `import *`, and flags a bare `ast.Name` in the forbidden names. Planted: `from sqlalchemy.ext.asyncio import *` + `create_async_engine(...)`, `from sqlalchemy import *` + `create_engine(...)`, `from anywhere import *`, a bare `create_engine(...)`. The old walker returned `[]` for the star and nested-worker plants (run against the previous file). | `797efb0` |
| C2 / Q5 exempt by name | Fixed. Exempt only `worker.py` at the package root, by relative path. Planted `sub/worker.py` and `sub/deeper/worker.py`. | `797efb0` |
| Security 2 / Q5 walker gaps | Fixed. Forbidden modules now include `aibos_api.modules.identity`, `psycopg_pool`, `psycopg2`, `asyncpg`, `importlib`; names include `apply_user_context`, `user_session_scope`, `UserContext`, `sessionmaker`, `async_sessionmaker`, `AsyncSession`, `Session`, `__import__`. A handler types its helpers with `JobContext`, not `AsyncSession`. The `UserContext`-built-in-one-place check now also scans `apps/workers/src`. | `797efb0` |
| C8 | Fixed: the walker docstring names `getattr`, strings assembled into names, `context.session.bind` and SQL as the residual. | `797efb0` |
| C4 / Security 4 | Fixed: `business_scope\(` is in `_DIRECT_SESSION`, with a planted-file test. Two docstrings that quoted `business_scope(` were reworded. I did not add `apply_job_business` (not asked). | `797efb0`, `6108d12` |
| Q1 two businesses | Fixed: `test_each_job_gets_its_own_business_when_the_backend_is_reused` (orders A,B and B,A), one scope, one engine, both handlers on one backend pid, each reads its own `aibos.job_business_id`. | `6108d12` |
| Q2 swallowed DB error | Fixed: after the handler returns and before the commit, `business_scope` runs `select 1`; SQLSTATE 25P02 raises `JobTransactionAborted` (a `JobError`, no URL, no driver text chained), the scope rolls back and the job is retried then failed. Any other database error from the probe is re-raised as it is. Documented in the `business_scope` and `JobContext` docstrings. Test: handler inserts, swallows `select 1/0`, returns: job `failed` after 3 attempts, no rows, no secret in the errors or logs. | `6108d12` |
| Security 1 role carry-over | Fixed: the scope's first statement checks `current_user = session_user`; if not, the connection is invalidated and `UnsafeJobConnection` is raised. Test (a throwaway `t033r_<hex>` NOLOGIN role granted to the throwaway login only, dropped by the fixture): job A runs `set role`, job B is refused on attempt 1, attempt 2 runs on a new backend as the login. | `6108d12` |
| C3 | Fixed: the extra usage grant is gone and the bullet above is corrected; the S3 tests pass without it (the 58-test queue run and the whole integration stage). | `6108d12` |
| Q3 | Fixed: the secret is asserted to be the throwaway login's password; every error is an `OperationalError` and `is_database_unavailable`; time bound `CONNECT_TIMEOUT_SECONDS <= elapsed < 12` (measured 6.1 s). | `6108d12` |
| Q4 | Fixed: the handler appends the follow-up's `JobId` before raising and the test asserts one was returned. | `6108d12` |
| C5 / Q7 | Fixed: `scope.events == ["enter", "exit", "enter", "exit"]` in the unit and integration AC 2 cases. | `6108d12` |
| Q6 | Fixed: see the AC 19 block below. | this log |
| Left as they are | C9, Q8 (README `permission denied` claim, untested by rule), Q9, Q10, Security 3 and 5. The S4 wall-clock note is covered by Q3. | |

Nothing disputed, nothing left unfixed.

**New mutations** (each made locally, test run, reverted with `git checkout`; tree clean after):

| Finding | Mutation | Red |
|---|---|---|
| Q1 | scope pins the first business it sees | `FAILED tests/integration/test_job_queue.py::test_each_job_gets_its_own_business_when_the_backend_is_reused[A,B]` and `[B,A]` |
| Q1 | scope ignores its `business_id` argument | the same two cases |
| Q2 | remove the call to `_refuse_an_aborted_transaction` | `FAILED tests/integration/test_job_queue.py::test_a_handler_that_swallows_a_database_error_does_not_succeed` |
| Security 1 | remove the call to `_refuse_a_switched_role` | `FAILED tests/integration/test_job_queue.py::test_a_role_switch_in_one_job_is_refused_for_the_next_one` |
| Q3 | the scope raises `RuntimeError('bug in the scope')` on entry | `FAILED tests/integration/test_job_queue.py::test_a_scope_that_cannot_open_retries_the_job_and_leaks_no_secret` |
| Q4 | remove `apply_job_business` from the scope | `FAILED tests/integration/test_job_queue.py::test_a_follow_up_is_discarded_when_the_handler_then_fails` |
| C1 | drop the bare-name check | `FAILED apps/workers/tests/test_handler_imports.py::test_the_walker_catches_every_import_form[bare_name.py]` and `[dynamic_dunder.py]` |
| C1 | drop the star-import refusal | `FAILED ...[star_any_module.py]` |
| C2 | exempt by file name again | `FAILED ...[sub/worker.py]` and `[sub/deeper/worker.py]` |
| Security 2 | drop `aibos_api.modules.identity` from the forbidden modules | `FAILED ...[identity_module.py]`, `[identity_service.py]`, `[identity_import_as.py]` |
| C4 | drop `business_scope\(` from `_DIRECT_SESSION` | `FAILED apps/api/tests/test_user_routes.py::test_user_routes_the_session_scan_fails_on_a_planted_business_scope` |

**Runs after the fix pass**

- Unit: `uv run pytest apps/api/tests apps/workers/tests`: `519 passed`.
- Integration, `REQUIRE_QUEUE_SCHEMA=1 pytest tests/integration/test_job_queue.py tests/integration/test_queue_role_guard.py -rs`: `58 passed`, no skips. Whole stage, `-rs`: `337 passed, 1 skipped` (the skip is `test_identity.py:125`, JWT_SECRET; not a queue test).
- `make verify` (`REQUIRE_QUEUE_SCHEMA=1`, Node 24): lint `All checks passed!`; typecheck `no issues found in 56 source files`; imports `16 kept, 0 broken`; test `560 passed` (+ vitest 5, 12, 372); integration `337 passed, 1 skipped`; tenant isolation and LLM replay `SKIP` (T009, T104; not passes); contract-check in sync; build ok; `RESULT: pass`. The first run of this pass failed at integration (`test_source_sets_no_session_level_auth_state`: the words "set role" in my new docstring); fixed in `eb39fa8` and the gate re-run.

**AC 19, separate before and after** (run through `run_admin_sql`, i.e. `docker exec -i supabase_db_<project> psql -U postgres -d postgres -At`, by `scratchpad/snap2.py`; "before" was taken after the mutation runs and before the final unit, integration and `make verify` runs, "after" at the end):

```
queries:  \du aibos_api
          select r.rolname, m.rolname, a.admin_option, a.inherit_option, a.set_option
            from pg_auth_members a join pg_roles r on r.oid=a.roleid
            join pg_roles m on m.oid=a.member
            where m.rolname='aibos_api' or r.rolname='aibos_api' order by 1,2;
          select grantee, table_schema, table_name, privilege_type
            from information_schema.role_table_grants where grantee='aibos_api';
          select rolname from pg_roles where rolname ~ '^(t019|t033)';
          select nspname from pg_namespace where nspname like 'aibos_jobs_test_%';

BEFORE                                   AFTER
-- \du aibos_api                        -- \du aibos_api
aibos_api|No inheritance                 aibos_api|No inheritance
-- memberships                           -- memberships
aibos_api|postgres|t|f|f                 aibos_api|postgres|t|f|f
aibos_queue|aibos_api|f|f|t              aibos_queue|aibos_api|f|f|t
authenticated|aibos_api|f|f|t            authenticated|aibos_api|f|f|t
-- role_table_grants  (no rows)          -- role_table_grants  (no rows)
-- leftover roles     (no rows)          -- leftover roles     (no rows)
-- leftover schemas   (no rows)          -- leftover schemas   (no rows)
```
`diff` of the two outputs: empty. The first pass's snapshot (start of the whole task) is the
same. Nothing was ever granted to `aibos_api`; the new `t033r_*` role is made and dropped by
a fixture and is part of the leftover-roles query.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `apps/workers/tests/test_handler_imports.py:57-73` | AC 17 says the walker catches the forbidden **names** in any import form, `from x import *` included. It catches a star import only from a forbidden module. A forbidden name that arrives through a star import from a module that is not on the list, then used as a bare `ast.Name`, passes. `sqlalchemy.ext.asyncio` has no `__all__`, so `import *` brings in `create_async_engine` and `async_sessionmaker`. A handler can then build an engine with no guard and a session outside the scope, and the static test stays green. | Plant `from sqlalchemy.ext.asyncio import *\nENGINE = create_async_engine("x")\n` (or `from sqlalchemy import *\nE = create_engine("x")\n`) in a tmp dir. `forbidden_imports(dir)` returns `[]`; I ran it on a clean export of 5b016e9. Fix: also flag an `ast.Name` whose `id` is in `FORBIDDEN_NAMES`, or refuse every absolute `import *`, and add both as planted cases. | fixed in `797efb0` (star import refused, bare names flagged; planted cases red without each check; checked by orchestrator) |
| C2 | minor | `apps/workers/tests/test_handler_imports.py:37,48` | `EXEMPT` is matched on `path.name`, so every file called `worker.py` in any subpackage is skipped, not only the package's top-level `worker.py`. The brief exempts one module. | Plant `sub/worker.py` holding `import psycopg`. `forbidden_imports(dir)` returns `[]`. Fix: compare the path relative to `directory` (`worker.py` at the root only), and add a planted nested `worker.py` that is expected to be caught. | fixed in `797efb0` (exempt only root `worker.py` by relative path; nested plants red) |
| C3 | minor | `tests/integration/test_job_queue.py:1225` (deviation 3) | The extra `grant usage on schema "<queue schema>" to <login>` is redundant. The migration's setup block ends with `grant usage on schema procrastinate to aibos_api` (`20261128164214_procrastinate_schema.sql:769`), and `switch_names` turns that into the same grant to the throwaway login on the throwaway schema. The build log's reason ("so the insert can resolve the table") is not true. The grant is harmless, since it goes to a throwaway login and is dropped with the schema, but it is a grant on the shared stack with no purpose, and the log explains it wrongly. | In a clean export, delete that line and run `REQUIRE_QUEUE_SCHEMA=1 pytest tests/integration/test_job_queue.py -k "committed or retried_job_keeps or rolls_the_handler"`: `3 passed`. Fix: drop the line and correct the build-log bullet. | fixed in `6108d12` (grant removed; S3 tests pass) and log corrected in `e8c2a3e` |
| C4 | minor | `apps/api/tests/test_user_routes.py:147-149` (deviation 1) | I accept the deviation. `business.py` really does open a session, it is not a route, and widening the allow-list with a reason beats renaming imports to dodge the regex. The cost: `business_scope` is now a second way to open an `aibos_api` session, and nothing stops a module under `aibos_api/modules/` from importing it and using it in a request path. `_DIRECT_SESSION` does not match `business_scope(`, and import-linter's contracts do not forbid `modules -> core.jobs.business`. This breaches no invariant today (`aibos_api` is not a bypass role and holds no tenant privilege), but it is the kind of side door this test exists to make visible. | Plant `aibos_api/modules/brain/router.py` with `scope = business_scope(engine)` and `async with scope(b) as s: ...`. `direct_session_users(tmp)` returns `[]`. Fix: add `business_scope\(` to `_DIRECT_SESSION`. `business.py` is already an owner, and T034's `__main__` lives outside `apps/api/src`. | fixed in `797efb0` (`business_scope\(` in `_DIRECT_SESSION`, planted test) |
| C5 | note | `apps/api/tests/test_jobs.py:378`, `tests/integration/test_job_queue.py:933` | AC 2 also says "each attempt enters and exits the scope once". The same-named cases count entries (`len(scope.sessions) == len(handler.calls) == 2`) but never check exits. Adding `assert scope.events == ["enter", "exit", "enter", "exit"]` would pin it. With `async with`, a missing exit is hard to produce, so this is not merge-blocking. | — | fixed in `6108d12` (`events == [enter, exit, enter, exit]`) |
| C6 | note | `tests/integration/test_job_queue.py:268`, `test_queue_role_guard.py:51` (deviation 2) | I accept moving `assert_no_secret`. `test_queue_role_guard.py` already imports its seam from `test_job_queue.py`, so reusing it in the other direction would be a circular import. The body is unchanged apart from a loop variable's name. The brief's "reuse from `test_queue_role_guard.py`" was wrong on this point. | — | accepted, no change |
| C7 | note | `apps/workers/tests/test_handler_imports.py:70-71` (deviation 4) | I accept the attribute check. It catches `import sqlalchemy.ext.asyncio as sa` followed by `sa.create_async_engine(...)`, which the import forms alone miss, because the module itself is not forbidden. It matches nothing in today's code. It goes beyond the brief and strengthens AC 17; it does not close C1. | — | accepted, no change |
| C8 | note | `apps/workers/tests/test_handler_imports.py` | A dynamic import (`importlib.import_module("psycopg")`, `__import__`) is not caught. That is outside the brief's import forms and is the same class of residual as ADR-018 Decision 5. The module docstring could name it next to the SQL residual. | Plant `import importlib\npg = importlib.import_module("psycopg")\n`: `[]`. | fixed in `797efb0` (`importlib`, `__import__` forbidden; residual named in the walker docstring) |
| C9 | note | `apps/workers/tests/test_sample_job.py:37` | The test plan says "the sample job test passes a scope". `run_pending(HANDLERS)` still uses the fake's default `unscoped`. The design allows that (`unscoped` stays the fake's default), and the sample handler never touches its session, so no change is needed. Recorded so verification does not read it as missed. | — | note, no change (allowed by the design) |

What I checked, beyond the rows above:
- **Brief.** I checked every acceptance criterion against the code and its test, AC 1–20. The design matches ADR-018 Decision 9: the scope opens one transaction, `apply_job_business` is its first statement, and the handler receives that session as `JobContext.session`.
- **Scope.** No new dependency or env var. `core/db.py`, migrations, `scripts/stack.sh`, `apps/web`, the board and the handoff are untouched. No new `type: ignore` in `core/jobs` or `apps/workers/src`. The only file outside the list is `test_user_routes.py` (C4).
- **Correctness.**
  - The envelope is validated before `scope(...)` is entered.
  - A failed commit or a broken connection at scope exit is an ordinary, retried error.
  - The `event.contains` guard check refuses an unguarded engine before any connection.
  - The scope builds its session factory once per scope, not once per job.
  - The integration `engine` is a fresh engine per test, so AC 7's backend-pid equality is not order-dependent.
  - AC 11's secret comes from the module's `settings` override, which is the throwaway login.
- **Tests, run from a clean `git archive 5b016e9` export.** I did not use the worktree, because another agent was mutating `procrastinate_adapter.py` there during my review and my first runs there failed for that reason.
  - `uv run pytest apps/api/tests apps/workers/tests`: `497 passed`.
  - `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_job_queue.py tests/integration/test_queue_role_guard.py tests/integration/test_queue_schema.py -rs`: `182 passed`, no skips.
- **I did not re-run** `make verify` or the builder's mutation table.
- **Shared stack after my runs.** No `t019*`/`t033*` role and no `aibos_jobs_test_*` schema was left (`0`/`0` via `docker exec ... psql -U postgres`). Leftovers seen mid-review belonged to the other agent's run in progress, and were gone afterwards. I granted nothing to any role.

Verdict: changes needed (C1: AC 17's star-import form for the forbidden names is not caught; C2–C4 are cheap to fix in the same pass).

### Security — `security-reviewer`

I ran the probes on a clean `git archive` of `5b016e9`, put first on `PYTHONPATH`, because
another agent was making mutations in this worktree during the review (`business.py`,
`procrastinate_adapter.py`). I left those edits alone. The probes used a throwaway login
`t033sec_<hex>` (login, nosuperuser, nobypassrls) and a NOLOGIN `t033secq_<hex>` granted to
it `with inherit false, set true`. That copies how `aibos_api` holds `aibos_queue` and
`authenticated`. Both roles were dropped afterwards: `select rolname from pg_roles where
rolname like 't033sec%'` returned no rows. I granted nothing to `aibos_api`. The probe script
is in this session's scratchpad (`probe_t033.py`); it is not committed.

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | minor | `apps/api/src/aibos_api/core/jobs/business.py:90-93` | Session-level state that one job's handler leaves on a pooled connection carries over to the next job, whatever its business. The scope controls only the two transaction-local settings. Two things carry over. (a) The role: a handler that runs `set role aibos_queue` (allowed, because `aibos_api` holds SET on it; this can be a mistake or library code) gets committed by the scope. Every later job on that backend then runs as the cross-tenant queue role and can read every business's jobs. `refuse_bypass_role` runs only on `connect`, and SQLAlchemy only rolls back on return to the pool. AC 6 checks a fresh connection only. (b) A session-level `aibos.job_business_id` also survives the scope. That part is harmless today: the next scope overrides it locally, and the marker refuses it outside a scope. | Probe on the real stack. In `scope(A)`: `set role t033secq_<hex>`, then return. Next, in `scope(B)` on the same engine: same `pg_backend_pid()`, `current_user` = `t033secq_<hex>`, `session_user` = login. Output: `1 role leak: same backend current_user= OTHER(leaked) session_user ok= True biz is B: True`. For (b), after `scope(A)` ran `set_config('aibos.job_business_id', B, false)`, a plain connection read `B` with `aibos.job_xact` = `''`. Fix direction: have the scope's first statement also check `current_user = session_user` and refuse, invalidating the connection so it is not served again. Or reset the role for the transaction (`set_config('role', 'none', true)`), noting that T047's job principal will set the role here anyway. Test: job A's handler switches role, then job B's handler sees `current_user = session_user` or fails closed. | fixed in `6108d12` (scope first checks `current_user = session_user`, invalidates and raises `UnsafeJobConnection`; `test_a_role_switch_in_one_job_is_refused_for_the_next_one`) |
| 2 | minor | `apps/workers/tests/test_handler_imports.py:18-37, 48`; `apps/api/tests/test_user_routes.py:19` | The import walker misses the routes that actually matter from a handler module, and its exemption is too wide. (a) `aibos_api.modules.identity` is not forbidden. `apply_user_context(context.session, UserContext(user_id=victim))` turns the job's own session into any user's RLS context, which is a cross-tenant read or write for a business the victim belongs to. `user_session_scope(...)` does the same. Before T033 a handler had no session, so this route is new. (b) A second session outside the scope: `AsyncSession(context.session.bind)`, `sessionmaker(context.session.get_bind(), class_=AsyncSession)`, and `importlib.import_module("aibos_api.core." + "db")`. (c) `EXEMPT` matches by basename, so `aibos_workers/crawl/worker.py` is exempt at any depth. (d) The "`UserContext` built in one place" check and the `SESSION_OWNERS` scan cover `apps/api/src` only (`SRC`), so `aibos_workers` sits outside both. | I planted one module with all of (a) and (b), plus `crawl/worker.py` holding `import psycopg` and `from aibos_api.core.db import session_scope`. `forbidden_imports(<dir>)` returned `[]`. For (b), I opened a second session through `.bind` inside `scope(A)`: a separate backend, with `aibos.job_business_id` = `None`. That part fails closed (enqueue is refused, and the login has no tenant privilege) but it is an unscoped door. Fix direction: exempt by path relative to the package (`worker.py` at the top level, plus `__main__.py` for T034). Forbid `aibos_api.modules.identity` and the names `apply_user_context`, `user_session_scope`, `UserContext`, `sessionmaker`, `importlib` and `__import__`, and the attributes `bind` and `get_bind`. Flag `AsyncSession(...)` calls (keep annotations allowed). Run the `UserContext` construction check over `apps/workers/src` too. | fixed in `797efb0` (identity module and names, psycopg_pool/asyncpg/importlib, sessionmaker/AsyncSession forbidden; root-path exemption; UserContext scan over `apps/workers/src`) |
| 3 | note | `apps/api/src/aibos_api/core/jobs/business.py:82` | The engine guard is sound for what it has to stop. A raw `create_async_engine` engine is refused (AC 4), a `db.create_engine` engine is accepted, and an `engine.execution_options(...)` copy is refused (fail closed; T034 must pass the base engine). It is checked at construction only. `event.remove(..., refuse_bypass_role)` afterwards still lets the scope open (probe output: `4 guard removed after construction: scope still opened`). So would connections pooled before the listener was added. Neither is reachable without deliberate code. | Probe 4. No change needed. Optionally, one docstring line saying the check runs at construction. | note, no change (construction-time check documented in `business_scope`, `6108d12`) |
| 4 | note | `apps/api/tests/test_user_routes.py:142-149` (builder's deviation) | Adding `core/jobs/business.py` to `SESSION_OWNERS` is right: the file does open sessions, and it is named with a reason. Renaming imports to dodge the regex would have been worse. Two gaps remain. `_DIRECT_SESSION` does not match `business_scope(` or `apply_job_business(`, so a route could set the job business from a client-supplied id, and `aibos_enqueue_v1` would trust it (no route does this today; ADR-018 Decision 8). And the comment "the handler's session has no privilege on a tenant table" is true of `current_user`, but `aibos_api` can `SET ROLE authenticated` or `aibos_queue`, which is #1 and #2. | `grep -rn "apply_job_business\|business_scope" apps/api/src` finds only `business.py`. Suggest adding both names to `_DIRECT_SESSION` so only `business.py` (and later the enqueue owner) may call them. | fixed in `797efb0` (`business_scope\(` added; `apply_job_business(` not added, enqueue callers will need it) |
| 5 | note | `apps/api/src/aibos_api/core/jobs/fake.py`; `procrastinate_adapter.py:324`; `worker.py` | `unscoped` is confined as the brief asks. It is defined only in `fake.py`, and the AST test over both `src` trees enforces that. It yields an unbound session (`UnboundExecutionError`). `run_worker` and `run` have no default, and a missing scope is a `TypeError` before any connection. `run_worker` accepts any `BusinessScope` callable, so a custom or explicitly passed `unscoped` scope fails closed but is not refused. T034 must pass `business_scope(create_engine(settings))`. | Read and checked against the unit tests. No change needed in T033. | note, no change (T034 must pass `business_scope(create_engine(settings))`, O4) |

Checked and sound:
- The handler's session is never the queue pool's connection. The session comes from the SQLAlchemy engine's own pool; the psycopg pool, which switches to `aibos_queue` in `configure`, never reaches `execute_job`. `JobContext` carries no Procrastinate context or connector. AC 6 proves this against Postgres (`current_user = session_user` = the login; `procrastinate_jobs` gives 42501). The only remaining way onto the queue role is a `SET ROLE` that a handler writes itself (the ADR-018 Decision 5 residual), and #1 is about that switch carrying over to the next job.
- The business and its marker are set together, transaction-local, in one statement, and the job's own transaction is the one yielded. On a clean scope neither value reaches the next transaction (AC 7, `''`). Commit on return and rollback on raise come from `db.session_scope`. The envelope is validated before the scope is entered.
- A scope that cannot open is retried and leaks no secret (AC 11). The `ValueError` from `business_scope` names no URL.

Verdict: **ready**. There are no blockers and no majors. #1 and #2 are cheap and should go into the fix pass: #1 is exactly the "leak to the next transaction on a pooled connection" property this task owns, and #2 is the static check's stated purpose.

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | major | `tests/integration/test_job_queue.py` (every S2/S3/S5 test uses the one constant `BUSINESS`, line 96; the second business in AC 13 is only an enqueue argument) | No test runs two jobs of different businesses through one `business_scope`, so nothing proves each job gets its own business, or that the business applied is the `business_id` argument. A scope that pins the first job's business for every later job (a long-lived worker leaking one tenant's context into the next), or one that ignores its argument, keeps the whole suite green. This is the "wrong business" unhappy path of a `security`-tagged task. | Mutation in `business_scope`: keep a `first: list[UUID]` in the closure and call `apply_job_business(session, first[0])`. `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_job_queue.py` gives `44 passed`. Needed: enqueue a job for A and one for B, run one worker, and assert each handler reads its own business from `current_setting` (and from `context.business_id`), in both orders. | fixed in `6108d12` (`test_each_job_gets_its_own_business_when_the_backend_is_reused[A,B]/[B,A]`, red under pin-first and ignore-argument) |
| Q2 | major | `business_scope` (`core/jobs/business.py`) and the S3 tests | A handler that catches a database error on the session (no savepoint) and returns normally is committed by `session_scope`; Postgres answers `COMMIT` of an aborted transaction with `ROLLBACK` and no error. Result: every write of the attempt is silently lost and the job is marked `succeeded`. No test and no docstring covers it (the brief lists mid-scope commit as untested, not this). Catching `IntegrityError` to mean "already done" is a likely handler pattern. | Scratch test (added, run, removed): handler inserts into `t033_writes`, then `try: await context.session.execute(text("select 1/0")) except DBAPIError: pass`, returns. Printed `ROWS [] succeeded`. Needed: decide the behaviour (scope refuses to commit an aborted transaction and raises, so the job retries; or a handler contract plus a test that pins the outcome), then a test for it. | fixed in `6108d12` (probe `select 1` before commit, 25P02 → `JobTransactionAborted`, retried then failed; `test_a_handler_that_swallows_a_database_error_does_not_succeed`) |
| Q3 | minor | `test_a_scope_that_cannot_open_retries_the_job_and_leaks_no_secret` | It does not check why the scope failed, so any error on entry passes. It also has no lower time bound, so it does not show a connect was attempted through the proxy. Brief says the throwaway login's password; the test uses the real settings' password (stronger for secrets, but not what the brief says). | Mutation: put `raise RuntimeError('bug in the scope')` at the top of the scope function. The test passes, in 0.69 s (the real run takes about 6 s). Assert the error is a database-unavailable one (`db.is_database_unavailable`) or that the run took at least one connect timeout. | fixed in `6108d12` (asserts `OperationalError`/`is_database_unavailable`, throwaway login password, `CONNECT_TIMEOUT_SECONDS <= elapsed < 12`) |
| Q4 | minor | `test_a_follow_up_is_discarded_when_the_handler_then_fails` (AC 14) | Passes vacuously: it never checks that the follow-up enqueue succeeded before the `PermanentJobError`. If the enqueue itself raises, the job fails and no row exists, so the assertions hold. | Mutation: remove `apply_job_business` from the scope. AC 14's test stays green (the enqueue raises `JobRejected`, job `failed`, no rows); only AC 5 and AC 12 and S4 go red. Record the `JobId` returned by the enqueue in a list and assert it before the raise. | fixed in `6108d12` (follow-up `JobId` recorded and asserted) |
| Q5 | minor | `apps/workers/tests/test_handler_imports.py` | The walker exempts by file name at any depth (`path.name == "worker.py"`), so `aibos_workers/crawl/worker.py` is never checked. It does not flag `psycopg_pool`, `psycopg2`, `asyncpg`, `importlib.import_module` or `__import__`. It will walk T034's `__main__.py` and fail it (O4 already says to extend the allow-list). The brief's list is covered in every import form (planted cases red when `psycopg` is dropped: 4 failed). | Plant `jobs/worker.py` with `import psycopg` under `tmp_path`: `forbidden_imports` returns `[]`. | fixed in `797efb0` (same as C2 and Security 2; T034 adds `__main__` per O4) |
| Q6 | minor | AC 19 evidence in the Build log | The log gives one merged block ("before and after, identical, diff empty") and a prose "No `grant|` rows", not the two raw outputs or the commands, and it is not the `\du` and `role_table_grants` form the criterion names. The state is correct now (see "What I checked"), but the log does not prove the before. | Re-read the Build log: no command, no separate before block. | fixed in `e8c2a3e` (commands and separate before/after outputs in the fix-pass log) |
| Q7 | note | `test_the_handler_gets_the_scope_s_session_on_every_attempt` (AC 2) | Checks identity of the session and that two attempts made two entries, not that each attempt enters and exits once (events). `test_the_handler_runs_inside_the_scope` checks enter/exit for one attempt only. | A scope that exits twice on a retry passes. | fixed in `6108d12` (as C5) |
| Q8 | note | README line "a handler that touched a tenant table gets `permission denied`" | Claimed, not tested. The only `permission denied` test (AC 6) reads the queue table as the throwaway login; a test on a tenant table as `aibos_api` would need a grant or the real role, which the shared-stack rules forbid. Fine to leave; say so. | n/a | note, no change (tenant tables arrive with T008; T047) |
| Q9 | note | `apps/api/tests/test_user_routes.py` `SESSION_OWNERS` | The "only these files may open a session" guard now whitelists `core/jobs/business.py` as a whole file; a later route-facing helper added there would not be flagged. A reasonable choice for the deviation; the reviewer owns the call. | n/a | note, no change (also guarded by `business_scope\(` in the scan) |
| Q10 | note | S4 test, `time.monotonic() - started < 15` | A wall-clock bound, about 6 s measured against 15 s. Not flaky here; it will be on a loaded CI runner only if the connect timeout rises. Mid-scope commit and handler cancellation are untested by the brief's choice. | n/a | covered by Q3 (bound tightened) |

What I checked:

- Ran `REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_job_queue.py tests/integration/test_queue_role_guard.py -rs`: `54 passed`, no skips (12 s). Unit `apps/api/tests/test_jobs.py apps/workers/tests`: `119 passed`. The new files are collected (`testpaths` includes `apps/workers/tests`; the integration file is in `make integration`).
- Layers: rollback, commit, settings, role, follow-up and the unreachable scope all run against real Postgres with the throwaway login, queue role and schema. The fake is used only for the shape (AC 1 to 3) and the signatures (AC 15, 16).
- Re-ran the builder's mutations, each reverted with `git checkout` (tree clean): AC 3 (validation moved inside the scope; I also moved only the payload check: red in unit and integration), AC 4 (guard dropped), AC 5 (separate session), AC 7 (`true` to `false`, on the business setting and on the xact setting separately), AC 9 (commit in `finally`), AC 13 (other-business branch removed: two tests red), AC 16 (`worker.run` given `scope=unscoped`: `test_only_the_fake_names_unscoped` and both sample-job tests red). All red as logged.
- My own mutations, all red: scope skips `apply_job_business` (3 red); commit on error (3 red); always roll back (3 red); context gets a fresh session (unit and integration red); a default `scope` on the adapter and on `worker.run` (2 red each); scope failure made permanent (red); scope failure leaking the URL (red); walker without `psycopg` (4 red). Green when it should be red: Q1, Q3, Q4 above.
- AC 19: after all runs (mine included), as the owner through `run_admin_sql`: no `t019*` or `t033*` role, no `aibos_jobs_test_%` schema; `aibos_api` has no row in `role_table_grants`, no ACL on any relation, and the memberships `aibos_api` in `postgres`, `authenticated` and `aibos_queue` as in the Build log. Cleanup holds, including the 12 mutated runs.
- AC 1: no `type: ignore` added in `apps/api/src` or `apps/workers/src`; `make typecheck` and `make imports` pass.

Verdict: changes needed (2 major: Q1, Q2; 4 minor; 4 notes).

---

## Verification — written by `verifier`

Verifier run on `task/T033-business-scope` at aeb6d4f, Node v24.22.3, local stack up
(`STACK: up`), `/usr/bin/make`. Result: **20 of 20 criteria pass, 0 fail, 0 unverified.** The
fix-pass behaviour (switched role, aborted transaction, two businesses, walker hardening) is
covered below. No code was changed; every mutation was reverted (`git status --short` empty after
each batch).

### Gate and suites (AC 18)

```
$ uv run pytest apps/api/tests apps/workers/tests
======================= 519 passed, 1 warning in 48.08s ========================

$ REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration/test_job_queue.py tests/integration/test_queue_role_guard.py -rs
collected 58 items
tests/integration/test_job_queue.py .................................... [ 62%]
............                                                             [ 82%]
tests/integration/test_queue_role_guard.py ..........                    [100%]
============================= 58 passed in 12.71s ==============================      (no SKIPPED lines)

$ REQUIRE_QUEUE_SCHEMA=1 uv run pytest tests/integration -rs -q
SKIPPED [1] tests/integration/test_identity.py:125: JWT_SECRET is not in the environment or .env ...
337 passed, 1 skipped, 1 warning in 41.40s
```
The one skip is `test_identity.py` (a JWT secret `make up` does not write): not a queue test, so
zero queue skips.

```
$ /usr/bin/make verify        (stage lines, from the log)
== doctor ==  all ok (uv, python 3.12.14, node v24.22.3, pnpm, gitleaks, pre-commit, docker, supabase)
== lint ==  All checks passed!
== typecheck ==  Success: no issues found in 56 source files   (+ tsc for ui, api-contracts, web: Done)
== imports ==  (lint-imports ran)
== test ==  560 passed, 1 warning in 55.09s ; vitest: api-contracts 5, ui 12, web 372 passed
== secrets ==  ran
== integration ==  337 passed, 1 skipped, 1 warning in 42.09s
== tenant isolation ==  SKIP tenant isolation - not implemented yet, delivered by T009
== contract-check ==  contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==  SKIP LLM replay - not implemented yet, delivered by T104
== build ==  next build ran
RESULT: pass
```
The two `SKIP` stages (tenant isolation, T009; LLM replay, T104) are **not passes**: they are
stages that do not exist yet. `make verify` is green for what exists.

### Per criterion

All test names below passed in the runs above (`-v` listing for the integration file; the unit
files in the 519). "M:" is a mutation I ran: the change, the test, the red line, then reverted.

- **AC1 pass.** `make typecheck` stage: `Success: no issues found in 56 source files`.
  `grep -rn "type: ignore" apps/api/src/aibos_api/core/jobs apps/workers/src` finds 0; the diff
  against 2ebc1ed adds 0.
- **AC2 pass.** `test_the_handler_gets_the_scope_s_session_on_every_attempt`,
  `test_the_scope_wraps_every_handler_call_and_exits_when_it_raises` (integration) and the
  same-named cases in `apps/api/tests/test_jobs.py` passed.
- **AC3 pass.** `test_a_queued_job_without_a_valid_envelope_never_reaches_its_handler` (6 params)
  passed. M: validate the envelope inside `async with scope(...)` in `execute_job` -> red:
  `AssertionError: assert ([UUID('000000...00000000000')] == [] ... FAILED ...[missing business_id]`.
- **AC4 pass.** `test_the_business_scope_refuses_an_engine_without_the_bypass_guard` passed.
  M: replace the `event.contains(...)` guard with `if False:` -> red:
  `Failed: DID NOT RAISE ValueError`.
- **AC5 pass.** `test_the_handler_runs_inside_the_scope` / the marker test passed (setting equals
  the business, `aibos.job_xact = pg_current_xact_id()::text`).
- **AC6 pass.** `test_the_handler_session_is_the_api_login_and_cannot_read_the_queue` passed
  (`current_user = session_user` = throwaway `t019l_` login; `permission denied` on the queue
  table).
- **AC7 pass.** `test_the_job_business_does_not_reach_the_next_transaction` and
  `test_each_job_gets_its_own_business_when_the_backend_is_reused[A,B]` / `[B,A]` passed (same
  backend pid, settings empty). M: `true` -> `false` in `_SET_JOB_BUSINESS` -> red:
  `AssertionError: assert '33333333-3333-4333-8333-333333333333' in ('', None)`.
- **AC8 pass.** `test_a_handler_that_returns_has_its_row_committed_with_the_job_business`.
- **AC9 pass.** `test_a_retried_job_keeps_only_the_row_of_the_attempt_that_returned`. M: commit in
  a `finally` around `yield session` -> red: `At index 0 diff: '3333...|1' != '3333...|2' / Left
  contains one more item` (two rows).
- **AC10 pass.** `test_a_permanent_error_rolls_the_handler_s_work_back` (no row, failed, 1 attempt).
- **AC11 pass.** `test_a_scope_that_cannot_open_retries_the_job_and_leaks_no_secret` (handler never
  called, 2 attempts, `assert_no_secret`).
- **AC12 pass.** `test_a_handler_enqueues_a_follow_up_for_its_own_business`.
- **AC13 pass.** `test_a_handler_cannot_enqueue_a_follow_up_for_another_business` and
  `test_an_enqueue_for_another_business_than_the_one_set_is_refused`. M: `if raw != str(business_id)`
  -> `if False` -> both red: `Failed: DID NOT RAISE JobRejected` and
  `AssertionError: assert ['1'] == ['rejected', '1']`.
- **AC14 pass.** `test_a_follow_up_is_discarded_when_the_handler_then_fails`.
- **AC15 pass.** `test_the_worker_run_has_no_default_scope`,
  `test_run_without_a_scope_fails_before_any_connection` (apps/workers) and the adapter signature
  case passed.
- **AC16 pass.** `unscoped` outside `core/jobs/fake.py`: the only hit in `apps/*/src` is a
  docstring line in `core/jobs/__init__.py` (the AST/text check passes with it). M: give
  `worker.run` `scope=unscoped` -> red: `assert <function unscoped at 0x...> is <class
  'inspect._empty'>  FAILED ...test_the_worker_run_has_no_default_scope`.
- **AC17 pass.** `test_handler_imports.py`: 46 `test_the_walker_catches_every_import_form[...]`
  cases, `..._passes_a_clean_module_and_skips_the_exempt_one`, `..._reaches_modules_in_subpackages`,
  `test_no_handler_module_of_aibos_workers_reaches_the_database_itself`: all PASSED (56 in
  `apps/workers/tests`). The forms include `star_*`, `bare_name`, `identity_*`, `dynamic_importlib*`,
  `dynamic_dunder`, `driver_*`, `sub/worker.py`, `sub/deeper/worker.py`.
- **AC18 pass.** See "Gate and suites". Zero queue skips; `make verify` `RESULT: pass`.
- **AC19 pass.** Before and after the runs, queried with `docker exec -i supabase_db_ai_recepcionist
  psql -U postgres` (identical, `diff` printed `IDENTICAL`):
  ```
  aibos_api|rolsuper f|inherit f|createrole f|createdb f|login t|bypassrls f      (\du: "aibos_api | No inheritance")
  memberships: aibos_api member of aibos_queue; aibos_api member of authenticated; postgres member of aibos_api
  information_schema.role_table_grants where grantee='aibos_api': count 0
  roles like 't019%' or 't033%': (none)      schemas like 'aibos_jobs_test_%': (none)
  ```
  The leftover check was taken after the full integration suite, `make verify` and all mutation runs
  (and my probes). I granted nothing to `aibos_api` and made no role of my own except what the
  tests create.
- **AC20 pass.** `apps/api/README.md:304` and `apps/workers/README.md:18` describe the scope, no
  default `scope`, and point T034 at building `business_scope(create_engine(settings))`.

### Fix-pass behaviour (beyond the 20)

- **Switched role (`UnsafeJobConnection`).** `test_a_role_switch_in_one_job_is_refused_for_the_next_one`
  passed (first job succeeds; next job's attempt 1 refused before its handler, attempt 2 ran as
  the login on a new backend pid). M: delete `await _refuse_a_switched_role(session)` -> red:
  `assert (<JobStatus.S...'succeeded'>, 1) == (..., 2)`.
- **Aborted transaction (`JobTransactionAborted`).**
  `test_a_handler_that_swallows_a_database_error_does_not_succeed` passed (job failed after 2
  attempts, no row, error message has no secret). M: delete `await _refuse_an_aborted_transaction(session)`
  -> red: `assert <JobStatus.SU...'succeeded'> == <JobStatus.FAILED: 'failed'>`.
- **Two businesses.** `test_each_job_gets_its_own_business_when_the_backend_is_reused[A,B]` and
  `[B,A]` passed (each handler reads its own business on one shared backend).
- **Walker hardening.** See AC17.

### Two things the brief did not list (throwaway probe test, deleted; tree clean)

1. A handler that does `session.commit()` after an insert and then raises `PermanentJobError`: the
   job is `failed` but the row **stays** (`['3333...|1']`). That is the documented misuse ("must not
   commit"); the scope does not stop it. Observation, not a criterion.
2. A handler for business A that rewrites `aibos.job_business_id` to business B in its own
   transaction and then enqueues for B: the enqueue **succeeds** and a job for B exists
   (`['9999...']`). `_check_business_name` and the database function trust the setting, and the
   handler's session may set it. Handlers are trusted in-process code (and the walker keeps them
   off the database modules, not off `session.execute`), so this is a known limit, not a failing
   criterion, but the orchestrator should know that the scope's tenant tie holds against
   mistakes, not against a handler that sets the setting itself.

Definition-of-done lines not met: none that apply (tests, gate, docs and evidence present).
The shared gate stages T009 and T104 are not built, so they are skipped, not passed; that is
outside this task.

---

## Outcome — written by the orchestrator

- Merged as: pull request #33 (squash), 2026-11-28.
- Follow-up tasks created:
  - T047 "Job tenant principal" (owner, Q1).
  - T048 "Handler session misuse" (from the verifier's probes).
  - The T034 row gets the O4 notes. The T025 row is narrowed (the `unscoped` half is done by
    AC 16).
- Docs, rules or skills changed because of what we learned: the README lines and the `core/jobs`
  docstrings only. The orchestrator accepted the `SESSION_OWNERS` widening to
  `core/jobs/business.py` (C4, deviation 1), because the guard got stricter overall: it now scans
  `apps/workers/src` and flags `business_scope(`.
- The orchestrator's `make verify` on the merged head and the CI run URL are in the pull request
  conversation.

### Outcome draft — task session (for the orchestrator)

*The task session drafts this; the orchestrator owns the board, `HANDOFF.md` and the merge.*

**What now works.** A real worker can no longer run a job without a business scope
(`run_worker` and `worker.run` take `scope` with no default). `business_scope(engine)` gives
each handler attempt one `AsyncSession` (`JobContext.session`), in one transaction. That
transaction first refuses a connection whose role was switched (`UnsafeJobConnection`), then
runs `apply_job_business`. When the handler returns, it refuses to commit an aborted
transaction (`JobTransactionAborted`) and otherwise commits. When the handler raises, it rolls
back. Nothing of the job's business reaches the next transaction on a pooled connection.

**Before merge** (the orchestrator's steps):
- `main` moved since the branch was cut: 8d1ef69, docs only (#31). Merge `origin/main` in, run
  `make verify`, and have the verifier recheck on the merged commit.
- O1: `apps/api/README.md` has a one-line edit, which may conflict with T008 or T039.

**Evidence.** The verifier's run at aeb6d4f gave 20 of 20 criteria passing, plus these counts:
- unit tests: 519 passed;
- queue integration with `REQUIRE_QUEUE_SCHEMA=1`: 58 passed, no skips;
- `make verify`: `RESULT: pass`, with integration at 337 passed and 1 skipped (the existing
  `test_identity.py:125` JWT_SECRET skip). The tenant isolation (T009) and LLM replay (T104)
  stages print SKIP, which is not a pass.

The CI run URL is added once the PR's `verify` job has run.

**Owner decisions** (2026-11-28):
- Brief approved.
- Q1: accept, plus a follow-up. A job runs as `aibos_api` with its business set and has no RLS
  principal, so it fails closed on tenant tables.

**Review.** One round:
- 0 blockers.
- 3 majors, all fixed in the single fix pass and checked by the orchestrator:
  - C1, the walker's star import: fixed in 797efb0.
  - Q1, the two-business test: fixed in 6108d12.
  - Q2, a swallowed database error committed as success: fixed in 6108d12.
- Minors: all fixed, including Security 1 (a role switch carried to the next job, 6108d12).

**Proposed follow-up rows:**
- **T047** (number given by the orchestrator), "Job tenant principal" (ADR-017 Decision 8,
  from T033 Q1):
  - a NOLOGIN job role reached with `set_config('role', ..., true)` inside `business_scope`;
  - tenant policies `to <job role>` that read the job's business together with its marker;
  - tenant-isolation cases for a job of business A against B's rows;
  - it must land before the first job that reads tenant data.

  Tags `schema` `security`; depends on T008 and T033.
- **Optional (orchestrator's call)**, "Handler session misuse": the verifier probed two
  residuals the brief left untested.
  - A handler that calls `session.commit()` and then raises keeps its row and the job ends
    `failed` (the documented "must not commit" rule).
  - A handler that sets `aibos.job_business_id` to another business itself can enqueue for
    that business (the ADR-018 Decision 5 residual, already accepted).

  A wrapper session that refuses `commit`, `rollback` and `close` would close the first.
  Tag `security`; depends on T033.

**Row changes:**
- T034's brief builds `business_scope(create_engine(settings))` in the process, passes the
  engine itself (not an `execution_options` copy), and adds `aibos_workers/__main__.py` to the
  import walker's exemption (O4).
- T025's row: the "`unscoped` tests check behaviour" clause is partly done by AC 16, so narrow
  it. Do not run it in parallel with T033 (O2).

**Proposed handoff line:** "T033 done: job handlers get `JobContext.session` from
`business_scope(engine)`, one transaction that starts with `apply_job_business`; no real worker
runs unscoped. T034 builds the scope in `python -m aibos_workers`. T047 adds a tenant principal
for jobs before the first job on tenant data."

**Docs, rules or skills changed:** none beyond the two README lines and the `core/jobs`
docstrings. ADR-018 Decision 9 already describes this shape.

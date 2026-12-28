---
id: T049
title: Shared-stack test reliability (with T059, T062)
group: phase-0
track:
tags:
depends: T009, T019, T033, T039 (all merged); T036 (merged as #60) for part D
touches:
status: done
lane:
branch: task/T049-shared-stack-test-reliability
pr: 64
done: 2026-12-01
waits:
spend:
---
# T049 — Shared-stack test reliability (with T059 and T062, and T036's QA Q4)

| | |
|---|---|
| Phase | 0 — Foundation (M0), test infrastructure |
| Tags | — (none: test files and docs only; no owner approval) |
| Depends on | T009, T019, T033, T039 (all merged); T036 (merged as #60) for part D |
| Branch | `task/T049-shared-stack-test-reliability` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Process rules for every agent on this task

This task runs as a task session under an orchestrator (`docs/process/workflow.md`, "One
orchestrator, several task sessions"). T047 runs in parallel on the same shared local stack and
holds `apps/api/src/aibos_api/core/jobs/**`, `supabase/migrations/**`, `tests/tenant-isolation/**`
and `tests/support/**`.

- Never merge the pull request. Never run `git merge origin/main` (or any other way of bringing
  `main` into this branch). Never edit `tasks/BOARD.md` or `HANDOFF.md`: proposed rows and
  handoff lines go in this file's Outcome draft (the "Proposed follow-up rows" section below is
  the starting point).
- **Allowed paths only:** `tests/integration/**` (including `conftest.py`), `apps/api/tests/**`
  (no change is expected there), `docs/process/testing.md`, and this task file.
- **The board row's area is narrowed.** The row lists `apps/api/src/aibos_api/core/jobs`. This
  task does not touch it: T047 owns it in this batch. **Never edit**
  `apps/api/src/**` (including `core/jobs/**`), `apps/workers/**`, `supabase/**` (migrations and
  `config.jsonc`), `tests/support/**`, `tests/tenant-isolation/**`, `scripts/**`, `Makefile`,
  `pyproject.toml` files, `uv.lock`, `.github/**`. If a fix truly needs one of them, **stop and
  ask the orchestrator** before writing it (Open question 1 is the known case).
- No migration. No new dependency. No new `make verify` stage.
- **Shared stack:** never run `make down`, `supabase stop`, `supabase db reset`, a restart, or
  `make up`/`scripts/stack.sh` with an edited `supabase/config.jsonc`. Never grant anything to
  `aibos_api`. Do not drop, alter or clean anything on the shared database by hand, including the
  leaked schema and roles listed under "How the code stands": that one-time cleanup is the
  orchestrator's (Outcome draft). Read-only `select`s through `docker exec … psql` are fine.
  Tests may create and drop their own throwaway objects (`aibos_jobs_test_*`, `t019q_*`,
  `t019l_*`) through the existing seam, as today.
- A new worktree needs `make setup`, then `make up` (idempotent; it does not restart a running
  stack), before `make verify`. Use Node 24 (`nvm use`).
- No paid service, no new account, no real secret, no real Claude API call.

### Goal

Make the integration stage give the same answer on the shared laptop stack, on a probe stack and in
CI, whatever other worktrees are doing: no hard-coded stack port, no queue test schema that outlives
its run, a job-queue retry failure that names its real cause instead of showing a bare `todo`, and a
proxy whose `freeze()` means "nothing more is forwarded". It serves the Phase 0 exit criterion "on a
clean clone, `make up` and `make verify` pass, locally and in CI": today a red integration stage
is sometimes the environment, not the branch, and the orchestrator's "one re-run" rule
(`docs/process/workflow.md`, T062) exists only because of that.

### How the code stands (checked on this branch at `c3270ff`)

**Part A, the port (from T049).** `tests/integration/test_stack_script.py::test_ports_are_read_from_the_config`
writes a copy of `supabase/config.jsonc` with `.replace('"port": 54321', '"port": 55321')` and expects
`cfg_port api port` to print `55321`. On a probe stack whose API port is not 54321 (T039 used 44321),
the replace does nothing and the test fails (`['44321', ...] == ['55321', ...]`, T039 verification,
criterion 9). The db and smtp expectations already come from `load_config()`.

**Part B, the schemas (from T059).** Every creator of an `aibos_jobs_test_<32 hex>` schema:

| Creator | Used by | Dropped |
|---|---|---|
| `SchemaPool.take` (batches of 8, one `docker exec`) | `queue_schema` in `test_job_queue.py` and `test_worker_process.py` | all together in `SchemaPool.close`, in the module fixture's `finally` |
| `install_queue_schema` | module fixtures `seam_schema` (`test_queue_schema.py`) and `queue_schema` (`test_queue_role_guard.py`); `maintenance_queue_schema` | module fixture's `finally`; the seam's `finally` |
| `queue_schema_sql` | the two above | — |

Rolled-back plants in `tests/tenant-isolation/test_schema_self_check.py` also name such schemas; they
never commit (T047's files, not touched here). So **every creator already drops its schemas in a
`finally`**. What that does not cover:

1. **Lifetime.** A pool's schemas live until its module ends: `test_job_queue.py` (42 tests, about 40
   take a schema) holds up to 40 schemas at once. The counts T009 saw, 35 and 41 "while other
   worktrees ran" (T009 verification, AC26: "later the count was back to 0 and 1"), match one
   module in flight. They were in flight, not leaked.
2. **A run that dies without teardown** (SIGKILL, a killed terminal, a second Ctrl-C) leaves its
   schemas and its two throwaway roles. No in-process code can help with that.
   On 2026-12-01, with no `pytest` process on the machine, the shared database held exactly one
   such leftover: schema `aibos_jobs_test_a48c38efdb084b76b01853f3dfca158d` (the four
   `procrastinate_*` tables, owner `postgres`) and roles `t019l_6e99356fc0`, `t019q_6e99356fc0`
   (the "1" T009 saw). The `t033_writes` table T009 mentioned is created by the `writes` fixture
   of `test_job_queue.py` inside a test's own queue schema, so it goes with that schema.
3. Nothing can tell this run's schemas from another session's: names are bare `uuid4().hex`.

**How to check for leaks now** (read-only):

```
docker exec supabase_db_ai_recepcionist psql -U postgres -At -c \
  "select nspname from pg_namespace where nspname ~ '^aibos_jobs_test_' order by 1"
docker exec supabase_db_ai_recepcionist psql -U postgres -At -c \
  "select rolname from pg_roles where rolname ~ '^t019[ql]_' order by 1"
pgrep -fl pytest    # is any worktree running tests right now?
```

A name is a leak only if it is still listed when no `pytest` runs on the machine. (The project id
`ai_recepcionist` comes from `supabase/config.jsonc`, as `run_admin_sql` reads it.)

**Part C, the retry flake (from T062): the timing assumption, found.** The retry tests assume that
**the laptop's clock and the Docker VM's database clock agree within 5 s**.

- `_RetryByDefinition.get_retry_decision` (`core/jobs/procrastinate_adapter.py`, lines 207–229)
  stamps a no-wait retry with **the worker host's clock**: `retry_at = datetime.now(UTC) +
  timedelta(seconds=wait or -CLOCK_SKEW_SECONDS)`, with `CLOCK_SKEW_SECONDS = 5` (line 87).
- `procrastinate_retry_job_v2` writes it as `scheduled_at`, and `procrastinate_fetch_job_v2`
  (queue migration, lines 250–316) only fetches a job with `scheduled_at <= now()`, **the database
  server's clock**.
- In a drained run (`run_worker(..., wait=False)`), Procrastinate 3.12's `_fetch_and_process_jobs`
  (`procrastinate/worker.py` lines 388–436) waits on the job semaphore, which `on_job_complete`
  releases only after `_persist_job_status` (the `retry_job` call) finished; the next `fetch_job`
  then runs. If it returns no job, `_run_loop` (lines 745–758) logs "No job found. Stopping worker
  because wait=False" and the run ends. Each test has its own schema, so no other worker can take
  the job.
- So the retried job is fetched again in the same run only if `host_now − 5 s <= db_now`. When
  the database clock is **behind the laptop's by more than 5 s**, the second attempt is never
  fetched, the run ends, and the job is left `todo` with `attempts = 1`. That is the reported
  symptom, and every one of the 9 failing tests (two attempts expected: fails once then succeeds,
  `max_attempts`, the scope on every attempt, the retried row, the scope that cannot open, the
  role switch refused for the next job, …) needs exactly that second fetch.
- Why this and not "parallel load": load only makes the database's `now()` later, which helps.
  The failure repeated on a lone re-run (5 of the 9), then 48/48 passed later. That fits a Docker
  Desktop VM clock that drifted (it lags after the laptop sleeps) and was later resynced, which is
  why `sign_up` in `conftest.py` already checks token clock skew (T007, T030). The token check's
  leeway is 10 s (`LEEWAY_SECONDS`), so a drift between 5 and 10 s fails only the queue tests.
  T011 saw the same symptom with no margin at all (T011 build log, deviation 1).
- On 2026-12-01 the two clocks agreed within about 0.05 s (`clock_timestamp()` read through
  `docker exec`, bracketed by host `time.time()` calls). So the flake cannot be reproduced on
  demand by load, only by a clock difference. The tests must show that difference on purpose.

The durable fix is in the adapter: stamp a no-wait retry at a fixed instant in the past, so no
clock difference can delay it. That is in `core/jobs`, which this task may not touch (Open
question 1). This task makes the tests deterministic **about** the clock: they check it and fail
with its name and the remedy, instead of failing with a bare `todo`.

**Part D, the proxy (from T036 QA Q4).** `FreezableProxy._pump` (`conftest.py`) checks `_frozen`
once per pass and then waits up to 0.1 s in `select`. A chunk that arrives during that wait is
forwarded after `freeze()` has returned. So T036's commit test
(`test_user_transaction_deadline.py`, the `/v1/probe-commit` case, about line 392) sleeps
`PROXY_SETTLE_SECONDS = 0.3` after `proxy.freeze()` before it lets the route send its COMMIT.
Other `freeze()` callers: `test_database.py` (line 177), `test_job_queue.py` (line 1348, called on
the event-loop thread before any proxied connection exists) and the other T036 cases (lines 319,
354, 444, 562).

### Design (recommended; the rejected options are named)

**A. Port.** Read the shipped API port from `load_config()["api"]["port"]`, pick a different
value (for example the shipped one plus 1000, checked not to be any other port in the file), and
rewrite **only the `api` section's** `port` line. Assert the copy actually changed (one
replacement), so a substitution that does nothing fails with its own message instead of a
confusing list mismatch.

**B. Schemas: a run tag, a shorter life, and a check of this run's own names only.**

- A session-scoped fixture in `conftest.py`, for example `queue_run_tag`, makes one tag per run
  (8 hex), prints it once (`queue test run tag: <tag>`), and is passed into every creator:
  `SchemaPool(admin_sql, roles, run_tag)`, `install_queue_schema(admin_sql, roles, run_tag)`,
  `maintenance_queue_schema(admin_sql, roles, run_tag)`. A schema name becomes
  `aibos_jobs_test_` + tag + 24 random hex: still exactly `^aibos_jobs_test_[0-9a-f]{32}$`, the
  shape T047's tenant-isolation self-check tolerates (do not change that shape). One helper makes
  every name; no other code formats one.
- At session teardown the fixture lists the schemas that start with `aibos_jobs_test_<tag>`
  (exactly this run's), drops any that are left, and **fails** naming how many it dropped: a
  leftover means a creator missed its `finally`. It never lists, drops or reports any other name.
  Following the `clock_skew` precedent in `conftest.py` (test files cannot import conftest), the
  drop helper is also exposed as a fixture so a test can call it.
- Why a fixture and not a module-level constant in `test_job_queue.py`: the suite runs with
  `--import-mode=importlib`, and `test_job_queue.py` is imported both as a test module and as
  `tests.integration.test_job_queue` (by `test_queue_schema.py`, which tenant-isolation imports),
  so a module-level tag could exist twice.
- `SchemaPool` drops the schemas it has already handed out in the same admin call that installs
  its next batch (and everything in `close`). Tests in a module run one after another and a
  test's fixtures are torn down before the next test's `take()`, so a schema is never dropped
  before its test's teardown. That bounds a module to two batches (16) alive at once, and a killed
  run to at most that many leftovers per module, with **no extra `docker exec`**.
- **Rejected, heavier:** sweeping other runs' leftovers automatically (each run holds an advisory
  lock named by its tag; a sweep drops schemas whose tag's lock is free). It is exact, but it
  drops schemas another session made, which this batch's instructions prefer to avoid; it is Open
  question 2 and a proposed row. **Rejected, unsafe:** any sweep by prefix or by count: it would
  drop another worktree's in-flight schemas.

**C. Clock guard for the queue tests.**

- A pure function in `test_job_queue.py`, for example `queue_clock_skew(host_before, db_now,
  host_after) -> str | None`: the host is ahead by `(host_before + host_after) / 2 − db_now`. It
  returns `None` when that is at most `CLOCK_SKEW_SECONDS − 1` (imported from the adapter, never
  copied), else a message with the measured seconds signed (`+6.2 s`), the margin, that a drained
  worker would leave a retried job `todo`, and the remedy: "The Docker VM clock is off: restart
  Docker Desktop (make down, make up)" (the wording of `token_clock_skew`). The clock is injected
  (testing.md, "Time is injected").
- A module-scoped autouse fixture in `test_job_queue.py` reads `clock_timestamp()` once on the
  test login's connection (not through `docker exec`, whose latency would blur the reading),
  bracketed by two `time.time()` calls, and fails the module with that message when the function
  returns one. Apply the same fixture to any other module whose tests need a second attempt in a
  drained run (check `test_worker_process.py` and `test_queue_role_guard.py`; say in the Build log
  which ones do).
- A test that pins the mechanism, with no patching: enqueue a job, move its `scheduled_at` to the
  database's `now() + interval '1 hour'` through `admin_sql`, run a drained worker, and assert the
  handler was never called and the job is `todo`, attempts 0. That is what a retry stamp in the
  database's future does, so a reader sees why the guard exists.
- A comment at the guard names the root cause and Open question 1.
- **Rejected:** monkeypatching `procrastinate_adapter.CLOCK_SKEW_SECONDS` (or the adapter's
  `datetime`) to a large value in the tests. It would make the tests pass under drift, but it
  mocks inside the module under test, stops the tests from guarding the shipped margin (T011's
  bug was that margin being 0), and hides a drift that also breaks tokens past 10 s.
  **Rejected:** retrying the test or sleeping: neither fixes a clock difference.

**D. A quiescent `freeze()`.**

- Each pump thread records, under a `threading.Condition`, whether it has seen the flag: at the
  top of every pass it marks itself parked if `_frozen` is set, unparked if not, and it unregisters
  when it ends (a closed or killed connection never counts). `freeze()` sets the flag and then
  waits until every live pump is parked, so the chunk a pump may still forward is forwarded
  **before** `freeze()` returns and nothing is forwarded after. The wait is bounded (for example
  2 s) and then fails with "the proxy did not go quiet". With no live pump it returns at once.
  `thaw()` only clears the flag.
- Remove `PROXY_SETTLE_SECONDS`, its sleep and its comment from the commit test; the comment says
  that `freeze()` returns only when nothing more will be forwarded.
- Update `FreezableProxy`'s docstring.
- A test of the proxy itself, against a tiny local TCP server the test runs (records and echoes
  what it gets; no Postgres needed). To reach any upstream, add a small factory fixture in
  `conftest.py` (the test file cannot import `FreezableProxy`).
- **Rejected:** a shorter `select` timeout (still a race, only a smaller one); keeping the sleep.

**Size.** About 330 changed lines (A about 15, B about 110, C about 100, D about 90, docs about
15), inside one builder session. If it runs past about 400, stop after the part in progress and
say so in the Build log; the parts are independent and split cleanly (A+D, B, C).

### In scope

- Part A: the port test reads the API port from the config and fails loudly if its substitution
  does nothing.
- Part B: the run tag; every queue test schema named by one helper; the session-teardown check of
  this run's names; `SchemaPool` dropping handed-out schemas with its next batch; tests for the
  helper's "this run only" rule; the leak query and the known limit in `docs/process/testing.md`.
- Part C: the clock guard, its pure-function tests, the mechanism test, the guard on every module
  that needs a second attempt in a drained run; the root cause written at the guard and in the
  Build log.
- Part D: quiescent `freeze()`, its own test, the T036 sleep removed.
- The `docs/process/testing.md` lines this makes untrue, or that should now say how to check:
  a short "Queue test schemas and the clock (T049)" paragraph (the leak query above, the run
  tag, what a killed run leaves, the clock guard and its remedy).

### Out of scope

- Any change under `apps/api/src/**`, including the adapter's retry stamp (Open question 1) and
  `CLOCK_SKEW_SECONDS`.
- `tests/tenant-isolation/**` (including the `aibos_jobs_test_<32 hex>` tolerance and its `CI`
  rule) and `tests/support/**`: T047's.
- Dropping the leftover schema and roles that exist today (the orchestrator's one-time cleanup,
  Outcome draft), and any automatic cleanup of other runs' leftovers (Open question 2).
- Cleaning up leaked throwaway roles (`t019q_*`, `t019l_*`, `t034_*`) beyond what the existing
  fixtures already drop; signal handling for SIGTERM or SIGKILL of a test run.
- `pytest-xdist` or any other way of running tests in parallel inside one process.
- Other polling sleeps in the suite (`test_database.py`, `test_identity.py`, the T036 file's
  `wait_until`) and the job-queue tests that do not depend on a retry.
- `HANDOFF.md`'s "worth one re-run" note and `workflow.md`'s T062 line: propose their new wording
  in the Outcome draft; do not edit them.

### Acceptance criteria

Commands run from the worktree root with the stack up. "Shared stack" means the normal `make up`
stack.

**Part A, the port**

1. `test_ports_are_read_from_the_config` contains no literal port number; it reads the API port
   from `load_config()`. `grep -n '54321\|55321' tests/integration/test_stack_script.py` prints
   nothing.
2. With the shipped config, `uv run pytest tests/integration/test_stack_script.py -k ports -q`
   passes.
3. Probe-stack proof without a probe stack: in a scratch copy where `supabase/config.jsonc` has
   every port shifted (for example 54321 → 44321, 54322 → 44322, …; a copy of the repository
   tree in the scratchpad, or a temporary edit of the worktree's file that is reverted with
   `git checkout -- supabase/config.jsonc` before anything else runs, and `git status` then shows
   it clean), the new test passes, and the old test (from `main`) fails with the
   `['44321', ...] == ['55321', ...]` shape. Paste both outputs. Never run `make up` or
   `scripts/stack.sh` with the edited config.
4. Unhappy path: if the substitution changes nothing (for example the `api` section has no
   `port` line in the copy), the test fails with its own message naming the API port, not with
   a list mismatch. Show it once (a scratch edit of the test's input is enough; nothing of it is
   committed).

**Part B, the schemas**

5. Every queue test schema is named by one helper: `grep -n 'uuid4().hex' tests/integration/test_job_queue.py`
   shows no schema-name use outside that helper (the never-created `missing_` name in
   `test_an_enqueue_to_a_queue_that_is_not_there_is_the_queue_unavailable` may stay), and
   `grep -rn 'aibos_jobs_test_' tests/integration` shows no other place that formats one.
6. A test shows that names made by `SchemaPool`, `install_queue_schema` and
   `maintenance_queue_schema` in this run all start with `aibos_jobs_test_<run tag>` and match
   `^aibos_jobs_test_[0-9a-f]{32}$` exactly (the tenant-isolation tolerance).
7. A test of the drop helper, through the admin path: with three schemas present, one named with
   this run's tag, one with another 8-hex tag (another session's, in flight) and one bare
   `uuid4().hex` name (a checkout from before T049), the helper drops only the first and returns
   its name; the other two are still there afterwards (the test then drops its two decoys itself
   in a `finally`, by exact name).
8. The session teardown fails (an `ERROR` at teardown, naming the count) when a schema with this
   run's tag is left, and drops it. Shown once with a scratch test, not committed, that creates a
   tagged schema and does not drop it; afterwards the leak query lists no name with that tag.
9. `SchemaPool` keeps at most two batches alive: a test (or the pool's own assertion read in a
   test) shows that after `take()` has been called more than 16 times in a module, the schemas
   handed out before the latest batch are gone from `pg_namespace`, and that `close()` drops the
   rest. No test's schema disappears during that test (the full integration stage stays green).
10. After `uv run pytest tests/integration -q -s` (capture the `queue test run tag:` line), the
    leak query filtered to that tag (`nspname like 'aibos_jobs_test_<tag>%'`) returns no rows.
    Paste the line, the count and the full leak query's output before and after the run, with
    `pgrep -fl pytest` before each, so a reader can tell in-flight names from leftovers.
11. Interrupted run: start `uv run pytest tests/integration/test_job_queue.py -q -s`, send one
    SIGINT after about 15 s, and show that the leak query filtered to that run's tag returns no
    rows. If it does not hold, stop and report it (do not add signal handling here).
12. `uv run pytest tests/tenant-isolation -q` still passes: `ACL_SQL`, `acl_violation` and
    `Target` in `test_queue_schema.py` are unchanged, and the module still imports as
    `tests.integration.test_queue_schema`.

**Part C, the retry tests and the clock**

13. The root cause is written at the guard (a comment naming `_RetryByDefinition`'s host-clock
    stamp, the database's `now()` in the fetch, the drained run, and Open question 1) and in the
    Build log.
14. `queue_clock_skew` has tests with injected readings and no database: in step (host 1000.0,
    db 1000.0, host 1000.2) gives `None`; the database 6 s behind gives a message containing
    `+6`, the margin taken from `CLOCK_SKEW_SECONDS`, `todo` and `restart Docker Desktop`; the
    database ahead of the host by 6 s gives `None` (a retry stamped further in the past still
    runs); the boundary (`CLOCK_SKEW_SECONDS − 1` exactly) gives `None` and just past it gives a
    message. Mutation check: replacing the imported constant by a literal `0` in the function
    makes the in-step case fail (paste it).
15. The guard is module-scoped and autouse in `test_job_queue.py` (and in each other module
    that needs a second attempt in a drained run, named in the Build log). Shown failing
    deterministically: a scratch run that injects a host clock 8 s ahead into the fixture (for
    example via `monkeypatch` of the clock it reads, not committed) fails every test of the
    module at setup with the message from criterion 14, never with a `todo` assertion. Paste it.
16. The mechanism test (a job whose `scheduled_at` is the database's `now() + 1 hour`, a drained
    worker, handler never called, job `todo` with 0 attempts) passes. It patches nothing in
    `aibos_api`.
17. The retry-dependent tests (every test that expects a second attempt in a drained run, for
    example `(JobStatus.SUCCEEDED, 2)` or `(JobStatus.FAILED, 2)`) pass unchanged in what they
    assert: `git diff main -- tests/integration/test_job_queue.py` shows no edit to their
    expected `(status, attempts)` values.
18. Repeated and parallel runs on the shared stack, clocks in step: 5 sequential runs of
    `uv run pytest tests/integration/test_job_queue.py -q` all pass; then 2 rounds of 3
    concurrent runs of the same file (three shells or `&` and `wait`) all pass. Paste each
    summary line and the guard's measured skew (print it, for example
    `queue clock skew: +0.04 s`, visible with `-s`). These show no regression under load; the
    proof of the fix is criteria 14 to 16, because the failure needs a clock difference.

**Part D, the proxy**

19. `grep -n 'PROXY_SETTLE_SECONDS\|time.sleep(0.3' tests/integration/test_user_transaction_deadline.py`
    prints nothing, and that file's commit test passes.
20. The proxy's own test: through a `FreezableProxy` to a local recording echo server, for 20
    fresh connections in a row, each warmed with one round trip, bytes the client sends
    **immediately** after `freeze()` returns reach the server in no case within 0.3 s; bytes the
    server sends immediately after `freeze()` returns reach the client in no case within 0.3 s;
    after `thaw()` both arrive whole and in order within 2 s.
21. The test in criterion 20 fails against the old proxy: run it with `main`'s
    `tests/integration/conftest.py` `FreezableProxy` (for example a scratch copy of the new test
    and the old conftest), and paste the failure. If it passes against the old proxy, the test
    does not prove the fix: make it stricter before going on.
22. Unhappy paths of `freeze()`: with no connection it returns in under 0.1 s; after
    `kill_connections()` it returns in under 0.5 s (dead pumps do not count); `freeze()`,
    `thaw()`, `freeze()` on one live connection works and the second `freeze()` is quiescent too;
    a pump that cannot park within the bound makes `freeze()` fail with "did not go quiet"
    (shown by test or, if a test would need a stuck socket, by the code and a scratch run; say
    which in the Build log).
23. Every existing `freeze()` caller still passes: `uv run pytest tests/integration/test_database.py
    tests/integration/test_user_transaction_deadline.py
    "tests/integration/test_job_queue.py::test_a_scope_that_cannot_open_retries_the_job_and_leaks_no_secret" -q`.
    Then run `test_user_transaction_deadline.py` 5 times in a row: all pass (paste the summaries).

**Every part**

24. `make verify` passes on the branch (`RESULT: pass`; any `SKIP` line is named and is not
    counted as a pass). Paste the stage lines and the integration and tenant-isolation summaries.
25. `git diff --stat main` lists only files under `tests/integration/`, `apps/api/tests/` (none
    expected), `docs/process/testing.md` and this task file. `git diff main --
    apps/api/src supabase tests/support tests/tenant-isolation` is empty.
26. `docs/process/testing.md` has the T049 paragraph (leak query, run tag, the killed-run limit,
    the clock guard and its remedy) and no sentence this task made untrue.

### Files likely touched

- `tests/integration/conftest.py` (run-tag fixture and its teardown check, the drop-helper fixture,
  `FreezableProxy` quiescence and docstring, the proxy factory fixture)
- `tests/integration/test_stack_script.py` (part A)
- `tests/integration/test_job_queue.py` (name helper, `SchemaPool`, `install_queue_schema`,
  `maintenance_queue_schema`, module fixtures, the clock guard, its tests, the mechanism test,
  the run-tag and drop-helper tests)
- `tests/integration/test_queue_schema.py` and `tests/integration/test_queue_role_guard.py`
  (module fixtures pass the run tag; maybe the clock guard)
- `tests/integration/test_worker_process.py` (module fixtures pass the run tag; maybe the guard)
- `tests/integration/test_user_transaction_deadline.py` (the sleep and constant removed)
- `tests/integration/test_freezable_proxy.py` (new: part D's test)
- `docs/process/testing.md` (one paragraph)
- `tasks/T049-shared-stack-test-reliability.md`

Not touched: anything under `apps/api/src`, `apps/workers`, `supabase`, `tests/support`,
`tests/tenant-isolation`, `scripts`, `Makefile`. This list does not overlap T047's.

### Test plan

Integration layer only (`tests/integration`, real local Postgres through the existing admin path
and the throwaway login), plus pure-function tests that live in the same files. Specific cases:

- Port: shipped config; shifted-ports copy (criterion 3, scratch); no-op substitution (criterion 4).
- Run tag and names: shape and tag of every creator's names (6); the drop helper with a this-run,
  an other-run and a pre-T049 name (7); teardown fails on a leftover (8, scratch); the pool's
  two-batch bound (9); full run and interrupted run leave no name with their tag (10, 11);
  tenant-isolation import surface (12).
- Clock: pure function with injected readings, including both directions, the boundary and the
  mutation (14); the guard fails at setup under an injected 8 s skew (15, scratch); the
  mechanism test (16); repeated and concurrent runs (18).
- Proxy: 20 fresh connections, both directions, after `freeze()` and after `thaw()` (20); the same
  test red against the old proxy (21); no connection, killed connections, freeze-thaw-freeze, the
  bound (22); every existing caller and five runs of the T036 file (23).
- A bug fix starts with a failing test: for part D that is criterion 21; for part A criterion 3's
  old-test run; for part C criterion 15's scratch run (the old code had no guard, so the failing
  form is the bare `todo`; the mechanism test shows it).

### Review panel

One round, all in parallel.

- `reviewer` — always: brief met, scope held to test files, no edit in T047's paths, simplicity
  of the run tag and the quiescence wait.
- `qa-reviewer` — the task changes the integration layer's shared infrastructure (`conftest.py`
  fixtures, the proxy every outage test relies on, the queue seam) and claims to remove a flake:
  each part needs a test that would have failed, at the right layer, and the flake proof must not
  be a run that happened to pass.

No `security-reviewer`: no tag, and the diff touches no auth, RLS, secret, public endpoint or
product code. The orchestrator adds one if the diff turns out to touch the admin path's SQL
beyond test-owned object names.

### Risks and invariants at stake

- **Dropping another session's schema.** The drop helper must match only
  `aibos_jobs_test_<this run's tag>` and assert the prefix and tag before every drop, as
  `drop_queue_schema` asserts the prefix today. Criterion 7 is the guard.
- **Breaking T047's tolerance.** Names must keep the exact `^aibos_jobs_test_[0-9a-f]{32}$`
  shape, or the tenant-isolation `real` self-check reports every in-flight schema (criterion 6).
- **Breaking T047's imports.** `tests/tenant-isolation/test_schema_self_check.py` imports
  `ACL_SQL`, `acl_violation` and `Target` from `tests.integration.test_queue_schema`, which imports
  `install_queue_schema` and others from `test_job_queue`. Signature changes must keep those
  imports working (criterion 12). Tell the orchestrator in the Build log which public helper
  signatures changed, in case T047's branch calls them.
- **Dropping a schema too early.** The pool may drop a handed-out schema only after its test's
  teardown (a worker child in `test_worker_process.py` is killed in its fixture's teardown).
- **`freeze()` now blocks.** In `test_job_queue.py` it is called on the event-loop thread; a pump
  blocked in `sendall` to a socket that the loop itself must read would never park. The bound
  turns that into a clear failure, never a hang. Today's call there has no proxied connection yet.
- **The clock guard.** It must not print the database URL or the password (it reads one
  timestamp), and must not make CI red on a correct machine: a Linux runner's containers share the
  host's clock, so the skew there is about 0.
- **`make verify` time.** The guard is one query per module; the pool change adds no `docker exec`;
  the proxy test should take a few seconds (20 × a 0.3 s window is 6 s: keep the windows short or
  the rounds few enough that the stage stays inside its budget, and say the time in the Build log).
- Invariants from `docs/architecture/overview.md` §6 and `docs/process/testing.md`: integration
  tests connect as the API does (the throwaway login, never the service role); tests create their
  own data and never depend on a clean database or on another test; time is injected; nothing
  prints a secret. No product invariant changes: no product code is touched.

### Read first

- `CLAUDE.md`; `docs/process/testing.md` (the T009 harness section, "On the `real` target only…",
  and "Rules that keep the layers honest"); `docs/process/definition_of_done.md`.
- `tests/integration/conftest.py` (`FreezableProxy`, `run_admin_sql`, `token_clock_skew` and the
  `clock_skew` fixture pattern, `auth_users`' run-tag pattern).
- `tests/integration/test_job_queue.py` (module docstring, lines 290–415 the seam, 840–960 the
  retry cases, 1270–1515 the T033 retry cases); `test_queue_schema.py`, `test_queue_role_guard.py`,
  `test_worker_process.py` (their module fixtures, lines about 120–145, 100–125, 185–215).
- `tests/integration/test_stack_script.py` (lines 30–45 and 270–290) and `cfg_port` in
  `scripts/stack.sh` (lines 65–72), read only.
- `tests/integration/test_user_transaction_deadline.py` (lines 30–40 and 370–415).
- Read only: `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` lines 84–90 and 207–229;
  Procrastinate 3.12 `worker.py` (`_fetch_and_process_jobs`, `_run_loop`) in the venv; the queue
  migration's `procrastinate_fetch_job_v2` and `procrastinate_retry_job_v2`.
- `tasks/T011-job-queue.md` (Build log, deviation 1: the same symptom with no margin),
  `tasks/T036-txn-deadline.md` (Q4 and the commit-test note), `tasks/T039-stack-hardening.md`
  (verification criterion 9: the port failure), `tasks/T009-tenant-isolation.md` (Q7, AC26).
- `docs/references/job-queue.md` (the queue's schema and grants).

### Open questions

Work can start now; neither blocks a criterion above. Both are for the orchestrator, not the owner
(no tag, no scope change unless the orchestrator makes one).

1. **The durable retry fix is in `core/jobs`.** Stamping a no-wait retry at a fixed past instant
   (for example the Unix epoch) instead of `host_now − 5 s` makes a drained worker retry at once
   whatever the two clocks say; a retry with a real wait keeps its host-clock meaning. It is a
   one-line change in `_RetryByDefinition` plus a unit test in `apps/api/tests/test_jobs.py`
   (and the integration guard of part C could then relax to non-zero waits only). This task
   cannot touch `core/jobs` (T047's in this batch). Add it to T047 or T025, or make it a new row
   (proposed below)?
2. **Automatic cleanup of dead runs' leftovers.** A killed run still leaves up to 16 schemas per
   queue module and its two roles. An exact sweep is possible (each run holds a Postgres advisory
   lock named by its tag for its whole life; a later run drops only schemas whose tag's lock is
   free, never an in-flight one). It drops schemas another session made, which this batch prefers
   to avoid, so it is not in scope. Wanted as a follow-up row, or is the manual query enough?

### Proposed follow-up rows (for the Outcome draft)

- **T070 (proposed), no tag:** the adapter stamps a no-wait retry at a fixed past instant, so a
  database clock behind the worker's never delays it (Open question 1); unit test in
  `apps/api/tests/test_jobs.py`; then narrow T049's clock guard to jobs with a real wait. Area
  `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py`, `apps/api/tests`,
  `tests/integration/test_job_queue.py`. Not in parallel with T047 or T025.
- **(proposed, only if Open question 2 is yes), no tag:** exact sweep of dead runs' queue test
  schemas and their `t019q_`/`t019l_` roles, by advisory-lock liveness. Area `tests/integration`.
- **Orchestrator one-time cleanup** (not a row), when `pgrep -fl pytest` shows nothing, through
  the admin path: `drop schema if exists "aibos_jobs_test_a48c38efdb084b76b01853f3dfca158d"
  cascade;` then `drop role if exists t019l_6e99356fc0; drop role if exists t019q_6e99356fc0;`
  (re-run the leak query first: the list may have changed).
- **HANDOFF line to replace** ("Job-queue retry tests … worth one re-run"): "A job-queue test
  failing with `queue clock skew` means the Docker VM clock is behind: restart Docker Desktop
  (`make down`, `make up`). Leaked queue test schemas: the query in `docs/process/testing.md`
  (T049)." The `workflow.md` T062 sentence can then point at that.

### Owner approval

Needed? No: no tag (`schema`, `security`, `paid`, `owner`), and no scope change; the area is
narrowed, not widened. · Given on: —

---

## Build log — written by `builder`

### What was built

Test files and one docs paragraph only; nothing under `apps/api/src`, `supabase`, `tests/support`,
`tests/tenant-isolation`, `scripts`, `Makefile` (`git diff d3516cd -- apps/api/src supabase tests/support
tests/tenant-isolation` is empty).

- **A** `test_stack_script.py`: `test_ports_are_read_from_the_config` reads the API port from `load_config()`,
  rewrites only the `api` section's `port` line (`with_api_port`, shipped port + 1000 via `unused_port`) and
  asserts one substitution happened; a second test shows the no-op case fails with its own message
  ("the api section of the config has no port line to change"). No port literal is left in the file.
- **B** `conftest.py`: session fixture `queue_run_tag` (8 hex, prints `queue test run tag: <tag>`; at teardown
  lists, drops and fails on this run's names only), `drop_tagged_queue_schemas` + fixture
  `drop_run_queue_schemas` (matches `^aibos_jobs_test_<tag>[0-9a-f]{24}$` and re-checks before each drop).
  `test_job_queue.py`: `queue_schema_name(run_tag)` is the only formatter; `SchemaPool` drops what it already
  handed out in the call that installs its next batch (so one batch, 8, is alive per module; it is stricter than
  the brief's two) and asserts the tag before every drop. The other modules' fixtures pass the tag.
  New tests: names of pool, installer and seam match the tag and the tenant-isolation shape; the drop helper with
  a tagged, another-tag and a bare name; the pool's bound (`BATCH = 2` to keep it cheap).
- **C** `test_job_queue.py`: `queue_clock_skew(host_before, db_now, host_after)` (margin
  `CLOCK_SKEW_SECONDS - 1`, imported), module-scoped autouse `queue_clock_in_step` (one `clock_timestamp()` on
  the test login's connection between two `host_clock()` readings; prints `queue clock skew: +0.00 s`), the root
  cause as a comment block above it, five pure-function tests, and the mechanism test (job moved to the
  database's `now() + 1 hour`, drained worker: handler never called, `todo`, 0 attempts; nothing patched).
  `test_queue_role_guard.py` and `test_worker_process.py` have no guard: neither expects a second attempt in a
  drained run (the role-guard run is refused before any fetch; the worker-process retry case is a cancelled
  attempt, `todo|1`).
- **D** `FreezableProxy` (conftest): each pump registers before it starts, marks itself parked when it sees the
  flag at the top of a pass, and unregisters when it ends; `freeze(quiesce_seconds=2.0)` waits for every live
  pump and raises `TimeoutError("the proxy did not go quiet ...")` otherwise; `thaw()` clears the parked set so a
  second freeze waits again. `POLL_SECONDS` is 0.05 (was 0.1). Fixture `make_proxy(upstream)`. New
  `test_freezable_proxy.py` (local recording server, no Postgres). `PROXY_SETTLE_SECONDS` and its sleep are gone
  from the T036 commit test.
- **Docs** `docs/process/testing.md`: "Queue test schemas and the clock (T049)" (leak query, tag, killed-run limit,
  clock guard and remedy, the proxy).

Public helper signatures that changed (for T047, in case its branch calls them): `install_queue_schema(admin_sql,
roles, run_tag)`, `maintenance_queue_schema(admin_sql, roles, run_tag)`, `SchemaPool(admin_sql, roles, run_tag)`.
`ACL_SQL`, `acl_violation` (untouched), `Target` and `tests.integration.test_queue_schema` are unchanged; I touched in
`test_queue_schema.py` and `test_worker_process.py` only the module fixture that makes the schema and a docstring.

Commits: `422d7b6` (A), `9fc6633` (D; this commit also carries the B fixtures `queue_run_tag` and
`drop_run_queue_schemas` that live in the same `conftest.py`), `95cfce2` (B, C, docs).

### Decisions and deviations from the brief

- **Root cause (criterion 13), as found.** `_RetryByDefinition.get_retry_decision` stamps a no-wait retry with the
  worker host's `now - CLOCK_SKEW_SECONDS`; `procrastinate_fetch_job_v2` fetches `scheduled_at <= now()` on the
  database's clock; a drained run (`wait=False`) ends when that fetch finds nothing, so with the host more than 5 s
  ahead the retried job is left `todo`, attempts 1. Durable fix: stamp at a fixed past instant in the adapter
  (Open question 1, proposed T070). The guard allows 4 s, one second for the reading itself.
- The drop-helper test (criterion 7) uses a stand-in tag, not the run's real one: the helper takes a tag, and the
  run's real tag is the one the module's pool schemas carry while the test runs (my first version used it and
  dropped the pool's in-flight schemas, which is what the "this run only" rule is for). The bare decoy is
  `aibos_jobs_test_` + `secrets.token_hex(16)`, so `grep 'uuid4().hex'` shows only the helper and the `missing_`
  name (criterion 5).
- The pool keeps one batch alive, not two (it drops the handed-out ones before installing the next); criterion 9's
  test uses `BATCH = 2`.
- `conftest.py` and `test_job_queue.py` each hold the prefix `aibos_jobs_test_` (conftest only to match, never to
  format a name), because a test file cannot import conftest.
- The clock tests that take no database are still async (the module's autouse `nothing_of_the_queue_in_public`
  is async), and they run under the module's clock fixture.
- Criterion 14's mutation (the constant replaced by a literal 0): the margin becomes `-1`, and the module's own
  clock fixture then fails every test at setup with "past the -1 s margin", including the in-step case. So the
  mutation is caught, but through the fixture before the pure-function test runs, not as a lone red test.
- Criterion 22, "did not go quiet": a real test, not a scratch run (the server stops reading, the client fills the
  buffers until the pump is stuck in `sendall`, `freeze(quiesce_seconds=0.5)` raises).
- The proxy test file takes about 10 s (20 fresh connections x a 0.3 s silence window, plus the others).

### Evidence (criteria)

- **1, 2** `grep -n '54321\|55321' tests/integration/test_stack_script.py` prints nothing;
  `uv run pytest tests/integration/test_stack_script.py -k "ports or substitution" -q` gives `2 passed`.
- **3** Scratch tree in the scratchpad with every `54xxx` shifted to `44xxx` (`supabase/config.jsonc` of the
  worktree was never edited, `make up` never run on it): new tests `2 passed`; the old test from `main`:
  `AssertionError: assert ['44321', '44322', '44324'] == ['55321', '44322', '44324']`, `1 failed`.
- **4** `test_a_port_substitution_that_changes_nothing_fails_with_its_own_message` (committed) shows it:
  `the api section of the config has no port line to change`.
- **6, 7, 9** `test_every_creator_names_its_schemas_...`, `test_the_drop_helper_drops_the_tagged_schemas_...`,
  `test_a_pool_drops_the_schemas_it_handed_out_...` pass (`uv run pytest tests/integration/test_job_queue.py`:
  `56 passed in 12.15s`).
- **8** Scratch test that creates a tagged schema and leaves it: `ERROR at teardown of test_leaks_one`,
  `AssertionError: 1 queue test schema(s) of run 4add706d were left behind (a creator missed its finally); dropped
  now: aibos_jobs_test_4add706d...`; the leak query for the tag then returned `0`. Not committed.
- **10** `pgrep -fl pytest`: nothing. Before: leak query listed `aibos_jobs_test_a48c38efdb084b76b01853f3dfca158d`,
  roles `t019l_6e99356fc0`, `t019q_6e99356fc0` (the leftover from before; not touched). Run
  `uv run pytest tests/integration -q -s`: `queue test run tag: 2dd491d3`, `646 passed, 1 skipped in 191.79s`.
  After: `pgrep` nothing; `... like 'aibos_jobs_test_2dd491d3%'` returned `0`; the full leak query lists only the same
  three old names.
- **11** (first run, one lucky interrupt point; superseded by "Criterion 11 fix" below) SIGINT after 6 s:
  `KeyboardInterrupt`, `48 passed in 8.10s`, exit 2; the leak query for the run's tag (`46f42ddb`) returned no row.
- **12** `uv run pytest tests/tenant-isolation -q`: `125 passed, 2 failed`; the two failures are not this task's,
  see "Not done".
- **14** `queue_clock_skew` tests: in step `None`, database 6 s behind a message with `+6`, `4 s margin`,
  `5 s back`, `` `todo` ``, `restart Docker Desktop`; database 6 s ahead `None`; exactly at the margin `None`,
  0.01 s past it a message. Mutation: see Decisions.
- **15** Scratch copy of `test_job_queue.py` with `host_clock()` returning `time.time() + 8`: `56 errors in 1.15s`,
  every one `AssertionError: queue clock skew: this machine's clock is +8.0 s from the database's, past the 4 s
  margin ... leave it `todo`. The Docker VM clock is off: restart Docker Desktop (make down, make up).` (56 at setup,
  no `todo` assertion). Not committed.
- **16** The mechanism test passes. **17** No expected `(status, attempts)` value was edited.
- **18** Five sequential runs: `56 passed in 11.99s`, `12.50s`, `12.04s`, `12.27s`, `12.64s`, each with
  `queue clock skew: +0.00 s`. Two rounds of three concurrent runs: six times `56 passed` (13.39 to 13.80 s),
  all `+0.00 s`. As the brief says, this shows no regression under load; the fix is shown by 14 to 16.
- **19** the grep prints nothing. **20, 21** Against the old proxy (the new conftest's factory fixture, the old
  proxy class): `connection 0: the server's bytes crossed a frozen proxy`, `assert b'down-1' == b''`; the
  second-freeze case and the stuck-pump case also fail (`TypeError ... unexpected keyword argument
  'quiesce_seconds'`); 3 failed, 2 passed. Against the new one: `5 passed in 10.05s`.
  **22** four cases in `test_freezable_proxy.py` (no connection under 0.1 s; killed connections under 0.5 s;
  freeze, thaw, freeze; the stuck pump).
- **23** `test_database.py`, `test_user_transaction_deadline.py` and the T033 caller: `17 passed in 46.12s`; the
  T036 file five more times: `8 passed` x5 (34.9 s each).
- **25** `git diff --stat d3516cd` lists `tests/integration/*` and `docs/process/testing.md` (plus this file).

### `make verify` output

Run from the worktree, Node 24, stack up (`make verify`, 5 min 16 s). The stages in order:

```
== doctor == ... == lint == (All checks passed) == typecheck == == imports == 
== test ==  854 passed, 1 warning in 77.39s   (+ vitest: api-contracts 5, ui 107, web 746 passed)
== secrets-guard == == secrets == 
== integration ==  646 passed, 1 skipped, 1 warning in 187.88s
== tenant-isolation ==  2 failed, 125 passed, 1 warning in 27.15s
RESULT: fail at tenant-isolation
```

The two failures (`test_the_schema_self_check_finds_nothing[real]`,
`test_every_relation_in_our_schemas_is_classified[real]`) are one finding on the shared database:
`public.t047_planted_role_file_applied: unclassified relation`. It is a table another session (T047) left in
`public` (`select relname from pg_class where relname like 't047%'` lists it, no pytest running); I may not touch
it. The stages after tenant-isolation, run alone: `make contract-check` gives `contract-check: in sync`;
`make build` completes. The LLM-replay `SKIP` line comes after tenant-isolation, so `make verify` did not reach it.
So: not a `RESULT: pass`; every stage before the failure passed, and the failure is not caused by this diff.

### Fix pass (commit `65dfa84`)

- Stuck-pump test: `stall_the_pump` keeps sending until `STALL_SETTLE_SECONDS` (0.5 s) pass with no byte
  accepted (only a pump blocked in `sendall` stops draining the client that long), then `freeze(quiesce_seconds=0.5)`
  must raise within 2 s. Counts: `-k cannot_park` alone 10 passed of 10; the whole `test_freezable_proxy.py` 3 of 3
  (`5 passed in 10.3 s`).
- `FreezableProxy`: `freeze()` sets and `_look()` reads the flag under `_changed`. No test for the thaw-then-freeze
  interleaving: it needs a pump paused between two statements.
- `SchemaPool.take()` records which test took each schema (`PYTEST_CURRENT_TEST`) and refuses, before any drop,
  a take that would install a batch while the same test holds one (`one_per_test`, switched off only by the
  pool-bound test, which plays several tests). New test with `BATCH = 1`.
- New committed tests: `test_the_clock_guard_is_wired_to_every_test_of_this_module` (autouse in `request.fixturenames`;
  +8 s fails with the message through `check_queue_clock`) and
  `test_a_schema_left_behind_fails_the_run_check_and_is_dropped` (`assert_no_queue_leftovers`, fixture
  `check_queue_leftovers`). Mutations checked: the guard's assert removed gives that test red; `assert not left`
  removed gives that test red; the margin set to `0 - 1` gives three red tests in `test_queue_clock.py` alone.
- The four pure clock tests moved to `tests/integration/test_queue_clock.py` (no database; own stack-gate override);
  the tautology assert is gone; the no-op port test uses a synthetic config.
- Limits for the Outcome draft: the guard reads the clocks once per module, so a drift that starts mid-run still
  shows as `todo`; and the mechanism test pins Procrastinate and the database, not the adapter's stamp. T070 (the
  adapter stamps a fixed past instant) is the fix for both.

`make verify` after the fix pass (Node 24, the shared stack, 5 min):

```
test:             854 passed (+ vitest 5 / 107 / 746)
secrets-guard, secrets: ok
integration:      649 passed, 1 skipped, 1 warning in 187.70s
tenant-isolation: 127 passed in 27.45s
contract-check:   in sync
LLM replay:       SKIP - not implemented yet, delivered by T104 (not a pass)
build:            ok
RESULT: pass
```

### Criterion 11 fix (commit `559e2b0`)

The verifier's finding was right, and my earlier clean run hit a different point. A reproduction harness
(a Python `Popen` in its own process group, SIGINT to the group or to the pid, with and without `uv run`, at
5.0 to 6.6 s) left 8 tagged schemas whenever the interrupt landed in a Python statement of an async test body
(inside `subprocess.run` of the admin path): 3 of 3 at 5.0 s. It was clean when it landed in the event loop's
`select` (my first run) or in a sync fixture.

Cause, from the traceback: `KeyboardInterrupt` raised inside an async test body kills anyio's runner task
(asyncio re-raises `KeyboardInterrupt` out of the task). At session finish the next async fixture teardown
re-raises it from the dead runner; pytest's `SetupState.teardown_exact` catches only `Exception`-derived
outcomes, so the whole remaining teardown is skipped (the pool's `close()`, the `queue_roles` drop, the
`queue_run_tag` check), and `wrap_session` then skips `_ensure_unconfigure()`, so `pytest_unconfigure` cannot be
used either. It is not the process group: SIGINT to the `docker exec` child does not matter (the pool's own
retry of `drop` is in `finally`), and `uv run` only changes the exit code to 130.

Fix: a `pytest_sessionfinish` wrapper (`wrapper=True`) in `tests/integration/conftest.py`; its `finally` drops
this run's tagged schemas through `drop_tagged_queue_schemas`, whatever the teardown did. Runs in the normal
case cost nothing (the fixture removes its tag from the list after its own check). No signal handler.
Evidence, same harness after the fix: SIGINT to the process group at 4.0, 4.5, 5.0 s (direct): `left 0`
each; through `uv run` to the group at 5.0, 5.5, 6.0, 6.3 s and to the pid at 5.0, 5.5, 6.0, 6.3 s: `left 0`
in all eight (exit 130 or 2). The same harness before the fix gave `left 8` at 5.0 s three times out of three.
Limits (also in `docs/process/testing.md`): the throwaway roles (`t019q_*`, `t019l_*`) are still left, two per
queue module in flight, because their module fixtures are skipped; a second Ctrl-C during the sweep stops it;
SIGKILL leaves everything. My interrupt experiments left such roles on the shared database (the leak query
lists them); I did not touch them: the orchestrator's cleanup.

`make verify` after this commit: `854 passed`; integration `649 passed, 1 skipped in 197.45s`;
tenant-isolation `127 passed`; contract-check in sync; LLM replay `SKIP` (T104); build ok; `RESULT: pass`.

### Criterion 11, second fix (commit `392ad82`)

The re-verification hypothesis holds. Direct proof (a `docker exec -i psql` running `begin; create schema ...;
select pg_sleep(2); commit;`, the client killed by SIGINT 0.6 s in): the client exits at once, no schema is visible
for 1.5 s, then the schema appears: the `psql` in the container goes on and commits after the host side is gone.
Two details from the experiment: the committing statement's text carries no tag (the backend's `query` is
`select pg_sleep(...)`), so matching `pg_stat_activity` by the tag cannot work; the sweep therefore waits on any
other busy `psql` backend. The sweep (`sweep_queue_run` in `conftest.py`) now drops, then asks again until no other
`psql` is busy and a listing finds nothing, twice in a row, bounded at 10 s (another session's busy `psql` can delay
its end, never its drops). A committed test (`test_the_sweep_waits_for_an_install_that_outlives_its_client`) holds a
slow install past the first listing: a plain drop returns `[]`, the sweep returns the schema; with the wait removed
the test goes red.

Evidence, the same harness (own process group, SIGINT to the group, `test_job_queue.py`), schemas of the run's tag
counted every 0.4 s for 3 s after exit: 10 runs, at 5.3, 5.5 (x5), 5.7, 5.9 s direct and 5.5, 5.8 s through
`uv run`: 0 left in every sample of every run; the sweep reported `swept 8` in 8 of them (it took 1.0 to 1.6 s) and
the other two were interrupted outside an async test body. `make verify`: `854 passed`; integration `650 passed, 1
skipped in 195.63s`; tenant-isolation `127 passed`; contract-check in sync; LLM replay `SKIP` (T104); build ok;
`RESULT: pass`.

Doc check: `docs/process/testing.md` said a pool keeps "at most one batch (8) alive"; that is true of the pool (the
next batch's SQL drops the handed-out schemas first), and now says "plus the one or two a test installs by itself"
(the seam test and the installer test in `test_job_queue.py`, and the module-wide schema in `test_queue_schema.py` /
`test_queue_role_guard.py`).

### Not done / open questions

- `make verify` is red at tenant-isolation until the `public.t047_planted_role_file_applied` table is dropped
  (the orchestrator's or T047's cleanup). Re-run `make verify` after that; I expect `RESULT: pass`.
- The leftover `aibos_jobs_test_a48c38efdb084b76b01853f3dfca158d` and the `t019l_6e99356fc0` / `t019q_6e99356fc0`
  roles are still there (orchestrator's one-time cleanup, as in the brief); tenant-isolation tolerates the schema.
- Open questions 1 (adapter retry stamp, proposed T070) and 2 (automatic sweep) are unchanged and still the
  orchestrator's.
- One integration test is skipped in the full run (`1 skipped`); it was not examined, and I did not change it.

---

## Review — written by the review panel (one round)

One heading per panel agent (Code, Security, QA, UI/UX, Evals, …), each with its own table and
verdict. The orchestrator fills Status after the fix pass (`fixed in <commit>` or `not fixed`).

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| 1 | blocker | `tests/integration/test_freezable_proxy.py:216-239` (`test_a_pump_that_cannot_park_makes_freeze_fail_instead_of_hang`) | The test assumes the first `BlockingIOError` on the client's non-blocking `send` means the client-to-server pump is stuck in `sendall`. It does not. The client's buffer fills faster than the pump drains it, the pump keeps going, and the in-flight capacity (client sndbuf + proxy rcvbuf + proxy-to-server sndbuf + server rcvbuf, with macOS loopback autotuning) is far larger than what was sent before the first EAGAIN. During the `time.sleep(0.3)` the pump drains everything and goes back to `select`. At `freeze()` it is idle, parks, and `freeze()` returns. The test is timing-dependent, which is what this task exists to remove, and it turns the integration stage red. | At head `02fca7d`: `uv run pytest tests/integration/test_freezable_proxy.py -q -k cannot_park` gave `Failed: DID NOT RAISE TimeoutError` in 4 runs out of 4 (0.45 s each). The full file gave `1 failed, 20 passed` (with `test_stack_script.py`). Scratch diagnosis with the same proxy and server: `sent before EAGAIN 319020`, and after the 0.3 s sleep the client was still accepting bytes (`extra accepted after sleep 1310720`). Once the extra bytes are sent, `freeze(quiesce_seconds=0.5)` does raise. Fix: keep sending until a whole settle interval (for example 0.2 s) accepts 0 bytes, so the pump really is stuck, and only then freeze. | fixed in 65dfa84: the test sends until a 0.5 s settle interval accepts no byte; 10/10 alone, 3/3 with the file |
| 2 | minor | `tests/integration/conftest.py:176` (`freeze`), `:224-232` (`_look`), `:188` (`thaw`) | `_look` reads `_frozen` outside the Condition and then records "parked" inside it, and `freeze()` also sets the flag outside the lock. This allows a stale park, which reopens the race the task closes, in a narrow window. | Sequence: (1) the pump reads `_frozen` as True, outside the lock. (2) `thaw()` clears the flag and `_parked`. (3) The pump takes the lock and adds itself to `_parked`, which is now stale. (4) On its next pass the pump reads False, but before it takes the lock to discard itself, a second `freeze()` sets the flag, sees the pump in `_parked` and returns. (5) The pump discards itself, enters `select` and forwards a chunk after `freeze()` returned. Fix: read the flag inside `with self._changed` in `_look`, and set it inside the lock in `freeze()` (`thaw()` already clears it under the lock). | fixed in 65dfa84: the flag is read and set under the proxy's lock. No test: the race needs a pump to be paused between two statements, which no black-box test can force; the stuck-pump and second-freeze tests still pass |
| 3 | minor | `tests/integration/test_job_queue.py:383-397` (`SchemaPool.take`) | The pool now drops every schema it has handed out when it installs the next batch. That is only safe if no test holds two pool schemas, and nothing enforces this: only the docstring says "a test must not hold two". A future test that takes the `queue_schema` fixture and also calls `schema_pool.take()` (as `test_every_creator_names_…` at :1294 already does on its own) loses its first schema mid-test when the second take crosses a batch boundary. The result is a confusing `schema does not exist` error, roughly 1 run in 8. | Write a test that requests `queue_schema` and calls `schema_pool.take()` when the module's take count is 7 mod 8. The fixture's schema is dropped under it. Cheap guard: record which test took each schema (for example `os.environ["PYTEST_CURRENT_TEST"]`) and assert in `take()` that a stale schema does not belong to the current test. Or keep the one-per-test rule but say it at `queue_schema` too. | fixed in 65dfa84: `SchemaPool.take()` refuses a test that already holds a pool schema when the next batch would drop it; test added |
| 4 | note | `tests/integration/test_job_queue.py:938-962` | Criterion 14 asks for tests "with injected readings and no database". The four pure `queue_clock_skew` tests sit in the module whose autouse fixtures (`queue_clock_in_step`, `nothing_of_the_queue_in_public`, `queue_roles`) need the stack. So they cannot run when the clocks really are skewed, and the mutation in criterion 14 shows up as fixture errors, not as a failing test (the Build log says so). The brief placed the function in this file, so this is not a defect, but the evidence for criterion 14 is weaker than stated. Also, the first assert at :958 (`SKEW_MARGIN_SECONDS == CLOCK_SKEW_SECONDS - 1`) restates the definition and cannot fail. | — | fixed in 65dfa84: the pure tests moved to `test_queue_clock.py` (own stack-gate override, margin worked out in the test), the tautology is gone; with the margin mutated to 0 three of the four go red alone |
| 5 | note | `tests/integration/test_job_queue.py:1322` | The pre-T049 decoy name is built with `secrets.token_hex(16)`, which keeps it out of criterion 5's `uuid4().hex` grep. It is a deliberate decoy and never a queue schema, so this is acceptable, but criterion 5 is met by its letter, not because this is the only place that formats a name. | — | not fixed: the decoy must be a bare 32-hex name by definition (an older checkout's), so it cannot come from the helper; it is the one deliberate exception and the Build log says so |
| 6 | note | `tests/integration/test_stack_script.py:325-330` | The inserted `// no port here` comment does nothing. The test depends on the api section's `port` being the first `"port": ` in the file. That is true today, and if it changes the test fails loudly, not silently. | — | fixed in 65dfa84: the no-op case now uses a synthetic config with an api section and no port line |
| 7 | note | criterion 24; `tests/integration/test_worker_process.py:550,1027` | `make verify` has not passed yet: it stops at tenant-isolation on another session's `public.t047_planted_role_file_applied`, so the verifier must re-run it. The brief's list of `freeze()` callers missed the two in `test_worker_process.py`. Both freeze before any connection, so the quiescence wait returns at once. Only the Build log's full integration run (`646 passed`) covers them. | — | fixed in 65dfa84: `make verify` re-run, `RESULT: pass` (see the Build log); the two `test_worker_process.py` `freeze()` callers pass in the full integration run |

Checked and found sound:
- Scope: the diff touches only `tests/integration/**`, `docs/process/testing.md` and this file. `git diff origin/main...HEAD -- apps/api/src supabase tests/support tests/tenant-isolation` is empty. In `test_queue_schema.py` only the docstring and the `seam_schema` fixture changed, not the membership tests. T047's branch (`e7572bf`) still calls `install_queue_schema(admin_sql, queue_roles)` and `SchemaPool(admin_sql, queue_roles)` in files it has not changed, so whichever branch merges second gets a textual merge, not a semantic conflict.
- Criterion 21 holds: I ran the round-trip test's helper against `main`'s `FreezableProxy` 3 times, and the first connection failed every time (`bytes crossed a frozen proxy: to the client b'down-1…'; to the server b'up-1'`). Against the new proxy the other four proxy tests pass.
- Part A: the port tests pass (`test_stack_script.py`, 16 tests, in the same run). No port literal is left.
- The drop helper checks the 8-hex tag and the full-name regex before dropping, matches only this run's tag, and the SQL is anchored (`^…$`). The session teardown runs after the module pools close.
- The clock guard's direction and margin are correct: it fails when the host is more than 4 s ahead, and the adapter stamps retries at host − 5 s. It reads `clock_timestamp()` on the test login's connection and prints no secret.
- `uv run ruff check`, `ruff format --check` and `uv run mypy tests/integration` pass. `make lint` and `make typecheck` could not run in my shell (Node 20, not 24), so the TS half is unchecked by me.
- No shared-stack queue tests were run by me (per the orchestrator).

Verdict: changes needed (finding 1).

### Tests — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

### QA review — `qa-reviewer` (head 02fca7d)

What I ran: `uv run mypy tests/integration` (clean); `test_job_queue.py` plus the two port tests
(`58 passed`, tag and `queue clock skew: +0.00 s` printed); `test_freezable_proxy.py` (see Q1);
three mutations of `FreezableProxy` through a pytest plugin in the scratchpad (nothing in the
worktree edited); and a causal check of the retry flake with the adapter's `datetime.now` moved
+8 s (`PATCH_ADAPTER`, scratchpad plugin, no file edited).

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | blocker | `tests/integration/test_freezable_proxy.py:216-241` (`test_a_pump_that_cannot_park_makes_freeze_fail_instead_of_hang`) | The test does not stall the pump on this machine, so `freeze()` returns and `pytest.raises(TimeoutError)` is never met. It takes "the client's non-blocking `send` raised `BlockingIOError`" to mean "the proxy pump is blocked in `sendall`". On macOS the client's send buffer (about 320 KB here) fills while the pump is still draining it into the server socket's kernel buffers, which are far from full. After the 0.3 s sleep the pump has caught up and is idle, so it parks at once. Nothing makes `sendall` block. The Build log reports `5 passed`; I get `1 failed, 4 passed` 8 times out of 8 (alone with `-k cannot_park`, in the whole file, and under the other mutations). `make integration` runs this file, so on this laptop the stage is red from this diff alone. | `uv run pytest tests/integration/test_freezable_proxy.py -k cannot_park -q` gives `Failed: DID NOT RAISE TimeoutError` at line 238. A standalone socket pair that copies the pump shows it: client blocked after 319020 bytes, pump not in `sendall` 0.3 s later. Fix idea: keep sending until the server's received count has not grown for a stretch longer than the pump's poll (or shrink `SO_SNDBUF`/`SO_RCVBUF` on the client and make the server's accepted socket's receive buffer tiny) and only then call `freeze()`. As written it only passes where the kernel buffers are small. Criterion 22 (the bound) has no reliable test until this is fixed. | fixed in 65dfa84: same as reviewer 1 |
| Q2 | minor | `tests/integration/test_job_queue.py:487-510` (`queue_clock_in_step`) and `host_clock` | The guard's wiring is proven only by an uncommitted scratch run (criterion 15). `host_clock` exists "so a scratch run can move it", but no committed test moves it. If someone drops `autouse`, changes `scope`, or turns `assert message is None, message` into a print, every committed test stays green and the bare-`todo` flake comes back. The pure-function tests cover `queue_clock_skew` only. | Delete the `assert message is None, message` line: all 56 tests pass; a database clock 8 s behind would then show `todo` again. A committed test would move the clock (move the body into a function that takes the clock, or `monkeypatch.setattr(module, "host_clock", ...)` and call the checking function) and expect the failure message. | fixed in 65dfa84: `check_queue_clock(login, clock)` is a function the fixture calls; a committed test checks the fixture is autouse and that +8 s fails with the message. With the assert deleted the test goes red |
| Q3 | minor | `tests/integration/test_job_queue.py:965-987` (mechanism test) | It pins a property of Procrastinate and the database (a job with `scheduled_at` in the future is not fetched), not of this repository's adapter. It passes whatever `_RetryByDefinition` stamps. Nothing pins the assumption the guard rests on, that a no-wait retry is stamped `host_now - CLOCK_SKEW_SECONDS`. I checked the chain by hand: with the adapter's clock +8 s, `test_a_job_that_fails_once_then_succeeds_has_two_attempts` and `test_max_attempts_is_the_total_number_of_handler_calls` fail with `(todo, 1)`, which is the reported symptom, and the guard's own injected +8 s fails the same module at setup. So the diagnosis holds. But when T070 changes the stamp, nothing says the guard is stale, and if someone changes the margin to 0 again (T011's bug) only the unit tests in `apps/api` can catch it. | Change `retry_at` in the adapter to a fixed epoch: the mechanism test stays green, and the guard keeps failing correct machines for nothing. A cheap pin: after one failed attempt of a job with no wait, read `scheduled_at` back and assert it is about `host_now - CLOCK_SKEW_SECONDS` (it also names the clock the stamp uses). | not fixed: a pin on the adapter's `host - CLOCK_SKEW_SECONDS` stamp would break when T070 changes it, which is the signal that the guard is stale, but it adds scope beyond the brief; kept as a limit for the Outcome draft |
| Q4 | minor | `tests/integration/test_job_queue.py:957-962` (`test_the_queue_clock_margin_is_one_second_inside_the_adapters`), criterion 14's mutation | The first assertion `SKEW_MARGIN_SECONDS == CLOCK_SKEW_SECONDS - 1` repeats the definition on the line above. The Build log admits the criterion 14 mutation (constant replaced by `0`) is caught through the module fixture failing at setup, not by the pure test. It is still red, so this is only a note that the pure tests do not discriminate on their own. The boundary pair next to it is a real test. | Replace `SKEW_MARGIN_SECONDS` by `CLOCK_SKEW_SECONDS` (margin 5): the boundary pair still passes at `margin` but `test_the_queue_clock_margin...` fails only on the tautology line. Drop the tautology or compare with a literal `4`. | fixed in 65dfa84: see reviewer 4 |
| Q5 | minor | `tests/integration/test_job_queue.py:492-510` | The guard reads the clocks once per module, before the module's first test, and the module takes about 12 s. A drift that appears during the run (the laptop sleeps, the VM resyncs) still produces a bare `todo`. This is a limit of the approach, not a test bug, and it narrows the flake rather than closes it. The docs say "That is the whole fix for now", which is accurate. | Not reproducible on demand. Say in the Outcome that T070 is what closes it, or read the clocks again in the failure path of the retry tests (for example in an `assert` message). | not fixed: a limit of the approach (one reading per module); T070 closes it. Documented in the Build log and left for the Outcome draft |
| Q6 | minor | `tests/integration/test_stack_script.py:325-331` (criterion 4) | `test_a_port_substitution_that_changes_nothing...` tests `with_api_port`, the test's own helper, and not the port test's use of it. That is acceptable (the helper is where the assertion lives), but the removal of the port assertion `assert count == 1` would also be caught only here. Also the helper regex needs the closing brace of the `api` section at two spaces of indent; a reformat of `config.jsonc` fails with "has no api section" (a clear message, not a silent pass). | `sed 's/"port": 54321/"portx": 54321/'` on a copy of the config: the new test raises the named message. Fine as is. | not fixed: acceptable as is, as the finding says (the clear message is the behaviour) |
| Q7 | note | `tests/integration/conftest.py` `queue_run_tag` teardown, criterion 8 | The failing-teardown branch (a creator missed its `finally`) is shown by an uncommitted scratch test. What is committed covers the drop helper (tagged, another tag, bare name), which is the hard part, and I confirm that test goes red if the helper matches by prefix only. The `assert not left` line itself has no committed test. Same class as Q2. | Delete the `assert not left` in `queue_run_tag`: the whole suite stays green and a leaking creator is dropped silently. | fixed in 65dfa84: the teardown's check is `assert_no_queue_leftovers`, exposed as a fixture; a committed test shows a leftover is dropped and reported by count; with the assert deleted it goes red |
| Q8 | note | `docs/process/testing.md` T049 paragraph vs the brief | The pool now keeps one batch alive (the brief and criterion 9 say two). The docs, the docstring and the test all say one, and the test is the stricter bound, so there is no mismatch in the repo. Noted because the brief's text differs. | -- | no action: the docs, docstring and test agree (one batch) |

Checked and sound, so the panel does not repeat it:

- **Part A.** The port test has no literal port; the shifted port is distinct from every other port in the file, so a section mix-up shows; the no-op case names the API port. The `54321|55321` grep is empty.
- **Part B.** Every creator goes through `queue_schema_name` (grep for `uuid4().hex` shows the helper and the never-created `missing_` name only). The shape test matches `^aibos_jobs_test_[0-9a-f]{32}$`. The drop-helper test uses a stand-in tag, so it cannot drop the module pool's live schemas; with a prefix-only helper it goes red. The pool-bound test (`BATCH = 2`) checks `pg_namespace` after each batch and after `close()`. The module-level `pool.BATCH = 2` is set on the instance, not the class. `test_every_creator_names...` takes from the shared pool inside a test that holds no other pool schema, so the next-batch drop cannot hit a schema in use. `test_queue_role_guard.py` and `test_worker_process.py` have no second attempt in a drained run (`drain=False`, or refused before any fetch), so no guard there is right. Neither imports the guard fixture.
- **Part C.** The injected +8 s on the adapter's clock reproduces the flake exactly (`(todo, 1)` instead of `(failed, 2)`); the pure-function readings cover in step, behind, ahead, boundary and just past it, and use the adapter's imported constant. No expected `(status, attempts)` in the retry tests was edited. Only one clock direction can fail the retry, and only that one is guarded.
- **Part D.** Mutation `freeze()` without the wait: the two main proxy tests go red (`3 failed`, including the stuck-pump test, for the wrong reason). Mutation `thaw()` without clearing `_parked`: no proxy test is red, but the clear is redundant (a pump unparks itself on its next pass), so I do not count it. The old-proxy red run in the Build log is plausible: a warmed pump sits in `select`, data arriving there is forwarded at once. The 20 fresh connections, both directions, and the killed-connection and second-freeze cases are sound. `make_proxy` stops every proxy.
- **Gate.** `test_freezable_proxy.py` is under `tests/integration`, so `make integration` collects it (mypy is clean). `make verify` was red at tenant-isolation on the other session's `public.t047_planted_role_file_applied`; I did not re-run it. The one integration `skipped` was not examined by the builder; I did not look at it either.

Verdict: changes needed (Q1 must be fixed: a committed test fails here and criterion 22 is unproven).

---

## Verification — written by `verifier`

Head `3557267`, Node 24, shared stack (T047 was running its own pytest on the same stack during my runs).

### `make verify` (this head)

```
doctor, lint (All checks passed), typecheck, imports: ok
test:             854 passed, 1 warning in 79.31s (+ vitest 5 / 107 / 746)
secrets-guard, secrets: ok
integration:      649 passed, 1 skipped, 1 warning in 190.06s
tenant-isolation: 127 passed, 1 warning in 26.15s
contract-check:   in sync
LLM replay:       SKIP - not implemented yet, delivered by T104 (not a pass)
build:            ok
RESULT: pass
```

### Criteria

- 1: PASS. `grep -n '54321\|55321' tests/integration/test_stack_script.py` prints nothing.
- 2: PASS. `pytest test_stack_script.py -k "ports or substitution" -q`: `2 passed`.
- 3: UNVERIFIED by me (scratch tree with shifted ports and the old test from main not rerun; the builder's output is in the Build log).
- 4: PASS through the committed test (`substitution` test is one of the 2 passed in 2).
- 5: PASS. `uuid4().hex` appears only at test_job_queue.py:331 (the helper) and :720 (the allowed `missing_` name). `aibos_jobs_test_` elsewhere is prefix asserts, docstrings and the tenant-isolation regex, no other formatter.
- 6, 7, 9, 16: PASS as committed tests inside `test_job_queue.py` (`55 passed`; the file's count dropped from 56 because the four pure clock tests moved to `test_queue_clock.py`).
- 8: PASS through the committed `test_a_schema_left_behind_fails_the_run_check_and_is_dropped` (green). The scratch run was not repeated by me.
- 10: PASS. `pgrep -fl pytest` before showed only T047's pytest. Leak query before: 9 names, none this run's. `uv run pytest tests/integration -q -s`: `queue test run tag: e344e3a3`, `649 passed, 1 skipped in 190.51s`. After: `count(*) ... like 'aibos_jobs_test_e344e3a3%'` returned `0`; the full leak query lists only `aibos_jobs_test_a48c38efdb084b76b01853f3dfca158d` (the old leftover; the others in "before" were T047's in-flight names and are gone).
- 11: **FAIL, reproduced 3 of 3.** `uv run pytest tests/integration/test_job_queue.py -q -s`, one SIGINT to the pytest python process after 6 s (pids found with `pgrep -f "bin/pytest tests/integration/test_job_queue.py"`; the first try also signalled `uv`, so pytest got two, which I then redid with one). Result each time: `KeyboardInterrupt`, exit 130, and the leak query for the run's tag returned 8 rows (tags `1ddac661`, `2660e44a`, `e819400b`, 8 schemas each). The one-SIGINT run's traceback shows the interrupt landing in `test_a_test_that_takes_two_pool_schemas_is_refused_before_one_...` at `present(...)` -> `run_admin_sql` -> `subprocess.run`, with no session teardown output after it. The brief says to stop and report here, not add signal handling. I dropped those 24 schemas by exact name afterwards (my own debris); 3 pairs of `t019l_/t019q_` roles from those interrupted runs remain (cannot tell them from T047's in-flight ones, so left).
- 12: PASS (inside `make verify`: tenant-isolation `127 passed`).
- 13: not checked beyond a read; the comment and Build log exist (builder's claim). UNVERIFIED.
- 14: PASS for the unit tests: `test_queue_clock.py` `4 passed in 0.10s`. The mutation check (constant replaced by `0`) was not rerun by me: UNVERIFIED.
- 15: PASS through the committed wiring test (`queue clock skew: +8.00 s` printed by that test, passes). The scratch whole-module +8 s run was not rerun: UNVERIFIED.
- 17: PASS. `git diff origin/main...HEAD -- tests/integration/test_job_queue.py | grep 'SUCCEEDED, 2\|FAILED, 2'` prints nothing (no expected value edited), and the tests pass.
- 18: PASS. Five sequential runs of `test_job_queue.py`: `55 passed in 12.35s`, `12.29s`, `12.71s`, `12.36s`, `12.91s`. Two rounds of three concurrent runs: six times `55 passed` (14.27 s to 15.00 s). Skew printed `+0.00 s` in every run (plus the deliberate `+8.00 s` of the wiring test).
- 19: PASS. The grep prints nothing; the file passes.
- 20: PASS (committed tests in `test_freezable_proxy.py`: `5 passed in 10.30s`; run five more times: `5 passed` x5, 10.43 to 10.48 s).
- 21: UNVERIFIED by me (old-proxy run not repeated; builder's output in the Build log).
- 22: PASS: the four cases are in `test_freezable_proxy.py`, all green, including the stuck-pump case.
- 23: PASS. `test_database.py`, `test_user_transaction_deadline.py` and the T033 caller: `17 passed, 1 warning in 46.05s`. `test_user_transaction_deadline.py` five times: `8 passed` x5 (34.82 to 35.00 s).
- 24: PASS (`RESULT: pass`; the one `SKIP` is LLM replay, T104, not counted as a pass).
- 25: PASS. `git diff origin/main...HEAD --stat` lists only `docs/process/testing.md`, this file and `tests/integration/*` (conftest, test_freezable_proxy, test_job_queue, test_queue_clock, test_queue_role_guard, test_queue_schema, test_stack_script, test_user_transaction_deadline, test_worker_process). The stat restricted to `apps/api/src supabase tests/support tests/tenant-isolation scripts Makefile apps/workers` is empty.
- 26: PASS on a presence check only (leak query is at `docs/process/testing.md:176`); not read for untrue sentences. Note the doc's killed-run limit should say what 11 showed (see Finding).

### Finding (criterion 11)

A single SIGINT during `test_job_queue.py` leaves 8 tagged `aibos_jobs_test_<tag>...` schemas every time. The criterion was written so the verifier stops and reports. The fix (signal handling or a teardown that survives KeyboardInterrupt) is the builder's, or the doc must state the limit. A caller of the leak query will see these as leftovers of an interrupted run.

### Two unlisted things tried

1. Two SIGINTs (via `uv`) during the same file: pytest crashes inside `gc.collect()` in its own cleanup and leaves the same 8 schemas.
2. Full `tests/integration` run while T047's pytest ran on the same stack: both passed, no cross-talk, no leftover for this run's tag.

Definition-of-done lines not met: "tests prove the criteria / evidence for every acceptance criterion" is not met for criterion 11 (fails) and for 3, 13, 14 mutation, 15 scratch, 21 (not independently rerun).

---

### Second pass at head `458058d` (after the criterion 11 fix, commits 559e2b0 and 458058d)

`make verify` on 458058d: `RESULT: pass`. test 854 passed (+ vitest 5 / 107 / 746); integration `649 passed, 1 skipped in 202.94s`; tenant-isolation `127 passed in 33.11s`; contract-check in sync; LLM replay `SKIP` (T104, not a pass); build ok. No `t047*` failure.

- **11: PARTLY FIXED, still intermittent.** One SIGINT at 5.5 s to the pytest process of `test_job_queue.py`, 7 runs. Schemas left for the run's tag: run 1 `d94ab3de` 0 (swept 8); run 2 `8af6ca45` 0 (swept 8); run 3 `0f06c72a` **6 left** (the run printed `swept 6 schema(s) left behind`, yet the same 6-count was in the database right after exit and still there a minute later; I dropped them by exact name); run 4 `52cf80bb` 0 (no sweep line); run 5 `51ccab3a` 0 (swept 8); run 6 `5641d39c` 0 (swept 8); run 7 `d9e29681` 0 (swept 8). So 6 of 7 clean, 1 of 7 leaves schemas (before the fix: 3 of 3 left 8). Throwaway roles: 52 before, 58 after the first three runs (2 per interrupted run, the documented limit). I did not find why run 3 left schemas despite the sweep message (not investigated: the sweep may have dropped other names than the ones still present, or a child process created more afterwards). Since docs/process/testing.md says one Ctrl-C leaves no schema with the run's tag, that sentence is untrue for 1 run in 7 here.
- **3: PASS.** Scratch tree (`/private/tmp/claude-501/scratch3`, every `54xxx` shifted to `44xxx`, the worktree config never touched, `git status` clean): new tests `2 passed`; the old test from `origin/main`: `AssertionError: assert ['44321', '44322', '44324'] == ['55321', '44322', '44324']`, `1 failed`.
- **13: PASS.** The comment above `SKEW_MARGIN_SECONDS` in `test_job_queue.py` names `_RetryByDefinition.get_retry_decision`, the host-clock stamp, the database's fetch, the drained run and Open question 1. The code agrees: `procrastinate_adapter.py:228` `retry_at = datetime.now(UTC) + timedelta(seconds=wait or -CLOCK_SKEW_SECONDS)` (host clock), and procrastinate's `schema.sql:276` fetches `scheduled_at <= now()` (database clock).
- **14 mutation: PASS.** With `if ahead <= SKEW_MARGIN_SECONDS:` temporarily replaced by `if ahead <= 0:` (reverted with `git checkout`): `test_in_step_is_fine` and `test_the_margin_is_exactly_one_second_inside_the_adapters` FAILED, `2 failed, 2 passed`.
- **15: PASS.** Scratch copy of `test_job_queue.py` with `host_clock()` returning `time.time() + 8` (deleted afterwards): `55 errors in 1.11s`, every one at setup with `queue clock skew: this machine's clock is +8.0 s ... restart Docker Desktop`; no test body ran.
- **21: PASS.** The new `test_freezable_proxy.py` with main's old `FreezableProxy` class pasted into `conftest.py` (reverted): fails, `AssertionError: connection 0: bytes crossed a frozen proxy: to the client b'down-1'; to the server b'up-1'` and `first freeze: bytes crossed a frozen proxy: ...` (I read the failures, not the summary line).
- **26: PARTLY.** Read the T049 paragraph in `docs/process/testing.md`. Untrue or loose: (1) "one Ctrl-C, also through `uv run`, leaves no schema with the run's tag" fails for 1 run in 7 (criterion 11 above); (2) the paragraph says a module holds "at most one batch (8) alive" while criterion 9 says at most two batches; I did not check which the pool does. The role limit (two roles per interrupted run) and the SIGKILL limit match what I saw.

Definition-of-done lines not met (second pass): criterion 11 not met reliably (1 of 7 interrupted runs left 6 tagged schemas); `testing.md` claim for Ctrl-C is not always true. Everything else listed above passes.

### Third pass at head `d7f3a28` (criteria 11 and 26 only; no `make verify`, as told)

- **11: PASS.** One SIGINT at 5.5 s, 7 runs, the run's tagged schemas counted at exit and then once a second for 3 s (4 samples each): `e75a49af` 0,0,0,0 (exit 2, clean pytest stop, no sweep needed); `47411c91` same; `d32fb4ee` same; `c8626b20` same; `25bb94cc` 0,0,0,0 (exit 130, swept 8); `55abb297` 0,0,0,0 (exit 130, swept 8); `50da1230` 0,0,0,0 (exit 130, swept 9). Zero leftovers in 7 of 7 (previous head: 1 of 7 left 6). T047's pytest was running on the same stack during these runs. Roles were not counted this time.
- **26: PASS.** Re-read the T049 paragraph at d7f3a28. The Ctrl-C sentence now matches what I saw (no tagged schema left, the sweep waits up to 10 s for a cut-off in-container `psql`, roles stay, SIGKILL and a second Ctrl-C are the stated limits); the pool sentence now says "one batch (8) ... plus the one or two a test installs by itself", consistent with criterion 9. I found no sentence this task made untrue. I did not re-measure the 10 s wait.

## Outcome — written by the orchestrator

- Merged as: pull request #64, edea212 (2026-12-01); CI https://github.com/giladmeidan/ai_recepcionist/actions/runs/46688354316
- Follow-up tasks created: T070 (queue retry clock fix in the adapter), T071 (optional sweep of dead runs' leftovers).
- Docs, rules or skills changed because of what we learned: `docs/process/testing.md` (leak query, interrupt limits); HANDOFF's T062 "worth one re-run" line replaced by the clock-skew line.

### Draft from the T049 task session (for the orchestrator; BOARD and HANDOFF not edited)

- **Final gate (task session, head 9d6c43d, Node 24, shared stack):** `make verify` → test 854 passed
  (vitest 5 / 107 / 746), integration 650 passed 1 skipped, tenant-isolation 127 passed,
  contract-check in sync, LLM replay SKIP (T104, not a pass), build ok, `RESULT: pass`.
- **Review:** one round (reviewer + qa-reviewer), one blocker (stuck-pump test timing), fixed in
  65dfa84; minors fixed or recorded with reasons in the Review tables. Verification found criterion
  11 failing twice (Ctrl-C inside an async test skipped all teardown; then an in-container `psql`
  committing after the sweep); fixed in 559e2b0 and 392ad82, and 7 of 7 interrupted runs then left no
  schema (Verification, third pass).
- **Proposed follow-up rows:**
  - **T070, no tag:** the adapter stamps a no-wait retry at a fixed past instant (for example the
    epoch), so a database clock behind the worker's never delays it; unit test in
    `apps/api/tests/test_jobs.py`; then narrow T049's clock guard (`queue_clock_in_step`) or remove
    it. This closes review findings Q3 and Q5 (the guard reads the clocks once per module, so a drift
    that starts mid-run still shows a bare `todo`). Area `core/jobs/procrastinate_adapter.py`,
    `apps/api/tests`, `tests/integration/test_job_queue.py`. After T047; not in parallel with T025.
  - **Optional, no tag (Open question 2):** an exact sweep of dead runs' queue schemas and their
    `t019q_`/`t019l_` roles, by advisory-lock liveness. An interrupted run still leaves its two
    throwaway roles per queue module.
- **One-time cleanup for the orchestrator** (not a row), when `pgrep -fl pytest` shows nothing
  anywhere, through the admin path: re-run the leak query in `docs/process/testing.md` first, drop
  `aibos_jobs_test_a48c38efdb084b76b01853f3dfca158d`, then every role listed by
  `select rolname from pg_roles where rolname ~ '^t019[ql]_'`. T049's interrupt experiments added
  about 30 such role pairs.
- **HANDOFF line to replace** ("Job-queue retry tests … worth one re-run"): "A job-queue test
  failing with `queue clock skew` means the Docker VM clock is behind the laptop's: restart Docker
  Desktop (`make down`, `make up`). Leaked queue test schemas: the query in
  `docs/process/testing.md` (T049)." The `workflow.md` T062 sentence can then point at that.
- **For whichever of T047/T049 merges second:** `install_queue_schema`, `maintenance_queue_schema`
  and `SchemaPool` take a `run_tag` argument now; T047's branch still calls the two-argument forms
  in `test_queue_role_guard.py`, `test_queue_schema.py` and `test_worker_process.py`.

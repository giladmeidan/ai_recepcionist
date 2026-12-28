---
id: T070
title: Queue retry clock
group: phase-0
track:
tags:
depends: T047, T049 (both merged: #65, #64)
touches:
status: done
lane:
branch: task/T070-queue-retry-clock
pr: 71
done: 2026-12-01
waits:
spend:
---
# T070 — Queue retry clock (from T049, review Q3 and Q5)

| | |
|---|---|
| Phase | 0 — Foundation (M0), job queue and test infrastructure |
| Tags | — (none: no schema, no security surface, nothing paid; no owner approval) |
| Depends on | T047, T049 (both merged: #65, #64) |
| Branch | `task/T070-queue-retry-clock` |
| Status | see `tasks/BOARD.md` |

---

## Brief — written by `planner`

### Process rules for every agent on this task

This task runs as a task session started by the lane A orchestrator (`docs/process/workflow.md`,
"One orchestrator, several task sessions").

- Nobody on this task brings `main` into the branch (`git merge origin/main` or any other way),
  merges the pull request, or edits `tasks/BOARD.md` or `HANDOFF.md`. Proposed board rows and
  handoff lines go in this file's Outcome draft ("Proposed follow-up rows" below is the start).
  New follow-up rows are numbered **T090 onward** (T072 to T089 are taken).
- **One shared local Supabase stack.** If the orchestrator says "hold shared-stack runs", stop
  every `make verify`, integration and tenant-isolation run until it says "window closed". Never
  run `make down`, `supabase stop`, `supabase db reset` or a restart. Do not drop, alter or clean
  anything on the shared database by hand; tests create and drop their own throwaway objects
  through the existing seam, as today.
- Use Node 24 (`source ~/.nvm/nvm.sh && nvm use 24`) for `make verify` and for commits (the
  pre-commit hook needs it). Never print anything from the root `.env`.
- No migration. No new dependency. No new `make verify` stage.
- **Do not touch:** `apps/web/**`, `supabase/migrations/**`, `Makefile`, `scripts/verify.sh`,
  `uv.lock`, any `pyproject.toml`, `apps/api/tests/conftest.py` (lane B's T104),
  `apps/api/src/aibos_api/core/db.py` and `apps/api/src/aibos_api/modules/identity/**` (T068).
- **Owned files:** `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` (the rest of
  `core/jobs` only if truly needed; none is expected), `apps/api/tests/test_jobs.py`,
  `tests/integration/test_job_queue.py`, `tests/integration/test_queue_clock.py` (to delete),
  the "*The clock.*" bullet of `docs/process/testing.md`, and this task file. **Anything else:
  ask the orchestrator first** (Open question 1 names the one known case).
- No paid service, no new account, no real secret, no real Claude API call.

### Goal

A job retried with no wait runs again at once, whatever the laptop's clock and the Docker VM's
database clock say, so the job-queue retry tests cannot be left `todo` by a clock difference and
T049's clock guard can go. It serves the Phase 0 exit criterion "on a clean clone, `make up` and
`make verify` pass, locally and in CI": today a Docker VM clock that lags more than 5 s behind the
laptop (it does after the laptop sleeps) turns the integration stage red with no fault in the
branch, and T049's guard only names that failure; it does not prevent it.

### How the code stands (checked on this branch at `71e0aa4`)

**The stamp.** `_RetryByDefinition.get_retry_decision`
(`apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py`, lines 207–229) returns
`RetryDecision(retry_at=datetime.now(UTC) + timedelta(seconds=wait or -CLOCK_SKEW_SECONDS))`, with
`CLOCK_SKEW_SECONDS = 5` (line 87). The clock is read directly (`datetime.now(UTC)`), not injected.
`_RetryByDefinition(definition)` is built in the static method `_register` (line 570); nothing else
references the class or the constant inside `apps/api/src`.

**What Procrastinate 3.12.0 does with it** (read in `.venv/lib/python3.12/site-packages/procrastinate`
and in `supabase/migrations/20261128164214_procrastinate_schema.sql`):

- `Worker._persist_job_status` (`worker.py` about line 175) passes `retry_decision.retry_at` to
  `JobManager.retry_job`, which sends `retry_at or utils.utcnow()` (`manager.py` line 568). A
  `datetime` is always truthy, so a fixed instant such as the epoch is passed through unchanged.
  `RetryDecision`'s own docstring (`retry.py` lines 55–59) says: "If set at present time or in the
  past, the job may be retried immediately."
- `procrastinate_retry_job_v2` (migration line 419) sets `scheduled_at = retry_at` verbatim.
- `procrastinate_fetch_job_v2` (migration lines 250–316) takes a job only when
  `scheduled_at IS NULL OR scheduled_at <= now()`, on **the database server's clock**, ordered by
  `priority DESC, id ASC`. The order does not use `scheduled_at`, so an epoch stamp moves no job
  ahead of another. The lock check (lines 284–296) counts a waiting `mutex` job as due when
  `scheduled_at <= now()`: an epoch-stamped retry is "due" exactly as a `now − 5 s` stamp is today.
- `procrastinate_finish_job_v1` (migration line 318) does not touch `scheduled_at`, so a job that
  was retried with no wait and then finished keeps the retry's stamp. That is what lets an
  integration test read the stamp back after a drained run (criterion 8).
- **Cosmetic side effects of an epoch stamp, nothing reads them:**
  - The trigger `procrastinate_trigger_scheduled_events_v1` (AFTER INSERT OR UPDATE, when
    `scheduled_at` is not null and the status is `todo`) writes a `scheduled` event with
    `at = NEW.scheduled_at`, so a no-wait retry logs a `scheduled` event dated 1970-01-01.
    Procrastinate's `delete_old_jobs` (`sql/queries.sql`) deletes a final job only when it has
    **no** event newer than N hours; the finish event is recent, so an old event never removes a
    job early. Stalled-job detection reads `started` events and heartbeats, not `scheduled`. Our
    code never reads `procrastinate_events` (grep `apps`, `tests`), and our worker clears the
    library's builtin tasks, so `remove_old_jobs` does not run.
  - `JobSnapshot.scheduled_at` (from `job_status`, operations and tests only) and the runbook's
    `select ... scheduled_at` (`docs/runbooks/job-queue.md` line 65) read 1970-01-01 for a job
    whose last retry had no wait. The library's job context (`jobs.py` line 160) carries the same
    value into its log extras.

**Why the T062 flake happens** (T049 Part C, confirmed by T049's reviewer with an injected +8 s):
in a drained run (`run_worker(..., wait=False)`) the worker fetches once more after it writes the
retry; when the stamp `host_now − 5 s` is still in the database's future (the database clock more
than 5 s behind the host) that fetch finds nothing, the run ends, and the job is left `todo` with
`attempts = 1`.

**T049's guard** (`tests/integration/test_job_queue.py`):

| Lines | What | After this task |
|---|---|---|
| 83 | `CLOCK_SKEW_SECONDS` in the adapter import | removed |
| 466–483 | root-cause comment block, `SKEW_MARGIN_SECONDS` | removed (the reason moves to the adapter's comment) |
| 486–502 | `queue_clock_skew(host_before, db_now, host_after)` | removed |
| 505–507 | `host_clock()` | removed |
| 510–524 | `check_queue_clock(login, clock)` | removed |
| 527–530 | module-scoped autouse fixture `queue_clock_in_step` | removed |
| 960–971 | `test_the_clock_guard_is_wired_to_every_test_of_this_module` | removed |
| 974–995 | `test_a_job_scheduled_in_the_databases_future_is_not_fetched_in_a_drained_run` (the mechanism test) | kept, docstring re-worded |

`tests/integration/test_queue_clock.py` (45 lines: four pure tests of `queue_clock_skew`, importing
`CLOCK_SKEW_SECONDS` and `queue_clock_skew`, with its own no-op `stack_is_up`) is deleted.
Nothing else imports any of these names: `test_queue_schema.py`, `test_worker_process.py` and
`test_job_principal.py` import other names from `test_job_queue.py` (checked).

**Remove or narrow: remove.** Every test of `test_job_queue.py` was read for a dependence on the
host clock and the database clock agreeing:

- The tests that need a second attempt in a drained run (fails once then succeeds, `max_attempts`,
  the scope on every attempt, a scope that cannot be entered, the T033 retried-row and
  scope-that-cannot-open cases, the role-switch case, the follow-up cases) all use definitions with
  `retry_wait_seconds = 0`. After the fix their stamp is the epoch, which every database clock has
  passed.
- The only waited retry is `SLOW_JOB` (3600 s) in
  `test_a_retry_wait_defers_the_next_attempt_without_sleeping` (lines 1026–1039). It asserts the
  job stays `todo` after one attempt and that `scheduled_at > datetime.now(UTC) + 50 min`: the
  stamp is made by the host's clock and compared with the host's clock, so the database clock does
  not enter. It would only break if the database clock were more than an hour **ahead**, which no
  guard of T049's covered either (the guard checked the other direction only).
- Enqueued jobs have `scheduled_at` NULL; the mechanism test sets `now() + 1 hour` on the
  database's own clock. Neither compares two clocks.
- Outside this file: `test_worker_process.py` asserts `todo|1` only after a shutdown (no refetch),
  and its heartbeat test uses the database's `now()` on both sides; `test_queue_role_guard.py`
  asserts `todo` for refused runs. **`test_job_principal.py` (T047) has drained runs that expect
  `max_attempts` attempts (lines 669–716) and never had the guard**, so it is exposed to the same
  flake today; this fix covers it without touching it.

So no remaining test needs the two clocks to agree, and a narrowed guard would have nothing to
guard. T049 review Q3 (nothing pins the adapter's stamp) is closed by criterion 8; Q5 (the guard
reads the clocks once per module, so a mid-run drift still shows a bare `todo`) is closed because
the stamp no longer depends on either clock, which criterion 7 proves on every run with a one-hour
skew.

### Design (recommended; the rejected options are named)

**1. The stamp.** In `procrastinate_adapter.py`:

- A module constant for "a fixed instant every database clock has passed", for example
  `RETRY_AT_ONCE = datetime(1970, 1, 1, tzinfo=UTC)` (the builder may pick the name; one constant,
  defined once).
- `retry_at = RETRY_AT_ONCE if wait == 0 else clock() + timedelta(seconds=wait)`.
- Delete `CLOCK_SKEW_SECONDS`.
- Rewrite the comment at the stamp: the database fetches by its own `now()` and the worker cannot
  know that clock, so a retry with no wait is stamped at a fixed past instant (Procrastinate's
  `RetryDecision` treats a past `retry_at` as "may be retried immediately"); the residual: a retry
  with a real wait is still stamped by the worker's clock, so a skew of `s` seconds lengthens or
  shortens that wait by `s` (a delay, never a hang); the cosmetic effects (a `scheduled` event and
  `scheduled_at` dated 1970-01-01).

**2. The clock is injected** (`.claude/rules/api.md`: "Anything about time takes an injected
clock"; `docs/process/testing.md`: "Time is injected").

- `_RetryByDefinition(definition, clock)` takes a `Callable[[], datetime]` that returns an aware
  UTC datetime.
- `ProcrastinateJobQueue.__init__` gains one keyword-only parameter, for example
  `clock: Callable[[], datetime] = <a function returning datetime.now(UTC)>`, stored and passed to
  `_RetryByDefinition` from `_register` (a static method today: give it the clock as an argument,
  or make it a method). Every existing caller (the worker process `apps/workers`, the integration
  fixtures, `test_job_principal.py`) keeps working unchanged through the default.
- **Rejected, simpler:** `monkeypatch.setattr` of a module-level `_now()` (or of the module's
  `datetime`) from the tests. Two lines less, but it patches inside the module under test (T049
  rejected the same for `CLOCK_SKEW_SECONDS`), binds the tests to a private name, and leaves the
  adapter breaking the injected-clock rule.

**3. Rejected designs for the stamp.**

- `RetryDecision(retry_in=...)` or `retry_at=None`: Procrastinate then stamps with
  `utils.utcnow()` / `datetime_from_timedelta_params`, the worker's clock again.
- A database-side stamp (`now()` in SQL): needs a change to the library's SQL or a migration; out
  of scope and heavier.
- A bigger margin (`now − 60 s`): still depends on the two clocks, just less often.
- `datetime.min` or `-infinity`: `-infinity` needs special handling in psycopg and is outside
  Python's `datetime`; `datetime.min` with a time zone is near the edge of what conversions
  accept. The epoch is an ordinary value every layer handles.

**4. Tests.**

- **Unit** (`apps/api/tests/test_jobs.py`, a new section "T070: the retry stamp", no database):
  call `_RetryByDefinition(definition, clock).get_retry_decision(exception=..., job=...)`
  directly. The method reads only `job.attempts`, so a stand-in such as
  `cast(Any, SimpleNamespace(attempts=0))` is enough and the test file still imports nothing from
  `procrastinate`. Compare with **literals** (`datetime(1970, 1, 1, tzinfo=UTC)`, a fixed clock
  value plus 3600 s), not with the adapter's constant, so a changed constant fails a test (T049
  Q4's lesson: no tautologies).
- **Integration** (`tests/integration/test_job_queue.py`): let the `make_queue` fixture's `build`
  pass extra keyword arguments (for example `clock=`) to `ProcrastinateJobQueue`. One new test runs
  `NOTE_JOB` failing once, in a drained run, on an adapter whose clock is one hour **ahead**
  (`lambda: datetime.now(UTC) + timedelta(hours=1)`: the direction that broke T062, and far past
  any real drift), and asserts `(SUCCEEDED, 2)`, attempts `[1, 2]` and the stored `scheduled_at`
  equal to the literal epoch. A second short test pins the residual: `SLOW_JOB` on the same +1 h
  clock stays `(TODO, 1)` with `scheduled_at` about real now + 2 h, so a reader sees which clock a
  waited retry uses.
- **Red first.** Do the clock injection (design 2) first with the old formula still in place, write
  the tests, and run them: the no-wait unit tests and the +1 h integration test fail
  (`(todo, 1)` for the latter); paste both in the Build log. Then change the stamp and show them
  green.

**5. The guard goes** (table above), and the mechanism test's docstring changes from "Why the clock
guard exists" to why a no-wait retry is stamped at a fixed past instant (a stamp in the database's
future is not fetched again in a drained run).

**6. Docs.** Rewrite `docs/process/testing.md`'s "*The clock.*" bullet (lines 235–240): no guard; a
retry with no wait is stamped at the epoch, so the two clocks no longer matter to it; a waited
retry is stamped by the worker's clock (a skew shifts its wait, never hangs it); the token check
(`LEEWAY_SECONDS`, 10 s) is still the place a Docker VM clock drift shows, with its remedy
(restart Docker Desktop: `make down`, `make up`).

**Size.** About 250 changed lines: adapter about 25, unit tests about 60, integration about 60
added and about 110 removed (guard, wiring test, `test_queue_clock.py`), docs about 10. One
builder session.

### In scope

- The fixed-instant stamp for a retry with no wait; `CLOCK_SKEW_SECONDS` deleted; the comment.
- The injected clock on `_RetryByDefinition` and `ProcrastinateJobQueue` (keyword-only, defaulted).
- Unit tests of the stamp in `apps/api/tests/test_jobs.py`.
- In `tests/integration/test_job_queue.py`: the +1 h skew test with the stamp pin, the waited-retry
  residual test, `make_queue` passing the clock through, the guard and its wiring test removed,
  the mechanism test re-worded.
- Deleting `tests/integration/test_queue_clock.py`.
- The "*The clock.*" bullet of `docs/process/testing.md`.
- The Outcome draft: proposed HANDOFF and board wording.

### Out of scope

- Any change to Procrastinate's SQL, the queue migration, or a database-side stamp.
- The waited-retry residual (a worker clock skew shifts a real wait): documented, not fixed.
- `test_job_principal.py`, `test_worker_process.py`, `test_queue_role_guard.py`,
  `test_queue_schema.py`: not edited (they must still pass).
- The token clock check in `tests/integration/conftest.py` (`token_clock_skew`, `LEEWAY_SECONDS`).
- Moving `test_job_queue.py` to the job principal (T076), the role guard and queue cleanups (T025),
  sweeping dead runs' leftovers (T071).
- `docs/references/job-queue.md` and `docs/runbooks/job-queue.md` unless the orchestrator says yes
  (Open question 1).
- `HANDOFF.md`, `tasks/BOARD.md`, and `docs/process/workflow.md`'s T062 sentence (line 223, a
  general "one re-run" rule that stays true): proposals only, in the Outcome draft.

### Acceptance criteria

Commands run from the worktree root. Integration commands need the shared stack (`make up` done,
no "hold shared-stack runs" in force).

**The adapter**

1. A retry with no wait is stamped at the epoch whatever the clock says. Unit tests with injected
   clocks at least one day ahead of and one day behind the real time (and a fixed far date) all
   get `retry_at == datetime(1970, 1, 1, tzinfo=UTC)` for a `NOTE_JOB` failure on attempt 1.
   **Red then green:** the same tests fail on the old formula (clock already injected) and pass
   after the change; paste both outputs of
   `uv run pytest apps/api/tests/test_jobs.py -q -k <the new tests>`.
2. A retry with a wait is stamped by the injected clock: `SLOW_JOB` (3600 s) with a clock fixed at
   `T` gets `retry_at == T + 3600 s` exactly (no real time read, no sleep).
3. Unhappy paths still give no retry: a `PermanentJobError` on attempt 1, and any error on the last
   attempt (`TWICE_JOB`, `attempts = 1`), return `None`. A `CancelledError` (a shutdown abort) on a
   no-wait definition with attempts left is stamped at the epoch too.
4. `CLOCK_SKEW_SECONDS` no longer exists:
   `grep -rn "CLOCK_SKEW" apps tests docs --exclude-dir=node_modules --exclude-dir=.venv` prints
   nothing.
5. The comment at the stamp names the database's `now()` in the fetch, why a fixed past instant,
   the waited-retry residual (a skew of `s` shifts a wait by `s`; a delay, never a hang) and the
   cosmetic 1970 `scheduled` event and `scheduled_at`. (Read in the diff.)
6. The clock is injected, keyword-only and defaulted: `ProcrastinateJobQueue(settings, definitions)`
   still builds with no `clock`; `git diff main -- apps/workers` is empty;
   `uv run pytest apps/api/tests/test_jobs.py -q` passes in full.

**The integration tests**

7. Skew-independence on the real stack: the new test in `test_job_queue.py`, adapter clock
   `+1 h`, `NOTE_JOB` failing once, drained run, ends `(SUCCEEDED, 2)` with attempts `[1, 2]`.
   **Red then green:** on the old formula (clock injected) it ends `(TODO, 1)`; paste that failure
   and the green run of
   `uv run pytest tests/integration/test_job_queue.py -q -k <the new test>`.
8. The stamp is pinned (T049 Q3): the same test asserts the stored `scheduled_at` equals the
   literal `datetime(1970, 1, 1, tzinfo=UTC)`. Mutation shown once (scratch, reverted): with the
   adapter's constant changed to 1971-01-01, this test and criterion 1's tests fail; paste it.
9. The residual is pinned: `SLOW_JOB` on an adapter clock `+1 h` stays `(TODO, 1)` after a drained
   run, and its `scheduled_at` is more than real now + 110 minutes.
10. The guard is gone: `tests/integration/test_queue_clock.py` does not exist, and
    `grep -rn "queue_clock\|check_queue_clock\|host_clock\|SKEW_MARGIN\|queue clock skew" apps tests docs --exclude-dir=node_modules --exclude-dir=.venv`
    prints nothing.
11. The mechanism test
    (`test_a_job_scheduled_in_the_databases_future_is_not_fetched_in_a_drained_run`) still passes,
    patches nothing in `aibos_api`, and its docstring explains the epoch stamp, not a guard.
12. No retry test's expectation was edited: `git diff main -- tests/integration/test_job_queue.py`
    shows no change to any existing `(status, attempts)` assertion or to
    `test_a_retry_wait_defers_the_next_attempt_without_sleeping`; only the guard's removal, the
    `make_queue` pass-through, the docstring and the new tests.
13. Repeated runs: `uv run pytest tests/integration/test_job_queue.py -q` passes 5 times in a row;
    paste the 5 summary lines. Then the modules that import from it pass once:
    `uv run pytest tests/integration/test_job_principal.py tests/integration/test_worker_process.py tests/integration/test_queue_schema.py tests/integration/test_queue_role_guard.py -q`.

**Docs**

14. `docs/process/testing.md`'s "*The clock.*" bullet says: no guard; a retry with no wait is
    stamped at the epoch; a waited retry follows the worker's clock; where a Docker VM clock drift
    still shows (the token check) and its remedy. No sentence in `testing.md` names
    `CLOCK_SKEW_SECONDS`, `queue clock skew` or "proposed T070" (`grep -n` shows none).
15. Only if the orchestrator says yes to Open question 1: `docs/references/job-queue.md` line 15
    no longer says "the adapter now uses five seconds for more margin" and states the epoch stamp
    and its reason. If the answer is no, the Build log lists the stale sentence for the Outcome.

**Every part**

16. `make lint` and `make typecheck` pass (paste the last lines).
17. `make verify` passes on the branch head (`RESULT: pass`). The LLM-replay stage prints `SKIP`
    until T104: name it, it is not a pass. Paste the stage lines and the integration summary.
18. `git diff --stat main` lists only `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py`,
    `apps/api/tests/test_jobs.py`, `tests/integration/test_job_queue.py`,
    `tests/integration/test_queue_clock.py` (deleted), `docs/process/testing.md`, this task file,
    and `docs/references/job-queue.md` only with the orchestrator's yes.

### Files likely touched

- `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` (constant, stamp, comment, injected
  clock in `_RetryByDefinition`, `ProcrastinateJobQueue.__init__` and `_register`)
- `apps/api/tests/test_jobs.py` (new "T070: the retry stamp" section)
- `tests/integration/test_job_queue.py` (guard removed, `make_queue` pass-through, two new tests,
  mechanism docstring, import line)
- `tests/integration/test_queue_clock.py` (deleted)
- `docs/process/testing.md` (the "*The clock.*" bullet only)
- `tasks/T070-queue-retry-clock.md`
- With the orchestrator's yes only: `docs/references/job-queue.md` (line 15)

Overlaps: T025 and T076 (both `todo`) touch `core/jobs` and, for T076, `test_job_queue.py` and
`test_jobs.py`; do not run them in parallel with this task.

### Test plan

- **Unit** (`apps/api/tests/test_jobs.py`, `make test`, no stack): the stamp with injected clocks
  ahead, behind and fixed (1); the waited stamp (2); no retry on a permanent error and on the last
  attempt, epoch stamp on a `CancelledError` (3); the default clock (6). Red on the old formula
  first (1).
- **Integration** (`tests/integration/test_job_queue.py`, real local Postgres through the throwaway
  login, as today): +1 h skew, fail once then succeed, stamp read back (7, 8); waited retry on the
  skewed clock (9); mechanism test kept (11); 5 sequential runs and the importing modules (13).
  Red on the old formula first (7).
- **Mutation** (scratch, not committed): the constant moved to 1971 turns 1 and 8 red (8).
- No contract, replay, e2e or eval change: no route, no schema, no model call.

### Review panel

One round, all in parallel.

- `reviewer` — always: brief met, the stamp and the injected clock are the simplest correct form,
  scope held to the owned files, no edit in another lane's paths, the guard fully removed.
- `qa-reviewer` — the task's substance is the test layer: it deletes T049's guard and its tests and
  claims the flake is closed, so each claim needs a test that was red on the old code (1, 7), a pin
  that a changed stamp breaks (8), and no weakened retry expectation (12). (Not required by the
  table, which needs `schema`, `security`, `ai` or a new layer; proposed because the change removes
  a safeguard.)

No `security-reviewer`: no tag, and the diff touches no auth, RLS, secret, public endpoint or
tenant path. The orchestrator adds one if the diff reaches `core/jobs/business.py` or the queue
connection's role handling.

### Risks and invariants at stake

- **A retry that runs too early.** Only a no-wait retry gets the epoch; a definition with
  `retry_wait_seconds > 0` must keep `clock() + wait` (criteria 2 and 9). A slip that stamps every
  retry at the epoch would turn every wait into "at once".
- **Ordering and locks.** The fetch orders by `priority, id`, not `scheduled_at`, and a `mutex`
  lock treats an epoch-stamped retry as due exactly as it treats `now − 5 s` today; no change in
  which job runs next. If a later Procrastinate upgrade starts ordering by `scheduled_at`, retried
  jobs would jump the queue: the upgrade runbook check is the place to catch that (note it in the
  comment).
- **Cosmetic 1970 values** in `procrastinate_events` and `scheduled_at`: harmless today (nothing
  reads them); an operator reading the runbook query may be surprised (Open question 1).
- **Losing the only signal of a drifting Docker clock.** After this task the queue tests no longer
  notice a drift; the token check in `conftest.py` (10 s leeway) still does, and `testing.md` must
  say so (criterion 14).
- **Breaking importers.** `test_queue_schema.py` (imported by tenant-isolation),
  `test_worker_process.py` and `test_job_principal.py` import names from `test_job_queue.py`; none
  of the removed names, but criterion 13 runs them.
- Invariants (`docs/architecture/overview.md` §6, `CLAUDE.md`): every external provider sits behind
  a port with a fake (the fake is unchanged and ignores waits); time is injected; integration tests
  connect as the API does (the throwaway login, never the service role); nothing prints a secret.
  No tenant, model or customer-facing invariant is touched.

### Read first

- `CLAUDE.md`; `.claude/rules/api.md` (injected clock); `docs/process/testing.md` (the T049
  "Queue test schemas and the clock" paragraph and "Rules that keep the layers honest");
  `docs/process/definition_of_done.md`.
- `tasks/T049-shared-stack-test-reliability.md`: Part C of "How the code stands", design C, the
  Build log's deviations, review Q3, Q4 and Q5, Open question 1, the Outcome draft.
- `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` lines 84–90, 200–230, 555–610.
- `tests/integration/test_job_queue.py` lines 444–620 (fixtures and the guard), 935–1135 (the
  retry cases), 1470–1920 (the T033 retry cases); `tests/integration/test_queue_clock.py`.
- `apps/api/tests/test_jobs.py` lines 1–110 and 640–700 (imports, definitions, the adapter's
  no-database section).
- Procrastinate 3.12.0 in the venv: `retry.py` (`RetryDecision`), `manager.py` `retry_job`,
  `worker.py` `_persist_job_status`, `sql/queries.sql` `delete_old_jobs`; the queue migration's
  `procrastinate_fetch_job_v2`, `procrastinate_retry_job_v2`, `procrastinate_finish_job_v1` and
  the scheduled-events trigger.
- `docs/references/job-queue.md` (the T011 retry fact, line 15).

### Open questions

For the orchestrator, not the owner (no tag, no scope change). Work can start now; only
criterion 15 waits on question 1.

1. **Docs outside the owned list.** `docs/references/job-queue.md` line 15 ends "the adapter now
   uses five seconds for more margin", which this task makes untrue (`CLAUDE.md`: "If a doc and the
   code disagree, fix the doc as part of your task"). May the builder change that one sentence?
   Optionally also one line under the runbook's job query (`docs/runbooks/job-queue.md` line 65):
   "a job whose last retry had no wait shows `scheduled_at` 1970-01-01 (T070)". Recommended: yes
   to the reference line; the runbook line is optional.

   **Answer (task orchestrator, 2026-12-01): yes to both.** `CLAUDE.md` says a doc that disagrees
   with the code is fixed in the task; neither file is on another session's list. The builder fixes
   the reference sentence (criterion 15) and adds the runbook line.

### Proposed follow-up rows (for the Outcome draft)

- None required. (The waited-retry residual is a delay of the size of the skew, never a hang; no
  row unless the orchestrator wants a database-side stamp later.)
- If Open question 1 is answered no: a docs row (T090 onward) for the stale sentence in
  `docs/references/job-queue.md` and the runbook line.
- **Board:** T070 → `done` with its pull request.
- **HANDOFF, Known Issue (line about 532) to replace:** "A job-queue test failing with
  `queue clock skew` ... the real fix is T070. Leaked queue test schemas: ..." becomes "A retry with
  no wait is stamped at the epoch (T070), so the Docker VM clock no longer affects the job-queue
  retry tests; a waited retry still follows the worker's clock. A Docker VM clock drift now shows
  only in the token check (`clock skew` in identity tests): restart Docker Desktop (`make down`,
  `make up`). Leaked queue test schemas: the query in `docs/process/testing.md` (T049)."
- **HANDOFF, the T049 done-line (about line 334):** "tests now fail with a "queue clock skew"
  message; the fix is T070" becomes "fixed in T070 (no-wait retries stamped at the epoch; the guard
  removed)", and a T070 done-line is added.

### Owner approval

Needed? No: no tag (`schema`, `security`, `paid`, `owner`) and no scope change. · Given on: —

---

## Build log — written by `builder`

### What was built

Commits on `task/T070-queue-retry-clock` (after the brief `a3083ef`): `9c4146e` (stamp, injected
clock, tests, guard removed), `f40eabc` (docs), `366fc08` (comment wording), and the commit that
adds this log.

- `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py`: `CLOCK_SKEW_SECONDS` deleted;
  `RETRY_AT_ONCE = datetime(1970, 1, 1, tzinfo=UTC)`; `_RetryByDefinition(definition, clock)`
  stamps `RETRY_AT_ONCE` when `retry_wait_seconds == 0`, else `clock() + wait`. A module function
  `utc_now()` (aware UTC `datetime.now`) is the default clock. `ProcrastinateJobQueue.__init__`
  gains keyword-only `clock: Callable[[], datetime] = utc_now`, passed to the static
  `_register(app, binding, scope, clock)`. The comment at the stamp names the database's `now()`
  in `procrastinate_fetch_job_v2`, why a fixed past instant (with `RetryDecision`'s own wording),
  that the fetch orders by `priority, id` (an upgrade must re-check), the waited-retry residual
  (a skew of `s` shifts a wait by `s`, a delay never a hang) and the cosmetic 1970 `scheduled`
  event and `scheduled_at`.
- `apps/api/tests/test_jobs.py`, section "T070: the retry stamp": no-wait stamp with clocks a day
  ahead, a day behind and fixed at 2099-06-01 (parametrized, 3 cases); waited stamp `T + 3600 s`
  on a fixed clock; `PermanentJobError` → `None`; last attempt of `TWICE_JOB` (`attempts=1`) →
  `None`; `CancelledError` with attempts left → epoch; the clock parameter is keyword-only,
  defaults to `utc_now`, and the adapter builds without it. Expectations are literals, never the
  adapter's constant. The job stand-in is `cast(Any, SimpleNamespace(attempts=...))`; the file
  still imports nothing from `procrastinate`.
- `tests/integration/test_job_queue.py`: `make_queue`'s `build` passes `**extra` to the adapter;
  `an_hour_ahead()` clock; new
  `test_a_retry_with_no_wait_runs_at_once_whatever_the_worker_clock_says` (NOTE_JOB fails once,
  drained run, `(SUCCEEDED, 2)`, attempts `[1, 2]`, `scheduled_at == datetime(1970, 1, 1,
  tzinfo=UTC)`) and `test_a_retry_with_a_wait_still_follows_the_worker_clock` (SLOW_JOB,
  `(TODO, 1)`, `scheduled_at > real now + 110 min`). Removed: the `CLOCK_SKEW_SECONDS` import,
  the T049 root-cause block, `SKEW_MARGIN_SECONDS`, `queue_clock_skew`, `host_clock`,
  `check_queue_clock`, the autouse `queue_clock_in_step` and
  `test_the_clock_guard_is_wired_to_every_test_of_this_module`. The mechanism test's docstring
  now explains the epoch stamp.
- `tests/integration/test_queue_clock.py`: deleted.
- Docs: `docs/process/testing.md` "*The clock.*" bullet rewritten;
  `docs/references/job-queue.md` T011 retry fact (the "five seconds" clause replaced by the epoch
  stamp and its reason); `docs/runbooks/job-queue.md` one line under the job query (1970
  `scheduled_at`). The last two per the orchestrator's yes to Open question 1.

### Decisions and deviations from the brief

- Names: the constant is `RETRY_AT_ONCE`; the default clock is a public module function
  `utc_now` (so the unit test can assert the default is that function, not a lambda).
- `_register` stays a static method and takes the clock as a fourth argument (the brief allowed
  either).
- `make_queue`'s pass-through is `**extra: Any` rather than a named `clock=` parameter, as the
  brief's "extra keyword arguments" suggests.
- The new integration tests build their own adapter with `make_queue(ALL_JOBS, clock=...)` and
  open it, rather than using the `queue` fixture (which has the default clock).
- No deviation in scope: only the owned files plus the two docs the orchestrator approved. No
  migration, dependency, `make verify` stage, or file on the do-not-touch list changed
  (`git diff main -- apps/workers` is empty).

### Evidence per criterion

**1, 3 — red on the old formula (clock already injected),**
`uv run pytest apps/api/tests/test_jobs.py -q -k "retry_with_no_wait or retry_with_a_wait or permanent_error_gets_no_retry or last_attempt_gets_no_retry or shutdown_abort or clock_is_keyword_only"`:

```
E       AssertionError: assert datetime.datetime(2026, 12, 2, 17, 3, 57, 481950, tzinfo=datetime.timezone.utc) == datetime.datetime(1970, 1, 1, 0, 0, tzinfo=datetime.timezone.utc)
E       AssertionError: assert datetime.datetime(2026, 11, 30, 17, 3, 57, 535274, tzinfo=datetime.timezone.utc) == datetime.datetime(1970, 1, 1, 0, 0, tzinfo=datetime.timezone.utc)
E       AssertionError: assert datetime.datetime(2099, 6, 1, 11, 59, 55, tzinfo=datetime.timezone.utc) == datetime.datetime(1970, 1, 1, 0, 0, tzinfo=datetime.timezone.utc)
E       assert datetime.datetime(2099, 6, 1, 11, 59, 55, tzinfo=datetime.timezone.utc) == datetime.datetime(1970, 1, 1, 0, 0, tzinfo=datetime.timezone.utc)
FAILED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[a-day-ahead]
FAILED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[a-day-behind]
FAILED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[fixed-2099]
FAILED apps/api/tests/test_jobs.py::test_a_shutdown_abort_with_attempts_left_is_retried_at_the_epoch
4 failed, 4 passed, 117 deselected in 0.40s
```

(The 4 that passed on the old formula are 2, the two `None` cases of 3 and 6: they do not depend
on the no-wait stamp.) **Green** after the stamp change, same command:

```
8 passed, 117 deselected in 0.61s
```

**2** — `test_a_retry_with_a_wait_is_stamped_by_the_injected_clock`: clock fixed at
2099-06-01 12:00 UTC, asserts `== FIXED + timedelta(seconds=3600)`; passes.

**4** — `grep -rn "CLOCK_SKEW" apps tests docs --exclude-dir=node_modules --exclude-dir=.venv`
prints nothing.

**5** — the comment at the stamp in `procrastinate_adapter.py` (read in the diff).

**6** — `test_the_clock_is_keyword_only_and_defaults_to_the_real_utc_time` builds
`ProcrastinateJobQueue(make_settings(), [NOTE_JOB])` with no clock; `git diff main --
apps/workers | wc -l` → `0`; `uv run pytest apps/api/tests/test_jobs.py -q` → `125 passed in
6.46s`.

**7 — red on the old formula (clock injected),**
`uv run pytest tests/integration/test_job_queue.py -q -k "runs_at_once_whatever_the_worker_clock or still_follows_the_worker_clock"`:

```
E       AssertionError: assert (<JobStatus.TODO: 'todo'>, 1) == (<JobStatus.S...ucceeded'>, 2)
E
E         At index 0 diff: <JobStatus.TODO: 'todo'> != <JobStatus.SUCCEEDED: 'succeeded'>
tests/integration/test_job_queue.py:1023: AssertionError
FAILED tests/integration/test_job_queue.py::test_a_retry_with_no_wait_runs_at_once_whatever_the_worker_clock_says
1 failed, 1 passed, 56 deselected in 1.18s
```

(The one that passed is the residual test of 9, which holds on both formulas by design.) **Green**
after the stamp change and the guard's removal, same command:

```
2 passed, 55 deselected in 1.21s
```

**8 — mutation** (scratch, reverted; `RETRY_AT_ONCE` set to `datetime(1971, 1, 1, tzinfo=UTC)`),
`uv run pytest apps/api/tests/test_jobs.py tests/integration/test_job_queue.py -q -k "retry_with_no_wait or shutdown_abort or runs_at_once_whatever_the_worker_clock"`:

```
E       AssertionError: assert datetime.datetime(1971, 1, 1, 0, 0, tzinfo=datetime.timezone.utc) == datetime.datetime(1970, 1, 1, 0, 0, tzinfo=datetime.timezone.utc)
(the same line for each of the five)
FAILED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[a-day-ahead]
FAILED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[a-day-behind]
FAILED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[fixed-2099]
FAILED apps/api/tests/test_jobs.py::test_a_shutdown_abort_with_attempts_left_is_retried_at_the_epoch
FAILED tests/integration/test_job_queue.py::test_a_retry_with_no_wait_runs_at_once_whatever_the_worker_clock_says
5 failed, 177 deselected in 1.52s
```

The file was restored from a copy; the constant reads 1970 again (committed state).

**9** — `test_a_retry_with_a_wait_still_follows_the_worker_clock` passes (in the green run above).

**10** — `tests/integration/test_queue_clock.py` deleted (in `9c4146e`);
`grep -rn "queue_clock\|check_queue_clock\|host_clock\|SKEW_MARGIN\|queue clock skew" apps tests docs --exclude-dir=node_modules --exclude-dir=.venv`
prints nothing.

**11** — `uv run pytest tests/integration/test_job_queue.py -q -k scheduled_in_the_databases_future`
→ `1 passed, 56 deselected in 0.92s`. Its body is unchanged (it updates `scheduled_at` with
`admin_sql`, patches nothing in `aibos_api`); only the docstring changed.

**12** — `git diff main -- tests/integration/test_job_queue.py`: the import line, the guard block,
the `make_queue` pass-through, the wiring test removed, the mechanism docstring, and the two new
tests with their clock helper. No existing `(status, attempts)` assertion and nothing in
`test_a_retry_wait_defers_the_next_attempt_without_sleeping` changed.

**13** — `uv run pytest tests/integration/test_job_queue.py -q`, five times in a row:

```
57 passed in 15.98s
57 passed in 16.48s
57 passed in 17.79s
57 passed in 18.66s
57 passed in 19.17s
```

`uv run pytest tests/integration/test_job_principal.py tests/integration/test_worker_process.py tests/integration/test_queue_schema.py tests/integration/test_queue_role_guard.py -q`:

```
227 passed, 2 warnings in 83.61s (0:01:23)
```

**14** — the new bullet is in `docs/process/testing.md`;
`grep -n "CLOCK_SKEW\|queue clock skew\|proposed T070" docs/process/testing.md` prints nothing.

**15** — done (orchestrator's yes): `docs/references/job-queue.md` no longer says "five seconds
for more margin"; it states the epoch stamp and why. The runbook line is added too.

**16** — `make lint`: `93 files already formatted` … `All matched files use Prettier code
style!`; `make typecheck`: `Success: no issues found in 67 source files` … `apps/web typecheck:
Done`.

**18** — `git diff --stat main`: the adapter, `test_jobs.py`, `test_job_queue.py`,
`test_queue_clock.py` (deleted), `docs/process/testing.md`, `docs/references/job-queue.md`,
`docs/runbooks/job-queue.md` and this task file. Nothing else.

### `make verify` output

Run on `366fc08` (the last code commit; the commit after it changes only this file), Node 24,
shared stack up:

```
$ make verify
== doctor ==            doctor: all required tools present
== lint ==              All checks passed! ... All matched files use Prettier code style!
== typecheck ==         Success: no issues found ...
== imports ==           Contracts: 17 kept, 0 broken.
== test ==              883 passed, 1 warning in 80.78s (0:01:20)
                        api-contracts 5 passed · ui 107 passed · web 746 passed
== secrets-guard ==     secrets-guard: pass
== secrets ==           no leaks found
== integration ==       737 passed, 1 skipped, 3 warnings in 259.71s (0:04:19)
== tenant-isolation ==  210 passed, 1 warning in 59.38s
== contract-check ==    contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==        SKIP LLM replay - not implemented yet, delivered by T104
== build ==             Compiled successfully
RESULT: pass
```

The LLM-replay stage is a `SKIP` (T104), not a pass. The warnings: Starlette's `httpx`
test-client deprecation (every Python stage) and, in integration, `SAWarning: transaction already
deassociated from connection` from two cases of T047's
`test_job_principal.py::test_a_handler_cannot_end_its_transaction_by_any_route` (that test ends
the transaction on purpose); none comes from this change.

### Not done / open questions

- Nothing in the brief is left undone.
- The waited-retry residual (a worker clock skew shifts a real wait by the skew) is documented,
  not fixed, as the brief scopes it.
- The 2 warnings of criterion 13's importing-modules run are the two named under `make verify`
  (Starlette deprecation, T047's deliberate rollback case); not compared against `main`.

### Fix pass (review findings, commit `f820e1f`)

- **QA Q1:** new unit test `test_a_one_second_wait_is_stamped_by_the_clock_not_at_the_epoch`: a
  definition with `retry_wait_seconds=1`, fixed clock → `FIXED + 1 s` exactly. Green:
  `1 passed, 125 deselected`. Mutation (scratch, reverted; `if wait == 0:` → `if wait <= 1:`):

  ```
  E       AssertionError: assert datetime.datetime(1970, 1, 1, 0, 0, tzinfo=datetime.timezone.utc) == (datetime.datetime(2099, 6, 1, 12, 0, tzinfo=datetime.timezone.utc) + datetime.timedelta(seconds=1))
  FAILED apps/api/tests/test_jobs.py::test_a_one_second_wait_is_stamped_by_the_clock_not_at_the_epoch
  1 failed, 125 deselected in 0.37s
  ```

- **QA Q2 / reviewer R1:** (a) step 7 added to the upgrade checklist in
  `docs/runbooks/job-queue.md` §2: re-check that `procrastinate_fetch_job_v2` orders by
  `priority, id`, not `scheduled_at`, and the test that fails if it does not. (b) New integration
  test `test_a_retry_stamped_at_the_epoch_does_not_jump_the_queue`: enqueue `first` then `second`
  (same priority), `admin_sql` sets `second`'s `scheduled_at` to 1970-01-01, drained run with
  `WORKER_CONCURRENCY = 1`; expects the handler saw `["first", "second"]` and the job ids in that
  order. Green: `1 passed, 57 deselected`. **Red with an honest mutation** (scratch, reverted): at
  the start of the test, `admin_sql` re-created the throwaway schema's
  `procrastinate_fetch_job_v2` from `pg_get_functiondef` with
  `ORDER BY jobs.priority DESC, jobs.id ASC` replaced by
  `ORDER BY jobs.scheduled_at ASC NULLS LAST, jobs.priority DESC, jobs.id ASC` (it raises if the
  text is not found), which is the upgrade the test guards against. Only that test's throwaway
  schema was changed, and it was dropped afterwards as usual:

  ```
  E       AssertionError: assert ['second', 'first'] == ['first', 'second']
  FAILED tests/integration/test_job_queue.py::test_a_retry_stamped_at_the_epoch_does_not_jump_the_queue
  1 failed, 57 deselected in 1.83s
  ```

- **Reviewer R2:** the adapter comment now says nothing of ours acts on the 1970 values, and that
  operators see `scheduled_at` through `job_status` and the runbook's query, where 1970-01-01
  means "retried at once".
- **QA Q3:** `test_a_permanent_error_gets_no_retry_whatever_the_clock` renamed
  `test_a_permanent_error_gets_no_retry_decision` (it uses one fixed clock).
- Full files once: `uv run pytest apps/api/tests/test_jobs.py -q` → `126 passed in 6.39s`;
  `uv run pytest tests/integration/test_job_queue.py -q` → `58 passed in 17.12s`.
- `make verify` on `f820e1f` (the commit after it changes only this file):

  ```
  $ make verify
  doctor: all required tools present · lint: All checks passed! · typecheck: Success
  imports: Contracts: 17 kept, 0 broken
  test: 884 passed, 1 warning (+ api-contracts 5, ui 107, web 746)
  secrets-guard: pass · secrets: no leaks found
  integration: 738 passed, 1 skipped, 3 warnings · tenant-isolation: 210 passed, 1 warning
  contract-check: in sync · LLM replay: SKIP (T104, not a pass) · build: Compiled successfully
  RESULT: pass
  ```

  The warnings are the same pre-existing ones named above.

---

## Review — written by the review panel (one round)

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| R1 | note | `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py:241-242`; `docs/runbooks/job-queue.md` §2 | The comment says "a Procrastinate upgrade must re-check" that the fetch orders by `priority, id` and not by `scheduled_at`. That reminder exists only in this code comment. The upgrade checklist in runbook §2 (steps 1 to 6) does not name it, and no test pins the ordering, so the person doing an upgrade, who follows §2, gets no prompt. The impact is small: if a later fetch ordered by `scheduled_at`, epoch-stamped retries would run before older due jobs. That is a change of order, not a lost or hung job. The brief only asked for the comment, so this is not a defect of this task. | Read runbook §2: nothing there mentions `scheduled_at` ordering or the epoch stamp. Suggested follow-up (T090 onward, or the next upgrade task): add one step to §2 saying "check that `procrastinate_fetch_job_*` still does not order by `scheduled_at` (T070 epoch stamp)". | fixed in f820e1f: runbook upgrade step 7, and the pin test (QA Q2) |
| R2 | note | `procrastinate_adapter.py:245-247` | The comment says "nothing of ours reads either" (the 1970 `scheduled` event and `scheduled_at`). That holds for behaviour: nothing reads the 1970 event, and the epoch `scheduled_at` decides nothing. But `ProcrastinateJobQueue.job_status` (around line 622) returns `scheduled_at` to operators, and runbook §3 shows it. The runbook line this task added covers the operator side, so only the comment's wording overstates. | `grep -n scheduled_at apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py` shows `job_status` selecting and returning the column. Possible wording: "nothing of ours decides on either; `job_status` and the runbook query show the 1970 date". | fixed in f820e1f: the comment names `job_status` and the runbook query |

What I checked and found correct:

- **Every claim in the comment, checked against Procrastinate 3.12.0 in `.venv` and the migration:**
  - `RetryDecision.__init__` keeps `retry_at` as given, and its docstring says a past value "may be retried immediately" (`retry.py`).
  - `Worker._persist_job_status` passes `retry_decision.retry_at` on. `RetryDecision` has no `__bool__`, so the `if retry_decision:` check is always true.
  - `JobManager.retry_job` sends `retry_at or utils.utcnow()`. An aware epoch `datetime` is truthy, so it passes through unchanged (`manager.py:568`).
  - `procrastinate_retry_job_v2` sets `scheduled_at = retry_at` as given (migration line 445).
  - `procrastinate_fetch_job_v2` filters on `scheduled_at <= now()` and orders by `priority DESC, id ASC` (lines 305-306). For a `mutex` lock, a waiting job counts as due once `scheduled_at <= now()`, so an epoch stamp behaves as `now − 5 s` did when the two clocks agreed.
  - `procrastinate_finish_job_v1` leaves `scheduled_at` alone.
  - The scheduled-events trigger fires on `todo` with a non-null `scheduled_at`, which produces the 1970 event.
  - `delete_old_jobs` deletes a job only when it has no recent event, and the finish event is recent. Both stalled-job queries read `started` events or heartbeats, never `scheduled` ones.
  - The worker path for a `CancelledError` (`worker.py` 334-345) still asks the strategy, so the epoch stamp on a shutdown abort is real behaviour.
- **The stamp is correct and as simple as it can be.**
  - Only `wait == 0` gets `RETRY_AT_ONCE`. Any wait above 0 keeps `clock() + wait`.
  - `JobDefinition` rejects a negative `retry_wait_seconds` (`port.py:82`), so no third branch is needed.
  - `_RetryByDefinition` is built only in `_register`.
  - The clock parameter is keyword-only and defaults to `utc_now`. `git diff main...HEAD -- apps/workers` is empty (0 lines).
- **Removing the guard is sound.**
  - The only definition with a wait is `SLOW_JOB` (`grep -rn retry_wait_seconds tests apps/workers apps/api/tests`). Every other retried job in a drained run, including those in `test_job_principal.py`, now gets the epoch stamp.
  - The test of a waited retry compares the host's clock with the host's clock.
  - Criterion 10's grep prints nothing. `test_queue_clock.py` is gone. No file outside the historical task files names the guard.
- **Criterion 12:** the diff of `test_job_queue.py` changes no existing `(status, attempts)` assertion and does not touch `test_a_retry_wait_defers_the_next_attempt_without_sleeping`.
- **Docs.**
  - The `testing.md` bullet matches the code. `LEEWAY_SECONDS` is 10 in `_jwt.py:46`, and the check is in `tests/integration/conftest.py`.
  - The `references/job-queue.md` line 15 sentence and the runbook §3 line are accurate.
  - Both files are in the diff under the orchestrator's yes to Open question 1.
- **Scope and invariants.**
  - The diff touches only the owned files plus those two approved docs. There is no migration, no dependency and no new env var.
  - Nothing on the do-not-touch list changed.
  - No tenant, RLS, model or secret path is involved. The fake is unchanged.
- **Tests I ran myself:**
  - `uv run pytest apps/api/tests/test_jobs.py -q` gave `125 passed`.
  - `uv run pytest tests/integration/test_job_queue.py -q -k "runs_at_once_whatever_the_worker_clock or still_follows_the_worker_clock or scheduled_in_the_databases_future or retry"` gave `4 passed, 53 deselected`.
  - Criterion 4's `grep` prints nothing.
  - I did not repeat the red runs on the old formula. The `qa-reviewer` covers them.

Verdict: **ready for verification.** I found 0 blockers, 0 majors, 0 minors and 2 notes. Neither note blocks the merge.

### Tests — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | minor | `apps/api/tests/test_jobs.py:1232`, `tests/integration/test_job_queue.py:947` | The boundary between "no wait" and "a wait" is not tested. The only waited definition is `SLOW_JOB` (3600 s), so a slip that sends short waits to the epoch survives. The brief names this as its first risk ("only a no-wait retry gets the epoch"). The input that gets through is a definition with `retry_wait_seconds=1` (or 30, or 60): it would retry at once against a failing provider, and every test stays green. | Mutation M4 (scratch, reverted): in `_RetryByDefinition`, `if wait == 0:` → `if wait <= 1:`. Result: unit `8 passed` and integration (`runs_at_once…`, `still_follows…`, `retry_wait_defers…`, `fails_once_then_succeeds…`) `4 passed`. Fix: add a unit case with a `retry_wait_seconds=1` definition on the fixed clock and expect `FIXED + 1 s`. | fixed in f820e1f: `test_a_one_second_wait_is_stamped_by_the_clock_not_at_the_epoch`; `wait <= 1` mutation red (Build log, Fix pass) |
| Q2 | minor | `tests/integration/test_job_queue.py` (no test); `docs/runbooks/job-queue.md` §2 | The safety argument for the epoch stamp has two parts: "the fetch orders by `priority, id`, so the 1970 stamp moves no job ahead" and "a Procrastinate upgrade must re-check that". Only the adapter's comment carries them. No test pins the fetch order, and the upgrade runbook's checklist (§2, steps 1–6) does not name the re-check. The input that gets through is an upgrade migration whose `procrastinate_fetch_job` orders by `scheduled_at`. Every retried job would then jump ahead of all waiting new jobs, and the whole suite would stay green. | Fix, at the integration layer and with no sleep: enqueue A, then B. Use `admin_sql` to set B's `scheduled_at = '1970-01-01'` (the retry stamp). Run a drained worker on one handler and assert the call order is `[A, B]`. A fetch ordered `scheduled_at ASC` (NULLs last) runs B first and turns the test red. Alternatively (docs, the reviewer's call), add the check as a step of runbook §2. | fixed in f820e1f: runbook upgrade step 7 and `test_a_retry_stamped_at_the_epoch_does_not_jump_the_queue`; red with the fetch reordered by `scheduled_at` (Build log, Fix pass) |
| Q3 | note | `apps/api/tests/test_jobs.py:1237` | `test_a_permanent_error_gets_no_retry_whatever_the_clock` uses one fixed clock, so the name claims more than the test checks. The assertion itself discriminates: `NOTE_JOB` has `max_attempts=3`, so with `attempts=0` it is the error alone that gives `None`. | Rename the test, or parametrize it over the same three clocks as the no-wait test. | fixed in f820e1f: renamed `test_a_permanent_error_gets_no_retry_decision` |
| Q4 | note | guard removal (whole suite) | **Checked: removing T049's guard is safe.** I read every integration and tenant-isolation reference to `datetime.now`, `time.time`, `now()`, `scheduled_at` and heartbeat. No queue test now needs the laptop clock and the database clock to agree within seconds. (a) Every drained-run retry in `test_job_queue.py` and `test_job_principal.py` uses `retry_wait_seconds = 0`, the default; only `SLOW_JOB` sets a wait (grep). (b) `test_a_retry_wait_defers…` (line 996) and the new residual test (line 947) compare a stamp made by the host clock with the host clock. The database clock would matter only if it ran more than 1 h ahead (2 h for the residual test); the old guard did not cover that direction either. (c) The mechanism test and the heartbeat paths (`procrastinate_update_heartbeat_v1`, `prune_stalled_workers_v1`, `test_worker_process.py:1040`) use the database's own `now()` on both sides. (d) The adapter reads the host clock in one place only, `utc_now` (the default clock). The one remaining test outcome that depends on the two clocks agreeing is the token check in `tests/integration/conftest.py:499` (`token_clock_skew`, 10 s leeway, on every `sign_up`). That is deliberate, it is outside this task, and `testing.md` now names it as the place a drift shows. | — | no action: a check, not a defect |
| Q5 | note | what was checked | I mapped each criterion to its test: 1 → the parametrized no-wait unit test (ahead / behind / 2099); 2 → `…stamped_by_the_injected_clock`; 3 → the permanent, last-attempt and `CancelledError` unit tests; 6 → `…keyword_only_and_defaults…`; 7 and 8 → `…runs_at_once_whatever_the_worker_clock_says` (it asserts the literal epoch); 9 → `…still_follows_the_worker_clock`; 11 → the mechanism test (body unchanged). In the diff, no existing `(status, attempts)` assertion changed (12). The removed names leave no reference outside history task files and the stale `BOARD.md` row. Baseline targeted runs: unit `8 passed`; integration `4 passed`. **Mutations** (each on `procrastinate_adapter.py` alone, reverted with `git checkout`, tree clean afterwards): **M1** `if wait == 0` → `if True` (every retry at the epoch): unit wait test red; integration residual test and `retry_wait_defers` red (`(FAILED, 3) != (TODO, 1)`). **M2** waited stamp ignores the injected clock (`utc_now()`): unit wait test red; integration residual test red. **M3** `_register` given `utc_now` instead of `self._clock`: unit all green; integration residual test red, so the wiring is pinned only at the integration layer, which is acceptable. **M4**: survived (Q1). **M5** T049's formula with the clock injected (`self._clock() - 5 s`): the 3 no-wait unit cases and the `CancelledError` case red; integration `runs_at_once…` red. The builder's 1971 mutation (criterion 8) was not repeated; M5 already shows that the literal-epoch tests discriminate. Reliability: no sleep, no real provider. The skewed tests build their own adapter on the throwaway schema and login through `make_queue`, so they need no shared state. The default-clock test brackets `utc_now()` between two wall-clock readings, which a backwards NTP step could break in theory; this is not worth a finding. | — | no action: a record of what was checked |

Verdict: **ready** (0 blocker, 0 major, 2 minor, 3 notes). Each acceptance criterion has a test that goes red when it breaks, at the right layer: the stamp at unit level, and skew independence and the stored stamp on the real stack. The red-first evidence holds up when re-run (M5). The two minors are gaps a later change could slip through: a short wait sent to the epoch (Q1), and a library upgrade that reorders the fetch (Q2). Neither is a wrong test.

---

## Verification — written by `verifier`

Per acceptance criterion: the command or steps, and the actual output.

Run by the verifier on `task/T070-queue-retry-clock` at `0fd4f18`, worktree root, Node 24, the
shared stack up (`make status` → `STACK: up`). No "hold shared-stack runs" was in force. Every
scratch change below was reverted with `git checkout`, and `git status --short` was empty after
each one.

**Summary: 18 criteria — 18 pass, 0 fail, 0 unverified.** (15 applies: the orchestrator said yes
to Open question 1.)

| # | Result | Evidence (below) |
|---|---|---|
| 1 | pass | E1 green, E7 red on the old formula |
| 2 | pass | E1 (`…stamped_by_the_injected_clock`, fixed clock, exact `T + 3600 s`) |
| 3 | pass | E1 (permanent error, last attempt, `CancelledError` at the epoch) |
| 4 | pass | E2 (grep prints nothing) |
| 5 | pass | Read in `git diff main...HEAD -- …/procrastinate_adapter.py`: the comment names `now()` on the database's clock in `procrastinate_fetch_job_v2`, why a fixed past instant, the waited-retry residual ("a skew of `s` seconds lengthens or shortens that wait by `s` (a delay, never a hang)") and the 1970 `scheduled` event and `scheduled_at` |
| 6 | pass | E1 (keyword-only, default `utc_now`, builds with no clock), E2 (`git diff main -- apps/workers` 0 lines), E3 (`126 passed`) |
| 7 | pass | E4 green, E7 red: `(TODO, 1)` on the old formula |
| 8 | pass | The test asserts `scheduled_at == datetime(1970, 1, 1, tzinfo=UTC)` (in the diff); E8: the 1971 constant turns it and criterion 1's tests red |
| 9 | pass | E4 (`…still_follows_the_worker_clock`: `(TODO, 1)`, `scheduled_at > now + 110 min`) |
| 10 | pass | E2 (file absent, grep prints nothing) |
| 11 | pass | E4 passes; body read above: only `admin_sql` on the throwaway schema, no `monkeypatch`, docstring explains the epoch stamp |
| 12 | pass | E5: the only `(status, attempts)` lines in the diff are two added ones; `retry_wait_defers` is not in the diff and passes (E4) |
| 13 | pass | E6: 5 × `58 passed`, importing modules `227 passed` |
| 14 | pass | E2 (`testing.md` grep prints nothing); the bullet (in the diff) says no guard, epoch stamp, waited retry follows the worker's clock, token check `LEEWAY_SECONDS` 10 s and the restart remedy |
| 15 | pass | E2 (stale "five seconds for more margin" gone); line 15 now states the epoch stamp and its reason |
| 16 | pass | `make verify` lint and typecheck stages (E9) |
| 17 | pass | E9: `RESULT: pass`; LLM replay `SKIP` (T104), not a pass |
| 18 | pass | E10: only owned files plus `docs/references/job-queue.md` and `docs/runbooks/job-queue.md` (orchestrator-approved); lane B's files untouched |

**E1 — criteria 1, 2, 3, 6 (unit, green)**

```
$ uv run pytest apps/api/tests/test_jobs.py -k "epoch or stamped or permanent_error_gets or last_attempt_gets or keyword_only" -p no:cacheprovider -rA 2>&1 | grep -E "^PASSED|^FAILED"
PASSED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[a-day-ahead]
PASSED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[a-day-behind]
PASSED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[fixed-2099]
PASSED apps/api/tests/test_jobs.py::test_a_retry_with_a_wait_is_stamped_by_the_injected_clock
PASSED apps/api/tests/test_jobs.py::test_a_one_second_wait_is_stamped_by_the_clock_not_at_the_epoch
PASSED apps/api/tests/test_jobs.py::test_a_permanent_error_gets_no_retry_decision
PASSED apps/api/tests/test_jobs.py::test_the_last_attempt_gets_no_retry
PASSED apps/api/tests/test_jobs.py::test_a_shutdown_abort_with_attempts_left_is_retried_at_the_epoch
PASSED apps/api/tests/test_jobs.py::test_the_clock_is_keyword_only_and_defaults_to_the_real_utc_time
```

**E2 — criteria 4, 6, 10, 14, 15 (greps)**

```
$ grep CLOCK_SKEW
exit 1
$ ls test_queue_clock.py
ls: tests/integration/test_queue_clock.py: No such file or directory
$ grep guard names
exit 1
$ testing.md grep
exit 1
$ git diff main -- apps/workers | wc -l
       0
$ grep job-queue.md
exit 1
```

The commands behind those labels, in order:
`grep -rn "CLOCK_SKEW" apps tests docs --exclude-dir=node_modules --exclude-dir=.venv`;
`ls tests/integration/test_queue_clock.py`;
`grep -rn "queue_clock\|check_queue_clock\|host_clock\|SKEW_MARGIN\|queue clock skew" apps tests docs --exclude-dir=node_modules --exclude-dir=.venv`;
`grep -n "CLOCK_SKEW_SECONDS\|queue clock skew\|proposed T070" docs/process/testing.md`;
`git diff main -- apps/workers | wc -l`;
`grep -n "five seconds for more margin" docs/references/job-queue.md`. Exit 1 from `grep` = no match.

**E3 — criterion 6 (unit file in full)**

```
$ uv run pytest apps/api/tests/test_jobs.py -q -p no:cacheprovider 2>&1 | tail -3
........................................................................ [ 57%]
......................................................                   [100%]
126 passed in 6.37s
```

**E4 — criteria 7, 9, 11, 12 (integration, green)**

```
$ uv run pytest tests/integration/test_job_queue.py -p no:cacheprovider -rA -k "runs_at_once_whatever_the_worker_clock or still_follows_the_worker_clock or scheduled_in_the_databases_future or does_not_jump_the_queue or retry_wait_defers" 2>&1 | grep -E "^PASSED|^FAILED|passed|failed"
PASSED tests/integration/test_job_queue.py::test_a_job_scheduled_in_the_databases_future_is_not_fetched_in_a_drained_run
PASSED tests/integration/test_job_queue.py::test_a_retry_with_no_wait_runs_at_once_whatever_the_worker_clock_says
PASSED tests/integration/test_job_queue.py::test_a_retry_with_a_wait_still_follows_the_worker_clock
PASSED tests/integration/test_job_queue.py::test_a_retry_stamped_at_the_epoch_does_not_jump_the_queue
PASSED tests/integration/test_job_queue.py::test_a_retry_wait_defers_the_next_attempt_without_sleeping
======================= 5 passed, 53 deselected in 0.92s =======================
```

**E5 — criterion 12 (no existing expectation edited)**

```
$ git diff main...HEAD -- tests/integration/test_job_queue.py | grep -E "^[-+].*(JobStatus\.|retry_wait_defers)"
+    assert (snapshot.status, snapshot.attempts) == (JobStatus.SUCCEEDED, 2)
+    assert (snapshot.status, snapshot.attempts) == (JobStatus.TODO, 1)
```

**E6 — criterion 13 (5 sequential runs, then the importing modules)**

```
$ for i in 1 2 3 4 5; do echo "run $i: $(uv run pytest tests/integration/test_job_queue.py -q -p no:cacheprovider 2>&1 | tail -1)"; done
run 1: 58 passed in 15.88s
run 2: 58 passed in 16.12s
run 3: 58 passed in 15.65s
run 4: 58 passed in 15.89s
run 5: 58 passed in 16.08s
$ uv run pytest tests/integration/test_job_principal.py tests/integration/test_worker_process.py tests/integration/test_queue_schema.py tests/integration/test_queue_role_guard.py -q -p no:cacheprovider 2>&1 | tail -1
227 passed, 2 warnings in 74.11s (0:01:14)
```

**E7 — criteria 1, 3, 7 red on the old formula (verifier's own scratch revert, clock still injected)**

The stamp replaced, by a script, with T049's formula on the injected clock:

```
$ git diff | grep '^[-+] '
-        if wait == 0:
-            retry_at = RETRY_AT_ONCE
-        else:
-            retry_at = self._clock() + timedelta(seconds=wait)
+        retry_at = self._clock() + timedelta(seconds=wait or -5)
$ uv run pytest tests/integration/test_job_queue.py -q -p no:cacheprovider -k runs_at_once_whatever_the_worker_clock 2>&1 | grep -E "^E |^FAILED|passed|failed" | head -8
E       AssertionError: assert (<JobStatus.TODO: 'todo'>, 1) == (<JobStatus.S...ucceeded'>, 2)
E         
E         At index 0 diff: <JobStatus.TODO: 'todo'> != <JobStatus.SUCCEEDED: 'succeeded'>
E         Use -v to get more diff
FAILED tests/integration/test_job_queue.py::test_a_retry_with_no_wait_runs_at_once_whatever_the_worker_clock_says
1 failed, 57 deselected in 0.74s
$ uv run pytest apps/api/tests/test_jobs.py -q -p no:cacheprovider -k "epoch" 2>&1 | grep -E "^FAILED|passed|failed"
FAILED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[a-day-ahead]
FAILED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[a-day-behind]
FAILED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[fixed-2099]
FAILED apps/api/tests/test_jobs.py::test_a_shutdown_abort_with_attempts_left_is_retried_at_the_epoch
4 failed, 1 passed, 121 deselected in 0.22s
$ git checkout -- apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py; git status --short
```

(`git status --short` printed nothing.) Green on the restored head: E1 and E4.

**E8 — criterion 8 mutation (constant moved to 1971, scratch, reverted)**

```
-RETRY_AT_ONCE = datetime(1970, 1, 1, tzinfo=UTC)
+RETRY_AT_ONCE = datetime(1971, 1, 1, tzinfo=UTC)
FAILED tests/integration/test_job_queue.py::test_a_retry_with_no_wait_runs_at_once_whatever_the_worker_clock_says
1 failed, 57 deselected in 0.81s
FAILED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[a-day-ahead]
FAILED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[a-day-behind]
FAILED apps/api/tests/test_jobs.py::test_a_retry_with_no_wait_is_stamped_at_the_epoch_whatever_the_clock[fixed-2099]
FAILED apps/api/tests/test_jobs.py::test_a_shutdown_abort_with_attempts_left_is_retried_at_the_epoch
4 failed, 1 passed, 121 deselected in 0.21s
$ git status --short
```

(Same two `pytest` commands as E7, each piped to `grep -E "^FAILED|passed|failed"`; `git status
--short` printed nothing after `git checkout`.)

**E9 — criteria 16, 17: `make verify` on `0fd4f18`** (log trimmed by whole lines with `grep`)

```
$ make verify
== doctor ==
doctor: all required tools present
== lint ==
All checks passed!
== typecheck ==
Success: no issues found in 67 source files
== imports ==
Contracts: 17 kept, 0 broken.
== test ==
================== 884 passed, 1 warning in 79.87s (0:01:19) ===================
packages/api-contracts test:       Tests  5 passed (5)
packages/ui test:       Tests  107 passed (107)
apps/web test:       Tests  746 passed (746)
== secrets-guard ==
secrets-guard: pass
== secrets ==
INF no leaks found
== integration ==
============ 738 passed, 1 skipped, 3 warnings in 226.94s (0:03:46) ============
== tenant-isolation ==
======================= 210 passed, 1 warning in 46.95s ========================
== contract-check ==
contract-check: in sync (openapi.json, src/schema.ts)
== LLM replay ==
SKIP LLM replay - not implemented yet, delivered by T104
== build ==
✓ Compiled successfully in 346ms
RESULT: pass
```

The LLM-replay stage is a `SKIP` (T104), not a pass. The warnings are the pre-existing
`StarletteDeprecationWarning` and, in integration, two `SAWarning: transaction already
deassociated from connection` in `test_job_principal.py`; the Build log names them as
pre-existing, and I did not re-run `main` to confirm. The gitleaks line is shown without its ANSI
colour codes and timestamp.

**E10 — criterion 18 (scope) and lane B's files**

```
$ git diff --stat main...HEAD
 .../aibos_api/core/jobs/procrastinate_adapter.py   |  50 +-
 apps/api/tests/test_jobs.py                        |  89 +++
 docs/process/testing.md                            |  12 +-
 docs/references/job-queue.md                       |   2 +-
 docs/runbooks/job-queue.md                         |   7 +
 tasks/T070-queue-retry-clock.md                    | 783 +++++++++++++++++++++
 tests/integration/test_job_queue.py                | 170 +++--
 tests/integration/test_queue_clock.py              |  45 --
 8 files changed, 1008 insertions(+), 150 deletions(-)
$ git diff --stat main...HEAD -- tests/integration/test_user_transaction_deadline.py tests/integration/test_identity.py apps/workers
```

(The second command printed nothing: neither lane B file nor `apps/workers` is touched. The merge
base is `main` at `71e0aa4`.)

**Two things the brief did not list (verifier's own, in a throwaway copy of the test file,
`tests/integration/test_zz_verifier_scratch.py`, deleted afterwards, `git status` clean)**

1. A worker clock an hour **behind** (the other direction), `NOTE_JOB` failing twice: the job
   still ran three times in one drained run, and the stored stamp was the epoch.
2. A job that always fails, on the +1 h clock (`TWICE_JOB`, `fail_times=99`): it ended `failed`
   after exactly 2 calls, no hang and no extra run.

```
$ uv run pytest tests/integration/test_zz_verifier_scratch.py -p no:cacheprovider -q -s -k verifier 2>&1 | grep -E "BEHIND|ALWAYS-FAIL|passed|failed|^E "
..........................................................BEHIND succeeded 3 1970-01-01 00:00:00+00:00
.ALWAYS-FAIL failed 2 2
60 passed in 16.28s
```

(`-k verifier` matched the module name too, so the 58 copied tests ran as well.)

**Definition of done (every task; no tag applies)**

- [x] Every acceptance criterion shown working, with evidence above.
- [x] `make verify` passes on the branch, output pasted (E9).
- [x] New behaviour has tests; the fix has tests that failed before it (E7).
- [x] Review panel ran its one round: reviewer 0 blocker / 0 major, qa-reviewer 0 blocker /
      0 major; the minors (Q1, Q2) and notes were handled in fix pass `f820e1f`.
- [x] Nothing outside scope: E10; the two extra docs are under the orchestrator's yes.
- [x] No secrets (`make secrets`: no leaks found), no real customer data, no commented-out code
      seen in the diff.
- [x] Docs made untrue are updated in the same branch (`testing.md`, `references/job-queue.md`,
      `runbooks/job-queue.md`).
- [ ] Pull request merged with green CI, board row `done`, Outcome section: not yet; the
      orchestrator's step.

Definition-of-done lines not met: only the merge line (PR, CI run, board row, Outcome), which is
after verification.

---

## Outcome — written by the orchestrator

- Merged as: pull request #71, 8ad9166 (2026-12-01); CI https://github.com/giladmeidan/ai_recepcionist/actions/runs/46709246831
- Follow-up tasks created: none.
- Docs, rules or skills changed because of what we learned: `docs/process/testing.md` ("The clock"
  bullet), `docs/references/job-queue.md` (the "five seconds" sentence), `docs/runbooks/job-queue.md`
  (upgrade step 7: re-check the fetch order; a 1970 `scheduled_at` means "retried at once").

### Draft from the T070 task session (for the lane A orchestrator; BOARD and HANDOFF not edited)

Review: one round, `reviewer` (0 blocker, 0 major, 0 minor, 2 notes) and `qa-reviewer` (0 blocker,
0 major, 2 minor, 3 notes); every minor and note fixed in one pass (`f820e1f`). Verification: 18 of
18 criteria pass on `0fd4f18` (`4652744`), `make verify` `RESULT: pass` with the LLM-replay stage
`SKIP` (T104), not a pass for that stage.

- **Remove or narrow: removed.** After the fix no queue test needs the laptop and the database
  clocks to agree: every retry in a drained run has no wait (stamped at the epoch), and the one
  waited retry (`SLOW_JOB`) compares a host-clock stamp with the host clock. The guard, its wiring
  test and `tests/integration/test_queue_clock.py` are gone; the mechanism test stays as the reason
  for the epoch stamp. A +1 h worker-clock integration test replaces the guard and closes T049 review
  Q3 (it pins the stored stamp) and Q5 (it does not depend on one clock reading per module).
  `test_job_principal.py`'s drained retries (T047), which never had the guard, are covered too.
- **Residual, no row:** a retry with a real wait is still stamped by the worker's clock, so a skew
  of `s` seconds shifts that wait by `s` (a delay, never a hang). A database-side stamp would need a
  change to Procrastinate's SQL.
- **Board:** T070 → `done` with its pull request. No new rows.
- **HANDOFF, Known Issue (the "queue clock skew" line) becomes:** "A retry with no wait is stamped
  at the epoch (T070), so the Docker VM clock no longer affects the job-queue retry tests; a waited
  retry still follows the worker's clock. A Docker VM clock drift now shows only in the token check
  (`clock skew: the token was issued ...` in tests that sign up): restart Docker Desktop
  (`make down`, `make up`). Leaked queue test schemas: the query in `docs/process/testing.md`
  (T049)."
- **HANDOFF, the T049 done-line:** "tests now fail with a "queue clock skew" message; the fix is
  T070" becomes "fixed in T070 (no-wait retries stamped at the epoch; the guard removed)".
- **HANDOFF, new done-line:** "T070 queue retry clock, pull request #N. A retry with no wait is
  stamped 1970-01-01, so a drained worker retries it at once whatever the Docker VM clock says; the
  adapter takes an injected `clock=` for waited retries. T049's `queue clock skew` guard is removed.
  A Procrastinate upgrade must re-check that the fetch still orders by `priority, id` (runbook §2
  step 7, pinned by a test)."


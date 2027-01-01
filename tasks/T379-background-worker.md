---
id: T379
title: Customers' WhatsApp replies never wait behind a file reading
group: upgrades
track: full
tags: schema, ai
depends:
touches: `apps/workers`, `apps/api/src/aibos_api/core/jobs`, job definitions of `channels` and `simulation`, a migration in the `procrastinate` schema, `scripts/start.sh`, runbook, an ADR
status: review
lane: project thread
branch: task/T379-background-worker
pr: 243
done:
waits:
spend:
---
# T379: Customers' WhatsApp replies never wait behind a file reading

## Brief — written by `planner` (2027-01-01, at 1e8d0e5, from the plan the owner approved)

### Goal
A customer gets an answer at the usual speed while another salon reads a file, plays a simulation or has a busy hour. Today one worker runs one job at a time for every salon (`procrastinate_adapter.py:123`), and a reading may take 300 s (`sources/extract.py:76`). It is a base for the pilot (Phase 4). No hosting vendor is assumed.

### In scope
1. Two lanes in the queue. `customers`: `channels.whatsapp_turn`. `background`, the default: readings, simulations, billing, calendar clean-up.
2. One program, one process per lane (`--lane customers|background|all`), each stopped, restarted and multiplied alone. `make start` runs both. `all`, also what no flag means, is one process for a small set-up and for tests.
3. Jobs at once, bounded settings per process: customers 8, background 2. Fairness: at most 3 customer turns of one salon at once (a setting), and 1 background job.
4. Order in the background lane: saving a card, then readings, then the rest, simulations last.
5. One migration step: the new enqueue, with lane, priority and place checked against fixed lists in the database; the same callers as today, no new right on any table.
6. Connection pools sized from the number of jobs, the total in the runbook, and ADR-047 (it changes ADR-016's "one at a time").

### Out of scope
How a file is stored and read (T378); alerts (T381); the same limits over several copies of the API (T383); anything the receptionist says (no prompt change, so no paid run). Also: dropping the old enqueue functions, and the library's 5 s poll, which stays as it is.
`channels/turn.py` (T353) and `sources/jobs.py` (T378) must not change. T378 owns one reading; its storage key will go to the background lane only, through design point 6.

### Design, settled from the code (library = Procrastinate 3.12 in `.venv`; schema = `20261128164214_procrastinate_schema.sql`)
1. **The definition says it.** `JobDefinition` gets `lane` (default `background`), `priority` (default: a reading's, because `sources/jobs.py` does not change) and an optional "spread by" that takes an id from the payload. Priorities: turn 40, `billing.save_card` 30, default 20, close, collect, reconcile and the sample 10, `simulation.scenario` 0. Call sites stay as they are: the adapter works out lane, priority and place for `enqueue` and `enqueue_once`.
2. **The lock.** The database writes `<business id>:<lane>:<place>`, mode `mutex`. Place: `contact_id.int % WORKER_TURNS_PER_BUSINESS` for a turn (contact ids are random), 0 for background.
   - It holds for the whole attempt, the commit included: the job is `doing` from the fetch until the library's finish or retry, and a unique index allows one `doing` job per lock (schema:138, 277).
   - A job scheduled for later (quiet gap, `defer`, a retry's wait) does not hold its place (schema:285-291). A turn that schedules itself again gets a new, higher id, so it goes behind those already waiting in its place.
   - `queueing_lock` is separate and its text does not change (`whatsapp_turn:<contact>`), so old and new code still join one waiting job. A retry keeps lane, lock and priority (schema:441-450).
   - Two workers can pick the same lock as a job becomes due: the index refuses one and the library reads that as "no job" (`manager.py`, `fetch_job`). Nothing is lost; that worker looks again within 5 s.
3. **A worker that dies** leaves its jobs `doing`, so their places are held until a sweep: the heartbeat must be 30 s old and a sweep runs every 60 s, so up to about 90 s for that third of one salon's customers. Every process therefore knows ALL definitions and binds only its lane's handlers: whichever lane lives sweeps both, and an unknown name is left alone (adapter:718-720).
4. **New danger, closed here:** if the library cannot write a job's end (a short database fault), the job stays `doing` under a live worker, no sweep takes it, and with a lock its place would stay shut until a restart. The adapter remembers the jobs whose run ended here; its sweep treats one still `doing` 30 s later like a stalled one. A job that started again is not touched.
5. **State written for one job at a time, checked:** the spend gate reserves under a lock (`platform_cap.py:178`), one per process; the model port is built with no await between check and use; Google tokens have a lock per connection; the WhatsApp token is never kept; the demo calendar re-reads the `bookings` rows before every read and write, and the reconciler never removes from it; the simulator's adapter keeps no state. To change: `calendar_reconcile.py:30-43` and `simulation/jobs.py:9-13` rest on "one at a time"; the background lock now gives both, so correct the words.
   New with 3 turns of one salon: two customers can want one hour at the same moment. The guards exist (the booking claim, the diary's exclusion constraint) and get a test through the worker.
6. **One place builds a lane.** A new `aibos_workers/lanes.py` gives each lane its handlers and runs only the set-up that lane needs (today `worker.py:411-443`). Customers: model, WhatsApp, calendars. Background: model, demo sites, simulation, reconciler with its own calendars, payments. The ticks (billing, collection, reconciler) run where their job is handled, so in `background` and `all` only; two background processes are safe (the queueing lock). The sweep runs in every process. `worker.py` stays the only file that opens the database.
7. **Who may queue.** Today `aibos_enqueue_v1` is for `aibos_api` and `aibos_job`, `aibos_enqueue_v2` (delay, one waiting job) for `aibos_job` only. To keep exactly that: `aibos_enqueue_v3(task, payload, lane, priority, place)` for both; `aibos_enqueue_v4`, the same plus queueing lock and delay, for `aibos_job` only.
   - Same shape as v2: `SECURITY DEFINER`, empty `search_path`, qualified names, the business only from the transaction's marked setting, one fixed refusal (22023) that repeats nothing.
   - Lists: lane `customers` with priority 40 and place 0 to 7; lane `background` with 0, 10, 20 or 30 and place 0. No caller gives a lock text, so none can name another business's.
   - Two files applied together, because the tests' throwaway schemas cannot grant to `aibos_job`: `*_procrastinate_enqueue_lanes.sql` (functions, `aibos_api`) and `*_enqueue_lanes_job_grants.sql`. Creates: v3, v4. Alters: nothing. Uses: `procrastinate_defer_jobs_v2`, its row type and lock mode, `aibos_api`, `aibos_job`.
8. **Jobs already in `default`.** v1 and v2 stay and still write there. At start before the first fetch, and after each sweep, a process moves the `todo` rows of its own lane's tasks from `default` to the lane, with the priority and lock a new job would get (the queue role may update this table). A row whose payload does not validate moves without a lock and fails as today. Rejected: one update in the migration, which misses what old processes write afterwards.
   **Restart order, for the runbook:** the migration; the API and the webhook listener; then stop the old worker and start the two lanes. An old worker reads every queue, obeys the locks (they are in the database) and may stay until then. A lane started before the API still works: old rows wait at most 60 s. Going back to the old code works the same way.
9. **Settings** in `core/settings.py`, bounded: `WORKER_CUSTOMER_JOBS` 8 (2 to 32), `WORKER_BACKGROUND_JOBS` 2 (1 to 16), `WORKER_TURNS_PER_BUSINESS` 3 (1 to 8), which must be lower than the first or the process does not start: otherwise one salon could fill the lane. The API reads the last one too; if the two differ, only the grouping differs. `all` runs the sum of both, every queue, customers first; readings can still fill it, so criterion 1 is promised only for two processes.
10. **Connections, at most, per process.** A job holds one for its whole attempt and takes more for short writes; a reading asks for 3 parts at a time (`reading.py`, `CONCURRENCY`).

| Process | Jobs' engine | Spend gate | Queue pool + LISTEN | Ticks | Total |
|---|---|---|---|---|---|
| `customers`, 8 jobs | 2 × 8 + 2 = 18 | 4 | 3 + 4, + 1 | none | 30 |
| `background`, 2 jobs | 2 × (1 + 3) + 2 = 10 | 4 | 3 + 1, + 1 | 2 | 21 |
| Today's one worker | 15 (library default) | 15 | 3 + 1 | 15 | 49 |

   The API can open 45 more (three engines of 15; T383's). The sizes are passed to `create_engine`, `open_business_scope` and `build_platform_gate`; without them nothing changes for the API. The builder reads `max_connections` on the local stack and measures the peak in step 5. If the sum with the API does not fit, stop and report.

### Steps (each leaves the checks green)
1. The migration and the queue adapter; old callers still work. `security-reviewer` reads this step when it is ready. 2. Lanes, settings and pools in the worker. 3. The locks, the order of work, design points 4 and 8. 4. `make start`, the runbook, the ADR. 5. The load test.

### Acceptance criteria
Scripted model and fake WhatsApp, on the local stack; no paid call. [CI] = a fast test in CI; [once] = the full numbers, run once by `tests/load/worker_lanes.py`, output in `tasks/evidence/T379/`.
1. While a reading of 300 s runs, a customer of another salon gets the reply as fast as with no reading (within 1 s of it). [CI: the reading hangs until released · once: 300 s]
2. 24 customers of 12 salons write at the same moment, each answer takes 5 s of model time: all are answered within 30 s (one at a time it takes over 120 s). [CI: 0.5 s answers; 8 at once reached and never passed, never more than 3 of a salon · once]
3. One salon with 50 waiting customers does not delay a customer of another salon by more than one turn. [CI: by the order of starts, not by the clock · once]
4. Two customer workers and 200 messages of 20 contacts: no message is answered twice or lost, no two turns of one contact overlap, and each contact's replies go out in order. [CI: two workers in one process · once: two processes]
5. Killing one lane's process leaves the other working; its jobs are run again as today. [CI: SIGKILL, each lane in turn, heartbeat aged by SQL; the living lane sweeps]
6. Jobs queued before the change are run after it. An older worker beside the new function does no harm; the runbook says what to restart first. [CI: v1 and v2 rows of every kind, one delayed, one left `doing` · once: the merge base's worker beside both lanes]
7. The spend caps are still read before each turn. The most they can be passed by is written in the ADR and tested. [CI: three turns start just under the salon's cap, a fourth is refused; the platform cap with both gates]
8. The tenant-isolation tests pass, and the new function refuses an unknown lane, a caller without the right and another business. [CI: both functions, each list's edges, no marker, a stale marker, another business's id, a planted `pg_temp` type]

### Files likely touched
- `supabase/migrations/` (two files); `apps/api/src/aibos_api/core/jobs/{port,procrastinate_adapter,business,fake}.py`, `core/{db,settings}.py`, `modules/llm/platform_cap.py`, `modules/channels/jobs.py`, `modules/simulation/jobs.py`, `modules/billing/jobs.py`
- `apps/workers/src/aibos_workers/`: `worker.py`, new `lanes.py`, `whatsapp.py`, `billing.py`, `calendar_reconcile.py`, `sample.py`; `.env.example`; **guarded:** `scripts/start.sh` (the worker started once per lane, both pids in the stop and watch lists, nothing else) and one line in `CLAUDE.md`
- Tests: new `tests/integration/test_worker_lanes.py` (joins the `rest` group), `tests/load/worker_lanes.py`; `test_worker_process.py` (pins concurrency 1), `test_job_queue.py`, `test_queue_schema.py`, `test_job_role.py`, `test_worker_login.py`, `tests/support/migration_window.py`, `tests/tenant-isolation/test_schema_self_check.py`; `apps/workers/tests/`; `apps/api/tests/{test_jobs,test_settings,test_whatsapp_sim}.py` (the last counts the start lines)
- Docs: new ADR-047 (T380 has 048, T378 has 049) and the README's list; dated notes in ADR-016, 030, 032, 036, 039; `overview.md` §2 and §4; `runbooks/job-queue.md` §4 and §5; `references/job-queue.md`

### Tests
Unit: definition to lane, priority and place; settings bounds; which lane gets which handlers, set-up and ticks; the fake. Integration on throwaway schemas and databases, with events instead of sleeps and a quiet gap of 0: the criteria marked CI, about 60 s in all. Also: a job whose end could not be written frees its place; order inside the background lane; two customers of one salon confirm one hour together (one booking, the other is told it is taken); a deferred turn lets another contact of its place go first.

### Review panel
`reviewer` · `security-reviewer` (new definer functions and grants, the WhatsApp job's principal) · `qa-reviewer` (`schema`, `ai`; races, kills, old and new code together) · `eval-engineer` (`ai`: confirms that no request to the model changes, and reads the spend bounds).

### Risks, invariants and what to read first
- Invariants 2, 8, 12 and 16 (overview §6). Spend: a salon's cap can be passed by 3 turns instead of 1, also with more workers; a turn is at most 4 model calls, 5 on our own diary (`loop.py:195`, `1319`). The platform cap has one more process that the others do not see (ADR-039). Inferred: a few cents a day.
- **Two customers in one place** wait for each other when their salon is busy. Three salons busy at once can fill all 8 slots; then the oldest job goes first and another salon may wait longer. The answer is a second customers process or a higher setting; the ADR says so.
- A process whose loop stands still for 30 s is swept by the other lane and its job runs twice; `turn.py`'s own rule for a running turn still holds. `make start` stops everything when one part ends, so criterion 5 is tried with the lanes started by hand.
- **The Mac:** the migration and the merge (standing yes). Another thread reads the guarded files.
- Read: ADR-016, 018, 020, 032, 039, 044; `runbooks/job-queue.md`; `gotchas.md` (machine, migrations, jobs); `.claude/rules/database.md`; T066 and T053 in the adapter's docstrings.

### Questions for the owner
None open. Answered with the plan: (1) 3 of one salon and 8 in all, both settings: yes. (2) A salon's daily AI cap may be passed by the turns already running: yes. (3) Simulations last: yes.

### Owner approval
Needed: yes (`schema`). Given on: 2027-01-01, 08:36 UTC, "Yes, build it" on the card for this plan, with its recommendations (project thread "Find parts not ready for production").

---

## Build log — written by `builder`

**Step 1 (2027-01-01): the migration and the queue adapter.** `aibos_enqueue_v3` and `_v4` with the lists, the mutex lock and the grants of design point 7; v1 and v2 unchanged. `JobDefinition` has `lane`, `priority` and `spread_by`; adapter and fake work out the place.
- Deviation: `spread_by` is the NAME of a UUID payload field, checked at definition time, not a function (a function made every mixed list of definitions a type error).
- Before the merge window `real` cases accept the older shape (`t379_applied`); `CI` or `REQUIRE_T379=1` makes that a failure.
- Run: queue, role, login and worker files 482 passed; the queue's callers 493; self-check, job and webhook isolation 925; unit files 749.

**Steps 2 and 3: lanes, pools, the locks at work.** `--lane customers|background|all` picks the queue, handlers, set-up, ticks and pool sizes (`aibos_workers/lanes.py`). Criteria 1 to 7 at CI size in `test_worker_lanes.py` (134 cases, 56 s); criterion 8 is step 1's.
- Stop, agreed with T378: each lane waits for the bound, then cancels the running job, which goes back to `todo`; tested for both lanes with a real process and SIGTERM.
- Every race and kill test was seen failing once without its guard.
- Deviations: `--drain` runs one job at a time, whatever the setting (the library stops early otherwise). Outside the list: `test_job_principal.py`, one stub that takes the new `connections`. `test_worker_process.py`'s one-signal test gives both jobs one business, because several now run at once; its assertions are unchanged.
- A `default` job of a name nobody knows stays there when only lane processes run; `all` still fails it.
- Run: 12 affected integration files 555 passed, 1 failed (the stub above), then that file and the lanes file 168 passed; unit files 618 passed.

**Steps 4 and 5: `make start`, ADR-047, the runbook (4a), the load test.** Simulations have priority 0. `make start` was run: both lanes started, and ending the customers' process stopped everything.
- **Connections.** The spend gate opens 2 per process, not 4: the most is 28 + 19 + the API's 45 + Supabase's 2 = 94 of 97. Measured at full work: 23 + 15 = 38 at one moment; longest wait for the gate 26 ms (13 ms with 4), none for the jobs' pool. The API's 45 and Supabase's services under load were not measured. A second customers process does not fit before `max_connections` or the API's pools change (T383).
- **Load test, all criteria held** (`tasks/evidence/T379/`, scripted model, no paid call). 1: reading of 300.0 s, slowest reply 1.13 s with it, 1.19 s without. 2: the last of 24 after 16.5 s; with the default quiet gap of 3 s 21.6 s, and 26.5 s in an earlier run, when customers of one salon shared places. 3: delay 0.01 s beside 50 waiting. 4: 200 messages, 0 lost, 0 twice, 0 overlaps, in order. 6: with the older worker of 370944b beside both lanes, 220 messages, 0 lost, 0 twice, in order, every job succeeded.
- In 6 two jobs of one contact ran together once: old code's jobs have no lock until they are moved. Her open turn kept the second one waiting, as before T379; the runbook says so.
- Deviations: the load test has a second file, `lane_process.py` (the same process script runs on the old code). Docs outside the list that said "one job at a time": `testing.md`, `simulation.md`, `apps/workers/README.md`. `channels/turn.py`'s docstring still says "one worker"; it must not change here (T353).
- Run: lanes file 134 and worker process file 45 passed, simulation files 101 passed and 1 skipped, unit files 629 passed; `make lint`, `make typecheck`, `make imports` clean. Seven Ctrl-C tests failed when I ran them with `&` (the shell makes such children ignore Ctrl-C) and passed in the foreground. Not run: `make e2e`, `make integration` whole.

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict (reviewer):

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict (security-reviewer):

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict (qa-reviewer):

### AI — `eval-engineer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|

Verdict (eval-engineer):

---

## Verification — written by `verifier` (full track only)

Per acceptance criterion: the command or steps, and the output lines that prove it.

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:

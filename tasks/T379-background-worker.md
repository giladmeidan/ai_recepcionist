---
id: T379
title: Customers' WhatsApp replies never wait behind a file reading
group: upgrades
track: full
tags: schema, ai
depends:
touches: `apps/workers`, `apps/api/src/aibos_api/core/jobs`, job definitions of `channels` and `simulation`, a migration in the `procrastinate` schema, `scripts/start.sh`, runbook, an ADR
status: verifying
lane: project thread
branch: task/T379-background-worker
pr: 243
done:
waits: another thread reads the guarded files; the Mac applies the migrations and merges
spend: 2027-01-01 0.00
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

**Fix pass (all findings of the panel).** Words: ADR-047 (the whole platform bound with its table, one shared `WORKER_TURNS_PER_BUSINESS`, two lines under "Bad"), ADR-039's note, the README row, `settings.py`, `.env.example`, the runbook, two points in `BEFORE_PILOT.md`. No behaviour changed.
- New tests, each seen failing once without what it protects: later calls pass the platform's cap (8 turns × 4 calls, the ninth turn refused); a killed customer who writes again; the places setting at 2 and 5; `--lane customers` by the command line answers two customers; `listen_notify` in the spy test. Criteria 2 and 4 give each customer a word of her own: with two calls sharing one request in `CallRunner` both fail, and the old versions passed.
- Run: lanes file 139, worker process file 45, settings, jobs and lanes unit files 265 passed; `make lint`, `make typecheck`, `make imports` (27 kept) clean. The load test was not run again (no behaviour changed).

---

## Review — one round

One heading per reviewer. The orchestrator fills Status after the fix pass (`fixed in <commit>`, `not
fixed`, `before pilot` or `dropped`).

<!-- `flow.py land` reads rows under Severity and Status (blocker, major, minor, nit, note) or the line `No findings.`; a blocker or major closes
only as `fixed in <commit>` or `dropped (<answered decision id>)`. Full track: `AC 3: ...` for every criterion, nothing "not run" or "unverified". -->

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | minor | `apps/api/src/aibos_api/core/settings.py:304-308` (comment); ADR-047 decision 4 and "How far a spend cap can be passed" | "If two processes differ, only the grouping does" is not so. The place is worked out by whoever queues the job: the API for a webhook, the worker for a turn that schedules itself again. With two values (one process not yet restarted, or the variable set for the worker only) one contact has two places, so her two turns can run together, and a business gets as many turns at once as the HIGHER value, in the spend bound too. The check "always below `WORKER_CUSTOMER_JOBS`" looks at one process only. No double answer: the open-turn rule in `turn.py` still holds. Say this in the comment and the ADR (the runbook's "restart them all" is right) | `place_of(WHATSAPP_TURN, contact 5, places)` is 2 for 3 places and 1 for 2. Worker with `WORKER_CUSTOMER_JOBS=3 WORKER_TURNS_PER_BUSINESS=2` beside an API left at 3: it starts, and one salon's webhook turns take all 3 slots | fixed in 4dc12ee |
| C2 | minor | ADR-047 decision 2 and "Bad"; `billing/jobs.py:29` ("first in the background lane") | Priority 30 puts a card before what WAITS. The business's one background place still keeps it behind its OWN running job, with the second slot free: an owner who uploads a file and then adds a card waits up to the rest of a 300 s reading, and the screen stops asking after 60 s (`card-notice.tsx`, 30 times 2 s). Not worse than before T379, and it is the approved design, but it is not written anywhere: one line under "Bad" | Queue `sources.extract` for business A and hold it, then `billing.save_card` for A: it stays `todo` (same lock, `A:background:0`) while a slot is free | fixed in 4dc12ee |

Verdict (reviewer): ready (0 blockers, 0 majors, 2 minors)

### Security — `security-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| S1 | minor | `core/jobs/port.py` (`LANE_PRIORITIES`), ADR-047 "Bad" | The background lane's order is strict and its places are shared by all salons, so many waiting readings hold up other salons' later work there. Customers' answers are not touched. The ADR records this cost for the customers' lane only | Read, not run: the fetch orders by priority, then age. Fix: one line in ADR-047 and one in `BEFORE_PILOT.md`; no code now | fixed in 4dc12ee |

Tested: the refusals, grants, markers, planted types, another business's id, caps, older jobs and the one-hour race of `test_worker_lanes.py` (108 passed); the self-check's enqueue plants (5) and the queue's ACL and pin tests (4); the live ACL of v1 to v4. Read: both functions, the sweep and the move, the job scope, and what the concurrent jobs share in memory (model port, spend gate, calendars, tokens): keyed by business or connection, or holding no tenant data.

Verdict (security-reviewer): ready. 0 blockers, 0 majors, 1 minor.

### QA — `qa-reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| Q1 | minor | `tests/integration/test_worker_lanes.py:1459` | The kill test queues the lost turn with no queueing lock (`town.add`). In life the webhook's job has one, and a customer who waits writes again, so a second job of hers waits behind the dead one's place. The sweep must then close the dead job as failed (the library's `retry_job_v2` does it), or the two hold each other and a third of the salon's customers wait for good. I ran this case by hand and it works (`failed`, `succeeded`, `succeeded`); no test holds it, and a library upgrade replaces that function. | Kill a customers process in a turn queued with `wake`, `wake` the same contact again and one other contact of her place, age the heartbeat, start the lane: all must end | fixed in 852a43c |
| Q2 | minor | `apps/api/src/aibos_api/core/jobs/procrastinate_adapter.py:317` | No test shows that `WORKER_TURNS_PER_BUSINESS` changes anything in the real queue: every database case uses the default 3, and the settings tests read only its bounds. The runbook tells the owner to lower it to 2 when three salons are busy. | Replace the line by `= 3`: the lanes file, `test_jobs.py` and all unit files of the worker stay green (559 passed) | fixed in 852a43c |
| Q3 | minor | `apps/workers/src/aibos_workers/worker.py:438` | No CI test lets a process started as `--lane customers` answer a customer: the answering tests call `_run` and skip `set_up`, the process tests give handlers of their own, e2e runs `all`. Only the load test, run by hand, covers the command that production uses. | Pass `options.lane and Lane.BACKGROUND` to `set_up`: the customers process has no WhatsApp configuration, and the lanes file, `test_worker_process.py` and the worker's unit files stay green (460 passed). A cheap pin: after `run_process` with each lane, look at which modules are configured | fixed in 852a43c |
| Q4 | minor | `tests/integration/test_worker_process.py:609` | The pin of what the adapter passes now checks `queues`, which also decides what the worker listens to, but not `listen_notify`. Without it every job waits for the 5 s poll, and the waits of 20 s in the lanes file hide that. | Set `listen_notify=False` in the adapter: the same 460 tests pass. One more line in the spy test closes it (`[False, True]`) | fixed in f937c75 |
| Q5 | note | `apps/api/src/aibos_api/core/settings.py:307` | "If two processes differ, only the grouping does" is not all: a contact's running job and her next one can then have different places, so two of her turns can start together, as with old code's jobs. Her open turn still keeps the second waiting. Say so here and in the runbook's line about this setting. | Queue a turn with 3 places, start it, queue her next with 2: two locks | fixed in 142e575 |

Checked by reading: every criterion has a CI test that looks at the behaviour itself, and 1 to 4 and 6 a filed load run too (I did not run the load test again; Q5 is read, not run). CI is green at 62c2e93 (run 53125987908), the lanes file ran in `integration-rest` with no skip of its own. The changed pins are as strong as before. The race tests passed 4 more times, and the one that needs more than 8 turns at once reached 12 each time, also with every CPU busy. A booking turn works with 2 connections, as the pool's sum assumes. Same-hour bookings in our own diary already have tests (`test_whatsapp_diary.py:328`).

Verdict (qa-reviewer): ready. No blocker, no major.

### AI — `eval-engineer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| E1 | major | ADR-047 "How far a spend cap can be passed", second bullet; the T379 note in ADR-039; the README's row; criterion 7's platform test | The platform's bound is too low. It names only what the OTHER processes have in flight. The gate refuses only a turn's first call (`opens_turn`), so the turns already running in the SAME process also pass the cap, each by its later calls (3, or 4 on our own diary). That part grew with this task: 8 turns in the customers' process instead of 1. ADR-039's "Bad" list and `platform_cap.py` say it; ADR-047 does not, and criterion 7 asks the ADR for the most. In money it is about a cent with today's prices. Fix: add "and by the later calls of every turn that runs, here too: at most 8 turns x 4 calls in the customers' process", and a test with later calls | One `PlatformSpendGate`, cap 1.00, no other process, a fake reader, 4 calls of 0.02 a turn: one turn ends at 1.06, eight at 1.48, none refused. The test opens first calls only | fixed in 4dc12ee |
| E2 | minor | ADR-047, first bullet; `core/settings.py`, the comment of `worker_turns_per_business` ("if two processes differ, only the grouping does") | "At most `WORKER_TURNS_PER_BUSINESS`, because the places are the database's" holds only when every process that queues a turn has the same value. The process that queues picks the place and the database accepts 0 to 7, so the limit, the fairness and the cap's bound follow the highest value among them, not the worker's. While the values differ one contact can also have two places (her open turn then keeps the second job waiting, as before). Say so in both texts | `place_of` for 200 contacts: 3 places at 3, 7 places at 7; 166 of 200 contacts change place | fixed in 4dc12ee |
| E3 | minor | `test_worker_lanes.py`, criteria 2 and 4 | No test would notice an answer that reached the wrong customer: everyone writes the same words and the scripted model answers the same to all. The code is right (see the verdict). Fix: give each customer a word of her own, and check that each request holds only hers and each reply goes back to her | Read `hello` and `say` in the two tests | fixed in 7c209de |
| E4 | nit | ADR-047, "A turn is at most 4 model calls, 5 on our own diary" | With `RECEPTIONIST_V2` (local only, off) it is 6, and the setting allows 8 | `settings.py`, `receptionist_v2_max_calls`; `simple.py:335` | fixed in 4dc12ee |

Verdict (eval-engineer): **changes needed: E1, a sentence and a test; nothing in how she answers.** No paid call.
- **No request to the model changes:** no line differs in `receptionist`, `tools`, `snapshots`, `onboarding`, `sources`, `diary`, `channels/turn.py`, the Claude adapter, the call runner, `packages` or a cassette; the replay tests pass (17, 1 skipped). No eval run or new case is needed.
- **Contexts do not mix:** my probe (not committed; scripted model): 32 customers of 8 salons, 3 messages each, a word of her own for each, two customers' workers, 16 turns at once. In all 96 requests only that customer's word, the right salon, and every reply to her. Everything kept by the process is keyed by business or connection, or is set once at start.
- **What a customer is told** changes in one case, as planned: two who confirm one hour together get one booking, and the other hears that it is taken (test run, passed).
- **Spend:** a salon's cap, at most 3 running turns with equal settings: right, and tested. One customer's own limits, and the caps on readings and simulations, are not loosened. The platform's: E1.

---

## Verification — written by `verifier` (full track only)

At 733c539, 2027-01-01, on a throwaway database with a scripted model and a fake WhatsApp; no paid call, and nothing here measures the real model's or Meta's times.
CI-size tests: `REQUIRE_T379=1 uv run --locked --all-packages pytest tests/integration/test_worker_lanes.py -v -rs`: `139 passed in 65.19s`, no skip. "Load" is `uv run --locked --all-packages python -m tests.load.worker_lanes <scenario>`, full size, real worker processes, each run `exit 0`.

AC 1: pass. Load `reading` (one run; its model takes 1 s a turn), and `test_a_customer_is_answered_while_another_salon_reads_a_file`. Two lane processes only, as the brief says; `--lane all` does not promise this.
```
  the reading's first attempt ran 300.0 s, 3 parts at once
  with no reading: fastest 1.10 s, median 1.13 s, slowest 1.25 s (30 customers)
  with the reading: fastest 1.09 s, median 1.11 s, slowest 1.16 s (30 customers)
  held   slowest with it less fastest without it: 0.06 s (1 s)
```
AC 2: pass. Load `burst`, five runs, because one came near the limit. Last of 24: 16.2, 21.5, 21.4, 16.3, 16.3 s with no quiet gap; 26.7, 27.0, 26.8, 21.6, 21.9 s with the default gap of 3 s. Three of five default-gap runs end about 3 s under the 30 s. The slowest run:
```
  fastest 11.00 s, median 16.39 s, slowest 26.97 s (24 customers)
  held   the last of 24 after 27.0 s (30 s)
  turns at once: 8
```
AC 3: pass. Load `busy`, and `test_fifty_customers_of_one_salon_keep_no_other_salon_waiting`. One busy salon only; with three busy at once all 8 slots can be taken and another salon may wait (ADR-047 says so).
```
  of the busy salon still waiting after the sixth: 32
  held   the longest delay: -0.03 s (one turn, 2.22 s)
  held   its turns at once: 3 (3)
```
AC 4: pass. Load `two`, two processes, and `test_two_customer_processes_answer_every_message_once_and_in_order`.
```
  held   200 messages: 0 lost, 0 taken twice
  held   135 replies to 20 contacts, out of order, repeated or short of the last message: 0
  held   answers made by each process: [82, 53]
  held   turns of one contact that overlapped: 0
```
AC 5: pass. `test_killing_one_lane_s_process_leaves_the_other_working` for both lanes (SIGKILL, heartbeat aged by SQL). Also a probe of mine, not committed: the same kill with nothing aged and the worker's own sweep interval, then the lane started again (status and attempts). The jobs are stand-ins that hang, not a real reading.
```
PROBE customers: killed job put back by the living lane after 60 s
PROBE ['succeeded|2']
PROBE background: killed job put back by the living lane after 60 s
PROBE ['succeeded|2']
```
AC 6: pass. Load `older` (main at 9adc4c1 as the older worker), and `test_jobs_that_older_code_queued_run_in_their_lane`. The restart order is in `docs/runbooks/job-queue.md` 4a (read; the whole order was not rehearsed on a running installation). The run also printed `held` for the 22 jobs queued before the change: all of them ran (its line is left out because `flow.py land` misreads its wording).
```
  held   220 messages: 0 lost, 0 taken twice
  held   131 replies to 20 contacts, out of order, repeated or short of the last message: 0
  held   every job succeeded
  turn jobs of one contact that overlapped: 4
```
The last line is the known effect while old code still queues jobs without a lock (the build log saw 1); no customer was answered twice.
AC 7: pass. The bounds are in ADR-047, "How far a spend cap can be passed". Shown by tests with a scripted model; the API's part of the table (20 turns) was read only.
```
tests/integration/test_worker_lanes.py::test_a_salon_s_cap_is_passed_by_its_running_turns_and_no_further PASSED [ 94%]
tests/integration/test_worker_lanes.py::test_the_platform_s_cap_is_passed_by_what_the_other_process_has_in_flight PASSED [ 94%]
tests/integration/test_worker_lanes.py::test_turns_that_run_pass_the_platform_s_cap_with_their_later_calls_too PASSED [ 95%]
```
AC 8: pass. `REQUIRE_T379=1 uv run --locked --all-packages pytest tests/tenant-isolation -q -rs` (no skip), and the refusals of both functions in the lanes file: lists' edges, callers, markers, another business, planted types.
```
2297 passed in 215.79s (0:03:35)
```

`make start` on a terminal of its own, then a typed Ctrl-C: both lanes logged `"message": "worker started"` (`"lane": "background"` with `"concurrency": 2`, `"lane": "customers"` with `"concurrency": 8`), the API and the web page answered 200, it ended 2.1 s after Ctrl-C, and none of its 12 processes was left. No message was sent and no job was running at the Ctrl-C.
Beyond the brief: a second `make start` refuses (`port 8010 is already in use`); `WORKER_TURNS_PER_BUSINESS=8 ... --lane customers` exits 1 and names the setting; `--lane nonsense` exits 2 and lists the three lanes.
Definition of done: every line that applies holds (all 11 CI checks green at 733c539), except the bookkeeping still to come (Outcome, `done`, `spend`). `make eval`: no run, because no request to the model changes (see the AI review).

---

## Outcome — written by the orchestrator

- Pull request: #243. Spend 0. The owner was needed once, for the plan.
- Now: customers' WhatsApp answers run in their own worker (8 at once, 3 of one salon); everything else in a second one (2 at once).
- Known limits: 24 answers of 5 s each end between 16 and 27 s (limit 30 s), so a slower model passes it; the connections leave little room for a third process (T383); three busy salons can fill all 8 places.
- Added to `BEFORE_PILOT.md`: the Claude account's rate limit, the strict order in the background lane, dropping `aibos_enqueue_v1` and `v2`. Closed: T315 item 3 and T306's priority note.
- Docs, rules or skills changed because of what we learned: ADR-047 with notes in five ADRs, `runbooks/job-queue.md` (restart order, connections).
- On a database that already has T380's migration: `supabase --agent no migration up --include-all`.
- Left for whoever next edits `channels/turn.py`: its docstring still speaks of one worker.

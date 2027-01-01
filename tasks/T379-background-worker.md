---
id: T379
title: Customers' WhatsApp replies never wait behind a file reading
group: upgrades
track: full
tags: schema, ai
depends:
touches: `apps/workers`, `apps/api/src/aibos_api/core/jobs`, job definitions of `channels` and `simulation`, a migration in the `procrastinate` schema, `scripts/start.sh`, runbook, an ADR
status: planned
lane: project thread
branch: task/T379-background-worker
pr:
done:
waits:
spend:
---
# T379: Customers' WhatsApp replies never wait behind a file reading

## Proposed plan (2027-01-01; planning only, nothing is built; the full brief and its review panel follow the owner's yes)

From the production review (owner, 2027-01-01). No hosting vendor is assumed.

### Goal
A customer gets an answer at the usual speed while another salon reads a file, plays a simulation or has a busy hour. Today one worker runs one job at a time for every salon
(`WORKER_CONCURRENCY = 1`), and a document reading may take up to 300 s (`sources/extract.py`, `ATTEMPT_SECONDS`).

### In scope
1. Two lanes in the job queue. `customers`: `channels.whatsapp_turn`. `background`, the default: readings, simulations, billing, calendar clean-up.
2. One program, one process per lane (`--lane`), so each can be stopped, restarted and multiplied alone. `make start` runs both. `--lane all` keeps one process for a small set-up and for tests.
3. Jobs at once, as bounded settings per process: customers 8, background 2.
4. Fairness: at most 3 customer turns of one salon at once, and 1 background job. A `mutex` lock that the queue already supports
   (`procrastinate_fetch_job_v2`): for a turn, the business and one of 3 places chosen by the contact's id, so one contact is never answered by two jobs at once. A job that is
   scheduled for later does not hold its place.
5. Order inside the background lane: saving a card, then readings, then the rest, simulations last.
6. One migration: a new enqueue function with lane, priority and lock, each checked against a fixed list in the database; the same callers as today and no new right on any table.
7. Connection pools sized from the number of jobs, and the total written in the runbook. An ADR (this changes ADR-016's "one at a time").

### Out of scope
How a file is stored and read (T378). Alerts (T381). The same limits over several copies of the API (T383). Anything the receptionist says; no prompt changes, so no paid run.

### Agreed with T378 (its thread, 2027-01-01)
T378 owns one reading, from storage to result: its process, its limits, the migration on `knowledge_sources`. T379 owns the lanes and how many jobs run at once. `background` is the default
lane, so `sources/jobs.py` does not change. One place builds what a lane needs, and only the background lane will get T378's storage key. Best order: T379 first. If T378 is first, its
"a customer is answered during a reading" is proved here.

### Steps (each leaves the checks green)
1. The migration and the queue adapter; old callers still work. 2. Lanes, settings and pools in the worker. 3. The locks and the order of work. 4. `make start`, the runbook, the ADR.
5. The load test below.

### Acceptance criteria
Scripted model and fake WhatsApp, on the local stack; no paid call.
1. While a reading of 300 s runs, a customer of another salon gets the reply as fast as with no reading (within 1 s of it).
2. 24 customers of 12 salons write at the same moment, each answer takes 5 s of model time: all are answered within 30 s (one at a time it takes over 120 s).
3. One salon with 50 waiting customers does not delay a customer of another salon by more than one turn.
4. Two customer workers and 200 messages of 20 contacts: no message is answered twice or lost, no two turns of one contact overlap, and each contact's replies go out in order.
5. Killing one lane's process leaves the other working; its jobs are run again as today.
6. Jobs queued before the change are run after it. An older worker beside the new function does no harm; the runbook says what to restart first.
7. The spend caps are still read before each turn. The most they can be passed by is written in the ADR and tested.
8. The tenant-isolation tests pass, and the new function refuses an unknown lane, a caller without the right and another business.

### Risks
- **Spend caps:** they are read when a turn starts, so turns already running can pass a salon's daily cap: up to 3 instead of 1. Inferred: a few cents a day at most.
- **Two customers in one place** wait for each other when their salon is busy. Other salons are not affected.
- **State kept in the worker's memory** was written for one job at a time; step 2 checks each piece.
- **More database connections:** each running job holds one while the model works. Measured in step 5.
- T353 changes `channels/turn.py`. This plan does not need that file.

### Needs the Mac
The migration and the merge (standing yes). No paid test.

### Questions for the owner, with the recommendation
1. At most 3 customers of one salon answered at the same moment, 8 in all? **Yes**; both are settings.
2. Accept that a salon's daily AI cap can be passed by the turns already running (3 instead of 1)? **Yes**; stopping a started turn would leave a customer without an answer.
3. Simulations last in the background, so they can take longer when files are being read? **Yes.**

### Owner approval
Needed: yes (`schema`). Given on: 2027-01-01, 08:36 UTC, "Yes, build it" on the card for this plan, with its recommendations (project thread "Find parts not ready for production").

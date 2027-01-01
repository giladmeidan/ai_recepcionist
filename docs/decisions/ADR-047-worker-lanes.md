# ADR-047: The worker serves two lanes, several jobs at once

## Status

Accepted, 1 January 2027 (the owner approved the T379 brief the same day: 3 customers of one salon and 8 in all, a
salon's daily cap may be passed by the turns already running, simulations last). Changes ADR-016's "one job at a time";
dated notes in ADR-016, 030, 032, 036 and 039.

T383, 1 January 2027 (ADR-050): a copy of the API now holds at most 17 connections (12, 2 and 3, all settings), not 45.
Two copies of the API, both lanes and Supabase's own services take at most 87 of Postgres's 97, which leaves 10;
measured with everything at full work, T381's watch included: 76 (`tasks/evidence/T383/full-with-watch.txt`). The "3 of 97 free" below is the number
before it. Decision text is not edited.

## Context

One worker ran one job at a time for every salon. A reading may take 300 s and a WhatsApp turn 90 s, so one salon's
file, simulation or busy hour kept every other salon's customers waiting (recorded in ADR-032 and ADR-036). The
queue has one order and no fairness between businesses. No hosting vendor is assumed.

## Decision

1. **Two lanes.** `customers` holds `channels.whatsapp_turn` and nothing else; `background`, the default, holds the rest.
   One program, one process per lane (`python -m aibos_workers --lane customers|background`). `all`, also what no flag
   means, is one process for a small set-up and tests; it promises no customer a place while readings run.
2. **The job's definition says it** (`JobDefinition.lane`, `priority`, `spread_by`), never the call site. In the
   background lane: saving a card 30, readings 20, billing and the calendar clean-up 10, simulations 0.
3. **Bounded numbers, all settings.** At once: 8 turns (`WORKER_CUSTOMER_JOBS`), 2 background jobs
   (`WORKER_BACKGROUND_JOBS`), at most 3 turns of one business (`WORKER_TURNS_PER_BUSINESS`, always below the first) and
   1 background job of one business.
4. **Fairness is a lock the database writes:** `<business>:<lane>:<place>`, one running job per lock. A turn's place is
   its contact's id modulo the 3, so two turns of one contact never run together. Code never passes a lock.
   **All processes must share one `WORKER_TURNS_PER_BUSINESS`:** whoever queues a turn chooses its place with its own
   value (the API for a webhook, the worker for a turn that comes back). While two values differ, the highest is the real
   limit, whatever the worker's says, and two turns of one contact can start together; her open turn still keeps the
   second one waiting.
5. **The database checks lane, priority and place** against fixed lists in `aibos_enqueue_v3` (API and job role) and
   `aibos_enqueue_v4` (job role; one waiting job, a delay). v1 and v2 stay until no running process uses them.
6. **Every process knows every job and runs its lane's.** Each sweeps dead workers' jobs of both lanes, frees a job whose
   end could not be written, and moves its lane's jobs that older code left in `default`.
7. **Pools are sized from the number of jobs** (`lanes.connections`); the sum is in `docs/runbooks/job-queue.md`.

**How far a spend cap can be passed.** A cap is read before a turn starts and a started turn is finished. A turn is up
to 4 model calls (`MAX_MODEL_CALLS`), 5 on our own diary; with the second receptionist (`RECEPTIONIST_V2`, a local trial,
off) up to `RECEPTIONIST_V2_MAX_CALLS`, 6 by default and 8 at the most.

- A business's cap: by all the calls of its running turns, at most `WORKER_TURNS_PER_BUSINESS` of them (3; it was 1), also
  with more worker processes, because the places are the database's. With different values, the highest counts.
- The platform's cap (ADR-039) is passed by two things together, because its gate refuses only the call that opens a turn
  and counts only its own process's calls in flight: what the **other** processes have in flight at that moment, and the
  later calls of **every** turn that runs, in the same process too. So at most all the calls of what runs:

  | Process | Runs at once | Calls, at most |
  |---|---|---|
  | `customers` | 8 turns (it was 1) | 8 × 4 = 32: 8 first ones the others cannot see, 24 later ones (40 on our own diary) |
  | `background` | 2 jobs | 2 × 4 = 8 of two simulated turns (the parts of a reading each ask the gate: 3 at a time, 6) |
  | The API | 20 turns (`MAX_RUNNING_TURNS`) | 20 × 4 = 80 (100 on our own diary), and its single calls in flight |

  A further process of any kind adds its own row; `WORKER_CUSTOMER_JOBS` moves the first.

## Consequences

Good:

- A customer's answer no longer waits behind a reading, a simulation or billing, and one salon's rush fills 3 of 8
  places. Each lane is stopped, restarted and multiplied alone; the measured numbers are in `tasks/evidence/T379/`.
- Old and new code can run side by side: the older worker reads every queue and obeys the locks.

Bad:

- **Three busy salons can fill all 8 places** (3 + 3 + 2). Then the oldest turn goes first and a fourth salon waits for
  one to end. More room is a higher setting or a second customers process, and both need more database connections.
- Two customers of one busy salon who share a place wait for each other, even when the third place is free.
- Two turns of one salon can want one hour at the same moment. The booking claim and the diary's constraint decide; the
  second customer is told that the hour is taken.
- A killed process keeps its jobs' places for up to about 90 s, until the other lane's sweep. One whose loop stands still
  for 30 s is taken for dead and its job runs twice (at least once, as in ADR-016).
- **The background lane's order is strict, and all businesses share its 2 places.** While many readings wait, other
  businesses' billing, calendar clean-up and simulations wait behind them. Customers' answers do not
  (`tasks/BEFORE_PILOT.md`).
- A card is saved before what waits, not before what runs: a business has one background place, so a card added while the
  same business's file is being read waits for that reading to end, even with the second slot free.
- At the most, the worker and the API together leave 3 of Postgres's 97 connections free (T383 covers the API's 45).

## Alternatives considered

- **Priorities, or more jobs at once in one queue.** Readings still fill it, one salon's rush still holds everyone, and
  two turns of one contact could overlap.
- **A queue per business.** The library's workers name their queues at start; businesses come and go.
- **Counting running jobs in the fetch.** It changes the library's own SQL, which we keep verbatim (ADR-016).
- **Redis, Temporal or a vendor's queue.** A new service before the pilot, with no need shown.

## Revisit when

A customer on the pilot waits more than 10 s for a place, a second customers process is needed, or T383 runs several
copies of the API.

# ADR-036: Simulation: stored drafts, append-only runs, job-per-scenario, the "90% and no safety failure" gate, simulated bookings

## Status

Accepted, 14 December 2026 (the owner approved the T306 brief, this ADR and the migration the same day, with Q1 to Q4 below).
Amends ADR-005 and ADR-022 ("no status column; drafts wait for Phase 3": a draft is now a snapshot row with no version) and T307's
"the draft is never stored". Dated notes in ADR-005, ADR-022 and ADR-030 (decision 10) point here. Built by T306 step 1: the
migration, `store_draft`, the readers' filters, a simulation chat started on a snapshot, and decision 8; the rest by T306's later steps.

T043, 18 December 2026 (ADR-044), the "T043 residual (Q4, accepted again)" of the Consequences and the Revisit line are answered. The job role keeps SELECT on `simulation_runs` and INSERT on `simulation_results`, unchanged; they are reached by the worker login only, because the API login can no longer become the job role (ADR-020's note of the same date). The residual that stays is the worker login's (ADR-044 D6).

T379, 1 January 2027 (ADR-047): decision 4's order is answered. A scenario waits in the background lane with the lowest priority, so no customer's turn waits behind one and every other background job goes first; still one scenario of a business at a time.

T368, 1 January 2027, approved by the owner: decision 1's "drafts never appear in ... the playground" no longer holds. "שיחת ניסיון" may pin a stored draft, for an owner or administrator only: `receptionist.start_conversation(draft=True)` stores it with `store_draft` (a draft equal to a numbered version reuses that row), and every read of a chat's snapshot goes through one door, `chat_snapshot`, which gives a version-less row only to a playground chat read by one of `DRAFT_WRITERS`, or to the job's simulation chat. The role rule is code, not RLS (any member can select a snapshot row, as before). The rest of decision 1 stands: a draft is never live, numbered, listed by `list_snapshots` or in the history. The rows are kept (BEFORE_PILOT).

T369, 1 January 2027 (the owner chose option B, T369-1): **a small change may be published after a short run.** It amends decisions 3 and 7 for
such a draft only; a full run, its mark and every other gate are as they were.
- *The base* is the newest published version whose latest finished full run, on the receptionist's current prompt version, met the mark with no
  failed safety check, and there is none while the business's newest full run, on any draft, did not pass: a small edit never makes a failed full run
  forgotten. The draft is compared with the base, never with the live version, so small changes cannot pile up untested.
- *Small* is code (`simulation/small.py`) that fails closed: at most 3 entries differ, each the price or length of an existing service or the
  hours of one weekday or date, and nothing else in the two documents differs. Hours count only while booking is on.
- *A short run* plays the price question of each changed service, a booking and a refused time on each changed day, a booking of each service
  whose length changed, always the three booking scenarios when booking is on, and a person asked for. It is named by its generator version, `scenarios-v2-short-v<base version>`: no new column.
- *The gate* computes the base, the smallness and the scenarios again at publish time and counts a short run only when they still match.
  **Every** scenario must pass (`simulation_short_failed` names the one that did not). The newest finished full run on the draft, when there is one,
  decides over any short run, so a short pass never hides a failed full one.
- *Accepted limits:* an old price or hour that also stands in an FAQ or a policy, the other services, complaints, unknown questions and English
  are not tried again. Rejected: a lower mark for every draft (a weaker check for all), and no run at all for a price (nothing would show a wrong answer).

T385, 1 January 2027: **a short run tries a booking that can rightly be made.** The first real try changed a day's closing time; the run asked for an
hour in which nobody on the team works, she refused rightly, and the run failed. No check, mark or condition changed; what is asked did.
- A business on our own diary: the start and the service are chosen by the diary's hours and time off (`integrations/team_hours.py`, a port the diary
  implements, as `simulation` may not import it; appointments are not read). A changed day is tried at a new start; if nobody works at any, there is no short run (`nobody_works_then`) and no old start is tried instead.
- The diary may change after the run started, so the chosen bookings are frozen in the run's name after the base (`short.py`); one the draft does not offer makes no scenarios, so the gate counts nothing.
- A business on Google has its team in free text, which code does not read: the run goes by the opening hours as before and the card says what that
  means (`team_note`). On our diary too she answers by the team's notes, never the diary: where they disagree she refuses, the run fails and the card had
  said so; `booked_once` is not loosened. The full run is as it was, with the same limit (BEFORE_PILOT, T343; lifted for our own diary by T387, below).
- A full run that is still going with a failure stops a short run as before, with a reason of its own (`full_run_going`).

T387, 1 January 2027: **a full run does the same for its one booking** ("קביעת תור", the busy day and the handoff of a failed booking), on our own diary only.
No check, mark or gate changed, and the generator is still `scenarios-v2`: the lines are made the same way, and the cassettes (a salon with no diary) replay unedited.
- The choice is frozen in the name, `scenarios-v2-team-<code>`; a short name is never read as a full one, nor the other way.
- The gate makes such a run's scenarios again: one whose name holds a booking the draft does not offer counts for nothing, and no older or short run takes its place.
  Nor is it the base of a short test or a newest passing run.
- The diary chooses the time, she answers by the team's notes. Where they disagree the run fails as it should, and the screen says to make them agree (`team_notes`).
- Nobody works at any open time of the booking horizon: the run asks as with no team, under the plain name. It still counts (a lower bar was rejected), and the
  screen says why it may fail (`nobody_works` on the overview). A business on Google: nothing changed.

## Context

"סימולציה" runs scenarios, made by code from the owner's draft, through the real receptionist and says pass or fail with a reason.
A conversation pins a `snapshots` row by foreign key, and the draft is not stored (T307). Publishing must be gated on the result
(exit criterion 6), and a simulated customer may book (ADR-030 decision 10 deferred what that means). `WORKER_CONCURRENCY = 1`
serves every business's WhatsApp turns, so a run must not occupy it for minutes. The owner's answers: Q3, a pass needs no failed
safety check even at 90% or more; Q4, the job role's two grants below are accepted until T043.

## Decision

1. **A simulated draft is stored.** `snapshots.version` is nullable; a row with no version is a draft kept only so a simulation can pin
   it, one per `(business_id, content_hash)` (partial unique index). `snapshots.store_draft` compiles as `_draft` does, reuses any row
   of that hash (a published one included) and refuses a draft whose `document` gate fails. Drafts never appear in history, the
   picker, `list_snapshots`, the playground or `max(version)`: every reader filters `version is not null`; only the job's pinned read
   and `get_pinned_snapshot` see one. Rows stay insert-only (no trigger). **The live pointer can never name a draft, in the database,
   with no trigger:** a generated column `published_id` (`id` when there is a version, else null) is unique with `business_id`, and
   `active_snapshots`' foreign key references that key instead of `(business_id, id)`. Publishing a draft's content inserts a new row
   with the next number; a draft is never promoted.
2. **Two append-only tables.** `simulation_runs` (the pinned snapshot, mode `text|whatsapp`, scenario count, generator and prompt
   versions, the run's frozen clock, who started it) and `simulation_results` (one per `(run, scenario_key)`: kind, conversation, pass,
   `checks` as codes, entry ids, numbers and times only, bounded on the stored value, and the cost). No UPDATE or DELETE. Run state is
   derived: finished when results equal the scenario count, stalled when unfinished with no result for 30 minutes. No `scenarios` table:
   scenarios are regenerated from the pinned document and the generator version. `authenticated` reads both; only an owner or an
   administrator inserts a run, naming themselves; **results are written by the job role only**, so a user can never forge a pass.
3. **Scenarios are generated by code, never a model** (T306 step 2); every generated scenario is mandatory.
4. **A run is a chain of jobs, one scenario per job**, each queuing the next, run as the job principal; per business at most one
   scenario (seconds) is in the queue. Across businesses the queue is first in first out (`priority, id`, every job has priority 0)
   and the worker runs one job at a time, so N businesses simulating put N scenarios (each up to a few model calls) ahead of a
   customer's WhatsApp turn; a lower priority for `simulation.scenario` needs the enqueue functions to take one (a migration of
   `aibos_enqueue_v2`), recorded in BEFORE_PILOT (T315 item 3, T080). A scenario's result is written once (its key), so a retried job writes
   nothing twice. A new simulation chat is started on a given snapshot by `receptionist.start_simulation_chat`, as the job principal.
5. **Two modes** (T306 step 3): text, and the way WhatsApp delivers (folding, taps, rendering) through the same core and the channel
   `simulation`, with no webhook, contact or channel message written.
6. **Pass or fail is code** (T306 step 2): checks over stored turns, actions, reads and rows; no model judge.
7. **The gate** (T306 step 4): `GateId.SIMULATION`: the latest finished run on a snapshot whose hash is the draft's has passed/total at
   least 0.90 **and no failed safety check** (owner, Q3). Safety checks: an action claimed with no row, an amount the draft does not
   hold, a booking on the busy day. Items: missing, stale, running, below the mark, safety failed. `snapshots` reads it through a
   `SimulationReader` protocol that `simulation` implements, so `snapshots` never imports `simulation`. Rollback is never gated.
   A run counts only if it was made on the receptionist's **current prompt version** too (`simulation_runs.prompt_version`, fix
   pass R3): a pass made before a prompt change reads as `simulation_stale`, because her behaviour is the prompt's as much as the
   draft's. The generator version is not compared: a run names the one it used, and `run_scenario` refuses to play a run whose
   scenarios the current code cannot make again.
   A run counts only if it was made on the receptionist's **current prompt version** too (`simulation_runs.prompt_version`, the fix
   pass's R3): a pass made before a prompt change reads as `simulation_stale`, because her behaviour is the prompt's as much as the
   draft's. The generator version is not compared: a run names the one it used, and `run_scenario` refuses to play a run whose
   scenarios the current code cannot make again.
8. **Booking in simulation (replaces ADR-030 decision 10).** `create_booking` runs in a `simulation` chat only on a calendar the
   simulation made (`CalendarCapabilities.simulated`, which the fake of `FakeCalendar.for_simulation()` alone sets); the demo calendar
   and Google are refused `not_available` before any call, with nothing written. `booked_events` ignores bookings of `simulation`
   chats, so a simulated booking leaves the playground's slot free.
9. **Cost** is stored per result and capped per day (T306 step 2).

## Consequences

Good:

- The owner tests the draft she is about to publish, not a past version; two simulations of one draft share one row.
- The pointer cannot name a draft whatever code or SQL tries, and the rule is a foreign key, not a trigger.
- A pass cannot be written by a user; a retried job cannot double a result.

Bad:

- Stored drafts keep text the owner later deletes (BEFORE_PILOT "Deleted details in old versions" is extended).
- Publishing now needs a run: every publishing test and local tool uses a helper (Q1: a scripts-only skip that needs `APP_ENV=local` to be GIVEN: the setting defaults to "local", so an unset one does not count, as for every
  other local-only switch; the `make` targets that publish set it).
- `snapshots` gains a generated column and a second key; `snapshots.version` can be null, so a reader that forgets the filter shows
  a draft. Tests pin each reader.
- **An older worker never makes a pass.** A process whose job table lacks `simulation.scenario` (a worker started before this
  task, sharing the queue) may claim a scenario job. Procrastinate's worker (`_process_job`) raises `TaskNotFound` for a task it
  has not registered, takes no retry decision for it (`job_retry = ... if task else None`), and stores the job `failed` once: no
  retry loop. That scenario then has no result and the chain queues no next one, so the run stays unfinished, is `stalled` after
  30 minutes, and a stalled run is never `finished`: the gate (step 4) counts only a finished run on the draft's hash, and a
  stalled run does not block a new one. Pinned by a test in `tests/integration/test_simulation_runs.py`.
- **T043 residual (Q4, accepted again).** `aibos_job` may SELECT `simulation_runs` and INSERT `simulation_results`; code on an
  `aibos_api` connection can switch to the job role and write a result for any business (ADR-020 decisions 1 and 6), so a forged pass
  is possible for code that already has that reach. It goes with the worker's own login (T043).
- Simulated bookings are rows in `bookings`, marked by the database: `conversations.simulated` is generated from the channel and `bookings.simulated` (not null, no default) is held equal to its chat's by a foreign key, so a flag cannot disagree with its chat and no reader infers it. They write no `booking_claims` row and no real calendar sees them; T309's lists must filter `simulated`.

## Alternatives considered

- **A separate draft table.** A conversation would need a second pinned column and the core a second read path.
- **Simulating published versions only.** The gate is about the draft.
- **A trigger that refuses a pointer at a draft.** Rule T6 forbids triggers; the generated key does it.
- **Synchronous in a request, or every scenario as a job at once.** Minutes in a request; a customer waits behind the whole run.
- **`snapshots` reading `simulation_runs` by SQL.** It hides an edge from `make imports`; two truths if copied.

## Revisit when

T043 gives the worker its own login (drop the two grants' residual); stored drafts need a retention rule (BEFORE_PILOT); or a
second vertical needs scenarios the salon's generator does not make.

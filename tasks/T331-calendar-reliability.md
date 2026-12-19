# T331 — No phantom event in the salon's Google Calendar: orphan events removed, old booking claims swept

| | |
|---|---|
| Phase | 3 |
| Track | `full` |
| Tags | `security` `schema` (the board row says `security`; step 3 is a migration) |
| Depends on | T303, T328 (merged); **T043 for steps 3 and 4** (they need its worker login and the migration slot) |
| Branch | `task/T331-calendar-reliability` |
| Status | see `tasks/BOARD.md` |

## Brief — written by `planner`

### Goal
The worker removes an event our booking made in Google with no `bookings` row behind it (death between create and row,
or a late create never read back) and deletes old `booking_claims`: a slot is busy only for a real booking (Phase 3).
BEFORE_PILOT entries taken in: "T301 `security`" (orphans); "Google Calendar connection" item (2) only (the sweep).

### Design, decided here
- **"Ours" is proven by our claim row, not by listing.** The id has no prefix (`event_id_from_key`: 52 base32hex
  characters, any app's shape). Every Google create follows a claim committed in phase A holding the key, so the
  reconciler reads only `get_event(event_id_from_key(claim.booking_key))`. `events.list` rejected: it cannot tell ours.
- **Remove only, never record** (Q1). "Booked" is said only after C commits the row (invariant 8): an orphan's customer
  was told it failed, so a row books her for a slot she thinks lost; and the claim holds key and times only (no
  conversation, contact, service, name, phone; the key is a hash; the event's text is the owner's to edit).
- **A same-key retry racing it:** before deleting, the reconciler inserts its OWN claim on the slot (`reconcile:<key>`):
  the exclusion constraint refuses the retry's new claim (`slot_taken`, never "booked"), or the retry's live claim refuses
  the reconciler's (skip). A claim of the key younger than the grace (> `BOOKING_SECONDS`, B and C's bound) means skip.
- **A migration (step 3, after T043):** the job role has no DELETE on claims; the tick needs a cross-business lookup (as
  billing's). Rejected: a delayed job queued in phase A (needs `modules/receptionist`; a user transaction cannot call
  `aibos_enqueue_v2`); reconciling in a booking turn (latency; a business that stops booking keeps its phantom).

### In scope
- `CalendarPort.delete_event` (Google, `FakeCalendar` and so demo, simulation, eval; `FollowingCalendar`; `FakeGoogle`);
  the reconciler and sweep (job `calendar.reconcile`, a worker tick); the migration; settings; docs.

### Out of scope
- Connection items (1), (3)–(5); a notice about a removed event (audit only); recording; an event marker; cancel, move,
  edit (ADR-014: `delete_event` is no tool). No change to `Makefile`, `scripts/`, `core/db`, `core/jobs`, the worker's
  connection or pool, `modules/receptionist`, `packages/eval-datasets`.

### Steps (each ends with its tests green; CI runs the gate on the draft PR)
1. *Now:* `delete_event` everywhere, `FakeGoogle`'s DELETE, the reference (criteria 1–2).
2. *Now:* `modules/tools/claims.py`, the reconciler, its decisions unit-tested on the fakes.
3. *After T043 merges and the orchestrator gives the migration slot:* the orchestrator brings `main` in (merge, never
   rebase); the migration against T043's job principal
   and worker login (never left applied on the shared stack before); integration and isolation tests (3–10).
4. *Then:* settings, job and tick in the worker, `.env.example`, ADR notes, runbook (11–14).

### Acceptance criteria
1. `delete_event(id) -> bool`: True removed, False gone (404, 410); `TIMEOUT`, `UNAVAILABLE` (5xx, rate limit after backoff,
   `invalid_grant` as today), `BAD_REQUEST` (bad id, no call). Google: `DELETE …/primary/events/{id}?sendUpdates=none`;
   `FakeGoogle` then answers `status: cancelled` to a get (`get_event` None), 410 to a delete, and frees the slot.
2. No new scope: `calendar.events.owned` covers `events.delete` (read 2026-12-18); old connections need no reconnect.
3. Only claims keyed `create_booking:` (a constant in `booking.py`) older than the grace are reconciled; an event goes
   only if ALL hold: no `bookings` row for (business, key), no claim of the key within the grace, the derived id's event
   has the claim's exact start and end, the reconciler's own claim was inserted. The owner's event at the same time, an
   event with another id, and one moved by the owner (times differ: claims deleted, logged `moved`) survive.
4. Race tests: a retry with a claim younger than the grace books and nothing is removed; a retry started while the
   reconciler's claim is held gets `slot_taken`, never `booked`; a row written before the re-check stops the removal.
5. Removed, or gone after a match: the key's claims and the reconciler's deleted, and one audit `calendar_event.removed`
   (target `booking_claim`; payload `reason: orphan`, `provider: google`, nothing else) in that transaction; no customer
   is told. No event at the derived id: claims deleted, no audit. A key is handled once per run.
6. Sweep: claims older than the grace whose key has a row, and the reconciler's leftovers, go with no calendar call; any
   claim past the keep age goes. After a playground booking on fake Google, the grace and one run: 0 claims, booking kept.
7. A calendar error ends the business's run (one failed call at most: one job at a time): that claim kept, the
   reconciler's released or deleted, the next tick retries.
8. No Google calendar for the job principal (none, `needs_reconnect`, no key or client, demo): no call, claims kept to the
   keep age, counted `unreached`; no demo event is ever removed. Demo, fake, simulated calendars take no claims (ADR-036).
9. No transaction is open during `get_event` or `delete_event` (side transactions only; ADR-030 decision 6's pool proof).
10. `private.calendar_claims_due(min_age_seconds, max)`: definer, `search_path = ''`, bounded, ids only, EXECUTE for the
    worker's login only; DELETE `to aibos_job` with the job-business policy. Isolation: A's job principal cannot see or
    delete B's claims; `authenticated` (an owner too) still cannot delete one; `anon` nothing; self-check pins updated.
11. A serving worker ticks every `CALENDAR_RECONCILE_TICK_SECONDS`, one `calendar.reconcile` per due business (queueing
    lock `calendar-reconcile`); a draining worker never ticks; a failed lookup or enqueue is one line with the error's
    class; a run logs `calendar reconcile ran` with the business id and counts only.
12. Bounded settings (`core/settings.py`, `.env.example`), refused out of bounds, passed as arguments: tick 300 s
    (30–86400); grace 600 s (> `BOOKING_SECONDS`, pinned by a test; ≤ 86400); claims per run 20 (1–200); businesses per
    tick 100 (1–1000); keep age 30 days (`HORIZON_DAYS` + 2 to 365, so its slot has ended).
13. Docs: ADR-030 note (remove-only, the race, residuals); ADR-034 decision 12 note; docstrings; runbook; reference:
    `events.delete` (scopes, `sendUpdates`, 410), `events.get` returns cancelled, `events.list` unused and why.
14. Owner's try: Google connected, book in "שיחת ניסיון"; after grace and a tick the log shows the claim swept.

### Files likely touched
- `apps/api/src/aibos_api/modules/integrations/{calendar_port,google_calendar,fake_calendar,fake_google,calendars}.py`;
  `modules/tools/{claims (new),booking,__init__}.py`; `modules/audit/service.py` (shared: one action, one target)
- After T043 (shared): `core/settings.py`, `apps/workers/src/aibos_workers/worker.py` (one binding, one tick as billing's),
  `.env.example`; new `apps/workers/src/aibos_workers/calendar_reconcile.py`, `supabase/migrations/<ts>_claims_sweep.sql`
- Tests: `apps/api/tests/{test_google_calendar,test_calendar,test_calendar_claims}.py`; new
  `tests/integration/test_google_reconcile.py`; `tests/tenant-isolation/{test_job_isolation,test_schema_self_check}.py`;
  `apps/workers/tests/`. Docs: ADR-030, ADR-034, the Google reference, `docs/runbooks/connect-google-calendar.md`

### Tests
Unit (adapter, fakes, decisions); integration on RLS with `FakeGoogle` (3–9, races with real booking calls); isolation (10).

### Review panel
`reviewer` (always); `security-reviewer` (`security`: a job-role write grant, a definer function, deletes in an owner's
real calendar); `qa-reviewer` (`security`, `schema`: the races and unhappy paths need tests that fail).

### Risks, invariants and what to read first
- Invariants 1–3, 8, 13; ports only; ADR-030 d6. Residuals: a same-key retry after removal is `calendar_unavailable`
  (re-insert of a deleted id unverified); another Google account after reconnect hides the old orphan; demo, until restart.
- Read: ADR-030, -034 (11, 12), -036 (8), -014, the reference, both integrations migrations, `booking.py`, worker's billing tick.

### Questions for the owner
- Q1: remove orphans only, never record them (recommended; the row says "recorded or removed"). Steps 1–2 can start.
- Q2: DELETE on `booking_claims` for the job role and a lookup function for the worker's login (step 3, after T043).

### Owner approval
Needed: yes (`security`, `schema`, a job-role write grant, events removed from the owner's calendar) · Given on:
2026-12-18, approved by the orchestrator, within the owner's 2026-12-18 scope. Q1: remove only, never record (the customer
was told it failed; the claim lacks her details, so a row would be a booking nobody agreed to; say so in ADR-030's note).
Q2: DELETE on `booking_claims` for the job role and a bounded lookup for the worker's login, granted to the job role as
on `main` after T043 and tested on T043's `aibos_worker` login. Steps 1–2 now; 3–4 only after the orchestrator says
T043 merged (then one `git merge origin/main`).

---

## Build log — written by `builder`

**All 4 steps built (2026-12-18/20). Steps 3 and 4 are UNPROVEN until CI: nothing ran against a database (the shared stack was off limits).**
- Step 1: `CalendarPort.delete_event(id) -> bool` (Google `DELETE .../events/{id}?sendUpdates=none`; 404/410 False; bad id refused
  before a call), `FakeCalendar`, `FollowingCalendar`, `FakeGoogle` (a deleted event stays `cancelled`). Read from Google's docs.
- Step 2: `tools/claims.py`: `reconcile_business` over the `ClaimStore` seam; the four conditions, the second look, one failed
  calendar call ends the run, `ReconcilePolicy` bounds, every call bounded by `CALENDAR_CALL_SECONDS`, the lease margin before a delete.
- Step 3: migration `20261219100000_booking_claims_sweep.sql` (job DELETE policy + grant, `created_at` index,
  `private.calendar_claims_due`, worker login only); `tools/claims_store.py` (`SqlClaimStore`, one short side transaction per call);
  audit `calendar_event.removed` / `booking_claim`; self-check and isolation pins; `tests/integration/test_google_reconcile.py`.
- Step 4: six bounded settings + `.env.example` (tick 300, grace 600 >= 120, claims/run 20, businesses/tick 100, keep 30 days >= 16,
  delete margin 30 s in 15..45, all inside `ReconcilePolicy` and the SQL's bounds; tests pin it); `workers/calendar_reconcile.py`
  (job on side transactions only, log line with the business id, counts and the stop code); `worker.py`: its own tick loop, serving
  only; `claims_store.calendar_due_businesses`; ADR-030 and ADR-034 notes, runbook, overview, job-queue line, stale comments.
- Clocks: no clock of this process is compared with the database's: ages are cut in SQL with `now()`; the lease is the database's
  remaining interval counted from a monotonic reading taken BEFORE the insert (an error only shortens it).
- **Locks, read in the code:** the queueing lock is scoped BY BUSINESS in `aibos_enqueue_v2` (one `todo` job per business and name), so
  the one name `calendar-reconcile` queues every due business; a RUNNING job does not hold it. There is NO per-business `lock`
  (the adapter registers none; `core/jobs` is forbidden): runs of one business are apart only by `WORKER_CONCURRENCY = 1`. Two worker
  processes could overlap; safety rests on the claim lease, the worst effect is one duplicate audit event. A transaction advisory lock
  would hold a transaction during calendar calls (AC 9). No job timeout exists; `max_attempts = 1` (the tick is the retry).
- Starvation: `calendar_claims_due` is oldest-first with `limit max`; a business with no connected Google is due only past the keep age.
- **Deviations:** (1) `calendar_claims_due` has THREE bounded arguments (the keep age), AC 10 says two. (2) Once `delete_event` was
  CALLED the reconciler's claim is neither released on error nor on cancel (AC 7): its lease (<= 60 s) runs out, the sweep takes it.
  (3) The per-business `lock` of the brief does not exist (above). (4) `claims_store.py`, `worker.py` edits beyond the list; four
  existing worker tests changed (handler table, a stub's return value). Left to the orchestrator: BEFORE_PILOT rows (T301 orphans; item 2).
- Residuals: a delete that happened but timed out leaves no audit event; a delete Google runs later than the lease; the calendar
  lookup refreshes a Google token once per due business per tick. `make start` needs no change: AC 14 uses `.env` (runbook).
- Review fix pass (20 Dec): C1/S1 untouched-since-insert (`read_event_state`, `If-Match` delete, 412 = `changed`), C2/S3 all-day = changed, C3/S2 lease after the second look, C4 past slots (`ends_at > now()`, also in `calendar_claims_due`; the file edited, not applied anywhere), C5 `max_run`, S4 comments only, Q1/Q2/Q5 tests; two new bounded settings (touch tolerance 10 s, run 60 s). Real Google `created`/`updated` gap NOT observed. Fixed-date tests (June 2027) get a sentinel. SQL/integration unproven until CI.
- Commands: `ruff check`/`format --check` clean; `mypy` (Makefile paths, `tests/integration`, `tests/tenant-isolation`) clean;
  `lint-imports` 26 kept, 0 broken; `pytest apps/api/tests` 5473 passed, 1 skipped; `pytest apps/workers/tests` 259 passed;
  `--collect-only tests/integration tests/tenant-isolation` 5649 collected. Not run: `make verify`, `integration`, `tenant-isolation`.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| C1 | major | `tools/claims.py:339,386` (condition 3); `docs/runbooks/connect-google-calendar.md:66-67`; `claims.py:26-27` | "Edited" is read as "start or end differs" only. An orphan the owner renamed, annotated, added guests to or made WEEKLY at the same time is deleted (a weekly one: the whole series), with no notice. The runbook promises the opposite. The window is not 10 minutes: the first run after release and every reconnect reach claims up to 30 days old. | Run through the real adapter on a mock Google: `summary` "Dana, deposit paid", `recurrence` WEEKLY, same times → `removed`, `DELETE` sent. Fix: the port's event says whether it was changed since it was created (Google's `updated` clearly after `created`, or a `recurrence`; check the fields in Google's docs; missing = changed) and the reconciler treats changed as `moved`. Correcting the text alone makes the doc true but still deletes her data. | fixed in 0d1174ce |
| C2 | major | `integrations/google_calendar.py:274-276` with `tools/claims.py:284-286` | An orphan the owner made ALL-DAY has `start.date`, not `dateTime`: `_event` is `None` → `UNAVAILABLE` → the run stops. Candidates are oldest first, so the same key stops EVERY run until the keep age (30 days): the business's other orphans stay. Breaks criterion 3 (times differ: claims deleted, `moved`). | Three due keys, the first all-day, three runs: `removed 0, moved 0, stopped unavailable` each time; the other two are never read. Fix: an all-day event is an event with other times (`moved`), not a calendar failure; a test with two keys. | fixed in 0d1174ce |
| C3 | minor | `tools/claims.py:349-358` | The lease is checked BEFORE the second look, and nothing bounds that look (the job role has no statement timeout). If the look's transaction stalls past the lease after its read, a same-key retry claims, reads the event back and books; then the delete lands: a booking with no event. | A `key_state` that advances the monotonic clock 60 s after its read: `delete_event` is still called. Fix: do the lease check after the second look, right before the delete (strictly stronger, same cost). | fixed in 0d1174ce |
| C4 | minor | `tools/claims_store.py:113`; migration lookup arm (c) | An orphan whose slot has already ENDED is deleted too. It blocks nothing (the goal is a free slot), so it only removes history from the owner's calendar, mostly on the first run after release and after a reconnect. | A due claim with `ends_at` yesterday and its event in Google → `removed`. Fix: `ends_at > now()` in the candidates and in arm (c). | fixed in 0d1174ce |
| C5 | minor | `tools/claims.py:279`; `core/settings.py` (claims per run up to 200) | A run has no time bound, and the only worker also answers WhatsApp in queue order. Slow answers (not failures) of 9 s cost up to 18 s a key: 20 keys is 6 minutes, 200 is an hour, with every customer of every business waiting. | `FakeGoogle.before` sleeping 9 s, 20 due keys, a WhatsApp turn queued behind. Fix: start no new key after a bounded run time (a setting); the next tick goes on. | fixed in 0d1174ce |

Checked and sound: retries in `_confirm`, `_read_back`, `_keep_row` and the shield against the hold and the grace; the
exclusion constraint for a same-key retry; no release after a sent delete; the sweep's and `finish`'s predicates; `bookings`
rows cannot be deleted by any app role and the job role sees them all; lookup bounds, NULLs, grants; the tick's start and stop.
75 unit tests of the reconciler pass. CI's database legs were still pending: steps 3 and 4 are unproven until they are green.

Verdict: changes needed (0 blockers, 2 major, 3 minor)

### Security — `security-reviewer`

Commit `0d295e74`, read only; CI was still running, so the SQL, RLS and race tests are read, not seen green. S1 (a), S1 (b) at the adapter, S2, S3 and S5 were
reproduced with throwaway unit tests on `test_calendar_claims.py`'s `Rig` (not committed).

| # | Severity | Where | Attack or failing scenario | Fix direction |
|---|---|---|---|---|
| S1 | major | `tools/claims.py:386` (`_same_times`), `google_calendar.py` `_event`, `delete_event` | The known doubt is real: an orphan the OWNER adopted without moving it is deleted. (a) She sees "תספורת · דנה", phones Dana, writes a note in it: start and end are equal, so it goes. (b) She makes it weekly: `_event` drops `recurrence`, the master keeps the first start and end, and the delete takes the whole series. (c) She edits or moves it between our get and our delete. `claims.py:27` and the runbook ("one you moved or edited is never touched") promise the opposite. It is her data, we cannot restore it, and the audit row cannot say which event went. See it: replace `summary` in `rig.calendar.events[...]` and run; the event is gone. | Condition 3 becomes "untouched since our insert": same times, AND Google's `updated` within a few seconds of `created`, AND no `recurrence`; a missing field counts as touched, so `moved`. Send the read's `etag` as `If-Match` on the delete; 412 is `moved`. Both are in Google's docs (events resource; "Conditional modification", which names delete; read 2026-12-20). Consider leaving an event that has already ended: it blocks no slot. Check `created`/`updated` of one real insert. Correct the runbook either way. |
| S2 | minor | `claims.py:349-358` | The lease is checked BEFORE the second look and never after it, and job transactions set no `statement_timeout`. A second look that stalls past the margin still sends the delete after the lease ended, when a same-key retry may already have said "booked": a confirmed booking loses its event. See it: make the second `key_state` take 70 s; `delete_event` is still called. | Check the same margin again right before `delete_sent = True` (one line and one test). |
| S3 | minor | `google_calendar.py` `get_event` (`_event` is None -> `UNAVAILABLE`), `claims.py` run loop | The owner makes an orphan an all-day event: every read is `UNAVAILABLE`, which ends the run, and the oldest key is first every tick, so that business's other orphans stay until the keep age. Nothing is wrongly deleted. | A 200 whose times we cannot read is a changed event: `moved`, not an outage. |
| S4 | minor | migration `calendar_claims_due`, `order by min(created_at) ... limit max` | One signed-up user can stop the cleanup for every tenant: make 100 businesses (no limit in the database), bulk insert old `reconcile:x` claims through PostgREST (the owner's INSERT grant allows any key). A run sweeps 20 a tick, so the 100 stay at the head. The comment "cannot starve others" is wrong. No wrong deletion. | Fair order (`random()`, function `volatile`), or sweep in bulk apart from `max_claims`; correct the comment. Fits `BEFORE_PILOT`. |
| S5 | minor | `claims.py` condition 1; `event_id_from_key(key)` | Cross-business delete: businesses A and B on ONE Google account (nothing forbids it). An owner or administrator of A who can read B's `bookings.booking_key` (any member) inserts a claim in A with B's key and times; A has no row for it, so A's job deletes B's confirmed event. Not reachable today by another person: a user can only be the owner of a business they created. | Before staff invitations: put the business id into the event id's hash, so a key planted in A never names B's event. Fits `BEFORE_PILOT`. |
| S6 | minor | `claims.py` (delete sent, then timeout or `finish` fails) | The event goes and no audit row ever says so: the next run sees `cancelled`, so `no_event`, `audit=False` (the ADR's residual 2). An unrecorded deletion in an owner's calendar. | The leftover `reconcile:<key>` claim proves a delete was sent: when it exists and the event is gone, audit. Or write the audit before the call. |

**Every deletion path**

| What can go | Where | What stops it being wrong |
|---|---|---|
| A Google event | `claims.py` `_handle` -> `GoogleCalendar.delete_event`, the only caller; not a tool, no route | No row (twice), no young claim (twice), exact times (S1), own claim inserted, lease margin (S2); provider `google` and not simulated; the id comes only from the claim's key |
| Same, repeated inside one call | `_send` (401 once, rate-limit backoff) | Same id, 10 s bound; 404/410 is `False` |
| A demo or fake event | `FakeCalendar`, `FollowingCalendar.delete_event` | `_may_remove_from` refuses both; in memory only |
| Claims: sweep | `claims_store.py` `_SWEEP` | Own business, limit; past the grace with a row or `reconcile:`, or past the keep age (an unreached orphan's event then stays for good: stated) |
| Claims: own lease | `_RELEASE` / `_FINISH_OWN` | By id AND `reconcile:` prefix, own business |
| Claims: the key's | `_FINISH_KEY` (removed, gone, no event, moved) | Exact key, `create_booking:` prefix, past the grace, so a retry's young claim stays |
| Claims: cascade | `businesses` delete (T303) | No role of ours deletes a business |

**Can a planted or altered claim delete an event that is not our orphan?** Writers: an owner or administrator (PostgREST, or the API's
user transaction in the playground) and the job. Grants: INSERT on `business_id, booking_key, starts_at, ends_at`; UPDATE on `outcome,
settled_at, lease_ends_at`. So `created_at` cannot be set or aged, and key and times cannot be altered later. The event id is SHA-256 of
the key, so a foreign app's event cannot be aimed at; a real booking of the same business has its row, which no role can update or delete.
What is left is S5. Shortening the reconciler's lease by UPDATE only exposes that owner's own slot (note). Customers write no claim.

**Checked and sound:** the DELETE policy and grant (`to aibos_job`, `private.job_business_id()`; none for `authenticated`, `anon`,
`aibos_api`); `calendar_claims_due` (definer, `search_path = ''`, all names qualified, three bounded arguments, ids only, PUBLIC revoked,
`aibos_worker` alone, `pg_temp` plants and refusals tested), as `database.md` and ADR-044 ask; store, calendar and token lookup all run
under the job's business; the delete request (id validated and quoted, `primary`, `sendUpdates=none`, no body, no new scope); logs (counts,
business id, error class; `httpx` URLs silenced in `core/logs.py`); audit payload (two codes); the self-check pins (DELETE on one table, one
function, two new plants); T043's edited test still pins its three files together, now to their exact predecessor: not weakened.

Verdict: changes needed (S1).
Fix pass, checked by the session: S1, S2, S3 fixed in 0d1174ce; S4 text only (752103e6), S5 and S6 to BEFORE_PILOT.

### Tests — qa-reviewer

Read at `0d295e74`. No stack, no integration run (off limits); the first CI run (50546679348) was read: `test_google_reconcile.py` is in
`integration-receptionist` (`test_google*`), ran 38 tests with no skip there, isolation legs 870 and 1144 passed with no skip; its 3 failures
were test bugs, the three edits of the last commit. The run on `0d295e74` was still going. Mutations ran on copies in the scratchpad only.

| # | Severity | Where | What is missing | How to see it fail |
|---|---|---|---|---|
| Q1 | major | `worker.py:434` (`configure_reconcile(settings, whatsapp.calendars)`); no test | AC 11. Nothing proves `run_process` configures the reconciler. Without it every `calendar.reconcile` job raises `PermanentJobError` ("nothing was run"): no orphan removed, no claim swept, the whole task silently off in production, and every test stays green (the job tests call `configure` by hand; `test_whatsapp_sim.py` stubs `configure` and never asks). | Copy `apps/workers/src/aibos_workers`, replace that line with `pass`, run `apps/workers/tests` with `PYTHONPATH=<copy>/src`: 240 pass, the only failures are the copy's missing data files (`test_demo_sites.py`), none about the reconciler. Fix: in `test_whatsapp_sim.py`'s `run_process` test (or `test_worker_process.py`) assert `calendar_reconcile._config` is set after start, or run one real `calendar.reconcile` job through the started worker. |
| Q2 | minor | `test_calendar_reconcile.py:273-284` | AC 11 "a draining worker never ticks" is claimed but not proved: the drain run returns at once, `stop_ticks` sets the stop event before the loop's first pass, so a worker that DOES tick while draining also gets `drained == []`. The serving half is proved (removing the start makes it time out). | In a copy, change `if not options.drain:` (`worker.py:567`) to `if True:`: `-k serving_worker` still passes. Make the drained queue's `run_worker` yield (`await asyncio.sleep(0.05)`) so a tick would land first. Same test passes `reconcile_interval`, so `settings.calendar_reconcile_tick_seconds` is never shown to be the interval used (a wrong setting name passes). |
| Q3 | minor | `claims_store.py:_GRACE_AGO/_KEEP_AGO`, `hold`; AC 10 "ages and lease on the database's clock" | Sound by reading (all ages are `pg_catalog.now()` in SQL, the lease is the row's own), but no test would fail if it regressed: CI's database and test process share a clock, and the unit `Store` fake is its own clock. A regression to `datetime.now() - grace` as a parameter would pass everywhere and, on a skewed worker, treat a booking still in phase B as old. | Add one integration case that patches the process's `datetime`/`time.time` an hour ahead and again behind, and repeats `test_only_claims_older_than_the_grace_are_reconciled` and the lease check of `hold`. |
| Q4 | minor | `test_google_reconcile.py:368-385` | The race "a retry with a claim younger than the grace books and nothing is removed" is made with a copy of the claim row written by SQL, not a real `create_booking`. Equivalent rows, but the brief says real calls: the real window (retry paused after its create, before its row, while the reconciler runs, then it books) is not played. The other two races are real calls and would fail without the reconciler's own claim (checked by reading: without `hold` the retry's new claim is not refused, so it books and the assertion on `slot_taken` fails). | Pause a real retry in `_write_booking` (as `Died` does), run the reconciler there, then let the retry finish: expect `booked`, the event kept. |
| Q5 | minor | `test_google_reconcile.py:861-888` | Lookup bounds: only values past the edge are tried; the accepted edges (61, 86400, 1, 1000, 365 days) are not, so an off-by-one that rejects a legal setting (`<= 61`, `>= 1000`) loads in settings and crashes the tick's lookup in production. Also not tested: a cancel (draining worker, 20 s) landing during `get_event` (the `finally` releases while cancelled; only the cancelled DELETE is tested), and a same-key pair of old claims through the real `distinct on` (unit only). | Mutate `< 61` to `<= 61` in a throwaway copy of the migration: no test goes red. Add accepted-edge rows to the parametrization. |

**Criterion to test** (U unit, I integration on the throwaway database with the worker's login, X isolation)

| AC | Proved by | Would it fail if broken |
|---|---|---|
| 1 | U `test_google_calendar.py` (204/404/410, 5xx, rate limit, timeout, bad id with no call, `invalid_grant`); U `test_calendar.py` (fake, `FollowingCalendar`) | Yes. The fake Google is the builder's own reading of the docs: the 404/410/`cancelled` shapes rest on the reference, not on a recorded answer |
| 2 | No test (reference and runbook only) | n/a, a doc fact |
| 3 | The four conditions alone: U `test_condition_1..4` (each with a recheck variant for 1 and 2); I `died`, `late create`, moved, young claim, row before the look, another's live claim, the owner's event; both start and end moved | Yes, each a separate red |
| 4 | I two real-call races (`slot_taken` read as JSON, row before the look) and a retry that books; the young-claim race by SQL (Q4) | Yes (Q4 caveat) |
| 5 | I audit row (action, target, two payload keys, no actor), key's claims and own gone, second run does nothing; U once per key, `gone` | Yes |
| 6 | I normal booking + grace + one run, and through the real tick and job; leftovers, keep age, per-run limit | Yes |
| 7 | I error at `get` and at `delete` (one call at most, retry next run); U for timeout, 5xx, cancel, failing `finish`, failing `release` | Yes |
| 8 | I needs_reconnect, none, no key, no client, demo, simulated; real demo booking leaves no claim | Yes |
| 9 | U `seen_open == [0,0,0,0]`; I real pool `checkedout() == 0` at every `get` and `delete`, the failed one too | Yes: a held session shows up in the pool count |
| 10 | I lookup contents, order, max, 10 refused bounds, `pg_temp` plant, ACL by catalog and by call; X job deletes only A's claims, no `authenticated`/`anon`/API-login DELETE, definer ACL; self-check pins and two plants; `test_job_role` ACL | Yes. An owner's real DELETE is not attempted by a user session, only the privilege and the matrix's existing denial (adequate) |
| 11 | I tick queues one per business, second tick none, jobs run end to end; U lookup failure and one failing business are one line with the class only, log line fields; U serving ticks | Partly: Q1, Q2 |
| 12 | U six settings: default, both edges, one past each; `.env.example`; bounds inside `ReconcilePolicy` and the SQL; the grace floor above `BOOKING_SECONDS` | Yes (Q5 for the SQL's accepted edges) |
| 13 | Docs, not tested | n/a |
| 14 | Manual (needs a real Google calendar) | The code path is I-tested through the tick and job (AC 6) |

**Checked and sound:** every integration test makes its own businesses on a private throwaway database (`delete from businesses` after each test); nothing
touches the shared stack or a superuser for a user path (the store and the lookup run on the worker's login); no sleep, no wall clock (claims are aged in SQL,
the unit clock is injected, the only real waits are 0.05 s hangs and a 0.2 s drain); no real model or network. Unit tests cover each of the four conditions
alone, the lease margin at 39, 40 and 45 seconds, the timeout of a hung call, a cancelled delete, a failing `finish`, a failing `release` hiding the first
error, and counts-only logs. The delete timeout "after the effect" is covered at the adapter, the unit store and the real database, with the residual
(no audit) pinned. The last commit's three edits do not weaken anything: two assertions got stricter (the refusal read as JSON `slot_taken`; B's claim must
remain), and T043's test no longer says "no file after" but still requires its three files together and pins the exact file before them, so a file
slipped in between still fails it. Code findings C1/C2 and S1/S3 (an owner-edited or all-day event) also lack tests: only moved start/end are tested; the
fix for them needs the cases that build an event with another title or an all-day date.

Verdict: changes needed (0 blockers, 1 major, 4 minor)
Fix pass, checked by the session: Q1, Q2, Q5 fixed in 0d1174ce; Q3, Q4 not fixed (minor; Q4's caveat stands on AC 4).

---

## Verification — written by `verifier` (full track only)

Commit `752103e6` (CI run 50550475188 `headSha` equals it; all 10 legs `completed success`: checks, e2e, integration-setup, -receptionist
(683 passed, 3 skipped), -worker (162), -timeouts (68), -sources, -rest (1755 passed, 1 skipped), isolation-matrix (870), isolation-rest (1144)).
CI logs list no test names (dots only): a test is "seen" as a dot on its file's row, and a skip as an `s` there. The skips are in
`test_receptionist_cassettes`, `test_simulation_cassettes`, `test_whatsapp_cassettes`, `test_identity` (none in any T331 file).
No database, shared stack, worker or Google call was used by me. Script and output: `tasks/evidence/T331/reconciler-run.txt`.

**By hand (no database):** the real `reconcile_business` + real `GoogleCalendar` over `FakeGoogle`'s transport + the unit tests' in-memory `Store`; requests printed.
- Orphan: `GET .../events/<id>?timeZone=...` 200, then `DELETE .../events/<id>?sendUpdates=none If-Match="1"` 204; claims 0, audits 1.
- Renamed, weekly, all-day, moved: only the GET, `changed=1`, event not cancelled, claims gone, no audit, run not stopped. Past slot: no request, claim kept.
- Edit between read and delete: DELETE `If-Match="1"` answered 412, `changed=1`, event kept. Delete timeout (applied, answer lost): `stopped=timeout`,
  event cancelled in Google, claim and `reconcile:` claim both kept, no audit (the stated residual). Second look stalls 60 s: `late=1`, no DELETE.
- Demo and simulated calendars: 0 calendar calls, `unreached=1`, claim kept. "ALL ASSERTIONS HELD".
- Five conditions broken one at a time in COPIES (scratchpad), `pytest tests/test_calendar_claims.py -x`: 1 (row) red `test_condition_1_a_booking_row_keeps_the_event`;
  2 (young claim) red `test_condition_2_...`; 3 (untouched) red `test_condition_3_..._other_times_...[start]`; 4 (slot ended) red
  `test_condition_5_a_slot_that_ends_during_the_run_stops_the_removal`; 5 (own claim) red `test_the_reconcilers_own_claim_is_held_before_the_calendar_is_read`. Unmutated: 259 unit tests pass.
- Settings (loaded for real, edge and one past): tick 30..86400, grace 120..86400, claims/run 1..200, businesses/tick 1..1000, keep days 16..365, margin 15..45,
  tolerance 1..60, run 10..600: both edges load, 29/119/0/0/15/14/0/9 and 86401/86401/201/1001/366/46/61/601 refused. Grace 120 > `BOOKING_SECONDS` 60.
- Docs read against the code: `.env.example`, runbook, ADR-030/034 notes, reference say what the code does (conditional delete, 412, `created`/`updated`, all-day, past).

| AC | Result | Evidence |
|---|---|---|
| 1 | pass | script (DELETE query, 204); unit `test_google_calendar.py`/`test_calendar.py` pass; the 404/410/`cancelled` shapes rest on the fake and the reference |
| 2 | pass (doc) | reference lines 47: `events.owned` covers delete; no scope change in the diff |
| 3 | pass | five mutations red; integration `test_google_reconcile.py` 53 dots, 0 `s`, in integration-receptionist (incl. moved, renamed, weekly, all-day, owner's own event) |
| 4 | pass | same file: retry younger than grace, retry while held gets `slot_taken`, row before the look. Caveat (QA Q4): the young-claim race writes the claim row by SQL |
| 5 | pass | script audits 1; integration audit and once-per-key tests |
| 6 | pass | integration `test_after_a_normal_booking...` and `test_after_a_playground_booking_the_grace_and_one_job_leave_no_claim` (through tick and job), all dots |
| 7 | pass | script (timeout keeps claim); integration error/cancel/failed-delete tests |
| 8 | pass | script (demo, simulated); integration `without_a_google_calendar`, `demo_or_simulated`, `demo booking takes no claim` |
| 9 | pass | integration `no_database_connection_is_held_during_any_calendar_call` (real pool); unit `seen_open` |
| 10 | pass | isolation `test_job_isolation.py` (+1 test) and `test_schema_self_check.py` in isolation-matrix/-rest (870/1144 passed, 0 skipped); integration lookup/ACL tests |
| 11 | pass | worker `test_calendar_reconcile.py` (incl. `test_the_real_process_start_configures_the_reconciler`, `test_a_serving_worker_ticks...`, `test_the_tick_interval_is_the_setting`), integration tick-to-job test |
| 12 | pass | bounds run above; `test_settings.py` pins |
| 13 | pass | docs read against code |
| 14 | UNVERIFIED | the owner's try with a real Google calendar cannot be done here |

**Open:** AC 14; Google's real `created`-to-`updated` gap on a fresh insert and `etag` on a reminder edit were never observed (if the gap exceeds the
10 s tolerance the job removes nothing: safe, and `changed` shows it). Fake Google is the builder's reading of the docs. Unrequested tries (script): an all-day orphan
gives `stopped=None` (the run is not ended; the two-key case is the integration test only); a delete that landed but timed out leaves no audit (known residual). DoD: no screen, so the UI lines do not apply;
not-met lines: owner's real-calendar try (AC 14).

---

## Outcome — draft by the task session, for the orchestrator

- Pull request: #181. CI run 50550475188 green on 752103e6 (the last code commit). Migration
  `20261219100000_booking_claims_sweep.sql` was never applied to the shared database: apply it before the merge.
- Changed from the brief: five conditions, not four (the event must be untouched, not only unmoved; a past slot is left);
  the lookup takes three arguments; two more settings (touch tolerance, run time).
- Board row (Done): "T331 · The worker removes a calendar event our booking made but never recorded, only while nobody
  changed it, and deletes old booking claims · #181"; tags `security` `schema`. Waiting on the owner: criterion 14 (guide
  `docs/runbooks/connect-google-calendar.md`), and on that first real booking compare Google's `created` and `updated`.
- `BEFORE_PILOT.md`, remove: "T301 `security`" (orphans) and item (2) of "Google Calendar connection". Add, **T331**
  `security`, before the pilot: (1) on one real insert check `updated` minus `created` is within
  `CALENDAR_RECONCILE_TOUCH_TOLERANCE_SECONDS` (else nothing is ever removed; `changed` in the log shows it); (2) before
  staff invitations, put the business id in the event id's hash: two businesses on one Google account could otherwise
  delete each other's event through a planted claim (S5); (3) the lookup's order lets one user with many businesses delay
  everyone's cleanup (S4); (4) a delete that timed out but happened has no audit event (S6); (5) the integration tests'
  fixed June 2027 slots fail from 2027-06-01, with a test that says so.
- Handoff line: "T331 (#181): `calendar.reconcile` runs in the worker every 5 minutes; apply its migration locally first."

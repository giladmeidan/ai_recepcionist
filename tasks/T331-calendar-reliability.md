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

**Steps 1 and 2 of 4 (2026-12-18). Steps 3 and 4 are NOT built** (they wait for T043 and the migration slot).
- Step 1: `CalendarPort.delete_event(id) -> bool` in the port, the Google adapter (`DELETE .../primary/events/{id}?sendUpdates=none`;
  200/204 True, 404/410 False, 400 `BAD_REQUEST`, bad id refused before any call, else `UNAVAILABLE`/`TIMEOUT`), `FakeCalendar`
  (so the demo and simulation calendars; `fail("delete_event", ..., after_effect=True)` removes then fails), `FollowingCalendar`,
  `FakeGoogle` (a deleted event stays as `status: cancelled`: get -> `get_event` None, second delete 410, slot freed; a delete
  without `sendUpdates=none` or with a body is a 400 in `problems`). Reference: `events.delete`, scopes (no new scope), 404/410,
  `events.get` returns cancelled, `events.list` unused and why, all read from Google's pages on 2026-12-18.
- Step 2: `modules/tools/claims.py`: `reconcile_business(business_id, calendar, store, policy=, clock=)` and `ClaimStore`, the narrow
  seam (sweep, candidates, key_state, hold, release, finish: each one short transaction; step 3 implements it on the job principal,
  with the DELETEs, the `reconcile:<key>` insert and the audit). `CREATE_BOOKING_KEY_PREFIX` is now a constant in `booking.py`.
  Decisions in code: the four conditions (row, young claim read twice: before holding and right before the delete; exact times;
  own claim held before the first calendar call); only a `google`, non-simulated calendar is touched (else `unreached`); a calendar
  error ends the run (the claim stays, the reconciler's own is released); other errors release then raise; one key once per run;
  `ReconcilePolicy` refuses grace <= `BOOKING_SECONDS`, `keep_age` <= grace, `max_claims` < 1.
  Step 2 fix (the lease hazard): `Held` carries the reconciler's own lease end (step 3: `returning lease_ends_at`); `delete_event` is
  called only if `clock()` is before lease end minus `policy.delete_margin` (a required field, no default: at least one calendar call
  `CALENDAR_CALL_SECONDS`, below the lease), checked BEFORE the second look; else our claim is released, the key's kept, `late` counted.
  Each reconciler calendar call is now bounded by `CALENDAR_CALL_SECONDS` (timeout = `TIMEOUT`), so the margin means something.
- Decisions: the `calendar reconcile ran` summary line is left to the worker (step 4; it reads `ReconcileResult`); `moved` is logged
  here with the business id only. The audit action `calendar_event.removed` / target `booking_claim` are NOT added to
  `audit/service.py` yet (the store writes them; step 3). The fake store lives in the test file; no SQL store was written.
- Not tested here, needs step 3: a retry's claim refused (`slot_taken`) while the reconciler's claim is held, the exclusion
  constraint, grants, RLS, `private.calendar_claims_due`, AC 6's end-to-end, AC 9's pool proof on a real session.
- Mutation check by hand: dropping each of the four conditions, the second look, the key-prefix filter or the provider guard
  makes at least one test in `test_calendar_claims.py` fail.
- Commands (no stack; `make lint`'s eslint step could not run, the worktree has no `node_modules`): `uv run ... ruff check .` and
  `ruff format --check .` clean; `mypy` (the Makefile's paths) 395 files clean; `lint-imports` 26 kept, 0 broken;
  `pytest apps/api/tests/test_calendar.py test_google_calendar.py` 66 passed (step 1), `test_calendar_claims.py` 51 passed (after the lease fix); `apps/api/tests` 5196 passed, 1 skipped before it.

---

## Review — one round

### Code — `reviewer`

| # | Severity | Where | What is wrong | How to see it fail | Status |
|---|---|---|---|---|---|
| | | | | | |

Verdict:

---

## Verification — written by `verifier` (full track only)

---

## Outcome — written by the orchestrator

- Pull request:
- Added to `BEFORE_PILOT.md`:
- Docs, rules or skills changed because of what we learned:
